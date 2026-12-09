"""Desktop UI (PySide6).  python -m voicefork gui

One window, four sections picked from a left sidebar (they share one Go live button):
  AI voice   - RVC voices (NVIDIA GPU); effect presets can be layered on top
  Effects    - the numpy effect presets (runs on any PC), plus saved Custom presets
  Soundboard - clips mixed into your live voice
  Settings   - audio devices, input gate, privacy

Anything slow (loading torch/models, CUDA warm-up, downloads) runs in a worker
thread so the window never freezes.

Layout + theme by Dank (Voicefork). This is a visual/layout refactor: the widget
tree and stylesheet changed, but every control keeps the same wiring as before.
"""
from __future__ import annotations

import json
import math
import os
import sys
import time
import traceback

# pynput imports six.moves. If that happens after PySide6 is loaded, PySide6's import
# hook trips over six's lazy importer and the app crashes on start
# ("'_SixMetaPathImporter' object has no attribute '_path'"). Importing pynput before
# Qt avoids it. Any failure here is reported later by HotkeyManager.start().
try:
    import pynput.keyboard  # noqa: F401
    import pynput.mouse  # noqa: F401
except Exception:
    pass

from PySide6.QtCore import QSettings, Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtCore import QPointF, QRectF, QSize
from PySide6.QtGui import QColor, QDesktopServices, QFont, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QCheckBox, QComboBox, QFileDialog, QFormLayout, QFrame, QGridLayout, QHBoxLayout,
    QLabel, QLineEdit, QListWidget, QMainWindow, QMessageBox, QProgressBar, QPushButton, QScrollArea, QSizePolicy,
    QSlider, QTabWidget, QToolButton, QVBoxLayout, QWidget,
)

from .presets import CUSTOM_PREFIX, PRESETS, set_custom

# Flat, calm dark theme with one red accent (the mockup's #ff2a24). No glow, thin lines.
GROUND, SIDE, SURFACE, RAISED, TILE = "#16141a", "#131117", "#1d1a22", "#201d26", "#1b1922"
INK, MUTED, FAINT = "#e8e8ec", "#86838f", "#5f5d68"
RED, GREEN, TRACK = "#ff2a24", "#3fcf6a", "#2a2730"
LINE = "rgba(255,255,255,0.06)"       # QSS only (QColor can't parse rgba())
# Kept for code that paints by name (logo/icon). ON_AIR used to be a separate hue; now it's the accent.
ON_AIR = RED
MONO = "'Cascadia Mono', Consolas, 'DejaVu Sans Mono', monospace"

# Footer / link destinations.
DISCORD_URL = "https://discord.gg/r2d7wHQtwB"
HELP_URL = "https://github.com/Dank-zz/voicefork#readme"
KOFI_URL = "https://ko-fi.com/dankzz"

STYLE = f"""
QWidget {{ background: {GROUND}; color: {INK}; font-size: 13px; }}
QToolTip {{ background: {RAISED}; color: {INK}; border: 1px solid {LINE}; padding: 4px 6px; }}

/* sidebar */
QWidget#side {{ background: {SIDE}; border-right: 1px solid {LINE}; }}
QLabel#brand {{ font-size: 15px; font-weight: 600; }}
QPushButton#nav {{ text-align: left; padding: 10px 11px; border: none; border-left: 2px solid transparent;
                   border-radius: 7px; color: {MUTED}; font-weight: 500; }}
QPushButton#nav:hover {{ color: {INK}; background: rgba(255,255,255,0.04); }}
QPushButton#nav:checked {{ color: {INK}; background: rgba(255,255,255,0.05); border-left: 2px solid {RED}; }}
QFrame#navsep {{ background: {LINE}; max-height: 1px; min-height: 1px; border: none; }}
QPushButton#navfoot {{ text-align: left; padding: 9px 11px; border: none; border-radius: 7px;
                       color: {MUTED}; font-weight: 500; }}
QPushButton#navfoot:hover {{ color: {INK}; background: rgba(255,255,255,0.04); }}

/* top strip */
QWidget#topstrip {{ border-bottom: 1px solid {LINE}; }}
QLabel#chip {{ color: {MUTED}; font-size: 12px; }}
QLabel#dot {{ border-radius: 4px; background: {GREEN}; }}
QLabel#dot[bad="true"] {{ background: {RED}; }}
QLabel#dot[off="true"] {{ background: {FAINT}; }}
QLabel#pill {{ font-size: 11px; font-weight: 600; letter-spacing: 0.8px; padding: 5px 12px;
              border-radius: 11px; background: {TRACK}; color: {MUTED}; }}
QLabel#pill[state="live"] {{ background: {RED}; color: #ffffff; }}
QLabel#pill[state="busy"] {{ color: {INK}; }}

/* download bar strip */
QWidget#dlrow {{ border-bottom: 1px solid {LINE}; }}
QLabel#dllabel {{ color: {MUTED}; font-family: {MONO}; font-size: 12px; }}

/* general labels */
QLabel#muted, QFormLayout QLabel {{ color: {MUTED}; }}
QLabel#mono {{ color: {MUTED}; font-family: {MONO}; font-size: 12px; }}
QLabel#value {{ color: {MUTED}; font-family: {MONO}; font-size: 12px; }}
QLabel#field {{ color: {MUTED}; }}
QLabel#slabel {{ color: {INK}; font-weight: 500; font-size: 12.5px; }}
QLabel#section {{ color: {MUTED}; font-size: 11px; font-weight: 600; letter-spacing: 1px; }}
QLabel#h {{ font-size: 17px; font-weight: 600; }}
QLabel#rpname {{ font-size: 17px; font-weight: 600; }}
QLabel#rpsub {{ color: {MUTED}; font-size: 12px; }}
QLabel#meterlab {{ color: {FAINT}; font-size: 10px; font-weight: 600; letter-spacing: 1px; }}

QFrame#hr {{ background: {LINE}; max-height: 1px; min-height: 1px; border: none; }}
QWidget#right {{ border-left: 1px solid {LINE}; }}
QWidget#bbar {{ background: {SIDE}; border-top: 1px solid {LINE}; }}

/* search box */
QLineEdit#search {{ background: {SURFACE}; border: 1px solid {LINE}; border-radius: 8px; padding: 7px 10px;
                    color: {INK}; }}
QLineEdit {{ background: {SURFACE}; border: 1px solid {LINE}; border-radius: 7px; padding: 7px 10px; color: {INK}; }}
QLineEdit:focus, QLineEdit#search:focus {{ border-color: rgba(255,255,255,0.14); }}
QLineEdit:disabled {{ color: {FAINT}; }}

/* the routing summary / update / setup rows (now in Settings) */
QPushButton#route {{ text-align: left; padding: 9px 12px; background: {SURFACE}; border: 1px solid {LINE};
                     border-radius: 8px; color: {MUTED}; }}
QPushButton#update {{ text-align: left; padding: 9px 12px; color: {INK}; background: {RAISED};
                      border: 1px solid {LINE}; border-radius: 8px; }}
QPushButton#setup {{ text-align: left; padding: 9px 12px; color: {RED}; background: #221215;
                     border: 1px solid #3a1f22; border-radius: 8px; }}

QScrollArea {{ border: none; background: transparent; }}
QScrollBar:vertical {{ background: transparent; width: 8px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: #3a3742; border-radius: 3px; min-height: 24px; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: none; }}
QScrollBar:horizontal {{ background: transparent; height: 8px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: #3a3742; border-radius: 3px; min-width: 24px; }}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0; }}
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{ background: none; }}

/* a flat tabwidget whose bar we hide: the sidebar drives it */
QTabWidget::pane {{ border: none; }}
QTabBar::tab {{ height: 0; width: 0; margin: 0; padding: 0; border: none; }}

/* buttons */
QPushButton {{ background: {RAISED}; border: 1px solid {LINE}; border-radius: 7px; padding: 7px 12px; color: {INK}; }}
QPushButton:hover {{ border-color: rgba(255,255,255,0.14); }}
QPushButton:disabled {{ color: {FAINT}; }}
QPushButton#tbtn {{ background: transparent; color: {MUTED}; font-weight: 500; font-size: 12.5px; padding: 7px 12px; }}
QPushButton#tbtn:hover {{ color: {INK}; border-color: rgba(255,255,255,0.14); }}
/* icon-on-top tiles (QToolButton with a child icon/name/sub layout) */
QToolButton#tile {{ background: {TILE}; border: 1px solid {LINE}; border-radius: 10px; }}
QToolButton#tile:hover {{ border-color: rgba(255,255,255,0.14); }}
QToolButton#tile:checked {{ border-color: {RED}; }}
QToolButton#tilenew {{ background: transparent; border: 1px dashed rgba(255,255,255,0.16); border-radius: 10px; }}
QToolButton#tilenew:hover {{ border-color: rgba(255,255,255,0.28); }}
QToolButton#tilenew:checked {{ border: 1px solid {RED}; }}
QLabel#tileicon, QLabel#tilename, QLabel#tilesub {{ background: transparent; }}
QLabel#tilename {{ color: {INK}; font-weight: 500; font-size: 13px; }}
QLabel#tilesub {{ color: {MUTED}; font-size: 11px; }}
QPushButton#seg {{ border: none; border-radius: 5px; padding: 5px 10px; background: transparent; color: {MUTED}; }}
QPushButton#seg:checked {{ background: {RAISED}; color: #ffffff; }}
QPushButton#start {{ background: {RED}; color: #ffffff; border: none; border-radius: 8px;
                     padding: 10px 22px; font-weight: 600; }}
QPushButton#start:disabled {{ background: {RAISED}; color: {MUTED}; }}
QPushButton#start[live="true"] {{ background: {TRACK}; color: {INK}; }}
QPushButton#primary {{ background: {RED}; border: 1px solid {RED}; color: #ffffff; }}
QPushButton#mute:checked {{ background: {RED}; border-color: {RED}; color: #ffffff; }}
QPushButton#star {{ background: transparent; border: none; color: {FAINT}; font-size: 16px; padding: 0; }}
QPushButton#star:hover {{ color: {INK}; }}
QPushButton#star[on="true"] {{ color: {RED}; }}
QLabel#badge {{ color: {RED}; border: 1px solid {RED}; border-radius: 4px; background: {GROUND};
                font-size: 8px; font-weight: 600; padding: 0px 3px; }}

QFrame#segbox {{ background: {TRACK}; border: none; border-radius: 7px; }}

QComboBox, QListWidget {{ background: {SURFACE}; border: 1px solid {LINE}; border-radius: 7px; padding: 6px 9px; }}
QComboBox QAbstractItemView {{ background: {SURFACE}; selection-background-color: {RAISED}; border: 1px solid {LINE}; outline: none; padding: 4px; }}
QComboBox QAbstractItemView::item {{ padding: 6px 9px; border-radius: 5px; min-height: 18px; }}
QComboBox::drop-down {{ border: none; width: 22px; subcontrol-origin: padding; subcontrol-position: center right; }}
QComboBox::down-arrow {{ image: none; width: 0; height: 0; border-left: 4px solid transparent; border-right: 4px solid transparent; border-top: 5px solid {MUTED}; margin-right: 9px; }}
QComboBox:hover, QComboBox:focus {{ border-color: rgba(255,255,255,0.14); }}
QComboBox:disabled {{ color: {FAINT}; }}
QSpinBox, QDoubleSpinBox {{ background: {SURFACE}; border: 1px solid {LINE}; border-radius: 7px; padding: 5px 8px; color: {INK}; }}
QSpinBox:hover, QSpinBox:focus, QDoubleSpinBox:hover, QDoubleSpinBox:focus {{ border-color: rgba(255,255,255,0.14); }}
QSpinBox:disabled, QDoubleSpinBox:disabled {{ color: {FAINT}; }}
QSpinBox::up-button, QDoubleSpinBox::up-button {{ subcontrol-origin: border; subcontrol-position: top right; width: 16px; border: none; background: transparent; }}
QSpinBox::down-button, QDoubleSpinBox::down-button {{ subcontrol-origin: border; subcontrol-position: bottom right; width: 16px; border: none; background: transparent; }}
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {{ image: none; width: 0; height: 0; border-left: 4px solid transparent; border-right: 4px solid transparent; border-bottom: 5px solid {MUTED}; }}
QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {{ image: none; width: 0; height: 0; border-left: 4px solid transparent; border-right: 4px solid transparent; border-top: 5px solid {MUTED}; }}
QSpinBox::up-arrow:hover, QDoubleSpinBox::up-arrow:hover {{ border-bottom-color: {INK}; }}
QSpinBox::down-arrow:hover, QDoubleSpinBox::down-arrow:hover {{ border-top-color: {INK}; }}
QSpinBox::up-arrow:disabled, QSpinBox::down-arrow:disabled, QDoubleSpinBox::up-arrow:disabled, QDoubleSpinBox::down-arrow:disabled {{ border-bottom-color: {FAINT}; border-top-color: {FAINT}; }}
QListWidget {{ padding: 5px; outline: none; }}
QListWidget::item {{ padding: 7px 9px; border-radius: 6px; color: #c9cbd1; }}
QListWidget::item:selected {{ background: {RAISED}; color: #ffffff; }}
QListWidget::item:hover {{ background: rgba(255,255,255,0.04); }}

QCheckBox {{ spacing: 8px; color: {MUTED}; }}
QCheckBox::indicator {{ width: 16px; height: 16px; border: 1px solid {LINE}; border-radius: 4px; background: {SURFACE}; }}
QCheckBox::indicator:hover {{ border-color: rgba(255,255,255,0.22); }}
QCheckBox::indicator:checked {{ background: {RED}; border-color: {RED}; }}
QCheckBox::indicator:disabled {{ background: {TRACK}; border-color: {LINE}; }}
QCheckBox:disabled {{ color: {FAINT}; }}

QProgressBar {{ background: {TRACK}; border: none; border-radius: 3px; height: 5px; max-height: 5px; }}
QProgressBar::chunk {{ background: {GREEN}; border-radius: 3px; }}
QProgressBar#dlbar {{ height: 7px; max-height: 7px; }}
QProgressBar#dlbar::chunk {{ background: {RED}; }}
QProgressBar#storebusy {{ height: 16px; max-height: 16px; border-radius: 4px; background: {TRACK}; color: {INK}; }}
QProgressBar#storebusy::chunk {{ background: {RED}; border-radius: 4px; }}
QSlider::groove:horizontal {{ height: 5px; border-radius: 3px; background: {TRACK}; }}
QSlider::sub-page:horizontal {{ height: 5px; border-radius: 3px; background: {RED}; }}
QSlider::handle:horizontal {{ background: #ffffff; width: 13px; height: 13px; margin: -5px 0; border-radius: 7px; }}
QSlider::sub-page:horizontal:disabled {{ background: #3a3c42; }}
QSlider::handle:horizontal:disabled {{ background: {FAINT}; }}
"""


def short_device(name: str) -> str:
    """'Mikrofon (Yeti X)' -> 'Yeti X'."""
    if "(" in name and name.rstrip().endswith(")"):
        inner = name[name.index("(") + 1:name.rindex(")")].strip()
        return inner or name
    return name


