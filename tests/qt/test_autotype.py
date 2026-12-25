"""Typing from quick access. No key is ever really pressed here: what would be sent to Windows is recorded."""

import sys

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QCheckBox, QLabel

from faraday import settings as settings_module
from faraday import totp
from faraday.models.schema import REGISTRY
from faraday.qt.services import autotype
from faraday.qt.services.autotype import TAB, Target

pytestmark = pytest.mark.qt
SEED = "JBSWY3DPEHPK3PXP"
SECRET = "v9#Lq2!mTz8pW4&k-é€😀"
OTHER = 4711


class Keyboard:
    """Stands in for Windows: which window is in front, which keys are held, and what was typed into which."""

    def __init__(self, monkeypatch):
        self.front, self.held, self.sent, self.works, self.after = OTHER, False, [], True, {}
        self.returned = []
        self.target = Target(OTHER, "Sign in", "firefox")
        monkeypatch.setattr(autotype, "available", lambda: True)
        monkeypatch.setattr(autotype, "foreground", lambda: self.front)
        monkeypatch.setattr(autotype, "bring_back", self.returned.append)
        monkeypatch.setattr(autotype, "keys_held", lambda: self.held)
        monkeypatch.setattr(autotype, "describe", lambda hwnd: self.target if hwnd else Target(0, "", "", autotype.NO_WINDOW))
        monkeypatch.setattr(autotype, "send", self.send)
        monkeypatch.setattr(autotype, "_KEY_WAIT", 0.3)
        monkeypatch.setattr(autotype, "_FRONT_WAIT", 0.3)

    def send(self, chunk):
        if not self.works:
            return False
        self.sent.append((self.front, chunk))
        self.after.pop(len(self.sent), lambda: None)()
        return True

    @property
    def text(self):
        return "".join("\t" if chunk is TAB else chunk for _, chunk in self.sent)


@pytest.fixture
def keyboard(monkeypatch):
    return Keyboard(monkeypatch)


@pytest.fixture
def typist(qapp, keyboard, qtbot):
    said, aside = [], []
    machine = autotype.Typist()

    def run(parts, wait=True):
        machine.start(parts, OTHER, lambda: aside.append(len(keyboard.sent)), said.append)
        if wait:
            qtbot.waitUntil(lambda: bool(said), timeout=3000)
        return said
    run.machine, run.aside, run.said = machine, aside, said
    yield run
    machine.cancel()


# ---------------------------------------------------------------- the typist

def test_it_types_everything_once_and_steps_aside_first(typist, keyboard):
    assert typist(["alice", TAB, SECRET]) == [""]
    assert keyboard.text == "alice\t" + SECRET and typist.aside == [0] and not typist.machine.busy


def test_emoji_are_sent_alone_and_with_a_pause(typist, keyboard, monkeypatch):
    """Some windows handle them before letters that are still waiting, which mixed up the order."""
    import time
    sent = []
    monkeypatch.setattr(autotype, "send", lambda chunk: sent.append((time.monotonic(), chunk)) or True)
    assert typist(["abcde😀fg🔑🚀h", TAB, "ij"]) == [""]
    assert [chunk for _, chunk in sent] == ["abcd", "e", "😀", "fg", "🔑", "🚀", "h", TAB, "ij"]
    gaps = [b[0] - a[0] for a, b in zip(sent, sent[1:])]
    assert min(gaps[1:]) >= autotype._SETTLE * 0.9


def test_it_waits_until_no_key_is_held(typist, keyboard, qtbot):
    """A held Enter repeats, which would send the form in the other window."""
    keyboard.held = True
    typist([SECRET], wait=False)
    qtbot.wait(120)
    assert keyboard.sent == [] and typist.aside == [] and typist.said == []
    keyboard.held = False
    qtbot.waitUntil(lambda: bool(typist.said), timeout=3000)
    assert keyboard.text == SECRET


def test_a_key_that_stays_down_stops_it(typist, keyboard):
    keyboard.held = True
    assert typist([SECRET]) == [autotype.KEYS_HELD] and keyboard.sent == [] and typist.aside == []


def test_a_key_pressed_halfway_stops_it(typist, keyboard):
    keyboard.after[1] = lambda: setattr(keyboard, "held", True)
    assert typist([SECRET]) == [autotype.INTERRUPTED] and len(keyboard.sent) == 1


