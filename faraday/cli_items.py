"""
Item commands for the command line, built from the same schema as the app:
add, edit, list, get, rm, restore-item, totp and health.

Secrets are never taken from arguments, which end up in shell history. They
are asked for, or read from standard input with ``--password-stdin``: the
master password on the first line, then one line per secret in the order the
item type lists them (the text of a secure note is everything that is left).

``add`` has two forms: ``add TYPE`` with a flag for each field, and
``add --type TYPE --field NAME=VALUE``, which asks for every secret of the type
and can read them alone from standard input with ``--secret-from-stdin``.
"""

import argparse
import getpass
import json
import os
import sys
from typing import Any, Dict, List, Optional

from . import breach, health, totp
from .generator.password import PasswordGenerator
from .models import schema
from .models.entry import BaseEntry
from .models.schema import (
    CHOICE, LINES, REGISTRY, SECRET_MULTILINE, TYPE_IDS, FieldSpec, TypeSpec, entry_subtitle, entry_title, is_secret,
    spec_for, to_text,
)
from .vault.security import exposed_to

HIDDEN = "(hidden)"
SEVERAL_LINES = (SECRET_MULTILINE, LINES)  # a secure note's content, a type's backup codes


class CliError(Exception):
    """A problem with what was asked; the message is shown as it is."""


# ------------------------------------------------------------------ input

class Stdin:
    """Standard input as UTF-8 lines, for ``--password-stdin``."""

    active = False

    @classmethod
    def line(cls, what: str) -> str:
        raw = sys.stdin.buffer.readline()
        if not raw:
            raise CliError(f"Standard input ended before the {what}")
        return cls._text(raw).rstrip("\r\n")

    @classmethod
    def rest(cls) -> str:
        return cls._text(sys.stdin.buffer.read()).rstrip("\r\n")

    @classmethod
    def rest_lines(cls) -> List[str]:
        lines = cls._text(sys.stdin.buffer.read()).replace("\r\n", "\n").split("\n")
        return lines[:-1] if lines[-1] == "" else lines  # the newline that ends the last line

    @staticmethod
    def _text(raw: bytes) -> str:
        try:
            return raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise CliError("Standard input must be UTF-8 text")


def _ask(f: FieldSpec, generate: bool) -> str:
    if generate and f.generator:
        return PasswordGenerator(length=20).generate()
    if f.kind in SEVERAL_LINES:
        if Stdin.active:
            return Stdin.rest()
        print(f"{f.label}: type the text, then a line with only a full stop.", file=sys.stderr)
        lines: List[str] = []
        while True:
            line = getpass.getpass("")
            if line == ".":
                return "\n".join(lines)
            lines.append(line)
    if Stdin.active:
        return Stdin.line(f.label.lower())
    return getpass.getpass(f"{f.label}: ")


# ------------------------------------------------------------------ finding and showing items

def _all(manager) -> List[BaseEntry]:
    return manager.list_entries() + manager.list_trash()


def find(manager, wanted: str) -> BaseEntry:
    """An item by id, by the start of its id (4 characters or more), or by its exact name."""
    entries = [e for e in _all(manager) if spec_for(e)]
    text = wanted.strip().lower()
    matches = ([e for e in entries if e.entry_id.lower() == text]
               or [e for e in entries if len(text) >= 4 and e.entry_id.lower().startswith(text)]
               or [e for e in entries if entry_title(e).lower() == text])
    if not matches:
        if any(e.entry_id.lower() == text for e in _all(manager)):
            raise CliError("This version cannot show or change an item it does not understand. It is kept as it is.")
        raise CliError(f"Entry not found: {wanted}")
    if len(matches) > 1:
        raise CliError(f"More than one item matches {wanted}. Use the id:\n" + "\n".join(
            f"  {e.entry_id}  {entry_title(e)}  {entry_subtitle(e)}".rstrip() for e in matches))
    return matches[0]


def _stamp(value) -> Optional[str]:
    return value.isoformat() if hasattr(value, "isoformat") else (value or None)


