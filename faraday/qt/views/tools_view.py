"""Tools: one card for each of the pages that work on the vault as a whole."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QVBoxLayout, QWidget

from .. import theme
from ..context import Page, page_layout
from ..design.components import Clickable, page_header
from ..widgets.common import Card, IconLabel, label

TOOLS = (
    ("generator", "wand-sparkles", "Password generator", "Random passwords and easy-to-type passphrases."),
    ("health", "heart-pulse", "Vault health", "Weak, reused, old and leaked passwords, and cards about to expire."),
    ("transfer", "arrow-up-down", "Import and export", "Bring passwords in from another manager, or take yours out."),
    ("backups", "archive", "Backups", "Go back to an earlier snapshot, or export a verified copy."),
    ("access_log", "history", "Access log", "When this vault was opened, locked or refused on this PC."),
    ("threat", "shield-check", "Threat model", "What Faraday protects you from, and what it cannot."),
)


class ToolsPage(Page):
    key = "tools"
    title = "Tools"
    icon = "wrench"

    def __init__(self, ctx, parent=None):
        super().__init__(ctx, parent)
        content = QWidget()
        col = QVBoxLayout(content)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(24)
        head, subtitle = page_header("Tools")
        subtitle.hide()
        col.addLayout(head)
        grid = QGridLayout()
        grid.setSpacing(theme.SPACE["md"])
        for c in (0, 1):
            grid.setColumnStretch(c, 1)
        for i, (key, icon_name, title, text) in enumerate(TOOLS):
            grid.addWidget(self._card(key, icon_name, title, text), i // 2, i % 2)
        col.addLayout(grid)
        col.addStretch(1)
        page_layout(self, content)

    def _card(self, key: str, icon_name: str, title: str, text: str) -> QWidget:
        card = Card(margins=0, spacing=0)
        inner = Clickable(title)
        row = QHBoxLayout(inner)
        row.setContentsMargins(18, 16, 14, 16)
        row.setSpacing(14)
        row.addWidget(IconLabel(icon_name, 20, "accent_text"), 0, Qt.AlignTop)
        words = QVBoxLayout()
        words.setSpacing(3)
        words.addWidget(label(title, "strong"))
        words.addWidget(label(text, "muted", wrap=True))
        row.addLayout(words, 1)
        row.addWidget(IconLabel("chevron-right", 15, "text_muted"))
        inner.activated.connect(lambda: self.ctx.navigate(key))
        card.layout_.addWidget(inner)
        return card
