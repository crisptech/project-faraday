"""Vaults written by earlier releases open and keep every value.

``tests/fixtures/faraday-<version>.vault`` were made with the code of that release, one made-up item of every type
in each. Never make them again with newer code: that they are old is the point.
"""

import shutil

import pytest

from faraday.vault import fileformat
from faraday.vault.manager import VaultManager
from tests.conftest import FIXTURES, PASSWORD

ITEMS = {
    "credential": {"username": "old-user", "password": "p\u00e4ss w0rd!"},
    "secure_note": {"title": "Old note", "content": "line one\nline two"},
    "card": {"cardholder_name": "Sam Sample", "card_number": "4111111111111111", "expiration_month": 5,
             "expiration_year": 2030, "cvv": "123", "billing_zip": "12345"},
    "identity": {"full_name": "Sam Sample", "address": "1 Example Street", "phone": "555-0100",
                 "date_of_birth": "1990-01-02", "email": "sam@example.com"},
    "crypto": {"address": "bc1qexampleaddress"},
    "two_factor": {"service_name": "Old site", "backup_codes": ["aaaa-1111", "bbbb-2222"],
                   "totp_secret": "JBSWY3DPEHPK3PXP"},
    "wifi": {"network_name": "Old network", "password": "wifi-pass", "security_type": "WPA2"},
    "api_key": {"service_name": "Old service", "api_key": "key-1", "api_secret": "secret-1", "environment": "dev",
                "notes": "a note"},
    "emergency_contact": {"contact_name": "Alex Example", "relationship": "friend", "phone": "555-0101",
                          "email": "alex@example.com", "address": "2 Example Street", "medical_notes": "none",
                          "instructions": "call first"},
    "document": {"filename": "old.txt", "mime_type": "text/plain"},
}
DOCUMENT = b"A document from an old Faraday.\r\n" * 20
NEW_IN = {"1.0.0": {}, "2.0.0": {"identity": {"social_security_number": "000-00-0000"}, "document": {"category": "Taxes"}}}


@pytest.fixture(params=NEW_IN)
def old(request, tmp_path):
    """(path, the values it holds) of a copy of an old vault and its document."""
    name = f"faraday-{request.param}.vault"
    shutil.copyfile(FIXTURES / name, tmp_path / name)
    shutil.copytree(FIXTURES / f"{name}.attachments", tmp_path / f"{name}.attachments")
    return tmp_path / name, {kind: {**values, **NEW_IN[request.param].get(kind, {}), "site_note": f"note for {kind}"}
                             for kind, values in ITEMS.items()}


def contents(path, change=None):
    """Every item by id, and the document, after an optional change."""
    vm = VaultManager(str(path), PASSWORD, auto_lock_seconds=None)
    vm.unlock_vault()
    try:
        if change:
            change(vm)
        return {e.entry_id: e.to_dict() for e in vm.list_entries()}, vm.read_document("document")
    finally:
        vm.lock_vault()


def test_an_old_vault_opens_with_every_value(old):
    path, expected = old
    before = path.read_bytes()
    items, document = contents(path)
    assert {kind: {key: items[kind].get(key) for key in values} for kind, values in expected.items()} == expected
    assert len(items) == len(expected) and document == DOCUMENT
    assert path.read_bytes() == before  # only reading it does not convert it


def test_saving_an_old_vault_keeps_the_rest(old):
    path, _ = old
    header = fileformat.parse_vault_bytes(path.read_bytes())
    items, _ = contents(path)

    def rename(vm):
        entry = vm.get_entry("wifi")
        entry.network_name = "New network"
        vm.update_entry(entry)
    contents(path, rename)
    after, document = contents(path)
    assert after["wifi"].pop("network_name") == "New network" and items["wifi"].pop("network_name") == "Old network"
    assert after["wifi"].pop("modified") != items["wifi"].pop("modified")
    assert after == items and document == DOCUMENT
    saved = fileformat.parse_vault_bytes(path.read_bytes())
    assert (saved.salt, saved.kdf_params) == (header.salt, header.kdf_params)
