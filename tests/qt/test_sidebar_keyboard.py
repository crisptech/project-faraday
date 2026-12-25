"""Where the keyboard is after unlocking, and the order Tab goes through the sidebar."""

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QAbstractButton, QApplication, QLineEdit

from faraday.models.schema import REGISTRY
from faraday.qt.views.shell import NavItem
from tests.qt.conftest import PASSWORD

pytestmark = pytest.mark.qt


def _add_login(ctx, qtbot, name="GitHub", tags=""):
    done = []
    values = {"site_note": name, "username": "alice", "password": "v9#Lq2!mTz8pW4", "tags": tags}
    ctx.service.add(REGISTRY["credential"].build(values), done.append, done.append)
    qtbot.waitUntil(lambda: bool(done), timeout=5000)


def _focused():
    item = QApplication.focusWidget()
    return item.key if isinstance(item, NavItem) else item


def test_a_new_vault_starts_on_home(gui, qtbot):
    window = gui[1]
    window.activateWindow()
    qtbot.wait(50)
    assert _focused() == "overview"


@pytest.mark.parametrize("how", ["enter", "click"])
def test_unlocking_starts_on_home(gui, qtbot, how):
    ctx, window = gui
    _add_login(ctx, qtbot)
    window.activateWindow()
    window.lock("manual")
    view = window.unlock_view
    field = next(w for w in view.findChildren(QLineEdit) if w.isVisible())
    qtbot.waitUntil(field.isEnabled, timeout=3000)
    qtbot.keyClicks(field, PASSWORD)
    if how == "enter":
        qtbot.keyClick(field, Qt.Key_Return)
    else:
        qtbot.mouseClick(next(b for b in view.findChildren(QAbstractButton) if b.isVisible() and b.text() == "Unlock"),
                         Qt.LeftButton)
    qtbot.waitUntil(lambda: window.shell is not None, timeout=5000)
    qtbot.wait(50)
    assert _focused() == "overview"


def test_the_keyboard_stays_when_the_sidebar_changes(gui, qtbot):
    ctx, window = gui
    window.activateWindow()
    window.shell.sidebar.items["overview"].setFocus()
    _add_login(ctx, qtbot, tags="work")  # adds entries for logins and the tag
    qtbot.wait(50)
    assert "credential" in window.shell.sidebar.items and _focused() == "overview"


def test_the_keyboard_follows_the_page(gui, qtbot):
    """Otherwise a mouse click elsewhere leaves the focus ring on the page before."""
    ctx, window = gui
    _add_login(ctx, qtbot)
    window.activateWindow()
    items = window.shell.sidebar.items
    items["overview"].setFocus()
    qtbot.mouseClick(items["trash"], Qt.LeftButton)
    qtbot.wait(20)
    assert _focused() == "trash"
    window.navigate("health")
    assert _focused() == "tools"


def test_tab_goes_through_the_sidebar_from_top_to_bottom(gui, qtbot):
    ctx, window = gui
    _add_login(ctx, qtbot, tags="work")
    window.activateWindow()
    sidebar = window.shell.sidebar
    sidebar.items["overview"].setFocus()
    seen = [_focused()]
    for _ in range(len(sidebar.items) - 1):
        qtbot.keyClick(QApplication.focusWidget(), Qt.Key_Tab)
        seen.append(_focused())
    assert seen == ["overview", "favorites", "all", "credential", "more", "tag:work", "trash", "tools", "settings"]
