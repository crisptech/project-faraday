"""`faraday add`: one command for every entry type, driven by the type's schema.

It makes one entry of each type in a throwaway vault and reads every value back, checks that a secret
is asked for and never taken from the command line, and that a bad field name or value is refused with
the message the window shows.
"""

import io
import os
import sys
from pathlib import Path

import pytest

from faraday import cli
from faraday.models import schema

PASSWORD = b"correct horse battery staple"

# one entry of each type the command can make, with its secrets listed apart (they never touch argv)
FIELDS = {
    "credential": {"site_note": "github.com", "username": "ada", "url": "https://github.com"},
    "card": {"cardholder_name": "Ada Lovelace", "expiration_month": "4", "expiration_year": "2030",
             "billing_zip": "EC1A"},
    "identity": {"full_name": "Ada Lovelace", "email": "ada@example.com", "phone": "+44 20 7946 0000",
                 "date_of_birth": "1815-12-10", "address": "1 Main St\nLondon"},
    "secure_note": {"title": "Engine notes", "site_note": "notebook"},
    "crypto": {"address": "bc1qexampleaddress", "site_note": "cold wallet"},
    "api_key": {"service_name": "maps", "environment": "prod"},
    "wifi": {"network_name": "HomeNet", "security_type": "WPA3"},
    "two_factor": {"service_name": "bank"},
    "emergency_contact": {"contact_name": "Grace Hopper", "relationship": "friend"},
}
SECRETS = {
    "credential": {"password": "pw-login-1", "totp_secret": "JBSWY3DPEHPK3PXP"},
    "card": {"card_number": "4111111111111111", "cvv": "456"},
    "identity": {"social_security_number": "ssn-1"},
    "secure_note": {"content": "the first program"},
    "api_key": {"api_key": "key-1", "api_secret": "secret-1"},
    "wifi": {"password": "wifi-pw"},
    "two_factor": {"totp_secret": "JBSWY3DPEHPK3PXP"},
}
# a field that holds several lines takes them one per line, ending at an empty one
SECRET_LINES = {"two_factor": {"backup_codes": ["alpha-code", "beta-code"]}}


class _Pipe(io.TextIOWrapper):
    """Piped standard input as Windows gives it: bytes, decoded as cp1252 by default."""

    def __init__(self, data: bytes, tty: bool = False):
        super().__init__(io.BytesIO(data), encoding="cp1252")
        self._tty = tty

    def isatty(self):
        return self._tty


def _run(monkeypatch, argv, answers=(), stdin=None, tty=False):
    """Run the CLI with the master password and the hidden-prompt answers given, as the terminal would.

    stdin is text (sent as UTF-8) or bytes, piped the way Windows pipes it."""
    monkeypatch.setattr(sys, "argv", ["faraday"] + argv)
    monkeypatch.setattr(cli, "get_password", lambda prompt="": PASSWORD)
    replies = iter(answers)
    monkeypatch.setattr(cli.getpass, "getpass", lambda prompt="": next(replies))
    if stdin is not None:
        data = stdin.encode("utf-8") if isinstance(stdin, str) else stdin
        monkeypatch.setattr(sys, "stdin", _Pipe(data, tty))
    return cli.main()


def _values(type_id):
    return {**FIELDS[type_id], **SECRETS.get(type_id, {}), **SECRET_LINES.get(type_id, {})}


def _answers(type_id):
    """What the hidden prompts are answered, in the order the schema asks for them."""
    spec = schema.REGISTRY[type_id]
    answers = []
    for field in spec.editable_fields:
        if not schema.is_secret(type_id, field):
            continue
        if type_id in SECRET_LINES and field.key in SECRET_LINES[type_id]:
            answers += [*SECRET_LINES[type_id][field.key], ""]
        elif field.kind == schema.SECRET_MULTILINE:  # typed a line at a time, ending at an empty one
            answers += [SECRETS[type_id][field.key], ""]
        else:
            answers.append(SECRETS[type_id][field.key])
    return answers


@pytest.fixture
def vault(make_vault):
    manager = make_vault("add.vault")
    path = os.fspath(manager.vault_path)
    manager.lock_vault()
    return path


