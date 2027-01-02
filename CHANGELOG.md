# Changelog

All entries are newest-first. Project Faraday is developed and maintained by Crisp Tech (MIT licensed).

## Version 4.6.1 - January 2, 2027

One fix. Vaults keep the same format (version 1), and 4.6.0 opens them too.

- Opening Settings could, rarely, close Faraday without a message. Faraday's own crash report caused it, when Windows reported a harmless error while checking for Windows Hello. It now looks only at the part of the program that had the error.

## Version 4.6.0 - January 1, 2027

Faraday finds a two-factor QR code on the screen by itself. Vaults keep the same format (version 1), and 4.5.0 opens them too.

- **Find on screen (Windows)**: press the QR button next to a two-factor secret and choose Find on screen. Faraday looks at all monitors, also behind its own window, and fills in the code. Before, you had to take a screenshot, and the Snipping Tool kept a copy of it with the secret inside.
- It looks only when you choose it, once. The picture stays in memory and is never saved. Other QR codes on the screen are ignored.
- On Windows older than version 2004, Faraday turns see-through for a moment while it looks.

## Version 4.5.0 - December 31, 2026

Two-factor codes from a picture of the QR code. Vaults keep the same format (version 1), and 4.4.0 opens them too.

- **QR codes**: the QR button next to a two-factor secret reads a picture you paste or open. On Windows, press Win+Shift+S, draw a box around the code, then press Ctrl+V in the field. An empty name and username are filled in, and the live code shows before you save, because sites ask for it right away. Before, you had to find and type the secret.
- **Google Authenticator**: Import and export reads the QR codes of its export, several pictures at once, and says so if one is missing. The preview names every code. Codes that are already in the vault, also inside a login, are skipped. If a login has the same site and username, you can choose to put the code into it. Otherwise your logins stay as they are. It was checked with published example exports, not yet with every version of the app.
- All of it happens on this PC, without the network. A pasted picture is taken off the clipboard afterwards, and Faraday offers to securely delete imported picture files. SECURITY.md lists the copies it cannot reach, such as saved screenshots.
- A two-factor item without backup codes shows its note in the list, for example the account, where it said "0 backup codes".
- Vault health now tells accounts at the same site apart: a separate two-factor item for one of them no longer hides that the other has none.
- Choosing a file that is no export now gives a clear message.
- One new library, zxing-cpp, reads the QR codes.

## Version 4.4.0 - December 31, 2026

Select several items at once. Vaults keep the same format (version 1), and 4.3.0 opens them too.

- **Several items at once**: hold Ctrl or Shift, or press Ctrl+A in a list. Then add or remove tags, change favourites, or move them all to the trash. The action PIN is asked once, and nothing changes if the save fails.
- It is a single save. Tagging 50 items one by one took 50 saves and pushed out all 4 earlier snapshots in a test. Now it takes 1 and keeps all 4.
- **Right-click menu**: right-click an item, or press the menu key, to copy, edit, favourite or delete it. With several selected it offers what can be done with all of them.
- **Trash**: items deleted together are shown together, with one button to restore them all.
- **Fixed**: an open item called its password "Very strong" even when it was reused or leaked. It now says "Reused" or "Leaked", as the list does.
- **Fixed**: a login imported without a username or password could not be edited. A login now needs a username, a password or a two-factor secret, not all of them. A new login without a password asks once before it is saved.
- **Fixed**: in a small window, page titles and item names were cut although there was room for them.
- Copying a field an item does not have now says so, where nothing happened before.
- The password generator has dice as its icon. The rule for a new master password (at least 8 characters) is shown before you type.
- **Fixed**: a damaged or hostile vault or `.faraday` file could ask for any amount of memory or time before its password was checked. Faraday now refuses anything above 2 GB or 60 passes. Its own strongest setting uses 512 MB and 15.
- **Backups**: if an interrupted password change left unused encrypted files behind, the Backups page shows them and offers to remove them. Files that the vault or a snapshot still needs are never offered.
- **Fixed (documentation)**: the vault file format page left out one step of the key derivation (HKDF-SHA-256), so a program written from it could not open a vault. It also named the wrong authentication tag. The page now has every step and a short Python example.

## Version 4.3.0 - December 26, 2026

A backup reminder, merging duplicates, and a secure screen for the master password. Vaults keep the same format (version 1).

