"""Painted pieces of the Faraday 4 look: letter tiles, the wire mesh, chips and page headers."""

from typing import Optional

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QPainter, QPen, QPixmap, QRadialGradient, QTransform
from PySide6.QtWidgets import (
    QAbstractButton, QHBoxLayout, QLabel, QLayout, QPushButton, QSizePolicy, QVBoxLayout, QWidget,
)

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
        self.setTextFormat(Qt.PlainText)

    def minimumSizeHint(self):
        return QSize(20, super().minimumSizeHint().height())

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setPen(self.palette().color(self.foregroundRole()))
        painter.drawText(self.contentsRect(), int(self.alignment() | Qt.AlignVCenter),
                         self.fontMetrics().elidedText(self.text(), Qt.ElideRight, self.contentsRect().width()))
        painter.end()


class WrappedText(QLabel):
    """Selectable text that wraps, and breaks a word that is wider than the space there is, such as a long
    address or password, instead of making the page wider. A broken word is drawn here and cannot be selected."""

    BREAK = int(Qt.TextWrapAnywhere | Qt.AlignLeft | Qt.AlignVCenter)

    def __init__(self, text: str = "", role: str = "value", parent=None):
        super().__init__(parent)
        self._measured, self._widest, self._heights = None, 0, {}
        self.setProperty("role", role)
        self.setTextFormat(Qt.PlainText)
        self.setWordWrap(True)
        self.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.setText(text)

    def _breaks(self, width: int) -> bool:
        key = (self.text(), self.font().key())
        if key != self._measured:  # layouts ask about a hundred times for every item shown
            measure = self.fontMetrics().horizontalAdvance
            self._measured, self._heights = key, {}
            self._widest = max((measure(word) for word in key[0].split()), default=0)
        return self._widest > width

    def minimumSizeHint(self):
        return QSize(40, super().minimumSizeHint().height())

    def heightForWidth(self, width):
        broken = self._breaks(width)
        if width not in self._heights:
            self._heights[width] = (
                self.fontMetrics().boundingRect(QRect(0, 0, width, 100000), self.BREAK, self.text()).height()
                if broken and width > 0 else super().heightForWidth(width))
        return self._heights[width]

    def paintEvent(self, event):
        broken = self._breaks(self.contentsRect().width())
        if broken == bool(self.textInteractionFlags()):
            self.setTextInteractionFlags(Qt.NoTextInteraction if broken else Qt.TextSelectableByMouse)
        if not broken:
            return super().paintEvent(event)
        painter = QPainter(self)
        painter.setPen(self.palette().color(self.foregroundRole()))
        painter.drawText(self.contentsRect(), self.BREAK, self.text())
        painter.end()


class FlowLayout(QLayout):
    """Items side by side, continuing on the next line when the width runs out."""

    def __init__(self, parent=None, spacing: int = 6):
        super().__init__(parent)
        self._items = []
        self.setContentsMargins(0, 0, 0, 0)
        self.setSpacing(spacing)

    def addItem(self, item):
        self._items.append(item)

    def count(self):
        return len(self._items)

    def itemAt(self, index):
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index):
        return self._items.pop(index) if 0 <= index < len(self._items) else None

    def expandingDirections(self):
        return Qt.Orientations(Qt.Orientation(0))

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self._place(QRect(0, 0, width, 0), False)

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._place(rect, True)

    def sizeHint(self):
        sizes = [i.sizeHint() for i in self._items if not i.isEmpty()]
        return QSize(sum(s.width() for s in sizes) + self.spacing() * max(0, len(sizes) - 1),
                     max((s.height() for s in sizes), default=0))

    def minimumSize(self):
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        return size

    def _place(self, rect: QRect, move: bool) -> int:
        """Lay the items out in ``rect`` and return the height they need."""
        lines, line, used = [], [], 0
        for item in self._items:
            if item.isEmpty():
                continue
            size = item.sizeHint()
            if line and used + size.width() > rect.width():
                lines.append(line)
                line, used = [], 0
            line.append((item, size))
            used += size.width() + self.spacing()
        if line:
            lines.append(line)
        y = rect.top()
        for line in lines:
            x, height = rect.left(), max(size.height() for _i, size in line)
            for item, size in line:
                if move:
                    item.setGeometry(QRect(QPoint(x, y + (height - size.height()) // 2), size))
                x += size.width() + self.spacing()
            y += height + self.spacing()
        return max(0, y - self.spacing() - rect.top()) if lines else 0


class Clickable(QAbstractButton):
    """A whole row or card that acts as one button: click, Enter or Space emits ``activated``."""

    activated = Signal()

    def __init__(self, accessible: str = "", parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WA_Hover)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.TabFocus)
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred)  # buttons are a fixed size otherwise
        self.clicked.connect(lambda: self.activated.emit())
        if accessible:
            self.setAccessibleName(accessible)

    def paintEvent(self, event):
        if self.underMouse() or self.hasFocus():
            p = theme.current()
            painter = QPainter(self)
            painter.setRenderHint(QPainter.Antialiasing)
            painter.setPen(QPen(QColor(p.accent), 1) if self.hasFocus() else Qt.NoPen)
            painter.setBrush(QColor(p.hover))
            painter.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 8, 8)
            painter.end()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            self.click()
            return
        super().keyPressEvent(event)


class Swatch(QAbstractButton):
    """A round colour to pick. The chosen one has a ring, the one with keyboard focus a box."""

    def __init__(self, name: str, color: str, parent=None):
        super().__init__(parent)
        self.color = color
        self.setCheckable(True)
        self.setAttribute(Qt.WA_Hover)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip(name)
        self.setAccessibleName(f"Accent colour {name}")
        self.setFixedSize(32, 32)

    def paintEvent(self, event):
        p = theme.current()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        middle = QPointF(16, 16)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(self.color))
        painter.drawEllipse(middle, 9, 9)
        painter.setBrush(Qt.NoBrush)
        if self.isChecked() or self.underMouse():
            painter.setPen(QPen(QColor(p.text if self.isChecked() else p.text_muted), 2))
            painter.drawEllipse(middle, 12, 12)
        if self.hasFocus():
            painter.setPen(QPen(QColor(p.accent_text), 1.5))
            painter.drawRoundedRect(QRectF(1, 1, 30, 30), 8, 8)
        painter.end()
