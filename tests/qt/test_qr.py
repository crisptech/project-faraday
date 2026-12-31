"""QR codes from pictures: reading them, the button in the item editor, and importing them."""

import logging
import os
import socket
import subprocess
import sys
import time

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication, QImage, QImageReader, QTransform

from faraday import totp
from faraday.models.credential_entry import CredentialEntry
from faraday.models.merge import same_totp
from faraday.models.schema import REGISTRY
from faraday.models.two_factor_entry import TwoFactorEntry
from faraday.qt.services import qr
from faraday.qt.services.clipboard import ClipboardService
from faraday.qt.views import entries_view, qr_input, transfer_view
from faraday.qt.views.entries_view import EntryEditor
from tests.conftest import REPO
from tests.qr_pictures import LINK, SECRET, account, export, page, picture, resized

EXPORT = export(*(account(bytes([i]) * 20, f"user{i}@example.com", f"Site number {i}") for i in range(8)))


# ---------------------------------------------------------------- reading

def _inverted():
    image = picture(LINK)
    image.invertPixels()
    return page(image, background="#111111")


def _see_through():
    mask = picture(LINK)
    mask.invertPixels()
    image = QImage(mask.size(), QImage.Format_ARGB32)
    image.fill(Qt.black)
    image.setAlphaChannel(mask)
    return image


@pytest.mark.parametrize("make", [
    lambda t: picture(t), lambda t: picture(t, 2), lambda t: picture(t, 4, quiet=False), lambda t: resized(picture(t, 3), 1.25),
    lambda t: page(picture(t, 4), angle=17), lambda t: picture(t).transformed(QTransform().rotate(90)),
    lambda t: page(picture(t, 4), background="#111111"), lambda t: resized(resized(picture(t, 6), 0.35), 2.8),
], ids=["plain", "small", "cropped", "scaled screen", "rotated", "sideways", "dark page", "blurred"])
@pytest.mark.parametrize("text", [LINK, EXPORT], ids=["one code", "export"])
def test_reads_real_life_pictures(qapp, make, text):
    assert qr.read(make(text)) == [text]


def test_reads_light_on_dark_and_see_through(qapp):
    assert qr.read(_inverted()) == [LINK] and qr.read(_see_through()) == [LINK]


def test_several_codes_and_none(qapp):
    both = page(picture(LINK, 4), picture("https://example.com", 4), picture(LINK, 4))
    assert sorted(qr.read(both)) == sorted([LINK, "https://example.com"])
    assert qr.read(page(QImage(10, 10, QImage.Format_RGB32))) == []


@pytest.mark.parametrize("ext", ["png", "jpg", "bmp", "webp"])
def test_reads_files_whatever_they_are_called(qapp, tmp_path, ext):
    path = tmp_path / f"code.{ext}"
    assert picture(LINK).save(str(path)) and qr.read(qr.load(str(path))) == [LINK]
    other = tmp_path / "wrong name.png"
    path.rename(other)
    assert qr.read(qr.load(str(other))) == [LINK]


def test_a_picture_that_is_too_large_is_refused_before_it_is_decoded(qapp, tmp_path, monkeypatch):
    path = tmp_path / "large.png"
    assert QImage(8000, 7000, QImage.Format_Mono).save(str(path)) and path.stat().st_size < 1_000_000
    monkeypatch.setattr(QImageReader, "read", lambda self: pytest.fail("decoded"))
    with pytest.raises(qr.PictureError, match="50 megapixels"):
        qr.load(str(path))
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + bytes(qr.MAX_BYTES))
    with pytest.raises(qr.PictureError, match="larger than 20 MB"):
        qr.load(str(path))


@pytest.mark.parametrize("data,text", [
    (b"", "is not a PNG"), (b"<svg xmlns='http://www.w3.org/2000/svg' width='9' height='9'/>", "is not a PNG"),
    (b"\x89PNG\r\n\x1a\n" + b"\x00" * 50, "is damaged"), (b"\xff\xd8\xff" + b"\x00" * 50, "is damaged"),
    (b"BM" + b"\xff" * 80, "is damaged"), (b"RIFF\xff\xff\xff\xffWEBPVP8 ", "is damaged"), (b"GIF89a\xff\xff\xff\xff", "is damaged")])
