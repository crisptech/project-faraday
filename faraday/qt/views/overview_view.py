"""Home: favourites with one-click copying, recently changed items and a short health summary."""

from datetime import datetime

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QBoxLayout, QDialog, QGridLayout, QHBoxLayout, QPushButton, QSizePolicy, QVBoxLayout, QWidget

from ... import backup_reminder, pin
from ...models.schema import REGISTRY
from .. import theme
from ..context import PAGE_MARGINS, Page, page_layout
from ..design.components import Avatar, Clickable, ElidedLabel, page_header
from ..design.tokens import PAGE
from ..formats import plural, relative
from ..services import actions
from ..services.workers import run_async
from ..widgets.common import Card, EmptyState, IconLabel, alive, button, clear_layout, divider, label
from ..widgets.dialogs import SetPinDialog, message
from .new_item import new_item_menu

RECENT_COUNT = 6
FAVOURITE_COLUMNS = 4
FAVOURITE_MAX = 8

# kind: (wording for one, wording for more, icon, colour role)
HEALTH_LINES = {
    "breached": ("leaked password", "leaked passwords", "siren", "danger"),
    "weak": ("weak password", "weak passwords", "circle-alert", "danger"),
    "reused": ("item with a reused password", "items share a password", "triangle-alert", "warning"),
    "expired": ("expired card", "expired cards", "triangle-alert", "danger"),
    "expiring": ("card expires soon", "cards expire soon", "clock", "warning"),
    "old": ("password over a year old", "passwords over a year old", "clock", "text_muted"),
}


