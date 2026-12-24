"""Trash: deleted items wait here until they expire, are restored, or are deleted for good."""

from datetime import datetime, timedelta, timezone

from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget

from ...models.schema import REGISTRY
from ..context import Page, page_layout
from ..design.components import Avatar, ElidedLabel, page_header
from ..formats import plural, relative
from ..services.guard import SENSITIVE
from ..widgets.common import Card, EmptyState, alive, button, clear_layout, divider, icon_button, label
from ..widgets.dialogs import confirm, message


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
        card = Card(margins=1, spacing=0)
        for i, row in enumerate(rows):
            if i:
                card.layout_.addWidget(divider())
            card.layout_.addWidget(self._row(row, days))
        self.rows.addWidget(card)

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
