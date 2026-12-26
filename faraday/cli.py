"""
Command-line interface for Project Faraday.
"""

import argparse
import sys
import getpass
import os
import glob
from datetime import datetime, timezone
from typing import Optional, List

from . import backup_reminder, cli_items, quick_unlock
from .settings import load_settings
from .vault.manager import VaultManager
from .vault.backups import BackupStore
from .vault.errors import SnapshotPasswordError
from .vault.security import secure_delete_file
from .models.crypto_entry import CryptoEntry
from .models.credential_entry import CredentialEntry
from .generator.password import PasswordGenerator, PassphraseGenerator
from .paths import default_vaults_dir


def get_vaults_directory() -> str:
    """Get the vaults directory path, creating it if it doesn't exist."""
    return str(default_vaults_dir())


def get_default_vault_path() -> str:
    """Get the default vault path in the vaults directory."""
    return os.path.join(get_vaults_directory(), "faraday.vault")


def get_password(prompt: str = "Master password: ") -> bytes:
    """Get password from user (hidden input)."""
    return getpass.getpass(prompt).encode('utf-8')


def _master_password(args, prompt: str = "Master password: ") -> bytes:
    if getattr(args, "password_stdin", False):
        return cli_items.Stdin.line("master password").encode("utf-8")
    return get_password(prompt)


def list_vault_files(directory: str = None) -> List[str]:
    """List all vault files in the specified directory."""
    if directory is None:
        directory = get_vaults_directory()
    vault_files = [os.path.abspath(f) for f in glob.glob(os.path.join(directory, "*.vault")) if not f.endswith(".tmp")]
    vault_files.sort()
    return vault_files


def cmd_list_vaults(args):
    """List all vault files in the vaults directory."""
    vaults_dir = get_vaults_directory()
    vault_files = list_vault_files()
    if not vault_files:
        print(f"No vault files found in vaults directory: {os.path.abspath(vaults_dir)}")
        return 0
    print(f"Found {len(vault_files)} vault file(s) in vaults directory:\n")
    for i, vault_path in enumerate(vault_files, 1):
        filename = os.path.basename(vault_path)
        size = os.path.getsize(vault_path) / 1024
        size_str = f"{size:.1f} KB" if size < 1024 else f"{size / 1024:.1f} MB"
        print(f"  {i}. {filename}\n     Path: {vault_path}\n     Size: {size_str}\n")
    return 0


def _get_vault_path(args) -> str:
    """Get vault path from args or default. A bare file name means a vault in the default folder."""
    if not args.vault_path:
        return get_default_vault_path()
    if not os.path.dirname(args.vault_path) and not os.path.exists(args.vault_path):
        return os.path.join(get_vaults_directory(), args.vault_path)
    return args.vault_path


def _with_vault(args, func, read_only=False, password=None):
    """Execute function with unlocked vault, handling errors. The vault is always locked afterwards."""
    vault_path = _get_vault_path(args)
    manager = None
    try:
        if password is None:
            password = _master_password(args)
        settings = load_settings()  # the same trash and backup rules as the app
        manager = VaultManager(vault_path, password, auto_lock_seconds=None, read_only=read_only,
                               trash_days=settings.trash_days or None,
                               backup_keep_recent=settings.backup_keep_recent,
                               backup_keep_daily=settings.backup_keep_daily)
        manager.unlock_vault()
        return func(manager, vault_path)
    except Exception as e:
        text = str(e) if isinstance(e, cli_items.CliError) else f"Operation failed: {e}"
        print(text, file=sys.stderr if getattr(args, "json", False) else sys.stdout)
        return 1
    finally:
        if manager is not None and not manager.is_locked:
            manager.lock_vault(reason="manual")


def cmd_init(args):
    """Initialize a new vault."""
    vault_path = _get_vault_path(args)
    if os.path.exists(vault_path):
        print(f"Vault file already exists: {vault_path}")
        print("Use a different path or unlock the existing vault.")
        return 1
    try:
        password = _master_password(args, "Enter master password for new vault: ")
        if not getattr(args, "password_stdin", False) and password != get_password("Confirm master password: "):
            print("Password mismatch. Vault creation cancelled.")
            return 1
        VaultManager(vault_path, password).create_vault()
        print(f"Vault created successfully: {os.path.abspath(vault_path)}")
        return 0
    except Exception as e:
        print(f"Vault creation failed: {e}")
        return 1


