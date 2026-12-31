"""
Items: one list + detail view for every type, "All items", Favourites and each
tag, built from faraday.models.schema. Secret values are only placed in a
widget while revealed, and are fetched from the vault at the moment they are
copied.
"""

import os
from datetime import datetime
from typing import Callable, List, Optional

from PySide6.QtCore import QAbstractListModel, QEvent, QItemSelection, QItemSelectionModel, QModelIndex, QPoint, QRect, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QFontMetrics, QKeyEvent, QKeySequence, QPainter, QPen
from PySide6.QtWidgets import (
    QBoxLayout, QCheckBox, QComboBox, QFileDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, QListView, QMenu,
    QPlainTextEdit, QPushButton, QScrollArea, QSizePolicy, QStyle, QStyledItemDelegate, QToolTip, QVBoxLayout, QWidget,
)

from ... import totp
from ...generator.password import estimate_entropy, strength_label
from ...models import schema
from ...models.schema import REGISTRY, TypeSpec, is_secret, lowered, spec_for
from .. import icons, theme
from ..context import Page
from ..design import motion
from ..design.components import Avatar, ElidedLabel, FlowLayout, WrappedText, chip, paint_avatar
from ..design.tokens import FIELD_ROW, LIST_PANE, LIST_PANE_MIN, TYPE
from ..formats import local_time, plural, relative
from ..services import actions
from ..services.guard import SENSITIVE
from ..services.vault_service import EntrySummary
from ..widgets.common import (
    STRENGTH_ROLES, Banner, EmptyState, IconLabel, SecretLineEdit, alive, button, divider, icon_button, label,
    set_button_icon, set_icon_name,
)
from ..widgets.dialogs import FaradayDialog, confirm, message
from ..widgets.tags import tag_edit
from .bulk import SelectionPanel
from .new_item import new_item_menu

MASK = "\u2022" * 12
TAG = "tag:"
SORTS = (("name", "Name"), ("modified", "Last changed"), ("created", "Date added"))


def tile_icon(row: EntrySummary) -> str:
    """Readable items show their initial; unreadable ones a warning icon."""
    return "file-question" if row.opaque else ""


# ---------------------------------------------------------------- list model + delegate

