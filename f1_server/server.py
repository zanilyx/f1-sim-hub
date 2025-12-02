"""
Async WebSocket server that exposes FastF1 telemetry to external clients.

Protocol (JSON, text frames):

Client → Server:
    {"type": "list_years"}
    {"type": "list_events", "year": 2024}
    {"type": "load_session", "year": 2024, "event": "Las Vegas Grand Prix", "session": "Race"}
    {"type": "start_playback", "speed": 1.0}
    {"type": "pause_playback"}
    {"type": "set_time", "t": 12.34}

Server → Client:
    {"type": "years", "years": [2018, 2019, ...]}
    {"type": "events", "year": 2024, "events": ["Bahrain Grand Prix", ...]}
    {"type": "session_info", "year": 2024, "event": "...", "session": "...", "duration_s": 5000.0}
    {"type": "timeline_start"}
    {"type": "timeline_frame", "t": 12.34,
        "cars": [{"code": "VER", "x": 0.12, "y": 0.34, "speed": 280.0,
                  "throttle": 0.93, "brake": 0.0, "gear": 8, "compound": "SOFT"}]
    }
    {"type": "timeline_end"}
"""

from __future__ import annotations

import asyncio
import json
import os
from typing import Optional

import numpy as np
import websockets
from websockets.server import WebSocketServerProtocol

from .loader import list_events, list_years, load_session_timeline
from .model import SessionTimeline


class PlaybackState:
    """Holds global playback state for the current session."""

    def __init__(self) -> None:
        self.timeline: Optional[SessionTimeline] = None
        self.current_time: float = 0.0
        self.playing: bool = False
        self.speed: float = 1.0


PLAYBACK = PlaybackState()


def _log_to_file(message: str) -> None:
    """Append a debug line to f1_server.log for offline analysis."""
    try:
        root = os.path.dirname(os.path.dirname(__file__))
        path = os.path.join(root, "f1_server.log")
        with open(path, "a", encoding="utf-8") as f:
            f.write(message + "\n")
    except Exception:
        # Logging must never crash the server
        pass


def _find_active_start_time(timeline: SessionTimeline) -> float:
    """Heuristic: pick the earliest time when any car is clearly moving."""
    candidates: list[float] = []
    for tl in timeline.drivers.values():
        speed = np.asarray(tl.speed, dtype=float)
        times = np.asarray(tl.times_s, dtype=float)
        if speed.size == 0 or times.size == 0:
            continue
        mask = np.isfinite(speed) & (speed > 50.0)
        if mask.any():
            first_idx = int(np.argmax(mask))
            candidates.append(float(times[first_idx]))

    if candidates:
        t0 = min(candidates)
    else:
        t0 = 0.0

    return max(0.0, min(t0, timeline.duration_s))


async def handle_client(ws: WebSocketServerProtocol) -> None:
    """Per-connection handler."""
    msg = f"[Server] Client connected: {ws.remote_address}"
    print(msg)
    _log_to_file(msg)
    playback_task: Optional[asyncio.Task] = None

    try:
        async for message in ws:
            try:
                data = json.loads(message)
            except json.JSONDecodeError:
                await ws.send(json.dumps({"type": "error", "message": "Invalid JSON"}))
                continue

            msg_type = data.get("type")
            if msg_type == "list_years":
                years = list_years()
                await ws.send(json.dumps({"type": "years", "years": years}))

            elif msg_type == "list_events":
                year = int(data.get("year", 0))
                events = list_events(year)
                await ws.send(json.dumps({"type": "events", "year": year, "events": events}))

            elif msg_type == "load_session":
                year = int(data.get("year", 0))
                event = str(data.get("event", ""))
                session_name = str(data.get("session", "Race"))
                await _handle_load_session(ws, year, event, session_name)

            elif msg_type == "start_playback":
                speed = float(data.get("speed", 1.0))
                PLAYBACK.speed = max(0.1, speed)
                PLAYBACK.playing = True
                if playback_task is None or playback_task.done():
                    playback_task = asyncio.create_task(_playback_loop(ws))
                await ws.send(json.dumps({"type": "timeline_start"}))

            elif msg_type == "pause_playback":
                PLAYBACK.playing = False
                await ws.send(json.dumps({"type": "timeline_end"}))

            elif msg_type == "set_time":
                t = float(data.get("t", 0.0))
                if PLAYBACK.timeline is not None:
                    PLAYBACK.current_time = max(0.0, min(t, PLAYBACK.timeline.duration_s))
                    # Pause playback when jumping to a specific time
                    PLAYBACK.playing = False
                    await _send_single_frame(ws)

            else:
                await ws.send(json.dumps({"type": "error", "message": f"Unknown type: {msg_type}"}))

    except websockets.ConnectionClosed:
        msg = f"[Server] Client disconnected: {ws.remote_address}"
        print(msg)
        _log_to_file(msg)
    finally:
        if playback_task is not None and not playback_task.done():
            playback_task.cancel()
            try:
                await playback_task
            except Exception:
                pass


