"""Coming back from the notification area: the window must never stay blocked by a prompt nobody can see."""

import pytest
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QApplication, QDialog

from faraday import pin
from faraday.models.schema import REGISTRY
from faraday.qt.services import actions, win_frame
from faraday.qt.widgets.dialogs import FaradayDialog, PinDialog


@pytest.fixture
def tray(gui, qtbot, monkeypatch):
    ctx, window = gui
    ctx.settings.minimize_to_tray = True
    monkeypatch.setattr(window.tray, "isVisible", lambda: True)

    def go():
        window.setWindowState(window.windowState() | Qt.WindowMinimized)
        qtbot.waitUntil(lambda: not window.isVisible(), timeout=2000)
    return ctx, window, go


@pytest.fixture
def prompt(tray):
    ctx, window, go = tray
    dlg = FaradayDialog(window, "Question")
    dlg.open()
    yield dlg
    dlg.done(0)


@pytest.fixture
def fronted(monkeypatch):
    """Which windows were asked to take the keyboard, in order."""
    asked = []
    real = QDialog.activateWindow
    monkeypatch.setattr(FaradayDialog, "activateWindow", lambda self: (asked.append(self), real(self)), raising=False)
    return asked


@pytest.mark.parametrize("maximised", [False, True])
def test_the_window_comes_back_as_it_was(tray, maximised):
    ctx, window, go = tray
    if maximised:
        window.showMaximized()
    for _ in range(3):
        go()
        window.bring_to_front()
        assert window.isVisible() and not window.isMinimized()
        assert window.isMaximized() == maximised


def test_waking_an_open_maximised_window_leaves_it_maximised(tray):
    ctx, window, go = tray
    window.showMaximized()
    window.bring_to_front()  # what a second launch does
    assert window.isMaximized()


def test_an_open_prompt_gets_the_keyboard_not_the_blocked_window(tray, prompt, fronted, monkeypatch):
    ctx, window, go = tray
    main = []
    monkeypatch.setattr(window, "activateWindow", lambda: main.append(1))
    go()
    window.bring_to_front()
    assert fronted[-1:] == [prompt] and not main
    prompt.done(0)
    window.bring_to_front()
    assert main


def test_a_prompt_left_off_screen_is_moved_onto_the_window(tray, prompt):
    ctx, window, go = tray
    prompt.move(-9000, -9000)
    go()
    window.bring_to_front()
    assert window.screen().availableGeometry().contains(prompt.frameGeometry().center())


def _with_pin_prompt(ctx, window, qtbot, then):
    """Copy from quick access with a PIN set, and run ``then(prompt)`` while the PIN is being asked for."""
    pin.set_pin("4321")
    spec = REGISTRY["credential"]
    blank = {f.key: "" for f in spec.editable_fields}
    ctx.service.add(spec.build({**blank, "service_name": "Alpha", "site_note": "Alpha", "username": "me",
                                "password": "pw-alpha-1"}))
    qtbot.waitUntil(lambda: len(ctx.service.summaries()) == 1, timeout=5000)
    window.toggle_quick_access()
    seen = []

    def during():
        asked = QApplication.activeModalWidget()
        try:
            assert isinstance(asked, PinDialog)
            then(asked)
            seen.append(True)
        finally:
            for w in QApplication.topLevelWidgets():
                if isinstance(w, PinDialog) and w.isVisible():
                    w.reject()
    QTimer.singleShot(50, during)
    window._quick._copy(actions.copy_primary)
    assert seen


def test_the_shortcut_never_strands_its_own_pin_prompt(tray, qtbot, fronted):
    ctx, window, go = tray

    def again(asked):
        window.toggle_quick_access()
        assert window._quick.isVisible() and asked.isVisible()  # still there to be answered
        assert fronted[-1] is asked
    _with_pin_prompt(ctx, window, qtbot, again)
    assert QApplication.activeModalWidget() is None


def test_closing_quick_access_closes_the_prompt_it_opened(tray, qtbot):
    ctx, window, go = tray

    def close(asked):
        window._quick.dismiss()
        assert QApplication.activeModalWidget() is None
    _with_pin_prompt(ctx, window, qtbot, close)


# ---------------------------------------------------------------- the safety net

class FakeWindows:
    """What Windows thinks of each window, by handle."""

    def __init__(self, monkeypatch):
        self.disabled, self.hidden = set(), set()
        monkeypatch.setattr(win_frame, "supported", lambda: True)
        monkeypatch.setattr(win_frame, "is_enabled", lambda w: w not in self.disabled)
        monkeypatch.setattr(win_frame, "enable", self.disabled.discard)
        monkeypatch.setattr(win_frame, "is_shown", lambda w: w not in self.hidden)
        monkeypatch.setattr(win_frame, "show_native", self.hidden.discard)


def test_a_window_blocked_by_nothing_is_freed(tray, monkeypatch, qtbot):
    ctx, window, go = tray
    native = FakeWindows(monkeypatch)
    go()
    native.disabled.add(window)
    window.bring_to_front()
    qtbot.waitUntil(lambda: not native.disabled, timeout=1000)


def test_a_window_blocked_by_a_prompt_stays_blocked_but_the_prompt_is_shown(tray, prompt, monkeypatch, qtbot):
    ctx, window, go = tray
    native = FakeWindows(monkeypatch)
    go()
    native.disabled.add(window)
    native.hidden.add(prompt)
    window.bring_to_front()
    qtbot.waitUntil(lambda: not native.hidden, timeout=1000)
    assert native.disabled == {window}


def test_clicking_the_blocked_window_brings_the_prompt_forward(tray, prompt, fronted):
    ctx, window, go = tray
    window.blocked_click()
    assert fronted[-1:] == [prompt]
