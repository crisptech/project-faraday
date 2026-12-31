"""
Design tokens and the application stylesheet.

Widgets opt into styles with dynamic properties rather than hard-coded
colours, e.g. ``button.setProperty("variant", "primary")`` or
``label.setProperty("role", "muted")``. Call :func:`apply_theme` again after
any settings change; it rebuilds the stylesheet and palette and emits
``theme_changed`` so painters (icons, delegates) can refresh.
"""

import os
import string
import sys
import weakref
from dataclasses import dataclass
from typing import Callable, Dict, Optional, Tuple

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontDatabase, QGuiApplication, QPalette
from PySide6.QtWidgets import QApplication, QWidget

from .. import themes
from .design.tokens import FONT_FAMILIES, MONO_FAMILIES, RADIUS, SPACE, TYPE  # noqa: F401  (views read them here)

ACCENTS = (
    ("Copper", "#DE8F5F"),
    ("Verdigris", "#5FAE9A"),
    ("Faraday blue", "#4F7CFF"),
    ("Sky", "#66C0F4"),
    ("Mint", "#4ADE80"),
    ("Lime", "#9FD12A"),
    ("Sunset", "#FB923C"),
    ("Rose", "#F43F5E"),
    ("Violet", "#8B5CF6"),
    ("Gold", "#D4A72C"),
)

# Letter tiles: (background, letter) pairs, picked by the item's title.
_AVATARS = {
    "copper-dark": (("#4A3020", "#F0B48F"), ("#1F3B36", "#93D0BD"), ("#2A3442", "#A9C0DC"),
                    ("#423718", "#E6CB7B"), ("#40283A", "#DDA9CC"), ("#303A22", "#BBCD94")),
    "copper-light": (("#F3D9C8", "#8A4320"), ("#D3E8E1", "#235B50"), ("#DAE3EF", "#36506F"),
                     ("#F0E3BC", "#6D5000"), ("#EFD9E8", "#7A3A66"), ("#E0E8CF", "#4A5E22")),
}
_AVATAR_HUES = ("#D9824F", "#4FA48F", "#6F8FBA", "#C9A23A", "#B56A9C", "#8BA34E")


@dataclass(frozen=True)
class Palette:
    dark: bool
    bg: str
    side: str
    surface: str
    surface_alt: str
    hover: str
    border: str
    text: str
    text_muted: str
    accent: str
    accent_text: str      # the accent, adjusted if needed so text in it is readable
    on_accent: str
    accent_soft: str
    danger: str
    warning: str
    success: str
    field_border: str     # outline of inputs, 3:1 against the page so it can be seen
    avatars: Tuple[Tuple[str, str], ...] = ()

    def avatar(self, title: str) -> Tuple[str, str]:
        return self.avatars[sum(map(ord, title or "?")) % len(self.avatars)]


def _mix(a: str, b: str, t: float) -> str:
    ca, cb = QColor(a), QColor(b)
    return QColor(
        round(ca.red() + (cb.red() - ca.red()) * t),
        round(ca.green() + (cb.green() - ca.green()) * t),
        round(ca.blue() + (cb.blue() - ca.blue()) * t),
    ).name()


def _luminance(hex_color: str) -> float:
    c = QColor(hex_color)
    r, g, b = (v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in (c.redF(), c.greenF(), c.blueF()))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a: str, b: str) -> float:
    """WCAG contrast ratio between two colours, 1 to 21."""
    la, lb = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def readable(color: str, *backgrounds: str, target: float = 4.5) -> str:
    """``color``, moved towards white or black just far enough to read on every background."""
    if min(contrast(color, b) for b in backgrounds) >= target:
        return color
    best = color
    end = max(("#FFFFFF", "#000000"), key=lambda e: min(contrast(e, b) for b in backgrounds))
    for step in range(1, 21):
        best = _mix(color, end, step / 20)
        if min(contrast(best, b) for b in backgrounds) >= target:
            break
    return best


def _on_color(hex_color: str) -> str:
    """Text for a filled accent button: soft black or white, or pure black for in-between colours."""
    best = max(("#14110E", "#FFFFFF"), key=lambda c: contrast(c, hex_color))
    return best if contrast(best, hex_color) >= 4.5 else "#000000"


