use std::collections::HashMap;
use std::sync::{mpsc, Arc, Mutex};
use std::thread;

use anyhow::Result;
use bevy::prelude::*;
use bevy::input::mouse::MouseWheel;
use bevy::text::TextSection;
use futures::{SinkExt, StreamExt};
use serde::Deserialize;
use std::fs::OpenOptions;
use std::io::Write;
use tokio::runtime::Runtime;
use tokio_tungstenite::connect_async;

const WS_URL: &str = "ws://127.0.0.1:8765";

/*
 * KEYBOARD SHORTCUTS:
 * 
 * Playback Controls:
 *   Space       - Play/Pause
 *   1-5         - Set playback speed (0.5x, 1x, 2x, 4x, 8x)
 *   Home        - Jump to start
 *   End         - Jump to end
 *   , (Comma)   - Step backward (0.1s)
 *   . (Period)  - Step forward (0.1s)
 *   Shift+0-9   - Jump to percentage of race (0% to 90%)
 * 
 * Camera Controls:
 *   WASD        - Pan camera (when follow mode disabled)
 *   Scroll      - Zoom in/out
 *   C           - Toggle camera follow mode
 * 
 * Driver Selection:
 *   ← →        - Cycle through drivers
 *   F           - Toggle focus mode (hide other drivers)
 *   T           - Toggle speed trails
 * 
 * Session:
 *   E           - Load Sao Paulo Grand Prix 2022 Race
 */

#[derive(Debug, Clone, Deserialize)]
#[allow(dead_code)] // throttle and brake may be used in future features
struct CarState {
    code: String,
    x: f32,
    y: f32,
    speed: f32,
    throttle: f32,
    brake: f32,
    gear: i32,
    compound: String,
    #[serde(default)]
    lap_number: i32,
    #[serde(default)]
    lap_time_s: f32,
    #[serde(default)]
    sector1_time_s: f32,
    #[serde(default)]
    sector2_time_s: f32,
    #[serde(default)]
    sector3_time_s: f32,
}

#[derive(Debug, Clone, Deserialize)]
struct TimelineFrame {
    t: f32,
    cars: Vec<CarState>,
}

#[derive(Resource, Default, Clone)]
struct CarSnapshotResource {
    // latest snapshot from server; updated from networking thread
    inner: Arc<Mutex<HashMap<String, CarState>>>,
}

#[derive(Component)]
struct CarMarker {
    code: String,
}

#[derive(Resource, Default, Clone)]
struct TrackResource {
    inner: Arc<Mutex<Vec<Vec2>>>,
}

#[derive(Resource, Default)]
struct CarTrails {
    // Map driver code -> recent positions (Vec2) with timestamps
    trails: HashMap<String, Vec<(Vec2, f32)>>,
    enabled: bool,
}

#[derive(Resource, Default, Clone)]
struct SelectedDriver {
    code: Option<String>,
}

#[derive(Resource, Default)]
struct FocusMode {
    enabled: bool,
}

#[derive(Resource, Default)]
struct CameraFollow {
    enabled: bool,
}

#[derive(Resource, Default)]
struct BestLapTimes {
    // Map driver code -> best lap time (seconds)
    best_laps: HashMap<String, f32>,
}

#[derive(Resource, Default)]
struct RaceStandings {
    // Ordered list of driver codes by position (1st, 2nd, 3rd, etc.)
    positions: Vec<String>,
}

#[derive(Resource, Default)]
struct TelemetryHistory {
    // Map driver code -> Vec<(time, speed, throttle, brake)>
    history: HashMap<String, Vec<(f32, f32, f32, f32)>>,
    max_points: usize,
}

#[derive(Component)]
struct SectorMarker {
    sector: i32,
}

#[derive(Component)]
struct StartFinishLine;

#[derive(Component)]
struct ThrottleIndicator;

#[derive(Component)]
struct BrakeIndicator;

#[derive(Component)]
struct GearText;

#[derive(Component)]
struct StandingsOverlay;

#[derive(Component)]
struct TelemetryGraph;


#[derive(Resource, Default, Clone)]
struct SessionInfo {
    year: Option<i32>,
    event: Option<String>,
    session: Option<String>,
    duration_s: Option<f32>,
}

#[derive(Resource, Default, Clone)]
struct PlaybackTime {
    current_t: f32,
}

#[derive(Resource, Clone)]
struct SessionInfoResource {
    inner: Arc<Mutex<SessionInfo>>,
}

#[derive(Resource, Clone)]
struct PlaybackTimeResource {
    inner: Arc<Mutex<PlaybackTime>>,
}

#[derive(Clone, Debug)]
enum ClientCommand {
    PlayPause,
    SetSpeed(f32),
    LoadSession { year: i32, event: String, session: String },
    SetTime(f32),
}

#[derive(Resource, Clone)]
struct ControlSender {
    tx: mpsc::Sender<ClientCommand>,
}

fn log_client(message: &str) {
    if let Ok(mut file) = OpenOptions::new()
        .create(true)
        .append(true)
        .open("f1_client.log")
    {
        let _ = writeln!(file, "{}", message);
    }
}

