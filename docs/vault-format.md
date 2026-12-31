# Vault File Format Specification

###### Project Faraday - Copyright (C) 2026 Crisp Tech


Project Faraday stores all encrypted data in a single vault file. The vault file format is versioned to allow for future format changes while maintaining compatibility.

## File Structure

The vault file consists of:

1. **Header Length** (4 bytes, big-endian): Length of the header section
2. **Header** (CBOR-encoded): Non-sensitive metadata
3. **Nonce** (12 bytes for AES-GCM): Unique nonce for this encryption
4. **Ciphertext** (variable length): Encrypted vault data with authentication tag

## Header Format

The header is CBOR-encoded and contains only non-sensitive metadata:

```python
{
    "version": int,           # Vault format version (currently 1)
    "salt": str,              # Hex-encoded salt for key derivation (16 bytes)
    "kdf": "argon2id",        # Key derivation function identifier
    "kdf_params": {
        "time_cost": int,     # Argon2 time cost parameter
        "memory_cost": int,   # Argon2 memory cost parameter (in KiB)
        "parallelism": int    # Argon2 parallelism parameter
    }
}
```

**Important**: The header contains NO sensitive data. It is stored in plaintext (CBOR format) and can be read without the master password.

## Encrypted Payload Format

The encrypted payload (after decryption) is CBOR-encoded and contains:

```python
{
    "entries": [
        {
            "type": str,              # Entry type: "crypto", "credential", "secure_note", "card", "identity", "two_factor", "wifi", "document", "api_key", "emergency_contact"
            "entry_id": str,          # UUID string
            "site_note": str,         # User note
            "created": str,           # ISO format timestamp
            "modified": str,          # ISO format timestamp
            # ... type-specific fields (see below)
        },
        ...
    ]
}
```

### Optional Fields on Every Entry (since 4.0.0)

Written only when set. The format version is still 1: 3.0.0 treats these as unknown fields and keeps them.

```python
{
    "favorite": bool,
    "tags": [str],
    "deleted_at": str,        # ISO format timestamp; present only while the entry is in the trash
    "custom_fields": [{"label": str, "value": str, "secret": bool}]
}
```

Entries whose `deleted_at` is older than the trash period (30 days by default) are left out the next time the vault is saved. Opening a vault never writes to it.

3.0.0 shows trashed entries as normal ones, deletes permanently, and does not add to `password_history`.

### Crypto Entry Format

```python
{
    "type": "crypto",
    "entry_id": str,
    "address": str,           # Cryptocurrency address
    "site_note": str,
    "created": str,
    "modified": str
}
```

### Credential Entry Format

```python
{
    "type": "credential",
    "entry_id": str,
    "username": str,          # Username/login identifier
    "password": str,          # Password
    "url": str,               # Optional; only written when set
    "notes": str,             # Optional; only written when set
    "totp_secret": str,       # Optional (4.0.0): base32 secret or otpauth://totp/ URI
    "password_changed": str,  # Optional (4.0.0): ISO timestamp of the last password change
    "password_history": [{"password": str, "changed": str}],  # Optional (4.0.0): newest first, at most 10
    "site_note": str,         # Site or service name
    "created": str,
    "modified": str
}
```

### Secure Note Entry Format

```python
{
    "type": "secure_note",
    "entry_id": str,
    "title": str,             # Optional title
    "content": str,           # Multiline text content
    "site_note": str,
    "created": str,
    "modified": str
}
```

### Card Entry Format

```python
{
    "type": "card",
    "entry_id": str,
    "cardholder_name": str,
    "card_number": str,       # Full card number (encrypted)
    "expiration_month": int,  # 1-12
    "expiration_year": int,
    "cvv": str,               # Card verification value (encrypted)
    "billing_zip": str,
    "site_note": str,
    "created": str,
    "modified": str
}
```

### Identity Entry Format

```python
{
    "type": "identity",
    "entry_id": str,
    "full_name": str,
    "address": str,
    "phone": str,
    "date_of_birth": str,
    "email": str,
    "social_security_number": str,  # Optional SSN field
    "site_note": str,
    "created": str,
    "modified": str
}
```

### Two Factor Entry Format

