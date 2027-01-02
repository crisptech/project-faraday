# Security Documentation

Project Faraday - Copyright (C) 2026 Crisp Tech

## Threat Model

Project Faraday is designed to protect against:

- **Disk theft**: If someone gains physical or remote access to your vault file, they cannot decrypt it without your master password
- **Password guessing on a stolen file**: Argon2id makes every guess cost time and memory. How long the vault holds out depends on your master password: a long, unique one is out of reach, a short or common one is not
- **Other accounts on the same PC**: they cannot open the vault, its snapshots or its documents (see [File Permissions](#file-permissions))

## What Project Faraday Does NOT Protect Against

Project Faraday **cannot** protect you from:

- **Compromised operating system**: If your OS is compromised (malware, rootkits, etc.), an attacker may be able to access your vault while it's unlocked
- **Keyloggers**: If keylogging software is installed, your master password may be captured. The [secure screen](#secure-screen) stops those without administrator rights, for the master password only
- **Live-memory attacks**: If an attacker has administrator rights, or access to your system's RAM while the vault is unlocked, they may be able to extract decrypted data (see [Protected Memory](#protected-memory-windows) for what is blocked)
- **Social engineering**: If someone tricks you into revealing your master password, the vault provides no protection

## Python Memory Limitations

**Important**: Python does not provide guarantees about secure memory wiping. While Project Faraday overwrites the master password and the vault key in memory, Python's garbage collector and memory management may:

- Keep copies of data in memory longer than expected
- Not immediately overwrite memory when objects are deleted
- Cache strings and other objects in ways that prevent secure erasure
- Create temporary copies during string operations

**Enhanced protections**:
- The master password is overwritten as soon as the vault's key has been made from it
- One copy of the vault key is kept while the vault is open, and locking overwrites it in place
- On Windows, ordinary programs cannot open Faraday to read its memory (see [Protected Memory](#protected-memory-windows))

**For maximum security, consider**:
- Using a dedicated, isolated system for vault access
- Locking the vault when not in use
- Using full-disk encryption on your system
- Being cautious about running untrusted code on the same system
- Shutting down the application when not in use (reduces memory exposure window)

## Cryptographic Design

- **Key Derivation**: Argon2id via `argon2-cffi` with configurable security levels
  - **Default (Standard)**: time_cost=5, memory_cost=131072 KB (128 MB), parallelism=4
  - **Low**: time_cost=3, memory_cost=65536 KB (64 MB), parallelism=4
  - **High**: time_cost=10, memory_cost=262144 KB (256 MB), parallelism=4
  - **Maximum**: time_cost=15, memory_cost=524288 KB (512 MB), parallelism=4
- **Encryption**: AES-256-GCM via `cryptography` library
- **Authentication**: All encrypted data includes authentication tags to prevent tampering
- **Master Keys**: Master keys are derived from your password each time you unlock the vault and are not stored. The one exception is a vault you turn Windows Hello on for (see [Windows Hello](#windows-hello))

### Security Levels

Project Faraday supports multiple security levels that balance security and performance:

- **Low**: Faster unlock times, suitable for less sensitive data or older hardware
- **Standard** (default): Recommended for most users
- **High**: Enhanced security for sensitive data, slower unlock times
- **Maximum**: Maximum security, significantly slower unlock times but strongest protection

New vaults use the "standard" level by default. Existing vaults with older parameters continue to work (backward compatible). You can upgrade a vault using the `upgrade-vault` command. It re-encrypts the vault and its documents with a fresh salt, keeps the previous version as a snapshot, and never lowers the level unless you ask for a lower one.

## Offline-Only Design

Project Faraday has **no network features**:
- No cloud sync
- No update checks
- No telemetry or analytics
- No remote backup
- No online services

The application functions completely offline. This reduces attack surface but means you are responsible for backing up your vault file.

## Security Enhancements

### File Permissions

The vault, its snapshots and its documents are created closed to other accounts, and closed again on every save:
- **Windows**: only you, Windows itself (SYSTEM) and administrators can open them. Administrators can open any file on a PC, so shutting them out would only look safer.
- **Linux and macOS**: files get mode `0600` and folders `0700`, so only you can open them.

Files written by earlier versions may still be open to others if the folder they are in is. Tools > Vault health and `faraday health` say so, and Vault health has a button that fixes it.

On Windows this covers drives inside the PC. Files on USB drives and network shares keep the access they have, because a rule naming your account on this PC could lock you out on another one. The files are encrypted either way.

### Secure File Deletion

Temporary files, and vaults deleted with `faraday delete-vault --secure`, are overwritten 3 times with random data before they are removed. Treat this as a best effort:
- **Hard disks**: the old contents are normally gone.
- **SSDs and USB sticks**: they often write to a new place and keep the old one for a while, so traces can remain. Faraday cannot prevent that.
- Copies made by backup or sync tools are not touched.

Full-disk encryption is what protects you here.

### Data Safety

- **Crash-safe saves**: every save writes a temporary file, flushes it to disk, then atomically replaces the vault. A crash or power cut leaves either the old or the new vault, never a half-written one.
- **Automatic snapshots**: before every save, the previous encrypted vault is kept in `<vault>.backups/` (the 10 newest plus one per day for 14 days, configurable). Snapshots are the same ciphertext as the vault and need the master password to open.
- **One writer at a time**: a lock file (`<vault>.lock`) stops two Faraday windows, or a window and the CLI, from writing the same vault. The operating system releases it if Faraday crashes.
- **No silent overwrites**: if the vault file changes on disk after it was opened (for example by a sync tool), Faraday refuses to save over it.
- **Rollback**: if a save fails, the change is undone in memory as well, so what you see matches what is on disk.
- **Limits on what a file can demand**: a vault or archive says how much memory and work its key needs. Faraday refuses anything above 2 GB or 60 passes before it starts, so a damaged or hostile file cannot use up the PC. The strongest setting uses 512 MB and 15 passes.
- **Forward compatible**: fields and entry types written by a newer Faraday are preserved, never dropped.

### Changing the Master Password

- Each document is first encrypted under a new key and a new name, next to the old file, and read back. The new vault is opened once with the new password. Only then is the vault file replaced, in one atomic step. An interruption at any point leaves exactly one working password, with every document readable.
- A missing or damaged document stops the change, by name, before anything is replaced.
- **Snapshots made earlier still open with the old password.** You choose whether to keep or remove them. If the old password may be known to someone, remove them. Old document files are kept as long as a snapshot needs them.
- **An interrupted change can leave unused files behind**, and so can restoring an older snapshot between two changes. They are encrypted document copies in `<vault>.attachments/` that nothing refers to any more. They take up space, and Faraday does not remove them on its own. The Backups page lists them and offers to wipe them, but only while every snapshot can be read with the current key and none of them mentions the files. If you replaced the vault with another copy of it, that copy may still need them.
- If removing snapshots is interrupted, or another program holds one open, Faraday finishes the job when you next unlock the vault.
- Locking the vault during a change stops it. The old password then still works.
- Restoring a snapshot from before a change asks for the password that was in use then.
- **Copies elsewhere keep the old password**: full backups, `.faraday` exports, and copies made by sync or backup tools. Changing the password cannot reach them. If the old password leaked, treat the secrets in those copies as exposed and change them.
- Removing overwrites the files first, with the limits listed under [Secure File Deletion](#secure-file-deletion).
- Windows Hello is turned off for the vault, because its stored key no longer fits.

### Protected Memory (Windows)

`Faraday.exe` and `faraday-cli.exe` restrict access to themselves as their first step:

- Programs without administrator rights may see that Faraday runs and may end it, but may not open it to read or write its memory or to copy its handles.
- If Faraday crashes, the report Windows makes leaves out the heap, where an open vault lives.

This stops simple programs that copy the memory of others. **It does not stop** malware built to get around it, which can load its own code into Faraday through a Windows hook or one of its threads. Nor does it stop administrators, a driver, keyloggers, a program that started Faraday itself, or a program that changes Faraday's files on disk. It does not apply when you run Faraday from source with Python. An open vault necessarily holds its key and items in memory, so lock it when you are done.

### Leaked-Password Check

The check reads a list you downloaded and never uses the network. It looks up the SHA-1 of each password in that file, because that is how the list is written; nothing derived from your passwords is stored. Results are kept in memory until the vault locks. A list of another kind, unsorted or cut short is refused. For every password that is not found, Faraday also checks that the lines around its place are in order and leave no gap, and stops if they do. "Not in the list" does not prove a password is safe, only that it is not in the copy you have.

### Emergency Sheet

The PDF holds the vault's name and folder and instructions. It never holds the master password or any item. Once you have written the password on the printed page, that page and the vault file together open the vault, so keep them apart.

### Secure Screen

Off by default (Settings > Security, Windows only). Faraday then asks for the master password on a separate Windows desktop, made new each time. Programs on the normal one can neither record keys nor take pictures there.

- **Where it is used**: unlocking a vault, from the lock screen or quick access, and confirming an action with the master password. It is not used when you create a vault or change its master password, for the action PIN, for the command line, or for anything you type into other apps.
- **What it does not stop**: programs with administrator rights, a driver, a keyboard that records keys, or malware that already runs inside Faraday or has changed its files. Malware can also imitate how the secure screen looks.
- **What does not work there**: screen readers, the on-screen keyboard, and input methods for Chinese, Japanese and Korean. "Type it here instead" goes back to the normal field each time.
- **Coming back**: Faraday returns to the normal screen when you confirm or press Esc, after 60 seconds without typing, and when Windows locks. If Faraday or the prompt crashes, a small second program (`faraday-cli.exe`) brings the normal screen back. If all three programs are ended at the same moment, the screen stays empty until you press Ctrl+Alt+Del and then Esc.
- **How the password gets to Faraday**: through a pipe that only the prompt and Faraday hold. It is never written to disk or put on a command line.
- If the secure screen cannot open, Faraday says so and shows the normal field.

### Clipboard and Screen

- Copied secrets are cleared after a configurable delay (default 30 seconds), only if the clipboard still holds them, and when the vault locks.
- On Windows, copied secrets are flagged so they stay out of clipboard history (Win+V), cloud clipboard sync and clipboard monitors.
- Secrets stay masked until revealed, and hide again after a configurable delay.
- Optional: hide the Faraday window from screenshots and screen sharing (Settings > Behaviour).

### Locking

- The GUI locks after a configurable idle time (default 5 minutes), when Windows locks or sleeps, and optionally when minimized.
- Locking closes every dialog, destroys every page holding secrets, and clears the clipboard if it still holds a copied secret.
- An optional action PIN guards revealing, copying, editing, deleting and exporting. After 5 wrong PINs only the master password is accepted until the next unlock. Restoring backups, clearing the access log, changing the PIN, turning auto-lock off and exporting everything always require the master password. The PIN is convenience friction, not strong authentication.

### Windows Hello

Off by default, and set per vault. With it on, this PC holds a copy of that vault's key, so it is a trade of some safety for convenience.

- **What is stored**: the vault key, encrypted with AES-256-GCM, in `quick_unlock.json` in the settings folder. The key for that comes from a signature Windows makes after checking your face, fingerprint or Windows PIN; the signing key stays with Windows. The master password is never stored.
- **What it means**: the vault file alone is as safe as before. Someone who has this PC and can pass Windows Hello on it, for example by knowing your Windows PIN, can open the vault without the master password.
- **When the master password is needed anyway**: every 14 days (configurable), after 3 failed checks, after the vault's key or Windows Hello itself was reset, and for everything that always asks for it (see Locking). The day and failure limits are kept in an ordinary file. They help you remember the password, they do not stop an attacker who can already pass Windows Hello.
- **Turning it off** in Settings deletes the stored copy.

### Quick Access

The quick access window copies to the clipboard through the same PIN check and timed clearing as the main window. It keeps no secrets of its own and closes when the vault locks. It types into other apps only if you turn auto-type on.

### Auto-Type

Off by default (Settings > Quick access, Windows only). Even with it on, quick access starts out copying, and you press Tab to type instead.

- **What it is good for**: the secret never reaches the clipboard, where other programs can read it.
- **What it does not stop**: a keylogger sees typed text just as it sees your own typing, and the app you type into gets the secret.
- **Where it types**: into the window you opened quick access from. Its program and title are shown before you press Enter. The program's name comes first, because a web page can choose its title but not that. Faraday cannot see which field or which website has the cursor, so check that yourself.
- **When it stops**: the window in front is checked before every 4 characters. If another window comes to the front, or a key is held down, typing stops. What was typed until then stays there.
- **What it never does**: press Enter, type text with several lines, or type into its own windows or into programs that run as administrator.
- The action PIN is asked for as it is for copying, and locking the vault stops the typing.

### Diagnostic Log

The app keeps a small `faraday.log` in the settings folder (at most 256 KB, plus one older file). It records when the window was minimised or restored, which kind of prompt opened, how the secure screen ended, and the type and code location of unexpected errors. It never records vault names, paths, item titles, typed text or error messages. It stays on this PC, and you can delete it at any time.

### Command Line

- New commands never take secrets as arguments, because those end up in the shell history. They ask, or read standard input with `--password-stdin`. The older `add-credential` still takes the password as an argument; prefer `faraday add credential`.
- Output hides secrets unless you use `--show` or `--field`.

### Trash and Password History

Items in the trash and earlier passwords stay in the vault, encrypted like everything else, until the trash period ends or you clear them. Snapshots can hold them for longer.

### Import and Export

- Exports from other password managers are plain text. After importing one, Faraday offers to securely delete the file, unless it still holds something that could not be imported. On an SSD or USB stick, traces can remain.
- Faraday never writes secrets to an unencrypted file. Its only full export is a `.faraday` archive protected by a password you choose (Argon2id and AES-256-GCM, the same as the vault).

### Pictures of QR Codes

A picture of a two-factor QR code holds the secret itself: whoever has the picture can make your codes.

- **Faraday reads it on this PC**, with the zxing-cpp library and without the network. The picture is not stored in the vault.
- **Find on screen leaves no picture behind.** Faraday looks at all monitors once, when you choose it. What it sees stays in memory until it is read, and never goes to a file, the clipboard or the log. Only two-factor codes are used.
- **What it cleans up**: a pasted picture is taken off the clipboard once its code is read, unless something else is there by then. After importing picture files, Faraday offers to securely delete them.
- **What it cannot clean up**: Windows clipboard history (Win+V) and cloud clipboard keep a copy if they are on. The Windows 11 Snipping Tool also saves screenshots in Pictures, Screenshots by itself. Phones and cloud photo apps keep and sync theirs. Delete those copies yourself, also from the recycle bin.
- **Pictures are not trusted**: Faraday opens only PNG, JPEG, BMP, WebP and GIF, at most 20 MB and 50 megapixels, and checks this before decoding. Messages and the diagnostic log never repeat what a code says.
- One code on this PC and in the vault next to the password is convenient, but whoever opens the vault then has both.

### Backup Reminder

To know when to remind you, Faraday keeps the path of each vault you back up and the time of its last full backup in `full_backups.json` in the settings folder. It does not record where the copy went, and it cannot know about copies you made without Faraday.

## Best Practices

1. **Use a strong master password**: Use a long, unique password (20+ characters recommended) that you can remember (or store in a separate secure location)
2. **Choose appropriate security level**: Use "standard" or "high" for sensitive data, "maximum" for highly sensitive data
3. **Back up your vault file**: Automatic snapshots protect against mistakes on this PC; also export a full backup (Backups page or `faraday backup <folder>`) to another drive
4. **Lock the vault when not in use**: The vault auto-locks after a configurable idle time (default 5 minutes) and when Windows locks; Ctrl+L locks immediately
5. **Use full-disk encryption**: Encrypt your entire disk (BitLocker, FileVault, LUKS, etc.) for additional protection
6. **Keep your system secure**: Use antivirus, keep your OS updated, and be cautious about what software you install
7. **Don't share your master password**: Anyone with your master password can decrypt your vault
8. **Upgrade existing vaults**: Use `faraday upgrade-vault` to upgrade older vaults to enhanced security parameters, and change the master password if someone may know it
9. **Deleting a vault**: `--secure` overwrites it first. On an SSD, rely on full-disk encryption instead
10. **Physical security**: Keep your computer physically secure, especially when the vault is unlocked

## Security Checklist

Before using Project Faraday in production, ensure:

- [ ] You have a strong master password (20+ characters, unique)
- [ ] Your system has full-disk encryption enabled
- [ ] You've chosen an appropriate security level for your threat model
- [ ] You have secure backups of your vault file
- [ ] Your system is free of malware and keyloggers
- [ ] You understand Python's memory limitations
- [ ] You lock the vault when not in use
- [ ] You've upgraded existing vaults to enhanced parameters (if applicable)

## Physical Theft Protection

If your hard drive is stolen:

**With vault locked** (recommended):
- ✅ Vault file is encrypted with strong Argon2 parameters
- ✅ Master password required to decrypt
- ✅ With a long, unique master password, guessing it is out of reach
- ⚠️ File permissions do not help here: whoever has the drive can ignore them

**With vault unlocked** (not recommended):
- ⚠️ Memory dumps may contain decrypted data
- ⚠️ Python memory limitations mean secrets may persist
- ⚠️ Full-disk encryption provides additional protection

**Best practice**: Always lock your vault before leaving your computer unattended.

## Reporting Security Issues

Please do not open a public issue for a security problem. Report it privately on GitHub: open the repository's **Security** tab and choose **Report a vulnerability**, or go to https://github.com/crisptech/project-faraday/security/advisories/new. Only the maintainers can see the report.

Say which version you use, what happens, and how to repeat it. Never send a real vault or password.

