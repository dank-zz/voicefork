//! Audio device discovery for the Voicefork Rust Edition.

use cpal::traits::{DeviceTrait, HostTrait};
use serde::{Deserialize, Serialize};
use thiserror::Error;

/// The direction in which an audio device can be used.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum DeviceDirection {
    Input,
    Output,
}

/// A device discovered on the current audio host.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct AudioDeviceInfo {
    pub name: String,
    pub direction: DeviceDirection,
    pub is_default: bool,
}

/// Errors returned while querying the system audio host.
#[derive(Debug, Error)]
pub enum AudioDeviceError {
    #[error("could not enumerate input devices: {0}")]
    InputEnumeration(#[from] cpal::DevicesError),
    #[error("could not enumerate output devices: {0}")]
    OutputEnumeration(cpal::DevicesError),
}

/// Enumerate input and output devices exposed by the default CPAL host.
///
/// Device names are best-effort: a device whose name cannot be queried is
/// still returned with a diagnostic placeholder.
pub fn list_devices() -> Result<Vec<AudioDeviceInfo>, AudioDeviceError> {
    let host = cpal::default_host();
    let default_input = host
        .default_input_device()
        .and_then(|device| device.name().ok());
    let default_output = host
        .default_output_device()
        .and_then(|device| device.name().ok());

    let mut result = Vec::new();

    for device in host.input_devices()? {
        let name = device
            .name()
            .unwrap_or_else(|_| "Unknown input device".to_owned());
        result.push(AudioDeviceInfo {
            is_default: default_input.as_deref() == Some(name.as_str()),
            name,
            direction: DeviceDirection::Input,
        });
    }

    let output_devices = host
        .output_devices()
        .map_err(AudioDeviceError::OutputEnumeration)?;

    for device in output_devices {
        let name = device
            .name()
            .unwrap_or_else(|_| "Unknown output device".to_owned());
        result.push(AudioDeviceInfo {
            is_default: default_output.as_deref() == Some(name.as_str()),
            name,
            direction: DeviceDirection::Output,
        });
    }

    Ok(result)
}
