"""Comparing and merging logins from Vault health."""

import pytest
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QLabel, QPushButton, QRadioButton

from faraday import pin
from faraday.qt.views import health_view, merge_dialog
from faraday.qt.views.merge_dialog import MASK, MergeDialog, listed
from tests.qt.test_usability import SEED, STRONG, _add, _look, _scale, _unnamed

OTHER_SEED = "GEZDGNBVGY3TQOJQ"


def _pair(ctx, qtbot, n=2, **more):
    """Logins for the same account, oldest first."""
    ids = []
    for i in range(n):
        ids.append(_add(ctx, qtbot, site_note="Shop", username="ann", url="https://shop.example", password=f"{STRONG}{i}",
                        notes=f"note {i}", **{k: v[i] for k, v in more.items()}))
        qtbot.wait(2)
    return ids


def _dialog(ctx, window, qtbot):
    dlg = MergeDialog(window, ctx, ctx.service.health().duplicates[0])
    dlg.show()
    qtbot.wait(30)
    return dlg


def _texts(widget):
    return [w.text() for w in widget.findChildren(QLabel) if w.isVisible()]


def test_from_health_to_one_login(gui, qtbot):
    ctx, window = gui
    old, new = _pair(ctx, qtbot)
    window.navigate("health")
    page = window.shell.current_page()
    qtbot.wait(30)
    assert "2 to consider" in page.subtitle.text() and "Nothing to fix" in page.subtitle.text()
    assert "2 logins, ann" in _texts(page)
    seen = []

    def act():
        dlg = window.findChild(MergeDialog)
        seen.append(dlg.summary.text())
        dlg.merge_button.click()
    QTimer.singleShot(100, act)
    next(b for b in page.findChildren(QPushButton) if b.text() == "Compare").click()  # returns once the dialog closes
    assert seen == ["The login you keep takes over the notes and the other password (in the password history). "
                    "The other login goes to the trash for 30 days, unchanged."]
    assert [r.entry_id for r in ctx.service.summaries()] == [new] and [r.entry_id for r in ctx.service.trash()] == [old]
    kept = ctx.service.entry(new)
    assert kept.password == STRONG + "1" and [h["password"] for h in kept.password_history] == [STRONG + "0"]
    assert kept.notes == "note 1\n\nnote 0"
    assert not any(b.text() == "Compare" and b.isVisible() for b in page.findChildren(QPushButton))


def test_the_older_one_can_be_kept(gui, qtbot):
    ctx, window = gui
    old, new = _pair(ctx, qtbot)
    dlg = _dialog(ctx, window, qtbot)
    assert dlg.chosen() == (new, [old])
    dlg.findChildren(QRadioButton)[1].click()
    assert dlg.chosen() == (old, [new])
    dlg._merge()
    qtbot.waitUntil(lambda: len(ctx.service.summaries()) == 1, timeout=5000)
    assert ctx.service.entry(old).password == STRONG + "0"


def test_passwords_stay_hidden_until_the_pin(gui, qtbot, monkeypatch):
    ctx, window = gui
    _pair(ctx, qtbot)
    dlg = _dialog(ctx, window, qtbot)
    assert not any(STRONG in t for t in _texts(dlg)) and _texts(dlg).count(MASK) == 2
    monkeypatch.setattr(ctx.guard, "require", lambda *a: False)
    dlg.show_button.click()
    dlg._merge()
    qtbot.wait(50)
    assert not any(STRONG in t for t in _texts(dlg)) and len(ctx.service.summaries()) == 2
    monkeypatch.setattr(ctx.guard, "require", lambda *a: True)
    dlg.show_button.click()
    assert {STRONG + "0", STRONG + "1"} <= set(_texts(dlg)) and dlg._timer.isActive()
    dlg._timer.timeout.emit()
    assert not any(STRONG in t for t in _texts(dlg)) and dlg.show_button.text() == "Show passwords"


def test_secret_extra_fields_are_never_shown(gui, qtbot):
    ctx, window = gui
    _pair(ctx, qtbot, custom_fields=[[{"label": "PIN", "value": "0412", "secret": True}], [{"label": "Hint", "value": "blue", "secret": False}]])
    text = "\n".join(_texts(_dialog(ctx, window, qtbot)))
    assert "0412" not in text and f"PIN: {MASK}" in text and "Hint: blue" in text


def test_two_factor_conflict_blocks_and_explains(gui, qtbot):
    ctx, window = gui
    _pair(ctx, qtbot, totp_secret=[SEED, OTHER_SEED])
    dlg = _dialog(ctx, window, qtbot)
    assert not dlg.merge_button.isEnabled() and "different two-factor secrets" in dlg.problem.text() and dlg.problem.isVisible()
    assert not any(SEED in t or OTHER_SEED in t for t in _texts(dlg))


def test_one_of_three_can_be_left_out(gui, qtbot):
    ctx, window = gui
    a, b, c = _pair(ctx, qtbot, n=3)
    dlg = _dialog(ctx, window, qtbot)
    assert dlg.chosen() == (c, [b, a]) and "The other 2 logins go" in dlg.summary.text()
    dlg.include[a].click()
    assert dlg.chosen() == (c, [b])
    dlg.include[b].click()
    assert not dlg.merge_button.isEnabled() and "at least one more" in dlg.problem.text()


def test_a_failed_merge_says_so_and_keeps_both(gui, qtbot, monkeypatch):
    ctx, window = gui
    _pair(ctx, qtbot)
    dlg, told = _dialog(ctx, window, qtbot), []
    monkeypatch.setattr(merge_dialog, "message", lambda _p, title, text, kind: told.append(text))
    monkeypatch.setattr("faraday.vault.manager.atomic_write_bytes", lambda *a, **k: (_ for _ in ()).throw(OSError("disk full")))
    dlg.merge_button.click()
    qtbot.waitUntil(lambda: bool(told), timeout=5000)
    monkeypatch.undo()
    assert told == ["Nothing was changed. disk full"] and len(ctx.service.summaries()) == 2 and dlg.merge_button.isEnabled()


def test_locking_closes_it(gui, qtbot):
    ctx, window = gui
    _pair(ctx, qtbot)
    dlg = _dialog(ctx, window, qtbot)
    QTimer.singleShot(0, lambda: ctx.service.lock("idle"))
    qtbot.waitUntil(lambda: window.findChild(MergeDialog) is None or not dlg.isVisible(), timeout=3000)


@pytest.mark.parametrize("scale", (1.0, 1.4))
def test_it_fits_reads_out_and_shows_focus(gui, qtbot, scale):
    ctx, window = gui
    _pair(ctx, qtbot, n=3)
    _scale(ctx, scale)
    dlg = _dialog(ctx, window, qtbot)
    assert _unnamed(dlg) == []
    room = dlg.screen().availableGeometry()
    assert dlg.height() <= room.height() and dlg.width() <= room.width()
    for w in dlg.findChildren(QLabel):
        if w.isVisible() and w.hasHeightForWidth() and w.wordWrap():
            assert w.height() >= w.heightForWidth(w.width()), w.text()[:40]
    dlg.activateWindow()
    radio = dlg.findChildren(QRadioButton)[1]
    before = _look(radio)
    radio.setFocus(Qt.TabFocusReason)
    qtbot.waitUntil(radio.hasFocus, timeout=2000)
    qtbot.wait(5)
    assert _look(radio) != before


def test_listed():
    assert [listed(p) for p in (["a"], ["a", "b"], ["a", "b", "c"])] == ["a", "a and b", "a, b and c"]
    assert health_view.GROUPS["duplicate"][4] == "Compare"
