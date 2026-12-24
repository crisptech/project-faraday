"""Offscreen tests that every screen stays usable: narrow windows, large text, keyboard, screen readers."""

import pytest
from PySide6.QtCore import QPoint, Qt, QTimer
from PySide6.QtGui import QAccessible, QGuiApplication
from PySide6.QtWidgets import (
    QAbstractButton, QAbstractItemView, QAbstractSpinBox, QApplication, QComboBox, QKeySequenceEdit, QLabel, QLineEdit,
    QPlainTextEdit, QPushButton, QScrollArea, QSlider, QToolButton, QWidget,
)

from faraday import quick_unlock
from faraday.models.schema import REGISTRY

pytestmark = pytest.mark.qt
SEED = "JBSWY3DPEHPK3PXP"
STRONG = "v9#Lq2!mTz8pW4&k"
PAGES = ("overview", "all", "credential", "health", "trash", "tools", "generator", "transfer", "backups", "access_log",
         "threat", "settings", "about")


def _add(ctx, qtbot, type_id="credential", **values):
    done = []
    ctx.service.add(REGISTRY[type_id].build(values), done.append)
    qtbot.waitUntil(lambda: bool(done), timeout=5000)
    return done[0]


def _login(ctx, qtbot, name, password=STRONG, **more):
    return _add(ctx, qtbot, site_note=name, username=f"{name.lower()}-user", password=password, **more)


def _star(ctx, qtbot, entry_id):
    done = []
    ctx.service.set_favorite(entry_id, True, done.append)
    qtbot.waitUntil(lambda: bool(done), timeout=5000)


def _scale(ctx, scale):
    ctx.settings.font_scale = scale
    ctx.save_settings()


def _editor(ctx, window, qtbot, type_id="credential", **kwargs):
    from faraday.qt.views.entries_view import EntryEditor
    editor = EntryEditor(window, ctx, REGISTRY[type_id], **kwargs)  # the gui fixture closes it; it deletes itself
    editor.show()
    qtbot.wait(20)
    return editor


# ---------------------------------------------------------------- narrow windows and large text

@pytest.mark.parametrize("scale", (1.0, 1.4))
def test_nothing_runs_off_the_side_at_the_smallest_size(gui, qtbot, scale):
    ctx, window = gui
    entry_id = _login(ctx, qtbot, "Mail", totp_secret=SEED, url="https://example.com/" + "long-path-" * 12, tags="work")
    _star(ctx, qtbot, entry_id)
    _scale(ctx, scale)
    window.resize(window.minimumSize())
    for key in PAGES:
        window.navigate(key, entry_id if key == "credential" else None)
        qtbot.wait(20)
        page = window.shell.current_page()
        for area in page.findChildren(QScrollArea):
            if area.isVisible():
                assert area.horizontalScrollBar().maximum() == 0, (key, area.horizontalScrollBar().maximum())
    window.navigate("credential", entry_id)
    qtbot.wait(20)
    detail = window.shell.current_page().detail
    view = detail.scroll.viewport()
    names = []
    for b in detail.findChildren(QAbstractButton):
        if b.isVisible():
            left = b.mapTo(view, QPoint(0, 0)).x()
            assert left >= 0 and left + b.width() <= view.width(), b.accessibleName() or b.text()
            names.append(b.accessibleName() or b.text())
    assert {"Copy password", "Copy username", "Copy 2FA code", "More actions"} <= set(names)


@pytest.mark.parametrize("width, scale", ((900, 1.0), (960, 1.0), (1240, 1.0), (1240, 1.4)))
def test_home_copy_buttons_show_their_whole_label(gui, qtbot, width, scale):
    ctx, window = gui
    for name in ("Mail", "Bank", "Forum", "Shop"):
        _star(ctx, qtbot, _login(ctx, qtbot, name, totp_secret=SEED))
    _scale(ctx, scale)
    window.resize(width, 700)
    window.navigate("overview")
    qtbot.wait(40)
    quick = [b for b in window.shell.current_page().findChildren(QPushButton)
             if b.property("variant") == "quick" and b.isVisible()]
    assert len(quick) == 12
    for b in quick:
        assert b.width() >= b.sizeHint().width(), b.text()


