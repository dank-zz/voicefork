# Voicefork Rust Edition — migration status

The original Python implementation remains intact while the Rust implementation is built alongside it.

## Current milestone: Rust foundation

- [x] Cargo workspace created.
- [x] Audio device discovery crate added using CPAL.
- [x] Initial allocation-free audio block passthrough primitive added.
- [x] Unit tests added for the audio configuration and passthrough behavior.
- [ ] Verify the workspace on Windows with `cargo test --workspace`.
- [ ] Add the Tauri desktop shell.
- [ ] Implement a real CPAL input/output stream.
- [ ] Add a bounded, preallocated audio transport between callback and processing workers.

## Workspace layout

- `crates/audio-devices` — input/output device discovery.
- `crates/audio-engine` — real-time audio primitives and processing pipeline.

## Engineering rules

1. The audio callback must not perform blocking I/O, network access, logging, or unbounded allocation.
2. Audio transport must use bounded preallocated buffers.
3. UI work and AI inference must never run on the audio callback thread.
4. Python is reserved for the RVC/AI worker during the migration.
5. The existing Python application remains available until Rust feature parity is verified.

## Local verification

```powershell
cargo fmt --all -- --check
cargo test --workspace
cargo clippy --workspace --all-targets -- -D warnings
```