@pytest.mark.parametrize("type_id", sorted(FIELDS))
def test_every_type_goes_in_through_add(vault, reopen, monkeypatch, capsys, type_id):
    argv = ["--vault", vault, "add", "--type", type_id]
    for key, value in FIELDS[type_id].items():
        argv += ["--field", f"{key}={value}"]  # a field with several lines is one quoted argument
    assert _run(monkeypatch, argv, answers=_answers(type_id)) == 0
    printed = capsys.readouterr().out
    assert "added to vault" in printed

    manager = reopen(vault)
    entries = [e for e in manager.list_entries() if e.get_entry_type() == type_id]
    assert len(entries) == 1
    spec = schema.REGISTRY[type_id]
    wanted = _values(type_id)
    for field in spec.fields:
        if field.hidden or field.key not in wanted:
            continue
        actual = schema.to_text(field, getattr(entries[0], field.key, None))
        assert actual == schema.to_text(field, wanted[field.key]), field.key


def test_a_field_with_several_lines_is_prompted_for(vault, reopen, monkeypatch):
    assert _run(monkeypatch, ["--vault", vault, "add", "--type", "two_factor",
                              "--field", "service_name=bank"],
                answers=_answers("two_factor")) == 0
    manager = reopen(vault)
    entry = next(e for e in manager.list_entries() if e.get_entry_type() == "two_factor")
    assert entry.backup_codes == ["alpha-code", "beta-code"]


def test_secrets_come_from_stdin_when_asked(vault, reopen, monkeypatch):
    assert _run(monkeypatch, ["--vault", vault, "add", "--type", "credential", "--secret-from-stdin",
                              "--field", "username=ada"], stdin="pw-login-1\n", answers=()) == 0
    manager = reopen(vault)
    entry = next(e for e in manager.list_entries() if e.get_entry_type() == "credential")
    assert entry.password == "pw-login-1"


@pytest.mark.parametrize("secret", ["password", "api_secret", "totp_secret"])
def test_a_secret_is_never_taken_from_the_command_line(vault, monkeypatch, capsys, secret):
    type_id = {"password": "credential", "api_secret": "api_key", "totp_secret": "two_factor"}[secret]
    code = _run(monkeypatch, ["--vault", vault, "add", "--type", type_id, "--field", f"{secret}=x"],
                answers=())
    assert code == 1
    out = capsys.readouterr().out
    assert "is a secret" in out and "never put on the command line" in out


def test_an_unknown_field_names_the_fields_the_type_has(vault, monkeypatch, capsys):
    code = _run(monkeypatch, ["--vault", vault, "add", "--type", "wifi", "--field", "ssid=HomeNet"])
    assert code == 1
    out = capsys.readouterr().out
    assert "Wi-Fi network has no field called 'ssid'" in out
    assert "network_name" in out and "security_type" in out


def test_a_value_the_window_refuses_is_refused_here_too(vault, monkeypatch, capsys):
    code = _run(monkeypatch, ["--vault", vault, "add", "--type", "card", "--field", "cardholder_name=Ada",
                              "--field", "expiration_month=13", "--field", "expiration_year=2030"],
                answers=["4111111111111111", "456"])
    assert code == 1
    assert "Expiry month must be between 1 and 12" in capsys.readouterr().out


def test_an_unknown_type_lists_the_types(vault, monkeypatch, capsys):
    assert _run(monkeypatch, ["--vault", vault, "add", "--type", "spaceship"]) == 1
    out = capsys.readouterr().out
    assert "No entry type called 'spaceship'" in out
    assert "credential" in out and "wifi" in out


def test_a_document_is_encrypted_from_a_file(vault, reopen, monkeypatch, capsys, tmp_path):
    source = tmp_path / "passport.pdf"
    source.write_bytes(b"%PDF-1.4 a passport")
    assert _run(monkeypatch, ["--vault", vault, "add", "--type", "document", "--file", os.fspath(source),
                              "--field", "category=ID / Driver License"]) == 0
    manager = reopen(vault)
    entry = next(e for e in manager.list_entries() if e.get_entry_type() == "document")
    assert entry.filename == "passport.pdf"
    assert entry.category == "ID / Driver License"
    assert manager.read_document(entry.entry_id) == b"%PDF-1.4 a passport"


def test_a_document_needs_its_file(vault, monkeypatch, capsys):
    assert _run(monkeypatch, ["--vault", vault, "add", "--type", "document"]) == 1
    assert "need --file" in capsys.readouterr().out


