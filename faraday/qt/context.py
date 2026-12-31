"""
Shared application services handed to every view.

Pages subclass :class:`Page`; the shell calls ``on_show()`` each time a page
becomes visible and destroys every page when the vault locks, so pages never
need to clear secrets themselves beyond not storing them in long-lived objects.
"""

from dataclasses import dataclass, field
from typing import Callable, Optional

from PySide6.QtWidgets import QApplication, QFrame, QHBoxLayout, QScrollArea, QVBoxLayout, QWidget

from ..models.schema import lowered
from ..settings import AppSettings, save_settings
from .design.tokens import PAGE
from .services.clipboard import ClipboardService
from .services.guard import Guard
from .services.vault_service import VaultService


@dataclass
class AppContext:
    app: QApplication
    settings: AppSettings
    service: VaultService
    clipboard: ClipboardService
    guard: Guard
    # Filled in by the main window:
    window: Optional[QWidget] = None
    _toast: Optional[Callable[..., None]] = None
    _navigate: Optional[Callable[..., None]] = None
    _settings_applied: Optional[Callable[[], None]] = None
    extra: dict = field(default_factory=dict)

    def toast(self, message: str, kind: str = "success", countdown: int = 0) -> None:
        if self._toast:
            self._toast(message, kind, countdown)

    def navigate(self, page_key: str, entry_id: Optional[str] = None) -> None:
        """Go to a page: 'overview' (Home), 'favorites', 'all', 'trash', 'tools', a type id such as
        'credential', 'tag:<name>', or any tool or settings page key."""
        if self._navigate:
            self._navigate(page_key, entry_id)

    def save_settings(self) -> None:
        """Persist settings and apply them app-wide (theme, idle timer, capture protection)."""
        save_settings(self.settings)
        if self._settings_applied:
            self._settings_applied()

    def copy_secret(self, parent: QWidget, text: str, label: str) -> bool:
        from .services.guard import SENSITIVE
        if not self.guard.require(SENSITIVE, parent, f"copy the {lowered(label)}"):
            return False
        self.clipboard.copy(text, f"{label} copied", secret=True)
        return True


class Page(QWidget):
    """Base for a shell page. ``key``, ``title`` and ``icon`` identify it in the sidebar."""

    key = ""
    title = ""
    icon = "layout-grid"
    needs_vault = True

    def __init__(self, ctx: AppContext, parent=None):
        super().__init__(parent)
        self.ctx = ctx

    def on_show(self, entry_id: Optional[str] = None) -> None:
        """Called whenever the page becomes visible. Refresh data here."""


def scroll_page(widget: QWidget, max_width: int = 940) -> QScrollArea:
    """Wrap page content in a scroll area. Every page starts at the left edge of the same centred column."""
    area = QScrollArea()
    area.setWidgetResizable(True)
    area.setFrameShape(QFrame.NoFrame)
    holder = QWidget()
    row = QHBoxLayout(holder)
    row.setContentsMargins(*PAGE_MARGINS)
    widget.setMaximumWidth(max_width)
    column = QWidget()
    inner = QHBoxLayout(column)
    inner.setContentsMargins(0, 0, 0, 0)
    inner.addWidget(widget, 1)
    inner.addStretch(0)
    centre(row, column)
    area.setWidget(holder)
    return area


PAGE_MARGINS = (36, 28, 36, 32)


def centre(row: QHBoxLayout, column: QWidget) -> None:
    """Put ``column`` in the middle of ``row``, as wide as a page can be."""
    column.setMaximumWidth(PAGE)
    row.addStretch(0)
    row.addWidget(column, 1)
    row.addStretch(0)


def page_layout(page: QWidget, content: QWidget, max_width: int = 940) -> None:
    layout = QVBoxLayout(page)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.addWidget(scroll_page(content, max_width))
