"""
Read exports from other password managers into Faraday entries.

Supported:
* Bitwarden: unencrypted ``.json`` and ``.csv`` exports
* KeePass 2: ``.xml`` export and ``.csv`` export
* KeePassXC: ``.csv`` export
* Chrome, Edge and other Chromium browsers, Firefox, Apple Passwords, 1Password,
  LastPass, Dashlane and Proton Pass: ``.csv`` exports
* Any other ``.csv`` file whose first line names a password column
* Faraday: ``.faraday`` encrypted archives and other ``.vault`` files (need their password)
* Two-factor QR codes, also from Google Authenticator's export: ``from_qr``, once their pictures are read

Nothing is dropped without saying so. A value Faraday has no field for goes
into the item's notes, and what cannot be imported at all is listed in
``ImportResult.skipped`` (whole items) or ``ImportResult.stays`` (parts of one).

Nothing here writes anywhere; ``load`` returns a preview the caller confirms
before anything is added to the vault.
"""

import csv
import io
import json
import os
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Dict, Iterable, List, Optional, Tuple
from urllib.parse import urlparse

from ..models.card_entry import CardEntry
from ..health import site_names
from ..models.credential_entry import PASSWORD_HISTORY_LIMIT, CredentialEntry
from ..models.entry import BaseEntry, clean_tags, is_iso_time
from ..models.identity_entry import IdentityEntry
from ..models.secure_note_entry import SecureNoteEntry
from ..models.two_factor_entry import TwoFactorEntry
from ..totp import fingerprint
from . import authenticator

FORMATS = {
    "bitwarden_json": "Bitwarden (.json)",
    "bitwarden_csv": "Bitwarden (.csv)",
    "keepass_xml": "KeePass 2 (.xml)",
    "keepass_csv": "KeePass or KeePassXC (.csv)",
    "chrome_csv": "Chrome, Edge or another Chromium browser (.csv)",
    "firefox_csv": "Firefox (.csv)",
    "apple_csv": "Apple Passwords (.csv)",
    "onepassword_csv": "1Password (.csv)",
    "lastpass_csv": "LastPass (.csv)",
    "dashlane_csv": "Dashlane (.csv)",
    "proton_csv": "Proton Pass (.csv)",
    "other_csv": "Other CSV file",
    "faraday": "Faraday archive or vault",
    "authenticator": "Google Authenticator export",
    "qr": "Two-factor QR code",
}
PROGRAMS = ("Bitwarden, KeePass, KeePassXC, Chrome, Edge, Firefox, Apple Passwords, 1Password, LastPass, Dashlane "
            "or Proton Pass")
PICTURES = "*.png *.jpg *.jpeg *.bmp *.webp *.gif *.heic *.heif"  # the last two only to say what to do with them
FILE_FILTER = (f"Supported exports (*.json *.csv *.xml *.faraday *.vault {PICTURES});;"
               "Browsers and password managers (*.csv *.json *.xml);;Faraday (*.faraday *.vault);;"
               f"Pictures of QR codes ({PICTURES});;All files (*)")


class NeedsPassword(Exception):
    """The file is a Faraday archive or vault; call load() again with its password."""


@dataclass
class ImportResult:
    format: str
    entries: List[BaseEntry] = field(default_factory=list)
    attachments: Dict[str, bytes] = field(default_factory=dict)
    skipped: List[str] = field(default_factory=list)
    duplicates: List[BaseEntry] = field(default_factory=list)
    stays: List[str] = field(default_factory=list)  # parts of imported items that are only in the export
    warning: str = ""                               # shown before anything is imported
    matches: Dict[str, str] = field(default_factory=dict)  # two-factor item id: id of the login it belongs to

    def counts(self) -> Dict[str, int]:
        out: Dict[str, int] = {}
        for e in self.entries:
            out[e.get_entry_type()] = out.get(e.get_entry_type(), 0) + 1
        return out

    def carries(self) -> Dict[str, int]:
        """How many items bring notes, two-factor codes, tags or a favourite mark."""
        return {
            "notes": sum(1 for e in self.entries if getattr(e, "notes", "")),
            "codes": sum(1 for e in self.entries if getattr(e, "totp_secret", "")),
            "tags": sum(1 for e in self.entries if e.tags),
            "favourites": sum(1 for e in self.entries if e.favorite),
        }


