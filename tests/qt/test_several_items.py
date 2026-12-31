"""Selecting several items in a list, what can be done with them, and bringing them back from the trash."""

import os

import pytest
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QPushButton

from faraday import pin
from faraday.models.schema import REGISTRY
from faraday.qt.views import bulk
from faraday.qt.views.bulk import AddTagsDialog, RemoveTagsDialog, SelectionPanel, tag_counts
from faraday.qt.widgets import dialogs
from tests.qt.test_items import _call, _clip, _login, _titles

pytestmark = pytest.mark.qt
NAMES = ("Alpha", "Beta", "Gamma", "Delta", "Echo", "Foxtrot")


@pytest.fixture
def page(gui, qtbot, monkeypatch):
    """All items, with six logins. Questions are answered with yes unless a test says otherwise."""
    ctx, window = gui
    entries = [REGISTRY["credential"].build({"site_note": n, "username": f"{n.lower()}-user", "password": f"{n}-secret"})
               for n in NAMES]
    _call(qtbot, ctx.service.import_entries, entries, {})
    monkeypatch.setattr(bulk, "confirm", lambda *a, **k: True)
    window.navigate("all")
    view = window.shell.current_page()
    qtbot.waitUntil(lambda: len(view.model.rows) == 6)
    return view


def _click(qtbot, page, name, modifier=Qt.NoModifier):
    index = page.model.index(_titles(page).index(name))
    qtbot.mouseClick(page.list.viewport(), Qt.LeftButton, modifier, page.list.visualRect(index).center())


def _selected(page):
    return [r.title for r in page.selected_rows()]


def _panel(page):
    panel = page.detail.scroll.widget()
    return panel if isinstance(panel, SelectionPanel) else None


def _saves(ctx):
    return len(ctx.service.backups())


def _in_dialog(kind, fill):
    """Run ``fill(dialog)`` once a dialog of this kind is open."""
    from PySide6.QtWidgets import QApplication

    def look():
        dlg = QApplication.activeModalWidget()
        if isinstance(dlg, kind):
            fill(dlg)
        else:
            QTimer.singleShot(20, look)
    QTimer.singleShot(0, look)


def test_ctrl_shift_and_select_all(page, qtbot):
    _click(qtbot, page, "Alpha")
    assert page.detail.entry_id and _panel(page) is None
    _click(qtbot, page, "Delta", Qt.ControlModifier)
    assert _selected(page) == ["Alpha", "Delta"] and _panel(page).heading.text() == "2 logins selected"
    assert page.detail.entry_id is None
    _click(qtbot, page, "Delta", Qt.ControlModifier)  # back to one: that item opens
    assert _selected(page) == ["Alpha"] and page.ctx.service.entry(page.detail.entry_id).site_note == "Alpha"
    _click(qtbot, page, "Alpha")
    _click(qtbot, page, "Delta", Qt.ShiftModifier)
    assert _selected(page) == ["Alpha", "Beta", "Delta"]
    qtbot.keyClick(page.list, Qt.Key_A, Qt.ControlModifier)
    assert len(_selected(page)) == 6 and not page.filter.text()
    qtbot.keyClick(page.list, Qt.Key_Escape)
    assert len(_selected(page)) == 1 and page.detail.entry_id and _panel(page) is None
    assert _selected(page) == ["Delta"]
    qtbot.keyClick(page.list, Qt.Key_Down, Qt.ShiftModifier)
    assert _selected(page) == ["Delta", "Echo"]  # not from where Shift was used before


def test_shift_starts_from_the_item_shown_after_a_reload(page, qtbot):
    _click(qtbot, page, "Alpha")
    page.select(next(r.entry_id for r in page.model.rows if r.title == "Echo"))
    qtbot.keyClick(page.list, Qt.Key_Up, Qt.ShiftModifier)
    assert _selected(page) == ["Delta", "Echo"]
    _click(qtbot, page, "Beta")
    _call(qtbot, page.ctx.service.move_to_trash, page.selected_rows()[0].entry_id)
    assert _selected(page) == ["Delta"]
    _click(qtbot, page, "Echo", Qt.ShiftModifier)
    assert _selected(page) == ["Delta", "Echo"]


def test_nothing_is_copied_or_edited_while_several_are_selected(page, qtbot):
    page.list.selectAll()
    before = _clip()
    page.copy_primary()
    page.edit_selected()
    qtbot.keyClick(page.list, Qt.Key_C, Qt.ControlModifier)
    qtbot.keyClick(page.list, Qt.Key_Return)
    from PySide6.QtWidgets import QApplication
    assert _clip() == before and QApplication.activeModalWidget() is None


