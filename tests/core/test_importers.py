"""
Imports from other programs: every value in the export has to end up in the
vault, or be named as something that stays in the file.
"""

import csv
import io
import json

import pytest

from faraday.transfer import importers

SECRET = "JBSWY3DPEHPK3PXP"

# program: (header as that program writes it, columns that only mean something to that program)
CSV = {
    "chrome_csv": ("name,url,username,password,note", ()),
    "firefox_csv": ("url,username,password,httpRealm,formActionOrigin,guid,timeCreated,timeLastUsed,timePasswordChanged",
                    ("formActionOrigin", "guid", "timeCreated", "timeLastUsed", "timePasswordChanged")),
    "apple_csv": ("Title,URL,Username,Password,Notes,OTPAuth", ()),
    "onepassword_csv": ("Title,Url,Username,Password,OTPAuth,Favorite,Archived,Tags,Notes", ()),
    "lastpass_csv": ("url,username,password,totp,extra,name,grouping,fav", ()),
    "dashlane_csv": ("username,username2,username3,title,password,note,url,category,otpSecret", ()),
    "proton_csv": ("type,name,url,email,username,password,note,totp,createTime,modifyTime,vault",
                   ("type", "createTime", "modifyTime")),
    "keepass_csv": ("Group,Title,Username,Password,URL,Notes,TOTP,Icon,Last Modified,Created",
                    ("Icon", "Last Modified", "Created")),
    "bitwarden_csv": ("folder,favorite,type,name,notes,fields,reprompt,login_uri,login_username,login_password,login_totp",
                      ("type", "reprompt")),
    "other_csv": ("Site name,Website,Login,Password,Remarks,Security question", ()),
}


def _load(tmp_path, text, name="export.csv"):
    path = tmp_path / name
    path.write_text(text, encoding="utf-8", newline="")
    return importers.load(str(path))


def _csv(header, *rows):
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(header.split(",") if isinstance(header, str) else header)
    writer.writerows(rows)
    return out.getvalue()


def _everything(result):
    return json.dumps([{**e.to_dict(), **e.optional_dict()} for e in result.entries], ensure_ascii=False)


def _row(header, **known):
    """One row with a word of its own in every column, except those given."""
    return [known.get(name.lower().replace(" ", "_"), f"word{i}x") for i, name in enumerate(header.split(","))]


@pytest.mark.parametrize("fmt", CSV)
def test_every_column_arrives(tmp_path, fmt):
    header, left_out = CSV[fmt]
    known = {"favorite": "1", "fav": "1", "type": "login", "group": "Root/word0x"}
    row = _row(header, **known)
    result = _load(tmp_path, _csv(header, row))
    assert result.format == fmt and len(result.entries) == 1 and not result.skipped
    entry, stored = result.entries[0], _everything(result)
    for name, value in zip(header.split(","), row):
        if name.lower() in ("favorite", "fav"):
            assert entry.favorite is True, name
        elif name in left_out:
            assert value not in stored or value == "login", name
        else:
            assert value.replace("Root/", "") in stored, name
    assert entry.get_entry_type() == "credential" and entry.password.startswith("word")


@pytest.mark.parametrize("fmt", [f for f in CSV if f != "other_csv"])
def test_columns_are_found_by_name_in_any_order(tmp_path, fmt):
    header = CSV[fmt][0].split(",")
    row = _row(CSV[fmt][0], favorite="0", fav="0", type="login")
    forward = _load(tmp_path, _csv(header, row))
    back = _load(tmp_path, _csv(header[::-1], row[::-1]))
    assert back.format == fmt
    [a], [b] = forward.entries, back.entries
    assert (a.username, a.password, a.url, a.site_note, a.totp_secret) == (b.username, b.password, b.url, b.site_note, b.totp_secret)


def test_chrome(tmp_path):
    [e] = _load(tmp_path, _csv(CSV["chrome_csv"][0], ["Shop", "https://shop.example/login", "ann", " pw,1 ", "two\nlines"])).entries
    assert (e.site_note, e.url, e.username, e.password, e.notes) == ("Shop", "https://shop.example/login", "ann", " pw,1 ", "two\nlines")
    old = _load(tmp_path, "name,url,username,password\nShop,https://shop.example,ann,pw\n")  # before Chrome had notes
    assert old.format == "chrome_csv" and old.entries[0].site_note == "Shop"


def test_firefox_has_no_names_so_the_site_is_used(tmp_path):
    [e] = _load(tmp_path, _csv(CSV["firefox_csv"][0], ["https://www.shop.example", "ann", "pw", "", "https://shop.example", "{1}", "1", "2", "3"])).entries
    assert (e.site_note, e.notes) == ("shop.example", "")


def test_1password(tmp_path):
    head = CSV["onepassword_csv"][0]
    link = f"otpauth://totp/x?secret={SECRET}"
    r = _load(tmp_path, _csv(head, ["Shop", "https://shop.example", "ann", "pw", link, "true", "false", "work;home", "hi"],
                             ["Old", "", "ann", "pw", "", "false", "true", "", ""]))
    shop, old = r.entries
    assert (shop.totp_secret, shop.favorite, shop.tags, shop.notes) == (link, True, ["work", "home"], "hi")
    assert not old.favorite and old.notes == "Archived: true"