- **Backup reminder**: Home reminds you when the last full backup Faraday knows of is over 30 days old and the vault has changed since. "Later" keeps it quiet for a week, and Settings can make it 90 days or never. The Backups page shows the date, and says so when a copy lands on the same drive as the vault.
- **Merge duplicates**: Vault health lists logins saved more than once for the same site and username. Compare them side by side and pick the one to keep. It takes over what only the others have, a different password goes into its password history, and the others go to the trash unchanged. Two different two-factor secrets stop the merge, because one login can hold only one.
- **Secure screen for the master password (Windows, off by default)**: turn it on in Settings, Security. Faraday then switches to a screen of its own when it asks for the master password. In a test, a key recorder without administrator rights got 19 of 19 letters in a normal window and 0 of 19 there. It does not stop programs with administrator rights. SECURITY.md lists the limits, and the README says how to get back if the screen ever stays empty.

## Version 4.2.1 - December 25, 2026

Imports from browsers and other password managers no longer lose anything without saying so. Vaults keep the same format (version 1).

**If you imported from one of these programs before**, some details may be missing in your vault. If you still have the export, import it again: an item that lacked notes, a name or a two-factor secret is added again, complete, next to the old one. An item that only lacks its folder, tags or favourite mark counts as already there and is skipped.

- **Fixed**: `.csv` exports from Chrome, Edge, Firefox, 1Password, LastPass, Dashlane, Proton Pass and Apple Passwords were read as if they came from KeePass, and what did not fit was dropped. Lost were notes (Chrome, Edge, LastPass, Dashlane, Proton Pass), two-factor secrets (1Password, Dashlane, Apple Passwords), names (Chrome, Edge, LastPass, Proton Pass) and the text of LastPass secure notes. These programs are now supported by name.
- **Fixed**: Bitwarden imports dropped folders, favourites, further addresses and earlier passwords. KeePass 2 `.xml` imports dropped custom fields, tags, folders, expiry dates, earlier passwords and KeePass's own two-factor secrets.
- Folders become tags. A value Faraday has no field for goes into the item's notes.
- The import preview says how many items bring notes, two-factor codes, tags and favourites, and names what cannot be imported, such as passkeys and attached files.
- Faraday no longer offers to delete the export file while something is only in there. The question also no longer promises that a deleted file cannot be recovered, which nobody can promise on an SSD.
- Checked with a made-up export per program with a different word in every column: 10 of 10 arrive complete. In 4.2.0 it was 0 of 10.

## Version 4.2.0 - December 24, 2026

Quick access can type a login into another app instead of copying it. Vaults keep the same format (version 1), and nothing changes until you turn it on.

- **Auto-type (Windows, off by default)**: turn it on in Settings, Quick access. Then press Tab in quick access to switch from copying to typing. Enter types the password, Alt+Enter the username, Ctrl+Enter the two-factor code, and Shift+Enter the username, Tab and the password.
- It names the program and window it types into before you press Enter, asks for the action PIN as copying does, and never presses Enter for you.
- It stops if another window comes to the front, a key is held down or the vault locks. It does not type into Faraday itself, into programs that run as administrator, or text with several lines.
- Typing keeps a secret off the clipboard, but a keylogger can record it like your own typing. SECURITY.md lists the limits.
- Tested by typing 100 random strings with symbols, accents and emoji into another program's window: 100 of 100 arrived exactly right. A sign-in page in Edge was filled in correctly too.
- After unlocking or creating a vault, the keyboard starts on Home. Before, it could start on Trash or nowhere, and adding an item could lose it.
- Tab goes through the sidebar from top to bottom. Before, Trash, Tools and Settings came before Home.

## Version 4.1.1 - December 24, 2026

A maintenance release: the vault's snapshots and documents are as private as the vault, and the encryption libraries are up to date. Vaults keep the same format (version 1), and 4.1.0 opens them too.

