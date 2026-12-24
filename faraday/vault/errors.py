"""
Vault error types. Every class subclasses a builtin so older callers that
catch RuntimeError / OSError keep working.
"""

from cryptography.exceptions import InvalidTag


class VaultLockedError(RuntimeError):
    """The vault is locked; unlock it before reading or writing entries."""


class VaultReadOnlyError(RuntimeError):
    """The vault was opened read-only and cannot be saved."""


class VaultInUseError(OSError):
    """Another Faraday window or CLI process has this vault open."""


class VaultChangedOnDiskError(RuntimeError):
    """The vault file changed on disk since it was unlocked; refusing to overwrite it."""


class VaultKeyOutdatedError(RuntimeError):
    """The stored quick-unlock key belongs to an earlier key of this vault."""


class VaultPasswordNeededError(RuntimeError):
    """The vault was opened without its master password, and this operation needs it."""


class WrongPasswordError(ValueError):
    """The current master password was not right, so nothing was changed."""


class SnapshotPasswordError(InvalidTag):
    """A snapshot was made with an earlier master password than the one given."""


class AttachmentIntegrityError(ValueError):
    """A decrypted attachment does not match its recorded SHA-256 hash."""
