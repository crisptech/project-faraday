"""Two-factor QR codes: Google Authenticator exports, otpauth:// links, and data that is damaged on purpose."""

import base64
import random

import pytest

from faraday import totp
from faraday.models.credential_entry import CredentialEntry
from faraday.models.two_factor_entry import TwoFactorEntry
from faraday.models.merge import same_totp
from faraday.transfer import authenticator, importers
from tests.qr_pictures import LINK, SECRET, account, export, message

HELLO = base64.b32encode(b"Hello!\xde\xad\xbe\xef").decode()


def test_an_export_becomes_links_that_make_the_right_codes():
    rfc = b"12345678901234567890"
    found = authenticator.read([export(account(), account(rfc, "bob", "Mail", digits=2))])
    assert found.exported and not found.skipped and found.parts_missing == 0
    shop, mail = found.codes
    assert (shop.issuer, shop.account) == ("Shop", "ann@example.com") and same_totp(shop.link, HELLO)
    # RFC 6238, appendix B
    assert [totp.code(totp.parse(mail.link), at) for at in (59, 1111111109, 2000000000)] == [
        "94287082", "07081804", "69279037"]


@pytest.mark.parametrize("number,name,secret,expected", [
    (2, "SHA256", b"12345678901234567890123456789012", "46119246"),
    (3, "SHA512", b"1234567890123456789012345678901234567890123456789012345678901234", "90693936")])
def test_other_algorithms(number, name, secret, expected):
    [code] = authenticator.read([export(account(secret, algorithm=number, digits=2))]).codes
    params = totp.parse(code.link)
    assert params.algorithm == name and totp.code(params, 59) == expected


def test_names_with_a_colon_and_odd_characters():
    codes = authenticator.read([export(account(name="Shop:ann"), account(name="Mail:bob", issuer=""),
                                       account(name="a:b", issuer="Other"), account(name="", issuer=""),
                                       account(name="evil\nname\u202e", issuer="Café & Co/50%"))]).codes
    assert [(c.issuer, c.account, c.name) for c in codes] == [
        ("Shop", "ann", "Shop"), ("Mail", "bob", "Mail"), ("Other", "a:b", "Other"), ("", "", "Two-factor code"),
        ("Café & Co/50%", "evil name", "Café & Co/50%")]
    for code in codes:
        params = totp.parse(code.link)
        assert params.issuer == code.issuer and params.account.strip() == code.account


def test_counter_based_and_unknown_kinds_are_named_and_left_out():
    found = authenticator.read([export(account(name="old", kind=1), account(issuer="Bank", algorithm=4),
                                       account(issuer="Odd", digits=9), account(issuer="New", kind=0),
                                       account(b"", issuer="Empty"), account())])
    assert [c.issuer for c in found.codes] == ["Shop"]
    assert [s.split(":")[0] for s in found.skipped] == [
        "Shop (old)", "Bank (ann@example.com)", "Odd (ann@example.com)", "New (ann@example.com)", "Empty (ann@example.com)"]
    assert "counter-based" in found.skipped[0]
    link = authenticator.read([LINK.replace("totp", "hotp") + "&counter=1"])
    assert not link.codes and "counter-based" in link.skipped[0]


def test_an_export_in_several_parts():
    parts = [export(account(bytes([i]) * 10, f"user{i}"), size=3, index=i) for i in range(3)]
    whole = importers.from_qr(parts + parts[:1], [])
    assert len(whole.entries) == 3 and not whole.warning and not whole.duplicates
    some = importers.from_qr(parts[::2], [])
    assert len(some.entries) == 2 and some.warning.startswith("This is 2 of 3 QR codes")
    other = authenticator.read([parts[0], export(account(b"x" * 10), size=2, index=0, batch=5)])
    assert (other.parts_wanted, other.parts_missing) == (5, 3)


def test_items_from_codes_and_duplicates():
    login = CredentialEntry("ann", "pw", totp_secret=HELLO.lower())
    result = importers.from_qr([export(account(), account(b"a" * 10, "ann", "Git"), account(b"b" * 10, "bob", "Git"))],
                               [login])
    assert result.format == "authenticator" and len(result.duplicates) == 1  # the login has it, written differently
    assert [(e.service_name, e.site_note) for e in result.entries] == [("Git", "ann"), ("Git", "bob")]
    single = importers.from_qr([LINK], [])
    [item] = single.entries
    assert single.format == "qr" and (item.service_name, item.site_note, item.totp_secret) == ("Shop", "ann@example.com", LINK)
    with pytest.raises(ValueError, match="not a two-factor code"):
        importers.from_qr(["https://example.com"], [])


def _logins(*names, **more):
    return [CredentialEntry(n, f"Zq8!vR2#pLm9w{n}", "https://git.example", site_note="Git", **more) for n in names]


