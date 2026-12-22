"""Favourites, tags, trash, password history and custom fields: additive data on a version 1 vault."""

import os
from datetime import datetime, timedelta, timezone

import pytest

from faraday.models.credential_entry import CredentialEntry
from faraday.models.entry import clean_tags
from faraday.models.opaque_entry import OpaqueEntry
from faraday.models.schema import REGISTRY, entry_matches
from faraday.vault.manager import VaultManager
from tests.core.test_vault_safety import _rewrite_payload, cred

FIELDS = [{"label": "Recovery email", "value": "a@example.com", "secret": False},
          {"label": "PIN", "value": " 0412 ", "secret": True}]


def fail_saves(monkeypatch):
    monkeypatch.setattr("faraday.vault.manager.atomic_write_bytes",
                        lambda *a, **k: (_ for _ in ()).throw(OSError("disk full")))


def days_ago(n):
    return (datetime.now(timezone.utc) - timedelta(days=n)).replace(tzinfo=None).isoformat()


def backdate(vm, entry_id, n):
    vm.get_entry(entry_id).deleted_at = days_ago(n)


@pytest.fixture
def full(make_vault):
    """A login using every field added in 4.0."""
    vm = make_vault()
    vm.add_entry(cred(entry_id="x", username="alice", password="one", totp_secret="JBSWY3DPEHPK3PXP"))
    spec = REGISTRY["credential"]
    existing = vm.get_entry("x")
    vm.update_entry(spec.build(dict(spec.values(existing), password="two", tags=["Work", "#Mail"],
                                    custom_fields=FIELDS), existing=existing))
    vm.set_favorite("x", True)
    return vm


# ---------------------------------------------------------------- storage

def test_entries_without_new_fields_serialize_like_3_0():
    data = VaultManager._entry_to_dict(cred(entry_id="x"))
    assert set(data) == {"type", "entry_id", "username", "password", "site_note", "created", "modified"}


def test_every_new_field_round_trips(full, reopen):
    path = full.vault_path
    full.lock_vault()
    e = reopen(path).get_entry("x")
    assert e.favorite is True and e.tags == ["Work", "Mail"] and e.custom_fields == FIELDS
    assert e.totp_secret == "JBSWY3DPEHPK3PXP" and e.password == "two"
    assert [h["password"] for h in e.password_history] == ["one"] and e.password_changed
    assert e._extra == {}


def test_form_edit_keeps_every_new_field(full, reopen):
    spec = REGISTRY["credential"]
    e = full.get_entry("x")
    before = VaultManager._entry_to_dict(e)
    full.update_entry(spec.build(dict(spec.values(e), notes="hello"), existing=e))
    after = VaultManager._entry_to_dict(full.get_entry("x"))
    assert after.pop("notes") == "hello"
    assert after.pop("modified") >= before.pop("modified")
    assert after == before


def test_replacing_an_entry_object_keeps_organisation(full):
    full.update_entry(cred(entry_id="x", password="two"))
    e = full.get_entry("x")
    assert e.favorite and e.tags == ["Work", "Mail"] and e.custom_fields == FIELDS and e.password_history


def test_fields_can_be_cleared(full, reopen):
    full.set_favorite("x", False)
    full.set_tags("x", [])
    full.clear_password_history("x")
    path = full.vault_path
    full.lock_vault()
    data = VaultManager._entry_to_dict(reopen(path).get_entry("x"))
    assert not {"favorite", "tags", "password_history"} & set(data)


def test_malformed_optional_values_are_kept_not_dropped(make_vault, reopen):
    vm = make_vault()
    vm.add_entry(cred(entry_id="x"))
    path = vm.vault_path
    odd = {"favorite": "yes", "tags": {"a": 1}, "deleted_at": 5, "custom_fields": ["?"], "password_history": 1}
    _rewrite_payload(vm, lambda p: p["entries"][0].update(odd))
    vm.lock_vault()
    vm = reopen(path)
    assert [e.entry_id for e in vm.list_entries()] == ["x"]
    vm.update_entry(cred(entry_id="x", password="new"))
    data = VaultManager._entry_to_dict(vm.get_entry("x"))
    assert {k: data[k] for k in odd if k != "password_history"} == \
        {k: v for k, v in odd.items() if k != "password_history"}