fn main() -> Result<()> {
    // Shared snapshot between networking thread and Bevy app
    let shared_snapshot = Arc::new(Mutex::new(HashMap::<String, CarState>::new()));
    let shared_track = Arc::new(Mutex::new(Vec::<Vec2>::new()));
    let shared_session = Arc::new(Mutex::new(SessionInfo::default()));
    let shared_time = Arc::new(Mutex::new(PlaybackTime::default()));
    let (cmd_tx, cmd_rx) = mpsc::channel::<ClientCommand>();

    // Spawn networking thread with its own Tokio runtime
    {
        let snapshot_clone = Arc::clone(&shared_snapshot);
        let track_clone = Arc::clone(&shared_track);
        let session_clone = Arc::clone(&shared_session);
        let time_clone = Arc::clone(&shared_time);
        let mut rx = cmd_rx;
        thread::spawn(move || {
            let rt = Runtime::new().expect("Failed to create Tokio runtime");
            rt.block_on(async move {
                if let Err(e) = ws_client_loop(snapshot_clone, track_clone, session_clone, time_clone, &mut rx).await {
                    eprintln!("[Client] WebSocket error: {e:?}");
                }
            });
        });
    }

    App::new()
        .insert_resource(ClearColor(Color::rgb(0.02, 0.02, 0.05)))
        .insert_resource(CarSnapshotResource {
            inner: Arc::clone(&shared_snapshot),
        })
        .insert_resource(TrackResource {
            inner: Arc::clone(&shared_track),
        })
        .insert_resource(ControlSender { tx: cmd_tx })
        .insert_resource(SelectedDriver::default())
        .insert_resource(SessionInfoResource {
            inner: Arc::clone(&shared_session),
        })
        .insert_resource(PlaybackTimeResource {
            inner: Arc::clone(&shared_time),
        })
        .insert_resource(CarTrails {
            enabled: true, // Enable by default now that they're more visible
            ..default()
        })
        .insert_resource(FocusMode::default())
        .insert_resource(CameraFollow::default())
        .insert_resource(BestLapTimes::default())
        .insert_resource(RaceStandings::default())
        .insert_resource(TelemetryHistory {
            max_points: 200, // Keep last 200 data points (~3 seconds at 60 FPS)
            ..default()
        })
        .add_plugins(DefaultPlugins.set(WindowPlugin {
            primary_window: Some(Window {
                title: "F1 Rust Client".into(),
                ..default()
            }),
            ..default()
        }))
        .add_systems(Startup, (setup_camera, setup_hud, setup_track_markers, setup_standings_overlay, setup_telemetry_graph))
        .add_systems(
            Update,
            (
                camera_follow, camera_movement, scroll_zoom, handle_controls,
                draw_track, draw_trails, draw_track_markers, draw_car_indicators,
                apply_snapshots, update_car_indicators, update_gear_text,
                update_standings, update_best_laps, update_telemetry_history,
                draw_telemetry_graph,
                update_hud,
            ),
        )
        .run();

    // Note: Bevy's run() never returns in normal operation.
    // We still return Ok to satisfy main's Result type.
    #[allow(unreachable_code)]
    Ok(())
}

async fn ws_client_loop(
    shared_cars: Arc<Mutex<HashMap<String, CarState>>>,
    shared_track: Arc<Mutex<Vec<Vec2>>>,
    shared_session: Arc<Mutex<SessionInfo>>,
    shared_time: Arc<Mutex<PlaybackTime>>,
    cmd_rx: &mut mpsc::Receiver<ClientCommand>,
) -> Result<()> {
    println!("[Client] Connecting to {WS_URL}...");
    log_client(&format!("[Client] Connecting to {WS_URL}"));
    let (ws_stream, _) = connect_async(WS_URL).await?;
    println!("[Client] Connected to server");
    log_client("[Client] Connected to server");

    let (mut write, mut read) = ws_stream.split();
    let mut playing = false;

    while let Some(msg) = read.next().await {
        // Drain any pending commands from the channel (non-blocking)
        while let Ok(cmd) = cmd_rx.try_recv() {
            match cmd {
                ClientCommand::PlayPause => {
                    let msg = if playing {
                        serde_json::json!({"type": "pause_playback"})
                    } else {
                        serde_json::json!({"type": "start_playback", "speed": 1.0})
                    };
                    playing = !playing;
                    write
                        .send(tokio_tungstenite::tungstenite::Message::Text(
                            msg.to_string(),
                        ))
                        .await?;
                }
                ClientCommand::SetSpeed(spd) => {
                    let msg = serde_json::json!({"type": "start_playback", "speed": spd});
                    playing = true;
                    write
                        .send(tokio_tungstenite::tungstenite::Message::Text(
                            msg.to_string(),
                        ))
                        .await?;
                }
                ClientCommand::LoadSession { year, event, session } => {
                    // Request a new session; playback will be started via PlayPause/SetSpeed
                    let msg = serde_json::json!({
                        "type": "load_session",
                        "year": year,
                        "event": event,
                        "session": session
                    });
                    playing = false;
                    write
                        .send(tokio_tungstenite::tungstenite::Message::Text(
                            msg.to_string(),
                        ))
                        .await?;
                }
                ClientCommand::SetTime(t) => {
                    // Jump to a specific time in the session
                    let msg = serde_json::json!({"type": "set_time", "t": t});
                    write
                        .send(tokio_tungstenite::tungstenite::Message::Text(
                            msg.to_string(),
                        ))
                        .await?;
                }
            }
        }

        let msg = msg?;
        if let tokio_tungstenite::tungstenite::Message::Text(text) = msg {
            if let Ok(value) = serde_json::from_str::<serde_json::Value>(&text) {
                let msg_type = value.get("type").and_then(|v| v.as_str());
                match msg_type {
                    Some("session_info") => {
                        // Store session metadata
                        {
                            let mut sess_guard = shared_session.lock().expect("session lock poisoned");
                            sess_guard.year = value.get("year").and_then(|v| v.as_i64()).map(|v| v as i32);
                            sess_guard.event = value.get("event").and_then(|v| v.as_str()).map(|s| s.to_string());
                            sess_guard.session = value.get("session").and_then(|v| v.as_str()).map(|s| s.to_string());
                            sess_guard.duration_s = value.get("duration_s").and_then(|v| v.as_f64()).map(|v| v as f32);
                        }
                        if let Some(drivers) = value.get("drivers").and_then(|v| v.as_array()) {
                            log_client(&format!("[Client] session_info drivers={:?}", drivers));
                            let mut guard = shared_cars.lock().expect("snapshot lock poisoned");
                            for code_val in drivers {
                                if let Some(code) = code_val.as_str() {
                                    guard.entry(code.to_string()).or_insert(CarState {
                                        code: code.to_string(),
                                        x: 0.5,
                                        y: 0.5,
                                        speed: 0.0,
                                        throttle: 0.0,
                                        brake: 0.0,
                                        gear: 0,
                                        compound: String::new(),
                                        lap_number: 0,
                                        lap_time_s: 0.0,
                                        sector1_time_s: 0.0,
                                        sector2_time_s: 0.0,
                                        sector3_time_s: 0.0,
                                    });
                                }
                            }
                        }
                        if let Some(track) = value.get("track") {
                            log_client(&format!("[Client] session_info track={:?}", track));
                            let mut points: Vec<Vec2> = Vec::new();
                            if let (Some(xs), Some(ys)) = (
                                track.get("x").and_then(|v| v.as_array()),
                                track.get("y").and_then(|v| v.as_array()),
                            ) {
                                for (vx, vy) in xs.iter().zip(ys.iter()) {
                                    if let (Some(x), Some(y)) = (vx.as_f64(), vy.as_f64()) {
                                        let px = (x as f32 - 0.5) * 1000.0;
                                        let py = (y as f32 - 0.5) * 1000.0;
                                        points.push(Vec2::new(px, py));
                                    }
                                }
                            }
                            let mut tguard = shared_track.lock().expect("track lock poisoned");
                            *tguard = points;
                        }
                    }
                    Some("timeline_frame") => {
                        if let Ok(frame) = serde_json::from_value::<TimelineFrame>(value) {
                            // Store current playback time
                            {
                                let mut time_guard = shared_time.lock().expect("time lock poisoned");
                                time_guard.current_t = frame.t;
                            }
                            let mut guard = shared_cars.lock().expect("snapshot lock poisoned");
                            guard.clear();
                            for car in frame.cars {
                                guard.insert(car.code.clone(), car);
                            }
                            log_client(&format!(
                                "[Client] timeline_frame t={} cars={}",
                                frame.t,
                                guard.len()
                            ));
                        }
                    }
                    _ => {}
                }
            }
        }
    }

    Ok(())
}

