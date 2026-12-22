"""
Quick access: a small search window that opens over any app with a global
hotkey, copies one thing and gets out of the way.

It only ever copies. Nothing is typed into other windows. Secrets go through
the same PIN guard and self-clearing clipboard as everywhere else.
"""

import sys
from datetime import datetime
from typing import List

from PySide6.QtCore import QEvent, QPoint, Qt, QTimer
from PySide6.QtGui import QCursor, QGuiApplication
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QLayout, QLineEdit, QListView, QProgressBar, QVBoxLayout, QWidget,
)

from ...models.schema import REGISTRY
from .. import theme
from ..design import motion
from ..design.components import keycap
from ..design.tokens import LIST_ROW
from ..services import actions
from ..services.vault_service import EntrySummary
from ..widgets.common import SecretLineEdit, alive, button, clear_layout, label
from ..widgets.title_bar import Mark
from .command_palette import rank
from .entries_view import EntryDelegate, EntryListModel
from .unlock_view import describe_open_error, vault_title

WIDTH, SHOWN = 580, 7


def suggestions(rows: List[EntrySummary]) -> List[EntrySummary]:
    """What to show before anything is typed: favourites, then the latest changes."""
    recent = sorted(rows, key=lambda r: r.modified or datetime.min, reverse=True)
    return ([r for r in rows if r.favorite] + [r for r in recent if not r.favorite])[:SHOWN]