class EntryListModel(QAbstractListModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.rows: List[EntrySummary] = []

    def set_rows(self, rows: List[EntrySummary]):
        """Show ``rows``. If the same items are in the same order, only their contents are redrawn."""
        if [r.entry_id for r in rows] == [r.entry_id for r in self.rows]:
            self.rows = rows
            if rows:
                self.dataChanged.emit(self.index(0), self.index(len(rows) - 1))
            return
        self.beginResetModel()
        self.rows = rows
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        row = self.rows[index.row()]
        if role == Qt.DisplayRole:
            return row.title
        if role == Qt.UserRole:
            return row
        if role == Qt.AccessibleTextRole:
            return f"{row.title}, {row.subtitle}" + (", favourite" if row.favorite else "")
        return None

    def row_of(self, entry_id: str) -> int:
        for i, r in enumerate(self.rows):
            if r.entry_id == entry_id:
                return i
        return -1


BADGES = (("breached", "Leaked", "danger"), ("weak", "Weak", "danger"), ("reused", "Reused", "warning"), ("expired", "Expired", "danger"),
          ("expiring", "Expiring", "warning"))


def finding_badge(flags) -> Optional[tuple]:
    """(kind, text, colour role) of the most urgent finding worth a label, or None."""
    return next((badge for badge in BADGES if badge[0] in flags), None)


def row_badges(row: EntrySummary, flags) -> List[tuple]:
    """(text, colour role) for the small labels at the end of a row."""
    out = [("2FA", "success")] if row.has_totp and row.type_id == "credential" else []
    found = finding_badge(flags)
    return out + ([found[1:]] if found else [])


class EntryDelegate(QStyledItemDelegate):
    """Draws one item: tile, title, star, badges, and copy buttons under the mouse."""

    BUTTON = 28

    def __init__(self, show_type: bool, flags: Callable, on_copy: Optional[Callable] = None, parent=None):
        super().__init__(parent)
        self.show_type, self.flags, self.on_copy = show_type, flags, on_copy

    def sizeHint(self, option, index):
        return QSize(option.rect.width(), theme.list_row())

    @staticmethod
    def _copy_keys(row: EntrySummary) -> List[tuple]:
        spec = REGISTRY.get(row.type_id)
        if spec is None:
            return []
        if spec.type_id == "two_factor" and row.has_totp:
            return [("code", "copy", "2FA code")]
        keys = [(k, icon, lowered(spec.field(k).label)) for k, icon in
                ((spec.primary_copy, "copy"), (spec.primary_secret, "key-round")) if k]
        return keys

    def _buttons(self, rect: QRect, row: EntrySummary) -> List[tuple]:
        keys = self._copy_keys(row) if self.on_copy else []
        left = rect.right() - 8 - self.BUTTON * len(keys)
        top = rect.center().y() - self.BUTTON // 2
        return [(QRect(left + i * self.BUTTON, top, self.BUTTON, self.BUTTON), *key) for i, key in enumerate(keys)]

    def paint(self, painter: QPainter, option, index):
        row: EntrySummary = index.data(Qt.UserRole)
        p = theme.current()
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        rect = option.rect.adjusted(0, 1, -1, -1)
        selected = bool(option.state & QStyle.State_Selected)
        hover = bool(option.state & QStyle.State_MouseOver)
        if selected or hover:
            focused = selected and option.state & QStyle.State_HasFocus
            painter.setPen(QPen(QColor(p.accent), 1) if focused else Qt.NoPen)
            painter.setBrush(QColor(p.accent_soft if selected else p.hover))
            painter.drawRoundedRect(QRectF(rect).adjusted(0.5, 0.5, -0.5, -0.5), 8, 8)
        middle = rect.center().y()
        painter.setFont(option.font)
        paint_avatar(painter, QRectF(rect.left() + 10, middle - 16, 34, 34), row.title, tile_icon(row))

        right = below = rect.right() - 10  # where the name ends, and the line under it
        buttons = self._buttons(rect, row) if hover else []
        for box, _key, icon_name, _text in buttons:
            painter.drawPixmap(box.left() + 6, box.top() + 6,
                               icons.pixmap(icon_name, p.accent_text if icon_name == "key-round" else p.text, 16))
            right = below = min(right, box.left() - 6)
        font = QFont(option.font)
        if not buttons:
            font.setPixelSize(theme.font_px(11))
            font.setWeight(QFont.Medium)
            painter.setFont(font)
            fm = painter.fontMetrics()
            high = fm.height() + 4
            for text, role in reversed(row_badges(row, self.flags(row.entry_id))):
                wide = fm.horizontalAdvance(text) + 14
                box = QRect(below - wide, middle + 1, wide, high)  # on the second line, so the name keeps its room
                painter.setPen(Qt.NoPen)
                painter.setBrush(QColor(p.surface_alt))
                painter.drawRoundedRect(box, 4, 4)
                painter.setPen(QColor(getattr(p, role)))
                painter.drawText(box, Qt.AlignCenter, text)
                below = box.left() - 4

        left = rect.left() + 56
        width = right - left - 4
        font.setPixelSize(theme.font_px(14))
        font.setWeight(QFont.DemiBold)
        painter.setFont(font)
        painter.setPen(QColor(p.text))
        fm = painter.fontMetrics()
        title = fm.elidedText(row.title or "Untitled", Qt.ElideRight, width - (18 if row.favorite else 0))
        painter.drawText(QRect(left, middle - fm.height(), width, fm.height()), Qt.AlignLeft | Qt.AlignVCenter, title)
        if row.favorite:
            painter.drawPixmap(left + fm.horizontalAdvance(title) + 6, middle - fm.height() // 2 - 6,
                               icons.pixmap("star", p.accent_text, 12, fill=True))
        sub = row.subtitle
        if self.show_type:
            spec = REGISTRY.get(row.type_id)
            sub = " \u00b7 ".join(x for x in ((spec.label if spec else "Unreadable"), sub) if x)
        font.setWeight(QFont.Normal)
        font.setPixelSize(theme.font_px(12))
        painter.setFont(font)
        painter.setPen(QColor(p.text_muted))
        fm = painter.fontMetrics()
        width = below - left - 4
        painter.drawText(QRect(left, middle + 2, width, fm.height()), Qt.AlignLeft | Qt.AlignVCenter,
                         fm.elidedText(sub, Qt.ElideRight, width))
        painter.restore()

    def _button_at(self, option, index, pos: QPoint) -> Optional[tuple]:
        row = index.data(Qt.UserRole)
        rect = option.rect.adjusted(0, 1, -1, -1)
        return next((b for b in self._buttons(rect, row) if b[0].contains(pos)), None) if row else None

    def editorEvent(self, event, model, option, index):
        if event.type() in (QEvent.MouseButtonPress, QEvent.MouseButtonRelease, QEvent.MouseButtonDblClick) and \
                event.button() == Qt.LeftButton:
            hit = self._button_at(option, index, event.position().toPoint())
            if hit:
                if event.type() == QEvent.MouseButtonRelease:
                    self.on_copy(index.data(Qt.UserRole).entry_id, hit[1])
                return True  # a copy button never selects or opens the row
        return super().editorEvent(event, model, option, index)

    def helpEvent(self, event, view, option, index):
        hit = self._button_at(option, index, event.pos()) if index.isValid() else None
        if hit:
            QToolTip.showText(event.globalPos(), f"Copy {hit[3]}", view)
            return True
        return super().helpEvent(event, view, option, index)


class ItemList(QListView):
    """Several items are selected with Ctrl and Shift only. A click that slides onto the next row stays a click."""

    def mouseMoveEvent(self, event):
        if not event.buttons() & Qt.LeftButton:
            super().mouseMoveEvent(event)


# ---------------------------------------------------------------- detail pane

CAPTION = 112


def caption_and_value(caption: QLabel) -> QBoxLayout:
    """A layout for a caption and its value. ``set_narrow`` puts them side by side or on two lines."""
    box = QBoxLayout(QBoxLayout.LeftToRight)
    box.setSpacing(4)
    caption.setFixedWidth(theme.font_px(CAPTION))
    box.addWidget(caption)
    return box


def set_narrow(box: QBoxLayout, caption: QLabel, narrow: bool) -> None:
    box.setDirection(QBoxLayout.TopToBottom if narrow else QBoxLayout.LeftToRight)
    box.setSpacing(1 if narrow else 4)
    caption.setMinimumWidth(0 if narrow else theme.font_px(CAPTION))
    caption.setMaximumWidth(16777215 if narrow else theme.font_px(CAPTION))


class ValueRow(QWidget):
    """Label, value and actions on one line. Secrets stay masked until revealed."""

    def __init__(self, ctx, name: str, get: Callable[[], str], secret: bool = False, copyable: bool = True,
                 mono: bool = False, multiline: bool = False, shown: str = "", note: tuple = (),
                 extra: Optional[QWidget] = None):
        """``get`` fetches the value when it is needed. ``shown`` replaces it on screen (e.g. "ending 1111")."""
        super().__init__()
        self.ctx, self.name, self.get, self.secret = ctx, name, get, secret
        row = QHBoxLayout(self)
        row.setContentsMargins(16, 7, 8, 7)
        row.setSpacing(4)
        self.setMinimumHeight(FIELD_ROW)
        side = Qt.AlignTop if multiline else Qt.AlignVCenter
        self.caption = label(name, "muted", wrap=True)
        self.caption.setTextFormat(Qt.PlainText)
        self.pair = caption_and_value(self.caption)
        self.value = WrappedText("", "secret" if secret else "mono" if mono else "value")
        self.value.setAccessibleName(name)
        self.pair.addWidget(self.value, 1)
        self.pair.setAlignment(self.value, side)
        self.pair.setAlignment(self.caption, side)
        if multiline:
            self.pair.setContentsMargins(0, 7, 0, 7)
        row.addLayout(self.pair, 1)
        if note:
            row.addWidget(label(*note), 0, side)
            row.addSpacing(8)
        if extra is not None:
            row.addWidget(extra, 0, side)
        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self.mask)
        if secret:
            self.reveal_btn = icon_button("eye", f"Show {name.lower()}", self.toggle_reveal, size=16)
            row.addWidget(self.reveal_btn, 0, side)
            self._masked_text = f"{MASK}  {shown}" if shown else MASK
            self.value.setText(self._masked_text)
        else:
            self.value.setText(shown or get())
        if copyable:
            row.addWidget(icon_button("copy", f"Copy {name.lower()}", self.copy, size=16), 0, side)

    def set_narrow(self, narrow: bool):
        set_narrow(self.pair, self.caption, narrow)

    def toggle_reveal(self):
        if self._hide_timer.isActive():
            self.mask()
            return
        if not self.ctx.guard.require(SENSITIVE, self, f"show the {self.name.lower()}") or not alive(self):
            return
        self.value.setText(self.get())
        self.reveal_btn.setToolTip(f"Hide {self.name.lower()}")
        self.reveal_btn.setAccessibleName(f"Hide {self.name.lower()}")
        set_icon_name(self.reveal_btn, "eye-off", 16)
        self._hide_timer.start(int(self.ctx.settings.reveal_seconds) * 1000)

    def mask(self):
        self._hide_timer.stop()
        if self.secret and alive(self):
            self.value.setText(self._masked_text)
            set_icon_name(self.reveal_btn, "eye", 16)
            self.reveal_btn.setToolTip(f"Show {self.name.lower()}")
            self.reveal_btn.setAccessibleName(f"Show {self.name.lower()}")

    def copy(self):
        text = self.get()
        if self.secret:
            self.ctx.copy_secret(self, text, self.name)
        else:
            self.ctx.clipboard.copy(text, f"{self.name} copied", secret=False)