def _summary(entry: BaseEntry) -> Dict[str, Any]:
    return {
        "id": entry.entry_id, "type": entry.get_entry_type(), "title": entry_title(entry),
        "subtitle": entry_subtitle(entry), "favorite": bool(entry.favorite), "tags": list(entry.tags or []),
        "created": _stamp(entry.created), "modified": _stamp(entry.modified), "deleted_at": _stamp(entry.deleted_at),
    }


def _json(value) -> int:
    print(json.dumps(value, indent=2))  # ASCII only, so it survives any console code page
    return 0


def _keys(spec: TypeSpec) -> str:
    return ", ".join(f.key for f in spec.visible_fields)


# ------------------------------------------------------------------ add --type TYPE --field NAME=VALUE

def check_add(args) -> None:
    """Refuse a wrong type, field or file of ``add`` before the master password is asked for."""
    by_field = args.type is not None or args.field or args.source or args.secret_from_stdin
    if args.type_id:
        if by_field:
            raise CliError(f"Use either 'add {args.type_id}' or 'add --type {args.type_id}', not both")
        if args.type_id == "document":
            _check_file(args.file)
        return
    if args.type is None:
        raise CliError(f"Say what to add: 'add TYPE' or 'add --type TYPE'. The types are: {', '.join(TYPE_IDS)}")
    spec = REGISTRY.get(args.type)
    if spec is None:
        raise CliError(f"No entry type called '{args.type}'. The types are: {', '.join(TYPE_IDS)}")
    args.values = _field_values(spec, args.field)
    if spec.type_id == "document":
        if not args.source:
            raise CliError(f"{spec.label} entries need --file PATH: the file is encrypted into the vault.")
        _check_file(args.source)
    elif args.source:
        raise CliError(f"--file is only for documents; {spec.plural.lower()} are made from fields.")


def _check_file(path: str) -> None:
    if not os.path.isfile(path):
        raise CliError(f"No such file: {path}")
    size = os.path.getsize(path)
    if size > schema.MAX_DOCUMENT_BYTES:
        raise CliError(f"That file is {size:,} bytes; the largest document this vault holds is "
                       f"{schema.MAX_DOCUMENT_BYTES:,}.")


def _field_values(spec: TypeSpec, pairs) -> Dict[str, Any]:
    """The NAME=VALUE arguments, refusing names the type does not have, secrets, and a name given twice."""
    values: Dict[str, Any] = {}
    for pair in pairs or ():
        key, equals, value = pair.partition("=")
        key = key.strip()
        if not equals or not key:
            raise CliError(f"--field takes name=value, not '{pair}'")
        try:
            f = spec.field(key)
        except KeyError:
            names = ", ".join(f.key for f in spec.editable_fields if not is_secret(spec.type_id, f))
            raise CliError(f"{spec.label} has no field called '{key}'. Its fields are: {names}") from None
        if not f.editable:
            raise CliError(f"'{key}' is filled in by the vault and can't be set")
        if is_secret(spec.type_id, f):
            raise CliError(f"'{key}' is a secret: it is asked for at the prompt, or sent with "
                           f"--secret-from-stdin, and never put on the command line")
        if key in values:
            raise CliError(f"--field {key} is given twice")
        _check_choice(f, value)
        values[key] = value
    return values


def _check_choice(f: FieldSpec, value: str) -> None:
    if f.choices and value and value not in f.choices:
        raise CliError(f"{f.label} must be one of: {', '.join(f.choices)}")


def _add_by_fields(manager, args) -> int:
    spec, values = REGISTRY[args.type], args.values
    if spec.type_id == "document":
        entry = manager.add_document(args.source, category=values.get("category") or "General",
                                     site_note=values.get("site_note", ""))
    else:
        _ask_secrets(spec, values, args.secret_from_stdin)
        try:
            entry = spec.build(values)
        except ValueError as problem:
            raise CliError(str(problem)) from None
        _warn(spec, values)
        manager.add_entry(entry)
    print(f"{spec.label} added to vault '{os.path.basename(manager.vault_path)}': {entry.entry_id}")
    return 0


