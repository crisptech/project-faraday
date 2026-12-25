"""
Ctrl+K: jump to any item or run a command.

Enter opens the highlighted result. Shift+Enter copies an item's main secret,
Ctrl+Enter its two-factor code and Alt+Enter its username, through the PIN guard.
Quick access uses the same keys. Results are ranked by a simple subsequence score.
"""

from dataclasses import dataclass
from typing import Callable, List, Optional

from PySide6.QtCore import QEvent, QPoint, QRect, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QDialog, QFrame, QHBoxLayout, QLayout, QLineEdit, QListWidget, QListWidgetItem, QStyle, QVBoxLayout, QWidget,
)

from ...models.schema import REGISTRY
from .. import icons, theme
from ..design.components import FlowLayout, keycap
from ..services import diagnostics
from ..widgets.common import IconLabel, clear_layout, label
from .entries_view import EntryDelegate

WIDTH, SHOWN, COMMAND_ROW = 660, 7, 42
HINT_MARGIN = 19  # from the edge of the window to the key hints


def command_row() -> int:
    return max(COMMAND_ROW, theme.font_px(COMMAND_ROW))


def copy_for(modifiers) -> str:
    """What Enter copies with these keys held: the same in this search and in quick access."""
    return ("code" if modifiers & Qt.ControlModifier else "username" if modifiers & Qt.AltModifier
            else "primary" if modifiers & Qt.ShiftModifier else "")


def copy_hints(row) -> List[tuple]:
    """(keys, what they copy) for an item, leaving out what it does not have."""
    spec = REGISTRY.get(row.type_id)
    if spec is None:
        return []
    main, code = spec.primary_secret or spec.primary_copy, row.has_totp
    first = "2FA code" if spec.type_id == "two_factor" and code else spec.field(main).label if main else ""
    shown = [("Shift Enter", first), ("Ctrl Enter", "2FA code" if code and first != "2FA code" else ""),
             ("Alt Enter", spec.field(spec.primary_copy).label if spec.primary_copy and spec.primary_copy != main else "")]
    shown = [pair for pair in shown if pair[1]]
    if shown:
        key, text = shown[0]
        shown[0] = key, "Copy " + (text if text[:2].isupper() else text[0].lower() + text[1:])
    return shown


def type_hints(row) -> List[tuple]:
    """(keys, what they type) for an item in quick access."""
    named = dict(copy_hints(row))
    main = named.get("Shift Enter", "")
    shown = [("Enter", main.replace("Copy", "Type", 1)), ("Ctrl Enter", named.get("Ctrl Enter", "")),
             ("Alt Enter", named.get("Alt Enter", "")),
             ("Shift Enter", "Username, Tab, password" if row.type_id == "credential" else "")]
    return [pair for pair in shown if pair[1]]


def show_hints(area: QWidget, pairs: List[tuple], width: int) -> None:
    """Fill ``area`` with key hints, on a second line when ``width`` is not enough for all of them."""
    flow = area.layout()
    clear_layout(flow)
    for key, text in pairs:
        pair = QWidget()
        line = QHBoxLayout(pair)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(7)
        line.addWidget(keycap(key))
        line.addWidget(label(text, "small"))
        flow.addWidget(pair)
        pair.show()
    area.setFixedHeight(flow.heightForWidth(width - 2 * HINT_MARGIN) + 10)


def hint_area() -> QWidget:
    area = QWidget()
    FlowLayout(area, 16)
    area.setContentsMargins(10, 8, 10, 2)
    return area


@dataclass
class Command:
    title: str
    icon: str
    run: Callable[[], None]
    hint: str = ""


def score(query: str, text: str) -> int:
    """Higher is better; 0 means no match. Prefix and word-start matches rank first."""
    q, t = query.lower(), text.lower()
    if not q:
        return 1
    if t.startswith(q):
        return 1000 - len(t)
    if f" {q}" in f" {t}":
        return 800 - len(t)
    if q in t:
        return 600 - len(t)
    i = 0
    for ch in t:
        if i < len(q) and ch == q[i]:
            i += 1
    return 100 - len(t) if i == len(q) else 0


