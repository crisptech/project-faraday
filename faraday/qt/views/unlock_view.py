"""Lock screen: choose a vault, enter the master password; plus the create-vault dialog."""

import os
from typing import List, Optional

from cryptography.exceptions import InvalidTag
from PySide6.QtCore import QPoint, Qt, Signal
from PySide6.QtWidgets import (
    QComboBox, QFileDialog, QHBoxLayout, QLineEdit, QMenu, QProgressBar, QSizePolicy, QVBoxLayout, QWidget,
)

from ... import quick_unlock, recent
from ...paths import default_vaults_dir
from ...vault.errors import VaultInUseError
from .. import icons
from ..design.components import Mesh
from ..design.tokens import TITLE_BAR
from ..services.vault_service import KDF_LEVELS
from ..widgets.common import SecretLineEdit, alive, button, label
from ..widgets.dialogs import FaradayDialog
from ..widgets.master_password import MasterPasswordEdit
from ..widgets.title_bar import Mark

MIN_LENGTH = 8  # of a new master password
LOCK_REASONS = {
    "auto_timeout": "Locked after a period of inactivity.",
    "session_lock": "Locked because Windows was locked or went to sleep.",
    "minimized": "Locked when the window was minimised.",
    "restored_backup": "Backup restored. Unlock to continue.",
    "closed": "",
    "manual": "",
    "switch_vault": "",
}


def describe_open_error(exc: BaseException) -> str:
    if isinstance(exc, quick_unlock.QuickUnlockError):
        return str(exc)
    if isinstance(exc, InvalidTag):
        return "Wrong password, or the vault file is damaged."
    if isinstance(exc, VaultInUseError):
        return "This vault is open in another Faraday window or the command line. Close it there first."
    if isinstance(exc, FileNotFoundError):
        return "The vault file was not found. It may have been moved or renamed."
    if isinstance(exc, FileExistsError):
        return "A file with that name already exists. Faraday never overwrites an existing file."
    if isinstance(exc, ValueError):
        return f"This file is not a readable Faraday vault ({exc})."
    return f"Could not open the vault: {exc}"


def vault_title(path: str) -> str:
    name = os.path.basename(path or "")
    return name[:-6] if name.lower().endswith(".vault") and len(name) > 6 else name