- `faraday --help` and the README now say what each command does. `--vault` explains where a bare name is looked for, `--vaultlist` names the folder it lists, `unlock` says it only checks the password, `delete-vault` says what it asks and what it leaves in place, and the README has a working example of a vault in another folder. Contributed by [@dongheun89](https://github.com/dongheun89) in [#7](https://github.com/crisptech/project-faraday/pull/7).
- Snapshots and document files are now closed to other accounts on the PC, like the vault itself. Before, they kept whatever access their folder gives, and with Faraday run from source the vault did too.
- Vault health and `faraday health` say when other accounts can open the vault's files. Vault health has a button that closes them.
- A mistyped master password is wiped from memory too, not only the right one.
- Updated the encryption libraries. `cryptography` goes from 42 to 51, past several published security problems in it. Vaults go back and forth between 4.1.0 and this version unchanged.
- SECURITY.md says how to report a security problem privately, and is plainer about what overwriting deleted files and guessing passwords come down to.
- Fixed: `dependencies.bat` always said `argon2` was not installed.
- Fixed: the dialog for changing the master password could squash its text on a small screen with large text and Windows Hello on.

## Version 4.1.0 - December 23, 2026

A security release: change your master password, print an emergency sheet, check for leaked passwords offline, and make Faraday's memory harder to read for other programs. Vaults keep the same format (version 1), and 4.0 opens them too.

### New
- Change your master password in Settings > Security, or with `faraday change-password`. It also works for vaults that hold documents: every document is encrypted again and read back before the vault switches over in a single step. If the PC loses power halfway, either the old password or the new one works, with everything in place.
- When you change it, you choose what happens to earlier snapshots. Keep them (restoring one asks for the password it was made with) or remove them, for when someone may know the old password.
- Emergency sheet (Tools > Backups): a one-page PDF to print that says where your vault is and how to open it, with empty lines to write the master password on by hand. Faraday never puts the password or any item in the file.
- Check for leaked passwords (Tools > Vault health, or `faraday health --breach-file`). It compares your passwords with a list from Have I Been Pwned that you download yourself, about 92 GB. Nothing is sent anywhere, and the result is forgotten when the vault locks.

### Safer while it runs
- On Windows, ordinary programs can no longer open `Faraday.exe` or `faraday-cli.exe` to read their memory. SECURITY.md lists what this does not stop.
- The master password is wiped from memory as soon as the vault is open. In our test, the copies another program could find in an open Faraday went from 1 to 0.
- Locking now overwrites the vault's key itself. Before, it overwrote a copy.
- If Faraday crashes, the report Windows makes leaves out the memory that holds your vault.

### Changed
- `faraday upgrade-vault` works for vaults with documents, and no longer lowers a "high" or "maximum" vault to "standard" unless you ask for that level.
- Document files are now written the same crash-safe way as the vault.

### Fixed
- Dialogs no longer squash or cut off their text on small screens or when an error message appears.
- SECURITY.md no longer claims support for XChaCha20. Faraday has always used AES-256-GCM; the other code was never used and is gone.

## Version 4.0.1 - December 23, 2026

Fixes ways the window could come back from the notification area looking normal but ignoring every click. Vaults and settings are unchanged.

### Fixed
- When a prompt is waiting for an answer, opening Faraday from the notification area, or clicking the blocked window, now brings that prompt forward. Before, the main window came forward and the prompt could stay out of sight.
- A prompt that ended up hidden or outside the screen is shown on the window again.
- Pressing the quick access shortcut while it asks for your PIN keeps the prompt in front. It used to close quick access and leave the prompt behind, which blocked the main window.
- If Windows still blocks the window when no prompt is open, Faraday unblocks it.
- A maximised window is still maximised after a trip to the notification area, or when you start Faraday a second time.

### New
- A small diagnostic log, `faraday.log`, helps find out why the app misbehaved (About > Open log folder). It holds no vault names, paths, item titles or secrets.

## Version 4.0.0 - December 23, 2026

A new look, a faster way to reach your passwords, and the everyday features 3.0 was missing. Vaults keep the same format (version 1), so 3.0.0 vaults open as they are.

### New look
- Two new flagship themes, Copper dark and Copper light, with a new icon and the IBM Plex typeface. All 13 earlier themes are still there and work with the new layout.
- One window with its own title bar: vault switcher, search, generator and lock are always in reach. Windows Snap Layouts, resizing and maximising work as usual.
- A shorter sidebar: Home, Favourites, All items, the item types you use, your tags, Trash, Tools and Settings.
- Home replaces Overview: favourites, recent changes and a short health summary. The offer to set an action PIN waits there instead of popping up after the first unlock.
- Lists show a coloured tile, star and badges (2FA, weak, reused) for each item, with copy buttons under the mouse, and sort by name, last change or date added.
- The search palette (Ctrl+K) matches. Shift+Enter still copies the main secret; Ctrl+Enter now copies the two-factor code and Alt+Enter the username.
- Every page fits the smallest window (900 px wide) at every text size: the item list narrows, item details stack, cards and theme previews wrap, and long addresses and passwords break instead of running off the side.

### Quick access (Windows)
- Press Alt+Shift+Space in any app to search your vault. Enter copies the password, Ctrl+Enter the two-factor code, Alt+Enter the username, the same keys as in the search palette. It only copies; it never types into other windows. Change the shortcut or turn it off in Settings.
- New setting: keep Faraday running in the notification area when the window is closed. The vault still locks.

### Organise
- Favourites, tags and custom fields (plain or secret) on every item type.
- Two-factor codes on logins, next to the password. Separate two-factor items still work.
- Trash: deleted items stay for 30 days (configurable) and can be restored.
- Password history: the last 10 passwords of a login, with dates.

### Easier to use
- Ctrl+C in a list copies the item's password or other main secret, with the same PIN check as the copy button.
- Closing an editor with unsaved changes asks before dropping them, and a failed save scrolls to the first problem.
- "Save anyway" covers only the warnings you were shown. Change a field and it is checked again.
- After you delete an item, the next one is selected. A filter that finds nothing says so and offers to clear it.
- "Change" and "Add code" in Vault health open the editor right there, so you stay on the list of things to fix. Reused passwords name the item they are shared with.
- Keyboard focus is visible on every control, every control has a name for screen readers, and input outlines meet 3:1 contrast in every theme.
- Password strength uses the same words everywhere: under 50 bits is Weak, in the generator, item details, health and threat model.

### Security
- Unlock with Windows Hello (off by default, set per vault). The master password is asked for again every 14 days (configurable), after 3 failed checks, and when the vault's key changes. SECURITY.md explains what it stores.
- Vault health runs offline and finds weak, common, reused and old passwords, expired and expiring cards, and logins without a two-factor code.
- "Hide Faraday from screenshots" now also covers dialogs and quick access.

### Command line
- `faraday add <type>` and `faraday edit` work with every item type, and there are new commands `rm`, `restore-item`, `totp` and `health`. `list`, `get`, `totp` and `health` can print JSON. `--password-stdin` is for scripts.
- `faraday add --type TYPE --field name=value` adds an item of any type with the same flags for every type, next to `faraday add <type>`. Secrets are never taken as arguments: they are asked for at hidden prompts, or read as UTF-8 from standard input with `--secret-from-stdin`, and lines left over are refused. `--type document --file PATH` encrypts a file. The README lists the field names and the order secrets are read in. Contributed by [@dongheun89](https://github.com/dongheun89) in [#6](https://github.com/crisptech/project-faraday/pull/6).
- A wrong type, field or file is refused before the master password is asked for.
- `faraday get` and `faraday list` cover the fields of every item type, not only crypto and logins, and `get` indents the later lines of a long value under its label. Contributed by [@dongheun89](https://github.com/dongheun89) in [#5](https://github.com/crisptech/project-faraday/pull/5).
- Changed: `faraday get` hides secrets. Use `--show` to print them or `--field password` for one value. `faraday list` prints one line per item.
- The command line now follows the trash and backup settings of the app.

### Install
- `Faraday-<version>-Setup.exe` installs for your user without admin rights and upgrades 3.0.0 in place. There is also a portable zip that keeps its settings next to the exe. Both include `faraday-cli.exe`. They replace `install.ps1` and `uninstall.ps1`.

### Speed
Measured against 3.0.0 on the same PC with a 1,000 item vault (13 alternating runs, median, drawn off screen, minimal key derivation): unlock to usable window 34% faster (213 to 140 ms), opening a list 11% faster (51 to 45 ms). Starting takes the same time (670 and 679 ms). Showing the next item takes 17.3 ms instead of 16.3 ms, filtering 6.9 ms instead of 6.5 ms, and memory use is 3.5 MB higher (85 MB).

### Fixed
- Faraday no longer crashes while closing after you copied a username or other text that is not secret.
- Closed editors and password prompts are removed from memory. They used to stay, with whatever was typed into them, until Faraday was closed.
- Editing an item no longer removes spaces at the start or end of its password.
- Changing an unrelated setting no longer redraws the whole app (about 190 ms each time).
- Starting Faraday a second time brings the open window forward without loading everything first.

### If you also use 3.0.0 on the same vault
- It keeps all the new data, but does not know what it means: items in the trash appear as normal items, deleting there is permanent, and password changes there add no history.

### Project
- Faraday is now published under the Crisp Tech name (was Pure Tech): copyright, About and unlock screens, the Start Menu shortcut and links to the repository at github.com/crisptech/project-faraday. Settings, vaults and pinned shortcuts are unaffected.
- README: the opening now states what Faraday does not protect against (malware, keyloggers, reading memory while the vault is open), and "enterprise-grade" and "provably strong" are gone.

## Version 3.0.0 - October 29, 2026

The first public 3.0 release: a new desktop app on a hardened vault core. It replaces the July 2026 Tkinter redesign described further down, which was never published.

### New desktop app (PySide6)
- `faraday gui` now opens a new Qt desktop app. The old Tkinter GUI has been removed.
- Live two-factor codes: two-factor items with an authenticator secret (base32 or `otpauth://`) show the current code with a countdown.
- Import from Bitwarden (.json, .csv), KeePass 2 (.xml, .csv), KeePassXC (.csv), another Faraday vault, or a `.faraday` archive, with preview, duplicate detection and an offer to securely delete the plain-text export afterwards.
- Encrypted export: one password-protected `.faraday` archive holding every item and document. There is no plain-text export.
- Logins gain optional Website and Notes fields (only written when set, so existing entries are unchanged on disk).
- Windows app: `packaging\build.ps1` builds a standalone `Faraday.exe`; `packaging\install.ps1` installs it per user with a Start Menu shortcut.
- One list and detail view for every entry type, plus **All items**. Every field can be copied, and every secret can be revealed (it masks itself again after a configurable delay).
- Forms are built from a single field schema (`faraday/models/schema.py`), with inline validation and warnings. Edits keep the entry's id, created time and any fields this version does not know about.
- Command palette (Ctrl+K) searches items and commands. Shift+Enter copies an item's main secret.
- A standalone password and passphrase generator (8 to 128 characters, or 3 to 12 words from the EFF large wordlist) that also works while the vault is locked.
- New Overview dashboard with vault health checks: weak and reused passwords, expiring cards, and snapshot age.
- Themes: all 11 classic themes are back as full themes (Classic dark and light, Twilight, Graphite, Poly, Forest, New Vegas, Spiral, Sunset, High contrast, Paper), plus Faraday dark and light and Match Windows, chosen from a visual gallery in Settings or the command palette. Your 3.0 theme and text size carry over automatically.
- New Settings page: auto-lock delay, clipboard clear delay, reveal delay, action PIN, theme, accent colour, text size, tray, lock on minimize, lock when Windows locks, and hiding the window from screen capture.
- New pages: Backups (restore snapshots, export a verified full backup), Access log and Threat model.
- Auto-lock now clears the screen. Locking closes dialogs, destroys every page, and clears the clipboard if it still holds a copied secret.
- Copied secrets are kept out of Windows clipboard history and cloud clipboard.
- One consistent PIN policy for every sensitive action. After 5 wrong PINs only the master password is accepted until the next unlock.
- Key derivation and disk writes run in the background, so the window never freezes.
- Single instance: launching Faraday again brings the open window to the front.

### Vault safety (core)
- Saves are crash-safe: temp file, fsync, then an atomic replace, with retries when antivirus briefly holds the file.
- Every save first keeps an encrypted snapshot of the previous version in `<vault>.backups/` (the 10 newest, plus one per day for 14 days).
- Saves use the salt and key settings captured at unlock. A vault file changed by another program is no longer silently overwritten.
- A lock file stops two Faraday windows, or a window and the CLI, from writing the same vault at once.
- A failed save rolls the in-memory changes back. Deleting a document wipes its file only after the vault has saved.
- Unknown fields and entry types written by newer versions are preserved instead of dropped.
- `upgrade-vault` re-keys safely and refuses when document attachments exist (previously it made them unreadable).
- New CLI commands: `backup`, `list-backups`, `restore`, and `generate --words`. `delete-vault --secure` now asks you to type the file name.
- The default vault folder is now `Documents\Faraday` instead of `vaults` in the launch folder. A bare `--vault name.vault` on the command line means a file there.
- Recent vaults, settings, PIN and access log all live in `%LOCALAPPDATA%\FaradayVault`. The old recent-vaults file is imported once.
- The file format is unchanged (version 1). Vaults stay fully compatible with 3.0 in both directions.
- New automated test suite (`python -m pytest`), including compatibility checks against a vault written by 3.0.

## 3.0 development: Tkinter redesign - July 11, 2026 (superseded, not released)

This release is a **presentation-only GUI redesign**. There are no changes to
vault cryptography, the data model, the password generator, or the CLI. The
backend (`faraday/vault/`, `faraday/models/`, `faraday/generator/`,
`faraday/cli.py`) is untouched.

### Bug fixes
- Fixed a critical lockup on the locked screen: clicking a recent vault (or
  opening a vault via the file picker) froze the entire application because the
  master-password dialog never appeared.
  - **Root cause:** in `faraday/gui/widgets/dialogs.py`, `Dialog.__init__`
    called `transient()` and then `overrideredirect(True)`. On Windows, Tk
    rebuilds the wrapper HWND as an unowned `WS_CHILD` child-of-desktop, so the
    modal password dialog was created with no owner, could not be activated,
    never received focus, and sank behind the main window while holding a modal
    grab; every click was swallowed. Diagnostics showed window style
    `0x56000008` (`WS_CHILD`), owner `0x0`, z-order far behind the main window,
    and CPU at ~0.5% (the app was deaf, not hung). The access log recorded 17
    sessions with 20 `unlock_cancelled` and 0 `unlock_succeeded`.
  - **Fix:** skip `transient()` on Windows and instead (re)establish a real
    `GWLP_HWNDPARENT` owner link after `overrideredirect(True)`, re-asserted in
    `__init__`, `fit()`, and `show()`; moved `grab_set()` to the end of
    construction (wrapped so a half-built dialog can never leak a grab); clamped
    `_center_over` to the work area (a minimized parent previously spawned an
    off-screen dialog; the same freeze); wrapped `_prompt_password` in
    `try/finally`; fixed the `native_dialog` topmost-restore; and re-applied the
    taskbar style after `overrideredirect` toggles.
  - Added `scripts/check_dialog_stacking.py`, a Win32 z-order +
    `WindowFromPoint` regression guard, because Tk-level checks
    (`winfo_viewable`) could not detect this class of bug.

### Design system
- Introduced a new calm, minimalist token system built on top of the existing
  merged theme palette:
  - **Spacing scale:** a consistent 4 / 8 / 12 / 16 / 20 / 24 px grid used
    throughout the interface.
  - **Radii:** `sm = 6`, `md = 10`, `lg = 14` px for surfaces, cards, and
    inputs.
  - **Typography roles:** a system font stack (`Segoe UI` / `.SF NS Text` /
    `Cantarell`/`DejaVu Sans`) with named roles; `display` (20 bold),
    `title` (15 semibold), `body` (13), `caption` (11 muted), and `mono` for
    secrets; all hooked into the existing `font_scale` (90–130).
  - **Semantic tokens** derived from the merged palette (`surface`, `hover`,
    `on_accent`, etc.) provide a single source of truth for every widget.

### App shell
- Replaced the old `ttk.Notebook` tab strip with a new layout:
  - **Collapsible left sidebar** navigation (icon + label items, collapses to
    icons) with active-state accent and a branded header.
  - **Topbar** with a `SearchBar` (filters the active section), section title,
    vault name, lock control, and a theme quick-control button.
  - **Centered Unlock screen** (replaces the old modal password dialog) with a
    recent-vaults list and Open/New Vault actions.
  - **Scrollable content area** plus a **status bar** showing the active vault.

### Shared component library (`faraday/gui/widgets/`)
- **Surfaces**: `RoundedSurface` (recolorable canvas-backed rounded card),
  `Panel`.
- **Inputs**: `SearchBar`, `PrimaryButton`, `GhostButton`, `DangerButton`,
  `IconButton`, `LabeledEntry`, `SecretField` (reveal toggle + copy), and
  `LabeledText`.
- **Feedback**: `EmptyState`, inline `Toast`/status, and `ConfirmDialog`.
- **Lists**: `CardList`, `EntryCard` (title/subtitle/meta with
  copy/edit/delete actions), and `SectionHeader` (title + item count + "Add").
- **Themed dialogs**: `Dialog` base, `UnlockScreen`, `ThemedPasswordDialog`
  (reveal + generate), `AboutDialog`, and the restyled `ThemeSettingsDialog`.
- All widgets read tokens from the design system and recolor live via
  `apply_theme`, registered through the themed-widget registry.

### Section reskin
- Every section was rebuilt on the shared components while preserving all
  `VaultManager` read/write logic: credentials, crypto, secure notes, cards,
  identities, emergency contacts, 2FA, API keys, Wi-Fi, documents, and the
  threat model. Each view exposes a `filter(query)` method wired to the topbar
  search.

### Theme system preserved
- All 11 presets, per-color overrides, and the live font-scale control continue
  to apply across the new interface. The `ui_theme` public API is unchanged and
  the themed-widget registry keeps custom/canvas surfaces live-updating on
  preset and override changes.

### Follow-up UI fixes
A presentation-only fix pass applied after the 3.0.0 release. **No version
change** (product remains 3.0.0) and **no cryptography or behavior changes**:
`VaultManager`, models, generator, and CLI are untouched.
- Fixed invisible/unreadable labels (black-on-dark text) in dialogs and inputs
  by theming `tk` widget backgrounds to the active palette.
- `RoundedSurface` now sizes to its content so cards are correctly visible.
- `CardList` inner-frame width now syncs to the scroll region, with a corrected
  scroll-region calculation and a localized mousewheel binding.
- Sidebar width and collapse state are now honored on layout.
- Restored the configurable password generator: new `PasswordGeneratorDialog`
  (length 8–64, uppercase/lowercase/digits/symbols, exclude-similar, exclude
  field, live preview, copy/use) wired into the Credentials section (and Wi-Fi
  section) so users can generate and insert passwords.
- Compacted the unlock/password dialog (`ThemedPasswordDialog` ~380×190) with
  proportionally sized buttons; added a `show_generate` flag so the generator
  appears only when creating a NEW vault, not when unlocking an existing one.
- Content area now fills the entire window (both width and height); sections
  standardized to an 8px spacing grid with consistent margins.
- Reworked the sidebar/content boundary: removed the hard gap and added a subtle
  1px themed separator; sidebar given a distinct elevated surface.
- Removed the out-of-place native top menu bar (File/Security/Theme/Help) and
  relocated those actions into a Topbar "More" menu (IconButton + themed popup),
  matching the minimalist design.
- Fixed unthemed gray widgets in the Threat Model panel and standardized section
  spacing/padding.

## Version 2.0.0 - April 23, 2026
- UI and theming overhaul
  - Replaced the native Windows menubar with an in-window themed strip (File, Security, Theme, Help) so it follows the selected theme.
  - Added theme settings, quick presets, and persistent local theme save/load via `%LOCALAPPDATA%\FaradayVault\gui_theme.json`.
  - **User impact:** consistent theming across navigation and dialogs, including on Windows.

- Security actions and access guard improvements
  - Added optional Action PIN workflow from the Security menu (set up / change / disable).
  - Added guard checks for sensitive actions (copy, reveal, delete, export-style flows) across sections.
  - Improved protected dialogs for long secret content with better scrolling/readability.
  - **User impact:** sensitive actions can require an extra unlock step without changing master-password flow.

- Vault operations, safety, and reliability updates
  - Added `Backup Vault` flow from the File menu.
  - Updated open-vault prompt to remove generator access in that path (`show_generate_password=False`).
  - Fixed auto-lock worker crash (`RuntimeError: cannot join current thread`) by preventing self-join in the lock path.
  - Added offline structure audit script (`scripts/audit_vault_structure.py`) for envelope/header sanity checks.
  - **User impact:** safer backup/lock flow, cleaner open-vault UX, and improved auto-lock stability.

- Data model and section capability expansion
  - Identity: added optional SSN support, made email validation conditional when email is present, and guarded SSN copy behavior.
  - Documents: added category support in model/UI (including ID/Driver License-style categories).
  - Two-factor: improved scrollable presentation and safer reveal/copy UX for codes.
  - Completed guard wiring across credentials, secure notes, and Wi-Fi sensitive actions.
  - **User impact:** broader real-world record support with stronger consistency on protected actions.

- Threat model and educational analysis panel
  - Added a dedicated `Threat model` tab with honest scope/disclaimers, vault KDF metadata, local Argon2 timing benchmarks, and clearer quantum wording.
  - Added metadata-only credential/Wi-Fi analysis cards (length + naive entropy context; no plaintext password display).
  - Updated scenario table with clearer labels, 200/300-bit rows, improved resizing/scrolling, unified duration wording, and hundredths precision.
  - **User impact:** clearer security context and strength guidance without exposing stored secrets.
