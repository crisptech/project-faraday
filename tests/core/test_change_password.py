"""Changing the master password: every document stays readable, and an interruption at any point costs nothing."""

import os
import shutil
import tempfile

import pytest
from cryptography.exceptions import InvalidTag

from faraday import access_log
from faraday.models.credential_entry import CredentialEntry
from faraday.vault import crypto
from faraday.vault.errors import (
    AttachmentIntegrityError, VaultChangedOnDiskError, VaultPasswordNeededError, VaultReadOnlyError, WrongPasswordError,
)
from faraday.vault.fileformat import parse_vault_bytes
from faraday.vault.manager import VaultManager
from tests.conftest import PASSWORD

NEW = b"a new master password"


def _add(vm, tmp_path, name, data):
    source = tmp_path / name
    source.write_bytes(data)
    return vm.add_document(str(source)).entry_id


@pytest.fixture
def filled(make_vault, tmp_path):
    """A vault with a login, two documents and one more in the trash. Returns (manager, {entry id: bytes})."""
    vm = make_vault()
    vm.add_entry(CredentialEntry(entry_id="login", username="alice", password="pw"))
    docs = {_add(vm, tmp_path, name, data) : data for name, data in
            (("a.txt", b"first"), ("empty.bin", b""), ("trashed.txt", os.urandom(5000)))}
    vm.trash_entry(list(docs)[-1])
    return vm, docs


def _files(vm):
    return {n for n in os.listdir(vm.vault_path + ".attachments")}


def _salt(path):
    with open(path, "rb") as fh:
        return parse_vault_bytes(fh.read()).salt


def _check(vm, docs):
    assert vm.get_entry("login").password == "pw"
    assert {i: vm.read_document(i) for i in docs} == docs


def _opens(path, password, docs):
    """True if ``password`` opens the vault. Then every item must be there too."""
    vm = VaultManager(path, password, auto_lock_seconds=None, read_only=True)
    try:
        vm.unlock_vault()
    except InvalidTag:
        return False
    _check(vm, docs)
    vm.lock_vault()
    return True


# ---------------------------------------------------------------- the change itself

def test_documents_and_items_survive(filled):
    vm, docs = filled
    modified = {i: vm.get_entry(i).modified for i in docs}
    old_salt = _salt(vm.vault_path)
    result = vm.change_password(PASSWORD, NEW)
    assert result.documents == 3
    assert access_log.describe(access_log.load_events(vault_path=vm.vault_path, limit=1)[-1]) == "Master password changed"
    _check(vm, docs)
    assert {i: vm.get_entry(i).modified for i in docs} == modified
    assert _salt(vm.vault_path) != old_salt
    vm.set_favorite("login", True)  # saving still works
    vm.lock_vault()
    assert _opens(vm.vault_path, NEW, docs) and not _opens(vm.vault_path, PASSWORD, docs)


def test_the_wrong_current_password_changes_nothing(filled):
    vm, docs = filled
    before, files = open(vm.vault_path, "rb").read(), _files(vm)
    with pytest.raises(WrongPasswordError):
        vm.change_password(b"nope", NEW)
    with pytest.raises(VaultPasswordNeededError):
        vm.change_password(PASSWORD, b"")
    assert open(vm.vault_path, "rb").read() == before and _files(vm) == files


def test_key_strength_can_change_with_the_same_password(filled):
    vm, docs = filled
    vm.change_password(PASSWORD, PASSWORD, kdf_params={"time_cost": 2})
    assert vm.kdf_params["time_cost"] == 2 and vm.kdf_params["memory_cost"] == 8
    vm.lock_vault()
    assert _opens(vm.vault_path, PASSWORD, docs)


def test_a_read_only_or_changed_vault_is_refused(filled):
    vm, docs = filled
    with open(vm.vault_path, "ab") as fh:
        fh.write(b"x")
    files = _files(vm)
    with pytest.raises(VaultChangedOnDiskError):
        vm.change_password(PASSWORD, NEW)
    assert _files(vm) == files


def test_read_only_is_refused(filled, reopen):
    vm, docs = filled
    vm.lock_vault()
    with pytest.raises(VaultReadOnlyError):
        reopen(vm.vault_path, read_only=True).change_password(PASSWORD, NEW)


