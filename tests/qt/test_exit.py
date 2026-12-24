"""The app has to end cleanly, whatever was copied last."""

import os
import subprocess
import sys

import pytest

from tests.conftest import REPO

pytestmark = pytest.mark.qt
SESSION = """
import sys
from faraday.qt.app import build_app
app, ctx, window = build_app([])
window.show()
ctx.clipboard.copy("some text", "Copied", secret=sys.argv[1] == "secret")
window.quit()
app.processEvents()
"""


@pytest.mark.parametrize("kind", ("plain", "secret"))
def test_the_process_ends_without_a_crash_after_copying(tmp_path, kind):
    env = {**os.environ, "QT_QPA_PLATFORM": "offscreen", "PYTHONPATH": str(REPO)}  # offscreen has its own clipboard
    done = subprocess.run([sys.executable, "-c", SESSION, kind], env=env, cwd=tmp_path, capture_output=True, timeout=60)
    assert done.returncode == 0, done.stderr.decode(errors="replace")[-800:]
