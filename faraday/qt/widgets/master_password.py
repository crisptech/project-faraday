"""The field for the master password: typed right here, or on the secure screen if that is turned on."""

from typing import Callable, Tuple

from PySide6.QtCore import QEvent, Qt, Signal

from ...secure_desktop import ENTERED, FAILED, TIMED_OUT, Answer
from ..services import secure_entry
from .common import SecretLineEdit, alive, button, label

OPEN, WAITING = "Enter it on the secure screen", "Waiting for the secure screen..."


class MasterPasswordEdit(SecretLineEdit):
    """``question()`` gives the title and text the secure screen shows.

    A password typed there arrives as if it had been typed here: ``text()``
    has it and ``returnPressed`` is emitted.
    """

    secureChanged = Signal(bool)  # the owner hides its own "Unlock" button while there is nothing to type here
    askingChanged = Signal(bool)

    def __init__(self, question: Callable[[], Tuple[str, str]], placeholder: str = "", large: bool = False, parent=None):
        super().__init__(placeholder, caps_hint=True, large=large, parent=parent)
        self._question, self.secure, self._asking = question, False, False
        self.open_button = button(OPEN, "primary", "lock", self.ask)
        if large:
            self.open_button.setProperty("scale", "large")
        self.open_button.setDefault(True)
        self.open_button.installEventFilter(self)
        self.here = button("Type it here instead", "link", on_click=lambda: self._set_secure(False, focus=True))
        self.note = label("", "small", wrap=True)
        for w in (self.open_button, self.note):
            self.layout().addWidget(w)
        self.layout().addWidget(self.here, 0, Qt.AlignLeft)
        self.reset_mode()

    def reset_mode(self) -> None:
        """Back to what the setting says, without a note from last time."""
        self._tell("")
        self._set_secure(secure_entry.on())

    def _tell(self, text: str) -> None:
        self.note.setText(text)
        self.note.setVisible(bool(text))
        self._make_room()

    def _make_room(self) -> None:
        """The lock screen centres its form, and then Qt does not ask how many lines a text needs."""
        self.note.setMinimumHeight(self.note.heightForWidth(self.width()) if self.note.text() else 0)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._make_room()

    def _set_secure(self, secure: bool, focus: bool = False) -> None:
        self.secure = secure
        self.edit.setVisible(not secure)
        self.reveal.setVisible(not secure)
        self.open_button.setVisible(secure)
        self.here.setVisible(secure)
        if secure:
            self.caps.hide()
        self.setFocusProxy(self.open_button if secure else self.edit)
        self.secureChanged.emit(secure)
        if focus:
            self.setFocus()

    def eventFilter(self, obj, event):
        if obj is self.open_button:
            if event.type() == QEvent.KeyPress and event.key() in (Qt.Key_Return, Qt.Key_Enter) and not event.isAutoRepeat():
                self.ask()
                return True
            return False
        return super().eventFilter(obj, event)

    def hideEvent(self, event):
        super().hideEvent(event)
        if self._asking:  # the prompt it belongs to is gone
            secure_entry.cancel()

    def ask(self) -> None:
        if self._asking or not self.open_button.isEnabled():
            return
        if secure_entry.ask(*self._question(), self._answered):
            self._tell("")
            self._wait(True)

    def _wait(self, asking: bool) -> None:
        self._asking = asking
        self.open_button.setEnabled(not asking)
        self.open_button.setText(WAITING if asking else OPEN)
        self.here.setEnabled(not asking)
        self.askingChanged.emit(asking)

    def _answered(self, answer: Answer) -> None:
        password = answer.password or bytearray()
        try:
            if not alive(self):
                return
            self._wait(False)
            window = self.window()
            if window.isVisible():
                window.activateWindow()
            if answer.outcome == ENTERED and self.isVisible():
                self.edit.setText(password.decode("utf-8"))
                self.returnPressed.emit()
                return
            if answer.outcome == FAILED:
                self._tell("The secure screen could not open. You can type the password here, "
                           "where other programs could record it.")
                self._set_secure(False)
            elif answer.outcome == TIMED_OUT:
                self._tell("Nothing was typed on the secure screen, so Faraday came back.")
            if self.isVisible():
                self.setFocus()
        finally:
            password[:] = bytes(len(password))
