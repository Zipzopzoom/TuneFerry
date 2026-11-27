"""Colours, fonts and the stylesheet: one light and one dark theme, the same on every platform."""

from __future__ import annotations

from importlib.resources import files

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QIcon, QPainter, QPalette, QPixmap
from PySide6.QtWidgets import QApplication

from ..sync import ActionKind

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
T: dict[str, str] = dict(THEMES["light"])
KIND_COLORS: dict[ActionKind, str] = {}


def _set_tokens(name: str) -> None:
    # Updated in place: other modules hold references to these dicts.
    T.clear()
    T.update(THEMES[name])
    KIND_COLORS.clear()
    KIND_COLORS.update(
        {
            ActionKind.CONVERT: T["CONVERT"],
            ActionKind.COPY: T["COPY"],
            ActionKind.DELETE: T["RED"],
            ActionKind.SKIP: T["SKIP"],
        }
    )


_set_tokens("light")

FONTS = {"ui": "", "mono": ""}

def _resource(name: str) -> str:
    return str(files("tuneferry") / "resources" / name).replace("\\", "/")


def mono_font(point_size: float = 9.5) -> QFont:
    f = QFont(FONTS["mono"] or QFontDatabase.systemFont(QFontDatabase.FixedFont).family())
    f.setPointSizeF(point_size)
    return f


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


def _remember_system_palette(app: QApplication) -> None:
    """Note whether the desktop's palette is dark, before TuneFerry replaces it."""
    global _SYSTEM_PALETTE_DARK
    if _SYSTEM_PALETTE_DARK is None:
        _SYSTEM_PALETTE_DARK = app.palette().color(QPalette.Window).lightness() < 128


def system_prefers_dark(app: QApplication) -> bool:
    """The desktop's colour scheme (Qt 6.5+), else a guess from the palette Qt started with."""
    try:
        scheme = app.styleHints().colorScheme()
        if scheme == Qt.ColorScheme.Dark:
            return True
        if scheme == Qt.ColorScheme.Light:
            return False
    except AttributeError:  # pragma: no cover - Qt < 6.5
        pass
    _remember_system_palette(app)
    return bool(_SYSTEM_PALETTE_DARK)


def apply_theme(app: QApplication, mode: str = "system") -> str:
    """Fusion + an explicit palette + the TuneFerry stylesheet, the same on every platform.

    ``mode`` is "system", "light" or "dark"; returns the theme actually applied.
    """
    _remember_system_palette(app)
    name = mode if mode in THEMES else ("dark" if system_prefers_dark(app) else "light")
    _set_tokens(name)
    app.setStyle("Fusion")
    if not FONTS["ui"]:
        families = set(QFontDatabase.families())
        FONTS["ui"] = "Adwaita Sans" if "Adwaita Sans" in families else QFontDatabase.systemFont(QFontDatabase.GeneralFont).family()
        FONTS["mono"] = "Adwaita Mono" if "Adwaita Mono" in families else QFontDatabase.systemFont(QFontDatabase.FixedFont).family()
        font = QFont(FONTS["ui"])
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


_DOT_ICONS: dict[str, QIcon] = {}


def dot_icon(color: str) -> QIcon:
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


