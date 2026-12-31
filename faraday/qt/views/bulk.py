"""
Several items at once: what the right side of a list shows while more than one
item is selected, and what can be done with them. Every action is one save.
"""

from collections import Counter
from typing import Dict, List

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QCheckBox, QFrame, QHBoxLayout, QScrollArea, QVBoxLayout, QWidget

from ...models.entry import clean_tags
from ...models.schema import REGISTRY, lowered
from ..design.components import FlowLayout, WrappedText
from ..formats import plural
from ..services.guard import SENSITIVE
from ..services.vault_service import EntrySummary
from ..widgets.common import Banner, IconLabel, alive, button, label, set_button_icon
from ..widgets.dialogs import FaradayDialog, confirm, message
from ..widgets.tags import tag_edit


def tag_counts(rows: List[EntrySummary]) -> Dict[str, int]:
    """Every tag on ``rows`` and how many of them have it. Capitals do not matter."""
    names: Dict[str, str] = {}
    counts: Counter = Counter()
    for row in rows:
        for tag in clean_tags(row.tags):
            names.setdefault(tag.casefold(), tag)
            counts[tag.casefold()] += 1
    return {names[key]: counts[key] for key in sorted(names)}


class AddTagsDialog(FaradayDialog):
    def __init__(self, parent, ctx, count: int):
        super().__init__(parent, "Add tags")
        self.body.addWidget(label(f"Add tags to {plural(count, 'item')}", "heading", wrap=True))
        self.body.addWidget(label("Tags the items already have stay.", "muted", wrap=True))
        self.line = tag_edit(ctx.service.tags())
        self.body.addWidget(self.line)
        self.add_button("Cancel", "ghost", self.reject)
        self.ok = self.add_button("Add", "primary", self.accept, default=True)
        self.line.textChanged.connect(self._typed)
        self._typed()
        self.line.setFocus()

    def _typed(self, *_):
        self.ok.setEnabled(bool(self.tags()))

    def tags(self) -> List[str]:
        return clean_tags(self.line.text())


class RemoveTagsDialog(FaradayDialog):
    def __init__(self, parent, rows: List[EntrySummary]):
        super().__init__(parent, "Remove tags")
        self.body.addWidget(label(f"Remove tags from {plural(len(rows), 'item')}", "heading", wrap=True))
        self.body.addWidget(label("The items themselves stay.", "muted", wrap=True))
        holder = QWidget()
        col = QVBoxLayout(holder)
        col.setContentsMargins(0, 0, 0, 0)
        self.boxes: Dict[str, QCheckBox] = {}
        for tag, count in tag_counts(rows).items():
            shown = tag if len(tag) <= 40 else tag[:39] + "\u2026"
            box = QCheckBox(f"{shown} ({count})".replace("&", "&&"))
            box.setToolTip(tag)
            box.toggled.connect(self._toggled)
            self.boxes[tag] = box
            col.addWidget(box)
        col.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setWidget(holder)
        scroll.setMinimumHeight(min(300, holder.sizeHint().height()))
        self.body.addWidget(scroll, 1)
        self.add_button("Cancel", "ghost", self.reject)
        self.ok = self.add_button("Remove", "primary", self.accept, default=True)
        self._toggled()

    def _toggled(self, *_):
        self.ok.setEnabled(bool(self.tags()))

    def tags(self) -> List[str]:
        return [tag for tag, box in self.boxes.items() if box.isChecked()]


