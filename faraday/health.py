"""
Offline health checks over a vault's entries: weak, reused and old passwords,
cards that are expired or about to, logins without two-factor codes and logins
saved more than once. The result of a leaked-password check (faraday.breach)
can be added.

Secret values are measured and dropped. A finding names the entry and the
problem, never the value. Nothing here imports Qt or touches the network.
"""

import hashlib
import secrets
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Dict, Iterable, List, Optional, Set
from urllib.parse import urlparse

from .generator.common import is_common
from .generator.password import WEAK_BITS, estimate_entropy
from .models.entry import BaseEntry
from .models.merge import duplicate_groups
from .models.schema import entry_title
from .totp import account_of

OLD_DAYS = 365          # a password unchanged for longer than this counts as old
EXPIRY_WARN_DAYS = 60   # cards expiring within this many days are flagged

PROBLEMS = ("breached", "weak", "reused", "expired", "expiring", "old")  # most urgent first
SUGGESTIONS = ("no_2fa", "duplicate")


@dataclass(frozen=True)
class Finding:
    kind: str
    entry_id: str
    detail: str


@dataclass
class Report:
    findings: List[Finding] = field(default_factory=list)
    passwords: int = 0
    cards: int = 0
    duplicates: List[List[str]] = field(default_factory=list)  # ids of logins for the same account, newest first
    unchecked: Optional[int] = None  # items whose password the leaked-password check has not seen; None without one

    def of(self, kind: str) -> List[Finding]:
        return [f for f in self.findings if f.kind == kind]

    def by_entry(self) -> Dict[str, Set[str]]:
        out: Dict[str, Set[str]] = {}
        for f in self.findings:
            out.setdefault(f.entry_id, set()).add(f.kind)
        return out

    def kinds_for(self, entry_id: str) -> Set[str]:
        return {f.kind for f in self.findings if f.entry_id == entry_id}

    @property
    def problem_count(self) -> int:
        """How many entries have at least one problem. Suggestions do not count."""
        return len({f.entry_id for f in self.findings if f.kind in PROBLEMS})


def _utc(value) -> Optional[datetime]:
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value)
        except ValueError:
            return None
    if not isinstance(value, datetime):
        return None
    return value.astimezone(timezone.utc).replace(tzinfo=None) if value.tzinfo else value


def _password_age_days(entry: BaseEntry, now: datetime) -> Optional[int]:
    """Days the password has certainly been in use. The last edit is the fallback for items from before 4.0."""
    since = _utc(getattr(entry, "password_changed", None)) or _utc(entry.modified)
    return (now - since).days if since else None


def site_names(entry: BaseEntry) -> Set[str]:
    """Names a separate two-factor item for this login might go by."""
    names = {(entry.site_note or "").strip().casefold()}
    for value in (entry.url, entry.site_note):
        value = (value or "").strip()
        if "." not in value:
            continue
        try:
            host = urlparse(value if "://" in value else f"https://{value}").hostname or ""
        except ValueError:
            host = ""
        labels = host.split(".")
        if len(labels) >= 2:
            names |= {host.casefold(), labels[-2].casefold()}
    return names - {""}


def _without_code(entries: List[BaseEntry]) -> List[BaseEntry]:
    """Logins with no code of their own, nor in a separate two-factor item for the same site.

    An item that names the account of another login there belongs to that one. An account no login
    has may just be written differently, so it counts for every login of the site.
    """
    accounts: Dict[str, Set[str]] = {}
    for item in entries:
        if item.get_entry_type() == "two_factor":
            accounts.setdefault((item.service_name or "").strip().casefold(), set()).add(account_of(item.totp_secret))
    logins = [e for e in entries if e.get_entry_type() == "credential"]
    users: Dict[str, Set[str]] = {}
    for login in logins:
        for name in site_names(login) & accounts.keys():
            users.setdefault(name, set()).add((login.username or "").strip().casefold())
    out = []
    for login in logins:
        user = (login.username or "").strip().casefold()
        if not login.totp_secret and not any(
                account in ("", user) or account not in users[name]
                for name in site_names(login) & accounts.keys() for account in accounts[name]):
            out.append(login)
    return out


def _month_after(month: int, year: int) -> datetime:
    return datetime(year + month // 12, month % 12 + 1, 1)


def check(entries: Iterable[BaseEntry], now: Optional[datetime] = None, breach=None) -> Report:
    """Check readable entries. ``now`` is naive UTC and defaults to the current time.

    ``breach`` is a faraday.breach.Result, or None if no such check was made.
    """
    now = now or datetime.now(timezone.utc).replace(tzinfo=None)
    entries = list(entries)
    report = Report(unchecked=None if breach is None else 0)
    add = lambda kind, entry, detail: report.findings.append(Finding(kind, entry.entry_id, detail))  # noqa: E731

    # Passwords are compared by a digest keyed with a value that only lives for this call.
    key = secrets.token_bytes(32)
    same: Dict[bytes, List[BaseEntry]] = {}
    for entry in entries:
        if entry.get_entry_type() not in ("credential", "wifi") or not entry.password:
            continue
        report.passwords += 1
        if breach is not None:
            leaks = breach.count(entry.password)
            if leaks is None:
                report.unchecked += 1
            elif leaks:
                add("breached", entry, f"Seen {'once' if leaks == 1 else f'{leaks:,} times'} in known leaks")
        if estimate_entropy(entry.password) < WEAK_BITS:
            add("weak", entry, "One of the first passwords an attacker tries" if is_common(entry.password)
                else "Short or simple enough to guess")
        digest = hashlib.blake2b(entry.password.encode("utf-8", "surrogatepass"), key=key).digest()
        same.setdefault(digest, []).append(entry)
        if entry.get_entry_type() == "credential":
            age = _password_age_days(entry, now)
            if age is not None and age > OLD_DAYS:
                years = age // 365
                add("old", entry, f"Not changed for over {years} year{'s' if years != 1 else ''}")
    for group in same.values():
        if len(group) > 1:
            rest = f" and {len(group) - 2} other{'s' if len(group) > 3 else ''}" if len(group) > 2 else ""
            for entry in group:
                add("reused", entry, f"Same password as {entry_title(group[1] if entry is group[0] else group[0])}{rest}")

    for card in entries:
        if card.get_entry_type() != "card":
            continue
        try:
            first_invalid = _month_after(int(card.expiration_month), int(card.expiration_year))
        except (TypeError, ValueError, OverflowError):
            continue
        report.cards += 1
        if now >= first_invalid:
            add("expired", card, f"Expired {int(card.expiration_month):02d}/{card.expiration_year}")
        elif (first_invalid - now).days <= EXPIRY_WARN_DAYS:
            add("expiring", card, f"Expires at the end of {int(card.expiration_month):02d}/{card.expiration_year}")

    for login in _without_code(entries):
        add("no_2fa", login, "No two-factor code saved")

    for group in duplicate_groups(entries):
        report.duplicates.append([e.entry_id for e in group])
        for entry in group:
            add("duplicate", entry, f"Same site and username as {entry_title(group[1] if entry is group[0] else group[0])}")
    return report
