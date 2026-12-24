"""The offline leaked-password check: right answers, and no trust in a list that could hide a leak."""

import hashlib
import json
import random
import socket
import sys

import pytest

from faraday import breach, cli, health
from faraday.models.credential_entry import CredentialEntry
from faraday.models.wifi_entry import WifiEntry
from tests.conftest import PASSWORD


def sha(text):
    return hashlib.sha1(text.encode()).hexdigest().upper()


def make(path, passwords, extra=300, end="\r\n", last_newline=True, seed=1):
    rnd = random.Random(seed)
    lines = {sha(p): n for p, n in passwords.items()}
    lines.update({"%040X" % rnd.getrandbits(160): rnd.choice((1, 22, 9545824)) for _ in range(extra)})
    lines["00000" + "A" * 35] = 3
    lines["FFFFF" + "A" * 35] = 4
    text = end.join(f"{h}:{n}" for h, n in sorted(lines.items())) + (end if last_newline else "")
    path.write_bytes(text.encode())
    return str(path)


@pytest.mark.parametrize("end", ["\r\n", "\n"])
@pytest.mark.parametrize("last_newline", [True, False])
@pytest.mark.parametrize("extra", [0, 1, 7, 2000])
def test_every_line_is_found_and_nothing_else(tmp_path, extra, end, last_newline):
    leaked = {f"leaked{i}": i + 1 for i in range(120)}
    with breach.BreachFile(make(tmp_path / "l.txt", leaked, extra, end, last_newline)) as f:
        assert {p: f.count(p) for p in leaked} == leaked
        assert not any(f.count(f"fine{i}") for i in range(200))


def test_the_first_and_last_line_are_found(tmp_path, monkeypatch):
    path = make(tmp_path / "l.txt", {}, 50)
    lines = open(path).read().split()
    with breach.BreachFile(path) as f:
        class Fake:
            def __init__(self, digest):
                self.hexdigest = lambda: digest.lower()
        for line in lines:  # every hash in the file, by pretending a password has it
            digest, count = line.split(":")
            monkeypatch.setattr(breach.hashlib, "sha1", lambda *a, _d=digest, **k: Fake(_d))
            assert f.count("x") == int(count)


