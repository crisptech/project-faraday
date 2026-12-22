"""
Optional quick unlock with Windows Hello (toolkit-free, off by default).

Turning it on stores a copy of one vault's key on this PC, encrypted with a key
that only exists after a Windows Hello check:

    signature   = Windows Hello signs a random challenge (face, fingerprint or PIN)
    wrapping key = HKDF-SHA256(signature, salt=challenge)
    stored      = AES-256-GCM(wrapping key, vault key, bound to the vault's salt)

The signature is RSA PKCS#1 v1.5, which gives the same bytes for the same
challenge every time; the private key stays with Windows. The master password
is never stored. It is asked for again after ``days`` days, after
MAX_FAILURES failed checks, and whenever the vault's key has changed.

The day and failure limits are there so the owner does not forget the master
password, and to stop casual tries. They live in an ordinary file, so they are not a barrier
to someone who can already pass the Windows Hello check.
"""

import base64
import json
import os
import sys
import threading
import time
from typing import Any, Dict, Optional, Tuple

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.hashes import SHA256
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from .paths import app_data_dir
from .vault.atomic import atomic_write_bytes
from .vault.fileformat import parse_vault_bytes

MAX_FAILURES = 3
FORGET_AFTER_DAYS = 180  # copies nobody has used for this long are dropped
_DAY = 86400
_INFO = b"faraday_quick_unlock_v1"
_lock = threading.RLock()


class QuickUnlockError(Exception):
    """Quick unlock did not work; the message says what to do and is shown as it is."""


class QuickUnlockCancelled(QuickUnlockError):
    """The user closed the Windows Hello prompt."""


# ------------------------------------------------------------------ Windows Hello

class WindowsHello:
    """The few Windows calls needed. Every method blocks, so call them off the GUI thread."""

    NAME = "Faraday"

    @staticmethod
    def _manager():
        from winrt.runtime import ApartmentType, init_apartment
        try:
            init_apartment(ApartmentType.MULTI_THREADED)
        except OSError:
            pass  # this thread is already set up
        from winrt.windows.security.credentials import KeyCredentialManager
        return KeyCredentialManager

    def available(self) -> bool:
        """True if this PC has Windows Hello set up (a PIN is enough)."""
        if sys.platform != "win32":
            return False
        try:
            return bool(self._manager().is_supported_async().get())
        except Exception:
            return False

    def sign(self, challenge: bytes, create: bool = False) -> bytes:
        """Ask for face, fingerprint or PIN and return the signature of ``challenge``."""
        from winrt.windows.security.credentials import KeyCredentialCreationOption, KeyCredentialStatus as Status
        manager = self._manager()
        found = manager.open_async(self.NAME).get()
        if found.status == Status.NOT_FOUND and create:
            _raise_prompt()
            found = manager.request_create_async(self.NAME, KeyCredentialCreationOption.FAIL_IF_EXISTS).get()
        self._check(found.status, Status)
        _raise_prompt()
        signed = found.credential.request_sign_async(challenge).get()
        self._check(signed.status, Status)
        return bytes(signed.result)

    @staticmethod
    def _check(status, Status) -> None:
        if status == Status.SUCCESS:
            return
        if status in (Status.USER_CANCELED, Status.USER_PREFERS_PASSWORD):
            raise QuickUnlockCancelled("Windows Hello was cancelled. Enter your master password instead.")
        if status == Status.SECURITY_DEVICE_LOCKED:
            raise QuickUnlockError("Windows Hello is locked after too many tries. Enter your master password.")
        raise QuickUnlockError("Windows Hello did not confirm it was you. Enter your master password.")


def _raise_prompt() -> None:
    """Windows can open its prompt behind the calling window, so bring it forward when it appears."""
    def look():
        import ctypes
        user32 = ctypes.windll.user32
        user32.FindWindowW.restype = ctypes.c_void_p
        for _ in range(20):
            time.sleep(0.1)
            prompt = user32.FindWindowW("Credential Dialog Xaml Host", None)
            if prompt:
                user32.SetForegroundWindow(ctypes.c_void_p(prompt))
                return
    if sys.platform == "win32":
        threading.Thread(target=look, daemon=True).start()


provider = WindowsHello()


# ------------------------------------------------------------------ stored copies

def store_path() -> str:
    return str(app_data_dir() / "quick_unlock.json")


def _key(vault_path: str) -> str:
    return os.path.normcase(os.path.abspath(vault_path))


def _load() -> Dict[str, Dict[str, Any]]:
    try:
        with open(store_path(), "r", encoding="utf-8") as fh:
            data = json.load(fh)
        vaults = data.get("vaults")
        return {k: v for k, v in vaults.items() if isinstance(v, dict)}
    except (OSError, ValueError, AttributeError):
        return {}