class Switch(QCheckBox):
    """A checkbox painted as a toggle switch. Drawn by hand: Qt stylesheets can't draw the knob,
    and image-based indicators don't load reliably on every setup."""

    TRACK_W, TRACK_H, GAP = 30, 17, 8

    def __init__(self, text, checked):
        super().__init__(text)
        self.setChecked(checked)
        self.setCursor(Qt.PointingHandCursor)

    def sizeHint(self):
        fm = self.fontMetrics()
        return QSize(self.TRACK_W + self.GAP + fm.horizontalAdvance(self.text()) + 2,
                     max(self.TRACK_H, fm.height()) + 4)

    def minimumSizeHint(self):
        return self.sizeHint()

    def hitButton(self, pos):
        return self.rect().contains(pos)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        on, enabled = self.isChecked(), self.isEnabled()
        y = (self.height() - self.TRACK_H) / 2
        r = self.TRACK_H / 2
        p.setPen(Qt.NoPen)
        if on:
            p.setBrush(QColor(RED if enabled else "#5b5e66"))
        else:
            p.setBrush(QColor("#3a3742"))
        p.drawRoundedRect(QRectF(0, y, self.TRACK_W, self.TRACK_H), r, r)
        p.setBrush(QColor("#ffffff" if enabled else "#c9cbd1"))
        cx = self.TRACK_W - r if on else r
        p.drawEllipse(QPointF(cx, y + r), r - 2.5, r - 2.5)
        if self.hasFocus():
            p.setPen(QPen(QColor(RED), 1.5))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(QRectF(-1, y - 1, self.TRACK_W + 2, self.TRACK_H + 2), r + 1, r + 1)
        p.setPen(QColor(INK if (on and enabled) else MUTED if enabled else "#5b5e66"))
        p.setFont(self.font())
        p.drawText(QRectF(self.TRACK_W + self.GAP, 0, self.width(), self.height()),
                   Qt.AlignVCenter | Qt.AlignLeft, self.text())
        p.end()


# The mark from the mockup: five bars of a waveform, drawn on a 24-unit grid.
LOGO_BARS = ((4, 10, 14), (8, 7, 17), (12, 4, 20), (16, 8, 16), (20, 11, 13))


def paint_logo(p: QPainter, size: float, color: str = INK, width: float = 1.8):
    k = size / 24
    pen = QPen(QColor(color), width * k)
    pen.setCapStyle(Qt.RoundCap)
    p.setPen(pen)
    for x, y0, y1 in LOGO_BARS:
        p.drawLine(QPointF(x * k, y0 * k), QPointF(x * k, y1 * k))


class Logo(QWidget):
    """The mark on a rounded dark square, like the mockup's sidebar brand."""

    def __init__(self, size=32):
        super().__init__()
        self.setFixedSize(size, size)

    def paintEvent(self, _event):
        n = self.width()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#101113"))
        p.drawRoundedRect(QRectF(0, 0, n, n), n * 0.25, n * 0.25)
        p.translate(n * 0.14, n * 0.14)
        paint_logo(p, n * 0.72, color="#ececef", width=2.2)
        p.end()


def app_icon() -> QIcon:
    """Window/taskbar icon: the real multi-size icon.ico if present, else painted at runtime.

    The packaged icon.ico gives Windows proper icon handles for the taskbar; the painted
    fallback is only used if the file is missing (e.g. a source checkout)."""
    ico = os.path.join(os.path.dirname(os.path.abspath(__file__)), "icon.ico")
    if os.path.isfile(ico):
        from_file = QIcon(ico)
        if not from_file.isNull():
            return from_file
    icon = QIcon()
    for n in (16, 24, 32, 48, 64, 128, 256):
        pm = QPixmap(n, n)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#101113"))
        p.drawRoundedRect(QRectF(0, 0, n, n), n * 0.22, n * 0.22)
        p.translate(n * 0.14, n * 0.14)
        paint_logo(p, n * 0.72, color="#ececef", width=2.2)
        p.end()
        icon.addPixmap(pm)
    return icon


# ---------------------------------------------------------------- line icons
def _paint_glyph(p: QPainter, kind: str, s: float, width: float):
    """Draw a simple line glyph on a 24-unit grid scaled to s. Approximate, no assets."""
    k = s / 24

    def P(x, y):
        return QPointF(x * k, y * k)

    def line(x1, y1, x2, y2):
        p.drawLine(P(x1, y1), P(x2, y2))

    def ell(cx, cy, r, fill=False):
        p.setBrush(QColor(p.pen().color()) if fill else Qt.NoBrush)
        p.drawEllipse(P(cx, cy), r * k, r * k)
        p.setBrush(Qt.NoBrush)

    def rect(x, y, w, h, rr=2.0):
        p.drawRoundedRect(QRectF(x * k, y * k, w * k, h * k), rr * k, rr * k)

    def arc(x, y, w, h, start_deg, span_deg):
        p.drawArc(QRectF(x * k, y * k, w * k, h * k), int(start_deg * 16), int(span_deg * 16))

    if kind == "mic":
        rect(9, 3, 6, 11, 3)
        arc(6.5, 8, 11, 11, 180, 180)
        line(12, 17, 12, 21)
        line(8.5, 21, 15.5, 21)
    elif kind == "fx":
        line(4, 8, 13, 8)
        line(17, 8, 20, 8)
        line(4, 16, 7, 16)
        line(11, 16, 20, 16)
        ell(15, 8, 2.2)
        ell(9, 16, 2.2)
    elif kind == "grid":
        rect(4, 4, 7, 7, 1.5)
        rect(13, 4, 7, 7, 1.5)
        rect(4, 13, 7, 7, 1.5)
        rect(13, 13, 7, 7, 1.5)
    elif kind == "gear":
        ell(12, 12, 3.2)
        for a in range(0, 360, 45):
            rad = math.radians(a)
            dx, dy = math.cos(rad), math.sin(rad)
            line(12 + dx * 5, 12 + dy * 5, 12 + dx * 8, 12 + dy * 8)
    elif kind == "keyboard":
        rect(3, 7, 18, 11, 2)
        for x in (7, 10, 13, 16):
            line(x, 11, x + 1, 11)
        line(8, 15, 16, 15)
    elif kind == "chat":
        rect(4, 5, 16, 11, 3)
        line(8, 16, 8, 19)
        line(8, 19, 11, 16)
    elif kind == "help":
        ell(12, 12, 9)
        arc(9.5, 7.5, 5, 5, 200, 210)
        line(12, 13, 12, 14)
        ell(12, 16.8, 0.7, fill=True)
    elif kind == "coffee":
        rect(5, 8, 11, 8, 1.5)
        arc(14, 8.5, 6, 6, 300, 200)
        line(5, 20, 16, 20)
    elif kind == "search":
        ell(11, 11, 6.5)
        line(15.6, 15.6, 21, 21)


def icon(kind: str, color: str = MUTED, size: int = 18, width: float = 1.6) -> QIcon:
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    pen = QPen(QColor(color), width)
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    _paint_glyph(p, kind, size, width)
    p.end()
    return QIcon(pm)


def switch(text, checked):
    return Switch(text, checked)


def field(text):
    lab = QLabel(text)
    lab.setObjectName("field")
    return lab


class Tile(QToolButton):
    """A checkable grid tile with the icon ON TOP of the name (the mockup layout),
    plus a muted sub-line. It's a QToolButton (a QAbstractButton) so it still drops
    into a QButtonGroup and is styled by the #tile / #tilenew QSS, including the
    checked border. The glyph/name/sub are child QLabels (transparent to mouse
    events) laid out vertically; the button itself carries no text or icon, so
    nothing renders to the left."""

    def __init__(self, name: str, sub: str = "", glyph: str | None = None,
                 glyph_color: str = MUTED, new: bool = False):
        super().__init__()
        self.setObjectName("tilenew" if new else "tile")
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setMinimumSize(140, 96)
        v = QVBoxLayout(self)
        v.setContentsMargins(12, 14, 12, 14)
        v.setSpacing(5)
        v.setAlignment(Qt.AlignCenter)
        if glyph is not None:
            ic = QLabel()
            ic.setObjectName("tileicon")
            ic.setAttribute(Qt.WA_TransparentForMouseEvents)
            ic.setAlignment(Qt.AlignCenter)
            ic.setPixmap(icon(glyph, glyph_color, 24).pixmap(QSize(24, 24)))
            v.addWidget(ic, 0, Qt.AlignHCenter)
        self.name_lbl = QLabel(name)
        self.name_lbl.setObjectName("tilename")
        self.name_lbl.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.name_lbl.setAlignment(Qt.AlignCenter)
        self.name_lbl.setWordWrap(True)
        v.addWidget(self.name_lbl)
        if sub:
            self.sub_lbl = QLabel(sub)
            self.sub_lbl.setObjectName("tilesub")
            self.sub_lbl.setAttribute(Qt.WA_TransparentForMouseEvents)
            self.sub_lbl.setAlignment(Qt.AlignCenter)
            self.sub_lbl.setWordWrap(True)
            v.addWidget(self.sub_lbl)

    # QToolButton sizes itself from its own text/icon and ignores a child layout, which
    # would collapse the tile; defer to the layout so the icon+name+sub drive the size.
    def sizeHint(self):
        lay = self.layout()
        return lay.sizeHint() if lay is not None else super().sizeHint()

    def minimumSizeHint(self):
        lay = self.layout()
        return lay.minimumSize() if lay is not None else super().minimumSizeHint()


class Meter(QWidget):
    """A thin, flat level bar painted by hand: a rounded TRACK with a GREEN fill and
    zero native chrome (a QProgressBar draws a groove that reads as a little box).
    Mirrors the slice of the QProgressBar API the meter code uses (setRange/setValue/
    value), so _tick and _stop keep working unchanged."""

    def __init__(self, thickness: int = 5):
        super().__init__()
        self._lo, self._hi, self._val = 0, 100, 0
        self.setFixedHeight(thickness)
        self.setMinimumWidth(80)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def setRange(self, lo, hi):
        self._lo, self._hi = int(lo), int(hi)
        self.update()

    def setValue(self, v):
        v = max(self._lo, min(self._hi, int(v)))
        if v != self._val:
            self._val = v
            self.update()

    def value(self):
        return self._val

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        r = h / 2
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(TRACK))
        p.drawRoundedRect(QRectF(0, 0, w, h), r, r)
        span = self._hi - self._lo
        frac = 0.0 if span <= 0 else max(0.0, min(1.0, (self._val - self._lo) / span))
        fw = w * frac
        if fw > 0:
            p.setBrush(QColor(GREEN))
            p.drawRoundedRect(QRectF(0, 0, fw, h), r, r)
        p.end()


class GridHost(QWidget):
    """A plain container whose resizeEvent calls a callback, so a grid of tiles inside
    it can reflow its column count to fit the available width."""

    def __init__(self):
        super().__init__()
        self.on_resize = None

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.on_resize is not None:
            self.on_resize()


from .ai.hwcheck import MODES as QUALITY  # noqa: E402  name -> (block s, pitch tracker, context s)

HW_CHECK_VERSION = "2"   # bump to make everyone re-run the speed check (2: AMD/Intel GPUs via DirectML)


class Task(QThread):
    """Run fn() off the UI thread, report back with a signal."""
    done = Signal(object)
    failed = Signal(str)
    progress = Signal(str)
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


TILE_DESC = {  # short enough for the tile grid
    "clean": "your normal voice", "deep": "lower, bigger", "chipmunk": "fast and squeaky",
    "demon": "low and gritty", "giant": "huge, in a hall", "robot": "metallic",
    "alien": "warbly sci-fi", "radio": "walkie-talkie", "megaphone": "loud and honky",
    "cave": "echoing", "8bit": "retro console",
}

# Placeholder knobs for the Custom effect (name, slider lo, hi, default, scale, formatter).
# Each knob maps to real DSP in presets.custom_effects (formant is an EQ tilt for now).
CUSTOM_KNOBS = [
    ("Pitch", -24, 24, 0, 1, lambda x: f"{x:+.0f} st"),
    ("Formant", -10, 10, 0, 2, lambda x: f"{x:+.1f}"),
    ("Drive / fry", 0, 100, 20, 100, lambda x: f"{x * 100:.0f}%"),
    ("Reverb", 0, 100, 15, 100, lambda x: f"{x * 100:.0f}%"),
    ("Bitcrush", 0, 100, 0, 100, lambda x: f"{x * 100:.0f}%"),
    ("Wobble", 0, 100, 8, 100, lambda x: f"{x * 100:.0f}%"),
]
CUSTOM_KEYS = ["pitch", "formant", "drive", "reverb", "bitcrush", "wobble"]


def section(text):
    lab = QLabel(text.upper())
    lab.setObjectName("section")
    return lab


class Segmented(QWidget):
    """A row of joined toggle buttons; API mirrors the bits of QComboBox we use."""

    def __init__(self, options, current):
        super().__init__()
        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        box = QFrame()
        box.setObjectName("segbox")
        outer.addWidget(box)
        outer.addStretch(1)
        row = QHBoxLayout(box)
        row.setContentsMargins(3, 3, 3, 3)
        row.setSpacing(2)
        self.group = QButtonGroup(self)
        for opt in options:
            b = QPushButton(opt)
            b.setObjectName("seg")
            b.setCheckable(True)
            b.setChecked(opt == current)
            self.group.addButton(b)
            row.addWidget(b)
        if self.group.checkedButton() is None:
            self.group.buttons()[0].setChecked(True)

    def currentText(self):
        return self.group.checkedButton().text()

    def setCurrentText(self, text):
        for b in self.group.buttons():
            if b.text() == text:
                b.setChecked(True)


def labeled_slider(lo, hi, value, scale, fmt):
    """Integer QSlider showing value/scale with a live label, laid out in a row."""
    s = QSlider(Qt.Horizontal)
    s.setRange(lo, hi)
    s.setValue(value)
    lab = QLabel(fmt(value / scale))
    lab.setObjectName("value")
    lab.setMinimumWidth(56)
    lab.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
    s.valueChanged.connect(lambda v: lab.setText(fmt(v / scale)))
    row = QHBoxLayout()
    row.addWidget(s, 1)
    row.addWidget(lab)
    return s, row


def panel_slider(title, lo, hi, value, scale, fmt):
    """A slider with its name on the left of a header row and the live value on the right,
    the track below — the vertical layout the mockup's right panel uses."""
    s = QSlider(Qt.Horizontal)
    s.setRange(lo, hi)
    s.setValue(value)
    val = QLabel(fmt(value / scale))
    val.setObjectName("value")
    val.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
    s.valueChanged.connect(lambda v: val.setText(fmt(v / scale)))
    name = QLabel(title)
    name.setObjectName("slabel")
    head = QHBoxLayout()
    head.setContentsMargins(0, 0, 0, 0)
    head.addWidget(name)
    head.addStretch(1)
    head.addWidget(val)
    box = QVBoxLayout()
    box.setContentsMargins(0, 0, 0, 0)
    box.setSpacing(7)
    box.addLayout(head)
    box.addWidget(s)
    return s, box


