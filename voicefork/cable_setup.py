"""'Set up the virtual mic' window.

Windows: one-click VB-CABLE install (download + launch VB-Audio's own setup).
Linux:   one-click "Create virtual mic" (a PipeWire/PulseAudio null sink, instant).
Both fall back to manual steps / a download link.
"""
from __future__ import annotations

import sys

from PySide6.QtCore import QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

import shutil

from .devices import (IS_LINUX, create_linux_virtual_mic, install_cable, rescan, setup_info,
                      virtual_mic_ready)


class CableSetup(QDialog):
    """Shown when no virtual cable exists. found() fires once one shows up after "Check again".
    With going_live=True there is also a "Go live anyway" button (accept() = start without it)."""
    found = Signal()

    def __init__(self, going_live: bool = False, parent=None):
        super().__init__(parent)
        from .gui import section
        what, self.url, steps = setup_info()
        self.task = None
        self.setWindowTitle("Set up the virtual mic")
        self.resize(500, 0)

        # Which one-click backend applies. Windows = VB-CABLE installer; Linux = null sink
        # (only when pactl is present). Everything else is manual.
        if sys.platform == "win32":
            self._backend = "win"
        elif IS_LINUX and shutil.which("pactl"):
            self._backend = "linux"
        else:
            self._backend = None
        self._can_auto = self._backend is not None
        self._instant = self._backend == "linux"  # Linux sink needs no reboot

        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 16, 20, 16)
        lay.setSpacing(12)
        lay.addWidget(section("ONE-TIME SETUP, ABOUT A MINUTE"))
        why = QLabel("Discord, OBS and games can only use a microphone your computer knows about. "
                     f"{what} is a free virtual mic: Voicefork plays into it, and the other app "
                     "listens to it.")
        why.setObjectName("muted")
        why.setWordWrap(True)
        lay.addWidget(why)

        if self._backend == "win":
            note = QLabel("Click Install and Voicefork downloads VB-CABLE and starts its installer. "
                          "Windows will ask for admin rights and show one \"install this driver?\" "
                          "prompt - that one is required and can't be skipped. Then restart your PC.")
            note.setObjectName("muted")
            note.setWordWrap(True)
            lay.addWidget(note)
        elif self._backend == "linux":
            note = QLabel("Click Create virtual mic and Voicefork sets up a PipeWire/PulseAudio "
                          "mic called \"Voicefork-Mic\" - no download, no reboot. Then pick "
                          "\"Voicefork-Mic\" as the input in Discord/OBS.")
            note.setObjectName("muted")
            note.setWordWrap(True)
            lay.addWidget(note)
        else:
            for i, s in enumerate(steps, 1):
                row = QLabel(f"{i}.  {s}")
                row.setWordWrap(True)
                lay.addWidget(row)

        self.result_label = QLabel("Without it you can still try voices and hear yourself (Monitor).")
        self.result_label.setObjectName("muted")
        self.result_label.setWordWrap(True)
        lay.addWidget(self.result_label)

        btns = QHBoxLayout()
        if self._can_auto:
            label = "Create virtual mic" if self._backend == "linux" else f"Install {what}"
            self.install_btn = QPushButton(label)
            self.install_btn.setObjectName("start")
            self.install_btn.clicked.connect(self._auto_install)
            btns.addWidget(self.install_btn)
            self.dl = QPushButton("Download manually" if self._backend == "win" else "How to do it manually")
            self.dl.setToolTip("Prefer to do it yourself? Opens the setup instructions.")
            self.dl.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(self.url)))
            btns.addWidget(self.dl)
        else:
            self.dl = QPushButton(f"Download {what}")
            self.dl.setObjectName("start")
            self.dl.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(self.url)))
            btns.addWidget(self.dl)

        self.again = QPushButton("Check again")
        self.again.clicked.connect(self.check)
        btns.addWidget(self.again)
        btns.addStretch(1)
        if going_live:
            anyway = QPushButton("Go live anyway")
            anyway.setToolTip("Starts on your current output. Others won't hear you in Discord.")
            anyway.clicked.connect(self.accept)
            btns.addWidget(anyway)
        close = QPushButton("Close")
        close.clicked.connect(self.reject)
        btns.addWidget(close)
        lay.addLayout(btns)

    def _auto_install(self) -> None:
        """Run the one-click setup off the UI thread (VB-CABLE install, or create the Linux sink)."""
        from .gui import Task
        self.install_btn.setEnabled(False)
        self.dl.setEnabled(False)
        self.result_label.setText("Starting...")

        backend = install_cable if self._backend == "win" else _linux_backend
        task = Task(lambda: None, self)
        task.fn = lambda: backend(log=task.progress.emit)
        task.progress.connect(self.result_label.setText)
        task.done.connect(self._install_started)
        task.failed.connect(self._install_failed)
        task.finished.connect(lambda: self.install_btn.setEnabled(True))
        task.finished.connect(lambda: self.dl.setEnabled(True))
        self.task = task
        task.start()

    def _install_started(self, _ok) -> None:
        if self._instant:
            # Linux sink is live immediately - confirm it and fire found() via check().
            self.result_label.setText(_ok if isinstance(_ok, str) else
                                      "Virtual mic created. In Discord/OBS pick \"Voicefork-Mic\" as the input.")
            self.check()
        else:
            self.result_label.setText(
                "Installer started. Finish VB-CABLE's install, then restart your PC. "
                "After rebooting, reopen Voicefork - it'll pick up the new mic automatically.")

    def _install_failed(self, msg: str) -> None:
        self.result_label.setText(f"{msg}")

    def check(self) -> bool:
        import sounddevice as sd
        try:
            rescan()
            ok = virtual_mic_ready(sd.query_devices())
        except Exception as e:  # noqa: BLE001
            self.result_label.setText(f"Couldn't list audio devices: {e}")
            return False
        if ok:
            self.result_label.setText("Found it. You're set: close this and hit Go live.")
            self.found.emit()
        else:
            self.result_label.setText("Not found yet. If you just installed it, restart your PC first.")
        return ok


def _linux_backend(log=lambda s: None) -> str:
    """Create the PipeWire/PulseAudio virtual mic. Raises with a readable reason on failure."""
    log("Creating the virtual mic ...")
    ok, msg = create_linux_virtual_mic()
    if not ok:
        raise RuntimeError(msg)
    return msg