class FieldRow(ValueRow):
    """A row for one field of the item's type."""

    def __init__(self, view: "EntryDetail", spec: TypeSpec, f: schema.FieldSpec, text: str):
        self.f, self.spec = f, spec
        entry_id, ctx = view.entry_id, view.ctx
        secret = is_secret(spec.type_id, f)
        note, extra = (), None
        if f.generator:
            strength = strength_label(estimate_entropy(text))
            found = finding_badge(ctx.service.flags(entry_id))
            word, role = found[1:] if found else (strength, STRENGTH_ROLES[strength])  # strong is no comfort if it leaked
            note = (word, "error" if role == "danger" else role)
        if (spec.type_id, f.key) == ("credential", "url") and actions.web_address(text):
            extra = icon_button("external-link", "Open website", lambda: actions.open_website(text), size=16)
        super().__init__(
            ctx, f.label, lambda: ctx.service.value(entry_id, f.key), secret, f.copyable,
            mono=(spec.type_id, f.key) in (("crypto", "address"), ("document", "file_hash")),
            multiline=f.kind in (schema.MULTILINE, schema.SECRET_MULTILINE, schema.LINES) or "\n" in text,
            shown=f.display(text) if f.display else "", note=note, extra=extra)


class CountdownRing(QWidget):
    """Seconds left in the current code period, drawn as a shrinking ring."""

    def __init__(self, period: int, parent=None):
        super().__init__(parent)
        self.period, self.left = period, period
        self.setFixedSize(22, 22)

    def set_left(self, left: int):
        self.left = left
        self.setAccessibleName(f"{left} seconds left")
        self.update()

    def paintEvent(self, event):
        p = theme.current()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(self.rect()).adjusted(2.5, 2.5, -2.5, -2.5)
        painter.setPen(QPen(QColor(p.border), 2.5))
        painter.drawEllipse(rect)
        pen = QPen(QColor(p.danger if self.left <= 5 else p.accent), 2.5)
        pen.setCapStyle(Qt.RoundCap)
        painter.setPen(pen)
        painter.drawArc(rect, 90 * 16, int(360 * 16 * self.left / self.period))
        painter.end()


class TotpCard(QWidget):
    """The live two-factor code with a countdown, refreshed every second while visible."""

    def __init__(self, view: "EntryDetail", secret: str):
        super().__init__()
        self.view, self.entry_id = view, view.entry_id
        self.setMinimumHeight(FIELD_ROW)
        row = QHBoxLayout(self)
        row.setContentsMargins(16, 7, 8, 7)
        row.setSpacing(4)
        self.caption = label("2FA code", "muted")
        self.pair = caption_and_value(self.caption)
        row.addLayout(self.pair, 1)
        try:
            self.params = totp.parse(secret)
        except ValueError as exc:
            self.params = None
            self.pair.addWidget(label(f"No live code: {exc}.", "warning", wrap=True), 1)
            return
        live = QHBoxLayout()
        live.setSpacing(4)
        self.pair.addLayout(live, 1)
        self.code = label("", "code", selectable=True)
        live.addWidget(self.code)
        live.addSpacing(10)
        self.ring = CountdownRing(self.params.period)
        live.addWidget(self.ring)
        self.seconds = label("", "small")
        live.addSpacing(4)
        live.addWidget(self.seconds)
        live.addStretch(1)
        row.addWidget(icon_button("copy", "Copy 2FA code", self.copy, size=16))
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(1000)
        self.tick()

    def set_narrow(self, narrow: bool):
        set_narrow(self.pair, self.caption, narrow)

    def tick(self):
        value = totp.code(self.params)
        half = len(value) // 2
        self.code.setText(f"{value[:half]} {value[half:]}")
        left = totp.seconds_left(self.params)
        self.ring.set_left(left)
        self.seconds.setText(f"{left} s")

    def copy(self):
        actions.copy_code(self.view.ctx, self, self.entry_id)


class RowCard(QFrame):
    """A bordered group of rows with hairlines between them."""

    def __init__(self):
        super().__init__()
        self.setProperty("card", "true")
        self.box = QVBoxLayout(self)
        self.box.setContentsMargins(1, 1, 1, 1)
        self.box.setSpacing(0)

    def add(self, row: QWidget):
        if self.box.count():
            self.box.addWidget(divider())
        self.box.addWidget(row)


class PasswordHistory(RowCard):
    """Earlier passwords of a login, folded away until asked for."""

    def __init__(self, view: "EntryDetail", entry):
        super().__init__()
        self.view, self.entry_id = view, entry.entry_id
        count = len(entry.password_history)
        self.head = QPushButton()
        self.head.setProperty("variant", "row")
        self.head.setCursor(Qt.PointingHandCursor)
        self.head.setAccessibleName(plural(count, "previous password"))
        self.head.setFixedHeight(FIELD_ROW)
        inner = QHBoxLayout(self.head)
        inner.setContentsMargins(16, 0, 14, 0)
        inner.setSpacing(10)
        self.arrow = IconLabel("chevron-right", 15, "text_muted")
        when = local_time(datetime.fromisoformat(entry.password_history[0]["changed"]))
        parts = [(IconLabel("history", 16, "text_muted"), 0),
                 (label(plural(count, "previous password")), 0),
                 (ElidedLabel(f"Last changed {when:%d %b %Y}", "small"), 1), (self.arrow, 0)]
        parts[2][0].setAlignment(Qt.AlignRight)
        for widget, stretch in parts:
            widget.setAttribute(Qt.WA_TransparentForMouseEvents)
            inner.addWidget(widget, stretch)
        self.head.clicked.connect(self.toggle)
        self.box.addWidget(self.head)
        self.body: Optional[QWidget] = None

    def _old(self, index: int) -> str:
        entry = self.view.ctx.service.entry(self.entry_id)
        history = (entry.password_history if entry else None) or []
        return history[index]["password"] if index < len(history) else ""

    def toggle(self):
        if self.body is not None:
            self.body.hide()
            self.body.deleteLater()
            self.body = None
            self.arrow.set_icon("chevron-right")
            return
        entry = self.view.ctx.service.entry(self.entry_id)
        if entry is None:
            return
        self.arrow.set_icon("chevron-down")
        self.body = QWidget()
        col = QVBoxLayout(self.body)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)
        for i, old in enumerate(entry.password_history or []):
            col.addWidget(divider())
            when = local_time(datetime.fromisoformat(old["changed"]))
            row = ValueRow(self.view.ctx, "Old password", lambda i=i: self._old(i), secret=True,
                           note=(f"until {when:%d %b %Y}", "small"))
            row.set_narrow(self.view.narrow)
            col.addWidget(row)
        col.addWidget(divider())
        foot = QHBoxLayout()
        foot.setContentsMargins(16, 8, 8, 8)
        foot.addWidget(label("The last 10 are kept.", "small"), 1)
        foot.addWidget(button("Clear history", "link", on_click=self.clear))
        col.addLayout(foot)
        self.box.addWidget(self.body)

    def clear(self):
        ctx = self.view.ctx
        if ctx.guard.require(SENSITIVE, self, "clear the password history"):
            ctx.service.clear_password_history(
                self.entry_id, lambda _: ctx.toast("Password history cleared"),
                lambda e: message(ctx.window, "Could not clear the history", str(e), "error"))


