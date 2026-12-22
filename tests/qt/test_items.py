"""Offscreen tests of the 4.0 item screens: favourites, tags, trash, health, history and quick copying."""

import pytest
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QGuiApplication, QMouseEvent
from PySide6.QtWidgets import QPushButton, QStyleOptionViewItem

from faraday import totp
from faraday.models.schema import REGISTRY

pytestmark = pytest.mark.qt
SEED = "JBSWY3DPEHPK3PXP"
STRONG = "v9#Lq2!mTz8pW4&k"


def _call(qtbot, fn, *args):
    done, failed = [], []
    fn(*args, done.append, failed.append)
    qtbot.waitUntil(lambda: bool(done or failed), timeout=5000)
    assert not failed, failed
    return done[0]


def _login(ctx, qtbot, name, password=STRONG, **more):
    values = {"site_note": name, "username": f"{name.lower()}-user", "password": password, **more}
    return _call(qtbot, ctx.service.add, REGISTRY["credential"].build(values))


def _clip():
    return QGuiApplication.clipboard().text()


def _titles(page):
    return [r.title for r in page.model.rows]


def test_every_new_page_opens(gui, qtbot):
    ctx, window = gui
    _login(ctx, qtbot, "Mail", tags="work")
    for key in ("favorites", "trash", "tools", "health", "tag:work"):
        window.navigate(key)
        assert window.shell.current_page().key == key


def test_sidebar_lists_only_types_in_use_and_tags(gui, qtbot):
    ctx, window = gui
    side = window.shell.sidebar
    assert "credential" not in side.items and "more" in side.items
    entry_id = _login(ctx, qtbot, "Mail", tags="Work")
    assert side.items["credential"].count == 1 and side.items["tag:Work"].count == 1
    assert "card" not in side.items
    window.navigate("card")  # an empty type shows while it is open, so the sidebar can highlight it
    assert side.items["card"].isChecked()
    window.navigate("backups")
    assert side.items["tools"].isChecked() and "card" not in side.items
    window.navigate("tag:Work")
    _call(qtbot, ctx.service.move_to_trash, entry_id)
    assert window.shell.current_page().key == "all"  # the tag no longer exists
    assert side.items["trash"].count == 1 and "tag:Work" not in side.items


def test_star_button_adds_to_favourites_and_home(gui, qtbot):
    ctx, window = gui
    entry_id = _login(ctx, qtbot, "Mail")
    window.navigate("credential", entry_id)
    window.shell.current_page().detail.star.click()
    qtbot.waitUntil(lambda: ctx.service.summaries()[0].favorite, timeout=3000)
    window.navigate("favorites")
    assert _titles(window.shell.current_page()) == ["Mail"]
    window.navigate("overview")
    home = window.shell.current_page()
    copy = next(b for b in home.findChildren(QPushButton) if b.accessibleName() == "Copy password of Mail")
    copy.click()
    assert _clip() == STRONG


def test_delete_goes_to_trash_and_comes_back(gui, qtbot):
    ctx, window = gui
    entry_id = _login(ctx, qtbot, "Mail")
    window.navigate("credential", entry_id)
    window.shell.current_page().delete_selected()
    qtbot.waitUntil(lambda: ctx.service.summaries() == [], timeout=3000)
    assert len(ctx.service.trash()) == 1 and ctx.service.counts().get("credential", 0) == 0
    assert _titles(window.shell.current_page()) == []
    window.navigate("trash")
    page = window.shell.current_page()
    next(b for b in page.findChildren(QPushButton) if b.text() == "Restore").click()
    qtbot.waitUntil(lambda: [r.title for r in ctx.service.summaries()] == ["Mail"], timeout=3000)
    assert ctx.service.trash() == [] and ctx.service.entry(entry_id).password == STRONG


