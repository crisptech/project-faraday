"""The secure screen, with real processes on a real separate desktop that is never switched to."""

import os
import sys
import threading
import time

import pytest

from faraday import secure_desktop as sd

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
REQUEST = {"title": "Main is locked", "text": "Enter it.", "look": {"theme": "copper-dark"}}
DRIVER = """
import os, sys
from faraday.qt import secure_prompt
def act(prompt):
    {act}
secure_prompt.main(sys.argv[1:], act)
"""


class Screen:
    """Stands in for the real screen: remembers which desktop would be showing."""

    def __init__(self, win):
        self.showing, self.home, self.switches, self.refuse, self.locked = win.own_desktop(), win.own_desktop(), [], False, False

    def input_desktop(self):
        return None if self.locked else self.showing

    def switch(self, desktop):
        if self.refuse or self.locked:
            return False
        self.showing = sd._api().name_of(desktop)
        self.switches.append(self.showing)
        return True


@pytest.fixture
def screen(monkeypatch):
    win = sd._api()
    fake = Screen(win)
    probe = win.u.CreateDesktopW("FaradayTestProbe", None, None, 0, sd._ALL, None)
    if not probe:
        pytest.skip("No desktops can be made in this session")
    win.u.CloseDesktop(probe)
    monkeypatch.setattr(sd, "_switch", fake.switch)
    monkeypatch.setattr(win, "input_desktop", fake.input_desktop)
    return fake


@pytest.fixture
def prompt_does(tmp_path, monkeypatch):
    """Run the real prompt, but let ``act`` use its field instead of a person."""
    real = sd._command

    def set_act(act):
        path = tmp_path / "driver.py"
        path.write_text(DRIVER.format(act=act), encoding="utf-8")
        monkeypatch.setenv("PYTHONPATH", sd._folder())
        monkeypatch.setattr(sd, "_command", lambda kind: [sys.executable, str(path)] if kind == sd.PROMPT else real(kind))
    return set_act


def ask(cancel=None, on_shown=lambda pid: None):
    began = time.monotonic()
    return sd.ask(REQUEST, cancel or threading.Event(), on_shown), time.monotonic() - began


def test_a_typed_password_comes_back(screen, prompt_does):
    prompt_does("from PySide6.QtTest import QTest; from PySide6.QtCore import Qt;"
                "e = prompt.password.edit; e.insert('p\\u00e4ss \\u20ac\\U0001F511'); QTest.keyClick(e, Qt.Key_Return)")
    shown = []
    answer, _ = ask(on_shown=lambda pid: shown.append(screen.showing))
    assert answer.outcome == sd.ENTERED and answer.password.decode("utf-8") == "p\u00e4ss \u20ac\U0001F511"
    assert shown[0].startswith("Faraday-") and screen.switches == [shown[0], screen.home]
    assert "Main" not in shown[0]


@pytest.mark.parametrize("act, outcome, detail", [
    ("prompt.answered.emit('cancel')", sd.CANCELLED, ""),
    ("prompt.left = 1", sd.TIMED_OUT, ""),
    ("os._exit(3)", sd.FAILED, "prompt_ended"),
])
def test_every_other_end_comes_back_too(screen, prompt_does, act, outcome, detail):
    prompt_does(act)
    answer, _ = ask()
    assert (answer.outcome, answer.password, answer.detail) == (outcome, None, detail)
    assert len(screen.switches) == 2 and screen.showing == screen.home


def test_a_hanging_prompt_is_given_up(screen, prompt_does, monkeypatch):
    monkeypatch.setattr(sd, "SILENCE_SECONDS", 1.5)
    prompt_does("import time; time.sleep(60)")
    answer, took = ask()
    assert (answer.outcome, answer.detail) == (sd.FAILED, "silent") and screen.showing == screen.home and took < 12


def test_calling_it_off(screen):
    cancel = threading.Event()
    answer, took = ask(cancel, lambda pid: cancel.set())
    assert answer.outcome == sd.CANCELLED and screen.showing == screen.home


