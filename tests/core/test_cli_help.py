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
    assert "faraday --vault work\\team.vault init" in text


def test_the_help_says_where_a_bare_vault_name_goes():
    parser = _parser_help()
    text = parser.format_help()
    assert "Documents\\Faraday" in text
    assert "used as given" in text
