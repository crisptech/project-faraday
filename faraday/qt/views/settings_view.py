"""
Settings: security, appearance, behaviour and backup retention. Every change
is saved at once through ``ctx.save_settings()``, which also applies it
app-wide. ``on_show`` re-reads the settings without saving anything.
"""

import sys
from typing import Iterable, Tuple

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QKeySequence, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QAbstractButton, QButtonGroup, QCheckBox, QComboBox, QDialog, QHBoxLayout,
    QKeySequenceEdit, QPushButton, QSlider, QSpinBox, QVBoxLayout, QWidget,
)

from ... import pin as pin_store
from ... import quick_unlock, themes
from ...secure_desktop import ENTERED
from .. import theme
from ..context import Page, page_layout
from ..design.components import FlowLayout, Swatch, page_header
from ..services import hotkey, secure_entry
from ..services.guard import CRITICAL
from ..services.workers import run_async
from ..widgets.common import Card, IconLabel, alive, button, divider, label
from ..widgets.dialogs import SetPinDialog, message
from .change_password import ChangePasswordDialog

AUTO_LOCK = ((1, "1 minute"), (2, "2 minutes"), (5, "5 minutes"), (10, "10 minutes"),
             (15, "15 minutes"), (30, "30 minutes"), (60, "1 hour"), (0, "Never"))
CLIPBOARD = ((10, "10 seconds"), (20, "20 seconds"), (30, "30 seconds"), (60, "1 minute"),
             (120, "2 minutes"), (0, "Never"))
HELLO_DAYS = ((1, "1 day"), (7, "7 days"), (14, "14 days"), (30, "30 days"))
TRASH = ((7, "7 days"), (30, "30 days"), (90, "90 days"), (365, "1 year"), (0, "Until I empty it"))
BACKUP_REMINDER = ((30, "30 days"), (90, "90 days"), (0, "Never"))
REVEAL = ((10, "10 seconds"), (20, "20 seconds"), (30, "30 seconds"), (60, "1 minute"))
PIN_GRACE = ((0, "Ask every time"), (30, "30 seconds"), (60, "1 minute"), (300, "5 minutes"))
BEHAVIOUR = (
    ("minimize_to_tray", "Minimise to the system tray",
     "Keep Faraday running in the notification area when minimised."),
    ("close_to_tray", "Keep running when the window is closed",
     "Closing the window locks the vault and leaves Faraday in the notification area."),
    ("lock_on_minimize", "Lock when minimised", ""),
    ("lock_on_session_lock", "Lock when Windows locks or sleeps", ""),
    ("hide_from_capture", "Hide Faraday from screenshots and screen sharing",
     "Covers every Faraday window. Other apps cannot see your vault, and neither can your own screenshots."),
)


# ---------------------------------------------------------------- helpers