class UnlockView(QWidget):
    open_generator = Signal()

    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self.path: Optional[str] = None
        self.paths: List[str] = []
        self.setObjectName("UnlockView")
        self.mesh = Mesh(self)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, TITLE_BAR, 0, 18)
        outer.addStretch(1)
        form = QWidget()
        form.setFixedWidth(340)
        outer.addWidget(form, 0, Qt.AlignHCenter)
        outer.addStretch(1)
        foot = label("Works fully offline. By Crisp Tech.", "small")
        outer.addWidget(foot, 0, Qt.AlignHCenter)
        col = QVBoxLayout(form)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(12)

        col.addWidget(Mark(64), 0, Qt.AlignHCenter)
        col.addSpacing(6)
        self.heading = label("", "display", wrap=True)
        self.heading.setTextFormat(Qt.PlainText)
        self.heading.setAlignment(Qt.AlignCenter)
        col.addWidget(self.heading)
        self.reason = label("", "muted", wrap=True)
        self.reason.setAlignment(Qt.AlignCenter)
        col.addWidget(self.reason)
        col.addSpacing(8)

        self.caption = label("Master password", "muted")
        col.addWidget(self.caption)
        self.password = MasterPasswordEdit(
            lambda: (self.heading.text(), "Enter your master password to open it."), large=True)
        self.password.edit.setAccessibleName("Master password")
        self.password.returnPressed.connect(self._unlock)
        col.addWidget(self.password)
        self.error = label("", "error", wrap=True)
        self.error.hide()
        col.addWidget(self.error)
        self.unlock_btn = button("Unlock", "primary", on_click=self._unlock)
        self.hello_btn = button("Use Windows Hello", "", "fingerprint-pattern", self._unlock_with_hello)
        self.create_btn = button("Create a vault", "primary", on_click=self._create)
        self.open_btn = button("Open a vault file", "", "folder-open", self._browse)
        for b in (self.unlock_btn, self.hello_btn, self.create_btn, self.open_btn):
            b.setProperty("scale", "large")
            col.addWidget(b)
        self.password.secureChanged.connect(lambda secure: self.unlock_btn.setVisible(bool(self.path) and not secure))
        self.hello_note = label("Windows Hello needs your master password this time.", "small", wrap=True)
        self.hello_note.setAlignment(Qt.AlignCenter)
        col.addWidget(self.hello_note)
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.setAccessibleName("Unlocking")
        self.progress.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        keep = self.progress.sizePolicy()
        keep.setRetainSizeWhenHidden(True)  # the form must not jump while unlocking
        self.progress.setSizePolicy(keep)
        self.progress.hide()
        col.addWidget(self.progress)

        links = QHBoxLayout()
        self.switch = button("Switch or create vault", "link", on_click=self._switch_menu)
        links.addWidget(self.switch)
        links.addStretch(1)
        links.addWidget(button("Generator", "link", on_click=self.open_generator.emit))
        col.addLayout(links)
        self.refresh()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.mesh.setGeometry(self.rect())
        self.mesh.lower()

    # ---------------------------------------------------------------- state

    def refresh(self, reason: str = "", select: Optional[str] = None):
        """Back to a clean, locked state, showing ``select`` or the most recent vault."""
        paths = recent.load_recent()
        known = {os.path.normcase(p) for p in paths}
        default_dir = default_vaults_dir(create=False)
        if default_dir.is_dir():
            for name in sorted(os.listdir(default_dir)):
                p = str(default_dir / name)
                if name.lower().endswith(".vault") and os.path.isfile(p) and os.path.normcase(p) not in known:
                    paths.append(p)
        self.paths = paths
        text = LOCK_REASONS.get(reason, "")
        self.reason.setText(text)
        self._choose(select if select and os.path.isfile(select) else (paths[0] if paths else None))
        self.reason.setVisible(bool(self.reason.text()))

    def _choose(self, path: Optional[str]):
        self.path = path
        self.heading.setText(f"{vault_title(path)} is locked" if path else "Welcome to Faraday")
        self.heading.setToolTip(path or "")
        if not path:
            self.reason.setText("Your passwords, cards and documents, encrypted on this PC. Nothing is sent anywhere.")
        for w in (self.caption, self.password, self.unlock_btn, self.switch):
            w.setVisible(bool(path))
        for w in (self.create_btn, self.open_btn):
            w.setVisible(not path)
        self._refresh_hello()
        self.password.clear()
        self.password.reset_mode()
        self.password.set_invalid(False)
        self.error.hide()
        self._set_busy(False)
        if path:
            self.password.setFocus()

    def _refresh_hello(self):
        ready = self.ctx.service.hello_ready(self.path)
        self.hello_btn.setVisible(ready)
        self.hello_note.setVisible(bool(self.path) and not ready and quick_unlock.enabled(self.path))

    def _set_busy(self, busy: bool):
        self.progress.setVisible(busy)
        for w in (self.password, self.unlock_btn, self.hello_btn, self.switch):
            w.setEnabled(not busy)
        self.unlock_btn.setText("Unlocking..." if busy else "Unlock")

    def _show_error(self, text: str):
        self.error.setText(text)
        self.error.show()

    # ---------------------------------------------------------------- actions

    def _unlock(self):
        pw = self.password.text()
        if not self.path or not pw or self.progress.isVisible():
            return
        self.error.hide()
        self.password.set_invalid(False)
        self._set_busy(True)

        def failed(exc):
            if not alive(self):
                return
            self._set_busy(False)
            self.password.clear()
            self._show_error(describe_open_error(exc))
            self.password.set_invalid(True)
            self.password.setFocus()
        self.ctx.service.open(self.path, pw.encode("utf-8"), on_error=failed)
        self.password.clear()

    def _unlock_with_hello(self):
        if not self.path or self.progress.isVisible():
            return
        self.password.clear()
        self.password.set_invalid(False)
        self.error.hide()
        self._set_busy(True)

        def failed(exc):
            if alive(self):
                self._set_busy(False)
                self._refresh_hello()
                self._show_error(describe_open_error(exc))
                self.password.setFocus()
        self.ctx.service.open_with_hello(self.path, on_error=failed)

    def _switch_menu(self):
        menu = QMenu(self)
        names = [vault_title(p) for p in self.paths]
        for path, name in zip(self.paths, names):
            shown = name if names.count(name) == 1 else f"{name}  ({os.path.dirname(path)})"
            action = menu.addAction(icons.icon("vault", size=16), shown.replace("&", "&&"),
                                    lambda p=path: self._pick(p))
            action.setToolTip(path)
        menu.setToolTipsVisible(True)
        menu.addSeparator()
        menu.addAction(icons.icon("folder-open", size=16), "Open another vault file", self._browse)
        menu.addAction(icons.icon("plus", size=16), "Create a new vault", self._create)
        menu.exec(self.switch.mapToGlobal(QPoint(0, self.switch.height() + 4)))
        menu.deleteLater()

    def _pick(self, path: str):
        self.reason.hide()
        self._choose(path)

    def _browse(self):
        start = str(default_vaults_dir(create=False))
        path, _ = QFileDialog.getOpenFileName(self, "Open vault", start, "Faraday vaults (*.vault);;All files (*)")
        if path:
            path = os.path.normpath(path)
            if os.path.normcase(path) not in {os.path.normcase(p) for p in self.paths}:
                self.paths.insert(0, path)
            self._pick(path)

    def _create(self):
        CreateVaultDialog(self, self.ctx).exec()


