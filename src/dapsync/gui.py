"""Qt (PySide6) graphical interface."""

from __future__ import annotations

import logging
import os
import re
import shutil
import sys
import threading
from datetime import datetime
from importlib.resources import files
from pathlib import Path

try:
    from PySide6.QtCore import QEvent, QEventLoop, QObject, QPoint, QRect, QRectF, QPointF, QSettings, QSize, Qt, QThread, QTimer, Signal
    from PySide6.QtGui import (
        QAction,
        QBrush,
        QColor,
        QFont,
        QFontDatabase,
        QIcon,
        QKeySequence,
        QPainter,
        QPainterPath,
        QPalette,
        QPen,
        QPixmap,
        QPolygonF,
    )
    from PySide6.QtWidgets import (
        QAbstractItemView,
        QApplication,
        QButtonGroup,
        QCheckBox,
        QComboBox,
        QFileDialog,
        QFrame,
        QGridLayout,
        QHBoxLayout,
        QHeaderView,
        QInputDialog,
        QLabel,
        QLayout,
        QLineEdit,
        QMainWindow,
        QMenu,
        QMessageBox,
        QPlainTextEdit,
        QProgressDialog,
        QPushButton,
        QScrollArea,
        QSizePolicy,
        QSpinBox,
        QSplitter,
        QStackedWidget,
    QStyledItemDelegate,
        QToolButton,
        QTreeWidget,
        QTreeWidgetItem,
        QVBoxLayout,
        QWidget,
    )
except ImportError as exc:  # pragma: no cover
    raise ImportError("PySide6 is required for the GUI: pip install 'dapsync[gui]'") from exc

from . import __version__
from .config import CONVERSION_MODES, MP3_MODES, Profile, ProfileStore, load_profile_file, save_profile_file
from .ffmpeg_download import DownloadCancelled, download_ffmpeg, download_source, install_dir
from .formats import OUTPUT_FORMATS, SOURCE_FORMATS, find_ffmpeg
from .metadata import TAG_FILTER_FIELDS, TagCache, parse_tag_filter
from .naming import FIELDS, SAMPLE_VALUES, TEMPLATE_PRESETS, TemplateError, render_template
from .space import SpaceEstimate, format_size
from .sync import ActionKind, Event, InsufficientSpace, Plan, SyncEngine, SyncError, SyncResult

SAMPLE_RATES = [None, 44100, 48000, 88200, 96000, 176400, 192000]
BIT_DEPTHS = [None, 16, 24]
CUSTOM_PRESET = "(custom)"

# ---------------------------------------------------------------------- design tokens
# See frontend-design-refresh.md. Amber is reserved for the storage meter, the Sync button,
# the active navigation marker and checked checkboxes. Light = brushed aluminium,
# dark = graphite; amber stays the same in both.
THEMES: dict[str, dict[str, str]] = {
    "light": {
        "ALU": "#D9DCE0",  # window chrome (brushed aluminium)
        "PANEL": "#F7F8F9",  # content panel, buttons
        "FIELD": "#FFFFFF",  # inputs, lists, log
        "RAISED": "#FFFFFF",  # checked chips and segments, path chips
        "INK": "#1C2026",
        "MUTED": "#69707A",
        "HAIR": "#C3C8CE",
        "CHIP_ON": "#9097A0",  # border of a checked chip
        "HOVER": "#E3E5E8",  # hover on the chrome
        "PRESSED": "#ECEEF0",
        "SEG_BG": "#E6E8EB",
        "SEG_TEXT": "#3A4048",
        "SEG_HOVER": "#EFF1F3",
        "RULE_CHIP": "#ECEEF0",
        "ALT_ROW": "#FAFBFB",
        "BTN_DISABLED": "#EEF0F2",
        "FIELD_DISABLED": "#F0F1F3",
        "DISABLED": "#A3A9B0",
        "PLACEHOLDER": "#8E959E",
        "AMBER": "#E8A027",
        "AMBER_HOVER": "#EDAA3A",
        "AMBER_EDGE": "#C9851A",
        "ON_AMBER": "#1C2026",  # text on amber, dark in both themes
        "AMBER_SOFT": "#FBEBCB",  # selection
        "AMBER_OFF": "#EBD3A6",  # disabled amber
        "AMBER_OFF_EDGE": "#DCC08C",
        "AMBER_OFF_TEXT": "#8A7A5C",
        "FOCUS": "#B06F00",
        "METER_USED": "#7D848D",
        "METER_TRACK": "#EEF0F2",
        "HATCH": "#B9BEC4",
        "TICK": "#8E959E",
        "TIGHT": "#D35400",
        "RED": "#C0392B",
        "CONVERT": "#4F56C4",
        "COPY": "#23877A",
        "SKIP": "#8E959E",
        "CHEVRON": "chevron",
    },
    "dark": {
        "ALU": "#23262B",  # graphite
        "PANEL": "#2C3036",
        "FIELD": "#212429",
        "RAISED": "#3A3F46",
        "INK": "#E4E6E9",
        "MUTED": "#9AA1AA",
        "HAIR": "#454A52",
        "CHIP_ON": "#8A919A",
        "HOVER": "#2F3338",
        "PRESSED": "#3A3F46",
        "SEG_BG": "#24272C",
        "SEG_TEXT": "#C9CDD2",
        "SEG_HOVER": "#30343A",
        "RULE_CHIP": "#3A3F46",
        "ALT_ROW": "#262A2F",
        "BTN_DISABLED": "#2A2D32",
        "FIELD_DISABLED": "#282B30",
        "DISABLED": "#6B727B",
        "PLACEHOLDER": "#7A818A",
        "AMBER": "#E8A027",
        "AMBER_HOVER": "#F0B04A",
        "AMBER_EDGE": "#B9801F",
        "ON_AMBER": "#1C2026",
        "AMBER_SOFT": "#5A4520",
        "AMBER_OFF": "#5E4B2A",
        "AMBER_OFF_EDGE": "#6E5832",
        "AMBER_OFF_TEXT": "#A8987A",
        "FOCUS": "#F0B44C",
        "METER_USED": "#6E757E",
        "METER_TRACK": "#3A3F46",
        "HATCH": "#555B63",
        "TICK": "#7A818A",
        "TIGHT": "#F39A4C",
        "RED": "#F07A6A",
        "CONVERT": "#9AA0F5",
        "COPY": "#45C2B1",
        "SKIP": "#9AA1A9",
        "CHEVRON": "chevron-dark",
    },
}
THEME_MODES = {"system": "Match system", "light": "Light", "dark": "Dark"}
CURRENT_THEME = "light"
T: dict[str, str] = dict(THEMES["light"])
KIND_COLORS: dict[ActionKind, str] = {}


def _set_tokens(name: str) -> None:
    global CURRENT_THEME, KIND_COLORS
    CURRENT_THEME = name
    T.clear()
    T.update(THEMES[name])
    KIND_COLORS = {
        ActionKind.CONVERT: T["CONVERT"],
        ActionKind.COPY: T["COPY"],
        ActionKind.DELETE: T["RED"],
        ActionKind.SKIP: T["SKIP"],
    }


_set_tokens("light")
NAV_WIDTH = 190

_FONTS = {"ui": "", "mono": ""}


def _csv(text: str) -> list[str]:
    return [t.strip() for t in text.split(",") if t.strip()]


def _resource(name: str) -> str:
    return str(files("dapsync") / "resources" / name).replace("\\", "/")


def _mono_font(point_size: float = 9.5) -> QFont:
    f = QFont(_FONTS["mono"] or QFontDatabase.systemFont(QFontDatabase.FixedFont).family())
    f.setPointSizeF(point_size)
    return f


def _short_path(path: str) -> str:
    if not path:
        return ""
    home = str(Path.home())
    return "~" + path[len(home) :] if path == home or path.startswith(home + "/") else path


