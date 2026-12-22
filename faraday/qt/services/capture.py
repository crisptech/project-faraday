"""
Keep every Faraday window out of screenshots and screen sharing when the user
asks for it: the main window, dialogs, menus and the quick access popup.
"""

import sys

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
