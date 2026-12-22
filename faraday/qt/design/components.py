"""Painted pieces of the Faraday 4 look: letter tiles, the wire mesh, chips and page headers."""

from typing import Optional

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QPainter, QPen, QPixmap, QRadialGradient, QTransform
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget

from .. import icons, theme


def initial(title: str) -> str:
    """The letter on an item's tile: the first letter or digit of its title."""
    return next((ch for ch in title or "" if ch.isalnum()), "?").upper()


def paint_avatar(painter: QPainter, rect: QRectF, title: str, icon_name: str = "") -> None:
    """A rounded tile with the item's initial (or an icon), coloured by its title."""
    p = theme.current()
    tile, ink = (p.surface_alt, p.danger) if icon_name == "file-question" else p.avatar(title)
    painter.save()
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor(tile))
    radius = rect.width() * 0.24
    painter.drawRoundedRect(rect, radius, radius)
    if icon_name:
        size = round(rect.width() * 0.5)
        pm = icons.pixmap(icon_name, ink, size)
        painter.drawPixmap(QPointF(rect.center().x() - size / 2, rect.center().y() - size / 2), pm)
    else:
        font = QFont(painter.font())
        font.setPixelSize(max(9, round(rect.width() * 0.44)))
        font.setWeight(QFont.DemiBold)
        painter.setFont(font)
        painter.setPen(QColor(ink))
        painter.drawText(rect, Qt.AlignCenter, initial(title))
    painter.restore()


class Avatar(QWidget):
    def __init__(self, title: str, size: int = 34, icon_name: str = "", parent=None):
        super().__init__(parent)
        self.title, self.icon_name = title, icon_name
        self.setFixedSize(size, size)

    def paintEvent(self, event):
        painter = QPainter(self)
        paint_avatar(painter, QRectF(self.rect()), self.title, self.icon_name)
        painter.end()


class Mesh(QWidget):
    """The copper wire mesh behind the lock screen. It clears around the middle, where the form is."""

    CELL = 26

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self._cache: Optional[QPixmap] = None
        self._key = None

    def paintEvent(self, event):
        p = theme.current()
        ratio = self.devicePixelRatioF()
        key = (self.width(), self.height(), ratio, p.accent, p.bg)
        if key != self._key:
            self._key, self._cache = key, self._render(p, ratio)
        painter = QPainter(self)
        painter.drawPixmap(0, 0, self._cache)
        painter.end()

    def _render(self, p, ratio: float) -> QPixmap:
        cell = QPixmap(round(self.CELL * ratio), round(self.CELL * ratio))
        cell.setDevicePixelRatio(ratio)
        cell.fill(Qt.transparent)
        ink = QPainter(cell)
        ink.setRenderHint(QPainter.Antialiasing)
        half = self.CELL / 2
        ink.setPen(QPen(QColor(p.accent), 1.2))
        ink.drawLine(QPointF(0, half), QPointF(self.CELL, half))
        ink.drawLine(QPointF(half, 0), QPointF(half, self.CELL))
        ink.setPen(Qt.NoPen)
        ink.setBrush(QColor(p.accent))
        ink.drawEllipse(QPointF(half, half), 2, 2)
        ink.end()

        out = QPixmap(round(self.width() * ratio), round(self.height() * ratio))
        out.setDevicePixelRatio(ratio)
        out.fill(Qt.transparent)
        painter = QPainter(out)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        brush = QBrush(cell)
        brush.setTransform(QTransform().rotate(45).scale(1 / ratio, 1 / ratio))
        painter.fillRect(self.rect(), brush)
        fade = QRadialGradient(QPointF(0.5, 0.5), 0.62)
        fade.setCoordinateMode(QRadialGradient.ObjectBoundingMode)
        strength = 0.34 if p.dark else 0.38
        fade.setColorAt(0.42, QColor(0, 0, 0, 0))
        fade.setColorAt(1.0, QColor(0, 0, 0, round(255 * strength)))
        painter.setCompositionMode(QPainter.CompositionMode_DestinationIn)
        painter.fillRect(self.rect(), QBrush(fade))
        painter.end()
        return out


def chip(text: str, kind: str = "true") -> QLabel:
    """A small rounded label. ``kind`` is "true" for plain or "tag" for an accent-coloured one."""
    lbl = QLabel(text)
    lbl.setProperty("chip", kind)
    lbl.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Maximum)
    return lbl


def keycap(text: str) -> QLabel:
    lbl = QLabel(text)
    lbl.setProperty("role", "kbd")
    lbl.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Maximum)
    return lbl


def page_header(title: str, subtitle: str = "", *actions: QWidget, back=None):
    """Large title with a line under it and buttons on the right. Returns (layout, subtitle label).

    ``back`` is an optional (text, callback) pair for a link above the title to the page this one belongs to."""
    row = QHBoxLayout()
    row.setSpacing(theme.SPACE["sm"])
    text = QVBoxLayout()
    text.setSpacing(2)
    if back:
        link = QPushButton(back[0])
        link.setProperty("variant", "link")
        link.setCursor(Qt.PointingHandCursor)
        theme.follow(link, lambda w: w.setIcon(icons.icon("chevron-left", theme.current().accent_text, 14)))
        link.setIcon(icons.icon("chevron-left", theme.current().accent_text, 14))
        link.clicked.connect(lambda: back[1]())
        text.addWidget(link, 0, Qt.AlignLeft)
    heading = QLabel(title)
    heading.setProperty("role", "title")
    text.addWidget(heading)
    sub = QLabel(subtitle)
    sub.setProperty("role", "muted")
    sub.setWordWrap(True)
    text.addWidget(sub)
    row.addLayout(text, 1)
    for widget in actions:
        row.addWidget(widget, 0, Qt.AlignBottom)
    return row, sub


class ElidedLabel(QLabel):
    """A single-line label that shortens its text with an ellipsis instead of forcing its parent wider."""

    def __init__(self, text: str = "", role: str = "", parent=None):
        super().__init__(text, parent)
        if role:
            self.setProperty("role", role)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.setMinimumWidth(20)

    def minimumSizeHint(self):
        return QSize(20, super().minimumSizeHint().height())

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setPen(self.palette().color(self.foregroundRole()))
        painter.drawText(self.contentsRect(), int(self.alignment() | Qt.AlignVCenter),
                         self.fontMetrics().elidedText(self.text(), Qt.ElideRight, self.contentsRect().width()))
        painter.end()


class Clickable(QFrame):
    """A frame that acts like a button: click, Enter or Space emits ``activated``."""

    activated = Signal()

    def __init__(self, accessible: str = "", parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WA_Hover)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.TabFocus)
        if accessible:
            self.setAccessibleName(accessible)

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.underMouse() or self.hasFocus():
            p = theme.current()
            painter = QPainter(self)
            painter.setRenderHint(QPainter.Antialiasing)
            painter.setPen(QPen(QColor(p.accent), 1) if self.hasFocus() else Qt.NoPen)
            painter.setBrush(QColor(p.hover))
            painter.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 8, 8)
            painter.end()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self.rect().contains(event.position().toPoint()):
            self.activated.emit()
            return
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            self.activated.emit()
            return
        super().keyPressEvent(event)
