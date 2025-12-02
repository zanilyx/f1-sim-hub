"""
Data model abstractions for F1 sessions and telemetry.

These classes sit on top of FastF1 objects and provide a simplified,
UI-friendly interface for the rest of the application.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional

import numpy as np
import pandas as pd


@dataclass
class DriverSnapshot:
    """Snapshot of a driver's state at a point in time."""

    time_s: float
    x: float
    y: float
    speed: Optional[float] = None
    throttle: Optional[float] = None
    brake: Optional[float] = None
    gear: Optional[int] = None
    lap_number: Optional[int] = None
    tyre_compound: Optional[str] = None
    tyre_age_laps: Optional[int] = None
    gap_to_leader: Optional[float] = None


@dataclass
class DriverInfo:
    """Static info about a driver in a session."""

    driver_code: str
    driver_name: str
    team_name: str
    car_number: str


@dataclass
class LapInfo:
    """Summary of a single lap."""

    lap_number: int
    lap_time_s: Optional[float]
    sector1_s: Optional[float]
    sector2_s: Optional[float]
    sector3_s: Optional[float]


@dataclass
class DriverTimeline:
    """Full per-driver timeline of position and telemetry."""

    info: DriverInfo
    # Times in seconds (float) for quick lookup
    times_s: np.ndarray
    x: np.ndarray
    y: np.ndarray
    speed: np.ndarray
    throttle: np.ndarray
    brake: np.ndarray
    gear: np.ndarray
    lap_numbers: np.ndarray
    tyre_compounds: List[str]
    tyre_ages: np.ndarray
    laps: Dict[int, LapInfo] = field(default_factory=dict)

    def snapshot_at(self, time_s: float) -> Optional[DriverSnapshot]:
        """Return the driver's state at a given session time (seconds).

        Uses nearest-neighbour lookup for now; this is fast and good
        enough for smooth animation at 30–60 FPS.
        """
        if self.times_s.size == 0:
            return None

        idx = int(np.searchsorted(self.times_s, time_s, side="right") - 1)
        if idx < 0:
            idx = 0
        if idx >= self.times_s.size:
            idx = self.times_s.size - 1

        comp_idx = min(idx, len(self.tyre_compounds) - 1) if self.tyre_compounds else 0

        # Gap to leader is filled by the enclosing session object
        return DriverSnapshot(
            time_s=float(self.times_s[idx]),
            x=float(self.x[idx]),
            y=float(self.y[idx]),
            speed=float(self.speed[idx]) if not np.isnan(self.speed[idx]) else None,
            throttle=float(self.throttle[idx]) if not np.isnan(self.throttle[idx]) else None,
            brake=float(self.brake[idx]) if not np.isnan(self.brake[idx]) else None,
            gear=int(self.gear[idx]) if not np.isnan(self.gear[idx]) else None,
            lap_number=int(self.lap_numbers[idx]) if not np.isnan(self.lap_numbers[idx]) else None,
            tyre_compound=self.tyre_compounds[comp_idx] if self.tyre_compounds else None,
            tyre_age_laps=int(self.tyre_ages[idx]) if not np.isnan(self.tyre_ages[idx]) else None,
            gap_to_leader=None,
        )


@dataclass
class SessionModel:
    """UI-friendly representation of a FastF1 session."""

    year: int
    event_name: str
    session_name: str
    total_duration_s: float
    drivers: Dict[str, DriverTimeline]  # keyed by driver code
    track_x: np.ndarray
    track_y: np.ndarray

    def driver_codes(self) -> List[str]:
        """Return driver codes in a consistent display order."""
        return sorted(self.drivers.keys())

    def snapshots_at(self, time_s: float) -> Dict[str, DriverSnapshot]:
        """Return snapshots for all drivers at a given time and compute gaps."""
        snaps: Dict[str, DriverSnapshot] = {}
        for code, timeline in self.drivers.items():
            snap = timeline.snapshot_at(time_s)
            if snap is not None:
                snaps[code] = snap

        if not snaps:
            # Debug: useful to see when no cars are being shown
            print(f"[SessionModel] No snapshots at t={time_s:.2f}s")
            return snaps

        # Compute gaps to leader based on distance from start/first timestamp
        # Simpler: use time_s of each snapshot and subtract minimum
        times = {code: s.time_s for code, s in snaps.items()}
        min_time = min(times.values())
        for code, snap in snaps.items():
            snap.gap_to_leader = snap.time_s - min_time
        return snaps


