"""The emergency sheet and the leaked-password check, on screen."""

import os
import threading
from datetime import date

import pytest
from PySide6.QtWidgets import QFileDialog, QLabel

from faraday import breach
from faraday.models.schema import REGISTRY
from faraday.qt.services import emergency_sheet
from faraday.qt.views import backups_view, health_view
from tests.core.test_breach import make
from tests.qt.conftest import PASSWORD

pytestmark = pytest.mark.qt
LEAKED = "Tr0ub4dor&3-and-more"


def _add(ctx, qtbot, name, password):
    done = []
    ctx.service.add(REGISTRY["credential"].build({"site_note": name, "username": "u", "password": password}), done.append)
    qtbot.waitUntil(lambda: bool(done), timeout=5000)
    return done[0]


# ---------------------------------------------------------------- emergency sheet

def test_the_sheet_holds_no_secret_and_fits_one_page(gui, qtbot, tmp_path):
    from PySide6.QtPdf import QPdfDocument
    ctx, window = gui
    _add(ctx, qtbot, "SecretSiteName", LEAKED)
    long_folder = os.sep.join(["C:", *["a very long folder name with spaces"] * 6])
    for n, vault in enumerate((ctx.service.path, os.path.join(long_folder, "My vault.vault"))):
        text = "\n".join(value for _style, value in emergency_sheet.content(vault, date(2026, 12, 3)))
        assert os.path.basename(vault) in text and os.path.dirname(vault) in text and "3 December 2026" in text
        assert not any(secret in text for secret in (PASSWORD, LEAKED, "SecretSiteName"))
        assert chr(0x2014) not in text
        out = tmp_path / f"sheet{n}.pdf"
        emergency_sheet.save(str(out), vault)
        doc = QPdfDocument()
        doc.load(str(out))
        assert doc.pageCount() == 1 and "Master password" in doc.getAllText(0).text()
        assert "Faraday does not put" in doc.getAllText(0).text()
        doc.close()


def test_the_button_saves_it_and_offers_to_open_it(gui, qtbot, tmp_path, monkeypatch):
    ctx, window = gui
    window.navigate("backups")
    page = window.shell.current_page()
    out, opened = tmp_path / "sheet", []
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(out), ""))
    monkeypatch.setattr(backups_view, "confirm", lambda *a, **k: True)
    monkeypatch.setattr(backups_view.QDesktopServices, "openUrl", lambda url: opened.append(url.toLocalFile()))
    page.sheet_button.click()
    assert (tmp_path / "sheet.pdf").read_bytes().startswith(b"%PDF") and opened[0].endswith("sheet.pdf")
    shown = []
    monkeypatch.setattr(backups_view, "message", lambda *a, **k: shown.append(a[1]))
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(tmp_path / "missing" / "x.pdf"), ""))
    page.sheet_button.click()
    assert shown == ["Could not save the sheet"]


# ---------------------------------------------------------------- leaked passwords

@pytest.fixture
def health_page(gui, qtbot):
    ctx, window = gui
    _add(ctx, qtbot, "Fine", "vK9#tq2!LmZ7xR4w")
    entry_id = _add(ctx, qtbot, "Mail", LEAKED)
    window.navigate("health")
    return ctx, window, window.shell.current_page(), entry_id


def test_a_leaked_password_is_reported_first_and_until_it_changes(health_page, qtbot, tmp_path):
    ctx, window, page, entry_id = health_page
    page._check_list(make(tmp_path / "l.txt", {LEAKED: 1234}))
    assert ctx.service.breach_running and page.breach_cancel.isVisible() and not page.breach_choose.isEnabled()
    qtbot.waitUntil(lambda: not ctx.service.breach_running, timeout=5000)
    assert ctx.service.flags(entry_id) >= {"breached"} and ctx.service.health().problem_count == 1
    assert "1 item has a leaked password" in page.breach_state.text() and page.breach_choose.isEnabled()
    entry = REGISTRY["credential"].build({"site_note": "Mail", "username": "u", "password": "another-Good-one-55"})
    entry.entry_id = entry_id
    done = []
    ctx.service.update(entry, done.append)
    qtbot.waitUntil(lambda: bool(done), timeout=5000)
    assert "breached" not in ctx.service.flags(entry_id) and "not checked yet" in page.breach_state.text()


