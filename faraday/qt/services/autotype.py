"""
Typing into the window quick access was opened from (Windows only, off by default).

Text goes out as Unicode key events, a few characters at a time. Before every
few, the window that is in front is checked: if it is no longer the one the
user chose, typing stops. Enter is never pressed, and text that would press it
(several lines) or move between fields is refused.

Windows silently drops input for programs running as administrator, so those
are recognised beforehand instead of pretending that it worked.
"""

import os
import sys
import time
from dataclasses import dataclass
from typing import Callable, List, Optional, Tuple

from PySide6.QtCore import QObject, QTimer
from PySide6.QtGui import QGuiApplication

TAB = object()  # moves to the next field, between a username and a password

NO_WINDOW = "There is no window to type into. Click into a field in the other app first"
OWN_WINDOW = "Faraday does not type into its own windows"
REFUSED = "Windows does not let Faraday type there. That app probably runs as administrator"
KEYS_HELD = "Nothing was typed, because a key was still held down"
NOT_BACK = "Nothing was typed, because the other window did not come back to the front"
MOVED = "Typing stopped, because another window came to the front. Check what was typed"
INTERRUPTED = "Typing stopped, because a key was held down. Check what was typed"

_SHELL = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd", "NotifyIconOverflowWindow",
          "TopLevelWindowForOverflowXamlIsland"}
_HELD = (0x10, 0x11, 0x12, 0x5B, 0x5C, 0x0D)  # Shift, Ctrl, Alt, both Windows keys, Enter
_CHUNK, _TICK = 4, 12  # characters at a time, milliseconds between them
_SETTLE = 0.08  # seconds for a window, or the next field, to be ready for keys
_KEY_WAIT, _FRONT_WAIT = 3.0, 1.0


@dataclass(frozen=True)
class Target:
    hwnd: int
    title: str
    program: str
    problem: str = ""  # why it cannot be typed into

    @property
    def name(self) -> str:
        """The program first: a web page chooses its window's title, but not that."""
        return ": ".join(part for part in (self.program, " ".join(self.title.split())) if part)


def available() -> bool:
    return sys.platform == "win32" and QGuiApplication.platformName() == "windows"


def foreground() -> int:
    """The window in front, or 0."""
    if not available():
        return 0
    return _api()[0].GetForegroundWindow() or 0


def bring_back(hwnd: int) -> None:
    """Give the keyboard back to a window."""
    if hwnd and available():
        _api()[0].SetForegroundWindow(hwnd)


def describe(hwnd: int) -> Target:
    """The window's title and program, and whether it can be typed into."""
    if not hwnd or not available():
        return Target(0, "", "", NO_WINDOW)
    import ctypes
    from ctypes import wintypes
    user32, kernel32, advapi32 = _api()
    if not user32.IsWindow(hwnd):
        return Target(0, "", "", NO_WINDOW)
    text = ctypes.create_unicode_buffer(512)
    user32.GetClassNameW(hwnd, text, 512)
    if text.value in _SHELL:
        return Target(0, "", "", NO_WINDOW)
    text.value = ""
    user32.GetWindowTextW(hwnd, text, 512)
    title = text.value
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    if pid.value == os.getpid():
        return Target(hwnd, title, "Faraday", OWN_WINDOW)
    process = kernel32.OpenProcess(0x1000, False, pid.value)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not process:
        return Target(hwnd, title, "", REFUSED)
    try:
        size = wintypes.DWORD(512)
        path = text.value if kernel32.QueryFullProcessImageNameW(process, 0, text, ctypes.byref(size)) else ""
        program = _program(path)
        own, theirs = _integrity(kernel32.GetCurrentProcess()), _integrity(process)
    finally:
        kernel32.CloseHandle(process)
    return Target(hwnd, title, program, REFUSED if theirs is None or own is None or theirs > own else "")