def test_it_stops_when_another_window_comes_to_the_front(typist, keyboard):
    keyboard.after[2] = lambda: setattr(keyboard, "front", 99)
    assert typist([SECRET]) == [autotype.MOVED]
    assert len(keyboard.sent) == 2 and all(window == OTHER for window, _ in keyboard.sent)


def test_nothing_is_typed_if_the_window_does_not_come_back(typist, keyboard):
    keyboard.front = 99
    assert typist([SECRET]) == [autotype.NOT_BACK] and keyboard.sent == []


def test_a_refusal_by_windows_is_reported(typist, keyboard):
    keyboard.works = False
    assert typist([SECRET]) == [autotype.REFUSED]


def test_cancel_stops_it_silently(typist, keyboard, qtbot):
    keyboard.after[1] = typist.machine.cancel
    typist([SECRET], wait=False)
    qtbot.wait(200)
    assert len(keyboard.sent) == 1 and typist.said == [] and not typist.machine.busy


@pytest.mark.parametrize("parts, fine", [
    (["abc"], True), (["a", TAB, "b"], True), (["two words"], True), (["line\nline"], False), (["a\tb"], False),
    (["a\rb"], False), ([""], False), ([], False), (["\x7f"], False)])
def test_text_that_would_press_enter_or_tab_is_not_typed(parts, fine):
    assert autotype.typeable(parts) is fine


def test_the_key_events_spell_the_text():
    down = [e for e in autotype.events("aé😀") if not e[2] & 0x2]
    assert b"".join(e[1].to_bytes(2, "little") for e in down).decode("utf-16-le") == "aé😀"
    assert all(e[0] == 0 and e[2] & 0x4 for e in autotype.events("a\r"))  # characters, never the Enter key itself
    assert autotype.events(TAB) == [(9, 15, 0), (9, 15, 2)]


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
def test_windows_details(qapp, monkeypatch):
    import ctypes
    assert ctypes.sizeof(autotype._types()) == (40 if sys.maxsize > 2 ** 32 else 28)
    monkeypatch.setattr(autotype, "available", lambda: True)
    user32 = ctypes.WinDLL("user32")
    user32.CreateWindowExW.restype = ctypes.c_void_p
    user32.FindWindowW.restype = ctypes.c_void_p
    hidden = user32.CreateWindowExW(0, "STATIC", "Faraday test", 0, 0, 0, 1, 1, None, None, None, None)
    try:
        assert autotype.describe(hidden) == Target(hidden, "Faraday test", "Faraday", autotype.OWN_WINDOW)
    finally:
        user32.DestroyWindow(ctypes.c_void_p(hidden))
    assert autotype.describe(hidden).problem == autotype.describe(0).problem == autotype.NO_WINDOW
    assert autotype._integrity(autotype._api()[1].GetCurrentProcess()) >= 0x1000


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
@pytest.mark.parametrize("own, theirs, refused", [(0x2000, 0x2000, False), (0x2000, 0x1000, False),
                                                  (0x2000, 0x3000, True), (0x2000, None, True), (0x3000, 0x3000, False)])
def test_programs_with_more_rights_are_refused(qapp, monkeypatch, own, theirs, refused):
    import ctypes
    import os
    user32 = ctypes.WinDLL("user32")
    user32.GetDesktopWindow.restype = ctypes.c_void_p  # belongs to Windows itself, and is always there
    monkeypatch.setattr(autotype, "available", lambda: True)
    levels = iter((own, theirs))
    monkeypatch.setattr(autotype, "_integrity", lambda _process: next(levels))
    user32_, kernel32, _ = autotype._api()

    class Kernel:
        def __getattr__(self, name):
            return getattr(kernel32, name)

        def OpenProcess(self, *_):
            return kernel32.OpenProcess(0x1000, False, os.getpid())
    monkeypatch.setattr(autotype, "_loaded", (user32_, Kernel(), None))
    found = autotype.describe(user32.GetDesktopWindow())
    assert (found.problem == autotype.REFUSED) is refused and found.program


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
def test_programs_are_called_what_people_call_them(tmp_path):
    import os
    system = os.path.join(os.environ["SystemRoot"], "System32")
    assert autotype._program(os.path.join(system, "cmd.exe")) == "Windows Command Processor"
    plain = tmp_path / "sometool.exe"
    plain.write_bytes(b"no description in here")
    assert autotype._program(str(plain)) == "sometool" and autotype._program("") == ""


