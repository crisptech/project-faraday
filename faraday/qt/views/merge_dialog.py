"""Logins saved more than once, side by side: choose the one to keep, see what it takes over, merge."""

from typing import List

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QButtonGroup, QCheckBox, QFrame, QGridLayout, QRadioButton, QScrollArea, QVBoxLayout, QWidget

from ...models.merge import MergeConflict, merge_logins, same_totp
from ...models.schema import entry_title
from .. import theme
from ..design.components import WrappedText
from ..formats import plural, relative
from ..services.guard import SENSITIVE
from ..widgets.common import alive, button, label
from ..widgets.dialogs import FaradayDialog, message

MASK = "\u2022" * 8
NOTHING = "\u2013"


def listed(parts: List[str]) -> str:
    return parts[0] if len(parts) == 1 else f"{', '.join(parts[:-1])} and {parts[-1]}"


class MergeDialog(FaradayDialog):
    """``ids``: the logins of one group from faraday.health, newest first."""

    def __init__(self, parent, ctx, ids: List[str]):
        super().__init__(parent, "Compare logins", min(theme.font_px(780 if len(ids) > 2 else 600), parent.screen().availableGeometry().width() - 40))
        self.ctx, self.ids, self._secrets, self._shown = ctx, list(ids), [], False
        self.body.addWidget(label(f"{plural(len(ids), 'login')} for the same account", "heading", wrap=True))
        self.body.addWidget(label("Choose the one to keep. If the passwords differ, keep the one that works on the site.",
                                  "muted", wrap=True))
        holder = QWidget()
        self.grid = QGridLayout(holder)
        self.grid.setContentsMargins(0, 0, 8, 0)
        self.grid.setHorizontalSpacing(theme.SPACE["lg"])
        self.grid.setVerticalSpacing(theme.SPACE["md"])
        self._fill()
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setWidget(holder)
        self.scroll.setAccessibleName("The logins side by side")
        self.body.addWidget(self.scroll, 1)
        self.summary = label("", wrap=True)
        self.body.addWidget(self.summary)
        self.problem = label("", "error", wrap=True)
        self.body.addWidget(self.problem)

        self.show_button = self.add_button("Show passwords", "ghost", self._toggle)
        self.show_button.setVisible(bool(self._secrets))
        self.footer.insertWidget(0, self.show_button)  # at the left, apart from the two that close the dialog
        self.add_button("Cancel", "ghost", self.reject)
        self.merge_button = self.add_button("Merge", "primary", self._merge, default=True)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._mask)
        self._update()

    def showEvent(self, event):
        room = self.screen().availableGeometry().height() * 0.55
        content = self.scroll.widget()
        self.scroll.setMinimumHeight(int(min(room, max(content.sizeHint().height(), content.heightForWidth(self.width() - 60)))))
        super().showEvent(event)

    # ---------------------------------------------------------------- the table

    def _entries(self):
        return [self.ctx.service.entry(i) for i in self.ids]

    def _fill(self):
        entries = self._entries()
        self.keep, self.include = QButtonGroup(self), {}
        for col, (entry_id, e) in enumerate(zip(self.ids, entries), 1):
            self.grid.setColumnStretch(col, 1)
            self.grid.setColumnMinimumWidth(col, theme.font_px(170))
            head = QVBoxLayout()
            head.setSpacing(4)
            radio = QRadioButton("Keep this one")
            radio.setCursor(Qt.PointingHandCursor)
            radio.setAccessibleName(f"Keep login {col}, {entry_title(e)}, changed {relative(e.modified)}")
            self.keep.addButton(radio, col - 1)
            head.addWidget(radio)
            if len(entries) > 2:  # one of them may be a different account after all
                box = QCheckBox("Merge")
                box.setCursor(Qt.PointingHandCursor)
                box.setChecked(True)
                box.setAccessibleName(f"Merge login {col}, {entry_title(e)}")
                box.toggled.connect(self._update)
                self.include[entry_id] = box
                head.addWidget(box)
            self.grid.addLayout(head, 0, col)
        self.keep.button(0).setChecked(True)
        self.keep.idToggled.connect(lambda _i, on: on and self._update())

        def row(name, values, same=None, secret=False):
            if not any(values):
                return
            r = self.grid.rowCount()
            side = QVBoxLayout()
            side.setSpacing(0)
            side.addWidget(label(name, "muted"))
            same = len({v.strip().casefold() for v in values}) == 1 if same is None else same
            side.addWidget(label("same" if same else "different", "small"))
            side.addStretch(1)
            self.grid.addLayout(side, r, 0)
            for col, value in enumerate(values, 1):
                cell = WrappedText((MASK if secret else value) if value else NOTHING)
                cell.setAlignment(Qt.AlignTop | Qt.AlignLeft)
                self.grid.addWidget(cell, r, col)
                if secret and value:
                    self._secrets.append((cell, col - 1))

        row("Name", [e.site_note for e in entries])
        row("Website", [e.url for e in entries])
        row("Username", [e.username for e in entries], same=len({e.username.strip() for e in entries}) == 1)
        row("Password", [e.password for e in entries], same=len({e.password for e in entries}) == 1, secret=True)
        codes = [e.totp_secret for e in entries]
        row("2FA code", ["Saved" if c else "" for c in codes], same=all(c and same_totp(c, codes[0]) for c in codes))
        row("Notes", [e.notes for e in entries])
        row("Tags", [", ".join(sorted(e.tags or [], key=str.casefold)) for e in entries])
        fields = [e.custom_fields or [] for e in entries]
        row("More fields", ["\n".join(f"{f['label']}: {MASK if f.get('secret') else f['value']}" for f in fs) for fs in fields],
            same=all(fs == fields[0] for fs in fields))
        history = [e.password_history or [] for e in entries]
        row("Earlier passwords", [str(len(h)) if h else "" for h in history], same=all(h == history[0] for h in history))
        row("Favourite", ["Yes" if e.favorite else "" for e in entries])
        row("Changed", [relative(e.modified) for e in entries], same=len({e.modified for e in entries}) == 1)
        self.grid.setRowStretch(self.grid.rowCount(), 1)

    def _toggle(self):
        if self._shown:
            self._mask()
        elif self.ctx.guard.require(SENSITIVE, self, "show these passwords") and alive(self) and self.ctx.service.is_unlocked:
            entries = self._entries()
            for cell, i in self._secrets:
                cell.setText(entries[i].password)
            self._shown = True
            self.show_button.setText("Hide passwords")
            self._timer.start(int(self.ctx.settings.reveal_seconds) * 1000)

    def _mask(self):
        self._timer.stop()
        for cell, *_ in self._secrets:
            cell.setText(MASK)
        self._shown = False
        self.show_button.setText("Show passwords")

    # ---------------------------------------------------------------- merging

    def chosen(self):
        """(id to keep, ids to merge into it)"""
        kept = self.ids[self.keep.checkedId()]
        return kept, [i for i in self.ids if i != kept and (not self.include or self.include[i].isChecked())]

    def _update(self, *_):
        kept_id, other_ids = self.chosen()
        for entry_id, box in self.include.items():
            box.setEnabled(entry_id != kept_id)
        text, problem = "", ""
        if not other_ids:
            problem = "Choose at least one more login to merge."
        else:
            kept = self.ctx.service.entry(kept_id)
            try:
                _, took = merge_logins(kept, [self.ctx.service.entry(i) for i in other_ids])
            except MergeConflict:
                problem = ("These logins have different two-factor secrets. Find out which one the site accepts, "
                           "delete the other one from its login, then compare again.")
            else:
                days = self.ctx.settings.trash_days
                stay = f" for {plural(days, 'day')}" if days else ""
                rest = "The other login goes" if len(other_ids) == 1 else f"The other {len(other_ids)} logins go"
                text = (f"The login you keep takes over {listed(took)}. " if took else "The login you keep already has everything. ") + \
                    f"{rest} to the trash{stay}, unchanged."
        self.summary.setText(text)
        self.summary.setVisible(bool(text))
        self.problem.setText(problem)
        self.problem.setVisible(bool(problem))
        self.merge_button.setEnabled(not problem)

    def _merge(self):
        kept, others = self.chosen()
        if not self.ctx.guard.require(SENSITIVE, self, "merge these logins") or not alive(self) or not self.ctx.service.is_unlocked:
            return
        self.merge_button.setEnabled(False)

        def done(_took):
            self.ctx.toast(f"{plural(len(others) + 1, 'login')} merged into one")
            if alive(self):
                self.accept()

        def failed(exc):
            if alive(self):
                self.merge_button.setEnabled(True)
                message(self, "Could not merge the logins", f"Nothing was changed. {exc}", "error")
        self.ctx.service.merge_entries(kept, others, done, failed)
