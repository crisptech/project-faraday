"""Offscreen tests of the quick access popup and its hotkey."""

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QLabel

from faraday import totp
from faraday.models.schema import REGISTRY
from faraday.qt.services import hotkey
from tests.qt.conftest import PASSWORD

pytestmark = pytest.mark.qt
SEED = "JBSWY3DPEHPK3PXP"
SECRET = "v9#Lq2!mTz8pW4&k"


@pytest.fixture
def quick(gui, qtbot):
    ctx, window = gui
    for name, more in (("GitHub", {"totp_secret": SEED}), ("Gitea", {}), ("Bank", {})):
        done = []
        ctx.service.add(REGISTRY["credential"].build(
            {"site_note": name, "username": f"{name.lower()}-user", "password": f"{SECRET}{name}", **more}), done.append)
        qtbot.waitUntil(lambda: bool(done), timeout=5000)
    window.toggle_quick_access()
    yield ctx, window, window._quick
    window._quick.notice.hide()


def _clip():
    return QGuiApplication.clipboard().text()


@pytest.mark.parametrize("text, expected", [
    ("Ctrl+Alt+Space", (0x3, 0x20)), ("Ctrl+Shift+F9", (0x6, 0x78)), ("Meta+K", (0x8, 0x4B)), ("Alt+1", (0x1, 0x31)),
    ("Space", None), ("Shift+A", None), ("A", None), ("", None), ("Ctrl", None), ("Ctrl+K, Ctrl+B", None),
])
def test_hotkey_parsing(qapp, text, expected):
    assert hotkey.parse(text) == expected


def test_enter_copies_the_password_and_closes(quick, qtbot):
    ctx, window, popup = quick
    assert popup.isVisible()
    qtbot.keyClicks(popup.edit, "github")
    assert [r.title for r in popup.model.rows][0] == "GitHub"
    qtbot.keyClick(popup.edit, Qt.Key_Return)
    assert _clip() == SECRET + "GitHub" and not popup.isVisible()
    assert "Password copied" in popup.notice.text() and popup.model.rows == []


def test_other_keys_copy_the_username_and_code(quick, qtbot):
    ctx, window, popup = quick
    qtbot.keyClicks(popup.edit, "github")
    qtbot.keyClick(popup.edit, Qt.Key_Return, Qt.ControlModifier)
    assert _clip() == "github-user"
    popup.summon()
    qtbot.keyClicks(popup.edit, "github")
    qtbot.keyClick(popup.edit, Qt.Key_Return, Qt.ShiftModifier)
    assert _clip() == totp.code(totp.parse(SEED))
    popup.summon()
    qtbot.keyClicks(popup.edit, "bank")
    qtbot.keyClick(popup.edit, Qt.Key_Return, Qt.ShiftModifier)
    assert popup.isVisible()  # no code to copy, so it stays open and copies nothing
    assert _clip() == totp.code(totp.parse(SEED))


def test_arrows_move_and_hints_follow(quick, qtbot):
    ctx, window, popup = quick
    qtbot.keyClicks(popup.edit, "git")
    titles = [r.title for r in popup.model.rows]
    assert set(titles) == {"GitHub", "Gitea"}

    def hints():
        qtbot.wait(5)
        return [w.text() for w in popup.list_box.findChildren(QLabel) if not w.isHidden() and w.text()]
    while popup._row().title != "GitHub":
        qtbot.keyClick(popup.edit, Qt.Key_Down)
    assert "2FA code" in hints()
    qtbot.keyClick(popup.edit, Qt.Key_Down)
    assert popup._row().title == "Gitea" and "2FA code" not in hints()


def test_escape_closes_and_forgets(quick, qtbot):
    ctx, window, popup = quick
    qtbot.keyClicks(popup.edit, "git")
    qtbot.keyClick(popup.edit, Qt.Key_Escape)
    assert not popup.isVisible() and popup.edit.text() == "" and popup.model.rows == []


def test_pin_guard_applies(quick, qtbot, monkeypatch):
    ctx, window, popup = quick
    asked = []
    monkeypatch.setattr(ctx.guard, "require", lambda tier, parent, action: asked.append((tier, parent)) or False)
    QGuiApplication.clipboard().setText("before")
    qtbot.keyClicks(popup.edit, "github")
    qtbot.keyClick(popup.edit, Qt.Key_Return)
    assert asked == [(1, popup)] and _clip() == "before" and popup.isVisible()


def test_locking_closes_it_and_it_unlocks_the_vault(quick, qtbot):
    ctx, window, popup = quick
    window.lock("auto_timeout")
    assert not popup.isVisible() and popup.model.rows == []
    popup.summon()
    assert popup.password.isVisible() and not popup.edit.isVisible() and "gui is locked" in popup.locked_title.text()
    popup.password.setText("wrong")
    popup._unlock()
    qtbot.waitUntil(lambda: not popup.error.isHidden(), timeout=5000)
    assert not ctx.service.is_unlocked
    popup.password.setText(PASSWORD)
    popup._unlock()
    qtbot.waitUntil(lambda: popup.edit.isVisible(), timeout=5000)
    assert len(popup.model.rows) == 3 and popup.password.text() == ""


def test_closing_to_the_tray_locks_and_keeps_running(gui, monkeypatch):
    ctx, window = gui
    ctx.settings.close_to_tray = True
    monkeypatch.setattr(window.tray, "isVisible", lambda: True)
    window.close()
    assert not ctx.service.is_unlocked and not window.isVisible() and not window._quitting
    window.bring_to_front()
    assert window.isVisible()