def test_the_program_comes_before_the_title_a_page_chose():
    assert Target(1, "Bank\n login", "firefox").name == "firefox: Bank login"
    assert Target(1, "", "notepad").name == "notepad"


# ---------------------------------------------------------------- quick access

@pytest.fixture
def quick(gui, qtbot, keyboard):
    ctx, window = gui
    ctx.settings.auto_type = True
    for type_id, values in (("credential", {"site_note": "GitHub", "username": "alice", "password": SECRET, "totp_secret": SEED}),
                            ("wifi", {"network_name": "Home net", "password": SECRET}),
                            ("secure_note", {"title": "Recovery", "content": "one\ntwo"})):
        done = []
        ctx.service.add(REGISTRY[type_id].build(values), done.append, done.append)
        qtbot.waitUntil(lambda: bool(done), timeout=5000)
    QGuiApplication.clipboard().setText("before")
    window.toggle_quick_access()
    popup = window._quick
    yield ctx, window, popup
    popup.notice.hide()
    popup.dismiss()


def _pick(qtbot, popup, text, *keys):
    qtbot.keyClicks(popup.edit, text)
    for key, mods in keys:
        qtbot.keyClick(popup.edit, key, mods)


def _shown(popup, qtbot):
    qtbot.wait(5)
    return [w.text() for w in popup.list_box.findChildren(QLabel) if not w.isHidden() and w.text()]


NONE, TAB_KEY = Qt.NoModifier, (Qt.Key_Tab, Qt.NoModifier)


def test_it_starts_out_copying_every_time(quick, qtbot, keyboard):
    ctx, window, popup = quick
    _pick(qtbot, popup, "github", TAB_KEY)
    assert popup._typing and "Types into firefox: Sign in" in _shown(popup, qtbot)
    popup.dismiss()
    popup.summon()
    assert not popup._typing and popup.into.isHidden()
    _pick(qtbot, popup, "github", (Qt.Key_Return, NONE))
    assert QGuiApplication.clipboard().text() == SECRET and keyboard.sent == []


@pytest.mark.parametrize("mods, typed, said", [
    (Qt.NoModifier, SECRET, "Password"), (Qt.AltModifier, "alice", "Username"),
    (Qt.ShiftModifier, "alice\t" + SECRET, "Username and password"), (Qt.ControlModifier, None, "2FA code")])
def test_each_key_types_what_the_footer_says(quick, qtbot, keyboard, mods, typed, said):
    ctx, window, popup = quick
    _pick(qtbot, popup, "github", TAB_KEY, (Qt.Key_Return, mods))
    qtbot.waitUntil(lambda: bool(popup.notice.text()), timeout=3000)
    assert keyboard.text == (typed or totp.code(totp.parse(SEED)))
    assert popup.notice.text() == f"{said} typed into firefox" and not popup.isVisible()
    assert keyboard.returned == [OTHER]
    assert QGuiApplication.clipboard().text() == "before" and {window for window, _ in keyboard.sent} == {OTHER}


def test_tab_does_nothing_new_while_the_setting_is_off(quick, qtbot, keyboard):
    ctx, window, popup = quick
    assert settings_module.AppSettings().auto_type is False
    ctx.settings.auto_type = False
    popup.dismiss()
    popup.summon()
    _pick(qtbot, popup, "github", TAB_KEY)
    assert not popup._typing and "Type instead" not in _shown(popup, qtbot)


def test_the_pin_is_asked_first(quick, qtbot, keyboard, monkeypatch):
    ctx, window, popup = quick
    asked = []
    monkeypatch.setattr(ctx.guard, "require", lambda tier, parent, action: asked.append((tier, action)) or False)
    _pick(qtbot, popup, "github", TAB_KEY, (Qt.Key_Return, NONE), (Qt.Key_Return, Qt.ShiftModifier),
          (Qt.Key_Return, Qt.ControlModifier))
    qtbot.wait(100)
    assert asked == [(1, "type the password"), (1, "type the username and password"), (1, "type the 2FA code")]
    assert keyboard.sent == [] and popup.isVisible() and not popup._asking


