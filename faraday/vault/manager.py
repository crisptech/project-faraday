"""
Vault manager for file I/O and vault operations.
Implements safe failure rules: abort immediately on decryption/auth failure.

Data-safety rules this module enforces:

* Saves are atomic (temp file + fsync + replace) and use the salt and KDF
  parameters captured at unlock, never values re-read from disk.
* Before every save the bytes currently on disk are kept as a rolling
  encrypted snapshot in ``{vault}.backups/``.
* If the file on disk changed since this manager last read or wrote it, the
  save is refused rather than overwriting someone else's changes.
* An exclusive ``{vault}.lock`` stops two processes from writing one vault.
* A failed save rolls the in-memory entries back to what is on disk.
* Fields and entry types this build does not understand are preserved.
* A new key never touches a document file in place: each one is written again
  under a new name, and replacing the vault file is the single step that
  switches over. Before it the old password works, after it the new one does.
* Items in the trash are hidden from every normal read. Expired ones are
  removed as part of the next change, never just because a vault was opened.
"""

import copy
import errno
import hashlib
import hmac
import os
import shutil
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Callable, Dict, Iterable, List, Optional, Tuple

from cryptography.exceptions import InvalidTag

from faraday import access_log

from .atomic import atomic_write_bytes
from .backups import BackupStore
from .crypto import VaultCrypto, wipe, ARGON2_TIME_COST, ARGON2_MEMORY_COST, ARGON2_PARALLELISM
from .errors import (
    AttachmentIntegrityError,
    SnapshotPasswordError,
    VaultChangedOnDiskError,
    VaultInUseError,
    VaultKeyOutdatedError,
    VaultLockedError,
    VaultPasswordNeededError,
    VaultReadOnlyError,
    WrongPasswordError,
)
from .fileformat import build_vault_bytes, parse_vault_bytes
from .filelock import VaultFileLock
from .storage import serialize_vault_data, deserialize_vault_data
from .security import private_folder, secure_delete_file
from ..models.entry import BaseEntry, _utc_now, clean_tags
from ..models.merge import merge_logins
from ..models.opaque_entry import OpaqueEntry
from ..models.crypto_entry import CryptoEntry
from ..models.credential_entry import CredentialEntry
from ..models.secure_note_entry import SecureNoteEntry
from ..models.card_entry import CardEntry
from ..models.identity_entry import IdentityEntry
from ..models.two_factor_entry import TwoFactorEntry
from ..models.wifi_entry import WifiEntry
from ..models.document_entry import DocumentEntry
from ..models.api_key_entry import ApiKeyEntry
from ..models.emergency_contact_entry import EmergencyContactEntry
from .attachments import AttachmentStorage, find_references, is_reference, references_in, swap_references


def _safe_log(event, *, vault_path=None, reason=None, source="gui"):
    """Record an access-log event, never raising regardless of logging failure."""
    try:
        access_log.record(event, vault_path=vault_path, reason=reason, source=source)
    except Exception:
        pass


# Entry type registry for deserialization
ENTRY_TYPE_REGISTRY = {
    "crypto": CryptoEntry,
    "credential": CredentialEntry,
    "secure_note": SecureNoteEntry,
    "card": CardEntry,
    "identity": IdentityEntry,
    "two_factor": TwoFactorEntry,
    "wifi": WifiEntry,
    "document": DocumentEntry,
    "api_key": ApiKeyEntry,
    "emergency_contact": EmergencyContactEntry,
}

DEFAULT_KDF_PARAMS = {
    "time_cost": ARGON2_TIME_COST,
    "memory_cost": ARGON2_MEMORY_COST,
    "parallelism": ARGON2_PARALLELISM,
}

TRASH_DAYS = 30  # how long a deleted item stays in the trash

# Payload key: document files an earlier key of this vault used, kept while a snapshot still needs them.
# [{"salt": <salt of that key>, "files": {<old reference>: <reference that replaced it>}}]
RETIRED = "retired_attachments"

# Payload key: salts of earlier keys whose snapshots were to be removed with a password change. It is written in the
# same step as the new key and dropped once they are gone, so an interrupted removal is finished later. It names
# salts, not "everything else", so a restored vault that still carries it cannot remove snapshots made after it.
REMOVE = "snapshots_to_remove"

_DEFAULT = object()


@dataclass(frozen=True)
class RekeyResult:
    documents: int          # document files encrypted again
    snapshots_removed: int
    snapshots_left: Optional[int]  # copies that still open with an earlier password, None if that could not be checked


