# Voicefork Rust Edition — migration status

The original Python implementation remains intact while the Rust implementation is built alongside it. The Rust desktop shell is now present on `rust-foundation`; it is a development preview and does not replace the original app yet.

## Current milestone: desktop shell and live audio controls

- [x] Cargo workspace created.
- [x] CPAL audio-device discovery.
- [x] CPAL default-device microphone-to-output monitoring stream.
- [x] Bounded lock-free audio transport and streaming sample-rate conversion.
- [x] Gain, Noise Gate, three-band EQ and compressor DSP primitives.
- [x] Lock-free live effect updates without restarting the audio stream.
- [x] Built-in presets: Clean, Radio, Warm and Broadcast.
- [x] WAV soundboard mixer with offline format conversion, bounded playback queue and independent volume control.
- [x] Rust JSON-lines bridge to an isolated Python worker for RVC model management and training control.
- [ ] Connect live RVC inference to the Rust audio pipeline through a shared-memory/ring-buffer transport.
- [x] JSON save/load for user presets.
- [x] Tauri 2 desktop shell with a Russian-language Liquid Glass-inspired UI.
- [x] Device list, monitoring start/stop, effect controls and preset management.
- [ ] Verify desktop app on a physical Windows audio device.
- [ ] Add a virtual microphone/output device for Discord, OBS and games.
- [ ] Replace the linear interpolator with a high-quality band-limited resampler.
- [ ] Add global hotkeys, push-to-talk, profiles and diagnostics.
- [ ] Connect the Python RVC worker over a supervised IPC bridge.
- [x] Add manual Windows x64 executable artifact workflow.
- [ ] Add signed Windows installers and MSI/NSIS release automation.

## Workspace layout

- `crates/audio-devices` — input/output device discovery.
- `crates/audio-engine` — CPAL streams, bounded audio transport, DSP and presets.
- `crates/desktop-app` — Tauri 2 desktop application and Russian UI.

## Run locally (Windows)

Install the stable Rust toolchain, Microsoft C++ Build Tools and the WebView2 Runtime, then run:

```powershell
cargo fmt --all -- --check
cargo test --workspace
cargo clippy --workspace --all-targets -- -D warnings
cargo run -p voicefork-desktop
```

The current Start button runs microphone-to-output monitoring using the selected devices (or system defaults). Use headphones to prevent feedback. This is not yet a virtual microphone and does not yet route processed audio into Discord/OBS.

## Engineering rules

1. Audio callbacks must not perform blocking I/O, network access, logging, or unbounded allocation.
2. Audio transport must use bounded preallocated buffers.
3. UI work and AI inference must never run on the audio callback thread.
4. Python is reserved for the RVC/AI worker during the migration.
5. The existing Python application remains available until Rust feature parity is verified.