def test_unknown_payload_keys_survive_a_save(make_vault, reopen):
    vm = make_vault()
    path = vm.vault_path
    _rewrite_payload(vm, lambda p: p.update(folders=[{"id": 1}]))
    vm.lock_vault()
    vm = reopen(path)
    vm.add_entry(cred())
    seen = {}
    _rewrite_payload(vm, seen.update)
    assert seen["folders"] == [{"id": 1}] and len(seen["entries"]) == 1


def test_clean_tags():
    assert clean_tags([" #Work ", "work", "", "Two  words", "#"]) == ["Work", "Two words"]
    assert clean_tags("a, b,, #c") == ["a", "b", "c"]


# ---------------------------------------------------------------- secrets are stored exactly as typed

def test_edit_does_not_alter_a_password_with_spaces(make_vault):
    vm = make_vault()
    vm.add_entry(cred(entry_id="x", password=" spaced pw "))
    spec = REGISTRY["credential"]
    e = vm.get_entry("x")
    vm.update_entry(spec.build(dict(spec.values(e), notes="n"), existing=e))
    assert vm.get_entry("x").password == " spaced pw "
    assert not vm.get_entry("x").password_history


# ---------------------------------------------------------------- password history

def test_history_records_only_real_changes_and_is_capped(make_vault):
    vm = make_vault()
    vm.add_entry(cred(entry_id="x", password="p0"))
    vm.update_entry(cred(entry_id="x", password="p0", site_note="renamed"))
    assert not vm.get_entry("x").password_history
    for i in range(1, 14):
        vm.update_entry(cred(entry_id="x", password=f"p{i}"))
    history = vm.get_entry("x").password_history
    assert [h["password"] for h in history] == [f"p{i}" for i in range(12, 2, -1)]
    assert all(datetime.fromisoformat(h["changed"]) for h in history)


def test_password_age_survives_other_edits(make_vault):
    vm = make_vault()
    vm.add_entry(cred(entry_id="x"))
    vm.get_entry("x").modified = datetime(2020, 1, 1)
    vm.update_entry(cred(entry_id="x", site_note="renamed"))
    assert vm.get_entry("x").password_changed == "2020-01-01T00:00:00"


# ---------------------------------------------------------------- favourites and tags

def test_flags_do_not_change_modified(full):
    before = full.get_entry("x").modified
    full.set_favorite("x", False)
    full.set_tags("x", ["home"])
    full.trash_entry("x")
    full.restore_entry("x")
    assert full.get_entry("x").modified == before


def test_failed_save_rolls_back_flags(full, monkeypatch):
    fail_saves(monkeypatch)
    for change in (lambda: full.set_favorite("x", False), lambda: full.set_tags("x", ["z"]),
                   lambda: full.trash_entry("x"), lambda: full.clear_password_history("x"),
                   lambda: full.update_entry(cred(entry_id="x", password="three"))):
        with pytest.raises(OSError):
            change()
    e = full.get_entry("x")
    assert e.favorite and e.tags == ["Work", "Mail"] and not e.deleted_at
    assert e.password == "two" and len(e.password_history) == 1


def test_tags_and_plain_custom_fields_are_searchable_but_secret_ones_are_not(full):
    e = full.get_entry("x")
    assert entry_matches(e, "mail") and entry_matches(e, "a@example") and entry_matches(e, "pin")
    assert not entry_matches(e, "0412") and not entry_matches(e, "one") and not entry_matches(e, "JBSW")


# ---------------------------------------------------------------- trash

def test_trash_hides_everywhere_and_restores(full, reopen):
    full.trash_entry("x")
    assert full.list_entries() == [] and full.search("alice") == []
    assert [e.entry_id for e in full.list_trash()] == ["x"]
    path = full.vault_path
    full.lock_vault()
    vm = reopen(path)
    assert vm.list_entries() == [] and vm.get_entry("x").password == "two"
    vm.restore_entry("x")
    assert [e.entry_id for e in vm.list_entries()] == ["x"] and vm.list_trash() == []
    with pytest.raises(KeyError):
        vm.trash_entry("missing")


