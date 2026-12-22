"""The application icon: three layers (operating system, Grid Infrastructure, database software) being stacked."""
from __future__ import annotations

from PySide6.QtCore import QByteArray, Qt
from PySide6.QtGui import QIcon, QImage, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)

SVG = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 256 256"><defs><linearGradient id="g" x1="0" y1'
       '="0" x2="1" y2="1"><stop offset="0" stop-color="#453F3A"/><stop offset="1" stop-color="#1F1C1A"/></l'
       'inearGradient></defs><rect x="8" y="8" width="240" height="240" rx="56" fill="url(#g)"/><path d="M40'
       ' 168 L128 126 L216 168 L216 186 L128 228 L40 186 Z" fill="#2F6670"/><path d="M128 126 L216 168 L128 '
       '210 L40 168 Z" fill="#4C8C97" stroke="#4C8C97" stroke-width="6" stroke-linejoin="round"/><path d="M4'
       '0 128 L128 86 L216 128 L216 146 L128 188 L40 146 Z" fill="#8A5A14"/><path d="M128 86 L216 128 L128 1'
       '70 L40 128 Z" fill="#D9A441" stroke="#D9A441" stroke-width="6" stroke-linejoin="round"/><path d="M40'
       ' 76 L128 34 L216 76 L216 94 L128 136 L40 94 Z" fill="#AA3A2B"/><path d="M128 34 L216 76 L128 118 L40'
       ' 76 Z" fill="#E0604C" stroke="#E0604C" stroke-width="6" stroke-linejoin="round"/></svg>')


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