def test_delete_for_good_needs_a_confirmation(gui, qtbot, monkeypatch):
    import faraday.qt.views.trash_view as trash_view
    ctx, window = gui
    entry_id = _login(ctx, qtbot, "Mail")
    _call(qtbot, ctx.service.move_to_trash, entry_id)
    window.navigate("trash")
    page = window.shell.current_page()
    answers = [False, True]
    monkeypatch.setattr(trash_view, "confirm", lambda *a, **k: answers.pop(0))
    page._empty()
    qtbot.wait(50)
    assert len(ctx.service.trash()) == 1
    page._empty()
    qtbot.waitUntil(lambda: ctx.service.trash() == [], timeout=3000)
    assert ctx.service.entry(entry_id) is None


def test_delete_asks_for_the_pin(gui, qtbot, monkeypatch):
    ctx, window = gui
    entry_id = _login(ctx, qtbot, "Mail")
    window.navigate("credential", entry_id)
    monkeypatch.setattr(ctx.guard, "require", lambda *a: False)
    page = window.shell.current_page()
    page.delete_selected()
    page.copy_primary()
    page._copy(entry_id, "password")
    qtbot.wait(50)
    assert ctx.service.trash() == [] and _clip() != STRONG


def test_login_shows_and_copies_its_two_factor_code(gui, qtbot):
    from faraday.qt.services import actions
    from faraday.qt.views.entries_view import TotpCard
    ctx, window = gui
    entry_id = _login(ctx, qtbot, "Mail", totp_secret=SEED)
    window.navigate("credential", entry_id)
    [card] = window.shell.current_page().detail.findChildren(TotpCard)
    card.copy()
    expected = totp.code(totp.parse(SEED))
    assert _clip() == expected == card.code.text().replace(" ", "")
    window.shell.copy_primary()
    assert _clip() == STRONG  # the main secret of a login is still its password
    assert not actions.copy_code(ctx, window, _login(ctx, qtbot, "Plain"))


def test_two_factor_code_copy_needs_the_pin(gui, qtbot, monkeypatch):
    from faraday.qt.services import actions
    ctx, window = gui
    entry_id = _login(ctx, qtbot, "Mail", totp_secret=SEED)
    QGuiApplication.clipboard().setText("before")
    monkeypatch.setattr(ctx.guard, "require", lambda *a: False)
    assert actions.copy_code(ctx, window, entry_id) is False and _clip() == "before"


def test_list_copy_buttons_do_not_select_the_row(gui, qtbot):
    ctx, window = gui
    first = _login(ctx, qtbot, "Alpha")
    _login(ctx, qtbot, "Beta", password="another-Strong1!x")
    window.navigate("credential", first)
    page = window.shell.current_page()
    index = page.model.index(1)
    option = QStyleOptionViewItem()
    option.rect = page.list.visualRect(index)
    delegate = page.list.itemDelegate()
    buttons = delegate._buttons(option.rect.adjusted(0, 1, -1, -1), index.data(Qt.UserRole))
    assert [b[1] for b in buttons] == ["username", "password"]
    for (box, *_), expected in zip(buttons, ("beta-user", "another-Strong1!x")):
        pos = QPointF(box.center())
        for kind in (QEvent.MouseButtonPress, QEvent.MouseButtonRelease):
            event = QMouseEvent(kind, pos, page.list.viewport().mapToGlobal(pos), Qt.LeftButton, Qt.LeftButton, Qt.NoModifier)
            assert delegate.editorEvent(event, page.model, option, index)
        assert _clip() == expected
    assert page.detail.entry_id == first


def test_editor_saves_tags_and_custom_fields(gui, qtbot):
    from faraday.qt.views.entries_view import EntryEditor
    ctx, window = gui
    saved = []
    editor = EntryEditor(window, ctx, REGISTRY["credential"], on_saved=saved.append)
    for key, text in (("site_note", "Mail"), ("username", "alex"), ("password", STRONG)):
        editor.inputs[key].setText(text)
    editor.tags.setText("work, #finance, Work")
    row = editor.custom.add({})
    row["name"].setText("Recovery key")
    row["value"].setText("9f2c")
    row["secret"].setChecked(True)
    editor._save()
    qtbot.waitUntil(lambda: bool(saved), timeout=5000)
    entry = ctx.service.entry(saved[0])
    assert entry.tags == ["work", "finance"]
    assert entry.custom_fields == [{"label": "Recovery key", "value": "9f2c", "secret": True}]

    editor = EntryEditor(window, ctx, REGISTRY["credential"], entry, on_saved=saved.append)
    editor.custom.remove(editor.custom.rows[0])
    editor.tags.clear()
    editor._save()
    qtbot.waitUntil(lambda: len(saved) == 2, timeout=5000)
    entry = ctx.service.entry(saved[0])
    assert not entry.tags and not entry.custom_fields and entry.password == STRONG


