"""'Get voices' window: starter voices, Hugging Face search, install from file.

Layout + theme by Dank (Voicefork). This is a visual/layout refactor of the dialog:
the widget tree and stylesheet now match the main window (flat dark, one red accent),
but every control keeps the same wiring, methods and signals as before.
"""
from __future__ import annotations

import traceback
from pathlib import Path

from PySide6.QtCore import Qt, QSize, QThread, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QButtonGroup, QCheckBox, QDialog, QSpinBox, QFileDialog, QFrame, QHBoxLayout, QInputDialog,
    QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QProgressBar, QPushButton,
    QStackedWidget, QVBoxLayout, QWidget,
)

# Reuse the main window's theme so this dialog is visually identical in style. VoiceStore is
# imported lazily (from .gui, inside MainWindow._open_store), so by the time this module loads
# .gui is already fully imported — no circular import.
from .gui import (
    STYLE, GREEN, INK, LINE, MUTED, RAISED, RED, SURFACE, TRACK, icon, section,  # noqa: F401
)

# A little extra QSS layered on top of STYLE for the few pieces this dialog adds: the grouped
# "panel" card, list rows with a status pill, the prominent mode switcher and the safety banner.
EXTRA = f"""
QFrame#panel {{ background: {SURFACE}; border: 1px solid {LINE}; border-radius: 10px; }}
QFrame#panel QLabel {{ background: transparent; }}

QListWidget#rows {{ padding: 4px; }}
QListWidget#rows::item {{ padding: 0px; margin: 2px 0px; border-radius: 8px; }}

QWidget#rowcard {{ background: transparent; }}
QLabel#rowtitle {{ color: {INK}; font-size: 13px; font-weight: 500; background: transparent; }}
QLabel#rowsub {{ color: {MUTED}; font-size: 11px; background: transparent; }}

QLabel#vpill {{ color: {GREEN}; background: rgba(63,207,106,0.13); border-radius: 10px;
               padding: 3px 11px; font-size: 11px; font-weight: 600; }}
QLabel#vpillmuted {{ color: {MUTED}; background: {TRACK}; border-radius: 10px;
                     padding: 3px 11px; font-size: 11px; font-weight: 600; }}

QFrame#modeseg {{ background: {TRACK}; border: none; border-radius: 8px; }}
QPushButton#segbig {{ border: none; border-radius: 6px; padding: 8px 18px; background: transparent;
                      color: {MUTED}; font-weight: 600; font-size: 13px; }}
QPushButton#segbig:hover {{ color: {INK}; }}
QPushButton#segbig:checked {{ background: {RAISED}; color: #ffffff; }}

QLabel#warnbanner {{ color: #e9c4c2; background: #221215; border: 1px solid #3a1f22;
                     border-radius: 8px; padding: 9px 12px; }}
"""


class Worker(QThread):
    done = Signal(object)
    failed = Signal(str)
    progressb = Signal(int, int)   # downloaded bytes, total bytes (for the download bar)

    def __init__(self, fn, parent=None):
        super().__init__(parent)
        self.fn = fn

    def run(self):
        try:
            self.done.emit(self.fn())
        except Exception as e:  # noqa: BLE001 - shown to the user
            traceback.print_exc()
            self.failed.emit(f"{type(e).__name__}: {e}")


def _pill(text, ok):
    lab = QLabel(text)
    lab.setObjectName("vpill" if ok else "vpillmuted")
    return lab


def _row_card(title, sub=None, pill_text=None, pill_ok=False):
    """A themed list row: a title (and optional sub-line) on the left, an optional status pill
    on the right. Painted transparent so the list's own selection highlight shows through."""
    card = QWidget()
    card.setObjectName("rowcard")
    h = QHBoxLayout(card)
    h.setContentsMargins(12, 9, 12, 9)
    h.setSpacing(10)
    col = QVBoxLayout()
    col.setContentsMargins(0, 0, 0, 0)
    col.setSpacing(2)
    t = QLabel(title)
    t.setObjectName("rowtitle")
    col.addWidget(t)
    if sub:
        s = QLabel(sub)
        s.setObjectName("rowsub")
        col.addWidget(s)
    h.addLayout(col, 1)
    if pill_text is not None:
        h.addWidget(_pill(pill_text, pill_ok))
    return card


def _list():
    lw = QListWidget()
    lw.setObjectName("rows")
    lw.setSpacing(0)
    return lw