class EntryDetail(QWidget):
    def __init__(self, ctx, entries_view: "EntriesView"):
        super().__init__()
        self.ctx = ctx
        self.entries_view = entries_view
        self.entry_id: Optional[str] = None
        self.narrow = False
        self.avatar: Optional[QWidget] = None
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setFocusPolicy(Qt.NoFocus)
        outer.addWidget(self.scroll)
        self.clear()

    def clear(self):
        self.entry_id = self.avatar = None
        self.scroll.setWidget(self.entries_view.empty_state())

    def show_several(self, rows: List[EntrySummary]):
        """No item is open while several are selected, so nothing secret can be copied or edited by accident."""
        self.entry_id = self.avatar = None
        panel = SelectionPanel(self.ctx, self.entries_view, rows)
        side = 18 if self._is_narrow() else 32
        panel.layout().setContentsMargins(side, 28, side, 28)
        panel.setMaximumWidth(860)
        self.scroll.setWidget(panel)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.narrow != self._is_narrow() and self.entry_id:
            self._fit(self.scroll.widget())

    def _is_narrow(self) -> bool:
        return self.width() < theme.font_px(520)

    def _fit(self, body: QWidget):
        """In a narrow pane put values under their captions, so every button stays in view."""
        self.narrow = self._is_narrow()
        side = 18 if self.narrow else 32
        body.layout().setContentsMargins(side, 28, side, 28)
        self.avatar.setVisible(not self.narrow)  # the list next to it shows the same tile
        for kind in (ValueRow, TotpCard):
            for row in body.findChildren(kind):
                row.set_narrow(self.narrow)

    def show_entry(self, entry_id: str):
        entry = self.ctx.service.entry(entry_id)
        if entry is None:
            self.clear()
            return
        fresh = entry_id != self.entry_id
        position = self.scroll.verticalScrollBar().value()
        self.entry_id = entry_id
        spec = spec_for(entry)
        body = QWidget()
        col = QVBoxLayout(body)
        col.setSpacing(20)
        col.addLayout(self._header(entry, spec))
        if spec is None:
            col.addWidget(Banner(
                "This item was written by a newer version of Faraday, or some of its fields could not be read. "
                "It is kept exactly as it is and saved back unchanged. Update Faraday to view or edit it.",
                "warning", "triangle-alert"))
        else:
            for card in self._cards(entry, spec):
                col.addWidget(card)
            if getattr(entry, "password_history", None):
                col.addWidget(PasswordHistory(self, entry))
        created = local_time(entry.created)
        dates = [f"Created {created:%d %b %Y}." if created else "",
                 f"Updated {relative(entry.modified)}." if entry.modified else ""]
        col.addWidget(label(" ".join(d for d in dates if d), "small"))
        col.addStretch(1)
        body.setMaximumWidth(860)
        self._fit(body)
        self.scroll.setWidget(body)
        if fresh:
            motion.fade_in(body)
        else:
            self.scroll.verticalScrollBar().setValue(position)

    def _header(self, entry, spec) -> QHBoxLayout:
        head = QHBoxLayout()
        head.setSpacing(6)
        title = schema.entry_title(entry)
        self.avatar = QWidget()
        holder = QHBoxLayout(self.avatar)
        holder.setContentsMargins(0, 0, 10, 0)
        holder.addWidget(Avatar(title, 56, "" if spec else "file-question"))
        head.addWidget(self.avatar, 0, Qt.AlignTop)
        titles = QVBoxLayout()
        titles.setSpacing(6)
        heading = WrappedText(title, "title")
        heading.setAccessibleName("Title")
        titles.addWidget(heading)
        chips = FlowLayout()
        chips.addWidget(chip(spec.label if spec else "Unreadable item"))
        for tag in (entry.tags or [])[:6] if spec else []:
            tag_chip = chip(f"# {tag}" if len(tag) <= 24 else f"# {tag[:23]}\u2026", "tag")
            tag_chip.setTextFormat(Qt.PlainText)
            tag_chip.setToolTip(tag)
            chips.addWidget(tag_chip)
        titles.addLayout(chips)
        head.addLayout(titles, 1)
        if spec:
            star = icon_button("star", "Remove from favourites" if entry.favorite else "Add to favourites",
                               self.toggle_favorite)
            p = theme.current()
            star.setIcon(icons.icon("star", p.accent_text if entry.favorite else p.text_muted, 18,
                                    fill=bool(entry.favorite)))
            self.star = star
            more = icon_button("ellipsis", "More actions")
            more.clicked.connect(lambda: self._more_menu(more))
            for w in (star, button("Edit", "", "pencil", self.edit), more):
                head.addWidget(w, 0, Qt.AlignTop)
        return head

    def _cards(self, entry, spec) -> List[RowCard]:
        main, more = RowCard(), RowCard()
        title = schema.entry_title(entry)
        for f in spec.visible_fields:
            text = schema.to_text(f, getattr(entry, f.key, None))
            if not text.strip() or (f.key in ("site_note", "title") and text.strip() == title):
                continue  # empty, or already the heading
            if f.key == "totp_secret":
                main.add(TotpCard(self, text))
                if spec.type_id != "two_factor":
                    continue  # the code is what matters on a login; the secret itself is in the editor
            wide = f.kind == schema.MULTILINE
            (more if wide else main).add(FieldRow(self, spec, f, text))
        for i, custom in enumerate(entry.custom_fields or []):
            more.add(ValueRow(self.ctx, custom["label"] or "Field", lambda i=i: self._custom(i),
                              secret=bool(custom.get("secret")), multiline="\n" in custom["value"]))
        return [card for card in (main, more) if card.box.count()]

    def _custom(self, index: int) -> str:
        entry = self.ctx.service.entry(self.entry_id) if self.entry_id else None
        fields = (entry.custom_fields if entry else None) or []
        return fields[index]["value"] if index < len(fields) else ""

    # ---------------------------------------------------------------- actions

    def _entry(self):
        return self.ctx.service.entry(self.entry_id) if self.entry_id else None

    def add_actions(self, menu: QMenu):
        """What the open item can do besides showing itself: the menu of its row in the list."""
        entry, ctx = self._entry(), self.ctx
        spec, entry_id = spec_for(entry), self.entry_id
        main = spec.primary_secret or spec.primary_copy
        live = actions.current_code(entry) is not None
        for key in dict.fromkeys(k for k in (spec.primary_copy, spec.primary_secret) if k and getattr(entry, k, None)):
            hint = "\tCtrl+C" if key == main and not (live and spec.type_id == "two_factor") else ""
            menu.addAction(icons.icon("copy", size=16), f"Copy {lowered(spec.field(key).label)}{hint}",
                           lambda k=key: actions.copy_field(ctx, self, entry_id, k))
        if live:
            hint = "\tCtrl+C" if spec.type_id == "two_factor" else ""
            menu.addAction(icons.icon("copy", size=16), f"Copy 2FA code{hint}", lambda: actions.copy_code(ctx, self, entry_id))
        if spec.type_id == "credential" and actions.web_address(entry.url):
            menu.addAction(icons.icon("external-link", size=16), "Open website", lambda: actions.open_website(entry.url))
        menu.addSeparator()
        menu.addAction(icons.icon("pencil", size=16), "Edit\tF2", self.edit)
        menu.addAction(icons.icon("star", size=16, fill=bool(entry.favorite)),
                       "Remove from favourites" if entry.favorite else "Add to favourites", self.toggle_favorite)
        self._add_last(menu, entry, "\tDel")

    def _add_last(self, menu: QMenu, entry, hint: str = ""):
        if entry.get_entry_type() == "document":
            menu.addAction(icons.icon("download", size=16), "Export a copy", self.export_document)
        menu.addSeparator()
        menu.addAction(icons.icon("trash-2", theme.current().danger, 16), f"Move to trash{hint}", self.delete)

    def _more_menu(self, anchor: QWidget):
        entry = self._entry()
        if entry is None:
            return
        menu = QMenu(self)
        self._add_last(menu, entry)
        menu.exec(anchor.mapToGlobal(QPoint(0, anchor.height() + 4)))
        menu.deleteLater()

    def toggle_favorite(self):
        entry = self._entry()
        if entry is not None and spec_for(entry):
            self.ctx.service.set_favorite(
                self.entry_id, not entry.favorite, None,
                lambda e: message(self.ctx.window, "Could not save", str(e), "error"))

    def edit(self, focus: str = ""):
        if self.entry_id:
            edit_entry(self.ctx, self, self.entry_id, self.entries_view.select, focus if isinstance(focus, str) else "")

    def delete(self):
        entry = self._entry()
        if not entry or spec_for(entry) is None or not self.ctx.guard.require(SENSITIVE, self, "delete this item"):
            return
        self.ctx.service.move_to_trash(
            self.entry_id, lambda _: self.ctx.toast("Moved to trash"),
            lambda e: message(self.ctx.window, "Could not delete", str(e), "error"))

    def export_document(self):
        entry = self._entry()
        if not entry or not self.ctx.guard.require(SENSITIVE, self, "export this document"):
            return
        dest, _ = QFileDialog.getSaveFileName(self.window(), "Export document",
                                              os.path.join(os.path.expanduser("~"), "Downloads", entry.filename))
        if not dest or not alive(self) or not self.ctx.service.is_unlocked:
            return  # cancelled, or the vault locked while the dialog was open
        self.ctx.service.export_document(
            entry.entry_id, dest,
            lambda _: self.ctx.toast("Document exported and verified"),
            lambda e: message(self.window(), "Export failed", str(e), "error"))