async def _handle_load_session(ws: WebSocketServerProtocol, year: int, event: str, session_name: str) -> None:
    """Load a session in a background thread and store as the active timeline."""
    loop = asyncio.get_running_loop()
    try:
        timeline: SessionTimeline = await loop.run_in_executor(
            None, lambda: load_session_timeline(year, event, session_name)
        )
    except Exception as exc:
        msg = f"Failed to load session: {exc}"
        print(f"[Server] {msg}")
        _log_to_file(f"[Server] {msg}")
        await ws.send(json.dumps({"type": "error", "message": msg}))
        return

    PLAYBACK.timeline = timeline
    # Choose a starting time where at least one car is clearly moving.
    PLAYBACK.current_time = _find_active_start_time(timeline)
    _log_to_file(f"[Server] start_time chosen: t={PLAYBACK.current_time:.3f}s")
    PLAYBACK.playing = False

    info = {
        "type": "session_info",
        "year": timeline.year,
        "event": timeline.event,
        "session": timeline.session_name,
        "duration_s": timeline.duration_s,
        "drivers": timeline.driver_codes(),
        # Downsample track for transfer (at most ~2000 points)
        "track": {
            "x": timeline.track_x[:: max(1, int(len(timeline.track_x) / 2000))].tolist()
            if getattr(timeline.track_x, "size", 0) > 0
            else [],
            "y": timeline.track_y[:: max(1, int(len(timeline.track_y) / 2000))].tolist()
            if getattr(timeline.track_y, "size", 0) > 0
            else [],
        },
    }
    await ws.send(json.dumps(info))
    _log_to_file(f"[Server] session_info: {json.dumps(info)}")
    
    # Send an initial frame so cars are visible immediately
    await _send_single_frame(ws)


async def _playback_loop(ws: WebSocketServerProtocol) -> None:
    """Continuously stream frames while PLAYBACK.playing is True."""
    print("[Server] Playback loop started")
    _log_to_file("[Server] Playback loop started")
    try:
        last_time = asyncio.get_event_loop().time()
        while True:
            await asyncio.sleep(1.0 / 60.0)  # ~60 FPS

            if not PLAYBACK.playing or PLAYBACK.timeline is None:
                continue

            now = asyncio.get_event_loop().time()
            dt = now - last_time
            last_time = now

            PLAYBACK.current_time += dt * PLAYBACK.speed
            if PLAYBACK.timeline.duration_s > 0.0 and PLAYBACK.current_time >= PLAYBACK.timeline.duration_s:
                PLAYBACK.current_time = PLAYBACK.timeline.duration_s
                PLAYBACK.playing = False  # Auto-pause when reaching the end
                await _send_single_frame(ws)  # Send final frame
                continue  # Keep loop running but paused

            await _send_single_frame(ws)
    except asyncio.CancelledError:
        print("[Server] Playback loop cancelled")
        _log_to_file("[Server] Playback loop cancelled")
    except websockets.ConnectionClosed:
        print("[Server] Playback loop stopped due to client disconnect")
        _log_to_file("[Server] Playback loop stopped due to client disconnect")
    except Exception as exc:
        msg = f"[Server] Playback loop error: {exc}"
        print(msg)
        _log_to_file(msg)


async def _send_single_frame(ws: WebSocketServerProtocol) -> None:
    """Send a single timeline_frame message at the current playback time."""
    if PLAYBACK.timeline is None:
        return

    t = PLAYBACK.current_time
    snaps = PLAYBACK.timeline.frame_at(t)
    cars_payload = [
        {
            "code": s.code,
            "x": s.x,
            "y": s.y,
            "speed": s.speed,
            "throttle": s.throttle,
            "brake": s.brake,
            "gear": s.gear,
            "compound": s.compound,
            "lap_number": s.lap_number,
            "lap_time_s": s.lap_time_s,
            "sector1_time_s": s.sector1_time_s,
            "sector2_time_s": s.sector2_time_s,
            "sector3_time_s": s.sector3_time_s,
        }
        for s in snaps
    ]
    msg = {"type": "timeline_frame", "t": t, "cars": cars_payload}
    # Log a lightweight summary: time and first few cars
    preview = cars_payload[:3]
    _log_to_file(f"[Server] frame t={t:.3f}s cars={len(cars_payload)} preview={preview}")
    await ws.send(json.dumps(msg))


async def main() -> None:
    print("[Server] Starting telemetry WebSocket on ws://127.0.0.1:8765")
    _log_to_file("[Server] Starting telemetry WebSocket on ws://127.0.0.1:8765")
    async with websockets.serve(handle_client, "127.0.0.1", 8765):
        await asyncio.Future()  # run forever


if __name__ == "__main__":
    asyncio.run(main())


