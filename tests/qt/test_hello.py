"""Windows Hello in the app, with a stand-in for the Windows prompt."""

import sys

import pytest

from faraday import quick_unlock
from tests.qt.conftest import PASSWORD

pytestmark = pytest.mark.qt


@pytest.fixture
def enrolled(gui, qtbot, hello):
    ctx, window = gui
    done = []
    ctx.service.enable_hello(done.append, pytest.fail)
    qtbot.waitUntil(lambda: bool(done), timeout=5000)
    return ctx, window


def test_lock_screen_button_opens_the_vault(enrolled, qtbot, hello):
    ctx, window = enrolled
    window.lock("manual")
    view = window.unlock_view
    assert not view.hello_btn.isHidden() and view.hello_note.isHidden()
    view.hello_btn.click()
    qtbot.waitUntil(lambda: ctx.service.is_unlocked, timeout=5000)
    assert hello.asked == 2


def test_no_button_when_it_is_off(gui, qtbot):
    ctx, window = gui
    window.lock("manual")
    assert window.unlock_view.hello_btn.isHidden() and window.unlock_view.hello_note.isHidden()


def test_failures_fall_back_to_the_master_password(enrolled, qtbot, hello):
    ctx, window = enrolled
    window.lock("manual")
    view = window.unlock_view
    hello.error = quick_unlock.QuickUnlockError("Windows Hello did not confirm it was you.")
    for _ in range(3):
        view.error.hide()
        view.hello_btn.click()
        qtbot.waitUntil(lambda: not view.error.isHidden(), timeout=5000)
    assert "did not confirm" in view.error.text() and not ctx.service.is_unlocked
    assert view.hello_btn.isHidden() and not view.hello_note.isHidden()
    view.password.setText(PASSWORD)
    view._unlock()
    qtbot.waitUntil(lambda: ctx.service.is_unlocked, timeout=5000)
    assert ctx.service.hello_ready(ctx.service.path)


def test_quick_access_can_use_it(enrolled, qtbot):
    ctx, window = enrolled
    window.lock("manual")
    window.toggle_quick_access()
    popup = window._quick
    assert not popup.hello_btn.isHidden()
    popup.hello_btn.click()
    qtbot.waitUntil(lambda: popup.edit.isVisible(), timeout=5000)
    assert ctx.service.is_unlocked


@pytest.mark.skipif(sys.platform != "win32", reason="Windows Hello")
def test_settings_turn_it_on_and_off(gui, qtbot, hello, monkeypatch):
    ctx, window = gui
    ctx.navigate("settings")
    page = window.shell.pages["settings"]
    qtbot.waitUntil(lambda: page.hello_button.isEnabled(), timeout=5000)
    monkeypatch.setattr(ctx.guard, "master_password", lambda *a, **k: None)
    page.hello_button.click()
    assert hello.asked == 0 and not quick_unlock.enabled(ctx.service.path)
    monkeypatch.setattr(ctx.guard, "master_password", lambda *a, **k: PASSWORD.encode())
    page.hello_button.click()
    qtbot.waitUntil(lambda: page.hello_button.text() == "Turn off", timeout=5000)
    assert ctx.service.hello_ready(ctx.service.path) and not page.hello_days_row.isHidden()
    page.hello_button.click()
    assert not quick_unlock.enabled(ctx.service.path) and page.hello_button.text() == "Turn on"