# ---------------------------------------------------------------- editor

def edit_entry(ctx, parent: QWidget, entry_id: str, on_saved: Optional[Callable] = None, focus: str = "") -> None:
    """Open the editor for an item, after the PIN guard, with the cursor in the field ``focus``."""
    entry = ctx.service.entry(entry_id)
    spec = spec_for(entry) if entry else None
    if not spec or not ctx.guard.require(SENSITIVE, parent, "edit this item"):
        return
    entry = ctx.service.entry(entry_id)  # read again: a PIN prompt may have been open for a while
    if entry is None or not alive(parent):
        return
    EntryEditor(parent.window(), ctx, spec, entry, on_saved=on_saved, focus=focus).exec()


class CustomFields(QWidget):
    """Extra label and value pairs the user adds to an item."""

    def __init__(self, fields: List[dict]):
        super().__init__()
        self.rows: List[dict] = []
        self.col = QVBoxLayout(self)
        self.col.setContentsMargins(0, 0, 0, 0)
        self.col.setSpacing(6)
        for f in fields:
            self.add(f)
        self.add_btn = button("Add a field", "link", "plus", lambda: self.add({}).get("name").setFocus())
        self.col.addWidget(self.add_btn, 0, Qt.AlignLeft)

    def add(self, stored: dict) -> dict:
        holder = QWidget()
        line = QHBoxLayout(holder)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(6)
        name = QLineEdit(stored.get("label", ""))
        name.setPlaceholderText("Label")
        name.setAccessibleName("Field label")
        name.setFixedWidth(130)
        value = QPlainTextEdit(stored["value"]) if "\n" in stored.get("value", "") else QLineEdit(stored.get("value", ""))
        value.setPlaceholderText("Value")
        value.setAccessibleName("Field value")
        if isinstance(value, QPlainTextEdit):
            value.setFixedHeight(84)
        hide = QCheckBox("Secret")
        if isinstance(value, QLineEdit):
            hide.toggled.connect(lambda on: value.setEchoMode(QLineEdit.Password if on else QLineEdit.Normal))
        hide.setChecked(bool(stored.get("secret")))
        row = {"stored": stored, "name": name, "value": value, "secret": hide, "holder": holder}
        for w in (name, value, hide, icon_button("x", "Remove this field", lambda: self.remove(row), size=16)):
            line.addWidget(w, 1 if w is value else 0)
        self.col.insertWidget(len(self.rows), holder)
        self.rows.append(row)
        return row

    def remove(self, row: dict):
        self.rows.remove(row)
        row["holder"].hide()
        row["holder"].deleteLater()

    def values(self) -> List[dict]:
        out = []
        for row in self.rows:
            value = row["value"]
            text = value.toPlainText() if isinstance(value, QPlainTextEdit) else value.text()
            name = row["name"].text().strip()
            if name or text:
                out.append({**row["stored"], "label": name, "value": text, "secret": row["secret"].isChecked()})
        return out


