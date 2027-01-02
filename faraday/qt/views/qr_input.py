"""
Fill the two-factor field of an item from a QR code: found on the screen, or in
a picture that is pasted or opened from a file. Nothing is saved until the user saves the item.
"""

import os
from typing import List, Optional

from PySide6.QtCore import QEvent, QObject, QPoint, QTimer, Qt
from PySide6.QtGui import QImage, QKeySequence
from PySide6.QtWidgets import QDialog, QFileDialog, QHBoxLayout, QMenu, QWidget

from ... import totp
from ...models.merge import same_totp
from ...transfer import authenticator
from ...transfer.importers import PICTURES
from .. import icons, theme
from ..services import qr, screen
from ..services.workers import run_async
from ..widgets.common import alive, button, clear_layout, icon_button, label
from ..widgets.dialogs import FaradayDialog, confirm
from ..widgets.live_code import LiveCode

PICTURE_FILTER = f"Pictures ({PICTURES})"
NO_PICTURE = "There is no picture on the clipboard. Take a screenshot of the QR code first."
NO_CODE = "No QR code found. Make sure all of it is in the picture, with some space around it."
NOT_ON_SCREEN = "No QR code found on the screen. Zoom in or move it beside Faraday, then try again."


class PickCodeDialog(FaradayDialog):
    """Several codes in one picture: which one is it?"""

    def __init__(self, parent, codes: List[authenticator.Code]):
        super().__init__(parent, "Choose a code", 420)
        self.code = None
        self.body.addWidget(label("Choose a code", "page"))
        self.body.addWidget(label("The picture holds several two-factor codes. Which one is for this item?", "muted", wrap=True))
        for code in codes:
            lines = [code.name] + ([code.account] if code.account and code.account != code.name else [])
            b = button("", "choice", on_click=lambda c=code: self._pick(c))
            short = [b.fontMetrics().elidedText(line, Qt.ElideMiddle, 320) for line in lines]
            b.setText("\n".join(short).replace("&", "&&"))
            b.setAccessibleName(f"{lines[0]} ({lines[1]})" if lines[1:] else lines[0])
            if short != lines:
                b.setToolTip("\n".join(lines))
            self.body.addWidget(b)
        self.add_button("Cancel", "ghost", self.reject)

    def _pick(self, code):
        self.code = code
        self.accept()


