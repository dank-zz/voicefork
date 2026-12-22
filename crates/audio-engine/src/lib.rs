//! Real-time audio primitives and the first CPAL-backed audio path.
//! Stream callbacks use a bounded lock-free queue and preallocated resampler
//! state. They never allocate, lock, log, perform I/O, or call into Python.

use std::sync::atomic::{AtomicU32, Ordering};
use std::sync::Arc;

use cpal::traits::{DeviceTrait, HostTrait, StreamTrait};
use cpal::{SampleFormat, Stream, StreamConfig};
use crossbeam_queue::ArrayQueue;
use serde::{Deserialize, Serialize};
use thiserror::Error;

mod dsp;
pub mod presets;
pub use dsp::{AudioEffects, AudioProcessor};
pub use presets::{AudioPreset, PresetError};

/// Lock-free control handle for changing effects while the stream is running.
#[derive(Clone)]
pub struct AudioControl {
    updates: Arc<ArrayQueue<AudioEffects>>,
    peak_level: Arc<AtomicU32>,
    soundboard: Arc<ArrayQueue<f32>>,
    soundboard_gain: Arc<AtomicU32>,
}

#[derive(Debug, Error, Clone, Copy, PartialEq, Eq)]
pub enum SoundboardError {
    #[error("sound clip does not fit in the soundboard buffer")]
    BufferFull,
}

#[derive(Debug, Error, Clone, Copy, PartialEq, Eq)]
pub enum AudioControlError {
    #[error("audio settings queue is full; retry the update")]
    QueueFull,
}

impl AudioControl {
    pub fn peak_level(&self) -> f32 {
        f32::from_bits(self.peak_level.load(Ordering::Relaxed)).clamp(0.0, 1.0)
    }

    /// Queue a pre-decoded, output-format PCM clip for mixing into the stream.
    /// The clip is appended from the control thread, never from the audio callback.
    pub fn play_sound(&self, samples: &[f32]) -> Result<(), SoundboardError> {
        if samples.len() > self.soundboard.capacity() - self.soundboard.len() {
            return Err(SoundboardError::BufferFull);
        }
        for sample in samples {
            let sample = if sample.is_finite() {
                sample.clamp(-1.0, 1.0)
            } else {
                0.0
            };
            if self.soundboard.push(sample).is_err() {
                return Err(SoundboardError::BufferFull);
            }
        }
        Ok(())
    }

    /// Clear queued soundboard audio without touching the microphone stream.
    pub fn stop_sound(&self) {
        while self.soundboard.pop().is_some() {}
    }

    /// Set soundboard playback gain from 0.0 (muted) to 2.0 (200%).
    pub fn set_soundboard_gain(&self, gain: f32) {
        let gain = if gain.is_finite() {
            gain.clamp(0.0, 2.0)
        } else {
            1.0
        };
        self.soundboard_gain
            .store(gain.to_bits(), Ordering::Relaxed);
    }

    /// Queue a complete settings snapshot. The audio callback consumes it
    /// without locking or allocating; the stream is not restarted.
    pub fn update_effects(&self, effects: AudioEffects) -> Result<(), AudioControlError> {
        let effects = effects.validated();
        // Prefer the newest complete snapshot. If the small queue is full,
        // discard one stale pending snapshot and retry a bounded number of times.
        let mut pending = effects;
        for _ in 0..8 {
            match self.updates.push(pending) {
                Ok(()) => return Ok(()),
                Err(value) => {
                    pending = value;
                    let _ = self.updates.pop();
                }
            }
        }
        Err(AudioControlError::QueueFull)
    }
}

/// Configuration shared by the audio pipeline.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
pub struct AudioConfig {
    /// Capture device sample rate.
    pub sample_rate: u32,
    /// Playback device sample rate.
    pub output_sample_rate: u32,
    /// Number of channels delivered to the output device.
    pub channels: u16,
    /// Number of channels captured from the input device.
    pub input_channels: u16,
    pub block_frames: usize,
}

