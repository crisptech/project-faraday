"""
Backups: the automatic encrypted snapshots taken before every save, restoring
one (master password every time), and exporting a full verified copy of the
vault with its attachments.
"""

import os
from datetime import datetime
from functools import partial

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QFileDialog, QHBoxLayout, QVBoxLayout, QWidget

from ... import backup_reminder
from ...paths import documents_dir
from ...vault.errors import SnapshotPasswordError
from .. import theme
from ..context import Page, page_layout
from ..design.components import FlowLayout, page_header
from ..formats import plural, relative
from ..services import emergency_sheet
from ..services.guard import SENSITIVE
from ..widgets.common import Banner, Card, EmptyState, IconLabel, alive, button, divider, label
from ..widgets.dialogs import BusyDialog, PasswordPromptDialog, confirm, message
from .unlock_view import vault_title


def _size(n: int) -> str:
    value = float(n)
    for unit in ("bytes", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.0f} {unit}" if unit == "bytes" else f"{value:.1f} {unit}"
        value /= 1024
    return ""


def _local(when: datetime) -> str:
    return when.astimezone().strftime("%a %d %b %Y, %H:%M:%S")


class BackupsPage(Page):
    key = "backups"
    title = "Backups"
    icon = "archive"
    needs_vault = True

    def __init__(self, ctx, parent=None):
        super().__init__(ctx, parent)
        self._busy = None
        content = QWidget()
        col = QVBoxLayout(content)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(theme.SPACE["xl"])

        head, _ = page_header(
            "Backups", "Faraday keeps an encrypted snapshot before every change.", back=("Tools", lambda: ctx.navigate("tools")))
        col.addLayout(head)

        col.addWidget(Banner(
            "Snapshots cover the vault file only, and stay next to it on this PC. "
            "Every save takes one, including changes to favourites and tags. "
            "Export a full backup to also copy your document attachments, for example to a USB drive.",
            "info", "info"))

        actions = FlowLayout(spacing=theme.SPACE["sm"])  # wraps when the window is narrow
        self.export_button = button("Export full backup", "primary", "download", self._export)
        actions.addWidget(self.export_button)
        actions.addWidget(button("Open snapshots folder", "", "folder-open", self._open_folder))
        self.sheet_button = button("Emergency sheet", "", "file-lock", self._emergency_sheet)
        self.sheet_button.setToolTip("A page to print, so you or someone you trust can open the vault if this PC is gone")
        actions.addWidget(self.sheet_button)
        col.addLayout(actions)
        self.last_full = label("", "muted", wrap=True)
        col.addWidget(self.last_full)

        self.card = Card(margins=18, spacing=8)
        head_row = QHBoxLayout()
        head_row.addWidget(label("Automatic snapshots", "heading"))
        head_row.addStretch(1)
        self.count = label("", "small")
        head_row.addWidget(self.count)
        self.card.layout_.addLayout(head_row)
        self.retention = label("", "small", wrap=True)
        self.card.layout_.addWidget(self.retention)
        self.card.layout_.addSpacing(4)
        self.rows = QVBoxLayout()
        self.rows.setSpacing(6)
        self.card.layout_.addLayout(self.rows)
        col.addWidget(self.card)
        self.unused = {}
        self.unused_card = Card(margins=18, spacing=4)
        line = QHBoxLayout()
        text = QVBoxLayout()
        text.setSpacing(4)
        self.unused_text = label("", "strong", wrap=True)
        text.addWidget(self.unused_text)
        text.addWidget(label("Left behind by an interrupted password change or a restored snapshot. Neither this vault "
                             "nor its snapshots use them.", "small", wrap=True))
        line.addLayout(text, 1)
        self.unused_button = button("Remove", "", "trash-2", self._remove_unused)
        self.unused_button.setAccessibleName("Remove the unused encrypted files")
        line.addWidget(self.unused_button, 0, Qt.AlignVCenter)
        self.unused_card.layout_.addLayout(line)
        self.unused_card.hide()
        col.addWidget(self.unused_card)
        col.addStretch(1)
        page_layout(self, content)

    # ---------------------------------------------------------------- refresh

    def _show_unused(self, found):
        if alive(self):
            self.unused = found if self.ctx.service.is_unlocked else {}
            self.unused_text.setText(self._unused_name() if self.unused else "")
            self.unused_card.setVisible(bool(self.unused))

    def _unused_name(self) -> str:
        return f"{plural(len(self.unused), 'unused encrypted file')}, {_size(sum(self.unused.values()))}"

    def on_show(self, entry_id=None):
        self.ctx.service.find_unused_documents(self._show_unused)
        while self.rows.count():
            item = self.rows.takeAt(0)
            if item.widget() is not None:
                item.widget().hide()
                item.widget().deleteLater()
        copied = backup_reminder.last(self.ctx.service.path) if self.ctx.service.path else None
        self.last_full.setText(f"Last full backup: {relative(copied)}." if copied else
                               "No full backup made with this copy of Faraday yet.")
        backups = self.ctx.service.backups()
        manager = self.ctx.service.manager
        store = manager.backups if manager else None
        n = len(backups)
        self.count.setText(f"{n} snapshot{'' if n == 1 else 's'}" if n else "")
        if store is not None:
            daily = (f", plus the newest one of each of the last {store.keep_daily} days"
                     if store.keep_daily else "")
            self.retention.setText(f"Faraday keeps the newest {store.keep_recent}{daily}. "
                                   "Older snapshots are removed automatically.")
        if not backups:
            self.rows.addWidget(EmptyState(
                "archive", "No snapshots yet",
                "The first snapshot is taken the next time you add, edit or delete an item."))
            return
        for i, b in enumerate(backups):
            if i:
                self.rows.addWidget(divider())
            self.rows.addWidget(self._row(b, newest=(i == 0)))

    def _row(self, info, newest: bool) -> QWidget:
        w = QWidget()
        line = QHBoxLayout(w)
        line.setContentsMargins(2, 4, 2, 4)
        line.setSpacing(theme.SPACE["md"])
        line.addWidget(IconLabel("archive", 18, "accent" if newest else "text_muted"))
        text = QVBoxLayout()
        text.setSpacing(1)
        text.addWidget(label(_local(info.created)))
        detail = f"{relative(info.created)}, {_size(info.size)}"
        text.addWidget(label(detail + (", newest" if newest else ""), "small"))
        line.addLayout(text, 1)
        restore = button("Restore", "", "rotate-ccw", partial(self._restore, info.path))
        restore.setToolTip("Replace the vault with this snapshot")
        line.addWidget(restore, 0, Qt.AlignVCenter)
        return w

    # ---------------------------------------------------------------- actions

    def _parent(self):
        """Where to show a message once this page may have been destroyed by a lock."""
        return self if alive(self) else self.ctx.window

    def _show_busy(self, text: str):
        self._busy = BusyDialog(self, text)
        self._busy.show()

    def _hide_busy(self):
        if self._busy is not None and alive(self._busy):
            self._busy.accept()
            self._busy.deleteLater()
        self._busy = None

    def _restore(self, path: str):
        if not os.path.exists(path):
            message(self, "Snapshot not found", "That snapshot is no longer on disk.", "error")
            self.on_show()
            return
        password = self.ctx.guard.master_password(self, "restore this backup")
        if not password or not alive(self):
            return
        stamp = os.path.basename(path)
        if not confirm(
                self, "Restore this snapshot?",
                f"The vault will be replaced with {stamp}. The current vault is snapshotted first, "
                "so this can be undone by restoring that snapshot. The vault locks afterwards and "
                "you unlock it again with the password that was in use when this snapshot was taken.",
                "Restore", danger=True):
            return
        self._restore_with(path, password)

    def _ask_snapshot_password(self, path: str):
        dlg = PasswordPromptDialog(
            self, "This snapshot has an earlier password",
            "Your master password was changed after this snapshot was taken. Enter the one that was in use then.",
            lambda pw, cb: self.ctx.service.check_snapshot_password(path, pw, cb, lambda _e: cb(False)), "Restore",
            wrong="That password does not open this snapshot.")
        if dlg.exec() == PasswordPromptDialog.Accepted and dlg.password and alive(self):
            self._restore_with(path, dlg.password)

    def _restore_with(self, path: str, password: bytes):
        self._show_busy("Restoring the snapshot...")

        def done(count):
            self._hide_busy()
            self.ctx.toast(f"Snapshot restored with {count} item{'' if count == 1 else 's'}. Unlock to continue.")

        def failed(exc):
            self._hide_busy()
            if isinstance(exc, SnapshotPasswordError) and alive(self) and self.ctx.service.is_unlocked:
                self._ask_snapshot_password(path)
                return
            parent = self._parent()
            if parent is not None:
                message(parent, "Could not restore the snapshot",
                        f"Nothing was changed.\n\nDetails: {str(exc) or type(exc).__name__}", "error")
        self.ctx.service.restore_backup(path, password, done, failed)

    def _remove_unused(self):
        agreed = dict(self.unused)
        if not agreed or not self.ctx.guard.require(SENSITIVE, self, "remove the unused files") or not alive(self):
            return
        if not confirm(self, "Remove these files for good?",
                       f"{self._unused_name()}. This cannot be undone. If you replaced this vault with another copy of it, "
                       "that copy may still need them. Keep them in that case.", "Remove", danger=True) or not alive(self):
            return
        self._show_busy("Removing the files...")

        def done(count):
            self._hide_busy()
            self.ctx.toast(f"{plural(count, 'file')} removed")
            if alive(self):
                self.ctx.service.find_unused_documents(self._show_unused)

        def failed(exc):
            self._hide_busy()
            parent = self._parent()
            if parent is not None:
                message(parent, "Could not remove the files", str(exc) or type(exc).__name__, "error")
            if alive(self):
                self.ctx.service.find_unused_documents(self._show_unused)
        self.ctx.service.remove_unused_documents(agreed, done, failed)

    def _export(self):
        folder = QFileDialog.getExistingDirectory(self, "Choose where to save the backup")
        if not folder or not alive(self):
            return
        self.export_button.setEnabled(False)
        self._show_busy("Copying and verifying your vault and its attachments...")

        def done(result_folder):
            self._hide_busy()
            self.ctx.toast("Full backup exported")
            if alive(self):
                self.export_button.setEnabled(True)
                self.on_show()
                near = backup_reminder.same_drive(self.ctx.service.path, result_folder) if self.ctx.service.path else False
                message(self, "Backup exported",
                        f"Your vault and its attachments were copied and verified in:\n{result_folder}" +
                        ("\n\nThis folder is on the same drive as your vault. If that drive fails, both are lost, so keep "
                         "a copy on another drive too." if near else ""),
                        "warning" if near else "success")

        def failed(exc):
            self._hide_busy()
            if alive(self):
                self.export_button.setEnabled(True)
            parent = self._parent()
            if parent is not None:
                message(parent, "Could not export the backup", str(exc) or type(exc).__name__, "error")
        self.ctx.service.export_full_backup(folder, done, failed)

    def _emergency_sheet(self):
        vault = self.ctx.service.path
        name = f"{vault_title(vault)} emergency sheet.pdf"
        path, _ = QFileDialog.getSaveFileName(self, "Save the emergency sheet", os.path.join(str(documents_dir()), name), "PDF (*.pdf)")
        if not path or not alive(self):
            return
        if not path.lower().endswith(".pdf"):
            path += ".pdf"
        try:
            emergency_sheet.save(path, vault)
        except OSError as exc:
            message(self, "Could not save the sheet", str(exc) or type(exc).__name__, "error")
            return
        if confirm(self, "Print it, then write on it by hand",
                   "The sheet has empty lines for your master password. Faraday never puts the password in the file. "
                   "Write it on the printed page and keep that page somewhere safe, away from this PC.",
                   "Open it to print", cancel_text="Later"):
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))

    def _open_folder(self):
        manager = self.ctx.service.manager
        directory = manager.backups.directory if manager and manager.backups else None
        if directory and os.path.isdir(directory):
            QDesktopServices.openUrl(QUrl.fromLocalFile(directory))
        else:
            self.ctx.toast("There are no snapshots yet", "info")
