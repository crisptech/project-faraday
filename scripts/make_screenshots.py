"""
Render the README screenshots (docs/screenshots/*.png) from a throwaway demo
vault with made-up data. Never touches real vaults or settings.

    python scripts/make_screenshots.py
"""

import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WORK = tempfile.mkdtemp(prefix="faraday-shots-")
# The native platform renders with the real system fonts; windows are kept off-screen.
os.environ["QT_QPA_PLATFORM"] = "windows" if sys.platform == "win32" else "offscreen"
os.environ["QT_SCALE_FACTOR"] = "2"
os.environ["FARADAY_APPDATA"] = os.path.join(WORK, "appdata")
os.environ["FARADAY_VAULTS_DIR"] = os.path.join(WORK, "vaults")
os.makedirs(os.environ["FARADAY_VAULTS_DIR"])
sys.path.insert(0, ROOT)
OUT = os.path.join(ROOT, "docs", "screenshots")
os.makedirs(OUT, exist_ok=True)

import faraday.vault.crypto as crypto  # noqa: E402
crypto.validate_argon2_params = lambda *a, **k: True  # demo vault only: instant key derivation
import faraday.qt.services.vault_service as vs  # noqa: E402
vs.get_argon2_params = lambda level="standard": {"time_cost": 1, "memory_cost": 8, "parallelism": 1}
from faraday import pin  # noqa: E402
pin.mark_offer_shown()

from PySide6.QtCore import QEventLoop, QPoint, Qt, QTimer  # noqa: E402
from PySide6.QtGui import QColor, QPainter, QPixmap, QRegion  # noqa: E402
from PySide6.QtWidgets import QScrollArea, QWidget  # noqa: E402

from faraday.models.schema import REGISTRY  # noqa: E402
from faraday.qt.app import build_app  # noqa: E402
from faraday.qt.design import motion  # noqa: E402
motion.enabled = lambda: False  # no half-finished animations in a still picture

DEMO = [
    ("credential", {"site_note": "GitHub", "username": "alex.morgan", "password": "v9#Lq2!mTz8pW4", "totp_secret": "JBSWY3DPEHPK3PXP", "url": "https://github.com/login", "notes": "Personal account", "tags": "work"}),
    ("credential", {"site_note": "Northwind Bank", "username": "amorgan", "password": "Rx7$kP2m!Qw9zz", "totp_secret": "KRSXG5CTMVRXEZLU", "url": "https://northwind.example", "tags": "finance"}),
    ("credential", {"site_note": "Proton Mail", "username": "alex@morgan.example", "password": "pebble-orbit-canyon-41", "totp_secret": "MFRGGZDFMZTWQ2LK", "tags": "home"}),
    ("credential", {"site_note": "Steam", "username": "alexm", "password": "Gk3!vN8sYq2aa"}),
    ("credential", {"site_note": "Tidewater Utilities", "username": "alex@morgan.example", "password": "Gk3!vN8sYq2aa", "tags": "home, finance"}),
    ("credential", {"site_note": "Old forum", "username": "alexm", "password": "Summer2019!"}),
    ("credential", {"site_note": "Figma", "username": "alex@morgan.example", "password": "T7w#pL0zQ4!cXX", "tags": "work"}),
    ("card", {"cardholder_name": "Alex Morgan", "card_number": "4111111111111111", "expiration_month": "8", "expiration_year": "2029", "cvv": "123", "billing_zip": "30301", "site_note": "Everyday card", "tags": "finance"}),
    ("identity", {"full_name": "Alex Morgan", "email": "alex@morgan.example", "phone": "555-0142", "date_of_birth": "1992-04-18", "address": "12 Example Lane\nSpringfield", "social_security_number": "000-00-0000"}),
    ("two_factor", {"service_name": "Contoso VPN", "totp_secret": "JBSWY3DPEHPK3PXP", "backup_codes": "4f9a-2c71\n8b3e-61d0\nc5d2-9a47", "tags": "work"}),
    ("two_factor", {"service_name": "Fabrikam", "totp_secret": "KRSXG5CTMVRXEZLU", "backup_codes": ""}),
    ("wifi", {"network_name": "Morgan Home 5G", "password": "lantern-meadow-quiet-7", "security_type": "WPA3", "tags": "home"}),
    ("secure_note", {"title": "Cold wallet notes", "content": "demo demo demo demo demo demo"}),
    ("api_key", {"service_name": "Stripe", "environment": "dev", "api_key": "sk_test_demo", "notes": "Test mode"}),
    ("crypto", {"address": "bc1qxy2kgdygjrsqtzq2n0yrf2493p83kkfjhx0wlh", "site_note": "Cold wallet"}),
    ("emergency_contact", {"contact_name": "Jordan Morgan", "relationship": "Sibling", "phone": "555-0177", "instructions": "Has the spare key"}),
]