def _stylesheet() -> str:
    t = T
    check = _resource("check.svg")
    down = _resource(f"{t['CHEVRON']}-down.svg")
    up = _resource(f"{t['CHEVRON']}-up.svg")
    return f"""
QWidget#Window {{ background: {t['ALU']}; }}
QFrame#Content {{ background: {t['PANEL']}; border: 1px solid {t['HAIR']}; border-radius: 10px; }}
QScrollArea, QScrollArea > QWidget > QWidget {{ background: transparent; border: none; }}
QStackedWidget {{ background: transparent; }}

QLabel[role="muted"] {{ color: {t['MUTED']}; }}
QLabel[role="hint"] {{ color: {t['MUTED']}; font-size: 9pt; }}
QLabel[role="h1"] {{ font-size: 15pt; font-weight: 600; }}
QLabel[role="h2"] {{ font-size: 10.5pt; font-weight: 600; }}
QLabel[role="big"] {{ font-size: 17pt; font-weight: 600; }}
QLabel[role="error"] {{ color: {t['RED']}; }}
QLabel[tone="error"] {{ color: {t['RED']}; }}
QLabel[tone="warn"] {{ color: {t['TIGHT']}; }}
QLabel[kind="convert"] {{ color: {t['CONVERT']}; font-weight: 600; }}
QLabel[kind="copy"] {{ color: {t['COPY']}; font-weight: 600; }}
QLabel[kind="delete"] {{ color: {t['RED']}; font-weight: 600; }}
QLabel[kind="skip"] {{ color: {t['SKIP']}; font-weight: 600; }}
QLabel[strong="true"] {{ font-weight: 600; }}
QLabel:disabled {{ color: {t['DISABLED']}; }}
QLabel[swatch] {{ border: 1px solid {t['HAIR']}; border-radius: 2px; }}
QLabel[swatch="used"] {{ background: {t['METER_USED']}; }}
QLabel[swatch="sync"] {{ background: {t['AMBER']}; }}
QLabel[swatch="free"] {{ background: {t['METER_TRACK']}; }}

QPushButton {{ background: {t['PANEL']}; border: 1px solid {t['HAIR']}; border-radius: 6px; padding: 6px 14px; }}
QPushButton:hover {{ background: {t['RAISED']}; }}
QPushButton:pressed {{ background: {t['PRESSED']}; }}
QPushButton:focus {{ border-color: {t['FOCUS']}; }}
QPushButton:disabled {{ color: {t['DISABLED']}; background: {t['BTN_DISABLED']}; }}
QPushButton[primary="true"] {{ background: {t['AMBER']}; border: 1px solid {t['AMBER_EDGE']}; color: {t['ON_AMBER']};
    font-weight: 600; padding: 8px 26px; }}
QPushButton[primary="true"]:hover {{ background: {t['AMBER_HOVER']}; }}
QPushButton[primary="true"]:focus {{ border: 2px solid {t['FOCUS']}; padding: 7px 25px; }}
QPushButton[primary="true"]:disabled {{ background: {t['AMBER_OFF']}; border-color: {t['AMBER_OFF_EDGE']}; color: {t['AMBER_OFF_TEXT']}; }}
QPushButton[running="true"] {{ font-weight: 600; padding: 8px 26px; }}

QPushButton[nav="true"] {{ background: transparent; border: 1px solid transparent; border-radius: 7px; padding: 0; min-height: 38px; }}
QPushButton[nav="true"]:hover {{ background: {t['HOVER']}; }}
QPushButton[nav="true"]:checked {{ background: {t['PANEL']}; border: 1px solid {t['HAIR']}; border-left: 3px solid {t['AMBER']}; }}
QPushButton[nav="true"]:focus {{ border-color: {t['FOCUS']}; }}
QPushButton[nav="true"]:checked:focus {{ border: 1px solid {t['FOCUS']}; border-left: 3px solid {t['AMBER']}; }}

QPushButton[link="true"] {{ background: transparent; border: none; color: {t['MUTED']}; text-align: left; padding: 2px 0; font-size: 9pt; }}
QPushButton[link="true"]:hover {{ color: {t['INK']}; text-decoration: underline; }}
QPushButton[link="true"]:focus {{ color: {t['INK']}; text-decoration: underline; }}

QPushButton[chip="true"] {{ background: transparent; border: 1px solid {t['HAIR']}; border-radius: 13px; padding: 4px 12px; color: {t['MUTED']}; }}
QPushButton[chip="true"]:hover {{ background: {t['RAISED']}; }}
QPushButton[chip="true"]:checked {{ background: {t['RAISED']}; border: 1px solid {t['CHIP_ON']}; color: {t['INK']}; font-weight: 600; }}
QPushButton[chip="true"]:focus {{ border-color: {t['FOCUS']}; }}
QPushButton[chip="true"]:disabled {{ color: {t['DISABLED']}; border-color: {t['HAIR']}; background: transparent; }}
QPushButton[kindchip="true"] {{ background: transparent; border: 1px dashed {t['HAIR']}; border-radius: 13px; padding: 4px 12px; color: {t['MUTED']}; }}
QPushButton[kindchip="true"]:checked {{ background: {t['RAISED']}; border: 1px solid {t['CHIP_ON']}; color: {t['INK']}; font-weight: 600; }}
QPushButton[kindchip="true"]:focus {{ border-color: {t['FOCUS']}; }}

QFrame#Segmented {{ background: {t['SEG_BG']}; border-radius: 7px; }}
QFrame#Segmented QPushButton {{ background: transparent; border: 1px solid transparent; border-radius: 5px; padding: 4px 12px; color: {t['SEG_TEXT']}; }}
QFrame#Segmented QPushButton:hover {{ background: {t['SEG_HOVER']}; }}
QFrame#Segmented QPushButton:checked {{ background: {t['RAISED']}; border: 1px solid {t['HAIR']}; color: {t['INK']}; font-weight: 600; }}
QFrame#Segmented QPushButton:focus {{ border: 1px solid {t['FOCUS']}; }}
QFrame#Segmented QPushButton:disabled {{ color: {t['DISABLED']}; }}
QFrame#Segmented QPushButton:checked:disabled {{ background: {t['BTN_DISABLED']}; }}

QFrame#RuleChip {{ background: {t['RULE_CHIP']}; border-radius: 12px; }}
QFrame#PathChip {{ background: {t['RAISED']}; border: 1px solid {t['HAIR']}; border-radius: 4px; }}
QToolButton#ChipRemove {{ border: none; background: transparent; color: {t['MUTED']}; padding: 0 2px; }}
QToolButton#ChipRemove:hover, QToolButton#ChipRemove:focus {{ color: {t['RED']}; }}

QToolButton#More {{ border: 1px solid transparent; border-radius: 6px; padding: 4px 10px; color: {t['MUTED']}; font-weight: 600; }}
QToolButton#More:hover {{ background: {t['HOVER']}; }}
QToolButton#More:focus {{ border-color: {t['FOCUS']}; }}
QToolButton#More::menu-indicator {{ image: none; width: 0; }}
QToolButton#LogToggle {{ border: 1px solid transparent; border-radius: 5px; background: transparent; font-weight: 600; padding: 2px 4px; }}
QToolButton#LogToggle:focus {{ border-color: {t['FOCUS']}; }}

QLineEdit, QComboBox, QSpinBox {{ background: {t['FIELD']}; border: 1px solid {t['HAIR']}; border-radius: 6px; padding: 5px 9px;
    selection-background-color: {t['AMBER_SOFT']}; selection-color: {t['INK']}; }}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus {{ border-color: {t['FOCUS']}; }}
QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled {{ color: {t['DISABLED']}; background: {t['FIELD_DISABLED']}; }}
QComboBox {{ combobox-popup: 0; }}
QComboBox::drop-down {{ border: none; width: 24px; }}
QComboBox::down-arrow {{ image: url({down}); width: 12px; height: 12px; }}
QComboBox QAbstractItemView {{ background: {t['FIELD']}; border: 1px solid {t['HAIR']}; selection-background-color: {t['AMBER_SOFT']};
    selection-color: {t['INK']}; outline: none; padding: 4px; }}
QComboBox QAbstractItemView::item {{ min-height: 28px; padding: 0 10px; border-radius: 4px; }}
QComboBox QAbstractItemView::item:selected {{ background: {t['AMBER_SOFT']}; color: {t['INK']}; }}
QComboBox#Profile {{ background: transparent; border: 1px solid transparent; padding: 2px 26px 2px 2px; min-height: 34px; }}
QComboBox#Profile:hover {{ border-color: {t['HAIR']}; }}
QComboBox#Profile:focus {{ border-color: {t['FOCUS']}; }}
QSpinBox {{ padding-right: 22px; }}
QSpinBox::up-button, QSpinBox::down-button {{ border: none; background: transparent; width: 20px; }}
QSpinBox::up-arrow {{ image: url({up}); width: 10px; height: 10px; }}
QSpinBox::down-arrow {{ image: url({down}); width: 10px; height: 10px; }}

QCheckBox {{ spacing: 9px; }}
QCheckBox:disabled {{ color: {t['DISABLED']}; }}
QCheckBox::indicator {{ width: 16px; height: 16px; border: 1px solid {t['CHIP_ON']}; border-radius: 4px; background: {t['FIELD']}; }}
QCheckBox::indicator:focus {{ border: 1px solid {t['FOCUS']}; }}
QCheckBox::indicator:checked {{ background: {t['AMBER']}; border: 1px solid {t['AMBER_EDGE']}; image: url({check}); }}
QCheckBox::indicator:disabled {{ background: {t['BTN_DISABLED']}; border-color: {t['HAIR']}; }}
QCheckBox::indicator:checked:disabled {{ background: {t['AMBER_OFF']}; border-color: {t['AMBER_OFF_EDGE']}; }}

QTreeWidget {{ background: {t['FIELD']}; border: 1px solid {t['HAIR']}; border-radius: 8px; alternate-background-color: {t['ALT_ROW']}; outline: none; }}
QTreeWidget:focus {{ border-color: {t['FOCUS']}; }}
QTreeWidget::item {{ padding: 5px 2px; border: none; }}
QTreeWidget::item:selected {{ background: {t['AMBER_SOFT']}; color: {t['INK']}; }}
QHeaderView::section {{ background: {t['FIELD']}; border: none; border-bottom: 1px solid {t['HAIR']}; padding: 7px 6px; color: {t['MUTED']}; font-weight: 600; }}
QPlainTextEdit {{ background: {t['FIELD']}; border: 1px solid {t['HAIR']}; border-radius: 8px; padding: 4px; }}
QPlainTextEdit:focus {{ border-color: {t['FOCUS']}; }}
QSplitter::handle {{ background: transparent; }}
QSplitter::handle:vertical {{ height: 8px; }}

QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle {{ background: {t['HAIR']}; border-radius: 3px; }}
QScrollBar::handle:vertical {{ min-height: 30px; }}
QScrollBar::handle:horizontal {{ min-width: 30px; }}
QScrollBar::handle:hover {{ background: {t['CHIP_ON']}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; border: none; background: none; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: none; }}

QMenu {{ background: {t['FIELD']}; border: 1px solid {t['HAIR']}; padding: 4px; }}
QMenu::item {{ padding: 6px 26px 6px 14px; border-radius: 4px; }}
QMenu::item:selected {{ background: {t['AMBER_SOFT']}; color: {t['INK']}; }}
QMenu::separator {{ height: 1px; background: {t['HAIR']}; margin: 4px 8px; }}
QToolTip {{ background: {t['FIELD']}; color: {t['INK']}; border: 1px solid {t['HAIR']}; padding: 4px; }}
"""


_SYSTEM_PALETTE_DARK: bool | None = None


def system_prefers_dark(app: QApplication) -> bool:
    """The desktop's colour scheme (Qt 6.5+), else a guess from the palette Qt started with."""
    global _SYSTEM_PALETTE_DARK
    try:
        scheme = app.styleHints().colorScheme()
        if scheme == Qt.ColorScheme.Dark:
            return True
        if scheme == Qt.ColorScheme.Light:
            return False
    except AttributeError:  # pragma: no cover - Qt < 6.5
        pass
    if _SYSTEM_PALETTE_DARK is None:
        _SYSTEM_PALETTE_DARK = app.palette().color(QPalette.Window).lightness() < 128
    return _SYSTEM_PALETTE_DARK


def apply_theme(app: QApplication, mode: str = "system") -> str:
    """Fusion + an explicit palette + the DapSync stylesheet, the same on every platform.

    ``mode`` is "system", "light" or "dark"; returns the theme actually applied.
    """
    global _SYSTEM_PALETTE_DARK
    if _SYSTEM_PALETTE_DARK is None:  # remember the desktop's palette before replacing it
        _SYSTEM_PALETTE_DARK = app.palette().color(QPalette.Window).lightness() < 128
    name = mode if mode in THEMES else ("dark" if system_prefers_dark(app) else "light")
    _set_tokens(name)
    app.setStyle("Fusion")
    if not _FONTS["ui"]:
        families = set(QFontDatabase.families())
        _FONTS["ui"] = "Adwaita Sans" if "Adwaita Sans" in families else QFontDatabase.systemFont(QFontDatabase.GeneralFont).family()
        _FONTS["mono"] = "Adwaita Mono" if "Adwaita Mono" in families else QFontDatabase.systemFont(QFontDatabase.FixedFont).family()
        font = QFont(_FONTS["ui"])
        font.setPointSizeF(10)
        app.setFont(font)

    t = T
    pal = QPalette()
    for role, color in (
        (QPalette.Window, t["ALU"]),
        (QPalette.WindowText, t["INK"]),
        (QPalette.Base, t["FIELD"]),
        (QPalette.AlternateBase, t["ALT_ROW"]),
        (QPalette.Text, t["INK"]),
        (QPalette.Button, t["PANEL"]),
        (QPalette.ButtonText, t["INK"]),
        (QPalette.Highlight, t["AMBER_SOFT"]),
        (QPalette.HighlightedText, t["INK"]),
        (QPalette.ToolTipBase, t["FIELD"]),
        (QPalette.ToolTipText, t["INK"]),
        (QPalette.PlaceholderText, t["PLACEHOLDER"]),
        (QPalette.Link, t["FOCUS"]),
        (QPalette.BrightText, t["FIELD"]),
        (QPalette.Light, t["RAISED"]),
        (QPalette.Midlight, t["HAIR"]),
        (QPalette.Mid, t["HAIR"]),
        (QPalette.Dark, t["ALU"]),
        (QPalette.Shadow, "#000000"),
    ):
        pal.setColor(role, QColor(color))
    for role in (QPalette.WindowText, QPalette.Text, QPalette.ButtonText):
        pal.setColor(QPalette.Disabled, role, QColor(t["DISABLED"]))
    app.setPalette(pal)
    app.setStyleSheet(_stylesheet())
    return name


def _label(text: str = "", role: str | None = None, wrap: bool = False) -> QLabel:
    w = QLabel(text)
    if role:
        w.setProperty("role", role)
    w.setWordWrap(wrap)
    return w


def _repolish(w: QWidget) -> None:
    w.style().unpolish(w)
    w.style().polish(w)
    w.update()


_DOT_ICONS: dict[str, QIcon] = {}


def _dot_icon(color: str) -> QIcon:
    if color in _DOT_ICONS:
        return _DOT_ICONS[color]
    pm = QPixmap(20, 20)
    pm.setDevicePixelRatio(2)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(color))
    p.drawEllipse(QRectF(1, 1, 8, 8))
    p.end()
    _DOT_ICONS[color] = QIcon(pm)
    return _DOT_ICONS[color]


def _clear_layout(layout: QLayout) -> None:
    while (item := layout.takeAt(0)) is not None:
        if item.widget():
            item.widget().hide()  # deleteLater only runs once the event loop is idle
            item.widget().deleteLater()
        elif item.layout():
            _clear_layout(item.layout())


# ---------------------------------------------------------------------- small widgets


class FlowLayout(QLayout):
    """Lays out items left to right, wrapping onto new lines (Qt's flow layout example)."""

    def __init__(self, parent: QWidget | None = None, hspacing: int = 6, vspacing: int = 6):
        super().__init__(parent)
        self._items = []
        self._h, self._v = hspacing, vspacing
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item) -> None:
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, i):
        return self._items[i] if 0 <= i < len(self._items) else None

    def takeAt(self, i):
        return self._items.pop(i) if 0 <= i < len(self._items) else None

    def expandingDirections(self):
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return self._do_layout(QRect(0, 0, width, 0), test=True)

    def setGeometry(self, rect: QRect) -> None:
        super().setGeometry(rect)
        self._do_layout(rect, test=False)

    def sizeHint(self) -> QSize:
        return self.minimumSize()

    def minimumSize(self) -> QSize:
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        m = self.contentsMargins()
        return size + QSize(m.left() + m.right(), m.top() + m.bottom())

    def _do_layout(self, rect: QRect, test: bool) -> int:
        m = self.contentsMargins()
        r = rect.adjusted(m.left(), m.top(), -m.right(), -m.bottom())
        x, y, line = r.x(), r.y(), 0
        for item in self._items:
            if item.isEmpty():
                continue
            hint = item.sizeHint()
            if x + hint.width() > r.right() + 1 and line > 0:
                x, y, line = r.x(), y + line + self._v, 0
            if not test:
                item.setGeometry(QRect(QPoint(x, y), hint))
            x += hint.width() + self._h
            line = max(line, hint.height())
        return y + line - rect.y() + m.bottom()


class ElidedLabel(QLabel):
    """A one-line label that elides instead of growing the window."""

    def __init__(self, text: str = "", mode=Qt.ElideRight, role: str | None = None):
        super().__init__()
        self._full = ""
        self._mode = mode
        if role:
            self.setProperty("role", role)
        self.setMinimumWidth(1)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.setText(text)

    def setText(self, text: str) -> None:  # noqa: N802 (Qt API)
        self._full = text
        self._elide()

    def text(self) -> str:
        return self._full

    def sizeHint(self) -> QSize:  # noqa: N802 (the full text, not the elided one)
        m = self.contentsMargins()
        return QSize(self.fontMetrics().horizontalAdvance(self._full) + m.left() + m.right() + 2,
                     super().sizeHint().height())

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        return QSize(1, super().minimumSizeHint().height())

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._elide()

    def changeEvent(self, event) -> None:  # noqa: N802 (font changes from the stylesheet)
        super().changeEvent(event)
        self._elide()

    def _elide(self) -> None:
        self.updateGeometry()
        super().setText(self.fontMetrics().elidedText(self._full, self._mode, max(self.width(), 1)))
        self.setAccessibleName(self._full)


