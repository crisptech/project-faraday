"""The backup reminder on Home, the date on Backups and the setting."""

import os
from datetime import datetime, timedelta, timezone

import pytest
from PySide6.QtWidgets import QPushButton

from faraday import backup_reminder as br
from faraday.qt.views import backups_view
from tests.qt.test_usability import _login


@pytest.fixture
def home(gui, qtbot, monkeypatch):
    ctx, window = gui
    _login(ctx, qtbot, "Mail")

    def show(copied=None, item_age=60):
        ctx.service._manager.list_entries()[0].created = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=item_age)
        ctx.service._forget()
        if copied is not None:
            br.record(ctx.service.path, datetime.now(timezone.utc) - timedelta(days=copied))
        window.navigate("tools")
        window.navigate("overview")
        return window.shell.current_page()
    return ctx, window, show


def _press(page, text):
    next(b for b in page.backup_offer.findChildren(QPushButton) if b.text() == text).click()


def test_reminder_claims_only_what_it_knows(home):
    _, _, show = home
    page = show()
    assert page.backup_offer.isVisible() and "knows of no full backup" in page.backup_text.text()
    assert "never" not in page.backup_text.text()


def test_new_vaults_and_fresh_copies_are_left_in_peace(home):
    _, _, show = home
    assert not show(item_age=1).backup_offer.isVisible()
    assert not show(copied=5).backup_offer.isVisible()


def test_old_copy_names_its_date(home):
    _, _, show = home
    page = show(copied=45)
    when = (datetime.now().astimezone() - timedelta(days=45)).strftime("%d %b %Y")
    assert page.backup_offer.isVisible() and f"was on {when}, and the vault has changed since" in page.backup_text.text()


def test_later_and_back_up_now(home):
    _, window, show = home
    page = show()
    _press(page, "Back up now")
    assert window.shell.current_page().key == "backups"
    page = show()
    _press(page, "Later")
    assert not page.backup_offer.isVisible() and not show().backup_offer.isVisible()


def test_one_offer_at_a_time(home, monkeypatch):
    from faraday import pin
    _, _, show = home
    monkeypatch.setattr(pin, "offer_shown", lambda: False)
    page = show()
    assert page.pin_offer.isVisible() and not page.backup_offer.isVisible()


def test_never_in_settings_turns_it_off(home):
    ctx, window, show = home
    window.navigate("settings")
    combo = window.shell.current_page().backup_reminder
    combo.setCurrentIndex(combo.findData(0))
    assert ctx.settings.backup_reminder_days == 0
    assert not show().backup_offer.isVisible()


@pytest.mark.parametrize("near", [True, False])
def test_a_backup_from_the_page_ends_the_reminder(home, qtbot, tmp_path, monkeypatch, near):
    ctx, window, show = home
    assert show().backup_offer.isVisible()
    window.navigate("backups")
    page, told = window.shell.current_page(), []
    assert "No full backup" in page.last_full.text()
    monkeypatch.setattr(backups_view.QFileDialog, "getExistingDirectory", lambda *a, **k: str(tmp_path))
    monkeypatch.setattr(backups_view, "message", lambda _p, title, text, kind: told.append((text, kind)))
    monkeypatch.setattr(br, "same_drive", lambda *a: near)
    page._export()
    qtbot.waitUntil(lambda: bool(told), timeout=5000)
    assert told[0][1] == ("warning" if near else "success") and ("same drive" in told[0][0]) is near
    assert page.last_full.text() == "Last full backup: just now."
    assert not show().backup_offer.isVisible()


def test_an_archive_counts_and_a_failed_one_does_not(home, qtbot, tmp_path):
    ctx, _, show = home
    show()
    failed, done = [], []
    ctx.service.export_archive(str(tmp_path / "no" / "x.faraday"), b"pw", done.append, failed.append)
    qtbot.waitUntil(lambda: bool(failed or done), timeout=5000)
    assert failed and br.last(ctx.service.path) is None
    ctx.service.export_archive(str(tmp_path / "x.faraday"), b"pw", done.append, failed.append)
    qtbot.waitUntil(lambda: bool(done), timeout=8000)
    assert os.path.isfile(done[0]) and br.last(ctx.service.path) is not None