def _ask_secrets(spec: TypeSpec, values: Dict[str, Any], from_stdin: bool) -> None:
    """Fill every secret field in the type's order, at hidden prompts or from standard input."""
    fields = [f for f in spec.editable_fields if is_secret(spec.type_id, f)]
    if any(f.kind in SEVERAL_LINES for f in fields[:-1]):
        raise RuntimeError(f"{spec.type_id}: a secret with several lines must be the type's last secret")
    if not fields:
        return
    if from_stdin and not Stdin.active and sys.stdin.isatty():
        # typed at a terminal, the secret would show as it is typed
        print("Standard input is a terminal, so the secrets are asked for at hidden prompts.", file=sys.stderr)
        from_stdin = False
    if from_stdin or Stdin.active:
        _read_secrets(spec, fields, values, Stdin.rest_lines())
        return
    for f in fields:
        if f.kind in SEVERAL_LINES:
            prompt = f"{f.label} (one line at a time, an empty line to finish): "
            values[f.key] = "\n".join(iter(lambda: getpass.getpass(prompt), ""))
        else:
            values[f.key] = getpass.getpass(f"{f.label}: ")


def _read_secrets(spec: TypeSpec, fields: List[FieldSpec], values: Dict[str, Any], lines: List[str]) -> None:
    """One line for each one-line secret; one with several lines takes the rest. Input may end before an
    optional secret, but never before a required one, and lines left over are refused, not dropped."""
    order = ", then ".join(
        f"{f.label} ({'the rest of the input' if f.kind in SEVERAL_LINES else 'one line'})" for f in fields)
    for f in fields:
        if f.kind in SEVERAL_LINES:
            while lines and not lines[-1].strip():
                lines.pop()
            values[f.key], lines = "\n".join(lines), []
        elif lines:
            values[f.key] = lines.pop(0)
        elif f.required:
            raise CliError(f"Standard input ended before {f.label}: this command takes {order}; nothing was saved")
    extra = [line for line in lines if line.strip()]
    if extra:
        raise CliError(f"Standard input has {len(extra)} more line(s) than {spec.label} has secrets for "
                       f"({order}); nothing was saved")


# ------------------------------------------------------------------ commands

def cmd_add(manager, args) -> int:
    if not args.type_id:
        return _add_by_fields(manager, args)
    spec = REGISTRY[args.type_id]
    if spec.type_id == "document":
        entry = manager.add_document(args.file, category=args.category or "General", site_note=args.site_note or "")
        if args.tag:
            manager.set_tags(entry.entry_id, args.tag)
        if args.favorite:
            manager.set_favorite(entry.entry_id, True)
    else:
        values: Dict[str, Any] = {"tags": args.tag or []}
        for f in spec.editable_fields:
            if is_secret(spec.type_id, f):
                if f.required or getattr(args, f"ask_{f.key}") or (args.generate and f.generator):
                    values[f.key] = _ask(f, args.generate)
            else:
                values[f.key] = getattr(args, f.key) or ""
        entry = spec.build(values)
        entry.favorite = True if args.favorite else None
        _warn(spec, values)
        manager.add_entry(entry)
    print(f"{spec.label} added: {entry.entry_id}")
    return 0


def cmd_edit(manager, args) -> int:
    entry = find(manager, args.item)
    spec = spec_for(entry)
    fields = {f.key: f for f in spec.editable_fields}
    values: Dict[str, Any] = spec.values(entry)
    changed = set()
    for pair in args.set or []:
        key, separator, value = pair.partition("=")
        if not separator:
            raise CliError(f"Write --set as FIELD=VALUE, not {key}")
        f = _editable(spec, fields, key)
        if is_secret(spec.type_id, f):
            raise CliError(f"{f.label} is a secret, so it is not taken from the command line. Use --ask {key}")
        _check_choice(f, value)
        values[key] = value
        changed.add(key)
    ask = {_editable(spec, fields, key).key for key in args.ask or []}
    if args.generate:
        generated = [f.key for f in fields.values() if f.generator]
        if not generated:
            raise CliError(f"{spec.label} items have no password to generate")
        ask.update(generated)
    for f in fields.values():
        if f.key in ask:
            values[f.key] = _ask(f, args.generate)
            changed.add(f.key)
    if args.tag or args.untag:
        drop = {t.lower() for t in args.untag or []}
        values["tags"] = [t for t in entry.tags or [] if t.lower() not in drop] + (args.tag or [])
    if not changed and "tags" not in values and args.favorite is None:
        raise CliError("Nothing to change. See faraday edit --help")
    if changed:
        _warn(spec, {k: v for k, v in values.items() if k in changed})
        new = spec.build(values, entry)
        if args.favorite is not None:
            new.favorite = args.favorite
        manager.update_entry(new)
    else:  # favourites and tags alone do not count as a change to the item
        if "tags" in values:
            manager.set_tags(entry.entry_id, values["tags"])
        if args.favorite is not None:
            manager.set_favorite(entry.entry_id, args.favorite)
    print(f"{spec.label} updated: {entry.entry_id}")
    return 0


