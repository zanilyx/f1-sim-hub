"""
Sidebar widgets: driver list, telemetry info, and display toggles.
"""

from __future__ import annotations

from typing import Dict, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QFormLayout,
    QGroupBox,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..data.race_data import DriverSnapshot, SessionModel
from ..utils.colors import team_color, to_qcolor, tyre_compound_color


class CarListWidget(QListWidget):
    """List of cars (drivers) with team colors and selection."""

    driverSelected = Signal(str)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        # Use the QListWidget selection mode enum
        from PySide6.QtWidgets import QListWidget as _QListWidget

        self.setSelectionMode(_QListWidget.SingleSelection)
        self.itemSelectionChanged.connect(self._emit_selection)

    def populate(self, session: Optional[SessionModel]) -> None:
        self.clear()
        if session is None:
            return

        for code in session.driver_codes():
            driver = session.drivers[code].info
            item = QListWidgetItem(f"{driver.driver_code} – {driver.driver_name}")
            color = to_qcolor(team_color(driver.team_name))
            item.setForeground(color)
            item.setData(Qt.UserRole, driver.driver_code)
            self.addItem(item)

    def _emit_selection(self) -> None:
        items = self.selectedItems()
        if not items:
            return
        code = items[0].data(Qt.UserRole)
        if code:
            self.driverSelected.emit(code)


