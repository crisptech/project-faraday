"""
Base entry model for vault entries.
"""

import copy
import uuid
from datetime import datetime, timezone
from typing import Any, Callable, Dict, Iterable, List, Optional, Union
from abc import ABC, abstractmethod


def _utc_now() -> datetime:
    """Naive UTC timestamp, the same on-disk format the deprecated datetime.utcnow() produced."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def is_iso_time(value: Any) -> bool:
    try:
        return isinstance(value, str) and bool(datetime.fromisoformat(value))
    except ValueError:
        return False


def _is_text_list(value: Any) -> bool:
    return isinstance(value, list) and all(isinstance(v, str) for v in value)


def _is_custom_fields(value: Any) -> bool:
    return isinstance(value, list) and all(
        isinstance(f, dict) and isinstance(f.get("label"), str) and isinstance(f.get("value"), str) for f in value)


def clean_tags(tags: Union[str, Iterable[str]]) -> List[str]:
    """Tidy tag names: no leading '#', single spaces, no blanks, no repeats (ignoring case)."""
    if isinstance(tags, str):
        tags = tags.split(",")
    out: Dict[str, str] = {}
    for tag in tags or ():
        name = " ".join(str(tag).strip().lstrip("#").split())
        if name:
            out.setdefault(name.casefold(), name)
    return list(out.values())


class BaseEntry(ABC):
    """Base class for all vault entries.

    ``OPTIONAL`` lists fields added after 3.0 that any entry may carry. They
    are plain attributes rather than constructor arguments: None means "not
    specified" (an update keeps the stored value), an empty value means
    "cleared". Only non-empty values are written, so an entry that uses none
    of them is stored exactly as 3.0 stored it, and 3.0 keeps them untouched
    as fields it does not know.
    """
    
    sensitivity_level: str = "normal"  # Class attribute: "normal" | "sensitive" | "critical"

    OPTIONAL: Dict[str, Callable[[Any], bool]] = {
        "favorite": lambda v: isinstance(v, bool),
        "tags": _is_text_list,
        "deleted_at": is_iso_time,            # set only while the entry is in the trash
        "custom_fields": _is_custom_fields,   # [{"label": str, "value": str, "secret": bool}]
    }
    favorite: Optional[bool] = None
    tags: Optional[List[str]] = None
    deleted_at: Optional[str] = None
    custom_fields: Optional[List[dict]] = None
    
    def __init__(self, entry_id: Optional[str] = None, site_note: Optional[str] = None, created: Optional[datetime] = None, modified: Optional[datetime] = None):
        """Initialize base entry."""
        self.entry_id = entry_id or str(uuid.uuid4())
        self.site_note = site_note or ""
        self.created = created or _utc_now()
        self.modified = modified or _utc_now()
    
    def update_modified(self):
        """Update the modified timestamp."""
        self.modified = _utc_now()
    
    @property
    def is_trashed(self) -> bool:
        return bool(self.deleted_at)

    def load_optional(self, data: dict) -> set:
        """Read the OPTIONAL fields from stored data. Returns the keys used; malformed ones are left alone."""
        used = set()
        for key, valid in self.OPTIONAL.items():
            if key in data and valid(data[key]):
                setattr(self, key, data[key])
                used.add(key)
        return used

    def optional_dict(self) -> dict:
        """The OPTIONAL fields that have a value, for storage."""
        return {key: getattr(self, key) for key in self.OPTIONAL if getattr(self, key, None)}

    def inherit_optional(self, existing: 'BaseEntry') -> None:
        """Take over every OPTIONAL field this entry does not specify itself."""
        for key in self.OPTIONAL:
            if getattr(self, key, None) is None:
                setattr(self, key, getattr(existing, key, None))

    def with_changes(self, **changes) -> 'BaseEntry':
        """A copy with some OPTIONAL fields changed. The original is left as it is."""
        clone = copy.copy(self)
        for key, value in changes.items():
            if key not in self.OPTIONAL:
                raise KeyError(key)
            setattr(clone, key, value)
        return clone

    @abstractmethod
    def to_dict(self) -> dict:
        """Convert entry to dictionary for serialization."""
        pass
    
    @classmethod
    @abstractmethod
    def from_dict(cls, data: dict) -> 'BaseEntry':
        """Create entry from dictionary."""
        pass
    
    @abstractmethod
    def get_entry_type(self) -> str:
        """Get the type identifier for this entry."""
        pass