class DeviceGlyph(QWidget):
    """A tiny portable player, the profile's identity in the header."""

    def __init__(self):
        super().__init__()
        self.setFixedSize(28, 36)

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor(T["INK"]), 1.6))
        p.setBrush(QColor("#2B3038"))
        p.drawRoundedRect(QRectF(4, 1, 20, 34), 4, 4)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(T["AMBER"]))
        p.drawRoundedRect(QRectF(7, 4.5, 14, 13), 1.5, 1.5)
        p.setBrush(QColor("#9AA1A9"))
        p.drawEllipse(QPointF(14, 26), 4.6, 4.6)
        p.setBrush(QColor("#2B3038"))
        p.drawEllipse(QPointF(14, 26), 2.2, 2.2)


class RouteArrow(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedSize(54, 20)

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor(T["TICK"]), 1.5))
        p.drawLine(QPointF(4, 10), QPointF(46, 10))
        p.setBrush(QColor(T["TICK"]))
        p.drawPolygon(QPolygonF([QPointF(50, 10), QPointF(43, 6), QPointF(43, 14)]))


class Segmented(QFrame):
    """A row of mutually exclusive options (a segmented control)."""

    changed = Signal(object)

    def __init__(self, options: list[tuple[str, object, str]], accessible_name: str = ""):
        super().__init__()
        self.setObjectName("Segmented")
        self.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
        self.setAccessibleName(accessible_name)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(3, 3, 3, 3)
        layout.setSpacing(2)
        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        self._data: list[object] = []
        for i, (label, data, tip) in enumerate(options):
            b = QPushButton(label)
            b.setCheckable(True)
            b.setToolTip(tip)
            b.setAccessibleName(f"{accessible_name}: {label}" if accessible_name else label)
            b.installEventFilter(self)
            self._group.addButton(b, i)
            layout.addWidget(b)
            self._data.append(data)
        self._group.idToggled.connect(lambda i, on: on and self.changed.emit(self._data[i]))

    def eventFilter(self, obj, event) -> bool:  # noqa: N802 (arrow keys move the selection)
        if event.type() == QEvent.KeyPress and event.key() in (Qt.Key_Left, Qt.Key_Right, Qt.Key_Up, Qt.Key_Down):
            step = -1 if event.key() in (Qt.Key_Left, Qt.Key_Up) else 1
            i = min(max(self._group.id(obj) + step, 0), len(self._data) - 1)
            target = self._group.button(i)
            target.setChecked(True)
            target.setFocus()
            return True
        return super().eventFilter(obj, event)

    def currentData(self):  # noqa: N802 (mirrors QComboBox)
        i = self._group.checkedId()
        return self._data[i] if i >= 0 else None

    def setCurrentData(self, value) -> None:  # noqa: N802
        i = self._data.index(value) if value in self._data else 0
        self._group.button(i).setChecked(True)


class RuleChips(QWidget):
    """Exclusion rules as removable chips plus a field to add more.

    Path patterns and tag rules (``field=pattern``) share the list; ``split()`` separates them.
    """

    changed = Signal()

    def __init__(self):
        super().__init__()
        self._values: list[str] = []
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(4)
        self._flow_host = QWidget()
        self._flow = FlowLayout(self._flow_host)
        outer.addWidget(self._flow_host)
        self.add_edit = QLineEdit()
        self.add_edit.setPlaceholderText("Add a path pattern or tag rule, e.g. genre=*audiobook*")
        self.add_edit.setMinimumWidth(360)
        self.add_edit.setAccessibleName("Add exclusion rule")
        self.add_edit.setToolTip(
            "Press Enter to add. Separate several rules with commas.\n"
            "Path patterns: relative paths or names, e.g. Podcasts/*, *live*\n"
            "Tag rules: field=pattern, case-insensitive wildcards (* and ?) matched against the whole value.\n"
            "Fields: " + ", ".join(TAG_FILTER_FIELDS) + " (any = every field)."
        )
        self.add_edit.returnPressed.connect(self._add_from_edit)
        self.error = _label("", "error", wrap=True)
        self.error.hide()
        outer.addWidget(self.error)
        self._rebuild()

    @staticmethod
    def is_tag_rule(rule: str) -> bool:
        name, sep, _ = rule.partition("=")
        return bool(sep) and name.strip().lower() in TAG_FILTER_FIELDS

    def values(self) -> list[str]:
        return list(self._values)

    def set_values(self, values: list[str]) -> None:
        self._values = list(dict.fromkeys(values))
        self.error.hide()
        self._rebuild()

    def split(self) -> tuple[list[str], list[str]]:
        """(path patterns, tag rules)."""
        return [v for v in self._values if not self.is_tag_rule(v)], [v for v in self._values if self.is_tag_rule(v)]

    def _add_from_edit(self) -> None:
        errors = []
        rejected = []
        added = False
        for rule in _csv(self.add_edit.text()):
            if re.fullmatch(r"\s*\w+\s*=.*", rule):  # looks like a tag rule: check the field name
                try:
                    parse_tag_filter(rule)
                except ValueError as exc:
                    errors.append(str(exc))
                    rejected.append(rule)
                    continue
            elif self.is_tag_rule(rule):
                try:
                    parse_tag_filter(rule)
                except ValueError as exc:
                    errors.append(str(exc))
                    rejected.append(rule)
                    continue
            if rule not in self._values:
                self._values.append(rule)
                added = True
        self.error.setText("\n".join(errors))
        self.error.setVisible(bool(errors))
        self.add_edit.setText(", ".join(rejected))  # keep only what needs fixing
        if added:
            self._rebuild()
            self.changed.emit()
        self.add_edit.setFocus()

    def _remove(self, rule: str) -> None:
        self._values.remove(rule)
        self._rebuild()
        self.changed.emit()
        self.add_edit.setFocus()

    def _rebuild(self) -> None:
        self._flow.removeWidget(self.add_edit)
        _clear_layout(self._flow)
        for rule in self._values:
            text = rule
            if self.is_tag_rule(rule):
                try:
                    name, pattern = parse_tag_filter(rule)
                    text = f"{name} = {pattern}"
                except ValueError:
                    pass
            chip = QFrame()
            chip.setObjectName("RuleChip")
            h = QHBoxLayout(chip)
            h.setContentsMargins(11, 3, 6, 3)
            h.setSpacing(4)
            lbl = QLabel(text)
            lbl.setFont(_mono_font(9))
            h.addWidget(lbl)
            rm = QToolButton()
            rm.setObjectName("ChipRemove")
            rm.setText("×")
            rm.setToolTip(f"Remove {rule}")
            rm.setAccessibleName(f"Remove rule {rule}")
            rm.clicked.connect(lambda _=False, r=rule: self._remove(r))
            h.addWidget(rm)
            self._flow.addWidget(chip)
        self._flow.addWidget(self.add_edit)
        self._flow_host.updateGeometry()


class StorageMeter(QWidget):
    """The space check drawn as the player's storage, with a scale like a level meter."""

    def __init__(self):
        super().__init__()
        self.total: int | None = None
        self.free: int | None = None
        self.needed = 0
        self.progress: float | None = None
        self.busy = False
        self.setMinimumHeight(40)
        self.setMinimumWidth(160)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(420, 40)

    def set_state(self, total: int | None, free: int | None, needed: int) -> None:
        self.total, self.free, self.needed = total, free, needed
        self.update()

    def set_progress(self, fraction: float | None, busy: bool = False) -> None:
        self.progress, self.busy = fraction, busy
        self.update()

    @staticmethod
    def _scale_step(total_gib: float) -> float:
        for step in (0.5, 1, 2, 5, 10, 20, 25, 50, 100, 200, 250, 500, 1000, 2000):
            if total_gib / (2 * step) <= 7:
                return step
        return 5000

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w = self.width() - 2
        bar = QRectF(1, 4, w, 14)
        clip = QPainterPath()
        clip.addRoundedRect(bar, 4, 4)
        p.setClipPath(clip)
        p.fillRect(bar, QColor(T["METER_TRACK"]))

        if self.free is not None:
            total = self.total or self.free  # without a capacity the bar is just the free space
            used = max(total - self.free, 0) if self.total else 0
            needed = self.needed
            top = max(total, used + max(needed, 0), 1)

            def x(b: float) -> float:
                return 1 + w * b / top

            if needed < 0:  # the sync frees space: show the freed part as lighter, hatched
                freed = min(-needed, used)
                p.fillRect(QRectF(1, 4, x(used - freed) - 1, 14), QColor(T["METER_USED"]))
                part = QRectF(x(used - freed), 4, x(used) - x(used - freed), 14)
                p.fillRect(part, QColor(T["HATCH"]))
                p.fillRect(part, QBrush(QColor(T["METER_USED"]), Qt.BDiagPattern))
            else:
                p.fillRect(QRectF(1, 4, x(used) - 1, 14), QColor(T["METER_USED"]))
            if needed > 0:
                end = used + needed
                fit_end = min(end, total)
                span = QRectF(x(used), 4, x(fit_end) - x(used), 14)
                amber = QColor(T["AMBER"])
                if self.progress is not None or self.busy:
                    faded = QColor(T["AMBER"])
                    faded.setAlpha(90)
                    p.fillRect(span, faded)
                    if self.progress is not None:
                        done = min(x(used + needed * self.progress), x(fit_end))
                        p.fillRect(QRectF(x(used), 4, done - x(used), 14), amber)
                else:
                    p.fillRect(span, amber)
                if end > total:
                    p.fillRect(QRectF(x(total), 4, x(end) - x(total), 14), QColor(T["RED"]))
                # segment gaps, like an LED bar meter, only on this sync's part
                p.setPen(QPen(QColor(255, 255, 255, 110), 1))
                xx = x(used) + 6
                while xx < x(end):
                    p.drawLine(QPointF(xx, 4), QPointF(xx, 18))
                    xx += 6
            p.setClipping(False)
            if top > total:
                p.setPen(QPen(QColor(T["RED"]), 2))
                p.drawLine(QPointF(x(total), 1), QPointF(x(total), 21))

            if self.total:
                gib = 1024**3
                step = self._scale_step(total / gib)
                f = QFont(self.font())
                f.setPointSizeF(7.5)
                p.setFont(f)
                total_label = format_size(total)
                label_w = p.fontMetrics().horizontalAdvance(total_label) + 6
                g = 0.0
                while g * gib <= total:
                    px = x(g * gib)
                    major = round(g / step) % 2 == 0
                    p.setPen(QPen(QColor(T["TICK"]), 1))
                    p.drawLine(QPointF(px, 21), QPointF(px, 25 if major else 23))
                    if major and g > 0 and px < x(total) - label_w - 14:
                        p.setPen(QColor(T["MUTED"]))
                        p.drawText(QRectF(px - 25, 25, 50, 13), Qt.AlignHCenter | Qt.AlignTop, f"{g:g}")
                    g += step
                p.setPen(QColor(T["MUTED"]))
                p.drawText(QRectF(x(total) - label_w, 25, label_w, 13), Qt.AlignRight | Qt.AlignTop, total_label)
        p.setClipping(False)
        p.setPen(QPen(QColor(T["HAIR"]), 1))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(bar, 4, 4)


# ---------------------------------------------------------------------- worker


class SyncWorker(QObject):
    event = Signal(object)
    planned = Signal(object)
    finished = Signal(object, str)  # SyncResult | None, error message
    out_of_space = Signal(str)  # the plan does not fit; the user may retry with ignore_space

    def __init__(self, profile: Profile, dry_run: bool, force: bool, create_target: bool, ignore_space: bool = False):
        super().__init__()
        self.cancel = threading.Event()
        self.engine = SyncEngine(
            profile,
            dry_run=dry_run,
            force=force,
            create_target=create_target,
            reporter=self.event.emit,
            cancel=self.cancel,
            tag_cache=TagCache(),
            ignore_space=ignore_space,
        )

    def run(self) -> None:
        try:
            plan = self.engine.build_plan()
            self.planned.emit(plan)
            result = self.engine.execute(plan)
            self.finished.emit(result, "")
        except InsufficientSpace as exc:
            self.out_of_space.emit(str(exc))
            self.finished.emit(None, "")
        except SyncError as exc:
            self.finished.emit(None, str(exc))
        except Exception as exc:  # never let the worker thread die silently
            logging.exception("sync failed")
            self.finished.emit(None, f"unexpected error: {exc}")


# ---------------------------------------------------------------------- library breakdown