def resolve_theme_id(mode: str) -> str:
    """The concrete theme for a setting value; ``system`` follows Windows light/dark."""
    if mode == themes.SYSTEM:
        try:
            scheme = QGuiApplication.styleHints().colorScheme()
        except Exception:
            scheme = Qt.ColorScheme.Dark
        return themes.DEFAULT_LIGHT if scheme == Qt.ColorScheme.Light else themes.DEFAULT_DARK
    return mode if mode in themes.THEMES else themes.DEFAULT_DARK


def build_palette(mode: str, accent: str = "", overrides: Optional[Dict[str, str]] = None) -> Palette:
    theme_id = resolve_theme_id(mode)
    c = themes.colors(theme_id, overrides)
    dark = themes.is_dark(theme_id)
    if accent and QColor(accent).isValid() and QColor(accent).name() != QColor(c["accent"]).name():
        c = {k: v for k, v in c.items() if k not in ("on_accent", "accent_soft")}
        c["accent"] = QColor(accent).name()
    bg, surface, text, accent = c["bg"], c["surface"], c["text"], c["accent"]
    soft = c.get("accent_soft") or _mix(surface, accent, 0.20 if dark else 0.14)
    alt = c.get("surface_alt") or _mix(surface, text, 0.06 if dark else 0.04)
    side = c.get("side") or (_mix(bg, "#000000", 0.18) if dark else _mix(bg, text, 0.03))
    hover = c.get("hover") or _mix(surface, text, 0.11 if dark else 0.08)
    status = lambda color: readable(color, bg, surface, alt, hover, soft)  # noqa: E731
    avatars = _AVATARS.get(theme_id)
    if avatars is None:
        tiles = [_mix(surface, hue, 0.30 if dark else 0.24) for hue in _AVATAR_HUES]
        avatars = tuple((tile, readable(_mix(hue, "#FFFFFF" if dark else "#000000", 0.35), tile))
                        for tile, hue in zip(tiles, _AVATAR_HUES))
    return Palette(
        dark=dark, bg=bg, side=side, surface=surface, surface_alt=alt,
        hover=hover,
        border=c["border"], text=text, text_muted=readable(c["muted"], bg, side, surface, alt, hover, soft),
        accent=accent, accent_text=readable(accent, bg, surface, alt, hover, soft),
        on_accent=c.get("on_accent") or _on_color(accent), accent_soft=soft,
        danger=status(c["danger"]), warning=status(c.get("warning") or ("#E2B453" if dark else "#855C00")),
        success=status(c.get("success") or ("#6CC09A" if dark else "#1F7A53")),
        field_border=readable(c["border"], bg, surface, target=3.0),
        avatars=avatars,
    )


DARK = build_palette(themes.DEFAULT_DARK)
LIGHT = build_palette(themes.DEFAULT_LIGHT)