def test_broken_and_other_files_are_refused(qapp, tmp_path, data, text):
    path = tmp_path / "x.png"
    path.write_bytes(data)
    with pytest.raises(qr.PictureError, match=text):
        qr.load(str(path))
    with pytest.raises(qr.PictureError, match="could not be opened"):
        qr.load(str(tmp_path / "gone.png"))


def test_no_network_and_a_clear_answer_without_the_library(qapp, monkeypatch):
    monkeypatch.setattr(socket, "socket", lambda *a, **k: pytest.fail("network used"))
    assert qr.read(picture(LINK)) == [LINK]
    monkeypatch.setitem(sys.modules, "zxingcpp", None)
    with pytest.raises(qr.PictureError, match="pip install zxing-cpp"):
        qr.read(picture(LINK))


def test_the_start_does_not_load_it():
    code = ("import sys, faraday.qt.main_window\n"
            "print([m for m in ('zxingcpp', 'faraday.transfer.importers', 'faraday.qt.views.qr_input') if m in sys.modules])")
    env = {**os.environ, "QT_QPA_PLATFORM": "offscreen", "PYTHONPATH": str(REPO)}
    out = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=60)
    assert out.stdout.strip() == "[]", out.stderr


# ---------------------------------------------------------------- the item editor

@pytest.fixture
def clip(monkeypatch):
    """A stand-in for the clipboard's picture."""
    held = {"image": QImage(), "cleared": 0}
    monkeypatch.setattr(ClipboardService, "has_picture", staticmethod(lambda: not held["image"].isNull()))
    monkeypatch.setattr(ClipboardService, "picture", staticmethod(lambda: held["image"]))
    monkeypatch.setattr(ClipboardService, "clear_picture",
                        staticmethod(lambda image: held.update(cleared=held["cleared"] + (image == held["image"]))))
    return held


@pytest.fixture(autouse=True)
def discard(monkeypatch):
    """Closing a form with changes asks a question, which would wait for ever here."""
    monkeypatch.setattr(entries_view, "confirm", lambda *a, **k: True)


def _editor(gui, kind="credential", existing=None):
    ctx, window = gui
    editor = EntryEditor(window, ctx, REGISTRY[kind], existing)
    editor.show()
    return editor


def _said(editor):
    return editor.messages["totp_secret"].text()


def _wait(qtbot, editor):
    qtbot.waitUntil(lambda: editor.qr.button.isEnabled(), timeout=10000)
    return _said(editor)


def test_ctrl_v_with_a_picture_fills_the_login_and_save_keeps_it(gui, qtbot, clip):
    ctx, _ = gui
    clip["image"] = page(picture(LINK, 4))
    editor = _editor(gui)
    field = editor.inputs["totp_secret"].edit
    qtbot.keyClick(field, Qt.Key_V, Qt.ControlModifier)
    assert not editor.qr.button.isEnabled() and not _said(editor)  # says so only if it takes long
    editor.qr._still_reading()
    assert _said(editor) == "Reading the picture..."
    assert "Delete saved QR pictures" in _wait(qtbot, editor)
    assert field.text() == LINK and field.echoMode() == field.EchoMode.Password
    assert editor.inputs["site_note"].text() == "Shop" and editor.inputs["username"].text() == "ann@example.com"
    assert clip["cleared"] == 1 and not ctx.service.manager.list_entries()
    editor.inputs["password"].setText("correct horse 42 Battery")
    editor._save()
    qtbot.waitUntil(lambda: len(ctx.service.manager.list_entries()) == 1, timeout=5000)
    assert ctx.service.manager.list_entries()[0].totp_secret == LINK