class CreateVaultDialog(FaradayDialog):
    def __init__(self, parent, ctx):
        super().__init__(parent, "Create a new vault", 480)
        self.ctx = ctx
        self.body.addWidget(label("Create a new vault", "page"))
        self.body.addWidget(label(
            "Choose where to keep it and a master password. There is no way to recover a forgotten "
            "master password, so make it memorable and write it down somewhere safe.", "muted", wrap=True))

        self.body.addWidget(label("File", "overline"))
        row = QHBoxLayout()
        self.path_edit = QLineEdit(str(default_vaults_dir(create=False) / "My vault.vault"))
        self.path_edit.setAccessibleName("Vault file")
        row.addWidget(self.path_edit, 1)
        row.addWidget(button("Browse", "ghost", "folder-open", self._browse))
        self.body.addLayout(row)

        self.body.addWidget(label("Master password", "overline"))
        self.pw1 = SecretLineEdit(f"At least {MIN_LENGTH} characters", meter=True, caps_hint=True)
        self.pw1.setAccessibleName("Master password")
        self.pw2 = SecretLineEdit()
        self.pw2.setAccessibleName("Master password again")
        self.body.addWidget(self.pw1)
        self.body.addWidget(label("Repeat master password", "overline"))
        self.body.addWidget(self.pw2)

        self.body.addWidget(label("Key strength", "overline"))
        self.level = QComboBox()
        self.level.setAccessibleName("Key strength")
        for key, (name, desc) in KDF_LEVELS.items():
            self.level.addItem(f"{name}: {desc}", key)
        self.body.addWidget(self.level)

        self.error = label("", "error", wrap=True)
        self.error.hide()
        self.body.addWidget(self.error)
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.hide()
        self.body.addWidget(self.progress)
        self.add_button("Cancel", "ghost", self.reject)
        self.create_btn = self.add_button("Create vault", "primary", self._submit, default=True)

    def _browse(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "Create vault", self.path_edit.text(), "Faraday vaults (*.vault)",
            options=QFileDialog.Option.DontConfirmOverwrite,
        )
        if path:
            self.path_edit.setText(path if path.lower().endswith(".vault") else path + ".vault")

    def _fail(self, text):
        self.error.setText(text)
        self.error.show()

    def _submit(self):
        path = self.path_edit.text().strip()
        if path and not path.lower().endswith(".vault"):
            path += ".vault"
        pw1, pw2 = self.pw1.text(), self.pw2.text()
        if not path:
            return self._fail("Choose where to save the vault.")
        if os.path.exists(path):
            return self._fail("A file with that name already exists. Faraday never overwrites an existing file.")
        if not os.path.isdir(os.path.dirname(os.path.abspath(path))):
            return self._fail("That folder does not exist.")
        if len(pw1) < MIN_LENGTH:
            return self._fail(f"Use at least {MIN_LENGTH} characters for the master password.")
        if pw1 != pw2:
            return self._fail("The two passwords do not match.")
        self.error.hide()
        self.progress.show()
        self.create_btn.setEnabled(False)

        def done(_):
            if alive(self):
                self.accept()

        def failed(exc):
            if not alive(self):
                return
            self.progress.hide()
            self.create_btn.setEnabled(True)
            self._fail(describe_open_error(exc))
        self.ctx.service.create(path, pw1.encode("utf-8"), self.level.currentData(), done, failed)