@pytest.mark.parametrize("damage", ["missing", "damaged"])
def test_a_bad_document_stops_it_by_name(filled, damage):
    vm, docs = filled
    entry = vm.get_entry(list(docs)[0])
    path = os.path.join(vm.vault_path + ".attachments", entry.file_reference + ".enc")
    if damage == "missing":
        os.remove(path)
    else:
        with open(path, "r+b") as fh:
            fh.seek(20)
            fh.write(b"\0\0\0")
    before, files = open(vm.vault_path, "rb").read(), _files(vm)
    with pytest.raises(AttachmentIntegrityError, match="a.txt"):
        vm.change_password(PASSWORD, NEW)
    assert open(vm.vault_path, "rb").read() == before and _files(vm) == files
    assert vm.verify_password(PASSWORD) and vm.get_entry("login").password == "pw"


def test_no_room_on_the_disk_is_noticed_first(filled, monkeypatch):
    vm, docs = filled
    files = _files(vm)
    monkeypatch.setattr(shutil, "disk_usage", lambda p: shutil._ntuple_diskusage(10, 9, 1))
    with pytest.raises(OSError, match="free space"):
        vm.change_password(PASSWORD, NEW)
    assert _files(vm) == files


def test_documents_of_items_this_version_cannot_read_are_carried_over(filled, reopen):
    vm, docs = filled
    ref = vm.get_attachment_storage().store_file(b"from the future")[0]
    extra = vm.get_attachment_storage().store_file(b"older version")[0]
    vm._entries["future"] = vm._entry_from_dict(
        {"type": "hologram", "entry_id": "future", "parts": [{"file": ref}], "note": "not-a-file"})
    vm.get_entry(list(docs)[0])._extra = {"earlier": [extra]}
    vm.save_vault()
    vm.change_password(PASSWORD, NEW, remove_snapshots=True)
    path = vm.vault_path
    vm.lock_vault()
    vm = reopen(path, password=NEW)
    raw = vm.get_entry("future").raw
    storage = vm.get_attachment_storage()
    assert raw["parts"][0]["file"] != ref and raw["note"] == "not-a-file"
    assert storage.retrieve_file(raw["parts"][0]["file"]) == b"from the future"
    assert storage.retrieve_file(vm.get_entry(list(docs)[0])._extra["earlier"][0]) == b"older version"


# ---------------------------------------------------------------- old snapshots

def test_kept_snapshots_still_open_with_the_old_password(filled, reopen):
    vm, docs = filled
    result = vm.change_password(PASSWORD, NEW)
    assert result.snapshots_removed == 0 and result.snapshots_left == len(vm.backups.list())
    newest = vm.backups.list()[0].path
    with pytest.raises(InvalidTag):
        vm.restore_backup(newest, NEW)
    vm.restore_backup(newest, PASSWORD)
    assert _opens(vm.vault_path, PASSWORD, docs)
    # and forward again
    vm = reopen(vm.vault_path)
    vm.restore_backup(vm.backups.list()[0].path, NEW)
    assert _opens(vm.vault_path, NEW, docs)


def test_removing_snapshots_leaves_nothing_for_the_old_password(filled):
    vm, docs = filled
    folder = os.path.dirname(vm.vault_path)
    for leftover in (vm.vault_path + ".abcd1234.tmp", vm.backups.list()[0].path + ".abcd1234.tmp"):
        with open(leftover, "wb") as fh:  # what a crash during a save leaves behind
            fh.write(open(vm.vault_path, "rb").read())
    old_files, count = _files(vm), len(vm.backups.list())
    result = vm.change_password(PASSWORD, NEW, remove_snapshots=True)
    assert result.snapshots_removed >= count and result.snapshots_left == 0
    assert not (_files(vm) & old_files) and len(_files(vm)) == 3
    salt = _salt(vm.vault_path)
    left = [os.path.join(d, n) for d, _, names in os.walk(folder) for n in names if ".vault" in n]
    left = [p for p in left if not p.endswith((".lock", ".enc"))]
    assert len(left) == 2 and all(_salt(p) == salt for p in left)  # the vault and one fresh snapshot
    _check(vm, docs)


def test_a_snapshot_that_cannot_be_removed_is_reported(filled, monkeypatch):
    vm, docs = filled
    stuck = vm.backups.list()[-1].path
    import faraday.vault.manager as manager
    real = manager.secure_delete_file
    monkeypatch.setattr(manager, "secure_delete_file", lambda p, *a, **k: False if p == stuck else real(p, *a, **k))
    result = vm.change_password(PASSWORD, NEW, remove_snapshots=True)
    assert result.snapshots_left == 1 and os.path.exists(stuck)
    _check(vm, docs)