def test_ctrl_v_with_text_still_pastes_text(gui, qtbot, clip):
    QGuiApplication.clipboard().setText(SECRET)  # the test platform has its own clipboard
    editor = _editor(gui)
    qtbot.keyClick(editor.inputs["totp_secret"].edit, Qt.Key_V, Qt.ControlModifier)
    assert editor.inputs["totp_secret"].text() == SECRET and not _said(editor)


def test_what_is_already_typed_stays(gui, qtbot, tmp_path, monkeypatch, clip):
    path = tmp_path / "code.png"
    picture(LINK).save(str(path))
    monkeypatch.setattr(qr_input.QFileDialog, "getOpenFileName", lambda *a: (str(path), ""))
    editor = _editor(gui)
    editor.inputs["site_note"].setText("My shop")
    editor.qr.open()
    _wait(qtbot, editor)
    assert editor.inputs["site_note"].text() == "My shop" and editor.inputs["username"].text() == "ann@example.com"
    assert path.exists() and clip["cleared"] == 0
    two = _editor(gui, "two_factor")
    two.qr.open()
    _wait(qtbot, two)
    assert two.inputs["service_name"].text() == "Shop" and two.inputs["totp_secret"].text() == LINK


@pytest.mark.parametrize("answer", [False, True])
def test_another_secret_is_only_replaced_after_a_question(gui, qtbot, monkeypatch, clip, answer):
    asked = []
    monkeypatch.setattr(qr_input, "confirm", lambda *a, **k: asked.append(a[1]) or answer)
    clip["image"] = picture(LINK)
    editor = _editor(gui, existing=CredentialEntry("ann", "pw", totp_secret="GEZDGNBVGY3TQOJQ", site_note="Shop"))
    editor.qr.paste()
    _wait(qtbot, editor)
    assert asked and editor.inputs["totp_secret"].text() == (LINK if answer else "GEZDGNBVGY3TQOJQ")
    assert clip["cleared"] == int(answer)
    asked.clear()
    editor.inputs["totp_secret"].setText(SECRET.lower())
    editor.qr.paste()
    _wait(qtbot, editor)
    assert not asked and editor.inputs["totp_secret"].text() == LINK  # the same secret, so nothing to ask


@pytest.mark.parametrize("make,text", [
    (lambda: QImage(), "no picture on the clipboard"), (lambda: page(QImage(9, 9, QImage.Format_RGB32)), "No QR code found"),
    (lambda: picture("https://example.com/private"), "not a two-factor code"),
    (lambda: picture(LINK.replace("totp", "hotp") + "&counter=1"), "counter-based"),
    (lambda: picture(EXPORT), "Tools, Import and export"), (lambda: picture(EXPORT[:-30]), "is damaged")])
def test_every_other_picture_gets_a_clear_answer(gui, qtbot, clip, make, text):
    clip["image"] = make()
    editor = _editor(gui)
    editor.qr.paste()
    said = _wait(qtbot, editor)
    assert text in said and "private" not in said and SECRET not in said
    assert not editor.inputs["totp_secret"].text() and clip["cleared"] == 0


def test_picking_one_of_several_codes(gui, qtbot, monkeypatch, clip):
    second = LINK.replace("Shop", "Mail").replace(SECRET, "GEZDGNBVGY3TQOJQ")
    clip["image"] = page(picture(LINK, 4), picture(second, 4))

    def choose(self):
        [button] = [b for b in self.findChildren(transfer_view.QWidget) if b.accessibleName() == "Mail (ann@example.com)"]
        button.click()
        return self.result()
    monkeypatch.setattr(qr_input.PickCodeDialog, "exec", choose)
    editor = _editor(gui)
    editor.qr.paste()
    _wait(qtbot, editor)
    assert editor.inputs["totp_secret"].text() == second and editor.inputs["site_note"].text() == "Mail"


def test_long_names_do_not_widen_the_choice(gui):
    _, window = gui
    codes = qr_input.authenticator.read([export(account(b"a" * 9, "a.very.long.account.name." * 4, "Service " * 9), account())]).codes
    dialog = qr_input.PickCodeDialog(window, codes)
    dialog.show()
    assert dialog.width() <= 440
    first = [b for b in dialog.findChildren(transfer_view.QWidget) if b.accessibleName()][0]
    assert first.text().endswith("name.")  # the end tells similar accounts apart
    dialog.reject()


