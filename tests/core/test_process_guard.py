"""What Faraday keeps in memory, and who may read it."""

import ctypes
import subprocess
import sys
import threading

import pytest

from faraday import process_guard
from faraday.vault.errors import VaultLockedError
from tests.conftest import PASSWORD, REPO

windows = pytest.mark.skipif(sys.platform != "win32", reason="Windows access rules")
READ, WRITE, OPERATE, THREAD, DUPLICATE, WRITE_DAC, READ_DAC = 0x10, 0x20, 0x8, 0x2, 0x40, 0x40000, 0x20000
TERMINATE, LIMITED, SYNCHRONIZE = 0x1, 0x1000, 0x100000


def test_the_password_is_gone_once_the_vault_is_open(make_vault, reopen):
    vm = make_vault()
    path = vm.vault_path
    assert vm.crypto._password is None
    vm.lock_vault()
    vm = reopen(path)
    assert vm.crypto._password is None and vm.verify_password(PASSWORD)
    vm.change_password(PASSWORD, b"another password")
    assert vm.crypto._password is None and vm.verify_password(b"another password")


def test_locking_overwrites_the_key_itself(make_vault):
    vm = make_vault()
    key, storage = vm.master_key, vm.get_attachment_storage()
    assert any(key) and storage.master_key is key  # one copy, not two
    vm.lock_vault()
    assert not any(key) and len(key) == 32
    with pytest.raises(VaultLockedError):
        storage.store_file(b"never encrypted with a key of zeros")


def test_changing_the_password_overwrites_the_old_key(make_vault):
    vm = make_vault()
    old = vm.master_key
    vm.change_password(PASSWORD, b"another password")
    assert not any(old) and any(vm.master_key)


def test_locking_waits_for_a_document_being_stored(make_vault, reopen, tmp_path):
    vm = make_vault()
    source = tmp_path / "a.txt"
    source.write_bytes(b"x")
    storage = vm.get_attachment_storage()
    inside, go, real = threading.Event(), threading.Event(), storage.encrypt_file

    def slow(*args):
        inside.set()
        go.wait(5)
        return real(*args)
    storage.encrypt_file = slow
    adding = threading.Thread(target=vm.add_document, args=(str(source),))
    adding.start()
    assert inside.wait(5)
    locking = threading.Thread(target=vm.lock_vault)
    locking.start()
    locking.join(0.2)
    assert locking.is_alive() and any(storage.master_key)
    go.set()
    adding.join(5)
    locking.join(5)
    assert vm.is_locked
    vm = reopen(vm.vault_path)
    assert [vm.read_document(e.entry_id) for e in vm.list_entries("document")] == [b"x"]


def test_a_vault_with_an_empty_password_still_opens(make_vault, reopen):
    vm = make_vault(password=b"")  # "faraday init" has always allowed it
    vm.lock_vault()
    assert not reopen(vm.vault_path, password=b"").is_locked


CHILD = """
import os, sys
sys.path.insert(0, sys.argv[1])
from faraday import process_guard
print(os.getpid(), process_guard.protect() if sys.argv[2] == "1" else None, flush=True)
sys.stdin.readline()
"""


def _rights(pid):
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.OpenProcess.restype = ctypes.c_void_p
    k.CloseHandle.argtypes = [ctypes.c_void_p]
    got = {}
    for name, right in (("read", READ), ("write", WRITE), ("operate", OPERATE), ("thread", THREAD),
                        ("duplicate", DUPLICATE), ("write_dac", WRITE_DAC), ("read_dac", READ_DAC),
                        ("terminate", TERMINATE), ("limited", LIMITED), ("synchronize", SYNCHRONIZE)):
        handle = k.OpenProcess(right, False, pid)
        got[name] = bool(handle)
        if handle:
            k.CloseHandle(handle)
    return got


@pytest.fixture
def ordinary_program():
    """Switches off this process's right to debug any program. Only an administrator has it (GitHub's test
    machines run as one), and protect() does not claim to stop those."""
    class Privileges(ctypes.Structure):
        _fields_ = [("count", ctypes.c_uint32), ("luid", ctypes.c_uint32 * 2), ("attributes", ctypes.c_uint32)]
    advapi32, kernel32 = ctypes.WinDLL("advapi32"), ctypes.WinDLL("kernel32")
    kernel32.GetCurrentProcess.restype = ctypes.c_void_p
    kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    advapi32.OpenProcessToken.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.POINTER(ctypes.c_void_p)]
    advapi32.AdjustTokenPrivileges.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32,
                                               ctypes.c_void_p, ctypes.c_void_p]
    token, wanted, before, size = ctypes.c_void_p(), Privileges(1), Privileges(), ctypes.c_uint32()
    assert advapi32.OpenProcessToken(kernel32.GetCurrentProcess(), 0x28, ctypes.byref(token))
    assert advapi32.LookupPrivilegeValueW(None, "SeDebugPrivilege", ctypes.byref(wanted.luid))
    try:
        assert advapi32.AdjustTokenPrivileges(token, False, ctypes.byref(wanted), ctypes.sizeof(before),
                                              ctypes.byref(before), ctypes.byref(size))
        yield
        if before.count:
            advapi32.AdjustTokenPrivileges(token, False, ctypes.byref(before), 0, None, None)
    finally:
        kernel32.CloseHandle(token)


@windows
@pytest.mark.parametrize("guarded", [False, True])
def test_another_program_cannot_read_the_memory(ordinary_program, guarded):
    child = subprocess.Popen([sys.executable, "-c", CHILD, str(REPO), "1" if guarded else "0"],
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    try:
        pid, result = child.stdout.readline().split()  # in a virtual environment child.pid is only a starter
        assert result == ("True" if guarded else "None")
        rights = _rights(int(pid))
    finally:
        child.communicate("\n", timeout=10)
    allowed = {"terminate", "limited", "synchronize"}  # enough to see it, wait for it and end it
    assert {n for n, ok in rights.items() if ok} == (allowed if guarded else set(rights))


@windows
def test_it_never_stops_faraday_from_starting(monkeypatch):
    def broken():
        raise OSError("refused")
    monkeypatch.setattr(process_guard, "_restrict_access", broken)
    monkeypatch.setattr(process_guard, "_no_heap_in_crash_reports", broken)
    assert process_guard.protect() is False


def test_setup_notices_both_programs():
    """Setup cannot close a protected program, so it has to see that one is running."""
    from faraday.qt.app import APP_ID
    assert f"AppMutex={APP_ID}\n" in (REPO / "packaging" / "faraday.iss").read_text(encoding="utf-8")
    assert f'CreateMutexW(None, False, "{APP_ID}")' in (REPO / "packaging" / "launch_cli.py").read_text(encoding="utf-8")


def test_the_packaged_programs_turn_it_on_first():
    for name in ("launch_faraday.py", "launch_cli.py"):
        lines = [x.strip() for x in (REPO / "packaging" / name).read_text(encoding="utf-8").splitlines()]
        call = next(i for i, x in enumerate(lines) if "process_guard.protect()" in x)
        assert not [x for x in lines[:call] if x.startswith("from faraday.") or "import main" in x]
