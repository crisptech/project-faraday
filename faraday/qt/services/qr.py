"""
Read QR codes from a picture, on this PC only.

A picture is untrusted: its kind is taken from its first bytes, and its size is
checked before it is decoded. What a code says is a secret, so it never goes
into an error message or the log.
"""

import os
from typing import List

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, Qt
from PySide6.QtGui import QImage, QImageReader, QPainter

EXTENSIONS = (".png", ".jpg", ".jpeg", ".bmp", ".webp", ".gif")
PHONE = (".heic", ".heif")  # Qt cannot read these, so they get a message that says what to do
MAX_BYTES = 20 * 1024 * 1024
MAX_PIXELS = 50_000_000


class PictureError(ValueError):
    """The picture cannot be read. The text is for the user and never holds what is in the picture."""


def is_picture(path: str) -> bool:
    return os.path.splitext(path)[1].lower() in EXTENSIONS + PHONE


def _kind(head: bytes) -> str:
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if head.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if head.startswith((b"GIF87a", b"GIF89a")):
        return "gif"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "webp"
    if head.startswith(b"BM"):
        return "bmp"
    return ""


def load(path: str) -> QImage:
    """The picture in ``path``. Raises PictureError when it is too large, damaged or of another kind."""
    name = os.path.basename(path)
    try:
        with open(path, "rb") as fh:
            raw = fh.read(MAX_BYTES + 1)
    except OSError:
        raise PictureError(f"{name} could not be opened.")
    if len(raw) > MAX_BYTES:
        raise PictureError(f"{name} is larger than 20 MB. Crop it to the QR code and try again.")
    if raw[4:8] == b"ftyp" or path.lower().endswith(PHONE):
        raise PictureError(f"{name} is a HEIC photo, the kind iPhones save, and Faraday cannot read those. Save it as "
                           "JPEG or PNG first, or open it, take a screenshot of the QR code and paste that.")
    kind = _kind(raw[:16])
    if not kind:
        raise PictureError(f"{name} is not a PNG, JPEG, BMP, WebP or GIF picture. Save it as PNG or JPEG first.")
    data = QByteArray(raw)
    buffer = QBuffer(data)
    buffer.open(QIODevice.ReadOnly)
    reader = QImageReader(buffer, QByteArray(kind.encode()))
    reader.setAutoDetectImageFormat(False)
    size = reader.size()
    if size.isValid() and size.width() * size.height() > MAX_PIXELS:
        raise PictureError(f"{name} has more than 50 megapixels. Crop it to the QR code and try again.")
    image = reader.read() if size.isValid() else QImage()
    if image.isNull():
        raise PictureError(f"{name} is damaged and cannot be read.")
    return image


def _scan(image: QImage) -> List[str]:
    import zxingcpp  # only when needed, so Faraday starts as fast as before
    image = image.convertToFormat(QImage.Format_Grayscale8)
    width, height, line = image.width(), image.height(), image.bytesPerLine()
    raw = bytes(image.constBits())
    if line != width:
        raw = b"".join(raw[y * line:y * line + width] for y in range(height))
    found = zxingcpp.read_barcodes(memoryview(raw).cast("B", (height, width)), formats=zxingcpp.BarcodeFormat.QRCode,
                                   text_mode=zxingcpp.TextMode.Plain)
    return list(dict.fromkeys(code.text for code in found if code.text))


def _flat(image: QImage) -> QImage:
    """Without see-through parts, which would count as black."""
    if not image.hasAlphaChannel():
        return image
    out = QImage(image.size(), QImage.Format_RGB32)
    out.fill(Qt.white)
    painter = QPainter(out)
    painter.drawImage(0, 0, image)
    painter.end()
    return out


def read(image: QImage) -> List[str]:
    """What the QR codes in ``image`` say, each once. Empty if there is none."""
    if image.isNull() or image.width() * image.height() > MAX_PIXELS:
        raise PictureError("The picture has more than 50 megapixels. Crop it to the QR code and try again.")
    try:
        return _scan(_flat(image))
    except ImportError:
        raise PictureError("This installation has no QR code reader. Install it with: pip install zxing-cpp")
    except (MemoryError, RuntimeError):
        raise PictureError("The picture could not be read.")
