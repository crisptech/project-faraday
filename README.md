# Project Faraday

[![tests](https://github.com/crisptech/project-faraday/actions/workflows/test.yml/badge.svg?branch=main)](https://github.com/crisptech/project-faraday/actions/workflows/test.yml)
![version](https://img.shields.io/badge/version-4.6.0-blue)
![license](https://img.shields.io/badge/license-MIT-blue)
![python](https://img.shields.io/badge/python-3.10%2B-blue)
![platform](https://img.shields.io/badge/platform-Windows%20%7C%20Linux%20%7C%20macOS-lightgrey)
![encryption](https://img.shields.io/badge/encryption-AES--256--GCM-orange)
![kdf](https://img.shields.io/badge/KDF-Argon2id-informational)
![telemetry](https://img.shields.io/badge/telemetry-none-blueviolet)
![made](https://img.shields.io/badge/made%20by-Crisp%20Tech-2ea043)

Copyright © 2026 Crisp Tech

Project Faraday is a secure, offline-first credential and digital-asset vault developed and maintained by Crisp Tech. It provides both a command-line interface and a native graphical application for storing passwords, cryptographic keys, and sensitive records, encrypted on your own machine with Argon2id and AES-256-GCM. It protects a vault file that is stolen or copied; it cannot protect you from malware, keyloggers or anyone reading memory on your PC while the vault is open (see [Threat Model](#threat-model)).

![Faraday home](docs/screenshots/home.png)

## Screenshots

| | |
|---|---|
| ![Logins with the detail pane](docs/screenshots/logins.png) | ![Quick access](docs/screenshots/quick-access.png) |
| **Every item, every field.** Copy any field; secrets stay masked until you reveal them. | **Quick access** opens over any app and copies a password, username or 2FA code. |
| ![Vault health](docs/screenshots/health.png) | ![Search palette](docs/screenshots/command-palette.png) |
| **Vault health** finds weak, reused, old and leaked passwords, offline. | **Ctrl+K** jumps to any item or command. |
| ![Logins in the light theme](docs/screenshots/logins-light.png) | ![Theme gallery](docs/screenshots/themes.png) |
| **Copper light**, the light flagship theme. | **15 themes**, including all the earlier ones. |
| ![Password generator](docs/screenshots/generator-light.png) | ![Two-factor codes in the Spiral theme](docs/screenshots/two-factor-spiral.png) |
| **Generator** for passwords and passphrases, even while locked. | **Live two-factor codes**, shown here in the Spiral theme. |

![Lock screen](docs/screenshots/lock-screen.png)

Screenshots use a demo vault with made-up data (`python scripts/make_screenshots.py` regenerates them).

## Overview

Project Faraday is a secrets vault built around a single principle: **your data never leaves your machine**. All key derivation and encryption operations are performed locally. There are no cloud services, no network calls, and no telemetry. Vaults are stored as encrypted files that remain entirely under the owner's control and can be backed up or transferred at will.

The product targets individuals and teams who require verifiable data sovereignty without the lock-in, recurring cost, or trust assumptions of hosted password managers.

## Why Project Faraday?

Most mainstream password managers are cloud-centric and subscription-based, which introduces connectivity requirements, third-party trust, and ongoing cost for what is fundamentally a security-critical tool. Project Faraday addresses this gap with a self-contained vault that runs completely offline.

**Problems we solve:**

- Eliminates dependence on cloud infrastructure and third-party trust for credential storage
- Removes recurring subscription cost from essential security tooling
- Avoids privacy exposure inherent in remotely stored encrypted data
- Operates reliably in air-gapped or connectivity-constrained environments
- Returns full ownership and portability of encrypted data to the user

**Our approach:**

Project Faraday is a secrets vault that runs entirely on the local device. Whether storing cryptocurrency wallets, banking credentials, API keys, or personal identity records, data is encrypted at rest and never transmitted. The resulting vault file is portable, backup-friendly, and free of accounts, subscriptions, or external dependencies.

**Ideal for:**

- **Privacy-conscious users** who require complete data sovereignty
- **Offline-first and regulated workflows** where connectivity cannot be assumed
- **Cryptocurrency holders** who need secure storage for wallets and recovery phrases
- **Engineering and security teams** standardizing on vendor-neutral tooling

## About Crisp Tech

Crisp Tech is a software company focused on privacy-respecting, security-first tooling. Project Faraday is built and supported as a maintained product: it follows a documented cryptographic specification, a versioned vault format, and an established threat model. Development prioritizes cryptographic correctness, secure file handling, and a clean, accessible user experience over convenience-driven shortcuts.

## Table of Contents

- [Screenshots](#screenshots)
- [Why Project Faraday?](#why-project-faraday)
- [Features](#features)
- [Security Architecture](#security-architecture)
  - [Threat Model](#threat-model)
- [Installation](#installation)
  - [Prerequisites](#prerequisites)
  - [Installation Steps](#installation-steps)
  - [Windows app](#windows-app)
- [Usage](#usage)
  - [Command Line Interface (CLI)](#command-line-interface-cli)
  - [Graphical User Interface (GUI)](#graphical-user-interface-gui)
- [Detailed Examples](#detailed-examples)
- [Vault Format](#vault-format)
- [File Locations](#file-locations)
- [Backups](#backups)
- [Security Best Practices](#security-best-practices)
- [Troubleshooting](#troubleshooting)
- [Development](#development)
- [License](#license)
- [Contributing](#contributing)
- [Disclaimer](#disclaimer)
- [Additional Documentation](#additional-documentation)
- [Support](#support)

## Features

- **Offline-First Architecture**: Complete local operation with zero network dependencies
- **Multi-Vault Support**: Create and manage multiple independent vaults with separate encryption keys
- **Broad Record Support**: Store credentials, notes, cards, identities, 2FA data, Wi-Fi records, documents, API keys, emergency contacts, and crypto addresses
- **Quick Access (Windows)**: A global shortcut opens a small search window over any app and copies what you need, or types it into that app if you turn that on
- **Favourites, Tags and Custom Fields**: On every item type, with search and sorting
- **Trash and Password History**: Deleted items can be restored for 30 days; logins remember their last 10 passwords
- **Vault Health**: Offline check for weak, common, reused, old and leaked passwords, expiring cards and logins without 2FA
- **Change the Master Password**: Encrypts the vault and its documents again, safely even if the PC loses power halfway
- **Emergency Sheet**: A page to print, so you or someone you trust can open the vault if the PC is gone
- **Protected Memory (Windows)**: Ordinary programs cannot open Faraday to read its memory
- **Windows Hello (Optional)**: Unlock with face, fingerprint or Windows PIN; off by default
- **Action PIN Guard (Optional)**: Add an extra unlock step for sensitive actions
- **Threat Model Panel**: In-app educational tab with local Argon2 timing and metadata-only analysis
- **Advanced Password Generator**: Cryptographically secure generation with customizable character sets and exclusion rules
- **Dual Interface**: Full-featured CLI for automation and GUI for interactive use
- **Modern Desktop App**: PySide6 (Qt) GUI with 15 themes, a search palette (Ctrl+K) and keyboard shortcuts
- **Live Two-Factor Codes**: Authenticator codes on logins and on separate two-factor items, added from the QR code on your screen or a picture of it if you like
- **Import and Encrypted Export**: From browsers (Chrome, Edge, Firefox and others), Bitwarden, KeePass, KeePassXC, 1Password, LastPass, Dashlane, Proton Pass, Apple Passwords and Google Authenticator; password-protected `.faraday` archives
- **Recent Vaults Management**: The GUI remembers recently opened vaults
- **System Tray Integration**: Tray icon with lock, generator and exit
- **Automatic Locking**: Locks after a configurable idle time, when Windows locks or sleeps, and optionally on minimize
- **Automatic Snapshots**: An encrypted copy of the previous version is kept before every save
- **Crash-Safe Saves**: Atomic writes, file locking between windows and the CLI, and rollback on failure
- **Strong Cryptography**: Argon2id key derivation with configurable security levels and AES-256-GCM authenticated encryption
- **Private Files**: Vault files, snapshots and documents are closed to other accounts on the PC

## Security Architecture

Project Faraday implements industry-standard cryptographic primitives:

- **Argon2id Key Derivation**: Configurable security levels (standard, high, maximum) with memory-hard parameters
- **AES-256-GCM Encryption**: Authenticated encryption with unique nonces per operation
- **CBOR Serialization**: Binary format prevents accidental plaintext exposure
- **File Permissions**: Only you, Windows itself and administrators can open the vault's files (on Linux and macOS, only you)
- **Overwriting on Deletion**: Temporary files, and vaults you delete with `--secure`, are overwritten first. On an SSD this may leave traces

### Threat Model

**Protected Against:**

- Physical disk theft and offline attacks
- Fast password guessing: every guess costs time and memory. A short or common master password can still be guessed
- Other accounts on the same PC opening the vault's files

**Not Protected Against:**

- Compromised operating systems or malware
- Keyloggers and screen capture software. On Windows, the [secure screen](SECURITY.md#secure-screen) keeps the master password from those without administrator rights
- Live memory analysis attacks
- Social engineering attacks

**Important**: See [SECURITY.md](SECURITY.md) for comprehensive security documentation, threat model analysis, and best practices.

## Installation

### Prerequisites

- Windows 10/11, Linux or macOS. Every change is tested on Windows and Linux, and every release on macOS too, with Python 3.10 and 3.13. The ready-made app, quick access, Windows Hello and protected memory are for Windows only
- Python 3.10 or later (3.11 or later for Windows Hello)
- pip

These are for running from source. The [Windows app](#windows-app) needs neither.

### Installation Steps

1. **Clone or download this repository**

2. **Install the package** (creates the `faraday` command):

   ```bash
   pip install -e .
   ```

   This installs Project Faraday and exposes a `faraday` command available from any working directory.

3. **Verify installation**:

   ```bash
   faraday --help
   ```

### Windows app

No Python needed. Each release has two downloads, and both include the app and the command line (`faraday-cli.exe`):

- **`Faraday-<version>-Setup.exe`** installs to `%LOCALAPPDATA%\Programs\Faraday` for your user, without admin
  rights, and adds a Start Menu shortcut. Run a newer one to upgrade. Uninstall from Windows Settings, Apps.
- **`Faraday-<version>-portable.zip`** runs from any folder or USB drive. Its settings stay in a `data` folder
  next to `Faraday.exe`.

The files are not code signed, so Windows SmartScreen may warn the first time: choose **More info**, then **Run anyway**.
Installing, upgrading and uninstalling never touch your vaults or settings.

To build them yourself (`pip install -r requirements-dev.txt` first; the installer also needs
[Inno Setup](https://jrsoftware.org/isdl.php) 6.3 or newer):

```powershell
powershell -ExecutionPolicy Bypass -File packaging\build.ps1
```

### Optional: Check Dependencies

Run `dependencies.bat` (Windows) to check what is installed (informational only).

## Usage

### Command Line Interface (CLI)

#### Basic Commands

**Create a new vault:**

```bash
faraday init
```

This creates `Documents\Faraday\faraday.vault` by default.

**Create a vault with a custom name:**

```bash
faraday --vault my_vault.vault init
```

A bare name is that file in the folder you run the command from if it exists there, otherwise in the vaults folder. A name with a folder in it is taken as the path it is, relative to the folder you run the command from; the folder must already exist:

```bash
mkdir work
faraday --vault work/team.vault init
```

**Unlock a vault:**

```bash
faraday unlock
```

**Add an item:** secrets are asked for, so they stay out of your shell history.

```bash
faraday add credential --site-note GitHub --username alex --tag work
faraday add credential --site-note Forum --username alex --generate
faraday add wifi --network-name Home --security-type WPA3 --ask-password
faraday add document contract.pdf --category Legal
```

`faraday add --help` lists the ten item types, and `faraday add <type> --help` the fields of one.
`add-credential` and `add-crypto` from earlier versions still work.

`add-credential` takes the password as an argument, where it sits in the shell's history and the process
list; it is kept for existing scripts.

**Add with the same flags for every type:** `--type` names the type and `--field name=value` sets each field, by
the names in this table (the labels `faraday get` prints are for reading, not for `--field`). This form always asks
for all of the type's secrets.

| `--type` | `--field` names | Secrets, in the order they are read |
| --- | --- | --- |
| `credential` | `site_note`, `username`, `url`, `notes` | Password, then two-factor secret |
| `card` | `cardholder_name`, `expiration_month`, `expiration_year`, `billing_zip`, `site_note` | Card number, then CVV |
| `identity` | `full_name`, `email`, `phone`, `date_of_birth`, `address`, `site_note` | Social Security number |
| `secure_note` | `title`, `site_note` | Content (the rest of the input) |
| `crypto` | `address`, `site_note` | none |
| `api_key` | `service_name`, `environment`, `notes`, `site_note` | API key, then API secret |
| `wifi` | `network_name`, `security_type`, `site_note` | Password |
| `two_factor` | `service_name`, `site_note` | Authenticator secret, then backup codes (the rest of the input) |
| `emergency_contact` | `contact_name`, `relationship`, `phone`, `email`, `address`, `medical_notes`, `instructions`, `site_note` | none |
| `document` | `category`, `site_note` (and `--file PATH`) | none |

```bash
faraday add --type card \
  --field cardholder_name="Ada Lovelace" \
  --field expiration_month=4 --field expiration_year=2030
```

A secret is never taken as an argument. Each one is asked for at a hidden prompt (`Card number:`), in the
order the table gives; a note's content or backup codes are typed a line at a time and end at an empty
line. With `--secret-from-stdin` they are read from standard input instead, as UTF-8: each one-line
secret takes one line, an empty line leaves an optional one empty, and a note's content or backup codes
take the rest of the input, up to its end. The input may end before an optional secret. Lines left over are
refused rather than dropped, and nothing is saved. If standard input is a terminal, the hidden prompts are used.
The master password is still asked for; add `--password-stdin` to send it too, as the first line.

```bash
printf 'JBSWY3DPEHPK3PXP\ncode-1\ncode-2\n' | faraday add --type two_factor --field service_name=bank --secret-from-stdin
```

A document is encrypted from the file you name:

```bash
faraday add --type document --file passport.pdf --field category="ID / Driver License"
```

**List and find items:**

```bash
faraday list
faraday list --type credential --tag work
faraday list --favorites
faraday list --trash
```

**Show an item:** by id, the start of its id, or its exact name. Secrets are hidden unless you ask.

```bash
faraday get GitHub
faraday get GitHub --field password
faraday get GitHub --show
faraday get contract.pdf --output C:\Temp\contract.pdf
```

`get` prints the fields of whichever type the item is. A value that runs over several lines (a note, an address) is
indented under its label. `list` prints one line per item with its title and summary, and never a password, key or
other secret; for a card it shows the last four digits, as the app does.

**Change, delete and restore:**

```bash
faraday edit GitHub --set username=sam --ask password --favorite
faraday rm GitHub
faraday restore-item GitHub
```

**Two-factor codes and vault health:**

```bash
faraday totp GitHub
faraday health
```

**In scripts:** `list`, `get`, `totp` and `health` take `--json`, with errors on standard error.
`--password-stdin` reads the master password from the first line of standard input, then one line for each secret
the command asks for.
`add --type` reads its secrets the same way, and `--secret-from-stdin` sends only the secrets.

**Generate a password:**

```bash
faraday generate --length 20
```

**Generate a password with custom rules:**

```bash
faraday generate --length 24 --no-symbols --exclude "0O1l"
```

#### List Available Vaults

**List the vault files in the vaults folder:**

```bash
faraday --vaultlist
```

This shows all `.vault` files in `Documents\Faraday` (in your Documents folder, wherever Windows keeps it,
for example in OneDrive; or in the folder `FARADAY_VAULTS_DIR` names) with their paths and sizes, making it easy to see what vaults are available.

#### Multiple Vaults

You can create and use multiple vaults by specifying different paths:

```bash
# List available vaults
faraday --vaultlist

# Create work vault (in Documents\Faraday)
faraday --vault work.vault init

# Create personal vault (in Documents\Faraday)
faraday --vault personal.vault init

# Use work vault
faraday --vault work.vault add credential --site-note "Work account" --username user

# Use personal vault
faraday --vault personal.vault list
```

Each vault is completely independent with its own password and encryption.

### Graphical User Interface (GUI)

**Launch the GUI:**

```bash
faraday gui
```

After `pip install -e .` there is also a `faraday-gui` launcher that starts without a console window.
To install Faraday as a normal Windows app with a Start Menu shortcut, see [Windows app](#windows-app).

#### GUI Features

- **Lock screen**: pick a recent vault (or browse for one), enter the master password, or create a new vault.
  Key derivation runs in the background, so the window never freezes.
- **Home**: favourites, recent changes and a short health summary. Until you set or decline an action PIN, the offer is here.
  When the last full backup Faraday knows of is over 30 days old and the vault has changed since, Home reminds you.
  Settings can make that 90 days or never.
- **Sidebar**: Home, Favourites, All items, the item types you use, your tags, Trash, Tools and Settings.
- **Items**: a list you can filter and sort, and a detail pane for every type. Every field has a copy button;
  secrets stay masked until you reveal them and mask themselves again after a short delay.
- **Several items at once**: hold Ctrl or Shift, or press Ctrl+A, then add or remove tags, change favourites or move
  them all to the trash. It is one save, however many items there are. A filter takes hidden items out of the selection.
- **Right-click menu**: copy, edit, favourite or delete an item from the list, or change all the selected ones.
- **Editing**: forms with inline validation, tags and your own custom fields. Closing with unsaved changes asks
  first. A login needs a username, a password or a two-factor secret, not all of them. Logins can hold a two-factor secret
  (base32 or an `otpauth://` link) and show the live code with a countdown.
- **Two-factor from a QR code**: press the QR button next to the two-factor secret. On Windows, Find on screen looks for
  the code on all your monitors, also behind Faraday, and saves no picture. You can also paste or open a picture of the
  code. The live code shows before you save. Everything is read on this PC. Delete pictures you saved afterwards: see [SECURITY.md](SECURITY.md#pictures-of-qr-codes).
- **Trash**: deleted items stay for 30 days (configurable) and can be restored, together if they were deleted
  together. **Password history** on a login
  shows its last 10 passwords.
- **Documents**: files are encrypted into the vault and can be exported again (integrity-checked).
- **Search palette (Ctrl+K)**: jump to any item or command, or copy a secret, two-factor code or username from there.
- **Quick access (Windows)**: Alt+Shift+Space opens a small search window over any app. Enter copies the password,
  Ctrl+Enter the two-factor code, Alt+Enter the username. It only copies, unless you turn on auto-type.
  Faraday has to be running; Settings has an option to keep it running when the window is closed.
- **Auto-type (Windows, off by default)**: turn it on in Settings, Quick access. Then click into the field you want
  to fill in, open quick access and press Tab. The footer names the window it types into. Enter types the password,
  Alt+Enter the username, Ctrl+Enter the two-factor code, and Shift+Enter the username, Tab and the password.
  Faraday never presses Enter for you, and stops if another window comes to the front. It cannot type into apps
  that run as administrator, or text with several lines. See [SECURITY.md](SECURITY.md#auto-type) for the limits.
- **Windows Hello**: turn it on per vault in Settings, Security. The master password is still asked for every
  14 days. See [SECURITY.md](SECURITY.md#windows-hello) for what it stores.
- **Secure screen (Windows, off by default)**: type the master password on a screen of its own, where programs without
  administrator rights can neither record the keys nor take pictures. Turn it on in Settings, Security.
  See [SECURITY.md](SECURITY.md#secure-screen) for the limits.
- **Tools**: Generator, Vault health, Backups, Import and export, Access log and Threat model.
- **Generator**: random passwords (8 to 128 characters) or passphrases (3 to 12 words), also available
  from the lock screen.
- **Backups**: restore an automatic snapshot, or export a verified full backup including attachments. **Emergency
  sheet** makes a one-page PDF with where the vault is, how to open it, and empty lines to write the master
  password on by hand after printing. If an interrupted password change left unused encrypted files behind, this page
  offers to remove them.
- **Vault health**: weak, reused, old and leaked passwords, and cards about to expire. See
  [Check for leaked passwords](#check-for-leaked-passwords).
- **Merge duplicates**: Vault health lists logins you saved more than once for the same site and username. Compare them
  side by side and pick the one to keep. It takes over what only the others have, a different password goes into its
  password history, and the others go to the trash.
- **Themes**: 15 themes or Match Windows, picked from a preview gallery in Settings. Any theme can take a custom
  accent colour.
- **Settings**: change the master password, auto-lock, clipboard clear and reveal delays, action PIN, Windows Hello, secure screen, quick access, trash, backup reminder,
  theme and accent colour, text size, tray behaviour, lock when Windows locks, and hiding Faraday from screen capture.
- **Import and export**: import from Bitwarden (.json, .csv), KeePass 2 (.xml, .csv), KeePassXC (.csv), Chrome, Edge,
  Firefox, 1Password, LastPass, Dashlane, Proton Pass and Apple Passwords (.csv), another Faraday vault or a
  `.faraday` archive, with a preview and duplicate detection. Folders become tags. A value Faraday has no field for
  goes into the item's notes, and the preview names anything that cannot be imported, such as passkeys and attached
  files. After importing a plain-text export Faraday offers to securely delete it, unless something is only in
  that file. Any other `.csv` works too if its first line names a password column. Export writes one password-protected `.faraday`
  archive with every item and document; there is no plain-text export.
- **Google Authenticator**: in the app, choose Transfer accounts, then Export, and take a picture (PNG or JPEG, not
  HEIC) of each QR code it shows. Choose all the pictures at once in Import and export. Each code becomes a two-factor item,
  or goes into the login with the same site and username if you tick that. Codes that are already in the vault, also inside
  a login, are skipped. Codes that count instead of using the time are named but not imported.
- **Clipboard**: copied secrets are cleared after a delay (only if they are still on the clipboard) and are
  kept out of Windows clipboard history and cloud clipboard.

#### Keyboard shortcuts

| Shortcut | Action |
|---|---|
| Alt+Shift+Space | Quick access, from any app (Windows, configurable) |
| Ctrl+K | Search items and commands |
| Ctrl+N | New item of the current type |
| F2 | Edit the selected item |
| Delete | Move the selected items to the trash (when the list has focus) |
| Ctrl+click, Shift+click, Shift+arrows | Select several items |
| Ctrl+A | Select every item in the list (when the list has focus) |
| Esc | Go back to one selected item (when the list has focus) |
| Ctrl+C | Copy the selected item's main secret (when the list has focus) |
| Ctrl+Shift+C | Copy the selected item's main secret, from anywhere in the window |
| Tab | In quick access, with auto-type on: switch between copying and typing |
| Shift+Enter, Ctrl+Enter, Alt+Enter | In search and quick access: copy the main secret, two-factor code or username |
| Ctrl+F | Filter the current list |
| Ctrl+G | Password generator |
| Ctrl+, | Settings |
| Ctrl+L | Lock now |

#### Action PIN

An optional PIN guards revealing and copying secrets, editing, deleting and exporting documents.
After a correct PIN, Faraday trusts the session for a grace period (default 60 seconds).
After 5 wrong PINs only the master password is accepted until the next unlock. Restoring a backup,
clearing the access log, changing the PIN or turning auto-lock off always ask for the master password.

## Detailed Examples

### Creating and Using Multiple Vaults

```bash
# Create a vault for work (in Documents\Faraday)
faraday --vault work.vault init
# Enter password when prompted

# Create a vault for personal use (in Documents\Faraday)
faraday --vault personal.vault init
# Enter different password when prompted

# Add entries to work vault
faraday --vault work.vault add credential --site-note "Work email" --username workuser
faraday --vault work.vault add crypto --address "0x742d35Cc6634C0532925a3b844Bc9e7595f0bEb" --site-note "Work wallet"

# Add entries to personal vault
faraday --vault personal.vault add credential --site-note "Personal email" --username personaluser
faraday --vault personal.vault list
```

### Password Generation

```bash
# Generate a 16-character password (default)
faraday generate

# Generate a 32-character password
faraday generate --length 32

# Generate password without symbols
faraday generate --length 20 --no-symbols

# Generate password with only letters and numbers
faraday generate --length 16 --no-symbols

# Generate password excluding confusing characters
faraday generate --length 20 --exclude "0O1lI|"
```

### Change the Master Password

In the app: Settings, Security, **Master password**. On the command line:

```bash
faraday change-password
```

The vault and every document are encrypted again. Until the last step the old password keeps working; after it only
the new one does. It needs free disk space for a second copy of your documents while it runs.

Earlier automatic snapshots still open with the password they were made with, and restoring one asks for it. If someone may know the old password,
choose to remove them (`--remove-snapshots`). Full backups and `.faraday` exports you made earlier are not touched, so
replace or delete those yourself. Windows Hello is turned off for the vault, and you can turn it on again right after.

### Check for Leaked Passwords

Faraday can compare your passwords with the list of leaked ones from [Have I Been Pwned](https://haveibeenpwned.com/Passwords),
entirely on your PC. It has no network features, so you download the list yourself with the
[official downloader](https://github.com/HaveIBeenPwned/PwnedPasswordsDownloader), which needs the .NET SDK:

```bash
haveibeenpwned-downloader pwnedpasswords --single
```

The result is one text file, `pwnedpasswords.txt`, of about 92 GB (December 2026). Then choose it in Tools, Vault health, or run:

```bash
faraday health --breach-file pwnedpasswords.txt
```

It has to be the SHA-1 edition, ordered by hash and complete. Faraday refuses other files and stops if it finds a gap, because
that could hide a leak.

## Vault Format

Vault files are encrypted and stored locally. The format is versioned; see the [vault file format](docs/vault-format.md) for technical details. New versions will not silently modify existing vaults.

**Important**: Always back up your vault file. Loss of the vault file results in total loss of the stored data. Because the file is encrypted, it is safe to back up to external storage.

## File Locations

- **Vault files**: `Documents\Faraday` (or any path you choose). Set `FARADAY_VAULTS_DIR` to use a
  different default folder. Keep vaults out of source folders so tools like `git clean` can never touch them.
- **Automatic snapshots**: `<vault>.backups/` next to each vault
- **Attachments**: `<vault>.attachments/` next to each vault (encrypted)
- **Settings, recent vaults, action PIN, access log, diagnostic log**: `%LOCALAPPDATA%\FaradayVault\` on Windows
  (`~/.config/FaradayVault/` elsewhere), or the `data` folder next to the exe in the portable version. Set `FARADAY_APPDATA` to use a different folder.
- **Diagnostic log**: `faraday.log` in the same folder (About > Open log folder). It helps find out why the app
  misbehaved, and holds no vault names, paths, item titles or secrets.
- **Default CLI vault**: `Documents\Faraday\faraday.vault` (if no `--vault` flag is used; a bare
  `--vault name.vault` means that file in the folder you run from if it exists there, otherwise in the
  vaults folder)

## Backups

- Before every save, Faraday keeps the previous encrypted version in `<vault>.backups/`
  (the 10 newest, plus one per day for 14 days; configurable in Settings).
  Restore one from the Backups page or with `faraday list-backups` and `faraday restore <number>`.
- For a complete copy including document attachments, use **Export full backup** on the Backups page,
  or `faraday backup <folder>`. Every copied file is verified.
- Keep at least one copy somewhere other than this PC.

## Security Best Practices

1. **Use strong master passwords**: Your vault is only as secure as your master password
2. **Back up your vault file**: Store encrypted vault files in multiple safe locations
3. **Lock when not in use**: The GUI auto-locks after a configurable idle time and when Windows locks; Ctrl+L locks immediately
4. **Use different vaults**: Separate work and personal data into different vaults
5. **Keep your system secure**: Project Faraday cannot protect against compromised systems
6. **Read SECURITY.md**: Understand the threat model and limitations

## Troubleshooting

### "Vault file already exists" error

If you try to create a vault that already exists:

- Use a different name: `faraday --vault new_name.vault init`
- Or use the existing vault: `faraday unlock`

### "ModuleNotFoundError: No module named 'faraday'"

Make sure you installed the package:

```bash
pip install -e .
```

### GUI won't start

- Make sure PySide6 is installed: `pip install -e .` installs it

### "This vault is open in another Faraday window"

Only one Faraday window or CLI command can have a vault open for writing. Lock or close the other one.
If Faraday crashed, the lock is released automatically.

### "The vault file was changed by another program"

Faraday refuses to overwrite a vault that changed on disk after it was opened (for example by a sync
tool). Lock and unlock again to load the current file. Nothing was lost; earlier versions are in `<vault>.backups/`.

### The screen stays empty after the secure screen

Faraday normally returns to your screen by itself, even if it crashes. If the screen stays empty:

1. Press Ctrl+Alt+Del, then Esc. Your normal screen comes back with everything still open.
2. If it is still empty, press Ctrl+Alt+Del again and choose "Sign out". This closes your programs, and unsaved work in them is lost.

Then start Faraday again. "Type it here instead" on the lock screen skips the secure screen.

### Can't unlock vault

- Make sure you're using the correct password
- Make sure you're pointing to the correct vault file with `--vault` if needed
- Check that the vault file exists and isn't corrupted

## Development

### Project Structure

```
faraday/
|-- __main__.py          # Entry point (CLI and `gui`)
|-- cli.py, cli_items.py # Command-line interface
|-- health.py, breach.py, quick_unlock.py  # Vault health and leaked-password checks, Windows Hello unlock
|-- process_guard.py     # Keeps other programs out of Faraday's memory (Windows)
|-- secure_desktop.py    # Secure screen for the master password (Windows)
|-- backup_reminder.py   # When each vault was last fully backed up
|-- paths.py, settings.py, recent.py, pin.py, threat_model.py, access_log.py, totp.py
|-- generator/           # Password and passphrase generator (+ EFF wordlist)
|-- models/              # Entry models and schema.py (field specs for every type)
|-- vault/               # Core: manager, crypto, atomic writes, file lock, backups
|-- transfer/            # Importers (browsers, password managers, authenticator QR codes) and encrypted .faraday archives
|-- qt/                  # PySide6 desktop app
|   |-- app.py, main_window.py, context.py, theme.py, icons.py
|   |-- design/          # tokens, motion and painted components
|   |-- services/        # VaultService, clipboard, QR codes, idle lock, PIN guard, hotkey, auto-type, workers
|   |-- views/           # unlock, shell, items, quick access, palette and the tool pages
|   `-- widgets/         # shared widgets and dialogs
packaging/               # PyInstaller spec, Inno Setup script, icon and build script
tests/                   # pytest suite (core and offscreen GUI tests)
```

### Running from Source

```bash
# Install in development mode
pip install -e .

# Run CLI
python -m faraday list

# Run GUI
python -m faraday gui

# Run the tests
pip install -r requirements-dev.txt
python -m pytest
```

GitHub runs the same tests on every pull request (`.github/workflows/test.yml`).

Tests never touch real vaults; a guard in `tests/conftest.py` fails any test that reaches `Documents\Faraday`.
For manual runs against a throwaway vault, point `FARADAY_VAULTS_DIR` and `FARADAY_APPDATA` at a scratch folder.

## License

Copyright © 2026 Crisp Tech

This project is licensed under the MIT License. See [LICENSE.txt](LICENSE.txt) for the full text.

## Contributing

Contributions are welcome. This project adheres to strict security and design principles:

- **Offline-First**: No network features, telemetry, or external dependencies
- **Security-First Design**: Cryptographic correctness takes precedence over convenience
- **Documentation**: See the [docs folder](docs/README.md)
- **Comprehensive Testing**: All changes, especially security-related, must be thoroughly tested

## Disclaimer

This software is provided "as-is" without warranty of any kind. Users are responsible for maintaining backups of their vault files and protecting their master passwords. The developers assume no liability for data loss or security incidents.

## Additional Documentation

- [SECURITY.md](SECURITY.md): security model, threat model and data safety
- [CHANGELOG.md](CHANGELOG.md): release history
- [Vault file format](docs/vault-format.md): technical specification of vaults and `.faraday` archives
- [Credits](docs/credits.md): third-party icons, fonts and wordlist
- [All documentation](docs/README.md)

## Support

For bug reports, feature requests, security issues, or contributions, please use the project's issue tracker or submit a pull request. Security vulnerabilities should be reported privately.

---

**Note**: Your vault is encrypted with AES-256-GCM and Argon2id. If you lose your master password, the data is cryptographically unrecoverable: there is no backdoor by design. Maintain secure backups and safeguard your master password.
