#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::fs;
use std::path::PathBuf;
use std::sync::mpsc::{self, Receiver, Sender};
use std::sync::Mutex;

use serde::Deserialize;
use serde_json::{json, Value};

use tauri::{AppHandle, Emitter, Manager, State};
use voicefork_ai_bridge::AiWorker;
use voicefork_audio_devices::{list_devices, AudioDeviceInfo};
use voicefork_audio_engine::{
    start_passthrough, AudioConfig, AudioEffects, AudioPreset, PassthroughSession,
};

enum AudioCommand {
    Start {
        input_device: Option<String>,
        output_device: Option<String>,
        reply: Sender<Result<AudioConfig, String>>,
    },
    Stop {
        reply: Sender<()>,
    },
    SetEffects {
        effects: AudioEffects,
        reply: Sender<Result<(), String>>,
    },
    GetEffects {
        reply: Sender<AudioEffects>,
    },
    GetPeak {
        reply: Sender<f32>,
    },
    GetConfig {
        reply: Sender<Option<AudioConfig>>,
    },
    PlaySound {
        samples: Vec<f32>,
        reply: Sender<Result<(), String>>,
    },
    StopSound {
        reply: Sender<()>,
    },
    SetSoundboardGain {
        gain: f32,
        reply: Sender<()>,
    },
}

struct AudioRuntime {
    sender: Sender<AudioCommand>,
}

impl Default for AudioRuntime {
    fn default() -> Self {
        let (sender, receiver) = mpsc::channel();
        std::thread::Builder::new()
            .name("voicefork-audio-owner".into())
            .spawn(move || audio_owner_thread(receiver))
            .expect("failed to start audio owner thread");
        Self { sender }
    }
}

impl AudioRuntime {
    fn start(
        &self,
        input_device: Option<String>,
        output_device: Option<String>,
    ) -> Result<AudioConfig, String> {
        let (reply, response) = mpsc::channel();
        self.sender
            .send(AudioCommand::Start {
                input_device,
                output_device,
                reply,
            })
            .map_err(|error| error.to_string())?;
        response.recv().map_err(|error| error.to_string())?
    }

    fn stop(&self) -> Result<(), String> {
        let (reply, response) = mpsc::channel();
        self.sender
            .send(AudioCommand::Stop { reply })
            .map_err(|error| error.to_string())?;
        response.recv().map_err(|error| error.to_string())
    }

    fn set_effects(&self, effects: AudioEffects) -> Result<(), String> {
        let (reply, response) = mpsc::channel();
        self.sender
            .send(AudioCommand::SetEffects { effects, reply })
            .map_err(|error| error.to_string())?;
        response.recv().map_err(|error| error.to_string())?
    }

    fn effects(&self) -> Result<AudioEffects, String> {
        let (reply, response) = mpsc::channel();
        self.sender
            .send(AudioCommand::GetEffects { reply })
            .map_err(|error| error.to_string())?;
        response.recv().map_err(|error| error.to_string())
    }

    fn peak(&self) -> Result<f32, String> {
        let (reply, response) = mpsc::channel();
        self.sender
            .send(AudioCommand::GetPeak { reply })
            .map_err(|error| error.to_string())?;
        response.recv().map_err(|error| error.to_string())
    }

    fn config(&self) -> Result<Option<AudioConfig>, String> {
        let (reply, response) = mpsc::channel();
        self.sender
            .send(AudioCommand::GetConfig { reply })
            .map_err(|error| error.to_string())?;
        response.recv().map_err(|error| error.to_string())
    }

    fn play_sound(&self, samples: Vec<f32>) -> Result<(), String> {
        let (reply, response) = mpsc::channel();
        self.sender
            .send(AudioCommand::PlaySound { samples, reply })
            .map_err(|error| error.to_string())?;
        response.recv().map_err(|error| error.to_string())?
    }