class EntryEditor(FaradayDialog):
    def __init__(self, parent, ctx, spec: TypeSpec, existing=None, on_saved=None, focus: str = "",
                 tags: Optional[List[str]] = None):
        super().__init__(parent, f"Edit {lowered(spec.label)}" if existing else f"New {lowered(spec.label)}", 560)
        self.ctx, self.spec, self.existing, self.on_saved = ctx, spec, existing, on_saved
        self._warned = False
        values = spec.values(existing) if existing else {}
        self.body.addWidget(label(self.windowTitle(), "page"))
        self.banner = Banner("", "danger", "circle-alert")
        self.banner.hide()
        self.body.addWidget(self.banner)

        form = QWidget()
        fcol = QVBoxLayout(form)
        fcol.setContentsMargins(0, 0, 6, 0)
        fcol.setSpacing(4)
        self.inputs, self.messages = {}, {}
        for f in spec.editable_fields:
            fcol.addWidget(label(f.label + (" (required)" if spec.must_have(f) else ""), "overline"))
            widget = self._make_input(f, values.get(f.key, ""))
            widget.setAccessibleName(f.label + (", required" if spec.must_have(f) else ""))
            (widget.currentTextChanged if isinstance(widget, QComboBox) else widget.textChanged).connect(self._edited)
            self.inputs[f.key] = widget
            fcol.addWidget(widget)
            msg = label("", "error", wrap=True)
            msg.hide()
            self.messages[f.key] = msg
            fcol.addWidget(msg)
            fcol.addSpacing(8)
        fcol.addWidget(label("Tags", "overline"))
        self.tags = tag_edit(ctx.service.tags(), (existing.tags if existing else tags) or [])
        fcol.addWidget(self.tags)
        fcol.addSpacing(8)
        fcol.addWidget(label("Custom fields", "overline"))
        self.custom = CustomFields((existing.custom_fields if existing else None) or [])
        fcol.addWidget(self.custom)
        fcol.addStretch(1)
        self.scroll = scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setWidget(form)
        scroll.setMinimumHeight(min(540, 200 + 66 * len(self.inputs)))
        self.body.addWidget(scroll, 1)

        self.add_button("Cancel", "ghost", self.reject)
        self.save_btn = self.add_button("Save", "primary", self._save, default=True)
        first = self.inputs.get(focus) or next(iter(self.inputs.values()), None)
        if first:
            first.setFocus()
            QTimer.singleShot(0, lambda: alive(self) and scroll.ensureWidgetVisible(first))
        self._before = self._typed()

    def _typed(self) -> tuple:
        return [self._read(w) for w in self.inputs.values()], self.tags.text(), self.custom.values()

    def _edited(self, *_):
        """A changed field needs its warnings looked at again."""
        self._warned = False
        self.save_btn.setText("Save")

    def reject(self):
        """Esc, Cancel and the close button. Asks before dropping changes, unless the vault has locked."""
        if self.ctx.service.is_unlocked and self.save_btn.isEnabled() and self._typed() != self._before:
            if not confirm(self, "Discard your changes?", "What you typed in this window has not been saved.",
                           "Discard", danger=True, cancel_text="Keep editing") or not alive(self):
                return
        super().reject()

    def _reveal(self, key: str, focus: bool):
        """Bring a field and the message under it into view."""
        if focus:
            self.inputs[key].setFocus()

        def scroll():
            if alive(self):
                for widget in (self.messages[key], self.inputs[key]):
                    self.scroll.ensureWidgetVisible(widget, 0, 30)
        QTimer.singleShot(0, scroll)  # once the message has its place in the layout

    def _make_input(self, f, value: str) -> QWidget:
        if f.kind == schema.SECRET:
            w = SecretLineEdit(f.placeholder, generator=f.generator, meter=f.generator)
            w.setText(value)
            return w
        if f.kind in (schema.MULTILINE, schema.SECRET_MULTILINE, schema.LINES):
            w = QPlainTextEdit(value)
            w.setPlaceholderText(f.placeholder)
            w.setTabChangesFocus(True)
            w.setFixedHeight(150 if f.kind == schema.SECRET_MULTILINE else 84)
            if f.kind != schema.MULTILINE:
                w.setProperty("mono", "true")
            return w
        if f.kind == schema.CHOICE:
            w = QComboBox()
            w.setEditable(True)
            w.addItems(list(f.choices))
            w.setCurrentText(value or (f.choices[0] if f.choices else ""))
            return w
        w = QLineEdit(value)
        w.setPlaceholderText(f.placeholder)
        if f.kind == schema.INT:
            w.setMaximumWidth(140)
        return w

    @staticmethod
    def _read(w) -> str:
        if isinstance(w, SecretLineEdit):
            return w.text()
        if isinstance(w, QPlainTextEdit):
            return w.toPlainText()
        if isinstance(w, QComboBox):
            return w.currentText()
        return w.text()

    def _set_state(self, key: str, text: str, role: str):
        msg = self.messages[key]
        msg.setText(text)
        msg.setProperty("role", role)
        theme.repolish(msg)
        msg.setVisible(bool(text))
        target = self.inputs[key].edit if isinstance(self.inputs[key], SecretLineEdit) else self.inputs[key]
        target.setProperty("invalid", "true" if role == "error" and text else "false")
        theme.repolish(target)

    def _save(self):
        values = {k: self._read(w) for k, w in self.inputs.items()}
        errors, warnings = self.spec.validate(values)
        if self.existing is None and "password" in self.spec.any_of and not values["password"]:
            warnings.setdefault("password", "No password entered")
        for key in self.inputs:
            if key in errors:
                self._set_state(key, errors[key], "error")
            elif key in warnings:
                self._set_state(key, warnings[key], "warning")
            else:
                self._set_state(key, "", "error")
        first = next((key for key in self.inputs if key in (errors or warnings)), None)
        if errors:
            if first:
                self._reveal(first, focus=True)
            return
        if warnings and not self._warned:
            self._warned = True
            self.save_btn.setText("Save anyway")
            if first:
                self._reveal(first, focus=False)
            return
        values["tags"] = self.tags.text()
        values["custom_fields"] = self.custom.values()
        try:
            entry = self.spec.build(values, existing=self.existing)
        except ValueError as exc:
            self.banner.set(str(exc), "danger")
            self.banner.show()
            return
        self.save_btn.setEnabled(False)

        def done(entry_id):
            if alive(self):
                self.accept()
            self.ctx.toast("Saved")
            if self.on_saved:
                self.on_saved(entry_id)

        def failed(exc):
            if not alive(self):
                return
            self.save_btn.setEnabled(True)
            self.banner.set(f"Could not save: {exc}", "danger")
            self.banner.show()
        if self.existing is not None:
            self.ctx.service.update(entry, done, failed)
        else:
            self.ctx.service.add(entry, done, failed)


class DocumentAddDialog(FaradayDialog):
    def __init__(self, parent, ctx, path: str, on_saved=None):
        super().__init__(parent, "Add document", 460)
        self.ctx, self.path, self.on_saved = ctx, path, on_saved
        size = os.path.getsize(path)
        self.body.addWidget(label("Add document", "page"))
        self.body.addWidget(label(f"{os.path.basename(path)}  ({size / 1048576:.2f} MB)", "muted"))
        self.body.addWidget(Banner("The file is encrypted into the vault. The original stays where it is; "
                                   "delete it yourself if it should only exist in Faraday.", "info"))
        self.body.addWidget(label("Category", "overline"))
        self.category = QComboBox()
        self.category.setEditable(True)
        self.category.setAccessibleName("Category")
        self.category.addItems(list(schema.DOCUMENT_CATEGORIES))
        self.body.addWidget(self.category)
        self.body.addWidget(label("Note", "overline"))
        self.note = QLineEdit()
        self.note.setAccessibleName("Note")
        self.body.addWidget(self.note)
        self.error = label("", "error", wrap=True)
        self.error.hide()
        self.body.addWidget(self.error)
        self.add_button("Cancel", "ghost", self.reject)
        self.ok = self.add_button("Encrypt and add", "primary", self._save, default=True)

    def _save(self):
        self.ok.setEnabled(False)
        self.ok.setText("Encrypting...")

        def done(entry_id):
            if alive(self):
                self.accept()
            self.ctx.toast("Document added")
            if self.on_saved:
                self.on_saved(entry_id)

        def failed(exc):
            if alive(self):
                self.ok.setEnabled(True)
                self.ok.setText("Encrypt and add")
                self.error.setText(f"Could not add the document: {exc}")
                self.error.show()
        self.ctx.service.add_document(self.path, self.category.currentText().strip() or "General",
                                      self.note.text().strip(), done, failed)


# ---------------------------------------------------------------- page