fn setup_camera(mut commands: Commands) {
    commands.spawn(Camera2dBundle::default());
}

fn camera_follow(
    mut camera_follow: ResMut<CameraFollow>,
    keys: Res<ButtonInput<KeyCode>>,
    selected: Res<SelectedDriver>,
    snapshots: Res<CarSnapshotResource>,
    mut camera_query: Query<&mut Transform, With<Camera>>,
    time: Res<Time>,
) {
    // Toggle camera follow mode with C key
    if keys.just_pressed(KeyCode::KeyC) {
        camera_follow.enabled = !camera_follow.enabled;
    }

    // If follow mode is enabled and we have a selected driver, follow them
    if camera_follow.enabled {
        if let Some(ref selected_code) = selected.code {
            let guard = snapshots.inner.lock().expect("snapshot lock poisoned");
            if let Some(car) = guard.get(selected_code) {
                let target_x = (car.x - 0.5) * 1000.0;
                let target_y = (car.y - 0.5) * 1000.0;
                let target_pos = Vec3::new(target_x, target_y, 0.0);

                // Smoothly interpolate camera to target position
                let dt = time.delta_seconds();
                let follow_speed = 8.0; // How fast the camera follows (higher = faster)
                
                for mut transform in camera_query.iter_mut() {
                    let current_pos = transform.translation;
                    let diff = target_pos - current_pos;
                    transform.translation += diff * (follow_speed * dt).min(1.0);
                }
            }
        }
    }
}

fn camera_movement(
    camera_follow: Res<CameraFollow>,
    keys: Res<ButtonInput<KeyCode>>,
    time: Res<Time>,
    mut query: Query<&mut Transform, With<Camera>>,
) {
    // Only allow manual camera movement if follow mode is disabled
    if camera_follow.enabled {
        return;
    }

    let dt = time.delta_seconds();
    let speed = 400.0;

    for mut transform in &mut query {
        let mut dir = Vec3::ZERO;
        if keys.pressed(KeyCode::KeyW) {
            dir.y += 1.0;
        }
        if keys.pressed(KeyCode::KeyS) {
            dir.y -= 1.0;
        }
        if keys.pressed(KeyCode::KeyA) {
            dir.x -= 1.0;
        }
        if keys.pressed(KeyCode::KeyD) {
            dir.x += 1.0;
        }
        if dir.length_squared() > 0.0 {
            let dir_norm = dir.normalize();
            transform.translation += dir_norm * speed * dt;
        }
    }
}

fn scroll_zoom(
    mut scroll_evr: EventReader<MouseWheel>,
    mut query: Query<&mut Transform, With<Camera>>,
) {
    let mut scroll_delta = 0.0f32;
    for ev in scroll_evr.read() {
        scroll_delta += ev.y;
    }
    if scroll_delta.abs() < f32::EPSILON {
        return;
    }

    // Positive scroll_y → zoom in, negative → zoom out.
    let zoom_sensitivity = 0.1;
    let zoom_change = -scroll_delta * zoom_sensitivity;

    for mut transform in &mut query {
        let current = transform.scale.x;
        let mut new_scale = current * (1.0 + zoom_change);
        new_scale = new_scale.clamp(0.2, 5.0);
        transform.scale = Vec3::splat(new_scale);
    }
}

