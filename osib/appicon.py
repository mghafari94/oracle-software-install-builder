"""The application icon: an install arrow landing on a database."""
from __future__ import annotations

from PySide6.QtCore import QByteArray, Qt
from PySide6.QtGui import QIcon, QImage, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)

SVG = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 256 256"><defs><linearGradient id="g" x1="0" y1'
       '="0" x2="1" y2="1"><stop offset="0" stop-color="#C04A39"/><stop offset="1" stop-color="#8C2F23"/></l'
       'inearGradient></defs><rect x="8" y="8" width="240" height="240" rx="56" fill="url(#g)"/><path d="M54'
       ' 150 V196 C54 212 87 226 128 226 S202 212 202 196 V150" fill="#F5F4F2"/><ellipse cx="128" cy="150" r'
       'x="74" ry="28" fill="#FFFFFF" stroke="#D4CFCA" stroke-width="5"/><path d="M54 178 C54 194 87 208 128'
       ' 208 S202 194 202 178" fill="none" stroke="#AA3A2B" stroke-width="9"/><path d="M106 36 H150 V88 H182'
       ' L128 146 L74 88 H106 Z" fill="#FFD27A" stroke="#FFD27A" stroke-width="10" stroke-linejoin="round"/>'
       '</svg>')


def image(size: int) -> QImage:
    img = QImage(size, size, QImage.Format_ARGB32)
    img.fill(Qt.transparent)
    painter = QPainter(img)
    painter.setRenderHint(QPainter.Antialiasing)
    QSvgRenderer(QByteArray(SVG.encode())).render(painter)
    painter.end()
    return img


def pixmap(size: int = 88) -> QPixmap:
    return QPixmap.fromImage(image(size))


def icon() -> QIcon:
    """Drawn at every size Windows asks for, so no data file has to be packed into the executable."""
    out = QIcon()
    for size in SIZES:
        out.addPixmap(pixmap(size))
    return out
