"""Changing the master password from Settings."""

import sys

import pytest
from PySide6.QtWidgets import QApplication, QComboBox, QLabel

from faraday import quick_unlock
from faraday.models.schema import REGISTRY
from faraday.qt.views import change_password as view
from tests.qt.conftest import PASSWORD

pytestmark = pytest.mark.qt
NEW = "a new master password"


@pytest.fixture
def dialog(gui, qtbot, monkeypatch):
    ctx, window = gui
    done = []
    ctx.service.add(REGISTRY["credential"].build({"site_note": "Mail", "username": "u", "password": "p"}), done.append)
    qtbot.waitUntil(lambda: bool(done), timeout=5000)
    monkeypatch.setattr(view, "get_argon2_params", lambda level: ctx.service.manager.kdf_params)
    dlg = view.ChangePasswordDialog(window, ctx)
    dlg.show()
    return ctx, window, dlg


def _fill(dlg, current=PASSWORD, new=NEW, repeat=None):
    dlg.current.setText(current)
    dlg.new.setText(new)
    dlg.repeat.setText(new if repeat is None else repeat)
    dlg._submit()


def test_it_changes_the_password(dialog, qtbot, monkeypatch):
    ctx, window, dlg = dialog
    changed = []
    ctx.service.entriesChanged.connect(lambda: changed.append(1))
    with qtbot.waitSignal(dlg.accepted, timeout=5000):
        _fill(dlg)
    m = ctx.service.manager
    assert m.verify_password(NEW.encode()) and not m.verify_password(PASSWORD.encode())
    assert changed and m.backups.list()


@pytest.mark.parametrize("values,problem", [
    (dict(current=""), "current"), (dict(new="short"), "8 characters"),
    (dict(repeat="something else"), "do not match"), (dict(new=PASSWORD), "already use")])
def test_mistakes_are_explained_and_nothing_starts(dialog, values, problem):
    ctx, window, dlg = dialog
    _fill(dlg, **values)
    assert problem in dlg.error.text() and dlg.isVisible() and not dlg._working
    assert ctx.service.manager.verify_password(PASSWORD.encode())


def test_a_wrong_current_password_can_be_tried_again(dialog, qtbot):
    ctx, window, dlg = dialog
    _fill(dlg, current="wrong password")
    assert dlg._working and not dlg.ok.isEnabled()
    dlg.reject()
    assert dlg.isVisible()  # it cannot be closed halfway
    qtbot.waitUntil(lambda: not dlg._working, timeout=5000)
    assert "not your current" in dlg.error.text() and dlg.current.text() == "" and dlg.new.text() == NEW
    with qtbot.waitSignal(dlg.accepted, timeout=5000):
        _fill(dlg)


def test_old_snapshots_are_removed_only_when_asked(dialog, qtbot):
    ctx, window, dlg = dialog
    assert dlg.snapshots.isVisible() and dlg.snapshots.currentData() is view.KEEP
    old = {b.path for b in ctx.service.backups()}
    dlg.snapshots.setCurrentIndex(1)
    with qtbot.waitSignal(dlg.accepted, timeout=5000):
        _fill(dlg)
    left = {b.path for b in ctx.service.backups()}
    assert len(left) == 1 and not left & old


def test_a_failure_leaves_the_old_password_and_says_so(dialog, qtbot, monkeypatch):
    ctx, window, dlg = dialog

    def full(*a, **k):
        raise OSError(28, "Not enough free space")
    monkeypatch.setattr(ctx.service.manager, "_write_vault", full)
    _fill(dlg)
    qtbot.waitUntil(lambda: not dlg._working, timeout=5000)
    assert "was not changed" in dlg.error.text() and "free space" in dlg.error.text()
    assert ctx.service.manager.verify_password(PASSWORD.encode())


@pytest.mark.parametrize("again", [True, False])
def test_windows_hello_is_turned_off_and_offered_again(gui, qtbot, monkeypatch, hello, again):
    ctx, window = gui
    m = ctx.service.manager
    quick_unlock.enable(m.vault_path, *m.key_for_quick_unlock())
    asked = []
    monkeypatch.setattr(view, "confirm", lambda *a, **k: asked.append(a[1]) or again)
    monkeypatch.setattr(view, "get_argon2_params", lambda level: m.kdf_params)
    dlg = view.ChangePasswordDialog(window, ctx)
    dlg.show()
    assert any("Windows Hello" in w.text() for w in dlg.findChildren(QLabel))
    _fill(dlg)
    qtbot.waitUntil(lambda: bool(asked), timeout=5000)
    qtbot.waitUntil(lambda: quick_unlock.enabled(m.vault_path) == again, timeout=5000)
    if again:
        assert quick_unlock.vault_key(m.vault_path, 14) == m.key_for_quick_unlock()


def test_locking_during_the_change_closes_the_dialog_and_keeps_the_vault_whole(dialog, qtbot, reopen, monkeypatch):
    ctx, window, dlg = dialog
    monkeypatch.setattr(view, "message", lambda *a, **k: None)
    path = ctx.service.path
    _fill(dlg)
    window.lock("manual")
    qtbot.waitUntil(lambda: not QApplication.activeModalWidget(), timeout=5000)
    qtbot.wait(300)
    works = 0
    for password in (PASSWORD, NEW):
        try:
            reopen(path, password=password.encode()).lock_vault()
            works += 1
        except Exception:
            pass
    assert works == 1