def cmd_unlock(args):
    """Unlock vault (interactive)."""
    vault_path = _get_vault_path(args)
    try:
        password = _master_password(args)
        manager = VaultManager(vault_path, password, auto_lock_seconds=None, read_only=True)
        if manager.unlock_vault():
            manager.lock_vault(reason="manual")
            print(f"Password verified; vault opens: {os.path.abspath(vault_path)}")
            return 0
        print("Unlock operation failed. Please verify your password and vault file.")
        return 1
    except Exception as e:
        print(f"Unlock failed: {e}")
        return 1


def cmd_add_crypto(args):
    """Add crypto address entry."""
    def _add(manager, vault_path):
        entry = CryptoEntry(address=args.address, site_note=args.note or "")
        manager.add_entry(entry)
        print(f"Crypto entry added to vault '{os.path.basename(vault_path)}': {entry.entry_id}")
        return 0
    return _with_vault(args, _add)


def cmd_add_credential(args):
    """Add username/password entry."""
    def _add(manager, vault_path):
        entry = CredentialEntry(username=args.username, password=args.password, site_note=args.note or "")
        manager.add_entry(entry)
        print(f"Credential entry added to vault '{os.path.basename(vault_path)}': {entry.entry_id}")
        return 0
    return _with_vault(args, _add)


def cmd_generate(args):
    """Generate password."""
    try:
        if args.words:
            generator = PassphraseGenerator(words=args.words)
        else:
            generator = PasswordGenerator(
                length=args.length or 16,
                use_lowercase=not args.no_lowercase,
                use_uppercase=not args.no_uppercase,
                use_digits=not args.no_digits,
                use_symbols=not args.no_symbols,
                exclude_chars=args.exclude or ""
            )
    except ValueError as e:
        print(f"Cannot generate: {e}")
        return 1
    print(generator.generate())
    return 0


def cmd_lock(args):
    """Lock vault (explicit lock command)."""
    print("Vault is locked (locked after each CLI operation)")
    return 0


def cmd_delete_vault(args):
    """Delete vault file with optional secure deletion."""
    vault_path = _get_vault_path(args)
    if not os.path.exists(vault_path):
        print(f"Vault file not found: {vault_path}")
        return 1
    if args.secure:
        name = os.path.basename(vault_path)
        print(f"Secure deletion overwrites '{vault_path}' and cannot be undone.")
        print("Its attachments and backups folders are left in place.")
        if input(f"Type the vault file name ({name}) to confirm: ").strip() != name:
            print("Deletion cancelled by user")
            return 0
        print(f"Securely deleting vault: {vault_path}")
        if secure_delete_file(vault_path, passes=3):
            print("Vault securely deleted (multiple overwrite passes completed)")
            return 0
        else:
            print("Secure deletion failed. File may have been removed or access denied.")
            return 1
    else:
        confirm = input(f"Delete vault file '{vault_path}'? (yes/no): ")
        if confirm.lower() == 'yes':
            try:
                os.remove(vault_path)
                print("Vault file deleted")
                return 0
            except Exception as e:
                print(f"Deletion failed: {e}")
                return 1
        else:
            print("Deletion cancelled by user")
            return 0


def _forget_hello(vault_path) -> None:
    """The key stored for Windows Hello opens only the old version. A failure here does not undo the change."""
    try:
        quick_unlock.forget(vault_path)
    except OSError:
        pass  # and it is dropped the next time it is tried


def _report_snapshots(manager, result) -> None:
    if result.snapshots_left is None:
        print(f"Could not check whether earlier snapshots are left: {manager.backups.directory}")
    elif result.snapshots_left:
        print(f"{result.snapshots_left} earlier snapshot(s) still open with the password they were made with: "
              f"{manager.backups.directory}")


def cmd_change_password(args):
    """Change the master password and encrypt the vault and its documents again."""
    from .vault.crypto import get_argon2_params
    try:
        current = _master_password(args, "Current master password: ")
        if getattr(args, "password_stdin", False):
            new = cli_items.Stdin.line("new master password").encode("utf-8")
        else:
            new = get_password("New master password: ")
            if new != get_password("New master password again: "):
                print("The two new passwords do not match. Nothing was changed.")
                return 1
    except cli_items.CliError as e:
        print(e)
        return 1
    if len(new.decode("utf-8")) < 8:
        print("Use at least 8 characters for the new master password. Nothing was changed.")
        return 1

    def _change(manager, vault_path):
        level = args.security_level
        result = manager.change_password(current, new, get_argon2_params(level) if level else None,
                                         args.remove_snapshots)
        _forget_hello(vault_path)
        print(f"Master password changed. {result.documents} document(s) encrypted again.")
        if args.remove_snapshots:
            print(f"{result.snapshots_removed} earlier snapshot(s) removed.")
        _report_snapshots(manager, result)
        return 0
    return _with_vault(args, _change, password=current)


