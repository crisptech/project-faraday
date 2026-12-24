"""Changing the master password of the open vault. Everything happens off the GUI thread (see VaultManager.rekey)."""

from PySide6.QtWidgets import QComboBox, QProgressBar

from ... import quick_unlock
from ...vault.crypto import get_argon2_params
from ...vault.errors import VaultLockedError, WrongPasswordError
from ..formats import plural
from ..services.vault_service import KDF_LEVELS
from ..widgets.common import SecretLineEdit, alive, label
from ..widgets.dialogs import FaradayDialog, confirm, message

KEEP, REMOVE = False, True


class ChangePasswordDialog(FaradayDialog):
    def __init__(self, parent, ctx, hello_changed=lambda: None):
        super().__init__(parent, "Change master password", 500)
        self.ctx = ctx
        self._hello_changed = hello_changed  # called once Windows Hello is on again, after this dialog has closed
        self._working = False
        self.body.addWidget(label("Change master password", "page"))
        self.body.addWidget(label(
            "The vault and every document in it are encrypted again. There is no way to recover a forgotten "
            "master password, so write the new one down somewhere safe.", "muted", wrap=True))

        self.current = SecretLineEdit("Current master password", caps_hint=True)
        self.new = SecretLineEdit("New master password", meter=True)
        self.repeat = SecretLineEdit("New master password again")
        for title, edit in (("Current master password", self.current), ("New master password", self.new),
                            ("Repeat new master password", self.repeat)):
            self.body.addWidget(label(title, "overline"))
            self.body.addWidget(edit)

        self.body.addWidget(label("Key strength", "overline"))
        self.level = QComboBox()
        self.level.setAccessibleName("Key strength")
        now = ctx.service.manager.kdf_params
        for key, (name, desc) in KDF_LEVELS.items():
            self.level.addItem(f"{name}: {desc}", key)
            if get_argon2_params(key) == now:
                self.level.setCurrentIndex(self.level.count() - 1)
        if get_argon2_params(self.level.currentData()) != now:  # an older or custom setting
            self.level.insertItem(0, "Keep the current setting", None)
            self.level.setCurrentIndex(0)
        self._level_before = self.level.currentData()
        self.body.addWidget(self.level)

        self.snapshots = QComboBox()
        self.snapshots.setAccessibleName("Old snapshots")
        self.snapshots.addItem("Keep them. They still open with the old password", KEEP)
        self.snapshots.addItem("Remove them. Choose this if someone may know the old password", REMOVE)
        if ctx.service.backups():
            self.body.addWidget(label("Old snapshots", "overline"))
            self.body.addWidget(self.snapshots)
        else:
            self.snapshots.hide()
        notes = "Full backups and exports you made earlier keep the password they were made with."
        self._hello = quick_unlock.enabled(ctx.service.path)
        if self._hello:
            notes += " Windows Hello is turned off for this vault, and you can turn it on again right after."
        self.body.addWidget(label(notes, "small", wrap=True))

        self.error = label("", "error", wrap=True)
        self.error.hide()
        self.body.addWidget(self.error)
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.setAccessibleName("Changing the master password")
        self.progress.hide()
        self.body.addWidget(self.progress)
        self.cancel = self.add_button("Cancel", "ghost", self.reject)
        self.ok = self.add_button("Change password", "primary", self._submit, default=True)

    def reject(self):
        if not self._working or not self.ctx.service.is_unlocked:  # the change cannot be stopped halfway
            super().reject()

    def _fail(self, text: str, field=None):
        self.error.setText(text)
        self.error.show()
        if field is not None:
            field.setFocus()

    def _set_working(self, on: bool):
        self._working = on
        self.progress.setVisible(on)
        for w in (self.current, self.new, self.repeat, self.level, self.snapshots, self.cancel, self.ok):
            w.setEnabled(not on)

    def _submit(self):
        current, new = self.current.text(), self.new.text()
        if not current:
            return self._fail("Enter your current master password.", self.current)
        if len(new) < 8:
            return self._fail("Use at least 8 characters for the new master password.", self.new)
        if new != self.repeat.text():
            return self._fail("The two new passwords do not match.", self.repeat)
        level, remove = self.level.currentData(), self.snapshots.currentData()
        if new == current and level == self._level_before:
            return self._fail("That is the password you already use.", self.new)
        self.error.hide()
        self._set_working(True)
        ctx, parent, hello, hello_changed = self.ctx, self.parentWidget(), self._hello, self._hello_changed

        def done(result):
            if alive(self):
                self._working = False
                self.accept()
            ctx.toast("Master password changed")
            if remove and result.snapshots_left != 0:  # said even if the vault has locked meanwhile
                count = "Some" if result.snapshots_left is None else plural(result.snapshots_left, "old copy", "old copies")
                message(parent if alive(parent) else ctx.window, "Some old copies may still be there",
                        f"{count} of the vault could not be removed, perhaps because another program has the file "
                        "open. They still open with the old password. Faraday tries again when you next unlock the "
                        "vault. You can also delete them by hand from the snapshots folder (Tools, Backups).", "warning")
            if not ctx.service.is_unlocked or not alive(parent):
                return
            if hello and alive(parent) and ctx.service.is_unlocked and confirm(
                    parent, "Turn Windows Hello on again?",
                    "It was turned off because the vault has a new key.", "Turn on", cancel_text="Not now"):
                def on(_=None):
                    ctx.toast("Windows Hello is on for this vault")
                    hello_changed()
                ctx.service.enable_hello(on,
                                         lambda _e: ctx.toast("Windows Hello did not work, so it stays off", "warning"))

        def failed(exc):
            if not alive(self) or not ctx.service.is_unlocked:
                if alive(self):
                    self._working = False
                    super(ChangePasswordDialog, self).reject()
                why = ("The vault locked before the change was finished."
                       if isinstance(exc, VaultLockedError) else str(exc) or type(exc).__name__)
                message(ctx.window, "The master password was not changed",
                        f"{why} Your old master password still works.", "warning")
                return
            self._set_working(False)
            if isinstance(exc, WrongPasswordError):
                self.current.clear()
                self._fail("That is not your current master password.", self.current)
            else:
                self._fail(f"The master password was not changed. {str(exc) or type(exc).__name__}")
        ctx.service.change_password(current.encode("utf-8"), new.encode("utf-8"), level, remove, done, failed)