def test_a_document_larger_than_the_limit_is_refused(vault, monkeypatch, capsys, tmp_path):
    source = tmp_path / "huge.bin"
    source.write_bytes(b"x" * 64)
    monkeypatch.setattr(schema, "MAX_DOCUMENT_BYTES", 16)
    assert _run(monkeypatch, ["--vault", vault, "add", "--type", "document", "--file", os.fspath(source)]) == 1
    assert "the largest document this vault holds is 16" in capsys.readouterr().out


def test_a_file_is_refused_for_a_type_made_of_fields(vault, monkeypatch, capsys, tmp_path):
    source = tmp_path / "note.txt"
    source.write_bytes(b"hello")
    code = _run(monkeypatch, ["--vault", vault, "add", "--type", "secure_note", "--file", os.fspath(source)],
                answers=["body"])
    assert code == 1
    assert "--file is only for documents" in capsys.readouterr().out


def _only(manager, type_id):
    entries = [e for e in manager.list_entries() if e.get_entry_type() == type_id]
    assert len(entries) == 1
    return entries[0]


def _no_entries(reopen, vault):
    assert reopen(vault).list_entries() == []


def test_a_piped_secret_is_read_as_utf8_whatever_the_code_page(vault, reopen, monkeypatch):
    # Windows decodes a pipe as cp1252: reading text would store "pÃ¤sswÃ¶rd-..." (17 characters)
    secret = "pässwörd-日本"
    assert _run(monkeypatch, ["--vault", vault, "add", "--type", "credential", "--field", "username=u",
                              "--secret-from-stdin"], stdin=secret.encode("utf-8") + b"\n") == 0
    assert _only(reopen(vault), "credential").password == secret


def test_a_byte_order_mark_is_not_part_of_the_secret(vault, reopen, monkeypatch):
    assert _run(monkeypatch, ["--vault", vault, "add", "--type", "credential", "--field", "username=u",
                              "--secret-from-stdin"], stdin=b"\xef\xbb\xbfpw-1\r\n") == 0
    assert _only(reopen(vault), "credential").password == "pw-1"


def test_stdin_that_is_not_utf8_is_refused(vault, reopen, monkeypatch, capsys):
    assert _run(monkeypatch, ["--vault", vault, "add", "--type", "credential", "--field", "username=u",
                              "--secret-from-stdin"], stdin=b"p\xe4ssword\n") == 1
    assert "must be UTF-8" in capsys.readouterr().out
    _no_entries(reopen, vault)


def test_a_piped_note_keeps_every_line(vault, reopen, monkeypatch):
    content = "SEC-note-line1\nSEC-note-line2\n\nafter a blank line"
    assert _run(monkeypatch, ["--vault", vault, "add", "--type", "secure_note", "--field", "title=Recovery",
                              "--secret-from-stdin"], stdin=content + "\n") == 0
    assert _only(reopen(vault), "secure_note").content == content


def test_a_note_typed_at_the_prompt_keeps_every_line(vault, reopen, monkeypatch):
    assert _run(monkeypatch, ["--vault", vault, "add", "--type", "secure_note", "--field", "title=Recovery"],
                answers=["line one", "line two", ""]) == 0
    assert _only(reopen(vault), "secure_note").content == "line one\nline two"


def test_lines_left_over_on_stdin_are_refused_not_dropped(vault, reopen, monkeypatch, capsys):
    assert _run(monkeypatch, ["--vault", vault, "add", "--type", "credential", "--field", "username=u",
                              "--secret-from-stdin"], stdin="pw-1\nJBSWY3DPEHPK3PXP\nsomething else\n") == 1
    out = capsys.readouterr().out
    assert "1 more line(s)" in out and "Password (one line)" in out
    _no_entries(reopen, vault)


def test_stdin_that_ends_early_names_what_it_takes(vault, reopen, monkeypatch, capsys):
    assert _run(monkeypatch, ["--vault", vault, "add", "--type", "card", "--field", "cardholder_name=Ada",
                              "--field", "expiration_month=4", "--field", "expiration_year=2030",
                              "--secret-from-stdin"], stdin="4111111111111111\n") == 1
    out = capsys.readouterr().out
    assert "ended before CVV" in out
    _no_entries(reopen, vault)


