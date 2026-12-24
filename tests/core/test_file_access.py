"""Who may open the vault's files: only the owner (and, on Windows, the system and administrators)."""

import os
import re
import subprocess
import sys
import threading

import pytest

from faraday.models.credential_entry import CredentialEntry
from faraday.vault import security
from faraday.vault.manager import VaultManager
from tests.conftest import PASSWORD

windows = pytest.mark.skipif(sys.platform != "win32", reason="Windows access lists")
posix = pytest.mark.skipif(sys.platform == "win32", reason="POSIX file modes")
USERS = "S-1-5-32-545"


def open_up(path):
    """Let every account read the folder and what is made in it, as in a folder outside the user's profile."""
    if sys.platform == "win32":
        subprocess.run(["icacls", str(path), "/grant", f"*{USERS}:(OI)(CI)RX"], check=True, capture_output=True)
    else:
        os.chmod(path, 0o755)


def is_open(path, tmp_path) -> bool:
    """Asks the system's own tools, not the code under test."""
    if sys.platform != "win32":
        return bool(os.stat(path).st_mode & 0o077)
    saved = tmp_path / "acl.txt"
    subprocess.run(["icacls", str(path), "/save", str(saved)], check=True, capture_output=True)
    sddl = saved.read_text(encoding="utf-16-le")
    return bool(re.search(r";;;BU\)", sddl))


def parts(vault_path):
    """The vault, its two folders and every file in them."""
    found = [vault_path]
    for folder in (vault_path + ".backups", vault_path + ".attachments"):
        found.append(folder)
        found += [os.path.join(folder, name) for name in os.listdir(folder)]
    return found


@pytest.fixture
def shared(tmp_path):
    folder = tmp_path / "shared"
    folder.mkdir()
    open_up(folder)
    probe = folder / "probe.txt"
    probe.write_text("x")
    if sys.platform != "win32":
        os.chmod(probe, 0o644)
    assert is_open(probe, tmp_path)
    return folder


def _fill(folder, make_vault):
    vm = make_vault("shared/test.vault")
    source = folder / "a.txt"
    source.write_text("hello")
    vm.add_document(str(source))
    vm.add_entry(CredentialEntry(entry_id="login", username="alice", password="pw"))
    return vm


def test_everything_a_vault_writes_is_restricted(shared, make_vault, tmp_path, monkeypatch):
    for module in ("win32security", "win32api", "ntsecuritycon"):
        monkeypatch.setitem(sys.modules, module, None)  # nothing extra may be needed for it
    vm = _fill(shared, make_vault)
    files = parts(vm.vault_path)
    assert len(files) >= 5
    assert [f for f in files if is_open(f, tmp_path)] == []
    assert security.exposed_to(vm.vault_path) == []


def test_a_new_password_keeps_the_files_restricted(shared, make_vault, tmp_path, fast_kdf):
    vm = _fill(shared, make_vault)
    vm.change_password(PASSWORD, b"a new master password", fast_kdf)
    assert [f for f in parts(vm.vault_path) if is_open(f, tmp_path)] == []


def test_a_full_backup_is_restricted(shared, make_vault, tmp_path):
    copy = _fill(shared, make_vault).export_full_backup(str(shared))
    found = [os.path.join(folder, name) for folder, _dirs, names in os.walk(copy) for name in names]
    assert len(found) == 2
    assert [f for f in [copy, *found] if is_open(f, tmp_path)] == []


def test_files_from_before_are_found_and_fixed(shared, make_vault, tmp_path):
    vm = _fill(shared, make_vault)
    vm.lock_vault()
    for part in parts(vm.vault_path):
        if sys.platform == "win32":
            subprocess.run(["icacls", part, "/grant", f"*{USERS}:R"], check=True, capture_output=True)
        else:
            os.chmod(part, 0o755 if os.path.isdir(part) else 0o644)
    assert len(security.exposed_to(vm.vault_path)) == 1
    assert security.restrict_vault(vm.vault_path) == []
    assert security.exposed_to(vm.vault_path) == []
    assert [f for f in parts(vm.vault_path) if is_open(f, tmp_path)] == []
    again = VaultManager(vm.vault_path, PASSWORD, auto_lock_seconds=None)
    again.unlock_vault()
    assert again.read_document(again.list_entries("document")[0].entry_id) == b"hello"
    again.lock_vault()


def test_the_next_save_fixes_an_older_vault(shared, make_vault, tmp_path):
    """A vault from before 4.1.1 needs no extra step."""
    vm = _fill(shared, make_vault)
    for folder in (vm.vault_path + ".backups", vm.vault_path + ".attachments"):
        if sys.platform == "win32":  # back to what the folder above gives, for the files too
            subprocess.run(["icacls", folder, "/reset", "/T"], check=True, capture_output=True)
        else:
            os.chmod(folder, 0o755)
    if sys.platform == "win32":
        subprocess.run(["icacls", vm.vault_path, "/reset"], check=True, capture_output=True)
    assert security.exposed_to(vm.vault_path)
    vm.save_vault()
    assert security.exposed_to(vm.vault_path) == []
    assert [f for f in parts(vm.vault_path) if is_open(f, tmp_path)] == []


def test_opening_a_vault_changes_no_access(shared, make_vault):
    vm = _fill(shared, make_vault)
    vm.lock_vault()
    open_up(vm.vault_path + ".attachments")
    before = security.exposed_to(vm.vault_path)
    assert before
    again = VaultManager(vm.vault_path, PASSWORD, auto_lock_seconds=None)
    again.unlock_vault()
    again.lock_vault()
    assert security.exposed_to(vm.vault_path) == before