_QSS = string.Template("""
* { outline: 0; }
QWidget { color: $text; font-size: ${fs}px; }
QMainWindow, QDialog, #Shell, #UnlockView, QStackedWidget#Pages > QWidget { background: $bg; }
QToolTip { background: $surface_alt; color: $text; border: 1px solid $border; padding: 4px 8px; }

/* Text roles */
QLabel[role="display"] { font-size: ${fs_display}px; font-weight: 600; }
QLabel[role="title"] { font-size: ${fs_title}px; font-weight: 600; }
QLabel[role="page"] { font-size: ${fs_page}px; font-weight: 600; }
QLabel[role="heading"] { font-size: ${fs_heading}px; font-weight: 600; }
QLabel[role="value"] { font-size: ${fs_value}px; }
QLabel[role="strong"] { font-size: ${fs_value}px; font-weight: 600; }
QLabel[role="muted"], QLabel[role="overline"] { color: $text_muted; }
QLabel[role="small"] { color: $text_muted; font-size: ${fs_small}px; }
QLabel[role="error"] { color: $danger; }
QLabel[role="warning"] { color: $warning; }
QLabel[role="success"] { color: $success; }
QLabel[role="mono"], QLabel[role="secret"] { font-family: $mono; font-size: ${fs_value}px; }
QLabel[role="code"] { font-family: $mono; font-size: ${fs_code}px; font-weight: 500; color: $accent_text; }
QLineEdit[mono="true"], QPlainTextEdit[mono="true"] { font-family: $mono; }
QLabel[role="kbd"] { font-family: $mono; font-size: ${fs_tiny}px; color: $text_muted; border: 1px solid $border; border-radius: ${r_chip}px; padding: 1px 5px; }
QLabel[chip="true"] { font-size: ${fs_tiny}px; font-weight: 500; color: $text_muted; background: $surface_alt; border-radius: ${r_chip}px; padding: 2px 7px; }
QLabel[chip="tag"] { font-size: ${fs_tiny}px; font-weight: 500; color: $accent_text; background: $accent_soft; border-radius: ${r_chip}px; padding: 2px 7px; }

/* Surfaces */
QFrame[card="true"] { background: $surface; border: 1px solid $border; border-radius: ${r_md}px; }
QFrame[card="soft"] { background: $surface_alt; border: none; border-radius: ${r_md}px; }
QFrame[card="flat"] { background: transparent; border: none; }
QFrame[banner="info"] { background: $accent_soft; border-radius: ${r_row}px; }
QFrame[banner="warning"] { background: ${warning_soft}; border-radius: ${r_row}px; }
QFrame[banner="danger"] { background: ${danger_soft}; border-radius: ${r_row}px; }
QFrame#Sidebar { background: $side; border: none; border-right: 1px solid $border; }
QFrame#TitleBar { background: $side; border: none; border-bottom: 1px solid $border; }
QFrame#TitleBar[locked="true"] { background: transparent; border-bottom: 1px solid transparent; }
QFrame#ListPane { background: $bg; border: none; border-right: 1px solid $border; }
QFrame[divider="true"] { background: $border; max-height: 1px; min-height: 1px; border: none; }
QFrame#QuickAccess { background: $bg; border: 1px solid $border; border-radius: ${r_lg}px; }

/* Buttons */
QPushButton, QToolButton {
    background: $surface_alt; border: 1px solid $border; border-radius: ${r_sm}px;
    padding: 0 12px; min-height: 30px; color: $text; font-weight: 500;
}
QPushButton:hover, QToolButton:hover { background: $hover; border-color: $text_muted; }
QPushButton:pressed, QToolButton:pressed { background: $border; }
QPushButton:disabled, QToolButton:disabled { color: $text_muted; background: $surface; border-color: $border; }
QPushButton:focus, QToolButton:focus { border: 1px solid $accent; }
QPushButton[variant="primary"] { background: $accent; color: $on_accent; border: 1px solid $accent; font-weight: 600; }
QPushButton[variant="primary"]:hover { background: $accent_hover; border-color: $accent_hover; }
QPushButton[variant="primary"]:focus { border: 1px solid $text; }
QPushButton[variant="primary"]:disabled { background: $accent_soft; color: $text_muted; border-color: $accent_soft; }
QPushButton[variant="danger"] { background: transparent; color: $danger; border: 1px solid $danger; }
QPushButton[variant="danger"]:hover { background: ${danger_soft}; }
QPushButton[variant="danger"]:focus { background: ${danger_soft}; border: 1px solid $text; }
QPushButton[variant="ghost"], QToolButton[variant="ghost"] { background: transparent; border: 1px solid transparent; }
QPushButton[variant="ghost"]:hover, QToolButton[variant="ghost"]:hover { background: $hover; }
QPushButton[variant="ghost"]:focus, QToolButton[variant="ghost"]:focus { border: 1px solid $accent; }
QPushButton[variant="link"] { background: transparent; border: 1px solid transparent; color: $accent_text; padding: 0 2px; min-height: 26px; text-align: left; }
QPushButton[variant="link"]:hover { text-decoration: underline; }
QPushButton[variant="link"]:focus { border: 1px solid $accent; }
QPushButton[variant="choice"] { text-align: left; padding: 7px 12px; }
QPushButton[variant="quick"] { background: transparent; border: 1px solid transparent; color: $accent_text; padding: 0 5px; min-height: 26px; font-size: ${fs_small}px; }
QPushButton[variant="quick"]:hover { background: $accent_soft; }
QPushButton[variant="quick"]:focus { border: 1px solid $accent; }
QPushButton[variant="row"] { background: transparent; border: 1px solid transparent; text-align: left; border-radius: ${r_md}px; padding: 0 16px; min-height: 46px; }
QPushButton[variant="row"]:hover { background: $hover; }
QPushButton[variant="row"]:focus { border: 1px solid $accent; }
QToolButton[variant="icon"] { background: transparent; border: 1px solid transparent; padding: 0; border-radius: ${r_sm}px;
    min-width: 30px; max-width: 30px; min-height: 30px; max-height: 30px; }
QToolButton[variant="icon"]:hover { background: $hover; }
QToolButton[variant="icon"]:focus { border: 1px solid $accent; }
QToolButton[variant="icon"]:checked { background: $accent_soft; }
QToolButton::menu-indicator, QPushButton::menu-indicator { image: none; width: 0; }
QPushButton#Search { background: $bg; color: $text_muted; font-weight: 400; text-align: left; min-height: 28px; max-height: 28px; padding: 0 10px; }
QPushButton#Search:hover { border-color: $text_muted; }
QPushButton#VaultName { background: transparent; border: 1px solid transparent; font-weight: 600; padding: 0 6px; min-height: 28px; }
QPushButton#VaultName:hover { background: $hover; }
QPushButton#VaultName:focus { border: 1px solid $accent; }

/* Inputs */
QLineEdit, QPlainTextEdit, QTextEdit, QSpinBox, QComboBox {
    background: $surface; border: 1px solid $field_border; border-radius: ${r_sm}px;
    padding: 6px 10px; selection-background-color: $accent; selection-color: $on_accent;
}
QLineEdit:hover, QPlainTextEdit:hover, QSpinBox:hover, QComboBox:hover { border-color: $text_muted; }
QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus, QSpinBox:focus, QComboBox:focus { border: 1px solid $accent; }
QLineEdit[invalid="true"], QPlainTextEdit[invalid="true"] { border: 1px solid $danger; }
QLineEdit:read-only { background: $surface_alt; }
QLineEdit:disabled, QSpinBox:disabled, QComboBox:disabled { color: $text_muted; border-color: $border; }
QLineEdit QToolButton { background: transparent; border: none; padding: 0; min-height: 0; }
QLineEdit[scale="large"] { padding: 0 44px 0 14px; min-height: 42px; font-size: ${fs_heading}px; border-radius: ${r_row}px; }
QPushButton[scale="large"] { min-height: 40px; font-size: ${fs_value}px; border-radius: ${r_row}px; }
QLineEdit#SearchBox { background: transparent; border: none; border-radius: 0; padding: 12px 4px; font-size: ${fs_query}px; }
QComboBox::drop-down { border: none; width: 24px; }
QComboBox::down-arrow { image: url($down_icon); width: 12px; height: 12px; }
QComboBox QAbstractItemView { background: $surface; border: 1px solid $border; selection-background-color: $accent_soft; selection-color: $text; padding: 4px; }
QCheckBox, QRadioButton { spacing: 10px; }
QCheckBox::indicator, QRadioButton::indicator { width: 16px; height: 16px; }
QCheckBox::indicator { border: 1px solid $text_muted; border-radius: 4px; background: $surface; }
QCheckBox::indicator:checked { background: $accent; border-color: $accent; image: url($check_icon); }
QCheckBox:focus, QRadioButton:focus { color: $accent_text; }
QCheckBox:disabled, QRadioButton:disabled { color: $text_muted; }
QCheckBox::indicator:disabled { border-color: $border; }
QCheckBox::indicator:checked:disabled { background: $text_muted; border-color: $text_muted; }
QRadioButton::indicator { border: 1px solid $text_muted; border-radius: 9px; background: $surface; }
QRadioButton::indicator:checked { background: $surface; border: 5px solid $accent; border-radius: 9px; width: 8px; height: 8px; }
QSlider::groove:horizontal { height: 4px; background: $border; border-radius: 2px; }
QSlider::sub-page:horizontal { background: $accent; border-radius: 2px; }
QSlider::handle:horizontal { background: $accent; width: 16px; height: 16px; margin: -6px 0; border-radius: 8px; }
QSlider::handle:horizontal:focus { background: $text; }
QProgressBar { background: $surface_alt; border: none; border-radius: 2px; max-height: 4px; min-height: 4px; text-align: center; }
QProgressBar::chunk { border-radius: 2px; background: $accent; }

/* Lists and tables */
QListView, QListWidget, QTableView, QTableWidget, QTreeView {
    background: $surface; border: 1px solid $border; border-radius: ${r_md}px; padding: 4px;
    alternate-background-color: $surface_alt;
}
QListView[bare="true"], QListWidget[bare="true"] { background: transparent; border: none; padding: 0; }
QListView::item, QListWidget::item { border-radius: ${r_sm}px; padding: 6px; }
QListView::item:hover, QListWidget::item:hover { background: $hover; }
QListView::item:selected, QListWidget::item:selected { background: $accent_soft; color: $text; }
QHeaderView::section { background: $surface; color: $text_muted; border: none; border-bottom: 1px solid $border; padding: 6px 8px; font-weight: 600; }
QTableView { gridline-color: transparent; selection-background-color: $accent_soft; selection-color: $text; }

QScrollArea { background: transparent; border: none; }
QScrollArea > QWidget > QWidget { background: transparent; }
QAbstractScrollArea::corner { background: transparent; border: none; }
QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; }
QScrollBar::handle:vertical { background: $border; border-radius: 3px; min-height: 30px; }
QScrollBar::handle:vertical:hover { background: $text_muted; }
QScrollBar:horizontal { background: transparent; height: 10px; margin: 2px; }
QScrollBar::handle:horizontal { background: $border; border-radius: 3px; min-width: 30px; }
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page { background: none; border: none; width: 0; height: 0; }
QSplitter::handle { background: transparent; width: 1px; }
QMenu { background: $surface; border: 1px solid $border; padding: 4px; }
QMenu::item { padding: 7px 24px 7px 12px; border-radius: ${r_sm}px; }
QMenu::item:selected { background: $accent_soft; }
QMenu::item:disabled { color: $text_muted; }
QMenu::separator { height: 1px; background: $border; margin: 4px 8px; }
QMenu::icon { padding-left: 8px; }

/* Toast */
QFrame#Toast { background: $toast_bg; border-radius: ${r_row}px; border: 1px solid $border; }
QFrame#Toast QLabel { color: $toast_text; }
""")


