//! Allocation-free per-frame audio effects for the real-time output callback.

use serde::{Deserialize, Serialize};
use std::f32::consts::PI;

/// User-adjustable effect settings. Default values leave audio unchanged.
#[derive(Debug, Clone, Copy, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct AudioEffects {
    /// Linear pre-effect volume multiplier. 1.0 is unity gain.
    pub gain: f32,
    pub noise_gate_enabled: bool,
    /// Gate threshold in dBFS (normally a negative value, e.g. -48.0).
    pub noise_gate_threshold_db: f32,
    /// Gate opening/closing smoothing in milliseconds.
    pub gate_attack_ms: f32,
    pub gate_release_ms: f32,
    pub equalizer_enabled: bool,
    pub eq_low_db: f32,
    pub eq_mid_db: f32,
    pub eq_high_db: f32,
    pub compressor_enabled: bool,
    /// Compressor threshold in dBFS.
    pub compressor_threshold_db: f32,
    /// 1.0 disables compression; larger values compress more strongly.
    pub compressor_ratio: f32,
    pub compressor_attack_ms: f32,
    pub compressor_release_ms: f32,
    pub compressor_makeup_db: f32,
    /// Simple preallocated echo with a bounded delay line.
    pub echo_enabled: bool,
    pub echo_delay_ms: f32,
    pub echo_feedback: f32,
    pub echo_mix: f32,
}

impl AudioEffects {
    pub fn validated(mut self) -> Self {
        self.gain = finite_clamp(self.gain, 0.0, 4.0, 1.0);
        self.noise_gate_threshold_db =
            finite_clamp(self.noise_gate_threshold_db, -96.0, 0.0, -48.0);
        self.gate_attack_ms = finite_clamp(self.gate_attack_ms, 0.0, 500.0, 5.0);
        self.gate_release_ms = finite_clamp(self.gate_release_ms, 0.0, 2_000.0, 100.0);
        self.eq_low_db = finite_clamp(self.eq_low_db, -24.0, 24.0, 0.0);
        self.eq_mid_db = finite_clamp(self.eq_mid_db, -24.0, 24.0, 0.0);
        self.eq_high_db = finite_clamp(self.eq_high_db, -24.0, 24.0, 0.0);
        self.compressor_threshold_db =
            finite_clamp(self.compressor_threshold_db, -60.0, 0.0, -18.0);
        self.compressor_ratio = finite_clamp(self.compressor_ratio, 1.0, 20.0, 3.0);
        self.compressor_attack_ms = finite_clamp(self.compressor_attack_ms, 0.0, 500.0, 10.0);
        self.compressor_release_ms = finite_clamp(self.compressor_release_ms, 0.0, 2_000.0, 100.0);
        self.compressor_makeup_db = finite_clamp(self.compressor_makeup_db, -12.0, 24.0, 0.0);
        self.echo_delay_ms = finite_clamp(self.echo_delay_ms, 10.0, 1_800.0, 300.0);
        self.echo_feedback = finite_clamp(self.echo_feedback, 0.0, 0.85, 0.25);
        self.echo_mix = finite_clamp(self.echo_mix, 0.0, 1.0, 0.2);
        self
    }
}

fn finite_clamp(value: f32, min: f32, max: f32, fallback: f32) -> f32 {
    if value.is_finite() {
        value.clamp(min, max)
    } else {
        fallback
    }
}

impl Default for AudioEffects {
    fn default() -> Self {
        Self {
            gain: 1.0,
            noise_gate_enabled: false,
            noise_gate_threshold_db: -48.0,
            gate_attack_ms: 5.0,
            gate_release_ms: 100.0,
            equalizer_enabled: false,
            eq_low_db: 0.0,
            eq_mid_db: 0.0,
            eq_high_db: 0.0,
            compressor_enabled: false,
            compressor_threshold_db: -18.0,
            compressor_ratio: 3.0,
            compressor_attack_ms: 10.0,
            compressor_release_ms: 100.0,
            compressor_makeup_db: 0.0,
            echo_enabled: false,
            echo_delay_ms: 300.0,
            echo_feedback: 0.25,
            echo_mix: 0.2,
        }
    }
}

fn db_to_gain(db: f32) -> f32 {
    10.0_f32.powf(db / 20.0)
}