def test_an_unusual_key_strength_is_kept_by_default(gui, monkeypatch):
    ctx, window = gui
    dlg = view.ChangePasswordDialog(window, ctx)  # the test vault uses tiny settings no level has
    assert dlg.level.currentData() is None and "Keep" in dlg.level.currentText()
    assert dlg.findChildren(QComboBox)
    dlg.reject()


def test_settings_opens_it(gui, qtbot, monkeypatch):
    ctx, window = gui
    opened = []
    monkeypatch.setattr("faraday.qt.views.settings_view.ChangePasswordDialog.exec", lambda self: opened.append(self))
    window.navigate("settings")
    window.shell.current_page().password_button.click()
    assert opened


# ---------------------------------------------------------------- found by the review of 4.1.0

def test_a_kept_snapshot_can_be_restored(dialog, qtbot, monkeypatch, reopen):
    from faraday.qt.views import backups_view
    ctx, window, dlg = dialog
    with qtbot.waitSignal(dlg.accepted, timeout=5000):
        _fill(dlg)
    path, asked, told = ctx.service.path, [], []
    window.navigate("backups")
    page = window.shell.current_page()
    monkeypatch.setattr(ctx.guard, "master_password", lambda *a, **k: NEW.encode())
    monkeypatch.setattr(backups_view, "confirm", lambda *a, **k: True)
    monkeypatch.setattr(backups_view, "message", lambda *a, **k: told.append(a))

    class Prompt(backups_view.PasswordPromptDialog):
        def exec(self):
            asked.append(self)
            self.show()
            self.edit.setText("not it either")
            self._submit()
            qtbot.waitUntil(self.ok.isEnabled, timeout=5000)
            assert "snapshot" in self.error.text()
            self.edit.setText(PASSWORD)
            with qtbot.waitSignal(self.accepted, timeout=5000):
                self._submit()
            return self.result()
    monkeypatch.setattr(backups_view, "PasswordPromptDialog", Prompt)
    page._restore(ctx.service.backups()[0].path)
    qtbot.waitUntil(lambda: ctx.service.path is None and not ctx.service._busy, timeout=8000)
    assert len(asked) == 1 and not told
    reopen(path, password=PASSWORD.encode()).lock_vault()


def test_a_snapshot_with_the_same_password_asks_nothing_more(dialog, qtbot, monkeypatch):
    from faraday.qt.views import backups_view
    ctx, window, dlg = dialog
    dlg.reject()
    window.navigate("backups")
    monkeypatch.setattr(ctx.guard, "master_password", lambda *a, **k: PASSWORD.encode())
    monkeypatch.setattr(backups_view, "confirm", lambda *a, **k: True)
    monkeypatch.setattr(backups_view.PasswordPromptDialog, "exec", lambda self: pytest.fail("asked again"))
    window.shell.current_page()._restore(ctx.service.backups()[0].path)
    qtbot.waitUntil(lambda: ctx.service.path is None and not ctx.service._busy, timeout=8000)


@pytest.mark.parametrize("lock_first", [False, True])
def test_old_copies_that_stayed_are_always_reported(dialog, qtbot, monkeypatch, lock_first):
    from faraday.vault.manager import VaultManager
    ctx, window, dlg = dialog
    told, m = [], ctx.service.manager
    monkeypatch.setattr(view, "message", lambda parent, title, text, kind="info": told.append(title))
    monkeypatch.setattr(VaultManager, "_remove_snapshots", lambda self, *a: 0)
    monkeypatch.setattr(VaultManager, "_finish_removal", lambda self: None)  # another program holds the files
    real = m._write_vault

    def write(data):
        real(data)
        m._after_switch = True
    monkeypatch.setattr(m, "_write_vault", write)
    dlg.snapshots.setCurrentIndex(1)
    _fill(dlg)
    if lock_first:
        qtbot.waitUntil(lambda: getattr(m, "_after_switch", False), timeout=5000)
        window.lock("manual")
    qtbot.waitUntil(lambda: bool(told), timeout=5000)
    assert "old" in told[0].lower()


def test_a_change_stopped_by_a_lock_is_reported(dialog, qtbot, monkeypatch):
    from faraday.vault.errors import VaultLockedError
    ctx, window, dlg = dialog
    told = []
    monkeypatch.setattr(view, "message", lambda parent, title, text, kind="info": told.append((title, text)))

    def stopped(*a, **k):
        raise VaultLockedError("Vault is locked")
    monkeypatch.setattr(ctx.service.manager, "change_password", stopped)
    _fill(dlg)
    window.lock("manual")
    qtbot.waitUntil(lambda: bool(told), timeout=5000)
    assert "not changed" in told[0][0]


@pytest.mark.skipif(sys.platform != "win32", reason="Windows Hello")
def test_settings_shows_windows_hello_as_on_after_it_was_turned_on_again(gui, qtbot, monkeypatch, hello):
    ctx, window = gui
    m = ctx.service.manager
    quick_unlock.enable(m.vault_path, *m.key_for_quick_unlock())
    monkeypatch.setattr(view, "confirm", lambda *a, **k: True)
    monkeypatch.setattr(view, "get_argon2_params", lambda level: m.kdf_params)
    window.navigate("settings")
    page = window.shell.current_page()

    def run(dlg):
        dlg.show()
        with qtbot.waitSignal(dlg.accepted, timeout=5000):
            _fill(dlg)
    monkeypatch.setattr(view.ChangePasswordDialog, "exec", run)
    page.password_button.click()
    qtbot.waitUntil(lambda: quick_unlock.enabled(m.vault_path), timeout=5000)
    qtbot.wait(100)
    assert page.hello_button.text() == "Turn off" and not page.hello_days_row.isHidden()
