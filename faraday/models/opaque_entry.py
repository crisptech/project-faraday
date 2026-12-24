"""
Placeholder for an entry this build cannot read: an unknown type (written by a
newer Faraday) or a known type with missing or malformed fields. The raw
dictionary is kept untouched and written back on every save, so nothing is
lost just because this version does not understand it.
"""

import uuid
from datetime import datetime
from typing import Optional

from .entry import BaseEntry, is_iso_time


def _parse_time(value) -> Optional[datetime]:
    try:
        return datetime.fromisoformat(value) if isinstance(value, str) else None
    except ValueError:
        return None


class OpaqueEntry(BaseEntry):
    read_only = True

    def __init__(self, raw: dict, problem: str = ""):
        self.raw = dict(raw)
        self.problem = problem
        entry_id = raw.get("entry_id") if isinstance(raw.get("entry_id"), str) else None
        site_note = raw.get("site_note") if isinstance(raw.get("site_note"), str) else None
        super().__init__(
            entry_id=entry_id or f"opaque-{uuid.uuid4()}",
            site_note=site_note,
            created=_parse_time(raw.get("created")),
            modified=_parse_time(raw.get("modified")),
        )

    # The raw dictionary is the only copy of an unreadable entry, so the trash
    # marker lives in it. The other optional fields are left as they are.

    @property
    def is_trashed(self) -> bool:
        return is_iso_time(self.raw.get("deleted_at"))

    def with_changes(self, **changes) -> "OpaqueEntry":
        if set(changes) != {"deleted_at"}:
            raise ValueError("Unreadable entries cannot be changed from this version")
        clone = OpaqueEntry(self.raw, self.problem)
        clone.entry_id = self.entry_id
        clone.raw.pop("deleted_at", None)
        if changes["deleted_at"]:
            clone.raw["deleted_at"] = changes["deleted_at"]
        return clone

    def optional_dict(self) -> dict:
        return {}

    def to_dict(self) -> dict:
        return dict(self.raw)

    @classmethod
    def from_dict(cls, data: dict) -> "OpaqueEntry":
        return cls(data)

    def get_entry_type(self) -> str:
        value = self.raw.get("type")
        return value if isinstance(value, str) else "unknown"