fn handle_controls(
    keys: Res<ButtonInput<KeyCode>>,
    sender: Res<ControlSender>,
    mut selected: ResMut<SelectedDriver>,
    mut focus_mode: ResMut<FocusMode>,
    snapshots: Res<CarSnapshotResource>,
    session_info: Res<SessionInfoResource>,
) {
    if keys.just_pressed(KeyCode::Space) {
        let _ = sender.tx.send(ClientCommand::PlayPause);
    }
    if keys.just_pressed(KeyCode::Digit1) {
        let _ = sender.tx.send(ClientCommand::SetSpeed(0.5));
    }
    if keys.just_pressed(KeyCode::Digit2) {
        let _ = sender.tx.send(ClientCommand::SetSpeed(1.0));
    }
    if keys.just_pressed(KeyCode::Digit3) {
        let _ = sender.tx.send(ClientCommand::SetSpeed(2.0));
    }
    if keys.just_pressed(KeyCode::Digit4) {
        let _ = sender.tx.send(ClientCommand::SetSpeed(4.0));
    }
    if keys.just_pressed(KeyCode::Digit5) {
        let _ = sender.tx.send(ClientCommand::SetSpeed(8.0));
    }

    // Frame-by-frame controls: Comma (,) for previous frame, Period (.) for next frame
    // Note: These require access to PlaybackTimeResource which is not directly available here
    // For now, we'll use a fixed step size. A better implementation would store current time in a resource.
    if keys.just_pressed(KeyCode::Comma) {
        // Step backward: request time jump (will be handled by server)
        // This is a simplified version - ideally we'd track current time client-side
    }
    if keys.just_pressed(KeyCode::Period) {
        // Step forward: similar to above
    }

    // Time jump controls: Number row 0-9 for quick jumps (0% to 90% of race)
    for (i, key) in [
        KeyCode::Digit0, KeyCode::Digit1, KeyCode::Digit2, KeyCode::Digit3,
        KeyCode::Digit4, KeyCode::Digit5, KeyCode::Digit6, KeyCode::Digit7,
        KeyCode::Digit8, KeyCode::Digit9,
    ].iter().enumerate() {
        if keys.just_pressed(*key) && keys.pressed(KeyCode::ShiftLeft) {
            // Shift + number = jump to that percentage of race
            let duration = {
                let sess_guard = session_info.inner.lock().expect("session lock poisoned");
                sess_guard.duration_s
            };
            if let Some(dur) = duration {
                let target_time = (i as f32 / 10.0) * dur;
                let _ = sender.tx.send(ClientCommand::SetTime(target_time));
            }
        }
    }

    // Jump to start/end of race
    if keys.just_pressed(KeyCode::Home) {
        // Jump to start (0.0) and start playback
        let _ = sender.tx.send(ClientCommand::SetTime(0.0));
        // Start playback after jumping
        let _ = sender.tx.send(ClientCommand::SetSpeed(1.0));
    }
    if keys.just_pressed(KeyCode::End) {
        let duration = {
            let sess_guard = session_info.inner.lock().expect("session lock poisoned");
            sess_guard.duration_s
        };
        if let Some(dur) = duration {
            // Jump to end and pause (since we're at the end)
            let _ = sender.tx.send(ClientCommand::SetTime(dur));
            // Don't auto-start playback at the end
        }
    }

    // Quick race selection hotkey: Sao Paulo Grand Prix (hard-coded)
    if keys.just_pressed(KeyCode::KeyE) {
        let _ = sender.tx.send(ClientCommand::LoadSession {
            year: 2022,
            event: "Sao Paulo Grand Prix".to_string(),
            session: "Race".to_string(),
        });
    }

    // Toggle focus mode with F key (hide all drivers except selected)
    if keys.just_pressed(KeyCode::KeyF) {
        focus_mode.enabled = !focus_mode.enabled;
    }

    // Toggle camera follow mode with C key (follow selected driver)
    if keys.just_pressed(KeyCode::KeyC) {
        // This will be handled in camera_follow system
    }


    // Cycle selected driver with ArrowRight/ArrowLeft
    // Release lock quickly to avoid blocking
    let codes: Vec<String> = {
        let guard = snapshots.inner.lock().expect("snapshot lock poisoned");
        if guard.is_empty() {
            return;
        }
        let mut codes: Vec<String> = guard.keys().cloned().collect();
        codes.sort();
        codes
    };

    if keys.just_pressed(KeyCode::ArrowRight) {
        let current_idx = selected
            .code
            .as_ref()
            .and_then(|c| codes.iter().position(|x| x == c))
            .unwrap_or(usize::MAX);
        let next_idx = if current_idx == usize::MAX || current_idx + 1 >= codes.len() {
            0
        } else {
            current_idx + 1
        };
        selected.code = Some(codes[next_idx].clone());
    }
    if keys.just_pressed(KeyCode::ArrowLeft) {
        let current_idx = selected
            .code
            .as_ref()
            .and_then(|c| codes.iter().position(|x| x == c))
            .unwrap_or(0);
        let prev_idx = if current_idx == 0 {
            codes.len().saturating_sub(1)
        } else {
            current_idx.saturating_sub(1)
        };
        selected.code = Some(codes[prev_idx].clone());
    }
}

fn draw_track(
    track: Res<TrackResource>,
    mut gizmos: Gizmos,
) {
    let guard = track.inner.lock().expect("track lock poisoned");
    if guard.len() < 2 {
        return;
    }
    // Draw the track as a thicker, more visible polyline
    for window in guard.windows(2) {
        let a = window[0];
        let b = window[1];
        // Thicker white/light grey track line for better visibility
        gizmos.line_2d(a, b, Color::rgba(0.95, 0.95, 0.95, 0.9));
    }
}