def cmd_upgrade_vault(args):
    """Re-encrypt the vault with a fresh salt and the chosen Argon2 parameters."""
    from .vault.crypto import get_argon2_params
    try:
        password = _master_password(args)
    except cli_items.CliError as e:
        print(e)
        return 1

    def _upgrade(manager, vault_path):
        now = manager.kdf_params
        if args.security_level:
            params, level = get_argon2_params(args.security_level), args.security_level
        else:  # never below what the vault already has
            params = {k: max(v, now.get(k, 0)) for k, v in get_argon2_params("standard").items()}
            level = "standard" if params == get_argon2_params("standard") else "unchanged"
        result = manager.rekey(password, params)
        _forget_hello(vault_path)
        print(f"Vault upgraded successfully with security level: {level}")
        print(f"The previous version was kept in: {manager.backups.directory}")
        if result.documents:
            print(f"{result.documents} document(s) encrypted again.")
        return 0
    return _with_vault(args, _upgrade, password=password)


def cmd_backup(args):
    """Copy the vault and its attachments into a new, verified folder."""
    def _backup(manager, vault_path):
        started = datetime.now(timezone.utc)
        folder = manager.export_full_backup(args.dest)
        backup_reminder.record(vault_path, started)
        print(f"Backup written and verified: {folder}")
        return 0
    return _with_vault(args, _backup)


def cmd_list_backups(args):
    """List the automatic snapshots kept for a vault."""
    store = BackupStore(_get_vault_path(args))
    backups = store.list()
    if not backups:
        print(f"No automatic backups found in {store.directory}")
        return 0
    for i, b in enumerate(backups, 1):
        print(f"  {i}. {b.created.astimezone():%Y-%m-%d %H:%M:%S}  {b.size / 1024:.1f} KB  {b.path}")
    return 0


def cmd_restore(args):
    """Replace the vault with one of its automatic snapshots (the current file is snapshotted first)."""
    store = BackupStore(_get_vault_path(args))
    backups = store.list()
    if not 1 <= args.number <= len(backups):
        print("No such backup. Run 'faraday list-backups' to see the numbers.")
        return 1
    chosen = backups[args.number - 1]
    try:
        password = _master_password(args)
    except cli_items.CliError as e:
        print(e)
        return 1

    def _restore(manager, vault_path):
        try:
            count = manager.restore_backup(chosen.path, password)
        except SnapshotPasswordError:  # the password was changed after it was taken
            count = manager.restore_backup(
                chosen.path, _master_password(args, "Master password that was in use when that snapshot was taken: "))
        print(f"Restored backup from {chosen.created.astimezone():%Y-%m-%d %H:%M:%S} ({count} entries).")
        return 0
    return _with_vault(args, _restore, password=password)


def _item_command(func, read_only, check=None):
    """Turn an item command into one that opens the vault first. ``check(args)`` runs before the
    master password is asked for, so a typo costs no unlock."""
    def command(args):
        try:
            if check:
                check(args)
        except cli_items.CliError as e:
            print(e)
            return 1
        return _with_vault(args, lambda manager, _path: func(manager, args), read_only=read_only)
    return command