def _program(path: str) -> str:
    """What the program calls itself ("Microsoft Edge"), or its file name without the ending."""
    import ctypes
    from ctypes import wintypes
    version = ctypes.WinDLL("version")
    data, size = ctypes.c_void_p(), wintypes.UINT()

    def value(key: str) -> bool:
        return bool(version.VerQueryValueW(info, key, ctypes.byref(data), ctypes.byref(size))) and size.value > 0
    name = ""
    length = version.GetFileVersionInfoSizeW(path, None) if path else 0
    if length:
        info = ctypes.create_string_buffer(length)
        if version.GetFileVersionInfoW(path, 0, length, info) and value("\\VarFileInfo\\Translation") and size.value >= 4:
            language, charset = ctypes.cast(data, ctypes.POINTER(wintypes.WORD))[0:2]
            if value(f"\\StringFileInfo\\{language:04x}{charset:04x}\\FileDescription"):
                name = " ".join(ctypes.wstring_at(data, size.value).split("\0")[0].split())[:40]
    return name or os.path.splitext(os.path.basename(path))[0]


def typeable(parts: List[object]) -> bool:
    """False for text that would press Enter or Tab, or that is empty."""
    return bool(parts) and all(p is TAB or (p and not any(ord(c) < 32 or ord(c) == 127 for c in p)) for p in parts)