def test_the_filter_drops_what_it_hides(page, qtbot):
    page.list.selectAll()
    page.filter.setText("a-user")  # alpha, beta, gamma, delta
    assert _selected(page) == ["Alpha", "Beta", "Delta", "Gamma"] and len(_panel(page).ids) == 4
    page.filter.setText("beta")
    assert _selected(page) == ["Beta"] and page.detail.entry_id and _panel(page) is None
    page.filter.setText("")
    assert _selected(page) == ["Beta"]
    page.list.selectAll()
    page.filter.setText("nothing like it")
    assert _selected(page) == [] and page.detail.entry_id is None
    page.filter.setText("")
    assert _selected(page) == []


def test_the_selection_survives_a_change_elsewhere(page, qtbot):
    _click(qtbot, page, "Beta")
    _click(qtbot, page, "Echo", Qt.ControlModifier)
    _login(page.ctx, qtbot, "Aardvark")
    assert _titles(page)[0] == "Aardvark" and _selected(page) == ["Beta", "Echo"]
    _call(qtbot, page.ctx.service.move_to_trash, page.selected_rows()[0].entry_id)
    assert _selected(page) == ["Echo"] and page.detail.entry_id


def test_trash_takes_one_save_and_restore_all_brings_them_back(page, qtbot):
    ctx, window = page.ctx, page.window()
    _click(qtbot, page, "Alpha")
    _click(qtbot, page, "Foxtrot", Qt.ShiftModifier)
    chosen, before = _selected(page), _saves(ctx)
    page.list.setFocus()
    page.delete_selected()  # what the Delete key calls
    qtbot.waitUntil(lambda: len(page.model.rows) == 6 - len(chosen))
    assert _saves(ctx) == before + 1 and len(chosen) == 5
    assert _selected(page) == ["Gamma"]  # goes on with the next one
    window.navigate("trash")
    trash = window.shell.current_page()
    restore = next(b for b in trash.findChildren(QPushButton) if b.text() == "Restore all 5")
    restore.click()
    qtbot.waitUntil(lambda: len(ctx.service.summaries()) == 6)  # the trash is already empty while the save still runs
    assert _saves(ctx) == before + 2 and not ctx.service.trash()


def test_a_big_group_in_the_trash_is_short_until_asked(page, qtbot):
    ctx, window = page.ctx, page.window()
    more = [REGISTRY["credential"].build({"site_note": f"N{i}", "username": "u", "password": "p"}) for i in range(30)]
    _call(qtbot, ctx.service.import_entries, more, {})
    page.reload()
    page.list.selectAll()
    _panel(page).trash()
    qtbot.waitUntil(lambda: len(ctx.service.trash()) == 36)
    window.navigate("trash")
    trash = window.shell.current_page()

    def restores():
        return [b for b in trash.findChildren(QPushButton) if b.text() == "Restore" and not b.isHidden() and b.isVisible()]
    qtbot.waitUntil(lambda: len(restores()) == 5)
    next(b for b in trash.findChildren(QPushButton) if b.text() == "Show all 36").click()
    qtbot.waitUntil(lambda: len(restores()) == 36)


def test_tags_are_added_and_removed_on_all(page, qtbot):
    ctx = page.ctx
    _click(qtbot, page, "Alpha")
    _click(qtbot, page, "Echo", Qt.ControlModifier)
    before = _saves(ctx)

    def add(dlg):
        assert not dlg.ok.isEnabled()
        dlg.line.setText("Work, , #home")
        dlg.accept()
    _in_dialog(AddTagsDialog, add)
    _panel(page).buttons["tag"].click()
    qtbot.waitUntil(lambda: ctx.service.tags() == {"home": 2, "Work": 2})
    assert _selected(page) == ["Alpha", "Echo"] and _saves(ctx) == before + 1
    qtbot.waitUntil(lambda: _panel(page) is not None and "untag" in _panel(page).buttons)

    def remove(dlg):
        assert set(dlg.boxes) == {"Work", "home"} and not dlg.ok.isEnabled()
        dlg.boxes["Work"].setChecked(True)
        dlg.accept()
    _in_dialog(RemoveTagsDialog, remove)
    _panel(page).buttons["untag"].click()
    qtbot.waitUntil(lambda: ctx.service.tags() == {"home": 2})


def test_favourites_offer_only_what_changes_something(page, qtbot):
    page.list.selectAll()
    assert set(_panel(page).buttons) == {"tag", "star", "trash"}
    _panel(page).buttons["star"].click()
    qtbot.waitUntil(lambda: all(r.favorite for r in page.ctx.service.summaries()))
    assert set(_panel(page).buttons) == {"tag", "unstar", "trash"}