def test_list_rows_grow_with_the_text(gui, qtbot):
    ctx, window = gui
    _login(ctx, qtbot, "Mail")
    window.navigate("credential")
    page = window.shell.current_page()
    before = page.list.visualRect(page.model.index(0)).height()
    _scale(ctx, 1.4)
    window.navigate("credential")
    qtbot.wait(20)
    assert before == 56 and page.list.visualRect(page.model.index(0)).height() >= 66


def test_page_titles_line_up(gui, qtbot):
    ctx, window = gui
    _login(ctx, qtbot, "Mail")
    window.resize(1240, 780)
    at = {}
    for key in ("overview", "health", "trash", "tools", "generator", "transfer", "backups", "access_log", "threat", "settings",
                "about"):
        window.navigate(key)
        qtbot.wait(20)
        page = window.shell.current_page()
        title = next(w for w in page.findChildren(QLabel) if w.property("role") == "title")
        at[key] = title.mapTo(page, QPoint(0, 0)).x()
    assert len(set(at.values())) == 1, at


# ---------------------------------------------------------------- keyboard focus and screen readers

def _look(widget):
    image = widget.grab().toImage()
    return bytes(image.constBits())


def test_keyboard_focus_is_visible_everywhere(gui, qtbot):
    ctx, window = gui
    entry_id = _login(ctx, qtbot, "Mail")
    done, spec, entry = [], REGISTRY["credential"], ctx.service.entry(entry_id)
    ctx.service.update(spec.build({**spec.values(entry), "password": STRONG + "2"}, existing=entry), done.append)
    qtbot.waitUntil(lambda: bool(done), timeout=5000)
    window.activateWindow()

    def check(widget, name):
        window.setFocus()
        qtbot.wait(5)
        before = _look(widget)
        widget.setFocus(Qt.TabFocusReason)
        qtbot.waitUntil(widget.hasFocus, timeout=2000)
        qtbot.wait(5)
        assert _look(widget) != before, f"{name} looks the same with keyboard focus"
    from faraday.qt.views.entries_view import PasswordHistory
    window.navigate("credential", entry_id)
    check(window.shell.current_page().findChild(PasswordHistory).head, "password history")
    window.navigate("settings")
    page = window.shell.current_page()
    check(page.theme_tiles["forest"], "theme tile")
    check(page.theme_tiles[ctx.settings.theme_mode], "chosen theme tile")
    check(list(page.accent_buttons.values())[3], "accent colour")
    window.navigate("access_log")
    check(next(b for b in window.shell.current_page().findChildren(QPushButton) if b.text() == "Clear log"), "red button")


def _unnamed(root):
    kinds = (QLineEdit, QPlainTextEdit, QComboBox, QAbstractSpinBox, QSlider, QKeySequenceEdit, QAbstractButton,
             QAbstractItemView)
    out = []
    for w in root.findChildren(QWidget):
        if isinstance(w, kinds) and w.isVisibleTo(root) and w.focusPolicy() != Qt.NoFocus and \
                not isinstance(w.parent(), (QComboBox, QAbstractSpinBox, QKeySequenceEdit)):
            if not QAccessible.queryAccessibleInterface(w).text(QAccessible.Name).strip():
                out.append(type(w).__name__)
    return out


def test_every_control_has_a_name_for_screen_readers(gui, qtbot):
    from faraday.qt.views.unlock_view import CreateVaultDialog
    from faraday.qt.widgets.dialogs import PinDialog, SetPinDialog
    ctx, window = gui
    entry_id = _login(ctx, qtbot, "Mail", totp_secret=SEED)
    for key in PAGES:
        window.navigate(key, entry_id if key == "credential" else None)
        assert _unnamed(window.shell.current_page()) == [], key
    for type_id, spec in REGISTRY.items():
        if spec.creatable:
            editor = _editor(ctx, window, qtbot, type_id)
            editor.custom.add({})
            assert _unnamed(editor) == [], type_id
            editor.done(0)
    for dialog in (CreateVaultDialog(window, ctx), SetPinDialog(window), PinDialog(window, "x", lambda p: False, lambda: True)):
        qtbot.addWidget(dialog)
        dialog.show()
        assert _unnamed(dialog) == [], type(dialog).__name__