_REASON_PREFIXES = ("forced; ", "new; ", "source changed; ", "conversion settings changed; ")


def _outcome(action) -> tuple[str, ActionKind]:
    """Describe what happens to a track, in words, for the conversion page's breakdown."""
    reason = action.reason
    stripped = True
    while stripped:
        stripped = False
        for prefix in _REASON_PREFIXES:
            if reason.startswith(prefix):
                reason, stripped = reason[len(prefix) :], True
    kind = action.kind
    if kind is ActionKind.SKIP:
        if not action.target_rel:
            return "left off the player by your filters", kind
        if reason == "already on target":
            return "already on the player, not overwritten", kind
        return "already on the player, up to date", kind
    if kind is ActionKind.COPY:
        return ("copied as-is, never re-encoded" if reason.startswith("lossy source") else "copied as-is"), kind
    job = action.job
    out = job.out_format if job else "?"
    detail = ""
    if job and job.bit_depth:
        detail += f" {job.bit_depth}-bit"
    if job and job.sample_rate:
        detail += f" {job.sample_rate / 1000:g} kHz"
    if reason.startswith("exceeds player limits"):
        return f"downsampled to {out}{detail}", kind
    if "kbps above" in reason and job:
        return f"re-encoded to {out} at {job.bitrate} kbps", kind
    return f"converted to {out}{detail}", kind


def _spec_key(spec: str) -> tuple:
    return tuple(float(n) for n in re.findall(r"\d+(?:\.\d+)?", spec)) or (0.0,)


def library_breakdown(plan: Plan, max_specs: int = 4) -> list[tuple[str, str, ActionKind, int]]:
    """Rows of (source description, outcome, kind, track count) for the audio tracks in a plan.

    Lossless sources are listed with their resolution ("flac 16/44.1, 24/96"); lossy ones by
    format only, since their bitrates vary from file to file.
    """
    groups: dict[tuple[str, ActionKind], dict[str, dict[str, int]]] = {}
    for a in plan.actions:
        if a.kind is ActionKind.DELETE or not a.source_format:
            continue  # deletions, artwork and other extras
        fmt, _, spec = a.describe_source().partition(" ")
        if a.source_format in SOURCE_FORMATS and not SOURCE_FORMATS[a.source_format]:
            spec = ""
        specs = groups.setdefault(_outcome(a), {}).setdefault(fmt, {})
        specs[spec] = specs.get(spec, 0) + 1
    rows = []
    for (outcome, kind), formats in groups.items():
        parts = []
        for fmt in sorted(formats, key=lambda f: -sum(formats[f].values())):
            listed = sorted((sp for sp in formats[fmt] if sp), key=_spec_key)
            if len(listed) > max_specs:
                listed = listed[:max_specs] + ["…"]
            parts.append(f"{fmt} {', '.join(listed)}" if listed else fmt)
        sep = "; " if any(" " in part for part in parts) else ", "
        rows.append((sep.join(parts), outcome, kind, sum(sum(v.values()) for v in formats.values())))
    order = {ActionKind.COPY: 0, ActionKind.CONVERT: 1, ActionKind.SKIP: 2}
    rows.sort(key=lambda r: (order.get(r[2], 3), -r[3]))
    return rows


# ---------------------------------------------------------------------- main window


class _DownloadSignals(QObject):
    progress = Signal(object, object)  # bytes done, bytes total
    done = Signal(object, str)  # installed path or None, error message


