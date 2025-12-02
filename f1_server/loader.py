"""
Session loading and preprocessing for the telemetry WebSocket server.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List

import numpy as np
import pandas as pd

from .model import DriverTimeline, SessionTimeline


try:
    import fastf1  # type: ignore
except Exception:  # pragma: no cover - runtime behavior
    fastf1 = None


SESSION_NAMES = ["FP1", "FP2", "FP3", "Qualifying", "Race"]


def list_years(start: int = 2018) -> List[int]:
    import datetime as _dt

    now = _dt.datetime.utcnow().year
    return list(range(start, now + 1))


def list_events(year: int) -> List[str]:
    if fastf1 is None:
        return []
    schedule = fastf1.get_event_schedule(year, include_testing=False)  # type: ignore[attr-defined]
    return [str(ev["EventName"]) for _, ev in schedule.iterrows()]


def load_session_timeline(year: int, event: str, session_name: str) -> SessionTimeline:
    """Load a FastF1 session and build a precomputed timeline."""
    if fastf1 is None:
        raise RuntimeError("fastf1 is not installed")

    print(f"[ServerLoader] Loading session {year} {event} {session_name}")
    session = fastf1.get_session(year, event, session_name)  # type: ignore[attr-defined]
    session.load()

    laps = session.laps.pick_track_status("1")

    drivers: Dict[str, DriverTimeline] = {}

    for driver in session.drivers:
        drv_laps = laps.pick_drivers(driver)
        if drv_laps.empty:
            continue

        tel = session.laps.pick_drivers(driver).get_car_data().add_distance()
        
        # Ensure LapNumber is in telemetry - merge from laps if needed
        if "LapNumber" not in tel.columns or tel["LapNumber"].isna().all():
            try:
                # Merge lap numbers from laps DataFrame based on SessionTime
                if not drv_laps.empty and "LapStartTime" in drv_laps.columns:
                    lap_starts = drv_laps[["LapNumber", "LapStartTime"]].copy()
                    lap_starts = lap_starts.sort_values("LapStartTime")
                    
                    if not tel.empty and "SessionTime" in tel.columns:
                        tel = tel.sort_values("SessionTime")
                        # Use merge_asof to assign lap numbers based on SessionTime
                        lap_starts["SessionTime"] = lap_starts["LapStartTime"]
                        tel = pd.merge_asof(
                            tel,
                            lap_starts[["SessionTime", "LapNumber"]],
                            on="SessionTime",
                            direction="backward"
                        )
                        # Fill any remaining NaN with 0
                        tel["LapNumber"] = tel["LapNumber"].fillna(0)
            except Exception as exc:
                print(f"[ServerLoader] Failed to merge lap numbers for driver {driver}: {exc}")
                # Fallback: create default lap numbers
                if "LapNumber" not in tel.columns:
                    tel["LapNumber"] = 0

        # Attach session time and position
        try:
            pos_all = getattr(session, "pos_data", None)
        except Exception:
            pos_all = None

        pos_tel = None
        if isinstance(pos_all, pd.DataFrame):
            pos_tel = pos_all[pos_all["DriverNumber"] == driver]
        elif isinstance(pos_all, dict):
            if driver in pos_all:
                pos_tel = pos_all[driver]
            elif str(driver) in pos_all:
                pos_tel = pos_all[str(driver)]

        if isinstance(pos_tel, pd.DataFrame) and not pos_tel.empty:
            try:
                left = (
                    tel.dropna(subset=["SessionTime"])
                    .sort_values("SessionTime")
                )
                right = (
                    pos_tel.dropna(subset=["SessionTime"])[
                        ["SessionTime", "X", "Y"]
                    ]
                    .sort_values("SessionTime")
                )
                if not left.empty and not right.empty:
                    tel = pd.merge_asof(
                        left,
                        right,
                        on="SessionTime",
                    )
            except Exception as exc:
                print(f"[ServerLoader] Position merge failed for driver {driver}: {exc}")

        # Convert to arrays
        t_s = tel["SessionTime"].dt.total_seconds().to_numpy(dtype=float)
        x = tel.get("X", pd.Series(index=tel.index, dtype=float)).to_numpy(dtype=float)
        y = tel.get("Y", pd.Series(index=tel.index, dtype=float)).to_numpy(dtype=float)
        speed = tel.get("Speed", pd.Series(index=tel.index, dtype=float)).to_numpy(dtype=float)
        throttle = tel.get("Throttle", pd.Series(index=tel.index, dtype=float)).to_numpy(dtype=float)
        brake = tel.get("Brake", pd.Series(index=tel.index, dtype=float)).to_numpy(dtype=float)
        gear = tel.get("nGear", pd.Series(index=tel.index, dtype=float)).to_numpy(dtype=float)
        
        # Get lap numbers - check if column exists
        if "LapNumber" in tel.columns:
            lap_numbers = tel["LapNumber"].fillna(0).to_numpy(dtype=float)
        else:
            # Fallback: create lap numbers based on lap start times
            print(f"[ServerLoader] Warning: LapNumber not in telemetry for driver {driver}, estimating from lap starts")
            lap_numbers = np.zeros(len(t_s), dtype=float)
            if not drv_laps.empty and "LapStartTime" in drv_laps.columns:
                for _, lap_row in drv_laps.iterrows():
                    lap_num = int(lap_row.get("LapNumber", 0) or 0)
                    if lap_num > 0:
                        lap_start = lap_row["LapStartTime"]
                        if pd.notna(lap_start):
                            lap_start_s = lap_start.total_seconds()
                            # Assign this lap number to all telemetry samples after this lap start
                            mask = t_s >= lap_start_s
                            lap_numbers[mask] = float(lap_num)
        
        # Simple compound list per lap
        compounds: List[str] = []
        if "Compound" in drv_laps.columns:
            compounds = [str(c) for c in drv_laps["Compound"].fillna("").tolist()]

        # Extract lap times and sector times, including lap start times
        laps_dict: Dict[int, Dict[str, float]] = {}
        for _, lap_row in drv_laps.iterrows():
            lap_num = int(lap_row.get("LapNumber", 0) or 0)
            if lap_num <= 0:
                continue
            
            lap_data: Dict[str, float] = {}
            
            # Lap start time (in session time, seconds)
            if pd.notna(lap_row.get("LapStartTime")):
                lap_data["lap_start_time_s"] = float(lap_row["LapStartTime"].total_seconds())
            else:
                # Fallback: estimate from first telemetry sample for this lap
                lap_mask = lap_numbers == lap_num
                if lap_mask.any():
                    first_idx = int(np.argmax(lap_mask))
                    lap_data["lap_start_time_s"] = float(t_s[first_idx])
                else:
                    lap_data["lap_start_time_s"] = 0.0
            
            # Lap time
            if pd.notna(lap_row.get("LapTime")):
                lap_data["lap_time_s"] = float(lap_row["LapTime"].total_seconds())
            else:
                lap_data["lap_time_s"] = 0.0
            
            # Sector times
            if pd.notna(lap_row.get("Sector1Time")):
                lap_data["sector1_s"] = float(lap_row["Sector1Time"].total_seconds())
            else:
                lap_data["sector1_s"] = 0.0
                
            if pd.notna(lap_row.get("Sector2Time")):
                lap_data["sector2_s"] = float(lap_row["Sector2Time"].total_seconds())
            else:
                lap_data["sector2_s"] = 0.0
                
            if pd.notna(lap_row.get("Sector3Time")):
                lap_data["sector3_s"] = float(lap_row["Sector3Time"].total_seconds())
            else:
                lap_data["sector3_s"] = 0.0
            
            laps_dict[lap_num] = lap_data

        # Debug: print lap number range (after laps_dict is populated)
        if lap_numbers.size > 0:
            unique_laps = np.unique(lap_numbers[lap_numbers > 0])
            print(f"[ServerLoader] Driver {driver}: lap numbers range {unique_laps.min() if len(unique_laps) > 0 else 0} to {unique_laps.max() if len(unique_laps) > 0 else 0}, total laps in dict: {len(laps_dict)}")

        code = str(session.get_driver(driver)["Abbreviation"])

        if t_s.size == 0:
            continue

        tl = DriverTimeline(
            code=code,
            times_s=t_s,
            x=x,
            y=y,
            speed=speed,
            throttle=throttle,
            brake=brake,
            gear=gear,
            compounds=compounds,
            lap_numbers=lap_numbers,
            laps=laps_dict,
        )
        drivers[code] = tl

    if not drivers:
        raise RuntimeError("No drivers with telemetry data")

    # Build track polyline primarily from a single "perfect" lap using
    # FastF1's per-lap position data, which tends to give a cleaner circuit
    # layout than stitching together all telemetry samples.
    try:
        fastest_lap = session.laps.pick_fastest()  # type: ignore[attr-defined]
        pos = fastest_lap.get_pos_data()  # type: ignore[attr-defined]
        x_arr = pos["X"].dropna().to_numpy(dtype=float)
        y_arr = pos["Y"].dropna().to_numpy(dtype=float)
    except Exception:
        # Fallback: use one reference driver's timeline if fastest lap or
        # position data are not available.
        ref_tl = next(iter(drivers.values()))
        x_arr = np.asarray(ref_tl.x, dtype=float)
        y_arr = np.asarray(ref_tl.y, dtype=float)

    # Normalize track and driver positions to 0..1 for easier client rendering
    if x_arr.size and y_arr.size:
        min_x, max_x = float(x_arr.min()), float(x_arr.max())
        min_y, max_y = float(y_arr.min()), float(y_arr.max())
        width = max_x - min_x or 1.0
        height = max_y - min_y or 1.0
        track_x = (x_arr - min_x) / width
        track_y = (y_arr - min_y) / height

        # Also normalize each driver's x/y arrays in-place so the client
        # can treat them as normalized coordinates.
        for tl in drivers.values():
            tl.x = (tl.x - min_x) / width
            tl.y = (tl.y - min_y) / height
    else:
        track_x = np.array([], dtype=float)
        track_y = np.array([], dtype=float)

    duration = max(tl.times_s.max() for tl in drivers.values())

    # Session metadata
    try:
        year_val = int(getattr(session, "year"))
    except Exception:
        year_val = year

    try:
        ev_name = str(session.event["EventName"])
    except Exception:
        ev_name = event

    return SessionTimeline(
        year=year_val,
        event=ev_name,
        session_name=session_name,
        duration_s=float(duration),
        drivers=drivers,
        track_x=track_x,
        track_y=track_y,
    )