def test_clickable_rows_are_buttons(gui, qtbot):
    from faraday.qt.design.components import Clickable
    ctx, window = gui
    _login(ctx, qtbot, "Mail")
    window.navigate("overview")
    row = window.shell.current_page().findChildren(Clickable)[0]
    assert QAccessible.queryAccessibleInterface(row).role() == QAccessible.PushButton
    qtbot.mouseClick(row, Qt.LeftButton)
    assert window.shell.current_page().key == "credential"


def test_input_outlines_are_visible_in_every_theme():
    from faraday import themes
    from faraday.qt import theme
    for theme_id in themes.THEMES:
        p = theme.build_palette(theme_id)
        assert min(theme.contrast(p.field_border, ground) for ground in (p.bg, p.surface)) >= 3, theme_id


# ---------------------------------------------------------------- the editor

def test_editor_asks_before_dropping_what_was_typed(gui, qtbot, monkeypatch):
    import faraday.qt.views.entries_view as entries_view
    ctx, window = gui
    asked, answer = [], [False]
    monkeypatch.setattr(entries_view, "confirm", lambda *a, **k: (asked.append(1), answer[0])[1], raising=False)
    editor = _editor(ctx, window, qtbot)
    qtbot.keyClick(editor, Qt.Key_Escape)
    assert not editor.isVisible() and not asked  # nothing typed, nothing to ask
    editor = _editor(ctx, window, qtbot)
    editor.inputs["username"].setText("typed by hand")
    qtbot.keyClick(editor, Qt.Key_Escape)
    assert editor.isVisible() and asked == [1]
    answer[0] = True
    qtbot.keyClick(editor, Qt.Key_Escape)
    assert not editor.isVisible()
    asked.clear()
    editor = _editor(ctx, window, qtbot)
    editor.tags.setText("work")
    window.lock("auto_timeout")
    assert not editor.isVisible() and not asked  # a lock never waits for an answer


def test_failed_save_shows_the_first_problem(gui, qtbot):
    ctx, window = gui
    editor = _editor(ctx, window, qtbot, "card")
    bar = editor.findChild(QScrollArea).verticalScrollBar()
    bar.setValue(bar.maximum())
    editor._save()
    qtbot.wait(30)
    assert not editor.messages["cardholder_name"].visibleRegion().isEmpty()
    assert QApplication.focusWidget() is editor.inputs["cardholder_name"]


def test_save_anyway_only_covers_the_warnings_that_were_shown(gui, qtbot):
    ctx, window = gui
    editor = _editor(ctx, window, qtbot, "card")
    for key, text in {"cardholder_name": "A", "card_number": "123", "expiration_month": "8", "expiration_year": "2030",
                      "cvv": "123"}.items():
        editor.inputs[key].setText(text)
    editor._save()
    assert editor.save_btn.text() == "Save anyway"
    editor.inputs["card_number"].setText("4111111111111111")
    editor.inputs["cvv"].setText("1")
    editor._save()
    qtbot.wait(100)
    assert ctx.service.summaries() == [] and not editor.messages["cvv"].isHidden()
    editor._save()
    qtbot.waitUntil(lambda: len(ctx.service.summaries()) == 1, timeout=5000)


# ---------------------------------------------------------------- lists

def test_filter_without_matches_says_so(gui, qtbot):
    ctx, window = gui
    _login(ctx, qtbot, "Mail")
    window.navigate("credential")
    page = window.shell.current_page()
    page.show_filter()
    page.filter.setText("<b>zzz")
    texts = [w.text() for w in page.detail.scroll.widget().findChildren(QLabel)]
    assert any("Nothing matches" in t and "<b>zzz" in t for t in texts)
    next(b for b in page.detail.scroll.widget().findChildren(QPushButton) if b.text() == "Clear filter").click()
    assert len(page.model.rows) == 1 and page.filter.text() == ""


def test_copy_key_copies_the_password_through_the_guard(gui, qtbot, monkeypatch):
    ctx, window = gui
    entry_id = _login(ctx, qtbot, "Mail")
    window.navigate("credential", entry_id)
    page, clip = window.shell.current_page(), QGuiApplication.clipboard()
    clip.setText("before")
    monkeypatch.setattr(ctx.guard, "require", lambda *a, **k: False)
    qtbot.keyClick(page.list, Qt.Key_C, Qt.ControlModifier)
    assert clip.text() == "before"
    monkeypatch.setattr(ctx.guard, "require", lambda *a, **k: True)
    qtbot.keyClick(page.list, Qt.Key_C, Qt.ControlModifier)
    assert clip.text() == STRONG


