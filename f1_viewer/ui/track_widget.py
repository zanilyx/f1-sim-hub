"""
TrackWidget: Matplotlib-based 2D visualization of track and cars.
"""

from __future__ import annotations

from typing import Dict, Optional

import matplotlib.pyplot as plt
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg as FigureCanvas
from matplotlib.figure import Figure
from PySide6.QtCore import QPointF, Qt, Signal
from PySide6.QtGui import QMouseEvent, QWheelEvent
from PySide6.QtWidgets import QSizePolicy, QWidget, QVBoxLayout

from ..data.race_data import DriverSnapshot, SessionModel
from ..utils.colors import rgba_to_mpl, team_color, tyre_compound_color


class TrackCanvas(FigureCanvas):
    """Matplotlib canvas embedded in a QWidget."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        self.fig: Figure = Figure(figsize=(5, 4), dpi=100)
        super().__init__(self.fig)
        self.setParent(parent)

        self.ax = self.fig.add_subplot(111)
        self.ax.set_aspect("equal", adjustable="datalim")
        self.ax.axis("off")

        self._track_line = None
        self._car_artists: Dict[str, any] = {}
        self._racing_line_artists: Dict[str, any] = {}
        self._text_artists: Dict[str, any] = {}

    # ------------------------------------------------------------------
    # Drawing API
    # ------------------------------------------------------------------

    def clear_all(self) -> None:
        self.ax.cla()
        self.ax.set_aspect("equal", adjustable="datalim")
        self.ax.axis("off")
        self._track_line = None
        self._car_artists.clear()
        self._racing_line_artists.clear()
        self._text_artists.clear()
        self.draw_idle()

    def set_track(self, x, y) -> None:
        """Draw the base track polyline."""
        self.clear_all()
        if x is None or y is None or len(x) == 0:
            return
        (self._track_line,) = self.ax.plot(x, y, color="0.6", linewidth=1.5, zorder=1)
        self.ax.set_xlim(min(x) - 0.05, max(x) + 0.05)
        self.ax.set_ylim(min(y) - 0.05, max(y) + 0.05)
        self.draw_idle()

    def update_cars(
        self,
        snapshots: Dict[str, DriverSnapshot],
        session: SessionModel,
        toggles: Dict,
    ) -> None:
        """Update car markers and optional racing line."""
        show_racing_line = toggles.get("show_racing_line", False)
        show_speed = toggles.get("show_speed", False)
        show_throttle = toggles.get("show_throttle", False)
        show_brake = toggles.get("show_brake", False)
        show_lap_overlay = toggles.get("show_lap_overlay", False)

        # Create or update scatter artists for each driver
        for code, snap in snapshots.items():
            timeline = session.drivers.get(code)
            if timeline is None:
                continue
            # Select color: team or tyre compound
            if toggles.get("show_tyre") and snap.tyre_compound:
                color = rgba_to_mpl(tyre_compound_color(snap.tyre_compound))
            else:
                color = rgba_to_mpl(team_color(timeline.info.team_name))
            if code not in self._car_artists:
                artist = self.ax.scatter(
                    [snap.x],
                    [snap.y],
                    s=40,
                    c=[color],
                    edgecolors="black",
                    linewidths=0.6,
                    zorder=3,
                )
                self._car_artists[code] = artist
            else:
                artist = self._car_artists[code]
                artist.set_offsets([[snap.x, snap.y]])
                artist.set_color([color])

            if show_racing_line:
                # Draw polyline for that driver's path
                if code not in self._racing_line_artists:
                    line, = self.ax.plot(
                        timeline.x,
                        timeline.y,
                        color=color,
                        linewidth=0.8,
                        alpha=0.4,
                        zorder=2,
                    )
                    self._racing_line_artists[code] = line
            else:
                if code in self._racing_line_artists:
                    self._racing_line_artists[code].remove()
                    del self._racing_line_artists[code]

            # Text overlays (speed/throttle/brake/lap)
            text_parts = []
            if show_speed and snap.speed is not None:
                text_parts.append(f"{snap.speed:.0f} km/h")
            if show_throttle and snap.throttle is not None:
                text_parts.append(f"T{snap.throttle:.0f}%")
            if show_brake and snap.brake is not None:
                text_parts.append(f"B{snap.brake:.0f}%")

            if show_lap_overlay and snap.lap_number is not None:
                lap = timeline.laps.get(snap.lap_number)
                if lap and lap.lap_time_s is not None:
                    total = lap.lap_time_s
                    m = int(total // 60)
                    s = total % 60
                    text_parts.append(f"{m}:{s:05.2f}")

            if text_parts:
                text = "  ".join(text_parts)
                if code not in self._text_artists:
                    artist = self.ax.text(
                        snap.x,
                        snap.y,
                        text,
                        fontsize=6,
                        color="white",
                        ha="left",
                        va="bottom",
                        zorder=4,
                        bbox=dict(boxstyle="round,pad=0.2", fc="black", ec="none", alpha=0.6),
                    )
                    self._text_artists[code] = artist
                else:
                    artist = self._text_artists[code]
                    artist.set_position((snap.x, snap.y))
                    artist.set_text(text)
            else:
                if code in self._text_artists:
                    self._text_artists[code].remove()
                    del self._text_artists[code]

        self.draw_idle()


class TrackWidget(QWidget):
    """Widget that hosts the track visualization and manages pan/zoom."""

    # Emitted when user clicks near a car; UI may use this to select driver
    carClicked = Signal(str)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        self.canvas = TrackCanvas(self)
        self.canvas.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

        layout.addWidget(self.canvas)

        self._session: Optional[SessionModel] = None
        self._last_snapshots: Dict[str, DriverSnapshot] = {}
        self._panning = False
        self._pan_start: Optional[QPointF] = None
        self._xlim_start = None
        self._ylim_start = None

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def set_session(self, session: Optional[SessionModel]) -> None:
        """Assign the current session to visualize."""
        self._session = session
        self._last_snapshots = {}
        if session is None:
            self.canvas.clear_all()
            return
        self.canvas.set_track(session.track_x, session.track_y)

    def update_time(
        self,
        time_s: float,
        toggles: Dict,
    ) -> None:
        """Update car positions for the given session time."""
        if self._session is None:
            return
        print(f"[TrackWidget] update_time called for t={time_s:.2f}s")
        snaps = self._session.snapshots_at(time_s)
        self._last_snapshots = snaps
        self.canvas.update_cars(snaps, self._session, toggles=toggles)

    # ------------------------------------------------------------------
    # Interaction: pan/zoom
    # ------------------------------------------------------------------

    def wheelEvent(self, event: QWheelEvent) -> None:  # type: ignore[override]
        axis = self.canvas.ax
        if axis is None:
            return
        # Zoom centered on mouse position
        x_lim = list(axis.get_xlim())
        y_lim = list(axis.get_ylim())

        zoom_in = event.angleDelta().y() > 0
        factor = 0.9 if zoom_in else 1.1

        mx = event.position().x()
        my = event.position().y()
        inv = axis.transData.inverted()
        try:
            xdata, ydata = inv.transform((mx, my))
        except Exception:
            xdata = (x_lim[0] + x_lim[1]) / 2
            ydata = (y_lim[0] + y_lim[1]) / 2

        new_width = (x_lim[1] - x_lim[0]) * factor
        new_height = (y_lim[1] - y_lim[0]) * factor

        x_lim[0] = xdata - new_width * 0.5
        x_lim[1] = xdata + new_width * 0.5
        y_lim[0] = ydata - new_height * 0.5
        y_lim[1] = ydata + new_height * 0.5

        axis.set_xlim(x_lim)
        axis.set_ylim(y_lim)
        self.canvas.draw_idle()

    def mousePressEvent(self, event: QMouseEvent) -> None:  # type: ignore[override]
        if event.button() == Qt.LeftButton:
            self._panning = True
            self._pan_start = event.position()
            self._xlim_start = self.canvas.ax.get_xlim()
            self._ylim_start = self.canvas.ax.get_ylim()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # type: ignore[override]
        if self._panning and self._pan_start is not None:
            dx = event.position().x() - self._pan_start.x()
            dy = event.position().y() - self._pan_start.y()
            inv = self.canvas.ax.transData.inverted()
            x0, y0 = inv.transform((0, 0))
            x1, y1 = inv.transform((dx, dy))
            ddx = x1 - x0
            ddy = y1 - y0

            x_min, x_max = self._xlim_start
            y_min, y_max = self._ylim_start

            self.canvas.ax.set_xlim(x_min - ddx, x_max - ddx)
            self.canvas.ax.set_ylim(y_min - ddy, y_max - ddy)
            self.canvas.draw_idle()
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # type: ignore[override]
        if event.button() == Qt.LeftButton:
            self._panning = False
            self._pan_start = None
        super().mouseReleaseEvent(event)


