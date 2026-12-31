"""
Import from other password managers or another Faraday vault, and export
everything into one password-protected ``.faraday`` archive.

Faraday deliberately offers no plaintext export.
"""

import os
from typing import List, Optional, Union

from cryptography.exceptions import InvalidTag
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QFileDialog, QGridLayout, QHBoxLayout, QLabel, QProgressBar, QVBoxLayout, QWidget,
)

from ...models.schema import REGISTRY
from ...transfer import importers
from ...transfer.archive import EXTENSION
from ...vault.security import secure_delete_file
from .. import theme
from ..context import Page, page_layout
from ..design.components import ElidedLabel, page_header
from ..formats import plural
from ..services import qr
from ..services.guard import CRITICAL, SENSITIVE
from ..services.workers import run_async
from ..widgets.common import Banner, Card, IconLabel, SecretLineEdit, alive, button, label
from ..widgets.dialogs import BusyDialog, FaradayDialog, confirm, message

SOURCES = (
    ("Browsers", "Chrome, Edge, Firefox and other browsers: export the saved passwords as a .csv file."),
    ("Bitwarden", "Export as .json, which holds more than .csv. Choose the unencrypted one."),
    ("KeePass", "KeePass 2: export as .xml. KeePassXC: export as .csv."),
    ("Other managers", "1Password, LastPass, Dashlane, Proton Pass and Apple Passwords: export as .csv."),
    ("Google Authenticator", "On the phone, choose Transfer accounts, then Export. Photograph each QR code (PNG or "
                             "JPEG), bring the pictures to this PC and choose them all at once."),
    ("Faraday", "A .faraday archive, or another .vault file. You will need its password."),
)


class ArchivePasswordDialog(FaradayDialog):
    """Ask for the password of an archive or other vault being imported."""

    def __init__(self, parent, filename: str, error: str = ""):
        super().__init__(parent, "Password needed", 420)
        self.password: Optional[bytes] = None
        self.body.addWidget(label("Password needed", "page"))
        self.body.addWidget(label(f"Enter the password for {filename}.", "muted", wrap=True))
        self.edit = SecretLineEdit("Password", caps_hint=True)
        self.edit.returnPressed.connect(self._ok)
        self.body.addWidget(self.edit)
        if error:
            self.body.addWidget(label(error, "error", wrap=True))
        self.add_button("Cancel", "ghost", self.reject)
        self.add_button("Open", "primary", self._ok, default=True)

    def _ok(self):
        if self.edit.text():
            self.password = self.edit.text().encode("utf-8")
            self.accept()


class ExportPasswordDialog(FaradayDialog):
    def __init__(self, parent):
        super().__init__(parent, "Export encrypted archive", 460)
        self.password: Optional[bytes] = None
        self.body.addWidget(label("Choose an archive password", "page"))
        self.body.addWidget(label(
            "The archive holds every item and document in this vault, encrypted with this password. "
            "It can be different from your master password. Without it the archive cannot be opened.",
            "muted", wrap=True))
        self.pw1 = SecretLineEdit("Archive password", generator=True, meter=True)
        self.pw2 = SecretLineEdit("Repeat archive password")
        self.body.addWidget(self.pw1)
        self.body.addWidget(self.pw2)
        self.error = label("", "error", wrap=True)
        self.error.hide()
        self.body.addWidget(self.error)
        self.add_button("Cancel", "ghost", self.reject)
        self.add_button("Choose where to save", "primary", self._ok, default=True)

    def _ok(self):
        if len(self.pw1.text()) < 8:
            self.error.setText("Use at least 8 characters.")
        elif self.pw1.text() != self.pw2.text():
            self.error.setText("The two passwords do not match.")
        else:
            self.password = self.pw1.text().encode("utf-8")
            self.accept()
            return
        self.error.show()


def _some(texts) -> str:
    return "; ".join(texts[:4]) + (f"; and {len(texts) - 4} more" if len(texts) > 4 else "")


def _code_name(entry, before: str, after: str = "") -> str:
    return entry.service_name + (f"{before}{entry.site_note}{after}" if entry.site_note else "")


def _carried(result: importers.ImportResult) -> str:
    """What the items bring along, so something missing shows before the import."""
    names = {"notes": "notes", "codes": "two-factor codes", "tags": "tags", "favourites": "a favourite mark"}
    parts = [f"{names[key]} on {n}" for key, n in result.carries().items() if n]
    if not parts:
        return ""
    return f"With {', '.join(parts[:-1])}{' and ' if parts[:-1] else ''}{parts[-1]}."


