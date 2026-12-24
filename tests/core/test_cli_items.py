"""The item commands of the command line, run in this process against a throwaway vault."""

import io
import json
import sys

import pytest

from faraday import cli, cli_items, totp
from faraday.models.schema import REGISTRY
from faraday.settings import AppSettings, save_settings
from tests.conftest import PASSWORD

SEED = "JBSWY3DPEHPK3PXP"


class _Stdin:
    def __init__(self, data: bytes):
        self.buffer = io.BytesIO(data)


@pytest.fixture
def run(make_vault, monkeypatch, capsys):
    vm = make_vault("cli.vault")
    vm.lock_vault()

    def call(*argv, secrets=(), ok=True):
        """Run one command with the password and ``secrets`` on standard input. Returns (stdout, stderr)."""
        monkeypatch.setattr(sys, "argv", ["faraday", "--vault", vm.vault_path, "--password-stdin", *argv])
        monkeypatch.setattr(sys, "stdin", _Stdin("\n".join([PASSWORD.decode(), *secrets]).encode() + b"\n"))
        capsys.readouterr()
        status = cli.main()
        out, err = capsys.readouterr()
        assert (status == 0) is ok, out + err
        return out, err
    call.path = vm.vault_path
    return call


def _id(text):
    return text.strip().splitlines()[0].rsplit(" ", 1)[1]


def _add_login(run, name="GitHub", password="pa ss#1", *more):
    return _id(run("add", "credential", "--site-note", name, "--username", "alex", *more, secrets=[password])[0])


SAMPLES = {
    "credential": (["--username", "a"], ["pw"]), "card": (["--cardholder-name", "A", "--expiration-month", "4",
                                                          "--expiration-year", "2031"], ["4111111111111111", "123"]),
    "identity": (["--full-name", "A B"], []), "secure_note": (["--title", "T"], ["line one", "line two"]),
    "crypto": (["--address", "bc1qtest"], []), "api_key": (["--service-name", "S", "--environment", "dev"], ["k"]),
    "wifi": (["--network-name", "Home", "--ask-password"], ["wifi-pass"]),
    "two_factor": (["--service-name", "S", "--ask-totp-secret"], [SEED]), "emergency_contact": (["--contact-name", "C"], []),
}


@pytest.mark.parametrize("type_id", sorted(set(REGISTRY) - {"document"}))
def test_every_type_can_be_added_and_read_back(run, type_id):
    argv, secrets = SAMPLES[type_id]
    item = _id(run("add", type_id, *argv, "--tag", "Work", secrets=secrets)[0])
    shown = json.loads(run("get", item, "--json", "--show")[0])
    assert shown["type"] == type_id and shown["tags"] == ["Work"]
    if secrets:
        stored = "\n".join(str(v) for v in shown["fields"].values())
        assert all(s in stored for s in secrets)


def test_documents_go_in_and_come_out(run, tmp_path):
    source = tmp_path / "scan.bin"
    source.write_bytes(b"\x00secret file\xff")
    item = _id(run("add", "document", str(source), "--category", "Legal", "--tag", "Home", "--favorite")[0])
    shown = json.loads(run("get", item, "--json")[0])
    assert shown["fields"]["category"] == "Legal" and shown["favorite"] and shown["tags"] == ["Home"]
    dest = tmp_path / "copy.bin"
    run("get", item, "--output", str(dest))
    assert dest.read_bytes() == source.read_bytes()
    assert "not replaced" in run("get", item, "--output", str(dest), ok=False)[0]


def test_secrets_are_hidden_unless_asked_for(run):
    item = _add_login(run)
    for argv in (("get", item), ("get", item, "--json"), ("list",), ("list", "--json"), ("health", "--json")):
        assert "pa ss#1" not in "".join(run(*argv))
    assert json.loads(run("get", item, "--json")[0])["hidden"] == ["password"]
    assert run("get", item, "--field", "password")[0] == "pa ss#1\n"
    assert "Password: pa ss#1" in run("get", item, "--show")[0]


def test_secrets_are_refused_as_arguments(run):
    item = _add_login(run)
    assert "--ask password" in run("edit", item, "--set", "password=typed", ok=False)[0]
    with pytest.raises(SystemExit):
        run("add", "credential", "--username", "a", "--password", "typed")
    assert run("get", item, "--field", "password")[0] == "pa ss#1\n"


def test_edit_changes_only_what_was_asked(run):
    item = _add_login(run, "GitHub", "first", "--url", "https://github.com", "--favorite")
    run("edit", item, "--set", "username=sam", "--tag", "Work", "--ask", "totp_secret", secrets=[SEED])
    shown = json.loads(run("get", item, "--json", "--show")[0])
    assert shown["fields"]["username"] == "sam" and shown["fields"]["password"] == "first"
    assert shown["fields"]["url"] == "https://github.com" and shown["fields"]["totp_secret"] == SEED
    assert shown["favorite"] and shown["tags"] == ["Work"]
    modified = shown["modified"]
    run("edit", item, "--no-favorite", "--untag", "work")
    shown = json.loads(run("get", item, "--json")[0])
    assert not shown["favorite"] and shown["tags"] == [] and shown["modified"] == modified
    run("edit", item, "--generate")
    assert len(run("get", item, "--field", "password")[0].strip()) == 20
    assert "Fields:" in run("edit", item, "--set", "colour=red", ok=False)[0]
    assert "Nothing to change" in run("edit", item, ok=False)[0]