class MainWindow(QMainWindow):
    PAGES = ("Library && layout", "Conversion", "Options", "Plan && log")
    PLAN_PAGE = 3

    def __init__(self, store: ProfileStore, initial_profile: str | None = None):
        super().__init__()
        self.store = store
        self.settings = QSettings("dapsync", "dapsync")
        # The theme is an app preference (QSettings), not part of a profile.
        self._theme_mode = self.settings.value("theme", "system", str)
        if self._theme_mode not in THEME_MODES:
            self._theme_mode = "system"
        app = QApplication.instance()
        if app is not None:
            apply_theme(app, self._theme_mode)
            hints = app.styleHints()
            if hasattr(hints, "colorSchemeChanged"):  # Qt 6.5+: follow the desktop live
                hints.colorSchemeChanged.connect(self._system_scheme_changed)
        self.thread: QThread | None = None
        self.worker: SyncWorker | None = None
        self._last_plan: Plan | None = None
        self._space: SpaceEstimate | None = None
        self._disk: tuple[int | None, int | None] | None = None  # (free, total) of the target
        self._plan_snapshot: dict | None = None
        self._plan_stale = True
        self._result: tuple[str, str, str | None] | None = None  # (big, small, tone) after a run
        self._running_dry = True
        self._warnings: list[str] = []
        self._ffmpeg_offer_declined = False
        self._errors = 0
        self._loading = False
        self.setWindowTitle(f"DapSync {__version__}")
        self.resize(1120, 760)
        self.setMinimumSize(860, 600)
        self._build_ui()
        self._connect_change_tracking()
        self._refresh_profiles()
        name = initial_profile or self.settings.value("last_profile", "", str)
        if name and name in self.store.names():
            self.profile_combo.setCurrentText(name)
            self._load_profile(name)
        else:
            self._apply_profile(Profile())
        self._show_page(0)
        self._update_breakdown()
        self._refresh_space()

    # ------------------------------------------------------------------ UI construction

    def _build_ui(self) -> None:
        central = QWidget()
        central.setObjectName("Window")
        central.setAttribute(Qt.WA_StyledBackground)
        root = QVBoxLayout(central)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(12)
        root.addLayout(self._build_header())

        body = QHBoxLayout()
        body.setSpacing(12)
        body.addLayout(self._build_nav())
        content = QFrame()
        content.setObjectName("Content")
        cl = QVBoxLayout(content)
        cl.setContentsMargins(0, 0, 0, 0)
        self.stack = QStackedWidget()
        self.stack.addWidget(self._scroll(self._build_folders_tab()))
        self.stack.addWidget(self._scroll(self._build_conversion_tab()))
        self.stack.addWidget(self._scroll(self._build_options_tab()))
        self.stack.addWidget(self._build_results_tab())
        cl.addWidget(self.stack)
        body.addWidget(content, 1)
        root.addLayout(body, 1)
        root.addLayout(self._build_transport())
        self.setCentralWidget(central)
        central.setFocusPolicy(Qt.ClickFocus)
        QTimer.singleShot(0, central.setFocus)  # no focus ring on the profile name at start

        for i in range(len(self.PAGES)):
            act = QAction(self)
            act.setShortcut(QKeySequence(f"Ctrl+{i + 1}"))
            act.triggered.connect(lambda _=False, i=i: self._show_page(i, focus=True))
            self.addAction(act)

    @staticmethod
    def _scroll(page: QWidget) -> QScrollArea:
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.NoFrame)
        area.setWidget(page)
        return area

    @staticmethod
    def _page_layout(page: QWidget) -> QVBoxLayout:
        layout = QVBoxLayout(page)
        layout.setContentsMargins(26, 22, 26, 22)
        layout.setSpacing(10)
        return layout

    @staticmethod
    def _section(layout: QVBoxLayout, title: str, first: bool = False) -> None:
        if not first:
            layout.addSpacing(18)
        layout.addWidget(_label(title, "h1"))

    def _build_header(self) -> QHBoxLayout:
        head = QHBoxLayout()
        head.setSpacing(12)
        head.addWidget(DeviceGlyph(), 0, Qt.AlignVCenter)
        name = QVBoxLayout()
        name.setSpacing(0)
        self.profile_combo = QComboBox()
        self.profile_combo.setObjectName("Profile")
        self.profile_combo.setMinimumWidth(220)
        self.profile_combo.setSizeAdjustPolicy(QComboBox.AdjustToContents)
        self.profile_combo.setPlaceholderText("New profile")
        # A plain drop-down below the name, showing up to 15 profiles before it scrolls.
        self.profile_combo.setMaxVisibleItems(15)
        # Fonts set in code, not in the stylesheet, so the list below can use a different one.
        name_font = QFont(_FONTS["ui"])
        name_font.setPointSizeF(13)
        name_font.setWeight(QFont.DemiBold)
        self.profile_combo.setFont(name_font)
        # The list is drawn in the combo's 13pt semibold font unless each item carries its own
        # font (FontRole), which the styled delegate honours.
        self.profile_combo.setItemDelegate(QStyledItemDelegate(self.profile_combo))
        self.profile_combo.view().setMinimumWidth(260)
        self.profile_combo.setAccessibleName("Profile")
        self.profile_combo.activated.connect(lambda _: self._load_profile(self.profile_combo.currentText()))
        name.addWidget(self.profile_combo, 0, Qt.AlignLeft)
        self.device_label = _label("", "muted")
        name.addWidget(self.device_label)
        head.addLayout(name)
        head.addSpacing(26)

        self.route_source = ElidedLabel(mode=Qt.ElideMiddle)
        self.route_target = ElidedLabel(mode=Qt.ElideMiddle)
        for lbl in (self.route_source, self.route_target):
            lbl.setMaximumWidth(330)
            lbl.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred)
        head.addWidget(self.route_source)
        head.addWidget(RouteArrow())
        head.addWidget(self.route_target)
        head.addStretch(1)

        self.save_btn = QPushButton("Save profile")
        self.save_btn.setToolTip("Save these settings to the profile (Ctrl+S)")
        self.save_btn.clicked.connect(self._save_profile)
        head.addWidget(self.save_btn)

        self.more_btn = QToolButton()
        self.more_btn.setObjectName("More")
        self.more_btn.setText("•••")
        self.more_btn.setToolTip("More profile actions")
        self.more_btn.setAccessibleName("More profile actions")
        self.more_btn.setPopupMode(QToolButton.InstantPopup)
        menu = QMenu(self.more_btn)
        for text, slot, shortcut in (
            ("New profile…", self._new_profile, None),
            ("Save profile", self._save_profile, "Ctrl+S"),
            ("Save as…", self._save_profile_as, "Ctrl+Shift+S"),
            ("Delete profile…", self._delete_profile, None),
            (None, None, None),
            ("Import profile…", self._import_profile, None),
            ("Export profile…", self._export_profile, None),
            (None, None, None),
            ("About DapSync", self._about, None),
            ("Quit", self.close, "Ctrl+Q"),
        ):
            if text is None:
                menu.addSeparator()
                continue
            act = QAction(text, self)
            act.triggered.connect(slot)
            if shortcut:
                act.setShortcut(QKeySequence(shortcut))
                self.addAction(act)  # shortcuts work while the menu is closed
            menu.addAction(act)
        self.more_btn.setMenu(menu)
        head.addWidget(self.more_btn)
        return head

    def _build_nav(self) -> QVBoxLayout:
        nav = QVBoxLayout()
        nav.setSpacing(4)
        self.nav_group = QButtonGroup(self)
        self.nav_group.setExclusive(True)
        self.nav_buttons: list[QPushButton] = []
        self.nav_labels: list[QLabel] = []
        for i, text in enumerate(self.PAGES):
            b = QPushButton()
            b.setProperty("nav", True)
            b.setCheckable(True)
            b.setFocusPolicy(Qt.TabFocus)  # keyboard focus ring only, not after a click
            b.setFixedWidth(NAV_WIDTH)
            b.setAccessibleName(text.replace("&&", "&"))
            b.setToolTip(f"Ctrl+{i + 1}")
            h = QHBoxLayout(b)
            h.setContentsMargins(12, 0, 12, 0)
            name = QLabel(text.replace("&&", "&"))
            name.setAttribute(Qt.WA_TransparentForMouseEvents)
            h.addWidget(name)
            h.addStretch(1)
            if i == self.PLAN_PAGE:
                self.plan_nav_count = _label("", "muted")
                self.plan_nav_count.setAttribute(Qt.WA_TransparentForMouseEvents)
                h.addWidget(self.plan_nav_count)
            b.toggled.connect(lambda on, lbl=name: self._set_bold(lbl, on))
            self.nav_group.addButton(b, i)
            self.nav_buttons.append(b)
            self.nav_labels.append(name)
            nav.addWidget(b)
        self.nav_group.idClicked.connect(self._show_page)
        nav.addStretch(1)
        self.ffmpeg_hint = QPushButton()
        self.ffmpeg_hint.setProperty("link", True)
        self.ffmpeg_hint.setCursor(Qt.PointingHandCursor)
        self.ffmpeg_hint.setToolTip("ffmpeg settings")
        self.ffmpeg_hint.clicked.connect(lambda: self._show_page(1, focus=True))
        nav.addWidget(self.ffmpeg_hint)
        return nav

    @staticmethod
    def _set_bold(label: QLabel, bold: bool) -> None:
        # A stylesheet property, not setFont: re-applying the stylesheet (theme switch) keeps it.
        label.setProperty("strong", bold)
        _repolish(label)

    def _show_page(self, index: int, focus: bool = False) -> None:
        self.stack.setCurrentIndex(index)
        self.nav_buttons[index].setChecked(True)
        if focus:
            self.nav_buttons[index].setFocus()

    def _build_transport(self) -> QHBoxLayout:
        bar = QHBoxLayout()
        bar.setSpacing(18)
        figure = QWidget()
        figure.setFixedWidth(NAV_WIDTH)
        fl = QVBoxLayout(figure)
        fl.setContentsMargins(0, 0, 0, 0)
        fl.setSpacing(0)
        self.space_big = ElidedLabel(role="big")
        self.status = ElidedLabel(role="muted")
        fl.addWidget(self.space_big)
        fl.addWidget(self.status)
        bar.addWidget(figure, 0, Qt.AlignVCenter)
        self._status_timer = QTimer(self, singleShot=True, interval=4000)
        self._status_timer.timeout.connect(self._refresh_space)

        meter_col = QVBoxLayout()
        meter_col.setSpacing(2)
        self.meter = StorageMeter()
        meter_col.addWidget(self.meter)
        legend = QHBoxLayout()
        legend.setSpacing(6)
        for swatch, text in (("used", "On the player now"), ("sync", "This sync"), ("free", "Free after sync")):
            sw = QLabel()
            sw.setFixedSize(10, 10)
            sw.setProperty("swatch", swatch)
            legend.addWidget(sw)
            legend.addWidget(_label(text, "hint"))
            legend.addSpacing(10)
        legend.addStretch(1)
        meter_col.addLayout(legend)
        bar.addLayout(meter_col, 1)

        self.preview_btn = QPushButton("Preview")
        self.preview_btn.setToolTip("See what would change; nothing is written")
        self.preview_btn.clicked.connect(lambda: self._start(dry_run=True))
        bar.addWidget(self.preview_btn, 0, Qt.AlignVCenter)
        self.sync_btn = QPushButton("Sync")
        self.sync_btn.setProperty("primary", True)
        self.sync_btn.setDefault(True)
        self.sync_btn.setMinimumWidth(150)
        self.sync_btn.clicked.connect(self._sync_clicked)
        bar.addWidget(self.sync_btn, 0, Qt.AlignVCenter)
        return bar

    def _path_row(self, edit: QLineEdit, caption: str) -> QHBoxLayout:
        row = QHBoxLayout()
        row.addWidget(edit, 1)
        btn = QPushButton("Choose…")
        btn.setAccessibleName(caption)

        def browse() -> None:
            start = edit.text() or str(Path.home())
            chosen = QFileDialog.getExistingDirectory(self, caption, start)
            if chosen:
                edit.setText(chosen)

        btn.clicked.connect(browse)
        row.addWidget(btn)
        return row

    def _build_folders_tab(self) -> QWidget:
        w = QWidget()
        layout = self._page_layout(w)

        self._section(layout, "Where the music lives", first=True)
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(8)
        self.source_edit = QLineEdit()
        self.source_edit.setAccessibleName("Library folder")
        self.target_edit = QLineEdit()
        self.target_edit.setAccessibleName("Player folder")
        self.target_edit.setPlaceholderText("e.g. the mount point / drive letter of your DAP or its SD card")
        for row, (cap, edit, title) in enumerate(
            (("Library", self.source_edit, "Select music source folder"), ("Player", self.target_edit, "Select target folder"))
        ):
            lbl = _label(cap, "muted")
            lbl.setFixedWidth(70)
            grid.addWidget(lbl, row, 0)
            grid.addLayout(self._path_row(edit, title), row, 1)
        self.mkdir_cb = QCheckBox("Create the folder if it does not exist")
        grid.addWidget(self.mkdir_cb, 2, 1)
        layout.addLayout(grid)

        self._section(layout, "How files are named on the player")
        row = QHBoxLayout()
        self.preset_combo = QComboBox()
        self.preset_combo.addItems([*TEMPLATE_PRESETS, CUSTOM_PRESET])
        self.preset_combo.setFixedWidth(290)
        self.preset_combo.setAccessibleName("Naming preset")
        self.preset_combo.activated.connect(self._preset_chosen)
        row.addWidget(self.preset_combo)
        self.template_edit = QLineEdit()
        self.template_edit.setFont(_mono_font())
        self.template_edit.setAccessibleName("Naming template")
        self.template_edit.textChanged.connect(self._template_changed)
        self.template_edit.setToolTip(self._fields_help())
        row.addWidget(self.template_edit, 1)
        layout.addLayout(row)
        example_host = QWidget()
        self.template_example = FlowLayout(example_host, hspacing=6, vspacing=6)
        layout.addWidget(example_host)
        self.template_error = _label("", "error", wrap=True)
        self.template_error.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.template_error.hide()
        layout.addWidget(self.template_error)
        layout.addWidget(
            _label(
                "{field} inserts a tag, {track:02} pads numbers, text in [ ] is dropped when its field is empty. "
                "Hover the template for all fields.",
                "hint",
                wrap=True,
            )
        )
        self.ascii_cb = QCheckBox("ASCII-only file names, for players that garble accents")
        layout.addWidget(self.ascii_cb)

        self._section(layout, "What to leave off the player")
        self.exclude_rules = RuleChips()
        layout.addWidget(self.exclude_rules)
        self.skip_singles_cb = QCheckBox("Skip singles (tracks that are the only one from their album)")
        self.skip_singles_cb.setToolTip(
            "Albums are matched by album + album artist tags (or album + folder without an album artist). "
            "Tracks without an album tag count as singles."
        )
        layout.addWidget(self.skip_singles_cb)
        row = QHBoxLayout()
        row.setSpacing(12)
        row.addWidget(_label("Copy along with each album", "muted"))
        self.extras_edit = QLineEdit()
        self.extras_edit.setAccessibleName("Extra files copied along with each album")
        self.extras_edit.setToolTip("Comma separated file name patterns copied along with each album")
        row.addWidget(self.extras_edit, 1)
        layout.addLayout(row)
        layout.addStretch(1)
        return w

    def _build_conversion_tab(self) -> QWidget:
        w = QWidget()
        layout = self._page_layout(w)

        self._section(layout, "What the player plays", first=True)
        chips_host = QWidget()
        chips = FlowLayout(chips_host)
        self.format_checks: dict[str, QPushButton] = {}
        ordered = [n for n, lossless in SOURCE_FORMATS.items() if lossless] + [
            n for n, lossless in SOURCE_FORMATS.items() if not lossless
        ]
        for name in ordered:
            cb = QPushButton(name)
            cb.setProperty("chip", True)
            cb.setCheckable(True)
            cb.setAccessibleName(f"Player supports {name}")
            cb.setToolTip(("Lossless" if SOURCE_FORMATS[name] else "Lossy") + f": the player plays {name} files")
            self.format_checks[name] = cb
            chips.addWidget(cb)
        self._formats_host = chips_host
        layout.addWidget(chips_host)

        row = QHBoxLayout()
        row.setSpacing(10)
        self._up_to_label = _label("Up to", "muted")
        row.addWidget(self._up_to_label)
        rates = [r for r in SAMPLE_RATES if r is not None]
        self.rate_combo = Segmented(
            [(f"{r / 1000:g}" + (" kHz" if r == rates[-1] else ""), r, f"Highest sample rate: {r / 1000:g} kHz") for r in rates]
            + [("Any", None, "No sample rate limit")],
            "Maximum sample rate",
        )
        row.addWidget(self.rate_combo)
        row.addSpacing(8)
        self.depth_combo = Segmented(
            [("16", 16, "Highest bit depth: 16 bit"), ("24 bit", 24, "Highest bit depth: 24 bit"), ("Any", None, "No bit depth limit")],
            "Maximum bit depth",
        )
        row.addWidget(self.depth_combo)
        row.addStretch(1)
        layout.addLayout(row)

        self._section(layout, "When to convert")
        labels = {"copy": "Never", "unsupported": "Only what the player can't play", "all": "Everything"}
        self.mode_combo = Segmented(
            [(labels.get(k, k), k, desc) for k, desc in CONVERSION_MODES.items()], "When to convert"
        )
        layout.addWidget(self.mode_combo, 0, Qt.AlignLeft)
        row = QHBoxLayout()
        row.setSpacing(10)
        self._convert_to_label = _label("Convert to", "muted")
        row.addWidget(self._convert_to_label)
        self.format_combo = QComboBox()
        self.format_combo.setAccessibleName("Convert to")
        for fmt in OUTPUT_FORMATS.values():
            self.format_combo.addItem(f"{fmt.description} ({fmt.extension})", fmt.name)
        self.format_combo.currentIndexChanged.connect(lambda _: self._template_changed(self.template_edit.text()))
        row.addWidget(self.format_combo)
        row.addSpacing(14)
        self._bitrate_label = _label("Lossy bitrate", "muted")
        row.addWidget(self._bitrate_label)
        self.bitrate_spin = QSpinBox()
        self.bitrate_spin.setRange(8, 512)
        self.bitrate_spin.setSingleStep(32)
        self.bitrate_spin.setSuffix(" kbps")
        self.bitrate_spin.setAccessibleName("Lossy bitrate")
        self.bitrate_spin.setMinimumWidth(110)
        row.addWidget(self.bitrate_spin)
        self.mp3_mode_combo = Segmented(
            [(k.upper(), k, desc) for k, desc in MP3_MODES.items()], "MP3 encoding"
        )
        row.addWidget(self.mp3_mode_combo)
        row.addStretch(1)
        layout.addLayout(row)
        self.avoid_lossy_cb = QCheckBox("Never re-encode lossy files the player can already play")
        self.avoid_lossy_cb.setToolTip("Applies when converting everything")
        layout.addWidget(self.avoid_lossy_cb)
        self.reencode_cb = QCheckBox(
            "Re-encode lossy files above this bitrate, even if supported (smaller, some quality loss)"
        )
        layout.addWidget(self.reencode_cb)
        self.compact_tags_cb = QCheckBox("Car-compatible MP3 tags (basic fields, small cover)")
        self.compact_tags_cb.setToolTip(
            "Some car stereos show no title, artist or album for MP3s with large tags.\n"
            "Writes a minimal ID3v2.3 tag with a 300 px front cover plus an ID3v1 tag,\n"
            "also for MP3s that are copied unchanged."
        )
        layout.addWidget(self.compact_tags_cb)
        for sig in (
            self.mode_combo.changed,
            self.format_combo.currentIndexChanged,
            self.reencode_cb.toggled,
        ):
            sig.connect(lambda *_: self._update_conversion_state())

        self._section(layout, "What happens to your library")
        self.breakdown_hint = _label("", "muted", wrap=True)
        layout.addWidget(self.breakdown_hint)
        self.breakdown_host = QWidget()
        self.breakdown_grid = QGridLayout(self.breakdown_host)
        self.breakdown_grid.setContentsMargins(0, 0, 0, 0)
        self.breakdown_grid.setHorizontalSpacing(18)
        self.breakdown_grid.setVerticalSpacing(8)
        layout.addWidget(self.breakdown_host)

        self._section(layout, "ffmpeg")
        row = QHBoxLayout()
        row.setSpacing(12)
        lbl = _label("ffmpeg", "muted")
        lbl.setFixedWidth(70)
        row.addWidget(lbl)
        self.ffmpeg_edit = QLineEdit()
        self.ffmpeg_edit.setPlaceholderText("Found automatically")
        self.ffmpeg_edit.setAccessibleName("ffmpeg executable")
        self.ffmpeg_edit.textChanged.connect(self._update_ffmpeg_status)
        row.addWidget(self.ffmpeg_edit, 1)
        btn = QPushButton("Choose…")
        btn.setAccessibleName("Locate ffmpeg")
        btn.clicked.connect(self._browse_ffmpeg)
        row.addWidget(btn)
        layout.addLayout(row)
        self.ffmpeg_status = _label("", "muted", wrap=True)
        self.ffmpeg_status.setContentsMargins(82, 0, 0, 0)
        self.ffmpeg_status.setTextInteractionFlags(Qt.TextSelectableByMouse)
        layout.addWidget(self.ffmpeg_status)
        dl_row = QHBoxLayout()
        dl_row.setContentsMargins(82, 0, 0, 0)
        self.ffmpeg_download_btn = QPushButton("Download ffmpeg…")
        self.ffmpeg_download_btn.setToolTip("Download a ready-made ffmpeg from its publisher")
        self.ffmpeg_download_btn.clicked.connect(lambda: self._offer_ffmpeg_download())
        dl_row.addWidget(self.ffmpeg_download_btn)
        dl_row.addStretch(1)
        layout.addLayout(dl_row)
        layout.addStretch(1)
        return w

    def _build_options_tab(self) -> QWidget:
        w = QWidget()
        layout = self._page_layout(w)
        self._section(layout, "Safety", first=True)
        self.orphans_cb = QCheckBox("Delete files dapsync created that are no longer in your library")
        layout.addWidget(self.orphans_cb)
        self.atomic_cb = QCheckBox("Write to a temporary file, then rename (turn off for MTP/gvfs mounts)")
        layout.addWidget(self.atomic_cb)
        self.force_cb = QCheckBox("Force re-transfer: copy and convert every file again")
        self.force_cb.setToolTip("Copy/convert every file again, even if it is up to date on the target")
        layout.addWidget(self.force_cb)
        layout.addWidget(
            _label(
                "Files already present on the player are never overwritten unless dapsync created them "
                "and the source has changed (or force re-transfer is on).",
                "hint",
                wrap=True,
            )
        )
        self._section(layout, "Appearance")
        row = QHBoxLayout()
        row.setSpacing(12)
        row.addWidget(_label("Theme", "muted"))
        self.theme_seg = Segmented([(label, key, "") for key, label in THEME_MODES.items()], "Theme")
        self.theme_seg.setCurrentData(self._theme_mode)
        self.theme_seg.changed.connect(self._theme_chosen)
        row.addWidget(self.theme_seg)
        row.addStretch(1)
        layout.addLayout(row)
        layout.addWidget(_label("Saved for this computer, not in the profile.", "hint"))

        self._section(layout, "Performance")
        row = QHBoxLayout()
        row.setSpacing(12)
        row.addWidget(_label("Parallel conversions", "muted"))
        self.workers_spin = QSpinBox()
        self.workers_spin.setRange(0, 64)
        self.workers_spin.setSpecialValueText("Auto (CPU count)")
        self.workers_spin.setAccessibleName("Parallel conversions")
        self.workers_spin.setMinimumWidth(170)
        row.addWidget(self.workers_spin)
        row.addStretch(1)
        layout.addLayout(row)
        layout.addStretch(1)
        return w

    def _build_results_tab(self) -> QWidget:
        self.plan_stack = QStackedWidget()

        empty = QWidget()
        el = self._page_layout(empty)
        el.addWidget(_label("Nothing planned yet", "h1"))
        el.addWidget(
            _label(
                "Choose Preview to see what will be copied, converted or deleted. "
                "Nothing is written until you choose Sync.",
                "muted",
                wrap=True,
            )
        )
        el.addStretch(1)
        self.plan_stack.addWidget(empty)

        page = QWidget()
        pl = QVBoxLayout(page)
        pl.setContentsMargins(26, 22, 26, 16)
        pl.setSpacing(12)
        self.plan_heading = _label("", "muted")
        pl.addWidget(self.plan_heading)

        filters = QHBoxLayout()
        filters.setSpacing(6)
        self.kind_filters: dict[ActionKind, QPushButton] = {}
        for kind in (ActionKind.CONVERT, ActionKind.COPY, ActionKind.DELETE, ActionKind.SKIP):
            cb = QPushButton(kind.value.capitalize())
            cb.setProperty("kindchip", True)
            cb.setCheckable(True)
            cb.setIcon(_dot_icon(KIND_COLORS[kind]))
            cb.setIconSize(QSize(10, 10))
            cb.setAccessibleName(f"Show {kind.value}")
            cb.setChecked(kind is not ActionKind.SKIP)
            cb.toggled.connect(lambda _: self._apply_plan_filter())
            self.kind_filters[kind] = cb
            filters.addWidget(cb)
        filters.addSpacing(10)
        self.plan_filter_edit = QLineEdit()
        self.plan_filter_edit.setPlaceholderText("Filter by path or reason")
        self.plan_filter_edit.setAccessibleName("Filter the plan")
        self.plan_filter_edit.setClearButtonEnabled(True)
        self._filter_timer = QTimer(self, singleShot=True, interval=150)  # debounce typing
        self._filter_timer.timeout.connect(self._apply_plan_filter)
        self.plan_filter_edit.textChanged.connect(lambda _: self._filter_timer.start())
        filters.addWidget(self.plan_filter_edit, 1)
        self.plan_count_label = _label("", "muted")
        filters.addWidget(self.plan_count_label)

        self.plan_tree = QTreeWidget()
        self.plan_tree.setHeaderLabels(["", "On the player", "Size", "Why", "Source"])
        self.plan_tree.setRootIsDecorated(False)
        self.plan_tree.setUniformRowHeights(True)
        self.plan_tree.setAlternatingRowColors(True)
        self.plan_tree.setTextElideMode(Qt.ElideMiddle)
        self.plan_tree.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.plan_tree.header().setSectionResizeMode(QHeaderView.Interactive)
        self.plan_tree.setColumnWidth(0, 104)
        self.plan_tree.setColumnWidth(1, 430)
        self.plan_tree.setColumnWidth(2, 90)
        self.plan_tree.setColumnWidth(3, 260)
        self.plan_tree.setColumnHidden(4, True)
        self.plan_tree.headerItem().setTextAlignment(2, Qt.AlignRight | Qt.AlignVCenter)
        self.plan_tree.headerItem().setToolTip(
            2, "Size on the target: exact for copies, estimated (~) for conversions, negative for deletions"
        )
        self.plan_tree.headerItem().setToolTip(0, "Right-click the header to show the source column")
        header = self.plan_tree.header()
        header.setContextMenuPolicy(Qt.CustomContextMenu)
        header.customContextMenuRequested.connect(self._plan_header_menu)

        top = QWidget()
        tl = QVBoxLayout(top)
        tl.setContentsMargins(0, 0, 0, 0)
        tl.setSpacing(12)
        tl.addLayout(filters)
        tl.addWidget(self.plan_tree)

        log_panel = QWidget()
        ll = QVBoxLayout(log_panel)
        ll.setContentsMargins(0, 0, 0, 0)
        ll.setSpacing(6)
        lh = QHBoxLayout()
        lh.setSpacing(10)
        self.log_toggle = QToolButton()
        self.log_toggle.setText("▸  Log")
        self.log_toggle.setCheckable(True)
        self.log_toggle.setAccessibleName("Show log")
        self.log_toggle.setObjectName("LogToggle")
        self.log_toggle.toggled.connect(self._set_log_expanded)
        lh.addWidget(self.log_toggle)
        self.log_summary = ElidedLabel(role="muted")
        lh.addWidget(self.log_summary, 1)
        ll.addLayout(lh)
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(20000)
        self.log_view.setFont(_mono_font(9))
        self.log_view.hide()
        ll.addWidget(self.log_view)

        self.plan_splitter = QSplitter(Qt.Vertical)
        self.plan_splitter.setChildrenCollapsible(False)
        self.plan_splitter.addWidget(top)
        self.plan_splitter.addWidget(log_panel)
        self.plan_splitter.setStretchFactor(0, 1)
        self.plan_splitter.setStretchFactor(1, 0)
        pl.addWidget(self.plan_splitter, 1)
        self.plan_stack.addWidget(page)
        return self.plan_stack

    # ------------------------------------------------------------------ helpers

    @staticmethod
    def _fields_help() -> str:
        return "Fields:\n" + "\n".join(f"{{{k}}}  {v}" for k, v in FIELDS.items())

    def _preset_chosen(self, _index: int) -> None:
        name = self.preset_combo.currentText()
        if name in TEMPLATE_PRESETS:
            self.template_edit.setText(TEMPLATE_PRESETS[name])

    def _template_changed(self, text: str) -> None:
        match = next((n for n, t in TEMPLATE_PRESETS.items() if t == text), CUSTOM_PRESET)
        self.preset_combo.setCurrentText(match)
        fmt = self.format_combo.currentData() or "mp3"
        _clear_layout(self.template_example)
        try:
            example = render_template(text, SAMPLE_VALUES, OUTPUT_FORMATS[fmt].extension)
        except TemplateError as exc:
            self.template_error.setText(f"⚠ {exc}")
            self.template_error.show()
            return
        self.template_error.hide()
        parts = [p for p in example.split("/") if p]
        for i, part in enumerate(parts):
            chip = QFrame()
            chip.setObjectName("PathChip")
            h = QHBoxLayout(chip)
            h.setContentsMargins(8, 3, 8, 3)
            lbl = QLabel(part)
            lbl.setTextInteractionFlags(Qt.TextSelectableByMouse)
            if i == len(parts) - 1:
                self._set_bold(lbl, True)
            h.addWidget(lbl)
            self.template_example.addWidget(chip)
            if i < len(parts) - 1:
                self.template_example.addWidget(_label("/", "muted"))
        self.template_example.parentWidget().setAccessibleName("Example: " + example)

    def _browse_ffmpeg(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Locate ffmpeg")
        if path:
            self.ffmpeg_edit.setText(path)

    def _update_ffmpeg_status(self) -> None:
        found = find_ffmpeg(self.ffmpeg_edit.text().strip() or None)
        self.ffmpeg_status.setText(found or "Not found. Conversion is unavailable; copying still works.")
        self.ffmpeg_hint.setText("ffmpeg found" if found else "ffmpeg not found, copying only")
        self.ffmpeg_download_btn.setVisible(not found and download_source() is not None)

    def _offer_ffmpeg_download(self, reason: str = "") -> bool:
        """Ask before downloading ffmpeg from its publisher; True if it was installed."""
        source = download_source()
        if source is None:
            return False
        text = (f"{reason}\n\n" if reason else "") + "DapSync can download:\n\n" + source.describe()
        text += f"\n\nIt will be stored in {install_dir()}."
        answer = QMessageBox.question(self, "Download ffmpeg", text, QMessageBox.Yes | QMessageBox.No)
        return answer == QMessageBox.Yes and self._download_ffmpeg()

    def _download_ffmpeg(self) -> bool:
        source = download_source()
        dialog = QProgressDialog(f"Downloading ffmpeg {source.version}…", "Cancel", 0, 0, self)
        dialog.setWindowTitle("Download ffmpeg")
        dialog.setWindowModality(Qt.WindowModal)
        dialog.setMinimumDuration(0)
        dialog.setAutoClose(False)
        dialog.setAutoReset(False)
        cancel = threading.Event()
        dialog.canceled.connect(cancel.set)
        signals = _DownloadSignals()
        loop = QEventLoop()
        outcome: dict = {}

        def on_progress(done: int, total: int) -> None:
            if total:
                dialog.setMaximum(100)
                dialog.setValue(int(done * 100 / total))
            dialog.setLabelText(f"Downloading ffmpeg {source.version}… {done / 1e6:.0f} of {total / 1e6:.0f} MB")

        def on_done(path, error: str) -> None:
            outcome.update(path=path, error=error)
            loop.quit()

        signals.progress.connect(on_progress)
        signals.done.connect(on_done)

        def work() -> None:
            try:
                signals.done.emit(str(download_ffmpeg(signals.progress.emit, cancel)), "")
            except DownloadCancelled:
                signals.done.emit(None, "")
            except Exception as exc:  # report every failure in the GUI
                signals.done.emit(None, str(exc))

        threading.Thread(target=work, daemon=True).start()
        dialog.show()
        loop.exec()
        dialog.close()
        if outcome.get("error"):
            QMessageBox.critical(self, "Download failed", outcome["error"])
            return False
        self._update_ffmpeg_status()
        return bool(outcome.get("path"))

    def _update_conversion_state(self) -> None:
        mode = self.mode_combo.currentData()
        converting = mode != "copy"
        fmt = OUTPUT_FORMATS.get(self.format_combo.currentData() or "mp3")
        lossless = bool(fmt and fmt.lossless)
        for wdg in (self._formats_host, self._up_to_label, self.rate_combo, self.depth_combo,
                    self._convert_to_label, self.format_combo, self.reencode_cb, self.mp3_mode_combo):
            wdg.setEnabled(converting)
        # The bitrate is the encoding bitrate for lossy targets and the threshold for re-encoding.
        bitrate_used = converting and (not lossless or self.reencode_cb.isChecked())
        self.bitrate_spin.setEnabled(bitrate_used)
        self._bitrate_label.setEnabled(bitrate_used)
        self.mp3_mode_combo.setVisible(bool(fmt) and fmt.name == "mp3")
        self.avoid_lossy_cb.setEnabled(mode == "all")

    @staticmethod
    def _select_data(combo: QComboBox, value) -> None:
        idx = combo.findData(value)
        combo.setCurrentIndex(idx if idx >= 0 else 0)

    def _update_route(self) -> None:
        src = self.source_edit.text().strip()
        dst = self.target_edit.text().strip()
        self.route_source.setText(_short_path(src) or "No library chosen")
        self.route_target.setText(_short_path(dst) or "No player folder chosen")
        self.route_source.setToolTip(src)
        self.route_target.setToolTip(dst)

    # ------------------------------------------------------------------ theme

    def _theme_chosen(self, mode: str) -> None:
        self._theme_mode = mode
        self.settings.setValue("theme", mode)
        self._retheme()

    def _system_scheme_changed(self, *_args) -> None:
        if self._theme_mode == "system":
            self._retheme()

    def _retheme(self) -> None:
        """Re-apply the theme; redo what was drawn with theme colours outside the stylesheet."""
        app = QApplication.instance()
        if app is None:
            return
        apply_theme(app, self._theme_mode)
        for kind, chip in self.kind_filters.items():
            chip.setIcon(_dot_icon(KIND_COLORS[kind]))
        if self._last_plan is not None:
            self._populate_plan(self._last_plan)  # row colours and dots
        for w in (self.meter, self.centralWidget()):
            w.update()

    # ------------------------------------------------------------------ change tracking

    def _connect_change_tracking(self) -> None:
        self._change_timer = QTimer(self, singleShot=True, interval=250)
        self._change_timer.timeout.connect(self._settings_changed)
        self._probe_timer = QTimer(self, singleShot=True, interval=400)
        self._probe_timer.timeout.connect(self._probe_target)
        poke = lambda *_: self._loading or self._change_timer.start()  # noqa: E731
        for edit in (self.source_edit, self.target_edit, self.template_edit, self.extras_edit, self.ffmpeg_edit):
            edit.textChanged.connect(poke)
        for cb in (self.mkdir_cb, self.ascii_cb, self.skip_singles_cb, self.avoid_lossy_cb, self.reencode_cb,
                   self.compact_tags_cb, self.orphans_cb, self.atomic_cb, self.force_cb, *self.format_checks.values()):
            cb.toggled.connect(poke)
        for seg in (self.mode_combo, self.rate_combo, self.depth_combo, self.mp3_mode_combo):
            seg.changed.connect(poke)
        self.format_combo.currentIndexChanged.connect(poke)
        self.bitrate_spin.valueChanged.connect(poke)
        self.workers_spin.valueChanged.connect(poke)
        self.exclude_rules.changed.connect(poke)
        for edit in (self.source_edit, self.target_edit):
            edit.textChanged.connect(lambda _: self._update_route())
        self.target_edit.textChanged.connect(lambda _: self._probe_timer.start())
        self.mkdir_cb.toggled.connect(lambda _: self._probe_timer.start())

    def _settings_changed(self) -> None:
        if self.worker is not None:
            return
        stale = self._last_plan is None or self._profile_key() != self._plan_snapshot
        if stale != self._plan_stale:
            self._plan_stale = stale
            self._update_breakdown()
        self._update_sync_button()
        if self._result is not None:
            self._result = None
            self._refresh_space()

    def _profile_key(self) -> dict:
        d = self._collect_profile().to_dict()
        d.pop("name", None)
        d["_force"] = self.force_cb.isChecked()
        return d

    def _probe_target(self) -> None:
        """Free space and capacity of the player, shown before any plan exists."""
        target = self.target_edit.text().strip()
        self._disk = None
        if target:
            path = Path(target).expanduser()
            probe = path if path.is_dir() else (path.parent if self.mkdir_cb.isChecked() and path.parent.is_dir() else None)
            if probe is not None:
                try:
                    usage = shutil.disk_usage(probe)
                    self._disk = (usage.free, usage.total)
                except OSError:
                    self._disk = None
        if not target:
            self.device_label.setText("No player folder chosen")
        elif self._disk is None:
            self.device_label.setText("Player not connected")
        else:
            free, total = self._disk
            self.device_label.setText(f"{format_size(free)} free of {format_size(total)} on the player")
        self._refresh_space()

    # ------------------------------------------------------------------ profile <-> form

    def _apply_profile(self, p: Profile) -> None:
        self._loading = True
        try:
            self.current_name = p.name
            self.source_edit.setText(p.source)
            self.target_edit.setText(p.target)
            self.template_edit.setText(p.template)
            self.ascii_cb.setChecked(p.ascii_only)
            self.extras_edit.setText(", ".join(p.extras))
            self.exclude_rules.set_values([*p.exclude, *p.exclude_tags])
            self.skip_singles_cb.setChecked(p.skip_singles)
            c = p.conversion
            self.mode_combo.setCurrentData(c.mode)
            self._select_data(self.format_combo, c.target_format)
            self.bitrate_spin.setValue(int(c.bitrate))
            self.mp3_mode_combo.setCurrentData(c.mp3_mode)
            self.avoid_lossy_cb.setChecked(c.avoid_lossy_transcode)
            self.reencode_cb.setChecked(c.reencode_above_bitrate)
            self.compact_tags_cb.setChecked(c.compact_tags)
            self.rate_combo.setCurrentData(c.max_sample_rate)
            self.depth_combo.setCurrentData(c.max_bit_depth)
            for name, cb in self.format_checks.items():
                cb.setChecked(name in c.supported_formats)
            self.ffmpeg_edit.setText(p.ffmpeg)
            self._update_ffmpeg_status()
            self.orphans_cb.setChecked(p.delete_orphans)
            self.atomic_cb.setChecked(p.atomic_writes)
            self.workers_spin.setValue(p.workers)
            self._template_changed(p.template)
        finally:
            self._loading = False
        self._update_conversion_state()
        self._update_route()
        self._probe_target()
        self._settings_changed()

    def _collect_profile(self) -> Profile:
        p = Profile(name=getattr(self, "current_name", "default"))
        p.source = self.source_edit.text().strip()
        p.target = self.target_edit.text().strip()
        p.template = self.template_edit.text()
        p.ascii_only = self.ascii_cb.isChecked()
        p.extras = _csv(self.extras_edit.text())
        p.exclude, p.exclude_tags = self.exclude_rules.split()
        p.skip_singles = self.skip_singles_cb.isChecked()
        c = p.conversion
        c.mode = self.mode_combo.currentData()
        c.target_format = self.format_combo.currentData()
        c.bitrate = self.bitrate_spin.value()
        c.mp3_mode = self.mp3_mode_combo.currentData()
        c.avoid_lossy_transcode = self.avoid_lossy_cb.isChecked()
        c.reencode_above_bitrate = self.reencode_cb.isChecked()
        c.compact_tags = self.compact_tags_cb.isChecked()
        c.max_sample_rate = self.rate_combo.currentData()
        c.max_bit_depth = self.depth_combo.currentData()
        c.supported_formats = [n for n in SOURCE_FORMATS if self.format_checks[n].isChecked()]
        p.ffmpeg = self.ffmpeg_edit.text().strip()
        p.delete_orphans = self.orphans_cb.isChecked()
        p.atomic_writes = self.atomic_cb.isChecked()
        p.workers = self.workers_spin.value()
        return p

    # ------------------------------------------------------------------ profile management

    def _refresh_profiles(self, select: str | None = None) -> None:
        self.profile_combo.clear()
        self.profile_combo.addItems(self.store.names())
        list_font = QFont(_FONTS["ui"])
        list_font.setPointSizeF(10.5)
        list_font.setWeight(QFont.Normal)  # explicit, or the combo's semibold shows through
        for i in range(self.profile_combo.count()):
            self.profile_combo.setItemData(i, list_font, Qt.FontRole)
        if select:
            self.profile_combo.setCurrentText(select)
        elif not self.store.names():
            self.profile_combo.setCurrentIndex(-1)

    def _load_profile(self, name: str) -> None:
        if not name:
            return
        try:
            self._apply_profile(self.store.load(name))
            self.settings.setValue("last_profile", name)
            self._flash(f"Loaded profile '{name}'")
        except Exception as exc:
            QMessageBox.critical(self, "Load failed", str(exc))

    def _new_profile(self) -> None:
        name, ok = QInputDialog.getText(self, "New profile", "Profile name:")
        if ok and name.strip():
            self._apply_profile(Profile(name=name.strip()))
            self._save_profile()
            self._show_page(0)

    def _save_profile(self) -> None:
        if not self.store.exists(getattr(self, "current_name", "")):
            return self._save_profile_as()
        self._store_profile(self._collect_profile())

    def _save_profile_as(self) -> None:
        name, ok = QInputDialog.getText(self, "Save profile as", "Profile name:", text=getattr(self, "current_name", ""))
        if ok and name.strip():
            p = self._collect_profile()
            p.name = name.strip()
            self._store_profile(p)

    def _store_profile(self, p: Profile) -> None:
        errors = p.validate(require_paths=False)
        if errors:
            QMessageBox.warning(self, "Invalid settings", "\n".join(errors))
            return
        try:
            path = self.store.save(p)
        except (OSError, ValueError) as exc:
            QMessageBox.critical(self, "Save failed", str(exc))
            return
        self.current_name = p.name
        self._refresh_profiles(select=p.name)
        self.settings.setValue("last_profile", p.name)
        self._flash(f"Saved profile '{p.name}' to {path}")

    def _delete_profile(self) -> None:
        name = self.profile_combo.currentText()
        if not name:
            return
        if QMessageBox.question(self, "Delete profile", f"Delete profile '{name}'?") == QMessageBox.Yes:
            self.store.delete(name)
            self._refresh_profiles()
            self._flash(f"Deleted profile '{name}'")

    def _import_profile(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Import profile", "", "Profiles (*.json)")
        if path:
            try:
                p = load_profile_file(path)
                self._apply_profile(p)
                self._store_profile(p)
            except Exception as exc:
                QMessageBox.critical(self, "Import failed", str(exc))

    def _export_profile(self) -> None:
        p = self._collect_profile()
        path, _ = QFileDialog.getSaveFileName(self, "Export profile", f"{p.name}.json", "Profiles (*.json)")
        if path:
            save_profile_file(p, path)
            self._flash(f"Exported to {path}")

    # ------------------------------------------------------------------ status line and meter

    def _set_status(self, big: str | None, small: str, tone: str | None = None) -> None:
        """``tone`` is None, "warn" or "error" (coloured by the stylesheet, so it follows the theme)."""
        if big is not None:
            self.space_big.setText(big)
        self.status.setText(small)
        self.status.setToolTip(small)
        self.status.setProperty("tone", tone or "")
        _repolish(self.status)

    def _flash(self, text: str) -> None:
        """A short-lived message in the status line, then back to the space check."""
        if self.worker is not None:
            return
        self._set_status(None, text)
        self._status_timer.start()

    def _space_text(self) -> tuple[str, str, str | None]:
        """(big figure, status line, tone) for the transport bar."""
        space = self._space
        if space is None:
            return "–", "Preview to see changes", None
        needed = space.needed_bytes
        free = space.free_bytes
        if needed < 0:
            big, small = format_size(-needed), "freed by this sync"
            if free is not None:
                small += f", {format_size(free - needed)} free after"
            return big, small, None
        big = format_size(needed)
        status = space.status
        if status == "ok":
            return big, f"to write, fits with {format_size(free - needed)} left", None
        if status == "tight":
            return big, "to write, may not fit", "warn"
        if status == "short":
            return big, f"to write, about {format_size(needed - free)} short", "error"
        return big, "to write, free space unknown", None

    def _refresh_space(self) -> None:
        """Show the space check (or the last run's result) in the transport bar."""
        if self.worker is not None:
            return
        self._status_timer.stop()
        if self._result is not None:
            self._set_status(*self._result)
        else:
            self._set_status(*self._space_text())
        space = self._space
        tip = ""
        if space is not None:
            tip = (
                space.summary()
                + f"\n\nData to write: {format_size(space.write_bytes)} (in whole {format_size(space.cluster)} "
                f"allocation units)\nFreed by replaced/deleted files: {format_size(space.freed_bytes)}\n"
                f"Temporary files during the sync: {format_size(space.headroom_bytes)}\n"
                f"Estimate uncertainty: ±{format_size(space.uncertainty_bytes)}"
            )
        for wdg in (self.space_big, self.meter):
            wdg.setToolTip(tip)
        self._update_meter()

    def _update_meter(self) -> None:
        if self._space is not None and self._space.free_bytes is not None:
            s = self._space
            self.meter.set_state(s.total_bytes, s.free_bytes, s.needed_bytes)
        elif self._disk is not None:
            self.meter.set_state(self._disk[1], self._disk[0], 0)
        else:
            self.meter.set_state(None, None, 0)
        desc = f"{self.space_big.text()} {self.status.text()}"
        self.meter.setAccessibleName("Storage on the player")
        self.meter.setAccessibleDescription(desc)

    def _update_sync_button(self) -> None:
        if self.worker is not None:
            return
        plan = self._last_plan
        n = 0
        if plan is not None and not self._plan_stale:
            n = sum(plan.count(k) for k in (ActionKind.COPY, ActionKind.CONVERT, ActionKind.DELETE))
        self.sync_btn.setText(f"Sync {n:,} file{'s' if n != 1 else ''}" if n else "Sync")

    def _sync_clicked(self) -> None:
        if self.worker is not None:
            self._cancel()
        else:
            self._start(dry_run=False)

    # ------------------------------------------------------------------ log

    def _log(self, text: str, level: int = logging.INFO) -> None:
        self.log_view.appendPlainText(text)
        if level >= logging.ERROR:
            self._errors += 1
            self.log_toggle.setChecked(True)
        elif level >= logging.WARNING:
            self._warnings.append(text.removeprefix("WARNING: "))
        self._update_log_summary()

    def _clear_log(self) -> None:
        self.log_view.clear()
        self._warnings = []
        self._errors = 0
        self._update_log_summary()

    def _update_log_summary(self) -> None:
        w, e = len(self._warnings), self._errors
        parts = []
        if e:
            parts.append(f"{e} error{'s' if e != 1 else ''}")
        if w:
            parts.append(f"{w} warning{'s' if w != 1 else ''}")
        if not parts:
            text = "No warnings" if self.log_view.blockCount() > 1 or self.log_view.toPlainText() else ""
        else:
            text = ", ".join(parts)
            if w and not e:
                text += f": {self._warnings[0]}"
        self.log_summary.setText(text)
        self.log_summary.setProperty("tone", "error" if e else "")
        _repolish(self.log_summary)

    def _set_log_expanded(self, expanded: bool) -> None:
        self.log_toggle.setText(("▾" if expanded else "▸") + "  Log")
        self.log_toggle.setAccessibleName("Hide log" if expanded else "Show log")
        self.log_view.setVisible(expanded)
        total = sum(self.plan_splitter.sizes()) or 600
        if expanded:
            self.plan_splitter.setSizes([max(total - 200, 200), 200])
        else:
            header = self.log_toggle.sizeHint().height()
            self.plan_splitter.setSizes([total - header, header])

    def _about(self) -> None:
        QMessageBox.about(
            self,
            "About DapSync",
            f"<h3>DapSync {__version__}</h3>"
            "<p>Synchronize and convert a music library to a digital audio player (DAP), "
            "SD card or any folder.</p>"
            "<p><b>Written by AI.</b> DapSync is a hobby project to find out what is possible "
            "when an application is developed entirely by AI. All of its code, tests, design and "
            "documentation were written by an AI coding assistant (Claude, using Claude Code). "
            "The person who publishes it decided what it should do and tested the results, "
            "but did not write the code and does not claim authorship of it.</p>"
            "<p>License: CC0 1.0 (public domain dedication). The downloadable apps include "
            "third-party software under its own licenses (Qt/PySide6: LGPL-3.0, mutagen: "
            "GPL-2.0-or-later, Python: PSF License); see the licenses folder of the app. "
            "ffmpeg is not included; DapSync can download it from its publisher on request.</p>",
        )

    # ------------------------------------------------------------------ running

    def _start(self, dry_run: bool, ignore_space: bool = False) -> None:
        profile = self._collect_profile()
        errors = profile.validate()
        if errors:
            QMessageBox.warning(self, "Cannot start", "\n".join(errors))
            return
        if (
            profile.conversion.mode != "copy"
            and not self._ffmpeg_offer_declined
            and download_source() is not None
            and not find_ffmpeg(profile.ffmpeg or None)
        ):
            reason = "ffmpeg was not found. Without it DapSync can copy files but not convert them."
            if not self._offer_ffmpeg_download(reason):
                self._ffmpeg_offer_declined = True  # ask once per session
        self.plan_tree.clear()
        self._clear_log()
        self._last_plan = None
        self._space = None
        self._result = None
        self._plan_snapshot = self._profile_key()
        self._running_dry = dry_run
        self.plan_heading.setText("Planning…")
        self.plan_nav_count.setText("")
        self.plan_stack.setCurrentIndex(1)
        self._show_page(self.PLAN_PAGE)
        self._update_meter()
        self._set_running(True)
        self._set_status("…", "Starting…")
        self.meter.set_progress(None, busy=True)

        self.thread = QThread(self)
        self.worker = SyncWorker(profile, dry_run, self.force_cb.isChecked(), self.mkdir_cb.isChecked(), ignore_space)
        self.worker.moveToThread(self.thread)
        self.thread.started.connect(self.worker.run)
        self.worker.event.connect(self._on_event)
        self.worker.planned.connect(self._on_planned)
        self.worker.finished.connect(self._on_finished)
        self.worker.out_of_space.connect(self._on_out_of_space)
        self.worker.finished.connect(self.thread.quit)
        self.thread.finished.connect(self.worker.deleteLater)
        self.thread.finished.connect(self.thread.deleteLater)
        self.thread.start()

    def _cancel(self) -> None:
        if self.worker:
            self.worker.cancel.set()
            self.status.setText("Cancelling…")
            self.sync_btn.setEnabled(False)

    def _set_running(self, running: bool) -> None:
        for w in (self.preview_btn, self.profile_combo, self.save_btn, self.more_btn, self.force_cb):
            w.setEnabled(not running)
        self.sync_btn.setEnabled(True)
        self.sync_btn.setProperty("primary", not running)
        self.sync_btn.setProperty("running", running)
        if running:
            self.sync_btn.setText("Cancel")
            self.sync_btn.setToolTip("Stop after the files in progress")
        else:
            self.sync_btn.setToolTip("")
        _repolish(self.sync_btn)

    def _on_event(self, ev: Event) -> None:
        if ev.kind == "phase":
            self.status.setText(ev.message + "…")
            self.meter.set_progress(None, busy=True)
        elif ev.kind == "progress":
            self.meter.set_progress(ev.current / max(ev.total, 1))
            label = ev.message.split(None, 1)[-1] if ev.action else ev.message
            self.status.setText(f"{ev.current}/{ev.total}  {label}")
            if ev.action is not None:
                self._log(f"[{ev.current}/{ev.total}] {ev.message}")
        elif ev.kind == "log":
            prefix = {logging.WARNING: "WARNING: ", logging.ERROR: "ERROR: "}.get(ev.level, "")
            self._log(prefix + ev.message, ev.level)

    def _on_planned(self, plan: Plan) -> None:
        self._last_plan = plan
        self._space = plan.space
        self._plan_stale = False
        now = datetime.now().strftime("%H:%M")
        self.plan_heading.setText(
            f"Preview from {now}, nothing written yet" if self._running_dry else f"Syncing, planned at {now}"
        )
        self._populate_plan(plan)
        self._update_breakdown()
        self.space_big.setText(self._space_text()[0])
        self._update_meter()

    def _populate_plan(self, plan: Plan | None) -> None:
        """Add every action once; filtering then only hides/shows rows."""
        self.plan_tree.clear()
        actions = plan.actions if plan else []
        for kind, cb in self.kind_filters.items():
            cb.setText(f"{kind.value.capitalize()}  {sum(1 for a in actions if a.kind is kind):,}")
        semibold = QFont(self.plan_tree.font())
        semibold.setWeight(QFont.DemiBold)
        muted = QColor(T["MUTED"])
        items = []
        for a in actions:
            color = QColor(KIND_COLORS[a.kind])
            item = QTreeWidgetItem(
                [a.kind.value.capitalize(), a.target_rel.replace("/", " / "), self._size_text(a), a.reason, a.source_rel]
            )
            item.setData(0, Qt.UserRole, a.kind.value)
            item.setData(1, Qt.UserRole + 1, a.target_rel)
            item.setIcon(0, _dot_icon(KIND_COLORS[a.kind]))
            item.setForeground(0, color)
            item.setFont(0, semibold)
            item.setTextAlignment(2, Qt.AlignRight | Qt.AlignVCenter)
            item.setForeground(3, muted)
            if a.kind is ActionKind.DELETE:
                item.setForeground(1, muted)
            if a.source_rel:
                desc = a.describe_source()
                tip = f"{a.target_rel}\nSource: {a.source_rel}" + (f" ({desc})" if desc else "")
                for col in (1, 3):
                    item.setToolTip(col, tip)
            items.append(item)
        self.plan_tree.addTopLevelItems(items)
        n = sum(1 for a in actions if a.kind is not ActionKind.SKIP)
        self.plan_nav_count.setText(f"{n:,}" if plan else "")
        self._apply_plan_filter()

    @staticmethod
    def _size_text(a) -> str:
        if a.kind is ActionKind.DELETE:
            return format_size(-a.existing_size).replace("-", "−") if a.existing_size else ""
        if not a.target_rel:  # filtered out, nothing written
            return ""
        if a.kind is ActionKind.SKIP:
            return format_size(a.existing_size) if a.existing_size is not None else ""
        return ("~" if a.kind is ActionKind.CONVERT else "") + format_size(a.est_size)

    def _apply_plan_filter(self) -> None:
        kinds = {k.value for k, cb in self.kind_filters.items() if cb.isChecked()}
        needle = self.plan_filter_edit.text().strip().casefold()
        total = self.plan_tree.topLevelItemCount()
        shown = 0
        self.plan_tree.setUpdatesEnabled(False)
        for i in range(total):
            item = self.plan_tree.topLevelItem(i)
            texts = (item.data(1, Qt.UserRole + 1) or "", item.text(3), item.text(4))
            visible = item.data(0, Qt.UserRole) in kinds and (not needle or any(needle in t.casefold() for t in texts))
            item.setHidden(not visible)
            shown += visible
        self.plan_tree.setUpdatesEnabled(True)
        self.plan_count_label.setText(f"{shown:,} of {total:,}" if total else "")

    def _plan_header_menu(self, pos) -> None:
        menu = QMenu(self)
        act = menu.addAction("Show source column")
        act.setCheckable(True)
        act.setChecked(not self.plan_tree.isColumnHidden(4))
        act.toggled.connect(lambda on: self.plan_tree.setColumnHidden(4, not on))
        menu.exec(self.plan_tree.header().mapToGlobal(pos))

    def _update_breakdown(self) -> None:
        _clear_layout(self.breakdown_grid)
        plan = self._last_plan
        if plan is None:
            self.breakdown_hint.setText("Preview to see how each kind of file is handled.")
            self.breakdown_host.hide()
            return
        rows = library_breakdown(plan)
        tracks = sum(r[3] for r in rows)
        source = _short_path(str(plan.source_root))
        hint = f"From the last preview of {source} ({tracks:,} track{'s' if tracks != 1 else ''})."
        if self._plan_stale:
            hint += " Settings changed since then: preview again to update."
        self.breakdown_hint.setText(hint)
        for i, (exts, outcome, kind, count) in enumerate(rows):
            a = QLabel(exts)
            a.setFont(_mono_font())
            self.breakdown_grid.addWidget(a, i, 0)
            b = QLabel(outcome)
            b.setProperty("kind", kind.value)
            self.breakdown_grid.addWidget(b, i, 1)
            c = _label(f"{count:,}", "muted")
            c.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            self.breakdown_grid.addWidget(c, i, 2)
        self.breakdown_grid.setColumnStretch(3, 1)
        self.breakdown_host.setEnabled(not self._plan_stale)
        self.breakdown_host.show()

    def _on_out_of_space(self, message: str) -> None:
        self._result = ("Not enough space", "on the player for this sync", "error")
        self.plan_heading.setText("Stopped before writing anything: the plan does not fit on the player")
        self._log(f"ERROR: {message}", logging.ERROR)
        # Run after the worker has finished and the UI is idle again.
        QTimer.singleShot(0, lambda: self._ask_sync_anyway(message))

    def _ask_sync_anyway(self, message: str) -> None:
        answer = QMessageBox.warning(
            self,
            "Not enough space",
            message.replace(" · ", "\n") + "\n\nThe size is an estimate. Sync anyway? "
            "Files that do not fit will fail once the device is full.",
            QMessageBox.Yes | QMessageBox.Cancel,
            QMessageBox.Cancel,
        )
        if answer == QMessageBox.Yes:
            self._start(dry_run=False, ignore_space=True)

    def _on_finished(self, result: SyncResult | None, error: str) -> None:
        dry = self._running_dry
        self.worker = None
        self.thread = None
        self._set_running(False)
        self.meter.set_progress(None)
        now = datetime.now().strftime("%H:%M")
        if error:
            self._result = ("Failed", error, "error")
            self.plan_heading.setText(f"Sync failed at {now}. See the log for details.")
            self._log(f"ERROR: {error}", logging.ERROR)
            QMessageBox.critical(self, "Sync failed", error)
        elif result:
            self._log(result.summary())
            for src, err in result.errors:
                self._log(f"failed: {src}: {err}", logging.ERROR)
            if not dry:
                self._result = ("Cancelled" if result.cancelled else "Done", result.summary(),
                                "error" if result.failed else None)
                self.plan_heading.setText(f"Sync cancelled at {now}" if result.cancelled else f"Synced at {now}")
                self._space = None  # the device changed; show its new state
                self._plan_stale = True
                self._update_breakdown()
                self._probe_target()
            elif result.cancelled:
                self._result = ("Cancelled", result.summary(), None)
        self._update_sync_button()
        self._refresh_space()

    def closeEvent(self, event) -> None:  # noqa: N802
        if self.worker is not None:
            if QMessageBox.question(self, "Sync running", "A sync is running. Cancel it and quit?") != QMessageBox.Yes:
                event.ignore()
                return
            self.worker.cancel.set()
            if self.thread:
                self.thread.quit()
                self.thread.wait(10000)
        super().closeEvent(event)


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    logging.basicConfig(level=logging.WARNING)
    app = QApplication.instance() or QApplication([sys.argv[0]])
    app.setApplicationName("DapSync")
    # Lets Wayland desktops match the window to its .desktop file (and icon).
    app.setDesktopFileName(os.environ.get("FLATPAK_ID") or "dapsync")
    window = MainWindow(ProfileStore(), argv[0] if argv else None)
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
