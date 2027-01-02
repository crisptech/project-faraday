"""
Pictures of what is on the screen, to find a QR code there. Only taken when the
user asks for it, and only kept in memory: nothing here writes a file.
"""

import sys
from typing import List

from PySide6.QtGui import QGuiApplication, QImage

from . import capture


def available() -> bool:
    return sys.platform == "win32"


def pictures() -> List[QImage]:
    """One picture of each monitor, without Faraday's own windows. Empty if the screen cannot be read."""
    with capture.left_out():
        try:
            shown = [monitor.grabWindow(0).toImage() for monitor in QGuiApplication.screens()]
        except RuntimeError:
            return []
    return [image for image in shown if not image.isNull()]
