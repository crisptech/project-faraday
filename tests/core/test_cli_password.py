"""faraday change-password and upgrade-vault."""

import io
import sys

import pytest

from faraday import cli, quick_unlock
from faraday.vault import crypto
from faraday.vault.manager import VaultManager
from tests.conftest import PASSWORD

NEW = b"a new master password"


@pytest.fixture
def vault(make_vault, tmp_path):
    vm = make_vault("cli.vault")
    (tmp_path / "a.txt").write_text("hello")
    vm.add_document(str(tmp_path / "a.txt"))
    vm.lock_vault()
    return vm.vault_path


def run(monkeypatch, vault, *argv, passwords=(), stdin=None):
    answers = iter(passwords)
    monkeypatch.setattr(sys, "argv", ["faraday", "--vault", vault, *argv])
    monkeypatch.setattr(cli, "get_password", lambda prompt="": next(answers))
    if stdin is not None:
        monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(stdin), encoding="utf-8"))
    return cli.main()


def check(path, password):
    vm = VaultManager(path, password, auto_lock_seconds=None, read_only=True)
    vm.unlock_vault()
    assert vm.read_document(vm.list_entries("document")[0].entry_id) == b"hello"
    params = vm.kdf_params
    vm.lock_vault()
    return params


def test_change_password(vault, monkeypatch, capsys, hello):
    vm = VaultManager(vault, PASSWORD, auto_lock_seconds=None)
    vm.unlock_vault()
    quick_unlock.enable(vault, *vm.key_for_quick_unlock())
    vm.lock_vault()
    assert run(monkeypatch, vault, "change-password", passwords=(PASSWORD, NEW, NEW)) == 0
    out = capsys.readouterr().out
    assert "1 document(s)" in out and "still open with the password" in out
    assert NEW.decode() not in out and PASSWORD.decode() not in out
    check(vault, NEW)
    assert not quick_unlock.enabled(vault)


def test_change_password_from_standard_input(vault, monkeypatch, capsys):
    assert run(monkeypatch, vault, "--password-stdin", "change-password", "--remove-snapshots",
               stdin=PASSWORD + b"\n" + NEW + b"\n") == 0
    out = capsys.readouterr().out
    assert "snapshot(s) removed" in out and "still open" not in out
    check(vault, NEW)


@pytest.mark.parametrize("passwords,text", [
    ((PASSWORD, NEW, b"different"), "do not match"), ((PASSWORD, b"short", b"short"), "8 characters"),
    ((b"wrong", NEW, NEW), "incorrect")])
def test_mistakes_change_nothing(vault, monkeypatch, capsys, passwords, text):
    before = open(vault, "rb").read()
    assert run(monkeypatch, vault, "change-password", passwords=passwords) == 1
    assert text in capsys.readouterr().out and open(vault, "rb").read() == before


def test_upgrade_works_with_documents_and_never_lowers_on_its_own(vault, monkeypatch, capsys, fast_kdf):
    levels = {"standard": {"time_cost": 2, "memory_cost": 16, "parallelism": 1},
              "high": {"time_cost": 3, "memory_cost": 32, "parallelism": 1}}
    monkeypatch.setattr(crypto, "get_argon2_params", lambda level="standard": dict(levels[level]))
    assert run(monkeypatch, vault, "upgrade-vault", passwords=(PASSWORD,)) == 0
    assert check(vault, PASSWORD) == levels["standard"]
    assert run(monkeypatch, vault, "upgrade-vault", "--security-level", "high", passwords=(PASSWORD,)) == 0
    assert check(vault, PASSWORD) == levels["high"]
    assert run(monkeypatch, vault, "upgrade-vault", passwords=(PASSWORD,)) == 0
    assert check(vault, PASSWORD) == levels["high"]
    assert run(monkeypatch, vault, "upgrade-vault", "--security-level", "standard", passwords=(PASSWORD,)) == 0
    assert check(vault, PASSWORD) == levels["standard"]


def test_a_kept_snapshot_can_be_restored(vault, monkeypatch, capsys):
    assert run(monkeypatch, vault, "change-password", passwords=(PASSWORD, NEW, NEW)) == 0
    capsys.readouterr()
    assert run(monkeypatch, vault, "restore", "1", passwords=(NEW, b"wrong")) == 1
    out = capsys.readouterr().out
    assert "does not open that snapshot" in out
    check(vault, NEW)
    assert run(monkeypatch, vault, "restore", "1", passwords=(NEW, PASSWORD)) == 0
    check(vault, PASSWORD)
    # forward again, from standard input: the vault's password, then the snapshot's
    assert run(monkeypatch, vault, "--password-stdin", "restore", "1", stdin=PASSWORD + b"\n" + NEW + b"\n") == 0
    check(vault, NEW)


def test_no_second_password_is_asked_for_when_it_is_the_same(vault, monkeypatch):
    assert run(monkeypatch, vault, "upgrade-vault", passwords=(PASSWORD,)) == 0
    assert run(monkeypatch, vault, "restore", "1", passwords=(PASSWORD,)) == 0


@pytest.mark.parametrize("command,answers", [("change-password", (PASSWORD, NEW, NEW)), ("upgrade-vault", (PASSWORD,))])
def test_a_settings_folder_that_cannot_be_written_is_no_failure(vault, monkeypatch, capsys, command, answers):
    def refused(path):
        raise PermissionError("Access is denied")
    monkeypatch.setattr(quick_unlock, "forget", refused)
    assert run(monkeypatch, vault, command, passwords=answers) == 0
    assert "failed" not in capsys.readouterr().out
    check(vault, answers[-1])
