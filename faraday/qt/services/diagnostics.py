"""
A small private log for finding out why the app misbehaved: ``faraday.log`` in
the app data folder.

It holds times, kinds of window, error types and places in Faraday's own code.
It never holds vault names, paths, item titles, typed text or error messages.
Every part of a line has to look like a plain identifier, so a value passed in
by mistake is written as "?".
"""

import faulthandler
import re
import sys
from datetime import datetime

from ...paths import app_data_dir

MAX_BYTES = 256 * 1024
_SAFE = re.compile(r"[A-Za-z_][A-Za-z0-9_.<>]{0,60}(:\d{1,6})?")
_file = None
_room = 0


def log_path():
    return app_data_dir() / "faraday.log"


def start() -> None:
    """Open the log. Until then ``event`` does nothing, so tests and the CLI never write one."""
    global _file, _room
    if _file is not None:
        return
    path = log_path()
    try:
        if path.exists() and path.stat().st_size > MAX_BYTES // 2:
            path.replace(path.with_name("faraday.old.log"))
        _file = open(path, "a", encoding="ascii", errors="replace", newline="\n", buffering=1)
        _room = MAX_BYTES - path.stat().st_size
    except OSError:
        _file = None
        return
    if getattr(sys, "frozen", False):  # from source, its report would name folders on this PC
        # Only the thread with the error: Windows also reports errors it handles itself, as Windows Hello does each
        # time Settings opens, and reading the other threads while they run can crash the app.
        faulthandler.enable(_file, all_threads=False)
    previous = sys.excepthook

    def hook(kind, error, trace):
        failure(kind, trace)
        previous(kind, error, trace)
    sys.excepthook = hook


def stop() -> None:
    global _file
    if _file is not None:
        if faulthandler.is_enabled() and getattr(sys, "frozen", False):
            faulthandler.disable()
        _file.close()
        _file = None


def event(name: str, *details: str) -> None:
    """Write one line, for example ``event("prompt_opened", "PinDialog")``."""
    global _room
    if _file is None:
        return
    parts = [str(p) if _SAFE.fullmatch(str(p)) else "?" for p in (name, *details)]
    line = f"{datetime.now():%Y-%m-%d %H:%M:%S.%f} {' '.join(parts)}\n"
    if _room < len(line):
        return
    try:
        _file.write(line)
        _room -= len(line)
    except (OSError, ValueError):
        pass


def failure(kind, trace) -> None:
    """An unexpected error: its type and where in Faraday it happened. Its message can hold anything, so it stays out."""
    places = []
    while trace is not None:
        module = trace.tb_frame.f_globals.get("__name__", "")
        if module.split(".")[0] in ("faraday", "__main__"):
            places.append(f"{module}.{trace.tb_frame.f_code.co_name}:{trace.tb_lineno}")
        trace = trace.tb_next
    event("error", kind.__name__, *places[-8:])