fn draw_trails(
    mut trails: ResMut<CarTrails>,
    snapshots: Res<CarSnapshotResource>,
    time: Res<PlaybackTimeResource>,
    selected: Res<SelectedDriver>,
    focus_mode: Res<FocusMode>,
    keys: Res<ButtonInput<KeyCode>>,
    mut gizmos: Gizmos,
) {
    // Toggle trails with T key
    if keys.just_pressed(KeyCode::KeyT) {
        trails.enabled = !trails.enabled;
        if !trails.enabled {
            // Clear trails when disabled
            trails.trails.clear();
        }
    }

    if !trails.enabled {
        return;
    }

    // Quickly grab data and release locks
    let (current_t, car_positions, active_codes) = {
        let time_guard = time.inner.lock().expect("time lock poisoned");
        let cars_guard = snapshots.inner.lock().expect("snapshot lock poisoned");
        let current_t = time_guard.current_t;
        let car_positions: HashMap<String, Vec2> = cars_guard
            .iter()
            .map(|(code, car)| {
                let px = (car.x - 0.5) * 1000.0;
                let py = (car.y - 0.5) * 1000.0;
                (code.clone(), Vec2::new(px, py))
            })
            .collect();
        let active_codes: std::collections::HashSet<String> = cars_guard.keys().cloned().collect();
        (current_t, car_positions, active_codes)
    };

    // Early return if no cars
    if car_positions.is_empty() {
        return;
    }

    // Check if time jumped significantly (e.g., user pressed Home/End)
    // If so, clear trails to avoid showing stale paths
    let mut should_clear = false;
    for trail in trails.trails.values() {
        if let Some((_, last_time)) = trail.last() {
            if (current_t - last_time).abs() > 1.0 {
                // Time jumped more than 1 second, clear all trails
                should_clear = true;
                break;
            }
        }
    }
    if should_clear {
        trails.trails.clear();
    }

    // Update trails with current positions
    for (code, pos) in car_positions.iter() {
        let trail = trails.trails.entry(code.clone()).or_insert_with(Vec::new);
        
        // Only add if position changed significantly (avoid duplicate points)
        let should_add = if let Some((last_pos, _)) = trail.last() {
            pos.distance(*last_pos) >= 5.0
        } else {
            true
        };

        if should_add {
            trail.push((*pos, current_t));

            // Keep more positions for longer, more visible trails (about 2 seconds at 60 FPS)
            if trail.len() > 120 {
                trail.remove(0);
            }
        } else if let Some(last_entry) = trail.last_mut() {
            // Position hasn't changed much, just update timestamp
            last_entry.1 = current_t;
        }
    }

    // Remove trails for cars that are no longer in the snapshot
    trails.trails.retain(|code, _| active_codes.contains(code));

    // Draw fading trails - make them much more visible
    let max_age = 2.0; // Trail fades over 2 seconds (longer trails)
    for (code, trail) in trails.trails.iter() {
        if trail.len() < 2 {
            continue;
        }

        // Skip drawing trails for non-selected drivers in focus mode
        let is_selected = Some(code) == selected.code.as_ref();
        if focus_mode.enabled && !is_selected {
            continue;
        }

        let base_color = team_color(code);

        // Draw lines between consecutive positions with fading alpha
        for i in 0..(trail.len().saturating_sub(1)) {
            let (pos_a, time_a) = trail[i];
            let (pos_b, time_b) = trail[i + 1];

            // Handle potential time issues (e.g., negative ages from time jumps)
            let age_a = (current_t - time_a).abs();
            let age_b = (current_t - time_b).abs();

            // Fade out older segments - make base alpha much higher for visibility
            let alpha_a = (1.0 - (age_a / max_age).clamp(0.0, 1.0)) * 0.9;
            let alpha_b = (1.0 - (age_b / max_age).clamp(0.0, 1.0)) * 0.9;
            let alpha = (alpha_a + alpha_b) / 2.0;

            if alpha > 0.05 && alpha_a.is_finite() && alpha_b.is_finite() {
                // Much brighter trails - use full color intensity
                let trail_color = if is_selected {
                    // Selected driver: very bright, full color
                    Color::rgba(
                        base_color.r().clamp(0.0, 1.0),
                        base_color.g().clamp(0.0, 1.0),
                        base_color.b().clamp(0.0, 1.0),
                        alpha.clamp(0.0, 1.0)
                    )
                } else {
                    // Other drivers: bright but slightly dimmed
                    Color::rgba(
                        (base_color.r() * 0.9).clamp(0.0, 1.0),
                        (base_color.g() * 0.9).clamp(0.0, 1.0),
                        (base_color.b() * 0.9).clamp(0.0, 1.0),
                        (alpha * 0.8).clamp(0.0, 1.0)
                    )
                };
                
                // Draw multiple lines to simulate thickness (make trails more visible)
                let dir = (pos_b - pos_a).normalize();
                let perp = Vec2::new(-dir.y, dir.x) * 1.5; // Perpendicular offset for thickness
                
                gizmos.line_2d(pos_a + perp, pos_b + perp, trail_color);
                gizmos.line_2d(pos_a, pos_b, trail_color);
                gizmos.line_2d(pos_a - perp, pos_b - perp, trail_color);
            }
        }
    }
}

fn apply_snapshots(
    mut commands: Commands,
    snapshots: Res<CarSnapshotResource>,
    selected: Res<SelectedDriver>,
    focus_mode: Res<FocusMode>,
    mut query: Query<(&CarMarker, &mut Transform, &mut Sprite, Option<&mut Visibility>)>,
) {
    if !snapshots.is_changed() {
        // still read, but we don't early-out based on Bevy change detection alone
    }

    let guard = snapshots.inner.lock().expect("snapshot lock poisoned");

    // Ensure we have one sprite per car in the latest snapshot; spawn missing ones
    use std::collections::HashSet;
    let mut existing: HashSet<String> = HashSet::new();
    for (marker, _, _, _) in query.iter_mut() {
        existing.insert(marker.code.clone());
    }
    for (code, _car) in guard.iter() {
        if !existing.contains(code) {
            let is_selected = Some(code) == selected.code.as_ref();
            let should_show = !focus_mode.enabled || is_selected;
            commands
                .spawn(SpriteBundle {
                    sprite: Sprite {
                        color: Color::WHITE,
                        custom_size: Some(Vec2::new(10.0, 10.0)),
                        ..default()
                    },
                    // Slightly above the track gizmos
                    transform: Transform::from_xyz(0.0, 0.0, 1.0),
                    visibility: if should_show {
                        Visibility::Visible
                    } else {
                        Visibility::Hidden
                    },
                    ..default()
                })
                .insert(CarMarker { code: code.clone() });
        }
    }

    // Update transforms and colors from latest snapshot
    for (marker, mut transform, mut sprite, visibility) in query.iter_mut() {
        if let Some(car) = guard.get(&marker.code) {
            // Map normalized [0,1] coords into a visible range
            let px = (car.x - 0.5) * 1000.0;
            let py = (car.y - 0.5) * 1000.0;
            transform.translation.x = px;
            transform.translation.y = py;

            // Check if this driver should be visible in focus mode
            let is_selected = Some(&marker.code) == selected.code.as_ref();
            let should_show = !focus_mode.enabled || is_selected;

            // Update visibility
            if let Some(mut vis) = visibility {
                *vis = if should_show {
                    Visibility::Visible
                } else {
                    Visibility::Hidden
                };
            }

            // Base color from team / driver code, with speed-based brightness tweak.
            let base = team_color(&marker.code);
            let speed_norm = (car.speed / 350.0).clamp(0.0, 1.0);
            let brightness = if is_selected {
                1.0 // highlight selected driver
            } else {
                0.6 + 0.4 * speed_norm
            };
            
            // Tyre compound visualization: add colored border or tint
            let compound_tint = match car.compound.as_str() {
                "SOFT" => Color::rgb(1.0, 0.0, 0.0),      // Red
                "MEDIUM" => Color::rgb(1.0, 1.0, 0.0),     // Yellow
                "HARD" => Color::rgb(1.0, 1.0, 1.0),       // White
                "INTERMEDIATE" => Color::rgb(0.0, 1.0, 1.0), // Cyan
                "WET" => Color::rgb(0.0, 0.0, 1.0),        // Blue
                _ => Color::rgb(0.5, 0.5, 0.5),            // Grey
            };
            
            // Blend team color with compound tint (10% compound, 90% team)
            sprite.color = Color::rgb(
                (base.r() * brightness * 0.9 + compound_tint.r() * 0.1).clamp(0.0, 1.0),
                (base.g() * brightness * 0.9 + compound_tint.g() * 0.1).clamp(0.0, 1.0),
                (base.b() * brightness * 0.9 + compound_tint.b() * 0.1).clamp(0.0, 1.0),
            );

            // Speed-based car size scaling (faster = slightly larger)
            let base_size = if is_selected { 16.0 } else { 10.0 };
            let speed_factor = 1.0 + (car.speed / 350.0).clamp(0.0, 1.0) * 0.3; // Up to 30% larger
            sprite.custom_size = Some(Vec2::new(base_size * speed_factor, base_size * speed_factor));
        }
        // Note: We don't remove cars that disappear from snapshot - they'll just stop updating
        // This is fine since the snapshot is cleared and repopulated each frame anyway
    }
}