def rank(rows, query: str) -> list:
    """Item summaries that match ``query``, best first."""
    return [r for _, r in sorted(((s, r) for s, r in ((entry_score(query, r), r) for r in rows) if s),
                                 key=lambda pair: -pair[0])]


def entry_score(query: str, row) -> int:
    return max(score(query, row.title), score(query, row.subtitle) // 2, 300 if query.lower() in row.search_text else 0)


class _Row:
    """Hands the item list's delegate the summary it expects."""

    def __init__(self, summary):
        self.summary = summary

    def data(self, _role):
        return self.summary


class ResultDelegate(EntryDelegate):
    """Items look as they do in every other list; commands are one line with their shortcut."""

    def sizeHint(self, option, index):
        return QSize(option.rect.width(), theme.list_row() if index.data(Qt.UserRole)[0] == "entry" else command_row())

    def paint(self, painter, option, index):
        kind, obj = index.data(Qt.UserRole)
        if kind == "entry":
            return super().paint(painter, option, _Row(obj))
        p = theme.current()
        rect = option.rect.adjusted(0, 1, -1, -1)
        painter.save()
        painter.setRenderHint(painter.RenderHint.Antialiasing)
        selected = bool(option.state & QStyle.State_Selected)
        if selected or option.state & QStyle.State_MouseOver:
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(p.accent_soft if selected else p.hover))
            painter.drawRoundedRect(QRectF(rect), 8, 8)
        painter.drawPixmap(rect.left() + 18, rect.center().y() - 8,
                           icons.pixmap(obj.icon, p.accent_text if selected else p.text_muted, 18))
        font = QFont(option.font)
        font.setPixelSize(theme.font_px(14))
        painter.setFont(font)
        painter.setPen(QColor(p.text))
        painter.drawText(rect.adjusted(56, 0, -110, 0), Qt.AlignLeft | Qt.AlignVCenter, obj.title)
        font.setPixelSize(theme.font_px(12))
        painter.setFont(font)
        painter.setPen(QColor(p.text_muted))
        painter.drawText(QRect(rect.right() - 120, rect.top(), 106, rect.height()), Qt.AlignRight | Qt.AlignVCenter,
                         obj.hint)
        painter.restore()

    def editorEvent(self, *_):
        return False

    def helpEvent(self, *_):
        return False