@pytest.mark.parametrize("change,problem", [
    (lambda lines: [], "empty"),
    (lambda lines: ["hello"] * 50, "SHA-1 edition"),
    (lambda lines: [x[:32] + ":1" for x in lines], "SHA-1 edition"),            # the NTLM edition
    (lambda lines: [x[:40] for x in lines], "SHA-1 edition"),
    (lambda lines: sorted(lines, key=lambda x: x[7:]), "sorted by hash"),         # ordered by something else
    (lambda lines: lines[::-1], "sorted by hash"),
    (lambda lines: lines[:len(lines) // 2], "not complete"),                      # an interrupted download
    (lambda lines: lines[len(lines) // 2:], "not complete"),
    (lambda lines: lines[:9] + ["x" * 500] + lines[10:], "SHA-1 edition")])
def test_a_list_that_could_hide_a_leak_is_refused(tmp_path, change, problem):
    path = make(tmp_path / "l.txt", {"leaked": 5}, 400)
    lines = change(open(path).read().split())
    (tmp_path / "bad.txt").write_text("".join(x + "\n" for x in lines))
    with pytest.raises(breach.BreachFileError, match=problem):
        with breach.BreachFile(str(tmp_path / "bad.txt")) as f:
            f.count("leaked")


def test_a_zip_file_is_refused(tmp_path):
    (tmp_path / "l.7z").write_bytes(random.Random(3).randbytes(50000))
    with pytest.raises(breach.BreachFileError):
        breach.BreachFile(str(tmp_path / "l.7z"))


def test_it_can_be_cancelled_and_uses_no_network(tmp_path, monkeypatch):
    path = make(tmp_path / "l.txt", {"leaked": 5})

    def no_network(*a, **k):
        raise AssertionError("network used")
    monkeypatch.setattr(socket, "socket", no_network)
    assert breach.check(path, {"leaked", "fine"}).count("leaked") == 5
    with pytest.raises(breach.Cancelled):
        breach.check(path, {"leaked"}, cancelled=lambda: True)


def test_findings_come_first_and_follow_the_password_not_the_item(tmp_path):
    path = make(tmp_path / "l.txt", {"Tr0ub4dor&3-and-more": 5, "once": 1})
    entries = [CredentialEntry(entry_id="a", username="u", password="Tr0ub4dor&3-and-more"),
               WifiEntry("Home", "once", "WPA2", entry_id="w"),
               CredentialEntry(entry_id="b", username="u", password="vK9#tq2!LmZ7xR4w")]
    result = breach.check(path, breach.passwords_of(entries))
    report = health.check(entries, breach=result)
    assert {f.entry_id: f.detail for f in report.of("breached")} == {
        "a": "Seen 5 times in known leaks", "w": "Seen once in known leaks"}
    assert health.PROBLEMS[0] == "breached" and report.unchecked == 0
    assert "Tr0ub4dor" not in repr(report) and "Tr0ub4dor" not in repr(vars(result))
    entries[0].password = "a brand new password 77"
    report = health.check(entries, breach=result)
    assert [f.entry_id for f in report.of("breached")] == ["w"] and report.unchecked == 1
    assert health.check(entries).of("breached") == [] and health.check(entries).unchecked is None


def test_the_command(make_vault, tmp_path, monkeypatch, capsys):
    vm = make_vault("cli.vault")
    vm.add_entry(CredentialEntry(entry_id="a", username="u", password="leaked-secret-value", site_note="Mail"))
    vm.lock_vault()
    path = make(tmp_path / "l.txt", {"leaked-secret-value": 1234})

    def run(*argv):
        monkeypatch.setattr(sys, "argv", ["faraday", "--vault", vm.vault_path, "health", *argv])
        monkeypatch.setattr(cli, "get_password", lambda prompt="": PASSWORD)
        return cli.main(), capsys.readouterr().out
    code, out = run("--breach-file", path)
    assert code == 0 and "breached" in out and "1,234 times" in out and "leaked-secret-value" not in out
    code, out = run("--breach-file", path, "--json")
    assert json.loads(out)["findings"][0]["kind"] == "breached"
    assert "breached" not in run()[1]
    (tmp_path / "bad.txt").write_text("nope\n")
    code, out = run("--breach-file", str(tmp_path / "bad.txt"))
    assert code == 1 and "SHA-1 edition" in out


# ---------------------------------------------------------------- lists with something missing inside

def _broken(tmp_path, change, count=30000):
    leaked = [f"leaked{i}" for i in range(1500)]
    path = make(tmp_path / "l.txt", {p: 1 for p in leaked}, count)
    lines = open(path).read().split()
    change(lines)
    (tmp_path / "bad.txt").write_text("".join(x + "\n" for x in lines))
    return str(tmp_path / "bad.txt"), leaked, {x[:40] for x in lines}


def _wrong_answers(path, leaked):
    """Passwords of the original list that are called fine, without any complaint."""
    wrong = []
    try:
        f = breach.BreachFile(path)
    except breach.BreachFileError:
        return []
    with f:
        for p in leaked:
            try:
                if not f.count(p):
                    wrong.append(p)
            except breach.BreachFileError:
                pass
    return wrong


def _hole(lines):
    del lines[10000:20000]


def _small_hole(lines):  # one failed piece of a download
    del lines[12000:12200]


def _swapped(size):
    def change(lines):
        wanted = {sha(f"leaked{i}") for i in range(1500)}
        spots = [i for i, x in enumerate(lines) if x[:40] in wanted and 5000 < i < 25000]
        for a in spots[::len(spots) // 12] if size < 50 else spots[len(spots) // 2:][:1]:
            lines[a:a + 2 * size] = lines[a + size:a + 2 * size] + lines[a:a + size]
    return change


@pytest.mark.parametrize("change", [_hole, _small_hole, _swapped(5), _swapped(60), _swapped(2000)],
                         ids=["hole", "small-hole", "swap-5", "swap-60", "swap-2000"])
def test_a_leak_is_never_called_fine_because_the_list_is_broken(tmp_path, change):
    path, leaked, present = _broken(tmp_path, change)
    assert _wrong_answers(path, leaked) == []


def test_a_whole_list_never_complains(tmp_path):
    path, leaked, _ = _broken(tmp_path, lambda lines: None)
    with breach.BreachFile(path) as f:
        assert all(f.count(p) == 1 for p in leaked)
        assert not any(f.count(f"fine{i}") for i in range(5000))


def test_a_list_far_too_small_to_be_the_real_one_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(breach, "SMALLEST", 10 ** 10)
    with pytest.raises(breach.BreachFileError, match="not complete"):
        breach.BreachFile(make(tmp_path / "l.txt", {}, 500))
