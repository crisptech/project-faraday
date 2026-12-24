"""
A one-page PDF to print: where the vault is, how to open it, and empty lines for
the master password to be written on by hand. It is given the vault's path and
nothing else, so no password and no item can end up in it.
"""

import os
from datetime import date
from typing import List, Tuple

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QLocale, QMarginsF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPageLayout, QPageSize, QPainter, QPdfWriter, QPen
from PySide6.QtWidgets import QApplication

from ... import __version__
from ...vault.atomic import atomic_write_bytes
from .. import theme

DOWNLOAD = "github.com/crisptech/project-faraday"
INK, MUTED, LINE = QColor("#1b1a19"), QColor("#5c5853"), QColor("#8d8780")

# (style, text). "write" is an empty line to write on, with its label.
Block = Tuple[str, str]


def content(vault_path: str, today: date) -> List[Block]:
    vault_path = os.path.abspath(vault_path)
    name, folder = os.path.basename(vault_path), os.path.dirname(vault_path)
    return [
        ("title", "Faraday emergency sheet"),
        ("body", "This page is for you, or someone you trust, if this PC is lost, broken or out of reach. "
                 "Fill in the lines by hand and keep the page somewhere safe, away from the PC."),
        ("heading", "Write by hand"),
        ("write", "Master password"),
        ("write", ""),
        ("write", "Where the backup is (USB drive, safe, person)"),
        ("write", "Who to ask for help"),
        ("heading", "Where the vault is"),
        ("fact", f"File\t{name}"),
        ("fact", f"Folder\t{folder}"),
        ("fact", f"Documents\t{name}.attachments, in the same folder"),
        ("fact", f"Snapshots\t{name}.backups, in the same folder"),
        ("heading", "How to open it"),
        ("step", f"1.\tOn a Windows PC, download Faraday from {DOWNLOAD} (under Releases) and install it."),
        ("step", f"2.\tCopy {name} from the backup to that PC, with the folder {name}.attachments beside it. "
                 "Without that folder the documents are missing."),
        ("step", "3.\tStart Faraday, choose \"Open another vault file\" and pick the copy."),
        ("step", "4.\tType the master password exactly as written: capitals, spaces and symbols count."),
        ("heading", "Good to know"),
        ("body", "Nobody can reset the master password, including the makers of Faraday. Anyone who has both this page "
                 "and the vault file can open it, so keep them apart. If you change the master password, "
                 "cross out the old one here. An older backup still opens with the password it was made with."),
        ("small", f"Made on {today.strftime('%d %B %Y').lstrip('0')} with Faraday {__version__}. "
                  "Faraday does not put your master password or any item in this file."),
    ]


def _page_size() -> QPageSize:
    imperial = QLocale.system().measurementSystem() == QLocale.MeasurementSystem.ImperialUSSystem
    return QPageSize(QPageSize.PageSizeId.Letter if imperial else QPageSize.PageSizeId.A4)


def render(vault_path: str, today: date) -> bytes:
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    pdf = QPdfWriter(buffer)
    pdf.setResolution(300)
    pdf.setPageLayout(QPageLayout(_page_size(), QPageLayout.Orientation.Portrait, QMarginsF(20, 16, 20, 14),
                                  QPageLayout.Unit.Millimeter))
    pdf.setTitle("Faraday emergency sheet")
    pdf.setCreator("Faraday")
    painter = QPainter(pdf)
    try:
        blocks = content(vault_path, today)
        scale = 1.0
        while _draw(painter, pdf, blocks, scale, paint=False) > pdf.height() and scale > 0.6:
            scale -= 0.04  # a very long folder name must not push the last lines off the page
        _draw(painter, pdf, blocks, scale, paint=True)
    finally:
        painter.end()
    buffer.close()
    return bytes(data)


def _draw(painter: QPainter, pdf: QPdfWriter, blocks: List[Block], scale: float, paint: bool) -> float:
    """Lay the page out, and draw it if ``paint``. Returns the height it takes."""
    mm = pdf.resolution() / 25.4 * scale
    width, y = float(pdf.width()), 0.0

    def text(value: str, points: float, x: float = 0.0, color: QColor = INK, bold: bool = False) -> float:
        font = QFont(theme.ui_font_family(QApplication.instance()))
        font.setPointSizeF(points * scale)
        font.setWeight(QFont.Weight.DemiBold if bold else QFont.Weight.Normal)
        painter.setFont(font)
        painter.setPen(color)
        flags = Qt.TextFlag.TextWrapAnywhere if os.sep in value else Qt.TextFlag.TextWordWrap
        area = QRectF(x, y, width - x, 10000)
        used = painter.boundingRect(area, int(flags), value)
        if paint:
            painter.drawText(QRectF(x, y, width - x, used.height() + 4), int(flags), value)
        return used.height()

    for style, value in blocks:
        if style == "title":
            y += text(value, 24, bold=True) + 2 * mm
        elif style == "heading":
            y += 6 * mm
            y += text(value, 13, bold=True) + 1.5 * mm
        elif style == "write":
            if value:
                y += 1 * mm
                y += text(value, 9.5, color=MUTED)
            y += 10 * mm
            if paint:
                painter.setPen(QPen(LINE, 0.25 * mm))
                painter.drawLine(0, round(y), round(width), round(y))
            y += 1 * mm
        elif style in ("fact", "step"):
            first, rest = value.split("\t", 1)
            text(first, 10.5, color=MUTED)
            y += text(rest, 10.5, (26 if style == "fact" else 6) * mm) + 1.2 * mm
        else:
            small = style == "small"
            y += 5 * mm if small else 0
            y += text(value, 8.5 if small else 10.5, color=MUTED if small else INK) + 1 * mm
    return y


def save(path: str, vault_path: str) -> None:
    atomic_write_bytes(path, render(vault_path, date.today()))