def test_apple_is_not_taken_for_1password(tmp_path):
    [e] = _load(tmp_path, _csv(CSV["apple_csv"][0], ["Shop", "https://shop.example", "ann", "pw", "hi", f"otpauth://totp/x?secret={SECRET}"])).entries
    assert SECRET in e.totp_secret and e.notes == "hi"


def test_lastpass_logins_and_secure_notes(tmp_path):
    r = _load(tmp_path, _csv(CSV["lastpass_csv"][0],
                             ["https://shop.example", "ann", "pw", SECRET, "hi", "Shop", "Work\\Tools", "1"],
                             ["http://sn", "", "", "", "NoteType:Server\nHostname:db1", "Database", "(none)", "0"],
                             ["http://", "ann", "pw", "", "", "No address", "", "0"]))
    shop, note, bare = r.entries
    assert (shop.site_note, shop.notes, shop.totp_secret, shop.tags, shop.favorite) == ("Shop", "hi", SECRET, ["Work/Tools"], True)
    assert (note.get_entry_type(), note.title, note.content) == ("secure_note", "Database", "NoteType:Server\nHostname:db1")
    assert not note.tags and bare.url == ""


def test_dashlane_logins_and_notes(tmp_path):
    for column in ("otpSecret", "otpUrl"):  # both names have been in use
        head = CSV["dashlane_csv"][0].replace("otpSecret", column)
        [e] = _load(tmp_path, _csv(head, ["ann", "ann@shop.example", "", "Shop", "pw", "hi", "https://shop.example", "Work", SECRET])).entries
        assert (e.username, e.totp_secret, e.tags) == ("ann", SECRET, ["Work"])
        assert e.notes == "hi\nusername2: ann@shop.example"
    r = _load(tmp_path, "title,note\nAlarm,the code is on the fridge\n", "securenotes.csv")
    assert r.format == "dashlane_csv"
    assert [(e.get_entry_type(), e.title, e.content) for e in r.entries] == [("secure_note", "Alarm", "the code is on the fridge")]


def test_proton_pass(tmp_path):
    r = _load(tmp_path, _csv(CSV["proton_csv"][0],
                             ["login", "Shop", "https://shop.example, https://two.example", "a@x.example", "", "pw", "hi", SECRET, "1", "2", "Personal"],
                             ["note", "Alarm", "", "", "", "", "the code", "", "1", "2", "Personal"],
                             ["alias", "News", "", "news@alias.example", "", "", "", "", "1", "2", "Personal"]))
    shop, note, alias = r.entries
    assert (shop.username, shop.url, shop.tags) == ("a@x.example", "https://shop.example", ["Personal"])
    assert "https://two.example" in shop.notes
    assert (note.title, note.content) == ("Alarm", "the code")
    assert alias.get_entry_type() == "secure_note" and "news@alias.example" in alias.content


def test_cells_beyond_the_header_are_kept(tmp_path):
    [e] = _load(tmp_path, "name,url,username,password,note\nShop,https://shop.example,ann,pw,hi,there\n").entries
    assert "hi" in e.notes and "there" in e.notes


def test_a_code_without_a_login_stays_a_code(tmp_path):
    [e] = _load(tmp_path, _csv(CSV["apple_csv"][0], ["Shop", "https://shop.example", "", "", "", SECRET])).entries
    assert e.totp_secret == SECRET


def test_a_login_with_only_an_address_keeps_it(tmp_path):
    [e] = _load(tmp_path, _csv(CSV["chrome_csv"][0], ["Shop", "https://shop.example/page", "", "", ""])).entries
    assert "https://shop.example/page" in e.content


def test_unknown_csv_names_what_is_supported(tmp_path):
    with pytest.raises(ValueError, match="Chrome.*1Password"):
        _load(tmp_path, "a,b\n1,2\n")
    with pytest.raises(ValueError):
        _load(tmp_path, "")


def test_a_zip_file_gets_a_clear_answer(tmp_path):
    path = tmp_path / "export.1pux"
    path.write_bytes(b"PK\x03\x04" + bytes(40))
    with pytest.raises(ValueError, match="zip file.*1pux"):
        importers.load(str(path))


# ---------------------------------------------------------------- Bitwarden and KeePass, beyond the basics