    fn stop_sound(&self) -> Result<(), String> {
        let (reply, response) = mpsc::channel();
        self.sender
            .send(AudioCommand::StopSound { reply })
            .map_err(|error| error.to_string())?;
        response.recv().map_err(|error| error.to_string())
    }

    fn set_soundboard_gain(&self, gain: f32) -> Result<(), String> {
        let (reply, response) = mpsc::channel();
        self.sender
            .send(AudioCommand::SetSoundboardGain { gain, reply })
            .map_err(|error| error.to_string())?;
        response.recv().map_err(|error| error.to_string())
    }
}

/// CPAL streams are intentionally created and destroyed on this dedicated
/// owner thread: CPAL's cross-platform Stream type is not Send on Windows.
fn audio_owner_thread(receiver: Receiver<AudioCommand>) {
    let mut session: Option<PassthroughSession> = None;
    let mut effects = AudioEffects::default();
    let mut soundboard_gain = 1.0_f32;

    while let Ok(command) = receiver.recv() {
        match command {
            AudioCommand::Start {
                input_device,
                output_device,
                reply,
            } => {
                let result = if let Some(active) = session.as_ref() {
                    Ok(active.config)
                } else {
                    match start_passthrough(input_device.as_deref(), output_device.as_deref()) {
                        Ok(new_session) => match new_session.control.update_effects(effects) {
                            Ok(()) => {
                                new_session.control.set_soundboard_gain(soundboard_gain);
                                let config = new_session.config;
                                session = Some(new_session);
                                Ok(config)
                            }
                            Err(error) => Err(error.to_string()),
                        },
                        Err(error) => Err(error.to_string()),
                    }
                };
                let _ = reply.send(result);
            }
            AudioCommand::Stop { reply } => {
                // Drop both CPAL streams on their owner thread.
                session = None;
                let _ = reply.send(());
            }
            AudioCommand::SetEffects {
                effects: requested,
                reply,
            } => {
                let requested = requested.validated();
                let result = session
                    .as_ref()
                    .map(|active| {
                        active
                            .control
                            .update_effects(requested)
                            .map_err(|error| error.to_string())
                    })
                    .unwrap_or(Ok(()));
                if result.is_ok() {
                    effects = requested;
                }
                let _ = reply.send(result);
            }
            AudioCommand::GetEffects { reply } => {
                let _ = reply.send(effects);
            }
            AudioCommand::GetPeak { reply } => {
                let peak = session
                    .as_ref()
                    .map(|active| active.control.peak_level())
                    .unwrap_or(0.0);
                let _ = reply.send(peak);
            }
            AudioCommand::GetConfig { reply } => {
                let config = session.as_ref().map(|active| active.config);
                let _ = reply.send(config);
            }
            AudioCommand::PlaySound { samples, reply } => {
                let result = session
                    .as_ref()
                    .ok_or_else(|| "Start audio monitoring before playing a sound".to_owned())
                    .and_then(|active| {
                        active
                            .control
                            .play_sound(&samples)
                            .map_err(|error| error.to_string())
                    });
                let _ = reply.send(result);
            }
            AudioCommand::StopSound { reply } => {
                if let Some(active) = session.as_ref() {
                    active.control.stop_sound();
                }
                let _ = reply.send(());
            }
            AudioCommand::SetSoundboardGain { gain, reply } => {
                soundboard_gain = if gain.is_finite() {
                    gain.clamp(0.0, 2.0)
                } else {
                    1.0
                };
                if let Some(active) = session.as_ref() {
                    active.control.set_soundboard_gain(soundboard_gain);
                }
                let _ = reply.send(());
            }
        }
    }

    // The channel closes when the application state is dropped. Keep the
    // CPAL stream lifetime on this thread through application shutdown.
    drop(session);
}

#[derive(Default)]
struct AppState {
    audio: AudioRuntime,
    ai: Mutex<Option<AiWorker>>,
}

