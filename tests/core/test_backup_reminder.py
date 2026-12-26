"""When a full backup is worth asking for."""

import json
import os
from datetime import datetime, timedelta, timezone

import pytest

from faraday import backup_reminder as br
from faraday.settings import AppSettings, load_settings, save_settings
from tests.core.test_vault_safety import cred

NOW = datetime(2027, 3, 1, 12, tzinfo=timezone.utc)
LONG_AGO = [datetime(2026, 1, 1)]


def ago(days):
    return NOW - timedelta(days=days)


@pytest.fixture
def vault(tmp_path):
    path = tmp_path / "a.vault"
    path.write_bytes(b"x")

    def changed(days):
        os.utime(path, (ago(days).timestamp(),) * 2)
        return str(path)
    return changed


def test_no_known_copy(vault):
    path = vault(0)
    assert br.due(path, 30, LONG_AGO, NOW) == br.NONE_KNOWN
    assert br.due(path, 0, LONG_AGO, NOW) is None  # turned off
    assert br.due(path, 30, [], NOW) is None  # nothing to lose
    assert br.due(path, 30, [ago(2).replace(tzinfo=None)], NOW) is None  # a new vault is left in peace
    assert br.due(path, 30, [ago(2), *LONG_AGO, None], NOW) == br.NONE_KNOWN


@pytest.mark.parametrize("copied, changed, days, expected", [
    (10, 1, 30, None), (31, 1, 30, br.OLD), (31, 1, 90, None), (91, 1, 90, br.OLD), (31, 1, 0, None),
    (31, 40, 30, None),  # nothing changed since the copy
])
def test_age_of_the_last_copy(vault, copied, changed, days, expected):
    path = vault(changed)
    br.record(path, ago(copied))
    assert br.due(path, days, LONG_AGO, NOW) == expected


def test_later_is_quiet_for_a_week_and_a_new_copy_ends_it(vault, monkeypatch):
    path = vault(1)
    monkeypatch.setattr(br, "_now", lambda: NOW)
    br.later(path)
    assert br.due(path, 30, LONG_AGO, NOW + timedelta(days=6)) is None
    assert br.due(path, 30, LONG_AGO, NOW + timedelta(days=7)) == br.NONE_KNOWN
    assert br.due(path, 30, LONG_AGO, NOW - timedelta(days=1)) == br.NONE_KNOWN  # the clock was set back
    br.record(path, NOW)
    assert "later" not in json.loads(br._path().read_text(encoding="utf-8"))[br._key(path)]


def test_vaults_are_told_apart_and_only_times_are_kept(tmp_path):
    one, two = str(tmp_path / "one.vault"), str(tmp_path / "two.vault")
    br.record(one, NOW)
    assert br.last(one) == NOW and br.last(two) is None
    assert json.loads(br._path().read_text(encoding="utf-8")) == {br._key(one): {"copied": NOW.isoformat()}}


@pytest.mark.parametrize("content", ["", "[]", "nonsense", '{"KEY": 5}', '{"KEY": {"copied": 7, "later": "soon"}}'])
def test_a_damaged_file_counts_as_unknown_and_heals(vault, content):
    path = vault(1)
    br._path().write_text(content.replace("KEY", br._key(path).replace("\\", "\\\\")), encoding="utf-8")
    assert br.due(path, 30, LONG_AGO, NOW) == br.NONE_KNOWN
    br.record(path, NOW)
    assert br.last(path) == NOW


def test_a_read_only_app_folder_does_not_break_the_backup(monkeypatch):
    monkeypatch.setattr(br, "atomic_write_bytes", lambda *a, **k: (_ for _ in ()).throw(OSError("read only")))
    br.record("a.vault")


def test_a_change_during_the_copy_counts_as_changed_since(vault):
    path = vault(39.9)
    br.record(path, ago(40))
    assert br.due(path, 30, LONG_AGO, NOW) == br.OLD


def test_same_drive(tmp_path, monkeypatch):
    path = str(tmp_path / "a.vault")
    assert br.same_drive(path, str(tmp_path)) and not br.same_drive(path, str(tmp_path / "missing"))


def test_setting_survives_and_is_kept_in_range():
    assert load_settings().backup_reminder_days == 30
    save_settings(AppSettings(backup_reminder_days=90))
    assert load_settings().backup_reminder_days == 90
    assert AppSettings(backup_reminder_days="x").normalized().backup_reminder_days == 30


def test_the_command_line_backup_counts(make_vault, tmp_path, monkeypatch, capsys):
    from faraday import cli
    vm = make_vault("cli.vault")
    vm.add_entry(cred())
    vm.lock_vault()
    dest = tmp_path / "out"
    dest.mkdir()
    monkeypatch.setattr(cli, "_master_password", lambda *a, **k: b"correct horse battery staple")
    from types import SimpleNamespace
    args = SimpleNamespace(vault_path=vm.vault_path, dest=str(dest))
    assert cli.cmd_backup(args) == 0
    assert br.last(vm.vault_path) is not None
    args.dest = str(tmp_path / "nowhere" / "at" / "all" / "\0")
    before = br.last(vm.vault_path)
    assert cli.cmd_backup(args) == 1 and br.last(vm.vault_path) == before  # a failed one does not
