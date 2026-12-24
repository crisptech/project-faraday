"""`faraday --help` and the README say what the commands do: each command is described, the vault list
names the folder it lists (not the current one), and the README keeps one example of a relative path.
"""

import os
import sys
from pathlib import Path

import pytest

from faraday import cli

REPO = Path(__file__).resolve().parents[2]


def _parser_help():
    """The main parser, built the way main() builds it, without running a command."""
    captured = {}
    original = cli.argparse.ArgumentParser.parse_args

    def grab(self, *args, **kwargs):
        captured["parser"] = self
        raise SystemExit(0)

    cli.argparse.ArgumentParser.parse_args = grab
    try:
        with pytest.raises(SystemExit):
            cli.main()
    finally:
        cli.argparse.ArgumentParser.parse_args = original
    return captured["parser"]


def test_every_command_describes_itself():
    parser = _parser_help()
    subparsers = next(a for a in parser._actions if isinstance(a, cli.argparse._SubParsersAction))
    assert subparsers.choices, "the parser has no commands"
    for action in subparsers._choices_actions:  # one per command, as listed in --help
        assert action.help, f"{action.dest} has no help"
        assert action.help != "Command to execute"


def test_the_vault_list_says_and_shows_the_vaults_folder(tmp_path, monkeypatch, capsys):
    (tmp_path / "vaults").mkdir(exist_ok=True)
    (tmp_path / "vaults" / "work.vault").write_bytes(b"not really a vault")
    (tmp_path / "here.vault").write_bytes(b"not really a vault")
    monkeypatch.setattr(sys, "argv", ["faraday", "--vaultlist"])
    assert cli.main() == 0
    out = capsys.readouterr().out
    assert "work.vault" in out  # the vaults folder
    assert "here.vault" not in out  # not the folder you run from


def test_the_readme_keeps_one_example_of_a_relative_path():
    text = (REPO / "README.md").read_text(encoding="utf-8")
    assert "Dual Entry Types" not in text  # it described ten types as two
    assert text.count("faraday --vault my_vault.vault init") == 1
    assert "faraday --vault work/team.vault init" in text  # / is a folder in bash and on Windows
    assert "work\\team.vault" not in text  # \t is not a folder separator in a bash block
    assert "%USERPROFILE%" not in text  # Documents may be redirected (OneDrive); paths.documents_dir follows it


def _help_text():
    """The whole --help, on one line: where it wraps depends on the width of the console."""
    return " ".join(_parser_help().format_help().split())


def test_the_help_says_where_a_bare_vault_name_goes():
    text = _help_text()
    assert "Documents\\Faraday" in text
    assert "used as given" in text


def _command_help(name):
    parser = _parser_help()
    subparsers = next(a for a in parser._actions if isinstance(a, cli.argparse._SubParsersAction))
    return next(a.help for a in subparsers._choices_actions if a.dest == name)


def test_delete_vault_help_names_both_confirmations():
    text = _command_help("delete-vault")
    assert "yes/no" in text  # without --secure
    assert "--secure" in text and "name" in text  # with it


@pytest.mark.parametrize("flags, answer", [([], "yes"), (["--secure"], "gone.vault")])
def test_delete_vault_leaves_documents_and_snapshots_as_its_help_says(make_vault, tmp_path, monkeypatch, flags, answer):
    assert "not its documents or snapshots" in _command_help("delete-vault")
    vm = make_vault("gone.vault")
    (tmp_path / "a.txt").write_text("hello")
    vm.add_document(str(tmp_path / "a.txt"))
    vm.lock_vault()
    kept = [vm.vault_path + ".attachments", vm.vault_path + ".backups"]
    before = [sorted(os.listdir(folder)) for folder in kept]
    assert all(before)
    monkeypatch.setattr(sys, "argv", ["faraday", "--vault", vm.vault_path, "delete-vault", *flags])
    monkeypatch.setattr("builtins.input", lambda prompt="": answer)
    assert cli.main() == 0
    assert not os.path.exists(vm.vault_path)
    assert [sorted(os.listdir(folder)) for folder in kept] == before


def test_upgrade_vault_help_does_not_promise_stronger_settings():
    text = _command_help("upgrade-vault")
    # standard equals a new vault's settings, and --security-level low is weaker
    assert "stronger" not in text and "enhanced" not in text
    assert "documents" in text and "fresh salt" in text and "--security-level" in text


def test_commands_that_change_the_key_say_what_else_they_touch():
    assert "documents" in _command_help("change-password")
    assert "password it was made with" in _command_help("restore")


def test_a_bare_vault_name_in_the_current_folder_is_used_first(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "here.vault").write_bytes(b"x")
    args = cli.argparse.Namespace(vault_path="here.vault")
    assert cli._get_vault_path(args) == "here.vault"
    args = cli.argparse.Namespace(vault_path="elsewhere.vault")
    assert cli._get_vault_path(args) == os.path.join(cli.get_vaults_directory(), "elsewhere.vault")
    assert "folder you run from" in _help_text()


def test_the_add_command_is_in_the_help_and_the_readme():
    assert "Add an item of any type" in _command_help("add")
    text = (REPO / "README.md").read_text(encoding="utf-8")
    basics = text.split("#### Basic Commands", 1)[1].split("#### List Available Vaults", 1)[0]
    assert "faraday add credential" in basics and "faraday add --type" in basics
    # the README's own note on a bare --vault name agrees with _get_vault_path
    assert "also means a file in that folder" not in text