def _editable(spec: TypeSpec, fields: Dict[str, FieldSpec], key: str) -> FieldSpec:
    if key not in fields:
        raise CliError(f"{spec.label} items have no field {key} to change. Fields: {', '.join(fields)}")
    return fields[key]


def _warn(spec: TypeSpec, values: Dict[str, Any]) -> None:
    for message in spec.validate(values)[1].values():
        print(f"Note: {message}", file=sys.stderr)


def cmd_list(manager, args) -> int:
    entries = manager.list_trash() if args.trash else manager.list_entries()
    entries = [e for e in entries if spec_for(e)]
    if args.type:
        entries = [e for e in entries if e.get_entry_type() == args.type]
    if args.tag:
        wanted = {t.lower() for t in args.tag}
        entries = [e for e in entries if wanted <= {t.lower() for t in e.tags or []}]
    if args.favorites:
        entries = [e for e in entries if e.favorite]
    entries.sort(key=lambda e: entry_title(e).lower())
    if args.json:
        return _json([_summary(e) for e in entries])
    if not entries:
        print("No entries found")
        return 0
    width = max(len(e.get_entry_type()) for e in entries)
    for e in entries:
        extra = [entry_subtitle(e)] + [f"#{t}" for t in e.tags or []] + (["favourite"] if e.favorite else [])
        print(f"{e.entry_id}  {e.get_entry_type():<{width}}  {entry_title(e)}  {'  '.join(x for x in extra if x)}".rstrip())
    print(f"\n{len(entries)} {'entry' if len(entries) == 1 else 'entries'}")
    return 0


def cmd_get(manager, args) -> int:
    entry = find(manager, args.item)
    spec = spec_for(entry)
    if args.output:
        return _write_document(manager, entry, args.output)
    values = spec.values(entry)
    if args.field:
        if args.field not in {f.key for f in spec.visible_fields}:
            raise CliError(f"{spec.label} items have no field {args.field}. Fields: {_keys(spec)}")
        if args.json:
            return _json({args.field: values[args.field]})
        print(values[args.field])
        return 0
    hidden = [f.key for f in spec.visible_fields if is_secret(spec.type_id, f) and values[f.key] and not args.show]
    custom = [{**c, "value": None if c.get("secret") and not args.show else c.get("value", "")}
              for c in entry.custom_fields or []]
    if args.json:
        return _json({**_summary(entry), "custom_fields": custom, "hidden": hidden,
                      "fields": {f.key: None if f.key in hidden else values[f.key] for f in spec.visible_fields}})
    print(f"ID: {entry.entry_id}\nType: {spec.label}")
    for f in spec.visible_fields:
        if values[f.key].strip():
            text = values[f.key]
            if f.display and not is_secret(spec.type_id, f):  # a document's size
                text = f.display(getattr(entry, f.key)) or text
            print(f"{f.label}: {HIDDEN if f.key in hidden else _indented(text)}")
    for c in custom:
        print(f"{c.get('label') or 'Custom field'}: {HIDDEN if c['value'] is None else _indented(c['value'])}")
    if entry.tags:
        print(f"Tags: {', '.join(entry.tags)}")
    if entry.favorite:
        print("Favourite: yes")
    if entry.deleted_at:
        print("In the trash: yes")
    print(f"Created: {entry.created}\nModified: {entry.modified}")
    if hidden or any(c["value"] is None for c in custom):
        print("\nSecrets are hidden. Use --show to print them, or --field NAME for one value.", file=sys.stderr)
    return 0


