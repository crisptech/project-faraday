"""Small fades that respect the Windows "animation effects" setting."""

import sys

from PySide6.QtCore import QEasingCurve, QPropertyAnimation
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QGraphicsOpacityEffect, QWidget

from .tokens import MOTION


def enabled() -> bool:
    if QGuiApplication.platformName() == "offscreen":
        return False
    if sys.platform == "win32":
        try:
            import ctypes
            on = ctypes.c_int(1)
            ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(on), 0)  # SPI_GETCLIENTAREAANIMATION
            return bool(on.value)
        except Exception:
            pass
    return True


def fade_in(widget: QWidget, ms: int = MOTION["fast"]) -> None:
    """Fade a child widget in. The effect is removed when done, so it costs nothing afterwards."""
    if not enabled():
        return
    effect = QGraphicsOpacityEffect(widget)
    effect.setOpacity(0.0)
    widget.setGraphicsEffect(effect)
    _run(QPropertyAnimation(effect, b"opacity", effect), ms).finished.connect(lambda: widget.setGraphicsEffect(None))


def fade_in_window(window: QWidget, ms: int = MOTION["fast"]) -> None:
    """Fade a top-level window in."""
    if not enabled():
        return
    window.setWindowOpacity(0.0)
    _run(QPropertyAnimation(window, b"windowOpacity", window), ms)


def _run(animation: QPropertyAnimation, ms: int) -> QPropertyAnimation:
    animation.setDuration(ms)
    animation.setStartValue(0.0)
    animation.setEndValue(1.0)
    animation.setEasingCurve(QEasingCurve.OutCubic)
    animation.start(QPropertyAnimation.DeleteWhenStopped)
    return animation