class ThemeTile(QAbstractButton):
    """A clickable miniature of the app drawn in one theme's colours."""

    W, H = 128, 96

    def __init__(self, theme_id: str, parent=None):
        super().__init__(parent)
        self.theme_id = theme_id
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip(themes.theme_name(theme_id))
        self.setAccessibleName(f"Theme {themes.theme_name(theme_id)}")
        self.setFixedSize(self.W, self.H + 24)

    def sizeHint(self):
        return QSize(self.W, self.H + 24)

    def _draw_preview(self, painter: QPainter, rect: QRectF, theme_id: str):
        pal = theme.build_palette(theme_id)
        clip = QPainterPath()
        clip.addRoundedRect(rect, 9, 9)
        painter.save()
        painter.setClipPath(clip, Qt.IntersectClip)
        painter.fillRect(rect, QColor(pal.bg))
        side = QRectF(rect.left(), rect.top(), rect.width() * 0.3, rect.height())
        painter.fillRect(side, QColor(pal.surface))
        painter.fillRect(QRectF(side.right(), rect.top(), 1, rect.height()), QColor(pal.border))
        for i in range(4):  # nav items
            y = rect.top() + 12 + i * 12
            color = pal.accent if i == 1 else pal.text_muted
            painter.fillRect(QRectF(side.left() + 7, y, side.width() - 16, 4), QColor(color))
        card = QRectF(side.right() + 9, rect.top() + 12, rect.right() - side.right() - 18, rect.height() - 24)
        path = QPainterPath()
        path.addRoundedRect(card, 5, 5)
        painter.fillPath(path, QColor(pal.surface))
        painter.setPen(QPen(QColor(pal.border), 1))
        painter.drawPath(path)
        painter.fillRect(QRectF(card.left() + 8, card.top() + 9, card.width() * 0.6, 5), QColor(pal.text))
        painter.fillRect(QRectF(card.left() + 8, card.top() + 20, card.width() * 0.45, 4), QColor(pal.text_muted))
        pill = QPainterPath()
        pill.addRoundedRect(QRectF(card.left() + 8, card.bottom() - 17, card.width() * 0.42, 10), 4, 4)
        painter.fillPath(pill, QColor(pal.accent))
        painter.restore()

    def paintEvent(self, event):
        current = theme.current()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(5, 5, self.W - 10, self.H - 8)
        if self.theme_id == themes.SYSTEM:  # half light, half dark
            painter.save()
            painter.setClipRect(QRectF(0, 0, self.W / 2, self.H))
            self._draw_preview(painter, rect, themes.DEFAULT_LIGHT)
            painter.restore()
            painter.save()
            painter.setClipRect(QRectF(self.W / 2, 0, self.W / 2, self.H))
            self._draw_preview(painter, rect, themes.DEFAULT_DARK)
            painter.restore()
        else:
            self._draw_preview(painter, rect, self.theme_id)
        if self.isChecked() or self.underMouse():
            painter.setPen(QPen(QColor(current.accent if self.isChecked() else current.text_muted), 2.5))
            painter.setBrush(Qt.NoBrush)
            painter.drawRoundedRect(rect.adjusted(-1, -1, 1, 1), 10, 10)
        font = QFont(self.font())
        font.setWeight(QFont.DemiBold if self.isChecked() else QFont.Normal)
        painter.setFont(font)
        painter.setPen(QColor(current.text if self.isChecked() else current.text_muted))
        painter.drawText(QRectF(0, self.H, self.W, 22), Qt.AlignCenter,
                         painter.fontMetrics().elidedText(themes.theme_name(self.theme_id), Qt.ElideRight, self.W - 8))
        if self.hasFocus():
            painter.setPen(QPen(QColor(current.text), 1.5))
            painter.drawRoundedRect(QRectF(self.rect()).adjusted(0.75, 0.75, -0.75, -0.75), 12, 12)
        painter.end()

    def enterEvent(self, event):
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.update()
        super().leaveEvent(event)


def _combo(options: Iterable[Tuple[int, str]]) -> QComboBox:
    combo = QComboBox()
    for value, text in options:
        combo.addItem(text, value)
    combo.setMinimumWidth(190)
    return combo


def _select(combo: QComboBox, value: int, unit: str) -> None:
    """Select ``value``; a value from an older settings file that is not listed gets its own item."""
    index = combo.findData(value)
    if index < 0:
        combo.addItem(f"{value} {unit}", value)
        index = combo.count() - 1
    combo.setCurrentIndex(index)


def _row(title: str, description: str, control) -> QWidget:
    """A setting: title and optional description on the left, the control on the right."""
    w = QWidget()
    row = QHBoxLayout(w)
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(theme.SPACE["lg"])
    text = QVBoxLayout()
    text.setSpacing(2)
    text.addWidget(label(title))
    if description:
        text.addWidget(label(description, "small", wrap=True))
    row.addLayout(text, 1)
    if isinstance(control, QWidget):
        if not control.accessibleName():
            control.setAccessibleName(title)
        if description:
            control.setAccessibleDescription(description)
        row.addWidget(control, 0, Qt.AlignVCenter)
    else:
        row.addLayout(control)
    return w


def _section(icon_name: str, title: str, subtitle: str = "") -> Card:
    card = Card(margins=20, spacing=14)
    head = QHBoxLayout()
    head.setSpacing(10)
    head.addWidget(IconLabel(icon_name, 20, "accent_text"))
    head.addWidget(label(title, "heading", wrap=True), 1)
    card.layout_.addLayout(head)
    if subtitle:
        card.layout_.addWidget(label(subtitle, "small", wrap=True))
    return card


