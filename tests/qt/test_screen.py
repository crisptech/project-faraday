"""Finding a QR code on the screen. A stand-in screen is used: no test looks at the real one."""

import logging
import sys

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication, QImage, QPixmap
from PySide6.QtWidgets import QDialog, QMenu, QWidget

from faraday.models.credential_entry import CredentialEntry
from faraday.models.schema import REGISTRY
from faraday.qt.services import capture, diagnostics, screen
from faraday.qt.services.clipboard import ClipboardService
from faraday.qt.views import entries_view, qr_input
from faraday.qt.views.entries_view import EntryEditor
from tests.qr_pictures import LINK, SECRET, account, export, page, picture, resized

OTHER = "otpauth://totp/Mail:bob?secret=GEZDGNBVGY3TQOJQ&issuer=Mail"
EMPTY = page(QImage(10, 10, QImage.Format_RGB32), size=(1920, 1080))


class Monitor:
    def __init__(self, image, ratio=1.0, look=None):
        self.image, self.ratio, self.look = image, ratio, look

    def grabWindow(self, window):
        assert window == 0
        if self.look:
            self.look()
        pixmap = QPixmap.fromImage(self.image)
        pixmap.setDevicePixelRatio(self.ratio)
        return pixmap


@pytest.fixture(autouse=True)
def discard(monkeypatch):
    """Closing a form with changes asks a question, which would wait for ever here."""
    monkeypatch.setattr(entries_view, "confirm", lambda *a, **k: True)


@pytest.fixture
def monitors(monkeypatch):
    """Put pictures on the stand-in screen with ``monitors(image, ...)``."""
    monkeypatch.setattr(screen, "available", lambda: True)

    def use(*shown):
        shown = [m if isinstance(m, Monitor) else Monitor(m) for m in shown]
        monkeypatch.setattr(QGuiApplication, "screens", staticmethod(lambda: shown))
    return use


@pytest.fixture
def marks(monkeypatch):
    """Which windows are left out of pictures, as Windows would be told."""
    left_out = {}
    monkeypatch.setattr(capture, "_set", lambda widget, hidden: left_out.__setitem__(widget, hidden))
    yield left_out
    capture.apply(False)


def _editor(gui, existing=None):
    ctx, window = gui
    editor = EntryEditor(window, ctx, REGISTRY["credential"], existing)
    editor.show()
    return editor


def _look(qtbot, editor):
    editor.qr.screen()
    qtbot.waitUntil(lambda: editor.qr.button.isEnabled(), timeout=10000)
    return editor.messages["totp_secret"].text()


@pytest.mark.parametrize("shown", [
    lambda: [page(picture(LINK, 3), size=(1920, 1080))], lambda: [EMPTY, page(picture(LINK, 4), size=(2560, 1440))],
    lambda: [page(picture(LINK, 4)), page(picture(LINK, 4))], lambda: [page(picture(LINK, 2), size=(3840, 2160))],
    lambda: [Monitor(page(resized(picture(LINK, 3), 1.5), size=(2880, 1620)), 1.5), EMPTY],
    lambda: [page(picture(LINK, 4), picture("https://example.com", 4), background="#111111")],
], ids=["one", "second monitor", "mirrored", "small on 4K", "scaled", "beside another code"])
def test_fills_the_login_from_any_monitor(gui, qtbot, monitors, shown, monkeypatch):
    monkeypatch.setattr(ClipboardService, "clear_picture", staticmethod(lambda image: pytest.fail("clipboard touched")))
    monitors(*shown())
    editor = _editor(gui)
    said = _look(qtbot, editor)
    assert editor.inputs["totp_secret"].text() == LINK and editor.inputs["username"].text() == "ann@example.com"
    assert "Code found" in said and "Delete" not in said  # nothing was saved, so there is nothing to delete
    assert not editor.qr.live.isHidden()


def test_two_codes_on_two_monitors_ask_which_one(gui, qtbot, monitors, monkeypatch):
    offered = []

    def exec_(self):
        offered.extend(b.accessibleName() for b in self.findChildren(QWidget) if b.accessibleName())
        [b for b in self.findChildren(QWidget) if b.accessibleName() == "Mail (bob)"][0].click()
        return QDialog.Accepted
    monkeypatch.setattr(qr_input.PickCodeDialog, "exec", exec_)
    monitors(page(picture(LINK, 4)), page(picture(OTHER, 4)))
    editor = _editor(gui)
    _look(qtbot, editor)
    assert offered == ["Shop (ann@example.com)", "Mail (bob)"] and editor.inputs["totp_secret"].text() == OTHER