def pump(ms=80):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def wait_for(cond, ms=8000):
    loop = QEventLoop()
    t = QTimer()
    t.timeout.connect(lambda: cond() and loop.quit())
    t.start(10)
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


app, ctx, window = build_app([])
window.tray.hide()
window.setAttribute(Qt.WA_DontShowOnScreen, True)
window.resize(1240, 780)
window.show()


def use_theme(theme_id):
    ctx.settings.theme_mode = theme_id
    ctx.settings.accent = ""
    ctx.save_settings()
    pump(120)


def save(name, pixmap=None):
    (pixmap or window.grab()).save(os.path.join(OUT, f"{name}.png"))
    print("saved", name)


DARK, LIGHT = "copper-dark", "copper-light"
use_theme(DARK)
ctx.service.create(os.path.join(os.environ["FARADAY_VAULTS_DIR"], "Personal.vault"), b"demo-password")
wait_for(lambda: window.shell is not None)
ids = {}
for type_id, values in DEMO:
    done = []
    entry = REGISTRY[type_id].build(values)
    ctx.service.add(entry, done.append)
    wait_for(lambda: bool(done))
    ids[(type_id, REGISTRY[type_id].title(entry))] = entry.entry_id
doc = os.path.join(WORK, "passport-scan.pdf")
with open(doc, "wb") as fh:
    fh.write(b"%PDF-1.4 demo")
done = []
ctx.service.add_document(doc, "ID / Driver License", "Passport scan", done.append)
wait_for(lambda: bool(done))
for item in (("credential", "GitHub"), ("credential", "Northwind Bank"), ("credential", "Proton Mail"), ("card", "Everyday card")):
    done = []
    ctx.service.set_favorite(ids[item], True, done.append)
    wait_for(lambda: bool(done))


def show(key, item=None):
    window.navigate(key, ids[(key, item)]) if item else window.navigate(key)
    pump(200)
    return window.shell.current_page()


def over(base, popup, y):
    """``popup`` drawn over a darkened ``base``, the way it looks on screen."""
    popup.setAttribute(Qt.WA_DontShowOnScreen, True)
    popup.show()
    pump(200)
    popup.edit.deselect()
    ratio = base.devicePixelRatio()
    layer = QPixmap(round(popup.width() * ratio), round(popup.height() * ratio))
    layer.setDevicePixelRatio(ratio)
    layer.fill(Qt.transparent)
    popup.render(layer, QPoint(), QRegion(), QWidget.RenderFlag.DrawChildren)
    out = QPixmap(base)
    painter = QPainter(out)
    painter.fillRect(0, 0, window.width(), window.height(), QColor(0, 0, 0, 120))
    painter.drawPixmap(QPoint((window.width() - popup.width()) // 2, y), layer)
    painter.end()
    return out


show("overview")
save("home")
show("credential", "GitHub")
save("logins")
show("health")
save("health")

use_theme("spiral")
show("two_factor", "Contoso VPN")
save("two-factor-spiral")

use_theme(DARK)
page = show("settings")
area = page.findChild(QScrollArea)
top = page.theme_tiles["system"].mapTo(area.widget(), QPoint(0, 0)).y()
area.verticalScrollBar().setValue(max(0, top - 130))
pump(150)
save("themes")

use_theme(LIGHT)
show("generator")
save("generator-light")
show("credential", "Northwind Bank")
save("logins-light")

use_theme(DARK)
show("credential", "GitHub")
base = window.grab()
from faraday.qt.views.command_palette import Command, CommandPalette  # noqa: E402
palette = CommandPalette(window, ctx, [Command("Lock vault", "lock", lambda: None, "Ctrl+L"),
                                       Command("Password generator", "wand-sparkles", lambda: None, "Ctrl+G")],
                         lambda *a: None, lambda *a: None)
palette.edit.setText("north")
save("command-palette", over(base, palette, 110))
palette.reject()
from faraday.qt.views.quick_access import QuickAccess  # noqa: E402
quick = QuickAccess(ctx, window)
quick._show_state()
quick.edit.setText("git")
save("quick-access", over(base, quick, 150))
quick.close()

ctx.service.lock("manual")
pump(200)
save("lock-screen")
window.quit()
print("done:", OUT)
