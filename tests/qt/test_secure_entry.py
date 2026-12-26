"""The master password field with the secure screen on. The screen itself is replaced: see tests/core/test_secure_desktop.py."""

import os
import subprocess
import sys
import threading

import pytest
from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtWidgets import QApplication, QPushButton

from faraday import secure_desktop as sd
from faraday.qt.services import secure_entry
from faraday.qt.widgets.dialogs import PasswordPromptDialog
from faraday.secure_desktop import CANCELLED, ENTERED, FAILED, TIMED_OUT, Answer
from faraday.settings import load_settings
from tests.qt.conftest import PASSWORD
from tests.qt.test_usability import _scale, _unnamed


@pytest.fixture
def secure(gui, monkeypatch):
    """``answers`` holds what the secure screen will say; ``asked`` what it was shown."""
    ctx, window = gui
    answers, asked = [], []

    def ask(request, cancel):
        asked.append(request)
        answer = answers.pop(0)
        return answer(cancel) if callable(answer) else answer
    monkeypatch.setattr(sd, "ask", ask)
    monkeypatch.setattr(secure_entry, "available", lambda: True)
    ctx.settings.secure_entry = True
    ctx.save_settings()
    return ctx, window, answers, asked


@pytest.fixture
def make_prompt(qapp):
    """The prompt itself. In the app it is a program of its own, so it catches every Esc and Close: here it has to go."""
    from faraday.qt.secure_prompt import SecurePrompt
    made = []

    def make(**request):
        made.append(SecurePrompt(request))
        return made[-1]
    yield make
    for prompt in made:
        qapp.removeEventFilter(prompt)
        for w in prompt.windows:
            w.hide()
            w.deleteLater()


def typed(text=PASSWORD):
    return Answer(ENTERED, bytearray(text.encode()))


def _locked(ctx, window, qtbot):
    ctx.service.lock("manual")
    qtbot.waitUntil(lambda: window.shell is None, timeout=5000)
    return window.unlock_view


def test_off_by_default_and_nothing_changes(gui, qtbot):
    ctx, window = gui
    assert ctx.settings.secure_entry is False
    view = _locked(ctx, window, qtbot)
    assert view.password.edit.isVisible() and view.unlock_btn.isVisible() and not view.password.open_button.isVisible()


def test_it_is_there_from_the_start_and_not_only_after_locking_once(secure, qtbot, monkeypatch):
    from faraday.qt.app import build_app
    ctx, window, _answers, asked = secure
    _locked(ctx, window, qtbot)
    monkeypatch.setattr(secure_entry, "_settings", None)  # as in a program that just started
    _app, _ctx, fresh = build_app([])
    try:
        fresh.show()
        field = fresh.unlock_view.password
        assert field.open_button.isVisible() and not field.edit.isVisible()
        assert not fresh.unlock_view.unlock_btn.isVisible()
    finally:
        fresh.tray.hide()
        fresh.hide()
        fresh.deleteLater()


def test_unlocking(secure, qtbot):
    ctx, window, answers, asked = secure
    view = _locked(ctx, window, qtbot)
    field = view.password
    assert field.open_button.isVisible() and not field.edit.isVisible() and not view.unlock_btn.isVisible()
    password, go = typed(), threading.Event()
    answers.append(lambda cancel: go.wait(8) and password)
    window.activateWindow()
    qtbot.keyClick(field.open_button, Qt.Key_Return)
    assert field.open_button.text() == "Waiting for the secure screen..." and not field.open_button.isEnabled()
    go.set()
    qtbot.waitUntil(lambda: ctx.service.is_unlocked, timeout=8000)
    assert asked[0]["title"] == "gui is locked"
    assert password.password == bytearray(len(PASSWORD)) and view.password.text() == ""  # wiped