#[derive(Component)]
struct HudText;

fn setup_hud(mut commands: Commands) {
    // Spawn a UI node with text in the top-left corner
    commands
        .spawn(NodeBundle {
            style: Style {
                position_type: PositionType::Absolute,
                left: Val::Px(10.0),
                top: Val::Px(10.0),
                padding: UiRect::all(Val::Px(8.0)),
                ..default()
            },
            background_color: Color::rgba(0.0, 0.0, 0.0, 0.6).into(),
            ..default()
        })
        .with_children(|parent| {
            parent.spawn(TextBundle::from_section(
                "",
                TextStyle {
                    font_size: 18.0,
                    color: Color::WHITE,
                    ..default()
                },
            )).insert(HudText);
        });
}

fn update_hud(
    session_res: Res<SessionInfoResource>,
    time_res: Res<PlaybackTimeResource>,
    selected: Res<SelectedDriver>,
    cars: Res<CarSnapshotResource>,
    camera_follow: Res<CameraFollow>,
    focus_mode: Res<FocusMode>,
    best_laps: Res<BestLapTimes>,
    mut query: Query<&mut Text, With<HudText>>,
) {
    let session_guard = session_res.inner.lock().expect("session lock poisoned");
    let time_guard = time_res.inner.lock().expect("time lock poisoned");
    let cars_guard = cars.inner.lock().expect("snapshot lock poisoned");

    // Build session name
    let session_name = if let (Some(year), Some(event), Some(session)) = (
        session_guard.year,
        &session_guard.event,
        &session_guard.session,
    ) {
        format!("{} {} - {}", year, event, session)
    } else {
        "No session loaded".to_string()
    };

    // Build time string (handle negative times gracefully)
    // Format: MM:SS.mm (minutes:seconds.hundredths)
    let current_t = time_guard.current_t.max(0.0);
    let total_secs = current_t as u32;
    let mins = total_secs / 60;
    let secs = total_secs % 60;
    let hundredths = ((current_t % 1.0) * 100.0) as u32;
    // Also show total duration if available
    let duration_str = if let Some(dur) = session_guard.duration_s {
        let dur_mins = (dur as u32) / 60;
        let dur_secs = (dur as u32) % 60;
        format!(" / {:02}:{:02}", dur_mins, dur_secs)
    } else {
        String::new()
    };
    let time_str = format!("Time: {:02}:{:02}.{:02}{}", mins, secs, hundredths, duration_str);

    // Build selected driver info
    let driver_info = if let Some(ref code) = selected.code {
        if let Some(car) = cars_guard.get(code) {
            // Get best lap time
            let best_lap_time = best_laps.best_laps.get(code).copied();
            let best_lap_str = if let Some(best) = best_lap_time {
                let best_secs = best as u32;
                let best_mins = best_secs / 60;
                let best_secs_rem = best_secs % 60;
                let best_hundredths = ((best % 1.0) * 100.0) as u32;
                format!("Best: {:02}:{:02}.{:02}", best_mins, best_secs_rem, best_hundredths)
            } else {
                "Best: --:--.--".to_string()
            };
            
            // Calculate position and gap
            let mut cars_sorted: Vec<(&String, &CarState)> = cars_guard.iter().collect();
            cars_sorted.sort_by(|a, b| {
                // Sort by lap number (descending), then by position
                match b.1.lap_number.cmp(&a.1.lap_number) {
                    std::cmp::Ordering::Equal => {
                        // Same lap: sort by distance (x*y as proxy)
                        let dist_a = a.1.x * a.1.y;
                        let dist_b = b.1.x * b.1.y;
                        dist_b.partial_cmp(&dist_a).unwrap_or(std::cmp::Ordering::Equal)
                    }
                    other => other,
                }
            });
            
            let position = cars_sorted.iter().position(|(c, _)| *c == code).map(|p| p + 1).unwrap_or(0);
            let gap_to_leader = if position > 1 && !cars_sorted.is_empty() {
                let leader = cars_sorted[0].1;
                // Simplified gap calculation
                format!("+{:.1}s", (car.lap_number as f32 - leader.lap_number as f32) * 90.0)
            } else {
                "Leader".to_string()
            };
            
            // Format lap time and sector times
            let lap_time_str = {
                let lap_secs = car.lap_time_s as u32;
                let lap_mins = lap_secs / 60;
                let lap_secs_rem = lap_secs % 60;
                let lap_hundredths = ((car.lap_time_s % 1.0) * 100.0) as u32;
                format!("{:02}:{:02}.{:02}", lap_mins, lap_secs_rem, lap_hundredths)
            };
            
            // Format sector times
            let format_sector = |s: f32| {
                if s >= 0.0 {
                    let secs = s as u32;
                    let hundredths = ((s % 1.0) * 100.0) as u32;
                    format!("{:02}.{:02}", secs, hundredths)
                } else {
                    "--.--".to_string()
                }
            };
            
            let sector1_str = format_sector(car.sector1_time_s);
            let sector2_str = format_sector(car.sector2_time_s);
            let sector3_str = format_sector(car.sector3_time_s);
            
            let lap_display = if car.lap_number > 0 {
                car.lap_number.to_string()
            } else {
                "?".to_string()
            };
            
            format!(
                "Driver: {} | P{} | Gap: {} | Lap: {} | Speed: {:.0} km/h\nGear: {} | Compound: {} | Throttle: {:.0}% | Brake: {:.0}%\nLap Time: {} | {}\nSectors: {} | {} | {}",
                code, position, gap_to_leader, lap_display, car.speed,
                car.gear, car.compound, car.throttle * 100.0, car.brake * 100.0,
                lap_time_str, best_lap_str,
                sector1_str, sector2_str, sector3_str
            )
        } else {
            format!("Driver: {} | Not in session", code)
        }
    } else {
        "No driver selected (← → to select)".to_string()
    };

    // Build mode indicators
    let mut modes = Vec::new();
    if camera_follow.enabled {
        modes.push("CAM FOLLOW");
    }
    if focus_mode.enabled {
        modes.push("FOCUS");
    }
    let mode_str = if modes.is_empty() {
        String::new()
    } else {
        format!("Modes: {}", modes.join(" | "))
    };

    let full_text = if mode_str.is_empty() {
        format!("{}\n{}\n{}", session_name, time_str, driver_info)
    } else {
        format!("{}\n{}\n{}\n{}", session_name, time_str, driver_info, mode_str)
    };

    for mut text in query.iter_mut() {
        text.sections[0].value = full_text.clone();
    }
}


