//! Named effect presets and JSON persistence. File I/O is intended for UI/control threads.
use std::fs;
use std::path::Path;

use serde::{Deserialize, Serialize};
use thiserror::Error;

use crate::{AudioControl, AudioControlError, AudioEffects};

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct AudioPreset {
    pub name: String,
    pub effects: AudioEffects,
}

#[derive(Debug, Error)]
pub enum PresetError {
    #[error("preset file I/O failed: {0}")]
    Io(#[from] std::io::Error),
    #[error("preset JSON is invalid: {0}")]
    Json(#[from] serde_json::Error),
    #[error("audio control queue is full; try applying the preset again")]
    ControlQueueFull,
}

impl From<AudioControlError> for PresetError {
    fn from(_: AudioControlError) -> Self {
        Self::ControlQueueFull
    }
}

impl AudioPreset {
    pub fn new(name: impl Into<String>, effects: AudioEffects) -> Self {
        Self {
            name: name.into(),
            effects: effects.validated(),
        }
    }

    /// Save a preset as human-readable JSON. Call outside the audio callback.
    pub fn save_to_file(&self, path: impl AsRef<Path>) -> Result<(), PresetError> {
        let json = serde_json::to_string_pretty(self)?;
        fs::write(path, json)?;
        Ok(())
    }

    /// Load and validate a preset from JSON. Call outside the audio callback.
    pub fn load_from_file(path: impl AsRef<Path>) -> Result<Self, PresetError> {
        let mut preset: Self = serde_json::from_slice(&fs::read(path)?)?;
        preset.effects = preset.effects.validated();
        Ok(preset)
    }

    /// Queue the preset for application by the running audio stream.
    pub fn apply(&self, control: &AudioControl) -> Result<(), PresetError> {
        control.update_effects(self.effects)?;
        Ok(())
    }

    pub fn built_in() -> Vec<Self> {
        vec![
            Self::new("Clean", AudioEffects::default()),
            Self::new(
                "Radio",
                AudioEffects {
                    equalizer_enabled: true,
                    eq_low_db: -5.0,
                    eq_mid_db: 3.0,
                    eq_high_db: 2.0,
                    compressor_enabled: true,
                    compressor_threshold_db: -22.0,
                    compressor_ratio: 3.5,
                    compressor_makeup_db: 2.0,
                    ..AudioEffects::default()
                },
            ),
            Self::new(
                "Warm",
                AudioEffects {
                    equalizer_enabled: true,
                    eq_low_db: 3.0,
                    eq_mid_db: 1.0,
                    eq_high_db: -3.0,
                    ..AudioEffects::default()
                },
            ),
            Self::new(
                "Broadcast",
                AudioEffects {
                    noise_gate_enabled: true,
                    noise_gate_threshold_db: -52.0,
                    equalizer_enabled: true,
                    eq_low_db: -2.0,
                    eq_mid_db: 2.5,
                    eq_high_db: 2.0,
                    compressor_enabled: true,
                    compressor_threshold_db: -20.0,
                    compressor_ratio: 4.0,
                    compressor_makeup_db: 3.0,
                    ..AudioEffects::default()
                },
            ),
        ]
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn built_in_presets_have_unique_names() {
        let presets = AudioPreset::built_in();
        assert_eq!(presets.len(), 4);
        assert_ne!(presets[0].name, presets[1].name);
    }

    #[test]
    fn preset_json_round_trip() {
        let preset = AudioPreset::new(
            "Test",
            AudioEffects {
                gain: 1.25,
                compressor_enabled: true,
                ..AudioEffects::default()
            },
        );
        let json = serde_json::to_string(&preset).unwrap();
        let decoded: AudioPreset = serde_json::from_str(&json).unwrap();
        assert_eq!(decoded, preset);
    }

    #[test]
    fn loaded_settings_are_sanitized() {
        let json = r#"{"name":"unsafe","effects":{"gain":999.0,"noise_gate_enabled":false,"noise_gate_threshold_db":-48.0,"gate_attack_ms":5.0,"gate_release_ms":100.0,"equalizer_enabled":false,"eq_low_db":0.0,"eq_mid_db":0.0,"eq_high_db":0.0,"compressor_enabled":false,"compressor_threshold_db":-18.0,"compressor_ratio":3.0,"compressor_attack_ms":10.0,"compressor_release_ms":100.0,"compressor_makeup_db":0.0}}"#;
        let mut preset: AudioPreset = serde_json::from_str(json).unwrap();
        preset.effects = preset.effects.validated();
        assert_eq!(preset.effects.gain, 4.0);
    }
}
