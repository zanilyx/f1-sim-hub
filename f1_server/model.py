"""
Data model for FastF1-based telemetry exposed over WebSocket.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional

import numpy as np


@dataclass
class DriverSnapshot:
    """Snapshot of a driver's state at a point in time."""

    code: str
    time_s: float
    x: float
    y: float
    speed: float
    throttle: float
    brake: float
    gear: int
    compound: str
    lap_number: int = 0
    sector1_time_s: float = 0.0
    sector2_time_s: float = 0.0
    sector3_time_s: float = 0.0
    lap_time_s: float = 0.0


@dataclass
class DriverTimeline:
    """Precomputed per-driver timeline with time-indexed arrays."""

    code: str
    times_s: np.ndarray
    x: np.ndarray
    y: np.ndarray
    speed: np.ndarray
    throttle: np.ndarray
    brake: np.ndarray
    gear: np.ndarray
    compounds: List[str]
    lap_numbers: np.ndarray
    laps: Dict[int, Dict[str, float]]  # lap_number -> {"lap_time_s", "sector1_s", "sector2_s", "sector3_s", "lap_start_time_s"}

    def snapshot_at(self, t: float) -> Optional[DriverSnapshot]:
        """Get nearest snapshot at time t (seconds)."""
        if self.times_s.size == 0:
            return None

        idx = int(np.searchsorted(self.times_s, t, side="right") - 1)
        idx = max(0, min(idx, self.times_s.size - 1))

        comp_idx = min(idx, len(self.compounds) - 1) if self.compounds else 0
        
        # Get lap number
        lap_num = int(self.lap_numbers[idx]) if self.lap_numbers.size > idx else 0
        current_time = float(self.times_s[idx])
        
        # If lap number is 0 or invalid, try to find the correct lap by looking at previous/next indices
        if lap_num == 0 and idx > 0:
            # Try previous index
            prev_lap = int(self.lap_numbers[idx - 1]) if self.lap_numbers.size > (idx - 1) else 0
            if prev_lap > 0:
                lap_num = prev_lap
        
        # Get lap data for current lap
        lap_data = self.laps.get(lap_num, {})
        
        # If no lap data for this lap number, try to find the closest lap
        if not lap_data and lap_num > 0:
            # Try previous lap
            lap_data = self.laps.get(lap_num - 1, {})
        if not lap_data:
            # Try next lap
            lap_data = self.laps.get(lap_num + 1, {})
        
        # Get lap start time - try current lap first
        if lap_data and lap_data.get("lap_start_time_s", 0.0) > 0.0:
            lap_start_time = lap_data.get("lap_start_time_s")
        else:
            # Current lap data not available, calculate from previous lap
            prev_lap_data = self.laps.get(lap_num - 1, {})
            if prev_lap_data and prev_lap_data.get("lap_start_time_s", 0.0) > 0.0:
                prev_lap_start = prev_lap_data.get("lap_start_time_s")
                prev_lap_time = prev_lap_data.get("lap_time_s", 0.0)
                # Current lap starts when previous lap ends
                lap_start_time = prev_lap_start + prev_lap_time if prev_lap_time > 0 else prev_lap_start
            else:
                # Fallback: estimate from telemetry - find first sample of this lap
                if lap_num > 0:
                    lap_mask = self.lap_numbers == lap_num
                    if lap_mask.any():
                        first_lap_idx = int(np.argmax(lap_mask))
                        lap_start_time = float(self.times_s[first_lap_idx])
                    else:
                        lap_start_time = current_time
                else:
                    lap_start_time = current_time
        
        # Always calculate live times for current position
        # We show live times unless we're clearly past the next lap's start
        next_lap_data = self.laps.get(lap_num + 1, {})
        next_lap_start = next_lap_data.get("lap_start_time_s", current_time + 1000.0) if next_lap_data else current_time + 1000.0
        
        # If we're before the next lap starts, show live times for current lap
        if current_time < next_lap_start:
            # Lap is in progress, calculate live times
            live_lap_time = current_time - lap_start_time
            
            # Use previous lap's sector times to estimate sector boundaries
            prev_lap_data = self.laps.get(lap_num - 1, {})
            if not prev_lap_data:
                # Try current lap if no previous lap
                prev_lap_data = lap_data if lap_data else {}
            
            est_sector1_duration = prev_lap_data.get("sector1_s", 20.0) if prev_lap_data.get("sector1_s", 0.0) > 0 else 20.0
            est_sector2_duration = prev_lap_data.get("sector2_s", 25.0) if prev_lap_data.get("sector2_s", 0.0) > 0 else 25.0
            est_sector3_duration = prev_lap_data.get("sector3_s", 30.0) if prev_lap_data.get("sector3_s", 0.0) > 0 else 30.0
            
            # Calculate sector boundaries
            sector1_end = lap_start_time + est_sector1_duration
            sector2_end = sector1_end + est_sector2_duration
            
            # Calculate live sector times based on current position
            if current_time < sector1_end:
                # In sector 1
                live_sector1 = max(0.0, current_time - lap_start_time)
                live_sector2 = 0.0
                live_sector3 = 0.0
            elif current_time < sector2_end:
                # In sector 2
                live_sector1 = est_sector1_duration  # Show completed sector 1 time
                live_sector2 = max(0.0, current_time - sector1_end)
                live_sector3 = 0.0
            else:
                # In sector 3
                live_sector1 = est_sector1_duration
                live_sector2 = est_sector2_duration
                live_sector3 = max(0.0, current_time - sector2_end)
            
            # Ensure live lap time is valid
            lap_time_s = max(0.0, live_lap_time)
            sector1_s = max(0.0, live_sector1)
            sector2_s = max(0.0, live_sector2)
            sector3_s = max(0.0, live_sector3)
        else:
            # Lap is completed, use stored times
            lap_time_s = completed_lap_time
            sector1_s = lap_data.get("sector1_s", 0.0) if lap_data else 0.0
            sector2_s = lap_data.get("sector2_s", 0.0) if lap_data else 0.0
            sector3_s = lap_data.get("sector3_s", 0.0) if lap_data else 0.0

        return DriverSnapshot(
            code=self.code,
            time_s=float(self.times_s[idx]),
            x=float(self.x[idx]),
            y=float(self.y[idx]),
            speed=float(self.speed[idx]),
            throttle=float(self.throttle[idx]),
            brake=float(self.brake[idx]),
            gear=int(self.gear[idx]),
            compound=self.compounds[comp_idx] if self.compounds else "",
            lap_number=lap_num,
            lap_time_s=lap_time_s,
            sector1_time_s=sector1_s,
            sector2_time_s=sector2_s,
            sector3_time_s=sector3_s,
        )


@dataclass
class SessionTimeline:
    """Timeline for a whole session, across all drivers."""

    year: int
    event: str
    session_name: str
    duration_s: float
    drivers: Dict[str, DriverTimeline]
    track_x: np.ndarray
    track_y: np.ndarray

    def driver_codes(self) -> List[str]:
        return sorted(self.drivers.keys())

    def frame_at(self, t: float) -> List[DriverSnapshot]:
        """Return snapshots for all drivers at time t."""
        snaps: List[DriverSnapshot] = []
        for code, tl in self.drivers.items():
            snap = tl.snapshot_at(t)
            if snap is not None:
                snaps.append(snap)
        return snaps


