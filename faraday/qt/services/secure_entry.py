"""
The app's side of the secure screen (faraday.secure_desktop): whether it is
on, one question at a time, and calling it off when the vault or Windows locks.
"""

import sys
import threading
from typing import Callable, Optional

from PySide6.QtCore import QThreadPool

from ... import secure_desktop
from ...secure_desktop import FAILED, Answer
from . import diagnostics
from .workers import run_async

_POOL = QThreadPool()  # a question may stay open for minutes and must not hold up other work
_POOL.setMaxThreadCount(1)
_settings = None
_cancel: Optional[threading.Event] = None
last_outcome = ""  # of the most recent question; Settings uses it to see that the secure screen works here


def apply(settings) -> None:
    global _settings
    _settings = settings


def available() -> bool:
    return secure_desktop.available()


def on() -> bool:
    return bool(_settings is not None and _settings.secure_entry) and available()


def asking() -> bool:
    return _cancel is not None


def cancel() -> None:
    """Bring the normal screen back without an answer. Does nothing if no question is open."""
    if _cancel is not None:
        _cancel.set()


def _keyboard_layout() -> int:
    if sys.platform != "win32":
        return 0
    import ctypes
    u = ctypes.WinDLL("user32")
    u.GetKeyboardLayout.restype = ctypes.c_void_p
    return u.GetKeyboardLayout(0) or 0


def ask(title: str, text: str, on_answer: Callable[[Answer], None]) -> bool:
    """Ask for the master password on the secure screen. Returns False if a question is open already."""
    global _cancel
    if _cancel is not None:
        return False
    s = _settings
    request = {"title": title, "text": text, "keyboard": _keyboard_layout(),
               "look": {"theme": s.theme_mode, "accent": s.accent, "scale": s.font_scale, "colors": s.theme_colors}}
    stop = _cancel = threading.Event()

    def answered(answer: Answer) -> None:
        global _cancel, last_outcome
        _cancel, last_outcome = None, answer.outcome
        diagnostics.event("secure_screen", answer.outcome, *([answer.detail] if answer.detail else []))
        on_answer(answer)
    run_async(lambda: secure_desktop.ask(request, stop), answered,
              lambda exc: answered(Answer(FAILED, detail=type(exc).__name__)), pool=_POOL)
    return True