# ---------------------------------------------------------------- helpers

def _s(value) -> str:
    return "" if value is None else str(value).strip()


def _secret(value) -> str:
    """A secret exactly as exported: spaces at either end can be part of it."""
    return "" if value is None else str(value)


def _host(url: str) -> str:
    try:
        host = urlparse(url if "://" in url else f"https://{url}").hostname or ""
    except ValueError:
        return ""
    return host[4:] if host.startswith("www.") else host


def _login(name: str, username: str, password: str, url: str, notes: str, totp: str,
           result: ImportResult) -> Optional[BaseEntry]:
    title = name or _host(url) or username
    if not (username or password or totp):
        if not (notes or title):
            return None  # nothing in it
        content = "\n".join(filter(None, [notes, f"Address: {url}" if url else ""]))
        entry: BaseEntry = SecureNoteEntry(content=content or "(empty)", title=title or "Imported note")
    else:
        entry = CredentialEntry(username=username, password=password, url=url, notes=notes,
                                totp_secret=totp, site_note=title)
    result.entries.append(entry)
    return entry


def _mark(entry: Optional[BaseEntry], tags: Iterable[str], favorite: bool) -> None:
    """Set the tags and the favourite mark. A folder path stays one tag; a comma would split it when edited."""
    if entry is None:
        return
    entry.tags = clean_tags([tag.replace(",", " ") for tag in tags]) or None
    entry.favorite = True if favorite else None


def _split_urls(text: str) -> Tuple[str, List[str]]:
    """The first address, and the others in the same cell."""
    first, *others = re.split(r"\s*,\s*(?=[A-Za-z][\w+.-]*://)", text)
    return first, others


def _iso_time(text: str) -> str:
    """The way Faraday stores times: UTC, without a time zone. Now, if there is no usable time."""
    text = re.sub(r"\.\d+", "", _s(text)).replace("Z", "+00:00")
    when = datetime.fromisoformat(text) if is_iso_time(text) else datetime.now(timezone.utc)
    return (when.astimezone(timezone.utc).replace(tzinfo=None) if when.tzinfo else when).isoformat()


def _set_history(entry: Optional[BaseEntry], old: Iterable[Tuple[str, str]]) -> None:
    """Keep earlier passwords, given as (password, time) in any order. Times are when they were last in use."""
    if not isinstance(entry, CredentialEntry):
        return
    history, seen = [], {entry.password, ""}
    for password, when in sorted(((p, _iso_time(w)) for p, w in old), key=lambda h: h[1], reverse=True):
        if password not in seen:
            seen.add(password)
            history.append({"password": password, "changed": when})
    entry.password_history = history[:PASSWORD_HISTORY_LIMIT] or None


# ---------------------------------------------------------------- which program wrote it

# Columns that only that program writes together, most telling first. Names are lower case.
_SIGNATURES = (
    ("bitwarden_csv", {"login_username", "login_password"}),
    ("firefox_csv", {"url", "username", "password", "formactionorigin"}),
    ("lastpass_csv", {"url", "username", "password", "extra", "grouping"}),
    ("dashlane_csv", {"title", "username", "username2", "password", "note"}),
    ("proton_csv", {"type", "name", "note", "password", "createtime"}),
    ("onepassword_csv", {"title", "username", "password", "archived"}),
    ("apple_csv", {"title", "url", "username", "password", "otpauth"}),
    ("keepass_csv", {"group", "title", "username", "password"}),
    ("keepass_csv", {"account", "login name", "password"}),
)
_CHROME = {"name", "url", "username", "password", "note"}