```python
{
    "type": "two_factor",
    "entry_id": str,
    "service_name": str,
    "backup_codes": [str],    # List of backup/recovery codes
    "totp_secret": str,       # Optional: base32 secret or otpauth://totp/ URI (RFC 6238)
    "site_note": str,
    "created": str,
    "modified": str
}
```

### Wi-Fi Entry Format

```python
{
    "type": "wifi",
    "entry_id": str,
    "network_name": str,      # SSID
    "password": str,          # Network password (encrypted)
    "security_type": str,     # "WPA2", "WPA3", "WEP", or "None"
    "site_note": str,
    "created": str,
    "modified": str
}
```

### Document Entry Format

```python
{
    "type": "document",
    "entry_id": str,
    "filename": str,          # Original filename
    "mime_type": str,         # MIME type (e.g., "application/pdf")
    "file_reference": str,    # UUID reference to encrypted file
    "file_size": int,         # File size in bytes
    "file_hash": str,       # SHA-256 hash (hex-encoded)
    "category": str,         # Category (for example: General, ID, Driver License)
    "upload_timestamp": str,  # ISO format timestamp
    "site_note": str,
    "created": str,
    "modified": str
}
```

**Note**: The actual encrypted file is stored separately in `{vault_path}.attachments/{file_reference}.enc`. Each file is encrypted with its own key, see [Attachment Storage Format](#attachment-storage-format).

### API Key Entry Format

```python
{
    "type": "api_key",
    "entry_id": str,
    "service_name": str,
    "api_key": str,           # API key (encrypted)
    "api_secret": str,        # Optional API secret (encrypted)
    "environment": str,       # "prod", "dev", or "staging"
    "notes": str,
    "site_note": str,
    "created": str,
    "modified": str
}
```

### Emergency Contact Entry Format

```python
{
    "type": "emergency_contact",
    "entry_id": str,
    "contact_name": str,
    "relationship": str,
    "phone": str,
    "email": str,
    "address": str,
    "medical_notes": str,     # Optional medical notes
    "instructions": str,      # Optional instructions
    "site_note": str,
    "created": str,
    "modified": str
}
```

## Attachment Storage Format

Document attachments are stored separately from the vault file in a directory named `{vault_path}.attachments/`. Each encrypted file is named `{uuid}.enc`.

### File Encryption

Each attachment file is encrypted using:
- **Key Derivation**: HKDF-SHA-256
  - Input: Vault master key (the Argon2id output, not the vault encryption key; see [Encryption Details](#encryption-details))
  - Salt: none
  - Info parameter: `faraday_attachment_{uuid}` (where uuid is the file reference UUID)
  - Output: 32-byte derived key
- **Encryption**: AES-256-GCM
- **Nonce**: 12-byte random nonce per file (stored at the beginning of the encrypted file)
- **Associated data**: none
- **File format**: `[nonce (12 bytes)][ciphertext (variable length)][GCM tag (16 bytes)]`

### File Metadata

Metadata for document entries is stored in the vault entry itself:
- `file_hash`: SHA-256 hash of the original plaintext file (for integrity verification)
- `filename`: Original filename (preserved for user reference)
- `mime_type`: MIME type of the file
- `file_size`: Size of the original file in bytes
- `upload_timestamp`: When the file was uploaded

This design allows:
- File integrity verification (hash comparison)
- Separate file storage (avoids vault bloat)
- Individual file encryption (key isolation)
- Backup-friendly structure (attachments directory can be backed up separately)

## Files Next to a Vault

| Path | Contents |
|---|---|
| `<vault>.attachments/<uuid>.enc` | Encrypted document files (see above) |
| `<vault>.backups/<name>.<UTC time>.vault` | Automatic snapshots: earlier copies of the vault file, same format and encryption |
| `<vault>.lock` | Lock file held while a Faraday process has the vault open for writing |

Saves are atomic: a uniquely named temporary file next to the vault is written, flushed to disk and then renamed over the vault.

## Changing the Key (since 4.1.0)

A new master password or key strength gives the vault a new salt and key. Document files are never rewritten in place: each one is encrypted under the new key with a new UUID, `file_reference` is updated, and replacing the vault file switches over. Files of the earlier key are listed next to `entries` in the payload for as long as a snapshot needs them:

```python
"retired_attachments": [
    {
        "salt": bytes,                          # Salt of the earlier key
        "files": {old_reference: new_reference}
    }
]
```

After a save, once no snapshot in `<vault>.backups/` has that salt, the old files are wiped and the record is dropped. Readers that do not know this key keep it (4.0.0) or drop it (3.0.0); then the old encrypted files simply stay.

If earlier snapshots are to be removed as well, the new payload names their keys until that is done:

```python
"snapshots_to_remove": [bytes, ...]             # Salts of the keys whose snapshots are to be wiped
```

Unlocking or saving the vault wipes any snapshot or leftover copy that has one of these salts, then drops the list with the next save.

## Unknown Fields and Entry Types

Readers must preserve what they do not understand. Fields a reader does not know are kept and written back unchanged, and entries with an unknown `type` (or unreadable fields) are kept as opaque entries and saved back byte-for-byte. This lets older and newer versions share a vault without losing data.

Since 4.0.0 this also covers unknown keys next to `entries` in the payload. Earlier versions drop those on save.

## Faraday Archive (`.faraday`)

An encrypted export of a whole vault uses the same container as a vault file (header, nonce, AES-256-GCM ciphertext) and derives its key from the archive password in the same two steps. The decrypted payload is:

```python
{
    "kind": "faraday-export",
    "exported": str,                      # ISO 8601 UTC timestamp
    "entries": [dict, ...],               # Entries exactly as stored in a vault
    "attachments": {file_reference: bytes}  # Plaintext document files, inside the encryption
}
```

On import, every document is re-encrypted under the destination vault's key with a new `file_reference`, and entries whose `entry_id` already exists receive a new one.

## Version Compatibility

- **Future versions**: Will maintain backward compatibility through explicit migration logic
- **No silent modifications**: New versions will not silently modify existing vaults. Migration must be explicit and user-confirmed.

## Encryption Details

- **Algorithm**: AES-256-GCM
- **Key Derivation**: two steps
  1. **Master key**: Argon2id (version 1.3) of the UTF-8 master password, with the salt and parameters from the header; 32 bytes
  2. **Encryption key**: HKDF-SHA-256 of the master key, with no salt and the info parameter `faraday_encryption`; 32 bytes
- **Limits**: readers should refuse extreme `kdf_params` before deriving the key, because the header is not authenticated until then. Faraday accepts a time cost of 3 to 60, a memory cost of 65536 to 2097152 KiB (2 GiB) and a parallelism of 1 to 16
- **Nonce**: 12 random bytes, new for every encryption
- **Associated data**: none
- **Authentication**: 16-byte GCM tag at the end of the ciphertext

The master key never encrypts anything itself. Using it directly as the AES key fails with an authentication error, the same as a wrong password.

The steps in Python, with `argon2-cffi`, `cbor2` and `cryptography`:

```python
import argon2
import cbor2
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF


def decrypt_vault(data: bytes, password: str) -> dict:
    header_end = 4 + int.from_bytes(data[:4], "big")
    header = cbor2.loads(data[4:header_end])
    nonce = data[header_end:header_end + 12]
    ciphertext = data[header_end + 12:]           # Ends with the 16-byte tag

    params = header["kdf_params"]
    master_key = argon2.low_level.hash_secret_raw(
        secret=password.encode("utf-8"),
        salt=bytes.fromhex(header["salt"]),
        time_cost=params["time_cost"],
        memory_cost=params["memory_cost"],
        parallelism=params["parallelism"],
        hash_len=32,
        type=argon2.low_level.Type.ID,
    )
    encryption_key = HKDF(
        algorithm=hashes.SHA256(), length=32, salt=None, info=b"faraday_encryption"
    ).derive(master_key)

    return cbor2.loads(AESGCM(encryption_key).decrypt(nonce, ciphertext, None))
```

## Serialization

- **Header**: CBOR-encoded
- **Payload**: CBOR-encoded (after decryption)
- **No JSON, YAML, or pickle**: These formats are not used for secret storage

## Safe Failure Rules

If decryption or authentication fails:
- Abort immediately
- Do not attempt partial reads
- Do not attempt "repair" operations
- Report error to user

This ensures that corrupted or tampered vaults are not partially decrypted, which could lead to data loss or security issues.

