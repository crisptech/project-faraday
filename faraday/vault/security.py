"""
Security utilities for file operations and permissions.
"""

import os
import sys
from typing import Iterator, List


def secure_delete_file(filepath: str, passes: int = 3) -> bool:
    """Securely delete file with multiple overwrite passes.
    
    Args:
        filepath: Path to file to securely delete
        passes: Number of overwrite passes (default 3)
        
    Returns:
        True if file was deleted, False if file didn't exist
    """
    if not os.path.exists(filepath):
        return False
    try:
        file_size = os.path.getsize(filepath)
        with open(filepath, 'r+b') as f:
            for _ in range(passes):
                f.seek(0)
                f.write(os.urandom(file_size))
                f.flush()
                os.fsync(f.fileno())
        os.remove(filepath)
        return True
    except (OSError, IOError):
        return False


def _restrict(path: str) -> None:
    folder = os.path.isdir(path)
    if sys.platform != "win32":
        os.chmod(path, 0o700 if folder else 0o600)
        return
    from . import winacl
    if winacl.applies(path):
        winacl.restrict(path, folder)


def _others(path: str) -> List[str]:
    if sys.platform != "win32":
        return ["other accounts on this computer"] if os.stat(path).st_mode & 0o077 else []
    from . import winacl
    return [winacl.name_of(who) for who in winacl.others(path)] if winacl.applies(path) else []


def restrict(path: str) -> bool:
    """Let only the owner open a file or folder (on Windows also the system and administrators).

    Does nothing on a Windows drive that is shared, used on other PCs or keeps
    no access lists (see winacl.py). Never raises: what is protected this way is
    encrypted too, and a save must not fail over it.
    """
    try:
        _restrict(path)
        return True
    except Exception:
        return False


def others_with_access(path: str) -> List[str]:
    """Names of everyone else who may open ``path``. Empty if there is nobody, or if that cannot be told."""
    try:
        return _others(path)
    except Exception:
        return []


def private_folder(path: str) -> None:
    """Make sure the folder exists and only the owner may open it and what is in it."""
    os.makedirs(path, exist_ok=True)
    if others_with_access(path):
        restrict(path)


def _vault_files(vault_path: str) -> Iterator[str]:
    """The vault, its snapshots and its documents, with the folders those are in."""
    yield vault_path
    for folder in (vault_path + ".backups", vault_path + ".attachments"):
        if os.path.isdir(folder):
            yield folder
            yield from (os.path.join(folder, name) for name in sorted(os.listdir(folder)))


def exposed_to(vault_path: str) -> List[str]:
    """Names of everyone else who may open the vault or any of its files."""
    found = {}
    for path in _vault_files(vault_path):
        found.update(dict.fromkeys(others_with_access(path)))
    return list(found)


def restrict_vault(vault_path: str) -> List[str]:
    """Restrict a vault and all its files. Returns whoever may still open one of them."""
    for path in _vault_files(vault_path):
        if others_with_access(path):
            restrict(path)
    return exposed_to(vault_path)


def secure_delete_temp_file(temp_path: str, passes: int = 3) -> bool:
    """Securely delete temporary vault file.
    
    Args:
        temp_path: Path to temporary file
        passes: Number of overwrite passes
        
    Returns:
        True if file was deleted successfully
    """
    return secure_delete_file(temp_path, passes)