def test_the_live_code_shows_before_saving(gui, qtbot, clip):
    ctx, _ = gui
    clip["image"] = picture(LINK)
    editor = _editor(gui)
    assert editor.qr.live.isHidden()
    editor.qr.button.setFocus()
    editor.qr.paste()
    assert editor.focusWidget() is editor.inputs["totp_secret"].edit
    _wait(qtbot, editor)
    assert editor.focusWidget() is editor.inputs["totp_secret"].edit
    assert not editor.qr.live.isHidden() and editor.qr.shown.code.text().replace(" ", "") in {
        totp.code(totp.parse(LINK), time.time() + d) for d in (-1, 0, 1)}
    editor.qr.copy()
    assert QGuiApplication.clipboard().text().isdigit()  # the test platform has its own clipboard
    editor.inputs["totp_secret"].setText("abc")
    assert editor.qr.live.isHidden()
    editor.inputs["totp_secret"].setText(SECRET)
    assert not editor.qr.live.isHidden()
    old = _editor(gui, existing=CredentialEntry("ann", "pw", totp_secret=SECRET))
    assert old.qr.live.isHidden()  # nothing new was entered


def test_messages_belong_to_their_field_and_the_hint_fits(gui, qtbot, clip):
    ctx, _ = gui
    ctx.settings.font_scale = 1.4
    ctx.save_settings()
    editor = _editor(gui)
    qtbot.wait(50)
    edit = editor.inputs["totp_secret"].edit
    assert edit.fontMetrics().horizontalAdvance(edit.placeholderText()) <= edit.width() - 24
    editor.qr.paste()
    assert "no picture on the clipboard" in edit.accessibleDescription()
    editor._save()
    assert "Enter a username" in editor.inputs["username"].accessibleDescription()
    editor.inputs["username"].setText("ann")
    editor._save()
    assert not editor.inputs["username"].accessibleDescription()


def test_locking_while_a_picture_is_read(gui, qtbot, clip):
    ctx, window = gui
    clip["image"] = page(picture(EXPORT, 4), size=(6000, 5000))
    editor = _editor(gui)
    editor.qr.paste()
    ctx.service.lock("manual")
    qtbot.wait(700)
    assert clip["cleared"] == 0 and not ctx.service.is_unlocked


def test_the_picture_is_taken_off_the_clipboard_only_if_it_is_still_there(gui):
    ctx, _ = gui
    clipboard, first = QGuiApplication.clipboard(), picture(LINK)  # the test platform has its own clipboard
    clipboard.setImage(first)
    assert ctx.clipboard.has_picture() and ctx.clipboard.picture() == first
    ctx.clipboard.clear_picture(picture("something else"))
    assert not clipboard.image().isNull()
    ctx.clipboard.clear_picture(first)
    assert clipboard.image().isNull()


# ---------------------------------------------------------------- the import page

@pytest.fixture
def page_(gui, monkeypatch):
    """The import page. Previews are accepted; what is shown and asked is recorded."""
    ctx, window = gui
    ctx.navigate("transfer")
    import_page = window.findChild(transfer_view.TransferPage)
    import_page.previews, import_page.told, import_page.asked = [], [], []

    def exec_(self):
        import_page.previews.append(" ".join(w.text() for w in self.findChildren(transfer_view.QLabel)))
        return transfer_view.QDialog.Accepted
    monkeypatch.setattr(transfer_view.ImportPreviewDialog, "exec", exec_)
    import_page.went = []
    monkeypatch.setattr(ctx, "navigate", lambda key, *a: import_page.went.append(key))
    monkeypatch.setattr(transfer_view, "message", lambda _p, title, text, *a: import_page.told.append(f"{title}: {text}"))
    monkeypatch.setattr(transfer_view, "confirm", lambda _p, title, text, *a, **k: import_page.asked.append(f"{title} {text}") or True)
    return import_page


