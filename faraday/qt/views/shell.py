"""
The unlocked app: the sidebar and the page stack under the title bar.

The whole shell is destroyed when the vault locks, so no page or widget
outlives the unlocked session.
"""

from typing import Dict, List, Optional

from PySide6.QtCore import QEvent, QPoint, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QKeySequence, QPainter, QPen, QShortcut
from PySide6.QtWidgets import (
    QAbstractButton, QFrame, QHBoxLayout, QMenu, QScrollArea, QSizePolicy, QStackedWidget, QToolTip, QVBoxLayout,
    QWidget,
)

from ...models.schema import REGISTRY
from .. import icons, theme
from ..context import Page
from ..design.tokens import NAV_ROW, SIDEBAR, TITLE_BAR
from ..widgets.common import alive, divider
from .about_view import AboutPage
from .access_log_view import AccessLogPage
from .backups_view import BackupsPage
from .entries_view import EntriesView
from .generator_view import GeneratorPage
from .health_view import HealthPage
from .overview_view import OverviewPage
from .settings_view import SettingsPage
from .threat_view import ThreatPage
from .tools_view import ToolsPage
from .transfer_view import TransferPage
from .trash_view import TrashPage

TOOL_PAGES = (GeneratorPage, HealthPage, BackupsPage, TransferPage, AccessLogPage, ThreatPage)
PAGES = {cls.key: cls for cls in (OverviewPage, TrashPage, ToolsPage, SettingsPage, AboutPage, *TOOL_PAGES)}
TAG = "tag:"
# Pages that light up another page's sidebar entry.
PARENTS = {**{cls.key: "tools" for cls in TOOL_PAGES}, "about": "settings"}
FOOT = ("trash", "tools", "settings")  # stay below the scrolling part


class NavItem(QAbstractButton):
    def __init__(self, key: str, text: str, icon_name: str, height: int = NAV_ROW):
        super().__init__()
        self.key, self.icon_name, self.count = key, icon_name, 0
        self.setText(text)
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.TabFocus)
        self.setAttribute(Qt.WA_Hover)
        self.setFixedHeight(height)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def sizeHint(self):
        return QSize(SIDEBAR - 20, self.height())

    def set_count(self, count: int):
        self.count = count
        self.setAccessibleName(f"{self.text()}, {count}" if count else self.text())
        self.update()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            self.click()
        elif event.key() in (Qt.Key_Down, Qt.Key_Up):
            self.focusNextPrevChild(event.key() == Qt.Key_Down)
        else:
            super().keyPressEvent(event)

    def nextCheckState(self):
        pass  # the sidebar decides which entry is lit, once the page has really changed

    def _font(self) -> QFont:
        font = QFont(self.font())
        font.setPixelSize(theme.font_px(13))
        font.setWeight(QFont.DemiBold if self.isChecked() else QFont.Medium)
        return font

    def label_text(self) -> str:
        """The name as it fits beside the count."""
        metrics = QFontMetrics(self._font())
        count = metrics.horizontalAdvance(str(self.count)) + 8 if self.count else 0
        return metrics.elidedText(self.text(), Qt.ElideRight, self.width() - 36 - 10 - count)

    def event(self, event):
        if event.type() == QEvent.ToolTip and self.label_text() != self.text():
            QToolTip.showText(event.globalPos(), self.text(), self)
            return True
        return super().event(event)

    def paintEvent(self, event):
        p = theme.current()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        on, hover = self.isChecked(), self.underMouse()
        if on or hover or self.hasFocus():
            painter.setPen(QPen(QColor(p.accent), 1) if self.hasFocus() else Qt.NoPen)
            painter.setBrush(QColor(p.accent_soft if on else p.hover if hover else p.side))
            painter.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 6, 6)
        ink = p.text if on or hover else p.text_muted
        font = self._font()
        painter.setFont(font)
        middle = self.height() // 2
        if self.key.startswith(TAG):
            painter.setPen(QColor(p.accent_text))
            painter.drawText(QRect(10, 0, 16, self.height()), Qt.AlignCenter, "#")
        else:
            painter.drawPixmap(10, middle - 8, icons.pixmap(self.icon_name, p.accent_text if on else ink, 16))
        painter.setPen(QColor(ink))
        painter.drawText(QRect(36, 0, self.width() - 36, self.height()), Qt.AlignLeft | Qt.AlignVCenter,
                         self.label_text())
        if self.count:
            font.setWeight(QFont.Normal)
            font.setPixelSize(theme.font_px(12))
            painter.setFont(font)
            painter.setPen(QColor(p.text_muted))
            painter.drawText(self.rect().adjusted(0, 0, -10, 0), Qt.AlignRight | Qt.AlignVCenter, str(self.count))
        painter.end()