def test_nothing_is_shown_unless_both_programs_run(screen, monkeypatch):
    real = sd._command
    for broken in (sd.PROMPT, sd.WATCHDOG):
        for command in (None, [sys.executable, "-c", "raise SystemExit(1)"], ["Z:\\missing.exe"]):
            monkeypatch.setattr(sd, "_command", lambda kind, b=broken, c=command: c if kind == b else real(kind))
            answer, _ = ask()
            assert answer.outcome == sd.FAILED and screen.switches == [], (broken, command)


def test_when_windows_will_not_switch(screen):
    screen.refuse = True
    answer, _ = ask()
    assert (answer.outcome, answer.detail) == (sd.FAILED, "switch")


def test_while_another_screen_is_showing_it_does_not_start(screen):
    screen.locked = True
    assert ask()[0].detail == "busy"
    screen.locked, screen.showing = False, "Other"
    assert ask()[0].detail == "busy" and screen.switches == []


def test_other_programs_cannot_open_the_desktop(screen):
    cancel, seen = threading.Event(), []

    def look(pid):
        win = sd._api()
        for right in (0x1, 0x8, 0x40, 0x100, 0x40000, 0x1FF):  # read, hook, enumerate, switch, change access, all
            seen.append(bool(win.u.OpenDesktopW(screen.showing, 0, False, right)))
        cancel.set()
    ask(cancel, look)
    assert seen == [False] * 6


def test_the_screen_comes_back_after_windows_was_locked(screen):
    win = sd._api()
    screen.showing, screen.locked = "Faraday-x", True
    threading.Timer(0.4, lambda: setattr(screen, "locked", False)).start()
    began = time.monotonic()
    assert sd.go_back("Faraday-x", screen.home) and screen.showing == screen.home
    assert time.monotonic() - began >= 0.35
    screen.locked = True
    assert not sd.go_back("Faraday-x", screen.home, patience=0.2)
    assert win.own_desktop() == screen.home


def test_someone_elses_screen_is_left_alone(screen):
    screen.showing = "Other"
    assert sd.go_back("Faraday-x", screen.home) and screen.switches == []


@pytest.mark.parametrize("victim", ["faraday", "prompt", "both"])
def test_the_watchdog_goes_back_when_a_program_dies(screen, monkeypatch, tmp_path, victim):
    """The real watchdog() with stand-ins for Faraday and the prompt."""
    import msvcrt
    import subprocess
    sleepers = {n: subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"]) for n in ("faraday", "prompt")}
    r, w = os.pipe()
    screen.showing, done = "Faraday-x", []
    args = ["0", str(msvcrt.get_osfhandle(os.dup(w))), "Faraday-x", screen.home, *(str(sleepers[n].pid) for n in ("faraday", "prompt"))]
    try:
        thread = threading.Thread(target=lambda: done.append(sd.watchdog(args)))
        thread.start()
        assert os.read(r, 16) == b"ready\n" and not done and screen.showing == "Faraday-x"
        for name, process in sleepers.items():
            if victim in (name, "both"):
                process.kill()
        thread.join(5)
        assert done == [0] and screen.showing == screen.home
    finally:
        for process in sleepers.values():
            process.kill()
            process.wait()


def test_the_line_buffer_is_wiped():
    r, w = os.pipe()
    got = []
    os.write(w, b"one\ntwo\nrest")
    os.close(w)
    sd._read_lines(r, got.append)
    os.close(r)
    assert got == [b"one", b"two", None]


def test_the_packaged_app_uses_another_program_as_watchdog(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "Faraday.exe"))
    (tmp_path / "Faraday.exe").touch()
    assert not sd.available()
    (tmp_path / "faraday-cli.exe").touch()
    assert sd.available()
    assert [os.path.basename(sd._command(k)[0]) for k in (sd.PROMPT, sd.WATCHDOG)] == ["Faraday.exe", "faraday-cli.exe"]