def _header(line: List[str]) -> List[str]:
    return [cell.strip().lower() for cell in line]


def _detect_csv(header: List[str]) -> str:
    names = set(header)
    for fmt, needed in _SIGNATURES:
        if needed <= names:
            return fmt
    if _CHROME - {"note"} <= names <= _CHROME:
        return "chrome_csv"
    if names == {"title", "note"}:
        return "dashlane_csv"  # its secure notes come in a file of their own
    return "other_csv"


def _detect(path: str, head: str) -> str:
    ext = os.path.splitext(path)[1].lower()
    if ext in (".faraday", ".vault"):
        return "faraday"
    if ext == ".json" or head.lstrip().startswith("{"):
        return "bitwarden_json"
    if ext == ".xml" or head.lstrip().startswith("<"):
        return "keepass_xml"
    try:
        first = next(csv.reader(io.StringIO(head)), [])
    except csv.Error:  # Python 3.10 refuses some files already here
        raise _not_an_export() from None
    return _detect_csv(_header(first))


def _not_an_export() -> ValueError:
    return ValueError("This file is not an export Faraday can read. It reads pictures of two-factor QR codes, "
                      f"and exports from {PROGRAMS}.")


# ---------------------------------------------------------------- Bitwarden

def _bitwarden_json(text: str, result: ImportResult) -> None:
    data = json.loads(text)
    if data.get("encrypted"):
        raise ValueError("This is an encrypted Bitwarden export. Export again as unencrypted JSON, "
                         "import it, then delete the export file.")
    groups = {g.get("id"): _s(g.get("name")) for key in ("folders", "collections") for g in data.get(key) or []}
    for item in data.get("items") or []:
        before = len(result.entries)
        _bitwarden_item(item, result)
        entry = result.entries[-1] if len(result.entries) > before else None
        _mark(entry, [groups.get(i, "") for i in (item.get("folderId"), *(item.get("collectionIds") or []))],
              item.get("favorite") is True)
        _set_history(entry, [(_secret(h.get("password")), h.get("lastUsedDate"))
                             for h in item.get("passwordHistory") or []])


def _bitwarden_item(item: dict, result: ImportResult) -> None:
    name, notes, kind = _s(item.get("name")), _s(item.get("notes")), item.get("type")
    extra = [f"{_s(f.get('name')) or 'Field'}: {_s(f.get('value'))}" for f in item.get("fields") or []
             if f.get("name") or f.get("value")]
    if extra:
        notes = "\n".join(filter(None, [notes, *extra]))
    if kind == 1:
        login = item.get("login") or {}
        uris = login.get("uris") or []
        url, *others = [_s(u.get("uri")) for u in uris if _s(u.get("uri"))] or [""]
        notes = "\n".join(filter(None, [notes, *(f"Address: {u}" for u in others)]))
        if login.get("fido2Credentials"):
            result.stays.append(f"The passkey of '{name}'")
        _login(name, _s(login.get("username")), _secret(login.get("password")), url, notes,
               _s(login.get("totp")), result)
    elif kind == 2:
        result.entries.append(SecureNoteEntry(content=notes or "(empty)", title=name))
    elif kind == 3:
        card = item.get("card") or {}
        number = _s(card.get("number"))
        if not number:
            result.skipped.append(f"Card '{name}' has no number")
            return
        try:
            month, year = int(_s(card.get("expMonth")) or 1), int(_s(card.get("expYear")) or 2000)
        except ValueError:
            month, year = 1, 2000
        if year < 100:
            year += 2000
        result.entries.append(CardEntry(cardholder_name=_s(card.get("cardholderName")), card_number=number,
                                        expiration_month=month, expiration_year=year, cvv=_s(card.get("code")),
                                        billing_zip="", site_note="\n".join(filter(None, [name, notes]))))
    elif kind == 4:
        ident = item.get("identity") or {}
        full = " ".join(filter(None, (_s(ident.get(k)) for k in ("title", "firstName", "middleName", "lastName"))))
        address = "\n".join(filter(None, [
            _s(ident.get("address1")), _s(ident.get("address2")), _s(ident.get("address3")),
            " ".join(filter(None, (_s(ident.get("city")), _s(ident.get("state")), _s(ident.get("postalCode"))))),
            _s(ident.get("country"))]))
        others = [f"{label}: {_s(ident.get(k))}" for k, label in
                  (("company", "Company"), ("username", "Username"), ("passportNumber", "Passport"),
                   ("licenseNumber", "Licence")) if _s(ident.get(k))]
        result.entries.append(IdentityEntry(
            full_name=full or name, address=address, phone=_s(ident.get("phone")), date_of_birth="",
            email=_s(ident.get("email")), social_security_number=_s(ident.get("ssn")),
            site_note="\n".join(filter(None, [name if full else "", notes, *others]))))
    else:
        result.skipped.append(f"'{name}' has an item type Faraday does not import")