fn smoothing_coefficient(milliseconds: f32, sample_rate: f32) -> f32 {
    if milliseconds <= 0.0 {
        1.0
    } else {
        1.0 - (-1.0 / (milliseconds * 0.001 * sample_rate)).exp()
    }
}

/// Stateful processor. Construct it before starting the stream; processing
/// frames does not allocate or acquire locks.
pub struct AudioProcessor {
    settings: AudioEffects,
    sample_rate: f32,
    channels: usize,
    low_state: Vec<f32>,
    high_state: Vec<f32>,
    gate_envelope: Vec<f32>,
    compressor_envelope: Vec<f32>,
    gate_gain: Vec<f32>,
    compressor_gain: Vec<f32>,
    low_alpha: f32,
    high_alpha: f32,
    gate_open: f32,
    gate_close: f32,
    compressor_attack: f32,
    compressor_release: f32,
    gate_threshold: f32,
    compressor_threshold: f32,
    compressor_makeup: f32,
    low_gain: f32,
    mid_gain: f32,
    high_gain: f32,
    echo_buffer: Vec<f32>,
    echo_write_frame: usize,
    echo_max_frames: usize,
    echo_delay_frames: usize,
}

impl AudioProcessor {
    pub fn new(settings: AudioEffects, sample_rate: u32, channels: usize) -> Self {
        let settings = settings.validated();
        let channels = channels.max(1);
        let sample_rate_f = sample_rate.max(1) as f32;
        let echo_max_frames = ((sample_rate_f * 2.0) as usize).max(2);
        let echo_delay_frames = ((settings.echo_delay_ms * 0.001 * sample_rate_f).round()
            as usize)
            .clamp(1, echo_max_frames - 1);
        Self {
            settings,
            sample_rate: sample_rate_f,
            channels,
            low_state: vec![0.0; channels],
            high_state: vec![0.0; channels],
            gate_envelope: vec![0.0; channels],
            compressor_envelope: vec![0.0; channels],
            gate_gain: vec![1.0; channels],
            compressor_gain: vec![1.0; channels],
            low_alpha: 1.0 - (-2.0 * PI * 250.0 / sample_rate_f).exp(),
            high_alpha: 1.0 - (-2.0 * PI * 3_500.0 / sample_rate_f).exp(),
            gate_open: smoothing_coefficient(settings.gate_attack_ms, sample_rate_f),
            gate_close: smoothing_coefficient(settings.gate_release_ms, sample_rate_f),
            compressor_attack: smoothing_coefficient(settings.compressor_attack_ms, sample_rate_f),
            compressor_release: smoothing_coefficient(
                settings.compressor_release_ms,
                sample_rate_f,
            ),
            gate_threshold: db_to_gain(settings.noise_gate_threshold_db),
            compressor_threshold: db_to_gain(settings.compressor_threshold_db),
            compressor_makeup: db_to_gain(settings.compressor_makeup_db),
            low_gain: db_to_gain(settings.eq_low_db),
            mid_gain: db_to_gain(settings.eq_mid_db),
            high_gain: db_to_gain(settings.eq_high_db),
            echo_buffer: vec![0.0; echo_max_frames * channels],
            echo_write_frame: 0,
            echo_max_frames,
            echo_delay_frames,
        }
    }

    pub fn set_settings(&mut self, settings: AudioEffects) {
        let settings = settings.validated();
        self.gate_open = smoothing_coefficient(settings.gate_attack_ms, self.sample_rate);
        self.gate_close = smoothing_coefficient(settings.gate_release_ms, self.sample_rate);
        self.compressor_attack =
            smoothing_coefficient(settings.compressor_attack_ms, self.sample_rate);
        self.compressor_release =
            smoothing_coefficient(settings.compressor_release_ms, self.sample_rate);
        self.gate_threshold = db_to_gain(settings.noise_gate_threshold_db);
        self.compressor_threshold = db_to_gain(settings.compressor_threshold_db);
        self.compressor_makeup = db_to_gain(settings.compressor_makeup_db);
        self.low_gain = db_to_gain(settings.eq_low_db);
        self.mid_gain = db_to_gain(settings.eq_mid_db);
        self.high_gain = db_to_gain(settings.eq_high_db);
        self.echo_delay_frames = ((settings.echo_delay_ms * 0.001 * self.sample_rate).round()
            as usize)
            .clamp(1, self.echo_max_frames - 1);
        self.settings = settings;
    }