def test_a_wrong_password_offers_the_secure_screen_again(secure, qtbot):
    ctx, window, answers, _ = secure
    view = _locked(ctx, window, qtbot)
    answers += [typed("wrong"), typed()]
    view.password.ask()
    qtbot.waitUntil(lambda: view.error.isVisible(), timeout=8000)
    assert "Wrong password" in view.error.text() and view.password.secure and view.password.open_button.isEnabled()
    view.password.ask()
    qtbot.waitUntil(lambda: ctx.service.is_unlocked, timeout=8000)


@pytest.mark.parametrize("outcome, secure_after, note", [
    (CANCELLED, True, ""), (TIMED_OUT, True, "Nothing was typed"), (FAILED, False, "could not open")])
def test_no_answer(secure, qtbot, outcome, secure_after, note):
    ctx, window, answers, _ = secure
    view = _locked(ctx, window, qtbot)
    answers.append(Answer(outcome))
    view.password.ask()
    qtbot.waitUntil(lambda: not secure_entry.asking(), timeout=5000)
    assert view.password.secure is secure_after and note in view.password.note.text()
    assert view.password.edit.isVisible() is not secure_after and view.unlock_btn.isVisible() is not secure_after
    shown = view.password.note
    assert shown.isVisible() is bool(note) and not ctx.service.is_unlocked
    qtbot.wait(30)
    if note:
        assert shown.height() >= shown.heightForWidth(shown.width())
        above = view.password.open_button if secure_after else view.password.edit
        assert shown.geometry().top() >= above.geometry().bottom()
    view.refresh()
    assert view.password.secure and not view.password.note.isVisible()  # tried again next time


def test_typing_here_instead(secure, qtbot):
    ctx, window, _, asked = secure
    view = _locked(ctx, window, qtbot)
    view.password.here.click()
    assert view.password.edit.isVisible() and view.unlock_btn.isVisible() and not asked
    view.password.setText(PASSWORD)
    view.unlock_btn.click()
    qtbot.waitUntil(lambda: ctx.service.is_unlocked, timeout=8000)


def test_confirming_an_action(secure, qtbot, monkeypatch):
    ctx, window, answers, asked = secure
    got = []

    def drive(self):
        self.show()
        assert not self.ok.isVisible() and _unnamed(self) == []
        answers.extend([typed("wrong"), typed()])
        self.edit.ask()
        qtbot.waitUntil(lambda: self.error.isVisible(), timeout=5000)
        self.edit.ask()
        qtbot.waitUntil(lambda: self.password is not None, timeout=5000)
        got.append(self.password)
        return PasswordPromptDialog.Accepted
    monkeypatch.setattr(PasswordPromptDialog, "exec", drive)
    assert ctx.guard.master_password(window, "restore this backup") == PASSWORD.encode() == got[0]
    assert asked[0]["text"] == "Enter your master password to restore this backup."


def test_locking_calls_it_off(secure, qtbot):
    ctx, window, answers, _ = secure
    dlg = PasswordPromptDialog(window, "Confirm it is you", "x", lambda pw, cb: cb(True))
    dlg.show()
    ended = []
    answers.append(lambda cancel: ended.append(cancel.wait(8)) or typed())
    dlg.edit.ask()
    qtbot.waitUntil(secure_entry.asking, timeout=2000)
    window.toggle_quick_access()
    assert window._quick is None or not window._quick.isVisible()  # one question at a time
    ctx.service.lock("idle")
    qtbot.waitUntil(lambda: ended == [True] and not secure_entry.asking(), timeout=5000)
    assert not ctx.service.is_unlocked  # and a late answer unlocks nothing


def test_quick_access_stays_open_and_unlocks(secure, qtbot):
    ctx, window, answers, _ = secure
    _locked(ctx, window, qtbot)
    window.toggle_quick_access()
    quick = window._quick
    assert quick.password.open_button.isVisible() and _unnamed(quick) == []
    go = threading.Event()
    answers.append(lambda cancel: go.wait(8) and typed())
    quick.password.ask()
    quick._left()
    assert quick._asking and quick.isVisible()  # another screen showing is not the user leaving
    go.set()
    qtbot.waitUntil(lambda: ctx.service.is_unlocked and not quick._asking, timeout=8000)
    assert quick.isVisible() and quick.edit.isVisible()
    quick.dismiss()