class CommandPalette(QDialog):
    closes_on_lock = True

    def __init__(self, parent, ctx, commands: List[Command], open_entry: Callable[[str, str], None],
                 copy_entry: Callable[[str], None], copy_code: Optional[Callable[[str], None]] = None,
                 copy_username: Optional[Callable[[str], None]] = None):
        super().__init__(parent, Qt.Dialog | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint)
        self.ctx, self.commands = ctx, commands
        self.open_entry = open_entry
        self.copies = {"primary": copy_entry, "code": copy_code, "username": copy_username}
        self.setWindowTitle("Search")
        self.setModal(True)
        self.setAttribute(Qt.WA_TranslucentBackground)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSizeConstraint(QLayout.SetFixedSize)
        frame = QFrame()
        frame.setObjectName("QuickAccess")
        self.wide = max(WIDTH, theme.font_px(WIDTH))
        frame.setFixedWidth(self.wide)
        outer.addWidget(frame)
        col = QVBoxLayout(frame)
        col.setContentsMargins(1, 1, 1, 1)
        col.setSpacing(0)
        top = QHBoxLayout()
        top.setContentsMargins(20, 4, 16, 4)
        top.setSpacing(12)
        top.addWidget(IconLabel("search", 18, "text_muted"))
        self.edit = QLineEdit()
        self.edit.setObjectName("SearchBox")
        self.edit.setPlaceholderText("Search items and commands")
        self.edit.setAccessibleName("Search items and commands")
        self.edit.textChanged.connect(self._refresh)
        self.edit.installEventFilter(self)
        top.addWidget(self.edit, 1)
        esc = keycap("Esc")
        esc.setCursor(Qt.PointingHandCursor)
        esc.mousePressEvent = lambda _e: self.reject()
        top.addWidget(esc, 0, Qt.AlignVCenter)
        col.addLayout(top)
        self._rule(col)
        inner = QVBoxLayout()
        inner.setContentsMargins(8, 8, 8, 8)
        col.addLayout(inner)
        self.results = QListWidget()
        self.results.setProperty("bare", "true")
        self.results.setItemDelegate(ResultDelegate(True, ctx.service.flags, None, self.results))
        self.results.setFocusPolicy(Qt.NoFocus)
        self.results.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.results.itemClicked.connect(lambda item: self._activate(item))
        self.results.currentItemChanged.connect(lambda *_: self._hints())
        inner.addWidget(self.results)
        self.nothing = label("Nothing found", "muted")
        self.nothing.setAlignment(Qt.AlignCenter)
        self.nothing.setMinimumHeight(theme.list_row())
        inner.addWidget(self.nothing)
        inner.addSpacing(6)
        self._rule(inner)
        self.hints = hint_area()
        inner.addWidget(self.hints)
        self._refresh("")

    @staticmethod
    def _rule(layout):
        line = QFrame()
        line.setProperty("divider", "true")
        layout.addWidget(line)

    def hideEvent(self, event):
        super().hideEvent(event)
        diagnostics.event("prompt_closed", "CommandPalette")

    def showEvent(self, event):
        super().showEvent(event)
        diagnostics.event("prompt_opened", "CommandPalette")
        parent = self.parentWidget()
        if parent is not None:
            self.move(parent.mapToGlobal(QPoint((parent.width() - self.wide) // 2, max(60, parent.height() // 8))))
        self.edit.setFocus()

    def _hints(self):
        item = self.results.currentItem()
        kind, obj = item.data(Qt.UserRole) if item else (None, None)
        shown = [("Enter", "Run" if kind == "command" else "Open")] if item else []
        if kind == "entry":
            shown += copy_hints(obj)
        show_hints(self.hints, shown, self.wide)

    def _refresh(self, text: str = ""):
        query = self.edit.text().strip()
        scored = []
        for c in self.commands:
            s = score(query, c.title)
            if s:
                scored.append((s + (50 if not query else 0), ("command", c)))
        if self.ctx.service.is_unlocked and query:
            for r in self.ctx.service.summaries():
                s = entry_score(query, r)
                if s:
                    scored.append((s + 100, ("entry", r)))
        scored.sort(key=lambda x: -x[0])
        self.results.clear()
        for _, (kind, obj) in scored[:60]:
            item = QListWidgetItem(obj.title)
            item.setData(Qt.UserRole, (kind, obj))
            self.results.addItem(item)
        rows = [theme.list_row() if kind == "entry" else command_row() for _, (kind, _obj) in scored[:SHOWN]]
        self.results.setFixedHeight(sum(rows))
        self.results.setVisible(bool(rows))
        self.nothing.setVisible(not rows)
        if rows:
            self.results.setCurrentRow(0)
        self._hints()

    def eventFilter(self, obj, event):
        if obj is self.edit and event.type() == QEvent.KeyPress:
            key = event.key()
            if key in (Qt.Key_Down, Qt.Key_Up):
                row = self.results.currentRow() + (1 if key == Qt.Key_Down else -1)
                self.results.setCurrentRow(max(0, min(self.results.count() - 1, row)))
                return True
            if key in (Qt.Key_Return, Qt.Key_Enter):
                item = self.results.currentItem()
                if item:
                    self._activate(item, copy_for(event.modifiers()))
                return True
        return False

    def _activate(self, item: QListWidgetItem, copy: str = ""):
        kind, obj = item.data(Qt.UserRole)
        if kind == "entry" and copy:
            if self.copies[copy] and (copy != "code" or obj.has_totp):  # else nothing to copy, so stay open
                self.accept()
                self.copies[copy](obj.entry_id)
            return
        self.accept()
        if kind == "command":
            obj.run()
        else:
            self.open_entry(obj.type_id, obj.entry_id)
