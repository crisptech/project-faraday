"""Short, readable wording for times and counts."""

from datetime import datetime, timezone
from typing import Optional


def plural(count: int, singular: str, many: Optional[str] = None) -> str:
    return f"{count} {singular if count == 1 else (many or singular + 's')}"


def local_time(when: Optional[datetime]) -> Optional[datetime]:
    """``when`` in this PC's time zone. Values without a zone are UTC."""
    if when is None:
        return None
    return (when if when.tzinfo else when.replace(tzinfo=timezone.utc)).astimezone()


def relative(when: Optional[datetime]) -> str:
    """"3 hours ago" for the last 30 days, then the date."""
    when = local_time(when)
    if when is None:
        return ""
    seconds = (datetime.now().astimezone() - when).total_seconds()
    if seconds < 60:
        return "just now"
    for unit, size, limit in (("minute", 60, 3600), ("hour", 3600, 86400), ("day", 86400, 30 * 86400)):
        if seconds < limit:
            return plural(int(seconds // size), unit) + " ago"
    return when.strftime("%d %b %Y")
