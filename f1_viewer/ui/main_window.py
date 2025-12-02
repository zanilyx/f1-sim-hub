"""
Main application window for F1 Race Viewer.
"""

from __future__ import annotations

from typing import Dict, Optional

from PySide6.QtCore import QTimer, Qt, Slot
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSlider,
    QSplitter,
    QStatusBar,
    QToolBar,
    QVBoxLayout,
    QWidget,
    QStyle,
)

from ..data.loader import (
    SESSION_NAMES,
    LoadRequest,
    SessionLoaderController,
    available_years,
    list_events_for_year,
)
from ..data.race_data import SessionModel
from .sidebar import SidebarWidget
from .track_widget import TrackWidget


class MainWindow(QMainWindow):
    """Top-level window that wires together all UI components."""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("F1 Race Viewer")
        self.resize(1400, 900)

        # Data / state
        self._session: Optional[SessionModel] = None
        self._current_time_s: float = 0.0
        self._playback_speed: float = 1.0

        # Loader and playback timer
        self._loader = SessionLoaderController(self)
        self._loader.session_loaded.connect(self._on_session_loaded)
        self._loader.error.connect(self._on_loader_error)
        self._loader.started.connect(self._on_loader_started)
        self._loader.finished.connect(self._on_loader_finished)

        self._timer = QTimer(self)
        self._timer.setInterval(33)  # ~30 FPS
        self._timer.timeout.connect(self._on_tick)

        self._build_ui()
        self._populate_years()

    # ------------------------------------------------------------------
    # UI construction
    # ------------------------------------------------------------------

    def _build_ui(self) -> None:
        central = QWidget(self)
        self.setCentralWidget(central)

        main_layout = QVBoxLayout(central)
        main_layout.setContentsMargins(4, 4, 4, 4)

        # Top controls toolbar-equivalent
        top_bar = QHBoxLayout()

        self.year_cb = QComboBox()
        self.race_cb = QComboBox()
        self.session_cb = QComboBox()
        self.load_btn = QPushButton("Load")

        self.session_cb.addItems(SESSION_NAMES)

        top_bar.addWidget(QLabel("Year:"))
        top_bar.addWidget(self.year_cb)
        top_bar.addWidget(QLabel("Race:"))
        top_bar.addWidget(self.race_cb, 2)
        top_bar.addWidget(QLabel("Session:"))
        top_bar.addWidget(self.session_cb)
        top_bar.addWidget(self.load_btn)
        top_bar.addStretch(1)

        main_layout.addLayout(top_bar)

        # Splitter: track on the left, sidebar on the right
        splitter = QSplitter(Qt.Horizontal, self)

        self.track_widget = TrackWidget(self)
        self.sidebar = SidebarWidget(self)

        splitter.addWidget(self.track_widget)
        splitter.addWidget(self.sidebar)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 1)

        main_layout.addWidget(splitter, 1)

        # Playback controls at the bottom
        control_bar = QHBoxLayout()

        self.play_btn = QPushButton("Play")
        self.pause_btn = QPushButton("Pause")
        # Add standard media icons to make the controls feel less "plain"
        self.play_btn.setIcon(self.style().standardIcon(QStyle.SP_MediaPlay))
        self.pause_btn.setIcon(self.style().standardIcon(QStyle.SP_MediaPause))
        self.speed_cb = QComboBox()
        self.speed_cb.addItems(["0.5x", "1x", "2x", "4x"])
        self.speed_cb.setCurrentText("1x")
        self.time_slider = QSlider(Qt.Horizontal)
        self.time_slider.setMinimum(0)
        self.time_slider.setMaximum(10_000)
        self.time_slider.setSingleStep(1)

        self.time_label = QLabel("0.0 s")

        control_bar.addWidget(self.play_btn)
        control_bar.addWidget(self.pause_btn)
        control_bar.addWidget(QLabel("Speed:"))
        control_bar.addWidget(self.speed_cb)
        control_bar.addWidget(QLabel("Timeline:"))
        control_bar.addWidget(self.time_slider, 1)
        control_bar.addWidget(self.time_label)

        main_layout.addLayout(control_bar)

        # Status bar
        status = QStatusBar(self)
        self.setStatusBar(status)
        self._status_label = QLabel("Ready")
        status.addWidget(self._status_label)

        # Signals
        self.year_cb.currentIndexChanged.connect(self._on_year_changed)
        self.race_cb.currentIndexChanged.connect(self._on_race_changed)
        self.load_btn.clicked.connect(self._on_load_clicked)
        self.play_btn.clicked.connect(self._on_play_clicked)
        self.pause_btn.clicked.connect(self._on_pause_clicked)
        self.speed_cb.currentIndexChanged.connect(self._on_speed_changed)
        self.time_slider.valueChanged.connect(self._on_slider_changed)

        self.sidebar.driverSelected.connect(self._on_driver_selected)
        self.sidebar.togglesChanged.connect(self._on_toggles_changed)

        self._update_playback_controls_enabled(False)

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def closeEvent(self, event) -> None:  # type: ignore[override]
        """Ensure background threads are stopped cleanly on window close."""
        try:
            self._timer.stop()
        except Exception:
            pass
        try:
            self._loader.shutdown()
        except Exception:
            pass
        super().closeEvent(event)

    # ------------------------------------------------------------------
    # Populating controls
    # ------------------------------------------------------------------

    def _populate_years(self) -> None:
        years = available_years()
        for y in years:
            self.year_cb.addItem(str(y), y)
        # Select latest year by default
        if years:
            self.year_cb.setCurrentIndex(len(years) - 1)
            self._populate_races_for_current_year()

    def _populate_races_for_current_year(self) -> None:
        self.race_cb.clear()
        year = self.year_cb.currentData()
        if year is None:
            return
        events = list_events_for_year(year)
        for rnd, name in events:
            self.race_cb.addItem(f"R{rnd} – {name}", name)

    # ------------------------------------------------------------------
    # Event handlers
    # ------------------------------------------------------------------

    @Slot()
    def _on_year_changed(self) -> None:
        self._populate_races_for_current_year()

    @Slot()
    def _on_race_changed(self) -> None:
        # No-op for now; races are handled at load time
        pass

    @Slot()
    def _on_load_clicked(self) -> None:
        if self._loader.is_busy():
            return

        year = self.year_cb.currentData()
        event_name = self.race_cb.currentData()
        session_name = self.session_cb.currentText()
        if year is None or event_name is None:
            QMessageBox.warning(self, "Missing selection", "Please select a year and race.")
            return

        request = LoadRequest(int(year), str(event_name), str(session_name))
        self._loader.load(request)

    @Slot()
    def _on_loader_started(self) -> None:
        self._status_label.setText("Loading session...")
        self.load_btn.setEnabled(False)
        self._update_playback_controls_enabled(False)

    @Slot()
    def _on_loader_finished(self) -> None:
        self.load_btn.setEnabled(True)

    @Slot(object)
    def _on_session_loaded(self, model: Optional[SessionModel]) -> None:
        if model is None:
            self._session = None
            self.track_widget.set_session(None)
            self.sidebar.set_session(None)
            self._status_label.setText("Failed to load session.")
            return

        self._session = model
        self._current_time_s = 0.0
        print(
            f"[MainWindow] Session loaded: year={model.year}, "
            f"event='{model.event_name}', session='{model.session_name}', "
            f"duration={model.total_duration_s:.2f}s, drivers={len(model.drivers)}"
        )
        self._status_label.setText(
            f"Loaded {model.year} {model.event_name} – {model.session_name}"
        )

        self.track_widget.set_session(model)
        self.sidebar.set_session(model)

        # Configure slider range based on session duration
        self.time_slider.setValue(0)
        self.time_label.setText("0.0 s")
        self._update_playback_controls_enabled(True)
        self._update_view()

    @Slot(str)
    def _on_loader_error(self, message: str) -> None:
        QMessageBox.critical(self, "Error", message)
        self._status_label.setText(message)

    # ------------------------------------------------------------------
    # Playback controls
    # ------------------------------------------------------------------

    def _update_playback_controls_enabled(self, enabled: bool) -> None:
        self.play_btn.setEnabled(enabled)
        self.pause_btn.setEnabled(enabled)
        self.speed_cb.setEnabled(enabled)
        self.time_slider.setEnabled(enabled)

    @Slot()
    def _on_play_clicked(self) -> None:
        if self._session is None:
            return
        self._timer.start()
        self._status_label.setText("Playing")

    @Slot()
    def _on_pause_clicked(self) -> None:
        self._timer.stop()
        self._status_label.setText("Paused")

    @Slot()
    def _on_speed_changed(self) -> None:
        text = self.speed_cb.currentText()
        if text.endswith("x"):
            text = text[:-1]
        try:
            self._playback_speed = float(text)
        except ValueError:
            self._playback_speed = 1.0

    @Slot()
    def _on_slider_changed(self) -> None:
        if self._session is None:
            return
        # Convert slider value (0..10000) to session time
        frac = self.time_slider.value() / 10_000.0
        self._current_time_s = frac * self._session.total_duration_s
        self._update_view()

    @Slot()
    def _on_tick(self) -> None:
        if self._session is None:
            return
        dt = self._timer.interval() / 1000.0
        self._current_time_s += dt * self._playback_speed
        if self._current_time_s > self._session.total_duration_s:
            self._current_time_s = 0.0
        # Synchronize slider
        frac = self._current_time_s / self._session.total_duration_s
        # Debug logging for playback progression
        print(
            f"[MainWindow] Tick: t={self._current_time_s:.2f}s "
            f"(frac={frac:.3f}, speed={self._playback_speed}x)"
        )
        self.time_slider.blockSignals(True)
        self.time_slider.setValue(int(frac * 10_000))
        self.time_slider.blockSignals(False)
        self._update_view()

    # ------------------------------------------------------------------
    # Sidebar callbacks
    # ------------------------------------------------------------------

    @Slot(str)
    def _on_driver_selected(self, code: str) -> None:
        self.sidebar.set_selected_driver(code)

    @Slot(dict)
    def _on_toggles_changed(self, toggles: Dict) -> None:
        # Currently only racing line toggle is used directly by track widget;
        # other toggles are kept for extensibility.
        self._update_view(toggles_overrides=toggles)

    # ------------------------------------------------------------------
    # Core view update
    # ------------------------------------------------------------------

    def _update_view(self, toggles_overrides: Optional[Dict] = None) -> None:
        if self._session is None:
            return

        self.time_label.setText(f"{self._current_time_s:.1f} s")

        # Use the latest toggles from sidebar unless overridden
        toggles = {
            "show_speed": self.sidebar.toggles_panel.show_speed_cb.isChecked(),
            "show_throttle": self.sidebar.toggles_panel.show_throttle_cb.isChecked(),
            "show_brake": self.sidebar.toggles_panel.show_brake_cb.isChecked(),
            "show_tyre": self.sidebar.toggles_panel.show_tyre_cb.isChecked(),
            "show_lap_overlay": self.sidebar.toggles_panel.show_lap_overlay_cb.isChecked(),
            "show_racing_line": self.sidebar.toggles_panel.show_racing_line_cb.isChecked(),
        }
        if toggles_overrides:
            toggles.update(toggles_overrides)

        print(
            f"[MainWindow] Updating view at t={self._current_time_s:.2f}s "
            f"with toggles={toggles}"
        )

        self.track_widget.update_time(self._current_time_s, toggles=toggles)
        snaps = self._session.snapshots_at(self._current_time_s)
        print(f"[MainWindow] Snapshots at t={self._current_time_s:.2f}s: {len(snaps)} cars")
        self.sidebar.update_snapshot(snaps)