def main():
    """Main CLI entry point."""
    prog = "faraday-cli" if getattr(sys, "frozen", False) else "faraday"
    parser = argparse.ArgumentParser(description="Project Faraday - Offline Password Vault", prog=prog)
    parser.add_argument("--vault", dest="vault_path", help="Vault file. A bare name such as work.vault is that file in the folder you run from if it exists there, otherwise in the vaults folder (Documents\\Faraday\\work.vault); a path with a folder in it is used as given. Default: faraday.vault in the vaults folder.")
    parser.add_argument("--vaultlist", action="store_true", help="List the vault files in the vaults folder")
    parser.add_argument("--password-stdin", action="store_true", help="Read the master password, and then any secrets asked for, from standard input, one per line")
    subparsers = parser.add_subparsers(dest="command", help="What to do (each command has --help of its own)")
    
    init_parser = subparsers.add_parser("init", help="Create a new, empty vault")
    init_parser.set_defaults(func=cmd_init)
    unlock_parser = subparsers.add_parser("unlock", help="Check that the master password opens the vault (every command locks it again afterwards)")
    unlock_parser.set_defaults(func=cmd_unlock)
    add_crypto_parser = subparsers.add_parser("add-crypto", help="Add a crypto address")
    add_crypto_parser.set_defaults(func=cmd_add_crypto)
    add_crypto_parser.add_argument("address", help="Cryptocurrency address")
    add_crypto_parser.add_argument("--note", help="Site/service note")
    add_cred_parser = subparsers.add_parser("add-credential", help="Add a login with its password as an argument, which stays in your shell history ('add credential' asks for it instead)")
    add_cred_parser.set_defaults(func=cmd_add_credential)
    add_cred_parser.add_argument("username", help="Username")
    add_cred_parser.add_argument("password", help="Password")
    add_cred_parser.add_argument("--note", help="Site/service note")
    cli_items.register(subparsers, _item_command)
    gen_parser = subparsers.add_parser("generate", help="Generate a password or passphrase (no vault needed)")
    gen_parser.set_defaults(func=cmd_generate)
    gen_parser.add_argument("--length", type=int, help="Password length (default: 16)")
    gen_parser.add_argument("--no-lowercase", action="store_true", help="Exclude lowercase letters")
    gen_parser.add_argument("--no-uppercase", action="store_true", help="Exclude uppercase letters")
    gen_parser.add_argument("--no-digits", action="store_true", help="Exclude digits")
    gen_parser.add_argument("--no-symbols", action="store_true", help="Exclude symbols")
    gen_parser.add_argument("--exclude", help="Characters to exclude")
    gen_parser.add_argument("--words", type=int, help="Generate a passphrase with this many words instead")
    lock_parser = subparsers.add_parser("lock", help="Say that the vault is locked (every command locks it after it runs)")
    lock_parser.set_defaults(func=cmd_lock)
    delete_parser = subparsers.add_parser("delete-vault", help="Delete the vault file, but not its documents or snapshots, after you confirm: yes/no, or with --secure, its file name")
    delete_parser.set_defaults(func=cmd_delete_vault)
    delete_parser.add_argument("--secure", action="store_true", help="Use secure deletion (multiple overwrite passes)")
    upgrade_parser = subparsers.add_parser("upgrade-vault", help="Encrypt the vault and its documents again, with a fresh salt and the Argon2 settings of --security-level")
    upgrade_parser.set_defaults(func=cmd_upgrade_vault)
    upgrade_parser.add_argument("--security-level", choices=["low", "standard", "high", "maximum"], help="How slow the key is to guess (default: standard, which a new vault gets, or what the vault has now if that is higher)")
    change_parser = subparsers.add_parser("change-password", help="Change the master password, and encrypt the vault and its documents again")
    change_parser.set_defaults(func=cmd_change_password)
    change_parser.add_argument("--security-level", choices=["standard", "high", "maximum"], help="Also change how slow the key is to guess (default: as it is now)")
    change_parser.add_argument("--remove-snapshots", action="store_true", help="Wipe earlier automatic snapshots, which open with the old password. Use it if someone may know that password")
    backup_parser = subparsers.add_parser("backup", help="Copy the vault and its documents into a new folder, then check the copy")
    backup_parser.set_defaults(func=cmd_backup)
    backup_parser.add_argument("dest", help="Folder to create the backup in")
    list_backups_parser = subparsers.add_parser("list-backups", help="List the encrypted snapshots kept from earlier saves")
    list_backups_parser.set_defaults(func=cmd_list_backups)
    restore_parser = subparsers.add_parser("restore", help="Put a snapshot listed by list-backups back as the vault (asks for the password it was made with, if you changed it since)")
    restore_parser.set_defaults(func=cmd_restore)
    restore_parser.add_argument("number", type=int, help="Backup number from list-backups")
    
    args = parser.parse_args()
    cli_items.Stdin.active = args.password_stdin
    if args.vaultlist:
        return cmd_list_vaults(args)
    if not args.command:
        parser.print_help()
        return 1
    if not sys.stdout.isatty() and hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # a pipe would otherwise get the old Windows code page
    try:
        return args.func(args)
    except KeyboardInterrupt:
        print("Cancelled", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