def test_the_pin_is_asked_once_and_a_no_changes_nothing(page, qtbot, monkeypatch):
    ctx, asked = page.ctx, []
    pin.set_pin("2468")
    ctx.settings.pin_grace_seconds = 0

    class Pin:
        answer = dialogs.QDialog.Rejected

        def __init__(self, _parent, prompt, verify, _on_fail):
            asked.append(prompt)
            self.verify = verify

        def exec(self):
            if self.answer == dialogs.QDialog.Accepted:
                assert self.verify("2468")
            return self.answer
    monkeypatch.setattr(dialogs, "PinDialog", Pin)
    page.list.selectAll()
    before = _saves(ctx)
    for key in ("trash", "tag"):
        _panel(page).buttons[key].click()
    assert len(asked) == 2 and _saves(ctx) == before and len(ctx.service.summaries()) == 6
    Pin.answer = dialogs.QDialog.Accepted
    monkeypatch.setattr(bulk, "confirm", lambda *a, **k: False)
    _panel(page).buttons["trash"].click()
    qtbot.wait(50)
    assert len(asked) == 3 and _saves(ctx) == before
    monkeypatch.setattr(bulk, "confirm", lambda *a, **k: True)
    _panel(page).buttons["trash"].click()
    qtbot.waitUntil(lambda: len(ctx.service.trash()) == 6)
    assert len(asked) == 4


def test_locking_while_tags_are_typed_changes_nothing(page, qtbot, monkeypatch):
    ctx, called = page.ctx, []
    monkeypatch.setattr(ctx.service, "change_tags", lambda *a: called.append(a))
    page.list.selectAll()

    def lock(dlg):
        dlg.line.setText("work")
        ctx.service.lock("manual")
        if dialogs.alive(dlg) and dlg.isVisible():
            dlg.accept()
    _in_dialog(AddTagsDialog, lock)
    _panel(page).buttons["tag"].click()
    assert not called and not ctx.service.is_unlocked


def test_an_unreadable_item_is_left_out(page, qtbot):
    ctx = page.ctx
    m = ctx.service.manager
    m._entries["newer"] = m._entry_from_dict({"type": "hologram", "entry_id": "newer", "site_note": "Zz", "tags": ["x"]})
    ctx.service._forget()
    page.reload()
    page.list.selectAll()
    panel = _panel(page)
    assert panel.heading.text() == "7 items selected" and len(panel.ids) == 6 and "newer" not in panel.ids
    panel.trash()
    qtbot.waitUntil(lambda: len(ctx.service.trash()) == 6)
    qtbot.waitUntil(lambda: [r.entry_id for r in page.selected_rows()] == ["newer"])


def test_a_failed_save_is_reported_and_changes_nothing(page, qtbot, monkeypatch):
    shown = []
    monkeypatch.setattr(bulk, "message", lambda _p, title, text, kind: shown.append((title, text)))
    monkeypatch.setattr("faraday.vault.manager.atomic_write_bytes",
                        lambda *a, **k: (_ for _ in ()).throw(OSError("disk full")))
    page.list.selectAll()
    _panel(page).buttons["trash"].click()
    qtbot.waitUntil(lambda: bool(shown))
    assert "None of the items were changed" in shown[0][1] and "disk full" in shown[0][1]
    assert len(page.model.rows) == 6 and len(_selected(page)) == 6


def test_tags_are_counted_whatever_their_capitals(page, qtbot):
    ids = [r.entry_id for r in page.model.rows]
    _call(qtbot, page.ctx.service.change_tags, ids[:2], ["Work"], [])
    _call(qtbot, page.ctx.service.change_tags, ids[2:3], ["work"], [])
    assert tag_counts(page.model.rows) == {"Work": 3}


def test_unused_files_show_on_the_backups_page_and_can_be_removed(page, qtbot, monkeypatch):
    from faraday.qt.views import backups_view
    ctx, window, asked = page.ctx, page.window(), []
    monkeypatch.setattr(backups_view, "confirm", lambda _p, _t, text, *a, **k: asked.append(text) or len(asked) > 1)
    window.navigate("backups")
    backups = window.shell.current_page()
    qtbot.wait(50)
    assert not backups.unused_card.isVisible()
    storage = ctx.service.manager.get_attachment_storage()
    ref = storage.store_file(b"x" * 2000)[0]
    backups.on_show()
    qtbot.waitUntil(backups.unused_card.isVisible)
    assert backups.unused_text.text() == "1 unused encrypted file, 2.0 KB"
    backups.unused_button.click()  # answered with no
    assert os.path.exists(storage.path(ref)) and "cannot be undone" in asked[0]
    backups.unused_button.click()
    qtbot.waitUntil(lambda: not backups.unused_card.isVisible())
    assert not os.path.exists(storage.path(ref))