def test_secret_custom_field_is_masked_and_not_searchable(gui, qtbot):
    from faraday.qt.views.entries_view import ValueRow
    ctx, window = gui
    entry_id = _login(ctx, qtbot, "Mail", custom_fields=[{"label": "Key", "value": "zebra-secret", "secret": True},
                                                        {"label": "Plan", "value": "platinum", "secret": False}])
    window.navigate("credential", entry_id)
    page = window.shell.current_page()
    rows = {r.name: r for r in page.detail.findChildren(ValueRow)}
    assert "zebra" not in rows["Key"].value.text() and rows["Plan"].value.text() == "platinum"
    rows["Key"].toggle_reveal()
    assert rows["Key"].value.text() == "zebra-secret"
    page.filter.setText("zebra")
    assert _titles(page) == []
    page.filter.setText("platinum")
    assert _titles(page) == ["Mail"]


def test_password_history_unfolds_masked_and_clears(gui, qtbot):
    from faraday.qt.views.entries_view import PasswordHistory, ValueRow
    ctx, window = gui
    entry_id = _login(ctx, qtbot, "Mail", password="first-Password1!")
    spec = REGISTRY["credential"]
    entry = ctx.service.entry(entry_id)
    _call(qtbot, ctx.service.update, spec.build({**spec.values(entry), "password": STRONG}, existing=entry))
    window.navigate("credential", entry_id)
    page = window.shell.current_page()
    [history] = page.detail.findChildren(PasswordHistory)
    history.toggle()
    [old] = history.findChildren(ValueRow)
    assert "first" not in old.value.text()
    old.copy()
    assert _clip() == "first-Password1!"
    history.clear()
    qtbot.waitUntil(lambda: not ctx.service.entry(entry_id).password_history, timeout=3000)
    assert ctx.service.entry(entry_id).password == STRONG


def test_typing_in_the_list_filters_and_escape_clears(gui, qtbot):
    ctx, window = gui
    for name in ("Alpha", "Beta"):
        _login(ctx, qtbot, name)
    window.navigate("credential")
    page = window.shell.current_page()
    assert page.filter.isHidden()
    qtbot.keyClicks(page.list, "b")
    qtbot.keyClicks(page.filter, "et")
    assert page.filter.text() == "bet" and _titles(page) == ["Beta"] and page.count.text() == "1 of 2"
    qtbot.keyClick(page.filter, Qt.Key_Escape)
    assert page.filter.isHidden() and len(_titles(page)) == 2


def test_sort_order_is_remembered(gui, qtbot):
    from faraday.settings import load_settings
    ctx, window = gui
    for name in ("Alpha", "Beta"):
        _login(ctx, qtbot, name)
        qtbot.wait(5)
    window.navigate("credential")
    page = window.shell.current_page()
    page._set_sort("created")
    assert _titles(page) == ["Beta", "Alpha"] and load_settings().list_sort == "created"


def test_health_page_opens_the_fix(gui, qtbot, monkeypatch):
    import faraday.qt.views.entries_view as entries_view
    ctx, window = gui
    entry_id = _login(ctx, qtbot, "Forum", password="Summer2019!")
    assert "weak" in ctx.service.flags(entry_id)
    opened = []

    class FakeEditor:
        def __init__(self, parent, ctx, spec, entry, on_saved=None, focus="", tags=None):
            opened.append((entry.entry_id, focus))

        def exec(self):
            pass
    monkeypatch.setattr(entries_view, "EntryEditor", FakeEditor)
    window.navigate("health")
    page = window.shell.current_page()
    next(b for b in page.findChildren(QPushButton) if b.text() == "Change").click()
    assert opened == [(entry_id, "password")]