def _choose(monkeypatch, page_, *paths):
    monkeypatch.setattr(transfer_view.QFileDialog, "getOpenFileNames", lambda *a: ([str(p) for p in paths], ""))
    page_.start_import()


def test_an_export_in_two_pictures_is_one_import_in_one_save(gui, qtbot, tmp_path, monkeypatch, page_):
    ctx, _ = gui
    saves = []
    real = ctx.service.manager.save_vault
    monkeypatch.setattr(ctx.service.manager, "save_vault", lambda *a, **k: saves.append(1) or real(*a, **k))
    paths = [tmp_path / "one.png", tmp_path / "two.jpg"]
    for i, path in enumerate(paths):
        picture(export(account(bytes([i + 1]) * 10, f"user{i}", f"Site {i}"), size=2, index=i)).save(str(path))
    _choose(monkeypatch, page_, *paths)
    qtbot.waitUntil(lambda: not any(p.exists() for p in paths), timeout=10000)
    items = ctx.service.manager.list_entries()
    assert sorted((e.service_name, e.site_note) for e in items) == [("Site 0", "user0"), ("Site 1", "user1")]
    assert all(isinstance(e, TwoFactorEntry) for e in items) and len(saves) == 1
    assert "2 pictures" in page_.previews[0] and "Google Authenticator" in page_.previews[0] and "QR codes of" not in page_.previews[0]
    assert "2 pictures hold your two-factor secrets" in page_.asked[0] and not page_.told


def test_the_preview_names_the_codes_and_the_list_opens_afterwards(gui, qtbot, tmp_path, monkeypatch, page_):
    path = tmp_path / "one.png"
    picture(export(*(account(bytes([i + 1]) * 10, f"user{i}", f"Site {i}") for i in range(11)))).save(str(path))
    _choose(monkeypatch, page_, path)
    qtbot.waitUntil(lambda: bool(page_.went), timeout=10000)
    assert "Site 0" in page_.previews[0] and "user7" in page_.previews[0] and "and 3 more" in page_.previews[0]
    assert "With two-factor codes" not in page_.previews[0] and page_.went == ["two_factor"] and not path.exists()


@pytest.mark.parametrize("tick", [False, True])
def test_codes_go_into_logins_only_when_ticked(gui, qtbot, tmp_path, monkeypatch, page_, tick):
    ctx, _ = gui
    login = CredentialEntry("ann@example.com", "pw", site_note="Shop")
    ctx.service.add(login)
    qtbot.waitUntil(lambda: len(ctx.service.manager.list_entries()) == 1, timeout=5000)
    boxes = []

    def exec_(self):
        boxes.append((self.match.isChecked(), self.match.text()))
        self.match.setChecked(tick)
        return transfer_view.QDialog.Accepted
    monkeypatch.setattr(transfer_view.ImportPreviewDialog, "exec", exec_)
    path = tmp_path / "one.png"
    picture(export(account())).save(str(path))
    _choose(monkeypatch, page_, path)
    qtbot.waitUntil(lambda: bool(page_.went), timeout=10000)
    items = {e.entry_id: e for e in ctx.service.manager.list_entries()}
    assert boxes == [(False, "Add 1 code to the login you already have")]
    assert same_totp(items[login.entry_id].totp_secret, SECRET) == tick and len(items) == (1 if tick else 2)
    assert page_.went == (["credential"] if tick else ["two_factor"])


def test_iphone_photos_and_other_files_get_a_useful_answer(gui, qtbot, tmp_path, monkeypatch, page_):
    photo = tmp_path / "IMG_1.HEIC"
    photo.write_bytes(b"\x00\x00\x00\x18ftypheic\x00\x00\x00\x00mif1heic" + bytes(range(256)) * 4)
    other = tmp_path / "program.bin"
    other.write_bytes(bytes(range(256)) * 4)
    _choose(monkeypatch, page_, photo)
    qtbot.waitUntil(lambda: bool(page_.told), timeout=10000)
    assert "HEIC" in page_.told[0] and "JPEG" in page_.told[0]
    _choose(monkeypatch, page_, other)
    qtbot.waitUntil(lambda: len(page_.told) == 2, timeout=10000)
    assert "not an export Faraday can read" in page_.told[1] and "newline" not in page_.told[1]
    assert "*.heic" in transfer_view.importers.FILE_FILTER and "*.heic" in qr_input.PICTURE_FILTER