def _save(vaults: Dict[str, Dict[str, Any]]) -> None:
    oldest = time.time() - FORGET_AFTER_DAYS * _DAY
    vaults = {k: v for k, v in vaults.items() if _password_at(v) > oldest}
    if vaults:
        atomic_write_bytes(store_path(), json.dumps({"version": 1, "vaults": vaults}, indent=2).encode("utf-8"))
    elif os.path.exists(store_path()):
        os.remove(store_path())


def _password_at(record: Dict[str, Any]) -> float:
    value = record.get("password_at")
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else 0.0


def _wrapping_key(signature: bytes, challenge: bytes) -> AESGCM:
    return AESGCM(HKDF(algorithm=SHA256(), length=32, salt=challenge, info=_INFO).derive(signature))


def enabled(vault_path: str) -> bool:
    return _key(vault_path) in _load()


def ready(vault_path: str, days: int) -> bool:
    """True if Windows Hello may open this vault now; False if it is off or the master password is due."""
    record = _load().get(_key(vault_path))
    if not record:
        return False
    age = time.time() - _password_at(record)
    failures = record.get("failures")
    return -_DAY < age < days * _DAY and isinstance(failures, int) and failures < MAX_FAILURES


def enable(vault_path: str, vault_key: bytes, salt: bytes) -> None:
    """Store an encrypted copy of ``vault_key``. Call only right after the master password was checked."""
    challenge, nonce = os.urandom(32), os.urandom(12)
    signature = provider.sign(challenge, create=True)
    wrapped = _wrapping_key(signature, challenge).encrypt(nonce, vault_key, salt)
    with _lock:
        vaults = _load()
        vaults[_key(vault_path)] = {
            **{name: base64.b64encode(value).decode("ascii") for name, value in
               (("challenge", challenge), ("nonce", nonce), ("wrapped", wrapped), ("salt", salt))},
            "password_at": time.time(), "failures": 0,
        }
        _save(vaults)


def forget(vault_path: str) -> None:
    with _lock:
        vaults = _load()
        if vaults.pop(_key(vault_path), None) is not None:
            _save(vaults)


def password_used(vault_path: str, salt: bytes) -> None:
    """The vault was opened with the master password: start the day count again, or drop an outdated copy."""
    with _lock:
        vaults = _load()
        record = vaults.get(_key(vault_path))
        if record is None:
            return
        if record.get("salt") != base64.b64encode(salt).decode("ascii"):
            del vaults[_key(vault_path)]
        else:
            record.update(password_at=time.time(), failures=0)
        _save(vaults)


def vault_key(vault_path: str, days: int) -> Tuple[bytes, bytes]:
    """(vault key, salt) after a Windows Hello check. Raises QuickUnlockError."""
    record = _load().get(_key(vault_path))
    if record is None or not ready(vault_path, days):
        raise QuickUnlockError("Enter your master password this time.")
    try:
        challenge, nonce, wrapped, salt = (base64.b64decode(record[k], validate=True)
                                           for k in ("challenge", "nonce", "wrapped", "salt"))
    except (KeyError, TypeError, ValueError):
        forget(vault_path)
        raise QuickUnlockError("The Windows Hello setup for this vault is damaged. Enter your master password.")
    if _salt_on_disk(vault_path) not in (None, salt):
        forget(vault_path)
        raise QuickUnlockError("This vault's key has changed. Enter your master password, "
                               "then turn on Windows Hello again in Settings.")
    try:
        signature = provider.sign(challenge)
    except QuickUnlockCancelled:
        raise
    except Exception as exc:
        _count_failure(vault_path)
        if isinstance(exc, QuickUnlockError):
            raise
        raise QuickUnlockError("Windows Hello is not working right now. Enter your master password.") from exc
    try:
        return _wrapping_key(signature, challenge).decrypt(nonce, wrapped, salt), salt
    except (InvalidTag, ValueError):
        forget(vault_path)  # Windows Hello was reset, so this copy can never be opened again
        raise QuickUnlockError("Windows Hello was reset on this PC. Enter your master password, "
                               "then turn it on again in Settings.")


def _salt_on_disk(vault_path: str) -> Optional[bytes]:
    """The vault's current salt, or None if the file cannot be read (opening it then reports why)."""
    try:
        with open(vault_path, "rb") as fh:
            return bytes(parse_vault_bytes(fh.read()).salt)
    except (OSError, ValueError):
        return None


def _count_failure(vault_path: str) -> None:
    with _lock:
        vaults = _load()
        record = vaults.get(_key(vault_path))
        if record is not None:
            record["failures"] = int(record.get("failures") or 0) + 1
            _save(vaults)
