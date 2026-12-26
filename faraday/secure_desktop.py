"""
Asks for the master password on a separate Windows desktop, where programs on
the normal one can neither record the keys nor see the screen.

Three processes take part, because Windows cannot move a program's window to
another desktop and never leaves a desktop by itself, even when every program
on it has ended:

* Faraday makes the desktop, starts the other two, switches there and back.
* The prompt (faraday.qt.secure_prompt) shows the field on that desktop.
* The watchdog waits for the end of either and then brings the normal screen
  back. In the packaged app it is faraday-cli.exe, so that ending every
  Faraday.exe at once does not end it too.

The password travels through a pipe only the prompt and Faraday hold, never on
a command line. No Qt in here: the watchdog has to start fast.
"""

import json
import os
import queue
import secrets
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from typing import Callable, List, Optional

PROMPT, WATCHDOG = "--secure-prompt", "--secure-watchdog"

START_SECONDS = 10      # the prompt has to show within this
SILENCE_SECONDS = 5     # the prompt reports every second; quiet for longer, it hangs
LONGEST_SECONDS = 180   # nobody types a password for longer
WATCHDOG_SECONDS = 240  # the watchdog goes back after this, whatever happened

ENTERED, CANCELLED, TIMED_OUT, FAILED = "entered", "cancelled", "timed_out", "failed"

_ALL, _SWITCH, _READ = 0x1FF | 0x40000, 0x100, 0x1  # every desktop right, and WRITE_DAC
_SYNCHRONIZE = 0x00100000
_NO_WINDOW, _UNICODE_ENVIRONMENT = 0x08000000, 0x400


@dataclass
class Answer:
    outcome: str
    password: Optional[bytearray] = None  # the caller wipes it
    detail: str = ""                      # for the log: which step failed, never anything typed


# ---------------------------------------------------------------- Win32

