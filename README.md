# Voicefork

**A free, open-source alternative to Voicemod.** Real-time AI voices, classic effects and a soundboard
for Discord, OBS and games. No account, no paywall, and it runs 100% on your own PC.

> **Rust Edition is under active development.** The `rust-foundation` branch now includes a Tauri 2 desktop shell, selectable CPAL input/output devices, live DSP controls (gain, gate, EQ, compressor and echo), a real-time output meter, WAV soundboard, JSON presets and an isolated Python RVC worker control bridge (model management/training; live AI audio inference is not connected yet). The original Python application remains intact while Rust feature parity is built and validated. See [RUST_MIGRATION.md](RUST_MIGRATION.md), [RUST_README_RU.md](RUST_README_RU.md) and [AI_WORKER_PROTOCOL.md](AI_WORKER_PROTOCOL.md) for the migration status, Russian setup guide and Python worker protocol. This is a development preview, not yet a replacement for the current Python app.

<p align="center"><img src="docs/screenshot.png" width="420" alt="Voicefork, AI voice tab, live"></p>

<p align="center">
  <a href="https://discord.gg/r2d7wHQtwB"><img src="https://img.shields.io/badge/Discord-join%20the%20server-5865F2?logo=discord&logoColor=white" alt="Join the Voicefork Discord"></a>
  <a href="https://github.com/Dank-zz/voicefork/releases/latest"><img src="https://img.shields.io/github/v/release/Dank-zz/voicefork?label=download&color=ff2a24" alt="Latest release"></a>
</p>
<p align="center">Help, ideas, and get your clips featured in Voicefork videos.</p>

## Features

- **AI voices (RVC):** sound like a different person in real time. Free starter voices included,
  plus a built-in browser for thousands of community voices on Hugging Face, with previews of
  *your own* voice before you download.
- **Make your own voice:** record about 10 minutes of guided sentences (or import audio) and
  train a voice inside the app. Quick, Standard or Best.
- **Blend** two voices into a new one that doesn't belong to anyone.
- **Effects:** 11 classic presets (deep, robot, radio, cave, 8-bit …) that run on any PC.
- **Soundboard:** drag in clips or record them. Others hear them in your mic, and you hear them too.
- **Hotkeys:** push-to-talk (keyboard or mouse side buttons) and one key per voice, effect or clip.
  Works inside games.
- **Auto speed test:** picks the best mode for your PC: NVIDIA GPU, AMD/Intel GPU (experimental), or
  Laptop mode on the processor.
- **Windows and Linux** (PipeWire/PulseAudio, with a one-click virtual mic).
- **Private by design:** your voice never leaves your computer. The only network use is
  downloading models and voices from Hugging Face, and a once-a-day check for new versions.
  **Offline mode** blocks even that, and [SECURITY.md](SECURITY.md) shows how to check it yourself
  with Portmaster or Wireshark.

## Screenshots

|  |  |
|---|---|
| **AI voices** - browse, blend, pitch / formant, speed modes | ![AI voices](docs/screenshot.png) |
| **Effects** - presets plus Mic fry; runs on any PC | ![Effects](docs/ui-effects.png) |
| **Soundboard** - drop in clips and hotkey them | ![Soundboard](docs/ui-soundboard.png) |
| **Settings** - devices, noise gate, offline mode, advanced | ![Settings](docs/ui-settings.png) |

**Get voices** - starter packs, Hugging Face search, install from file, and a community index:

|  |  |  |  |
|---|---|---|---|
| ![Starter voices](docs/ui-getvoices-starter.png) | ![Search Hugging Face](docs/ui-getvoices-search.png) | ![Install from file](docs/ui-getvoices-file.png) | ![Community](docs/ui-getvoices-community.png) |

## Requirements

