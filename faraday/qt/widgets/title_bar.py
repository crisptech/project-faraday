"""The strip across the top of the window: vault name, search, lock and the window buttons."""

from PySide6.QtCore import QPoint, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (
    QAbstractButton, QFrame, QGridLayout, QHBoxLayout, QLabel, QMenu, QProgressBar, QPushButton, QWidget,
)

from .. import icons, theme
from ..design.components import keycap
from ..design.tokens import TITLE_BAR
from ..services import win_frame
from .common import icon_button


class WindowButton(QAbstractButton):
    """Minimise, maximise or close, drawn like the Windows ones."""

    def __init__(self, icon_name: str, name: str, on_click, closes: bool = False):
        super().__init__()
        self.icon_name, self.closes, self.hot = icon_name, closes, False
        self.setAccessibleName(name)
        self.setToolTip(name)
        self.setFocusPolicy(Qt.NoFocus)
        self.setFixedSize(46, TITLE_BAR - 1)
        self.clicked.connect(on_click)

    def sizeHint(self):
        return QSize(46, TITLE_BAR - 1)

    def enterEvent(self, event):
        self.update()

    leaveEvent = enterEvent

    def paintEvent(self, event):
        p = theme.current()
        painter = QPainter(self)
        color = p.text_muted
        if self.underMouse() or self.hot:
            painter.fillRect(self.rect(), QColor("#C42B1C" if self.closes else p.hover))
            color = "#FFFFFF" if self.closes else p.text
        painter.drawPixmap((self.width() - 14) // 2, (self.height() - 14) // 2, icons.pixmap(self.icon_name, color, 14))
        painter.end()


class Mark(QWidget):
    def __init__(self, size: int, parent=None):
        super().__init__(parent)
        self.setFixedSize(size, size)

    def paintEvent(self, event):
        painter = QPainter(self)
        icons.draw_mark(painter, QRectF(self.rect()), theme.current().accent)
        painter.end()


class TitleBar(QFrame):
    def __init__(self, window, ctx, open_palette, lock, open_generator):
        super().__init__(window)
        self._window, self.ctx = window, ctx
        self.setObjectName("TitleBar")
        self.setFixedHeight(TITLE_BAR)
        grid = QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(0)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(2, 1)

        left = QHBoxLayout()
        left.setContentsMargins(16, 0, 12, 0)
        left.setSpacing(6)
        left.addWidget(Mark(18))
        self.vault = QPushButton()
        self.vault.setObjectName("VaultName")
        self.vault.setLayoutDirection(Qt.RightToLeft)  # puts the arrow after the name
        self.vault.setIconSize(QSize(13, 13))
        self.vault.setAccessibleName("Vault menu")
        self.vault.clicked.connect(self._vault_menu)
        left.addWidget(self.vault)
        left.addStretch(1)
        grid.addLayout(left, 0, 0)

        self.search = QPushButton()
        self.search.setObjectName("Search")
        self.search.setCursor(Qt.PointingHandCursor)
        self.search.setAccessibleName("Search items and commands")
        self.search.setMinimumWidth(240)
        self.search.setFixedWidth(400)
        inner = QHBoxLayout(self.search)
        inner.setContentsMargins(10, 0, 8, 0)
        inner.setSpacing(8)
        self._glass = QLabel()
        hint = QLabel("Search or jump to")
        hint.setProperty("role", "muted")
        cap = keycap("Ctrl K")
        for w in (self._glass, hint, cap):
            w.setAttribute(Qt.WA_TransparentForMouseEvents)
        inner.addWidget(self._glass)
        inner.addWidget(hint, 1)
        inner.addWidget(cap, 0, Qt.AlignVCenter)
        self.search.clicked.connect(open_palette)
        grid.addWidget(self.search, 0, 1, Qt.AlignVCenter)

        right = QHBoxLayout()
        right.setContentsMargins(12, 0, 0, 0)
        right.setSpacing(2)
        right.addStretch(1)
        self.busy = QProgressBar()
        self.busy.setRange(0, 0)
        self.busy.setFixedWidth(60)
        self.busy.setAccessibleName("Saving")
        self.busy.hide()
        right.addWidget(self.busy)
        right.addSpacing(8)
        self.generate = icon_button("wand-sparkles", "Password generator (Ctrl+G)", open_generator)
        self.lock = icon_button("lock", "Lock vault (Ctrl+L)", lock)
        right.addWidget(self.generate)
        right.addWidget(self.lock)
        right.addSpacing(8)
        self.max_button = None
        if win_frame.supported():
            self.max_button = WindowButton("square", "Maximize", self.toggle_maximized)
            for b in (WindowButton("minus", "Minimize", window.showMinimized), self.max_button,
                      WindowButton("x", "Close", window.close, closes=True)):
                right.addWidget(b, 0, Qt.AlignTop)
        else:
            right.addSpacing(8)
        grid.addLayout(right, 0, 2)
        theme.bus.theme_changed.connect(self.restyle)
        ctx.service.busyChanged.connect(self.busy.setVisible)
        self.restyle()
        self.set_vault("")

    def restyle(self):
        p = theme.current()
        self.vault.setIcon(icons.icon("chevron-down", p.text_muted, 13))
        self._glass.setPixmap(icons.pixmap("search", p.text_muted, 14))

    def set_vault(self, name: str):
        """Show the open vault's name, or the bare strip while locked (empty name)."""
        self.vault.setText(name)
        for w in (self.vault, self.search, self.generate, self.lock):
            w.setVisible(bool(name))
        self.setProperty("locked", "false" if name else "true")
        theme.repolish(self)

    def _vault_menu(self):
        menu = QMenu(self)
        menu.addAction(icons.icon("lock", size=16), "Lock", lambda: self._window.lock("manual"))
        menu.addAction(icons.icon("vault", size=16), "Switch or create a vault", lambda: self._window.lock("switch_vault"))
        menu.addSeparator()
        menu.addAction(icons.icon("archive", size=16), "Backups", lambda: self.ctx.navigate("backups"))
        menu.addAction(icons.icon("upload", size=16), "Import and export", lambda: self.ctx.navigate("transfer"))
        menu.exec(self.vault.mapToGlobal(QPoint(0, self.vault.height() + 4)))
        menu.deleteLater()

    # ---------------------------------------------------------------- window behaviour

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.search.setFixedWidth(max(240, min(400, self.width() - 560)))

    def toggle_maximized(self):
        self._window.showNormal() if self._window.isMaximized() else self._window.showMaximized()

    def state_changed(self):
        if self.max_button is not None:
            zoomed = self._window.isMaximized()
            self.max_button.icon_name = "restore" if zoomed else "square"
            self.max_button.setAccessibleName("Restore" if zoomed else "Maximize")
            self.max_button.setToolTip("Restore" if zoomed else "Maximize")
            self.max_button.update()

    def set_max_hover(self, hot: bool):
        if self.max_button is not None and self.max_button.hot != hot:
            self.max_button.hot = hot
            self.max_button.update()

    def hit_test(self, pos: QPoint) -> int:
        """What Windows should treat this point (in window coordinates) as."""
        if not self.geometry().contains(pos):
            return win_frame.HTCLIENT
        child = self.childAt(self.mapFromParent(pos))
        if child is self.max_button:
            return win_frame.HTMAXBUTTON
        while child is not None and child is not self:
            if isinstance(child, QAbstractButton):
                return win_frame.HTCLIENT
            child = child.parentWidget()
        return win_frame.HTCAPTION
