"""
The only object the Qt GUI uses to touch a vault.

* Every operation that derives a key or writes to disk runs on VAULT_POOL
  (one thread, so operations never overlap) and reports back on the GUI thread.
* Views get secret-free ``EntrySummary`` rows; secret values are read on
  demand with ``value()`` and never cached by the service.
* Rows and health findings are worked out once and kept until the next change.
* ``lock()`` clears everything immediately and emits ``locked``.
"""

import os
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable, Dict, FrozenSet, List, Optional, Tuple

from PySide6.QtCore import QObject, Signal

from ... import backup_reminder, breach, health, quick_unlock, recent
from ...models.entry import BaseEntry
from ...models.opaque_entry import OpaqueEntry
from ...models.schema import REGISTRY, entry_subtitle, entry_title, search_parts, spec_for, to_text
from ...vault.crypto import get_argon2_params
from ...vault.manager import VaultManager
from ...vault.security import exposed_to, restrict_vault
from .workers import VAULT_POOL, run_async

KDF_LEVELS = {
    "standard": ("Standard", "About half a second to unlock on a typical PC."),
    "high": ("High", "Roughly twice as slow to unlock, twice as slow to attack."),
    "maximum": ("Maximum", "Several seconds to unlock; for very sensitive vaults."),
}


@dataclass(frozen=True)
class EntrySummary:
    entry_id: str
    type_id: str
    title: str
    subtitle: str
    modified: Optional[datetime]
    created: Optional[datetime]
    search_text: str
    opaque: bool = False
    favorite: bool = False
    tags: Tuple[str, ...] = ()
    has_totp: bool = False
    deleted: Optional[datetime] = None


def _deleted_at(entry: BaseEntry) -> Optional[datetime]:
    value = entry.raw.get("deleted_at") if isinstance(entry, OpaqueEntry) else entry.deleted_at
    return datetime.fromisoformat(value) if entry.is_trashed else None


def summarize(entry: BaseEntry) -> EntrySummary:
    spec = spec_for(entry)
    return EntrySummary(
        entry_id=entry.entry_id,
        type_id=entry.get_entry_type() if spec else "_opaque",
        title=entry_title(entry),
        subtitle=entry_subtitle(entry),
        modified=getattr(entry, "modified", None),
        created=getattr(entry, "created", None),
        search_text="\n".join(search_parts(entry)).lower(),
        opaque=isinstance(entry, OpaqueEntry),
        favorite=bool(spec and entry.favorite),
        tags=tuple(entry.tags or ()) if spec else (),
        has_totp=bool(spec and getattr(entry, "totp_secret", "")),
        deleted=_deleted_at(entry),
    )


Done = Optional[Callable[[object], None]]
Fail = Optional[Callable[[BaseException], None]]