class SelectionPanel(QWidget):
    """Stands where the open item is while several are selected."""

    def __init__(self, ctx, view, rows: List[EntrySummary]):
        super().__init__()
        self.ctx, self.view = ctx, view
        self.rows = [r for r in rows if not r.opaque]  # an unreadable item is never changed
        self.ids = [r.entry_id for r in self.rows]
        skipped = len(rows) - len(self.rows)
        col = QVBoxLayout(self)
        col.setSpacing(16)
        head = QHBoxLayout()
        head.setSpacing(14)
        head.addWidget(IconLabel("layers", 28, "accent"), 0, Qt.AlignTop)
        titles = QVBoxLayout()
        titles.setSpacing(6)
        kinds = Counter(r.type_id for r in self.rows)
        parts = [plural(n, lowered(REGISTRY[k].label), lowered(REGISTRY[k].plural)) for k, n in kinds.most_common()]
        one_kind = len(parts) == 1 and not skipped
        self.heading = WrappedText(f"{parts[0] if one_kind else plural(len(rows), 'item')} selected", "title")
        titles.addWidget(self.heading)
        if parts and not one_kind:
            titles.addWidget(label(", ".join(parts), "muted", wrap=True))
        head.addLayout(titles, 1)
        col.addLayout(head)
        if skipped:
            col.addWidget(Banner(f"{plural(skipped, 'item')} could not be read by this version of Faraday and will be left "
                                 "as it is." if skipped == 1 else f"{skipped} items could not be read by this version of "
                                 "Faraday and will be left as they are.", "warning", "triangle-alert"))
        self.buttons: Dict[str, QWidget] = {}
        self.actions_: List[tuple] = []  # (key, text, icon, action), also for the menu of the list
        flow = FlowLayout()
        starred = sum(r.favorite for r in self.rows)
        for key, wanted, text, variant, icon_name, act in (
            ("tag", self.rows, "Add tags", "", "plus", self.add_tags),
            ("untag", any(r.tags for r in self.rows), "Remove tags", "", "x", self.remove_tags),
            ("star", starred < len(self.rows), "Add to favourites", "", "star", lambda: self.set_favorite(True)),
            ("unstar", starred, "Remove from favourites", "", "star", lambda: self.set_favorite(False)),
            ("trash", self.rows, "Move to trash", "danger", "trash-2", self.trash),
        ):
            if wanted:
                self.actions_.append((key, text, icon_name, act))
                self.buttons[key] = button(text, variant, icon_name, act)
                if key == "unstar":  # full, like the star of an item that is one
                    self.buttons[key].setProperty("filled", True)
                    set_button_icon(self.buttons[key])
                flow.addWidget(self.buttons[key])
        col.addLayout(flow)
        col.addWidget(label("Press Esc to go back to one item.", "small", wrap=True))
        col.addStretch(1)

    # ---------------------------------------------------------------- actions

    def _ready(self) -> bool:
        """Whether this panel still stands for the selection after a prompt was open."""
        return alive(self) and self.ctx.service.is_unlocked

    def _finish(self, text: str):
        def done(_result):
            self.ctx.toast(text)
            if alive(self.view) and self.view.isVisible():
                self.view.list.setFocus()  # the button that was pressed is gone
        return done

    def _failed(self, exc):
        message(self.ctx.window, "Could not save", f"None of the items were changed.\n\nDetails: {exc}", "error")

    def add_tags(self):
        if not self.ids or not self.ctx.guard.require(SENSITIVE, self, "change the tags of these items") or not self._ready():
            return
        dlg = AddTagsDialog(self.window(), self.ctx, len(self.ids))
        if dlg.exec() == FaradayDialog.Accepted and self._ready():
            self.ctx.service.change_tags(self.ids, dlg.tags(), [], self._finish("Tags added"), self._failed)

    def remove_tags(self):
        if not self.ids or not self.ctx.guard.require(SENSITIVE, self, "change the tags of these items") or not self._ready():
            return
        dlg = RemoveTagsDialog(self.window(), self.rows)
        if dlg.exec() == FaradayDialog.Accepted and self._ready():
            self.ctx.service.change_tags(self.ids, [], dlg.tags(), self._finish("Tags removed"), self._failed)

    def set_favorite(self, favorite: bool):
        self.ctx.service.set_favorites(
            self.ids, favorite, self._finish("Added to favourites" if favorite else "Removed from favourites"), self._failed)

    def trash(self):
        if not self.ids or not self.ctx.guard.require(SENSITIVE, self, "delete these items") or not self._ready():
            return
        count = plural(len(self.ids), "item")
        days = self.ctx.settings.trash_days
        if confirm(self.window(), f"Move {count} to the trash?", "You can restore them from there" +
                   (f" for {plural(days, 'day')}." if days else "."), "Move to trash", danger=True) and self._ready():
            self.ctx.service.trash_items(self.ids, self._finish(f"Moved {count} to trash"), self._failed)
