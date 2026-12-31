"""What a list row, its menu and the open item say and do."""

import pytest
from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtGui import QContextMenuEvent, QPainter, QPixmap
from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QStyleOptionViewItem

from faraday.models.schema import REGISTRY
from faraday.qt.views import entries_view
from faraday.qt.views.entries_view import EntryEditor, FieldRow
from faraday.qt.views.unlock_view import CreateVaultDialog
from tests.qt.test_items import STRONG, _call, _clip, _login
from tests.qt.test_several_items import _click, _panel, _selected, page  # noqa: F401

pytestmark = pytest.mark.qt
CREDENTIAL = REGISTRY["credential"]


def _notes(view):
    """What stands beside the password of the open item."""
    row = next(r for r in view.detail.findChildren(FieldRow) if r.f.key == "password")
    return [w.text() for w in row.findChildren(QLabel) if w not in (row.caption, row.value)]


def _row_text(menu):
    return [a.text().split("\t")[0] for a in menu.actions() if not a.isSeparator()]


def test_a_reused_or_leaked_password_is_not_called_strong(gui, qtbot, monkeypatch):
    ctx, window = gui
    first = _login(ctx, qtbot, "Mail")
    window.navigate("credential", first)
    view = window.shell.current_page()
    assert _notes(view) == ["Very strong"]
    second = _login(ctx, qtbot, "Shop")  # the same password
    window.navigate("credential", second)
    assert _notes(view) == ["Reused"]
    monkeypatch.setattr(ctx.service, "flags", lambda _id: frozenset({"breached", "reused"}))
    view.reload()
    assert _notes(view) == ["Leaked"]


def test_a_login_without_a_username_can_be_edited(gui, qtbot):
    ctx, window = gui
    entry = CREDENTIAL.build({"site_note": "Router", "username": "x", "password": STRONG})
    entry.username = ""  # as an import leaves it
    _call(qtbot, ctx.service.add, entry)
    dlg = EntryEditor(window, ctx, CREDENTIAL, ctx.service.entry(entry.entry_id))
    dlg.inputs["notes"].setPlainText("In the hall")
    dlg._save()
    qtbot.waitUntil(lambda: ctx.service.entry(entry.entry_id).notes == "In the hall", timeout=3000)
    assert ctx.service.entry(entry.entry_id).username == ""


def test_a_login_needs_something_to_log_in_with(gui, qtbot):
    ctx, window = gui
    dlg = EntryEditor(window, ctx, CREDENTIAL)
    dlg.inputs["site_note"].setText("Router")
    dlg._save()
    assert dlg.messages["username"].text() == "Enter a username, a password or a two-factor secret"
    dlg.inputs["username"].setText("admin")
    dlg._save()  # a new login without a password is asked about once
    assert dlg.messages["password"].text() and dlg.save_btn.text() == "Save anyway" and not ctx.service.summaries()
    dlg._save()
    qtbot.waitUntil(lambda: len(ctx.service.summaries()) == 1, timeout=3000)


def test_copying_what_an_item_does_not_have_says_so(gui, qtbot, monkeypatch):
    ctx, window = gui
    entry = CREDENTIAL.build({"site_note": "Router", "username": "admin"})
    _call(qtbot, ctx.service.add, entry)
    window.navigate("credential", entry.entry_id)
    said = []
    monkeypatch.setattr(type(ctx), "toast", lambda self, text, *a, **k: said.append(text))
    window.shell.current_page().copy_primary()
    assert said == ["This item has no password"]


def test_a_click_that_slides_onto_the_next_row_keeps_one_item(page, qtbot):  # noqa: F811
    view = page.list.viewport()
    edge = page.list.visualRect(page.model.index(2)).bottomLeft() + QPoint(120, 0)
    qtbot.mousePress(view, Qt.LeftButton, Qt.NoModifier, edge - QPoint(0, 3))
    for step in (3, 5, 40):
        qtbot.mouseMove(view, edge + QPoint(0, step))
    qtbot.mouseRelease(view, Qt.LeftButton, Qt.NoModifier, edge + QPoint(0, 40))
    assert _selected(page) == ["Delta"] and page.detail.entry_id  # Alpha, Beta, Delta
    _click(qtbot, page, "Foxtrot", Qt.ShiftModifier)
    assert _selected(page) == ["Delta", "Echo", "Foxtrot"]