class VaultService(QObject):
    unlocked = Signal(str)
    locked = Signal(str)
    entriesChanged = Signal()
    busyChanged = Signal(bool)

    def __init__(self, settings, parent=None):
        super().__init__(parent)
        self.settings = settings
        self._manager: Optional[VaultManager] = None
        self._busy = 0
        self._rows: Optional[List[EntrySummary]] = None
        self._report: Optional[health.Report] = None
        self._flags: Dict[str, FrozenSet[str]] = {}
        self._breach: Optional[breach.Result] = None  # kept until the vault locks, never written down
        self._breach_stop: Optional[threading.Event] = None

    def _forget(self) -> None:
        self._rows = self._report = None
        self._flags = {}

    # ---------------------------------------------------------------- state

    @property
    def is_unlocked(self) -> bool:
        return self._manager is not None and not self._manager.is_locked

    @property
    def path(self) -> Optional[str]:
        return self._manager.vault_path if self._manager else None

    @property
    def manager(self) -> Optional[VaultManager]:
        return self._manager if self.is_unlocked else None

    def _run(self, fn, on_done: Done, on_error: Fail, changes: bool = False):
        self._busy += 1
        if self._busy == 1:
            self.busyChanged.emit(True)

        def finish():
            self._busy -= 1
            if self._busy == 0:
                self.busyChanged.emit(False)

        def done(result):
            finish()
            if changes:
                self._forget()
            if changes and self.is_unlocked:
                self.entriesChanged.emit()
            if on_done:
                on_done(result)

        def failed(exc):
            finish()
            if on_error:
                on_error(exc)

        run_async(fn, done, failed, pool=VAULT_POOL)

    def _new_manager(self, path: str, password: bytes) -> VaultManager:
        return VaultManager(
            path, password,
            auto_lock_seconds=None,  # the GUI tracks idle time itself
            backup_keep_recent=self.settings.backup_keep_recent,
            backup_keep_daily=self.settings.backup_keep_daily,
            trash_days=self.settings.trash_days or None,
        )

    # ---------------------------------------------------------------- open / create / lock

    def open(self, path: str, password: bytes, on_done: Done = None, on_error: Fail = None):
        if self.is_unlocked:
            self.lock("switch_vault")
        manager = self._new_manager(path, password)

        def work():
            manager.unlock_vault()
            try:
                if quick_unlock.enabled(path):
                    quick_unlock.password_used(path, manager.key_for_quick_unlock()[1])
            except OSError:
                pass  # a read-only app folder must not stop the vault from opening
            return manager
        self._run(work, self._opened(on_done), on_error)

    def open_with_hello(self, path: str, on_done: Done = None, on_error: Fail = None):
        """Open ``path`` after a Windows Hello check instead of the master password."""
        if self.is_unlocked:
            self.lock("switch_vault")
        manager, days = self._new_manager(path, b""), self.settings.hello_days

        def work():
            manager.unlock_with_key(*quick_unlock.vault_key(path, days))
            return manager
        self._run(work, self._opened(on_done), on_error)

    def _opened(self, on_done: Done):
        def done(m):
            self._manager = m
            recent.add_recent(m.vault_path)
            self.unlocked.emit(m.vault_path)
            if on_done:
                on_done(m.vault_path)
        return done

    def hello_ready(self, path: Optional[str]) -> bool:
        return bool(path) and quick_unlock.ready(path, self.settings.hello_days)

    def enable_hello(self, on_done: Done = None, on_error: Fail = None):
        """Turn on Windows Hello for the open vault. The caller has just checked the master password."""
        m = self._manager
        self._run(lambda: quick_unlock.enable(m.vault_path, *m.key_for_quick_unlock()), on_done, on_error)

    def change_password(self, current: bytes, new: bytes, level: Optional[str], remove_snapshots: bool,
                        on_done: Done = None, on_error: Fail = None):
        """Change the master password. ``level`` None keeps the key strength. Turns Windows Hello off."""
        m = self._manager

        def work():
            result = m.change_password(current, new, get_argon2_params(level) if level else None, remove_snapshots)
            try:
                quick_unlock.forget(m.vault_path)  # its copy of the key no longer opens the vault
            except OSError:
                pass  # and it is dropped the next time it is tried
            return result
        self._run(work, on_done, on_error, changes=True)

    def create(self, path: str, password: bytes, level: str = "standard",
               on_done: Done = None, on_error: Fail = None):
        if self.is_unlocked:
            self.lock("switch_vault")
        manager = self._new_manager(path, password)

        def work():
            manager.create_vault(kdf_params=get_argon2_params(level))
            return manager

        self._run(work, self._opened(on_done), on_error)

    def lock(self, reason: str = "manual") -> None:
        manager, self._manager = self._manager, None
        self._forget()
        self._forget_breach()
        if manager is not None and not manager.is_locked:
            manager.lock_vault(reason=reason)  # waits for any in-flight save
            self.locked.emit(reason)

    # ---------------------------------------------------------------- reading

    def summaries(self, type_id: Optional[str] = None) -> List[EntrySummary]:
        if not self.is_unlocked:
            return []
        if self._rows is None:
            rows = [summarize(e) for e in self._manager.list_entries(include_opaque=True)]
            rows.sort(key=lambda r: (r.title or "").lower())
            self._rows = rows
        return [r for r in self._rows if not type_id or r.type_id == type_id]

    def trash(self) -> List[EntrySummary]:
        """Items in the trash, most recently deleted first."""
        if not self.is_unlocked:
            return []
        rows = [summarize(e) for e in self._manager.list_trash()]
        rows.sort(key=lambda r: r.deleted.isoformat() if r.deleted else "", reverse=True)
        return rows

    def tags(self) -> Dict[str, int]:
        """Every tag in use with its item count, sorted by name. Spellings that differ only by case are one tag."""
        names: Dict[str, str] = {}
        counts: Dict[str, int] = {}
        for row in self.summaries():
            for tag in row.tags:
                key = tag.casefold()
                names.setdefault(key, tag)
                counts[key] = counts.get(key, 0) + 1
        return {names[k]: counts[k] for k in sorted(names)}

    def health(self) -> health.Report:
        """Findings for the current contents (entry ids and reasons only)."""
        if not self.is_unlocked:
            return health.Report()
        if self._report is None:
            self._report = health.check(self._manager.list_entries(), breach=self._breach)
            self._flags = {k: frozenset(v) for k, v in self._report.by_entry().items()}
        return self._report

    @property
    def breach_running(self) -> bool:
        return self._breach_stop is not None

    def check_breaches(self, path: str, on_done: Done = None, on_error: Fail = None):
        """Look the vault's passwords up in a downloaded list of leaked passwords. ``on_done(Report)``."""
        self.cancel_breach_check()
        passwords, stop = breach.passwords_of(self._manager.list_entries()), threading.Event()
        self._breach_stop = stop

        def done(result):
            if stop.is_set() or not self.is_unlocked:
                return
            self._breach_stop, self._breach = None, result
            self._forget()
            self.entriesChanged.emit()
            if on_done:
                on_done(self.health())

        def failed(exc):
            if stop.is_set():
                return
            self._breach_stop = None
            if on_error:
                on_error(exc)
        # Not on VAULT_POOL: a slow disk must not hold up saving.
        run_async(lambda: breach.check(path, passwords, stop.is_set), done, failed)

    def cancel_breach_check(self) -> None:
        if self._breach_stop is not None:
            self._breach_stop.set()
            self._breach_stop = None

    def _forget_breach(self) -> None:
        self.cancel_breach_check()
        self._breach = None

    def flags(self, entry_id: str) -> FrozenSet[str]:
        """The kinds of health finding that apply to one item."""
        self.health()
        return self._flags.get(entry_id, frozenset())

    def counts(self) -> Dict[str, int]:
        counts = {t: 0 for t in REGISTRY}
        for r in self.summaries():
            counts[r.type_id] = counts.get(r.type_id, 0) + 1
        return counts

    def entry(self, entry_id: str) -> Optional[BaseEntry]:
        """The live entry object. Treat it as read-only; edits go through update()."""
        return self._manager.get_entry(entry_id) if self.is_unlocked else None

    def value(self, entry_id: str, key: str) -> str:
        entry = self.entry(entry_id)
        spec = spec_for(entry) if entry else None
        if not spec:
            return ""
        return to_text(spec.field(key), getattr(entry, key, None))

    def backup_due(self) -> Optional[str]:
        """Why Home should remind of a full backup (see faraday.backup_reminder), or None."""
        if not self.is_unlocked:
            return None
        return backup_reminder.due(self.path, self.settings.backup_reminder_days, [r.created for r in self.summaries()])

    def backups(self):
        m = self.manager
        return m.backups.list() if m and m.backups else []

    # ---------------------------------------------------------------- writing (async)

    def add(self, entry: BaseEntry, on_done: Done = None, on_error: Fail = None):
        m = self._manager
        self._run(lambda: (m.add_entry(entry), entry.entry_id)[1], on_done, on_error, changes=True)

    def update(self, entry: BaseEntry, on_done: Done = None, on_error: Fail = None):
        m = self._manager
        self._run(lambda: (m.update_entry(entry), entry.entry_id)[1], on_done, on_error, changes=True)

    # Deleting for good. The usual delete is move_to_trash.
    def delete(self, entry_id: str, on_done: Done = None, on_error: Fail = None):
        m = self._manager
        self._run(lambda: m.delete_entry(entry_id), on_done, on_error, changes=True)

    def set_favorite(self, entry_id: str, favorite: bool, on_done: Done = None, on_error: Fail = None):
        m = self._manager
        self._run(lambda: m.set_favorite(entry_id, favorite), on_done, on_error, changes=True)

    def clear_password_history(self, entry_id: str, on_done: Done = None, on_error: Fail = None):
        m = self._manager
        self._run(lambda: m.clear_password_history(entry_id), on_done, on_error, changes=True)

    def move_to_trash(self, entry_id: str, on_done: Done = None, on_error: Fail = None):
        m = self._manager
        self._run(lambda: m.trash_entry(entry_id), on_done, on_error, changes=True)

    def merge_entries(self, kept_id: str, other_ids, on_done: Done = None, on_error: Fail = None):
        """Merge logins for the same account; the others go to the trash. ``on_done(what the kept one took over)``."""
        m = self._manager
        self._run(lambda: m.merge_entries(kept_id, other_ids), on_done, on_error, changes=True)

    # Several items, each with a single save.
    def set_favorites(self, entry_ids, favorite: bool, on_done: Done = None, on_error: Fail = None):
        m = self._manager
        self._run(lambda: m.set_favorites(entry_ids, favorite), on_done, on_error, changes=True)

    def change_tags(self, entry_ids, add, remove, on_done: Done = None, on_error: Fail = None):
        m = self._manager
        self._run(lambda: m.change_tags(entry_ids, add, remove), on_done, on_error, changes=True)

    def trash_items(self, entry_ids, on_done: Done = None, on_error: Fail = None):
        m = self._manager
        self._run(lambda: m.trash_entries(entry_ids), on_done, on_error, changes=True)

    def restore_items(self, entry_ids, on_done: Done = None, on_error: Fail = None):
        m = self._manager
        self._run(lambda: m.restore_entries(entry_ids), on_done, on_error, changes=True)

    def restore_entry(self, entry_id: str, on_done: Done = None, on_error: Fail = None):
        m = self._manager
        self._run(lambda: m.restore_entry(entry_id), on_done, on_error, changes=True)

    def empty_trash(self, on_done: Done = None, on_error: Fail = None):
        m = self._manager
        self._run(lambda: m.empty_trash(), on_done, on_error, changes=True)

    def add_document(self, source: str, category: str, note: str, on_done: Done = None, on_error: Fail = None):
        m = self._manager
        self._run(lambda: m.add_document(source, category=category, site_note=note).entry_id,
                  on_done, on_error, changes=True)

    def export_document(self, entry_id: str, dest: str, on_done: Done = None, on_error: Fail = None):
        m = self._manager
        self._run(lambda: m.export_document(entry_id, dest), on_done, on_error)

    def export_full_backup(self, dest_dir: str, on_done: Done = None, on_error: Fail = None):
        m = self._manager
        self._run(lambda: self._full_copy(m, lambda: m.export_full_backup(dest_dir)), on_done, on_error)

    @staticmethod
    def _full_copy(m: VaultManager, work):
        """Run ``work``, then note for the backup reminder that the vault was copied in full."""
        started = datetime.now(timezone.utc)
        result = work()
        backup_reminder.record(m.vault_path, started)
        return result

    def import_entries(self, entries, attachments, on_done: Done = None, on_error: Fail = None, codes=None):
        m = self._manager
        self._run(lambda: m.import_entries(entries, attachments, codes), on_done, on_error, changes=True)

    def export_archive(self, path: str, password: bytes, on_done: Done = None, on_error: Fail = None):
        """Write every entry and document into a password-protected ``.faraday`` archive."""
        from ...transfer.archive import write_archive
        m = self._manager

        def work():
            records, files = m.export_records()
            write_archive(path, records, files, password)
            return path
        self._run(lambda: self._full_copy(m, work), on_done, on_error)

    def restore_backup(self, backup_path: str, password: bytes, on_done: Done = None, on_error: Fail = None):
        """Restore a snapshot. The vault locks afterwards (reason ``restored_backup``)."""
        m = self._manager

        def done(count):
            if self._manager is m:
                self._manager = None
                self._forget()
                self._forget_breach()
                self.locked.emit("restored_backup")
            if on_done:
                on_done(count)
        self._run(lambda: m.restore_backup(backup_path, password), done, on_error)

    def check_files(self, on_done: Done):
        """``on_done(names)`` gets everyone else on this PC who may open the vault's files."""
        path = self.path
        run_async(lambda: exposed_to(path), on_done, lambda _exc: on_done([]))

    def restrict_files(self, on_done: Done = None, on_error: Fail = None):
        """Let only the owner open the vault's files. ``on_done(names)`` gets whoever still can."""
        path = self.path
        self._run(lambda: restrict_vault(path), on_done, on_error)

    def find_unused_documents(self, on_done: Done):
        """``on_done({file: size})`` gets the encrypted document files nothing needs any more."""
        m = self._manager
        if m is not None:
            run_async(m.unused_documents, on_done, lambda _exc: on_done({}), pool=VAULT_POOL)

    def remove_unused_documents(self, agreed, on_done: Done = None, on_error: Fail = None):
        """Wipe those of the ``agreed`` files that are still unused. ``on_done(how many)``."""
        m = self._manager
        self._run(lambda: m.remove_unused_documents(agreed), on_done, on_error)

    def check_snapshot_password(self, backup_path: str, password: bytes, on_done: Done = None, on_error: Fail = None):
        """``on_done(True)`` if ``password`` is the one this snapshot was made with."""
        m = self._manager
        run_async(lambda: m is not None and m.snapshot_opens(backup_path, password), on_done, on_error)

    def verify_password(self, password: bytes, on_done: Done = None, on_error: Fail = None):
        m = self._manager
        if m is None:
            if on_done:
                on_done(False)
            return
        # Not on VAULT_POOL: verification reads nothing from disk and must not
        # queue behind a slow save.
        run_async(lambda: m.verify_password(password), on_done, on_error)

    def vault_name(self) -> str:
        return os.path.basename(self.path or "")