def test_a_missing_part_shows_first_and_known_codes_are_skipped(gui, qtbot, tmp_path, monkeypatch, page_):
    ctx, _ = gui
    login = CredentialEntry("ann", "pw", site_note="Shop", totp_secret=SECRET)
    ctx.service.add(login)
    qtbot.waitUntil(lambda: len(ctx.service.manager.list_entries()) == 1, timeout=5000)
    before = ctx.service.manager.list_entries()[0].to_dict()
    path = tmp_path / "one.png"
    picture(export(account(), account(b"n" * 10, "new", "New"), size=2, index=1)).save(str(path))
    _choose(monkeypatch, page_, path)
    qtbot.waitUntil(lambda: not path.exists(), timeout=10000)
    assert "This is 1 of 2 QR codes" in page_.previews[0] and "1 item(s) are already" in page_.previews[0]
    items = {e.entry_id: e for e in ctx.service.manager.list_entries()}
    assert len(items) == 2 and items[login.entry_id].to_dict() == before
    assert sum(same_totp(e.totp_secret, SECRET) for e in items.values()) == 1


def test_codes_that_stay_behind_keep_the_picture(qtbot, tmp_path, monkeypatch, page_):
    path = tmp_path / "one.png"
    picture(export(account(), account(name="old", issuer="Bank", kind=1))).save(str(path))
    _choose(monkeypatch, page_, path)
    qtbot.waitUntil(lambda: bool(page_.told), timeout=10000)
    assert path.exists() and not page_.asked and "Bank (old)" in page_.told[0] and "Bank (old)" in page_.previews[0]


def test_a_pasted_picture_is_imported_and_cleared(gui, qtbot, clip, page_):
    ctx, _ = gui
    page_.paste_picture()
    assert "No picture on the clipboard" in page_.told.pop()
    clip["image"] = picture(LINK)
    page_.paste_picture()
    qtbot.waitUntil(lambda: clip["cleared"] == 1, timeout=10000)
    assert len(ctx.service.manager.list_entries()) == 1 and "Pasted picture" in page_.previews[0]
    assert not page_.asked and not page_.told


def test_wrong_choices_import_nothing(gui, qtbot, tmp_path, monkeypatch, page_):
    good, blank, table = tmp_path / "good.png", tmp_path / "blank.png", tmp_path / "x.csv"
    picture(LINK).save(str(good))
    page(QImage(9, 9, QImage.Format_RGB32)).save(str(blank))
    table.write_text("name,url,username,password\n", encoding="utf-8")
    _choose(monkeypatch, page_, good, table)
    assert "One file at a time" in page_.told.pop()
    _choose(monkeypatch, page_, good, blank)
    qtbot.waitUntil(lambda: bool(page_.told), timeout=10000)
    assert "No QR code found in blank.png" in page_.told[0] and good.exists() and blank.exists()
    assert not page_.previews and not gui[0].service.manager.list_entries()


def test_nothing_secret_reaches_the_log(gui, qtbot, clip, caplog, capsys, tmp_path):
    from faraday.qt.services import diagnostics
    caplog.set_level(logging.DEBUG)
    editor = _editor(gui)
    for text in (LINK, EXPORT[:-30], "secret-words-in-a-code"):
        clip["image"] = picture(text)
        editor.qr.paste()
        _wait(qtbot, editor)
    out = capsys.readouterr()
    log = diagnostics.log_path()
    written = log.read_text(encoding="utf-8", errors="replace") if log.exists() else ""
    for place in (caplog.text, out.out, out.err, written):
        assert SECRET not in place and "secret-words" not in place and "migration" not in place
    assert os.path.normcase(str(tmp_path)) in os.path.normcase(str(log))