class EntriesView(Page):
    """``key`` is a type id, "all", "favorites" or "tag:<name>"."""

    def __init__(self, ctx, key: str = "all", parent=None):
        super().__init__(ctx, parent)
        self.key = key
        self.spec: Optional[TypeSpec] = REGISTRY.get(key)
        self.tag = key[len(TAG):] if key.startswith(TAG) else None
        self.title = (self.spec.plural if self.spec else f"#{self.tag}" if self.tag
                      else "Favourites" if key == "favorites" else "All items")
        self._all: List[EntrySummary] = []
        self._syncing = False

        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.pane = left = QFrame()
        left.setObjectName("ListPane")
        left.setFixedWidth(LIST_PANE)
        lcol = QVBoxLayout(left)
        lcol.setContentsMargins(12, 18, 12, 8)
        lcol.setSpacing(10)
        head = QHBoxLayout()
        head.setContentsMargins(10, 0, 4, 0)
        head.setSpacing(4)
        self.name = name = ElidedLabel(self.title, "page")
        name.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Preferred)
        name.setToolTip(self.title)
        head.addWidget(name)
        head.addSpacing(4)
        self.count = label("", "muted")
        head.addWidget(self.count)
        head.addStretch(1)
        self.filter_btn = icon_button("search", "Filter this list (Ctrl+F)", self.show_filter, size=16)
        head.addWidget(self.filter_btn)
        self.sort_btn = icon_button("arrow-up-down", "Sort", self._sort_menu, size=16)
        head.addWidget(self.sort_btn)
        head.addSpacing(4)
        self.new_btn = button("New", "primary", "plus", self.new_entry, "New item (Ctrl+N)")
        self.new_btn.setAccessibleName("New item")
        head.addWidget(self.new_btn)
        lcol.addLayout(head)
        self.filter = QLineEdit()
        self.filter.setPlaceholderText("Filter by name, tag or any field that is not secret")
        self.filter.setAccessibleName("Filter")
        self.filter.setClearButtonEnabled(True)
        self.filter.textChanged.connect(self._filter_changed)
        self.filter.installEventFilter(self)
        self.filter.hide()
        lcol.addWidget(self.filter)

        self.model = EntryListModel(self)
        self.list = ItemList()
        self.list.setProperty("bare", "true")
        self.list.setAccessibleName(self.title)
        self.list.setModel(self.model)
        self.list.setItemDelegate(EntryDelegate(self.spec is None, ctx.service.flags, self._copy, self.list))
        self.list.setMouseTracking(True)
        self.list.setUniformItemSizes(True)
        self.list.setVerticalScrollMode(QListView.ScrollPerPixel)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.setSelectionMode(QListView.ExtendedSelection)
        self.list.selectionModel().selectionChanged.connect(self._selection_changed)
        self.list.activated.connect(lambda idx: self.detail.edit())
        self.list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._item_menu)
        self.list.installEventFilter(self)
        lcol.addWidget(self.list, 1)
        outer.addWidget(left)
        self.detail = EntryDetail(ctx, self)
        outer.addWidget(self.detail, 1)
        ctx.service.entriesChanged.connect(self._on_entries_changed)
        theme.bus.theme_changed.connect(self._on_entries_changed)
        theme.follow(self.list, QListView.doItemsLayout)  # rows are as tall as the text needs

    def resizeEvent(self, event):
        super().resizeEvent(event)
        width = max(LIST_PANE_MIN, min(LIST_PANE, round(self.width() * 0.39)))
        if width != self.pane.width():
            self.pane.setFixedWidth(width)
            roomy = width > LIST_PANE - 40
            self.new_btn.setText("New" if roomy else "")
            set_button_icon(self.new_btn)  # without text the icon needs no gap
        self._fit_head()

    def _fit_head(self):
        """The title is shown whole for as long as it can be: first the count makes room, which the sidebar has too,
        then the title gets smaller. While a filter is on, the count stays."""
        buttons = [self.filter_btn, self.sort_btn] + ([self.new_btn] if not self.new_btn.isHidden() else [])
        room = self.pane.width() - 24 - 14 - 8 - sum(b.sizeHint().width() + 4 for b in buttons)

        def wide(role: str) -> int:
            font = QFont(self.name.font())
            font.setPixelSize(theme.font_px(TYPE[role]))
            font.setWeight(QFont.DemiBold)
            return QFontMetrics(font).horizontalAdvance(self.title) + 2
        text = self.count.text()
        count = self.count.sizeHint().width() + 8 if text else 0
        keep = " " in text  # "3 of 18"
        show = bool(text) and (keep or wide("page") + count <= room)
        role = "page" if wide("page") + (count if show else 0) <= room else "heading"
        self.count.setVisible(show)
        if self.name.property("role") != role:
            self.name.setProperty("role", role)
            theme.repolish(self.name)

    def empty_state(self) -> QWidget:
        needle = self.filter.text().strip()
        if self._all and needle and not self.model.rows:
            shown = needle if len(needle) <= 40 else needle[:39] + "\u2026"
            return EmptyState("search", f"Nothing matches \"{shown}\"", "The filter looks at names, tags and every field "
                              "that is not secret.", button("Clear filter", on_click=self._hide_filter))
        if self._all:
            what = lowered(self.spec.label) if self.spec else "item"
            return EmptyState(self.spec.icon if self.spec else "layers", f"Select {'an' if what[0] in 'aeiouA' else 'a'} {what}",
                              "Its details appear here.\nHold Ctrl or Shift to select several.")
        if self.spec:
            text = f"Add {lowered(self.spec.label)}" if self.spec.creatable else "Add a file"
            return EmptyState(self.spec.icon, f"No {lowered(self.spec.plural)} yet", self.spec.description,
                              button(text, "primary", "plus", self.new_entry))
        if self.key == "favorites":
            return EmptyState("star", "No favourites yet", "Star the items you use most and they show up here and on Home.")
        add = button("New item", "primary", "plus")
        add.clicked.connect(lambda: new_item_menu(self.ctx, add))
        return EmptyState("layers", "This vault is empty", "Add your first item, or bring your passwords in from "
                          "another manager under Tools.", add)

    # ---------------------------------------------------------------- data

    def on_show(self, entry_id: Optional[str] = None):
        self.reload(select=entry_id)
        self.list.setFocus()

    def _on_entries_changed(self):
        if alive(self) and self.isVisible():
            self.reload()

    def _belongs(self, row: EntrySummary) -> bool:
        if self.key == "favorites":
            return row.favorite
        return self.tag is None or any(t.casefold() == self.tag.casefold() for t in row.tags)

    def reload(self, select: Optional[str] = None):
        if not self.ctx.service.is_unlocked:
            return
        rows = [r for r in self.ctx.service.summaries(self.spec.type_id if self.spec else None) if self._belongs(r)]
        sort = self.ctx.settings.list_sort
        if sort != "name":
            rows.sort(key=lambda r: getattr(r, sort) or datetime.min, reverse=True)
        self._all = rows
        self._apply_filter(select=select, changed=True)

    def _filter_changed(self, text: str):
        if text:
            self.filter.show()
        self._apply_filter()

    def _apply_filter(self, select: Optional[str] = None, changed: bool = False):
        """Fill the list. ``changed`` means the items themselves may differ, so the open one is redrawn too."""
        chosen = self.selected_rows()
        before = self.model.row_of(chosen[0].entry_id) if chosen else -1
        select = select or self.detail.entry_id
        needle = self.filter.text().strip().lower()
        rows = [r for r in self._all if needle in r.search_text] if needle else self._all
        self._syncing, several = True, False
        try:
            self.model.set_rows(rows)
            if not select and len(chosen) > 1:  # keep what is still in the list, and only that
                ids = {r.entry_id for r in chosen}
                left = [i for i, r in enumerate(rows) if r.entry_id in ids]
                if len(left) > 1:
                    if len(self.selected_rows()) != len(left):  # the list was filled anew
                        self._select_rows(left)
                    several = True
                elif left:
                    select = rows[left[0]].entry_id
            row = self.model.row_of(select) if select else -1
            if not several and row < 0 <= before and changed and rows and all(r.entry_id != select for r in self._all):
                row = min(before, len(rows) - 1)  # the open item was deleted: go on with the next one
                select = rows[row].entry_id
            if row >= 0 and [r.entry_id for r in self.selected_rows()] != [select]:
                self._select_rows([row])
        finally:
            self._syncing = False
        total = len(self._all)
        self.count.setText(f"{len(rows)} of {total}" if len(rows) != total else str(total) if total else "")
        self.new_btn.setVisible(bool(total) or self.key == "favorites")  # an empty list has its own, beside it
        self._fit_head()
        if several:
            self.detail.show_several(self.selected_rows())
        elif row < 0:
            self.detail.clear()
        elif changed or self.detail.entry_id != select:
            self.detail.show_entry(select)

    def selected_rows(self) -> List[EntrySummary]:
        """The selected items, in the order of the list."""
        rows = self.model.rows
        return [rows[i] for i in sorted(index.row() for index in self.list.selectionModel().selectedRows()) if i < len(rows)]

    def _select_rows(self, numbers: List[int]):
        """Select exactly these rows, whatever keys are held down, and make the first one current."""
        syncing, self._syncing = self._syncing, True
        first, chosen, model = numbers[0], QItemSelection(), self.list.selectionModel()
        if len(self.model.rows) > 1:
            # Qt lets Shift start from the last row reached by mouse or arrow key and has no call to change that.
            # So arrive by arrow key, or Shift would still reach back to a row chosen long before.
            model.setCurrentIndex(self.model.index(first - 1 if first else 1), QItemSelectionModel.NoUpdate)
            self.list.keyPressEvent(QKeyEvent(QEvent.KeyPress, Qt.Key_Down if first else Qt.Key_Up, Qt.NoModifier))
        for number in numbers:
            index = self.model.index(number)
            chosen.select(index, index)
        model.setCurrentIndex(self.model.index(first), QItemSelectionModel.NoUpdate)
        model.select(chosen, QItemSelectionModel.ClearAndSelect)
        self._syncing = syncing

    def _selection_changed(self, *_):
        if self._syncing:
            return
        rows = self.selected_rows()
        if len(rows) > 1:
            self.detail.show_several(rows)
        elif rows:
            self.detail.show_entry(rows[0].entry_id)
        else:
            self.detail.clear()

    def select(self, entry_id: str):
        if self.filter.text() and self.model.row_of(entry_id) < 0:
            self.filter.clear()
        self.reload(select=entry_id)

    # ---------------------------------------------------------------- filter and sort

    def show_filter(self):
        self.filter.show()
        self.filter.setFocus()
        self.filter.selectAll()

    def _hide_filter(self):
        self.filter.clear()
        self.filter.hide()
        self.list.setFocus()

    def eventFilter(self, obj, event):
        if event.type() == QEvent.KeyPress:
            if obj is self.filter and event.key() == Qt.Key_Escape:
                self._hide_filter()
                return True
            if obj is self.filter and event.key() in (Qt.Key_Down, Qt.Key_Return, Qt.Key_Enter):
                self.list.setFocus()
                if not self.list.currentIndex().isValid() and self.model.rows:
                    self._select_rows([0])
                    self._selection_changed()
                return True
            if obj is self.list and event.key() == Qt.Key_Escape and len(self.selected_rows()) > 1:
                current, chosen = self.list.currentIndex(), self.list.selectionModel()
                self._select_rows([current.row() if chosen.isSelected(current) else chosen.selectedRows()[0].row()])
                self._selection_changed()
                return True
            if obj is self.list and event.matches(QKeySequence.Copy):
                self.copy_primary()  # Qt would copy the title
                return True
            typed = event.text()
            if obj is self.list and typed and typed.isprintable() and not typed.isspace() and \
                    not event.modifiers() & (Qt.ControlModifier | Qt.AltModifier):
                self.filter.show()  # typing in the list starts filtering it
                self.filter.setFocus()
                self.filter.setText(self.filter.text() + typed)
                return True
        return super().eventFilter(obj, event)

    def _item_menu(self, pos: QPoint):
        """The right mouse button, or the menu key, on the selected items."""
        index = self.list.indexAt(pos)
        if not index.isValid():
            return
        if not self.list.selectionModel().isSelected(index):
            self._select_rows([index.row()])
            self._selection_changed()
        menu, panel = QMenu(self), self.detail.scroll.widget()
        if isinstance(panel, SelectionPanel):
            for key, text, icon_name, act in panel.actions_:
                if key == "trash":
                    menu.addSeparator()
                ink = theme.current().danger if key == "trash" else None
                menu.addAction(icons.icon(icon_name, ink, 16, fill=key == "unstar"),
                               text + ("\tDel" if key == "trash" else ""), act)
        elif self.detail.entry_id and spec_for(self.ctx.service.entry(self.detail.entry_id)):
            self.detail.add_actions(menu)
        if menu.actions():
            self._open_menu(menu, self.list.viewport().mapToGlobal(pos))

    def _open_menu(self, menu: QMenu, at: QPoint):
        menu.exec(at)
        if alive(menu):
            menu.deleteLater()

    def _sort_menu(self):
        menu = QMenu(self)
        for key, text in SORTS:
            action = menu.addAction(text, lambda k=key: self._set_sort(k))
            action.setCheckable(True)
            action.setChecked(self.ctx.settings.list_sort == key)
        menu.exec(self.sort_btn.mapToGlobal(QPoint(0, self.sort_btn.height() + 4)))
        menu.deleteLater()

    def _set_sort(self, key: str):
        from ...settings import save_settings
        self.ctx.settings.list_sort = key
        save_settings(self.ctx.settings)  # nothing else to apply, so no theme rebuild
        self.reload()

    # ---------------------------------------------------------------- commands (also used by shortcuts)

    def new_entry(self):
        if self.spec is None:
            new_item_menu(self.ctx, self.new_btn)
            return
        if not self.spec.creatable:
            path, _ = QFileDialog.getOpenFileName(self.window(), "Choose a file to encrypt", os.path.expanduser("~"))
            if not path or not alive(self) or not self.ctx.service.is_unlocked:
                return  # cancelled, or the vault locked while the dialog was open
            if os.path.getsize(path) > schema.MAX_DOCUMENT_BYTES:
                message(self.window(), "File too large", "Documents can be up to 100 MB.", "warning")
                return
            DocumentAddDialog(self.window(), self.ctx, path, on_saved=self.select).exec()
            return
        EntryEditor(self.window(), self.ctx, self.spec, on_saved=self.select).exec()

    def edit_selected(self):
        if self.detail.entry_id:
            self.detail.edit()

    def delete_selected(self):
        panel = self.detail.scroll.widget()
        if isinstance(panel, SelectionPanel):
            panel.trash()
        elif self.detail.entry_id:
            self.detail.delete()

    def copy_primary(self):
        if self.detail.entry_id:
            actions.copy_primary(self.ctx, self, self.detail.entry_id)

    def _copy(self, entry_id: str, key: str):
        if key == "code":
            actions.copy_code(self.ctx, self, entry_id)
        else:
            actions.copy_field(self.ctx, self, entry_id, key)