def test_deleting_moves_to_the_next_item(gui, qtbot):
    ctx, window = gui
    ids = [_login(ctx, qtbot, name) for name in ("Alpha", "Beta", "Gamma")]

    def trash(entry_id):
        done = []
        ctx.service.move_to_trash(entry_id, done.append)
        qtbot.waitUntil(lambda: bool(done), timeout=5000)
    window.navigate("credential", ids[1])
    page = window.shell.current_page()
    trash(ids[1])
    assert page.detail.entry_id == ids[2] and page.list.currentIndex().row() == 1
    trash(ids[2])
    assert page.detail.entry_id == ids[0]
    trash(ids[0])
    assert page.detail.entry_id is None


# ---------------------------------------------------------------- health, home and strength

def test_strength_words_agree_with_health():
    from faraday.generator.password import estimate_entropy, strength_label
    from faraday.health import WEAK_BITS
    from faraday.qt.views.threat_view import BUCKETS
    for password in ("Tr0ub4d", "blue42sky", "hunter22", "Summer2019!", STRONG):
        bits = estimate_entropy(password)
        assert (strength_label(bits) == "Weak") == (bits < WEAK_BITS), password
        assert strength_label(bits) == [name for name, low, _role in BUCKETS if bits >= low][-1]


def test_fixing_from_health_stays_on_health(gui, qtbot, monkeypatch):
    import faraday.qt.views.entries_view as entries_view
    ctx, window = gui
    entry_id = _login(ctx, qtbot, "Forum", password="Summer2019!")

    def fix(editor):
        editor.inputs["password"].setText(STRONG)
        editor._save()
    monkeypatch.setattr(entries_view.EntryEditor, "exec", fix)
    window.navigate("health")
    page = window.shell.current_page()
    next(b for b in page.findChildren(QPushButton) if b.text() == "Change").click()
    qtbot.waitUntil(lambda: ctx.service.entry(entry_id).password == STRONG, timeout=5000)
    qtbot.wait(30)
    assert window.shell.current_page() is page
    assert not [b for b in page.findChildren(QPushButton) if b.isVisible() and b.text() == "Change"]


def test_health_of_an_empty_vault_claims_nothing(gui, qtbot):
    ctx, window = gui
    window.navigate("health")
    qtbot.wait(20)
    page = window.shell.current_page()
    texts = [w.text() for w in page.findChildren(QLabel) if w.isVisible()]
    assert not any("Nothing to fix" in t for t in texts) and any("Nothing to check yet" in t for t in texts)
    for w in page.findChildren(QLabel):
        if w.isVisible() and w.wordWrap():
            assert w.height() >= w.heightForWidth(w.width()), f"cut off: {w.text()}"


def test_empty_home_has_one_new_item_button(gui, qtbot):
    ctx, window = gui
    window.navigate("overview")
    page = window.shell.current_page()

    def shown():
        return len([b for b in page.findChildren(QPushButton) if b.isVisible() and b.text() == "New item"])
    assert shown() == 1
    _login(ctx, qtbot, "Mail")
    assert shown() == 1


def test_pin_offer_waits_on_home_instead_of_interrupting(gui, qtbot, monkeypatch):
    from faraday import pin
    ctx, window = gui
    shown = [False]
    monkeypatch.setattr(pin, "offer_shown", lambda: shown[0])
    monkeypatch.setattr(pin, "mark_offer_shown", lambda: shown.__setitem__(0, True))
    _login(ctx, qtbot, "Mail")  # an empty vault has nothing to guard yet
    window.navigate("overview")
    qtbot.wait(600)
    assert QApplication.activeModalWidget() is None
    page = window.shell.current_page()
    assert page.pin_offer.isVisible()
    next(b for b in page.pin_offer.findChildren(QPushButton) if b.text() == "Not now").click()
    assert shown[0] and not page.pin_offer.isVisible()


# ---------------------------------------------------------------- the two search windows

