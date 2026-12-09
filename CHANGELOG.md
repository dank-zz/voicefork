# Changelog

## v0.1.6

**AMD and Intel graphics cards (experimental)**

- **AI voices can now run on AMD Radeon and Intel Arc cards on Windows**, through Microsoft's DirectML. The launcher spots the card and installs the right version by itself. That includes older cards like the RX 580. The speed test checks it, and if it's too slow or doesn't work, Voicefork uses the processor instead. If you want to choose yourself, there's a new **Settings → Advanced → AI runs on** option (Auto / GPU / Processor).
- On Linux, AMD RX 6000 and newer use ROCm (experimental).
- Training your own voice still needs an NVIDIA GPU.
- The speed test runs once more after this update (about 20 seconds), so it can find your GPU.

**Linux**

- **Voicefork runs on Linux** (PipeWire or PulseAudio: Ubuntu, Debian, Fedora, Arch …). Run `./start-voicefork.sh` to set it up. It also adds Voicefork to your applications menu.
- **One-click virtual mic:** *Create virtual mic* makes "Voicefork-Mic" for Discord/OBS. No driver, no reboot.
- Device lists show your sound server's real device names. Each stream is routed to the mic and output you picked.
- Hotkeys work on X11, including mouse side buttons. On Wayland, the app explains the limitation.
- `uninstall-voicefork.sh` to remove it cleanly.

