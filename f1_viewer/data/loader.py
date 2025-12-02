"""
FastF1-based data loading utilities.

This module provides a worker object that can be executed in a QThread
to load a session in the background and build a `SessionModel`.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
from PySide6.QtCore import QObject, QThread, Signal, Slot

from .race_data import DriverInfo, SessionModel, build_driver_timeline
from ..utils.math import normalize_xy


try:
    import fastf1  # type: ignore
    from fastf1.core import Session as FastF1Session  # type: ignore
except Exception:  # pragma: no cover - handled at runtime
    fastf1 = None
    FastF1Session = object  # type: ignore[misc,assignment]


SESSION_NAMES = ["FP1", "FP2", "FP3", "Qualifying", "Race"]


def available_years(start: int = 2018) -> List[int]:
    """Return a list of selectable years."""
    import datetime as _dt

    current_year = _dt.datetime.utcnow().year
    return list(range(start, current_year + 1))


def list_events_for_year(year: int) -> List[Tuple[int, str]]:
    """Return list of (round, event_name) for a specific year."""
    if fastf1 is None:
        return []
    schedule = fastf1.get_event_schedule(year, include_testing=False)  # type: ignore[attr-defined]
    events: List[Tuple[int, str]] = []
    for _, row in schedule.iterrows():
        events.append((int(row["RoundNumber"]), str(row["EventName"])))
    return events


@dataclass
class LoadRequest:
    """Parameters describing a session to load."""

    year: int
    event_name: str
    session_name: str


class SessionLoaderWorker(QObject):
    """QObject worker that loads a session in a background thread."""

    finished = Signal(object)  # SessionModel | None
    error = Signal(str)

    def __init__(self, request: LoadRequest, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self._request = request

    @Slot()
    def run(self) -> None:
        """Execute the loading process."""
        if fastf1 is None:
            self.error.emit("fastf1 is not installed.")
            self.finished.emit(None)
            return

        try:
            session: FastF1Session = fastf1.get_session(
                self._request.year, self._request.event_name, self._request.session_name
            )
            session.load()
        except Exception as exc:  # pragma: no cover - runtime behavior
            self.error.emit(f"Failed to load session: {exc}")
            self.finished.emit(None)
            return

        try:
            model = self._build_model(session)
        except Exception as exc:  # pragma: no cover - runtime behavior
            self.error.emit(f"Failed to build session model: {exc}")
            self.finished.emit(None)
            return

        self.finished.emit(model)

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _build_model(self, session: "FastF1Session") -> SessionModel:
        """Convert a FastF1 session to a SessionModel."""
        print("[Loader] Building session model...")
        laps = session.laps.pick_track_status("1")  # green track only for cleaner data

        drivers: Dict[str, "DriverTimeline"] = {}

        # Build a generic track map from all telemetry combined
        all_x: List[float] = []
        all_y: List[float] = []

        print(f"[Loader] Session drivers reported by FastF1: {list(session.drivers)}")

        for driver in session.drivers:
            # FastF1 3.7+ deprecates pick_driver in favor of pick_drivers
            drv_laps = laps.pick_drivers(driver)
            if drv_laps.empty:
                print(f"[Loader] No laps for driver {driver}, skipping")
                continue

            drv_tel = session.laps.pick_drivers(driver).get_car_data().add_distance()
            print(f"[Loader] Telemetry rows for driver {driver}: {len(drv_tel)}")
            # Enrich telemetry with position. Depending on FastF1 version,
            # `session.pos_data` may be a DataFrame or a mapping of driver
            # numbers to DataFrames.
            try:
                pos_all = getattr(session, "pos_data", None)
            except Exception:
                pos_all = None

            pos_tel = None
            if isinstance(pos_all, pd.DataFrame):
                # Newer API: single DataFrame with DriverNumber column
                pos_tel = pos_all[pos_all["DriverNumber"] == driver]
            elif isinstance(pos_all, dict):
                # Fallback: mapping of driver numbers to DataFrames.
                # Avoid using `or` because Telemetry/DataFrame truth
                # values are ambiguous; check keys explicitly.
                if driver in pos_all:
                    pos_tel = pos_all[driver]
                elif str(driver) in pos_all:
                    pos_tel = pos_all[str(driver)]

            if isinstance(pos_tel, pd.DataFrame) and not pos_tel.empty:
                # Guard against null SessionTime values or other issues that can
                # break merge_asof. If merging fails, we fall back to telemetry
                # without X/Y for this driver.
                try:
                    left = (
                        drv_tel.dropna(subset=["SessionTime"])
                        .sort_values("SessionTime")
                    )
                    right = (
                        pos_tel.dropna(subset=["SessionTime"])[
                            ["SessionTime", "X", "Y"]
                        ]
                        .sort_values("SessionTime")
                    )
                    if not left.empty and not right.empty:
                        merged = pd.merge_asof(
                            left,
                            right,
                            on="SessionTime",
                        )
                        drv_tel = merged
                except Exception as exc:
                    # Best-effort merge; leave drv_tel as-is if anything goes wrong.
                    print(f"[Loader] Position merge failed for driver {driver}: {exc}")

            x_vals = drv_tel.get("X", pd.Series(dtype=float)).dropna().tolist()
            y_vals = drv_tel.get("Y", pd.Series(dtype=float)).dropna().tolist()
            all_x.extend(x_vals)
            all_y.extend(y_vals)
            print(
                f"[Loader] Driver {driver}: collected {len(x_vals)} X/Y samples "
                f"(total track samples so far: {len(all_x)})"
            )

            drv_info = DriverInfo(
                driver_code=str(session.get_driver(driver)["Abbreviation"]),
                driver_name=str(session.get_driver(driver)["FullName"]),
                team_name=str(session.get_driver(driver)["TeamName"]),
                car_number=str(driver),
            )

            timeline = build_driver_timeline(drv_laps, drv_tel, drv_info)
            if timeline.times_s.size:
                drivers[drv_info.driver_code] = timeline
                print(
                    f"[Loader] Built timeline for {drv_info.driver_code} "
                    f"with {timeline.times_s.size} samples, "
                    f"time range [{timeline.times_s.min():.2f}, {timeline.times_s.max():.2f}] s"
                )

        if not drivers:
            raise RuntimeError("No driver timelines could be constructed.")

        # Track polyline from normalized X/Y
        if all_x and all_y:
            track_x, track_y = normalize_xy(all_x, all_y)
        else:
            track_x = np.array([], dtype=float)
            track_y = np.array([], dtype=float)
        print(
            f"[Loader] Track samples: {len(all_x)} -> normalized points: "
            f"{track_x.size if hasattr(track_x, 'size') else 0}"
        )

        # Determine session duration as maximum telemetry time
        max_time = max(timeline.times_s.max() for timeline in drivers.values())
        print(f"[Loader] Session duration (max telemetry time): {max_time:.2f} s")

        # FastF1 3.7+ may not expose `session.year` directly; derive it
        # from the associated event where possible.
        try:
            year = int(getattr(session, "year"))
        except Exception:
            try:
                # Newer API: event has an EventDate or Year field
                if hasattr(session, "event") and "EventDate" in session.event:
                    year = int(session.event["EventDate"].year)
                elif hasattr(session, "event") and "Year" in session.event:
                    year = int(session.event["Year"])
                else:
                    year = 0
            except Exception:
                year = 0

        event_name = ""
        try:
            if hasattr(session, "event") and "EventName" in session.event:
                event_name = str(session.event["EventName"])
            else:
                event_name = str(getattr(session, "event", ""))
        except Exception:
            event_name = ""

        session_name = ""
        try:
            session_name = str(getattr(session, "name", ""))
        except Exception:
            session_name = ""

        model = SessionModel(
            year=year,
            event_name=event_name,
            session_name=session_name,
            total_duration_s=float(max_time),
            drivers=drivers,
            track_x=track_x,
            track_y=track_y,
        )
        print(
            f"[Loader] SessionModel built: year={year}, event='{event_name}', "
            f"session='{session_name}', drivers={len(drivers)}"
        )
        return model


class SessionLoaderController(QObject):
    """High-level helper that manages a worker thread for session loading."""

    session_loaded = Signal(object)  # SessionModel | None
    error = Signal(str)
    started = Signal()
    finished = Signal()

    def __init__(self, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self._thread: Optional[QThread] = None
        self._worker: Optional[SessionLoaderWorker] = None

    def is_busy(self) -> bool:
        return self._thread is not None

    def load(self, request: LoadRequest) -> None:
        """Start loading the given request in a fresh worker thread."""
        if self._thread is not None:
            return  # ignore if a load is already in progress

        self._thread = QThread(self)
        self._worker = SessionLoaderWorker(request)
        self._worker.moveToThread(self._thread)

        # Wiring: worker does the job, controller handles results,
        # thread is only shut down after worker has finished.
        self._thread.started.connect(self._worker.run)
        self._worker.finished.connect(self._handle_finished)
        self._worker.error.connect(self._handle_error)
        self._thread.finished.connect(self._on_thread_finished)

        self.started.emit()
        self._thread.start()

    def shutdown(self) -> None:
        """Gracefully stop any running worker thread.

        This is used on application shutdown to avoid Qt warnings about
        threads being destroyed while still running.
        """
        if self._thread is None:
            return

        try:
            # First, request a clean quit and wait a bit.
            self._thread.quit()
            if not self._thread.wait(5000):
                # If the worker is still running (e.g. blocking I/O),
                # force-terminate as a last resort to prevent the
                # "QThread: Destroyed while thread is still running"
                # warning on application shutdown.
                self._thread.terminate()
                self._thread.wait(2000)
        except Exception:
            # Best-effort; ignore if already finished
            pass
        finally:
            self._thread = None
            self._worker = None

    @Slot(object)
    def _handle_finished(self, model: Optional[SessionModel]) -> None:
        """Handle worker completion; called in the worker thread context."""
        self.session_loaded.emit(model)
        self.finished.emit()
        # The worker has finished its job; schedule deletion and request
        # the thread to quit. We only clear the thread reference once
        # the QThread has fully finished (see _on_thread_finished).
        if self._worker is not None:
            self._worker.deleteLater()
        if self._thread is not None:
            self._thread.quit()

    @Slot()
    def _on_thread_finished(self) -> None:
        """Cleanup after the QThread has fully stopped."""
        if self._thread is not None:
            self._thread.deleteLater()
        self._thread = None
        self._worker = None

    @Slot(str)
    def _handle_error(self, message: str) -> None:
        self.error.emit(message)