def test_backup_codes_end_at_the_end_of_stdin(vault, reopen, monkeypatch):
    assert _run(monkeypatch, ["--vault", vault, "add", "--type", "two_factor", "--field", "service_name=bank",
                              "--secret-from-stdin"], stdin="JBSWY3DPEHPK3PXP\ncode1\ncode2\n") == 0
    entry = _only(reopen(vault), "two_factor")
    assert entry.totp_secret == "JBSWY3DPEHPK3PXP"
    assert entry.backup_codes == ["code1", "code2"]


def test_an_empty_line_leaves_an_optional_secret_empty(vault, reopen, monkeypatch):
    assert _run(monkeypatch, ["--vault", vault, "add", "--type", "api_key", "--field", "service_name=maps",
                              "--secret-from-stdin"], stdin="key-1\n\n") == 0
    entry = _only(reopen(vault), "api_key")
    assert entry.api_key == "key-1" and not entry.api_secret


def test_stdin_at_a_terminal_asks_at_hidden_prompts(vault, reopen, monkeypatch, capsys):
    # reading the terminal directly would echo the secret as it is typed
    assert _run(monkeypatch, ["--vault", vault, "add", "--type", "credential", "--field", "username=u",
                              "--secret-from-stdin"], stdin=b"", tty=True, answers=["pw-hidden", ""]) == 0
    assert "hidden prompts" in capsys.readouterr().err
    assert _only(reopen(vault), "credential").password == "pw-hidden"


def test_a_field_given_twice_is_refused(vault, monkeypatch, capsys):
    assert _run(monkeypatch, ["--vault", vault, "add", "--type", "wifi", "--field", "network_name=A",
                              "--field", "network_name=B"]) == 1
    assert "--field network_name is given twice" in capsys.readouterr().out


@pytest.mark.parametrize("argv", [
    ["add", "--type", "spaceship"],
    ["add", "--type", "wifi", "--field", "ssid=HomeNet"],
    ["add", "--type", "wifi", "--field", "network_name=A", "--field", "network_name=B"],
    ["add", "--type", "document"],
    ["add", "--type", "document", "--file", "no-such-file.pdf"],
    ["add", "--type", "wifi", "--field", "network_name=A", "--field", "security_type=WPA9"],
    ["add", "--type", "wifi", "wifi", "--network-name", "A"],
    ["add", "document", "no-such-file.pdf"],
    ["add"],
])
def test_a_mistake_is_refused_before_the_master_password(vault, monkeypatch, capsys, argv):
    def no_password(prompt=""):
        raise AssertionError("asked for the master password")

    monkeypatch.setattr(sys, "argv", ["faraday", "--vault", vault] + argv)
    monkeypatch.setattr(cli, "get_password", no_password)
    assert cli.main() == 1


def test_input_may_end_before_an_optional_secret(vault, reopen, monkeypatch):
    # a login's two-factor secret is optional, so a script that sends only the password still works
    assert _run(monkeypatch, ["--vault", vault, "add", "--type", "credential", "--field", "username=u",
                              "--secret-from-stdin"], stdin="pw-1\n") == 0
    entry = _only(reopen(vault), "credential")
    assert entry.password == "pw-1" and not entry.totp_secret


def test_the_master_password_can_come_first_on_stdin(vault, reopen, monkeypatch):
    lines = PASSWORD.decode() + "\nJBSWY3DPEHPK3PXP\ncode1\ncode2\n"
    assert _run(monkeypatch, ["--vault", vault, "--password-stdin", "add", "--type", "two_factor",
                              "--field", "service_name=bank"], stdin=lines) == 0
    entry = _only(reopen(vault), "two_factor")
    assert entry.totp_secret == "JBSWY3DPEHPK3PXP" and entry.backup_codes == ["code1", "code2"]


def test_the_readme_lists_each_types_field_names():
    text = (Path(__file__).resolve().parents[2] / "README.md").read_text(encoding="utf-8")
    for spec in schema.TYPES:
        if not spec.creatable and spec.type_id != "document":
            continue
        assert f"`{spec.type_id}`" in text
        for field in spec.editable_fields:
            if not schema.is_secret(spec.type_id, field):
                assert f"`{field.key}`" in text, (spec.type_id, field.key)
    assert "--secret-from-stdin" in text
