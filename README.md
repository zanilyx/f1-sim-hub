## f1-raceview 🏎️📡

> _A work-in-progress F1 telemetry sandbox — development will be slow for a bit because I have upcoming finals._  
> _Expect rough edges, broken features, and lots of experiments._

[![Language: Python](https://img.shields.io/badge/language-Python-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Language: Rust](https://img.shields.io/badge/language-Rust-000000?logo=rust&logoColor=white)](https://www.rust-lang.org/)
[![Telemetry: FastF1](https://img.shields.io/badge/telemetry-FastF1-red)](https://theoehrly.github.io/Fast-F1/)
[![Platform](https://img.shields.io/badge/platform-Windows%2010%2B-blue)](https://www.microsoft.com/windows)
[![License](https://img.shields.io/badge/license-All%20Rights%20Reserved-lightgrey)](#-license)

> **Logo placeholder:** _`[f1-raceview logo goes here]`_  
> (Planned: simple minimal F1-style wordmark)

---

### 🔭 Overview

**f1-raceview** is a Python + Rust hybrid system that:

- **Downloads & caches** Formula 1 telemetry using **FastF1**.
- **Processes & streams** telemetry via a lightweight **Python WebSocket / REST backend**.
- **Renders a smooth 2D/3D race view** in a **Rust** (Bevy-based) client with custom overlays, camera controls, and playback tools.

Why it’s cool:

- You get a **race engineer–style view** of a Grand Prix: positions, gaps, tyre data, throttle/brake traces, and more.
- You can scrub through historical sessions like a **timeline scrubber for races**.
- The architecture is designed so that **Python owns the data**, and **Rust owns the rendering**:

```text
FastF1 (Python)
     │
     ▼
Telemetry Processing & Caching (Python)
     │
     ▼
 WebSocket / REST API (Python)
     │
     ▼
Race Renderer & UI (Rust)
```

> ⚠️ **Status:** Very early WIP. Many features are only partially implemented or experimental. I’m prioritizing core architecture while juggling exams.

---

### ✨ Features

#### A. Data & Backend (Python) 🐍

- **Session selection**
  - Choose year, Grand Prix, and session type (e.g. Race / Qualifying) via backend API.
  - Currently focused on a small set of sessions while iterating.

- **Live + historical telemetry**
  - Supports **historical playback** using FastF1’s timing and telemetry.
  - Designed so it can be extended to **near-live** or **live** timing where possible.

- **Local caching**
  - FastF1’s built-in caching is used to **avoid re-downloading** sessions.
  - Makes replays and experiments much faster after the first load.

- **X/Y positional data**
  - Per-driver **track-relative X/Y** coordinates over time.
  - Used by the Rust renderer for **smooth motion and speed trails**.

- **Weather + track status** _(planned / partial)_
  - Hooks for weather series (rain, temperature, etc.).
  - Track state events (slippery, damp, etc.) to drive overlays.

- **Pit stops, safety cars, flags** _(planned / partial)_
  - FastF1 event streams mapped into a **race control timeline**:
    - Pit in/out
    - Safety car / VSC
    - Yellow/Double yellow flags
    - Green flag / race start / chequered flag

- **High-frequency telemetry**
  - Car speed, throttle, brake, gear, compound, sector times and lap numbers.
  - Downsampled / interpolated for **stable rendering**.

- **WebSocket + REST server**
  - **WebSocket** for:
    - Timeline frames
    - Broadcast of all cars’ states
    - Playback control (play/pause, speed, time jumps)
  - **REST (HTTP) endpoints** (planned) for:
    - Session discovery
    - Metadata and configuration

- **Custom tick-rate sync**
  - Backend sends frames based on a **playback clock**.
  - Client can request:
    - **Play/pause**
    - **Speed changes** (0.5x, 1x, 2x, 4x, 8x…)
    - **Seek / jump** to a specific race time or percentage.

---

#### B. Visualization / Simulation (Rust/C++) 🦀

Rust is the current target; C++ is a possible future backend.

- **2D map**
  - Fast, minimalist **top-down track map**.
  - Car dots colored by **team** and **tyre compound**.

- **3D track mode** _(planned)_
  - Extruded track mesh and simple 3D camera.
  - Chase cameras / TV-style cameras.

- **Smooth car movement**
  - Position interpolation between telemetry points.
  - Camera follow mode, focus mode, and free camera (WASD + scroll).

- **Playback controls**
  - Keyboard shortcuts for:
    - Play / pause
    - Frame stepping (forward/back)
    - Time jumps (e.g., 0%, 25%, 50%, 75%, 90%)
    - Speed presets (0.5x, 1x, 2x, 4x, 8x)

- **Telemetry overlays**
  - Per-car:
    - **Speed**
    - **Throttle**
    - **Brakes**
    - **Gear**
    - **Tyre compound**
  - Visualized via **HUD + gizmo indicators** around the car icons.

- **Racing line & trails**
  - Speed-colored trails highlighting the racing line.
  - Focused trails when tracking one driver.

- **Pit animations** _(planned)_
  - Simple animations / opacity changes when a car is in the pits.

- **Track status overlays** _(planned / partial)_
  - Safety car, VSC, and flag states shown as **global overlays**.

- **Leaderboard**
  - Standings panel with:
    - Position
    - Driver code
    - Gap to leader / gap ahead
    - Tyre compound and age (planned)

- **Driver focus mode**
  - Hide all other cars and trails except the **selected driver**.
  - Camera follow and zoom tuned for a single driver view.

---

#### C. UI Features 🧑‍💻

- **Driver info panel**
  - Shows:
    - Driver code
    - Lap number
    - Lap time + sector times
    - Current speed / gear / throttle / brake

- **Toggles for overlays**
  - Keyboard toggles (and later UI toggles) for:
    - Trails on/off
    - Focus mode
    - Various telemetry overlays.

- **Lap comparison** _(planned)_
  - Compare two laps from one driver (or two drivers) side-by-side.

- **Heatmaps** _(planned)_
  - Track maps colored by:
    - Average speed
    - Tyre degradation indicators
    - Braking zones.

- **Strategy charts** _(planned)_
  - Stint and pit strategy charts per driver.
  - Simple forecast tools later (tyre life, optimal pit windows).

---

#### D. Audio (optional / planned) 🔊

- **Procedural engine sound**
  - RPM-based synthesized engine audio per car or per focus car.

- **Radio static effects**
  - Ambient radio “crackle” tied to significant race events.

- **TTS messages**
  - Computer-generated “race engineer” callouts:
    - “Box, box”
    - “Safety car deployed”
    - “Gap to car ahead: 1.4 seconds”

---

#### E. Developer Features 🧩

- **Plugin system** _(planned)_
  - Ability to plug in custom:
    - Overlays
    - Analyzers
    - Exporters

- **Modular architecture**
  - Clear separation between:
    - **Telemetry ingestion**
    - **Playback engine**
    - **Rendering / UI**

- **GPU acceleration**
  - Rust renderer uses modern GPU APIs (via Bevy / wgpu).
  - Suitable for real-time visualization of many cars and traces.

- **Configurable renderer backend** _(planned)_
  - Potential future support for C++ / custom engines, or different graphics backends.

---

### 🧱 Architecture Diagram

```text
          ┌─────────────────────────┐
          │        FastF1          │
          │  (F1 telemetry source) │
          └──────────┬─────────────┘
                     │
                     ▼
          ┌─────────────────────────┐
          │  Python Telemetry Core  │
          │  - session loading      │
          │  - caching              │
          │  - data processing      │
          └──────────┬─────────────┘
                     │
                     ▼
          ┌─────────────────────────┐
          │  Backend API Layer      │
          │  - WebSocket (frames)   │
          │  - REST (metadata)      │
          └──────────┬─────────────┘
                     │
             JSON / binary frames
                     │
                     ▼
          ┌─────────────────────────┐
          │  Rust Race Renderer     │
          │  - ECS (Bevy)           │
          │  - camera & controls    │
          │  - overlays & HUD       │
          └─────────────────────────┘
```

---

### 🛠 Installation

> Target platform: **Windows 10/11** (primary development environment).  
> Linux and macOS may work but are not currently tested.

#### 1. Clone the repository

```bash
git clone https://github.com/zanilyx/f1-sim-hub.git
cd f1-sim-hub
```

#### 2. Python environment (backend)

1. Install **Python 3.10+** from the official website or via the Microsoft Store.
2. (Recommended) Create a virtual environment:

```bash
python -m venv .venv
.venv\Scripts\activate
```

3. Install dependencies:

```bash
pip install -r requirements.txt
```

The backend primarily depends on:

- `fastf1`
- `websockets` / `aiohttp` (or similar, depending on the final server stack)

#### 3. Rust toolchain (frontend)

1. Install Rust via `rustup`:

```bash
curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh
```

On Windows, the easiest way is to download the installer from the Rust website or run the above in a terminal that supports it.

2. Ensure `cargo` is on your PATH:

```bash
rustc --version
cargo --version
```

3. From the project root, build the client:

```bash
cd f1_client
cargo build
```

> Note: The Rust client currently targets a Bevy-based 2D renderer. GPU drivers and up-to-date graphics drivers are recommended.

---

### 🚀 Usage

#### 1. Run the backend (Python)

From the project root (with your virtual environment activated):

```bash
cd f1_server
python -m f1_server.server
```

This will:

- Initialize FastF1.
- Load (or download & cache) the target session.
- Start a WebSocket + optional REST server on a configured port (e.g. `ws://127.0.0.1:8765`).

#### 2. Run the frontend (Rust)

In a separate terminal:

```bash
cd f1_client
cargo run
```

The client will:

- Connect to the backend WebSocket.
- Request session info and timeline frames.
- Start rendering the track, cars, HUD, and overlays.

#### 3. Session selection

- Initial versions may **hard-code** a specific race (e.g. `2022 Sao Paulo GP – Race`).
- Future versions will:
  - Expose a simple session selection UI.
  - Allow switching between seasons, GPs, and session types.

#### 4. Interacting with the simulation

_Keyboard mappings may evolve, but the general flow is:_

- **Camera & view**
  - `WASD`: pan camera
  - Scroll wheel: zoom in/out
  - `C`: toggle camera follow on selected driver
  - `F`: focus mode (show only selected driver)

- **Playback**
  - `Space`: play/pause
  - `,` / `.`: step backward / forward
  - Number keys: change playback speed
  - `Home` / `End`: jump to start / near end

- **Overlays & focus**
  - Arrow keys: change selected driver
  - `T`: toggle speed trails
  - HUD and standings panel show live lap/sector times and gaps.

Because this is a WIP, exact bindings and behavior may differ between commits.

---

### 🗺 Roadmap

Some of the planned / future work:

- **3D camera & track**
  - Fully 3D track mesh
  - Multiple TV-style camera angles
  - Chase camera and onboard-like camera.

- **Better audio**
  - More realistic engine sound synthesis.
  - Mix multiple cars with distance-based attenuation.

- **Strategy engine**
  - Simple in-tool strategy models:
    - Tyre deg models
    - Alternative pit strategies
    - “What if” simulations.

- **Export laps as video**
  - Offline renderer to export:
    - Full races
    - Selected battles
    - Side-by-side lap comparisons.

- **Telemetry analysis tools**
  - Brake/turn-in overlays
  - Delta time graphs
  - Multi-lap comparison heatmaps.

- **UI polish & accessibility**
  - Gamepad support
  - Configurable keybinds
  - Better theming and color-blind–friendly palettes.

> **Reality check:** Progress may be slow while I’m focusing on exams. Expect bursts of work between study sessions.

---

### 📜 License

This project is currently **closed-source with restrictive rights**:

- **All rights reserved.**
- You **may not** redistribute, modify, or sublicense the code or assets **without my explicit written permission**.
- You are welcome to **browse the code on GitHub** and follow along with development, but any other use requires approval.

The license terms are defined in the `LICENSE` file in this repository and may change if/when the project is opened up under a more permissive license in the future.

---

### 🙏 Acknowledgements & Data Disclaimer

- **[FastF1](https://theoehrly.github.io/Fast-F1/)** — for making F1 telemetry accessible and hackable.
- **Formula 1** — for the underlying data and the sport itself.  
  _All underlying timing, telemetry, and sporting data used by this project **belongs to Formula 1 and its respective rights holders**. This project only accesses **publicly available** data via FastF1 and does **not** claim any ownership over that data._  
  _This is an unofficial fan-made tool and is **not** affiliated with, endorsed by, or associated with Formula 1, the FIA, or any official rights holders._
- The Rust and Python ecosystems for fantastic tooling and libraries.

---

_Maintainer note:_  
I’m actively working on this project, but progress will be **intermittent while I prepare for my finals**. Contributions are not currently accepted(Depends**) due to the restrictive license, but feedback and ideas via issues are welcome.

## F1 Race Viewer

F1 Race Viewer is a desktop application built with **Python**, **FastF1**, and **PySide6** that lets you explore Formula 1 sessions with:

- **Year / Race / Session** selection
- **2D track map** with animated car markers
- **Driver list and telemetry details**
- **Playback controls** (timeline slider, play/pause, speed)

### Features

- Load full FastF1 sessions (practice, qualifying, race)
- Visualize the track and cars moving along their racing lines
- Inspect per‑driver telemetry:
  - Speed, throttle, brake, gear
  - Tyre compound and age
  - Current lap, last lap, sector times, gap to leader
- Smooth playback using a Qt timer
- Background loading thread to keep the UI responsive
- Caching in `./cache` using FastF1's built‑in cache mechanism

### Project Structure

- `f1_viewer/`
  - `main.py` – Application entrypoint
  - `ui/`
    - `main_window.py` – Main window and high‑level wiring
    - `track_widget.py` – Track map and car markers (Matplotlib)
    - `sidebar.py` – Driver list, telemetry panel, and display toggles
  - `data/`
    - `loader.py` – FastF1 session loading in a background thread
    - `race_data.py` – Data model abstractions for sessions and telemetry
  - `utils/`
    - `colors.py` – Color helpers (teams, tyres)
    - `math.py` – Small math helpers (normalization, interpolation)

### Installation

```bash
python -m venv .venv
source .venv/Scripts/activate  # On Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

### Running

```bash
python -m f1_viewer.main
```

The first time you load a session, FastF1 will download and cache data into the `./cache` directory. Subsequent loads of the same session will be much faster.

### Notes

- This project targets **Python 3.10+**.
- If you encounter issues with FastF1 data availability for particular seasons or sessions, try another year/race or update the `fastf1` package.