def test_old_document_files_go_with_the_last_old_snapshot(filled, reopen):
    vm, docs = filled
    old_files = _files(vm)
    vm.change_password(PASSWORD, NEW)
    assert old_files < _files(vm)
    path, old_salt = vm.vault_path, _salt(vm.backups.list()[0].path)
    vm.lock_vault()
    vm = reopen(path, password=NEW, backup_keep_recent=2, backup_keep_daily=0)
    vm.set_favorite("login", True)
    assert old_files < _files(vm)  # one old snapshot is still there
    for on in (False, True, False):
        vm.set_favorite("login", on)
    assert all(_salt(b.path) != old_salt for b in vm.backups.list())
    assert not (old_files & _files(vm)) and len(_files(vm)) == 3
    vm.set_favorite("login", True)
    assert "retired_attachments" not in vm._payload_extra
    _check(vm, docs)


def test_changing_twice_keeps_every_generation_apart(filled, reopen):
    vm, docs = filled
    first = _files(vm)
    vm.change_password(PASSWORD, b"second")
    vm.change_password(b"second", NEW)
    assert len(_files(vm)) == 9
    by_password = {PASSWORD: 0, b"second": 0}
    for b in vm.backups.list():
        for password in by_password:
            probe = VaultManager(b.path, password, auto_lock_seconds=None, read_only=True, backups=False)
            try:
                probe.unlock_vault()
                by_password[password] += 1
                probe.lock_vault()
            except InvalidTag:
                pass
    assert all(by_password.values())
    vm.change_password(NEW, NEW, remove_snapshots=True)
    assert len(_files(vm)) == 3 and not (_files(vm) & first)
    _check(vm, docs)


def test_deleting_a_document_for_good_also_wipes_its_old_copies(filled):
    vm, docs = filled
    vm.change_password(PASSWORD, b"second")
    vm.change_password(b"second", NEW)
    before = len(_files(vm))
    vm.delete_entry(list(docs)[0])
    assert len(_files(vm)) == before - 3


# ---------------------------------------------------------------- interruptions

class Crash(BaseException):
    """The process is gone: nothing after this point runs."""


class Faults:
    """Counts disk operations and fails the chosen one.

    ``dead``: that operation and all later ones fail, like a killed process.
    Otherwise only that one fails, like a full disk or a file held by another program.
    """

    TARGETS = ((tempfile, "mkstemp"), (os, "fsync"), (os, "rename"), (os, "replace"), (os, "link"), (os, "remove"))

    def __init__(self, monkeypatch, at=None, dead=False, after=False):
        self.at, self.dead, self.after, self.count, self.names = at, dead, after, 0, []
        for module, name in self.TARGETS:
            if hasattr(module, name):
                monkeypatch.setattr(module, name, self._wrap(getattr(module, name), name))

    def _fail(self):
        raise Crash() if self.dead else OSError(28, "No space left on device")

    def _wrap(self, real, name):
        def call(*args, **kwargs):
            n, self.count = self.count, self.count + 1
            self.names.append(name)
            if self.at is None:
                return real(*args, **kwargs)
            if self.dead and n > self.at:
                self._fail()
            if n == self.at and not self.after:
                self._fail()
            result = real(*args, **kwargs)
            if n == self.at:
                if name == "mkstemp":
                    os.close(result[0])
                self._fail()
            return result
        return call


def _template(tmp_path, make_vault):
    vm = make_vault("template.vault")
    vm.add_entry(CredentialEntry(entry_id="login", username="alice", password="pw"))
    docs = {_add(vm, tmp_path, "a.txt", b"first"): b"first", _add(vm, tmp_path, "b.txt", b"second"): b"second"}
    vm.lock_vault()
    return vm.vault_path, docs


def _copy(template, folder):
    os.makedirs(folder)
    path = os.path.join(folder, "v.vault")
    shutil.copyfile(template, path)
    shutil.copytree(template + ".attachments", path + ".attachments")
    os.makedirs(path + ".backups")
    for name in os.listdir(template + ".backups"):
        shutil.copyfile(os.path.join(template + ".backups", name),
                        os.path.join(path + ".backups", name.replace("template.", "v.", 1)))
    return path


@pytest.mark.parametrize("remove", [False, True], ids=["keep", "remove"])
@pytest.mark.parametrize("dead,after", [(True, False), (True, True), (False, False)],
                         ids=["killed-before", "killed-after", "one-error"])