@pytest.mark.parametrize("problem", [autotype.REFUSED, autotype.OWN_WINDOW, autotype.NO_WINDOW])
def test_a_window_it_may_not_type_into_is_refused(quick, qtbot, keyboard, monkeypatch, problem):
    ctx, window, popup = quick
    monkeypatch.setattr(ctx.guard, "require", lambda *a: pytest.fail("asked for the PIN for nothing"))
    keyboard.target = Target(OTHER, "Regedit", "regedit", problem)
    _pick(qtbot, popup, "github", TAB_KEY, (Qt.Key_Return, NONE))
    qtbot.wait(100)
    assert popup.into.toolTip() == problem and popup.isVisible() and keyboard.sent == []
    shown = _shown(popup, qtbot)
    assert "Copy instead" in shown and not any(text.startswith("Type ") for text in shown)  # no keys that do nothing


def test_no_window_is_named_while_nothing_is_selected(quick, qtbot, keyboard):
    ctx, window, popup = quick
    _pick(qtbot, popup, "github", TAB_KEY)
    assert not popup.into.isHidden()
    popup.edit.setText("zzzz")
    assert popup.into.isHidden() and popup.edit.accessibleDescription() == ""
    popup.edit.setText("github")
    assert not popup.into.isHidden() and popup._typing


def test_text_with_several_lines_is_refused(quick, qtbot, keyboard):
    ctx, window, popup = quick
    _pick(qtbot, popup, "recovery", TAB_KEY, (Qt.Key_Return, NONE))
    qtbot.wait(100)
    assert "more than one line" in popup.into.toolTip() and popup.isVisible() and keyboard.sent == []


def test_only_logins_have_username_and_password_together(quick, qtbot, keyboard):
    ctx, window, popup = quick
    _pick(qtbot, popup, "home net", TAB_KEY, (Qt.Key_Return, Qt.ShiftModifier))
    qtbot.wait(100)
    assert popup.isVisible() and keyboard.sent == []


def test_a_held_key_keeps_it_open_and_it_can_be_tried_again(quick, qtbot, keyboard):
    ctx, window, popup = quick
    keyboard.held = True
    _pick(qtbot, popup, "github", TAB_KEY, (Qt.Key_Return, NONE))
    qtbot.waitUntil(lambda: popup.into.toolTip() == autotype.KEYS_HELD, timeout=3000)
    assert popup.isVisible() and not popup._asking
    keyboard.held = False
    qtbot.keyClick(popup.edit, Qt.Key_Return)
    qtbot.waitUntil(lambda: keyboard.text == SECRET, timeout=3000)


@pytest.mark.parametrize("stop", ["lock", "escape"])
def test_locking_or_escape_stops_it(quick, qtbot, keyboard, stop):
    ctx, window, popup = quick
    keyboard.held = True
    _pick(qtbot, popup, "github", TAB_KEY, (Qt.Key_Return, NONE))
    window.lock("manual") if stop == "lock" else qtbot.keyClick(popup.edit, Qt.Key_Escape)
    keyboard.held = False
    qtbot.wait(150)
    assert keyboard.sent == [] and not popup.isVisible() and not popup._typist.busy


def test_locking_halfway_stops_the_rest(quick, qtbot, keyboard):
    ctx, window, popup = quick
    keyboard.after[2] = lambda: window.lock("manual")
    _pick(qtbot, popup, "github", TAB_KEY, (Qt.Key_Return, NONE))
    qtbot.waitUntil(lambda: not ctx.service.is_unlocked, timeout=3000)
    qtbot.wait(150)
    assert len(keyboard.sent) == 2


def test_the_setting_is_saved(gui, qtbot, monkeypatch):
    from faraday.qt.services import hotkey
    ctx, window = gui
    monkeypatch.setattr(hotkey, "available", lambda: True)
    monkeypatch.setattr(window.hotkey, "set", lambda _text: True)
    window.navigate("settings")
    page = window.shell.current_page()
    assert isinstance(page.auto_type, QCheckBox) and not page.auto_type.isChecked()
    page.auto_type.click()
    assert ctx.settings.auto_type and settings_module.load_settings().auto_type
    page.quick_access.click()  # without quick access there is nothing to type from
    assert not page.auto_type.isEnabled() and ctx.settings.auto_type
    window.navigate("overview")
    window.navigate("settings")
    assert not page.auto_type.isEnabled()
    page.quick_access.click()
    assert page.auto_type.isEnabled() and page.auto_type.isChecked()
