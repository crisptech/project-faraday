"""Quick unlock: what is stored, when it opens a vault, and when it must refuse."""

import json
import os
import shutil

import pytest
from cryptography.exceptions import InvalidTag

from faraday import access_log, quick_unlock
from faraday.models.credential_entry import CredentialEntry
from faraday.models.secure_note_entry import SecureNoteEntry
from faraday.vault.errors import VaultKeyOutdatedError, VaultPasswordNeededError
from faraday.vault.manager import VaultManager
from tests.conftest import PASSWORD

DAY = 86400


@pytest.fixture
def enrolled(make_vault, hello):
    vm = make_vault()
    vm.add_entry(CredentialEntry(site_note="Site", username="user", password="s3cret-value"))
    quick_unlock.enable(vm.vault_path, *vm.key_for_quick_unlock())
    vm.lock_vault()
    return vm.vault_path


def _open(path, days=14):
    vm = VaultManager(path, b"", auto_lock_seconds=None)
    vm.unlock_with_key(*quick_unlock.vault_key(path, days))
    return vm


def _stored():
    with open(quick_unlock.store_path(), encoding="utf-8") as fh:
        return json.load(fh)


def _age(path, days):
    data = _stored()
    data["vaults"][quick_unlock._key(path)]["password_at"] -= days * DAY
    with open(quick_unlock.store_path(), "w", encoding="utf-8") as fh:
        json.dump(data, fh)


def test_opens_saves_and_the_password_still_works(enrolled, reopen, hello):
    vm = _open(enrolled)
    assert [e.password for e in vm.list_entries()] == ["s3cret-value"]
    vm.add_entry(SecureNoteEntry("Added after Hello", "text"))
    assert vm.verify_password(PASSWORD) and not vm.verify_password(b"")
    vm.lock_vault()
    assert len(reopen(enrolled).list_entries()) == 2
    assert access_log.describe({"event": "unlock_succeeded", "reason": "windows_hello"}).endswith("Windows Hello")


def test_nothing_is_written_when_it_is_off(make_vault, hello):
    vm = make_vault()
    quick_unlock.password_used(vm.vault_path, vm.key_for_quick_unlock()[1])
    quick_unlock.forget(vm.vault_path)
    assert not quick_unlock.enabled(vm.vault_path) and not quick_unlock.ready(vm.vault_path, 14)
    assert not os.path.exists(quick_unlock.store_path()) and hello.asked == 0


def test_the_stored_copy_holds_no_key_or_password(make_vault, hello):
    import base64
    vm = make_vault()
    key, salt = vm.key_for_quick_unlock()
    quick_unlock.enable(vm.vault_path, key, salt)
    raw = open(quick_unlock.store_path(), "rb").read()
    for secret in (key, PASSWORD):
        assert secret not in raw and base64.b64encode(secret) not in raw and secret.hex().encode() not in raw


def test_the_master_password_is_due_after_the_set_days(enrolled, reopen, hello):
    _age(enrolled, 15)
    assert not quick_unlock.ready(enrolled, 14) and quick_unlock.ready(enrolled, 30)
    with pytest.raises(quick_unlock.QuickUnlockError):
        quick_unlock.vault_key(enrolled, 14)
    assert hello.asked == 1  # only the enrolment; no prompt was shown
    vm = reopen(enrolled)
    quick_unlock.password_used(enrolled, vm.key_for_quick_unlock()[1])
    assert quick_unlock.ready(enrolled, 14)


def test_a_clock_set_back_does_not_extend_it(enrolled):
    _age(enrolled, -30)
    assert not quick_unlock.ready(enrolled, 14)


def test_three_failures_need_the_master_password_but_cancelling_does_not(enrolled, hello):
    hello.error = quick_unlock.QuickUnlockCancelled("cancelled")
    for _ in range(5):
        with pytest.raises(quick_unlock.QuickUnlockCancelled):
            quick_unlock.vault_key(enrolled, 14)
    assert quick_unlock.ready(enrolled, 14)
    hello.error = OSError("device error")
    for _ in range(3):
        with pytest.raises(quick_unlock.QuickUnlockError):
            quick_unlock.vault_key(enrolled, 14)
    assert not quick_unlock.ready(enrolled, 14)
    hello.error = None
    with pytest.raises(quick_unlock.QuickUnlockError):
        quick_unlock.vault_key(enrolled, 14)


def test_a_new_vault_key_drops_the_copy(enrolled, reopen, hello):
    vm = reopen(enrolled)
    old_key = vm.key_for_quick_unlock()
    vm.rekey(new_password=b"a different password")
    vm.lock_vault()
    with pytest.raises(quick_unlock.QuickUnlockError):
        quick_unlock.vault_key(enrolled, 14)
    assert not quick_unlock.enabled(enrolled) and not os.path.exists(quick_unlock.store_path())
    with pytest.raises(VaultKeyOutdatedError):
        VaultManager(enrolled, b"", auto_lock_seconds=None).unlock_with_key(*old_key)
    reopen(enrolled, password=b"a different password").lock_vault()  # the failed try left no file lock


def test_resetting_windows_hello_drops_the_copy(enrolled, hello):
    hello.secret = b"another device key"
    with pytest.raises(quick_unlock.QuickUnlockError):
        quick_unlock.vault_key(enrolled, 14)
    assert not quick_unlock.enabled(enrolled)


@pytest.mark.parametrize("field", ["challenge", "nonce", "wrapped", "salt"])
def test_a_damaged_copy_is_refused_and_dropped(enrolled, field):
    data = _stored()
    data["vaults"][quick_unlock._key(enrolled)][field] = "AAAA"
    with open(quick_unlock.store_path(), "w", encoding="utf-8") as fh:
        json.dump(data, fh)
    with pytest.raises(quick_unlock.QuickUnlockError):
        quick_unlock.vault_key(enrolled, 14)
    assert not quick_unlock.enabled(enrolled)


def test_a_wrong_key_and_a_tampered_file_are_refused(enrolled, tmp_path):
    key, salt = quick_unlock.vault_key(enrolled, 14)
    with pytest.raises(InvalidTag):
        VaultManager(enrolled, b"", auto_lock_seconds=None).unlock_with_key(os.urandom(32), salt)
    changed = str(tmp_path / "changed.vault")
    shutil.copy(enrolled, changed)
    raw = bytearray(open(changed, "rb").read())
    raw[-1] ^= 1
    with open(changed, "wb") as fh:
        fh.write(raw)
    with pytest.raises(InvalidTag):
        VaultManager(changed, b"", auto_lock_seconds=None).unlock_with_key(key, salt)


def test_rekey_without_a_password_is_refused_after_quick_unlock(enrolled, reopen):
    vm = _open(enrolled)
    before = open(enrolled, "rb").read()
    with pytest.raises(VaultPasswordNeededError):
        vm.rekey()
    assert open(enrolled, "rb").read() == before
    vm.lock_vault()
    reopen(enrolled)


def test_an_unreadable_store_means_off(enrolled):
    for text in ("", "[]", "{\"vaults\": 3}", "{\"vaults\": {\"x\": 1}}"):
        with open(quick_unlock.store_path(), "w", encoding="utf-8") as fh:
            fh.write(text)
        assert not quick_unlock.enabled(enrolled) and not quick_unlock.ready(enrolled, 14)