def test_both_search_windows_use_the_same_copy_keys(gui, qtbot, monkeypatch):
    from faraday import totp
    from faraday.qt.views.command_palette import CommandPalette
    ctx, window = gui
    _login(ctx, qtbot, "GitHub", totp_secret=SEED)
    clip = QGuiApplication.clipboard()

    def use_palette(palette):  # stands in for exec(), which would wait for a person
        palette.show()
        qtbot.keyClicks(palette.edit, "github")
        qtbot.keyClick(palette.edit, Qt.Key_Return, held[0])
        palette.close()
    held = [Qt.NoModifier]
    monkeypatch.setattr(CommandPalette, "exec", use_palette)

    def in_palette(mods):
        held[0] = mods
        window.open_palette()
        return clip.text()

    def in_quick(mods):
        window.toggle_quick_access()
        qtbot.keyClicks(window._quick.edit, "github")
        qtbot.keyClick(window._quick.edit, Qt.Key_Return, mods)
        window._quick.notice.hide()
        return clip.text()
    code = lambda: totp.code(totp.parse(SEED))  # noqa: E731
    for mods, wanted in ((Qt.ShiftModifier, lambda: STRONG), (Qt.ControlModifier, code),
                         (Qt.AltModifier, lambda: "github-user")):
        for copy in (in_palette, in_quick):
            clip.setText("")
            assert copy(mods) == wanted(), (copy.__name__, mods)


# ---------------------------------------------------------------- closed windows, long words

def test_a_closed_editor_does_not_keep_what_was_typed(gui, qtbot, monkeypatch):
    from faraday.qt.views import entries_view
    ctx, window = gui
    monkeypatch.setattr(entries_view, "confirm", lambda *a, **k: True)
    for _ in range(3):
        editor = entries_view.EntryEditor(window, ctx, REGISTRY["credential"])
        editor.inputs["password"].setText("typed but never saved")
        QTimer.singleShot(20, editor.reject)
        editor.exec()
    del editor
    qtbot.wait(20)
    assert window.findChildren(entries_view.EntryEditor) == []


def test_a_word_wider_than_the_page_is_broken_and_stays_readable(qtbot):
    from faraday.qt.design.components import WrappedText
    text = WrappedText("https://example.com/" + "a" * 200)
    qtbot.addWidget(text)
    line = text.fontMetrics().height()
    assert text.minimumSizeHint().width() <= 40
    assert text.heightForWidth(200) >= 4 * line
    text.resize(200, text.heightForWidth(200))
    picture = text.grab().toImage()
    paper = picture.pixelColor(199, picture.height() - 1)
    last = range(picture.height() - line, picture.height())
    assert any(picture.pixelColor(x, y) != paper for y in last for x in range(100)), "the last line is not drawn"
    text.setText("short")
    assert text.heightForWidth(200) < 2 * line


@pytest.mark.parametrize("scale", (1.0, 1.4))
def test_key_hints_are_never_cut_off(gui, qtbot, scale):
    from faraday.qt.views.command_palette import CommandPalette
    ctx, window = gui
    _login(ctx, qtbot, "GitHub", totp_secret=SEED)
    _add(ctx, qtbot, "crypto", address="bc1qxy2kgdygjrsqtzq2n0yrf2493p83kkfjhx0wlh", site_note="GitHub wallet")
    _scale(ctx, scale)
    palette = CommandPalette(window, ctx, [], lambda *a: None, lambda *a: None)
    palette.show()
    for popup in (palette, None):
        if popup is None:
            window.toggle_quick_access()
            popup = window._quick
        for text in ("github", "wallet"):
            popup.edit.setText(text)
            qtbot.wait(30)
            hints = [w for w in popup.findChildren(QLabel) if w.isVisible() and w.property("role") in ("kbd", "small")]
            assert any("Enter" in w.text() for w in hints)
            for w in hints:
                assert w.width() >= w.sizeHint().width() and w.height() >= w.sizeHint().height(), w.text()
                assert popup.rect().contains(w.mapTo(popup, w.rect().bottomRight())), w.text()
        popup.close()


# ---------------------------------------------------------------- what a fresh pair of eyes noticed

