"""Tile widgets: coloured action tiles, selectable choice tiles, cards with a coloured head and counters."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QListWidget, QPushButton, QSizePolicy, QVBoxLayout,
                               QWidget)
from shiboken6 import isValid

from . import icons
from .theme import COLORS


def _label(text: str, name: str, wrap: bool = False) -> QLabel:
    lab = QLabel(text)
    lab.setObjectName(name)
    lab.setWordWrap(wrap)
    lab.setAttribute(Qt.WA_TransparentForMouseEvents)
    return lab


def blend(colour: str, base: str, amount: float) -> str:
    """``amount`` of colour mixed into base; used to fade what is not selected."""
    a, b = (int(colour[i:i + 2], 16) for i in (1, 3, 5)), (int(base[i:i + 2], 16) for i in (1, 3, 5))
    return "#%02X%02X%02X" % tuple(round(x * amount + y * (1 - amount)) for x, y in zip(a, b))


class Tile(QPushButton):
    """A large coloured button with an icon, a title, a line of text and a status badge."""

    def __init__(self, title: str, text: str, glyph: str, colour: str, big: bool = False) -> None:
        super().__init__()
        self.setObjectName("tile")
        self.setCursor(Qt.PointingHandCursor)
        self.setAccessibleName(title)
        self.colour = colour
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 12, 16, 12)
        top = QHBoxLayout()
        if glyph:
            g = QLabel()
            g.setPixmap(icons.pixmap(glyph, 40, "#FFFFFF"))
            g.setAttribute(Qt.WA_TransparentForMouseEvents)
            top.addWidget(g)
        top.addStretch()
        self.badge = _label("", "tile_status")
        self.badge.hide()
        top.addWidget(self.badge)
        lay.addLayout(top)
        lay.addStretch()
        self.head = _label(title, "version" if big else "tile_title")
        self.sub = _label(text, "tile_text", True)
        lay.addWidget(self.head)
        lay.addWidget(self.sub)
        self.mode = "light"
        self.toggled.connect(lambda _on: self.recolor(self.mode))
        self.height_px, self.width_px = (140, 110) if big else (160, 220)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def set_status(self, text: str) -> None:
        self.badge.setText(text)
        self.badge.setVisible(bool(text))

    def recolor(self, mode: str) -> None:
        self.mode = mode
        c = COLORS[mode]
        tone = c[self.colour]
        faded = self.isCheckable() and not self.isChecked()       # the home tiles are never faded
        fill = blend(tone, c["card"], 0.12) if faded else tone
        edge = blend(tone, c["card"], 0.35) if faded else "rgba(255,255,255,0.12)"
        self.setStyleSheet("QPushButton#tile { min-height: %dpx; min-width: %dpx; padding: 0; }"
                           "QPushButton#tile { background: %s; border: 1px solid %s; }"
                           "QPushButton#tile:hover { border: 2px solid %s; }"
                           "QPushButton#tile:checked { border: 4px solid %s; }"
                           % (self.height_px, self.width_px, fill, edge, tone, c["text"]))
        for label in (self.head, self.sub):
            label.setStyleSheet("color: %s;" % c["muted"] if faded else "")


class ChoiceTile(QPushButton):
    """One option of a TileGroup: outlined while free, filled with its colour once selected."""

    def __init__(self, title: str, text: str, glyph: str, colour: str) -> None:
        super().__init__()
        self.setObjectName("tile")
        self.setProperty("choice", True)
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setAccessibleName(title)
        self.glyph, self.colour, self.mode = glyph, colour, "light"
        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 10, 14, 10)
        lay.setSpacing(12)
        self.picture = QLabel()
        self.picture.setAttribute(Qt.WA_TransparentForMouseEvents)
        lay.addWidget(self.picture)
        words = QVBoxLayout()
        words.setSpacing(2)
        self.head = _label(title, "card_title")
        self.sub = _label(text, "section_hint", True)
        words.addStretch()
        words.addWidget(self.head)
        if text:
            words.addWidget(self.sub)
        words.addStretch()
        lay.addLayout(words, 1)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.text, self.reason = text, ""
        self.toggled.connect(lambda _on: self._paint())

    def set_reason(self, reason: str, detail: str = "") -> None:
        """An option that cannot work here is greyed out and says why; an empty reason frees it."""
        self.reason = reason
        self.sub.setText(reason or self.text)
        if reason and not self.text:
            self.layout().itemAt(1).layout().insertWidget(2, self.sub)
        self.sub.setVisible(bool(reason or self.text))
        self.setToolTip(detail)
        self.setEnabled(not reason)
        self.setCursor(Qt.ForbiddenCursor if reason else Qt.PointingHandCursor)
        self._paint()

    def recolor(self, mode: str) -> None:
        self.mode = mode
        self._paint()

    def changeEvent(self, event) -> None:  # noqa: N802 - Qt name
        super().changeEvent(event)
        if event.type() == event.Type.EnabledChange:
            self._paint()

    def _paint(self) -> None:
        c = COLORS[self.mode]
        on, live = self.isChecked(), self.isEnabled()
        if not live:                      # grey: cannot be chosen
            fill, ink, soft, stripe, edge = blend(c["muted"], c["card"], 0.16), c["muted"], c["muted"], c["line"], c["line"]
        elif on:
            tone = c[self.colour]
            fill, ink, soft, stripe, edge = tone, "#FFFFFF", "#FFFFFF", tone, tone
        else:                             # free but not chosen: pale
            fill, ink, soft, stripe, edge = (c["card"], c["muted"], c["muted"],
                                             blend(c[self.colour], c["card"], 0.35), c["line"])
        hover = c[self.colour] if live else c["line"]
        self.setStyleSheet("QPushButton#tile { min-height: 70px; max-height: 70px; min-width: 120px; padding: 0; }"
                           "QPushButton#tile { background: %s; border: 1px solid %s; border-left: 6px solid %s; }"
                           "QPushButton#tile:hover { border: 2px solid %s; border-left: 6px solid %s; }"
                           % (fill, edge, stripe, hover, hover if live else stripe))
        self.head.setStyleSheet("color: %s; font-weight: 600;" % ink)
        self.sub.setStyleSheet("color: %s;" % soft)
        self.picture.setPixmap(icons.pixmap("check" if on else self.glyph, 26, ink))


class TileGroup(QWidget):
    """A row of choice tiles with the parts of the QComboBox interface that the window uses."""
    currentIndexChanged = Signal(int)

    def __init__(self, colour: str, glyph: str, items=()) -> None:
        super().__init__()
        self.colour, self.glyph, self.mode = colour, glyph, "light"
        self.row = QHBoxLayout(self)
        self.row.setContentsMargins(0, 0, 0, 0)
        self.row.setSpacing(12)
        self.tiles, self.values, self.index = [], [], -1
        for data, title, text in items:
            self.addItem(title, data, text)

    def addItem(self, title: str, data, text: str = "") -> None:  # noqa: N802 - QComboBox name
        tile = ChoiceTile(title, text, self.glyph, self.colour)
        n = len(self.tiles)
        tile.clicked.connect(lambda _=False, i=n: self.setCurrentIndex(i))
        tile.recolor(self.mode)
        self.tiles.append(tile)
        self.values.append(data)
        self.row.addWidget(tile, 1)
        if self.index < 0:
            self.setCurrentIndex(0)

    def set_reason(self, data, reason: str, detail: str = "") -> None:
        if data in self.values:
            self.tiles[self.values.index(data)].set_reason(reason, detail)

    def usable(self, data) -> bool:
        return data in self.values and not self.tiles[self.values.index(data)].reason

    def clear(self) -> None:
        for tile in self.tiles:
            tile.hide()
            self.row.removeWidget(tile)
            tile.deleteLater()
        self.tiles, self.values, self.index = [], [], -1

    def count(self) -> int:
        return len(self.tiles)

    def findData(self, data) -> int:  # noqa: N802 - QComboBox name
        return self.values.index(data) if data in self.values else -1

    def currentData(self):  # noqa: N802 - QComboBox name
        return self.values[self.index] if 0 <= self.index < len(self.values) else None

    def setCurrentIndex(self, index: int) -> None:  # noqa: N802 - QComboBox name
        changed = index != self.index
        self.index = index
        for i, tile in enumerate(self.tiles):      # also restores the check after a click on the selected tile
            tile.setChecked(i == index)
        if changed:
            self.currentIndexChanged.emit(index)

    def recolor(self, mode: str) -> None:
        self.mode = mode


class Card(QFrame):
    """A panel with a coloured head; put the content into .body."""

    def __init__(self, title: str, glyph: str, colour: str) -> None:
        super().__init__()
        self.setObjectName("card")
        self.colour = colour
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.head = QFrame()
        self.head.setObjectName("cardhead")
        h = QHBoxLayout(self.head)
        h.setContentsMargins(14, 8, 14, 8)
        h.setSpacing(10)
        pic = QLabel()
        pic.setPixmap(icons.pixmap(glyph, 22, "#FFFFFF"))
        h.addWidget(pic)
        h.addWidget(_label(title, "head_title"))
        h.addStretch()
        self.badge = _label("", "head_badge")
        self.badge.hide()
        h.addWidget(self.badge)
        outer.addWidget(self.head)
        self.body = QVBoxLayout()
        self.body.setContentsMargins(12, 10, 12, 12)
        outer.addLayout(self.body)

    def set_badge(self, text: str) -> None:
        self.badge.setText(text)
        self.badge.setVisible(bool(text))

    def follow(self, files: QListWidget) -> None:
        """Show the number of entries of a list in the badge."""
        self.files = files
        model = files.model()
        for signal in (model.rowsInserted, model.rowsRemoved, model.modelReset):
            signal.connect(self._count)

    def _count(self, *_) -> None:          # a bound method: Qt disconnects it when the card is destroyed
        if isValid(self.files):
            n = self.files.count()
            self.set_badge("%d file(s)" % n if n else "")

    def recolor(self, mode: str) -> None:
        self.head.setStyleSheet("QFrame#cardhead { background: %s; }" % COLORS[mode][self.colour])


class StatTile(QFrame):
    """A coloured counter."""

    def __init__(self, title: str, colour: str, small: bool = False) -> None:
        super().__init__()
        self.setObjectName("stat")
        self.colour = colour
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 8, 14, 8)
        lay.setSpacing(0)
        lay.addWidget(_label(title, "tile_text"))
        self.value = _label("0", "tile_title" if small else "stat_value")
        self.value.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        lay.addWidget(self.value)
        self.setFixedHeight(76)

    def set_value(self, value) -> None:
        self.value.setText(str(value))
        self.value.setToolTip(str(value))

    def recolor(self, mode: str) -> None:
        self.setStyleSheet("QFrame#stat { background: %s; }" % COLORS[mode][self.colour])


def recolor(root: QWidget, mode: str) -> None:
    """Apply the colours of the light or dark theme to every tile below root."""
    for kind in (TileGroup, Tile, ChoiceTile, Card, StatTile):
        for w in root.findChildren(kind):
            w.recolor(mode)