@pytest.mark.parametrize("answer, stays_on", [(typed(), True), (Answer(FAILED), False)])
def test_turning_it_on_proves_that_it_works(secure, qtbot, monkeypatch, answer, stays_on):
    ctx, window, answers, _ = secure
    ctx.settings.secure_entry = False
    ctx.save_settings()

    def drive(self):
        self.show()
        answers.append(Answer(answer.outcome, bytearray(answer.password) if answer.password else None))
        self.edit.ask()
        qtbot.waitUntil(lambda: not secure_entry.asking(), timeout=5000)
        if not stays_on:  # typed in the normal field instead: right, but it proves nothing
            self.edit.setText(PASSWORD)
            self._submit()
        qtbot.waitUntil(lambda: self.password is not None, timeout=5000)
        return PasswordPromptDialog.Accepted
    monkeypatch.setattr(PasswordPromptDialog, "exec", drive)
    window.navigate("settings")
    page = window.shell.current_page()
    assert page.secure_button.text() == "Turn on"
    page.secure_button.click()
    assert load_settings().secure_entry is stays_on and page.secure_button.text() == ("Turn off" if stays_on else "Turn on")


@pytest.mark.parametrize("confirmed", [True, False])
def test_turning_it_off_needs_the_master_password(secure, monkeypatch, confirmed):
    ctx, window, _, _ = secure
    monkeypatch.setattr(ctx.guard, "master_password", lambda *a, **k: b"x" if confirmed else None)
    window.navigate("settings")
    window.shell.current_page().secure_button.click()
    assert load_settings().secure_entry is not confirmed


@pytest.mark.parametrize("scale", (1.0, 1.4))
def test_the_prompt_itself(gui, qtbot, make_prompt, scale):
    from faraday.qt.secure_prompt import IDLE_SECONDS
    ctx, _ = gui
    _scale(ctx, scale)
    prompt, said = make_prompt(title="Main is locked", text="Enter your master password to open it."), []
    prompt.answered.connect(said.append)
    window = prompt.windows[0]
    window.show()
    assert _unnamed(window) == []
    qtbot.keyClick(prompt.password.edit, Qt.Key_Return)
    assert said == []  # nothing typed yet
    prompt.left = 16
    prompt._second()
    assert prompt.note.text() == "Going back in 15 seconds."
    qtbot.keyClicks(prompt.password.edit, "a")
    assert prompt.left == IDLE_SECONDS and "Esc goes back" in prompt.note.text()
    prompt.password.edit.returnPressed.emit()
    qtbot.keyClick(prompt.password.edit, Qt.Key_Escape)
    next(b for b in window.findChildren(QPushButton) if b.text() == "Cancel").click()
    window.close()
    assert said == ["password", "cancel", "cancel", "cancel"]
    prompt.left = 1
    prompt._second()
    assert said[-1] == "timeout"


# ---------------------------------------------------------------- opening fast

def test_building_the_prompt_opens_no_window_of_its_own(qapp, make_prompt):
    """A widget made visible before it is in the card opens as a window of its own for a moment."""
    shown = []

    class Watch(QObject):
        def eventFilter(self, obj, event):
            if event.type() == QEvent.Show and obj.isWidgetType() and obj.isWindow():
                shown.append(type(obj).__name__)
            return False
    watch = Watch()
    qapp.installEventFilter(watch)
    try:
        prompt = make_prompt(title="Main is locked", text="Enter your master password to open it.")
    finally:
        qapp.removeEventFilter(watch)
    assert shown == []
    assert not prompt.text.isHidden()
    assert make_prompt(title="Main is locked").text.isHidden()


def test_the_prompt_does_not_load_what_only_the_vault_needs():
    code = "import sys, faraday.qt.secure_prompt; print([m for m in ('cryptography', 'argon2', 'faraday.vault') if m in sys.modules])"
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60,
                         cwd=os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
    assert out.stdout.strip() == "[]", out.stderr