def test_stopping_at_any_disk_step_leaves_exactly_one_working_password(
        tmp_path, make_vault, reopen, monkeypatch, dead, after, remove):
    monkeypatch.setattr(os, "fsync", lambda fd: None)  # still counted below; really flushing is slow and proves nothing here
    template, docs = _template(tmp_path, make_vault)

    def run(at):
        path = _copy(template, str(tmp_path / f"run{at}"))
        vm = VaultManager(path, PASSWORD, auto_lock_seconds=None)
        vm.unlock_vault()
        before = _files(vm)
        error = None
        with pytest.MonkeyPatch.context() as mp:
            faults = Faults(mp, at, dead, after)
            try:
                vm.change_password(PASSWORD, NEW, remove_snapshots=remove)
            except (Crash, OSError) as exc:
                error = exc
        if dead:
            vm._file_lock.release()  # what Windows does when a process ends
        else:  # the same app carries on
            _check(vm, docs)
            assert vm.verify_password(NEW if error is None else PASSWORD)
            if error is not None and "remove" not in faults.names[at:at + 1]:
                assert _files(vm) == before  # nothing left lying around
            vm.set_favorite("login", True)
            vm.lock_vault()
        works = [p for p in (PASSWORD, NEW) if _opens(path, p, docs)]
        assert len(works) == 1, (at, faults.names[at] if at is not None else None, works)
        if error is None:
            assert works == [NEW]
        vm = reopen(path, password=works[0])  # it is a normal vault: it saves, and can be changed again
        vm.change_password(works[0], b"third", remove_snapshots=True)
        _check(vm, docs)
        vm.lock_vault()
        return faults.count, works[0], error

    total, works, _error = run(None)
    assert works == NEW and total > 10
    # Some errors rightly stop nothing: on Linux and macOS folders are flushed too, which not every drive can do.
    outcomes = [password for _count, password, error in map(run, range(total)) if error is not None]
    assert outcomes[0] == PASSWORD and len(outcomes) > 10
    if dead:
        assert set(outcomes[outcomes.index(NEW):]) == {NEW}  # one commit point, never back
    else:
        assert set(outcomes) == {PASSWORD}  # an error that is reported changed nothing


def test_the_old_derivation_settings_are_not_the_new_key(filled):
    vm, _ = filled
    old = vm.key_for_quick_unlock()[0]
    vm.change_password(PASSWORD, PASSWORD)
    assert vm.key_for_quick_unlock()[0] != old and len(vm.key_for_quick_unlock()[0]) == crypto.ARGON2_HASH_LENGTH


# ---------------------------------------------------------------- finishing the removal of old snapshots

def _old_copies(vm, salt):
    return [b.path for b in vm.backups.list() if _salt(b.path) != salt]


def _stopped_after_the_switch(vm, monkeypatch):
    """Change the password with removal, but end the process right after the vault file was replaced."""
    with monkeypatch.context() as mp:
        def killed(self, *a):
            raise Crash()
        mp.setattr(VaultManager, "_remove_snapshots", killed)
        with pytest.raises(Crash):
            vm.change_password(PASSWORD, NEW, remove_snapshots=True)
    vm._file_lock.release()


def test_an_interrupted_removal_is_finished_at_the_next_unlock(filled, reopen, monkeypatch):
    vm, docs = filled
    old_files = _files(vm)
    leftover = vm.vault_path + ".abcd1234.tmp"
    shutil.copyfile(vm.vault_path, leftover)
    _stopped_after_the_switch(vm, monkeypatch)
    vm = reopen(vm.vault_path, password=NEW)
    assert not _old_copies(vm, vm._salt) and not os.path.exists(leftover)
    assert not (_files(vm) & old_files)
    vm.set_favorite("login", True)
    vm.set_favorite("login", False)
    assert "snapshots_to_remove" not in vm._payload_extra
    _check(vm, docs)


def test_reading_only_never_removes_anything(filled, reopen, monkeypatch):
    vm, docs = filled
    _stopped_after_the_switch(vm, monkeypatch)
    count = len(vm.backups.list())
    reopen(vm.vault_path, password=NEW, read_only=True)
    assert len(vm.backups.list()) == count


def test_only_the_snapshots_that_were_to_go_are_removed(filled, reopen, monkeypatch):
    """A restored vault that still carries the note must not remove snapshots made after it."""
    vm, docs = filled
    _stopped_after_the_switch(vm, monkeypatch)
    noted = open(vm.vault_path, "rb").read()  # the vault with the note in it
    vm = reopen(vm.vault_path, password=NEW)
    vm.change_password(NEW, b"third password")
    newest = _salt(vm.vault_path)
    vm.set_favorite("login", True)
    path = vm.vault_path
    vm.lock_vault()
    with open(path, "wb") as fh:
        fh.write(noted)
    vm = reopen(path, password=NEW)
    assert newest in vm.backups.salts()
    vm.restore_backup(next(b.path for b in vm.backups.list() if _salt(b.path) == newest), b"third password")
    assert _opens(path, b"third password", docs)


