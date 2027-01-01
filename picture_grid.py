"""The characters, weapons and artifacts as cards with their picture and name, and the slim column of pictures beside a character."""

import math
from collections import OrderedDict

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QApplication, QFrame, QListView, QListWidget, QStyle, QStyledItemDelegate

import look
from database_parts import two_lines
from depth import DROP, SPREAD, draw_pressed, draw_raised, draw_shadow
from look import rounded
from widgets import EvenGrid

PICTURE_ROLE = Qt.UserRole + 1  # the item's picture on its rarity's colour
ELEMENT_ROLE = Qt.UserRole + 2  # a character's element (its symbol in the corner)


class CardDelegate(QStyledItemDelegate):
    """Draws an item as a picture: on a raised card with its name under it, or (lines 0) by itself."""

    GAP = 11  # between the cards
    KEPT = 160  # how many drawn cards are kept: scrolling draws every one on screen again for each step
    _drawn = OrderedDict()  # (what's on it, its size and place on the pixels) -> its picture

    def __init__(self, view, picture, lines):
        super().__init__(view)
        self.view, self.picture, self.lines = view, picture, lines
        self._symbols = {}

    def _symbol(self, element):
        if element not in self._symbols:
            self._symbols[element] = None

            def loaded(pm):
                self._symbols[element] = pm
                self.view.viewport().update()

            look.element_symbol(element, 32, loaded)
        return self._symbols[element]

    def sizeHint(self, _option, _index):
        return self.view.gridSize()

    def paint(self, p, option, index):
        if option.rect.isEmpty():  # (filtered out just now)
            return
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        selected = bool(option.state & QStyle.State_Selected)
        hover = bool(option.state & QStyle.State_MouseOver)
        if self.lines:
            self._paint_card(p, QRectF(option.rect), index, selected, hover)
        else:
            cell, size = QRectF(option.rect), self.picture
            tile = QRectF(cell.center().x() - size / 2, cell.top() + (cell.height() - size) / 2, size, size)
            pm = index.data(PICTURE_ROLE)
            if pm is not None:
                look.put(p, tile, pm)
            else:
                p.fillPath(rounded(look.snap(p, tile), 12, 12, 12, 12), QColor(look.TILE))
            if selected or hover:
                element = index.data(ELEMENT_ROLE)
                p.setPen(QPen(QColor(look.outline(element) if selected and element else look.HIGHLIGHT), 3 if selected else 2))
                p.setBrush(Qt.NoBrush)
                look.box(p, tile.adjusted(1, 1, -1, -1), 12)
        p.restore()

    def _paint_card(self, p, cell, index, selected, hover):
        # the first column starts at the page's edge and the last ends at the other
        columns = self.view.columns
        column = round(cell.left() / cell.width())
        wide = cell.width() - self.GAP * (columns - 1) / columns
        left = cell.left() + column * (cell.width() - wide + self.view.spare) / max(1, columns - 1)
        card = look.snap(p, QRectF(left + 1, cell.top() + 2, wide - 2, cell.height() - self.GAP - 1))
        ratio = p.device().devicePixelRatioF()
        around = card.adjusted(-SPREAD, -SPREAD, SPREAD, SPREAD + DROP)  # its shadow included
        into = math.ceil(SPREAD * ratio) / ratio  # where the card starts in its picture: on a whole pixel there too
        pm, element = index.data(PICTURE_ROLE), index.data(ELEMENT_ROLE)
        key = (index.data(Qt.DisplayRole), pm.cacheKey() if pm is not None else 0, element,
               element is not None and self._symbol(element) is not None, round(card.width(), 2), round(card.height(), 2),
               ratio, look.DARK, self.lines, selected, hover)
        drawn = self._drawn.get(key)
        if drawn is None:
            drawn = QPixmap(math.ceil(around.width() * ratio) + 2, math.ceil(around.height() * ratio) + 2)
            drawn.setDevicePixelRatio(ratio)
            drawn.fill(Qt.transparent)
            q = look.painter(drawn)
            self._draw_card(q, card.translated(into - card.x(), into - card.y()), index, selected, hover)
            q.end()
            self._drawn[key] = drawn
            if len(self._drawn) > self.KEPT:
                self._drawn.popitem(last=False)
        else:
            self._drawn.move_to_end(key)
        look.paste(p, drawn, card.x() - into, card.y() - into)

    def _draw_card(self, p, card, index, selected, hover):
        draw_shadow(p, card, 12, 0.28)
        draw_raised(p, card, 12)
        size = card.width() - 10
        tile = QRectF(card.x() + 5, card.y() + 5, size, size)
        pm = index.data(PICTURE_ROLE)
        if pm is not None:
            look.put(p, tile, pm)
        else:
            draw_pressed(p, tile, 12, look.TILE)
        element = index.data(ELEMENT_ROLE)
        if element:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(look.CARD))
            p.drawEllipse(QRectF(tile.left() + 5, tile.top() + 5, 26, 26))
            symbol = self._symbol(element)
            if symbol is not None:
                look.put(p, QRectF(tile.left() + 10, tile.top() + 10, 16, 16), symbol)
        if selected or hover:
            look.ring(p, card, 12, 2.2 if selected else 1.4, 1)
        p.setPen(QColor(look.HIGHLIGHT if selected else look.TEXT))
        room = card.width() - 8
        for pixels in (13, 12, 11, 10):  # (a long name is written smaller before it's cut)
            p.setFont(look.font(pixels, bold=True))
            shown = two_lines(index.data(Qt.DisplayRole) or "", p.fontMetrics(), room, self.lines)
            if not any("…" in line for line in shown):
                break
        y = tile.bottom() + (card.bottom() - tile.bottom() - 14 * len(shown)) / 2
        for line in shown:
            p.drawText(QRectF(card.x() + 4, y, room, 14), Qt.AlignCenter | Qt.TextDontClip, line)  # (a g reaches below)
            y += 14