class Sidebar(QFrame):
    """One navigation list: places, item types in use, tags, then trash, tools and settings."""

    chosen = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Sidebar")
        self.setFixedWidth(SIDEBAR)
        self.items: Dict[str, NavItem] = {}
        self.active = ""
        self._shape: Optional[tuple] = None
        self._counts: Dict[str, int] = {}
        self._tags: Dict[str, int] = {}
        outer = QVBoxLayout(self)
        outer.setContentsMargins(10, 12, 10, 10)
        outer.setSpacing(1)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setFocusPolicy(Qt.NoFocus)
        outer.addWidget(self.scroll, 1)
        outer.addWidget(divider())
        outer.addSpacing(6)
        self._foot = QVBoxLayout()
        self._foot.setSpacing(1)
        outer.addLayout(self._foot)
        for key, text, icon in (("trash", "Trash", "trash-2"), ("tools", "Tools", "wrench"),
                                ("settings", "Settings", "settings")):
            self._foot.addWidget(self._item(key, text, icon))

    def _item(self, key: str, text: str, icon: str, height: int = NAV_ROW) -> NavItem:
        item = NavItem(key, text, icon, height)
        item.clicked.connect(lambda _=False, k=key: self._clicked(k))
        self.items[key] = item
        return item

    def _clicked(self, key: str):
        if key == "more":
            self._more_menu()
        else:
            self.chosen.emit(key)

    def _more_menu(self):
        menu = QMenu(self)
        for key in self._hidden_types():
            spec = REGISTRY[key]
            menu.addAction(icons.icon(spec.icon, size=16), spec.plural, lambda k=key: self.chosen.emit(k))
        anchor = self.items["more"]
        menu.exec(anchor.mapToGlobal(QPoint(0, anchor.height() + 2)))
        menu.deleteLater()

    def _hidden_types(self) -> List[str]:
        return [t for t in REGISTRY if not self._counts.get(t) and t != self.active]

    def refresh(self, counts: Dict[str, int], favorites: int, tags: Dict[str, int], trash: int):
        self._counts, self._tags = counts, tags
        self._layout()
        numbers = {**counts, "favorites": favorites, "all": sum(counts.values()), "trash": trash,
                   **{TAG + t: n for t, n in tags.items()}}
        for key, item in self.items.items():
            item.set_count(numbers.get(key, 0))

    def _layout(self):
        """Rebuild the scrolling part, only when the set of entries has changed."""
        types = [t for t in REGISTRY if self._counts.get(t) or t == self.active]
        shape = (tuple(types), tuple(self._tags))
        if shape == self._shape:
            return
        self._shape = shape
        held = self._keyboard()
        for key in [k for k in self.items if k not in FOOT]:
            del self.items[key]
        holder = QWidget()
        col = QVBoxLayout(holder)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(1)
        for key, text, icon in (("overview", "Home", "house"), ("favorites", "Favourites", "star"),
                                ("all", "All items", "layers")):
            col.addWidget(self._item(key, text, icon))
        col.addSpacing(14)
        for t in types:
            col.addWidget(self._item(t, REGISTRY[t].plural, REGISTRY[t].icon))
        if self._hidden_types():
            col.addWidget(self._item("more", "More types" if types else "Item types", "ellipsis"))
        if self._tags:
            col.addSpacing(14)
        for tag in self._tags:
            col.addWidget(self._item(TAG + tag, tag, "", 30))
        col.addStretch(1)
        self.scroll.setWidget(holder)
        order = [k for k in self.items if k not in FOOT] + list(FOOT)  # Tab goes the way it looks, top to bottom
        for first, second in zip(order, order[1:]):
            QWidget.setTabOrder(self.items[first], self.items[second])
        self._light()
        if held:
            self.items.get(held, self.items["overview"]).setFocus()

    def _keyboard(self) -> str:
        """The entry that has the keyboard, or ""."""
        return next((key for key, item in self.items.items() if item.hasFocus()), "")

    def focus_active(self):
        if self.active in self.items:
            self.items[self.active].setFocus()

    def set_active(self, key: str):
        self.active = PARENTS.get(key, key)
        self._layout()
        for k, n in {**self._counts, **{TAG + t: n for t, n in self._tags.items()}}.items():
            if k in self.items:
                self.items[k].set_count(n)
        self._light()
        if self._keyboard():  # it follows the page, wherever the page was chosen
            self.focus_active()

    def _light(self):
        for key, item in self.items.items():
            item.setChecked(key == self.active)