impl Default for AudioConfig {
    fn default() -> Self {
        Self {
            sample_rate: 48_000,
            output_sample_rate: 48_000,
            channels: 1,
            input_channels: 1,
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
    #[error("input audio device was not found: {0}")]
    InputDeviceNotFound(String),
    #[error("output audio device was not found: {0}")]
    OutputDeviceNotFound(String),
    #[error("could not enumerate input audio devices: {0}")]
    InputEnumeration(#[from] cpal::DevicesError),
    #[error("could not enumerate output audio devices: {0}")]
    OutputEnumeration(cpal::DevicesError),
    #[error("could not read the default input configuration: {0}")]
    InputConfig(#[from] cpal::DefaultStreamConfigError),
    #[error("could not read the default output configuration: {0}")]
    OutputConfig(cpal::DefaultStreamConfigError),
    #[error("unsupported input or output sample format")]
    UnsupportedSampleFormat,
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
    pub control: AudioControl,
}

/// Stateful, allocation-free linear sample-rate converter for interleaved audio.
struct LinearResampler {
    input_channels: usize,
    output_channels: usize,
    input_per_output: f64,
    phase: f64,
    previous: Vec<f32>,
    next: Vec<f32>,
    initialized: bool,
}

impl LinearResampler {
    fn new(
        input_rate: u32,
        output_rate: u32,
        input_channels: usize,
        output_channels: usize,
    ) -> Self {
        Self {
            input_channels,
            output_channels,
            input_per_output: input_rate as f64 / output_rate as f64,
            phase: 0.0,
            previous: vec![0.0; input_channels],
            next: vec![0.0; input_channels],
            initialized: false,
        }
    }

    fn read_frame(queue: &ArrayQueue<f32>, frame: &mut [f32]) {
        for sample in frame {
            *sample = queue.pop().unwrap_or(0.0);
        }
    }

    /// Write one interleaved output frame. The destination is preallocated by
    /// the stream builder and the method performs no heap allocation.
    fn process_frame(&mut self, queue: &ArrayQueue<f32>, output: &mut [f32]) {
        if !self.initialized {
            Self::read_frame(queue, &mut self.previous);
            Self::read_frame(queue, &mut self.next);
            self.initialized = true;
        }

        if output.len() != self.output_channels {
            output.fill(0.0);
            return;
        }

        if self.output_channels == 1 && self.input_channels > 1 {
            let mut mono = 0.0;
            for (&previous, &next) in self.previous.iter().zip(&self.next) {
                mono += previous + (next - previous) * self.phase as f32;
            }
            output[0] = mono / self.input_channels as f32;
        } else {
            for (channel, sample) in output.iter_mut().enumerate() {
                let input_channel = if self.input_channels == 1 {
                    0
                } else {
                    channel % self.input_channels
                };
                let a = self.previous[input_channel];
                let b = self.next[input_channel];
                *sample = a + (b - a) * self.phase as f32;
            }
        }

        self.phase += self.input_per_output;
        while self.phase >= 1.0 {
            self.previous.copy_from_slice(&self.next);
            Self::read_frame(queue, &mut self.next);
            self.phase -= 1.0;
        }
    }
}

fn input_f32(sample: f32) -> f32 {
    sample
}

fn input_i16(sample: i16) -> f32 {
    sample as f32 / 32_768.0
}

fn input_u16(sample: u16) -> f32 {
    (sample as f32 - 32_768.0) / 32_768.0
}

fn output_f32(sample: f32) -> f32 {
    sample.clamp(-1.0, 1.0)
}

fn output_i16(sample: f32) -> i16 {
    let sample = sample.clamp(-1.0, 1.0);
    if sample < 0.0 {
        (sample * 32_768.0).round() as i16
    } else {
        (sample * 32_767.0).round() as i16
    }
}

fn output_u16(sample: f32) -> u16 {
    ((sample.clamp(-1.0, 1.0) * 0.5 + 0.5) * 65_535.0).round() as u16
}

fn push_latest(queue: &ArrayQueue<f32>, sample: f32) {
    if let Err(sample) = queue.push(sample) {
        // Keep the stream close to real time: discard one stale sample and retry.
        let _ = queue.pop();
        let _ = queue.push(sample);
    }
}

fn build_input_stream<T>(
    device: &cpal::Device,
    config: &StreamConfig,
    queue: Arc<ArrayQueue<f32>>,
    convert: fn(T) -> f32,
) -> Result<Stream, cpal::BuildStreamError>
where
    T: cpal::SizedSample + Copy + Send + 'static,
{
    device.build_input_stream(
        config,
        move |samples: &[T], _| {
            for &sample in samples {
                // Overflow drops one stale sample; the callback never waits.
                push_latest(&queue, convert(sample));
            }
        },
        |_| {},
        None,
    )
}

struct OutputStreamPipeline {
    input_rate: u32,
    output_rate: u32,
    input_channels: usize,
    output_channels: usize,
    controls: Arc<ArrayQueue<AudioEffects>>,
    peak_level: Arc<AtomicU32>,
    soundboard: Arc<ArrayQueue<f32>>,
    soundboard_gain: Arc<AtomicU32>,
}

fn build_output_stream<T>(
    device: &cpal::Device,
    config: &StreamConfig,
    queue: Arc<ArrayQueue<f32>>,
    pipeline: OutputStreamPipeline,
    convert: fn(f32) -> T,
) -> Result<Stream, cpal::BuildStreamError>
where
    T: cpal::SizedSample + Copy + Send + 'static,
{
    let OutputStreamPipeline {
        input_rate,
        output_rate,
        input_channels,
        output_channels,
        controls,
        peak_level,
        soundboard,
        soundboard_gain,
    } = pipeline;
    let mut resampler =
        LinearResampler::new(input_rate, output_rate, input_channels, output_channels);
    let mut processor = AudioProcessor::new(AudioEffects::default(), output_rate, output_channels);
    // Allocate scratch space once, before the real-time callback starts.
    let mut frame = vec![0.0_f32; output_channels];

    device.build_output_stream(
        config,
        move |samples: &mut [T], _| {
            // Drain at most the queue capacity so a concurrent UI producer
            // can never make this real-time callback spin indefinitely.
            for _ in 0..8 {
                match controls.pop() {
                    Some(settings) => processor.set_settings(settings),
                    None => break,
                }
            }
            for output_frame in samples.chunks_mut(output_channels) {
                if output_frame.len() != output_channels {
                    for sample in output_frame {
                        *sample = convert(0.0);
                    }
                    continue;
                }

                resampler.process_frame(&queue, &mut frame);
                processor.process_frame(&mut frame);
                let sound_gain =
                    f32::from_bits(soundboard_gain.load(Ordering::Relaxed)).clamp(0.0, 2.0);
                for sample in &mut frame {
                    let sound = soundboard.pop().unwrap_or(0.0);
                    *sample = (*sample + sound * sound_gain).clamp(-1.0, 1.0);
                }
                let peak = frame
                    .iter()
                    .fold(0.0_f32, |current, sample| current.max(sample.abs()));
                peak_level.store(peak.to_bits(), Ordering::Relaxed);
                for (destination, source) in output_frame.iter_mut().zip(frame.iter()) {
                    *destination = convert(*source);
                }
            }
        },
        |_| {},
        None,
    )
}

/// Open and start a low-latency passthrough on the system's default devices.
///
/// Supports f32, i16 and u16 sample formats. Different input/output sample
/// rates are bridged with a streaming linear interpolator. Channel counts must
/// match. Linear interpolation is a simple first resampler; a higher-quality
/// band-limited resampler can replace it in a later DSP milestone.
pub fn start_default_passthrough() -> Result<PassthroughSession, AudioEngineError> {
    start_passthrough(None, None)
}

/// Start monitoring using selected device names, or the system defaults when
/// a selection is omitted. Names come from the current host's device listing.
pub fn start_passthrough(
    input_device_name: Option<&str>,
    output_device_name: Option<&str>,
) -> Result<PassthroughSession, AudioEngineError> {
    let host = cpal::default_host();
    let input_device = match input_device_name {
        Some(name) => host
            .input_devices()?
            .find(|device| device.name().ok().as_deref() == Some(name))
            .ok_or_else(|| AudioEngineError::InputDeviceNotFound(name.to_owned()))?,
        None => host
            .default_input_device()
            .ok_or(AudioEngineError::NoInputDevice)?,
    };
    let output_device = match output_device_name {
        Some(name) => host
            .output_devices()
            .map_err(AudioEngineError::OutputEnumeration)?
            .find(|device| device.name().ok().as_deref() == Some(name))
            .ok_or_else(|| AudioEngineError::OutputDeviceNotFound(name.to_owned()))?,
        None => host
            .default_output_device()
            .ok_or(AudioEngineError::NoOutputDevice)?,
    };

    let input_supported = input_device.default_input_config()?;
    let output_supported = output_device
        .default_output_config()
        .map_err(AudioEngineError::OutputConfig)?;

    let input_format = input_supported.sample_format();
    let output_format = output_supported.sample_format();
    let input_config = input_supported.config();
    let output_config = output_supported.config();

    let config = AudioConfig {
        sample_rate: input_config.sample_rate.0,
        output_sample_rate: output_config.sample_rate.0,
        channels: output_config.channels,
        input_channels: input_config.channels,
        block_frames: 256,
    };

    // Keep at most roughly 100 ms of captured audio to bound monitoring latency.
    let queue = Arc::new(ArrayQueue::<f32>::new(
        (config.sample_rate as usize * config.input_channels as usize / 10).max(2048),
    ));

    let controls = Arc::new(ArrayQueue::<AudioEffects>::new(8));
    let peak_level = Arc::new(AtomicU32::new(0.0_f32.to_bits()));
    let soundboard = Arc::new(ArrayQueue::<f32>::new(
        (config.output_sample_rate as usize * config.channels as usize * 5).max(2048),
    ));
    let soundboard_gain = Arc::new(AtomicU32::new(1.0_f32.to_bits()));
    let control = AudioControl {
        updates: Arc::clone(&controls),
        peak_level: Arc::clone(&peak_level),
        soundboard: Arc::clone(&soundboard),
        soundboard_gain: Arc::clone(&soundboard_gain),
    };

    let input = match input_format {
        SampleFormat::F32 => {
            build_input_stream(&input_device, &input_config, Arc::clone(&queue), input_f32)
        }
        SampleFormat::I16 => {
            build_input_stream(&input_device, &input_config, Arc::clone(&queue), input_i16)
        }
        SampleFormat::U16 => {
            build_input_stream(&input_device, &input_config, Arc::clone(&queue), input_u16)
        }
        _ => return Err(AudioEngineError::UnsupportedSampleFormat),
    }
    .map_err(AudioEngineError::BuildInput)?;

    let output = match output_format {
        SampleFormat::F32 => build_output_stream(
            &output_device,
            &output_config,
            Arc::clone(&queue),
            OutputStreamPipeline {
                input_rate: config.sample_rate,
                output_rate: config.output_sample_rate,
                input_channels: config.input_channels as usize,
                output_channels: config.channels as usize,
                controls: Arc::clone(&controls),
                peak_level: Arc::clone(&peak_level),
                soundboard: Arc::clone(&soundboard),
                soundboard_gain: Arc::clone(&soundboard_gain),
            },
            output_f32,
        ),
        SampleFormat::I16 => build_output_stream(
            &output_device,
            &output_config,
            Arc::clone(&queue),
            OutputStreamPipeline {
                input_rate: config.sample_rate,
                output_rate: config.output_sample_rate,
                input_channels: config.input_channels as usize,
                output_channels: config.channels as usize,
                controls: Arc::clone(&controls),
                peak_level: Arc::clone(&peak_level),
                soundboard: Arc::clone(&soundboard),
                soundboard_gain: Arc::clone(&soundboard_gain),
            },
            output_i16,
        ),
        SampleFormat::U16 => build_output_stream(
            &output_device,
            &output_config,
            Arc::clone(&queue),
            OutputStreamPipeline {
                input_rate: config.sample_rate,
                output_rate: config.output_sample_rate,
                input_channels: config.input_channels as usize,
                output_channels: config.channels as usize,
                controls: Arc::clone(&controls),
                peak_level: Arc::clone(&peak_level),
                soundboard: Arc::clone(&soundboard),
                soundboard_gain: Arc::clone(&soundboard_gain),
            },
            output_u16,
        ),
        _ => return Err(AudioEngineError::UnsupportedSampleFormat),
    }
    .map_err(AudioEngineError::BuildOutput)?;

    input.play().map_err(AudioEngineError::StartInput)?;
    output.play().map_err(AudioEngineError::StartOutput)?;

    Ok(PassthroughSession {
        _input: input,
        _output: output,
        config,
        control,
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
                output_sample_rate: 48_000,
                channels: 1,
                input_channels: 1,
                block_frames: 256,
            }
        );
    }

    #[test]
    fn sample_conversion_handles_signed_and_unsigned_pcm() {
        assert_eq!(input_i16(i16::MIN), -1.0);
        assert_eq!(input_i16(i16::MAX), 32_767.0 / 32_768.0);
        assert_eq!(input_u16(0), -1.0);
        assert_eq!(input_u16(32_768), 0.0);
        assert_eq!(input_u16(u16::MAX), 32_767.0 / 32_768.0);
        assert_eq!(output_i16(-1.0), i16::MIN);
        assert_eq!(output_i16(1.0), i16::MAX);
        assert_eq!(output_u16(-1.0), 0);
        assert_eq!(output_u16(0.0), 32_768);
        assert_eq!(output_u16(1.0), u16::MAX);
    }

    #[test]
    fn resampler_interpolates_when_output_rate_is_higher() {
        let queue = ArrayQueue::new(8);
        queue.push(0.0).unwrap();
        queue.push(1.0).unwrap();
        queue.push(0.0).unwrap();
        let mut resampler = LinearResampler::new(2, 4, 1, 1);
        let mut frame = [0.0];

        resampler.process_frame(&queue, &mut frame);
        assert_eq!(frame[0], 0.0);
        resampler.process_frame(&queue, &mut frame);
        assert_eq!(frame[0], 0.5);
        resampler.process_frame(&queue, &mut frame);
        assert_eq!(frame[0], 1.0);
    }

    #[test]
    fn resampler_duplicates_mono_input_to_stereo_output() {
        let queue = ArrayQueue::new(8);
        queue.push(0.25).unwrap();
        queue.push(-0.5).unwrap();
        let mut resampler = LinearResampler::new(48_000, 48_000, 1, 2);
        let mut frame = [0.0; 2];
        resampler.process_frame(&queue, &mut frame);
        assert_eq!(frame, [0.25, 0.25]);
        resampler.process_frame(&queue, &mut frame);
        assert_eq!(frame, [-0.5, -0.5]);
    }

    #[test]
    fn resampler_downmixes_stereo_input_to_mono_output() {
        let queue = ArrayQueue::new(8);
        for sample in [0.5, -0.5, 1.0, 0.0] {
            queue.push(sample).unwrap();
        }
        let mut resampler = LinearResampler::new(48_000, 48_000, 2, 1);
        let mut frame = [0.0];
        resampler.process_frame(&queue, &mut frame);
        assert_eq!(frame[0], 0.0);
        resampler.process_frame(&queue, &mut frame);
        assert_eq!(frame[0], 0.5);
    }

    #[test]
    fn resampler_preserves_channel_separation() {
        let queue = ArrayQueue::new(8);
        for sample in [1.0, -1.0, 0.0, 0.0] {
            queue.push(sample).unwrap();
        }
        let mut resampler = LinearResampler::new(48_000, 48_000, 2, 2);
        let mut frame = [0.0; 2];

        resampler.process_frame(&queue, &mut frame);
        assert_eq!(frame, [1.0, -1.0]);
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

    #[test]
    fn input_queue_discards_stale_samples_when_full() {
        let queue = ArrayQueue::new(2);
        push_latest(&queue, 0.1);
        push_latest(&queue, 0.2);
        push_latest(&queue, 0.3);
        assert_eq!(queue.pop(), Some(0.2));
        assert_eq!(queue.pop(), Some(0.3));
        assert_eq!(queue.pop(), None);
    }

    #[test]
    fn output_queue_zero_fills_underrun() {
        let queue = ArrayQueue::new(2);
        queue.push(0.4).unwrap();
        queue.push(-0.2).unwrap();
        let mut output = [9.0; 3];
        let mut resampler = LinearResampler::new(48_000, 48_000, 1, 1);
        resampler.process_frame(&queue, &mut output[..1]);
        assert_eq!(output[0], 0.4);
        resampler.process_frame(&queue, &mut output[1..2]);
        assert_eq!(output[1], -0.2);
        resampler.process_frame(&queue, &mut output[2..3]);
        assert_eq!(output[2], 0.0);
    }

    #[test]
    fn live_control_queues_effect_updates_without_stream_restart() {
        let control = AudioControl {
            updates: Arc::new(ArrayQueue::new(8)),
            peak_level: Arc::new(AtomicU32::new(0.0_f32.to_bits())),
            soundboard: Arc::new(ArrayQueue::new(32)),
            soundboard_gain: Arc::new(AtomicU32::new(1.0_f32.to_bits())),
        };
        control
            .update_effects(AudioEffects {
                gain: 1.5,
                ..AudioEffects::default()
            })
            .unwrap();
        let latest = control.updates.pop().unwrap();
        assert_eq!(latest.gain, 1.5);
    }

    #[test]
    fn soundboard_queues_complete_clip_samples() {
        let control = AudioControl {
            updates: Arc::new(ArrayQueue::new(1)),
            peak_level: Arc::new(AtomicU32::new(0.0_f32.to_bits())),
            soundboard: Arc::new(ArrayQueue::new(4)),
            soundboard_gain: Arc::new(AtomicU32::new(1.0_f32.to_bits())),
        };
        control.play_sound(&[0.25, -0.5, 1.5]).unwrap();
        assert_eq!(control.soundboard.pop(), Some(0.25));
        assert_eq!(control.soundboard.pop(), Some(-0.5));
        assert_eq!(control.soundboard.pop(), Some(1.0));
        control.play_sound(&[0.1, 0.2]).unwrap();
        control.stop_sound();
        assert_eq!(control.soundboard.pop(), None);
    }

    #[test]
    fn soundboard_rejects_clip_that_does_not_fit() {
        let control = AudioControl {
            updates: Arc::new(ArrayQueue::new(1)),
            peak_level: Arc::new(AtomicU32::new(0.0_f32.to_bits())),
            soundboard: Arc::new(ArrayQueue::new(2)),
            soundboard_gain: Arc::new(AtomicU32::new(1.0_f32.to_bits())),
        };
        assert_eq!(
            control.play_sound(&[0.1, 0.2, 0.3]),
            Err(SoundboardError::BufferFull)
        );
    }

    #[test]
    fn soundboard_gain_is_atomic_and_bounded() {
        let control = AudioControl {
            updates: Arc::new(ArrayQueue::new(1)),
            peak_level: Arc::new(AtomicU32::new(0.0_f32.to_bits())),
            soundboard: Arc::new(ArrayQueue::new(1)),
            soundboard_gain: Arc::new(AtomicU32::new(1.0_f32.to_bits())),
        };
        control.set_soundboard_gain(1.5);
        assert_eq!(
            f32::from_bits(control.soundboard_gain.load(Ordering::Relaxed)),
            1.5
        );
        control.set_soundboard_gain(f32::NAN);
        assert_eq!(
            f32::from_bits(control.soundboard_gain.load(Ordering::Relaxed)),
            1.0
        );
    }

    #[test]
    fn audio_control_peak_meter_starts_at_silence() {
        let control = AudioControl {
            updates: Arc::new(ArrayQueue::new(1)),
            peak_level: Arc::new(AtomicU32::new(0.0_f32.to_bits())),
            soundboard: Arc::new(ArrayQueue::new(1)),
            soundboard_gain: Arc::new(AtomicU32::new(1.0_f32.to_bits())),
        };
        assert_eq!(control.peak_level(), 0.0);
        control
            .peak_level
            .store(0.75_f32.to_bits(), Ordering::Relaxed);
        assert_eq!(control.peak_level(), 0.75);
    }

    #[test]
    fn live_control_keeps_latest_settings_when_queue_is_full() {
        let control = AudioControl {
            updates: Arc::new(ArrayQueue::new(1)),
            peak_level: Arc::new(AtomicU32::new(0.0_f32.to_bits())),
            soundboard: Arc::new(ArrayQueue::new(1)),
            soundboard_gain: Arc::new(AtomicU32::new(1.0_f32.to_bits())),
        };
        control
            .update_effects(AudioEffects {
                gain: 1.2,
                ..AudioEffects::default()
            })
            .unwrap();
        control
            .update_effects(AudioEffects {
                gain: 1.8,
                ..AudioEffects::default()
            })
            .unwrap();
        assert_eq!(control.updates.pop().unwrap().gain, 1.8);
    }
}