class QuickAccess(QWidget):
    def __init__(self, ctx, main_window):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.NoDropShadowWindowHint)
        self.ctx, self.main = ctx, main_window
        self._asking = False
        self._previous = 0  # the window to give the keyboard back to
        self.setWindowTitle("Faraday quick access")
        self.setAttribute(Qt.WA_TranslucentBackground)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSizeConstraint(QLayout.SetFixedSize)  # always exactly as tall as its content
        frame = QFrame()
        frame.setFixedWidth(WIDTH)
        frame.setObjectName("QuickAccess")
        outer.addWidget(frame)
        col = QVBoxLayout(frame)
        col.setContentsMargins(1, 1, 1, 1)
        col.setSpacing(0)

        top = QHBoxLayout()
        top.setContentsMargins(18, 4, 16, 4)
        top.setSpacing(12)
        top.addWidget(Mark(20))
        self.edit = QLineEdit()
        self.edit.setObjectName("SearchBox")
        self.edit.setPlaceholderText("Search your vault")
        self.edit.setAccessibleName("Search your vault")
        self.edit.textChanged.connect(self._refresh)
        self.edit.installEventFilter(self)
        top.addWidget(self.edit, 1)
        self.locked_title = label("", "strong")
        self.locked_title.setMinimumHeight(46)
        top.addWidget(self.locked_title, 1)
        top.addWidget(keycap("Esc"), 0, Qt.AlignVCenter)
        col.addLayout(top)
        self._rule(col)

        self.unlock_box = QWidget()
        box = QVBoxLayout(self.unlock_box)
        box.setContentsMargins(18, 14, 18, 16)
        box.setSpacing(8)
        self.caption = label("Master password", "muted")
        box.addWidget(self.caption)
        self.password = SecretLineEdit("", caps_hint=True, large=True)
        self.password.edit.setAccessibleName("Master password")
        self.password.returnPressed.connect(self._unlock)
        self.password.edit.installEventFilter(self)
        box.addWidget(self.password)
        self.hello_btn = button("Use Windows Hello", "", "fingerprint-pattern", self._unlock_with_hello)
        box.addWidget(self.hello_btn)
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.hide()
        box.addWidget(self.progress)
        self.error = label("", "error", wrap=True)
        self.error.hide()
        box.addWidget(self.error)
        col.addWidget(self.unlock_box)

        self.model = EntryListModel(self)
        self.list = QListView()
        self.list.setProperty("bare", "true")
        self.list.setModel(self.model)
        self.list.setItemDelegate(EntryDelegate(True, ctx.service.flags, None, self.list))
        self.list.setFocusPolicy(Qt.NoFocus)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.selectionModel().currentChanged.connect(lambda *_: self._hints())
        self.list.doubleClicked.connect(lambda _i: self._copy(actions.copy_primary))
        self.list_box = QWidget()
        inner = QVBoxLayout(self.list_box)
        inner.setContentsMargins(8, 8, 8, 8)
        inner.addWidget(self.list)
        self.nothing = label("", "muted")
        self.nothing.setAlignment(Qt.AlignCenter)
        self.nothing.setMinimumHeight(LIST_ROW)
        inner.addWidget(self.nothing)
        self._rule(inner)
        self.hints = QHBoxLayout()
        self.hints.setContentsMargins(10, 8, 10, 2)
        self.hints.setSpacing(7)
        inner.addLayout(self.hints)
        col.addWidget(self.list_box)

        self.notice = Notice()
        ctx.service.locked.connect(self._on_locked)
        ctx.service.unlocked.connect(self._on_unlocked)
        ctx.service.entriesChanged.connect(self._on_changed)

    @staticmethod
    def _rule(layout):
        line = QFrame()
        line.setProperty("divider", "true")
        layout.addWidget(line)

    # ---------------------------------------------------------------- open and close

    def toggle(self):
        self.dismiss() if self.isVisible() else self.summon()

    def summon(self):
        if sys.platform == "win32" and QGuiApplication.platformName() == "windows":
            import ctypes
            self._previous = ctypes.windll.user32.GetForegroundWindow()
        self.edit.clear()
        self._show_state()
        screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        area = screen.availableGeometry()
        self.move(area.center().x() - WIDTH // 2, area.top() + area.height() // 5)
        motion.fade_in_window(self)
        self.show()
        self.raise_()
        self.activateWindow()
        (self.edit if self.ctx.service.is_unlocked else self.password).setFocus()

    def dismiss(self):
        if not self.isVisible():
            return
        self.hide()
        self.edit.clear()
        self.password.clear()
        self.model.set_rows([])
        if self._previous:
            import ctypes
            ctypes.windll.user32.SetForegroundWindow(ctypes.c_void_p(self._previous))
            self._previous = 0

    def event(self, event):
        if event.type() == QEvent.WindowDeactivate and not self._asking:
            QTimer.singleShot(0, self._left)
        return super().event(event)

    def _left(self):
        if alive(self) and self.isVisible() and not self._asking and not self.isActiveWindow():
            self._previous = 0  # the user has already gone somewhere else
            self.dismiss()

    # ---------------------------------------------------------------- locked and unlocked

    def _show_state(self):
        unlocked = self.ctx.service.is_unlocked
        path = self.main.unlock_view.path
        self.edit.setVisible(unlocked)
        self.list_box.setVisible(unlocked)
        self.locked_title.setVisible(not unlocked)
        self.unlock_box.setVisible(not unlocked)
        if unlocked:
            self._refresh()
        else:
            self.locked_title.setText(f"{vault_title(path)} is locked" if path else "No vault yet. Create one in Faraday first.")
            self._busy(False)
            self.error.hide()
            for w in (self.caption, self.password):
                w.setVisible(bool(path))
            self.hello_btn.setVisible(self.ctx.service.hello_ready(path))

    def _busy(self, on: bool):
        self.progress.setVisible(on)
        self.password.setEnabled(not on)
        self.hello_btn.setEnabled(not on)

    def _unlock(self):
        path, password = self.main.unlock_view.path, self.password.text()
        if not path or not password or self.progress.isVisible():
            return
        self.password.clear()
        self._open(lambda failed: self.ctx.service.open(path, password.encode("utf-8"), on_error=failed))

    def _unlock_with_hello(self):
        path = self.main.unlock_view.path
        if path and not self.progress.isVisible():
            self.password.clear()
            self._open(lambda failed: self.ctx.service.open_with_hello(path, on_error=failed))

    def _open(self, start):
        self.error.hide()
        self._busy(True)
        self._asking = True  # neither Windows Hello nor building the main window counts as the user leaving

        def failed(exc):
            if alive(self):
                self._asking = False
                self._busy(False)
                self.error.setText(describe_open_error(exc))
                self.error.show()
                self.hello_btn.setVisible(self.ctx.service.hello_ready(self.main.unlock_view.path))
                self.activateWindow()
                self.password.setFocus()
        start(failed)

    def _on_unlocked(self, *_):
        if self.isVisible():
            self._show_state()
            QTimer.singleShot(0, self._settle)

    def _settle(self):
        self._asking = False
        if self.isVisible():
            self.activateWindow()
            self.edit.setFocus()

    def _on_locked(self, *_):
        self._asking = False
        self.model.set_rows([])
        self.dismiss()

    def _on_changed(self):
        if self.isVisible():
            self._refresh()

    # ---------------------------------------------------------------- results

    def _refresh(self, *_):
        if not self.ctx.service.is_unlocked:
            return
        rows = [r for r in self.ctx.service.summaries() if not r.opaque]
        query = self.edit.text().strip()
        found = rank(rows, query)[:SHOWN] if query else suggestions(rows)
        self.model.set_rows(found)
        self.list.setVisible(bool(found))
        self.nothing.setVisible(not found)
        self.nothing.setText(f"Nothing matches \"{query}\"" if query else "This vault is empty")
        self.list.setFixedHeight(LIST_ROW * len(found))
        if found:
            self.list.setCurrentIndex(self.model.index(0))
        self._hints()

    def _row(self):
        index = self.list.currentIndex()
        return index.data(Qt.UserRole) if index.isValid() else None

    def _hints(self):
        """Say what each key copies from the highlighted item."""
        clear_layout(self.hints)
        row = self._row()
        spec = REGISTRY.get(row.type_id) if row else None
        if spec:
            main = spec.primary_secret or spec.primary_copy
            code_first = spec.type_id == "two_factor" and row.has_totp
            shown = [("Enter", "2FA code" if code_first else spec.field(main).label if main else "")]
            if spec.primary_copy and spec.primary_copy != main:
                shown.append(("Ctrl Enter", spec.field(spec.primary_copy).label))
            if row.has_totp and not code_first:
                shown.append(("Shift Enter", "2FA code"))
            for key, text in shown:
                if text:
                    self.hints.addWidget(keycap(key))
                    self.hints.addWidget(label(text, "small"))
                    self.hints.addSpacing(12)
        self.hints.addStretch(1)

    def eventFilter(self, obj, event):
        if event.type() == QEvent.KeyPress and self.isVisible():
            key, mods = event.key(), event.modifiers()
            if key == Qt.Key_Escape:
                self.dismiss()
                return True
            if obj is self.edit and key in (Qt.Key_Down, Qt.Key_Up):
                count = self.model.rowCount()
                if count:
                    step = 1 if key == Qt.Key_Down else -1
                    self.list.setCurrentIndex(self.model.index((self.list.currentIndex().row() + step) % count))
                return True
            if obj is self.edit and key in (Qt.Key_Return, Qt.Key_Enter):
                self._copy(actions.copy_username if mods & Qt.ControlModifier else
                           actions.copy_code if mods & Qt.ShiftModifier else actions.copy_primary)
                return True
        return super().eventFilter(obj, event)

    def _copy(self, copy):
        row = self._row()
        if row is None or self._asking:
            return
        said = []
        remember = lambda text, seconds: said.append((text, seconds))  # noqa: E731
        self.ctx.clipboard.copied.connect(remember)
        self._asking = True  # a PIN prompt takes the focus; that must not close this window
        try:
            done = copy(self.ctx, self, row.entry_id)
        finally:
            self._asking = False
            self.ctx.clipboard.copied.disconnect(remember)
        if not alive(self):
            return
        if done:
            text, seconds = said[-1]
            corner = self.pos()
            self.dismiss()
            self.notice.say(f"{text}. Clears in {seconds} s." if seconds else text, corner)
        elif self.isVisible():
            self.activateWindow()
            self.edit.setFocus()


class Notice(QLabel):
    """A short confirmation that never takes the keyboard away from the app being pasted into."""

    def __init__(self):
        super().__init__(None, Qt.ToolTip | Qt.FramelessWindowHint | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.hide)

    def say(self, text: str, corner: QPoint):
        p = theme.current()
        self.setStyleSheet(f"background: {p.surface}; color: {p.text}; border: 1px solid {p.border}; padding: 9px 14px;")
        self.setText(text)
        self.adjustSize()
        self.move(corner.x() + (WIDTH - self.width()) // 2, corner.y())
        self.show()
        self._timer.start(1600)