class Typist(QObject):
    """Types one thing at a time. ``done`` gets "" or the reason why it did not finish."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._timer = QTimer(self)
        self._timer.setInterval(_TICK)
        self._timer.timeout.connect(self._tick)
        self._clear()

    def _clear(self):
        self._queue, self._hwnd, self._begun, self._away = [], 0, False, False
        self._step_aside = self._done = None

    @property
    def busy(self) -> bool:
        return self._timer.isActive()

    def start(self, parts: List[object], hwnd: int, step_aside: Callable[[], None], done: Callable[[str], None]) -> None:
        """Wait until no key is held, call ``step_aside`` so that the other window can come back, then type."""
        self.cancel()
        self._queue, self._hwnd, self._step_aside, self._done = _chunks(parts), hwnd, step_aside, done
        self._until, self._ready = time.monotonic() + _KEY_WAIT, 0.0
        self._timer.start()

    def cancel(self) -> None:
        """Stop without a word, for example because the vault locked."""
        self._timer.stop()
        self._clear()

    def _finish(self, reason: str = "") -> None:
        done = self._done
        self.cancel()
        done(reason)

    def _tick(self) -> None:
        now = time.monotonic()
        if keys_held():  # they would turn letters into shortcuts, and a held Enter would send the form
            if now > self._until:
                self._finish(INTERRUPTED if self._begun else KEYS_HELD)
            return
        if not self._away:
            self._away = True
            self._step_aside()
            self._until = now + _FRONT_WAIT
            return
        if foreground() != self._hwnd:
            if self._begun:
                self._finish(MOVED)
            elif now > self._until:
                self._finish(NOT_BACK)
            return
        if not self._ready:
            self._ready = now + _SETTLE
        if now < self._ready:
            return
        self._begun, self._until = True, now + _KEY_WAIT
        chunk = self._queue.pop(0)
        sent = send(chunk)
        if not self.busy:  # cancelled meanwhile
            return
        if not sent:
            self._finish(REFUSED)
        elif not self._queue:
            self._finish()
        elif _alone(chunk) or _alone(self._queue[0]):
            self._ready = now + _SETTLE


def _alone(chunk: object) -> bool:
    """Tab, and characters that take two key events (emoji), which some windows handle before letters still waiting."""
    return chunk is TAB or ord(chunk[0]) > 0xFFFF


def _chunks(parts: List[object]) -> List[object]:
    out: List[object] = []
    for part in parts:
        for piece in [TAB] if part is TAB else part:
            if not out or _alone(piece) or _alone(out[-1]) or len(out[-1]) == _CHUNK:
                out.append(piece)
            else:
                out[-1] += piece
    return out


# ---------------------------------------------------------------- Windows

def keys_held() -> bool:
    if not available():
        return False
    user32 = _api()[0]
    return any(user32.GetAsyncKeyState(key) & 0x8000 for key in _HELD)


def events(chunk: object) -> List[Tuple[int, int, int]]:
    """(virtual key, scan code, flags) for each key event."""
    if chunk is TAB:
        return [(0x09, 0x0F, 0), (0x09, 0x0F, 0x2)]
    units = chunk.encode("utf-16-le", "surrogatepass")
    out = []
    for i in range(0, len(units), 2):
        unit = units[i] | units[i + 1] << 8
        out += [(0, unit, 0x4), (0, unit, 0x4 | 0x2)]  # KEYEVENTF_UNICODE, then with KEYEVENTF_KEYUP
    return out


def send(chunk: object) -> bool:
    import ctypes
    keyboard_input = _types()
    keys = events(chunk)
    batch = (keyboard_input * len(keys))()
    for item, (virtual, scan, flags) in zip(batch, keys):
        item.type, item.virtual, item.scan, item.flags = 1, virtual, scan, flags
    return _api()[0].SendInput(len(keys), batch, ctypes.sizeof(keyboard_input)) == len(keys)


def _types():
    import ctypes
    from ctypes import wintypes

    class KeyboardInput(ctypes.Structure):
        """INPUT holding a KEYBDINPUT. The union in it is as large as MOUSEINPUT, hence the padding."""
        _anchor = ctypes.sizeof(ctypes.c_void_p)
        _fields_ = [("type", wintypes.DWORD), ("_align", ctypes.c_byte * (_anchor - 4)), ("virtual", wintypes.WORD),
                    ("scan", wintypes.WORD), ("flags", wintypes.DWORD), ("time", wintypes.DWORD),
                    ("extra", ctypes.c_size_t), ("_padding", ctypes.c_byte * 8)]
    return KeyboardInput


_loaded = None


def _api():
    """user32, kernel32 and advapi32 of our own, so that these prototypes affect nobody else."""
    global _loaded
    if _loaded is None:
        import ctypes
        from ctypes import wintypes as w
        handle = ctypes.c_void_p
        user32, kernel32, advapi32 = (ctypes.WinDLL(n, use_last_error=True) for n in ("user32", "kernel32", "advapi32"))
        for function, result, arguments in (
                (user32.GetForegroundWindow, handle, []), (user32.SetForegroundWindow, w.BOOL, [handle]),
                (user32.IsWindow, w.BOOL, [handle]),
                (user32.GetClassNameW, ctypes.c_int, [handle, w.LPWSTR, ctypes.c_int]),
                (user32.GetWindowTextW, ctypes.c_int, [handle, w.LPWSTR, ctypes.c_int]),
                (user32.GetWindowThreadProcessId, w.DWORD, [handle, ctypes.POINTER(w.DWORD)]),
                (user32.GetAsyncKeyState, ctypes.c_short, [ctypes.c_int]),
                (user32.SendInput, w.UINT, [w.UINT, handle, ctypes.c_int]),
                (kernel32.GetCurrentProcess, handle, []), (kernel32.CloseHandle, w.BOOL, [handle]),
                (kernel32.OpenProcess, handle, [w.DWORD, w.BOOL, w.DWORD]),
                (kernel32.QueryFullProcessImageNameW, w.BOOL, [handle, w.DWORD, w.LPWSTR, ctypes.POINTER(w.DWORD)]),
                (advapi32.OpenProcessToken, w.BOOL, [handle, w.DWORD, ctypes.POINTER(handle)]),
                (advapi32.GetTokenInformation, w.BOOL, [handle, ctypes.c_int, handle, w.DWORD, ctypes.POINTER(w.DWORD)]),
                (advapi32.GetSidSubAuthorityCount, ctypes.POINTER(ctypes.c_ubyte), [handle]),
                (advapi32.GetSidSubAuthority, ctypes.POINTER(w.DWORD), [handle, w.DWORD])):
            function.restype, function.argtypes = result, arguments
        _loaded = user32, kernel32, advapi32
    return _loaded


def _integrity(process) -> Optional[int]:
    """How privileged a process is (higher may not be typed into), or None if Windows will not say."""
    import ctypes
    from ctypes import wintypes
    _user32, kernel32, advapi32 = _api()
    token, size = ctypes.c_void_p(), wintypes.DWORD()
    if not advapi32.OpenProcessToken(process, 0x8, ctypes.byref(token)):  # TOKEN_QUERY
        return None
    try:
        info = ctypes.create_string_buffer(128)
        if not advapi32.GetTokenInformation(token, 25, info, 128, ctypes.byref(size)):  # TokenIntegrityLevel
            return None
        sid = ctypes.cast(info, ctypes.POINTER(ctypes.c_void_p))[0]
        return advapi32.GetSidSubAuthority(sid, advapi32.GetSidSubAuthorityCount(sid)[0] - 1)[0]
    finally:
        kernel32.CloseHandle(token)