def test_right_click_offers_what_the_item_can_do(page, qtbot, monkeypatch):  # noqa: F811
    seen = []
    monkeypatch.setattr(entries_view.EntriesView, "_open_menu", lambda self, menu, at: seen.append(menu))
    index = page.model.index(1)
    page.list.customContextMenuRequested.emit(page.list.visualRect(index).center())
    assert _selected(page) == ["Beta"]  # the row under the mouse, not the one that was open
    assert _row_text(seen[-1]) == ["Copy username", "Copy password", "Edit", "Add to favourites", "Move to trash"]
    seen[-1].actions()[1].trigger()
    assert _clip() == "Beta-secret"
    next(a for a in seen[-1].actions() if a.text().startswith("Add to")).trigger()
    qtbot.waitUntil(lambda: page.selected_rows()[0].favorite, timeout=3000)

    _click(qtbot, page, "Echo", Qt.ControlModifier)
    page.list.customContextMenuRequested.emit(page.list.visualRect(index).center())
    assert _selected(page) == ["Beta", "Echo"]  # a right click inside the selection keeps it
    assert _row_text(seen[-1]) == ["Add tags", "Add to favourites", "Remove from favourites", "Move to trash"]
    next(a for a in seen[-1].actions() if a.text().startswith("Move")).trigger()
    qtbot.waitUntil(lambda: len(page.model.rows) == 4, timeout=3000)
    count = len(seen)
    page.list.customContextMenuRequested.emit(QPoint(20, page.list.viewport().height() - 2))
    assert len(seen) == count  # nothing under the mouse, nothing to offer


def test_the_menu_comes_with_the_mouse_and_the_menu_key(page, qtbot, monkeypatch):  # noqa: F811
    seen = []
    monkeypatch.setattr(entries_view.EntriesView, "_open_menu", lambda self, menu, at: seen.append(_selected(self)))
    view, at = page.list.viewport(), page.list.visualRect(page.model.index(3)).center()
    qtbot.mouseClick(view, Qt.RightButton, Qt.NoModifier, at)
    QApplication.sendEvent(view, QContextMenuEvent(QContextMenuEvent.Mouse, at, view.mapToGlobal(at)))
    assert seen == [["Echo"]]
    page._select_rows([1])
    page.list.setFocus()
    here = page.list.inputMethodQuery(Qt.ImCursorRectangle).center()  # where Windows says the menu key was pressed
    QApplication.sendEvent(view, QContextMenuEvent(QContextMenuEvent.Keyboard, here, view.mapToGlobal(here)))
    assert seen == [["Echo"], ["Beta"]]


@pytest.mark.parametrize("key", ("all", "credential", "favorites", "document"))
def test_page_titles_are_whole_in_the_smallest_window(gui, qtbot, key):
    ctx, window = gui
    for name in "ABCDEFGHIJKL":
        _login(ctx, qtbot, name)
    window.resize(900, 600)
    window.navigate(key)
    view = window.shell.current_page()
    qtbot.wait(50)
    assert view.name.width() >= view.name.fontMetrics().horizontalAdvance(view.title)


def test_a_badge_does_not_shorten_the_name(gui, qtbot):
    ctx, window = gui
    _login(ctx, qtbot, "Tidewater Utilities and Water")
    window.navigate("credential")
    view = window.shell.current_page()
    delegate, index = view.list.itemDelegate(), view.model.index(0)

    def upper_half(flags):
        delegate.flags = lambda _id: frozenset(flags)
        option = QStyleOptionViewItem()
        option.font, option.rect = view.list.font(), QRect(0, 0, 268, 56)
        shot = QPixmap(268, 56)
        shot.fill(Qt.black)
        painter = QPainter(shot)
        delegate.paint(painter, option, index)
        painter.end()
        return shot.copy(0, 0, 268, 27).toImage()
    assert upper_half(()) == upper_half(("reused",))


def test_several_of_one_kind_are_named_once(page, qtbot):  # noqa: F811
    page.list.selectAll()
    panel = _panel(page)
    assert panel.heading.text() == "6 logins selected"
    assert not [w for w in panel.findChildren(QLabel) if w.text() == "6 logins"]


def test_adding_and_removing_favourites_look_different(page, qtbot):  # noqa: F811
    _call(qtbot, page.ctx.service.set_favorite, page.model.rows[0].entry_id, True)
    page.list.selectAll()
    icons = [_panel(page).buttons[key].icon().pixmap(16, 16).toImage() for key in ("star", "unstar")]
    assert icons[0] != icons[1]


def test_an_empty_list_has_one_button_to_add(gui, qtbot):
    ctx, window = gui
    window.navigate("credential")
    view = window.shell.current_page()

    def filled():
        return [b.text() for b in view.findChildren(QPushButton) if b.isVisible() and b.property("variant") == "primary"]
    assert filled() == ["Add login"]
    _login(ctx, qtbot, "Mail")
    qtbot.waitUntil(lambda: filled() == ["New"], timeout=3000)


def test_creating_a_vault_says_the_rule_before_it_is_broken(gui):
    ctx, window = gui
    dlg = CreateVaultDialog(window, ctx)
    assert dlg.pw1.edit.placeholderText() == "At least 8 characters"
    assert dlg.pw1.edit.accessibleName() == "Master password" and dlg.pw2.edit.accessibleName() == "Master password again"