def test_opening_a_vault_never_purges(make_vault, reopen):
    vm = make_vault()
    vm.add_entry(cred(entry_id="old"))
    vm.trash_entry("old")
    backdate(vm, "old", 90)
    vm.save_vault()
    path = vm.vault_path
    vm.lock_vault()
    before = open(path, "rb").read()
    vm = reopen(path)
    assert [e.entry_id for e in vm.list_trash()] == ["old"]
    assert open(path, "rb").read() == before


def test_expired_trash_goes_with_the_next_change(make_vault):
    vm = make_vault()
    for i in ("old", "new", "live"):
        vm.add_entry(cred(entry_id=i))
    vm.trash_entry("old")
    vm.trash_entry("new")
    backdate(vm, "old", 31)
    backdate(vm, "new", 29)
    vm.set_favorite("live", True)
    assert [e.entry_id for e in vm.list_trash()] == ["new"]


def test_restoring_an_expired_item_keeps_it(make_vault):
    vm = make_vault()
    vm.add_entry(cred(entry_id="old"))
    vm.trash_entry("old")
    backdate(vm, "old", 400)
    vm.restore_entry("old")
    assert [e.entry_id for e in vm.list_entries()] == ["old"]


def test_trash_expiry_can_be_turned_off(make_vault):
    vm = make_vault(trash_days=None)
    vm.add_entry(cred(entry_id="old"))
    vm.trash_entry("old")
    backdate(vm, "old", 4000)
    vm.add_entry(cred(entry_id="b"))
    assert len(vm.list_trash()) == 1


def _document(vm, tmp_path, name="a.txt"):
    src = tmp_path / name
    src.write_text("hello")
    return vm.add_document(str(src))


def test_trashed_document_keeps_its_file_until_purged(make_vault, tmp_path):
    vm = make_vault()
    doc = _document(vm, tmp_path)
    vm.trash_entry(doc.entry_id)
    assert vm.read_document(doc.entry_id) == b"hello"
    assert vm.empty_trash() == 1
    assert os.listdir(vm.vault_path + ".attachments") == [] and vm.list_trash() == []


def test_purge_wipes_files_only_after_a_successful_save(make_vault, tmp_path, monkeypatch):
    vm = make_vault()
    doc = _document(vm, tmp_path)
    vm.trash_entry(doc.entry_id)
    backdate(vm, doc.entry_id, 99)
    with monkeypatch.context() as m:
        fail_saves(m)
        with pytest.raises(OSError):
            vm.empty_trash()
        with pytest.raises(OSError):
            vm.add_entry(cred(entry_id="n"))
    assert vm.read_document(doc.entry_id) == b"hello"
    vm.add_entry(cred(entry_id="n"))
    assert os.listdir(vm.vault_path + ".attachments") == []


def test_unreadable_items_can_be_trashed_but_never_expire(make_vault, reopen):
    vm = make_vault()
    path = vm.vault_path
    raw = {"type": "passkey", "entry_id": "p", "rp": "example.com"}
    _rewrite_payload(vm, lambda p: p["entries"].append(dict(raw)))
    vm.lock_vault()
    vm = reopen(path)
    vm.trash_entry("p")
    assert vm.list_entries(include_opaque=True) == []
    vm.get_entry("p").raw["deleted_at"] = days_ago(500)
    vm.add_entry(cred(entry_id="n"))
    [kept] = vm.list_trash()
    assert isinstance(kept, OpaqueEntry)
    vm.restore_entry("p")
    assert vm.get_entry("p").to_dict() == raw


def test_import_restarts_the_trash_clock(make_vault):
    src = make_vault("src.vault")
    src.add_entry(cred(entry_id="t"))
    src.trash_entry("t")
    backdate(src, "t", 300)
    records, files = src.export_records()
    dest = make_vault("dest.vault")
    dest.import_entries([dest._entry_from_dict(r) for r in records], files)
    dest.add_entry(cred(entry_id="n"))
    assert [e.entry_id for e in dest.list_trash()] == ["t"]