def _muted(text):
    lab = QLabel(text)
    lab.setObjectName("muted")
    lab.setWordWrap(True)
    return lab


class VoiceStore(QDialog):
    changed = Signal()  # a voice was installed

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Get voices")
        self.resize(780, 600)
        self.setStyleSheet(STYLE + EXTRA)
        self.worker: Worker | None = None
        self.hits = []
        self.files = []
        self.previewer = None

        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 16)
        lay.setSpacing(14)

        head = QHBoxLayout()
        title = QLabel("Get voices")
        title.setObjectName("h")
        head.addWidget(title)
        head.addStretch(1)
        lay.addLayout(head)

        lay.addWidget(self._preview_bar())

        # the three modes live in a stack driven by a prominent segmented switcher,
        # so the Hugging Face search is impossible to miss
        self.stack = QStackedWidget()
        self.stack.addWidget(self._starter_tab())
        self.stack.addWidget(self._search_tab())
        self.stack.addWidget(self._file_tab())
        self.stack.addWidget(self._community_tab())
        lay.addLayout(self._switcher())
        lay.addWidget(self.stack, 1)

        self.busy = QProgressBar()
        self.busy.setObjectName("storebusy")
        self.busy.setRange(0, 0)
        self.busy.setTextVisible(False)
        self.busy.hide()
        lay.addWidget(self.busy)
        self.status = QLabel("")
        self.status.setObjectName("muted")
        self.status.setWordWrap(True)
        lay.addWidget(self.status)
        self._fill_starter()
        # No button should grab Enter as the dialog's default (it was firing Record when the
        # user pressed Enter in a text field). Enter is handled by the fields' returnPressed.
        for b in self.findChildren(QPushButton):
            b.setAutoDefault(False)

    # ---------------------------------------------------------------- mode switcher
    def _switcher(self):
        box = QFrame()
        box.setObjectName("modeseg")
        row = QHBoxLayout(box)
        row.setContentsMargins(3, 3, 3, 3)
        row.setSpacing(2)
        self.mode_group = QButtonGroup(self)
        self.mode_group.setExclusive(True)
        for i, label in enumerate(("Starter voices", "Search Hugging Face", "From file", "Community")):
            b = QPushButton(label)
            b.setObjectName("segbig")
            b.setCheckable(True)
            b.setChecked(i == 0)
            b.setCursor(Qt.PointingHandCursor)
            self.mode_group.addButton(b, i)
            row.addWidget(b)
        self.mode_group.idClicked.connect(self.stack.setCurrentIndex)
        wrap = QHBoxLayout()
        wrap.addWidget(box)
        wrap.addStretch(1)
        return wrap

    # ---------------------------------------------------------------- tabs
    def _starter_tab(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(12)
        v.addWidget(_muted("Speakers from the VCTK research corpus (recorded with consent, Apache-2.0). "
                           "The blends don't sound like any single person."))
        self.starter = _list()
        v.addWidget(self.starter, 1)
        row = QHBoxLayout()
        row.setSpacing(8)
        pv = QPushButton("Preview")
        pv.setToolTip("Hear your recording through this voice (downloads only the ~55 MB model)")
        pv.clicked.connect(self._preview_starter)
        row.addWidget(pv)
        get = QPushButton("Download selected")
        get.setObjectName("primary")
        get.clicked.connect(self._get_starter)
        allb = QPushButton("Download all missing")
        allb.clicked.connect(lambda: self._get_starter(all_missing=True))
        listen = QPushButton("Listen to samples (web)")
        listen.setObjectName("tbtn")
        listen.clicked.connect(lambda: self._open("https://huggingface.co/Nekochu/RVC-VCTK_Voice-sample/tree/main"))
        row.addWidget(get)
        row.addWidget(allb)
        row.addStretch(1)
        row.addWidget(listen)
        v.addLayout(row)
        self.starter.itemDoubleClicked.connect(lambda _: self._get_starter())
        return w

    def _search_tab(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(12)
        warn = QLabel("Community models are made by anyone and many copy real people's voices. Check the "
                      "model page and license, and never use someone's voice to pass as them.")
        warn.setObjectName("warnbanner")
        warn.setWordWrap(True)
        v.addWidget(warn)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.query = QLineEdit()
        self.query.setObjectName("search")
        self.query.setClearButtonEnabled(True)
        self.query.setPlaceholderText("Search RVC voices, e.g. 'female', 'narrator', 'anime' (empty = most popular)")
        self.query.returnPressed.connect(self._search)
        go = QPushButton("Search")
        go.setObjectName("primary")
        go.setIcon(icon("search", "#ffffff", 16))
        go.setIconSize(QSize(16, 16))
        go.clicked.connect(self._search)
        row.addWidget(self.query, 1)
        row.addWidget(go)
        v.addLayout(row)

        # one-tap category searches across all of Hugging Face
        chips = QHBoxLayout()
        chips.setSpacing(6)
        for label, term in (("Popular", ""), ("Female", "female"), ("Male", "male"),
                            ("Anime", "anime"), ("Narrator", "narrator"), ("Game", "game character")):
            c = QPushButton(label)
            c.setObjectName("tbtn")
            c.clicked.connect(lambda _=False, t=term: self._quick_search(t))
            chips.addWidget(c)
        chips.addStretch(1)
        v.addLayout(chips)

        self.results = _list()
        self.results.itemSelectionChanged.connect(self._inspect)
        v.addWidget(self.results, 3)

        v.addWidget(section("Voices in the selected repository"))
        self.file_list = QListWidget()
        self.file_list.currentRowChanged.connect(self._file_picked)
        v.addWidget(self.file_list, 2)

        row = QHBoxLayout()
        row.setSpacing(8)
        name_lab = QLabel("Install as")
        name_lab.setObjectName("muted")
        row.addWidget(name_lab)
        self.name = QLineEdit()
        self.name.setPlaceholderText("name to save as")
        self.name.returnPressed.connect(self._download_repo_voice)   # Enter saves, not Record
        row.addWidget(self.name, 1)
        self.with_index = QCheckBox("include .index")
        self.with_index.setChecked(True)
        self.with_index.setToolTip("Needed for the Similarity slider. Can be large.")
        row.addWidget(self.with_index)
        page = QPushButton("Open page")
        page.setObjectName("tbtn")
        page.clicked.connect(self._open_repo)
        pv = QPushButton("Preview")
        pv.clicked.connect(self._preview_repo)
        row.addWidget(pv)
        dl = QPushButton("Download")
        dl.setObjectName("primary")
        dl.clicked.connect(self._download_repo_voice)
        row.addWidget(page)
        row.addWidget(dl)
        v.addLayout(row)
        return w

    def _file_tab(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(12)
        v.addWidget(section("Install from file"))
        v.addWidget(_muted("Install a voice you already have: an RVC .pth file (an .index next to it is "
                           "picked up automatically) or a .zip that contains them, e.g. from your own training."))
        row = QHBoxLayout()
        b = QPushButton("Choose .pth or .zip …")
        b.setObjectName("primary")
        b.clicked.connect(self._from_file)
        row.addWidget(b)
        row.addStretch(1)
        v.addLayout(row)
        v.addStretch(1)
        return w

    # ---------------------------------------------------------------- community sources
    COMMUNITY_SOURCES = [
        ("Voice Models", "Searchable index of 30,000+ RVC voices; links out mostly to Hugging Face.",
         "https://voice-models.com/"),
        ("ArkanDash — RVC models (Hugging Face)", "A big browsable community voice collection.",
         "https://huggingface.co/ArkanDash/rvc-models-new"),
        ("Politrees — RVC resources (Hugging Face)", "Pretrained/base models and RVC resources.",
         "https://huggingface.co/Politrees/RVC_resources"),
        ("juuxn — RVC models list (Hugging Face)", "A maintained index of models with links.",
         "https://huggingface.co/juuxn/RVCModels"),
    ]

    def _community_tab(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(12)
        self.community_stack = QStackedWidget()
        self.community_stack.addWidget(self._community_gate())
        self.community_stack.addWidget(self._community_sources())
        v.addWidget(self.community_stack)
        return w

    def _community_gate(self):
        g = QWidget()
        v = QVBoxLayout(g)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(12)
        v.addWidget(section("Community sources — please read"))
        msg = QLabel(
            "These catalogues have far more voices than the built-in list, but the models are made "
            "by anyone and many clone real people or copyrighted characters.\n\n"
            "Using someone's voice to pass as them, or using copyrighted material, may be illegal "
            "where you live and can violate others' rights. You alone are responsible for what you "
            "download and how you use it.\n\n"
            "Voicefork and its developer only link to these third-party sites and models for "
            "convenience, and take no responsibility or liability for them or for how you use them.\n\n"
            "By continuing you confirm you understand this and accept full responsibility.")
        msg.setObjectName("muted")
        msg.setWordWrap(True)
        v.addWidget(msg)
        agree = QPushButton("I understand and agree — show sources")
        agree.setObjectName("primary")
        agree.clicked.connect(lambda: self.community_stack.setCurrentIndex(1))
        row = QHBoxLayout()
        row.addWidget(agree)
        row.addStretch(1)
        v.addLayout(row)
        v.addStretch(1)
        return g

    def _community_sources(self):
        s = QWidget()
        v = QVBoxLayout(s)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(10)
        banner = QLabel("You're responsible for what you download here and how you use it. "
                        "Check each model's page and licence; never use a voice to impersonate a real person.")
        banner.setObjectName("warnbanner")
        banner.setWordWrap(True)
        v.addWidget(banner)
        for name, desc, url in self.COMMUNITY_SOURCES:
            panel = QFrame()
            panel.setObjectName("panel")
            h = QHBoxLayout(panel)
            h.setContentsMargins(14, 10, 14, 10)
            h.setSpacing(12)
            box = QVBoxLayout()
            box.setSpacing(2)
            title = QLabel(name)
            sub = QLabel(desc)
            sub.setObjectName("muted")
            sub.setWordWrap(True)
            box.addWidget(title)
            box.addWidget(sub)
            h.addLayout(box, 1)
            open_btn = QPushButton("Open")
            open_btn.setObjectName("tbtn")
            open_btn.clicked.connect(lambda _=False, u=url: self._open(u))
            h.addWidget(open_btn)
            v.addWidget(panel)
        v.addWidget(_muted("Downloaded a .pth or .zip from one of these? Install it with the "
                           "“From file” tab, or paste its Hugging Face repo into “Search Hugging Face”."))
        v.addStretch(1)
        return s

    def _preview_bar(self):
        from .ai import preview
        panel = QFrame()
        panel.setObjectName("panel")
        v = QVBoxLayout(panel)
        v.setContentsMargins(14, 12, 14, 12)
        v.setSpacing(9)
        v.addWidget(section("Preview your voice"))
        row = QHBoxLayout()
        row.setSpacing(8)
        self.rec_btn = QPushButton(f"Record my voice ({preview.DEMO_SECONDS} s)")
        self.rec_btn.setIcon(icon("mic", MUTED, 16))
        self.rec_btn.setIconSize(QSize(16, 16))
        self.rec_btn.clicked.connect(self._record)
        self.play_rec = QPushButton("Play recording")
        self.play_rec.clicked.connect(self._play_recording)
        self.pv_pitch = QSpinBox()
        self.pv_pitch.setRange(-24, 24)
        self.pv_pitch.setSuffix(" st")
        main = self.parent()
        self.pv_pitch.setValue(main.pitch.value() if main is not None and hasattr(main, "pitch") else 0)
        self.pv_pitch.setToolTip("Pitch for previews: about +12 for male → female, -12 for female → male")
        pitch_lab = QLabel("Preview pitch")
        pitch_lab.setObjectName("muted")
        self.rec_state = QLabel("")
        self.rec_state.setObjectName("muted")
        stop = QPushButton("Stop")
        stop.setToolTip("Stop playback")
        stop.clicked.connect(self._stop_audio)
        row.addWidget(self.rec_btn)
        row.addWidget(self.play_rec)
        row.addSpacing(6)
        row.addWidget(pitch_lab)
        row.addWidget(self.pv_pitch)
        row.addWidget(stop)
        row.addSpacing(6)
        row.addWidget(self.rec_state, 1)
        v.addLayout(row)
        self.rec_state.setText("recording saved" if preview.demo_path().is_file()
                               else "record a few sentences first, then preview voices")
        return panel

    # ---------------------------------------------------------------- preview
    def _devices(self):
        main = self.parent()
        mic = main.mic.currentData() if main is not None and hasattr(main, "mic") else None
        out = main.phones.currentData() if main is not None and hasattr(main, "phones") else None
        return mic, out

    def _blocked_by_live(self) -> bool:
        """Recording/previewing while live fights the main engine for the mic and the GPU,
        which can hard-crash the process (heap corruption). Make the user stop live first."""
        main = self.parent()
        if main is not None and getattr(main, "engine", None):
            self.status.setText("Stop live mode first (hit Stop in the main window), "
                                "then record or preview a voice.")
            return True
        return False

    def _record(self):
        from .ai import preview
        if self._blocked_by_live():
            return
        mic, _ = self._devices()
        self.rec_state.setText("Recording… talk now!")
        self._run("Recording …", lambda: preview.record_demo(mic),
                  lambda _: (self.rec_state.setText("recording saved"), self.status.setText("Recorded.")))

    def _play(self, y, sr):
        from .ai import preview
        _, out = self._devices()
        try:
            preview.play(y, sr, out)
        except Exception as e:  # noqa: BLE001
            self._failed(f"Could not play audio: {e}")

    def _stop_audio(self):
        # Only stops playback. Never tear the device down while a worker is recording or
        # converting — calling sd.stop() across threads mid-stream corrupts the audio heap.
        if self.worker and self.worker.isRunning():
            self.status.setText("Hang on — finishing the current step.")
            return
        import sounddevice as sd
        sd.stop()

    def _play_recording(self):
        from .ai import preview
        if self._blocked_by_live():
            return
        if self.worker and self.worker.isRunning():   # don't open playback over an active record
            self.status.setText("Hang on — finishing the current step.")
            return
        clip = preview.load_demo()
        if clip is None:
            self.status.setText("Record your voice first.")
            return
        self._play(clip, preview.DEMO_SR)

    def _start_preview(self, title, fetch):
        from .ai import preview
        if self._blocked_by_live():
            return
        clip = preview.load_demo()
        if clip is None:
            self.status.setText("Record your voice first (button at the top).")
            return
        if self.previewer is None:
            self.previewer = preview.get_previewer()
        pitch, pv = self.pv_pitch.value(), self.previewer

        def work():
            return pv.convert(fetch(), clip, pitch)

        self._run(f"Preparing preview of {title} (first time loads the AI models) …", work,
                  lambda r: (self._play(*r), self.status.setText(f"Playing preview: {title}")))

    def _preview_starter(self):
        from .ai import assets, preview
        it = self.starter.currentItem()
        if it is None:
            self.status.setText("Select a voice first.")
            return
        key = it.data(Qt.UserRole)
        name = it.data(Qt.UserRole + 1)

        def fetch():
            pth = next(f for f in assets.starter_files(key, with_index=False) if f.endswith(".pth"))
            return preview.fetch_pth(assets.STARTER_REPO, pth)

        self._start_preview(name, fetch)

    def _preview_repo(self):
        from .ai import preview
        hit, row = self._current_hit(), self.file_list.currentRow()
        if not hit or not (0 <= row < len(self.files)):
            self.status.setText("Select a repository and a voice file first.")
            return
        vf = self.files[row]
        self._start_preview(vf.path, lambda: preview.fetch_pth(hit.repo_id, vf.path))

    # ---------------------------------------------------------------- worker plumbing
    def _run(self, text, fn, on_done):
        if self.worker and self.worker.isRunning():
            self.status.setText("Busy - wait for the current task to finish.")
            return
        self.status.setText(text)
        self.busy.setRange(0, 0)        # indeterminate until a download reports bytes
        self.busy.setFormat("")
        self.busy.setTextVisible(False)
        self.busy.show()
        self.worker = Worker(fn, self)
        self.worker.progressb.connect(self._on_progress)
        self.worker.done.connect(lambda r: (self.busy.hide(), on_done(r)))
        self.worker.failed.connect(self._failed)
        self.worker.start()

    def _on_progress(self, done: int, total: int):
        if total <= 0:
            return
        self.busy.setRange(0, 100)
        self.busy.setValue(int(done * 100 / total))
        self.busy.setTextVisible(True)
        self.busy.setFormat(f"%p%   ({done / 1e6:.0f} / {total / 1e6:.0f} MB)")

    def _failed(self, msg):
        self.busy.hide()
        from . import net
        if net.is_offline() and net.is_offline_error(msg):
            msg = net.MESSAGE
        if "No module named 'huggingface_hub'" in msg:
            from .hints import pip_install
            msg += f"\n\nInstall it: {pip_install('huggingface_hub')}"
        self.status.setText("Failed.")
        QMessageBox.warning(self, "Get voices", msg)

    def _installed(self, dest):
        self.status.setText(f"Installed: {Path(dest).name}")
        self._fill_starter()
        self.changed.emit()

    def _open(self, url):
        QDesktopServices.openUrl(QUrl(url))

    # ---------------------------------------------------------------- starter
    def _fill_starter(self):
        from .ai import assets
        self.starter.clear()
        for key, (_, name, _) in assets.STARTER.items():
            installed = assets.starter_installed(key)
            it = QListWidgetItem()
            it.setData(Qt.UserRole, key)
            it.setData(Qt.UserRole + 1, name)
            self.starter.addItem(it)
            card = _row_card(name, pill_text="Installed" if installed else "Download",
                             pill_ok=installed)
            it.setSizeHint(card.sizeHint())
            self.starter.setItemWidget(it, card)

    def _get_starter(self, all_missing=False):
        from .ai import assets
        if all_missing:
            keys = [k for k in assets.STARTER if not assets.starter_installed(k)]
        else:
            it = self.starter.currentItem()
            keys = [it.data(Qt.UserRole)] if it is not None else []
        keys = [k for k in keys if not assets.starter_installed(k)]
        if not keys:
            self.status.setText("Nothing to download (select a voice that isn't installed).")
            return

        def work():
            w = self.worker
            for k in keys:
                assets.get_starter_voice(k, progress=lambda d, t: w.progressb.emit(d, t))
            return f"{len(keys)} voice(s)"

        self._run(f"Downloading {len(keys)} voice(s) (~200 MB each) …", work, self._installed)

    # ---------------------------------------------------------------- search
    def _quick_search(self, term: str):
        self.query.setText(term)
        self._search()

    def _search(self):
        from .ai import catalog
        q = self.query.text()
        self._run("Searching Hugging Face …", lambda: catalog.search(q), self._show_hits)

    def _show_hits(self, hits):
        self.hits = hits
        self.results.clear()
        self.file_list.clear()
        for h in hits:
            it = QListWidgetItem()
            self.results.addItem(it)
            sub = f"{h.license}   ·   {h.downloads:,} downloads   ·   {h.updated}"
            card = _row_card(h.repo_id, sub=sub)
            it.setSizeHint(card.sizeHint())
            self.results.setItemWidget(it, card)
        self.status.setText(f"{len(hits)} repositories. Select one to see its voices.")

    def _current_hit(self):
        r = self.results.currentRow()
        return self.hits[r] if 0 <= r < len(self.hits) else None

    def _inspect(self):
        from .ai import catalog
        hit = self._current_hit()
        if not hit or (self.worker and self.worker.isRunning()):
            return
        self.file_list.clear()
        self._run(f"Looking inside {hit.repo_id} …", lambda: catalog.repo_voices(hit.repo_id), self._show_files)

    def _show_files(self, files):
        self.files = files
        self.file_list.clear()
        for f in files:
            self.file_list.addItem(QListWidgetItem(f.label))
        if files:
            self.file_list.setCurrentRow(0)
            self.status.setText(f"{len(files)} voice file(s). Pick one and press Download.")
        else:
            self.status.setText("No RVC voice files (.pth or .zip) in this repository.")

    def _file_picked(self, row):
        if 0 <= row < len(self.files):
            self.name.setText(self.files[row].default_name)

    def _open_repo(self):
        hit = self._current_hit()
        if hit:
            self._open(hit.url)

    def _download_repo_voice(self):
        from .ai import catalog
        hit, row = self._current_hit(), self.file_list.currentRow()
        if not hit or not (0 <= row < len(self.files)):
            self.status.setText("Select a repository and a voice file first.")
            return
        vf, name, idx = self.files[row], self.name.text().strip(), self.with_index.isChecked()
        if not name:
            self.status.setText("Give the voice a name.")
            return

        def work():
            w = self.worker
            return catalog.install_from_repo(hit.repo_id, vf, name, idx,
                                             progress=lambda d, t: w.progressb.emit(d, t))

        self._run(f"Downloading {vf.path} …", work, self._installed)

    # ---------------------------------------------------------------- local file
    def _from_file(self):
        from .ai import catalog
        path, _ = QFileDialog.getOpenFileName(self, "Choose a voice", str(Path.home() / "Downloads"),
                                              "RVC voice (*.pth *.zip)")
        if not path:
            return
        p = Path(path)
        name, ok = QInputDialog.getText(self, "Install voice", "Name:", text=catalog.safe_name(p.stem))
        if ok and name.strip():
            self._run(f"Installing {p.name} …", lambda: catalog.install_from_file(p, name.strip()), self._installed)

    def closeEvent(self, e):
        if self.worker and self.worker.isRunning():
            self.status.setText("Still working - it will finish in the background.")
        super().closeEvent(e)