class QrInput(QObject):
    """The QR code button of a secret field in ``editor`` (an EntryEditor), and Ctrl+V with a picture."""

    def __init__(self, editor, key: str, field):
        super().__init__(editor)
        self.editor, self.key, self.field = editor, key, field
        self.button = icon_button("qr-code", "Read a QR code", self._menu)
        field.add_button(self.button)
        field.edit.setPlaceholderText("Secret, link or QR picture")
        field.edit.installEventFilter(self)
        self.live = QWidget()  # sites ask for a code right after showing the secret, before the item is saved
        self.live.setLayout(QHBoxLayout())
        self.live.layout().setContentsMargins(0, 2, 0, 2)
        self.live.hide()
        self.shown: Optional[LiveCode] = None
        self.before = field.text()
        field.textChanged.connect(self._show_code)

    def _show_code(self, text: str):
        """The live code of a secret that was just entered. Shorter ones are still being typed."""
        if self.shown is not None:
            clear_layout(self.live.layout())
            self.shown = None
        text = text.strip()
        if text != self.before.strip() and len(text) >= 16 and totp.is_valid(text):
            self.shown = LiveCode(totp.parse(text))
            self.live.layout().addWidget(self.shown, 1)
            self.live.layout().addWidget(icon_button("copy", "Copy 2FA code", self.copy, size=16))
        self.live.setVisible(self.shown is not None)

    def copy(self):
        self.editor.ctx.clipboard.copy(self.shown.value(), "2FA code copied", secret=True)

    def eventFilter(self, obj, event):
        if (event.type() == QEvent.KeyPress and event.matches(QKeySequence.Paste)
                and self.editor.ctx.clipboard.has_picture()):
            self.paste()
            return True
        return False

    def _menu(self):
        menu = QMenu(self.editor)
        if screen.available():
            menu.addAction(icons.icon("monitor", None, 16), "Find on screen", self.screen)
        menu.addAction(icons.icon("copy", None, 16), "Paste picture", self.paste)
        menu.addAction(icons.icon("folder-open", None, 16), "Open picture", self.open)
        menu.exec(self.button.mapToGlobal(QPoint(0, self.button.height() + 4)))
        menu.deleteLater()

    def screen(self):
        if not self.button.isEnabled():
            return  # still busy with the last one
        pictures = screen.pictures()
        if pictures:
            self._read(lambda: [text for image in pictures for text in qr.read(image)], on_screen=True)
        else:
            self._say("The screen could not be read. Take a screenshot of the QR code and paste that.", "error")

    def paste(self):
        image = self.editor.ctx.clipboard.picture()
        if image.isNull():
            self._say(NO_PICTURE, "error")
        else:
            self._read(lambda: qr.read(image), image)

    def open(self):
        path, _ = QFileDialog.getOpenFileName(self.editor, "Picture of a QR code", os.path.expanduser("~"), PICTURE_FILTER)
        if path and self._open():
            self._read(lambda: qr.read(qr.load(path)))

    def _open(self) -> bool:
        return alive(self.editor) and self.editor.ctx.service.is_unlocked

    def _say(self, text: str, role: str):
        self.editor.say(self.key, text, role)

    def _read(self, work, pasted: Optional[QImage] = None, on_screen: bool = False):
        if not self.button.isEnabled():
            return  # still busy with the last one
        self.field.edit.setFocus()  # switching the button off would move the focus on to the next field
        self.button.setEnabled(False)
        QTimer.singleShot(500, self._still_reading)

        def done(texts):
            if self._open():
                self.button.setEnabled(True)
                self._found(texts, pasted, on_screen)

        def failed(exc):
            if self._open():
                self.button.setEnabled(True)
                self._say(str(exc) if isinstance(exc, qr.PictureError) else "The picture could not be read.", "error")
        run_async(work, done, failed)

    def _still_reading(self):
        if self._open() and not self.button.isEnabled():
            self._say("Reading the picture...", "muted")

    def _found(self, texts: List[str], pasted, on_screen):
        try:
            found = authenticator.read(texts)
        except ValueError as exc:
            self._say(str(exc), "error")
            return
        if found.exported:
            self._say("This is a Google Authenticator export. Read it in Tools, Import and export.", "error")
        elif not texts:
            self._say(NOT_ON_SCREEN if on_screen else NO_CODE, "error")
        elif not found.codes:
            self._say(f"Cannot use {found.skipped[0]}." if found.skipped else "The QR code is not a two-factor code.",
                      "error")
        else:
            self._say("", "error")
            code = found.codes[0]
            if len(found.codes) > 1:
                pick = PickCodeDialog(self.editor, found.codes)
                if pick.exec() != QDialog.Accepted or not self._open():
                    return
                code = pick.code
            self._use(code, pasted, on_screen)

    def _use(self, code: authenticator.Code, pasted, on_screen):
        old = self.field.text().strip()
        if old and not same_totp(old, code.link):
            if not confirm(self.editor, "Replace the two-factor secret?",
                           "This item already has another one. Without it, the codes you use now stop working.",
                           "Replace", danger=True) or not self._open():
                return
        self.field.setText(code.link)
        self.editor.fill_empty({"site_note": code.issuer, "username": code.account}
                               if self.editor.spec.type_id == "credential" else {"service_name": code.name})
        if pasted is not None:
            self.editor.ctx.clipboard.clear_picture(pasted)
        self._say("Code found on the screen. Nothing was saved as a picture." if on_screen else
                  "Code read. Delete saved QR pictures: they hold the secret.", "success")