class _ThemeBus(QObject):
    theme_changed = Signal()


bus = _ThemeBus()
_followers: "weakref.WeakKeyDictionary[QWidget, Callable]" = weakref.WeakKeyDictionary()


def follow(widget: QWidget, restyle: Callable[[QWidget], None]) -> None:
    """Call ``restyle(widget)`` after every theme change for as long as the widget exists.

    The widget is held weakly, so ``restyle`` must use its argument rather than capture the widget.
    """
    _followers[widget] = restyle


def _restyle_followers() -> None:
    from shiboken6 import isValid
    for widget, restyle in list(_followers.items()):
        if isValid(widget):
            restyle(widget)


bus.theme_changed.connect(_restyle_followers)
_current: Palette = DARK
_font_scale: float = 1.0
_applied: Optional[tuple] = None


def current() -> Palette:
    return _current


def font_px(base: float = 13.0) -> int:
    return round(base * _font_scale)


def list_row() -> int:
    """Height of an item in a list: two lines of text and a gap, so it grows with the text size."""
    return round(18 + 38 * _font_scale)


def _mono_family() -> str:
    """One name, not a list: for a list Qt first goes through every installed font, which takes about 0.2 s at each start.

    Characters the font lacks still show, Qt looks for those by itself.
    """
    available = set(QFontDatabase.families())
    return next((f'"{family}"' for family in MONO_FAMILIES if family in available), "monospace")