class OverviewPage(Page):
    key = "overview"
    title = "Home"
    icon = "house"
    needs_vault = True

    def __init__(self, ctx, parent=None):
        super().__init__(ctx, parent)
        content = QWidget()
        col = QVBoxLayout(content)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(28)

        self.new = new = button("New item", "primary", "plus")
        new.clicked.connect(lambda: new_item_menu(ctx, new))
        head, self.subtitle = page_header(
            "Home", "", button("Generate", "", "wand-sparkles", lambda: ctx.navigate("generator")), new)
        col.addLayout(head)

        add, bring = button("New item", "primary", "plus"), QWidget()
        add.clicked.connect(lambda: new_item_menu(ctx, add))
        row = QHBoxLayout(bring)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(theme.SPACE["sm"])
        row.addWidget(add)
        row.addWidget(button("Import passwords", "", "upload", lambda: ctx.navigate("transfer")))
        self.empty = EmptyState("vault", "Nothing in here yet",
                                "Add your first item, or bring everything over from your browser or another "
                                "password manager.", bring)
        self.empty.setMinimumHeight(360)
        col.addWidget(self.empty)

        self.filled = QWidget()
        inner = QVBoxLayout(self.filled)
        inner.setContentsMargins(0, 0, 0, 0)
        inner.setSpacing(28)
        self.pin_offer = self._build_pin_offer()
        inner.addWidget(self.pin_offer)
        self.backup_offer = self._build_backup_offer()
        inner.addWidget(self.backup_offer)
        favourites = QVBoxLayout()
        favourites.setSpacing(theme.SPACE["md"])
        fav_head = QHBoxLayout()
        fav_head.addWidget(label("Favourites", "heading"))
        fav_head.addStretch(1)
        self.all_favourites = button("Show all", "link", on_click=lambda: ctx.navigate("favorites"))
        fav_head.addWidget(self.all_favourites)
        favourites.addLayout(fav_head)
        self.grid = QGridLayout()
        self.grid.setSpacing(theme.SPACE["md"])
        self.tiles, self.columns = [], 0
        favourites.addLayout(self.grid)
        self.no_favourites = label("Star the items you use most and they wait for you here, one click from copying.",
                                   "muted", wrap=True)
        favourites.addWidget(self.no_favourites)
        inner.addLayout(favourites)

        self.lower = lower = QBoxLayout(QBoxLayout.LeftToRight)
        lower.setSpacing(36)
        recent = QVBoxLayout()
        recent.setSpacing(6)
        recent.addWidget(label("Recently changed", "heading"))
        self.recent_rows = QVBoxLayout()
        self.recent_rows.setSpacing(0)
        recent.addLayout(self.recent_rows)
        recent.addStretch(1)
        lower.addLayout(recent, 1)
        self.health_card = card = Card(margins=18, spacing=12)
        card.layout_.addWidget(label("Vault health", "heading"))
        self.health_rows = QVBoxLayout()
        self.health_rows.setSpacing(10)
        card.layout_.addLayout(self.health_rows)
        card.layout_.addSpacing(2)
        self.review = button("Review", "", on_click=lambda: ctx.navigate("health"))
        card.layout_.addWidget(self.review, 0, Qt.AlignLeft)
        lower.addWidget(card, 0, Qt.AlignTop)
        inner.addLayout(lower)
        col.addWidget(self.filled)
        col.addStretch(1)

        page_layout(self, content, 1000)
        ctx.service.entriesChanged.connect(self._entries_changed)

    def _build_pin_offer(self) -> Card:
        """Offered once, here, where it interrupts nothing."""
        card = Card("soft", margins=14, spacing=0)
        row = QHBoxLayout()
        row.setSpacing(theme.SPACE["md"])
        row.addWidget(IconLabel("lock", 18, "accent_text"))
        row.addWidget(label("Add a short PIN and nobody at your unlocked PC can copy a password in one click.", wrap=True), 1)
        row.addWidget(button("Not now", "ghost", on_click=self._decline_pin))
        row.addWidget(button("Set a PIN", on_click=self._set_pin))
        card.layout_.addLayout(row)
        return card

    def _build_backup_offer(self) -> Card:
        """Shown when a full backup is due, one offer at a time."""
        card = Card("soft", margins=14, spacing=0)
        row = QHBoxLayout()
        row.setSpacing(theme.SPACE["md"])
        row.addWidget(IconLabel("archive", 18, "accent_text"))
        self.backup_text = label("", wrap=True)
        row.addWidget(self.backup_text, 1)
        row.addWidget(button("Later", "ghost", on_click=self._backup_later))
        row.addWidget(button("Back up now", on_click=lambda: self.ctx.navigate("backups")))
        card.layout_.addLayout(row)
        return card

    def _backup_later(self):
        backup_reminder.later(self.ctx.service.path)
        self.backup_offer.hide()

    def _show_backup_offer(self):
        reason = None if self._pin_offered() else self.ctx.service.backup_due()
        self.backup_offer.setVisible(bool(reason))
        if reason == backup_reminder.OLD:
            self.backup_text.setText(f"Your last full backup was {self._when(backup_reminder.last(self.ctx.service.path))}, "
                                     "and the vault has changed since.")
        elif reason:
            self.backup_text.setText("Faraday knows of no full backup of this vault. Snapshots stay on this PC, "
                                     "so they are lost if its drive fails.")

    @staticmethod
    def _when(copied) -> str:
        text = relative(copied)
        return text if text.endswith("ago") else f"on {text}"

    @staticmethod
    def _pin_offered() -> bool:
        return not pin.offer_shown() and not pin.pin_enabled()

    def _decline_pin(self):
        pin.mark_offer_shown()
        self.pin_offer.hide()

    def _set_pin(self):
        dialog = SetPinDialog(self.window())
        if dialog.exec() != QDialog.Accepted or not dialog.pin:
            return
        code, dialog.pin = dialog.pin, None

        def saved(_=None):
            self.ctx.toast("PIN set. Change it any time in Settings")
            if alive(self):
                self._decline_pin()
        run_async(lambda: pin.set_pin(code), saved,
                  lambda e: message(self.ctx.window, "Could not save the PIN", str(e), "error"))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._arrange()

    def _arrange(self):
        """Fewer favourites side by side, and health under the recent items, when there is less room."""
        width = min(PAGE, self.width() - PAGE_MARGINS[0] - PAGE_MARGINS[2] - 10)  # 10 for a scroll bar
        narrow = width < theme.font_px(640)
        self.lower.setDirection(QBoxLayout.TopToBottom if narrow else QBoxLayout.LeftToRight)
        self.health_card.setMinimumWidth(0 if narrow else theme.font_px(290))
        self.health_card.setMaximumWidth(16777215 if narrow else theme.font_px(290))
        gap = theme.SPACE["md"]
        need = max((t.minimumSizeHint().width() for t in self.tiles), default=1)
        columns = max(1, min(FAVOURITE_COLUMNS, (width + gap) // (need + gap)))
        if columns == self.columns and self.grid.count() == len(self.tiles):
            return
        self.columns = columns
        for i, tile in enumerate(self.tiles):
            self.grid.addWidget(tile, i // columns, i % columns)  # moves a tile that is already in the grid
        for c in range(FAVOURITE_COLUMNS):
            self.grid.setColumnStretch(c, 1 if c < columns else 0)

    def _entries_changed(self):
        if alive(self) and self.isVisible():
            self.on_show()

    # ---------------------------------------------------------------- refresh

    def on_show(self, entry_id=None):
        svc = self.ctx.service
        if not svc.is_unlocked:
            return
        rows = svc.summaries()
        backups = svc.backups()
        snapshot = f" Last snapshot {relative(backups[0].created)}." if backups else ""
        self.subtitle.setText(f"{plural(len(rows), 'item')}.{snapshot}" if rows else "")
        self.subtitle.setVisible(bool(rows))
        self.empty.setVisible(not rows)
        self.filled.setVisible(bool(rows))
        self.new.setVisible(bool(rows))  # an empty vault has its own, in the middle of the page
        self.pin_offer.setVisible(self._pin_offered())
        self._show_backup_offer()
        self._fill_favourites([r for r in rows if r.favorite])
        self._fill_recent([r for r in rows if not r.opaque])
        self._fill_health(bool(backups))

    def _fill_favourites(self, rows):
        clear_layout(self.grid)
        self.no_favourites.setVisible(not rows)
        self.all_favourites.setVisible(len(rows) > FAVOURITE_MAX)
        self.tiles = [self._tile(row) for row in rows[:FAVOURITE_MAX]]
        for tile in self.tiles:
            for b in tile.findChildren(QPushButton):
                b.ensurePolished()  # so its real width is known before it is first shown
        self._arrange()

    def _tile(self, row) -> QWidget:
        spec = REGISTRY[row.type_id]
        tile = Card(margins=0, spacing=2)
        tile.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        top = Clickable(f"{spec.label}: {row.title}")
        line = QHBoxLayout(top)
        line.setContentsMargins(14, 12, 10, 8)
        line.setSpacing(12)
        line.addWidget(Avatar(row.title))
        text = QVBoxLayout()
        text.setSpacing(0)
        text.addWidget(ElidedLabel(row.title, "strong"))
        text.addWidget(ElidedLabel(row.subtitle or spec.label, "small"))
        line.addLayout(text, 1)
        top.activated.connect(lambda: self.ctx.navigate(row.type_id, row.entry_id))
        tile.layout_.addWidget(top)

        quick = QHBoxLayout()
        quick.setContentsMargins(14, 0, 8, 8)
        quick.setSpacing(0)
        copies = []
        for key in dict.fromkeys((spec.primary_secret, spec.primary_copy)):
            if key:
                name = spec.field(key).label
                copies.append((name.split(" ")[-1].capitalize() if len(name) > 10 else name, name,
                               lambda k=key: actions.copy_field(self.ctx, self, row.entry_id, k)))
        if row.has_totp:
            copies.append(("2FA", "2FA code", lambda: actions.copy_code(self.ctx, self, row.entry_id)))
        if copies:
            quick.addWidget(IconLabel("copy", 14, "text_muted"))
            quick.addSpacing(2)
        for short, name, run in copies[:3]:
            b = button(short, "quick", on_click=run, tooltip=f"Copy {name if name.isupper() else name.lower()}")
            b.setAccessibleName(f"Copy {name.lower()} of {row.title}")
            quick.addWidget(b)
        quick.addStretch(1)
        tile.layout_.addLayout(quick)
        return tile

    def _fill_recent(self, rows):
        clear_layout(self.recent_rows)
        rows = sorted(rows, key=lambda r: r.modified or datetime.min, reverse=True)
        for i, r in enumerate(rows[:RECENT_COUNT]):
            if i:
                self.recent_rows.addWidget(divider())
            spec = REGISTRY[r.type_id]
            row = Clickable(f"{spec.label}: {r.title}")
            row.setFixedHeight(theme.list_row() - 4)
            line = QHBoxLayout(row)
            line.setContentsMargins(6, 0, 6, 0)
            line.setSpacing(12)
            line.addWidget(Avatar(r.title, 32))
            line.addWidget(ElidedLabel(r.title, "value"), 3)
            line.addWidget(ElidedLabel(spec.label, "muted"), 2)
            line.addWidget(label(relative(r.modified), "muted"))
            row.activated.connect(lambda t=r.type_id, e=r.entry_id: self.ctx.navigate(t, e))
            self.recent_rows.addWidget(row)

    def _fill_health(self, has_backups: bool):
        clear_layout(self.health_rows)
        report = self.ctx.service.health()
        for kind, (one, many, icon_name, role) in HEALTH_LINES.items():
            count = len(report.of(kind))
            if count:
                self._health_line(icon_name, role, plural(count, one, many))
        if not report.problem_count:
            self._health_line("circle-check", "success", "Nothing to fix" if report.passwords or report.cards
                              else "No passwords or cards to check yet")
        self._health_line(*(("circle-check", "success", "Snapshots are being kept") if has_backups else
                            ("info", "text_muted", "A snapshot is taken before your next change")))
        self.review.setText(f"Review {plural(report.problem_count, 'item')}" if report.problem_count else "Open health")

    def _health_line(self, icon_name: str, role: str, text: str):
        row = QHBoxLayout()
        row.setSpacing(10)
        row.addWidget(IconLabel(icon_name, 16, role), 0, Qt.AlignTop)
        row.addWidget(label(text, wrap=True), 1)
        self.health_rows.addLayout(row)