def _fingerprint(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class VaultManager:
    """Manages vault file operations and entry storage."""

    AUTO_LOCK_TIMEOUT = 300  # 5 minutes

    def __init__(
        self,
        vault_path: str,
        password: bytes,
        *,
        auto_lock_seconds=_DEFAULT,
        read_only: bool = False,
        backups: bool = True,
        backup_keep_recent: int = 10,
        backup_keep_daily: int = 14,
        trash_days: Optional[int] = TRASH_DAYS,
    ):
        """Initialize vault manager.

        ``auto_lock_seconds`` defaults to AUTO_LOCK_TIMEOUT; pass None to turn
        the background auto-lock thread off (the Qt GUI tracks idle itself).
        ``read_only`` skips the file lock and refuses every save.
        ``trash_days`` is how long trashed entries are kept; None keeps them
        until they are deleted by hand.
        """
        self.vault_path = os.path.abspath(vault_path)
        self.crypto = VaultCrypto(password)
        self.master_key: Optional[bytearray] = None  # the only copy kept; overwritten by a lock
        self.is_locked = True
        self.read_only = read_only
        self.trash_days = trash_days
        self.auto_lock_seconds = self.AUTO_LOCK_TIMEOUT if auto_lock_seconds is _DEFAULT else auto_lock_seconds
        self.last_activity = time.time()
        self._lock = threading.RLock()
        self._entries: Dict[str, BaseEntry] = {}
        self._payload_extra: Dict[str, object] = {}  # payload keys written by a newer version
        self._auto_lock_thread: Optional[threading.Thread] = None
        self._stop_auto_lock = threading.Event()
        self._lock_wanted = threading.Event()  # asks a running password change to stop
        self._attachment_storage: Optional[AttachmentStorage] = None
        self._salt: Optional[bytes] = None
        self._kdf_params: Optional[Dict[str, int]] = None
        self._fingerprint: Optional[str] = None
        self._file_lock = VaultFileLock(self.vault_path)
        self._lock_listeners: List[Callable[[str], None]] = []
        self.backups = (
            BackupStore(self.vault_path, keep_recent=backup_keep_recent, keep_daily=backup_keep_daily)
            if backups else None
        )

    # ------------------------------------------------------------------ lifecycle

    def create_vault(self, kdf_params: Optional[Dict[str, int]] = None):
        """Create a new vault file. Raises FileExistsError if vault file already exists."""
        if os.path.exists(self.vault_path):
            raise FileExistsError(f"Vault file already exists: {self.vault_path}")
        if self.read_only:
            raise VaultReadOnlyError("Cannot create a vault in read-only mode")
        params = dict(DEFAULT_KDF_PARAMS)
        params.update(kdf_params or {})
        self._file_lock.acquire()
        try:
            salt = self.crypto.generate_salt()
            master_key = self.crypto.derive_master_key(salt, **params)
            plaintext = serialize_vault_data({"entries": []})
            nonce, ciphertext = self.crypto.encrypt_aes_gcm(plaintext, master_key)
            data = build_vault_bytes(salt, params, nonce, ciphertext)
            atomic_write_bytes(self.vault_path, data, overwrite=False, private=True)
        except BaseException:
            self._file_lock.release()
            raise
        with self._lock:
            self.master_key = master_key
            self._salt = salt
            self._kdf_params = params
            self._fingerprint = _fingerprint(data)
            self._entries = {}
            self._payload_extra = {}
            self._init_attachment_storage()
            self.is_locked = False
            self.crypto.forget_password()  # the key is all it takes from here on
        _safe_log("vault_created", vault_path=self.vault_path, source="core")
        self._update_activity()
        self._start_auto_lock()

    def unlock_vault(self) -> bool:
        """Unlock vault by reading and decrypting vault file.

        Raises FileNotFoundError, ValueError (damaged file), InvalidTag (wrong
        password or tampered file) or VaultInUseError (open elsewhere).
        """
        try:
            return self._unlock(lambda vf: self.crypto.derive_master_key(vf.salt, **vf.kdf_params))
        except VaultInUseError:
            raise  # the password was not even tried; the caller may wait and try again
        except BaseException:
            self.crypto.forget_password()
            raise

    def unlock_with_key(self, key: bytes, salt: bytes) -> bool:
        """Unlock with a vault key taken earlier by ``key_for_quick_unlock``, without the master password.

        The file is authenticated exactly as with a password. Raises
        VaultKeyOutdatedError if the vault has been given a new key since.
        """
        def stored_key(vf):
            if not hmac.compare_digest(bytes(vf.salt), bytes(salt)):
                raise VaultKeyOutdatedError("The vault's key was changed since quick unlock was set up")
            return bytearray(key)
        return self._unlock(stored_key, reason="windows_hello")

    def key_for_quick_unlock(self) -> Tuple[bytes, bytes]:
        """(vault key, salt) of the unlocked vault. The key opens the vault: only ever store it encrypted."""
        with self._lock:
            self._require_unlocked()
            return bytes(self.master_key), bytes(self._salt)

    def _unlock(self, get_key: Callable[[object], bytearray], reason: Optional[str] = None) -> bool:
        if not os.path.exists(self.vault_path):
            _safe_log("unlock_failed", vault_path=self.vault_path, reason="vault_missing", source="core")
            raise FileNotFoundError(f"Vault file not found: {self.vault_path}")
        if not self.read_only:
            self._file_lock.acquire()
        try:
            with open(self.vault_path, "rb") as f:
                data = f.read()
            try:
                vf = parse_vault_bytes(data)
            except ValueError:
                _safe_log("unlock_failed", vault_path=self.vault_path, reason="vault_damaged", source="core")
                raise
            params = vf.kdf_params
            master_key = get_key(vf)
            try:
                plaintext = self.crypto.decrypt_aes_gcm(vf.nonce, vf.ciphertext, master_key)
            except InvalidTag:
                _safe_log("unlock_failed", vault_path=self.vault_path, reason="bad_password_or_corrupt", source="core")
                raise InvalidTag("Authentication failed: vault may be corrupted or password incorrect")
            vault_data = deserialize_vault_data(plaintext)
            entries: Dict[str, BaseEntry] = {}
            for entry_data in vault_data.get("entries", []):
                entry = self._entry_from_dict(entry_data)
                entries[entry.entry_id] = entry
        except BaseException:
            self._file_lock.release()
            raise
        with self._lock:
            self.master_key = master_key
            self._salt = vf.salt
            self._kdf_params = params
            self._fingerprint = _fingerprint(data)
            self._entries = entries
            self._payload_extra = {k: v for k, v in vault_data.items() if k != "entries"}
            self._init_attachment_storage()
            self.is_locked = False
            self.crypto.forget_password()  # the key is all it takes from here on
            if not self.read_only and self._payload_extra.get(REMOVE):
                self._finish_removal()
                self._wipe_retired_files()
        _safe_log("unlock_succeeded", vault_path=self.vault_path, reason=reason, source="core")
        self._update_activity()
        self._start_auto_lock()
        return True

    def verify_password(self, candidate: bytes) -> bool:
        """Check a candidate master password against the currently unlocked vault.

        Derives a key from ``candidate`` with the salt and Argon2id settings
        captured at unlock and compares it in constant time against the
        in-memory master key. Nothing is read from disk and no state changes.
        Any failure returns False instead of raising.
        """
        try:
            with self._lock:
                if self.is_locked or self.master_key is None or self._salt is None:
                    return False
                salt, params = self._salt, dict(self._kdf_params)
            if isinstance(candidate, str):
                candidate = candidate.encode("utf-8")
            if not isinstance(candidate, (bytes, bytearray)) or len(candidate) == 0:
                return False
            probe = VaultCrypto(candidate)
            try:
                derived = probe.derive_master_key(salt, **params)
            finally:
                probe.forget_password()
            with self._lock:
                same = self.master_key is not None and hmac.compare_digest(derived, self.master_key)
            wipe(derived)
            return same
        except Exception:
            return False

    @property
    def kdf_params(self) -> Optional[Dict[str, int]]:
        """Argon2id settings of the unlocked vault (None while locked)."""
        return dict(self._kdf_params) if self._kdf_params else None

    def add_lock_listener(self, callback: Callable[[str], None]) -> None:
        """Call ``callback(reason)`` after the vault locks (from whichever thread locked it)."""
        self._lock_listeners.append(callback)

    def lock_vault(self, reason: str = "manual"):
        """Lock vault and clear sensitive data from memory. Stops a password change that has not switched over yet."""
        self._lock_wanted.set()
        self._stop_auto_lock.set()
        # Join outside the mutex: the worker takes it before locking.
        worker = self._auto_lock_thread
        if worker and worker is not threading.current_thread():
            worker.join(timeout=1.0)
        with self._lock:
            was_unlocked = not self.is_locked
            # master_key goes first so no save can run against cleared entries.
            if self.master_key:
                wipe(self.master_key)
                self.master_key = None
            self.is_locked = True
            self.crypto.forget_password()
            self._entries.clear()
            self._payload_extra = {}
            self._attachment_storage = None
            self._salt = None
            self._kdf_params = None
            self._fingerprint = None
            self._file_lock.release()
            self._lock_wanted.clear()
        _safe_log("vault_locked", vault_path=self.vault_path, reason=reason, source="core")
        if was_unlocked:
            for callback in list(self._lock_listeners):
                try:
                    callback(reason)
                except Exception:
                    pass

    # ------------------------------------------------------------------ saving

    def _require_unlocked(self):
        if self.is_locked or self.master_key is None:
            raise VaultLockedError("Vault is locked")

    def _serialize_entries(self) -> bytes:
        return serialize_vault_data({
            **self._payload_extra,
            "entries": [self._entry_to_dict(e) for e in self._entries.values()],
        })

    def _read_disk(self) -> bytes:
        try:
            with open(self.vault_path, "rb") as f:
                return f.read()
        except FileNotFoundError:
            raise VaultChangedOnDiskError("The vault file is missing on disk; refusing to recreate it")

    def _check_disk_unchanged(self) -> bytes:
        current = self._read_disk()
        if _fingerprint(current) != self._fingerprint:
            raise VaultChangedOnDiskError(
                "The vault file was changed by another program since it was opened; refusing to overwrite it"
            )
        return current

    def _seal(self, plaintext: bytes, salt: bytes, params: Dict[str, int], master_key: bytes) -> bytes:
        nonce, ciphertext = self.crypto.encrypt_aes_gcm(plaintext, master_key)
        return build_vault_bytes(salt, params, nonce, ciphertext)

    def _write_vault(self, data: bytes) -> None:
        """Replace the vault file with ``data``, keeping what is there now as a snapshot."""
        current = self._check_disk_unchanged()
        if self.backups is not None:
            self.backups.snapshot_bytes(current)
        atomic_write_bytes(self.vault_path, data, private=True)
        self._fingerprint = _fingerprint(data)
        if os.path.isdir(self.vault_path + ".attachments"):
            private_folder(self.vault_path + ".attachments")  # the snapshots' folder was seen to above

    def save_vault(self):
        """Save current vault state to file. Raises VaultLockedError if vault is locked."""
        with self._lock:
            self._require_unlocked()
            if self.read_only:
                raise VaultReadOnlyError("Vault is open read-only")
            self._write_vault(self._seal(self._serialize_entries(), self._salt, self._kdf_params, self.master_key))
            self._finish_removal()
            self._wipe_retired_files()
        self._update_activity()

    def _mutate(self, change: Callable[[], None]) -> None:
        """Apply ``change`` to the entries, save, and roll back if either fails.

        ``change`` must put new objects into ``self._entries`` rather than
        altering the ones already there: only the dictionary is rolled back.
        Expired trash goes out with the same save. Document files of removed
        entries are wiped only once the vault is safely on disk without them.
        """
        with self._lock:
            self._require_unlocked()
            before = dict(self._entries)
            try:
                change()
                for entry_id in self._expired_trash():
                    del self._entries[entry_id]
                self.save_vault()
            except BaseException:
                self._entries = before
                raise
            for entry_id, entry in before.items():
                if entry_id not in self._entries:
                    self._wipe_document_file(entry)

    def _expired_trash(self) -> List[str]:
        """Trashed entries past their time. Unreadable entries never expire on their own."""
        if self.trash_days is None:
            return []
        cutoff = _utc_now() - timedelta(days=self.trash_days)
        expired = []
        for entry_id, entry in self._entries.items():
            if entry.is_trashed and not isinstance(entry, OpaqueEntry):
                deleted = datetime.fromisoformat(entry.deleted_at)
                if deleted.tzinfo is not None:
                    deleted = deleted.astimezone(timezone.utc).replace(tzinfo=None)
                if deleted < cutoff:
                    expired.append(entry_id)
        return expired

    def _wipe_document_file(self, entry: BaseEntry) -> None:
        if isinstance(entry, DocumentEntry) and self._attachment_storage:
            doomed = [entry.file_reference]
            for ref in doomed:  # and the copies earlier keys of the vault used, if any are left
                doomed += [old for _salt, files in self._retired() for old, new in files.items()
                           if new == ref and old not in doomed]
            for ref in doomed:
                try:
                    self._attachment_storage.delete_file(ref)
                except Exception:
                    pass  # an orphaned encrypted file is harmless

    # ------------------------------------------------------------------ entries

    def add_entry(self, entry: BaseEntry):
        """Add an entry, or replace the entry with the same id.

        Replacing keeps the original ``created`` time and any fields this
        build does not know about. Prefer update_entry for edits.
        """
        if isinstance(entry, OpaqueEntry):
            raise ValueError("Unreadable entries cannot be saved from this version")

        def change():
            existing = self._entries.get(entry.entry_id)
            if existing is not None:
                self._carry_over(existing, entry)
            entry.update_modified()
            self._entries[entry.entry_id] = entry

        self._mutate(change)
        self._update_activity()

    def update_entry(self, entry: BaseEntry):
        """Replace an existing entry, keeping its id, created time and unknown fields."""
        def change():
            existing = self._entries.get(entry.entry_id)
            if existing is None:
                raise KeyError(f"Entry not found: {entry.entry_id}")
            if isinstance(existing, OpaqueEntry) or isinstance(entry, OpaqueEntry):
                raise ValueError("Unreadable entries cannot be edited from this version")
            if existing.get_entry_type() != entry.get_entry_type():
                raise ValueError("An entry cannot change its type")
            self._carry_over(existing, entry)
            entry.update_modified()
            self._entries[entry.entry_id] = entry

        self._mutate(change)
        self._update_activity()

    @staticmethod
    def _carry_over(existing: BaseEntry, entry: BaseEntry) -> None:
        entry.created = existing.created
        extra = dict(getattr(existing, "_extra", {}) or {})
        extra.update(getattr(entry, "_extra", {}) or {})
        entry._extra = extra
        entry.inherit_optional(existing)
        if isinstance(entry, CredentialEntry) and isinstance(existing, CredentialEntry):
            entry.record_password_change(existing)

    def get_entry(self, entry_id: str) -> Optional[BaseEntry]:
        """Get entry by ID, including one in the trash. Raises VaultLockedError if vault is locked."""
        with self._lock:
            self._require_unlocked()
            entry = self._entries.get(entry_id)
        self._update_activity()
        return entry

    def list_entries(self, entry_type: Optional[str] = None, include_opaque: bool = False) -> List[BaseEntry]:
        """List entries, optionally filtered by type. Items in the trash are left out (see list_trash).

        Unreadable entries are left out unless ``include_opaque`` is set, so
        callers that expect a concrete model class never receive one.
        """
        with self._lock:
            self._require_unlocked()
            entries = [e for e in self._entries.values() if not e.is_trashed]
        self._update_activity()
        if not include_opaque:
            entries = [e for e in entries if not isinstance(e, OpaqueEntry)]
        if entry_type:
            entries = [e for e in entries if e.get_entry_type() == entry_type]
        return entries

    def delete_entry(self, entry_id: str) -> bool:
        """Delete entry by ID for good, skipping the trash. Returns True if deleted, False if not found.

        A document's attachment is wiped only after the vault has been saved
        without the entry, so a failed save never leaves a dangling reference.
        """
        with self._lock:
            self._require_unlocked()
            if entry_id not in self._entries:
                return False
            self._mutate(lambda: self._entries.pop(entry_id))
        self._update_activity()
        return True

    # ------------------------------------------------------------------ organisation
    # None of these touch ``modified``: the contents of the entry stay the same.

    def _change_optional(self, entry_ids: Iterable[str], **changes) -> None:
        entry_ids = list(entry_ids)
        if not entry_ids:
            return

        def change():
            for entry_id in entry_ids:
                existing = self._entries.get(entry_id)
                if existing is None:
                    raise KeyError(f"Entry not found: {entry_id}")
                self._entries[entry_id] = existing.with_changes(**changes)
        self._mutate(change)
        self._update_activity()

    def set_favorite(self, entry_id: str, favorite: bool) -> None:
        self.set_favorites([entry_id], favorite)

    def set_favorites(self, entry_ids: Iterable[str], favorite: bool) -> None:
        """Mark or unmark several entries with a single save."""
        self._change_optional(entry_ids, favorite=bool(favorite))

    def set_tags(self, entry_id: str, tags: Iterable[str]) -> None:
        self._change_optional([entry_id], tags=clean_tags(tags))

    def change_tags(self, entry_ids: Iterable[str], add: Iterable[str] = (), remove: Iterable[str] = ()) -> int:
        """Add and remove tags on several entries with a single save. Returns how many entries changed.

        Capitals do not matter, and a tag an entry already has keeps its spelling.
        """
        add, gone = clean_tags(add), {tag.casefold() for tag in clean_tags(remove)}
        with self._lock:
            self._require_unlocked()
            changed: Dict[str, BaseEntry] = {}
            for entry_id in entry_ids:
                existing = self._entries.get(entry_id)
                if existing is None:
                    raise KeyError(f"Entry not found: {entry_id}")
                had = existing.tags or []
                tags = [t for t in clean_tags([*had, *add]) if t.casefold() not in gone]
                if tags != had:
                    changed[entry_id] = existing.with_changes(tags=tags)
            if changed:
                self._mutate(lambda: self._entries.update(changed))
        self._update_activity()
        return len(changed)

    def clear_password_history(self, entry_id: str) -> None:
        self._change_optional([entry_id], password_history=[])

    def trash_entry(self, entry_id: str) -> None:
        """Move an entry to the trash. A document keeps its encrypted file until it is purged."""
        self.trash_entries([entry_id])

    def trash_entries(self, entry_ids: Iterable[str]) -> None:
        """Move several entries to the trash with a single save. They share the time they were deleted."""
        self._change_optional(entry_ids, deleted_at=_utc_now().isoformat())

    def restore_entry(self, entry_id: str) -> None:
        """Take an entry back out of the trash."""
        self.restore_entries([entry_id])

    def restore_entries(self, entry_ids: Iterable[str]) -> None:
        """Take several entries back out of the trash with a single save."""
        self._change_optional(entry_ids, deleted_at="")

    def merge_entries(self, kept_id: str, other_ids: Iterable[str]) -> List[str]:
        """Merge logins into ``kept_id`` and move the others to the trash, unchanged, with a single save.

        Returns what the kept login took over. Raises MergeConflict, and
        changes nothing, if something would be lost.
        """
        other_ids = list(dict.fromkeys(other_ids))
        if not other_ids or kept_id in other_ids:
            raise ValueError("Choose at least two different logins")
        took: List[str] = []

        def change():
            logins = [self._entries.get(entry_id) for entry_id in (kept_id, *other_ids)]
            for entry in logins:
                if not isinstance(entry, CredentialEntry) or entry.is_trashed:
                    raise ValueError("Only logins that are not in the trash can be merged")
            merged, taken = merge_logins(logins[0], logins[1:])
            self._carry_over(logins[0], merged)
            merged.update_modified()
            self._entries[kept_id] = merged
            deleted_at = _utc_now().isoformat()
            for entry in logins[1:]:
                self._entries[entry.entry_id] = entry.with_changes(deleted_at=deleted_at)
            took.extend(taken)
        self._mutate(change)
        self._update_activity()
        return took

    def list_trash(self) -> List[BaseEntry]:
        """Entries in the trash, unreadable ones included."""
        with self._lock:
            self._require_unlocked()
            entries = [e for e in self._entries.values() if e.is_trashed]
        self._update_activity()
        return entries

    def empty_trash(self) -> int:
        """Delete everything in the trash for good, with a single save. Returns how many went."""
        with self._lock:
            doomed = [e.entry_id for e in self.list_trash()]
            if doomed:
                self._mutate(lambda: [self._entries.pop(entry_id) for entry_id in doomed])
        return len(doomed)

    def search(self, query: str, entry_type: Optional[str] = None) -> List[BaseEntry]:
        """Entries whose non-secret fields contain ``query`` (case-insensitive)."""
        from ..models.schema import entry_matches
        return [e for e in self.list_entries(entry_type, include_opaque=True) if entry_matches(e, query)]

    # ------------------------------------------------------------------ documents

    def add_document(self, source_path: str, category: str = "General", site_note: str = "",
                     mime_type: Optional[str] = None) -> DocumentEntry:
        """Encrypt ``source_path`` into the attachment store and add a document entry for it."""
        import mimetypes
        with self._lock:
            self._require_unlocked()
            if self.read_only:
                raise VaultReadOnlyError("Vault is open read-only")
        with open(source_path, "rb") as fh:
            data = fh.read()
        with self._lock:  # a lock or a password change in the middle would leave the file under a key that is gone
            self._require_unlocked()
            storage = self.get_attachment_storage()
            file_uuid, file_hash = storage.store_file(data)
            try:
                entry = DocumentEntry(
                    filename=os.path.basename(source_path),
                    mime_type=mime_type or mimetypes.guess_type(source_path)[0] or "application/octet-stream",
                    file_reference=file_uuid,
                    file_size=len(data),
                    file_hash=file_hash,
                    category=category or "General",
                    site_note=site_note,
                )
                self.add_entry(entry)
            except BaseException:
                try:
                    storage.delete_file(file_uuid)
                except Exception:
                    pass
                raise
        return entry

    def read_document(self, entry_id: str) -> bytes:
        """Decrypt a document attachment and check it against its recorded hash."""
        with self._lock:
            self._require_unlocked()
            entry = self._entries.get(entry_id)
            if not isinstance(entry, DocumentEntry):
                raise KeyError(f"Document not found: {entry_id}")
            data = self.get_attachment_storage().retrieve_file(entry.file_reference)
        if hashlib.sha256(data).hexdigest() != entry.file_hash:
            raise AttachmentIntegrityError(f"Attachment for '{entry.filename}' failed its integrity check")
        self._update_activity()
        return data

    def export_document(self, entry_id: str, dest_path: str) -> None:
        """Write a decrypted, hash-verified copy of a document to ``dest_path``."""
        atomic_write_bytes(dest_path, self.read_document(entry_id))

    # ------------------------------------------------------------------ import / export

    def import_entries(self, entries: List[BaseEntry], attachments: Optional[Dict[str, bytes]] = None,
                       codes: Optional[Dict[str, str]] = None) -> int:
        """Add many entries with a single save. Returns how many were added, ``codes`` included.

        ``codes`` puts two-factor secrets into logins that have none, by entry id.
        If one of those logins is gone or has a secret by now, nothing is added.

        Entries whose id already exists get a fresh id. Document entries take
        their file from ``attachments`` (keyed by the entry's original
        ``file_reference``); each file is re-encrypted under this vault's key.
        If anything fails, nothing is added and stored files are removed.
        """
        import uuid
        attachments = attachments or {}
        with self._lock:
            self._require_unlocked()
            if self.read_only:
                raise VaultReadOnlyError("Vault is open read-only")
            storage = self.get_attachment_storage()
            stored: List[str] = []
            try:
                prepared = []
                for entry in entries:
                    if entry.entry_id in self._entries or any(e.entry_id == entry.entry_id for e in prepared):
                        if isinstance(entry, OpaqueEntry):
                            entry.raw["entry_id"] = str(uuid.uuid4())
                            entry.entry_id = entry.raw["entry_id"]
                        else:
                            entry.entry_id = str(uuid.uuid4())
                    if entry.is_trashed:  # full time in this vault's trash, however old the export is
                        entry = entry.with_changes(deleted_at=_utc_now().isoformat())
                    if isinstance(entry, DocumentEntry):
                        data = attachments.get(entry.file_reference)
                        if data is None:
                            raise ValueError(f"The file for document '{entry.filename}' is missing from the import")
                        if hashlib.sha256(data).hexdigest() != entry.file_hash:
                            raise AttachmentIntegrityError(f"The file for '{entry.filename}' failed its integrity check")
                        new_ref, _ = storage.store_file(data)
                        stored.append(new_ref)
                        entry.file_reference = new_ref
                    prepared.append(entry)

                def change():
                    for entry_id, secret in (codes or {}).items():
                        existing = self._entries.get(entry_id)
                        if not isinstance(existing, CredentialEntry) or existing.is_trashed or existing.totp_secret:
                            raise ValueError("One of the logins has changed. Start the import again.")
                        login = copy.copy(existing)
                        login.totp_secret = secret
                        login.update_modified()
                        self._entries[entry_id] = login
                    for entry in prepared:
                        self._entries[entry.entry_id] = entry
                self._mutate(change)
            except BaseException:
                for ref in stored:
                    try:
                        storage.delete_file(ref)
                    except Exception:
                        pass
                raise
        self._update_activity()
        return len(prepared) + len(codes or {})

    def export_records(self) -> tuple:
        """All entries as stored dictionaries plus every document's verified file bytes."""
        with self._lock:
            self._require_unlocked()
            entries = list(self._entries.values())
        records = [self._entry_to_dict(e) for e in entries]
        files = {e.file_reference: self.read_document(e.entry_id) for e in entries if isinstance(e, DocumentEntry)}
        return records, files

    # ------------------------------------------------------------------ maintenance

    def change_password(self, current: bytes, new: bytes, kdf_params: Optional[Dict[str, int]] = None,
                        remove_snapshots: bool = False) -> RekeyResult:
        """Change the master password. Raises WrongPasswordError if ``current`` is not the one in use now.

        Snapshots taken so far keep opening with the password they were made
        with, unless ``remove_snapshots`` wipes them. Raises VaultLockedError if
        the vault is locked meanwhile; the old password then still works.
        """
        with self._lock:
            self._require_unlocked()
            if self.read_only:
                raise VaultReadOnlyError("Vault is open read-only")
            if not self.verify_password(current):
                raise WrongPasswordError("That is not the current master password")
            return self.rekey(new, kdf_params, remove_snapshots, reason=None if new == current else "new_password")

    def rekey(self, password: bytes, kdf_params: Optional[Dict[str, int]] = None,
              remove_snapshots: bool = False, reason: Optional[str] = None) -> RekeyResult:
        """Give the vault a new key, made from ``password`` and a fresh salt.

        Every document is first encrypted again under a new name and read back.
        Replacing the vault file then switches to the new key in one step, so an
        interruption leaves either the old password or the new one working, with
        all documents. Only after that are old copies removed. ``lock_vault``
        stops it between documents, so locking never waits for all of them.
        """
        def go_on():
            if self._lock_wanted.is_set():
                raise VaultLockedError("The vault was locked, so nothing was changed")
        with self._lock:
            self._require_unlocked()
            if self.read_only:
                raise VaultReadOnlyError("Vault is open read-only")
            if not password:
                raise VaultPasswordNeededError("A master password is needed to change the vault's key")
            current = self._check_disk_unchanged()
            documents = self._document_files()
            self._check_free_space(documents, len(current))
            params = {**self._kdf_params, **(kdf_params or {})}
            crypto = VaultCrypto(password)
            salt = crypto.generate_salt()
            master_key = crypto.derive_master_key(salt, **params)
            storage = AttachmentStorage(f"{self.vault_path}.attachments", master_key)
            before = self._entries, self._payload_extra, self._fingerprint
            files: Dict[str, str] = {}
            data = None
            try:
                for ref, entry in documents.items():
                    go_on()
                    content = self._read_document_file(ref, entry)
                    files[ref], _ = storage.store_file(content)
                    if storage.retrieve_file(files[ref]) != content:
                        raise AttachmentIntegrityError("A document did not read back correctly; nothing was changed")
                self._entries = {i: self._with_files(e, files) for i, e in self._entries.items()}
                self._payload_extra = swap_references({k: v for k, v in before[1].items() if k != RETIRED}, files)
                retired = list(before[1].get(RETIRED) or [])
                if files:
                    retired.append({"salt": self._salt, "files": files})
                if retired:
                    self._payload_extra[RETIRED] = retired
                if remove_snapshots:
                    doomed = set(before[1].get(REMOVE) or []) | {self._salt} | set(self._snapshots().salts()) - {None}
                    self._payload_extra[REMOVE] = sorted(doomed)
                plaintext = self._serialize_entries()
                data = self._seal(plaintext, salt, params, master_key)
                self._prove(data, password, plaintext)
                go_on()
                self._write_vault(data)
                if self._read_disk() != data:
                    atomic_write_bytes(self.vault_path, current, private=True)
                    raise OSError(errno.EIO, "The vault did not read back correctly; the old one was put back")
            except BaseException:
                try:
                    switched = data is not None and self._read_disk() == data
                except Exception:
                    switched = None  # cannot tell, so leave every document file where it is
                if not switched:
                    self._entries, self._payload_extra, self._fingerprint = before
                    for ref in files.values() if switched is False else ():
                        try:
                            storage.discard_file(ref)
                        except Exception:
                            pass
                    crypto.forget_password()
                    wipe(master_key)
                    raise
            # The new password is in force from here on. Nothing below may report a failure.
            crypto.forget_password()
            self.crypto = crypto
            wipe(self.master_key)
            self.master_key = master_key
            self._salt = salt
            self._kdf_params = params
            self._fingerprint = _fingerprint(data)
            self._attachment_storage = storage
            removed = self._remove_snapshots(data) if remove_snapshots else 0
            self._finish_removal()
            self._wipe_retired_files()
            try:
                store = self._snapshots()
                left: Optional[int] = sum(s != salt for s in store.salts()) + len(store.leftovers())
            except OSError:
                left = None
        _safe_log("key_changed", vault_path=self.vault_path, reason=reason, source="core")
        self._update_activity()
        return RekeyResult(documents=len(files), snapshots_removed=removed, snapshots_left=left)

    def _snapshots(self) -> BackupStore:
        return self.backups or BackupStore(self.vault_path)

    def _prove(self, data: bytes, password: bytes, plaintext: bytes) -> None:
        """Open ``data`` from scratch with ``password``, before it replaces anything."""
        vf = parse_vault_bytes(data)
        probe, key = VaultCrypto(password), bytearray()
        try:
            key = probe.derive_master_key(vf.salt, **vf.kdf_params)
            if probe.decrypt_aes_gcm(vf.nonce, vf.ciphertext, key) != plaintext:
                raise ValueError("The new vault did not read back correctly; nothing was changed")
        finally:
            probe.forget_password()
            wipe(key)

    def _check_free_space(self, documents: Iterable[str], vault_size: int) -> None:
        storage = self.get_attachment_storage()
        needed = vault_size * 3 + (8 << 20)
        for ref in documents:
            try:
                needed += os.path.getsize(storage.path(ref))
            except OSError:
                pass  # reading it reports the problem by name
        if shutil.disk_usage(os.path.dirname(self.vault_path)).free < needed:
            raise OSError(errno.ENOSPC, f"Not enough free space: this needs about {needed / (1 << 20):.0f} MB "
                                        "until it is finished")

    def _document_files(self) -> Dict[str, Optional[DocumentEntry]]:
        """Every document file the vault refers to, with its entry where this version can read it.

        Items and fields written by a newer version are searched too, so their files are not left behind.
        """
        storage = self.get_attachment_storage()
        found: Dict[str, Optional[DocumentEntry]] = {}
        unknown = [v for k, v in self._payload_extra.items() if k != RETIRED]
        for entry in self._entries.values():
            if isinstance(entry, DocumentEntry):
                found[entry.file_reference] = entry
            unknown.append(entry.raw if isinstance(entry, OpaqueEntry) else getattr(entry, "_extra", None))
        for ref in find_references(unknown):
            if ref not in found and os.path.exists(storage.path(ref)):
                found[ref] = None
        return found

    def _read_document_file(self, ref: str, entry: Optional[DocumentEntry]) -> bytes:
        try:
            content = self.get_attachment_storage().retrieve_file(ref)
            if entry is None or hashlib.sha256(content).hexdigest() == entry.file_hash:
                return content
        except (FileNotFoundError, InvalidTag, ValueError):
            pass
        name = f"The document '{entry.filename}'" if entry else "A document from a newer version of Faraday"
        where = " (in the trash)" if entry and entry.is_trashed else ""
        raise AttachmentIntegrityError(f"{name}{where} is missing or damaged, so nothing was changed. "
                                       "Restore its file from a full backup, or delete the item, then try again")

    @staticmethod
    def _with_files(entry: BaseEntry, files: Dict[str, str]) -> BaseEntry:
        """A copy of ``entry`` that points at the new document files."""
        clone = copy.copy(entry)
        if isinstance(clone, OpaqueEntry):
            clone.raw = swap_references(clone.raw, files)
            return clone
        if getattr(clone, "_extra", None):
            clone._extra = swap_references(clone._extra, files)
        if isinstance(clone, DocumentEntry):
            clone.file_reference = files[clone.file_reference]
        return clone

    def _retired(self) -> List[Tuple[bytes, Dict[str, str]]]:
        """(salt, {old reference: new reference}) for each earlier key whose document files are still kept."""
        records = self._payload_extra.get(RETIRED)
        return [(r["salt"], r["files"]) for r in records if isinstance(r, dict) and isinstance(r.get("salt"), bytes)
                and isinstance(r.get("files"), dict)] if isinstance(records, list) else []

    def unused_documents(self) -> Dict[str, int]:
        """Encrypted document files that nothing needs any more, with their sizes.

        An interrupted password change leaves some behind, and so can restoring
        an older snapshot. A file counts as needed if the vault or any snapshot
        mentions it anywhere. If one snapshot cannot be read, because it is
        damaged or has an earlier key, nothing is reported.
        """
        with self._lock:
            self._require_unlocked()
            directory = f"{self.vault_path}.attachments"
            if self.read_only or not os.path.isdir(directory):
                return {}
            unused = {name[:-4] for name in os.listdir(directory) if name.endswith(".enc") and is_reference(name[:-4])}
            unused -= references_in(self._serialize_entries())
            if not unused:
                return {}
            for snapshot in self._snapshots().list():
                try:
                    with open(snapshot.path, "rb") as fh:
                        vf = parse_vault_bytes(fh.read())
                    if vf.salt != self._salt:
                        return {}
                    unused -= references_in(self.crypto.decrypt_aes_gcm(vf.nonce, vf.ciphertext, self.master_key))
                except (OSError, ValueError, InvalidTag):
                    return {}
            storage, found = self.get_attachment_storage(), {}
            for ref in sorted(unused):
                try:
                    found[ref] = os.path.getsize(storage.path(ref))
                except OSError:
                    pass  # gone in the meantime
            return found

    def remove_unused_documents(self, agreed: Iterable[str]) -> int:
        """Wipe those of the ``agreed`` files that are still unused. Returns how many went."""
        with self._lock:
            self._require_unlocked()
            if self.read_only:
                raise VaultReadOnlyError("Vault is open read-only")
            self._check_disk_unchanged()  # another copy of the vault may need them
            agreed, storage = set(agreed), self.get_attachment_storage()
            return sum(storage.delete_file(ref) for ref in self.unused_documents() if ref in agreed)

    def _wipe_retired_files(self) -> None:
        """Wipe document files of earlier keys once no snapshot needs them. Never raises: it can wait."""
        retired = self._retired()
        if not retired:
            return
        try:
            salts = self._snapshots().salts()
            if None in salts:
                return  # one of those may still need the files
            in_use, storage, keep, gone = set(self._document_files()), self.get_attachment_storage(), [], {}
            for salt, files in retired:
                if salt not in salts:
                    for ref in files:
                        if is_reference(ref) and ref not in in_use:
                            storage.delete_file(ref)
                if salt in salts or any(is_reference(r) and os.path.exists(storage.path(r)) for r in files):
                    keep.append({"salt": salt, "files": files})
                else:
                    gone.update(files)
            for record in keep:  # older copies now lead straight to the file that replaced the one just forgotten
                for old, new in record["files"].items():
                    while new in gone:
                        new = gone[new]
                    record["files"] = {**record["files"], old: new}
            self._payload_extra = {k: v for k, v in self._payload_extra.items() if k != RETIRED}
            if keep:
                self._payload_extra[RETIRED] = keep  # the shorter list is written by the next save
        except Exception:
            pass

    def _finish_removal(self) -> None:
        """Wipe copies of the vault that a password change was to remove and could not. Never raises: it can wait."""
        salts = self._payload_extra.get(REMOVE)
        if not isinstance(salts, list):
            return
        try:
            store, done = self._snapshots(), True
            leftovers = store.leftovers()
            for path in [b.path for b in store.list()] + leftovers:
                try:
                    doomed = store.salt_of(path) in salts
                except FileNotFoundError:
                    continue
                except OSError:
                    done = False  # held by another program, so it may be one of them
                    continue
                except ValueError:
                    doomed = path in leftovers  # cut short by a crash
                if doomed and not secure_delete_file(path):
                    done = False
            if done:  # the shorter payload is written by the next save
                self._payload_extra = {k: v for k, v in self._payload_extra.items() if k != REMOVE}
        except Exception:
            pass

    def _remove_snapshots(self, data: bytes) -> int:
        """Wipe every snapshot and leftover copy, then take a fresh snapshot of ``data``. Never raises."""
        store, removed = self._snapshots(), 0
        try:
            for b in store.list():
                removed += bool(secure_delete_file(b.path))
            for path in store.leftovers():
                secure_delete_file(path)
            if self.backups is not None:
                self.backups.snapshot_bytes(data)
        except Exception:
            pass
        return removed

    def _open_snapshot(self, backup_path: str, password: bytes) -> Tuple[bytes, bytes]:
        """(file, decrypted payload) of a snapshot."""
        with open(backup_path, "rb") as fh:
            data = fh.read()
        vf = parse_vault_bytes(data)
        probe, key = VaultCrypto(password), bytearray()
        try:
            key = probe.derive_master_key(vf.salt, **vf.kdf_params)
            return data, probe.decrypt_aes_gcm(vf.nonce, vf.ciphertext, key)
        except InvalidTag:
            if vf.salt != self._salt:
                raise SnapshotPasswordError("That password does not open that snapshot") from None
            raise InvalidTag("The snapshot is damaged") from None
        finally:
            probe.forget_password()
            wipe(key)

    def snapshot_opens(self, backup_path: str, password: bytes) -> bool:
        """Whether ``password`` is the one a snapshot was made with. False, too, if the snapshot cannot be read."""
        try:
            self._open_snapshot(backup_path, password)
            return True
        except (OSError, ValueError, InvalidTag):
            return False

    def restore_backup(self, backup_path: str, password: bytes) -> int:
        """Replace the vault file with a verified snapshot. Returns the snapshot's entry count.

        The snapshot is decrypted with ``password`` first; nothing changes if
        that fails. The current vault is snapshotted before being replaced,
        and the manager is locked afterwards so the caller unlocks afresh.
        Raises SnapshotPasswordError if the snapshot has an earlier key that
        ``password`` does not fit, InvalidTag if it is damaged.
        """
        data, plaintext = self._open_snapshot(backup_path, password)
        count = len(deserialize_vault_data(plaintext).get("entries", []))
        with self._lock:
            self._require_unlocked()
            if self.read_only:
                raise VaultReadOnlyError("Vault is open read-only")
            current = self._check_disk_unchanged()
            if self.backups is not None:
                self.backups.snapshot_bytes(current)
            atomic_write_bytes(self.vault_path, data, private=True)
            self._fingerprint = _fingerprint(data)
        self.lock_vault(reason="restored_backup")
        return count

    def export_full_backup(self, dest_dir: str) -> str:
        """Copy the vault and its attachments into a new, hash-verified folder under ``dest_dir``."""
        with self._lock:
            self._require_unlocked()
            current = self._check_disk_unchanged()
        store = self.backups or BackupStore(self.vault_path)
        return store.export_full(dest_dir, vault_bytes=current)

    # ------------------------------------------------------------------ (de)serialization

    def _entry_from_dict(self, data: dict) -> BaseEntry:
        """Create an entry from its stored dictionary, never losing data.

        Unknown types and malformed known types become OpaqueEntry; fields
        the model does not know are kept in ``entry._extra``.
        """
        if not isinstance(data, dict):
            return OpaqueEntry({"type": "unknown", "value": data}, problem="not a dictionary")
        entry_class = ENTRY_TYPE_REGISTRY.get(data.get("type"))
        if entry_class is None:
            return OpaqueEntry(data, problem="unknown type")
        try:
            entry = entry_class.from_dict(data)
            known = entry.to_dict()
        except Exception as exc:
            return OpaqueEntry(data, problem=f"unreadable fields ({exc.__class__.__name__})")
        used = entry.load_optional(data)
        entry._extra = {k: v for k, v in data.items() if k not in known and k not in used}
        return entry

    @staticmethod
    def _entry_to_dict(entry: BaseEntry) -> dict:
        if isinstance(entry, OpaqueEntry):
            return entry.to_dict()
        data = dict(getattr(entry, "_extra", None) or {})
        data.update(entry.to_dict())
        data.update(entry.optional_dict())
        return data

    # ------------------------------------------------------------------ attachments

    def _init_attachment_storage(self):
        """Initialize attachment storage."""
        if self.master_key is None:
            return
        attachments_dir = f"{self.vault_path}.attachments"
        self._attachment_storage = AttachmentStorage(attachments_dir, self.master_key)

    def get_attachment_storage(self) -> Optional[AttachmentStorage]:
        """Get attachment storage instance. Returns None if vault is locked."""
        if self.is_locked or self.master_key is None:
            return None
        if self._attachment_storage is None:
            self._init_attachment_storage()
        return self._attachment_storage

    # ------------------------------------------------------------------ auto-lock

    def _update_activity(self):
        """Update last activity timestamp."""
        self.last_activity = time.time()

    def _start_auto_lock(self):
        """Start the auto-lock thread unless auto-lock is turned off."""
        if not self.auto_lock_seconds:
            return
        self._stop_auto_lock.clear()
        if self._auto_lock_thread is None or not self._auto_lock_thread.is_alive():
            self._auto_lock_thread = threading.Thread(target=self._auto_lock_worker, daemon=True)
            self._auto_lock_thread.start()

    def _auto_lock_worker(self):
        """Auto-lock worker thread."""
        poll = min(10.0, max(0.05, self.auto_lock_seconds / 4))
        while not self._stop_auto_lock.wait(poll):
            if self.is_locked:
                break
            if time.time() - self.last_activity >= self.auto_lock_seconds:
                with self._lock:
                    if self.is_locked:
                        break
                    if time.time() - self.last_activity < self.auto_lock_seconds:
                        continue
                    self.lock_vault(reason="auto_timeout")
                break