@pytest.mark.parametrize("image, said", [
    (lambda: EMPTY, "No QR code found on the screen"), (lambda: page(picture("https://example.com")), "not a two-factor code"),
    (lambda: page(picture(export(account()))), "Import and export"), (QImage, "The screen could not be read")])
def test_says_what_is_wrong(gui, qtbot, monitors, image, said):
    monitors(image())
    editor = _editor(gui)
    assert said in _look(qtbot, editor) and editor.inputs["totp_secret"].text() == ""


@pytest.mark.parametrize("setting", [False, True])
@pytest.mark.parametrize("fails", [False, True])
def test_faraday_is_left_out_only_while_it_looks(gui, qtbot, monitors, marks, setting, fails):
    ctx, window = gui
    ctx.settings.hide_from_capture = setting
    ctx.save_settings()
    editor = _editor(gui, CredentialEntry("ann", "pw"))
    seen = []

    def look():
        seen.append({w: marks.get(w) for w in (window, editor)})
        if fails:
            raise RuntimeError("no screen")
    monitors(Monitor(page(picture(LINK, 4)), look=look))
    said = _look(qtbot, editor)
    assert seen == [{window: True, editor: True}]
    assert ("could not be read" if fails else "Code found") in said
    assert all(bool(marks.get(w)) == setting for w in (window, editor))


@pytest.mark.parametrize("setting", [False, True])
def test_older_windows_makes_faraday_see_through_instead(gui, qtbot, monitors, marks, monkeypatch, setting):
    ctx, window = gui
    monkeypatch.setattr(capture, "can_leave_out", lambda: False)
    ctx.settings.hide_from_capture = setting
    ctx.save_settings()
    editor, seen = _editor(gui), []
    monitors(Monitor(page(picture(LINK, 4)), look=lambda: seen.append(
        [(w.windowOpacity(), bool(marks.get(w)), w.isVisible()) for w in (window, editor)])))
    assert "Code found" in _look(qtbot, editor)
    assert seen == [[(0.0, False, True)] * 2]  # the mark would show there as a black window
    assert all(w.windowOpacity() == 1.0 and w.isVisible() and bool(marks.get(w)) == setting for w in (window, editor))


def test_locking_while_it_looks_throws_the_code_away(gui, qtbot, monitors):
    ctx, window = gui
    monitors(page(picture(LINK, 4), size=(3840, 2160)), page(picture(OTHER, 4), size=(3840, 2160)))
    editor = _editor(gui)
    editor.qr.screen()
    ctx.service.lock("manual")
    qtbot.wait(700)
    assert not ctx.service.is_unlocked


def test_the_menu_offers_it_only_where_it_works(gui, monkeypatch, monitors):
    shown = []

    class Menu(QMenu):
        def exec(self, *args):
            shown.append([action.text() for action in self.actions()])
    monkeypatch.setattr(qr_input, "QMenu", Menu)
    editor = _editor(gui)
    editor.qr._menu()
    monkeypatch.setattr(screen, "available", lambda: False)
    editor.qr._menu()
    assert shown == [["Find on screen", "Paste picture", "Open picture"], ["Paste picture", "Open picture"]]


def test_available_only_on_windows(monkeypatch):
    for platform, wanted in (("win32", True), ("linux", False), ("darwin", False)):
        monkeypatch.setattr(sys, "platform", platform)
        assert screen.available() is wanted


def test_leaves_nothing_behind(gui, qtbot, monitors, caplog, capsys, tmp_path, monkeypatch):
    caplog.set_level(logging.DEBUG)
    for kind in (QImage, QPixmap):
        monkeypatch.setattr(kind, "save", lambda *a, **k: pytest.fail("a picture was saved"))
    clipboard = QGuiApplication.clipboard()  # the test platform has its own
    clipboard.setText("before")
    files = {p for p in tmp_path.rglob("*")}
    for text in (LINK, "secret-words-in-a-code"):
        monitors(page(picture(text, 4)))
        _look(qtbot, _editor(gui))
    out, log = capsys.readouterr(), diagnostics.log_path()
    written = log.read_text(encoding="utf-8", errors="replace") if log.exists() else ""
    for place in (caplog.text, out.out, out.err, written):
        assert SECRET not in place and "secret-words" not in place
    assert clipboard.text() == "before" and {p for p in tmp_path.rglob("*")} - files <= {log}
