//! Real-time audio primitives and the first CPAL-backed audio path.
//! The stream callbacks use a bounded lock-free queue and never allocate, lock,
//! log, perform I/O, or call into Python.

use std::sync::Arc;

use cpal::traits::{DeviceTrait, HostTrait, StreamTrait};
use cpal::{SampleFormat, Stream};
use crossbeam_queue::ArrayQueue;
use thiserror::Error;

/// Configuration shared by the audio pipeline.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct AudioConfig {
    pub sample_rate: u32,
    pub channels: u16,
    pub block_frames: usize,
}

impl Default for AudioConfig {
    fn default() -> Self {
        Self {
            sample_rate: 48_000,
            channels: 1,
            block_frames: 256,
        }
    }
}

/// Errors raised while opening or starting the default-device passthrough.
#[derive(Debug, Error)]
pub enum AudioEngineError {
    #[error("no default input audio device is available")]
    NoInputDevice,
    #[error("no default output audio device is available")]
    NoOutputDevice,
    #[error("could not read the default input configuration: {0}")]
    InputConfig(#[from] cpal::DefaultStreamConfigError),
    #[error("could not read the default output configuration: {0}")]
    OutputConfig(cpal::DefaultStreamConfigError),
    #[error("input and output formats must both be f32")]
    UnsupportedSampleFormat,
    #[error("input and output must use the same sample rate and channel count")]
    IncompatibleDevices,
    #[error("could not build the input stream: {0}")]
    BuildInput(#[source] cpal::BuildStreamError),
    #[error("could not build the output stream: {0}")]
    BuildOutput(#[source] cpal::BuildStreamError),
    #[error("could not start the input stream: {0}")]
    StartInput(#[source] cpal::PlayStreamError),
    #[error("could not start the output stream: {0}")]
    StartOutput(#[source] cpal::PlayStreamError),
}

/// A running default-device microphone-to-speaker passthrough.
///
/// Keep this value alive to keep both streams running. Dropping it closes them.
pub struct PassthroughSession {
    _input: Stream,
    _output: Stream,
    pub config: AudioConfig,
}

/// Open and start a low-latency passthrough on the system's default devices.
///
/// This initial implementation intentionally requires matching f32 device
/// formats. Resampling and integer-format conversion will be added as a
/// separate, tested stage rather than hidden inside the real-time callback.
pub fn start_default_passthrough() -> Result<PassthroughSession, AudioEngineError> {
    let host = cpal::default_host();
    let input_device = host
        .default_input_device()
        .ok_or(AudioEngineError::NoInputDevice)?;
    let output_device = host
        .default_output_device()
        .ok_or(AudioEngineError::NoOutputDevice)?;

    let input_supported = input_device.default_input_config()?;
    let output_supported = output_device
        .default_output_config()
        .map_err(AudioEngineError::OutputConfig)?;

    if input_supported.sample_format() != SampleFormat::F32
        || output_supported.sample_format() != SampleFormat::F32
    {
        return Err(AudioEngineError::UnsupportedSampleFormat);
    }

    let input_config = input_supported.config();
    let output_config = output_supported.config();
    if input_config.sample_rate != output_config.sample_rate
        || input_config.channels != output_config.channels
    {
        return Err(AudioEngineError::IncompatibleDevices);
    }

    let config = AudioConfig {
        sample_rate: input_config.sample_rate.0,
        channels: input_config.channels,
        block_frames: 256,
    };

    // A few hundred milliseconds of headroom at common sample rates.
    let queue = Arc::new(ArrayQueue::<f32>::new(
        (config.sample_rate as usize * config.channels as usize / 2).max(2048),
    ));

    let input_queue = Arc::clone(&queue);
    let input = input_device
        .build_input_stream(
            &input_config,
            move |samples: &[f32], _| {
                for sample in samples {
                    // On overflow, drop the newest sample; never wait in the callback.
                    let _ = input_queue.push(*sample);
                }
            },
            |_| {},
            None,
        )
        .map_err(AudioEngineError::BuildInput)?;

    let output = output_device
        .build_output_stream(
            &output_config,
            move |samples: &mut [f32], _| {
                for sample in samples {
                    *sample = queue.pop().unwrap_or(0.0);
                }
            },
            |_| {},
            None,
        )
        .map_err(AudioEngineError::BuildOutput)?;

    input.play().map_err(AudioEngineError::StartInput)?;
    output.play().map_err(AudioEngineError::StartOutput)?;

    Ok(PassthroughSession {
        _input: input,
        _output: output,
        config,
    })
}

/// Copy a block to the output, zero-filling any remaining output samples.
pub fn passthrough_block(input: &[f32], output: &mut [f32]) {
    let copied = input.len().min(output.len());
    output[..copied].copy_from_slice(&input[..copied]);
    output[copied..].fill(0.0);
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn default_audio_config_uses_48khz_mono_and_256_frames() {
        assert_eq!(
            AudioConfig::default(),
            AudioConfig {
                sample_rate: 48_000,
                channels: 1,
                block_frames: 256,
            }
        );
    }

    #[test]
    fn passthrough_copies_input_and_zero_fills_tail() {
        let input = [0.25, -0.5, 1.0];
        let mut output = [0.0; 5];
        passthrough_block(&input, &mut output);
        assert_eq!(output, [0.25, -0.5, 1.0, 0.0, 0.0]);
    }

    #[test]
    fn passthrough_truncates_when_output_is_smaller() {
        let input = [0.1, 0.2, 0.3];
        let mut output = [0.0; 2];
        passthrough_block(&input, &mut output);
        assert_eq!(output, [0.1, 0.2]);
    }
}
