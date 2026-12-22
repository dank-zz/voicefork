#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::fs;
use std::path::PathBuf;
use std::sync::Mutex;

use tauri::{AppHandle, Manager, State};
use voicefork_audio_devices::{list_devices, AudioDeviceInfo};
use voicefork_audio_engine::{
    start_passthrough, AudioConfig, AudioEffects, AudioPreset, PassthroughSession,
};

#[derive(Default)]
struct AudioState {
    session: Option<PassthroughSession>,
    effects: AudioEffects,
}

#[derive(Default)]
struct AppState {
    audio: Mutex<AudioState>,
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
    let mut audio = state
        .audio
        .lock()
        .map_err(|_| "Audio state lock is poisoned".to_owned())?;
    if let Some(session) = audio.session.as_ref() {
        return Ok(session.config);
    }

    let session = start_passthrough(input_device.as_deref(), output_device.as_deref())
        .map_err(|error| error.to_string())?;
    session
        .control
        .update_effects(audio.effects)
        .map_err(|error| error.to_string())?;
    let config = session.config;
    audio.session = Some(session);
    Ok(config)
}

#[tauri::command]
fn stop_audio(state: State<'_, AppState>) -> Result<(), String> {
    let mut audio = state
        .audio
        .lock()
        .map_err(|_| "Audio state lock is poisoned".to_owned())?;
    audio.session = None;
    Ok(())
}

#[tauri::command]
fn set_effects(effects: AudioEffects, state: State<'_, AppState>) -> Result<(), String> {
    let effects = effects.validated();
    let mut audio = state
        .audio
        .lock()
        .map_err(|_| "Audio state lock is poisoned".to_owned())?;
    if let Some(session) = audio.session.as_ref() {
        session
            .control
            .update_effects(effects)
            .map_err(|error| error.to_string())?;
    }
    audio.effects = effects;
    Ok(())
}

#[tauri::command]
fn get_audio_peak(state: State<'_, AppState>) -> Result<f32, String> {
    let audio = state
        .audio
        .lock()
        .map_err(|_| "Audio state lock is poisoned".to_owned())?;
    Ok(audio
        .session
        .as_ref()
        .map(|session| session.control.peak_level())
        .unwrap_or(0.0))
}

#[tauri::command]
fn get_effects(state: State<'_, AppState>) -> Result<AudioEffects, String> {
    let audio = state
        .audio
        .lock()
        .map_err(|_| "Audio state lock is poisoned".to_owned())?;
    Ok(audio.effects)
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
    set_effects(preset.effects, state)?;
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
    set_effects(preset.effects, state)?;
    Ok(preset.effects)
}

fn main() {
    tauri::Builder::default()
        .manage(AppState::default())
        .invoke_handler(tauri::generate_handler![
            list_audio_devices,
            start_audio,
            stop_audio,
            set_effects,
            get_effects,
            get_audio_peak,
            get_presets,
            apply_preset,
            save_preset,
            list_saved_presets,
            load_preset
        ])
        .run(tauri::generate_context!())
        .expect("error while running Voicefork desktop application");
}