def test_vault_health_knows_the_codes_of_two_accounts_at_one_site():
    from faraday import health
    logins = _logins("ann", "bob", "cy")
    codes = importers.from_qr([export(account(b"a" * 10, "ann", "Git"), account(b"b" * 10, "Bob", "Git"))], logins).entries
    found = health.check(logins + codes).of("no_2fa")
    assert [f.entry_id for f in found] == [logins[2].entry_id]  # only the one that has none
    [other] = importers.from_qr([export(account(name="ann@example.com", issuer="Git"))], []).entries
    assert not health.check(logins[:1] + [other]).of("no_2fa")  # the site writes the account in another way
    nameless = TwoFactorEntry("Git", [], SECRET)  # says nothing about the account, so it may be anyone's
    assert not health.check(_logins("", "ann") + [nameless]).of("no_2fa")


def test_codes_are_matched_to_logins_only_when_there_is_no_doubt():
    texts = [export(account(b"a" * 10, "ann", "Git"), account(b"b" * 10, "BOB", "git.example"), account(b"c" * 10, "cy", "Mail"),
                    account(b"d" * 10, "", "Git"), account(b"e" * 10, "twice", "Git"), account(b"f" * 10, "full", "Git"),
                    account(b"g" * 10, "two", "Git"), account(b"h" * 10, "two", "Git", digits=2))]
    logins = _logins("ann", "bob", "cy", "", "twice", "twice", "two") + _logins("full", totp_secret=SECRET)
    result = importers.from_qr(texts, logins)
    assert len(result.entries) == 8
    by_id = {e.entry_id: e.site_note for e in result.entries}
    assert {by_id[new]: old for new, old in result.matches.items()} == {
        "ann": logins[0].entry_id, "BOB": logins[1].entry_id}


@pytest.mark.parametrize("bad", [
    "otpauth-migration://offline", "otpauth-migration://offline?data=", "otpauth-migration://offline?data=%%%",
    export(account())[:-9], export(), export(account(), size=5000), export(account(), size=2, index=2),
    "otpauth-migration://offline?data=" + base64.b64encode(message((1, 5))).decode(),
    "otpauth-migration://offline?data=" + base64.b64encode(b"\x0a\xff\xff\xff\xff\xff\xff\xff\xff\x7f").decode()])
def test_a_damaged_export_is_refused_without_repeating_it(bad):
    with pytest.raises(ValueError) as caught:
        authenticator.read([bad])
    assert str(caught.value) == "This Google Authenticator export is damaged. Take the picture again."


def test_random_data_never_crashes_it():
    rng = random.Random(4500)
    good = base64.b64decode(export(account(), account(b"k" * 20)).partition("data=")[2].replace("%2B", "+")
                            .replace("%2F", "/").replace("%3D", "="))
    refused = 0
    for i in range(10_000):
        data = bytearray(good if i % 2 else rng.randbytes(rng.randrange(120)))
        for _ in range(rng.randrange(1, 6)):
            if data:
                data[rng.randrange(len(data))] = rng.randrange(256)
        try:
            for code in authenticator.read(["otpauth-migration://offline?data="
                                            + base64.urlsafe_b64encode(bytes(data)).decode()]).codes:
                assert totp.is_valid(code.link)
        except ValueError as exc:
            assert str(exc).startswith("This Google Authenticator export is damaged")
            refused += 1
    assert refused > 1000


@pytest.mark.parametrize("link", ["otpauth://[", f"otpauth://totp/x?secret={SECRET}&digits=abc",
                                  f"otpauth://totp/x?secret={SECRET}&period=0", "otpauth://totp/x?secret=???", "otpauth://"])
def test_a_bad_link_never_repeats_the_secret(link):
    try:
        found = authenticator.read([link])
        assert not found.codes and found.skipped
        text = " ".join(found.skipped)
    except ValueError as exc:
        text = str(exc)
    assert SECRET not in text and "???" not in text


# Exports and their secrets as other projects published them, so not made by the code under test.
@pytest.mark.parametrize("text,expected,skipped", [
    ("otpauth-migration://offline?data=CjEKCkhlbGxvId6tvu8SGEV4YW1wbGU6YWxpY2VAZ29vZ2xlLmNvbRoHRXhhbXBsZTAC",
     [("Example", "alice@google.com", "JBSWY3DPEHPK3PXP")], 0),  # github.com/dim13/otpauth
    ("otpauth-migration://offline?data=CjUKEPqlBekzoNEukL7qlsjBCDYSDnBpQHJhc3BiZXJyeXBpGgtyYXNwYmVycnlwaSABKAEwAhABGAEg"
     "ACjr4JKK%2B%2F%2F%2F%2F%2F8B",
     [("raspberrypi", "pi@raspberrypi", "7KSQL2JTUDIS5EF65KLMRQIIGY")], 0),  # github.com/scito/extract_otp_secrets
    ("otpauth-migration://offline?data=CiUKEPqlBekzoNEukL7qlsjBCDYSCWhvdHAgZGVtbyABKAEwATgEEAEYASAAKNuv15j6%2F%2F%2F%2F"
     "%2FwE%3D", [], 1)])  # the same, counter-based
def test_published_exports(text, expected, skipped):
    found = authenticator.read([text])
    assert [(c.issuer, c.account) for c in found.codes] == [e[:2] for e in expected]
    assert all(same_totp(c.link, e[2]) for c, e in zip(found.codes, expected)) and len(found.skipped) == skipped