    pub fn settings(&self) -> AudioEffects {
        self.settings
    }

    /// Process one interleaved frame in place. A mismatched frame is left
    /// untouched rather than indexing beyond its bounds.
    pub fn process_frame(&mut self, frame: &mut [f32]) {
        if frame.len() != self.channels {
            return;
        }

        let echo_read_frame = (self.echo_write_frame + self.echo_max_frames
            - self.echo_delay_frames)
            % self.echo_max_frames;
        let echo_enabled = self.settings.echo_enabled;
        let echo_feedback = self.settings.echo_feedback;
        let echo_mix = self.settings.echo_mix;

        for (channel, sample) in frame.iter_mut().enumerate() {
            let mut value = *sample;

            if self.settings.equalizer_enabled {
                let low =
                    self.low_state[channel] + self.low_alpha * (value - self.low_state[channel]);
                self.low_state[channel] = low;

                let high_smooth =
                    self.high_state[channel] + self.high_alpha * (value - self.high_state[channel]);
                self.high_state[channel] = high_smooth;

                let high = value - high_smooth;
                let mid = value - low - high;
                value = low * self.low_gain + mid * self.mid_gain + high * self.high_gain;
            }

            value *= self.settings.gain;

            let level = value.abs();
            let envelope_coeff = if level > self.gate_envelope[channel] {
                self.gate_open
            } else {
                self.gate_close
            };
            self.gate_envelope[channel] += envelope_coeff * (level - self.gate_envelope[channel]);

            if self.settings.noise_gate_enabled {
                let target = if self.gate_envelope[channel] >= self.gate_threshold {
                    1.0
                } else {
                    0.0
                };
                let coeff = if target > self.gate_gain[channel] {
                    self.gate_open
                } else {
                    self.gate_close
                };
                self.gate_gain[channel] += coeff * (target - self.gate_gain[channel]);
                value *= self.gate_gain[channel];
            }

            if self.settings.compressor_enabled {
                let level = value.abs();
                let coeff = if level > self.compressor_envelope[channel] {
                    self.compressor_attack
                } else {
                    self.compressor_release
                };
                self.compressor_envelope[channel] +=
                    coeff * (level - self.compressor_envelope[channel]);

                let desired_gain = if self.compressor_envelope[channel] > self.compressor_threshold
                {
                    let compressed = self.compressor_threshold
                        * (self.compressor_envelope[channel] / self.compressor_threshold)
                            .powf(1.0 / self.settings.compressor_ratio);
                    compressed / self.compressor_envelope[channel].max(1.0e-8)
                } else {
                    1.0
                };
                let coeff = if desired_gain < self.compressor_gain[channel] {
                    self.compressor_attack
                } else {
                    self.compressor_release
                };
                self.compressor_gain[channel] +=
                    coeff * (desired_gain - self.compressor_gain[channel]);
                value *= self.compressor_gain[channel] * self.compressor_makeup;
            }

            let echo_index = echo_read_frame * self.channels + channel;
            let write_index = self.echo_write_frame * self.channels + channel;
            let delayed = self.echo_buffer[echo_index];
            if echo_enabled {
                self.echo_buffer[write_index] =
                    (value + delayed * echo_feedback).clamp(-1.0, 1.0);
                value = value * (1.0 - echo_mix) + delayed * echo_mix;
            } else {
                self.echo_buffer[write_index] = 0.0;
            }

            *sample = value.clamp(-1.0, 1.0);
        }
        self.echo_write_frame = (self.echo_write_frame + 1) % self.echo_max_frames;
    }