class SettingsPage(Page):
    key = "settings"
    title = "Settings"
    icon = "settings"
    needs_vault = True

    def __init__(self, ctx, parent=None):
        super().__init__(ctx, parent)
        self._loading = False
        self._hello_available = None
        content = QWidget()
        col = QVBoxLayout(content)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(theme.SPACE["xl"])
        head, _ = page_header(
            "Settings", "Changes are saved as you make them.", button("About Faraday", "link", on_click=lambda: ctx.navigate("about")))
        col.addLayout(head)
        col.addWidget(self._build_security())
        col.addWidget(self._build_appearance())
        if hotkey.available():
            col.addWidget(self._build_quick_access())
        col.addWidget(self._build_behaviour())
        col.addWidget(self._build_backups())
        col.addStretch(1)
        page_layout(self, content, max_width=760)
        self.on_show()

    # ---------------------------------------------------------------- sections

    def _build_security(self) -> Card:
        card = _section("shield-check", "Security")
        lay = card.layout_
        self.password_button = button("Change", "", "key-round", self._change_password)
        self.password_button.setAccessibleName("Change master password")
        lay.addWidget(_row("Master password", "Encrypts the vault and your documents again with a new password.",
                           self.password_button))
        lay.addWidget(divider())
        if secure_entry.available():
            self.secure_button = button("Turn on", "", "monitor", self._toggle_secure)
            self.secure_button.setAccessibleName("Secure screen for the master password")
            lay.addWidget(_row(
                "Type the master password on a secure screen",
                "Faraday switches to a screen of its own for it, where other programs cannot record the keys or take "
                "pictures. Programs with administrator rights still can. Screen readers, the on-screen keyboard and "
                "input methods for Chinese, Japanese and Korean do not work there. It is not used when you create or "
                "change a master password.", self.secure_button))
            lay.addWidget(divider())
        self.auto_lock = _combo(AUTO_LOCK)
        self.auto_lock.currentIndexChanged.connect(self._auto_lock_changed)
        lay.addWidget(_row("Auto-lock", "Lock the vault after this long with no keyboard or mouse input.",
                           self.auto_lock))
        lay.addWidget(divider())
        self.clipboard = _combo(CLIPBOARD)
        self.clipboard.currentIndexChanged.connect(
            lambda _i: self._set("clipboard_seconds", self.clipboard.currentData()))
        lay.addWidget(_row("Clear copied secrets", "Empty the clipboard this long after you copy a secret.",
                           self.clipboard))
        lay.addWidget(divider())
        self.reveal = _combo(REVEAL)
        self.reveal.currentIndexChanged.connect(
            lambda _i: self._set("reveal_seconds", self.reveal.currentData()))
        lay.addWidget(_row("Hide revealed secrets", "Mask a revealed secret again after this long.",
                           self.reveal))
        lay.addWidget(divider())

        # Action PIN
        pin_buttons = QHBoxLayout()
        pin_buttons.setSpacing(theme.SPACE["sm"])
        self.set_pin_button = button("Set PIN", "primary", "lock", self._set_pin)
        self.change_pin_button = button("Change PIN", "", "pencil", self._change_pin)
        self.remove_pin_button = button("Remove PIN", "danger", "trash-2", self._remove_pin)
        for b in (self.set_pin_button, self.change_pin_button, self.remove_pin_button):
            pin_buttons.addWidget(b)
        pin_row = QWidget()
        pin_line = QHBoxLayout(pin_row)
        pin_line.setContentsMargins(0, 0, 0, 0)
        pin_line.setSpacing(theme.SPACE["lg"])
        pin_text = QVBoxLayout()
        pin_text.setSpacing(2)
        status = QHBoxLayout()
        status.setSpacing(8)
        status.addWidget(label("Action PIN"))
        self.pin_icon = IconLabel("circle-check", 16, "success")
        status.addWidget(self.pin_icon)
        self.pin_status = label("", "small")
        status.addWidget(self.pin_status)
        status.addStretch(1)
        pin_text.addLayout(status)
        pin_text.addWidget(label("A short PIN asked before revealing, copying, editing or deleting secrets.",
                                 "small", wrap=True))
        pin_line.addLayout(pin_text, 1)
        pin_line.addLayout(pin_buttons)
        lay.addWidget(pin_row)
        lay.addWidget(divider())
        self.pin_grace = _combo(PIN_GRACE)
        self.pin_grace.currentIndexChanged.connect(
            lambda _i: self._set("pin_grace_seconds", self.pin_grace.currentData()))
        lay.addWidget(_row("Remember the PIN for", "After a correct PIN, do not ask again for this long.",
                           self.pin_grace))
        if sys.platform == "win32":
            lay.addWidget(divider())
            self.hello_button = button("Turn on", "", "fingerprint-pattern", self._toggle_hello)
            self.hello_button.setAccessibleName("Unlock with Windows Hello")
            lay.addWidget(_row("Unlock this vault with Windows Hello",
                               "Use your face, fingerprint or Windows PIN instead of the master password. "
                               "Faraday then keeps a copy of the vault's key on this PC, protected by Windows. "
                               "Anyone who can pass Windows Hello here can open the vault.", self.hello_button))
            self.hello_state = label("", "small", wrap=True)
            self.hello_state.hide()
            lay.addWidget(self.hello_state)
            self.hello_days = _combo(HELLO_DAYS)
            self.hello_days.currentIndexChanged.connect(
                lambda _i: self._set("hello_days", self.hello_days.currentData()))
            self.hello_days_row = _row("Ask for the master password again after",
                                       "So you do not forget it.", self.hello_days)
            lay.addWidget(self.hello_days_row)
        return card

    def _change_password(self):
        def refresh():
            if alive(self):
                self._refresh_hello()
        ChangePasswordDialog(self, self.ctx, refresh).exec()
        refresh()

    def _refresh_secure(self):
        if secure_entry.available():
            self.secure_button.setText("Turn off" if self.ctx.settings.secure_entry else "Turn on")

    def _toggle_secure(self):
        """Turning it on asks for the master password there, so it only stays on where it works."""
        settings = self.ctx.settings
        was, settings.secure_entry, secure_entry.last_outcome = settings.secure_entry, True, ""
        ok = self.ctx.guard.master_password(self, "turn off the secure screen" if was else "turn on the secure screen")
        ok = ok is not None and self.ctx.service.is_unlocked
        works = secure_entry.last_outcome == ENTERED
        settings.secure_entry = (was and not ok) or (not was and ok and works)
        self.ctx.save_settings()
        if alive(self):
            self._refresh_secure()
        if ok and was:
            self.ctx.toast("The secure screen is off")
        elif ok:
            self.ctx.toast("The secure screen is on for the master password" if works else
                           "The password was not typed on the secure screen, so it stays off", "success" if works else "warning")

    def _refresh_hello(self):
        if sys.platform != "win32" or not self.ctx.service.path:
            return
        on = quick_unlock.enabled(self.ctx.service.path)
        self.hello_button.setText("Turn off" if on else "Turn on")
        self.hello_button.setEnabled(on or bool(self._hello_available))
        self.hello_days_row.setVisible(on)
        if self._hello_available is None:
            self._hello_available = False

            def known(available):
                if alive(self):
                    self._hello_available = available
                    self.hello_button.setEnabled(available or self.hello_button.text() == "Turn off")
                    self.hello_state.setText("Windows Hello is not set up on this PC. Add a PIN, fingerprint or face "
                                             "in Windows Settings, under Accounts, Sign-in options.")
                    self.hello_state.setVisible(not available)
            run_async(quick_unlock.provider.available, known, lambda _e: known(False))

    def _toggle_hello(self):
        path = self.ctx.service.path
        if quick_unlock.enabled(path):
            quick_unlock.forget(path)
            self._refresh_hello()
            self.ctx.toast("Windows Hello turned off. The stored key was deleted")
            return
        if self.ctx.guard.master_password(self, "turn on Windows Hello") is None or not self.ctx.service.is_unlocked:
            return
        self.hello_button.setEnabled(False)

        def done(_=None):
            if alive(self):
                self._refresh_hello()
            self.ctx.toast("Windows Hello is on for this vault")

        def failed(exc):
            if alive(self):
                self._refresh_hello()
            cancelled = isinstance(exc, quick_unlock.QuickUnlockCancelled)
            self.ctx.toast("Windows Hello was cancelled, so it stays off" if cancelled
                           else "Windows Hello did not work, so it stays off", "warning")
        self.ctx.service.enable_hello(done, failed)

    def _build_appearance(self) -> Card:
        card = _section("sun", "Appearance")
        lay = card.layout_

        lay.addWidget(label("Theme"))
        grid = FlowLayout(spacing=8)
        self.theme_group = QButtonGroup(self)
        self.theme_tiles = {}
        for theme_id in themes.THEME_IDS:
            tile = ThemeTile(theme_id)
            tile.clicked.connect(lambda _c=False, t=theme_id: self._pick_theme(t))
            self.theme_group.addButton(tile)
            self.theme_tiles[theme_id] = tile
            grid.addWidget(tile)
        lay.addLayout(grid)
        lay.addWidget(divider())

        swatches = FlowLayout(spacing=2)
        self.accent_group = QButtonGroup(self)
        self.accent_buttons = {}
        self.theme_accent = QPushButton("Theme")
        self.theme_accent.setCheckable(True)
        self.theme_accent.setCursor(Qt.PointingHandCursor)
        self.theme_accent.setToolTip("Use the theme's own accent colour")
        self.theme_accent.setAccessibleName("Use the theme's own accent colour")
        self.theme_accent.clicked.connect(lambda: self._set("accent", ""))
        self.accent_group.addButton(self.theme_accent)
        swatches.addWidget(self.theme_accent)
        for name, hex_color in theme.ACCENTS:
            b = Swatch(name, hex_color)
            b.clicked.connect(lambda _c=False, h=hex_color: self._set("accent", h))
            self.accent_group.addButton(b)
            self.accent_buttons[hex_color.upper()] = b
            swatches.addWidget(b)
        accent_row = QVBoxLayout()
        accent_row.setSpacing(10)
        accent_row.addWidget(label("Accent colour"))
        accent_row.addLayout(swatches)
        lay.addLayout(accent_row)
        lay.addWidget(divider())

        size = QHBoxLayout()
        size.setSpacing(theme.SPACE["md"])
        self.font_slider = QSlider(Qt.Horizontal)
        self.font_slider.setAccessibleName("Text size")
        self.font_slider.setRange(8, 14)  # tenths: 80% .. 140%
        self.font_slider.setPageStep(1)
        self.font_slider.setTracking(False)  # apply once on release, not on every step
        self.font_slider.setFixedWidth(220)
        self.font_value = label("", "small")
        self.font_value.setMinimumWidth(44)
        self.font_slider.sliderMoved.connect(lambda v: self.font_value.setText(f"{v * 10}%"))
        self.font_slider.valueChanged.connect(self._font_changed)
        size.addWidget(self.font_slider)
        size.addWidget(self.font_value)
        lay.addWidget(_row("Text size", "", size))
        return card

    def _build_quick_access(self) -> Card:
        card = _section("search", "Quick access",
                        "Search your vault from any app and copy a password, username or 2FA code. "
                        "Faraday has to be running, so consider keeping it running when closed.")
        self.quick_access = QCheckBox("Open quick access with a shortcut")
        self.quick_access.setCursor(Qt.PointingHandCursor)
        self.quick_access.toggled.connect(self._quick_access_changed)
        card.layout_.addWidget(self.quick_access)
        card.layout_.addWidget(divider())
        self.quick_key = QKeySequenceEdit()
        self.quick_key.setMaximumSequenceLength(1)
        self.quick_key.setFixedWidth(190)
        self.quick_key.setAccessibleName("Quick access shortcut")
        self.quick_key.editingFinished.connect(self._quick_access_changed)
        card.layout_.addWidget(_row("Shortcut", "Click the box and press the keys you want.", self.quick_key))
        self.quick_error = label("", "error", wrap=True)
        self.quick_error.hide()
        card.layout_.addWidget(self.quick_error)
        card.layout_.addWidget(divider())
        self.auto_type = QCheckBox("Let quick access type into other windows")
        self.auto_type.setCursor(Qt.PointingHandCursor)
        self.auto_type.toggled.connect(lambda on: self._set("auto_type", on))
        card.layout_.addWidget(self.auto_type)
        card.layout_.addWidget(label(
            "Press Tab in quick access to switch from copying to typing. Faraday types into the window you came from, "
            "after showing its name, and never presses Enter. Typing keeps the secret off the clipboard, but a "
            "keylogger can record it like anything else you type.", "muted", wrap=True))
        return card

    def _quick_access_changed(self, *_):
        if self._loading:
            return
        text = self.quick_key.keySequence().toString(QKeySequence.PortableText)
        self.quick_key.setEnabled(self.quick_access.isChecked())
        self.auto_type.setEnabled(self.quick_access.isChecked())
        if hotkey.parse(text) is None:
            self._quick_problem("Use Ctrl, Alt or the Windows key together with a letter, number, function key or Space.")
            return
        s = self.ctx.settings
        if (s.quick_access, s.quick_access_hotkey) != (self.quick_access.isChecked(), text):
            s.quick_access, s.quick_access_hotkey = self.quick_access.isChecked(), text
            self.ctx.save_settings()
        self._quick_problem("")

    def _quick_problem(self, text: str):
        if not text and self.ctx.window is not None and not getattr(self.ctx.window, "hotkey_ok", True):
            text = "Another app already uses this shortcut. Choose a different one."
        self.quick_error.setText(text)
        self.quick_error.setVisible(bool(text))

    def _build_behaviour(self) -> Card:
        card = _section("monitor", "Behaviour")
        self.behaviour = {}
        for i, (attr, text, description) in enumerate(BEHAVIOUR):
            box = QCheckBox(text)
            box.setCursor(Qt.PointingHandCursor)
            box.toggled.connect(lambda checked, a=attr: self._set(a, bool(checked)))
            self.behaviour[attr] = box
            if i:
                card.layout_.addWidget(divider())
            if description:
                block = QVBoxLayout()
                block.setSpacing(2)
                block.addWidget(box)
                hint = label(description, "small", wrap=True)
                hint.setContentsMargins(26, 0, 0, 0)  # line up under the checkbox text
                block.addWidget(hint)
                card.layout_.addLayout(block)
            else:
                card.layout_.addWidget(box)
        return card

    def _build_backups(self) -> Card:
        card = _section("archive", "Trash and backups",
                        "Faraday keeps an encrypted snapshot of the vault before every change. "
                        "How many it keeps, and for how long, changes the next time you unlock.")
        self.keep_recent = QSpinBox()
        self.keep_recent.setRange(1, 100)
        self.keep_daily = QSpinBox()
        self.keep_daily.setRange(0, 365)
        for spin, attr, suffix in ((self.keep_recent, "backup_keep_recent", " snapshots"),
                                   (self.keep_daily, "backup_keep_daily", " days")):
            spin.setKeyboardTracking(False)
            spin.setButtonSymbols(QSpinBox.NoButtons)  # type or scroll; the theme draws no spin arrows
            spin.setSuffix(suffix)
            spin.setMinimumWidth(150)
            spin.valueChanged.connect(lambda v, a=attr: self._set(a, int(v)))
        self.trash_days = _combo(TRASH)
        self.trash_days.currentIndexChanged.connect(
            lambda _i: self._set("trash_days", self.trash_days.currentData()))
        card.layout_.addWidget(_row("Keep deleted items for", "Then they leave the trash with your next change.",
                                    self.trash_days))
        card.layout_.addWidget(divider())
        card.layout_.addWidget(_row("Keep the newest", "", self.keep_recent))
        card.layout_.addWidget(divider())
        card.layout_.addWidget(_row("Also keep one per day for", "0 turns daily snapshots off.",
                                    self.keep_daily))
        card.layout_.addWidget(divider())
        self.backup_reminder = _combo(BACKUP_REMINDER)
        self.backup_reminder.currentIndexChanged.connect(
            lambda _i: self._set("backup_reminder_days", self.backup_reminder.currentData()))
        card.layout_.addWidget(_row("Remind me of a full backup after",
                                    "Shown on Home, and only if the vault has changed since the last one.",
                                    self.backup_reminder))
        return card

    def _pick_theme(self, theme_id: str):
        if self._loading:
            return
        self.ctx.settings.theme_colors = {}  # a picked theme shows its own colours
        self._set("theme_mode", theme_id)
        for tile in self.theme_tiles.values():
            tile.update()

    # ---------------------------------------------------------------- load

    def on_show(self, entry_id=None):
        s = self.ctx.settings
        self._loading = True
        try:
            _select(self.auto_lock, int(s.auto_lock_minutes), "minutes")
            _select(self.clipboard, int(s.clipboard_seconds), "seconds")
            _select(self.reveal, int(s.reveal_seconds), "seconds")
            _select(self.pin_grace, int(s.pin_grace_seconds), "seconds")
            _select(self.trash_days, int(s.trash_days), "days")
            _select(self.backup_reminder, int(s.backup_reminder_days), "days")
            if sys.platform == "win32":
                _select(self.hello_days, int(s.hello_days), "days")
            tile = self.theme_tiles.get(s.theme_mode) or self.theme_tiles[themes.SYSTEM]
            tile.setChecked(True)
            current = self.theme_accent if not s.accent else self.accent_buttons.get(str(s.accent).upper())
            self.accent_group.setExclusive(False)  # allow "none checked" for a custom accent
            for b in [self.theme_accent, *self.accent_buttons.values()]:
                b.setChecked(b is current)
            self.accent_group.setExclusive(True)
            self.font_slider.setValue(max(8, min(14, round(float(s.font_scale) * 10))))
            self.font_value.setText(f"{self.font_slider.value() * 10}%")
            for attr, box in self.behaviour.items():
                box.setChecked(bool(getattr(s, attr)))
            if hotkey.available():
                self.quick_access.setChecked(s.quick_access)
                self.quick_key.setKeySequence(QKeySequence(s.quick_access_hotkey))
                self.quick_key.setEnabled(s.quick_access)
                self.auto_type.setChecked(s.auto_type)
                self.auto_type.setEnabled(s.quick_access)
                self._quick_problem("")
            self.keep_recent.setValue(int(s.backup_keep_recent))
            self.keep_daily.setValue(int(s.backup_keep_daily))
        finally:
            self._loading = False
        self._refresh_pin()
        self._refresh_secure()
        self._hello_available = None  # it may have been set up in Windows since
        self._refresh_hello()

    def _refresh_pin(self):
        enabled = pin_store.pin_enabled()
        self.pin_status.setText("On" if enabled else "Off")
        self.pin_icon.set_icon("circle-check" if enabled else "circle-alert",
                               "success" if enabled else "text_muted")
        self.set_pin_button.setVisible(not enabled)
        self.change_pin_button.setVisible(enabled)
        self.remove_pin_button.setVisible(enabled)
        self.pin_grace.setEnabled(enabled)

    # ---------------------------------------------------------------- save

    def _set(self, attr: str, value) -> None:
        if self._loading or value is None:
            return
        if getattr(self.ctx.settings, attr) == value:
            return
        setattr(self.ctx.settings, attr, value)
        self.ctx.save_settings()

    def _auto_lock_changed(self, _index):
        if self._loading:
            return
        value = self.auto_lock.currentData()
        if value == 0 and self.ctx.settings.auto_lock_minutes != 0:
            if not self.ctx.guard.require(CRITICAL, self, "turn off auto-lock"):
                if alive(self):  # put the old choice back
                    self._loading = True
                    _select(self.auto_lock, int(self.ctx.settings.auto_lock_minutes), "minutes")
                    self._loading = False
                return
        self._set("auto_lock_minutes", value)

    def _font_changed(self, value: int):
        self.font_value.setText(f"{value * 10}%")
        self._set("font_scale", value / 10)

    # ---------------------------------------------------------------- PIN

    def _ask_new_pin(self, done_text: str, intro: str = ""):
        dlg = SetPinDialog(self, intro)
        if dlg.exec() != QDialog.Accepted or not dlg.pin:
            return
        code = dlg.pin
        dlg.pin = None
        self._save_pin(code, done_text)

    def _save_pin(self, code: str, done_text: str):
        """Hash and store the PIN off the GUI thread (Argon2id takes a moment)."""
        for b in (self.set_pin_button, self.change_pin_button):
            b.setEnabled(False)

        def finished(_result=None):
            self.ctx.toast(done_text)
            if alive(self):
                self.set_pin_button.setEnabled(True)
                self.change_pin_button.setEnabled(True)
                self._refresh_pin()

        def failed(exc):
            if alive(self):
                self.set_pin_button.setEnabled(True)
                self.change_pin_button.setEnabled(True)
                message(self, "Could not save the PIN", str(exc), "error")
        run_async(lambda: pin_store.set_pin(code), finished, failed)

    def _set_pin(self):
        self._ask_new_pin("PIN set")

    def _change_pin(self):
        if self.ctx.guard.require(CRITICAL, self, "change the PIN") and alive(self):
            self._ask_new_pin("PIN changed", "Choose a new PIN of 4 or more digits.")

    def _remove_pin(self):
        if not (self.ctx.guard.require(CRITICAL, self, "remove the PIN") and alive(self)):
            return
        try:
            pin_store.disable_pin()
        except OSError as exc:
            message(self, "Could not remove the PIN", str(exc), "error")
            return
        self.ctx.toast("PIN removed")
        self._refresh_pin()