class _Win:
    """user32 and kernel32 with the signatures used here."""

    def __init__(self):
        import ctypes as c
        from ctypes import wintypes as w
        self.c, self.w = c, w
        self.u, self.k = c.WinDLL("user32", use_last_error=True), c.WinDLL("kernel32", use_last_error=True)
        self.a = c.WinDLL("advapi32", use_last_error=True)
        h = c.c_void_p
        for f, res, args in (
                (self.u.CreateDesktopW, h, [w.LPCWSTR, h, h, w.DWORD, w.DWORD, h]),
                (self.u.OpenDesktopW, h, [w.LPCWSTR, w.DWORD, w.BOOL, w.DWORD]),
                (self.u.OpenInputDesktop, h, [w.DWORD, w.BOOL, w.DWORD]),
                (self.u.SwitchDesktop, w.BOOL, [h]), (self.u.CloseDesktop, w.BOOL, [h]),
                (self.u.GetThreadDesktop, h, [w.DWORD]),
                (self.u.GetUserObjectInformationW, w.BOOL, [h, c.c_int, h, w.DWORD, h]),
                (self.u.SetUserObjectSecurity, w.BOOL, [h, h, h]),
                (self.a.ConvertStringSecurityDescriptorToSecurityDescriptorW, w.BOOL, [w.LPCWSTR, w.DWORD, h, h]),
                (self.k.OpenProcess, h, [w.DWORD, w.BOOL, w.DWORD]), (self.k.TerminateProcess, w.BOOL, [h, w.UINT]),
                (self.k.WaitForSingleObject, w.DWORD, [h, w.DWORD]),
                (self.k.WaitForMultipleObjects, w.DWORD, [w.DWORD, h, w.BOOL, w.DWORD]),
                (self.k.CloseHandle, w.BOOL, [h]), (self.k.LocalFree, h, [h]),
                (self.k.CreateProcessW, w.BOOL, [w.LPCWSTR, w.LPWSTR, h, h, w.BOOL, w.DWORD, h, w.LPCWSTR, h, h])):
            f.restype, f.argtypes = res, args

    def error(self) -> OSError:
        return self.c.WinError(self.c.get_last_error())

    def name_of(self, desktop) -> Optional[str]:
        text = self.c.create_unicode_buffer(256)
        return text.value if self.u.GetUserObjectInformationW(desktop, 2, text, 512, None) else None

    def own_desktop(self) -> str:
        return self.name_of(self.u.GetThreadDesktop(self.k.GetCurrentThreadId())) or "Default"

    def input_desktop(self) -> Optional[str]:
        """The desktop on the screen now, or None if Windows does not say: it is locked, or asks for Ctrl+Alt+Del."""
        h = self.u.OpenInputDesktop(0, False, _READ)
        if not h:
            return None
        try:
            return self.name_of(h)
        finally:
            self.u.CloseDesktop(h)

    def close_to_others(self, desktop) -> None:
        """From now on no other program of this user may open the desktop, for example to record keys on it.

        The handles Faraday and the prompt already hold keep working.
        """
        sd = self.c.c_void_p()
        if not self.a.ConvertStringSecurityDescriptorToSecurityDescriptorW("D:P(A;;GA;;;SY)(A;;0x0;;;OW)", 1, self.c.byref(sd), None):
            raise self.error()
        try:
            what = self.w.DWORD(4)  # DACL_SECURITY_INFORMATION
            if not self.u.SetUserObjectSecurity(desktop, self.c.byref(what), sd):
                raise self.error()
        finally:
            self.k.LocalFree(sd)

    def spawn(self, command: List[str], desktop: Optional[str], cwd: Optional[str]):
        """Start a program, on ``desktop`` if given. Returns (process handle, pid)."""
        c, w = self.c, self.w

        class Startup(c.Structure):
            _fields_ = [("cb", w.DWORD), ("r", w.LPWSTR), ("desktop", w.LPWSTR), ("title", w.LPWSTR)] + \
                       [(n, w.DWORD) for n in ("x", "y", "cx", "cy", "columns", "rows", "fill", "flags")] + \
                       [("show", w.WORD), ("cb2", w.WORD), ("r2", c.c_void_p), ("i", c.c_void_p), ("o", c.c_void_p),
                        ("e", c.c_void_p)]

        class Process(c.Structure):
            _fields_ = [("process", c.c_void_p), ("thread", c.c_void_p), ("pid", w.DWORD), ("tid", w.DWORD)]
        start, made = Startup(), Process()
        start.cb = c.sizeof(start)
        start.desktop = f"WinSta0\\{desktop}" if desktop else None
        env = {**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"}  # faraday-cli.exe is not a part of Faraday.exe
        block = c.create_unicode_buffer("".join(f"{k}={v}\0" for k, v in env.items()) + "\0")
        line = c.create_unicode_buffer(subprocess.list2cmdline(command))
        if not self.k.CreateProcessW(None, line, None, None, True, _NO_WINDOW | _UNICODE_ENVIRONMENT, block, cwd,
                                     c.byref(start), c.byref(made)):
            raise self.error()
        self.k.CloseHandle(made.thread)
        return made.process, made.pid

    def ended(self, process, ms: int = 0) -> bool:
        return self.k.WaitForSingleObject(process, ms) == 0


_win: Optional[_Win] = None


def _api() -> _Win:
    global _win
    if _win is None:
        _win = _Win()
    return _win


# ---------------------------------------------------------------- switching

def _switch(desktop) -> bool:
    """Show ``desktop`` on the screen. Tests replace this: they never touch the real screen."""
    return bool(_api().u.SwitchDesktop(desktop))


def go_back(ours: str, home: str, patience: float = 3600) -> bool:
    """Bring ``home`` back if the desktop ``ours`` is on the screen.

    While Windows is locked it neither says what is on the screen nor lets
    anyone switch, and returns to ``ours`` afterwards, so this keeps trying.
    """
    win, end = _api(), time.monotonic() + patience
    while True:
        now = win.input_desktop()
        if now is not None and now != ours:
            return True
        desktop = win.u.OpenDesktopW(home, 0, False, _SWITCH)
        if desktop:
            switched = _switch(desktop)
            win.u.CloseDesktop(desktop)
            if switched and win.input_desktop() == home:
                return True
        if time.monotonic() > end:
            return False
        time.sleep(0.1)


# ---------------------------------------------------------------- starting the other two

def _command(kind: str) -> Optional[List[str]]:
    """How to start the prompt or the watchdog, or None if a program is missing."""
    if not getattr(sys, "frozen", False):
        return [sys.executable, "-m", "faraday", kind]
    folder = os.path.dirname(sys.executable)
    program = os.path.join(folder, "Faraday.exe" if kind == PROMPT else "faraday-cli.exe")
    return [program, kind] if os.path.isfile(program) else None


def _folder() -> Optional[str]:
    """From source, the folder ``-m faraday`` is found in."""
    return None if getattr(sys, "frozen", False) else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def available() -> bool:
    return sys.platform == "win32" and all(_command(kind) for kind in (PROMPT, WATCHDOG))


def _pipe(inherit_read: bool):
    """(fd kept here, inheritable handle for the other process, fd of that handle)"""
    import msvcrt
    r, w = os.pipe()
    keep, give = (w, r) if inherit_read else (r, w)
    handle = msvcrt.get_osfhandle(give)
    os.set_handle_inheritable(handle, True)
    return keep, handle, give


def _read_lines(fd: int, put: Callable[[Optional[bytearray]], None]) -> None:
    """Hand on each line, then None at the end. The buffer is wiped: a line may hold the password."""
    buffer = bytearray()
    while True:
        try:
            chunk = os.read(fd, 65536)
        except OSError:
            chunk = b""
        if not chunk:
            break
        buffer += chunk
        while (cut := buffer.find(b"\n")) >= 0:
            put(bytearray(buffer[:cut]))
            buffer[:cut + 1] = bytes(cut + 1)
            del buffer[:cut + 1]
    buffer[:] = bytes(len(buffer))
    put(None)


def _nothing(_pid: int) -> None:
    pass


def ask(request: dict, cancel: threading.Event, on_shown: Callable[[int], None] = _nothing) -> Answer:
    """Show the prompt on its own desktop and wait for the answer. Blocks, so call it off the GUI thread.

    ``request`` is what the prompt shows (see faraday.qt.secure_prompt). The
    normal screen is back before this returns, whatever happened.
    """
    win = _api()
    home, name = win.own_desktop(), f"Faraday-{secrets.token_hex(16)}"
    desktop = win.u.CreateDesktopW(name, None, None, 0, _ALL, None)
    if not desktop:
        return Answer(FAILED, detail="desktop")
    if win.input_desktop() != home:  # Windows is locked, or another secure screen is showing
        win.u.CloseDesktop(desktop)
        return Answer(FAILED, detail="busy")
    lines: "queue.Queue" = queue.Queue()
    keep, given, processes = [], [], []

    def start(kind: str, on: Optional[str], *args: str) -> tuple:
        """Returns (process, pid, fd to write to)."""
        to, to_handle, a = _pipe(True)
        back, back_handle, b = _pipe(False)
        given.extend((a, b))
        keep.append(to)
        command = _command(kind)
        try:
            if not command:
                raise FileNotFoundError(kind)
            process, pid = win.spawn([*command, str(to_handle), str(back_handle), *args], on, _folder())
        except OSError:
            os.close(back)
            raise
        finally:
            os.close(a)
            os.close(b)
        processes.append(process)

        def read():
            _read_lines(back, lambda line: lines.put((kind, line)))
            os.close(back)
        threading.Thread(target=read, daemon=True, name=f"secure screen {kind}").start()
        return process, pid, to

    def wait_for(wanted: set, seconds: float) -> Optional[Answer]:
        """None once every one of ``wanted`` said it is ready."""
        end = time.monotonic() + seconds
        while wanted:
            if cancel.is_set():
                return Answer(CANCELLED)
            if time.monotonic() > end:
                return Answer(FAILED, detail="slow_start")
            try:
                kind, line = lines.get(timeout=0.05)
            except queue.Empty:
                continue
            if line is None:
                return Answer(FAILED, detail="ended_early")
            if line == b"ready":
                wanted.discard(kind)
        return None

    def listen(prompt) -> Answer:
        start_time = heard = time.monotonic()
        while True:
            now = time.monotonic()
            if cancel.is_set():
                return Answer(CANCELLED)
            if now - heard > SILENCE_SECONDS or now - start_time > LONGEST_SECONDS:
                return Answer(FAILED, detail="silent") if now - heard > SILENCE_SECONDS else Answer(TIMED_OUT)
            try:
                kind, line = lines.get(timeout=0.05)
            except queue.Empty:
                continue
            if line is None:
                return Answer(FAILED, detail="prompt_ended" if kind == PROMPT else "watchdog_ended")
            if kind != PROMPT:
                continue
            heard = now
            if line == b"cancel":
                return Answer(CANCELLED)
            if line == b"timeout":
                return Answer(TIMED_OUT)
            if line.startswith(b"password "):
                password = bytearray.fromhex(line[9:].decode("ascii"))
                line[:] = bytes(len(line))
                return Answer(ENTERED, password)

    try:
        prompt, prompt_pid, to_prompt = start(PROMPT, name)
        os.write(to_prompt, json.dumps(request).encode("utf-8") + b"\n")
        start(WATCHDOG, None, name, home, str(os.getpid()), str(prompt_pid))
        problem = wait_for({PROMPT, WATCHDOG}, START_SECONDS)
        if problem:
            return problem
        win.close_to_others(desktop)
        if not _switch(desktop):
            return Answer(FAILED, detail="switch")
        on_shown(prompt_pid)
        return listen(prompt)
    except OSError:
        return Answer(FAILED, detail="start")
    finally:
        go_back(name, home)
        for fd in keep:  # tells the prompt to end
            try:
                os.close(fd)
            except OSError:
                pass
        if processes and not win.ended(processes[0], 1000):
            win.k.TerminateProcess(processes[0], 0)
        for process in processes:  # the watchdog ends by itself once the prompt has
            win.k.CloseHandle(process)
        win.u.CloseDesktop(desktop)


# ---------------------------------------------------------------- the watchdog

def watchdog(args: List[str]) -> int:
    """``--secure-watchdog <read handle> <write handle> <desktop> <home desktop> <Faraday's pid> <the prompt's pid>``"""
    import msvcrt
    win = _api()
    back = msvcrt.open_osfhandle(int(args[1]), 0)
    ours, home = args[2], args[3]
    others = [win.k.OpenProcess(_SYNCHRONIZE, False, int(pid)) for pid in args[4:6]]
    if not all(others):
        return 1  # one has ended already, so Faraday never switches: it waits for "ready" first
    os.write(back, b"ready\n")
    win.k.WaitForMultipleObjects(2, (win.c.c_void_p * 2)(*others), False, WATCHDOG_SECONDS * 1000)
    go_back(ours, home)
    return 0
