# Release checklist

1. **Bump** `voicefork/__init__.py` `__version__` (pyproject reads it).
2. **CHANGELOG.md** - add the new version section at the top (keep older ones).
3. **README** - update if requirements / install / platforms changed.
4. **Test** on Windows (GUI runs, go live, a voice) and, for a Linux release, on a Linux tester.
5. **Tag it:** `git tag vX.Y.Z && git push origin vX.Y.Z`.
   - CI (`.github/workflows/release.yml`) builds `voicefork.exe` (Windows) and `voicefork`
     (Linux) and opens a **draft** GitHub release with both attached.
6. **Review the draft**, paste the release notes (include the in-app bar note
   `<!-- voicefork: ... -->`), and publish.
7. **Windows installer** (optional, separate artifact): run
   `installer/build.ps1` to produce `VoiceforkSetup-X.Y.Z.exe`; attach it to the release.
8. **VirusTotal** the downloads; link the scan in the release and SECURITY.md.
9. **Announce** in Discord #announcements and reply in any affected #help threads.

Sign public notes "Dank (Voicefork)". No AI attribution anywhere.
