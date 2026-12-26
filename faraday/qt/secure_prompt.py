"""
The master password prompt on the secure screen: a short-lived program of its
own, started by faraday.secure_desktop on a separate Windows desktop.

It reads one line of JSON (what to show and how) and answers in lines: "ready"
once it is painted, "beat" every second, then "password <hex>", "cancel" or
"timeout". When the pipe from Faraday closes, it ends.
"""

import json
import os
import sys
import threading
from typing import Callable, List, Optional

from PySide6.QtCore import QEvent, QObject, Qt, QTimer, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication, QHBoxLayout, QVBoxLayout, QWidget

from . import icons, theme
from .widgets.common import Card, SecretLineEdit, button, label
from .widgets.title_bar import Mark

IDLE_SECONDS = 60   # without a key or a mouse click
WARN_SECONDS = 15   # say so this long before


class SecurePrompt(QObject):
    """One window per screen, so nothing is left uncovered; the first holds the field."""

    answered = Signal(str)  # "password", "cancel" or "timeout"

    def __init__(self, request: dict):
        super().__init__()
        self.request, self.left, self.windows = request, IDLE_SECONDS, []
        primary = QGuiApplication.primaryScreen()
        for screen in [primary, *(s for s in QGuiApplication.screens() if s is not primary)]:
            w = QWidget(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
            w.setObjectName("UnlockView")
            w.setAttribute(Qt.WA_StyledBackground)
            w.setWindowTitle("Faraday")
            w.setGeometry(screen.geometry())
            self.windows.append(w)
        outer = QVBoxLayout(self.windows[0])
        outer.setAlignment(Qt.AlignCenter)
        outer.setSpacing(16)
        card = Card(margins=28, spacing=12)
        card.setFixedWidth(theme.font_px(420))
        col = card.layout_
        col.addWidget(Mark(48), 0, Qt.AlignHCenter)
        self.title = label(str(request.get("title", "")), "heading", wrap=True)
        self.title.setTextFormat(Qt.PlainText)
        self.title.setAlignment(Qt.AlignCenter)
        col.addWidget(self.title)
        self.text = label(str(request.get("text", "")), "muted", wrap=True)
        self.text.setTextFormat(Qt.PlainText)
        self.text.setAlignment(Qt.AlignCenter)
        col.addWidget(self.text)
        self.text.setVisible(bool(self.text.text()))  # only once it is in the card, or it opens as a window of its own
        self.password = SecretLineEdit("Master password", caps_hint=True)
        self.password.returnPressed.connect(self._enter)
        col.addWidget(self.password)
        self.keyboard = label("", "small")
        col.addWidget(self.keyboard)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(button("Cancel", "ghost", on_click=lambda: self.answered.emit("cancel")))
        row.addWidget(button("Continue", "primary", on_click=self._enter))
        col.addLayout(row)
        outer.addWidget(card)
        self.note = label("", "small", wrap=True)
        self.note.setAlignment(Qt.AlignCenter)
        self.note.setFixedWidth(card.width())
        outer.addWidget(self.note, 0, Qt.AlignHCenter)
        method = QGuiApplication.inputMethod()
        method.localeChanged.connect(self._keyboard)
        self._keyboard()
        self._say()
        self.clock = QTimer(self)
        self.clock.timeout.connect(self._second)
        QApplication.instance().installEventFilter(self)

    def show(self):
        for w in reversed(self.windows):
            w.showFullScreen()
        self.windows[0].activateWindow()
        self.password.setFocus()
        self.clock.start(1000)

    def _keyboard(self):
        language = QGuiApplication.inputMethod().locale().nativeLanguageName()
        self.keyboard.setText(f"Keyboard: {language}")
        self.keyboard.setVisible(bool(language))

    def _say(self):
        self.note.setText(f"Going back in {self.left} seconds." if self.left <= WARN_SECONDS else
                          "Other programs cannot see this screen or record what you type.\nEsc goes back.")

    def _second(self):
        self.left -= 1
        self._say()
        if self.left <= 0:
            self.answered.emit("timeout")

    def _enter(self):
        if self.password.text():
            self.answered.emit("password")

    def eventFilter(self, _obj, event):
        if event.type() in (QEvent.KeyPress, QEvent.MouseButtonPress):
            self.left = IDLE_SECONDS
            self._say()
            if event.type() == QEvent.KeyPress and event.key() == Qt.Key_Escape:
                self.answered.emit("cancel")
                return True
        elif event.type() == QEvent.Close:  # Alt+F4
            self.answered.emit("cancel")
            event.ignore()
            return True
        return False


def _same_keyboard(layout: int) -> None:
    """A new desktop starts with the default keyboard layout; use the one Faraday had, so the keys type the same."""
    if layout and sys.platform == "win32":
        import ctypes
        u = ctypes.WinDLL("user32")
        u.ActivateKeyboardLayout.argtypes, u.ActivateKeyboardLayout.restype = [ctypes.c_void_p, ctypes.c_uint], ctypes.c_void_p
        u.ActivateKeyboardLayout(layout, 0x100)  # KLF_SETFORPROCESS


def main(args: List[str], when_shown: Optional[Callable[[SecurePrompt], None]] = None) -> int:
    """``--secure-prompt <read handle> <write handle>``. ``when_shown`` is for tests, which type into it."""
    import msvcrt
    source, sink = msvcrt.open_osfhandle(int(args[0]), os.O_RDONLY), msvcrt.open_osfhandle(int(args[1]), 0)
    with os.fdopen(source, "rb", closefd=False) as stream:
        request = json.loads(stream.readline())

    def say(line: bytes) -> None:
        try:
            os.write(sink, line + b"\n")
        except OSError:
            os._exit(0)  # Faraday is gone; the watchdog brings the screen back

    def follow() -> None:
        try:
            while os.read(source, 64):
                pass
        except OSError:
            pass
        os._exit(0)

    app = QApplication([sys.argv[0]])
    app.setApplicationName("Faraday")
    app.setWindowIcon(icons.app_icon())
    _same_keyboard(int(request.get("keyboard") or 0))
    look = request.get("look") or {}
    theme.apply_theme(app, look.get("theme", "system"), look.get("accent", ""), look.get("scale", 1.0), look.get("colors") or {})
    prompt = SecurePrompt(request)
    done = []

    def answer(what: str) -> None:
        if done:
            return
        done.append(what)
        if what == "password":
            secret = bytearray(prompt.password.text().encode("utf-8"))
            prompt.password.clear()
            line = bytearray(b"password ") + bytearray(secret.hex().encode("ascii"))
            say(line)
            for buffer in (secret, line):
                buffer[:] = bytes(len(buffer))
        else:
            prompt.password.clear()
            say(what.encode("ascii"))
        # The window stays until Faraday has switched back and closes the pipe, or the desktop would show empty.
    prompt.answered.connect(answer)
    prompt.show()
    threading.Thread(target=follow, daemon=True).start()
    beat = QTimer()
    beat.timeout.connect(lambda: say(b"beat"))
    beat.start(1000)

    def ready() -> None:
        prompt.windows[0].repaint()
        say(b"ready")
        if when_shown:
            when_shown(prompt)
    QTimer.singleShot(0, ready)
    return app.exec()
