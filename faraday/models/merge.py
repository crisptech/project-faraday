"""
Merging several logins for the same account into one.

``merge_logins`` never loses a value: what has no free place in the kept login
goes into its notes or password history. The only case it cannot settle is two
different two-factor secrets, because only the site knows which one is right.
"""

from datetime import datetime, timezone
from typing import Dict, List, Optional, Sequence, Set, Tuple
from urllib.parse import urlparse

from ..totp import parse
from .credential_entry import CredentialEntry
from .entry import BaseEntry, _utc_now, clean_tags

_PORTS = {"http": 80, "https": 443}


class MergeConflict(ValueError):
    """The logins cannot be merged without losing something."""


def host(value: str) -> str:
    """The site an address belongs to, without "www." and with a port that is not the usual one. "" for a plain name."""
    value = (value or "").strip()
    if not value or any(c.isspace() for c in value):
        return ""
    try:
        parts = urlparse(value if "://" in value else f"https://{value}")
        name, port = (parts.hostname or "").casefold().rstrip("."), parts.port
    except ValueError:
        return ""
    if "." not in name and "://" not in value and ":" not in name and not port:  # "GitHub" is a name, not an address
        return ""
    name = name[4:] if name.startswith("www.") else name
    return f"{name}:{port}" if name and port and port != _PORTS.get(parts.scheme) else name


def _name(login: BaseEntry) -> str:
    return " ".join((login.site_note or "").split()).casefold()


def duplicate_groups(entries: Sequence[BaseEntry]) -> List[List[BaseEntry]]:
    """Logins with the same username (ignoring case) for the same site, newest first in each group.

    The address decides. A login without one belongs to the group that has its
    name, if there is exactly one. Two different addresses are never the same
    site, whatever the logins are called.
    """
    users: Dict[str, List[BaseEntry]] = {}
    for e in entries:
        if e.get_entry_type() == "credential":
            users.setdefault(e.username.strip().casefold(), []).append(e)
    out = []
    for logins in users.values():
        if len(logins) < 2:
            continue
        sites: Dict[str, List[BaseEntry]] = {}
        names: Dict[str, Set[str]] = {}
        unplaced = []
        for e in logins:
            site = host(e.url) or host(e.site_note)
            if site:
                sites.setdefault(site, []).append(e)
                names.setdefault(_name(e), set()).add(site)
            else:
                unplaced.append(e)
        by_name: Dict[str, List[BaseEntry]] = {}
        for e in unplaced:
            known = names.get(_name(e), ()) if _name(e) else ()
            if len(known) == 1:
                sites[next(iter(known))].append(e)
            elif _name(e):
                by_name.setdefault(_name(e), []).append(e)
        out += [g for g in (*sites.values(), *by_name.values()) if len(g) > 1]
    for group in out:
        group.sort(key=lambda e: _naive(e.modified), reverse=True)
    return out


def _naive(when: Optional[datetime]) -> datetime:
    if when is None:
        return datetime.min
    return when.astimezone(timezone.utc).replace(tzinfo=None) if when.tzinfo else when


def same_totp(a: str, b: str) -> bool:
    """Whether two two-factor secrets make the same codes, however they are written."""
    if a.strip() == b.strip():
        return True
    try:
        one, two = parse(a), parse(b)
    except ValueError:
        return False
    return (one.secret, one.digits, one.period, one.algorithm) == (two.secret, two.digits, two.period, two.algorithm)


def _says(notes: str, text: str) -> bool:
    """Whether ``text`` is in the notes as whole lines. "PIN 12" is not in "PIN 1234"."""
    return f"\n{text}\n" in f"\n{notes.strip()}\n"


def merge_logins(kept: CredentialEntry, others: Sequence[CredentialEntry]) -> Tuple[CredentialEntry, List[str]]:
    """A new login with the contents of all of them, and what it took over, in words.

    ``kept`` wins where only one value fits. No argument is changed.
    """
    merged = CredentialEntry.from_dict(kept.to_dict())
    merged._extra = dict(getattr(kept, "_extra", None) or {})
    merged.inherit_optional(kept)
    merged.tags = list(kept.tags or [])
    merged.custom_fields = [dict(f) for f in kept.custom_fields or []]
    history = [dict(h) for h in kept.password_history or []]
    seen = {merged.password, *(h["password"] for h in history)}
    now, took, notes = _utc_now().isoformat(), [], []

    def take(what: str) -> None:
        if what not in took:
            took.append(what)

    for other in others:
        if other.totp_secret:
            if not merged.totp_secret:
                merged.totp_secret = other.totp_secret
                take("the two-factor code")
            elif not same_totp(merged.totp_secret, other.totp_secret):
                raise MergeConflict("These logins have different two-factor secrets.")
        for name, attr, what in (("Name", "site_note", "the name"), ("Website", "url", "the website")):
            mine, theirs = getattr(merged, attr).strip(), getattr(other, attr).strip()
            if theirs and not mine:
                setattr(merged, attr, theirs)
                take(what)
            elif theirs.rstrip("/") and theirs.rstrip("/").casefold() != mine.rstrip("/").casefold():
                notes.append(f"{name}: {theirs}")
                take(f"the other {name.lower()} (in the notes)")
        if other.username.strip() != merged.username.strip():
            notes.append(f"Username: {other.username.strip()}")  # differs in capitals only
            take("the other spelling of the username (in the notes)")
        if other.notes.strip():
            notes.append(other.notes.strip())
            if not _says(merged.notes, other.notes.strip()):
                take("the notes")
        if other.password and other.password not in seen:
            history.append({"password": other.password, "changed": now})
            seen.add(other.password)
            take("the other password (in the password history)")
        for old in other.password_history or []:
            if old["password"] and old["password"] not in seen:
                history.append(dict(old))
                seen.add(old["password"])
                take("the earlier passwords")
        tags = clean_tags([*merged.tags, *(other.tags or [])])
        if len(tags) > len(clean_tags(merged.tags)):
            merged.tags = tags
            take("the tags")
        for f in other.custom_fields or []:
            if f not in merged.custom_fields:
                merged.custom_fields.append(dict(f))
                take("the custom fields")
        if other.favorite and not merged.favorite:
            merged.favorite = True
            take("the favourite mark")
        for key, value in (getattr(other, "_extra", None) or {}).items():
            merged._extra.setdefault(key, value)

    for text in notes:
        if not _says(merged.notes, text):
            merged.notes = f"{merged.notes.rstrip()}\n\n{text}" if merged.notes.strip() else text
    merged.password_history = sorted(history, key=lambda h: _naive(datetime.fromisoformat(h["changed"])), reverse=True)
    return merged, took
