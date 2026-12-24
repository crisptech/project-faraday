"""Every kind of entry through the CLI: `get` prints each type's own fields, with secrets only for `--show`, and
`list` names each entry by its title and summary without ever printing a secret. One entry of each type is made in the throwaway vault."""

import os
import sys

import pytest

from faraday.models import schema
from faraday.models.document_entry import DocumentEntry

PASSWORD = b"correct horse battery staple"

# one entry of each type that can be created from a form, with the fields it needs
VALUES = {
    "credential": {"site_note": "github.com", "username": "ada", "password": "pw-login-1",
                   "url": "https://github.com", "notes": "work account"},
    "card": {"cardholder_name": "Ada Lovelace", "card_number": "4111111111111111", "expiration_month": "4",
             "expiration_year": "2030", "cvv": "456", "billing_zip": "EC1A"},
    "identity": {"full_name": "Ada Lovelace", "email": "ada@example.com", "phone": "+44 20 7946 0000",
                 "date_of_birth": "1815-12-10", "address": "1 Main St\nLondon", "social_security_number": "ssn-1"},
    "secure_note": {"title": "Engine notes", "content": "the first program", "site_note": "notebook"},
    "crypto": {"address": "bc1qexampleaddress", "site_note": "cold wallet"},
    "api_key": {"service_name": "maps", "environment": "prod", "api_key": "key-1", "api_secret": "secret-1",
                "notes": "rotates monthly"},
    "wifi": {"network_name": "HomeNet", "password": "wifi-pw", "security_type": "WPA3"},
    "two_factor": {"service_name": "bank", "totp_secret": "JBSWY3DPEHPK3PXP", "backup_codes": ["alpha-code", "beta-code"]},
    "emergency_contact": {"contact_name": "Grace Hopper", "relationship": "friend", "phone": "+1 202 555 0100",
                          "email": "grace@example.com", "medical_notes": "none", "instructions": "call first"},
}

# what `list` must never print
SECRETS = {
    "credential": ["pw-login-1"],
    "card": ["4111111111111111", "456"],
    "identity": ["ssn-1"],
    "secure_note": ["the first program"],
    "api_key": ["key-1", "secret-1"],
    "wifi": ["wifi-pw"],
    "two_factor": ["JBSWY3DPEHPK3PXP", "alpha-code"],
}


def _cli(monkeypatch, argv):
    from faraday import cli
    monkeypatch.setattr(sys, "argv", ["faraday"] + argv)
    monkeypatch.setattr(cli, "get_password", lambda prompt="": PASSWORD)
    return cli.main()


@pytest.fixture
def vault(make_vault):
    """A locked vault holding one entry of every type."""
    manager = make_vault("all-types.vault")
    for type_id, values in VALUES.items():
        manager.add_entry(schema.REGISTRY[type_id].build(values))
    manager.add_entry(DocumentEntry(filename="passport.pdf", mime_type="application/pdf",
                                    file_reference="attachment-ref", file_size=2048, file_hash="a" * 64,
                                    category="ID / Driver License"))
    entries = list(manager.list_entries())
    manager.lock_vault()
    return os.fspath(manager.vault_path), entries


def _out(monkeypatch, capsys, path, *argv):
    assert _cli(monkeypatch, ["--vault", path, *argv]) == 0
    return capsys.readouterr().out


def test_get_prints_every_types_own_fields(vault, monkeypatch, capsys):
    path, entries = vault
    expected = {
        "credential": ["Username: ada", "Password: pw-login-1", "Website: https://github.com"],
        "card": ["Cardholder name: Ada Lovelace", "Card number: 4111111111111111", "Expiry month: 4",
                 "Expiry year: 2030", "CVV: 456", "Billing ZIP: EC1A"],
        "identity": ["Full name: Ada Lovelace", "Email: ada@example.com", "Address: 1 Main St\n  London"],
        "secure_note": ["Title: Engine notes", "Content: the first program"],
        "crypto": ["Address: bc1qexampleaddress"],
        "api_key": ["Service: maps", "Environment: prod", "API key: key-1", "API secret: secret-1"],
        "document": ["File name: passport.pdf", "Category: ID / Driver License", "Size: 2.0 KB",
                     "Type: application/pdf"],
        "wifi": ["Network name (SSID): HomeNet", "Password: wifi-pw", "Security: WPA3"],
        "two_factor": ["Service: bank", "Authenticator secret: JBSWY3DPEHPK3PXP",
                       "Backup codes: alpha-code\n  beta-code"],
        "emergency_contact": ["Name: Grace Hopper", "Relationship: friend", "Phone: +1 202 555 0100",
                              "Medical notes: none", "Instructions: call first"],
    }
    for entry in entries:
        out = _out(monkeypatch, capsys, path, "get", entry.entry_id, "--show")
        lines = expected[entry.get_entry_type()]
        for line in lines:
            assert line in out, f"{entry.get_entry_type()}: {line!r} not in\n{out}"
        # an attachment's stored reference is not one of its fields to show
        assert "attachment-ref" not in out


def test_get_hides_every_types_secrets_unless_asked(vault, monkeypatch, capsys):
    path, entries = vault
    for entry in entries:
        type_id = entry.get_entry_type()
        out = _out(monkeypatch, capsys, path, "get", entry.entry_id)
        body = "\n".join(line for line in out.splitlines() if not line.startswith(("ID:", "Created:", "Modified:")))
        for secret in SECRETS.get(type_id, ()):
            assert secret not in body, f"get printed a secret of {type_id}"
        assert ("(hidden)" in body) is (type_id in SECRETS)


def test_list_names_each_entry_and_never_prints_a_secret(vault, monkeypatch, capsys):
    path, entries = vault
    out = _out(monkeypatch, capsys, path, "list")
    lines = {line.split("  ", 1)[0]: line for line in out.splitlines() if "  " in line}
    assert set(lines) == {e.entry_id for e in entries}  # one line for each entry
    for entry in entries:
        assert schema.entry_title(entry) in lines[entry.entry_id]
    for title in ("github.com", "Ada Lovelace", "passport.pdf", "HomeNet", "Engine notes", "cold wallet", "maps", "bank"):
        assert title in out, f"{title!r} not in\n{out}"
    # a summary names the entry: a document says what it is and how big
    assert "ID / Driver License · 2.0 KB" in out
    # the ids are not the entry's own text
    body = "\n".join(line.split("  ", 1)[-1] for line in out.splitlines())
    for type_secrets in SECRETS.values():
        for secret in type_secrets:
            assert secret not in body, f"list printed a secret: {secret!r}"


def test_get_indents_the_later_lines_of_a_multiline_value(vault, monkeypatch, capsys):
    path, entries = vault
    identity = next(e for e in entries if e.get_entry_type() == "identity")
    out = _out(monkeypatch, capsys, path, "get", identity.entry_id)
    # "London" sits under its label, so a script reading "Label: value" lines can't take it for a field
    assert "\n  London" in out
    assert "\nLondon" not in out
