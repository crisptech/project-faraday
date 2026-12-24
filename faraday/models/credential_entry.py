"""
Username/password credential entry model.
"""

from datetime import datetime
from typing import Any, List, Optional
from .entry import BaseEntry, _utc_now, is_iso_time


PASSWORD_HISTORY_LIMIT = 10


def _is_history(value: Any) -> bool:
    return isinstance(value, list) and all(
        isinstance(h, dict) and isinstance(h.get("password"), str) and is_iso_time(h.get("changed")) for h in value)


class CredentialEntry(BaseEntry):
    """Entry for storing username/password credentials."""

    sensitivity_level = "sensitive"

    OPTIONAL = {
        **BaseEntry.OPTIONAL,
        "password_history": _is_history,   # [{"password": str, "changed": ISO time it was replaced}], newest first
        "password_changed": is_iso_time,   # when the current password was set, as far as is known
    }
    password_history: Optional[List[dict]] = None
    password_changed: Optional[str] = None

    def __init__(self, username: str, password: str, url: Optional[str] = None, notes: Optional[str] = None, totp_secret: Optional[str] = None, entry_id: Optional[str] = None, site_note: Optional[str] = None, created: Optional[datetime] = None, modified: Optional[datetime] = None):
        """Initialize credential entry."""
        super().__init__(entry_id, site_note, created, modified)
        self.username = username
        self.password = password
        self.url = url or ""
        self.notes = notes or ""
        self.totp_secret = totp_secret or ""

    def record_password_change(self, existing: 'CredentialEntry') -> None:
        """Keep the password ``existing`` had, if this entry replaces it with a different one."""
        if self.password == existing.password:
            # ``modified`` is about to move, so remember the latest time the password can have changed.
            self.password_changed = existing.password_changed or existing.modified.isoformat()
            return
        self.password_changed = _utc_now().isoformat()
        if existing.password:
            old = {"password": existing.password, "changed": self.password_changed}
            self.password_history = [old, *(self.password_history or [])][:PASSWORD_HISTORY_LIMIT]

    def to_dict(self) -> dict:
        """Convert entry to dictionary for serialization.

        ``url``, ``notes`` and ``totp_secret`` are written only when set, so
        entries without them serialize exactly as they did in 3.0.
        """
        data = {
            "type": "credential",
            "entry_id": self.entry_id,
            "username": self.username,
            "password": self.password,
            "site_note": self.site_note,
            "created": self.created.isoformat(),
            "modified": self.modified.isoformat()
        }
        if self.url:
            data["url"] = self.url
        if self.notes:
            data["notes"] = self.notes
        if self.totp_secret:
            data["totp_secret"] = self.totp_secret
        return data

    @classmethod
    def from_dict(cls, data: dict) -> 'CredentialEntry':
        """Create entry from dictionary."""
        return cls(
            username=data["username"],
            password=data["password"],
            url=data.get("url"),
            notes=data.get("notes"),
            totp_secret=data.get("totp_secret"),
            entry_id=data.get("entry_id"),
            site_note=data.get("site_note"),
            created=datetime.fromisoformat(data["created"]) if "created" in data else None,
            modified=datetime.fromisoformat(data["modified"]) if "modified" in data else None
        )

    def get_entry_type(self) -> str:
        """Get the type identifier for this entry."""
        return "credential"
