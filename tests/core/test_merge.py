"""Finding logins saved more than once, and merging them without losing anything."""

import hashlib
from datetime import datetime

import pytest

from faraday import health
from faraday.models.credential_entry import CredentialEntry
from faraday.models.merge import MergeConflict, duplicate_groups, host, merge_logins
from faraday.models.secure_note_entry import SecureNoteEntry
from faraday.vault.manager import VaultManager
from tests.core.test_organisation import fail_saves

SEED, OTHER_SEED = "JBSWY3DPEHPK3PXP", "GEZDGNBVGY3TQOJQ"
DAY = [datetime(2026, 1, d) for d in range(1, 29)]


def login(entry_id, username="ann@example.com", password="pw", modified=DAY[0], **more):
    optional = {k: more.pop(k) for k in list(more) if k in CredentialEntry.OPTIONAL}
    e = CredentialEntry(username, password, entry_id=entry_id, created=DAY[0], modified=modified, **more)
    for k, v in optional.items():
        setattr(e, k, v)
    return e


def groups(*entries):
    return [[e.entry_id for e in g] for g in duplicate_groups(entries)]


# ---------------------------------------------------------------- finding them

@pytest.mark.parametrize("value, expected", [
    ("https://www.GitHub.com/login?x=1", "github.com"), ("github.com", "github.com"), ("http://github.com:80/", "github.com"),
    ("https://nas.local:8443", "nas.local:8443"), ("localhost:8080", "localhost:8080"), ("http://router", "router"),
    ("GitHub", ""), ("My shop. Old", ""), ("", ""), ("https://[broken", ""), ("https://x.org:notaport", ""),
])
def test_host(value, expected):
    assert host(value) == expected


def test_same_address_and_username():
    a, b = login("a", url="https://github.com/login"), login("b", "ANN@example.com ", url="www.github.com", modified=DAY[5])
    assert groups(a, b) == [["b", "a"]]  # newest first
    assert groups(a, login("c", "bob", url="github.com")) == []
    assert groups(a, SecureNoteEntry("ann@example.com", "github.com")) == []


def test_different_addresses_are_never_the_same_site():
    assert groups(login("a", url="https://a.example", site_note="Work"), login("b", url="https://b.example", site_note="Work")) == []
    assert groups(login("a", "admin", url="http://192.168.1.5:8080"), login("b", "admin", url="http://192.168.1.5:9000")) == []
    assert groups(login("a", url="https://shop.co.uk"), login("b", url="https://bank.co.uk")) == []


def test_a_login_without_an_address_goes_by_name():
    named = login("n", site_note=" github ")
    assert groups(login("a", url="https://github.com", site_note="GitHub"), named) == [["a", "n"]]
    assert groups(named, login("m", site_note="GitHub")) == [["n", "m"]]
    assert groups(login("a"), login("b")) == []  # nothing says what they are for
    two_sites = [login("a", url="https://a.example", site_note="github"), login("b", url="https://b.example", site_note="github")]
    assert groups(*two_sites, named) == []  # which one it belongs to is unknown


def test_health_suggests_but_does_not_count_them():
    r = health.check([login("a", password="v9#Lq2!mTz8pW4&k", url="x.example", totp_secret=SEED, site_note="Shop"),
                      login("b", password="Zq8!mmLp0-TrXX77", url="x.example", totp_secret=SEED, site_note="Shop too")], now=DAY[9])
    assert r.duplicates == [["a", "b"]] and r.problem_count == 0
    assert [f.detail for f in r.of("duplicate")] == ["Same site and username as Shop too", "Same site and username as Shop"]


# ---------------------------------------------------------------- merging

def words(entry_id, n):
    """A login with a different word in every field."""
    w = lambda what: f"{what}{n}word"  # noqa: E731
    return login(entry_id, password=w("password"), url=f"https://x.example/{w('url')}", notes=w("notes") + "\nline two",
                 site_note=w("name"), tags=[w("tag")], favorite=n == 3,
                 custom_fields=[{"label": w("label"), "value": w("value"), "secret": True}],
                 password_history=[{"password": w("old"), "changed": DAY[n].isoformat()}])


def test_every_word_of_every_login_survives():
    logins = [words("a", 1), words("b", 2), words("c", 3)]
    before = [repr(VaultManager._entry_to_dict(e)) for e in logins]
    merged, took = merge_logins(logins[0], logins[1:])
    stored = repr(VaultManager._entry_to_dict(merged))
    for n in (1, 2, 3):
        for what in ("password", "url", "notes", "name", "tag", "label", "value", "old"):
            assert f"{what}{n}word" in stored, (what, n)
    assert merged.password == "password1word" and merged.site_note == "name1word" and merged.favorite is True
    assert [h["password"] for h in merged.password_history] == [
        "password2word", "password3word", "old3word", "old2word", "old1word"]
    assert "the other password (in the password history)" in took
    assert [repr(VaultManager._entry_to_dict(e)) for e in logins] == before  # the originals are not touched


def test_empty_fields_are_filled():
    merged, took = merge_logins(login("a"), [login("b", url="https://x.example", site_note="Shop", totp_secret=SEED, notes="hi")])
    assert (merged.url, merged.site_note, merged.totp_secret, merged.notes) == ("https://x.example", "Shop", SEED, "hi")
    assert took == ["the two-factor code", "the name", "the website", "the notes"]


def test_equal_logins_take_nothing_over():
    a, b = (login(i, url=u, notes="same", site_note="Shop", tags=["Work"]) for i, u in (("a", "https://x.example"), ("b", "https://x.example/")))
    merged, took = merge_logins(a, [b])
    assert took == [] and merged.notes == "same" and merged.tags == ["Work"] and merged.password_history == []


