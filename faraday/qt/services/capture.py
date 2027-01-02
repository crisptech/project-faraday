"""
Keep every Faraday window out of screenshots and screen sharing when the user
asks for it: the main window, dialogs, menus and the quick access popup. Also
leaves them out for a moment while Faraday itself looks at the screen.
"""

import sys
from contextlib import contextmanager

from PySide6.QtCore import QEvent, QObject
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication, QWidget

WDA_NONE, WDA_EXCLUDEFROMCAPTURE = 0x0, 0x11


class _Watcher(QObject):
    def eventFilter(self, obj, event):
        if event.type() in (QEvent.Show, QEvent.WinIdChange) and isinstance(obj, QWidget) and obj.isWindow():
            _set(obj, True)
        return False


_watcher = None


def _set(widget: QWidget, hidden: bool) -> None:
    if sys.platform != "win32" or QGuiApplication.platformName() != "windows" or not widget.internalWinId():
        return
    try:
        import ctypes
        ctypes.windll.user32.SetWindowDisplayAffinity(
            int(widget.internalWinId()), WDA_EXCLUDEFROMCAPTURE if hidden else WDA_NONE)
    except Exception:
        pass


def can_leave_out() -> bool:
    """Windows before version 2004 shows a black window instead of what is behind it."""
    return sys.platform != "win32" or sys.getwindowsversion().build >= 19041


@contextmanager
def left_out():
    """What is behind Faraday's windows can be seen in a picture of the screen taken meanwhile."""
    hidden, seen_through = _watcher is not None, not can_leave_out()
    windows = [(w, w.windowOpacity()) for w in QApplication.topLevelWidgets() if w.isVisible()]
    try:
        for widget, _ in windows:
            _set(widget, not seen_through)
            if seen_through:  # not hide(), which would close an open dialog
                widget.setWindowOpacity(0.0)
        _settle()
        yield
    finally:
        for widget, opacity in windows:
            if seen_through:
                widget.setWindowOpacity(opacity)
            _set(widget, hidden)


def _settle() -> None:
    """Wait until Windows has drawn the screen with the change."""
    if sys.platform != "win32" or QGuiApplication.platformName() != "windows":
        return
    try:
        import ctypes
        for _ in range(2):
            ctypes.windll.dwmapi.DwmFlush()
    except Exception:
        pass


def apply(hidden: bool) -> None:
    """Hide (or show again) every open window, and keep doing so for windows opened later."""
    global _watcher
    app = QApplication.instance()
    was = _watcher is not None
    if hidden and not was:
        _watcher = _Watcher(app)
        app.installEventFilter(_watcher)
    elif not hidden and was:
        app.removeEventFilter(_watcher)
        _watcher.deleteLater()
        _watcher = None
    if hidden or was:
        for widget in app.topLevelWidgets():
            _set(widget, hidden)