class CardGrid(EvenGrid):
    """Raised cards, each a picture with its name, as large as fills the width."""

    def __init__(self, picture, lines):
        """picture: the size they're made in (they're shown a little larger or smaller)."""
        super().__init__(QSize(120, 154))
        self.picture, self.lines, self.columns, self.spare = picture, lines, 1, 0
        self._over = None
        self.setViewMode(QListView.IconMode)
        self.setResizeMode(QListView.Adjust)
        self.setMovement(QListView.Static)
        self.setUniformItemSizes(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFrameShape(QFrame.NoFrame)
        self.setItemDelegate(CardDelegate(self, picture, lines))
        self.viewport().setAttribute(Qt.WA_Hover)
        self.setStyleSheet("QListWidget { background: transparent; border: none; outline: 0; padding: 0; }")

    def resizeEvent(self, event):
        # (room for the scrollbar whether it shows or not, as EvenGrid does)
        bar = self.verticalScrollBar()
        extent = self.style().pixelMetric(QStyle.PixelMetric.PM_ScrollBarExtent)
        width = self.viewport().width() + (bar.width() if bar.isVisible() else 0) - extent - 1
        about = 124 + max(0, width - 800) * 0.03  # a wider window shows more of them, and larger
        self.columns = max(2, round(width / about))
        wide = max(60, width // self.columns)
        room = self.viewport().width() + (bar.width() if bar.isVisible() else 0) - bar.sizeHint().width()
        self.spare = max(0, room + 1 - wide * self.columns)  # what's left goes between them, so the last ends at the edge
        size = QSize(wide, wide + (34 if self.lines > 1 else 20))
        if size != self.gridSize():
            self.setGridSize(size)
        QListWidget.resizeEvent(self, event)

    def mouseMoveEvent(self, event):
        if not event.buttons():  # (while pressed, Qt would pick whatever the mouse slips onto)
            super().mouseMoveEvent(event)
        over = self.indexAt(event.position().toPoint()).row()
        if over != self._over:  # (a card can reach a little out of its place: Qt only draws the place again)
            self._over = over
            self.viewport().update()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter) and self.currentItem():
            self.itemClicked.emit(self.currentItem())
        else:
            super().keyPressEvent(event)


class CardRail(QListWidget):
    """A column of small pictures; the current one is outlined in its element's colour. A click picks one when it's let go, and
    nothing moves before: Qt picks on the press, and again for whatever is under the mouse if it slips while held."""

    picked = Signal(object)  # the item clicked

    def __init__(self, picture, cell):
        super().__init__()
        self.picture = picture
        self.setViewMode(QListView.IconMode)
        self.setFlow(QListView.TopToBottom)
        self.setWrapping(False)
        self.setMovement(QListView.Static)
        self.setUniformItemSizes(True)
        self.setGridSize(cell)
        self.setFrameShape(QFrame.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)  # scroll with the wheel; keeps the rail slim
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.NoFocus)
        self.setItemDelegate(CardDelegate(self, picture, 0))
        self.viewport().setAttribute(Qt.WA_Hover)
        self.setVerticalScrollMode(QListView.ScrollPerPixel)
        self.setAutoScroll(False)  # (see reveal)
        self.setStyleSheet("QListWidget { background: transparent; border: none; outline: 0; padding: 0; }")
        self._pressed = self._at = None  # what the mouse went down on, and where

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._at = event.position().toPoint()
            self._pressed = self.itemAt(self._at)

    def mouseDoubleClickEvent(self, event):
        self.mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if not event.buttons():
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() != Qt.LeftButton:
            return
        item, self._pressed, at = self._pressed, None, event.position().toPoint()
        slipped = (at - self._at).manhattanLength() if item is not None else 0  # (a little, over the edge of the next, is still a click)
        if item is not None and (slipped < QApplication.startDragDistance() or item is self.itemAt(at)):
            self.picked.emit(item)

    def clear(self):
        self._pressed = None
        super().clear()

    def reveal(self, item):
        """Bring one into view: left where it is if it's on screen, moved just enough if it's cut off, else in the middle."""
        area, high = self.visualItemRect(item), self.viewport().height()
        seen = area.bottom() > 0 and area.top() < high
        self.scrollToItem(item, QListView.EnsureVisible if seen else QListView.PositionAtCenter)