fn ai_request(
    app: &AppHandle,
    state: &AppState,
    command: &str,
    payload: Value,
) -> Result<Value, String> {
    let mut guard = state
        .ai
        .lock()
        .map_err(|_| "AI worker state lock is poisoned".to_owned())?;
    let worker = guard
        .as_mut()
        .ok_or_else(|| "Python AI worker is not running".to_owned())?;
    worker
        .request(command, payload, |event| {
            let _ = app.emit("ai-worker-event", event);
        })
        .map_err(|error| error.to_string())
}

#[tauri::command]
fn start_ai_worker(
    python: Option<String>,
    project_root: Option<String>,
    state: State<'_, AppState>,
) -> Result<Value, String> {
    let mut guard = state
        .ai
        .lock()
        .map_err(|_| "AI worker state lock is poisoned".to_owned())?;
    if let Some(worker) = guard.as_mut() {
        if worker.is_running().map_err(|error| error.to_string())? {
            return worker.ping().map_err(|error| error.to_string());
        }
    }

    let python = python
        .filter(|value| !value.trim().is_empty())
        .unwrap_or_else(|| "python".to_owned());
    let root = project_root
        .filter(|value| !value.trim().is_empty())
        .map(PathBuf::from)
        .or_else(|| std::env::var_os("VOICEFORK_PYTHON_ROOT").map(PathBuf::from))
        .unwrap_or_else(|| PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../.."));
    let mut worker = AiWorker::spawn(python, root).map_err(|error| error.to_string())?;
    let handshake = worker.ping().map_err(|error| error.to_string())?;
    *guard = Some(worker);
    Ok(handshake)
}

#[tauri::command]
fn stop_ai_worker(state: State<'_, AppState>) -> Result<(), String> {
    let mut guard = state
        .ai
        .lock()
        .map_err(|_| "AI worker state lock is poisoned".to_owned())?;
    if let Some(mut worker) = guard.take() {
        worker.shutdown().map_err(|error| error.to_string())?;
    }
    Ok(())
}

#[tauri::command]
fn ai_worker_status(state: State<'_, AppState>) -> Result<bool, String> {
    let mut guard = state
        .ai
        .lock()
        .map_err(|_| "AI worker state lock is poisoned".to_owned())?;
    match guard.as_mut() {
        Some(worker) => worker.is_running().map_err(|error| error.to_string()),
        None => Ok(false),
    }
}

#[tauri::command]
fn ai_worker_torch_info(app: AppHandle, state: State<'_, AppState>) -> Result<Value, String> {
    ai_request(&app, &state, "torch_info", json!({}))
}

#[tauri::command]
fn ai_assets_status(app: AppHandle, state: State<'_, AppState>) -> Result<Value, String> {
    ai_request(&app, &state, "assets_status", json!({}))
}

#[tauri::command]
fn ai_list_voices(app: AppHandle, state: State<'_, AppState>) -> Result<Value, String> {
    ai_request(&app, &state, "list_voices", json!({}))
}

#[tauri::command]
fn ai_search_voices(
    app: AppHandle,
    query: String,
    limit: Option<u32>,
    state: State<'_, AppState>,
) -> Result<Value, String> {
    ai_request(
        &app,
        &state,
        "search_voices",
        json!({"query": query, "limit": limit.unwrap_or(30)}),
    )
}

#[tauri::command]
fn ai_list_repo_voices(
    app: AppHandle,
    repo_id: String,
    state: State<'_, AppState>,
) -> Result<Value, String> {
    ai_request(
        &app,
        &state,
        "list_repo_voices",
        json!({"repo_id": repo_id}),
    )
}

#[derive(Deserialize)]
#[serde(rename_all = "camelCase")]
struct InstallVoiceRequest {
    repo_id: String,
    path: String,
    index: Option<String>,
    size: Option<u64>,
    name: String,
    with_index: Option<bool>,
}

#[tauri::command]
fn ai_install_voice(
    app: AppHandle,
    request: InstallVoiceRequest,
    state: State<'_, AppState>,
) -> Result<Value, String> {
    ai_request(
        &app,
        &state,
        "install_voice",
        json!({
            "repo_id": request.repo_id,
            "path": request.path,
            "index": request.index,
            "size": request.size.unwrap_or(0),
            "name": request.name,
            "with_index": request.with_index.unwrap_or(true)
        }),
    )
}

#[tauri::command]
fn ai_install_local_voice(
    app: AppHandle,
    path: String,
    name: String,
    state: State<'_, AppState>,
) -> Result<Value, String> {
    ai_request(
        &app,
        &state,
        "install_local_voice",
        json!({"path": path, "name": name}),
    )
}

#[tauri::command]
fn ai_start_training(
    app: AppHandle,
    voice_name: String,
    preset: String,
    recordings: String,
    state: State<'_, AppState>,
) -> Result<Value, String> {
    ai_request(
        &app,
        &state,
        "start_training",
        json!({"voice_name": voice_name, "preset": preset, "recordings": recordings}),
    )
}

#[tauri::command]
fn ai_training_status(
    app: AppHandle,
    job_id: String,
    state: State<'_, AppState>,
) -> Result<Value, String> {
    ai_request(&app, &state, "training_status", json!({"job_id": job_id}))
}

#[tauri::command]
fn ai_cancel_training(
    app: AppHandle,
    job_id: String,
    state: State<'_, AppState>,
) -> Result<Value, String> {
    ai_request(&app, &state, "cancel_training", json!({"job_id": job_id}))
}

fn decode_wav_for_output(path: &str, config: AudioConfig) -> Result<Vec<f32>, String> {
    let mut reader =
        hound::WavReader::open(path).map_err(|error| format!("Cannot open WAV file: {error}"))?;
    let spec = reader.spec();
    let input_channels = spec.channels as usize;
    if input_channels == 0 || spec.sample_rate == 0 {
        return Err("WAV file has invalid channel or sample-rate metadata".into());
    }
    if reader.duration() as f64 / spec.sample_rate as f64 > 5.0 {
        return Err("Soundboard clips are limited to 5 seconds in this preview".into());
    }

    let input_samples = match spec.sample_format {
        hound::SampleFormat::Float => reader
            .samples::<f32>()
            .collect::<Result<Vec<_>, _>>()
            .map_err(|error| format!("Cannot decode WAV samples: {error}"))?,
        hound::SampleFormat::Int => {
            if spec.bits_per_sample == 0 || spec.bits_per_sample > 32 {
                return Err("Only integer WAV formats up to 32-bit are supported".into());
            }
            let scale = 2.0_f32.powi(spec.bits_per_sample as i32 - 1);
            reader
                .samples::<i32>()
                .map(|sample| sample.map(|value| value as f32 / scale))
                .collect::<Result<Vec<_>, _>>()
                .map_err(|error| format!("Cannot decode WAV samples: {error}"))?
        }
    };

    if input_samples.is_empty() || input_samples.len() % input_channels != 0 {
        return Err("WAV file contains no complete audio frames".into());
    }
    let input_frames = input_samples.len() / input_channels;
    if input_frames as f64 / spec.sample_rate as f64 > 5.0 {
        return Err("Soundboard clips are limited to 5 seconds in this preview".into());
    }

    let output_channels = config.channels as usize;
    let output_rate = config.output_sample_rate as f64;
    let input_rate = spec.sample_rate as f64;
    let output_frames = ((input_frames as f64 * output_rate / input_rate).ceil() as usize).max(1);
    let mut output = Vec::with_capacity(output_frames * output_channels);

    for output_frame in 0..output_frames {
        let source_position = output_frame as f64 * input_rate / output_rate;
        let left_frame = (source_position.floor() as usize).min(input_frames - 1);
        let right_frame = (left_frame + 1).min(input_frames - 1);
        let fraction = (source_position - left_frame as f64) as f32;

        if output_channels == 1 && input_channels > 1 {
            let mut mono = 0.0;
            let left_samples =
                &input_samples[left_frame * input_channels..(left_frame + 1) * input_channels];
            let right_samples =
                &input_samples[right_frame * input_channels..(right_frame + 1) * input_channels];
            for (&left, &right) in left_samples.iter().zip(right_samples) {
                mono += left + (right - left) * fraction;
            }
            let mono = mono / input_channels as f32;
            output.push(if mono.is_finite() {
                mono.clamp(-1.0, 1.0)
            } else {
                0.0
            });
        } else {
            for channel in 0..output_channels {
                let source_channel = if input_channels == 1 {
                    0
                } else {
                    channel % input_channels
                };
                let left = input_samples[left_frame * input_channels + source_channel];
                let right = input_samples[right_frame * input_channels + source_channel];
                let sample = left + (right - left) * fraction;
                output.push(if sample.is_finite() {
                    sample.clamp(-1.0, 1.0)
                } else {
                    0.0
                });
            }
        }
    }

    Ok(output)
}

fn preset_directory(app: &AppHandle) -> Result<PathBuf, String> {
    let directory = app
        .path()
        .app_config_dir()
        .map_err(|error| format!("Cannot locate application config directory: {error}"))?
        .join("presets");
    fs::create_dir_all(&directory)
        .map_err(|error| format!("Cannot create preset directory: {error}"))?;
    Ok(directory)
}

fn preset_path(app: &AppHandle, name: &str) -> Result<PathBuf, String> {
    let name = name.trim();
    if name.is_empty()
        || name.len() > 48
        || !name.chars().all(|character| {
            character.is_ascii_alphanumeric() || character == '-' || character == '_'
        })
    {
        return Err("Preset name may contain only Latin letters, numbers, - and _ (max 48)".into());
    }
    Ok(preset_directory(app)?.join(format!("{name}.json")))
}

#[tauri::command]
fn list_audio_devices() -> Result<Vec<AudioDeviceInfo>, String> {
    list_devices().map_err(|error| error.to_string())
}

#[tauri::command]
fn start_audio(
    input_device: Option<String>,
    output_device: Option<String>,
    state: State<'_, AppState>,
) -> Result<AudioConfig, String> {
    state.audio.start(input_device, output_device)
}

#[tauri::command]
fn stop_audio(state: State<'_, AppState>) -> Result<(), String> {
    state.audio.stop()
}

#[tauri::command]
fn set_effects(effects: AudioEffects, state: State<'_, AppState>) -> Result<(), String> {
    state.audio.set_effects(effects)
}

#[tauri::command]
fn get_effects(state: State<'_, AppState>) -> Result<AudioEffects, String> {
    state.audio.effects()
}

#[tauri::command]
fn get_audio_peak(state: State<'_, AppState>) -> Result<f32, String> {
    state.audio.peak()
}

#[tauri::command]
fn play_sound(path: String, state: State<'_, AppState>) -> Result<(), String> {
    let config = state
        .audio
        .config()?
        .ok_or_else(|| "Start audio monitoring before playing a sound".to_owned())?;
    let samples = decode_wav_for_output(&path, config)?;
    state.audio.play_sound(samples)
}

#[tauri::command]
fn stop_sound(state: State<'_, AppState>) -> Result<(), String> {
    state.audio.stop_sound()
}

#[tauri::command]
fn set_soundboard_gain(gain: f32, state: State<'_, AppState>) -> Result<(), String> {
    state.audio.set_soundboard_gain(gain)
}

#[tauri::command]
fn get_presets() -> Vec<AudioPreset> {
    AudioPreset::built_in()
}

#[tauri::command]
fn apply_preset(name: String, state: State<'_, AppState>) -> Result<AudioEffects, String> {
    let preset = AudioPreset::built_in()
        .into_iter()
        .find(|preset| preset.name.eq_ignore_ascii_case(&name))
        .ok_or_else(|| format!("Unknown built-in preset: {name}"))?;
    state.audio.set_effects(preset.effects)?;
    Ok(preset.effects)
}

#[tauri::command]
fn save_preset(app: AppHandle, name: String, effects: AudioEffects) -> Result<(), String> {
    let path = preset_path(&app, &name)?;
    AudioPreset::new(name, effects)
        .save_to_file(path)
        .map_err(|error| error.to_string())
}

#[tauri::command]
fn list_saved_presets(app: AppHandle) -> Result<Vec<String>, String> {
    let directory = preset_directory(&app)?;
    let entries = fs::read_dir(directory).map_err(|error| error.to_string())?;
    let mut names = Vec::new();
    for entry in entries.flatten() {
        let path = entry.path();
        if path.extension().and_then(|extension| extension.to_str()) == Some("json") {
            if let Some(name) = path.file_stem().and_then(|stem| stem.to_str()) {
                names.push(name.to_owned());
            }
        }
    }
    names.sort();
    Ok(names)
}

#[tauri::command]
fn load_preset(
    app: AppHandle,
    name: String,
    state: State<'_, AppState>,
) -> Result<AudioEffects, String> {
    let path = preset_path(&app, &name)?;
    let preset = AudioPreset::load_from_file(path).map_err(|error| error.to_string())?;
    state.audio.set_effects(preset.effects)?;
    Ok(preset.effects)
}

fn main() {
    tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .manage(AppState::default())
        .invoke_handler(tauri::generate_handler![
            list_audio_devices,
            start_audio,
            stop_audio,
            set_effects,
            get_effects,
            get_audio_peak,
            play_sound,
            stop_sound,
            set_soundboard_gain,
            get_presets,
            apply_preset,
            save_preset,
            list_saved_presets,
            load_preset,
            start_ai_worker,
            stop_ai_worker,
            ai_worker_status,
            ai_worker_torch_info,
            ai_assets_status,
            ai_list_voices,
            ai_search_voices,
            ai_list_repo_voices,
            ai_install_voice,
            ai_install_local_voice,
            ai_start_training,
            ai_training_status,
            ai_cancel_training
        ])
        .run(tauri::generate_context!())
        .expect("error while running Voicefork desktop application");
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn wav_decoder_resamples_and_duplicates_mono_audio() {
        let path =
            std::env::temp_dir().join(format!("voicefork-wav-test-{}.wav", std::process::id()));
        let spec = hound::WavSpec {
            channels: 1,
            sample_rate: 8_000,
            bits_per_sample: 16,
            sample_format: hound::SampleFormat::Int,
        };
        let mut writer = hound::WavWriter::create(&path, spec).unwrap();
        writer.write_sample(16_384_i16).unwrap();
        writer.finalize().unwrap();

        let config = AudioConfig {
            sample_rate: 8_000,
            output_sample_rate: 16_000,
            channels: 2,
            input_channels: 1,
            block_frames: 256,
        };
        let samples = decode_wav_for_output(path.to_str().unwrap(), config).unwrap();
        assert_eq!(samples.len(), 4);
        assert!(samples.iter().all(|sample| (*sample - 0.5).abs() < 1.0e-5));
        fs::remove_file(path).unwrap();
    }

    #[test]
    fn audio_owner_thread_handles_queries_and_stops_cleanly() {
        let (sender, receiver) = mpsc::channel();
        let worker = std::thread::spawn(move || audio_owner_thread(receiver));

        let (reply, response) = mpsc::channel();
        sender.send(AudioCommand::GetEffects { reply }).unwrap();
        assert_eq!(response.recv().unwrap(), AudioEffects::default());

        let (reply, response) = mpsc::channel();
        sender.send(AudioCommand::GetPeak { reply }).unwrap();
        assert_eq!(response.recv().unwrap(), 0.0);

        let (reply, response) = mpsc::channel();
        sender.send(AudioCommand::Stop { reply }).unwrap();
        response.recv().unwrap();

        drop(sender);
        worker.join().unwrap();
    }
}
