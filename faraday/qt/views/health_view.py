"""Vault health: every finding from faraday.health, each one step from the fix."""

from typing import List

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget

from ..context import Page, page_layout
from ..design.components import Avatar, Clickable, ElidedLabel, page_header
from ..formats import plural, relative
from ..widgets.common import Card, IconLabel, alive, button, clear_layout, divider, label

SHOWN = 6  # findings listed per group before "Show all"

# kind: (icon, colour role, heading, explanation, button, field the editor opens on)
GROUPS = {
    "weak": ("circle-alert", "danger", "Weak or common", "Easy to guess, even if it looks complex.",
             "Change", "password"),
    "reused": ("triangle-alert", "warning", "Reused", "One leak opens every account that shares it.",
               "Change", "password"),
    "expired": ("circle-alert", "danger", "Expired cards", "Replace the details or remove the card.",
                "Update", "expiration_month"),
    "expiring": ("clock", "warning", "Cards expiring soon", "A replacement is probably on its way.",
                 "Update", "expiration_month"),
    "old": ("clock", "text_muted", "Old", "Unchanged for over a year.", "Change", "password"),
    "no_2fa": ("shield-alert", "text_muted", "No 2FA code saved", "Worth adding where the site offers it.",
               "Add code", "totp_secret"),
}


class HealthPage(Page):
    key = "health"
    title = "Vault health"
    icon = "heart-pulse"

    def __init__(self, ctx, parent=None):
        super().__init__(ctx, parent)
        self._expanded = set()
        content = QWidget()
        col = QVBoxLayout(content)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(16)
        head, self.subtitle = page_header("Vault health", back=("Tools", lambda: ctx.navigate("tools")))
        col.addLayout(head)
        col.addSpacing(4)
        self.groups = QVBoxLayout()
        self.groups.setSpacing(14)
        col.addLayout(self.groups)
        col.addStretch(1)
        page_layout(self, content)
        ctx.service.entriesChanged.connect(lambda: alive(self) and self.isVisible() and self.on_show())

    def on_show(self, entry_id=None):
        svc = self.ctx.service
        if not svc.is_unlocked:
            return
        report = svc.health()
        rows = {r.entry_id: r for r in svc.summaries()}
        fix, consider = report.problem_count, len(report.of("no_2fa"))
        counts = (f"{plural(fix, 'item')} to fix" if fix else "Nothing to fix") + \
                 (f", {consider} to consider" if consider else "")
        self.subtitle.setText(f"{counts}. Checked on this PC, nothing is looked up online.")
        clear_layout(self.groups)
        for kind in GROUPS:
            found = [(f, rows[f.entry_id]) for f in report.of(kind) if f.entry_id in rows]
            if found:
                found.sort(key=lambda pair: pair[1].title.lower())
                self.groups.addWidget(self._group(kind, found))
        good = QHBoxLayout()
        good.setSpacing(24)
        backups = svc.backups()
        for ok, text in ((report.passwords and not report.of("weak"), "No weak passwords"),
                         (report.passwords and not report.of("reused"), "No reused passwords"),
                         (report.cards and not (report.of("expired") or report.of("expiring")), "No cards expiring soon"),
                         (backups, f"Newest snapshot {relative(backups[0].created)}" if backups else "")):
            if ok:
                line = QHBoxLayout()
                line.setSpacing(8)
                line.addWidget(IconLabel("circle-check", 16, "success"))
                line.addWidget(label(text, "muted"))
                good.addLayout(line)
        good.addStretch(1)
        self.groups.addLayout(good)

    def _group(self, kind: str, found: List[tuple]) -> Card:
        icon_name, role, title, why, action, field = GROUPS[kind]
        card = Card(margins=1, spacing=0)
        head = QHBoxLayout()
        head.setContentsMargins(16, 12, 16, 12)
        head.setSpacing(12)
        head.addWidget(IconLabel(icon_name, 18, role))
        head.addWidget(label(title, "strong"))
        head.addWidget(label(why, "muted"), 1)
        head.addWidget(label(str(len(found)), "muted"))
        card.layout_.addLayout(head)
        shown = found if kind in self._expanded else found[:SHOWN]
        for finding, row in shown:
            card.layout_.addWidget(divider())
            line = Clickable(f"{row.title}: {finding.detail}")
            line.setFixedHeight(50)
            inner = QHBoxLayout(line)
            inner.setContentsMargins(16, 0, 12, 0)
            inner.setSpacing(12)
            inner.addWidget(Avatar(row.title, 30))
            inner.addWidget(ElidedLabel(row.title, "value"), 2)
            inner.addWidget(ElidedLabel("" if kind == "no_2fa" else finding.detail, "muted"), 3)
            inner.addWidget(button(action, on_click=lambda _=False, r=row: self._fix(r, field)))
            line.activated.connect(lambda r=row: self.ctx.navigate(r.type_id, r.entry_id))
            card.layout_.addWidget(line)
        if len(shown) < len(found):
            card.layout_.addWidget(divider())
            more = QHBoxLayout()
            more.setContentsMargins(16, 6, 12, 6)
            more.addWidget(button(f"Show all {len(found)}", "link", on_click=lambda: self._expand(kind)), 0, Qt.AlignLeft)
            card.layout_.addLayout(more)
        return card

    def _expand(self, kind: str):
        self._expanded.add(kind)
        self.on_show()

    def _fix(self, row, field: str):
        self.ctx.navigate(row.type_id, row.entry_id)
        shell = self.ctx.window.shell if self.ctx.window else None
        if shell is not None:
            shell.current_page().edit_selected(field)
