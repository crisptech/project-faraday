"""
When each vault was last copied in full, stored in the app data folder.

Only the vault's path and two times are kept, never where a copy went. A copy
that Faraday did not make itself is unknown here, so nothing may claim that a
vault "has never been backed up".
"""

import json
import os
from datetime import datetime, timedelta, timezone
from typing import Dict, Iterable, Optional

from .paths import app_data_dir
from .vault.atomic import atomic_write_bytes

LATER_DAYS = 7   # "Later" keeps the reminder away for this long
NEW_DAYS = 7     # and a vault this new is left in peace

NONE_KNOWN, OLD = "none_known", "old"


def _path():
    return app_data_dir() / "full_backups.json"


def _key(vault_path: str) -> str:
    return os.path.normcase(os.path.abspath(vault_path))


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _load() -> Dict[str, dict]:
    try:
        data = json.loads(_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in data.items() if isinstance(v, dict)} if isinstance(data, dict) else {}


def _set(vault_path: str, what: str, when: datetime, drop: str = "") -> None:
    data = _load()
    entry = data.setdefault(_key(vault_path), {})
    entry[what] = when.isoformat()
    entry.pop(drop, None)
    try:
        atomic_write_bytes(str(_path()), json.dumps(data, indent=2).encode("utf-8"))
    except OSError:
        pass  # only a reminder: the backup itself is fine


def _time(vault_path: str, what: str) -> Optional[datetime]:
    try:
        when = datetime.fromisoformat(_load().get(_key(vault_path), {}).get(what))
    except (TypeError, ValueError):
        return None
    return when if when.tzinfo else when.replace(tzinfo=timezone.utc)


def record(vault_path: str, when: Optional[datetime] = None) -> None:
    """A full copy was made. ``when`` is the moment it was started: a change made during it is not in it."""
    _set(vault_path, "copied", when or _now(), drop="later")


def last(vault_path: str) -> Optional[datetime]:
    return _time(vault_path, "copied")


def later(vault_path: str) -> None:
    _set(vault_path, "later", _now())


def due(vault_path: str, days: int, created: Iterable[datetime], now: Optional[datetime] = None) -> Optional[str]:
    """Why a full backup is worth asking for (NONE_KNOWN or OLD), or None.

    ``days`` is the setting, 0 for never. ``created`` holds the items' creation times (naive UTC).
    """
    now = now or _now()
    first = min((c if c.tzinfo else c.replace(tzinfo=timezone.utc) for c in created if c), default=None)
    if not days or first is None:
        return None
    asked = _time(vault_path, "later")
    if asked and timedelta(0) <= now - asked < timedelta(days=LATER_DAYS):
        return None
    copied = last(vault_path)
    if copied is None:
        return NONE_KNOWN if now - first >= timedelta(days=NEW_DAYS) else None
    if now - copied < timedelta(days=days):
        return None
    try:
        changed = os.path.getmtime(vault_path) > copied.timestamp()
    except OSError:
        changed = True
    return OLD if changed else None


def same_drive(vault_path: str, folder: str) -> bool:
    """Whether a copy in ``folder`` would be lost together with the vault's drive."""
    try:
        return os.stat(os.path.dirname(os.path.abspath(vault_path))).st_dev == os.stat(folder).st_dev
    except OSError:
        return False
