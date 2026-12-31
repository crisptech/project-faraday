"""
What two-factor QR codes say: ``otpauth://`` links, and the
``otpauth-migration://`` export of Google Authenticator.

The export is a small protobuf message in base64. The few fields it needs are
read here, with every length checked, because a QR code can come from anyone.
Error messages never hold a secret.
"""

import base64
import binascii
from dataclasses import dataclass, field
from typing import Dict, Iterable, Iterator, List, Set, Tuple, Union
from urllib.parse import parse_qs, quote, unquote, urlencode, urlparse

from .. import totp

EXPORT = "otpauth-migration://"
_ALGORITHMS = {0: "SHA1", 1: "SHA1", 2: "SHA256", 3: "SHA512"}
_DIGITS = {0: 6, 1: 6, 2: 8}
_COUNTER, _TIME = 1, 2
MAX_PARTS = 100


@dataclass(frozen=True)
class Code:
    issuer: str
    account: str
    link: str  # otpauth://, which Faraday keeps as the two-factor secret

    @property
    def name(self) -> str:
        return self.issuer or self.account or "Two-factor code"


@dataclass
class Found:
    codes: List[Code] = field(default_factory=list)
    skipped: List[str] = field(default_factory=list)       # by name, with the reason
    parts: Dict[int, Tuple[int, Set[int]]] = field(default_factory=dict)  # export id: (how many, which ones)
    exported: bool = False                                 # at least one Google Authenticator export

    @property
    def parts_wanted(self) -> int:
        return sum(size for size, _ in self.parts.values())

    @property
    def parts_missing(self) -> int:
        return sum(size - len(seen) for size, seen in self.parts.values())


# ---------------------------------------------------------------- protobuf

def _varint(data: bytes, at: int) -> Tuple[int, int]:
    value = 0
    for shift in range(0, 70, 7):
        if at >= len(data):
            break
        byte = data[at]
        at += 1
        value |= (byte & 0x7F) << shift
        if not byte & 0x80:
            return value & 0xFFFFFFFFFFFFFFFF, at
    raise ValueError("cut off")


def _fields(data: bytes) -> Iterator[Tuple[int, Union[int, bytes]]]:
    """(number, value) of each field in a protobuf message. Raises ValueError if it is damaged."""
    at = 0
    while at < len(data):
        key, at = _varint(data, at)
        number, wire = key >> 3, key & 7
        if wire == 0:
            value, at = _varint(data, at)
        else:
            if wire == 2:
                length, at = _varint(data, at)
            elif wire in (1, 5):
                length = 8 if wire == 1 else 4
            else:
                raise ValueError("unknown kind of field")
            if number == 0 or length > len(data) - at:
                raise ValueError("cut off")
            value, at = data[at:at + length], at + length
        yield number, value


def _number(value) -> int:
    if not isinstance(value, int):
        raise ValueError("not a number")
    return value


def _bytes(value) -> bytes:
    if not isinstance(value, bytes):
        raise ValueError("not text")
    return value


def _text(value) -> str:
    return clean(_bytes(value).decode("utf-8", errors="replace"))


# ---------------------------------------------------------------- codes

def clean(text: str) -> str:
    """A name from a QR code on one line, without control characters, and not endless."""
    return " ".join("".join(c if c.isprintable() else " " for c in text).split())[:200]


def _split(label: str, issuer: str) -> Tuple[str, str]:
    """(issuer, account) from "Issuer:account", where the issuer can also be given on its own."""
    before, colon, after = label.partition(":")
    if not colon:
        return issuer, label.strip()
    if issuer and before.strip().lower() != issuer.lower():
        return issuer, label.strip()  # the colon is part of the account
    return issuer or before.strip(), after.strip()


def _link(secret: bytes, issuer: str, account: str, algorithm: str, digits: int) -> str:
    query = {"secret": base64.b32encode(secret).decode("ascii").rstrip("=")}
    if issuer:
        query["issuer"] = issuer
    if algorithm != "SHA1":
        query["algorithm"] = algorithm
    if digits != 6:
        query["digits"] = str(digits)
    label = f"{quote(issuer, safe='')}:{quote(account, safe='@')}" if issuer else quote(account, safe="@")
    return f"otpauth://totp/{label}?{urlencode(query, quote_via=quote)}"


def _exported_code(data: bytes, found: Found) -> None:
    secret, label, issuer = b"", "", ""
    algorithm = digits = kind = 0
    for number, value in _fields(data):
        if number == 1:
            secret = _bytes(value)
        elif number == 2:
            label = _text(value)
        elif number == 3:
            issuer = _text(value)
        elif number == 4:
            algorithm = _number(value)
        elif number == 5:
            digits = _number(value)
        elif number == 6:
            kind = _number(value)
    issuer, account = _split(label, issuer)
    name = issuer or account or "A code without a name"
    if account and account != name:
        name = f"{name} ({account})"
    if kind == _COUNTER:
        found.skipped.append(f"{name}: counter-based codes are not supported")
    elif not secret or kind != _TIME or algorithm not in _ALGORITHMS or digits not in _DIGITS:
        found.skipped.append(f"{name}: its settings are not supported")
    else:
        found.codes.append(Code(issuer, account,
                                _link(secret, issuer, account, _ALGORITHMS[algorithm], _DIGITS[digits])))


def _read_export(text: str, found: Found) -> None:
    damaged = ValueError("This Google Authenticator export is damaged. Take the picture again.")
    try:
        # A plus sign stands for itself here, but parse_qs would make it a space.
        data = parse_qs(urlparse(text).query.replace("+", "%2B"))["data"][0]
        data = data.replace("-", "+").replace("_", "/")
        raw = base64.b64decode(data + "=" * (-len(data) % 4), validate=True)
        size, index, batch = 1, 0, 0
        part = Found()
        for number, value in _fields(raw):
            if number == 1:
                _exported_code(_bytes(value), part)
            elif number == 3:
                size = _number(value)
            elif number == 4:
                index = _number(value)
            elif number == 5:
                batch = _number(value)
    except (ValueError, KeyError, binascii.Error):
        raise damaged from None
    size = max(size, 1)
    if size > MAX_PARTS or index >= size or not (part.codes or part.skipped):
        raise damaged
    found.exported = True
    wanted, seen = found.parts.get(batch, (size, set()))
    if index in seen:
        return  # the same picture twice
    found.parts[batch] = (max(wanted, size), seen | {index})
    found.codes += part.codes
    found.skipped += part.skipped


def _read_link(text: str, found: Found) -> None:
    uri = urlparse(text)
    label = clean(unquote(uri.path.lstrip("/")))
    issuer = clean((parse_qs(uri.query).get("issuer") or [""])[0])
    issuer, account = _split(label, issuer)
    code = Code(issuer, account, text.strip())
    problem = totp.validation_error(text)
    if uri.netloc.lower() == "hotp":
        found.skipped.append(f"{code.name}: counter-based codes are not supported")
    elif problem:
        found.skipped.append(f"{code.name}: its settings are not supported")
    else:
        found.codes.append(code)


def read(texts: Iterable[str]) -> Found:
    """The two-factor codes in what QR codes say. Raises ValueError for a damaged export; other QR codes are ignored."""
    found = Found()
    for text in dict.fromkeys(t.strip() for t in texts):
        kind = text[:len(EXPORT)].lower()
        try:
            if kind == EXPORT:
                _read_export(text, found)
            elif kind.startswith("otpauth://"):
                _read_link(text, found)
        except ValueError as exc:
            raise exc if "Google Authenticator" in str(exc) else ValueError(
                "This two-factor QR code is damaged. Take the picture again.") from None
    return found
