"""One system-wide hotkey on Windows (``RegisterHotKey``). Elsewhere it is simply unavailable."""

import sys
from typing import Optional, Tuple

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QGuiApplication, QKeySequence
from PySide6.QtWidgets import QWidget

WM_HOTKEY = 0x0312
_ID = 1
_MODS = ((Qt.AltModifier, 0x1), (Qt.ControlModifier, 0x2), (Qt.ShiftModifier, 0x4), (Qt.MetaModifier, 0x8))
_NO_REPEAT = 0x4000
_KEYS = {Qt.Key_Space: 0x20, Qt.Key_Insert: 0x2D, Qt.Key_Home: 0x24, Qt.Key_End: 0x23, Qt.Key_PageUp: 0x21,
         Qt.Key_PageDown: 0x22, Qt.Key_Pause: 0x13, Qt.Key_QuoteLeft: 0xC0}


def available() -> bool:
    return sys.platform == "win32" and QGuiApplication.platformName() == "windows"


def parse(text: str) -> Optional[Tuple[int, int]]:
    """(modifiers, virtual key) for a combination such as "Ctrl+Alt+Space", or None if it is unusable.

    Ctrl, Alt or the Windows key is required, so an ordinary typing key can never be taken over.
    """
    sequence = QKeySequence(text or "")
    if sequence.count() != 1:
        return None
    combination = sequence[0]
    key, pressed = combination.key(), combination.keyboardModifiers()
    if not pressed & (Qt.ControlModifier | Qt.AltModifier | Qt.MetaModifier):
        return None
    if Qt.Key_A <= key <= Qt.Key_Z or Qt.Key_0 <= key <= Qt.Key_9:
        code = int(key)
    elif Qt.Key_F1 <= key <= Qt.Key_F24:
        code = 0x70 + int(key) - int(Qt.Key_F1)
    else:
        code = _KEYS.get(key, 0)
    if not code:
        return None
    return sum(bit for flag, bit in _MODS if pressed & flag), code


class GlobalHotkey(QWidget):
    """A never-shown window that receives the hotkey message, so no other window pays for watching it."""

    pressed = Signal()

    def __init__(self):
        super().__init__(None, Qt.Tool)
        self._active = ""

    def set(self, text: str) -> bool:
        """Switch to ``text`` ("" turns the hotkey off). False if it is unusable or taken by another app."""
        if text == self._active:
            return True
        self.clear()
        if not text:
            return True
        combination = parse(text)
        if combination is None or not available():
            return False
        import ctypes
        if not ctypes.windll.user32.RegisterHotKey(ctypes.c_void_p(int(self.winId())), _ID,
                                                   combination[0] | _NO_REPEAT, combination[1]):
            return False
        self._active = text
        return True

    def clear(self) -> None:
        if self._active:
            import ctypes
            ctypes.windll.user32.UnregisterHotKey(ctypes.c_void_p(int(self.winId())), _ID)
            self._active = ""

    def nativeEvent(self, event_type, message):
        if sys.platform == "win32" and self._active:
            import ctypes.wintypes
            if ctypes.wintypes.MSG.from_address(int(message)).message == WM_HOTKEY:
                self.pressed.emit()
                return True, 0
        return super().nativeEvent(event_type, message)
