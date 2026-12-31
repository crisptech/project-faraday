"""Changing several items in one go: one save, one snapshot, all or nothing."""

import pytest

from faraday.models.opaque_entry import OpaqueEntry
from tests.core.test_organisation import fail_saves
from tests.core.test_vault_safety import _rewrite_payload, cred

NEWER = {"type": "passkey", "entry_id": "newer", "blob": b"\x00\x01", "tags": ["Work"], "favorite": True}


@pytest.fixture
def many(make_vault):
    vm = make_vault()
    vm.import_entries([cred(entry_id=f"i{n}", username=f"user{n}", password="one") for n in range(50)])
    return vm


IDS = [f"i{n}" for n in range(50)]


def _snapshots(vm):
    return {b.path for b in vm.backups.list()}


@pytest.mark.parametrize("change, check", [
    (lambda vm: vm.trash_entries(IDS), lambda e: e.is_trashed),
    (lambda vm: vm.set_favorites(IDS, True), lambda e: e.favorite is True),
    (lambda vm: vm.change_tags(IDS, add=["work"]), lambda e: e.tags == ["work"]),
])
def test_fifty_items_take_one_save_and_one_snapshot(many, reopen, change, check):
    before, stamps = _snapshots(many), {i: many.get_entry(i).modified for i in IDS}
    change(many)
    assert len(_snapshots(many) - before) == 1 and before <= _snapshots(many)
    path = many.vault_path
    many.lock_vault()
    again = reopen(path)
    assert all(check(again.get_entry(i)) for i in IDS)
    assert {i: again.get_entry(i).modified for i in IDS} == stamps  # the contents are the same


@pytest.mark.parametrize("change", [
    lambda vm: vm.trash_entries(IDS), lambda vm: vm.set_favorites(IDS, True), lambda vm: vm.change_tags(IDS, add=["work"]),
])
def test_a_failed_save_changes_none_of_them(many, monkeypatch, change):
    fail_saves(monkeypatch)
    with pytest.raises(OSError):
        change(many)
    assert not any(e.is_trashed or e.favorite or e.tags for e in map(many.get_entry, IDS))


def test_one_missing_item_stops_all_of_them(many):
    for change in (lambda ids: many.trash_entries(ids), lambda ids: many.change_tags(ids, add=["work"])):
        with pytest.raises(KeyError):
            change(["i1", "gone", "i2"])
    assert not many.get_entry("i1").is_trashed and not many.get_entry("i1").tags


def test_tags_are_the_same_whatever_their_capitals(many):
    many.set_tags("i0", ["Work", "Mail"])
    assert many.change_tags(["i0", "i1"], add=["work", "#new  one"]) == 2
    assert many.get_entry("i0").tags == ["Work", "Mail", "new one"]  # the spelling already there stays
    assert many.get_entry("i1").tags == ["work", "new one"]
    assert many.change_tags(["i0", "i1", "i2"], remove=["WORK"]) == 2
    assert many.get_entry("i0").tags == ["Mail", "new one"] and many.get_entry("i1").tags == ["new one"]


def test_nothing_to_change_does_not_save(many):
    many.change_tags(["i0"], add=["work"])
    before = _snapshots(many)
    assert many.change_tags(["i0"], add=["Work"]) == 0
    assert many.change_tags(["i0"], remove=["other"]) == 0
    many.trash_entries([])
    many.restore_entries([])
    assert _snapshots(many) == before


def test_items_deleted_together_share_their_time_and_come_back_together(many):
    many.trash_entry("i9")
    many.trash_entries(["i1", "i2", "i3"])
    times = {many.get_entry(i).deleted_at for i in ("i1", "i2", "i3")}
    assert len(times) == 1 and many.get_entry("i9").deleted_at not in times
    before = _snapshots(many)
    many.restore_entries(["i1", "i2", "i3"])
    assert [e.entry_id for e in many.list_trash()] == ["i9"] and len(_snapshots(many) - before) == 1


def test_an_unreadable_item_is_never_tagged_and_stays_as_it_is(many, reopen):
    path = many.vault_path
    _rewrite_payload(many, lambda p: p["entries"].append(dict(NEWER)))
    many.lock_vault()
    vm = reopen(path)
    for change in (lambda: vm.change_tags(["i1", "newer"], add=["x"]), lambda: vm.set_favorites(["i1", "newer"], False)):
        with pytest.raises(ValueError):
            change()
    assert not vm.get_entry("i1").tags
    vm.change_tags(IDS, add=["x"])
    vm.lock_vault()
    kept = reopen(path).get_entry("newer")
    assert isinstance(kept, OpaqueEntry) and kept.raw == NEWER