| | Minimum | Recommended |
|---|---|---|
| **OS** | Windows 10 or 11 (64-bit), or Linux with PipeWire/PulseAudio | Windows 11 |
| **Python** | 3.10 - 3.12 (3.13 and newer don't work yet; the launcher sets everything else up) | 3.12 |
| **Effects, soundboard, hotkeys** | Any PC | |
| **AI voices** | NVIDIA GTX 1060 / GTX 1660, 4 GB VRAM | RTX 3060 or newer |
| **AI voices, AMD / Intel GPU** | Experimental: any DirectX 12 card on Windows (Radeon, Arc), RX 6000+ on Linux (ROCm) | |
| **Make my voice (training)** | NVIDIA GPU with 6 GB VRAM | 8 GB+ VRAM |
| **Disk space** | 1 GB (effects only) | ~6 GB with AI voices |

**AMD or Intel graphics card?** On Windows, Voicefork runs AI voices on it through DirectML. This is
new and experimental: if the speed test finds it too slow or it doesn't work, Voicefork uses the
processor instead. You can choose in *Settings → Advanced → AI runs on*. Please tell us in Discord
how it goes on your card.

**No GPU at all?** AI voices use Laptop mode on the processor. That needs a recent CPU (about 2020
or newer) and adds roughly half a second of delay. Older PCs can still use effects, the soundboard
and hotkeys. The built-in speed test tells you what your PC can handle.

Training your own voice (*Make my voice*) still needs an NVIDIA GPU.

## Install (Windows)

1. Install **[Python 3.12](https://www.python.org/downloads/release/python-3128/)** (3.10 and 3.11
   work too; **3.13 and 3.14 don't yet**, but you can keep them and install 3.12 next to them). Use
   the 64-bit Windows installer, not the Microsoft Store version, and tick **"Add python.exe to
   PATH"**. If you use the newer Python install manager, the launcher fetches 3.12 for you.
2. Download Voicefork (**Code → Download ZIP**, or the latest
   [release](https://github.com/Dank-zz/voicefork/releases)) and unzip it somewhere simple.
3. Double-click **`Start Voicefork.bat`**. The first run installs everything (5-15 minutes; AI
   voices are a big download) and adds a **Voicefork** shortcut to your desktop and Start menu.
   From then on, open it like any other app. You can pin it to the taskbar from the Start menu.
4. **For Discord/OBS/games:** the app shows a red bar until a virtual mic exists. Click it and press
   **Install** - Voicefork downloads and launches VB-CABLE's own installer for you (one required Windows driver prompt, then a restart).
   Then in Discord: *Settings → Voice & Video → Input Device → **CABLE Output***, and turn off
   Discord's noise suppression (Krisp), which fights the effects.

**AI voices** run best on an NVIDIA GPU. The launcher picks the right download for your card
(GTX 900/1000 series included), uses DirectML on AMD/Intel cards (experimental), and otherwise
installs Laptop mode for the processor. Effects work on any PC.

**Something broken?** Run `.venv\Scripts\python -m voicefork diagnose` in the Voicefork folder. It
tests your mic, the virtual mic and the engine step by step and writes `diagnose-report.txt`, which
you can post in Discord *#help*.

## Updating

Voicefork tells you when a new version is out (a bar at the top of the window). To update:

1. Download the new version and unzip it **over your current Voicefork folder**, replacing the files.
2. Start it with `Start Voicefork.bat` as usual. If the new version needs different packages, it
   installs them first (usually a minute); otherwise it opens straight away.

Moved the Voicefork folder? Double-click `Start Voicefork.bat` once in the new place and run
`.venv\Scripts\python -m voicefork shortcut` there to point the shortcuts at it.

Your voices, clips, hotkeys and settings are kept: they live in `%USERPROFILE%\.voicefork`, not in
the app folder. Click **Watch → Custom → Releases** on GitHub to also get an email for each release.
To turn the update check off, set the environment variable `VOICEFORK_NO_UPDATE_CHECK=1`.

<details>
<summary>Manual install / command line</summary>

```
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python -m voicefork._install          # picks and installs the right PyTorch, then the AI packages
python -m voicefork gui
```

Command line, no window:

```
python -m voicefork devices                        list audio devices
python -m voicefork run --preset deep              effects, live
python -m voicefork render in.wav out.wav --preset robot
python -m voicefork ai-setup                       download the AI base models (once)
python -m voicefork get-voice                      download free starter voices
python -m voicefork ai "Female - Irish (p340)" --pitch 12
```

Voices live in `%USERPROFILE%\.voicefork\voices\<name>\` (a `.pth`, optionally an `added_*.index`).
</details>

## Install (Linux)

Works on any distro with **PipeWire or PulseAudio** (Ubuntu, Debian, Fedora, Arch, Mint …).

1. Install Python 3.12 (or 3.10/3.11), its `venv` module, PortAudio and the ALSA PulseAudio plugin:
   - Debian/Ubuntu: `sudo apt install python3.12 python3.12-venv libportaudio2 libsndfile1 libasound2-plugins pulseaudio-utils`
   - Fedora: `sudo dnf install python3.12 portaudio libsndfile alsa-plugins-pulseaudio pulseaudio-utils`
   - Arch: `sudo pacman -S portaudio libsndfile pipewire-pulse pipewire-alsa` and Python 3.12 from the AUR (`python312`) or `uv python install 3.12`
2. Download and unzip Voicefork, then run `./start-voicefork.sh`. The first run sets everything up and
   adds Voicefork to your applications menu.
3. In the app, click the red bar → **Create virtual mic**. In Discord/OBS pick **Voicefork-Mic** as
   the microphone. The virtual mic goes away when you log out; click the button again, or see
   *Make the virtual mic permanent* below.

AI voices use an NVIDIA GPU, an AMD RX 6000 or newer through ROCm (experimental), or the processor.
Global hotkeys work on X11; on Wayland they only work while an X11/XWayland window has focus.
`./uninstall-voicefork.sh` removes the app's environment and menu entries (your voices stay).

<details>
<summary>Make the virtual mic permanent (Linux)</summary>

PipeWire: create `~/.config/pipewire/pipewire-pulse.conf.d/voicefork.conf` with

```
pulse.cmd = [
  { cmd = "load-module" args = "module-null-sink sink_name=voicefork_sink sink_properties=device.description=Voicefork" flags = [ ] }
  { cmd = "load-module" args = "module-remap-source master=voicefork_sink.monitor source_name=voicefork_mic source_properties=device.description=Voicefork-Mic" flags = [ ] }
]
```

then `systemctl --user restart pipewire-pulse`. PulseAudio: add the same two `load-module` lines to
`~/.config/pulse/default.pa` (start it with `.include /etc/pulse/default.pa`).
</details>

<details>
<summary>macOS</summary>

Not officially supported yet, but the core works. Use [BlackHole](https://existential.audio/blackhole/)
instead of VB-CABLE.
</details>

## How it works

```
mic ─► noise gate ─► AI voice (RVC) or effect chain ─► + soundboard ─► virtual cable ─► Discord / OBS / game
                                                              └──────► your headphones (monitor)
```

AI voices use RVC: HuBERT reads *what* you say, RMVPE/FCPE track your pitch, and the voice model
re-speaks it in the target's timbre. Speed comes from fp16 and CUDA graphs on the GPU and only
re-rendering the newest audio block. Clean joins come from SOLA splicing (blocks are aligned on the
waveform before crossfading, so there are no clicks).

## Use voices responsibly

Only clone or use voices you have permission to use. Don't use Voicefork to impersonate real people,
deceive, or harass. *Make my voice* asks you to confirm that the recordings are of you or that you
have consent. Voice files are loaded with `weights_only=True`, so a malicious model can't run code.

## Roadmap

- [ ] Own virtual audio driver (no VB-CABLE install)
- [ ] ONNX/TensorRT export: smaller install, even lower latency
- [x] Linux
- [ ] macOS build
- [ ] One-file installer

Bug reports and pull requests are welcome; see [issues](https://github.com/Dank-zz/voicefork/issues), or ask in the [Discord](https://discord.gg/r2d7wHQtwB).

## Credits

- Voice conversion: [RVC-Project](https://github.com/RVC-Project/Retrieval-based-Voice-Conversion-WebUI)
  (MIT). Inference and training code is vendored in `voicefork/ai/rvc_lib` and `voicefork/ai/trainer`.
- Base models (HuBERT, RMVPE, pretrained weights): [lj1995/VoiceConversionWebUI](https://huggingface.co/lj1995/VoiceConversionWebUI) (MIT).
- Pitch tracker: [torchfcpe](https://github.com/CNChTu/FCPE) (MIT).
- Starter voices: [Nekochu/RVC-VCTK_Voice-sample](https://huggingface.co/Nekochu/RVC-VCTK_Voice-sample)
  (Apache-2.0), trained on the [VCTK corpus](https://datashare.ed.ac.uk/handle/10283/3443) by CSTR,
  University of Edinburgh (CC BY 4.0).
- Virtual mic: [VB-CABLE](https://vb-audio.com/Cable/) by VB-Audio (donationware, installed separately).

## License

[MIT](LICENSE). Voicefork is not affiliated with Voicemod.