def test_part_of_a_line_is_not_the_same_note():
    merged, took = merge_logins(login("a", notes="PIN 1234"), [login("b", notes="PIN 12")])
    assert merged.notes == "PIN 1234\n\nPIN 12" and took == ["the notes"]


def test_two_different_two_factor_secrets_stop_the_merge():
    with pytest.raises(MergeConflict):
        merge_logins(login("a", totp_secret=SEED), [login("b", totp_secret=OTHER_SEED)])
    with pytest.raises(MergeConflict):  # also between two that are not kept
        merge_logins(login("a"), [login("b", totp_secret=SEED), login("c", totp_secret=OTHER_SEED)])
    same = f"otpauth://totp/Shop:ann?secret={SEED.lower()}&issuer=Shop"
    assert merge_logins(login("a", totp_secret=SEED), [login("b", totp_secret=same)])[0].totp_secret == SEED
    with pytest.raises(MergeConflict):  # the same secret, but other codes
        merge_logins(login("a", totp_secret=SEED), [login("b", totp_secret=same + "&digits=8")])


# ---------------------------------------------------------------- in the vault

@pytest.fixture
def vault(make_vault):
    vm = make_vault()
    vm.import_entries([words("a", 1), words("b", 2), words("c", 3), login("else", "bob")])
    return vm


def stored(vm):
    return {k: repr(VaultManager._entry_to_dict(e)) for k, e in vm._entries.items()}


def test_merge_is_saved_and_the_others_can_be_restored(vault, reopen):
    before, path = stored(vault), vault.vault_path
    snapshots = len(vault.backups.list())
    vault.merge_entries("a", ["b", "c", "b"])
    assert len(vault.backups.list()) == snapshots + 1  # one save
    vault.lock_vault()
    vm = reopen(path)
    assert sorted(e.entry_id for e in vm.list_entries()) == ["a", "else"]
    assert sorted(e.entry_id for e in vm.list_trash()) == ["b", "c"]
    kept = vm.get_entry("a")
    assert kept.created == DAY[0] and kept.modified > DAY[0]
    assert kept.password_changed == DAY[0].isoformat()  # its own password did not change
    assert len(kept.password_history) == 5
    for entry_id in ("b", "c"):
        vm.restore_entry(entry_id)
    after = stored(vm)
    assert {k: after[k] for k in ("b", "c", "else")} == {k: before[k] for k in ("b", "c", "else")}


def test_a_failed_save_changes_nothing(vault, monkeypatch, reopen):
    before, path = stored(vault), vault.vault_path
    on_disk = hashlib.sha256(open(path, "rb").read()).digest()
    fail_saves(monkeypatch)
    with pytest.raises(OSError):
        vault.merge_entries("a", ["b"])
    assert stored(vault) == before and vault.list_trash() == []
    assert hashlib.sha256(open(path, "rb").read()).digest() == on_disk
    monkeypatch.undo()


def test_an_import_can_put_codes_into_logins_with_one_save(vault, monkeypatch, reopen):
    vault.import_entries([login("t1", "cy", site_note="Git", tags=["x"]), login("full", "di", totp_secret=SEED)])
    before, old, snapshots = stored(vault), vault.get_entry("t1").to_dict(), len(vault.backups.list())
    assert vault.import_entries([login("new", "ed")], codes={"t1": OTHER_SEED}) == 2
    after, new = stored(vault), vault.get_entry("t1").to_dict()
    assert len(vault.backups.list()) == snapshots + 1 and vault.get_entry("t1").tags == ["x"]
    assert new.pop("totp_secret") == OTHER_SEED and new.pop("modified") > old.pop("modified") and new == old
    assert {k: v for k, v in after.items() if k not in ("new", "t1")} == {k: v for k, v in before.items() if k != "t1"}

    before = stored(vault)
    for codes in ({"full": OTHER_SEED}, {"gone": SEED}, {"t1": SEED}):  # has one already, or is not there
        with pytest.raises(ValueError):
            vault.import_entries([login("late", "fi")], codes=codes)
    with monkeypatch.context() as patches:
        fail_saves(patches)
        with pytest.raises(OSError):
            vault.import_entries([login("late", "fi")], codes={"a": SEED})
    assert stored(vault) == before
    path = vault.vault_path
    vault.lock_vault()
    assert reopen(path).get_entry("t1").totp_secret == OTHER_SEED


def test_a_conflict_changes_nothing(vault):
    vault.import_entries([login("t1", "cy", totp_secret=SEED), login("t2", "cy", totp_secret=OTHER_SEED)])
    before, snapshots = stored(vault), len(vault.backups.list())
    with pytest.raises(MergeConflict):
        vault.merge_entries("t1", ["t2"])
    assert stored(vault) == before and len(vault.backups.list()) == snapshots


@pytest.mark.parametrize("kept, others", [("a", []), ("a", ["a"]), ("a", ["missing"]), ("note", ["a"]), ("a", ["gone"])])
def test_only_two_or_more_live_logins(vault, kept, others):
    vault.add_entry(SecureNoteEntry("T", "x", entry_id="note"))
    vault.add_entry(login("gone"))
    vault.trash_entry("gone")
    before = stored(vault)
    with pytest.raises(ValueError):
        vault.merge_entries(kept, others)
    assert stored(vault) == before


def test_fields_from_a_newer_version_are_kept(vault):
    vault.get_entry("b")._extra = {"future": "beta", "both": "theirs"}
    vault.get_entry("a")._extra = {"both": "mine"}
    vault.merge_entries("a", ["b"])
    assert vault.get_entry("a")._extra == {"both": "mine", "future": "beta"}
