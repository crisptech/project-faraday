"""Leftover encrypted documents: found only when nothing can need them, removed only when agreed to."""

import os

import pytest

from faraday.vault.errors import VaultChangedOnDiskError, VaultReadOnlyError
from tests.conftest import PASSWORD
from tests.core.test_change_password import NEW, _add, _files, filled  # noqa: F401


def _leave(vm, data=b"left behind"):
    """An encrypted file that nothing refers to, as an interrupted password change leaves it."""
    return vm.get_attachment_storage().store_file(data)[0]


def test_only_real_leftovers_are_found_and_removed(filled, reopen):
    vm, docs = filled
    assert vm.unused_documents() == {}  # one of the documents is in the trash
    needed = _files(vm)
    left = {_leave(vm), _leave(vm)}
    stranger = os.path.join(vm.vault_path + ".attachments", "notes.txt")
    open(stranger, "w").close()
    found = vm.unused_documents()
    assert set(found) == left and all(size == 11 + 12 + 16 for size in found.values())
    assert vm.remove_unused_documents(found) == 2
    assert _files(vm) == needed | {"notes.txt"} and vm.unused_documents() == {}
    assert {i: vm.read_document(i) for i in docs} == docs


def test_files_a_newer_version_uses_are_needed(filled):
    vm, docs = filled
    nested, on_item, beside, as_key = (_leave(vm) for _ in range(4))
    vm._entries["future"] = vm._entry_from_dict({"type": "hologram", "entry_id": "future", "parts": [{"file": nested}]})
    vm.get_entry(list(docs)[0])._extra = {"earlier": [on_item]}
    vm._payload_extra.update(more={"where": f"file:{beside}"}, index={as_key: 1})
    vm.save_vault()
    assert vm.unused_documents() == {}


def test_a_file_only_a_snapshot_needs_is_kept(filled, tmp_path):
    vm, docs = filled
    entry = _add(vm, tmp_path, "gone.txt", b"gone")
    ref = vm.get_entry(entry).file_reference
    vm.add_entry(type(vm.get_entry("login"))(entry_id="later", username="b", password="c"))
    content = vm.get_attachment_storage().retrieve_file(ref)
    vm.delete_entry(entry)
    with open(vm.get_attachment_storage().path(ref), "wb") as fh:  # as if it had not been wiped
        fh.write(b"\0" * 12 + content)
    assert vm.unused_documents() == {}
    for b in vm.backups.list():
        os.remove(b.path)
    assert set(vm.unused_documents()) == {ref}


@pytest.mark.parametrize("trouble", ["earlier key", "damaged", "not a vault"])
def test_a_snapshot_that_cannot_be_read_stops_the_search(filled, trouble):
    vm, _docs = filled
    ref = _leave(vm)
    if trouble == "earlier key":
        vm.change_password(PASSWORD, NEW)
    else:
        path = vm.backups.list()[-1].path
        with open(path, "rb") as fh:
            data = fh.read()
        with open(path, "wb") as fh:
            fh.write(data[:-1] + bytes([data[-1] ^ 1]) if trouble == "damaged" else b"??")
    assert vm.unused_documents() == {}
    assert vm.remove_unused_documents([ref]) == 0 and f"{ref}.enc" in _files(vm)


def test_an_interrupted_password_change_can_be_tidied_up(filled, monkeypatch, reopen):
    vm, docs = filled
    path, before = vm.vault_path, _files(vm)

    class Killed(BaseException):
        pass

    from faraday.vault.attachments import AttachmentStorage
    monkeypatch.setattr(vm, "_write_vault", lambda _data: (_ for _ in ()).throw(Killed()))
    monkeypatch.setattr(AttachmentStorage, "discard_file", lambda *_a: (_ for _ in ()).throw(OSError()))
    with pytest.raises(Killed):
        vm.change_password(PASSWORD, NEW)
    monkeypatch.undo()
    from faraday.vault import crypto
    monkeypatch.setattr(crypto, "validate_argon2_params", lambda *a, **k: True)
    vm.lock_vault()
    vm = reopen(path)
    found = vm.unused_documents()
    assert len(found) == len(docs) and not {f"{r}.enc" for r in found} & before
    assert vm.remove_unused_documents(found) == len(docs) and _files(vm) == before
    assert {i: vm.read_document(i) for i in docs} == docs


def test_only_what_was_agreed_to_goes_and_only_if_still_unused(filled, tmp_path):
    vm, docs = filled
    first, later = _leave(vm), _leave(vm)
    used = vm.get_entry(list(docs)[0]).file_reference
    assert vm.remove_unused_documents([first, used, "..\\..\\x"]) == 1
    assert set(vm.unused_documents()) == {later} and vm.read_document(list(docs)[0]) == b"first"


def test_a_read_only_or_swapped_vault_removes_nothing(filled, reopen):
    vm, _docs = filled
    ref = _leave(vm)
    with open(vm.vault_path, "rb") as fh:
        data = fh.read()
    with open(vm.vault_path, "wb") as fh:
        fh.write(data + b"x")
    with pytest.raises(VaultChangedOnDiskError):
        vm.remove_unused_documents([ref])
    with open(vm.vault_path, "wb") as fh:
        fh.write(data)
    path = vm.vault_path
    vm.lock_vault()
    vm = reopen(path, read_only=True)
    assert vm.unused_documents() == {}
    with pytest.raises(VaultReadOnlyError):
        vm.remove_unused_documents([ref])