**Setup fixes (these caused most #help tickets)**

- **Python 3.13 / 3.14 could never install AI voices.** The packages Voicefork needs have no ready-made build for them, so pip tried to compile numpy and failed ("metadata-generation-failed", Meson, UnicodeDecodeError). The launcher now only uses Python 3.10 - 3.12. It installs 3.12 next to your other versions when it can, and replaces an old environment that was made with 3.13.
- **GTX 900 / 1000 series cards (GTX 1060, 1070, 1080, MX150 …) get a PyTorch build that supports them.** The default build no longer runs on them. If you're already set up, your next start fixes it.
- **GTX 16 series:** fp16 is now off by default, which fixes silent or garbled AI voices. You can still turn it on under Advanced → GPU precision.
- When a download fails, setup now **tells you what to do** (antivirus or SSL scanning, no internet, a full drive, the wrong Python) instead of only "Setup failed".

**Crash fixes**

- **Fixed a hard crash when going live** ("Error querying device", then the app closed). Windows can renumber audio devices while a voice is loading, for example when a headset or a GPU driver wakes up. Voicefork now waits until loading is done before it re-reads devices, and finds your mic and output again by name.
- **Fixed the "captures_underway ... CUDACachingAllocator" crash** that could still happen in v0.1.5 when you loaded or previewed a voice while live. GPU speed-up captures and voice loading no longer overlap. CUDA graphs now default to off on cards with less than 6 GB VRAM. If a capture still fails, Voicefork turns the speed-up off and asks you to restart, so it doesn't crash every time.
- **Mic set to the virtual cable:** if your microphone is set to "CABLE Output" or the Voicefork mic, you get a warning before going live. Otherwise you'd hear only silence or an echo.

**Effects**

- **Custom presets now change your voice.** Pitch, Formant, Drive, Reverb, Bitcrush and the new Wobble (vibrato) knobs apply live as you move them, and so do saved presets and their hotkeys. In v0.1.5 they were saved but didn't do anything. Formant is a tone tilt for now.

**Other**

- `python -m voicefork diagnose` tests the whole audio chain and writes a report you can post in #help.

## v0.1.5

**Redesigned interface**

- A new layout: a **left sidebar** (Effects / AI Voices / Soundboard / Settings), **icon-on-top tiles**, a **parameter panel** on the right, and a persistent **Go live** bar. Everything reflows cleanly as you resize the window.
- **Intensity** now mixes dry/wet, so every effect fades smoothly from clean to full.
- Save your own **Custom** effect presets.
- An **Advanced** panel for power users: fp16, CUDA graphs, worker threads, buffer-drop and the data-folder location.
- Loading/progress bars on every load, so nothing looks frozen.

**Setup that just works**

- **One-click VB-CABLE install:** when no virtual mic is found, Voicefork downloads and launches VB-Audio's official installer for you (you still get the one required Windows driver prompt and a reboot). It's offered automatically on first run.
- **Desktop / Start-menu shortcut fixed** for OneDrive users - it was being written to a redirected folder you never saw. It now uses Windows' Known Folder API and retries if it fails.

**Cleaner voices**

- Optional **post-EQ** and **clean-input** processing for less metallic, more natural AI voices. Similarity default tuned to 0.4.

**Stability**

- Fixed a **crash while recording a voice sample** (a thread race when stopping).
- Smaller fixes: Enter-key behaviour, the virtual-mic re-prompt, and the taskbar showing the Python icon instead of Voicefork's.

## v0.1.4.1

- **Fixed first-time setup closing instantly on a fresh download** ("and was unexpected at this time" - a black window that flashed and vanished). The new Python 3.10 - 3.13 check broke the launcher before anything was installed, so nothing ever got set up. Setup now runs correctly on the first try. If you were stuck on this, download v0.1.4.1 and run it again.

## v0.1.4

**Setup is more reliable**

- **Fixed "The system cannot find the batch label specified - visible"** that could stop first-time setup. The launcher was stored with Unix line endings, which keeps Windows from finding labels inside a batch file. A `.gitattributes` now keeps `.bat` files as CRLF, so the download works as-is.
- **Fixed setup failing with "Could not open requirements file: 'requirements.txt'"** when Voicefork was started from a shortcut or a synced (OneDrive) folder. The launcher now uses absolute paths for everything it installs.
- **Python 3.10 - 3.13 are all accepted now** (3.12 still recommended), not just 3.12. If you only have the newer Python install manager with no runtime, the launcher installs Python 3.12 for you.

**New: Mic fry**

- A **"Mic fry" slider** on the Effects tab: one knob to compress and over-drive your mic, from clean to blown-out. Works on any PC and with any preset, Clean included.

**Stability**

- **Fixed a crash on some GPUs** with AI voices ("captures_underway.empty() INTERNAL ASSERT FAILED ... CUDACachingAllocator.cpp"). Voicefork now skips CUDA-graph capture when free VRAM is low, turns graphs off for the rest of the session after any capture or replay problem, and warms up without them - so it keeps running (slightly slower) instead of closing. The VRAM guard is tunable with `RVC_CUDA_GRAPH_MIN_FREE_MB`.

**Offline mode**

- You can now **turn Offline mode off inside the app** even when it was switched on by the `VOICEFORK_OFFLINE` environment variable. Turning it off also clears that variable so it stays off next time.

## v0.1.3.1

- Fixed a crash on start ("'_SixMetaPathImporter' object has no attribute '_path'") with newer PySide6 versions
- If hotkeys can't start for any reason, the app now opens anyway and shows "Hotkeys ⚠" with the reason

## v0.1.3

- **Offline mode:** one switch (device row → Privacy) blocks every connection Voicefork could make, including DNS, so you can prove in Portmaster or Wireshark that nothing goes out
- **Verify it yourself:** SECURITY.md shows how to check Voicefork's network traffic with Portmaster and Wireshark, and links each release's VirusTotal scan
- **Plug in a mic or headset while the app is open:** Voicefork now notices by itself and picks it up (when you're not live), plus a Refresh devices button
- Removed Type to speak

## v0.1.2

- Tells you when a new version is out, with a short note about what changed (checks GitHub once a day; can be turned off)
- Updating: unzip the new version over the old folder; the launcher installs new packages only when needed
- Desktop and Start-menu shortcut with the Voicefork icon; opens without a console window
- Errors are saved to crash-log.txt even when started from the shortcut
- SECURITY.md: everything Voicefork downloads, writes and listens to, with the code that does it
- Removed leftover upstream RVC test code (hard-coded paths from the RVC developer's PC) and an unused git call
- Shortcuts are made with Windows' own shortcut API instead of PowerShell
- README: requirements section and a link to the Voicefork Discord; clearer Mode tooltip, including Laptop mode

## v0.1.0 (first public release)

- Real-time AI voices (RVC) with free starter voices, a Hugging Face voice browser and previews
- Make your own voice: guided recording or import, train in-app (Quick / Standard / Best)
- Blend two voices into a new one
- 11 effect presets, soundboard, type to speak, hotkeys and push-to-talk
- Auto speed test with Fast / Balanced / Crisp / Laptop modes
- Virtual mic setup guide, one-click Windows launcher
