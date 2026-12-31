"""A two-factor code that keeps itself up to date, with a ring that shows the seconds left."""

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QHBoxLayout, QWidget

from ... import totp
from .. import theme
from .common import label


class CountdownRing(QWidget):
    """Seconds left in the current code period, drawn as a shrinking ring."""

    def __init__(self, period: int, parent=None):
        super().__init__(parent)
        self.period, self.left = period, period
        self.setFixedSize(22, 22)

    def set_left(self, left: int):
        self.left = left
        self.setAccessibleName(f"{left} seconds left")
        self.update()

    def paintEvent(self, event):
        p = theme.current()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(self.rect()).adjusted(2.5, 2.5, -2.5, -2.5)
        painter.setPen(QPen(QColor(p.border), 2.5))
        painter.drawEllipse(rect)
        pen = QPen(QColor(p.danger if self.left <= 5 else p.accent), 2.5)
        pen.setCapStyle(Qt.RoundCap)
        painter.setPen(pen)
        painter.drawArc(rect, 90 * 16, int(360 * 16 * self.left / self.period))
        painter.end()


class LiveCode(QWidget):
    def __init__(self, params: totp.TotpParams, parent=None):
        super().__init__(parent)
        self.params = params
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        self.code = label("", "code", selectable=True)
        row.addWidget(self.code)
        row.addSpacing(10)
        self.ring = CountdownRing(params.period)
        row.addWidget(self.ring)
        self.seconds = label("", "small")
        row.addSpacing(4)
        row.addWidget(self.seconds)
        row.addStretch(1)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(1000)
        self.tick()

    def value(self) -> str:
        return totp.code(self.params)

    def tick(self):
        value = self.value()
        half = len(value) // 2
        self.code.setText(f"{value[:half]} {value[half:]}")
        left = totp.seconds_left(self.params)
        self.ring.set_left(left)
        self.seconds.setText(f"{left} s")