def stylesheet(p: Palette, font_scale: float = 1.0, check_icon: str = "", down_icon: str = "") -> str:
    return _QSS.substitute(
        **{k: v for k, v in p.__dict__.items() if isinstance(v, str)},
        **{f"fs_{name}": round(px * font_scale) for name, px in TYPE.items()},
        **{f"r_{name}": px for name, px in RADIUS.items()},
        fs=round(TYPE["base"] * font_scale), fs_query=round(17 * font_scale),
        mono=_mono_family(),
        accent_hover=_mix(p.accent, "#FFFFFF" if p.dark else "#000000", 0.12),
        warning_soft=_mix(p.surface, p.warning, 0.16),
        danger_soft=_mix(p.surface, p.danger, 0.14),
        toast_bg=p.text if not p.dark else p.surface_alt,
        toast_text=p.bg if not p.dark else p.text,
        check_icon=check_icon, down_icon=down_icon,
    )


def apply_theme(app: QApplication, mode: str = "system", accent: str = "", font_scale: float = 1.0,
                overrides: Optional[Dict[str, str]] = None) -> Palette:
    global _current, _font_scale, _applied
    palette = build_palette(mode, accent, overrides)
    if _applied == (palette, font_scale, id(app)):
        return _current  # restyling every widget is slow, and settings are saved far more often than themes change
    _applied = (palette, font_scale, id(app))
    _font_scale = font_scale
    _current = palette
    from . import icons
    icons.clear_cache()
    check_icon = icons.icon_file("check", _current.on_accent)
    down_icon = icons.icon_file("chevron-down", _current.text_muted)
    if app.style().name() != "fusion":
        app.setStyle("Fusion")
    load_fonts()
    pal = QPalette()
    for role, color in (
        (QPalette.Window, _current.bg), (QPalette.WindowText, _current.text),
        (QPalette.Base, _current.surface), (QPalette.AlternateBase, _current.surface_alt),
        (QPalette.Text, _current.text), (QPalette.Button, _current.surface_alt),
        (QPalette.ButtonText, _current.text), (QPalette.Highlight, _current.accent),
        (QPalette.HighlightedText, _current.on_accent), (QPalette.ToolTipBase, _current.surface_alt),
        (QPalette.ToolTipText, _current.text), (QPalette.PlaceholderText, _current.text_muted),
        (QPalette.Link, _current.accent),
    ):
        pal.setColor(role, QColor(color))
    app.setPalette(pal)
    font = QFont(ui_font_family(app))
    font.setPixelSize(font_px(13))
    app.setFont(font)
    app.setStyleSheet(stylesheet(_current, font_scale, check_icon.replace("\\", "/"), down_icon.replace("\\", "/")))
    for w in app.topLevelWidgets():
        set_dark_title_bar(w, _current.dark)
    bus.theme_changed.emit()
    return _current


