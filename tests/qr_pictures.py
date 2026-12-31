"""Pictures of QR codes with made-up secrets, for the tests."""

import base64

import zxingcpp
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QImage, QPainter

SECRET = "JBSWY3DPEHPK3PXP"
LINK = f"otpauth://totp/Shop:ann%40example.com?secret={SECRET}&issuer=Shop"


def picture(text: str, scale: int = 5, quiet: bool = True) -> QImage:
    code = zxingcpp.create_barcode(text, zxingcpp.BarcodeFormat.QRCode)
    pixels = memoryview(code.to_image(scale=scale, add_quiet_zones=quiet))
    height, width = pixels.shape[:2]
    return QImage(pixels.tobytes(), width, height, width, QImage.Format_Grayscale8).copy()


def page(*images, background="#ffffff", size=(1200, 700), angle=0) -> QImage:
    """The pictures side by side on a page."""
    out = QImage(*size, QImage.Format_RGB32)
    out.fill(QColor(background))
    painter = QPainter(out)
    painter.setRenderHint(QPainter.SmoothPixmapTransform)
    step = size[0] / len(images)
    for i, image in enumerate(images):
        painter.resetTransform()
        painter.translate(step * (i + 0.5), size[1] / 2)
        painter.rotate(angle)
        painter.drawImage(-image.width() // 2, -image.height() // 2, image)
    painter.end()
    return out


def resized(image: QImage, factor: float) -> QImage:
    return image.scaled(int(image.width() * factor), int(image.height() * factor), Qt.KeepAspectRatio,
                        Qt.SmoothTransformation)


# ---------------------------------------------------------------- Google Authenticator exports

def varint(n: int) -> bytes:
    out = bytearray()
    while n > 0x7F:
        out.append(n & 0x7F | 0x80)
        n >>= 7
    return bytes(out + bytes([n]))


def message(*fields) -> bytes:
    out = b""
    for number, value in fields:
        if isinstance(value, int):
            out += varint(number << 3) + varint(value)
        else:
            value = value.encode() if isinstance(value, str) else value
            out += varint(number << 3 | 2) + varint(len(value)) + value
    return out


def account(secret=b"Hello!\xde\xad\xbe\xef", name="ann@example.com", issuer="Shop", algorithm=1, digits=1, kind=2):
    return message((1, secret), (2, name), (3, issuer), (4, algorithm), (5, digits), (6, kind))


def export(*accounts, size=1, index=0, batch=77) -> str:
    from urllib.parse import quote
    raw = message(*((1, a) for a in accounts), (2, 1), (3, size), (4, index), (5, batch))
    return "otpauth-migration://offline?data=" + quote(base64.b64encode(raw).decode(), safe="")
