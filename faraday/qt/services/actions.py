"""
Copying from an item, shared by the lists, Home, search and quick access, and
what quick access types.

Every function asks the PIN guard before a secret or a two-factor code reaches
the clipboard, and returns True only if something was copied.
"""

from typing import List, Optional, Tuple

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices

from ... import totp
from ...models.schema import is_secret, lowered, spec_for
from . import autotype
from .guard import SENSITIVE


def copy_field(ctx, parent, entry_id: str, key: str) -> bool:
    entry = ctx.service.entry(entry_id)
    spec = spec_for(entry) if entry else None
    text = ctx.service.value(entry_id, key) if spec else ""
    if spec and not text:
        ctx.toast(f"This item has no {lowered(spec.field(key).label)}", "info")
    if not text:
        return False
    f = spec.field(key)
    if not is_secret(spec.type_id, f):
        ctx.clipboard.copy(text, f"{f.label} copied", secret=False)
        return True
    return ctx.copy_secret(parent, text, f.label)


def current_code(entry) -> Optional[str]:
    """The item's current two-factor code, or None if it has no usable secret."""
    try:
        return totp.code(totp.parse(getattr(entry, "totp_secret", "") or ""))
    except ValueError:
        return None


def copy_code(ctx, parent, entry_id: str) -> bool:
    entry = ctx.service.entry(entry_id)
    if entry is None or current_code(entry) is None:
        return False
    if not ctx.guard.require(SENSITIVE, parent, "copy the 2FA code"):
        return False
    # Worked out again: the PIN prompt may have outlasted the code or the unlocked session.
    entry = ctx.service.entry(entry_id)
    code = current_code(entry) if entry else None
    if code is None:
        return False
    ctx.clipboard.copy(code, "2FA code copied", secret=True)
    return True


def copy_primary(ctx, parent, entry_id: str) -> bool:
    """The most useful thing to copy: the live code of a two-factor item, else the main secret."""
    entry = ctx.service.entry(entry_id)
    spec = spec_for(entry) if entry else None
    if spec is None:
        return False
    if spec.type_id == "two_factor" and current_code(entry) is not None:
        return copy_code(ctx, parent, entry_id)
    key = spec.primary_secret or spec.primary_copy
    return bool(key) and copy_field(ctx, parent, entry_id, key)


def copy_username(ctx, parent, entry_id: str) -> bool:
    entry = ctx.service.entry(entry_id)
    spec = spec_for(entry) if entry else None
    return bool(spec and spec.primary_copy) and copy_field(ctx, parent, entry_id, spec.primary_copy)


def text_to_type(ctx, parent, entry_id: str, what: str) -> Optional[Tuple[List[object], str]]:
    """(parts for the typist, their name) for "primary", "username", "code" or "login", which is the username,
    Tab and the password. None if the item has no such thing or the PIN was not given."""
    entry = ctx.service.entry(entry_id)
    spec = spec_for(entry) if entry else None
    if spec is None:
        return None
    main = spec.primary_secret or spec.primary_copy
    if what == "primary" and spec.type_id == "two_factor" and current_code(entry) is not None:
        what = "code"
    keys = {"primary": [main], "username": [spec.primary_copy],
            "login": ["username", "password"] if spec.type_id == "credential" else []}.get(what, [])

    def parts() -> List[object]:
        if what == "code":
            current = ctx.service.entry(entry_id)
            return [current_code(current) if current else None]
        return [ctx.service.value(entry_id, key) if key else "" for key in keys]
    if not parts() or not all(parts()):
        return None
    name = ("2FA code" if what == "code" else "Username and password" if what == "login" else spec.field(keys[0]).label)
    if what == "code" or any(is_secret(spec.type_id, spec.field(key)) for key in keys):
        said = name if name[:2].isupper() else name[0].lower() + name[1:]
        if not ctx.guard.require(SENSITIVE, parent, f"type the {said}"):
            return None
    found = parts()  # read again: the PIN prompt may have outlasted the code or the unlocked session
    if not all(found):
        return None
    return ([found[0], autotype.TAB, found[1]] if what == "login" else found), name


def web_address(text: str) -> Optional[QUrl]:
    """A http or https address from a Website field, or None if it is not one."""
    text = (text or "").strip()
    if not text or any(ch.isspace() for ch in text):
        return None
    url = QUrl(text if "://" in text else f"https://{text}", QUrl.StrictMode)
    return url if url.isValid() and url.scheme() in ("http", "https") and "." in url.host() else None


def open_website(text: str) -> bool:
    url = web_address(text)
    return url is not None and QDesktopServices.openUrl(url)