def test_a_leftover_copy_that_cannot_be_removed_is_reported(filled, monkeypatch, reopen):
    import faraday.vault.manager as manager
    vm, docs = filled
    stuck = vm.vault_path + ".abcd1234.tmp"
    shutil.copyfile(vm.vault_path, stuck)
    real = manager.secure_delete_file
    with monkeypatch.context() as mp:
        mp.setattr(manager, "secure_delete_file", lambda p, *a, **k: False if p == stuck else real(p, *a, **k))
        assert vm.change_password(PASSWORD, NEW, remove_snapshots=True).snapshots_left == 1
        vm.set_favorite("login", True)
    assert os.path.exists(stuck)
    vm.lock_vault()
    reopen(vm.vault_path, password=NEW)
    assert not os.path.exists(stuck)  # tried again at the next unlock


def test_not_being_able_to_look_is_not_reported_as_none_left(filled, monkeypatch):
    from faraday.vault.backups import BackupStore
    vm, docs = filled

    def refused(self):
        raise OSError("refused")
    monkeypatch.setattr(BackupStore, "leftovers", refused)
    assert vm.change_password(PASSWORD, NEW, remove_snapshots=True).snapshots_left != 0


# ---------------------------------------------------------------- after the change

def test_saving_works_after_the_old_vault_was_put_back(filled, monkeypatch):
    vm, docs = filled
    real, wrote = vm._read_disk, []

    def one_bad_read():
        data = real()
        if wrote and wrote.pop():
            return data[:-1] + bytes([data[-1] ^ 1])
        return data
    write = vm._write_vault
    with monkeypatch.context() as mp:
        mp.setattr(vm, "_write_vault", lambda data: (write(data), wrote.append(1)))
        mp.setattr(vm, "_read_disk", one_bad_read)
        with pytest.raises(OSError, match="put back"):
            vm.change_password(PASSWORD, NEW)
    vm.set_favorite("login", True)
    _check(vm, docs)
    vm.lock_vault()
    assert _opens(vm.vault_path, PASSWORD, docs)


def test_deleting_a_document_wipes_the_oldest_copy_when_a_middle_one_is_gone(filled):
    vm, docs = filled
    entry_id = list(docs)[0]
    first = vm.get_entry(entry_id).file_reference
    vm.change_password(PASSWORD, b"second")
    middle = _salt(vm.vault_path)
    vm.set_favorite("login", True)
    vm.change_password(b"second", NEW)
    for b in vm.backups.list():
        if _salt(b.path) == middle:
            os.remove(b.path)
    vm.set_favorite("login", False)
    assert first + ".enc" in _files(vm)  # the oldest snapshots still need it
    vm.delete_entry(entry_id)
    assert first + ".enc" not in _files(vm)


def test_a_document_added_during_a_change_waits_its_turn(filled, tmp_path):
    import threading
    vm, docs = filled
    source = tmp_path / "late.txt"
    source.write_bytes(b"late")
    storage = vm.get_attachment_storage()
    real, changing = storage.store_file, []

    def store(data):
        result = real(data)
        t = threading.Thread(target=vm.change_password, args=(PASSWORD, NEW))
        changing.append(t)
        t.start()
        t.join(0.3)
        return result
    storage.store_file = store
    entry_id = vm.add_document(str(source)).entry_id
    changing[0].join(10)
    assert vm.verify_password(NEW) and vm.read_document(entry_id) == b"late"
    _check(vm, docs)


def test_locking_stops_a_change_between_documents(filled, monkeypatch, reopen):
    import threading
    import time
    from faraday.vault.errors import VaultLockedError
    vm, docs = filled
    before, read = _files(vm), []
    real = vm._read_document_file

    def slow(*args):
        read.append(1)
        if len(read) == 1:
            threading.Thread(target=vm.lock_vault).start()
            time.sleep(0.2)
        return real(*args)
    monkeypatch.setattr(vm, "_read_document_file", slow)
    with pytest.raises(VaultLockedError):
        vm.change_password(PASSWORD, NEW)
    assert len(read) == 1
    for _ in range(100):
        if vm.is_locked:
            break
        time.sleep(0.02)
    assert vm.is_locked and _files(vm) == before
    assert _opens(vm.vault_path, PASSWORD, docs) and not _opens(vm.vault_path, NEW, docs)