def build_driver_timeline(
    laps: "pd.DataFrame",  # FastF1 laps dataframe
    tel: "pd.DataFrame",  # telemetry dataframe for that driver
    info: DriverInfo,
) -> DriverTimeline:
    """Construct a `DriverTimeline` from FastF1 lap and telemetry data."""
    if tel.empty:
        # Return an empty timeline
        return DriverTimeline(
            info=info,
            times_s=np.array([], dtype=float),
            x=np.array([], dtype=float),
            y=np.array([], dtype=float),
            speed=np.array([], dtype=float),
            throttle=np.array([], dtype=float),
            brake=np.array([], dtype=float),
            gear=np.array([], dtype=float),
            lap_numbers=np.array([], dtype=float),
            tyre_compounds=[],
            tyre_ages=np.array([], dtype=float),
            laps={},
        )

    # Telemetry times in seconds since session start
    t_s = tel["SessionTime"].dt.total_seconds().to_numpy(dtype=float)
    x = tel["X"].to_numpy(dtype=float)
    y = tel["Y"].to_numpy(dtype=float)
    speed = tel.get("Speed", pd.Series(index=tel.index, dtype=float)).to_numpy(dtype=float)
    throttle = tel.get("Throttle", pd.Series(index=tel.index, dtype=float)).to_numpy(dtype=float)
    brake = tel.get("Brake", pd.Series(index=tel.index, dtype=float)).to_numpy(dtype=float)
    gear = tel.get("nGear", pd.Series(index=tel.index, dtype=float)).to_numpy(dtype=float)
    lap_numbers = tel.get("LapNumber", pd.Series(index=tel.index, dtype=float)).to_numpy(dtype=float)

    compounds: List[str] = []
    tyre_ages = np.zeros_like(t_s, dtype=float)
    if "Compound" in laps.columns:
        compounds = [str(c) for c in laps["Compound"].fillna("").tolist()]
    if "TyreLife" in laps.columns:
        # Map lap-based tyre life to telemetry indices using merge-asof.
        # Guard against null merge keys which can cause pandas errors.
        try:
            tmp = pd.DataFrame(
                {"SessionTime": tel["SessionTime"], "LapNumber": lap_numbers}
            )
            left = tmp.dropna(subset=["LapNumber"]).sort_values("LapNumber")
            right = (
                laps[["LapNumber", "TyreLife"]]
                .dropna(subset=["LapNumber"])
                .sort_values("LapNumber")
            )
            if not left.empty and not right.empty:
                life = (
                    pd.merge_asof(left, right, on="LapNumber")
                    .set_index(left.index)["TyreLife"]
                    .fillna(0.0)
                )
                tyre_ages = life.to_numpy(dtype=float)
        except Exception:
            # Best-effort; keep default zero tyre ages if anything goes wrong.
            pass

    lap_map: Dict[int, LapInfo] = {}
    for _, row in laps.iterrows():
        lap_num = int(row.get("LapNumber", 0) or 0)
        if lap_num <= 0:
            continue
        lap_time_s = row["LapTime"].total_seconds() if pd.notna(row.get("LapTime")) else None
        sector1_s = (
            row["Sector1Time"].total_seconds() if pd.notna(row.get("Sector1Time")) else None
        )
        sector2_s = (
            row["Sector2Time"].total_seconds() if pd.notna(row.get("Sector2Time")) else None
        )
        sector3_s = (
            row["Sector3Time"].total_seconds() if pd.notna(row.get("Sector3Time")) else None
        )
        lap_map[lap_num] = LapInfo(
            lap_number=lap_num,
            lap_time_s=lap_time_s,
            sector1_s=sector1_s,
            sector2_s=sector2_s,
            sector3_s=sector3_s,
        )

    return DriverTimeline(
        info=info,
        times_s=t_s,
        x=x,
        y=y,
        speed=speed,
        throttle=throttle,
        brake=brake,
        gear=gear,
        lap_numbers=lap_numbers,
        tyre_compounds=compounds,
        tyre_ages=tyre_ages,
        laps=lap_map,
    )


