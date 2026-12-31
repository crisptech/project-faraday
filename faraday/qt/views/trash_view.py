"""Trash: deleted items wait here until they expire, are restored, or are deleted for good."""

from datetime import datetime, timedelta, timezone
from itertools import groupby

from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget

from ...models.schema import REGISTRY
from ..context import Page, page_layout
from ..design.components import Avatar, ElidedLabel, page_header
from ..formats import plural, relative
from ..services.guard import SENSITIVE
from ..widgets.common import Card, EmptyState, alive, button, clear_layout, divider, icon_button, label
from ..widgets.dialogs import confirm, message


SHOWN = 5  # of the items deleted together, until "Show all"


def days_left(deleted, keep_days: int) -> str:
    if not keep_days or deleted is None:
        return ""
    when = deleted if deleted.tzinfo else deleted.replace(tzinfo=timezone.utc)
    left = (when + timedelta(days=keep_days) - datetime.now(timezone.utc)).days + 1
    return f"{plural(left, 'day')} left" if left > 0 else "Goes with your next change"


class TrashPage(Page):
    key = "trash"
    title = "Trash"
    icon = "trash-2"

    def __init__(self, ctx, parent=None):
        super().__init__(ctx, parent)
        content = QWidget()
        col = QVBoxLayout(content)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(20)
        self.empty_btn = button("Empty trash", "danger", "trash-2", self._empty)
        head, self.subtitle = page_header("Trash", "", self.empty_btn)
        col.addLayout(head)
        self.rows = QVBoxLayout()
        self.rows.setSpacing(16)
        self._opened = set()  # deletion times of the groups shown in full
        col.addLayout(self.rows)
        col.addStretch(1)
        page_layout(self, content)
        ctx.service.entriesChanged.connect(lambda: alive(self) and self.isVisible() and self.on_show())

    def on_show(self, entry_id=None):
        if not self.ctx.service.is_unlocked:
            return
        rows = self.ctx.service.trash()
        days = self.ctx.settings.trash_days
        self.subtitle.setText(f"Deleted items are kept for {plural(days, 'day')}, then removed for good the next time you change something in this vault."
                              if days else "Deleted items stay here until you remove them.")
        self.empty_btn.setVisible(bool(rows))
        clear_layout(self.rows)
        if not rows:
            state = EmptyState("trash-2", "Trash is empty", "Items you delete can be brought back from here.")
            state.setMinimumHeight(320)
            self.rows.addWidget(state)
            return
        singles = None  # the card that collects items deleted one at a time
        for deleted, group in groupby(rows, key=lambda r: r.deleted):
            group = list(group)
            if len(group) > 1:
                singles = None
                self.rows.addWidget(self._together(deleted, group, days))
                continue
            if singles is None:
                singles = Card(margins=1, spacing=0)
                self.rows.addWidget(singles)
            else:
                singles.layout_.addWidget(divider())
            singles.layout_.addWidget(self._row(group[0], days))

    def _together(self, deleted, group, days: int) -> Card:
        """Items that were deleted in one go, with one button to bring them all back."""
        card = Card(margins=1, spacing=0)
        head = QHBoxLayout()
        head.setContentsMargins(16, 10, 12, 10)
        head.addWidget(ElidedLabel(f"{len(group)} items deleted together", "strong"), 1)
        ids = [r.entry_id for r in group]
        head.addWidget(button(f"Restore all {len(group)}", "", "rotate-ccw", lambda: self._restore_all(ids)))
        card.layout_.addLayout(head)
        shown = group if deleted in self._opened or len(group) <= SHOWN + 1 else group[:SHOWN]
        for row in shown:
            card.layout_.addWidget(divider())
            card.layout_.addWidget(self._row(row, days))
        if len(shown) < len(group):
            card.layout_.addWidget(divider())
            foot = QHBoxLayout()
            foot.setContentsMargins(16, 6, 12, 6)
            foot.addWidget(button(f"Show all {len(group)}", "ghost", on_click=lambda: self._show_all(deleted)))
            foot.addStretch(1)
            card.layout_.addLayout(foot)
        return card

    def _show_all(self, deleted):
        self._opened.add(deleted)
        self.on_show()

    def _row(self, row, days: int) -> QWidget:
        spec = REGISTRY.get(row.type_id)
        holder = QWidget()
        holder.setFixedHeight(58)
        line = QHBoxLayout(holder)
        line.setContentsMargins(16, 0, 12, 0)
        line.setSpacing(12)
        line.addWidget(Avatar(row.title, 34, "" if spec else "file-question"))
        text = QVBoxLayout()
        text.setSpacing(0)
        text.addStretch(1)
        text.addWidget(ElidedLabel(row.title, "strong"))
        text.addWidget(ElidedLabel(f"{spec.label if spec else 'Unreadable item'}, deleted {relative(row.deleted)}", "small"))
        text.addStretch(1)
        line.addLayout(text, 1)
        line.addWidget(label(days_left(row.deleted, days), "small"))
        line.addSpacing(8)
        line.addWidget(button("Restore", "", "rotate-ccw", lambda: self._restore(row.entry_id)))
        line.addWidget(icon_button("trash-2", f"Delete {row.title} for good", lambda: self._delete(row)))
        return holder

    def _failed(self, exc):
        message(self.ctx.window, "Could not save", str(exc), "error")

    def _restore(self, entry_id: str):
        self.ctx.service.restore_entry(entry_id, lambda _: self.ctx.toast("Item restored"), self._failed)

    def _restore_all(self, ids):
        self.ctx.service.restore_items(ids, lambda _: self.ctx.toast(f"{len(ids)} items restored"), self._failed)

    def _delete(self, row):
        if not self.ctx.guard.require(SENSITIVE, self, "delete this item for good") or not alive(self):
            return
        extra = " Its encrypted file is wiped too." if row.type_id == "document" else ""
        if confirm(self, "Delete for good?", f"\"{row.title}\" will be removed from this vault.{extra} "
                   "Only an older snapshot could bring it back.", "Delete", danger=True) and alive(self):
            self.ctx.service.delete(row.entry_id, lambda _: self.ctx.toast("Item deleted"), self._failed)

    def _empty(self):
        if not self.ctx.guard.require(SENSITIVE, self, "empty the trash") or not alive(self):
            return
        count = plural(len(self.ctx.service.trash()), "item")
        if confirm(self, "Empty the trash?", f"{count} will be removed from this vault, along with any encrypted files. "
                   "Only an older snapshot could bring them back.", "Empty trash", danger=True) and alive(self):
            self.ctx.service.empty_trash(lambda _: self.ctx.toast("Trash emptied"), self._failed)