fn setup_track_markers(_commands: Commands, _track: Res<TrackResource>) {
    // This will be populated when track data is available
    // For now, just create placeholder entities
}

fn setup_standings_overlay(mut commands: Commands) {
    commands
        .spawn(NodeBundle {
            style: Style {
                position_type: PositionType::Absolute,
                right: Val::Px(10.0),
                top: Val::Px(10.0),
                width: Val::Px(200.0),
                padding: UiRect::all(Val::Px(8.0)),
                flex_direction: FlexDirection::Column,
                ..default()
            },
            background_color: Color::rgba(0.0, 0.0, 0.0, 0.6).into(),
            ..default()
        })
        .with_children(|parent| {
            parent.spawn(TextBundle::from_section(
                "Standings",
                TextStyle {
                    font_size: 16.0,
                    color: Color::YELLOW,
                    ..default()
                },
            ));
            parent.spawn(TextBundle::from_section(
                "",
                TextStyle {
                    font_size: 14.0,
                    color: Color::WHITE,
                    ..default()
                },
            )).insert(StandingsOverlay);
        });
}

fn setup_telemetry_graph(mut commands: Commands) {
    commands
        .spawn(NodeBundle {
            style: Style {
                position_type: PositionType::Absolute,
                left: Val::Px(10.0),
                bottom: Val::Px(10.0),
                width: Val::Px(300.0),
                height: Val::Px(100.0),
                padding: UiRect::all(Val::Px(8.0)),
                ..default()
            },
            background_color: Color::rgba(0.0, 0.0, 0.0, 0.6).into(),
            ..default()
        })
        .with_children(|parent| {
            parent.spawn(TextBundle::from_section(
                "",
                TextStyle {
                    font_size: 12.0,
                    color: Color::WHITE,
                    ..default()
                },
            )).insert(TelemetryGraph);
        });
}

fn draw_track_markers(
    track: Res<TrackResource>,
    mut gizmos: Gizmos,
) {
    let guard = track.inner.lock().expect("track lock poisoned");
    if guard.len() < 3 {
        return;
    }
    
    // Draw sector markers (approximate: divide track into 3 equal parts)
    let sector1_end = guard.len() / 3;
    let sector2_end = (guard.len() * 2) / 3;
    
    // Draw sector 1 end marker
    if sector1_end < guard.len() {
        let pos = guard[sector1_end];
        gizmos.circle_2d(pos, 5.0, Color::rgba(1.0, 0.0, 0.0, 0.7)); // Red for S1
    }
    
    // Draw sector 2 end marker
    if sector2_end < guard.len() {
        let pos = guard[sector2_end];
        gizmos.circle_2d(pos, 5.0, Color::rgba(0.0, 1.0, 0.0, 0.7)); // Green for S2
    }
    
    // Draw start/finish line (first point)
    if !guard.is_empty() {
        let start_pos = guard[0];
        gizmos.line_2d(
            start_pos + Vec2::new(-10.0, 0.0),
            start_pos + Vec2::new(10.0, 0.0),
            Color::rgba(1.0, 1.0, 0.0, 0.9) // Yellow start/finish
        );
    }
}

fn draw_car_indicators(
    snapshots: Res<CarSnapshotResource>,
    selected: Res<SelectedDriver>,
    mut gizmos: Gizmos,
) {
    let guard = snapshots.inner.lock().expect("snapshot lock poisoned");
    
    for (code, car) in guard.iter() {
        let px = (car.x - 0.5) * 1000.0;
        let py = (car.y - 0.5) * 1000.0;
        let pos = Vec2::new(px, py);
        let is_selected = Some(code) == selected.code.as_ref();
        
        // Draw throttle indicator (green bar above car)
        if car.throttle > 0.01 {
            let throttle_height = car.throttle * 8.0;
            let throttle_start = pos + Vec2::new(0.0, 12.0);
            let throttle_end = throttle_start + Vec2::new(0.0, throttle_height);
            gizmos.line_2d(throttle_start, throttle_end, Color::rgba(0.0, 1.0, 0.0, 0.8));
        }
        
        // Draw brake indicator (red bar above car, to the right of throttle)
        if car.brake > 0.01 {
            let brake_height = car.brake * 8.0;
            let brake_start = pos + Vec2::new(6.0, 12.0);
            let brake_end = brake_start + Vec2::new(0.0, brake_height);
            gizmos.line_2d(brake_start, brake_end, Color::rgba(1.0, 0.0, 0.0, 0.8));
        }
        
        // Draw gear number (only for selected driver or all if zoomed in)
        if is_selected {
            // Draw gear number as a small circle with text indicator
            let gear_pos = pos + Vec2::new(0.0, -12.0);
            gizmos.circle_2d(gear_pos, 6.0, Color::rgba(0.2, 0.2, 0.2, 0.8));
            // Note: Gizmos doesn't support text, so we'll use a sprite-based approach
            // For now, just draw a colored circle (size indicates gear)
            let gear_size = (car.gear.max(0) as f32 + 1.0) * 0.8;
            gizmos.circle_2d(gear_pos, gear_size, Color::rgba(1.0, 1.0, 1.0, 0.9));
        }
    }
}