# ---------------------------------------------------------------- CSV files

# What a column holds, whichever program wrote it. Columns not listed here go into the notes under their own name.
_COLUMNS = {
    "title": ("title", "account", "name", "site name"),
    "username": ("username", "user name", "login name", "login_username", "login"),
    "email": ("email",),
    "password": ("password", "login_password"),
    "url": ("url", "web site", "website", "login_uri"),
    "notes": ("notes", "comments", "note", "extra"),
    "fields": ("fields",),
    "totp": ("totp", "otp", "otpauth", "otpsecret", "otpurl", "one-time password", "login_totp"),
    "folder": ("group", "grouping", "folder", "category", "vault"),
    "tags": ("tags",),
    "favorite": ("favorite", "favourite", "fav"),
    "type": ("type",),
}
_ROLES = {name: role for role, names in _COLUMNS.items() for name in names}

# Columns that mean nothing outside the program that wrote them.
_LEFT_OUT = {
    "firefox_csv": {"formactionorigin", "guid", "timecreated", "timelastused", "timepasswordchanged"},
    "proton_csv": {"createtime", "modifytime"},
    "keepass_csv": {"icon", "last modified", "created"},
    "bitwarden_csv": {"reprompt"},
}
_NO = ("", "0", "false", "no")


def _read_csv(text: str, fmt: str, result: ImportResult) -> None:
    rows = list(csv.reader(io.StringIO(text)))
    labels = [cell.strip() for cell in rows[0]] if rows else []
    header = _header(labels)
    if not {"password", "login_password"} & set(header) and fmt != "dashlane_csv":
        raise ValueError(f"This CSV file has no password column. Faraday reads exports from {PROGRAMS}.")
    left_out = _LEFT_OUT.get(fmt, set())
    for row in rows[1:]:
        got: Dict[str, str] = {}
        tags: List[str] = []
        lines: List[str] = []
        favorite = False
        for i, cell in enumerate(row):
            name = header[i] if i < len(header) else ""
            label = labels[i] if i < len(labels) and labels[i] else "More"
            role, value = _ROLES.get(name), cell.strip()
            if name in left_out or not (cell if role == "password" else value):
                continue
            if role == "folder":
                tags.append(_folder(value, fmt))
            elif role == "tags":
                tags += re.split("[;,]", value)
            elif role == "favorite" and value.lower() in (*_NO, "1", "true", "yes"):
                favorite = value.lower() not in _NO
            elif name == "archived" and value.lower() in _NO:
                continue
            elif role and role != "favorite" and role not in got:
                got[role] = cell if role == "password" else value
            else:
                lines.append(f"{label}: {value}")
        if not (got or lines):
            continue  # a blank line
        if fmt == "keepass_csv" and any("recycle bin" in tag.lower() for tag in tags):
            continue
        _mark(_csv_item(got, lines, fmt, result), tags, favorite)


def _folder(path: str, fmt: str) -> str:
    """A folder path as one tag. KeePass starts every path with the name of the whole file."""
    if fmt == "keepass_csv":
        return path.partition("/")[2]
    return "" if path == "(none)" else path.replace("\\", "/")


