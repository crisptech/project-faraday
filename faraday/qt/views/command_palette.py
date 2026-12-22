"""
Ctrl+K: jump to any item or run a command.

Enter opens the highlighted result; Shift+Enter copies an item's main secret
(through the PIN guard). Results are ranked by a simple subsequence score.
"""

from dataclasses import dataclass
from typing import Callable, List, Optional

from PySide6.QtCore import QEvent, QPoint, QRect, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QDialog, QFrame, QHBoxLayout, QLayout, QLineEdit, QListWidget, QListWidgetItem, QStyle, QVBoxLayout,
)

from ...models.schema import REGISTRY
from .. import icons, theme
from ..design.components import keycap
from ..design.tokens import LIST_ROW
from ..widgets.common import IconLabel, clear_layout, label
from .entries_view import EntryDelegate

WIDTH, SHOWN, COMMAND_ROW = 600, 7, 42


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
        return QSize(option.rect.width(), LIST_ROW if index.data(Qt.UserRole)[0] == "entry" else COMMAND_ROW)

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
                 copy_entry: Callable[[str], None], copy_code: Optional[Callable[[str], None]] = None):
        super().__init__(parent, Qt.Dialog | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint)
        self.ctx, self.commands = ctx, commands
        self.open_entry, self.copy_entry, self.copy_code = open_entry, copy_entry, copy_code
        self.setWindowTitle("Search")
        self.setModal(True)
        self.setAttribute(Qt.WA_TranslucentBackground)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSizeConstraint(QLayout.SetFixedSize)
        frame = QFrame()
        frame.setObjectName("QuickAccess")
        frame.setFixedWidth(WIDTH)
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
        self.results.itemClicked.connect(lambda item: self._activate(item, copy=False))
        self.results.currentItemChanged.connect(lambda *_: self._hints())
        inner.addWidget(self.results)
        self.nothing = label("Nothing found", "muted")
        self.nothing.setAlignment(Qt.AlignCenter)
        self.nothing.setMinimumHeight(LIST_ROW)
        inner.addWidget(self.nothing)
        self._rule(inner)
        self.hints = QHBoxLayout()
        self.hints.setContentsMargins(10, 8, 10, 2)
        self.hints.setSpacing(7)
        inner.addLayout(self.hints)
        self._refresh("")

    @staticmethod
    def _rule(layout):
        line = QFrame()
        line.setProperty("divider", "true")
        layout.addWidget(line)

    def showEvent(self, event):
        super().showEvent(event)
        parent = self.parentWidget()
        if parent is not None:
            self.move(parent.mapToGlobal(QPoint((parent.width() - WIDTH) // 2, max(60, parent.height() // 8))))
        self.edit.setFocus()

    def _hints(self):
        clear_layout(self.hints)
        item = self.results.currentItem()
        kind, obj = item.data(Qt.UserRole) if item else (None, None)
        shown = [("Enter", "Run" if kind == "command" else "Open")] if item else []
        if kind == "entry":
            spec = REGISTRY.get(obj.type_id)
            main = (spec.primary_secret or spec.primary_copy) if spec else None
            if main:
                shown.append(("Shift Enter", f"Copy {spec.field(main).label.lower()}"))
            if obj.has_totp:
                shown.append(("Ctrl Enter", "Copy 2FA code"))
        for key, text in shown:
            self.hints.addWidget(keycap(key))
            self.hints.addWidget(label(text, "small"))
            self.hints.addSpacing(12)
        self.hints.addStretch(1)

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
        rows = [LIST_ROW if kind == "entry" else COMMAND_ROW for _, (kind, _obj) in scored[:SHOWN]]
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
                    if event.modifiers() & Qt.ControlModifier:
                        self._copy_code(item)
                    else:
                        self._activate(item, copy=bool(event.modifiers() & Qt.ShiftModifier))
                return True
        return False

    def _copy_code(self, item: QListWidgetItem):
        kind, obj = item.data(Qt.UserRole)
        if kind == "entry" and obj.has_totp and self.copy_code:
            self.accept()
            self.copy_code(obj.entry_id)

    def _activate(self, item: QListWidgetItem, copy: bool):
        kind, obj = item.data(Qt.UserRole)
        self.accept()
        if kind == "command":
            obj.run()
        elif copy:
            self.copy_entry(obj.entry_id)
        else:
            self.open_entry(obj.type_id, obj.entry_id)