def _indented(text: str) -> str:
    """Later lines go under the label, so a line of a note or address can't pass for a field."""
    return "\n  ".join(str(text).splitlines())


def _write_document(manager, entry: BaseEntry, dest: str) -> int:
    if entry.get_entry_type() != "document":
        raise CliError("--output is for documents")
    if os.path.isdir(dest):
        dest = os.path.join(dest, os.path.basename(entry.filename))
    if os.path.exists(dest):
        raise CliError(f"A file is already there, and it was not replaced: {dest}")
    manager.export_document(entry.entry_id, dest)
    print(f"Document written: {dest}")
    return 0


def cmd_rm(manager, args) -> int:
    entry = find(manager, args.item)
    if entry.deleted_at:
        raise CliError("That item is already in the trash")
    manager.trash_entry(entry.entry_id)
    print(f"Moved to the trash: {entry_title(entry)}\nBring it back with: faraday restore-item {entry.entry_id}")
    return 0


def cmd_restore_item(manager, args) -> int:
    entry = find(manager, args.item)
    if not entry.deleted_at:
        raise CliError("That item is not in the trash")
    manager.restore_entry(entry.entry_id)
    print(f"Restored: {entry_title(entry)}")
    return 0


def cmd_totp(manager, args) -> int:
    entry = find(manager, args.item)
    secret = getattr(entry, "totp_secret", "")
    if not secret:
        raise CliError(f"{entry_title(entry)} has no two-factor secret")
    problem = totp.validation_error(secret)
    if problem:
        raise CliError(problem)
    params = totp.parse(secret)
    code, left = totp.code(params), totp.seconds_left(params)
    if args.json:
        return _json({"code": code, "seconds_left": left})
    print(code)
    print(f"Valid for {left} s", file=sys.stderr)
    return 0


def cmd_health(manager, args) -> int:
    entries = {e.entry_id: e for e in manager.list_entries()}
    leaks = None
    if args.breach_file:
        try:
            leaks = breach.check(args.breach_file, breach.passwords_of(entries.values()))
        except (OSError, breach.BreachFileError) as e:
            raise CliError(f"Cannot use {args.breach_file}: {e}")
    report = health.check(entries.values(), breach=leaks)
    open_to = exposed_to(manager.vault_path)
    if args.json:
        return _json({"passwords": report.passwords, "cards": report.cards, "findings": [
            {"kind": f.kind, "id": f.entry_id, "title": entry_title(entries[f.entry_id]), "detail": f.detail}
            for f in report.findings], "files_open_to": open_to})
    if open_to:
        print(f"The vault's files, which are encrypted, can also be opened by: {', '.join(open_to)}. "
              "Saving any change restricts them to you.")
    if not report.findings:
        print(f"No problems found in {report.passwords} passwords and {report.cards} cards")
        return 0
    for f in report.findings:
        print(f"{f.kind:<9} {f.entry_id}  {entry_title(entries[f.entry_id])}: {f.detail}")
    return 0


# ------------------------------------------------------------------ parser