def test_it_is_forgotten_when_the_vault_locks(health_page, qtbot, tmp_path):
    ctx, window, page, entry_id = health_page
    page._check_list(make(tmp_path / "l.txt", {LEAKED: 2}))
    qtbot.waitUntil(lambda: not ctx.service.breach_running, timeout=5000)
    path = ctx.service.path
    window.lock("manual")
    assert ctx.service._breach is None
    ctx.service.open(path, PASSWORD.encode())
    qtbot.waitUntil(lambda: ctx.service.is_unlocked and window.shell is not None, timeout=5000)
    assert ctx.service.health().unchecked is None


@pytest.mark.parametrize("how", ["cancel", "lock"])
def test_a_running_check_can_be_stopped(health_page, qtbot, monkeypatch, how):
    ctx, window, page, entry_id = health_page
    stopped, started = threading.Event(), threading.Event()

    def slow(path, passwords, cancelled):
        started.set()
        while not cancelled():
            threading.Event().wait(0.01)
        stopped.set()
        raise breach.Cancelled()
    monkeypatch.setattr(breach, "check", slow)
    page._check_list("anything")
    assert started.wait(5)
    page.breach_cancel.click() if how == "cancel" else window.lock("manual")
    assert stopped.wait(5)
    qtbot.wait(50)
    assert not ctx.service.breach_running and ctx.service._breach is None
    if how == "cancel":
        assert page.breach_choose.isEnabled() and not page.breach_progress.isVisible()


def test_a_wrong_file_is_explained(health_page, qtbot, tmp_path, monkeypatch):
    ctx, window, page, entry_id = health_page
    shown = []
    monkeypatch.setattr(health_view, "message", lambda *a, **k: shown.append(a[2]))
    (tmp_path / "bad.txt").write_text("nope\n")
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: (str(tmp_path / "bad.txt"), ""))
    page.breach_choose.click()
    qtbot.waitUntil(lambda: bool(shown), timeout=5000)
    assert "SHA-1 edition" in shown[0] and page.breach_choose.isEnabled()


# ---------------------------------------------------------------- who else can open the files

def test_files_open_to_others_are_shown_and_restricted(gui, qtbot, monkeypatch):
    from faraday.qt.services import vault_service
    ctx, window = gui
    others = [["Users", "Authenticated Users"]]
    monkeypatch.setattr(vault_service, "exposed_to", lambda path: list(others[0]))
    monkeypatch.setattr(vault_service, "restrict_vault", lambda path: others.__setitem__(0, []) or [])
    ctx.navigate("health")
    page = window.findChild(health_view.HealthPage)
    qtbot.waitUntil(lambda: page.files.count() == 1, timeout=5000)
    text = " ".join(w.text() for w in page.files.itemAt(0).widget().findChildren(QLabel))
    assert "Users, Authenticated Users" in text and "encrypted" in text
    page.restrict.click()
    qtbot.waitUntil(lambda: page.files.count() == 0, timeout=5000)
    page.on_show()
    qtbot.wait(200)
    assert page.files.count() == 0


def test_a_refusal_is_said_out_loud(gui, qtbot, monkeypatch):
    from faraday.qt.services import vault_service
    ctx, window = gui
    said = []
    monkeypatch.setattr(vault_service, "exposed_to", lambda path: ["Users"])
    monkeypatch.setattr(vault_service, "restrict_vault", lambda path: ["Users"])
    monkeypatch.setattr(health_view, "message", lambda *args: said.append(args[1]))
    ctx.navigate("health")
    page = window.findChild(health_view.HealthPage)
    qtbot.waitUntil(lambda: page.files.count() == 1, timeout=5000)
    page.restrict.click()
    qtbot.waitUntil(lambda: bool(said), timeout=5000)
    assert page.files.count() == 1 and page.restrict.isEnabled()