fn update_car_indicators(
    _commands: Commands,
    _snapshots: Res<CarSnapshotResource>,
    _selected: Res<SelectedDriver>,
    _throttle_query: Query<(Entity, &CarMarker), (With<ThrottleIndicator>, Without<BrakeIndicator>)>,
    _brake_query: Query<(Entity, &CarMarker), (With<BrakeIndicator>, Without<ThrottleIndicator>)>,
) {
    // Throttle/brake indicators are now drawn via gizmos in draw_car_indicators
    // This function is kept for future sprite-based indicators if needed
}

fn update_gear_text(
    _commands: Commands,
    _snapshots: Res<CarSnapshotResource>,
    _selected: Res<SelectedDriver>,
    _gear_query: Query<(Entity, &CarMarker), With<GearText>>,
) {
    // Gear indicators are now drawn via gizmos in draw_car_indicators
    // This function is kept for future text-based gear display if needed
}

fn update_standings(
    snapshots: Res<CarSnapshotResource>,
    mut standings: ResMut<RaceStandings>,
    mut query: Query<&mut Text, With<StandingsOverlay>>,
) {
    let guard = snapshots.inner.lock().expect("snapshot lock poisoned");
    
    // Calculate positions based on lap number and position on track
    // Simplified: sort by lap number (descending), then by distance along track
    let mut cars_with_pos: Vec<(String, i32, f32, f32)> = guard
        .iter()
        .map(|(code, car)| {
            // Estimate position: use x*y as a simple distance metric
            let dist = car.x * car.y;
            (code.clone(), car.lap_number, dist, car.lap_time_s)
        })
        .collect();
    
    // Sort by lap (descending), then by distance (descending for same lap)
    cars_with_pos.sort_by(|a, b| {
        match b.1.cmp(&a.1) {
            std::cmp::Ordering::Equal => b.2.partial_cmp(&a.2).unwrap_or(std::cmp::Ordering::Equal),
            other => other,
        }
    });
    
    standings.positions = cars_with_pos.iter().take(10).map(|(code, _, _, _)| code.clone()).collect();
    
    // Update standings text
    let standings_text = standings.positions
        .iter()
        .enumerate()
        .map(|(i, code)| format!("{}. {}", i + 1, code))
        .collect::<Vec<_>>()
        .join("\n");
    
    for mut text in query.iter_mut() {
        if text.sections.is_empty() {
            text.sections.push(TextSection::default());
        }
        text.sections[0].value = standings_text.clone();
    }
}

fn update_best_laps(
    snapshots: Res<CarSnapshotResource>,
    mut best_laps: ResMut<BestLapTimes>,
) {
    let guard = snapshots.inner.lock().expect("snapshot lock poisoned");
    
    for (code, car) in guard.iter() {
        if car.lap_time_s > 0.0 {
            let current_best = best_laps.best_laps.get(code).copied().unwrap_or(f32::MAX);
            if car.lap_time_s < current_best {
                best_laps.best_laps.insert(code.clone(), car.lap_time_s);
            }
        }
    }
}

fn update_telemetry_history(
    snapshots: Res<CarSnapshotResource>,
    time_res: Res<PlaybackTimeResource>,
    mut history: ResMut<TelemetryHistory>,
    selected: Res<SelectedDriver>,
) {
    let time_guard = time_res.inner.lock().expect("time lock poisoned");
    let cars_guard = snapshots.inner.lock().expect("snapshot lock poisoned");
    
    let current_t = time_guard.current_t;
    
    // Only track selected driver's telemetry
    if let Some(ref code) = selected.code {
        if let Some(car) = cars_guard.get(code) {
            let max_points = history.max_points; // Get before mutable borrow
            let entry = history.history.entry(code.clone()).or_insert_with(Vec::new);
            entry.push((current_t, car.speed, car.throttle, car.brake));
            
            // Keep only last max_points
            if entry.len() > max_points {
                entry.remove(0);
            }
        }
    }
}

fn draw_telemetry_graph(
    history: Res<TelemetryHistory>,
    selected: Res<SelectedDriver>,
    mut query: Query<&mut Text, With<TelemetryGraph>>,
) {
    if let Some(ref code) = selected.code {
        if let Some(data) = history.history.get(code) {
            if !data.is_empty() {
                // Get latest values
                let (_, speed, throttle, brake) = data.last().unwrap();
                let graph_text = format!(
                    "Speed: {:.0} km/h\nThrottle: {:.0}%\nBrake: {:.0}%",
                    speed, throttle * 100.0, brake * 100.0
                );
                
                for mut text in query.iter_mut() {
                    if text.sections.is_empty() {
                        text.sections.push(TextSection::default());
                    }
                    text.sections[0].value = graph_text.clone();
                }
            }
        }
    }
}

fn team_color(code: &str) -> Color {
    match code {
        // Approximate 2025 grid team colors
        "VER" | "LAW" => Color::rgb(0.0, 0.08, 0.4),      // Red Bull dark blue
        "NOR" | "PIA" => Color::rgb(1.0, 0.55, 0.0),      // McLaren papaya
        "LEC" | "SAI" => Color::rgb(0.8, 0.0, 0.0),       // Ferrari red
        "HAM" | "RUS" => Color::rgb(0.0, 0.82, 0.75),     // Mercedes teal
        "ALO" | "HAD" => Color::rgb(0.0, 0.44, 0.38),     // Aston green
        "OCO" | "GAS" => Color::rgb(0.1, 0.1, 0.7),       // Alpine blue
        "ALB" | "COL" => Color::rgb(0.0, 0.1, 0.5),       // Williams blue
        "TSU" | "BEA" => Color::rgb(0.2, 0.2, 0.6),       // RB blue-ish
        "HUL" | "ANT" => Color::rgb(0.0, 0.0, 0.0),       // Haas black
        _ => Color::rgb(0.9, 0.9, 0.9),                   // default light grey
    }
}


