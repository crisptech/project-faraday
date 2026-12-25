"""The import page: what the preview says, and when the export file may be deleted."""

import pytest

from faraday.models.credential_entry import CredentialEntry
from faraday.qt.views import transfer_view
from faraday.transfer.importers import ImportResult


def _result(**more):
    full = CredentialEntry("ann", "pw", notes="hi", totp_secret="JBSWY3DPEHPK3PXP", site_note="Shop")
    full.tags, full.favorite = ["Work"], True
    return ImportResult("onepassword_csv", [full, CredentialEntry("bob", "pw", site_note="Mail")], **more)


def _texts(dialog):
    return " ".join(w.text() for w in dialog.findChildren(transfer_view.QLabel))


def test_preview_says_what_the_items_bring(gui):
    _, window = gui
    dialog = transfer_view.ImportPreviewDialog(window, "x.csv", _result())
    assert "1Password" in _texts(dialog)
    assert dialog.carries.text() == "With notes on 1, two-factor codes on 1, tags on 1 and a favourite mark on 1."
    bare = transfer_view.ImportPreviewDialog(window, "x.csv", ImportResult("chrome_csv", [CredentialEntry("a", "b")]))
    assert bare.carries.isHidden()


def test_preview_names_what_stays_in_the_file(gui):
    _, window = gui
    dialog = transfer_view.ImportPreviewDialog(window, "x.json", _result(stays=[f"The passkey of '{i}'" for i in range(6)]))
    assert "stay in the file" in _texts(dialog) and "and 2 more" in _texts(dialog)


@pytest.mark.parametrize("left", [{}, {"stays": ["The passkey of 'Shop'"]}, {"skipped": ["Card 'Visa' has no number"]}])
def test_the_file_is_only_offered_for_deletion_when_nothing_is_left_in_it(gui, qtbot, tmp_path, monkeypatch, left):
    ctx, window = gui
    export = tmp_path / "export.csv"
    export.write_text("made up", encoding="utf-8")
    asked, told = [], []
    monkeypatch.setattr(transfer_view.ImportPreviewDialog, "exec", lambda self: transfer_view.QDialog.Accepted)
    monkeypatch.setattr(transfer_view, "confirm", lambda _p, _t, text, *a, **k: asked.append(text) or True)
    monkeypatch.setattr(transfer_view, "message", lambda _p, title, text, *a: told.append(text))
    ctx.navigate("transfer")
    page = window.findChild(transfer_view.TransferPage)
    page._preview(str(export), _result(**left), False)
    qtbot.waitUntil(lambda: bool(asked or told), timeout=5000)
    if left:
        assert export.exists() and not asked and "only in export.csv" in told[0]
    else:
        assert not export.exists() and not told
        assert "cannot be recovered" not in asked[0] and "traces can still remain" in asked[0]


def test_a_1password_export_from_file_to_vault(gui, qtbot, tmp_path, monkeypatch):
    ctx, window = gui
    export = tmp_path / "1password.csv"
    export.write_text("Title,Url,Username,Password,OTPAuth,Favorite,Archived,Tags,Notes\n"
                      "Shop,https://shop.example,ann,pw,JBSWY3DPEHPK3PXP,true,false,work,my note\n", encoding="utf-8")
    monkeypatch.setattr(transfer_view.ImportPreviewDialog, "exec", lambda self: transfer_view.QDialog.Accepted)
    monkeypatch.setattr(transfer_view, "confirm", lambda *a, **k: True)
    ctx.navigate("transfer")
    window.findChild(transfer_view.TransferPage)._parse(str(export), None)
    qtbot.waitUntil(lambda: not export.exists(), timeout=5000)
    [e] = ctx.service.manager.list_entries()
    assert (e.site_note, e.username, e.password, e.notes, e.totp_secret, e.tags, e.favorite) == (
        "Shop", "ann", "pw", "my note", "JBSWY3DPEHPK3PXP", ["work"], True)