def _csv_item(got: Dict[str, str], lines: List[str], fmt: str, result: ImportResult) -> Optional[BaseEntry]:
    get = lambda role: got.get(role, "")  # noqa: E731
    url, others = _split_urls(get("url"))
    kind = get("type").lower() if fmt in ("bitwarden_csv", "proton_csv") else ""
    note = kind not in ("", "login")
    if fmt == "lastpass_csv" and url in ("http://sn", "http://"):  # how LastPass marks a secure note, and no address
        note, url = url == "http://sn", ""
    if fmt == "dashlane_csv" and set(got) <= {"title", "notes"}:
        note = True
    if get("type") and not kind:
        lines = [f"Type: {get('type')}", *lines]
    username, email = get("username"), get("email")
    if email and not username and not note:
        username = email
    elif email:
        lines = [f"Email: {email}", *lines]
    lines = [get("notes"), get("fields"), *(f"Address: {u}" for u in others), *lines]
    if note:
        lines += [f"{label}: {value}" for label, value in
                  (("Username", username), ("Password", get("password")), ("Address", url),
                   ("Two-factor secret", get("totp"))) if value]
        entry = SecureNoteEntry(content="\n".join(filter(None, lines)) or "(empty)",
                                title=get("title") or "Imported note")
        result.entries.append(entry)
        return entry
    return _login(get("title"), username, get("password"), url, "\n".join(filter(None, lines)), get("totp"), result)


# ---------------------------------------------------------------- KeePass XML

_XML_KEYS = {"title", "username", "password", "url", "notes"}
_XML_TOTP = ("otp", "totp seed", "timeotp-secret-base32")


def _keepass_xml(text: str, result: ImportResult) -> None:
    root = ET.fromstring(text)
    top = root.find("Root")
    if top is None:
        raise ValueError("This XML file does not look like a KeePass 2 export")

    def strings(entry) -> Dict[str, Tuple[str, str]]:
        """{key in lower case: (key, value)}"""
        found = ((_s(s.findtext("Key")), s.findtext("Value") or "") for s in entry.findall("String"))
        return {key.lower(): (key, value) for key, value in found}

    def walk(group, in_bin: bool, path: str):
        in_bin = in_bin or _s(group.findtext("Name")).lower() == "recycle bin"
        for entry in group.findall("Entry"):  # direct children only; <History> holds earlier versions
            if in_bin:
                continue
            values = strings(entry)
            get = lambda key: values.get(key, ("", ""))[1]  # noqa: E731
            totp_key = next((k for k in _XML_TOTP if _s(get(k))), "")
            lines = [f"{key}: {value.strip()}" for lower, (key, value) in values.items()
                     if lower not in _XML_KEYS and lower != totp_key and value.strip()
                     and (lower, value) != ("totp settings", "30;6")]
            if _s(entry.findtext("Times/Expires")).lower() == "true":
                lines.append(f"Expires: {_s(entry.findtext('Times/ExpiryTime'))[:10]}")
            item = _login(_s(get("title")), _s(get("username")), get("password"), _s(get("url")),
                          "\n".join(filter(None, [get("notes").strip(), *lines])), _s(get(totp_key)), result)
            _mark(item, [path, *re.split("[;,]", entry.findtext("Tags") or "")], False)
            _set_history(item, [(strings(old).get("password", ("", ""))[1],
                                 old.findtext("Times/LastModificationTime") or "")
                                for old in entry.findall("History/Entry")])
            files = [_s(b.findtext("Key")) for b in entry.findall("Binary")]
            if files:
                result.stays.append(f"{', '.join(files)}, attached to '{_s(get('title'))}'")
        for child in group.findall("Group"):
            walk(child, in_bin, "/".join(filter(None, [path, _s(child.findtext("Name"))])))

    for group in top.findall("Group"):
        walk(group, False, "")


# ---------------------------------------------------------------- entry point