def test_choices_and_required_fields_are_enforced(run):
    item = _id(run("add", "wifi", "--network-name", "Home", "--security-type", "WPA3")[0])
    with pytest.raises(SystemExit):
        run("add", "wifi", "--network-name", "x", "--security-type", "WPA9")
    assert "Security" in run("edit", item, "--set", "security_type=WPA9", ok=False)[0]
    assert "required" in run("edit", item, "--set", "network_name=", ok=False)[0]


def test_finding_by_name_and_short_id(run):
    first = _add_login(run, "GitHub")
    second = _add_login(run, "Bank")
    assert first in run("get", "github")[0] and second in run("get", second[:8])[0]
    _add_login(run, "GitHub")
    assert "More than one" in run("get", "GitHub", ok=False)[0]
    assert "not found" in run("get", "nothing", ok=False)[0]


def test_list_filters(run):
    _add_login(run, "GitHub", "a", "--tag", "Work", "--favorite")
    _add_login(run, "Bank", "b", "--tag", "Home")
    run("add", "crypto", "--address", "bc1q")

    def titles(*argv):
        return [e["title"] for e in json.loads(run("list", "--json", *argv)[0])]
    assert titles() == ["Bank", "bc1q", "GitHub"]
    assert titles("--type", "credential") == ["Bank", "GitHub"]
    assert titles("--tag", "work") == ["GitHub"] and titles("--favorites") == ["GitHub"]


def test_trash_and_restore(run):
    item = _add_login(run)
    assert "restore-item" in run("rm", item)[0]
    assert json.loads(run("list", "--json")[0]) == []
    assert [e["id"] for e in json.loads(run("list", "--trash", "--json")[0])] == [item]
    assert "already in the trash" in run("rm", item, ok=False)[0]
    run("restore-item", item)
    assert [e["id"] for e in json.loads(run("list", "--json")[0])] == [item]


@pytest.mark.parametrize("days, kept", [(0, True), (30, False), (3650, True)])
def test_the_trash_setting_of_the_app_is_followed(run, reopen, days, kept):
    from datetime import datetime, timedelta, timezone
    item = _add_login(run)
    vm = reopen(run.path, trash_days=None)
    vm.trash_entry(item)
    old = (datetime.now(timezone.utc) - timedelta(days=40))
    vm._change_optional([item], deleted_at=type(vm.get_entry(item).deleted_at)(old.isoformat())
                        if isinstance(vm.get_entry(item).deleted_at, str) else old)
    vm.lock_vault()
    save_settings(AppSettings(trash_days=days))
    _add_login(run, "Another")
    assert bool(json.loads(run("list", "--trash", "--json")[0])) is kept


def test_totp(run):
    item = _add_login(run, "GitHub", "pw")
    assert "no two-factor secret" in run("totp", item, ok=False)[0]
    run("edit", item, "--ask", "totp_secret", secrets=[SEED])
    expected = {totp.code(totp.parse(SEED))}
    out, err = run("totp", "GitHub")
    expected.add(totp.code(totp.parse(SEED)))
    assert out.strip() in expected and "Valid for" in err


def test_health(run):
    _add_login(run, "One", "password1")
    _add_login(run, "Two", "password1")
    report = json.loads(run("health", "--json")[0])
    assert report["passwords"] == 2 and {"weak", "reused"} <= {f["kind"] for f in report["findings"]}
    assert "reused" in run("health")[0]


def test_health_says_who_else_can_open_the_files(run, monkeypatch):
    assert json.loads(run("health", "--json")[0])["files_open_to"] == []
    assert "can also be opened" not in run("health")[0]
    monkeypatch.setattr(cli_items, "exposed_to", lambda path: ["Users"])
    assert json.loads(run("health", "--json")[0])["files_open_to"] == ["Users"]
    assert "can also be opened by: Users" in run("health")[0]


def test_json_errors_leave_standard_output_empty(run):
    out, err = run("get", "nothing", "--json", ok=False)
    assert out == "" and "not found" in err


def test_wrong_or_missing_password_changes_nothing(run, monkeypatch, capsys):
    before = open(run.path, "rb").read()
    for data in (b"wrong\n", b"", b"\xff\xfe\n"):
        monkeypatch.setattr(sys, "argv", ["faraday", "--vault", run.path, "add", "crypto", "--address", "x", "--password-stdin"])
        monkeypatch.setattr(sys, "stdin", _Stdin(data))
        assert cli.main() == 1
    assert open(run.path, "rb").read() == before