def register(subparsers, run) -> None:
    """Add the item commands. ``run(func, read_only)`` wraps ``func(manager, args)`` with opening the vault."""
    def command(name, func, help_text, read_only=False, check=None, **kwargs):
        p = subparsers.add_parser(name, help=help_text, description=help_text, **kwargs)
        p.set_defaults(func=run(func, read_only, check))
        stdin_flag(p)
        return p

    def stdin_flag(p):  # accepted after the command too, where people expect it
        p.add_argument("--password-stdin", action="store_true", default=argparse.SUPPRESS, help=argparse.SUPPRESS)

    def json_flag(p):
        p.add_argument("--json", action="store_true", help="Print JSON; errors go to standard error")

    item = {"metavar": "ITEM", "help": "Id, the start of an id, or the exact name of the item"}

    add = command("add", cmd_add, "Add an item of any type; secrets are asked for", check=check_add,
                  usage="%(prog)s TYPE [options]\n       %(prog)s --type TYPE [--field NAME=VALUE ...] "
                        "[--secret-from-stdin] [--file PATH]")
    by_field = add.add_argument_group("add --type", "The same for every type, which suits scripts. "
                                      "It asks for all of the type's secrets.")
    by_field.add_argument("--type", metavar="TYPE", help="Entry type: " + ", ".join(TYPE_IDS))
    by_field.add_argument("--field", action="append", metavar="NAME=VALUE",
                          help="A field value; repeat for each one (secrets are asked for instead)")
    by_field.add_argument("--secret-from-stdin", action="store_true",
                          help="Read the secrets, but not the master password, from standard input as UTF-8, in the "
                          "type's order: one line each (an empty line leaves an optional one empty), and a note's "
                          "content or backup codes take the rest of the input")
    by_field.add_argument("--file", dest="source", metavar="PATH", help="The file to encrypt, for --type document")
    types = add.add_subparsers(dest="type_id", metavar="TYPE", prog=add.prog)
    for spec in REGISTRY.values():
        p = types.add_parser(spec.type_id, help=spec.description, description=spec.description)
        stdin_flag(p)
        if spec.type_id == "document":
            p.add_argument("file", help="File to encrypt into the vault; the original is left where it is")
        for f in spec.editable_fields:
            flag = f.key.replace("_", "-")
            if not is_secret(spec.type_id, f):
                p.add_argument(f"--{flag}", dest=f.key, metavar=None if f.kind == CHOICE else "TEXT",
                               choices=f.choices or None, required=f.required, help=f.label)
            elif not f.required:
                p.add_argument(f"--ask-{flag}", dest=f"ask_{f.key}", action="store_true", help=f"Ask for: {f.label}")
        p.add_argument("--tag", action="append", metavar="TAG", help="Add a tag (repeat for more)")
        p.add_argument("--favorite", action="store_true", help="Mark as a favourite")
        if any(f.generator for f in spec.fields):
            p.add_argument("--generate", action="store_true", help="Make up a strong password instead of asking")
        else:
            p.set_defaults(generate=False)

    edit = command("edit", cmd_edit, "Change an item")
    edit.add_argument("item", **item)
    edit.add_argument("--set", action="append", metavar="FIELD=VALUE", help="New value for a field that is not secret")
    edit.add_argument("--ask", action="append", metavar="FIELD", help="Ask for a new value, for secrets")
    edit.add_argument("--generate", action="store_true", help="Make up a new strong password")
    edit.add_argument("--tag", action="append", metavar="TAG", help="Add a tag")
    edit.add_argument("--untag", action="append", metavar="TAG", help="Remove a tag")
    edit.add_argument("--favorite", action=argparse.BooleanOptionalAction, help="Add to or remove from favourites")

    lister = command("list", cmd_list, "List items", read_only=True)
    lister.add_argument("--type", choices=sorted(REGISTRY), help="Only this type")
    lister.add_argument("--tag", action="append", metavar="TAG", help="Only items with this tag")
    lister.add_argument("--favorites", action="store_true", help="Only favourites")
    lister.add_argument("--trash", action="store_true", help="Show the trash instead")
    json_flag(lister)

    get = command("get", cmd_get, "Show one item, with its secrets hidden", read_only=True)
    get.add_argument("item", **item)
    get.add_argument("--field", metavar="NAME", help="Print only this value, even if it is secret")
    get.add_argument("--show", action="store_true", help="Print secrets too")
    get.add_argument("--output", metavar="PATH", help="Write a decrypted copy of a document to PATH")
    json_flag(get)

    command("rm", cmd_rm, "Move an item to the trash").add_argument("item", **item)
    command("restore-item", cmd_restore_item, "Bring an item back from the trash").add_argument("item", **item)
    code = command("totp", cmd_totp, "Print the current two-factor code of an item", read_only=True)
    code.add_argument("item", **item)
    json_flag(code)
    checks = command("health", cmd_health, "Check for weak, reused, old and expiring items", read_only=True)
    checks.add_argument("--breach-file", metavar="PATH", help="Also look the passwords up in a downloaded list of leaked passwords (Have I Been Pwned, SHA-1, ordered by hash). Nothing is sent anywhere")
    json_flag(checks)