def load(path: str, password: Optional[bytes] = None) -> ImportResult:
    """Parse ``path``. Raises NeedsPassword for Faraday files opened without one, ValueError for bad files."""
    with open(path, "rb") as fh:
        raw = fh.read()
    if raw.startswith(b"PK\x03\x04"):
        raise ValueError("This is a zip file. Unpack it and choose the .csv or .json file inside. "
                         "1Password's .1pux is one too: export from 1Password as .csv instead.")
    head = raw[:4096].decode("utf-8-sig", errors="ignore")
    fmt = _detect(path, head)
    result = ImportResult(format=fmt)
    if fmt == "faraday":
        if password is None:
            raise NeedsPassword()
        from ..vault.manager import VaultManager
        from .archive import read_archive
        records, files = read_archive(path, password)
        parser = VaultManager.__new__(VaultManager)
        for record in records:
            result.entries.append(parser._entry_from_dict(record))
        result.attachments = files
        return result
    text = raw.decode("utf-8-sig", errors="replace")
    if fmt == "bitwarden_json":
        _bitwarden_json(text, result)
    elif fmt == "keepass_xml":
        _keepass_xml(text, result)
    else:
        try:
            _read_csv(text, fmt, result)
        except csv.Error:
            raise _not_an_export() from None
    return result


def from_qr(texts: Iterable[str], existing: List[BaseEntry]) -> ImportResult:
    """Two-factor items from what QR codes say. Codes already in ``existing``, also in a login, become duplicates."""
    found = authenticator.read(texts)
    if not (found.codes or found.skipped):
        raise ValueError("The QR code is not a two-factor code.")
    result = ImportResult("authenticator" if found.exported else "qr", skipped=found.skipped)
    if found.parts_missing:
        have = found.parts_wanted - found.parts_missing
        result.warning = (f"This is {have} of {found.parts_wanted} QR codes of the export. Cancel and choose the "
                          "pictures of all of them together, or import the others later.")
    seen = {fingerprint(secret) for secret in (getattr(e, "totp_secret", "") for e in existing) if secret} - {None}
    for code in found.codes:
        entry = TwoFactorEntry(service_name=code.name, backup_codes=[], totp_secret=code.link,
                               site_note=code.account if code.account != code.name else "")
        key = fingerprint(code.link)
        (result.duplicates if key in seen else result.entries).append(entry)
        seen.add(key)
    result.matches = _match(result.entries, existing)
    return result


def _match(codes: List[TwoFactorEntry], existing: List[BaseEntry]) -> Dict[str, str]:
    """The login each code belongs to, where site and username are the same and no other login or code fits."""
    logins = [(site_names(e), (e.username or "").strip().casefold(), e) for e in existing
              if isinstance(e, CredentialEntry)]
    out: Dict[str, str] = {}
    for code in codes:
        site, account = code.service_name.casefold(), (code.site_note or "").casefold()
        fits = [login for names, user, login in logins if account and account == user and site in names]
        if len(fits) == 1 and not fits[0].totp_secret:
            out[code.entry_id] = fits[0].entry_id
    taken = list(out.values())
    return {code_id: login_id for code_id, login_id in out.items() if taken.count(login_id) == 1}


def _fingerprint(entry: BaseEntry) -> tuple:
    d = dict(entry.to_dict(), custom_fields=entry.custom_fields or [])
    ignore = {"entry_id", "created", "modified", "upload_timestamp", "file_reference"}
    return tuple(sorted((k, repr(v)) for k, v in d.items() if k not in ignore))


def split_duplicates(result: ImportResult, existing: Iterable[BaseEntry]) -> None:
    """Move entries identical to one already in the vault (or earlier in the file) into ``duplicates``."""
    seen = {_fingerprint(e) for e in existing}
    fresh = []
    for entry in result.entries:
        fp = _fingerprint(entry)
        if fp in seen:
            result.duplicates.append(entry)
        else:
            seen.add(fp)
            fresh.append(entry)
    result.entries = fresh