class ImportPreviewDialog(FaradayDialog):
    def __init__(self, parent, path: str, result: importers.ImportResult):
        super().__init__(parent, "Import preview", 520)
        self.body.addWidget(label("Ready to import", "page"))
        self.body.addWidget(label(f"{os.path.basename(path)}  ·  {importers.FORMATS[result.format]}", "muted"))
        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(8)
        for i, (type_id, n) in enumerate(sorted(result.counts().items())):
            spec = REGISTRY.get(type_id)
            grid.addWidget(IconLabel(spec.icon if spec else "file-question", 18, "accent"), i, 0)
            grid.addWidget(QLabel(spec.plural if spec else "Unreadable items"), i, 1)
            count = QLabel(str(n))
            count.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            grid.addWidget(count, i, 2)
        card = Card("soft")
        card.layout_.addLayout(grid)
        if not result.entries:
            card.layout_.addWidget(label("Nothing new to import.", "muted"))
        codes = result.format in ("authenticator", "qr")
        self.carries = label("" if codes else _carried(result), "muted", wrap=True)
        self.carries.setVisible(bool(self.carries.text()))
        card.layout_.addWidget(self.carries)
        if codes:  # which ones, because a picture does not show it
            for entry in result.entries[:8]:
                line = ElidedLabel(_code_name(entry, "  ·  "), "muted")
                line.setToolTip(line.text())
                card.layout_.addWidget(line)
            if len(result.entries) > 8:
                card.layout_.addWidget(label(f"and {len(result.entries) - 8} more", "muted"))
        self.body.addWidget(card)
        self.match, self.into_logins = None, False
        if result.matches:
            n = len(result.matches)
            self.match = QCheckBox("Add 1 code to the login you already have" if n == 1 else
                                   f"Add {n} codes to the logins you already have")
            self.match.toggled.connect(lambda on: setattr(self, "into_logins", on))
            self.body.addWidget(self.match)
            names = _some([_code_name(e, " (", ")") for e in result.entries if e.entry_id in result.matches])
            self.body.addWidget(label(f"Same site and username: {names}. Without this, every code becomes a separate item.",
                                      "muted", wrap=True))
        if result.format == "authenticator":
            self.body.addWidget(label("Keep the codes on your phone until one from Faraday has worked.", "muted", wrap=True))
        if result.warning:
            self.body.addWidget(Banner(result.warning, "warning", "triangle-alert"))
        if result.duplicates:
            self.body.addWidget(Banner(f"{len(result.duplicates)} item(s) are already in this vault and will be skipped.",
                                       "info"))
        if result.skipped:
            self.body.addWidget(Banner(f"{len(result.skipped)} item(s) cannot be imported: {_some(result.skipped)}",
                                       "warning", "triangle-alert"))
        if result.stays:
            self.body.addWidget(Banner(f"Faraday cannot import these, so they stay in the file: {_some(result.stays)}",
                                       "warning", "triangle-alert"))
        self.add_button("Cancel", "ghost", self.reject)
        ok = self.add_button(f"Import {plural(len(result.entries), 'code' if codes else 'item')}",
                             "primary", self.accept, default=True)
        ok.setEnabled(bool(result.entries))