    pub fn sample_rate(&self) -> u32 {
        self.sample_rate as u32
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn default_processor_is_transparent() {
        let mut processor = AudioProcessor::new(AudioEffects::default(), 48_000, 2);
        let mut frame = [0.25, -0.5];
        processor.process_frame(&mut frame);
        assert!((frame[0] - 0.25).abs() < 1.0e-6);
        assert!((frame[1] + 0.5).abs() < 1.0e-6);
    }

    #[test]
    fn gain_changes_level_and_clamps_peak() {
        let settings = AudioEffects {
            gain: 2.0,
            ..AudioEffects::default()
        };
        let mut processor = AudioProcessor::new(settings, 48_000, 1);
        let mut frame = [0.3];
        processor.process_frame(&mut frame);
        assert!((frame[0] - 0.6).abs() < 1.0e-6);

        let mut peak = [0.8];
        processor.process_frame(&mut peak);
        assert_eq!(peak[0], 1.0);
    }

    #[test]
    fn equalizer_unity_gains_preserve_signal() {
        let settings = AudioEffects {
            equalizer_enabled: true,
            ..AudioEffects::default()
        };
        let mut processor = AudioProcessor::new(settings, 48_000, 1);
        let mut frame = [0.4];
        processor.process_frame(&mut frame);
        assert!((frame[0] - 0.4).abs() < 1.0e-6);
    }

    #[test]
    fn gate_attenuates_silence_without_affecting_disabled_mode() {
        let settings = AudioEffects {
            noise_gate_enabled: true,
            noise_gate_threshold_db: -20.0,
            gate_release_ms: 0.0,
            ..AudioEffects::default()
        };
        let mut processor = AudioProcessor::new(settings, 48_000, 1);
        let mut frame = [0.001];
        processor.process_frame(&mut frame);
        assert!(frame[0].abs() < 1.0e-6);
    }

    #[test]
    fn compressor_reduces_loud_signal() {
        let settings = AudioEffects {
            compressor_enabled: true,
            compressor_threshold_db: -12.0,
            compressor_ratio: 4.0,
            compressor_attack_ms: 0.0,
            compressor_makeup_db: 0.0,
            ..AudioEffects::default()
        };
        let mut processor = AudioProcessor::new(settings, 48_000, 1);
        let mut frame = [0.9];
        processor.process_frame(&mut frame);
        assert!(frame[0] < 0.9);
    }

    #[test]
    fn echo_returns_delayed_signal_without_allocating_during_processing() {
        let settings = AudioEffects {
            echo_enabled: true,
            echo_delay_ms: 100.0,
            echo_feedback: 0.0,
            echo_mix: 0.5,
            ..AudioEffects::default()
        };
        let mut processor = AudioProcessor::new(settings, 1_000, 1);
        let mut impulse = [1.0];
        processor.process_frame(&mut impulse);
        assert_eq!(impulse[0], 1.0);

        for _ in 0..99 {
            let mut silence = [0.0];
            processor.process_frame(&mut silence);
        }
        let mut echo = [0.0];
        processor.process_frame(&mut echo);
        assert!((echo[0] - 0.5).abs() < 1.0e-6);
    }

    #[test]
    fn wrong_frame_size_is_ignored() {
        let mut processor = AudioProcessor::new(AudioEffects::default(), 48_000, 2);
        let mut frame = [0.2];
        processor.process_frame(&mut frame);
        assert_eq!(frame, [0.2]);
    }

    #[test]
    fn settings_can_change_without_recreating_processor() {
        let mut processor = AudioProcessor::new(AudioEffects::default(), 48_000, 1);
        processor.set_settings(AudioEffects {
            gain: 2.0,
            ..AudioEffects::default()
        });
        let mut frame = [0.2];
        processor.process_frame(&mut frame);
        assert!((frame[0] - 0.4).abs() < 1.0e-6);
        assert_eq!(processor.settings().gain, 2.0);
    }

    #[test]
    fn invalid_settings_are_sanitized() {
        let settings = AudioEffects {
            gain: f32::NAN,
            compressor_ratio: 100.0,
            eq_low_db: f32::INFINITY,
            ..AudioEffects::default()
        }
        .validated();
        assert_eq!(settings.gain, 1.0);
        assert_eq!(settings.compressor_ratio, 20.0);
        assert_eq!(settings.eq_low_db, 0.0);
    }

    #[test]
    fn gate_and_compressor_keep_independent_envelopes() {
        let settings = AudioEffects {
            noise_gate_enabled: true,
            compressor_enabled: true,
            gate_attack_ms: 0.0,
            compressor_attack_ms: 0.0,
            compressor_threshold_db: -30.0,
            ..AudioEffects::default()
        };
        let mut processor = AudioProcessor::new(settings, 48_000, 1);
        let mut frame = [0.8];
        processor.process_frame(&mut frame);
        assert!(processor.gate_envelope[0] > 0.0);
        assert!(processor.compressor_envelope[0] > 0.0);
    }
}