_fonts_loaded = False


def load_fonts() -> None:
    """Register the bundled IBM Plex fonts with Qt (for this process only)."""
    global _fonts_loaded
    if _fonts_loaded:
        return
    _fonts_loaded = True
    folder = os.path.join(os.path.dirname(__file__), "resources", "fonts")
    if os.path.isdir(folder):
        for name in sorted(os.listdir(folder)):
            if name.lower().endswith(".ttf"):
                QFontDatabase.addApplicationFont(os.path.join(folder, name))


def ui_font_family(app: QApplication) -> str:
    """IBM Plex Sans, then Windows' own Segoe UI fonts, else the platform default."""
    available = set(QFontDatabase.families())
    return next((family for family in FONT_FAMILIES if family in available), app.font().family())


def set_dark_title_bar(widget: QWidget, dark: bool) -> None:
    """Match the native Windows title bar to the theme (no-op elsewhere)."""
    if sys.platform != "win32" or not widget.isWindow():
        return
    try:
        import ctypes
        value = ctypes.c_int(1 if dark else 0)
        hwnd = int(widget.winId())
        for attribute in (20, 19):  # DWMWA_USE_IMMERSIVE_DARK_MODE (new, old builds)
            if ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attribute, ctypes.byref(value), ctypes.sizeof(value)) == 0:
                break
    except Exception:
        pass


def repolish(widget: QWidget) -> None:
    """Re-apply the stylesheet after changing a dynamic property."""
    widget.style().unpolish(widget)
    widget.style().polish(widget)
    widget.update()