class Shell(QWidget):
    def __init__(self, ctx):
        super().__init__()
        self.ctx = ctx
        self.setObjectName("Shell")
        self.pages: Dict[str, Page] = {}
        row = QHBoxLayout(self)
        row.setContentsMargins(0, TITLE_BAR, 0, 0)  # the title bar lies over the top edge
        row.setSpacing(0)
        self.sidebar = Sidebar()
        self.sidebar.chosen.connect(self.navigate)
        row.addWidget(self.sidebar)
        self.stack = QStackedWidget()
        self.stack.setObjectName("Pages")
        row.addWidget(self.stack, 1)

        ctx.service.entriesChanged.connect(self.update_counts)
        self.update_counts()
        for key, fn in (("Del", self._delete), ("F2", self._edit)):
            sc = QShortcut(QKeySequence(key), self)
            sc.setContext(Qt.WidgetWithChildrenShortcut)
            sc.activated.connect(fn)

    # ---------------------------------------------------------------- navigation

    def update_counts(self):
        if not alive(self) or not self.ctx.service.is_unlocked:
            return
        svc = self.ctx.service
        rows = svc.summaries()
        self.sidebar.refresh(svc.counts(), sum(r.favorite for r in rows), svc.tags(), len(svc.trash()))
        # A tag page has nothing left to show once its last item loses the tag.
        page = self.current_page()
        if page is not None and page.key.startswith(TAG) and page.key not in self.sidebar.items:
            self.navigate("all")

    def _make_page(self, key: str) -> Optional[Page]:
        if key in ("all", "favorites") or key in REGISTRY or key.startswith(TAG):
            return EntriesView(self.ctx, key)
        return PAGES[key](self.ctx) if key in PAGES else None

    def navigate(self, key: str, entry_id: Optional[str] = None):
        page = self.pages.get(key)
        if page is None:
            page = self._make_page(key)
            if page is None:
                return
            self.pages[key] = page
            self.stack.addWidget(page)
        self.stack.setCurrentWidget(page)
        self.sidebar.set_active(key)
        page.on_show(entry_id)

    def current_page(self) -> Optional[Page]:
        return self.stack.currentWidget()

    # ---------------------------------------------------------------- shortcuts routed to the entries view

    def _entries(self) -> Optional[EntriesView]:
        page = self.current_page()
        return page if isinstance(page, EntriesView) else None

    def new_entry(self, type_id: Optional[str] = None):
        """Start a new item of ``type_id``, of the current page's type, or a login."""
        page = self._entries()
        if type_id is None and page and page.spec:
            type_id = page.spec.type_id
        type_id = type_id or "credential"
        if page is None or page.spec is None or page.spec.type_id != type_id:
            self.navigate(type_id)
        self._entries().new_entry()

    def _edit(self):
        if self._entries():
            self._entries().edit_selected()

    def _delete(self):
        page = self._entries()
        if page and page.list.hasFocus():
            page.delete_selected()

    def copy_primary(self):
        if self._entries():
            self._entries().copy_primary()

    def focus_filter(self):
        if self._entries():
            self._entries().show_filter()
