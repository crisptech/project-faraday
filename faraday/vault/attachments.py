"""
Document attachment storage with encrypted file handling.
Uses HKDF for per-file key derivation from vault master key.
"""

import os
import re
import uuid
import hashlib
from typing import Any, Dict, Iterator, Set, Tuple
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.backends import default_backend

from .atomic import atomic_write_bytes
from .errors import VaultLockedError
from .security import private_folder, secure_delete_file

NONCE_LENGTH = 12  # 96 bits for AES-GCM
_REFERENCE = re.compile(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}")
_REFERENCE_BYTES = re.compile(_REFERENCE.pattern.encode("ascii"))


def is_reference(value: Any) -> bool:
    return isinstance(value, str) and _REFERENCE.fullmatch(value) is not None


def find_references(value: Any) -> Iterator[str]:
    """Every string anywhere inside ``value`` that has the form of a file reference."""
    if is_reference(value):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from find_references(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from find_references(item)


def references_in(payload: bytes) -> Set[str]:
    """Everything in a decrypted payload that has the form of a file reference, wherever it stands.

    Finds item ids too. For deciding which files are still needed, too many is safe and too few is not.
    """
    return {found.group().decode("ascii") for found in _REFERENCE_BYTES.finditer(payload)}


def swap_references(value: Any, new: Dict[str, str]) -> Any:
    """A copy of ``value`` with every reference listed in ``new`` replaced."""
    if isinstance(value, str):
        return new.get(value, value)
    if isinstance(value, dict):
        return {key: swap_references(item, new) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [swap_references(item, new) for item in value]
    return value


class AttachmentStorage:
    """Storage for encrypted document attachments."""
    
    def __init__(self, attachments_dir: str, master_key: bytes):
        """Initialize attachment storage.
        
        Args:
            attachments_dir: Directory path for storing encrypted attachments
            master_key: Vault master key for deriving file keys
        """
        self.attachments_dir = attachments_dir
        self.master_key = master_key
        if not os.path.isdir(attachments_dir):
            private_folder(attachments_dir)
    
    def path(self, file_uuid: str) -> str:
        return os.path.join(self.attachments_dir, f"{file_uuid}.enc")

    def _derive_file_key(self, file_uuid: str) -> bytes:
        """Derive per-file key using HKDF.
        
        Args:
            file_uuid: UUID string for the file (used as HKDF info parameter)
            
        Returns:
            Derived 32-byte key for file encryption
        """
        if not any(self.master_key):  # wiped by a lock; never encrypt with a key of zeros
            raise VaultLockedError("Vault is locked")
        info = f"faraday_attachment_{file_uuid}".encode('utf-8')
        hkdf = HKDF(
            algorithm=hashes.SHA256(),
            length=32,
            salt=None,
            info=info,
            backend=default_backend()
        )
        return hkdf.derive(self.master_key)
    
    def compute_file_hash(self, file_data: bytes) -> str:
        """Compute SHA-256 hash of file data.
        
        Args:
            file_data: File data bytes
            
        Returns:
            Hex-encoded SHA-256 hash
        """
        return hashlib.sha256(file_data).hexdigest()
    
    def encrypt_file(self, file_data: bytes, file_uuid: str) -> Tuple[bytes, bytes]:
        """Encrypt file data using derived key.
        
        Args:
            file_data: Plaintext file data
            file_uuid: UUID string for the file
            
        Returns:
            Tuple of (nonce, ciphertext)
        """
        file_key = self._derive_file_key(file_uuid)
        nonce = os.urandom(NONCE_LENGTH)
        ciphertext = AESGCM(file_key).encrypt(nonce, file_data, None)
        return nonce, ciphertext
    
    def decrypt_file(self, nonce: bytes, ciphertext: bytes, file_uuid: str) -> bytes:
        """Decrypt file data using derived key.
        
        Args:
            nonce: Encryption nonce
            ciphertext: Encrypted file data
            file_uuid: UUID string for the file
            
        Returns:
            Decrypted file data
            
        Raises:
            InvalidTag: If authentication fails
        """
        file_key = self._derive_file_key(file_uuid)
        return AESGCM(file_key).decrypt(nonce, ciphertext, None)
    
    def store_file(self, file_data: bytes) -> Tuple[str, str]:
        """Store encrypted file.
        
        Args:
            file_data: Plaintext file data to encrypt and store
            
        Returns:
            Tuple of (file_uuid, file_hash)
            file_uuid: UUID string for the file reference
            file_hash: SHA-256 hash of plaintext data
        """
        file_uuid = str(uuid.uuid4())
        file_hash = self.compute_file_hash(file_data)
        nonce, ciphertext = self.encrypt_file(file_data, file_uuid)
        
        # Store encrypted file (nonce + ciphertext)
        atomic_write_bytes(self.path(file_uuid), nonce + ciphertext, overwrite=False)
        
        return file_uuid, file_hash
    
    def retrieve_file(self, file_uuid: str) -> bytes:
        """Retrieve and decrypt file.
        
        Args:
            file_uuid: UUID string for the file reference
            
        Returns:
            Decrypted file data
            
        Raises:
            FileNotFoundError: If file doesn't exist
            InvalidTag: If decryption/authentication fails
        """
        file_path = self.path(file_uuid)
        if not os.path.exists(file_path):
            raise FileNotFoundError(f"Attachment file not found: {file_uuid}")
        
        with open(file_path, 'rb') as f:
            nonce = f.read(NONCE_LENGTH)
            if len(nonce) != NONCE_LENGTH:
                raise ValueError(f"Invalid attachment file: {file_uuid}")
            ciphertext = f.read()
        
        return self.decrypt_file(nonce, ciphertext, file_uuid)
    
    def discard_file(self, file_uuid: str) -> None:
        """Remove a file whose key is about to be thrown away. Overwriting it would only take time."""
        os.remove(self.path(file_uuid))

    def delete_file(self, file_uuid: str) -> bool:
        """Delete encrypted file with secure deletion.
        
        Args:
            file_uuid: UUID string for the file reference
            
        Returns:
            True if file was deleted, False if not found
        """
        file_path = self.path(file_uuid)
        if not os.path.exists(file_path):
            return False
        
        secure_delete_file(file_path, passes=3)
        return True