def test_filter_clear_button_sits_in_the_middle(gui, qtbot):
    ctx, window = gui
    _login(ctx, qtbot, "Mail")
    window.navigate("credential")
    page = window.shell.current_page()
    page.show_filter()
    page.filter.setText("zzz")
    qtbot.wait(300)
    box = page.filter.findChild(QToolButton)
    assert abs(box.geometry().center().y() - page.filter.rect().center().y()) <= 1


def test_health_names_the_item_that_shares_a_password_and_reports_password_age(gui, qtbot):
    ctx, window = gui
    for name in ("Mail", "Forum"):
        _login(ctx, qtbot, name)
    window.navigate("health")
    qtbot.wait(30)
    page = window.shell.current_page()
    texts = [w.text() for w in page.findChildren(QLabel) if w.isVisible()]
    assert "Same password as Forum" in texts and "Same password as Mail" in texts
    assert "No old passwords" in texts


def test_a_password_shared_by_three_items_counts_the_rest():
    from faraday import health
    items = [REGISTRY["credential"].build({"site_note": n, "username": "u", "password": STRONG}) for n in "ABC"]
    details = {f.detail for f in health.check(items).of("reused")}
    assert details == {"Same password as B and 1 other", "Same password as A and 1 other"}


def test_sidebar_names_are_not_shortened_at_normal_size(gui, qtbot):
    ctx, window = gui
    _add(ctx, qtbot, "emergency_contact", contact_name="Jo", phone="1")
    window.resize(1240, 780)
    qtbot.wait(30)
    for item in window.shell.sidebar.items.values():
        assert item.label_text() == item.text()


# ---------------------------------------------------------------- dialogs on a small screen

@pytest.mark.parametrize("scale", (1.0, 1.4))
@pytest.mark.parametrize("name", ("create", "change", "change-with-hello"))
def test_long_dialogs_are_not_squashed_on_a_small_screen(gui, qtbot, hello, name, scale):
    """Qt opens a dialog at no more than two thirds of the screen's height (here 800 pixels), however much it holds."""
    from faraday.qt.views.change_password import ChangePasswordDialog
    from faraday.qt.views.unlock_view import CreateVaultDialog
    ctx, window = gui
    _login(ctx, qtbot, "Mail")
    _scale(ctx, scale)
    if name == "change-with-hello":  # one more line of text
        quick_unlock.enable(ctx.service.path, *ctx.service.manager.key_for_quick_unlock())
    dlg = (CreateVaultDialog if name == "create" else ChangePasswordDialog)(window, ctx)
    dlg.show()
    dlg._fail("Something went wrong, and this explains it at some length so that it takes more than one line.")
    qtbot.wait(50)
    for w in dlg.findChildren(QLineEdit) + dlg.findChildren(QLabel) + dlg.findChildren(QComboBox):
        if w.isVisible() and not isinstance(w.parentWidget(), (QLineEdit, QComboBox)):
            needed = w.heightForWidth(w.width()) if w.hasHeightForWidth() else w.minimumSizeHint().height()
            assert w.height() >= needed, (type(w).__name__, w.accessibleName() or w.text()[:40], w.height(), needed)
    assert dlg.height() <= dlg.screen().availableGeometry().height()


@pytest.mark.parametrize("scale", (1.0, 1.4))
@pytest.mark.parametrize("name", ("password", "pin", "set-pin"))
def test_a_prompt_makes_room_for_its_error(gui, qtbot, name, scale):
    from faraday.qt.widgets.dialogs import PasswordPromptDialog, PinDialog, SetPinDialog
    ctx, window = gui
    _scale(ctx, scale)
    text = "Your master password was changed after this snapshot was taken. Enter the one that was in use then."
    dlg = {"password": lambda: PasswordPromptDialog(window, "This snapshot has an earlier password", text, lambda pw, cb: None),
           "pin": lambda: PinDialog(window, text, lambda pin: False, lambda: True), "set-pin": lambda: SetPinDialog(window)}[name]()
    dlg.show()
    qtbot.wait(50)
    dlg.error.setText("That password does not open this snapshot, and this line is long enough to wrap at any size.")
    dlg.error.show()
    qtbot.wait(50)
    for w in dlg.findChildren(QLabel):
        if w.isVisible() and w.hasHeightForWidth() and w.wordWrap():
            assert w.height() >= w.heightForWidth(w.width()), (w.text()[:40], w.height(), w.heightForWidth(w.width()))
