"""The diagnostic log says what the app did, never what is in the vault."""

import os
import subprocess
import sys

import pytest

from faraday.models.schema import REGISTRY
from faraday.qt.services import diagnostics
from faraday.qt.views.entries_view import EntryEditor
from tests.conftest import REPO

pytestmark = pytest.mark.qt
PRIVATE = ("Hidden Bank", "someone@example.com", "s3cret-Value!", "gui.vault", "correct horse")


@pytest.fixture
def log(isolated, monkeypatch):
    monkeypatch.setattr(sys, "excepthook", lambda *a: None)
    diagnostics.start()
    yield diagnostics.log_path
    diagnostics.stop()


def test_nothing_is_written_unless_started(gui):
    diagnostics.event("restored")
    assert not diagnostics.log_path().exists()


def test_a_session_leaves_no_private_text(log, gui, qtbot, tmp_path):
    ctx, window = gui
    spec = REGISTRY["credential"]
    editor = EntryEditor(window, ctx, spec)
    editor.open()
    for widget, text in zip(editor.inputs.values(), PRIVATE):
        if hasattr(widget, "setText"):
            widget.setText(text)
    editor._save()
    editor._save()  # past the weak password warning
    window.bring_to_front()
    ctx.service.lock("manual")
    try:
        raise ValueError(f"cannot read {tmp_path} for {PRIVATE[0]} {PRIVATE[2]}")
    except ValueError:
        sys.excepthook(*sys.exc_info())
    diagnostics.event("odd", PRIVATE[0], str(tmp_path))
    text = log().read_text("ascii")
    assert "prompt_opened EntryEditor" in text and "restored" in text and "error ValueError" in text and "odd ? ?" in text
    for private in (*PRIVATE, str(tmp_path), tmp_path.name, "\\", "/"):
        assert private not in text


def test_an_error_names_the_place_in_faraday(log, monkeypatch):
    from faraday.qt.services import actions
    try:
        actions.copy_primary(None, None, "x")
    except Exception:
        sys.excepthook(*sys.exc_info())
    assert "faraday.qt.services.actions.copy_primary:" in log().read_text("ascii")


def test_the_log_stays_small(isolated, monkeypatch):
    monkeypatch.setattr(sys, "excepthook", lambda *a: None)
    monkeypatch.setattr(diagnostics, "MAX_BYTES", 2000)
    for _ in range(3):
        diagnostics.start()
        for _ in range(100):
            diagnostics.event("restored", "PinDialog")
        diagnostics.stop()
    files = sorted(p.name for p in diagnostics.log_path().parent.glob("faraday*.log"))
    assert files == ["faraday.log", "faraday.old.log"]
    assert all((diagnostics.log_path().parent / n).stat().st_size <= 2000 for n in files)


def test_a_folder_that_cannot_be_written_does_not_stop_the_app(isolated, monkeypatch):
    monkeypatch.setattr(diagnostics, "log_path", lambda: isolated / "missing" / "faraday.log")
    diagnostics.start()
    diagnostics.event("restored")


@pytest.mark.skipif(sys.platform != "win32", reason="Windows errors")
def test_a_handled_windows_error_leaves_the_other_threads_alone(tmp_path):
    """Windows Hello raises and handles such an error each time Settings opens. Reading the busy main thread then crashed Faraday."""
    script = tmp_path / "handled.py"
    script.write_text('''
import ctypes, sys, threading
sys.frozen = True  # the crash report is only on in the installed app
from faraday.qt.services import diagnostics
diagnostics.start()
raise_error = ctypes.WinDLL("kernel32").RaiseException
raise_error.argtypes = [ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p]
def work():
    try:
        raise_error(0x80090016, 0, 0, None)
    except OSError:
        print("handled")
def waiting_main_thread(thread):
    thread.start()
    thread.join()
waiting_main_thread(threading.Thread(target=work))
diagnostics.event("ended")
''', "utf-8")
    env = {**os.environ, "PYTHONPATH": str(REPO)}
    done = subprocess.run([sys.executable, str(script)], env=env, capture_output=True, text=True, timeout=60)
    assert done.returncode == 0 and "handled" in done.stdout, done.stderr
    text = diagnostics.log_path().read_text("ascii")
    assert "ended" in text and "waiting_main_thread" not in text