class MainWindow(QMainWindow):
    # section name -> QTabWidget page index (the internal order is kept so all the
    # existing tab logic — audio_tab, _tab_changed, _hotkey_action — works unchanged).
    SECTIONS = {"fx": 0, "ai": 1, "sb": 2, "set": 3}

    def __init__(self):
        super().__init__()
        self.setWindowTitle("Voicefork")
        self.setWindowIcon(app_icon())           # taskbar/window icon on the window itself, not just the app
        self.setMinimumSize(900, 620)
        self.resize(1120, 720)
        self.cfg = QSettings("voicefork", "voicefork")
        if not self.cfg.allKeys():               # carry settings over from the app's old name
            old = QSettings("voicechanger", "voicechanger")
            for k in old.allKeys():
                self.cfg.setValue(k, old.value(k))
        # Data-folder picker: point models/voices at another drive. assets.home()
        # already honours VOICEFORK_HOME, so apply the saved choice here before any
        # asset path is resolved. An env var set outside the app still wins.
        # (HuBERT/RMVPE live under <home>/assets and are shared across all voices.)
        data_dir = self.cfg.value("adv/data_dir", "", type=str)
        if data_dir and not os.environ.get("VOICEFORK_HOME") and not os.environ.get("VOICECHANGER_HOME"):
            os.environ["VOICEFORK_HOME"] = data_dir
        from . import net
        net.set_offline(net.from_env() or self.cfg.value("offline", False, type=bool))
        self.engine = None          # VoiceEngine or AIVoiceEngine
        self.mode = None            # "fx" or "ai"
        self.task: Task | None = None
        self.shared = None          # AI: HuBERT/RMVPE, kept between starts
        self.voice_cache = {}       # AI: name -> RVCVoice
        self.voice_settings = None  # AI: shared VoiceSettings
        self.mon = None             # Monitor (hear yourself)
        self._orphans: list = []     # tasks left running after the user skipped them
        self._wanted: dict = {}     # device name the user picked per role, kept across rescans
        self.pending_rescan = False  # devices changed while live: rescan after Stop
        self.dev_timer = QTimer(self)
        self.dev_timer.setSingleShot(True)
        self.dev_timer.setInterval(1500)    # Windows sends a burst of change events: wait for quiet
        self.dev_timer.timeout.connect(self._devices_changed)
        self.cable_skip = False     # user chose "Go live anyway" without a virtual cable
        self._nav: list = []        # (button, glyph-kind) for recolouring the active icon

        root = QWidget()
        outer = QVBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.setCentralWidget(root)

        # the four sections live in a tabwidget whose bar is hidden; the sidebar drives it
        self.tabs = QTabWidget()
        self.tabs.tabBar().hide()
        self.tabs.insertTab(self.SECTIONS["fx"], self._fx_tab(), "Effects")
        self.tabs.insertTab(self.SECTIONS["ai"], self._ai_tab(), "AI voice")
        from .soundboard import ClipCache
        from .soundboard_ui import SoundboardTab
        self.sb_mix = None          # Mixer inside the live engine (others hear it)
        self.sb_local = None        # LocalPlayer on your headphones (you hear it)
        self.clip_cache = ClipCache()
        self.sb_tab = SoundboardTab(self.cfg, lambda: self.mic.currentData())
        self.sb_tab.play.connect(self._play_clip)
        self.sb_tab.stop_all.connect(self._stop_clips)
        self.sb_tab.volume.connect(self._sb_volume)
        self.sb_tab.changed.connect(lambda: self._load_hotkeys())
        self.tabs.insertTab(self.SECTIONS["sb"], self._wrap_section(self.sb_tab), "Soundboard")
        self.tabs.insertTab(self.SECTIONS["set"], self._settings_tab(), "Settings")
        self.audio_tab = int(self.cfg.value("audio_tab", 0))   # which mode Go live starts: 0 effects, 1 AI
        self.tabs.currentChanged.connect(self._tab_changed)
        self.tabs.currentChanged.connect(self._sync_nav)

        # assemble: sidebar | (top strip + download row + sections), then the global bottom bar
        body_row = QHBoxLayout()
        body_row.setContentsMargins(0, 0, 0, 0)
        body_row.setSpacing(0)
        body_row.addWidget(self._build_sidebar())
        mainwrap = QVBoxLayout()
        mainwrap.setContentsMargins(0, 0, 0, 0)
        mainwrap.setSpacing(0)
        mainwrap.addWidget(self._build_topstrip())
        mainwrap.addWidget(self._build_dlrow())
        mainwrap.addWidget(self.tabs, 1)
        mw = QWidget()
        mw.setLayout(mainwrap)
        body_row.addWidget(mw, 1)
        outer.addLayout(body_row, 1)
        outer.addWidget(self._build_bottombar())

        # late wiring (unchanged from before): devices, monitor, gate, meters, hotkeys
        self._fill_devices()
        self.mon_on.toggled.connect(lambda _: (self._attach_monitor(), self._update_route()))
        self.phones.currentIndexChanged.connect(lambda _: (self._attach_monitor(), self._update_route()))
        self.mic.currentIndexChanged.connect(lambda _: self._update_route())
        self.out.currentIndexChanged.connect(lambda _: self._update_route())
        self._update_route()
        self.gate_on.toggled.connect(self._gate_changed)
        self.gate.valueChanged.connect(self._gate_changed)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(33)
        self._meter_last = 0.0          # last meter repaint time (for the ~30 fps cap)
        self._meter_vals = (-1, -1)     # last (out, in) levels drawn, to skip no-op repaints
        # default section = AI voice; a saved choice wins (Settings is never the saved audio mode)
        self.tabs.setCurrentIndex(int(self.cfg.value("tab", self.SECTIONS["ai"])))
        self._sync_nav(self.tabs.currentIndex())

        from .hotkeys import HotkeyManager
        self.ptt_held = False
        self.hk = HotkeyManager(self)
        self.hk.action.connect(self._hotkey_action)
        self.hk.ptt.connect(self._on_ptt)
        self._load_hotkeys()
        if not self.hk.start():
            self.status.setText(self.hk.error)
            self.keys_btn.setText("Hotkeys ⚠")       # visible, not just the status line
            self.keys_btn.setToolTip(self.hk.error)
        elif self.hk.notice:
            self.keys_btn.setToolTip(self.hk.notice)
        QTimer.singleShot(1500, self._check_updates)
        QTimer.singleShot(1800, self._maybe_first_run_setup)

    # ---------------------------------------------------------------- shell: sidebar / top / bottom
    def _build_sidebar(self):
        side = QWidget()
        side.setObjectName("side")
        side.setFixedWidth(200)
        v = QVBoxLayout(side)
        v.setContentsMargins(12, 16, 12, 14)
        v.setSpacing(2)

        brand = QHBoxLayout()
        brand.setContentsMargins(4, 0, 4, 10)
        brand.setSpacing(10)
        brand.addWidget(Logo(32))
        name = QLabel("Voicefork")
        name.setObjectName("brand")
        brand.addWidget(name)
        brand.addStretch(1)
        v.addLayout(brand)

        self.nav_group = QButtonGroup(self)
        self.nav_group.setExclusive(True)
        for label, key, kind in (("AI voice", "ai", "mic"), ("Effects", "fx", "fx"),
                                  ("Soundboard", "sb", "grid"), ("Settings", "set", "gear")):
            b = QPushButton(" " + label)
            b.setObjectName("nav")
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            b.setIconSize(QSize(17, 17))
            b.setIcon(icon(kind, MUTED))
            self.nav_group.addButton(b, self.SECTIONS[key])
            self._nav.append((b, kind))
            v.addWidget(b)
        self.nav_group.idClicked.connect(self.tabs.setCurrentIndex)

        v.addStretch(1)
        sep = QFrame()
        sep.setObjectName("navsep")
        v.addWidget(sep)

        for label, kind, slot in (("Discord", "chat", lambda: QDesktopServices.openUrl(QUrl(DISCORD_URL))),
                                  ("Help", "help", lambda: QDesktopServices.openUrl(QUrl(HELP_URL))),
                                  ("Support", "coffee", lambda: QDesktopServices.openUrl(QUrl(KOFI_URL)))):
            b = QPushButton(" " + label)
            b.setObjectName("navfoot")
            b.setCursor(Qt.PointingHandCursor)
            b.setIconSize(QSize(17, 17))
            b.setIcon(icon(kind, MUTED))
            b.clicked.connect(slot)
            if label == "Support":
                b.setToolTip("Support Voicefork on Ko-fi (the owner sets the link)")
            v.addWidget(b)
        return side

    def _chip(self):
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(7)
        dot = QLabel()
        dot.setObjectName("dot")
        dot.setFixedSize(8, 8)
        val = QLabel("")
        val.setObjectName("chip")
        h.addWidget(dot)
        h.addWidget(val)
        return w, dot, val

    def _build_topstrip(self):
        strip = QWidget()
        strip.setObjectName("topstrip")
        h = QHBoxLayout(strip)
        h.setContentsMargins(20, 11, 20, 11)
        h.setSpacing(18)
        mic_w, self.hc_mic_dot, self.hc_mic_val = self._chip()
        cab_w, self.hc_cable_dot, self.hc_cable_val = self._chip()
        gpu_w, self.hc_gpu_dot, self.hc_gpu_val = self._chip()
        for cw in (mic_w, cab_w, gpu_w):
            h.addWidget(cw)
        h.addStretch(1)
        self.keys_btn = QPushButton(" Hotkeys")
        self.keys_btn.setObjectName("tbtn")
        self.keys_btn.setIcon(icon("keyboard", MUTED, 16))
        self.keys_btn.setIconSize(QSize(16, 16))
        self.keys_btn.clicked.connect(self._open_hotkeys)
        h.addWidget(self.keys_btn)
        self.pill = QLabel("OFF")
        self.pill.setObjectName("pill")
        h.addWidget(self.pill)
        return strip

    def _build_dlrow(self):
        self.dl_row = QWidget()
        self.dl_row.setObjectName("dlrow")
        h = QHBoxLayout(self.dl_row)
        h.setContentsMargins(20, 9, 20, 9)
        h.setSpacing(12)
        self.dl_label = QLabel("Downloading …")
        self.dl_label.setObjectName("dllabel")
        self.dl_bar = QProgressBar()
        self.dl_bar.setObjectName("dlbar")
        self.dl_bar.setRange(0, 100)
        self.dl_bar.setTextVisible(False)
        h.addWidget(self.dl_label)
        h.addWidget(self.dl_bar, 1)
        self.dl_row.hide()
        return self.dl_row

    def _build_bottombar(self):
        bar = QWidget()
        bar.setObjectName("bbar")
        row = QHBoxLayout(bar)
        row.setContentsMargins(20, 12, 20, 12)
        row.setSpacing(16)

        self.mon_on = switch("Hear myself", self.cfg.value("monitor", "false") == "true")
        self.mon_on.setToolTip("Hear your changed voice live (pick the monitor device in Settings)")
        row.addWidget(self.mon_on)
        self.gate_on = switch("Gate", self.cfg.value("gate_on", "true") == "true")
        self.gate_on.setToolTip("Silences the mic between words. Turn off if it cuts your voice.")
        row.addWidget(self.gate_on)
        self.gate_val = QLabel(f"{int(self.cfg.value('gate', -50))} dB")
        self.gate_val.setObjectName("mono")
        self.gate_val.setToolTip("Gate level: change it in Settings")
        row.addWidget(self.gate_val)
        self.bypass = switch("Real voice", False)
        self.bypass.setToolTip("AI voice: let your real voice through for a moment")
        self.bypass.toggled.connect(lambda on: setattr(self.engine, "bypass", on)
                                    if self.mode == "ai" and self.engine else None)
        row.addWidget(self.bypass)

        meters = QWidget()
        mg = QGridLayout(meters)
        mg.setContentsMargins(0, 0, 0, 0)
        mg.setHorizontalSpacing(8)
        mg.setVerticalSpacing(5)
        self.meter_in, self.meter = Meter(), Meter()
        for r, (nm, bar_w) in enumerate((("IN", self.meter_in), ("OUT", self.meter))):
            lab = QLabel(nm)
            lab.setObjectName("meterlab")
            lab.setFixedWidth(24)
            bar_w.setRange(0, 100)
            mg.addWidget(lab, r, 0)
            mg.addWidget(bar_w, r, 1)
        meters.setMaximumWidth(220)
        meters.setMinimumWidth(150)
        row.addWidget(meters, 1)

        self.status = QLabel("off")
        self.status.setObjectName("mono")
        row.addWidget(self.status)
        self.hw = QLabel("")
        self.hw.setObjectName("mono")
        row.addWidget(self.hw)
        row.addStretch(1)

        self.mute = QPushButton("Mute")
        self.mute.setObjectName("mute")
        self.mute.setCheckable(True)
        self.mute.toggled.connect(self._mute)
        row.addWidget(self.mute)
        self.start = QPushButton("Go live")
        self.start.setObjectName("start")
        self.start.clicked.connect(self._start_stop)
        row.addWidget(self.start)

        # gate slider lives in Settings, but its enabled-state follows the bottom-bar switch
        self.gate.setEnabled(self.gate_on.isChecked())
        self.gate.valueChanged.connect(lambda v: self.gate_val.setText(f"{v} dB"))
        return bar

    def _wrap_section(self, widget):
        """Give an existing section widget (the soundboard) the section padding."""
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(22, 18, 22, 18)
        v.addWidget(widget)
        return w

    def _center_right(self, center, right=None):
        """A section page: a scrolling center column and an optional fixed right panel."""
        page = QWidget()
        h = QHBoxLayout(page)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)
        cwrap = QWidget()
        cv = QVBoxLayout(cwrap)
        cv.setContentsMargins(22, 18, 22, 18)
        cv.setSpacing(14)
        cv.addLayout(center) if not isinstance(center, QWidget) else cv.addWidget(center)
        h.addWidget(cwrap, 1)
        if right is not None:
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setWidget(right)
            scroll.setFixedWidth(300)
            right.setObjectName("right")
            h.addWidget(scroll)
        return page

    def _toolbar(self, title, placeholder=None, on_search=None):
        """Section toolbar: a title, an optional search box, and a row the caller fills."""
        bar = QHBoxLayout()
        bar.setSpacing(10)
        h = QLabel(title)
        h.setObjectName("h")
        bar.addWidget(h)
        if placeholder is not None:
            box = QLineEdit()
            box.setObjectName("search")
            box.setClearButtonEnabled(True)
            box.setPlaceholderText(placeholder)
            try:
                box.addAction(icon("search", FAINT, 15), QLineEdit.LeadingPosition)
            except Exception:  # noqa: BLE001 - leading-icon enum differs across Qt builds; cosmetic only
                pass
            if on_search is not None:
                box.textChanged.connect(on_search)
            bar.addWidget(box, 1)
        return bar

    # ---------------------------------------------------------------- updates
    def _show_update(self, tag: str, url: str, note: str = ""):
        import html
        from . import updates
        if not updates.is_newer(tag) or self.cfg.value("updates/skip", "") == tag:
            return self.update_row.hide()
        self.update_url = url
        text = f"Voicefork {tag} is out" + (f": {note}" if note else ": see what's new and download")
        shown = text if len(text) <= 90 else text[:89].rstrip() + "…"   # full note in the tooltip
        self.update_btn.setText(shown.replace("&", "&&") + "  →")      # && = a literal & on a button
        self.update_btn.setToolTip(html.escape(note or "See what's new and download") + "<br><br>Click to open the release page.")
        self.update_row.show()

    def _skip_update(self):
        self.cfg.setValue("updates/skip", self.cfg.value("updates/known", ""))
        self.update_row.hide()

    def _check_updates(self):
        """Show a known newer version right away; ask GitHub at most once a day."""
        import time
        from . import updates
        known = self.cfg.value("updates/known", "")
        if known:
            self._show_update(known, self.cfg.value("updates/url", updates.RELEASES),
                              self.cfg.value("updates/note", ""))
        if updates.disabled() or time.time() - float(self.cfg.value("updates/last", 0) or 0) < 86400:
            return

        def done(rel):
            self.cfg.setValue("updates/last", time.time())
            if rel:
                tag, url, note = rel
                self.cfg.setValue("updates/known", tag)
                self.cfg.setValue("updates/url", url)
                self.cfg.setValue("updates/note", note)
                self._show_update(tag, url, note)
        self.update_task = Task(updates.latest_release, self)   # its own thread: never blocks Go live
        self.update_task.done.connect(done)
        self.update_task.start()

    # ---------------------------------------------------------------- effects section
    def _load_custom_presets(self) -> list:
        raw = self.cfg.value("custom/presets", "") or ""
        try:
            data = json.loads(raw) if raw else []
            return data if isinstance(data, list) else []
        except Exception:  # noqa: BLE001
            return []

    def _store_custom_presets(self, items: list):
        self.cfg.setValue("custom/presets", json.dumps(items))

    # ---------------------------------------------------------------- tile-grid reflow
    def _reflow_grid(self, grid, items, host, force=False):
        """Lay the tiles out in as many equal columns as fit the host's width, so the
        grid reflows on resize rather than being pinned to 3 columns. Cheap: it only
        re-lays when the column count actually changes (or when forced after a rebuild)."""
        if not items:
            grid.setProperty("cols", 0)
            return
        spacing = grid.spacing() or 10
        min_col = 158          # a tile's comfortable width; drives how many fit
        w = host.width()
        cols = 3 if w <= 0 else max(1, int((w + spacing) // (min_col + spacing)))
        if not force and grid.property("cols") == cols:
            return
        grid.setProperty("cols", cols)
        for it in items:
            grid.removeWidget(it)
        for idx, it in enumerate(items):
            grid.addWidget(it, idx // cols, idx % cols)
        rows = (len(items) + cols - 1) // cols
        for r in range(grid.rowCount() + 1):
            grid.setRowStretch(r, 0)
        grid.setRowStretch(rows, 1)                    # pin tiles to the top
        for c in range(16):
            grid.setColumnStretch(c, 1 if c < cols else 0)

    def _reflow_fx(self):
        grid = getattr(self, "fx_grid", None)
        if grid is not None:
            self._reflow_grid(grid, getattr(self, "fx_grid_items", []), self.fx_host)

    def _reflow_voice(self):
        grid = getattr(self, "voice_grid", None)
        if grid is not None:
            self._reflow_grid(grid, getattr(self, "voice_grid_items", []), self.voice_host)

    def _rebuild_fx_grid(self):
        """(Re)build the Effects tile grid: built-in presets, saved Custom presets, then the
        dashed 'Custom' tile that opens the editor."""
        while self.fx_grid.count():
            w = self.fx_grid.takeAt(0).widget()
            if w:
                w.deleteLater()
        self.fx_group = QButtonGroup(self)
        self.fx_group.setExclusive(True)
        self.fx_buttons = {}
        self.custom_buttons = {}
        self.fx_tiles = []     # (text, button) for the search filter
        self.fx_grid_items = []    # all tiles in visual order, for the column reflow
        for name, (desc, _) in PRESETS.items():
            b = Tile(name.capitalize(), TILE_DESC.get(name, desc.lower()), glyph="fx")
            b.clicked.connect(lambda _=False, n=name: (self._pick_fx(n), self._show_fx_preset(n)))
            self.fx_group.addButton(b)
            self.fx_buttons[name] = b
            self.fx_tiles.append((name, b))
            self.fx_grid_items.append(b)
        for cp in self._load_custom_presets():
            nm = cp.get("name", "Custom")
            set_custom(nm, cp)                         # so hotkeys/restarts can use it right away
            b = Tile(nm, "custom preset", glyph="fx")
            b.clicked.connect(lambda _=False, c=cp: self._select_custom(c))
            self.fx_group.addButton(b)
            self.custom_buttons[nm] = b
            self.fx_tiles.append((nm, b))
            self.fx_grid_items.append(b)
        nb = Tile("Custom", "build your own", glyph="fx", new=True)
        nb.clicked.connect(self._new_custom)
        self.fx_group.addButton(nb)
        self.fx_new_btn = nb
        self.fx_grid_items.append(nb)
        self._reflow_grid(self.fx_grid, self.fx_grid_items, self.fx_host, force=True)
        # keep the current effect selected
        btn = self.fx_buttons.get(self.fx_preset) or self.fx_buttons.get("clean")
        if btn is not None:
            btn.setChecked(True)

    def _filter_fx(self, text):
        t = (text or "").strip().lower()
        for name, b in getattr(self, "fx_tiles", []):
            b.setVisible(t in name.lower())
        self.fx_new_btn.setVisible(True)

    def _fx_tab(self):
        center = QVBoxLayout()
        center.setContentsMargins(0, 0, 0, 0)
        center.setSpacing(14)
        center.addLayout(self._toolbar("Effects", "Search effects", self._filter_fx))
        self.fx_host = GridHost()
        self.fx_host.on_resize = self._reflow_fx
        self.fx_grid = QGridLayout(self.fx_host)
        self.fx_grid.setContentsMargins(0, 0, 0, 0)
        self.fx_grid.setSpacing(10)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(self.fx_host)
        center.addWidget(scroll, 1)
        self.fx_preset = "clean"

        # right panel: preset info (Mic fry) and, hidden until chosen, the Custom editor
        right = QWidget()
        rv = QVBoxLayout(right)
        rv.setContentsMargins(20, 20, 20, 20)
        rv.setSpacing(0)

        self.fx_info = QWidget()
        iv = QVBoxLayout(self.fx_info)
        iv.setContentsMargins(0, 0, 0, 0)
        iv.setSpacing(0)
        self.fx_name_lbl = QLabel("Clean")
        self.fx_name_lbl.setObjectName("rpname")
        self.fx_desc_lbl = QLabel("Your normal voice (pass-through)")
        self.fx_desc_lbl.setObjectName("rpsub")
        self.fx_desc_lbl.setWordWrap(True)
        iv.addWidget(self.fx_name_lbl)
        iv.addSpacing(3)
        iv.addWidget(self.fx_desc_lbl)
        iv.addSpacing(18)
        # Intensity: dry/wet mix for the active effect. 100 = full effect, 0 = your dry
        # mic. Wired live to the effects engine (VoiceEngine.set_mix), like Mic fry.
        self.intensity, intensity_box = panel_slider("Intensity", 0, 100,
                                                     int(self.cfg.value("intensity", 100)), 100,
                                                     lambda x: f"{x * 100:.0f}%")
        self.intensity.setToolTip("How strongly the effect is applied (dry/wet mix).\n"
                                  "100% = full effect, 0% = your dry voice.")
        self.intensity.valueChanged.connect(self._intensity_changed)
        iv.addLayout(intensity_box)
        iv.addSpacing(14)
        self.fried, fried_box = panel_slider("Mic fry", 0, 100, int(self.cfg.value("fried", 0)), 100,
                                             lambda x: f"{x * 100:.0f}%")
        self.fried.setToolTip("How 'fried' your mic sounds: compresses and over-drives it, from\n"
                              "clean (0) to blown-out. Works with any preset, Clean included.")
        self.fried.valueChanged.connect(self._fried_changed)
        iv.addLayout(fried_box)
        iv.addStretch(1)
        rv.addWidget(self.fx_info)

        self.fx_custom = QWidget()
        cv = QVBoxLayout(self.fx_custom)
        cv.setContentsMargins(0, 0, 0, 0)
        cv.setSpacing(0)
        cname = QLabel("Custom preset")
        cname.setObjectName("rpname")
        csub = QLabel("Build and save your own effect")
        csub.setObjectName("rpsub")
        cv.addWidget(cname)
        cv.addSpacing(3)
        cv.addWidget(csub)
        cv.addSpacing(16)
        self.custom_name = QLineEdit("My preset")
        cv.addWidget(self.custom_name)
        cv.addSpacing(14)
        self.custom_knobs = {}
        for (title, lo, hi, default, scale, fmt), key in zip(CUSTOM_KNOBS, CUSTOM_KEYS):
            s, box = panel_slider(title, lo, hi, default, scale, fmt)
            self.custom_knobs[key] = s
            cv.addLayout(box)
            cv.addSpacing(12)
        self._custom_timer = QTimer(self)
        self._custom_timer.setSingleShot(True)
        self._custom_timer.setInterval(150)          # rebuild the chain once the knob stops moving
        self._custom_timer.timeout.connect(self._apply_custom)
        for s in self.custom_knobs.values():
            s.valueChanged.connect(lambda _v: self._custom_timer.start())
        btns = QHBoxLayout()
        save = QPushButton("Save preset")
        save.setObjectName("primary")
        save.clicked.connect(self._save_custom)
        reset = QPushButton("Reset")
        reset.clicked.connect(self._reset_custom)
        btns.addWidget(save, 1)
        btns.addWidget(reset)
        cv.addLayout(btns)
        cv.addStretch(1)
        self.fx_custom.hide()
        rv.addWidget(self.fx_custom)

        self._rebuild_fx_grid()
        return self._center_right(center, right)

    def _show_fx_preset(self, name):
        desc = PRESETS[name][0]
        self.fx_name_lbl.setText(name.capitalize())
        self.fx_desc_lbl.setText(desc)
        self.fx_custom.hide()
        self.fx_info.show()

    def _set_knobs(self, values: dict):
        for key, s in self.custom_knobs.items():
            if key in values:
                try:
                    s.setValue(int(values[key]))
                except (TypeError, ValueError):
                    pass

    def _new_custom(self):
        self.custom_name.setText("My preset")
        self._set_knobs({k: d for (_, _, _, d, _, _), k in zip(CUSTOM_KNOBS, CUSTOM_KEYS)})
        self.fx_info.hide()
        self.fx_custom.show()

    def _reset_custom(self):
        self._set_knobs({k: d for (_, _, _, d, _, _), k in zip(CUSTOM_KNOBS, CUSTOM_KEYS)})

    def _select_custom(self, cp: dict):
        """Open a saved Custom preset in the editor and use it (live, too)."""
        self.custom_name.setText(cp.get("name", "Custom"))
        self._set_knobs(cp)
        self.fx_info.hide()
        self.fx_custom.show()
        self._apply_custom()

    def _apply_custom(self):
        """Use the editor's current knobs as the effect (crossfaded in when live)."""
        if self.fx_custom.isHidden() and not self.fx_preset.startswith(CUSTOM_PREFIX):
            return
        name = (self.custom_name.text() or "").strip() or "Custom"
        values = {key: s.value() for key, s in self.custom_knobs.items()}
        self._pick_fx(set_custom(name, values))

    def _save_custom(self):
        name = (self.custom_name.text() or "").strip() or "Custom"
        cp = {"name": name}
        for key, s in self.custom_knobs.items():
            cp[key] = s.value()
        items = [c for c in self._load_custom_presets() if c.get("name") != name]
        items.append(cp)
        self._store_custom_presets(items)
        self._rebuild_fx_grid()
        self._load_hotkeys()              # so the new preset can be given a hotkey
        b = self.custom_buttons.get(name)
        if b is not None:
            b.setChecked(True)
        self._select_custom(cp)
        self.status.setText(f"Saved custom preset '{name}'")

    # ---------------------------------------------------------------- AI voice section
    def _filter_voices(self, text):
        t = (text or "").strip().lower()
        for name, b in getattr(self, "voice_tiles", []):
            b.setVisible(t in name.lower())

    def _ai_tab(self):
        center = QVBoxLayout()
        center.setContentsMargins(0, 0, 0, 0)
        center.setSpacing(14)
        bar = self._toolbar("AI voices", "Search voices", self._filter_voices)
        store = QPushButton("Get voices")
        store.setObjectName("tbtn")
        store.clicked.connect(self._open_store)
        mixer = QPushButton("Blend")
        mixer.setObjectName("tbtn")
        mixer.setToolTip("Mix two voices into a new one")
        mixer.clicked.connect(self._open_blend)
        make = QPushButton("Make my voice")
        make.setObjectName("tbtn")
        make.setToolTip("Record yourself and train your own AI voice")
        make.clicked.connect(self._open_train)
        refresh = QPushButton("Refresh")
        refresh.setObjectName("tbtn")
        refresh.clicked.connect(self._fill_voices)
        folder = QPushButton("Folder")
        folder.setObjectName("tbtn")
        folder.setToolTip("Open the voices folder")
        folder.clicked.connect(self._open_voices)
        for b in (store, mixer, make, refresh, folder):
            bar.addWidget(b)
        center.addLayout(bar)

        self._voice_current = None
        self.voice_host = GridHost()
        self.voice_host.on_resize = self._reflow_voice
        self.voice_grid = QGridLayout(self.voice_host)
        self.voice_grid.setContentsMargins(0, 0, 0, 0)
        self.voice_grid.setSpacing(10)
        vscroll = QScrollArea()
        vscroll.setWidgetResizable(True)
        vscroll.setWidget(self.voice_host)
        center.addWidget(vscroll, 1)

        right = QWidget()
        rv = QVBoxLayout(right)
        rv.setContentsMargins(20, 20, 20, 20)
        rv.setSpacing(0)
        self.voice_name_lbl = QLabel("AI voice")
        self.voice_name_lbl.setObjectName("rpname")
        sub = QLabel("AI voice (RVC)")
        sub.setObjectName("rpsub")
        rv.addWidget(self.voice_name_lbl)
        rv.addSpacing(3)
        rv.addWidget(sub)
        rv.addSpacing(18)

        self.pitch, box = panel_slider("Pitch", -24, 24, int(self.cfg.value("pitch", 0)), 1, lambda x: f"{x:+.0f} st")
        self.pitch.setToolTip("+12 if you're male and the voice is female, -12 the other way")
        self.pitch.valueChanged.connect(self._voice_params)
        rv.addLayout(box)
        rv.addSpacing(14)
        self.formant, box = panel_slider("Formant", -10, 10, int(self.cfg.value("formant", 0)), 2, lambda x: f"{x:+.1f}")
        self.formant.setToolTip("Voice 'size'. Small values (±1) sound most natural.")
        self.formant.valueChanged.connect(self._voice_params)
        rv.addLayout(box)
        rv.addSpacing(14)
        self.index, box = panel_slider("Similarity", 0, 100, int(self.cfg.value("index", 40)), 100, lambda x: f"{x:.2f}")
        self.index.setToolTip("Pull timbre closer to the target (needs .index). Too high slurs words.")
        self.index.valueChanged.connect(self._voice_params)
        rv.addLayout(box)
        rv.addSpacing(18)

        mode_lab = QLabel("Mode")
        mode_lab.setObjectName("field")
        rv.addWidget(mode_lab)
        rv.addSpacing(8)
        self.quality = Segmented(list(QUALITY), self.cfg.value("quality", "Balanced"))
        self.quality.setToolTip("Fast = least delay. Balanced = the usual pick. Crisp = clearest words, more delay.\n"
                                "Laptop = for PCs without an NVIDIA GPU or with a weak one: smoothest, most delay.\n"
                                "Takes effect the next time you press Go live.")
        rv.addWidget(self.quality)
        rv.addSpacing(10)
        speed = QPushButton("Test speed")
        speed.setToolTip("Measure this PC and pick the best Mode (runs automatically the first time)")
        speed.clicked.connect(lambda: self._run_hw_check(then_start=False))
        rv.addWidget(speed)
        rv.addSpacing(18)

        post_lab = QLabel("Add effect")
        post_lab.setObjectName("field")
        rv.addWidget(post_lab)
        rv.addSpacing(8)
        self.post = QComboBox()
        self.post.addItem("None", None)
        for name in PRESETS:
            if name != "clean":
                self.post.addItem(name.capitalize(), name)
        self.post.currentIndexChanged.connect(self._pick_post)
        rv.addWidget(self.post)
        rv.addSpacing(10)

        add_kb = QPushButton("+ Add keybind")
        add_kb.setToolTip("Give the selected voice a hotkey (opens the Hotkeys window)")
        add_kb.clicked.connect(self._open_hotkeys)
        rv.addWidget(add_kb)
        rv.addSpacing(16)

        fav_lab = QLabel("Favourite")
        fav_lab.setObjectName("field")
        rv.addWidget(fav_lab)
        rv.addSpacing(8)
        star_box = QHBoxLayout()
        star_box.setContentsMargins(0, 0, 0, 0)
        star_box.setSpacing(5)
        self.stars = []
        for k in range(5):
            s = QPushButton("★")
            s.setObjectName("star")
            s.setCursor(Qt.PointingHandCursor)
            s.setFixedWidth(22)
            s.clicked.connect(lambda _=False, r=k + 1: self._set_fav(r))
            self.stars.append(s)
            star_box.addWidget(s)
        star_box.addStretch(1)
        rv.addLayout(star_box)
        self._show_stars(0)
        rv.addStretch(1)

        self._fill_voices()
        return self._center_right(center, right)

    # ---- AI voice tile grid (mirrors the Effects grid) ----
    def _new_voice_names(self, names) -> set:
        """Voices that have appeared since the first time Voicefork listed them — for the NEW
        badge. First ever run just seeds the 'seen' set (badges nothing). A voice stays NEW
        until the user clicks its tile (see _mark_voice_seen)."""
        raw = self.cfg.value("voices/seen", None)
        if raw is None:
            self.cfg.setValue("voices/seen", json.dumps(sorted(names)))
            return set()
        try:
            seen = set(json.loads(raw))
        except Exception:  # noqa: BLE001
            seen = set()
        return {n for n in names if n not in seen}

    def _mark_voice_seen(self, name):
        try:
            seen = set(json.loads(self.cfg.value("voices/seen", "[]") or "[]"))
        except Exception:  # noqa: BLE001
            seen = set()
        if name not in seen:
            seen.add(name)
            self.cfg.setValue("voices/seen", json.dumps(sorted(seen)))

    def _rebuild_voice_grid(self):
        """(Re)build the AI-voice tile grid from the installed voices."""
        from .ai import assets
        while self.voice_grid.count():
            w = self.voice_grid.takeAt(0).widget()
            if w:
                w.deleteLater()
        self.voice_group = QButtonGroup(self)
        self.voice_group.setExclusive(True)
        self.voice_buttons = {}
        self.voice_tiles = []          # (name, button) for the search filter
        self.voice_grid_items = []     # all tiles in visual order, for the column reflow
        names = assets.list_voices()
        fresh = self._new_voice_names(names)
        for name in names:
            b = Tile(name, "Add keybind", glyph="mic")
            b.clicked.connect(lambda _=False, n=name: self._voice_tile_clicked(n))
            if name in fresh:
                badge = QLabel("NEW", b)
                badge.setObjectName("badge")
                badge.setAttribute(Qt.WA_TransparentForMouseEvents)
                badge.move(8, 8)
                badge.show()
            self.voice_group.addButton(b)
            self.voice_buttons[name] = b
            self.voice_tiles.append((name, b))
            self.voice_grid_items.append(b)
        if not names:
            empty = QLabel("No voices yet. Click Get voices.")
            empty.setObjectName("rpsub")
            self.voice_grid.addWidget(empty, 0, 0, 1, 3)
        self._reflow_grid(self.voice_grid, self.voice_grid_items, self.voice_host, force=True)
        # keep (or pick) a selection without triggering a live voice switch
        current = self.cfg.value("voice", "") or self._voice_current
        if current in self.voice_buttons:
            self._select_voice(current, quiet=True)
        elif names:
            self._select_voice(names[0], quiet=True)
        else:
            self._voice_current = None
            self.voice_name_lbl.setText("AI voice")
            self._show_stars(0)

    def _select_voice(self, name, quiet=False):
        """Select a voice tile by name. quiet=True suppresses the live switch — the role the
        old voice_list.blockSignals(True) + setCurrentItem played."""
        b = self.voice_buttons.get(name)
        if b is None:
            return
        b.setChecked(True)
        self._voice_current = name
        if quiet:
            self.voice_name_lbl.setText(name)
            self._load_stars(name)
        else:
            self._pick_voice(name)

    def _voice_tile_clicked(self, name):
        self._mark_voice_seen(name)
        self._pick_voice(name)      # also updates the name label + stars + _voice_current

    def _current_voice(self):
        """Name of the selected voice, or None (mirrors the old voice_list.currentItem())."""
        name = getattr(self, "_voice_current", None)
        return name if name in getattr(self, "voice_buttons", {}) else None

    def _set_fav(self, rating):
        name = self._current_voice()
        if not name:
            return
        cur = int(self.cfg.value(f"fav/{name}", 0) or 0)
        if rating == cur:        # click the current rating again to clear it
            rating = 0
        self.cfg.setValue(f"fav/{name}", rating)
        self._show_stars(rating)

    def _load_stars(self, name):
        try:
            r = int(self.cfg.value(f"fav/{name}", 0) or 0) if name else 0
        except (TypeError, ValueError):
            r = 0
        self._show_stars(r)

    def _show_stars(self, rating):
        for k, s in enumerate(getattr(self, "stars", [])):
            self._restyle(s, "on", "true" if k < rating else "false")

    # ---------------------------------------------------------------- settings section
    def _settings_tab(self):
        center = QVBoxLayout()
        center.setContentsMargins(0, 0, 0, 0)
        center.setSpacing(12)
        center.addLayout(self._toolbar("Settings"))

        # routing summary (click to collapse the devices form), then the form itself
        self.route = QPushButton()
        self.route.setObjectName("route")
        self.route.clicked.connect(self._toggle_devices)
        center.addWidget(self.route)
        self.setup_btn = QPushButton("No virtual mic yet: set it up so Discord can hear you  →")
        self.setup_btn.setObjectName("setup")
        self.setup_btn.clicked.connect(lambda: self._open_cable_setup())
        self.setup_btn.hide()
        center.addWidget(self.setup_btn)
        # "new version" bar, filled in by _check_updates() a moment after start
        self.update_row = QWidget()
        ur = QHBoxLayout(self.update_row)
        ur.setContentsMargins(0, 0, 0, 0)
        ur.setSpacing(6)
        self.update_btn = QPushButton()
        self.update_btn.setObjectName("update")
        ur.addWidget(self.update_btn, 1)
        skip = QPushButton("✕")
        skip.setObjectName("update")
        skip.setToolTip("Hide until the next version")
        skip.setFixedWidth(36)
        skip.clicked.connect(self._skip_update)
        ur.addWidget(skip)
        self.update_row.hide()
        self.update_url = ""
        self.update_btn.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(self.update_url)))
        center.addWidget(self.update_row)

        center.addSpacing(4)
        center.addWidget(section("Audio devices"))
        self.dev_panel = QWidget()
        form = QFormLayout(self.dev_panel)
        form.setContentsMargins(0, 0, 0, 0)
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(10)
        self.mic = QComboBox()
        self.out = QComboBox()
        self.phones = QComboBox()
        form.addRow(field("Microphone"), self.mic)
        form.addRow(field("Output"), self.out)
        form.addRow(field("Monitor in"), self.phones)
        for combo, role in ((self.mic, "input"), (self.out, "output"), (self.phones, "phones")):
            combo.currentIndexChanged.connect(
                lambda _i, c=combo, r=role: self._wanted.__setitem__(r, c.currentText()))
        refresh = QPushButton("Refresh devices")
        refresh.setToolTip("Plugged in a mic or headset? Voicefork also notices by itself when it isn't live.")
        refresh.clicked.connect(lambda: self._devices_changed(user=True))
        form.addRow(field(""), refresh)
        center.addWidget(self.dev_panel)

        hr = QFrame()
        hr.setObjectName("hr")
        center.addWidget(hr)
        center.addWidget(section("Input"))
        self.gate, gate_row = labeled_slider(-80, -20, int(self.cfg.value("gate", -50)), 1,
                                             lambda v: f"{v:.0f} dB")
        self.gate.setToolTip("Lower = lets quieter sounds through. Raise if keyboard/room noise leaks.")
        gl = QFormLayout()
        gl.setHorizontalSpacing(14)
        gl.addRow(field("Gate level"), gate_row)
        center.addLayout(gl)

        hr2 = QFrame()
        hr2.setObjectName("hr")
        center.addWidget(hr2)
        center.addWidget(section("Privacy"))
        from . import net
        self.offline = switch("Offline mode: block all internet connections", net.is_offline())
        self.offline.setToolTip(
            "Blocks every connection Voicefork could make (update check, voice downloads, searching).\n"
            "Turn it on once your voices are downloaded. Check it yourself in Portmaster or Wireshark.")
        if net.from_env():
            self.offline.setToolTip(
                "Started on by the VOICEFORK_OFFLINE environment variable.\n"
                "You can still turn it off here — Voicefork then clears that variable so it stays off.")
        self.offline.toggled.connect(self._set_offline)
        center.addWidget(self.offline)

        self._build_advanced(center)
        center.addStretch(1)

        page = QWidget()
        h = QHBoxLayout(page)
        h.setContentsMargins(22, 18, 22, 18)
        h.setSpacing(0)
        holder = QWidget()
        holder.setMaximumWidth(620)
        holder.setLayout(center)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(holder)
        h.addWidget(scroll, 1)
        return page

    # ---------------------------------------------------------------- advanced (AI)
    def _build_advanced(self, center):
        """The Advanced section of Settings. Everything here is off/neutral by
        default and only affects the AI voice path. Structural knobs (precision,
        graphs, threads, block sizing, clean-input, data folder) apply on the next
        Go live; the drop rule and post-FX apply live."""
        c = self.cfg
        hr = QFrame()
        hr.setObjectName("hr")
        center.addWidget(hr)
        center.addWidget(section("Advanced (AI voice)"))
        note = QLabel("For tuning the AI voice. Leave these alone unless you know what they do. "
                      "Precision, graphs, threads, block sizing, clean-input and the data folder "
                      "take effect next time you Go live.")
        note.setObjectName("field")
        note.setWordWrap(True)
        center.addWidget(note)

        form = QFormLayout()
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(10)

        # --- GPU precision + CUDA graphs --------------------------------------
        self.adv_fp16 = Segmented(["Auto", "On", "Off"], c.value("adv/fp16", "Auto", type=str))
        self.adv_fp16.setToolTip("fp16 (half precision) is faster on NVIDIA GPUs. Auto = on for CUDA, off for CPU.\n"
                                 "Turn Off if a voice sounds glitchy or you hit numeric issues.")
        self.adv_fp16.group.buttonClicked.connect(
            lambda _b: (c.setValue("adv/fp16", self.adv_fp16.currentText()), self._adv_needs_restart()))
        form.addRow(field("GPU precision"), self.adv_fp16)

        self.adv_graph = Segmented(["Auto", "Off"], c.value("adv/cuda_graph", "Auto", type=str))
        self.adv_graph.setToolTip("CUDA graphs cut per-block overhead. Auto probes support at startup.\n"
                                  "Off runs plain eager mode (use if you see capture/replay errors).")
        self.adv_graph.group.buttonClicked.connect(
            lambda _b: (c.setValue("adv/cuda_graph", self.adv_graph.currentText()), self._adv_needs_restart()))
        form.addRow(field("CUDA graphs"), self.adv_graph)

        self.adv_device = Segmented(["Auto", "GPU", "Processor"], c.value("adv/device", "Auto", type=str))
        self.adv_device.setToolTip("Where AI voices run. Auto = NVIDIA GPU, else any other graphics card through\n"
                                   "DirectML (AMD/Intel, experimental), else the processor (Laptop mode).\n"
                                   "Changing it re-runs the speed test the next time you Go live.")
        self.adv_device.group.buttonClicked.connect(lambda _b: self._adv_device_changed())
        form.addRow(field("AI runs on"), self.adv_device)
        if self.adv_device.currentText() != "Auto" and "VOICEFORK_DEVICE" not in os.environ:
            os.environ["VOICEFORK_DEVICE"] = self._adv_device_pref()   # previews follow the choice too

        self.adv_threads, thr_row = labeled_slider(0, 32, int(c.value("adv/cpu_threads", 0)), 1,
                                                   lambda v: "auto" if v == 0 else f"{v:.0f}")
        self.adv_threads.setToolTip("CPU inference threads (CPU mode only). 0 = auto (one per physical core).")
        self.adv_threads.valueChanged.connect(
            lambda v: (c.setValue("adv/cpu_threads", int(v)), self._adv_needs_restart()))
        form.addRow(field("CPU threads"), thr_row)
        center.addLayout(form)

        # --- block / crossfade / context quality<->latency overrides ----------
        self.adv_override = switch("Override the quality mode's timing (manual latency tuning)",
                                   c.value("adv/override_quality", False, type=bool))
        self.adv_override.setToolTip("When off, timing comes from the Fast/Balanced/Crisp mode.\n"
                                     "When on, the three sliders below set it directly.")
        self.adv_override.toggled.connect(self._adv_override_changed)
        center.addWidget(self.adv_override)

        qf = QFormLayout()
        qf.setHorizontalSpacing(14)
        qf.setVerticalSpacing(10)
        self.adv_block, blk_row = labeled_slider(40, 400, int(c.value("adv/block_ms", 120)), 1,
                                                 lambda v: f"{v:.0f} ms")
        self.adv_block.setToolTip("Block size. Smaller = less delay but needs the GPU to keep up.")
        self.adv_cf, cf_row = labeled_slider(10, 120, int(c.value("adv/crossfade_ms", 50)), 1,
                                             lambda v: f"{v:.0f} ms")
        self.adv_cf.setToolTip("Crossfade between blocks. A bit more smooths splices; too much adds delay.")
        self.adv_ctx, ctx_row = labeled_slider(300, 3000, int(c.value("adv/context_ms", 1500)), 1,
                                               lambda v: f"{v / 1000:.1f} s")
        self.adv_ctx.setToolTip("How much past audio HuBERT sees. More = better pronunciation, heavier.")
        for s, key in ((self.adv_block, "adv/block_ms"), (self.adv_cf, "adv/crossfade_ms"),
                       (self.adv_ctx, "adv/context_ms")):
            s.valueChanged.connect(lambda v, k=key: (c.setValue(k, int(v)), self._adv_needs_restart()))
        qf.addRow(field("Block"), blk_row)
        qf.addRow(field("Crossfade"), cf_row)
        qf.addRow(field("Context"), ctx_row)
        center.addLayout(qf)
        self._adv_override_changed(self.adv_override.isChecked())

        # --- real-time smoothness: buffer-drop + game priority ----------------
        self.adv_drop = switch("Drop old audio if the GPU falls behind (tiny gap instead of growing lag)",
                               c.value("adv/drop", False, type=bool))
        self.adv_drop.setToolTip("If a block blows the real-time budget, skip it so the stream catches up.")
        self.adv_drop.toggled.connect(self._apply_drop)
        center.addWidget(self.adv_drop)
        df = QFormLayout()
        df.setHorizontalSpacing(14)
        self.adv_drop_thr, dthr_row = labeled_slider(80, 160, int(c.value("adv/drop_threshold", 100)), 1,
                                                     lambda v: f"{v:.0f}%")
        self.adv_drop_thr.setToolTip("Load at which to start dropping. 100% = exactly the real-time budget.")
        self.adv_drop_thr.valueChanged.connect(self._apply_drop)
        df.addRow(field("Drop threshold"), dthr_row)
        center.addLayout(df)

        self.adv_game = switch("Give games GPU priority (fewer chunks/sec, a little more delay)",
                               c.value("adv/game_priority", False, type=bool))
        self.adv_game.setToolTip("Caps how often Voicefork hits the GPU, leaving more headroom for a game.")
        self.adv_game.toggled.connect(self._adv_game_changed)
        center.addWidget(self.adv_game)
        gf = QFormLayout()
        gf.setHorizontalSpacing(14)
        self.adv_cap, cap_row = labeled_slider(3, 15, int(c.value("adv/chunk_cap", 8)), 1,
                                               lambda v: f"{v:.0f}/s")
        self.adv_cap.setToolTip("Max GPU chunks per second when game priority is on.")
        self.adv_cap.valueChanged.connect(lambda v: (c.setValue("adv/chunk_cap", int(v)), self._adv_needs_restart()))
        gf.addRow(field("Max chunks/sec"), cap_row)
        center.addLayout(gf)
        self._adv_game_changed(self.adv_game.isChecked())

        # --- post-FX polish ---------------------------------------------------
        self.adv_pfx = switch("Post-FX polish: subtle high-pass + de-ess + EQ tilt (kills residual sheen)",
                              c.value("adv/postfx", False, type=bool))
        self.adv_pfx.setToolTip("A light touch applied after the AI voice. Safe to toggle live.")
        self.adv_pfx.toggled.connect(self._apply_postfx)
        center.addWidget(self.adv_pfx)
        pf = QFormLayout()
        pf.setHorizontalSpacing(14)
        self.adv_pfx_amt, pfa_row = labeled_slider(0, 100, int(c.value("adv/postfx_amount", 50)), 1,
                                                   lambda v: f"{v:.0f}%")
        self.adv_pfx_amt.setToolTip("How strong the polish is. Even 100% stays subtle.")
        self.adv_pfx_amt.valueChanged.connect(self._apply_postfx)
        pf.addRow(field("Polish amount"), pfa_row)
        center.addLayout(pf)

        # --- clean input (DeepFilterNet) --------------------------------------
        from . import clean_input as _ci
        self.adv_clean = switch("Clean input (DeepFilterNet) before the AI voice",
                                c.value("adv/clean_input", False, type=bool) and _ci.available())
        if _ci.available():
            self.adv_clean.setToolTip("Enhances the mic before RVC. Don't stack it with Discord's or OBS's "
                                      "noise suppression — pick one, or you'll smear speech and add delay.")
        else:
            self.adv_clean.setChecked(False)
            self.adv_clean.setEnabled(False)
            self.adv_clean.setToolTip("Needs the optional 'deepfilternet' package (pip install deepfilternet). "
                                      "Don't stack it with Discord/OBS noise suppression.")
        self.adv_clean.toggled.connect(
            lambda on: (c.setValue("adv/clean_input", bool(on)), self._adv_needs_restart()))
        center.addWidget(self.adv_clean)

        # --- data folder picker ----------------------------------------------
        center.addWidget(section("Data folder"))
        dnote = QLabel("Where models and voices are stored. Point this at another drive if space is tight. "
                       "HuBERT/RMVPE live here too and are shared across all voices. Restart to apply.")
        dnote.setObjectName("field")
        dnote.setWordWrap(True)
        center.addWidget(dnote)
        drow = QHBoxLayout()
        self.adv_data_lbl = QLabel()
        self.adv_data_lbl.setObjectName("value")
        self.adv_data_lbl.setWordWrap(True)
        choose = QPushButton("Choose…")
        choose.clicked.connect(self._pick_data_folder)
        reset = QPushButton("Default")
        reset.setToolTip("Clear the custom data folder and use the default location.")
        reset.clicked.connect(self._reset_data_folder)
        drow.addWidget(self.adv_data_lbl, 1)
        drow.addWidget(choose)
        drow.addWidget(reset)
        center.addLayout(drow)
        self._refresh_data_label()

    def _adv_override_changed(self, on):
        self.cfg.setValue("adv/override_quality", bool(on))
        for s in (self.adv_block, self.adv_cf, self.adv_ctx):
            s.setEnabled(bool(on))
        if self.engine:
            self._adv_needs_restart()

    def _adv_game_changed(self, on):
        self.cfg.setValue("adv/game_priority", bool(on))
        self.adv_cap.setEnabled(bool(on))
        if self.engine:
            self._adv_needs_restart()

    def _adv_needs_restart(self):
        """These knobs rebuild the stream, so they only take hold on the next start."""
        if self.engine and self.start.isEnabled():
            self.status.setText("Advanced setting saved — Stop and Go live again to apply it")

    def _postfx_settings(self):
        """Build PostFXSettings from the Advanced sliders (or None if off)."""
        from .postfx import PostFXSettings
        if not getattr(self, "adv_pfx", None):
            return None
        return PostFXSettings(enabled=self.adv_pfx.isChecked(),
                              amount=self.adv_pfx_amt.value() / 100.0)

    def _apply_drop(self, *_):
        if not getattr(self, "adv_drop", None):
            return
        self.cfg.setValue("adv/drop", self.adv_drop.isChecked())
        self.cfg.setValue("adv/drop_threshold", int(self.adv_drop_thr.value()))
        if self.mode == "ai" and self.engine and hasattr(self.engine, "set_drop"):
            self.engine.set_drop(self.adv_drop.isChecked(), self.adv_drop_thr.value() / 100.0)

    def _apply_postfx(self, *_):
        if not getattr(self, "adv_pfx", None):
            return
        self.cfg.setValue("adv/postfx", self.adv_pfx.isChecked())
        self.cfg.setValue("adv/postfx_amount", int(self.adv_pfx_amt.value()))
        if self.mode == "ai" and self.engine and hasattr(self.engine, "set_postfx"):
            self.engine.set_postfx(self._postfx_settings())

    def _refresh_data_label(self):
        saved = self.cfg.value("adv/data_dir", "", type=str)
        try:
            from .ai import assets
            current = str(assets.home())
        except Exception:  # noqa: BLE001
            current = saved or "(default)"
        self.adv_data_lbl.setText(f"{current}" + ("" if saved else "   (default)"))

    def _pick_data_folder(self):
        start = self.cfg.value("adv/data_dir", "", type=str) or os.path.expanduser("~")
        path = QFileDialog.getExistingDirectory(self, "Choose Voicefork data folder", start)
        if not path:
            return
        self.cfg.setValue("adv/data_dir", path)
        self._refresh_data_label()
        self.status.setText("Data folder saved — restart Voicefork to use it")

    def _reset_data_folder(self):
        self.cfg.remove("adv/data_dir")
        self._refresh_data_label()
        self.status.setText("Data folder reset to default — restart Voicefork to use it")

    # ---------------------------------------------------------------- nav / health
    def _refresh_nav_icons(self):
        for b, kind in self._nav:
            b.setIcon(icon(kind, RED if b.isChecked() else MUTED))

    def _sync_nav(self, index):
        btn = self.nav_group.button(index)
        if btn is not None:
            btn.setChecked(True)
        self._refresh_nav_icons()

    def _select_section(self, key):
        self.tabs.setCurrentIndex(self.SECTIONS[key])

    def _set_dot(self, dot, state):
        """state: True (green/ok), False (red/bad), None (grey/off)."""
        dot.setProperty("bad", "true" if state is False else "false")
        dot.setProperty("off", "true" if state is None else "false")
        dot.style().unpolish(dot)
        dot.style().polish(dot)

    def _adv_device_pref(self) -> str:
        """Advanced 'AI runs on' as a device.wanted() value."""
        return {"GPU": "cuda", "Processor": "cpu"}.get(self.adv_device.currentText(), "auto")

    def _adv_device_changed(self):
        self.cfg.setValue("adv/device", self.adv_device.currentText())
        os.environ["VOICEFORK_DEVICE"] = self._adv_device_pref()
        self.cfg.setValue("hw/version", "")      # measure again on the new device (models move at next Go live)
        self._adv_needs_restart()

    def _update_health(self):
        if not getattr(self, "hc_mic_val", None):
            return
        mic = short_device(self.mic.currentText()) if self.mic.count() else ""
        self.hc_mic_val.setText(f"Mic · {mic or 'none'}")
        self._set_dot(self.hc_mic_dot, self.mic.currentData() is not None)
        cable_ok = not self.setup_btn.isVisible()
        self.hc_cable_val.setText(f"Virtual mic · {'ready' if cable_ok else 'not set up'}")
        self._set_dot(self.hc_cable_dot, cable_ok)
        gpu = self.cfg.value("hw/name", "") or (self.hw.text() if self.hw.text() not in ("", "cpu") else "")
        hwt = self.hw.text() or ""
        is_gpu = self.cfg.value("hw/device", "") in ("cuda", "dml") or any(t in hwt for t in ("fp16", "fp32", "DirectML"))
        self.hc_gpu_val.setText(f"GPU · {gpu or 'not tested'}")
        self._set_dot(self.hc_gpu_dot, True if is_gpu else None)

    # ---------------------------------------------------------------- devices
    def _fill_devices(self):
        try:
            import sounddevice as sd

            from .devices import (IS_LINUX, LINUX_OUT_LABEL, LINUX_SINK, find_device, is_virtual,
                                  linux_device_lists, linux_pulse_device, linux_sink_exists,
                                  preferred_hostapi, virtual_mic_ready)
        except Exception as e:  # noqa: BLE001
            self.status.setText(f"Audio unavailable: {e}")
            return
        lin = linux_device_lists() if IS_LINUX else None
        if lin is not None:
            return self._fill_devices_linux(lin)
        for combo in (self.mic, self.out, self.phones):
            combo.blockSignals(True)
        pref = preferred_hostapi()
        devs = sd.query_devices()
        for combo, key, kind in ((self.mic, "max_input_channels", "input"),
                                 (self.out, "max_output_channels", "output")):
            combo.clear()
            for i, d in enumerate(devs):
                if d[key] > 0 and (pref is None or d["hostapi"] == pref):
                    combo.addItem(d["name"], i)
            if kind == "output" and IS_LINUX and linux_sink_exists():
                # PortAudio doesn't list PulseAudio/PipeWire sinks, so offer ours as its own entry:
                # it plays through ALSA's "pulse" device, routed into the Voicefork sink when live.
                pulse = linux_pulse_device()
                if pulse is not None:
                    combo.insertItem(0, LINUX_OUT_LABEL, pulse)
                    combo.setItemData(0, LINUX_SINK, Qt.UserRole + 1)
            saved = self._wanted.get(kind) or self.cfg.value(kind)
            pos = combo.findText(saved) if saved else -1
            if pos < 0:
                try:
                    pos = combo.findData(find_device(None, kind))
                except SystemExit:
                    pos = -1
            if pos >= 0:
                combo.setCurrentIndex(pos)
        # headphones: real outputs only (not the virtual cable)
        self.phones.clear()
        for i, d in enumerate(devs):
            if d["max_output_channels"] > 0 and (pref is None or d["hostapi"] == pref) \
                    and "cable" not in d["name"].lower() and not is_virtual(d["name"]):
                self.phones.addItem(d["name"], i)
        saved = self._wanted.get("phones") or self.cfg.value("phones")
        pos = self.phones.findText(saved) if saved else -1
        if pos < 0 and pref is not None:
            pos = self.phones.findData(sd.query_hostapis(pref)["default_output_device"])
        if pos >= 0:
            self.phones.setCurrentIndex(pos)
        for combo in (self.mic, self.out, self.phones):
            combo.blockSignals(False)
        self.setup_btn.setVisible(not virtual_mic_ready(devs))
        self._update_health()

    def _fill_devices_linux(self, lin: dict) -> None:
        """Linux: offer the sound server's own devices ("Built-in Audio Analog Stereo") instead of
        PortAudio's ALSA names. Every entry plays/records through ALSA's "pulse" device; which
        microphone/output it really is gets passed on through PULSE_SOURCE / PULSE_SINK (devices.py)."""
        import sounddevice as sd

        from .devices import (LINUX_DEFAULT_MIC, LINUX_DEFAULT_OUT, LINUX_OUT_LABEL, LINUX_SINK,
                              linux_sink_exists, virtual_mic_ready)
        pulse = lin["pulse"]
        sink_role, source_role = Qt.UserRole + 1, Qt.UserRole + 2
        for combo in (self.mic, self.out, self.phones):
            combo.blockSignals(True)
            combo.clear()

        def add(combo, label, role=None, value=None):
            combo.addItem(label, pulse)
            if role is not None:
                combo.setItemData(combo.count() - 1, value, role)
        add(self.mic, LINUX_DEFAULT_MIC)
        for name, desc in lin["sources"]:
            add(self.mic, desc, source_role, name)
        if linux_sink_exists():
            add(self.out, LINUX_OUT_LABEL, sink_role, LINUX_SINK)
        add(self.out, LINUX_DEFAULT_OUT)
        add(self.phones, LINUX_DEFAULT_OUT)
        for name, desc in lin["sinks"]:
            add(self.out, desc, sink_role, name)
            add(self.phones, desc, sink_role, name)
        for combo, role in ((self.mic, "input"), (self.out, "output"), (self.phones, "phones")):
            saved = self._wanted.get(role) or self.cfg.value(role)
            pos = combo.findText(saved) if saved else -1
            combo.setCurrentIndex(max(pos, 0))
            combo.blockSignals(False)
        self.setup_btn.setVisible(not virtual_mic_ready(sd.query_devices()))
        self._update_health()

    def _output_is_virtual(self) -> bool:
        from .devices import is_virtual
        return is_virtual(self.out.currentText())

    def _open_cable_setup(self, going_live: bool = False) -> bool:
        """Go-live gate: True = proceed. Proceed if the user hit 'Go live anyway' OR if a
        cable is now present (e.g. found via 'Check again'), whatever button closed the dialog."""
        from .cable_setup import CableSetup

        def found():
            self._fill_devices()
            self._update_route()
        dlg = CableSetup(going_live, self)
        dlg.found.connect(found)
        chose = bool(dlg.exec())
        if going_live and not chose:
            # Closed without 'Go live anyway' — but if the cable got installed/detected
            # meanwhile, go ahead instead of blocking and re-prompting.
            try:
                import sounddevice as sd
                from .devices import virtual_mic_ready
                return virtual_mic_ready(sd.query_devices())
            except Exception:  # noqa: BLE001
                return False
        return chose

    def _maybe_first_run_setup(self):
        """First launch with no virtual cable: offer the one-time setup, once."""
        if self.cfg.value("audio/setup_prompted", False, type=bool):
            return
        try:
            import sounddevice as sd
            from .devices import virtual_mic_ready
            if virtual_mic_ready(sd.query_devices()):
                return
        except Exception:  # noqa: BLE001 - if we can't tell, don't nag
            return
        self.cfg.setValue("audio/setup_prompted", True)
        self._open_cable_setup()

    def _update_route(self):
        mic = short_device(self.mic.currentText()) or "no mic"
        out = short_device(self.out.currentText()) or "no output"
        mon = f"monitor: {short_device(self.phones.currentText())}" if self.mon_on.isChecked() else "monitor off"
        arrow = "→"
        from . import net
        offline = "   ·  offline" if net.is_offline() else ""
        self.route.setText(f"{mic}  {arrow}  {out}   ·  {mon}{offline}")
        self.route.setToolTip("Change microphone, output and monitor devices")
        self._update_health()

    def _toggle_devices(self):
        self.dev_panel.setVisible(not self.dev_panel.isVisible())
        if self.dev_panel.isVisible() and not self.engine:
            self._devices_changed()          # opening the panel always shows the current devices

    # ---------------------------------------------------------------- device hot-plug
    def nativeEvent(self, event_type, message):
        """Windows tells every window when a device is plugged in or out (WM_DEVICECHANGE)."""
        if sys.platform == "win32" and event_type == b"windows_generic_MSG":
            try:
                import ctypes.wintypes
                msg = ctypes.wintypes.MSG.from_address(int(message))
                if msg.message == 0x0219:            # WM_DEVICECHANGE
                    self.dev_timer.start()
            except Exception:  # noqa: BLE001 - never let this break the window
                pass
        return super().nativeEvent(event_type, message)

    def _devices_changed(self, user: bool = False):
        """Re-read the device list. Never while live: re-reading stops every open audio stream."""
        if self.engine:
            self.pending_rescan = True
            if user:
                self.status.setText("Press Stop first: devices update when you're not live")
            return
        if self._task_running():
            # a voice is loading in another thread and is about to open these devices: re-reading
            # the list now would renumber them under it (and can crash PortAudio). Try again later.
            self.dev_timer.start()
            return
        self.pending_rescan = False
        try:
            import sounddevice as sd

            from .devices import changes, rescan
        except Exception as e:  # noqa: BLE001
            return self.status.setText(f"Audio unavailable: {e}")
        before = [d["name"] for d in sd.query_devices()]
        if self.sb_local is not None:        # its stream is closed by the rescan; reopens on the next clip
            self.sb_local.close()
            self.sb_local = None
        try:
            rescan()
        except Exception as e:  # noqa: BLE001
            return self.status.setText(f"Couldn't re-read audio devices: {e}")
        self._fill_devices()
        self._update_route()
        added, removed = changes(before, [d["name"] for d in sd.query_devices()])
        if added or removed:
            parts = ([f"found {short_device(added[0])}" + (f" +{len(added) - 1}" if len(added) > 1 else "")]
                     if added else []) + ([f"lost {short_device(removed[0])}" + (
                         f" +{len(removed) - 1}" if len(removed) > 1 else "")] if removed else [])
            self.status.setText("Audio devices: " + ", ".join(parts))
        elif user:
            self.status.setText("Audio devices up to date")

    def _fill_voices(self):
        self._rebuild_voice_grid()

    def _set_offline(self, on: bool):
        from . import net
        net.set_offline(on)
        self.cfg.setValue("offline", on)
        self._update_route()
        if on:
            self.status.setText("Offline mode on: Voicefork can't connect to the internet")
        else:
            # if it was forced on by a persistent env var, remove it so it stays off
            cleared = net.clear_persistent()
            self.status.setText("Offline mode off: cleared the VOICEFORK_OFFLINE variable"
                                if cleared else "Offline mode off")

    def _open_store(self):
        from . import net
        if net.is_offline():
            return self._error("Get voices searches and downloads voices online.\n\n" + net.MESSAGE)
        from .voice_store import VoiceStore
        if getattr(self, "store", None) is None:
            self.store = VoiceStore(self)
            self.store.changed.connect(self._fill_voices)
        self.store.show()
        self.store.raise_()

    def _open_train(self):
        from .train_dialog import TrainDialog
        if getattr(self, "train_dlg", None) is None:
            self.train_dlg = TrainDialog(lambda: self.mic.currentData(), lambda: self.engine is not None, self)
            self.train_dlg.trained.connect(lambda _: (self._fill_voices(), self._load_hotkeys()))
        self.train_dlg.show()
        self.train_dlg.raise_()

    def _open_blend(self):
        from .ai import assets, preview
        from .blend_dialog import BlendDialog
        voices = assets.list_voices()
        if len(voices) < 2:
            return self._error("Blending needs at least two voices. Get some under Get voices.")

        def play(y, sr):
            try:
                preview.play(y, sr, self.phones.currentData())
            except Exception as e:  # noqa: BLE001
                self._error(f"Could not play audio: {e}")

        dlg = BlendDialog(voices, self.pitch.value(), play, self)
        dlg.saved.connect(lambda _: (self._fill_voices(), self._load_hotkeys()))
        dlg.exec()

    def _open_voices(self):
        from .ai import assets
        d = assets.voices_dir()
        d.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(d)))

    # ---------------------------------------------------------------- start/stop
    @staticmethod
    def _restyle(w, prop, value):
        w.setProperty(prop, value)
        w.style().unpolish(w)
        w.style().polish(w)

    def _busy(self, text):
        self.start.setEnabled(False)
        self.status.setText(text)
        self.pill.setText("LOADING")
        self._restyle(self.pill, "state", "busy")
        # Every load shows a progress strip. Delay it a touch so instant loads never flash it;
        # a byte download later upgrades it to a real percentage (see _download_progress).
        self._loading_text = text
        QTimer.singleShot(250, self._show_loading)

    def _show_loading(self):
        """Indeterminate 'working' bar for any in-flight load (torch/model load, CUDA warm-up)."""
        if not self._task_running():
            return
        self.dl_label.setText(getattr(self, "_loading_text", "Loading …"))
        self.dl_bar.setRange(0, 0)       # marquee: we can't measure torch/CUDA time
        self.dl_row.show()

    def _set_live(self, live: bool):
        if live:
            self._live_t0, self._heard = time.monotonic(), 0.0
        self.start.setEnabled(True)
        self.start.setText("Stop" if live else "Go live")
        self._restyle(self.start, "live", "true" if live else "false")
        self.pill.setText("ON AIR" if live else "OFF")
        self._restyle(self.pill, "state", "live" if live else "off")

    def _task_running(self):
        return self.task is not None and self.task.isRunning()

    def _start_stop(self):
        if self._task_running():
            return
        if self.engine:
            return self._stop()
        if not self._output_is_virtual() and not self.cable_skip:
            if not self._open_cable_setup(going_live=True):
                return
            self.cable_skip = not self._output_is_virtual()   # "Go live anyway": don't ask again
        if not self._mic_ok():
            return
        if self.audio_tab == 0:
            self._start_fx()
        else:
            self._start_ai()

    def _mic_ok(self) -> bool:
        """The microphone must be a real mic. Picking the virtual cable (Voicefork's own output) as
        the mic gives silence or a feedback loop, and it's an easy mix-up in Discord-style setups."""
        from .devices import is_virtual
        name = self.mic.currentText() if self.mic.count() else ""
        if not name or not (is_virtual(name) or "Voicefork-Mic" in name or "Monitor of Voicefork" in name):
            return True
        ans = QMessageBox.question(
            self, "Voicefork",
            f"Your microphone is set to \u201c{name}\u201d.\n\n"
            "That's the virtual mic Voicefork plays INTO, not a real microphone, so you'd hear "
            "silence or an echo loop. Pick your real microphone (headset, USB mic, Realtek ...) "
            "under Settings > Mic.\n\nOpen Settings now?",
            QMessageBox.Yes | QMessageBox.Ignore)
        if ans == QMessageBox.Yes:
            self._select_section("set")
            return False
        return True                              # Ignore: they know what they're doing

    def _stop(self):
        self._detach_monitor()
        self._detach_sb()
        if self.engine:
            self.engine.stop()
        self.engine, self.mode = None, None
        self._set_live(False)
        self.status.setText("off")
        if self.pending_rescan:
            QTimer.singleShot(300, self._devices_changed)
        self.meter.setValue(0)
        self.meter_in.setValue(0)
        self.hw.setText("")

    def _devices(self):
        from .devices import set_input_source, set_output_sink
        # Linux: the entries carry the sink / source to route to (None = system default; always None elsewhere)
        set_output_sink(self.out.currentData(Qt.UserRole + 1))
        set_input_source(self.mic.currentData(Qt.UserRole + 2))
        self._dev_names = (self.mic.currentText(), self.out.currentText())   # to re-find them if renumbered
        return self.mic.currentData(), self.out.currentData()

    def _start_fx(self):
        from .engine import VoiceEngine
        inp, out = self._devices()
        if inp is None or out is None:
            return self._error("Pick a microphone and an output in Settings.")
        try:
            from .devices import resolve
            inp, out = resolve(inp, self._dev_names[0]), resolve(out, self._dev_names[1])
            eng = VoiceEngine(inp, out, preset=self.fx_preset, gate_db=self._gate_db(),
                              fried=self._fried_amount(), mix=self._mix_amount())
            eng.start()
        except Exception as e:  # noqa: BLE001
            return self._error(f"Could not open audio devices:\n{e}")
        self._apply_mute(eng)
        self.engine, self.mode = eng, "fx"
        self.hw.setText("cpu effects")
        self._set_live(True)
        self._attach_monitor()
        self._attach_sb()

    def _run_hw_check(self, then_start: bool):
        """Measure this PC once and pick the Mode (and warn if AI voices can't run smoothly)."""
        if self._task_running() or self.engine:
            return self._error("Stop first, then test the speed.") if self.engine else None
        name = self._current_voice()
        if not name:
            return self._error("Get a voice first (Get voices), then the speed test can run with it.")
        state = {"step": "starting", "skipped": False}
        pref = self._adv_device_pref()           # read on the UI thread

        def work():
            import sys
            from .ai import hwcheck
            task = self.task

            def progress(s):
                print(f"[speed test] {s}", file=sys.stderr, flush=True)   # ends up in crash-log.txt
                task.progress.emit(s)
            return hwcheck.check(name, progress, pref=pref)

        def on_progress(s):
            state["step"] = s
            self.status.setText(f"speed test: {s}")

        def watchdog():
            task = self.task
            if state["skipped"] or task is None or not task.isRunning():
                return
            ans = QMessageBox.question(
                self, "Voicefork",
                f"The speed test is taking long. It's stuck at:\n\n{state['step']}\n\n"
                "Skip it and use the standard mode? (You can run it again later with Test speed.)",
                QMessageBox.Yes | QMessageBox.No)
            if ans != QMessageBox.Yes:
                QTimer.singleShot(60_000, watchdog)
                return
            if not task.isRunning():   # finished while the question was open
                return
            state["skipped"] = True
            self._orphans.append(task)   # let it finish in the background; don't block Go live
            self.task = None
            try:
                from .ai import device as hwdev
                gpu = hwdev.kind_of(hwdev.pick(pref)[0]) != "cpu"
            except Exception:  # noqa: BLE001
                gpu = False
            self.cfg.setValue("hw/version", HW_CHECK_VERSION)
            self.quality.setCurrentText("Balanced" if gpu else "Laptop")
            self.status.setText(f"speed test skipped (stuck at: {state['step']})")
            self._set_live(False)
            if not gpu:                      # no usable GPU: fall back to the Effects section
                self._select_section("fx")

        def done(r):
            if state["skipped"]:
                return
            try:
                apply(r)
            except Exception as e:  # noqa: BLE001 - a broken result must not leave the UI on LOADING
                self._set_live(False)
                self._error(f"Speed test finished but the result couldn't be used: {e}")

        def apply(r):
            c = self.cfg
            c.setValue("hw/version", HW_CHECK_VERSION)
            c.setValue("hw/device", r.device)
            c.setValue("hw/name", r.device_name)
            self.quality.setCurrentText(r.mode)
            where = {"cuda": "GPU", "dml": "graphics card (DirectML)"}.get(r.device, "processor")
            loads = "   ".join(f"{m.lower()} {v * 100:.0f}%" for m, v in r.measured.items())
            self.status.setText(f"speed test: {loads}")
            self._set_live(False)
            self._update_health()
            if not r.ok:
                QMessageBox.warning(
                    self, "Voicefork",
                    f"This PC is too slow for AI voices in real time on its {where}: even {r.mode} mode "
                    f"needs {r.load * 100:.0f}% of the time it has, so the voice would crackle.\n\n"
                    "Effects work fine on any PC. You can still try AI voices, with more delay.")
            elif r.device == "dml":
                QMessageBox.information(
                    self, "Voicefork",
                    f"AI voices run on your {r.device_name} through DirectML in {r.mode} mode.\n\n"
                    "GPU support for AMD and Intel cards is new and experimental. If a voice sounds "
                    "wrong or crashes, set Settings > Advanced > AI runs on > Processor and tell us in "
                    "Discord #help which card you have.")
            elif r.device != "cuda":
                QMessageBox.information(
                    self, "Voicefork",
                    f"No usable GPU found, so AI voices run on the processor in {r.mode} mode. "
                    "Expect roughly half a second of delay.")
            # no usable GPU and we weren't explicitly going live: default to the Effects section
            if r.device == "cpu" and not then_start:
                self._select_section("fx")
            if then_start and r.ok:
                self._start_ai()

        self._busy("Testing this PC's speed once (about 20 seconds) …")
        self._run(work, done, on_progress)
        QTimer.singleShot(60_000, watchdog)

    def _start_ai(self):
        name = self._current_voice()
        if not name:
            return self._error("Add a voice first: put a .pth (and .index) in a folder inside the voices folder.")
        if self.cfg.value("hw/version", "") != HW_CHECK_VERSION:
            return self._run_hw_check(then_start=True)
        inp, out = self._devices()
        if inp is None or out is None:
            return self._error("Pick a microphone and an output in Settings.")
        block, f0, context = QUALITY[self.quality.currentText()]
        gate_db = self._gate_db()
        post = self.post.currentData()
        params = self._params()
        # Advanced knobs, all read here on the UI thread (Qt widgets aren't thread-safe).
        crossfade = 0.05
        if self.adv_override.isChecked():
            block = self.adv_block.value() / 1000.0
            crossfade = self.adv_cf.value() / 1000.0
            context = self.adv_ctx.value() / 1000.0
        chunk_cap = float(self.adv_cap.value()) if self.adv_game.isChecked() else 0.0
        drop_en, drop_thr = self.adv_drop.isChecked(), self.adv_drop_thr.value() / 100.0
        clean_in = self.adv_clean.isChecked() and self.adv_clean.isEnabled()
        pfx = self._postfx_settings()
        graph_off = (self.adv_graph.currentText() == "Off")
        names = self._dev_names
        tested = self.cfg.value("hw/device", "", type=str)   # where the speed test ran (it fell back if needed)
        self._torch_prefs = (self.adv_fp16.currentText(), int(self.adv_threads.value()),
                             tested or self._adv_device_pref())
        os.environ["VOICEFORK_DEVICE"] = self._torch_prefs[2]   # previews use the same device
        if self.shared is not None and getattr(self, "_shared_where", None) != self._torch_prefs[2]:
            self.shared = None                   # device choice changed: load the models there instead
            self.voice_cache.clear()

        def work():
            from .ai import assets
            if assets.missing():
                task = self.task
                assets.download(progress=lambda d, t: task.progressb.emit(d, t))  # first run: HuBERT + RMVPE
            # CUDA-graph choice must be set before the engine configures graphs.
            from .ai.engine import AIVoiceEngine, StreamSettings
            voice = self._load_voice(name, f0, params)
            from .ai import device as hwdev
            if graph_off or not hwdev.graphs_ok_by_default(self.shared.device):
                os.environ["RVC_CUDA_GRAPH"] = "0"      # Off, or Auto on a small/non-NVIDIA card
            else:
                os.environ.pop("RVC_CUDA_GRAPH", None)  # let it auto-probe support
            st = StreamSettings(block_time=block, crossfade_time=crossfade, context_time=context,
                                gate_db=gate_db, post_preset=post, drop_enabled=drop_en,
                                drop_threshold=drop_thr, chunk_rate_cap=chunk_cap,
                                clean_input=clean_in, postfx=pfx)
            from .devices import resolve
            eng = AIVoiceEngine(voice, resolve(inp, names[0]), resolve(out, names[1]), st)
            eng.start()  # includes CUDA warm-up
            return eng

        self._busy(f"Loading {name} (first time takes a while) ...")
        self._run(work, self._ai_started)

    def _ai_started(self, eng):
        self.engine, self.mode = eng, "ai"
        try:
            from .ai import device as hwdev
            dev = self.shared.device
            self.hw.setText(hwdev.label(dev, getattr(self, "_device_name", ""), self.shared.is_half))
        except Exception:  # noqa: BLE001
            self.hw.setText("")
        eng.bypass = self.bypass.isChecked()
        self._apply_mute(eng)
        self._set_live(True)
        self._attach_monitor()
        self._attach_sb()
        self._update_health()

    def _params(self):
        """Slider values, read on the UI thread (Qt widgets aren't thread-safe)."""
        return self.pitch.value(), self.formant.value() / 2, self.index.value() / 100

    def _load_voice(self, name, f0, params):
        """Runs in a worker thread."""
        import torch

        from .ai import assets
        from .ai.rvc import RVCVoice, SharedModels, VoiceSettings
        from .ai import device as hwdev
        if self.shared is None:
            fp16_pref, threads, where = getattr(self, "_torch_prefs", ("Auto", 0, "auto"))
            dev, self._device_name = hwdev.pick(where)
            self._shared_where = where
            if dev.type == "cuda":
                torch.backends.cudnn.benchmark = True
            if threads > 0:                     # Advanced: explicit CPU thread count
                torch.set_num_threads(int(threads))
            elif dev.type == "cpu":             # laptop mode: one thread per physical core is fastest
                torch.set_num_threads(max(1, (os.cpu_count() or 2) // 2))
            # fp16 only on CUDA; Auto skips cards where it's slow or garbles voices (GTX 16, GTX 10).
            is_half = hwdev.use_half(dev, fp16_pref, self._device_name)
            self.shared = SharedModels(dev, is_half)
            self.voice_settings = VoiceSettings()
        vs = self.voice_settings
        f0 = hwdev.pitch_tracker(self.shared.device, f0)
        vs.f0_method = f0
        vs.pitch, vs.formant, vs.index_rate = params
        from .ai.rvc_lib.cuda_graph import gpu_exclusive
        with gpu_exclusive():                    # no graph capture while we allocate (voice switch while live)
            self.shared.load_rmvpe() if f0 == "rmvpe" else self.shared.load_fcpe()
            if name not in self.voice_cache:
                pth, idx = assets.find_voice(name)
                self.voice_cache[name] = RVCVoice(pth, self.shared, vs, idx)
        return self.voice_cache[name]

    def _run(self, fn, on_done, on_progress=None):
        self.task = Task(fn, self)
        if on_progress:
            self.task.progress.connect(on_progress)
        self.task.progressb.connect(self._download_progress)
        self.task.done.connect(lambda _=None: self.dl_row.hide())
        self.task.failed.connect(lambda _=None: self.dl_row.hide())
        self.task.done.connect(on_done)
        self.task.failed.connect(self._task_failed)
        self.task.start()

    def _download_progress(self, done: int, total: int):
        if total <= 0:
            return
        self.dl_row.show()
        if done >= total:                # download finished; back to 'working' for the warm-up
            self.dl_bar.setRange(0, 0)
            self.dl_label.setText(getattr(self, "_loading_text", "Loading …"))
        else:
            self.dl_bar.setRange(0, 100)
            self.dl_bar.setValue(int(done * 100 / total))
            self.dl_label.setText(f"Downloading … {done / 1e6:.0f} / {total / 1e6:.0f} MB")

    def _task_failed(self, msg):
        self._set_live(bool(self.engine))
        import sys
        from . import net
        if net.is_offline() and net.is_offline_error(msg):
            return self._error("This needs to download something first.\n\n" + net.MESSAGE)
        outside_venv = sys.prefix == getattr(sys, "base_prefix", sys.prefix)
        from .hints import LAUNCHER
        if "WinError 193" in msg or ("torch" in msg and outside_venv):
            msg = ("Voicefork was started with your computer's main Python, which has a broken PyTorch.\n\n"
                   f"Close this and start it with \"{LAUNCHER}\" instead "
                   "(it uses its own clean copy).\n\nDetails: " + msg)
        elif "captures_underway" in msg or "CUDACachingAllocator" in msg:
            # a CUDA-graph capture broke the GPU context: graphs off for good, and a fresh start
            self.cfg.setValue("adv/cuda_graph", "Off")
            try:
                self.adv_graph.setCurrentText("Off")
            except Exception:  # noqa: BLE001
                pass
            msg = ("The GPU speed-up (CUDA graphs) failed on this PC, so Voicefork has turned it off.\n\n"
                   "Close Voicefork and open it again, then Go live. Voices run a little slower "
                   "without it, but they won't crash.\n\nDetails: " + msg)
        elif "No module named" in msg:
            msg += f"\n\nAI voices need the extra packages: run \"{LAUNCHER}\" once to install them."
        self._error(msg)

    def _error(self, msg):
        self.status.setText("Error")
        QMessageBox.warning(self, "Voicefork", msg)

    # ---------------------------------------------------------------- live changes
    def _tab_changed(self, i):
        # Soundboard (2) and Settings (3) aren't audio modes: they never change the voice mode.
        if i in (self.SECTIONS["sb"], self.SECTIONS["set"]) or i == self.audio_tab:
            return
        self.audio_tab = i
        if self.engine:  # switching mode while live: restart in the new mode
            self._stop()
            self._start_stop()

    def _pick_fx(self, name):
        self.fx_preset = name
        if self.mode == "fx" and self.engine:
            self.engine.set_preset(name)

    def _pick_voice(self, name):
        if name:
            self._voice_current = name
            self.voice_name_lbl.setText(name)
            self._load_stars(name)
        if not name or self.mode != "ai" or not self.engine or self._task_running():
            return
        eng = self.engine
        f0 = QUALITY[self.quality.currentText()][1]
        params = self._params()

        def work():
            eng.switch_voice(self._load_voice(name, f0, params))
            return eng

        self._busy(f"Switching to {name} ...")
        self._run(work, self._ai_started)

    def _voice_params(self):
        vs = self.voice_settings
        if vs is not None:  # plain attribute writes; picked up on the next audio block
            vs.pitch, vs.formant, vs.index_rate = self._params()

    def _pick_post(self):
        if self.mode == "ai" and self.engine:
            self.engine.set_post(self.post.currentData())

    def _gate_db(self) -> float:
        return float(self.gate.value()) if self.gate_on.isChecked() else -120.0

    def _gate_changed(self, *_):
        self.gate.setEnabled(self.gate_on.isChecked())
        if self.engine and self.start.isEnabled():
            self.engine.set_gate(self._gate_db())

    def _fried_amount(self) -> float:
        return self.fried.value() / 100.0

    def _fried_changed(self, *_):
        if self.mode == "fx" and self.engine and self.start.isEnabled():
            self.engine.set_fried(self._fried_amount())

    def _mix_amount(self) -> float:
        return self.intensity.value() / 100.0

    def _intensity_changed(self, *_):
        """Dry/wet mix for the effect ('Intensity'). Applied live, like Mic fry."""
        if self.mode == "fx" and self.engine and self.start.isEnabled():
            self.engine.set_mix(self._mix_amount())

    def _detach_monitor(self):
        if self.engine is not None:
            self.engine.monitor = None
        if self.mon is not None:
            self.mon.stop()
            self.mon = None

    def _attach_monitor(self):
        self._detach_monitor()
        dev = self.phones.currentData()
        if not (self.engine and self.mon_on.isChecked() and dev is not None):
            return
        from .devices import stream_route
        from .monitor import Monitor
        eng = self.engine
        block = getattr(eng, "block_frame", None) or eng.blocksize
        try:
            with stream_route(sink=self.phones.currentData(Qt.UserRole + 1)):
                self.mon = Monitor(dev, eng.sr, block).start()
            eng.monitor = self.mon
        except Exception as e:  # noqa: BLE001
            self.mon = None
            self._error(f"Could not open headphones device:\n{e}")

    def _mute(self, on):
        self._apply_mute()
        self.mute.setText("Muted" if on else "Mute")

    # ---------------------------------------------------------------- soundboard
    def _attach_sb(self):
        from .soundboard import Mixer
        self._detach_sb()
        if self.engine is not None:
            self.sb_mix = Mixer(self.engine.sr)
            self.sb_mix.volume = self.sb_tab.vol.value() / 100
            self.engine.soundboard = self.sb_mix

    def _detach_sb(self):
        if self.engine is not None:
            self.engine.soundboard = None
        self.sb_mix = None

    def _play_clip(self, name: str):
        from .soundboard import list_clips
        clip = next((c for c in list_clips() if c.name == name), None)
        if clip is not None:
            self._play_samples(name, lambda sr: self.clip_cache.get(clip, sr), toggle=True)

    def _play_samples(self, name: str, samples_at, toggle: bool):
        """Send a sound to the virtual mic (when live) and to your headphones. samples_at(sr) -> array."""
        from .soundboard import LocalPlayer
        try:
            targets = []
            if self.sb_mix is not None:                                   # live: others hear it
                targets.append(self.sb_mix)
            if not (self.engine is not None and self.mon is not None):   # monitor isn't already playing it to you
                if self.sb_local is None:
                    from .devices import stream_route
                    with stream_route(sink=self.phones.currentData(Qt.UserRole + 1)):
                        self.sb_local = LocalPlayer(self.phones.currentData())
                    self.sb_local.mixer.volume = self.sb_tab.vol.value() / 100
                targets.append(self.sb_local.mixer)
            for m in targets:
                (m.toggle if toggle else m.play)(name, samples_at(m.sr))
        except Exception as e:  # noqa: BLE001
            self._error(f"Could not play {name}:\n{e}")

    def _stop_clips(self):
        for m in (self.sb_mix, self.sb_local.mixer if self.sb_local else None):
            if m is not None:
                m.stop_all()

    def _sb_volume(self, v: float):
        for m in (self.sb_mix, self.sb_local.mixer if self.sb_local else None):
            if m is not None:
                m.volume = v

    # ---------------------------------------------------------------- hotkeys + push-to-talk
    def _ptt_gated(self) -> bool:
        """True while push-to-talk is on and the key isn't held: send silence."""
        return self.cfg.value("hotkeys/ptt_on", "false") == "true" and not self.ptt_held

    def _apply_mute(self, eng=None):
        eng = eng or self.engine
        if eng is not None:
            eng.muted = self.mute.isChecked() or self._ptt_gated()

    def _on_ptt(self, held: bool):
        self.ptt_held = held
        self._apply_mute()

    def _load_hotkeys(self):
        from .ai import assets
        from .soundboard import list_clips
        customs = [c.get("name", "") for c in self._load_custom_presets() if c.get("name")]
        acts = ([f"voice:{v}" for v in assets.list_voices()]
                + [f"preset:{p}" for p in PRESETS]
                + [f"preset:{c}" for c in customs]          # saved Custom presets take hotkeys too
                + [f"clip:{c.name}" for c in list_clips()])
        bindings = {a: self.cfg.value(f"hotkeys/{a}", "") or "" for a in acts}
        self.hk.set_bindings(bindings, self.cfg.value("hotkeys/ptt", "") or "")
        self._apply_mute()

    def _open_hotkeys(self):
        from .ai import assets
        from .hotkeys_dialog import HotkeysDialog
        from .soundboard import list_clips
        dlg = HotkeysDialog(self.cfg, self.hk, assets.list_voices(), self,
                            clips=[c.name for c in list_clips()])
        dlg.saved.connect(self._load_hotkeys)
        dlg.exec()

    def _hotkey_action(self, act: str):
        kind, name = act.split(":", 1)
        if kind == "clip":
            self._play_clip(name)
        elif kind == "preset" and name in self.fx_buttons:
            self.fx_buttons[name].setChecked(True)
            self.fx_preset = name
            if self.tabs.currentIndex() != self.SECTIONS["fx"]:
                self.tabs.setCurrentIndex(self.SECTIONS["fx"])  # restarts in effects mode if live
            else:
                self._pick_fx(name)
            self._show_fx_preset(name)
        elif kind == "preset" and name in getattr(self, "custom_buttons", {}):
            # saved Custom preset: select its tile, open the editor and apply it
            self.custom_buttons[name].setChecked(True)
            if self.tabs.currentIndex() != self.SECTIONS["fx"]:
                self.tabs.setCurrentIndex(self.SECTIONS["fx"])
            cp = next((c for c in self._load_custom_presets() if c.get("name") == name), None)
            if cp is not None:
                self._select_custom(cp)
        elif kind == "voice":
            if name not in self.voice_buttons or self._task_running():
                return
            if self.tabs.currentIndex() != self.SECTIONS["ai"]:
                self._select_voice(name, quiet=True)
                self.tabs.setCurrentIndex(self.SECTIONS["ai"])  # restarts with this voice if live
            else:
                self._select_voice(name)  # live: switches voice

    def _audio_warning(self, eng) -> str:
        """Why nothing is happening, in plain words, once the stream has had time to start."""
        age = time.monotonic() - getattr(self, "_live_t0", time.monotonic())
        self._heard = max(getattr(self, "_heard", 0.0), getattr(eng, "peak_in", 0.0))
        if age > 2.5 and getattr(eng, "callbacks", 1) == 0:
            return ("No audio is flowing: the stream opened, but the sound system isn't delivering anything. "
                    "Run  python -m voicefork diagnose  and send the result.")
        if age > 6 and self._heard < 0.001 and not getattr(eng, "muted", False) and not self._ptt_gated():
            return (f"No sound from the microphone \u201c{self.mic.currentText()}\u201d. "
                    "It may be muted or the wrong one: check Audio in your system settings, "
                    "or pick another microphone under the routing row.")
        return ""

    def _tick(self):
        playing = set()
        for m in (self.sb_mix, self.sb_local.mixer if self.sb_local else None):
            if m is not None:
                playing |= m.playing
        self.sb_tab.show_playing(playing)
        eng = self.engine
        if not eng or not self.start.isEnabled():
            return
        def level(peak):
            db = 20 * math.log10(max(peak, 1e-5))
            return int(max(0, min(100, (db + 60) / 60 * 100)))
        # Throttle meter repaints to ~30 fps and skip when the level hasn't changed,
        # so bursts of audio stats can't flood the UI thread (fixes occasional lag).
        now = time.monotonic()
        if now - self._meter_last >= 0.033:
            vals = (level(eng.peak_out), level(getattr(eng, "peak_in", 0.0)))
            if vals != self._meter_vals:
                self.meter.setValue(vals[0])
                self.meter_in.setValue(vals[1])
                self._meter_vals = vals
            self._meter_last = now
        state = "off" if self._ptt_gated() else "live"
        self.pill.setText("HOLD TO TALK" if state == "off" else f"ON AIR  {eng.latency_ms:.0f} ms")
        if self.pill.property("state") != state:
            self._restyle(self.pill, "state", state)
        warning = self._audio_warning(eng)
        if warning:
            self.status.setText("\u26a0 " + warning)
            self.status.setToolTip(warning)
        elif self.mode == "fx":
            self.status.setToolTip("")
            self.status.setText(f"{eng.preset}   cpu {eng.cpu_load * 100:.1f}%   dropouts {eng.xruns}")
        else:
            self.status.setToolTip("")
            warn = "   near limit: try Fast mode" if eng.load > 0.8 else ""
            drops = getattr(eng, "drops", 0)
            dtxt = f"   dropped {drops}" if drops else ""
            cwarn = "   clean-input off (see log)" if getattr(eng, "clean_error", None) else ""
            err = f"   error: {eng.last_error}" if eng.last_error else ""
            self.status.setText(f"gpu {eng.infer_ms:.0f} ms   load {eng.load * 100:.0f}%   "
                                f"dropouts {eng.xruns}{dtxt}{warn}{cwarn}{err}")

    # ---------------------------------------------------------------- persistence
    def closeEvent(self, event):
        self.hk.stop()
        if self.sb_local is not None:
            self.sb_local.close()
        c = self.cfg
        c.setValue("input", self.mic.currentText())
        c.setValue("output", self.out.currentText())
        c.setValue("gate", self.gate.value())
        c.setValue("gate_on", "true" if self.gate_on.isChecked() else "false")
        c.setValue("fried", self.fried.value())
        c.setValue("intensity", self.intensity.value())
        c.setValue("monitor", "true" if self.mon_on.isChecked() else "false")
        c.setValue("phones", self.phones.currentText())
        c.setValue("pitch", self.pitch.value())
        c.setValue("formant", self.formant.value())
        c.setValue("index", self.index.value())
        c.setValue("quality", self.quality.currentText())
        c.setValue("tab", self.tabs.currentIndex())
        c.setValue("audio_tab", self.audio_tab)
        c.setValue("sounds/volume", self.sb_tab.vol.value())
        if self._current_voice():
            c.setValue("voice", self._current_voice())
        if self.task and self.task.isRunning():
            self.task.wait(10000)
        store = getattr(self, "store", None)
        if store is not None and store.worker and store.worker.isRunning():
            store.worker.wait(30000)
        self._detach_monitor()
        if self.engine:
            self.engine.stop()
        super().closeEvent(event)


def _log_without_console():
    """Started from the shortcut (pythonw) there is no console: send errors to crash-log.txt."""
    if sys.stderr is not None:
        return
    import faulthandler
    from pathlib import Path
    try:
        log = open(Path(__file__).resolve().parent.parent / "crash-log.txt", "w", buffering=1, encoding="utf-8")
    except OSError:
        return
    sys.stdout = sys.stderr = log
    faulthandler.enable(log)   # even hard crashes leave a trace


def main():
    _log_without_console()
    if sys.platform == "win32":  # own taskbar identity/icon instead of python.exe's;
        try:                     # must be set before any window is created to take effect
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("voicefork.app")
        except Exception:  # noqa: BLE001
            pass
    os.environ.setdefault("QT_ENABLE_HIGHDPI_SCALING", "1")
    app = QApplication(sys.argv)
    if sys.platform == "win32":
        app.setFont(QFont("Segoe UI Variable Text", 10))
    elif sys.platform.startswith("linux"):
        font = app.font()          # the desktop's own UI font ("Segoe UI" isn't installed on Linux)
        font.setPointSize(10)
        app.setFont(font)
    else:
        app.setFont(QFont("Segoe UI", 10))
    app.setStyleSheet(STYLE)
    app.setWindowIcon(app_icon())
    w = MainWindow()
    w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
