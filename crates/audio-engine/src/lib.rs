//! Real-time audio primitives. This crate deliberately has no UI or Python dependency.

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

/// Copy a block to the output, zero-filling any remaining output samples.
///
/// This small deterministic primitive is the first testable building block
/// for the Rust audio callback. It performs no allocation.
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
