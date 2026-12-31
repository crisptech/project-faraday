"""
Shared test setup.

Every test runs in its own temp folder with app data and the default vault
folder redirected there, and with a guard that fails the test outright if
anything tries to open, list, replace or delete a file under the repo's real
``vaults/`` folder, the default ``Documents/Faraday`` folder or the folder with the
user's own settings and access log, including through ``pathlib``.
"""

import builtins
import hashlib
import io
import os
import pathlib
import shutil
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent


def _real_dirs():
    """The repo's old vaults/ folder, the real default folder (Documents/Faraday) and the real settings folder."""
    from faraday.paths import documents_dir
    settings = os.environ.get("LOCALAPPDATA") if os.name == "nt" else os.environ.get("XDG_CONFIG_HOME")
    settings = Path(settings or Path.home() / ("AppData/Local" if os.name == "nt" else ".config")) / "FaradayVault"
    return [os.path.normcase(os.path.realpath(str(p))) for p in (REPO / "vaults", documents_dir() / "Faraday", settings)]


REAL_DIRS = _real_dirs()
FIXTURES = Path(__file__).resolve().parent / "fixtures"
FAST_KDF = {"time_cost": 1, "memory_cost": 8, "parallelism": 1}
PASSWORD = b"correct horse battery staple"


class NoHello:
    """A PC without Windows Hello."""

    def available(self):
        return False

    def sign(self, challenge, create=False):
        raise AssertionError("Test tried to use the real Windows Hello")


class FakeHello:
    """Signs like Windows Hello does: the same answer for the same challenge, until it is reset."""

    def __init__(self, secret=b"device key"):
        self.secret, self.asked, self.error = secret, 0, None

    def available(self):
        return True

    def sign(self, challenge, create=False):
        self.asked += 1
        if self.error:
            raise self.error
        return hashlib.sha512(self.secret + challenge).digest() * 4


@pytest.fixture
def hello(monkeypatch):
    from faraday import quick_unlock
    fake = FakeHello()
    monkeypatch.setattr(quick_unlock, "provider", fake)
    return fake


def _is_real_path(path) -> bool:
    try:
        resolved = os.path.normcase(os.path.realpath(os.fspath(path)))
    except (TypeError, ValueError):
        return False
    return any(resolved == d or resolved.startswith(d + os.sep) for d in REAL_DIRS)


def _guarded(fn, name):
    def wrapper(*args, **kwargs):
        for arg in args[:2]:
            if isinstance(arg, (str, bytes, os.PathLike)) and _is_real_path(arg):
                raise AssertionError(f"Test tried to {name} a real folder of the user: {arg}")
        return fn(*args, **kwargs)
    return wrapper


@pytest.fixture(autouse=True)
def isolated(tmp_path):
    # Its own patches: a test that calls monkeypatch.undo() must not end up in the user's real folders.
    with pytest.MonkeyPatch.context() as patches:
        _isolate(tmp_path, patches)
        yield tmp_path


def _isolate(tmp_path, monkeypatch):
    appdata = tmp_path / "appdata"
    vaults = tmp_path / "vaults"
    appdata.mkdir()
    monkeypatch.setenv("FARADAY_APPDATA", str(appdata))
    monkeypatch.setenv("FARADAY_VAULTS_DIR", str(vaults))
    monkeypatch.setenv("LOCALAPPDATA", str(appdata))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(appdata))
    monkeypatch.chdir(tmp_path)
    from faraday import breach, quick_unlock
    monkeypatch.setattr(breach, "SMALLEST", 0, raising=False)  # test lists are tiny
    monkeypatch.setattr(quick_unlock, "provider", NoHello())  # tests never open a Windows prompt
    guarded_open = _guarded(builtins.open, "open")
    monkeypatch.setattr(builtins, "open", guarded_open)
    monkeypatch.setattr(io, "open", guarded_open)  # what pathlib uses
    for name in ("open", "replace", "rename", "remove", "unlink", "link", "listdir", "scandir", "mkdir", "rmdir"):
        monkeypatch.setattr(os, name, _guarded(getattr(os, name), name))
    accessor = getattr(pathlib, "_NormalAccessor", None)  # Python 3.10: pathlib keeps its own references
    for name in ("open", "replace", "rename", "unlink", "link", "listdir", "scandir", "mkdir", "rmdir") if accessor else ():
        monkeypatch.setattr(accessor, name, staticmethod(_guarded(getattr(accessor, name), name)))
    for name in ("copy", "copy2", "copyfile", "move", "rmtree"):
        monkeypatch.setattr(shutil, name, _guarded(getattr(shutil, name), name))


@pytest.fixture
def fast_kdf(monkeypatch):
    """Allow tiny Argon2 parameters so tests run in milliseconds."""
    import faraday.vault.crypto as crypto
    monkeypatch.setattr(crypto, "validate_argon2_params", lambda *a, **k: True)
    return dict(FAST_KDF)


@pytest.fixture
def make_vault(tmp_path, fast_kdf):
    """Create an unlocked vault in the temp folder. Call with a name; returns the manager."""
    from faraday.vault.manager import VaultManager
    created = []

    def factory(name="test.vault", password=PASSWORD, **kwargs):
        kwargs.setdefault("auto_lock_seconds", None)
        vm = VaultManager(str(tmp_path / name), password, **kwargs)
        vm.create_vault(kdf_params=fast_kdf)
        created.append(vm)
        return vm

    yield factory
    for vm in created:
        if not vm.is_locked:
            vm.lock_vault()


@pytest.fixture
def reopen(fast_kdf):
    """Open an existing vault path with a fresh manager."""
    from faraday.vault.manager import VaultManager
    opened = []

    def opener(path, password=PASSWORD, **kwargs):
        kwargs.setdefault("auto_lock_seconds", None)
        vm = VaultManager(str(path), password, **kwargs)
        vm.unlock_vault()
        opened.append(vm)
        return vm

    yield opener
    for vm in opened:
        if not vm.is_locked:
            vm.lock_vault()
