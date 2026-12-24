"""
Lucide icons (ISC, see resources/icons/lucide/LICENSE-lucide.txt), recoloured
to the theme and cached per (name, colour, size).
"""

import os
import tempfile
from functools import lru_cache
from typing import Optional

from PySide6.QtCore import QByteArray, QRectF, QSize, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

RESOURCES = os.path.join(os.path.dirname(__file__), "resources")
ICON_DIR = os.path.join(RESOURCES, "icons", "lucide")


@lru_cache(maxsize=None)
def _svg_source(name: str) -> Optional[str]:
    path = os.path.join(ICON_DIR, f"{name}.svg")
    try:
        with open(path, encoding="utf-8") as fh:
            return fh.read()
    except OSError:
        return None


@lru_cache(maxsize=512)
def _pixmap(name: str, color: str, size: int, ratio: float, stroke: float, fill: bool = False) -> QPixmap:
    source = _svg_source(name) or _svg_source("file-question") or ""
    source = source.replace("currentColor", color).replace('stroke-width="2"', f'stroke-width="{stroke}"')
    if fill:
        source = source.replace('fill="none"', f'fill="{color}"', 1)
    renderer = QSvgRenderer(QByteArray(source.encode("utf-8")))
    pm = QPixmap(round(size * ratio), round(size * ratio))
    pm.fill(Qt.transparent)
    painter = QPainter(pm)
    painter.setRenderHint(QPainter.Antialiasing)
    renderer.render(painter, QRectF(0, 0, pm.width(), pm.height()))
    painter.end()
    pm.setDevicePixelRatio(ratio)
    return pm


def _ratio() -> float:
    from PySide6.QtGui import QGuiApplication
    app = QGuiApplication.instance()
    return app.devicePixelRatio() if app else 1.0


def pixmap(name: str, color: Optional[str] = None, size: int = 18, stroke: float = 1.75,
           fill: bool = False) -> QPixmap:
    from . import theme
    return _pixmap(name, color or theme.current().text, size, max(1.0, _ratio()), stroke, fill)


def icon(name: str, color: Optional[str] = None, size: int = 18, fill: bool = False,
         gap: int = 0) -> QIcon:
    """``gap`` adds that much empty space to the right, for buttons whose text follows the icon."""
    from . import theme
    p = theme.current()
    ic = QIcon()
    for ink, mode in ((color or p.text, QIcon.Normal), (p.text_muted, QIcon.Disabled)):
        pm = pixmap(name, ink, size, fill=fill)
        ic.addPixmap(_padded(pm, gap) if gap else pm, mode)
    return ic


def _padded(pm: QPixmap, gap: int) -> QPixmap:
    ratio = pm.devicePixelRatio()
    out = QPixmap(pm.width() + round(gap * ratio), pm.height())
    out.setDevicePixelRatio(ratio)
    out.fill(Qt.transparent)
    painter = QPainter(out)
    painter.drawPixmap(0, 0, pm)
    painter.end()
    return out


_files = {}


def icon_file(name: str, color: str, size: int = 12) -> str:
    """A PNG on disk for stylesheet ``url()`` use (e.g. the checkbox tick)."""
    key = (name, color, size)
    if key not in _files:
        directory = os.path.join(tempfile.gettempdir(), "faraday-qt-icons")
        os.makedirs(directory, exist_ok=True)
        path = os.path.join(directory, f"{name}-{color.lstrip('#')}-{size}.png")
        _pixmap(name, color, size, 2.0, 3.0).save(path, "PNG")
        _files[key] = path
    return _files[key]


def draw_mark(painter: QPainter, rect: QRectF, color: str) -> None:
    """The Faraday mark: a wire cage with one cell filled, safe in the middle."""
    from PySide6.QtCore import QLineF
    from PySide6.QtGui import QColor, QPen
    painter.save()
    painter.setRenderHint(QPainter.Antialiasing)
    unit = rect.width() / 32
    painter.translate(rect.topLeft())
    pen = QPen(QColor(color), max(1.0, 2 * unit))
    pen.setCapStyle(Qt.FlatCap)
    painter.setPen(pen)
    painter.setBrush(Qt.NoBrush)
    painter.drawRoundedRect(QRectF(3 * unit, 3 * unit, 26 * unit, 26 * unit), 6 * unit, 6 * unit)
    for at in (11.7, 20.3):
        painter.drawLine(QLineF(at * unit, 3 * unit, at * unit, 29 * unit))
        painter.drawLine(QLineF(3 * unit, at * unit, 29 * unit, at * unit))
    painter.fillRect(QRectF(11.7 * unit, 11.7 * unit, 8.6 * unit, 8.6 * unit), QColor(color))
    painter.restore()


def mark_pixmap(size: int, color: Optional[str] = None) -> QPixmap:
    from . import theme
    ratio = max(1.0, _ratio())
    pm = QPixmap(round(size * ratio), round(size * ratio))
    pm.setDevicePixelRatio(ratio)
    pm.fill(Qt.transparent)
    painter = QPainter(pm)
    draw_mark(painter, QRectF(0, 0, size, size), color or theme.current().accent)
    painter.end()
    return pm


def brand_pixmap(size: int) -> QPixmap:
    """The app icon: the mark in copper on a graphite tile, so it reads on light and dark taskbars."""
    from PySide6.QtGui import QColor, QPainterPath
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    painter = QPainter(pm)
    painter.setRenderHint(QPainter.Antialiasing)
    path = QPainterPath()
    path.addRoundedRect(QRectF(0, 0, size, size), size * 0.22, size * 0.22)
    painter.fillPath(path, QColor("#201D1A"))
    inset = size * (0.12 if size >= 32 else 0.04)
    draw_mark(painter, QRectF(inset, inset, size - 2 * inset, size - 2 * inset), "#DE8F5F")
    painter.end()
    return pm


_app_icon = None


def app_icon() -> QIcon:
    global _app_icon
    if _app_icon is None:
        _app_icon = QIcon()
        for size in (16, 20, 24, 32, 40, 48, 64, 128, 256):
            _app_icon.addPixmap(brand_pixmap(size))
    return _app_icon


def clear_cache() -> None:
    _pixmap.cache_clear()


ICON_SIZE = QSize(18, 18)