class TelemetryInfoPanel(QGroupBox):
    """Displays detailed telemetry information for the selected driver."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__("Car Telemetry", parent)

        self._driver_label = QLabel("-")
        self._team_label = QLabel("-")
        self._lap_label = QLabel("-")
        self._speed_label = QLabel("-")
        self._throttle_label = QLabel("-")
        self._brake_label = QLabel("-")
        self._gear_label = QLabel("-")
        self._tyre_label = QLabel("-")
        self._last_lap_label = QLabel("-")
        self._s1_label = QLabel("-")
        self._s2_label = QLabel("-")
        self._s3_label = QLabel("-")
        self._gap_label = QLabel("-")

        for lbl in [
            self._driver_label,
            self._team_label,
        ]:
            font = lbl.font()
            font.setBold(True)
            lbl.setFont(font)

        layout = QFormLayout(self)
        layout.addRow(QLabel("<b>Driver</b>:"), self._driver_label)
        layout.addRow(QLabel("<b>Team</b>:"), self._team_label)
        layout.addRow(QLabel("<b>Lap</b>:"), self._lap_label)
        layout.addRow(QLabel("<b>Speed</b>:"), self._speed_label)
        layout.addRow(QLabel("<b>Throttle</b>:"), self._throttle_label)
        layout.addRow(QLabel("<b>Brake</b>:"), self._brake_label)
        layout.addRow(QLabel("<b>Gear</b>:"), self._gear_label)
        layout.addRow(QLabel("<b>Tyre</b>:"), self._tyre_label)
        layout.addRow(QLabel("<b>Last Lap</b>:"), self._last_lap_label)
        layout.addRow(QLabel("<b>Sector 1</b>:"), self._s1_label)
        layout.addRow(QLabel("<b>Sector 2</b>:"), self._s2_label)
        layout.addRow(QLabel("<b>Sector 3</b>:"), self._s3_label)
        layout.addRow(QLabel("<b>Gap Ahead</b>:"), self._gap_label)

        self._session: Optional[SessionModel] = None
        self._selected_code: Optional[str] = None

    def set_session(self, session: Optional[SessionModel]) -> None:
        self._session = session
        self._selected_code = None
        self.clear()

    def clear(self) -> None:
        self._driver_label.setText("-")
        self._team_label.setText("-")
        self._lap_label.setText("-")
        self._speed_label.setText("-")
        self._throttle_label.setText("-")
        self._brake_label.setText("-")
        self._gear_label.setText("-")
        self._tyre_label.setText("-")
        self._last_lap_label.setText("-")
        self._s1_label.setText("-")
        self._s2_label.setText("-")
        self._s3_label.setText("-")
        self._gap_label.setText("-")

    def set_selected_driver(self, code: Optional[str]) -> None:
        self._selected_code = code
        if self._session is None or code is None:
            self.clear()
            return
        info = self._session.drivers.get(code)
        if info is None:
            self.clear()
            return
        self._driver_label.setText(f"{info.info.driver_name} ({info.info.driver_code})")
        self._team_label.setText(info.info.team_name)

    def update_snapshot(self, snapshot: Optional[DriverSnapshot]) -> None:
        """Update telemetry labels from a fresh snapshot."""
        if snapshot is None:
            return

        def fmt(v, unit=""):
            if v is None:
                return "-"
            if isinstance(v, float):
                return f"{v:.1f}{unit}"
            return f"{v}{unit}"

        self._lap_label.setText(str(snapshot.lap_number or "-"))
        self._speed_label.setText(fmt(snapshot.speed, " km/h"))
        self._throttle_label.setText(fmt(snapshot.throttle, " %"))
        self._brake_label.setText(fmt(snapshot.brake, " %"))
        self._gear_label.setText(str(snapshot.gear or "-"))

        tyre_text = snapshot.tyre_compound or "-"
        if snapshot.tyre_age_laps is not None:
            tyre_text += f" ({snapshot.tyre_age_laps} laps old)"
        self._tyre_label.setText(tyre_text)

        if snapshot.gap_to_leader is not None:
            self._gap_label.setText(f"+{snapshot.gap_to_leader:.3f} s" if snapshot.gap_to_leader > 0 else "Leader")
        else:
            self._gap_label.setText("-")

        # Last lap and sector times from SessionModel
        if self._session and self._selected_code:
            timeline = self._session.drivers.get(self._selected_code)
            if timeline and snapshot.lap_number in timeline.laps:
                lap = timeline.laps[snapshot.lap_number]
                self._last_lap_label.setText(
                    f"{lap.lap_time_s:.3f} s" if lap.lap_time_s is not None else "-"
                )
                self._s1_label.setText(
                    f"{lap.sector1_s:.3f} s" if lap.sector1_s is not None else "-"
                )
                self._s2_label.setText(
                    f"{lap.sector2_s:.3f} s" if lap.sector2_s is not None else "-"
                )
                self._s3_label.setText(
                    f"{lap.sector3_s:.3f} s" if lap.sector3_s is not None else "-"
                )


class DisplayTogglesPanel(QGroupBox):
    """Panel with QCheckBox toggles for various overlays."""

    togglesChanged = Signal(dict)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__("Display Options", parent)

        self.show_speed_cb = QCheckBox("Show speed")
        self.show_throttle_cb = QCheckBox("Show throttle")
        self.show_brake_cb = QCheckBox("Show brake")
        self.show_tyre_cb = QCheckBox("Show tyre compound color")
        self.show_lap_overlay_cb = QCheckBox("Show mini lap time overlay")
        self.show_racing_line_cb = QCheckBox("Show racing line trace")

        layout = QVBoxLayout(self)
        for cb in [
            self.show_speed_cb,
            self.show_throttle_cb,
            self.show_brake_cb,
            self.show_tyre_cb,
            self.show_lap_overlay_cb,
            self.show_racing_line_cb,
        ]:
            cb.setChecked(False)
            cb.stateChanged.connect(self._emit_toggles)
            layout.addWidget(cb)
        layout.addStretch(1)

    def _emit_toggles(self) -> None:
        toggles = {
            "show_speed": self.show_speed_cb.isChecked(),
            "show_throttle": self.show_throttle_cb.isChecked(),
            "show_brake": self.show_brake_cb.isChecked(),
            "show_tyre": self.show_tyre_cb.isChecked(),
            "show_lap_overlay": self.show_lap_overlay_cb.isChecked(),
            "show_racing_line": self.show_racing_line_cb.isChecked(),
        }
        self.togglesChanged.emit(toggles)


class SidebarWidget(QWidget):
    """Composite sidebar with car list, telemetry panel, and toggles."""

    driverSelected = Signal(str)
    togglesChanged = Signal(dict)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)

        layout = QVBoxLayout(self)

        self.car_list = CarListWidget(self)
        self.info_panel = TelemetryInfoPanel(self)
        self.toggles_panel = DisplayTogglesPanel(self)

        layout.addWidget(self.car_list)
        layout.addWidget(self.info_panel)
        layout.addWidget(self.toggles_panel)

        self.setLayout(layout)

        self.car_list.driverSelected.connect(self.driverSelected)
        self.toggles_panel.togglesChanged.connect(self.togglesChanged)

    def set_session(self, session: Optional[SessionModel]) -> None:
        self.car_list.populate(session)
        self.info_panel.set_session(session)

    def set_selected_driver(self, code: Optional[str]) -> None:
        self.info_panel.set_selected_driver(code)
        # Ensure list selection matches, if applicable
        if code is None:
            self.car_list.clearSelection()
            return
        for i in range(self.car_list.count()):
            item = self.car_list.item(i)
            if item.data(Qt.UserRole) == code:
                self.car_list.setCurrentItem(item)
                break

    def update_snapshot(self, snapshots: Dict[str, DriverSnapshot]) -> None:
        """Update telemetry for the currently selected driver."""
        if self.info_panel._selected_code is None:
            return
        snap = snapshots.get(self.info_panel._selected_code)
        if snap:
            self.info_panel.update_snapshot(snap)