class TransferPage(Page):
    key = "transfer"
    title = "Import and export"
    icon = "upload"

    def __init__(self, ctx, parent=None):
        super().__init__(ctx, parent)
        self._busy: Optional[BusyDialog] = None
        content = QWidget()
        col = QVBoxLayout(content)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(theme.SPACE["xl"])
        head, _ = page_header(
            "Import and export",
            "Bring in passwords and two-factor codes, or move this whole vault "
            "somewhere else in one encrypted file.",
            back=("Tools", lambda: ctx.navigate("tools")))
        col.addLayout(head)

        imp = Card(margins=20, spacing=12)
        row = QHBoxLayout()
        row.addWidget(IconLabel("upload", 22, "accent_text"))
        row.addWidget(label("Import", "heading"), 1)
        self.paste_btn = button("Paste QR code", "", "qr-code", self.paste_picture,
                                "Reads a picture you copied, for example with Win+Shift+S")
        row.addWidget(self.paste_btn)
        row.addWidget(button("Choose a file", "primary", "folder-open", self.start_import))
        imp.layout_.addLayout(row)
        for name, text in SOURCES:
            r = QHBoxLayout()
            r.setSpacing(12)
            n = label(name)
            n.setMinimumWidth(184)
            r.addWidget(n, 0, Qt.AlignTop)
            r.addWidget(label(text, "muted", wrap=True), 1)
            imp.layout_.addLayout(r)
        imp.layout_.addWidget(Banner(
            "Exports from other apps are not encrypted: anyone who finds the file or picture can read what is in it. "
            "Faraday offers to securely delete it after importing.", "warning", "triangle-alert"))
        col.addWidget(imp)

        exp = Card(margins=20, spacing=12)
        row = QHBoxLayout()
        row.addWidget(IconLabel("download", 22, "accent_text"))
        row.addWidget(label("Export", "heading"), 1)
        row.addWidget(button("Export encrypted archive", "primary", "lock", self.start_export))
        exp.layout_.addLayout(row)
        exp.layout_.addWidget(label(
            "Creates one .faraday file with every item and document, encrypted with a password you choose "
            "(Argon2id and AES-256-GCM, like the vault itself). Import it into any Faraday vault. "
            "Faraday never writes your secrets to an unencrypted file.", "muted", wrap=True))
        col.addWidget(exp)
        col.addStretch(1)
        page_layout(self, content)

    # ---------------------------------------------------------------- import

    def _show_busy(self, text: str):
        self._busy = BusyDialog(self.window(), text)
        self._busy.show()

    def _hide_busy(self):
        if self._busy is not None and alive(self._busy):
            self._busy.done(0)
        self._busy = None

    def start_import(self):
        paths, _ = QFileDialog.getOpenFileNames(self.window(), "Import from", os.path.expanduser("~"),
                                                importers.FILE_FILTER)
        if not paths or not alive(self) or not self.ctx.service.is_unlocked:
            return
        if all(qr.is_picture(path) for path in paths):
            self._parse_pictures(paths)
        elif len(paths) == 1:
            self._parse(paths[0], None)
        else:
            message(self.window(), "One file at a time", "Only pictures of QR codes can be imported together. "
                    "Choose the other files one by one.", "info")

    def paste_picture(self):
        image = self.ctx.clipboard.picture()
        if image.isNull():
            message(self.window(), "No picture on the clipboard", "Take a screenshot of the QR code first. "
                    "On Windows, press Win+Shift+S and draw a box around it.", "info")
        else:
            self._parse_pictures([], image)

    def _parse_pictures(self, paths: List[str], pasted=None):
        self._show_busy("Reading the QR code..." if len(paths) < 2 else "Reading the QR codes...")
        existing = self.ctx.service.manager.list_entries(include_opaque=True)

        def work():
            texts = [] if pasted is None else qr.read(pasted)
            for path in paths:
                found = qr.read(qr.load(path))
                if not found:
                    raise ValueError(f"No QR code found in {os.path.basename(path)}. Make sure all of it is in the "
                                     "picture and sharp, with some space around it.")
                texts += found
            if not texts:
                raise ValueError("No QR code found. Make sure all of it is in the picture, with some space around it.")
            return importers.from_qr(texts, existing)

        def done(result):
            self._preview(paths, result, False, pasted)

        def failed(exc):
            self._hide_busy()
            if alive(self) and self.ctx.service.is_unlocked:
                text = str(exc) if isinstance(exc, ValueError) else "The picture could not be read."
                message(self.window(), "Cannot import this picture", text, "error")
        run_async(work, done, failed)

    def _parse(self, path: str, password: Optional[bytes], error: str = ""):
        if password is None and os.path.splitext(path)[1].lower() in (EXTENSION, ".vault"):
            if os.path.normcase(os.path.abspath(path)) == os.path.normcase(self.ctx.service.path or ""):
                message(self.window(), "That is this vault", "Choose a different vault or archive to import.", "info")
                return
            dlg = ArchivePasswordDialog(self.window(), os.path.basename(path), error)
            if dlg.exec() != QDialog.Accepted:
                return
            password = dlg.password
        self._show_busy("Reading the file...")
        existing = self.ctx.service.manager.list_entries(include_opaque=True)

        def work():
            result = importers.load(path, password)
            importers.split_duplicates(result, existing)
            return result

        def failed(exc):
            self._hide_busy()
            if not alive(self):
                return
            if isinstance(exc, InvalidTag):
                self._parse(path, None, "That password is not right.")
            elif isinstance(exc, importers.NeedsPassword):
                self._parse(path, None)
            else:
                message(self.window(), "Cannot import this file", str(exc), "error")
        run_async(work, lambda r: self._preview(path, r, password is not None), failed)

    def _preview(self, path: Union[str, List[str]], result: importers.ImportResult, encrypted: bool, pasted=None):
        paths = [path] if isinstance(path, str) else path
        name = os.path.basename(paths[0]) if len(paths) == 1 else f"{len(paths)} pictures" if paths else "Pasted picture"
        self._hide_busy()
        if not alive(self) or not self.ctx.service.is_unlocked:
            return
        preview = ImportPreviewDialog(self.window(), name, result)
        if preview.exec() != QDialog.Accepted:
            return
        into = result.matches if preview.into_logins else {}
        if into and not (self.ctx.guard.require(SENSITIVE, self, "change these logins") and alive(self)
                         and self.ctx.service.is_unlocked):
            return
        entries = [e for e in result.entries if e.entry_id not in into]
        secrets = {into[e.entry_id]: e.totp_secret for e in result.entries if e.entry_id in into}
        codes = result.format in ("authenticator", "qr")
        self._show_busy(f"Importing {plural(len(result.entries), 'code' if codes else 'item')}...")

        def done(count):
            self._hide_busy()
            self.ctx.toast(f"Imported {plural(count, 'code' if codes else 'item')}")
            if pasted is not None:
                self.ctx.clipboard.clear_picture(pasted)
            if alive(self) and paths and not encrypted:
                self._offer_delete(paths, result.skipped + result.stays)
            if codes and alive(self) and self.ctx.service.is_unlocked:
                self.ctx.navigate("two_factor" if entries else "credential")

        def failed(exc):
            self._hide_busy()
            message(self.window(), "Import failed", f"Nothing was added. {exc}", "error")
        self.ctx.service.import_entries(entries, result.attachments, done, failed, codes=secrets)

    def _offer_delete(self, paths: List[str], only_there):
        """An export without encryption should not stay around, unless it holds something Faraday could not take."""
        many = len(paths) > 1
        name = f"the {len(paths)} pictures" if many else os.path.basename(paths[0])
        it, holds = ("them", "hold") if many else ("it", "holds")
        what = ("picture" if qr.is_picture(paths[0]) else "export file") + ("s" if many else "")
        secrets = "two-factor secrets" if qr.is_picture(paths[0]) else "passwords in plain text"
        if only_there:
            message(self.window(), f"Keep the {what} for now",
                    f"These are only in {name}: {_some(only_there)}. Save them elsewhere, then delete the "
                    f"{what.split()[-1]}: {'they' if many else 'it'} {holds} your {secrets}.", "warning")
        elif confirm(self.window(), f"Delete the {what}?",
                     f"{name[0].upper() + name[1:] if many else name} {holds} your {secrets}. Securely delete {it} now? "
                     f"{'They are' if many else 'It is'} overwritten first. On an SSD or USB stick, traces can still "
                     "remain.", "Securely delete", danger=True, cancel_text=f"Keep {it}"):
            left = [path for path in paths if not secure_delete_file(path)]
            if left:
                message(self.window(), f"Could not delete the {what}", "\n".join(left), "warning")
            else:
                self.ctx.toast(f"{what[0].upper()}{what[1:]} deleted")

    # ---------------------------------------------------------------- export

    def start_export(self):
        if not self.ctx.guard.require(CRITICAL, self, "export everything in this vault"):
            return
        dlg = ExportPasswordDialog(self.window())
        if dlg.exec() != QDialog.Accepted:
            return
        stem = os.path.splitext(self.ctx.service.vault_name())[0] or "Faraday"
        path, _ = QFileDialog.getSaveFileName(
            self.window(), "Save encrypted archive", os.path.join(os.path.expanduser("~"), "Documents", f"{stem}{EXTENSION}"),
            f"Faraday archive (*{EXTENSION})", options=QFileDialog.Option.DontConfirmOverwrite)
        if not path or not alive(self) or not self.ctx.service.is_unlocked:
            return
        if not path.lower().endswith(EXTENSION):
            path += EXTENSION
        if os.path.exists(path):
            message(self.window(), "File already exists", "Choose a new file name; Faraday never overwrites files.",
                    "warning")
            return
        self._show_busy("Encrypting the archive...")

        def done(written):
            self._hide_busy()
            self.ctx.toast("Encrypted archive saved")
            message(self.window(), "Archive saved", f"{written}\n\nKeep the archive password somewhere safe.",
                    "success")

        def failed(exc):
            self._hide_busy()
            message(self.window(), "Export failed", str(exc), "error")
        self.ctx.service.export_archive(path, dlg.password, done, failed)

    def on_show(self, entry_id=None):
        pass
