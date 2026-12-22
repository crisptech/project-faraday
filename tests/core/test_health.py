"""Offline health checks: findings carry entry ids, never secret values."""

from datetime import date, datetime

from faraday import health
from faraday.generator.common import is_common
from faraday.generator.password import PassphraseGenerator, PasswordGenerator, estimate_entropy, strength_label
from faraday.models.card_entry import CardEntry
from faraday.models.credential_entry import CredentialEntry
from faraday.models.two_factor_entry import TwoFactorEntry
from faraday.models.wifi_entry import WifiEntry

NOW = datetime(2026, 12, 22)
GOOD = "vK9#tq2!LmZ7xR4w"


def login(entry_id, password=GOOD, modified=NOW, **kw):
    return CredentialEntry("alice", password, entry_id=entry_id, modified=modified, created=modified, **kw)


def ids(report, kind):
    return [f.entry_id for f in report.of(kind)]


def test_common_passwords_and_their_disguises():
    for bad in ("password", "Password123!", "P@ssw0rd", "qwerty2024", "Summer2025!", "iloveyou", "123456789",
                "aaaaaaaa", "letmein1", "Dragon99", "1q2w3e4r"):
        assert is_common(bad), bad
        assert strength_label(estimate_entropy(bad)) == "Weak", bad
    for fine in (GOOD, "Mango-River-Cactus-Lantern7", "password-river-cactus-lantern", ""):
        assert not is_common(fine), fine


def test_generated_passwords_are_never_called_common():
    assert not any(is_common(PasswordGenerator(length=12).generate()) for _ in range(2000))
    assert not any(is_common(PassphraseGenerator(words=4).generate()) for _ in range(500))


def test_weak_and_reused():
    r = health.check([login("a", "abc"), login("b"), login("c"), WifiEntry("Home", GOOD, "WPA2", entry_id="w"),
                      login("d", "Password123!")], now=NOW)
    assert set(ids(r, "weak")) == {"a", "d"}
    assert set(ids(r, "reused")) == {"b", "c", "w"}
    assert r.passwords == 5


def test_old_uses_the_password_date_not_the_edit_date():
    fresh, stale, unknown = login("fresh"), login("stale", "Zq8!mmLp0-Tr"), login("unk", "Bq8!mmLp0-Tr", datetime(2024, 1, 1))
    stale.password_changed = "2025-01-01T00:00:00"
    assert set(ids(health.check([fresh, stale, unknown], now=NOW), "old")) == {"stale", "unk"}


def test_cards_are_valid_through_their_month():
    def card(entry_id, month, year):
        return CardEntry("A", "4111111111111111", month, year, "1", "", entry_id=entry_id)
    r = health.check([card("gone", 11, 2026), card("this", 12, 2026), card("soon", 1, 2027), card("ok", 6, 2029)],
                     now=NOW)
    assert ids(r, "expired") == ["gone"] and set(ids(r, "expiring")) == {"this", "soon"}


def test_missing_2fa_knows_about_separate_two_factor_items():
    entries = [login("has", totp_secret="JBSWY3DPEHPK3PXP", site_note="a"), login("paired", site_note="GitHub"),
               login("host", url="https://www.gitlab.com/x", site_note="Code"), login("none", site_note="Forum"),
               TwoFactorEntry("github", [], "JBSWY3DPEHPK3PXP"), TwoFactorEntry("GitLab", [], "JBSWY3DPEHPK3PXP")]
    r = health.check(entries, now=NOW)
    assert ids(r, "no_2fa") == ["none"]
    assert "no_2fa" not in health.PROBLEMS  # a suggestion, not a problem


def test_findings_hold_no_secrets():
    r = health.check([login("a", "abc"), login("b", "abc")], now=NOW)
    assert "abc" not in repr(r)
    assert r.kinds_for("a") == {"weak", "reused", "no_2fa"} and r.problem_count == 2


def test_only_checks_what_it_is_given():
    assert health.check([], now=NOW).problem_count == 0
    assert date(2026, 12, 22) == NOW.date()