def test_health_updates_after_a_change(gui, qtbot):
    ctx, window = gui
    entry_id = _login(ctx, qtbot, "Forum", password="Summer2019!")
    assert ctx.service.health().problem_count == 1
    spec, entry = REGISTRY["credential"], ctx.service.entry(entry_id)
    _call(qtbot, ctx.service.update, spec.build({**spec.values(entry), "password": STRONG}, existing=entry))
    assert ctx.service.health().problem_count == 0
    window.lock("manual")
    assert ctx.service.health().findings == [] and ctx.service.summaries() == [] and ctx.service.trash() == []


def test_only_web_addresses_open(monkeypatch):
    from faraday.qt.services import actions
    assert actions.web_address("github.com/login").toString() == "https://github.com/login"
    assert actions.web_address("http://10.0.0.1/").scheme() == "http"
    for bad in ("", "file:///C:/Windows", "javascript:alert(1)", "not a site", "localhost-without-dot", "ms-settings:x"):
        assert actions.web_address(bad) is None, bad


def test_lock_screen_names_the_vault_and_switches(gui, qtbot, tmp_path):
    ctx, window = gui
    path = ctx.service.path
    window.lock("auto_timeout")
    view = window.unlock_view
    assert view.heading.text() == "gui is locked" and "inactivity" in view.reason.text()
    assert view.path == path
    other = tmp_path / "other.vault"
    other.write_bytes(b"x")
    view._pick(str(other))
    assert view.heading.text() == "other is locked" and view.password.text() == ""


def test_first_run_offers_to_create_a_vault(qtbot, tmp_path):
    from faraday.qt.app import build_app
    app, ctx, window = build_app([])
    window.show()
    view = window.unlock_view
    assert view.create_btn.isVisible() and not view.password.isVisible()
    window.tray.hide()
    window.hide()
    window.deleteLater()


def test_replaced_widgets_do_not_pile_up(gui, qtbot):
    """3.0 kept every icon button ever made alive through the theme signal."""
    import gc
    from faraday.qt import theme
    ctx, window = gui
    ids = [_login(ctx, qtbot, name) for name in ("Alpha", "Beta")]
    window.navigate("credential", ids[0])
    page = window.shell.current_page()

    def settle():
        for i in range(6):
            page.detail.show_entry(ids[i % 2])
        qtbot.wait(30)
        gc.collect()
        return len(theme._followers)
    first = settle()
    for _ in range(3):
        last = settle()
    assert last <= first + 5, (first, last)


def test_command_palette_finds_opens_and_copies(gui, qtbot):
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QGuiApplication
    from faraday.models.schema import REGISTRY
    from faraday.qt.services import actions
    from faraday.qt.views.command_palette import Command, CommandPalette
    ctx, window = gui
    done, ran, opened = [], [], []
    ctx.service.add(REGISTRY["credential"].build({"site_note": "GitHub", "username": "alex", "password": "pw-1"}), done.append)
    qtbot.waitUntil(lambda: bool(done) and bool(ctx.service.summaries()), timeout=5000)

    def palette():
        p = CommandPalette(window, ctx, [Command("Lock vault", "lock", lambda: ran.append(1), "Ctrl+L")],
                           lambda t, e: opened.append(t), lambda e: actions.copy_primary(ctx, window, e))
        qtbot.addWidget(p)
        p.show()
        return p
    p = palette()
    qtbot.keyClicks(p.edit, "github")
    assert p.results.count() == 1
    qtbot.keyClick(p.edit, Qt.Key_Return)
    assert opened == ["credential"] and not p.isVisible()
    p = palette()
    qtbot.keyClicks(p.edit, "github")
    qtbot.keyClick(p.edit, Qt.Key_Return, Qt.ShiftModifier)
    assert QGuiApplication.clipboard().text() == "pw-1" and opened == ["credential"]
    p = palette()
    qtbot.keyClicks(p.edit, "lock")
    qtbot.keyClick(p.edit, Qt.Key_Return)
    assert ran == [1]
    p = palette()
    qtbot.keyClicks(p.edit, "zzzz")
    assert p.results.count() == 0 and not p.nothing.isHidden()