def test_bitwarden_json_keeps_the_rest(tmp_path):
    data = {"folders": [{"id": "f1", "name": "Work/Tools"}], "items": [
        {"type": 1, "name": "Shop", "folderId": "f1", "favorite": True, "fields": [{"name": None, "value": "loose"}],
         "passwordHistory": [{"lastUsedDate": "2024-05-01T10:00:00.000Z", "password": "older"}],
         "login": {"username": "ann", "password": "pw", "uris": [{"uri": "https://a.example"}, {"uri": "https://b.example"}],
                   "fido2Credentials": [{"credentialId": "x"}]}},
        {"type": 2, "name": "Note", "folderId": "f1", "notes": "text"}]}
    r = _load(tmp_path, json.dumps(data), "bw.json")
    shop, note = r.entries
    assert (shop.url, shop.favorite, shop.tags, note.tags) == ("https://a.example", True, ["Work/Tools"], ["Work/Tools"])
    assert "https://b.example" in shop.notes and "loose" in shop.notes
    assert shop.password_history == [{"password": "older", "changed": "2024-05-01T10:00:00"}]
    assert len(r.stays) == 1 and "passkey" in r.stays[0] and "Shop" in r.stays[0]


def test_keepass_xml_keeps_the_rest(tmp_path):
    def string(key, value):
        return f"<String><Key>{key}</Key><Value>{value}</Value></String>"
    basics = string("Title", "VPN") + string("UserName", "bob") + string("Password", "pw")
    xml = ("<KeePassFile><Root><Group><Name>Home</Name><Group><Name>Work</Name><Entry><Tags>a;b</Tags>"
           "<Times><LastModificationTime>2024-05-02T10:00:00Z</LastModificationTime>"
           "<ExpiryTime>2027-01-31T00:00:00Z</ExpiryTime><Expires>True</Expires></Times>"
           + basics + string("Notes", "hi") + string("Server", "vpn.example") + string("TimeOtp-Secret-Base32", SECRET)
           + "<Binary><Key>key.pem</Key><Value Ref='0'/></Binary>"
           + "<History><Entry><Times><LastModificationTime>2024-01-01T10:00:00Z</LastModificationTime></Times>"
           + basics.replace("pw", "older") + "</Entry></History></Entry></Group></Group></Root></KeePassFile>")
    r = _load(tmp_path, xml, "kp.xml")
    [e] = r.entries
    assert e.totp_secret == SECRET and e.tags == ["Work", "a", "b"]
    assert e.notes.splitlines() == ["hi", "Server: vpn.example", "Expires: 2027-01-31"]
    assert [h["password"] for h in e.password_history] == ["older"]
    assert len(r.stays) == 1 and "key.pem" in r.stays[0] and "VPN" in r.stays[0]


def test_what_an_import_carries_is_counted(tmp_path):
    r = _load(tmp_path, _csv(CSV["lastpass_csv"][0], ["https://a.example", "ann", "pw", SECRET, "hi", "A", "Work", "1"],
                             ["https://b.example", "ann", "pw", "", "", "B", "", "0"]))
    assert r.carries() == {"notes": 1, "codes": 1, "tags": 1, "favourites": 1}


def test_all_of_it_survives_in_the_vault(tmp_path, make_vault):
    vm = make_vault()
    r = _load(tmp_path, _csv(CSV["lastpass_csv"][0], ["https://a.example", "ann", "pw", SECRET, "hi", "A", "Work", "1"]))
    vm.import_entries(r.entries)
    [e] = vm.list_entries()
    assert (e.notes, e.totp_secret, e.tags, e.favorite) == ("hi", SECRET, ["Work"], True)
    again = _load(tmp_path, _csv(CSV["lastpass_csv"][0], ["https://a.example", "ann", "pw", SECRET, "hi", "A", "Work", "1"]))
    importers.split_duplicates(again, vm.list_entries())
    assert again.entries == [] and len(again.duplicates) == 1


def test_passwords_history_is_short_newest_first_and_without_repeats(tmp_path):
    old = [{"lastUsedDate": f"2024-01-{d:02}T10:00:00Z", "password": f"p{d}"} for d in range(1, 15)]
    old += [{"lastUsedDate": "2024-02-01T10:00:00Z", "password": "pw"}, {"lastUsedDate": None, "password": "p14"}]
    data = {"items": [{"type": 1, "name": "A", "passwordHistory": old, "login": {"username": "u", "password": "pw"}}]}
    [e] = _load(tmp_path, json.dumps(data), "bw.json").entries
    assert [h["password"] for h in e.password_history] == [f"p{d}" for d in range(14, 4, -1)]


# ---------------------------------------------------------------- what 4.2.0 read well stays the same

def test_bitwarden_and_keepass_items_compare_equal_to_earlier_imports(tmp_path, make_vault):
    """Importing the same file again after the update must not add a second copy."""
    from faraday.models.credential_entry import CredentialEntry
    vm = make_vault()
    vm.import_entries([CredentialEntry("bob", "pw3", url="https://bank.example", notes="hi", totp_secret=SECRET, site_note="Bank")])
    for text in (_csv(CSV["keepass_csv"][0], ["Root/Money", "Bank", "bob", "pw3", "https://bank.example", "hi", SECRET, "0", "2024", "2023"]),
                 _csv(CSV["bitwarden_csv"][0], ["Money", "1", "login", "Bank", "hi", "", "0", "https://bank.example", "bob", "pw3", SECRET])):
        r = _load(tmp_path, text)
        importers.split_duplicates(r, vm.list_entries())
        assert r.entries == [] and len(r.duplicates) == 1
