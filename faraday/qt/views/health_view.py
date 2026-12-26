"""Vault health: every finding from faraday.health, each fixed without leaving the page."""

from typing import List

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QFileDialog, QHBoxLayout, QProgressBar, QScrollArea, QVBoxLayout, QWidget

from ...breach import BreachFileError
from ...health import SUGGESTIONS
from ..context import Page, page_layout
from ..design.components import Avatar, Clickable, ElidedLabel, FlowLayout, page_header
from ..formats import plural, relative
from ..widgets.dialogs import message
from ..widgets.common import Card, EmptyState, IconLabel, alive, button, clear_layout, divider, label
from .entries_view import edit_entry
from .merge_dialog import MergeDialog

DOWNLOADER_URL = "https://github.com/HaveIBeenPwned/PwnedPasswordsDownloader"
SHOWN = 6  # findings listed per group before "Show all"

# kind: (icon, colour role, heading, explanation, button, field the editor opens on)
GROUPS = {
    "breached": ("siren", "danger", "Leaked", "Attackers have this password. Change it everywhere you use it.",
                 "Change", "password"),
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
    "duplicate": ("copy", "text_muted", "Saved more than once", "Same site and username.", "Compare", ""),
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
        self.find_breach = button("Check for leaks", "", "siren", self._go_to_breach)
        head, self.subtitle = page_header("Vault health", "", self.find_breach, back=("Tools", lambda: ctx.navigate("tools")))
        col.addLayout(head)
        col.addSpacing(4)
        self.files = QVBoxLayout()  # filled when the check of the files' access comes back
        col.addLayout(self.files)
        self.groups = QVBoxLayout()
        self.groups.setSpacing(14)
        col.addLayout(self.groups)
        col.addWidget(self._build_breach())
        col.addStretch(1)
        page_layout(self, content)
        ctx.service.entriesChanged.connect(lambda: alive(self) and self.isVisible() and self.on_show())

    # ---------------------------------------------------------------- leaked passwords

    def _build_breach(self) -> Card:
        self.breach = card = Card(margins=16, spacing=10)
        head = QHBoxLayout()
        head.setSpacing(12)
        head.addWidget(IconLabel("siren", 18, "text_muted"))
        head.addWidget(label("Check for leaked passwords", "strong"), 1)
        card.layout_.addLayout(head)
        card.layout_.addWidget(label(
            "Compare your passwords with a list of leaked ones from Have I Been Pwned. You download the list yourself: "
            "it is one text file of about 92 GB. Faraday only reads that file. Your passwords never leave this PC, "
            "and the result is forgotten when the vault locks.", "muted", wrap=True))
        self.breach_state = label("", "muted", wrap=True)
        card.layout_.addWidget(self.breach_state)
        self.breach_progress = QProgressBar()
        self.breach_progress.setRange(0, 0)
        self.breach_progress.setAccessibleName("Checking for leaked passwords")
        card.layout_.addWidget(self.breach_progress)
        row = FlowLayout(spacing=8)
        self.breach_choose = button("Choose the list", "", "folder-open", self._choose_list)
        self.breach_cancel = button("Cancel", "", on_click=self._cancel_check)
        for b in (self.breach_choose, self.breach_cancel,
                  button("Where to get it", "link", on_click=lambda: QDesktopServices.openUrl(QUrl(DOWNLOADER_URL)))):
            row.addWidget(b)
        card.layout_.addLayout(row)
        return card

    def _go_to_breach(self):
        area = self.findChild(QScrollArea)
        area.ensureWidgetVisible(self.breach)
        self.breach_choose.setFocus(Qt.TabFocusReason)

    def _show_breach(self, report):
        self.find_breach.setVisible(report.passwords > 0)
        running = self.ctx.service.breach_running
        self.breach.setVisible(report.passwords > 0)
        self.breach_progress.setVisible(running)
        self.breach_cancel.setVisible(running)
        self.breach_choose.setEnabled(not running)
        text = "Checking. On a hard disk this can take a few minutes." if running else ""
        if not running and report.unchecked is not None:
            leaked, new = len(report.of("breached")), report.unchecked
            text = f"{plural(leaked, 'item has', 'items have')} a leaked password." if leaked else "None of the checked passwords are in the list."
            if new:
                text += f" {plural(new, 'password')} added or changed since then, so not checked yet."
        self.breach_state.setText(text)
        self.breach_state.setVisible(bool(text))

    def _choose_list(self):
        path, _ = QFileDialog.getOpenFileName(self, "Choose the list of leaked passwords", "", "Text files (*.txt);;All files (*)")
        if path and alive(self) and self.ctx.service.is_unlocked:
            self._check_list(path)

    def _check_list(self, path: str):
        def done(report):
            found = len(report.of("breached"))
            self.ctx.toast(f"{plural(found, 'item has', 'items have')} a leaked password" if found
                           else "No leaked passwords found", "warning" if found else "success")

        def failed(exc):
            if alive(self):
                self.on_show()
                message(self, "Could not check that file", str(exc) if isinstance(exc, (BreachFileError, OSError))
                        else type(exc).__name__, "error")
        self.ctx.service.check_breaches(path, done, failed)
        self.on_show()

    def _cancel_check(self):
        self.ctx.service.cancel_breach_check()
        self.on_show()

    # ---------------------------------------------------------------- findings

    def on_show(self, entry_id=None):
        svc = self.ctx.service
        if not svc.is_unlocked:
            return
        report = svc.health()
        rows = {r.entry_id: r for r in svc.summaries()}
        fix, consider = report.problem_count, len({f.entry_id for kind in SUGGESTIONS for f in report.of(kind)})
        counts = (f"{plural(fix, 'item')} to fix" if fix else "Nothing to fix") + \
                 (f", {consider} to consider" if consider else "")
        checked = report.passwords or report.cards
        self.subtitle.setText(f"{counts}. Checked on this PC, nothing is looked up online." if checked else "")
        self._show_breach(report)
        path = svc.path
        svc.check_files(lambda others: alive(self) and svc.path == path and self._show_files(others))
        clear_layout(self.groups)
        if not checked:
            self.groups.addWidget(EmptyState(
                "heart-pulse", "Nothing to check yet",
                "Add a login or a card and Faraday checks it for weak, reused and old passwords, all offline."))
        for kind in GROUPS:
            if kind == "duplicate":
                found = [(ids, rows[ids[0]]) for ids in report.duplicates if all(i in rows for i in ids)]
            else:
                found = [(f, rows[f.entry_id]) for f in report.of(kind) if f.entry_id in rows]
            if found:
                found.sort(key=lambda pair: pair[1].title.lower())
                self.groups.addWidget(self._group(kind, found))
        good = FlowLayout(spacing=16)
        backups = svc.backups()
        for ok, text in ((report.passwords and report.unchecked == 0 and not report.of("breached"), "No leaked passwords"),
                         (report.passwords and not report.of("weak"), "No weak passwords"),
                         (report.passwords and not report.of("reused"), "No reused passwords"),
                         (report.passwords and not report.of("old"), "No old passwords"),
                         (report.cards and not (report.of("expired") or report.of("expiring")), "No cards expiring soon"),
                         (backups, f"Newest snapshot {relative(backups[0].created)}" if backups else "")):
            if ok:
                fact = QWidget()
                line = QHBoxLayout(fact)
                line.setContentsMargins(0, 0, 8, 0)
                line.setSpacing(8)
                line.addWidget(IconLabel("circle-check", 16, "success"))
                line.addWidget(label(text, "muted"))
                good.addWidget(fact)
        self.groups.addLayout(good)

    def _show_files(self, others: List[str]):
        clear_layout(self.files)
        if others:
            self.files.addWidget(self._files_card(others))

    def _files_card(self, others: List[str]) -> Card:
        """Not about an item, so it is not one of GROUPS: someone else on this PC may open the vault's files."""
        card = Card(margins=16, spacing=10)
        head = QHBoxLayout()
        head.setSpacing(12)
        head.addWidget(IconLabel("shield-alert", 18, "warning"))
        head.addWidget(label("Other accounts can open the vault's files", "strong"), 1)
        card.layout_.addLayout(head)
        card.layout_.addWidget(label(
            f"Windows lets these open or copy them: {', '.join(others)}. The files are encrypted, so nobody can read "
            "them without your master password, but there is no reason to hand out copies.", "muted", wrap=True))
        self.restrict = button("Restrict to me", "", "lock", self._restrict_files)
        card.layout_.addWidget(self.restrict, 0, Qt.AlignLeft)
        return card

    def _restrict_files(self):
        def done(left):
            if alive(self):
                self._show_files(left)
            if left:
                failed(None)
            else:
                self.ctx.toast("Other accounts can no longer open the vault's files", "success")

        def failed(_exc):
            if alive(self):
                message(self, "Could not restrict every file",
                        "Windows did not allow it, for example because another account owns a file. "
                        "Your vault is unchanged.", "error")
        self.restrict.setEnabled(False)
        self.ctx.service.restrict_files(done, failed)

    def _group(self, kind: str, found: List[tuple]) -> Card:
        """``found``: (finding, row) pairs; for duplicates (ids of the logins, row of the newest)."""
        icon_name, role, title, why, action, field = GROUPS[kind]
        card = Card(margins=1, spacing=0)
        head = QHBoxLayout()
        head.setContentsMargins(16, 12, 16, 12)
        head.setSpacing(12)
        head.addWidget(IconLabel(icon_name, 18, role))
        head.addWidget(label(title, "strong"))
        head.addWidget(label(why, "muted", wrap=True), 1)
        head.addWidget(label(str(len(found)), "muted"))
        card.layout_.addLayout(head)
        shown = found if kind in self._expanded else found[:SHOWN]
        for finding, row in shown:
            card.layout_.addWidget(divider())
            detail, run, go = "", lambda _=False, r=row: self._fix(r, field), lambda r=row: self.ctx.navigate(r.type_id, r.entry_id)
            if kind == "duplicate":
                detail = f"{plural(len(finding), 'login')}, {row.subtitle or row.title}"
                run = go = lambda _=False, ids=finding: MergeDialog(self.window(), self.ctx, ids).exec()
            elif kind != "no_2fa":
                detail = finding.detail
            line = Clickable(f"{row.title}: {detail or finding.detail}")
            line.setFixedHeight(50)
            inner = QHBoxLayout(line)
            inner.setContentsMargins(16, 0, 12, 0)
            inner.setSpacing(12)
            inner.addWidget(Avatar(row.title, 30))
            inner.addWidget(ElidedLabel(row.title, "value"), 2)
            inner.addWidget(ElidedLabel(detail, "muted"), 3)
            inner.addWidget(button(action, on_click=run))
            line.activated.connect(go)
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
        """Open the item's editor right here, so the next finding is one click away."""
        edit_entry(self.ctx, self, row.entry_id, focus=field)