@pytest.mark.parametrize("error", [OSError("no"), AttributeError("no")])
def test_a_save_never_fails_over_access(make_vault, monkeypatch, error):
    vm = make_vault()

    def refuse(*args, **kwargs):
        raise error
    monkeypatch.setattr(security, "_restrict", refuse)
    monkeypatch.setattr(security, "_others", refuse)
    vm.add_entry(CredentialEntry(entry_id="login", username="alice", password="pw"))
    vm.lock_vault()
    again = VaultManager(vm.vault_path, PASSWORD, auto_lock_seconds=None)
    again.unlock_vault()
    assert again.get_entry("login").password == "pw"
    assert security.exposed_to(vm.vault_path) == []  # could not tell, so nothing is claimed
    again.lock_vault()


@windows
def test_a_drive_that_is_used_on_other_pcs_is_left_alone(shared, make_vault, tmp_path, monkeypatch):
    """The account named in an access list exists on this PC only, so the vault would not open anywhere else."""
    from faraday.vault import winacl
    monkeypatch.setattr(winacl, "applies", lambda path: False)
    vm = _fill(shared, make_vault)
    assert is_open(vm.vault_path, tmp_path)
    assert security.exposed_to(vm.vault_path) == []
    assert vm.get_entry("login").password == "pw"


@windows
def test_which_drives_count(tmp_path):
    from faraday.vault import winacl
    assert winacl.applies(str(tmp_path))
    assert not winacl.applies(r"\\server\share\my.vault")
    assert not winacl.applies(r"\\?\UNC\server\share\my.vault")


@windows
def test_names_are_readable(shared):
    probe = shared / "probe.txt"
    names = security.others_with_access(str(probe))
    assert names and not any(n.startswith("S-1-5-32") for n in names)


@windows
def test_a_file_without_any_access_list_is_open_to_everyone(tmp_path):
    from faraday.vault import winacl
    assert winacl.trustees("D:NO_ACCESS_CONTROL") == ["WD"]
    assert winacl.trustees("D:P") == []
    assert winacl.trustees("D:PAI(D;;FA;;;BG)(A;ID;FA;;;SY)(A;OICIIO;GA;;;CO)(XA;;FR;;;AU;(a == 1))") == ["SY", "CO", "AU"]


@windows
def test_windows_refuses_another_account(shared, make_vault):
    """Opens the files as someone who is in the Users group but is neither the owner nor an administrator."""
    vm = _fill(shared, make_vault)
    vm.lock_vault()
    files = [f for f in parts(vm.vault_path) if os.path.isfile(f)]
    probe = str(shared / "probe.txt")
    results = {}

    def attempt():
        with _someone_else():
            for path in [probe, *files]:
                try:
                    os.close(os.open(path, os.O_RDONLY | os.O_BINARY))
                    results[path] = "opened"
                except PermissionError:
                    results[path] = "refused"
    worker = threading.Thread(target=attempt)
    worker.start()
    worker.join()
    assert results.pop(probe) == "opened"  # the stand-in can read an ordinary file there
    assert set(results.values()) == {"refused"} and len(results) == len(files) >= 3


class _someone_else:
    """This thread with the user's own identity and the administrators group switched off."""

    def __enter__(self):
        import ctypes
        from ctypes import wintypes
        from faraday.vault import winacl
        advapi32, kernel32 = ctypes.WinDLL("advapi32", use_last_error=True), ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.GetCurrentProcess.restype = wintypes.HANDLE
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        advapi32.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
        advapi32.ConvertStringSidToSidW.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_void_p)]
        advapi32.CreateRestrictedToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
                                                   wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p,
                                                   ctypes.POINTER(wintypes.HANDLE)]
        advapi32.ImpersonateLoggedOnUser.argtypes = [wintypes.HANDLE]

        class SidAndAttributes(ctypes.Structure):
            _fields_ = [("sid", ctypes.c_void_p), ("attributes", wintypes.DWORD)]
        off = (SidAndAttributes * 2)()
        for i, text in enumerate((winacl.user_sid(), "S-1-5-32-544")):
            sid = ctypes.c_void_p()
            assert advapi32.ConvertStringSidToSidW(text, ctypes.byref(sid))
            off[i].sid = sid
        token, limited = wintypes.HANDLE(), wintypes.HANDLE()
        assert advapi32.OpenProcessToken(kernel32.GetCurrentProcess(), 0x000F01FF, ctypes.byref(token))
        ok = advapi32.CreateRestrictedToken(token, 1, 2, off, 0, None, 0, None, ctypes.byref(limited))
        assert ok, ctypes.WinError(ctypes.get_last_error())
        assert advapi32.ImpersonateLoggedOnUser(limited), ctypes.WinError(ctypes.get_last_error())
        self._advapi32, self._close = advapi32, lambda: [kernel32.CloseHandle(h) for h in (token, limited)]

    def __exit__(self, *exc):
        self._advapi32.RevertToSelf()
        self._close()


@posix
def test_the_folders_are_private_too(shared, make_vault):
    vm = _fill(shared, make_vault)
    assert os.stat(vm.vault_path).st_mode & 0o777 == 0o600
    assert os.stat(vm.vault_path + ".backups").st_mode & 0o777 == 0o700


@pytest.mark.parametrize("problem", ["wrong password", "damaged", "missing"])
def test_a_failed_unlock_wipes_the_typed_password(make_vault, problem):
    vm = make_vault()
    vm.lock_vault()
    if problem == "damaged":
        with open(vm.vault_path, "wb") as fh:
            fh.write(b"not a vault")
    path = vm.vault_path + ("x" if problem == "missing" else "")
    again = VaultManager(path, b"a wrong password", auto_lock_seconds=None)
    typed = again.crypto._password
    with pytest.raises(Exception):
        again.unlock_vault()
    assert typed == bytes(len(typed)) and again.crypto._password is None
