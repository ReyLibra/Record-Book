"""Tier List Maker: your saved tier lists, and the editor for one.

A list is one of the types in list_types.py. This page has what they share (the pictures left to place, the title, saving) and
the plain tiers; that module's board draws and plays the others.

A list has a title, a character icon (to tell lists apart), tiers (S, A, B, C, D to start: each with a name,
a colour and the pictures dragged into it) and the grid of pictures not placed yet. Pictures are
characters, weapons and artifact sets, all the same size, keyed "c:<id>", "w:<id>" or "a:<id>". One can be in
several places: its duplicates are keyed "c:<id>#2", "c:<id>#3"…, and never go in the grid.
Lists are kept in the settings table ("tier_lists"); Save writes a picture of the list to
"Saved Tier Lists" next to the program, Copy puts one on the clipboard.
"""

import pathlib
import re
import time

from PySide6.QtCore import QMimeData, QPoint, QPointF, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QDrag, QFontMetrics, QImage, QPen, QPixmap
from PySide6.QtWidgets import (QAbstractButton, QApplication, QColorDialog, QFileDialog, QFrame, QHBoxLayout, QLabel, QLineEdit,
                               QSizePolicy, QStackedWidget, QWidget)

import gamedata
import list_types
import look
from app_info import APP_DIR
from database_parts import link
from dialogs import CharacterSearchDialog, Popup, confirm
from depth import (PageGround, Raised, Scene, clear, draw_folder, draw_lit, draw_pressed, draw_raised, draw_shadow, gradient,
                   namecard_url, whole)
from look import Combo, Elided, FileTabs, Panel, label, push_button, rounded
from search import matches
from widgets import clear_layout, tint

CAPTURE_COLUMNS = 10  # pictures a row in a copied / saved picture of the list
CAPTURE_TILE, CAPTURE_LABEL = 112, 190  # their size there, and the tier names' width
TILE = 104  # a picture as it's drawn; it's shown larger or smaller, to fill the width (see base_size)
GAP, PAD = 5, 6  # between pictures, and around them
LABEL_WIDTH = 160  # a tier's name
COLUMN_GAP = 6  # between a tier's columns
COLUMN_NAMES = ["Main DPS", "Sub-DPS", "Support", "Sustain"]
SEARCH_FROM = 6  # this many lists before there's a box to search them
MIME = list_types.MIME
# dragging near the top or bottom of the page scrolls it
EDGE_SCROLL_ZONE = 80  # px from the edge
EDGE_SCROLL_MAX = 40  # px per step, at the very edge (or past it)
EDGE_SCROLL_MS = 16
SAVE_DIR = APP_DIR / "Saved Tier Lists"
KINDS = (("c", "Characters"), ("w", "Weapons"), ("a", "Artifacts"))
SWATCHES = ["#ff7f7f", "#ffbf7f", "#ffdf7f", "#ffff7f", "#bfff7f", "#7fff7f", "#7fffff", "#7fbfff",
            "#7f7fff", "#ff7fff", "#bf7fbf", "#cfcfcf"]


def _ink(hex_color):
    """Dark or light text, whichever reads on that background."""
    return QColor(list_types.ink(hex_color))


_soft = list_types.soft
original = list_types.original


_type_symbols = {}  # weapon type -> its symbol, in the look's colour


def draw_picture(source, info, kind, size, ratio, symbol=None):
    """A character, weapon or artifact set on its rounded square, with its element's or type's symbol (if any)."""
    pm = look.tile_pixmap(source, size, size * 0.17, None if kind == "c" else look.RARITY.get(info.rarity), ratio,
                          whole=kind != "c")
    if symbol is not None:
        p = look.painter(pm)
        d = size * 0.32
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(look.CARD))
        p.drawEllipse(QRectF(size * 0.05, size * 0.05, d, d))
        inside = d * 0.68
        look.put(p, QRectF(size * 0.05 + (d - inside) / 2, size * 0.05 + (d - inside) / 2, inside, inside), symbol)
        p.end()
    return pm


# ---------- pictures ----------
class Items(dict):
    """Every picture there is, by its key. A duplicate's key finds what it's of (going through them finds each once)."""

    def __missing__(self, key):
        if original(key) == key:
            raise KeyError(key)
        return self[original(key)]

    def __contains__(self, key):
        return super().__contains__(original(key))

    def get(self, key, default=None):
        return super().get(original(key), default)


class Tile(QLabel):
    """One draggable picture (a character, weapon or artifact set)."""

    def __init__(self, key, name, page):
        super().__init__()
        self.key = key
        self.page = page
        self.setScaledContents(True)  # (Flow gives it its size)
        self.setToolTip(name)
        self.setCursor(Qt.OpenHandCursor)
        self._press = None
        self.source = self.symbol = None  # the picture as it came, and the symbol on it

    def show_picture(self, source, symbol):
        self.source, self.symbol = source, symbol
        self.setPixmap(draw_picture(source, self.info, self.key[0], TILE, 2, symbol))
        self.page.picture_loaded()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._press = event.position().toPoint()

    def mouseMoveEvent(self, event):
        if self._press is None or (event.position().toPoint() - self._press).manhattanLength() < QApplication.startDragDistance():
            return
        self._press = None
        drag = QDrag(self)
        data = QMimeData()
        data.setData(MIME, self.key.encode())
        drag.setMimeData(data)
        if self.pixmap() and not self.pixmap().isNull():
            pm = self.pixmap().scaled(self.size() * self.devicePixelRatioF(), Qt.KeepAspectRatio, Qt.SmoothTransformation)
            pm.setDevicePixelRatio(self.devicePixelRatioF())
            drag.setPixmap(pm)
            drag.setHotSpot(QPoint(self.width() // 2, self.height() // 2))
        self.page.drag_started(self)
        dropped = drag.exec(Qt.MoveAction | Qt.CopyAction, Qt.MoveAction) != Qt.IgnoreAction
        copying = bool(QApplication.queryKeyboardModifiers() & Qt.ControlModifier)
        self.page.drag_ended(self, dropped or copying)  # (a duplicate let go off the chart: nothing happens)

    def contextMenuEvent(self, event):
        self.page.show_picture_menu(self.key, event.globalPos())

    def mouseReleaseEvent(self, event):
        if self._press is not None:  # (clicked, not dragged)
            self._press = None
            self.page.board.pick(self.key)


class DragCatcher(QWidget):
    """The tier list editor's page: a picture dragged over it (not over a tier or the grid) scrolls the page
    near its top and bottom edges, and can't be dropped there; let go, it goes back to the grid."""

    def __init__(self, page):
        super().__init__()
        self.page = page
        self.setAcceptDrops(True)

    def dragEnterEvent(self, event):
        if event.mimeData().hasFormat(MIME):
            event.accept()

    def dragMoveEvent(self, event):
        self.page._edge_scroll()
        event.ignore()  # not a place to drop it


class Plus(QWidget):
    """The + over the pictures while one is dragged with Ctrl held: it would be duplicated."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setFixedSize(26, 26)
        self.hide()

    def paintEvent(self, _event):
        p = look.painter(self, smooth=False)
        p.setPen(QPen(QColor(look.CARD), 2))
        p.setBrush(QColor(look.HIGHLIGHT))
        p.drawEllipse(QRectF(1, 1, 24, 24))
        p.setPen(QPen(_ink(look.HIGHLIGHT), 2.4, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(8, 13), QPointF(18, 13))
        p.drawLine(QPointF(13, 8), QPointF(13, 18))
        p.end()


class Flow(QWidget):
    """Pictures in rows that wrap, as large as fills its width. Accepts drops: where the picture lands between the others is
    where it goes."""

    def __init__(self, page, owner):
        super().__init__()
        self.page = page
        self.owner = owner  # the tier dict, or "pool"
        self.keys = []
        self._cols, self._step = 1, TILE + GAP  # how many to a row, and from one to the next
        self.natural = 0  # as high as its pictures need
        self.setAcceptDrops(True)
        self._drop_at = None
        self._plus = Plus(self)  # on the line, when what's dragged over it would be duplicated

    def columns(self):
        """How many to a row. In the grid, of about as many as would do, the one that leaves the last row fullest."""
        room, step = self.width() - 2 * PAD + GAP, self.page.base_size() + GAP
        about, count = max(1, round(room / step)), len(self.keys)
        if self.owner != "pool" or count <= about:
            return about
        return min(range(max(2, about - 1), about + 2), key=lambda c: -count % c / c + abs(c - about) * 0.12)

    def set_keys(self, keys):
        self.keys = keys
        self._place()

    def _place(self):
        cols = self._cols = self.columns()
        step = self._step = (self.width() - 2 * PAD + GAP) / cols
        size = max(8, step - GAP)
        for n, key in enumerate(self.keys):
            tile = self.page.tile(key)
            if tile is None:
                continue
            if tile.parent() is not self:
                tile.setParent(self)
            x, y = PAD + n % cols * step, PAD + n // cols * step
            tile.setFixedSize(round(x + size) - round(x), round(y + size) - round(y))
            tile.move(round(x), round(y))
            tile.show()
        rows = max(1, -(-len(self.keys) // cols))
        self.natural = round(rows * step - GAP + 2 * PAD)
        self.page.flow_placed(self)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._place()

    def _index_at(self, pos):
        cols = self._cols
        col = max(0, min(cols, round((pos.x() - PAD) / self._step)))
        row = max(0, int((pos.y() - PAD) // self._step))
        return max(0, min(len(self.keys), row * cols + col))

    def dragEnterEvent(self, event):
        if event.mimeData().hasFormat(MIME):
            event.acceptProposedAction()

    def dragMoveEvent(self, event):
        if event.mimeData().hasFormat(MIME):
            self._drop_at = self._index_at(event.position().toPoint())
            self._plus.setVisible(self.owner != "pool" and bool(event.modifiers() & Qt.ControlModifier))
            if self._plus.isVisible():
                x, y = self._line_at()
                self._plus.move(max(0, min(self.width() - 26, round(x - 13))), round(y + (self._step - GAP) / 2 - 13))
                self._plus.raise_()
            self.update()
            event.acceptProposedAction()
            self.page._edge_scroll()

    def dragLeaveEvent(self, event):
        self._drop_at = None
        self._plus.hide()
        self.update()

    def dropEvent(self, event):
        key = bytes(event.mimeData().data(MIME)).decode()
        index = self._index_at(event.position().toPoint())
        self._drop_at = None
        self._plus.hide()
        self.update()
        event.acceptProposedAction()
        copying = bool(event.modifiers() & Qt.ControlModifier)
        QTimer.singleShot(0, lambda: self.page.move_item(key, self.owner, index, self.keys, copying))

    def _line_at(self):
        """The top of the line that shows where the picture would land."""
        cols, n = self._cols, self._drop_at
        column, row = n % cols, n // cols
        if n and column == 0 and n == len(self.keys):  # after the last picture of a full row
            column, row = cols, row - 1
        return PAD + column * self._step - GAP / 2, PAD + row * self._step

    def paintEvent(self, event):
        super().paintEvent(event)
        if self._drop_at is None:
            return
        x, y = self._line_at()
        p = look.painter(self, smooth=False)
        p.setPen(QPen(QColor(look.HIGHLIGHT), 3, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(x, y + 3), QPointF(x, y + self._step - GAP - 3))
        p.end()


# ---------- a tier row ----------
class TierLabel(QWidget):
    """The tier's name on its colour: double-click it (or press Enter on it) to rename it or change its colour."""

    def __init__(self, tier, on_edit, corners):
        super().__init__()
        self.tier, self.on_edit, self._corners = tier, on_edit, corners
        self.setFixedWidth(LABEL_WIDTH)
        self.setFocusPolicy(Qt.TabFocus)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip("Double-click to rename it or change its colour")
        self.setAccessibleName(f"Tier {tier['name']}")
        self._font = tier_font(tier["name"])
        # a long name wraps and the row grows
        words = QFontMetrics(self._font).boundingRect(QRect(0, 0, LABEL_WIDTH - 20, 10000),
                                                      Qt.AlignCenter | Qt.TextWordWrap, tier["name"])
        self.setMinimumHeight(words.height() + 14)

    def paintEvent(self, _event):
        p = look.painter(self, smooth=False)
        color = _soft(self.tier["color"])
        area = look.snap(p, self.rect())
        face = area.adjusted(5, 5, 0, -5)
        draw_shadow(p, face, 12, 0.28)
        draw_lit(p, face, 12, color, 0.7)
        if self.hasFocus():
            p.setPen(QPen(QColor(look.HIGHLIGHT), 2))
            p.drawPath(rounded(area.adjusted(2, 2, -2, -2), *self._corners))
        look.write(p, self._font, _ink(color),
                   self.rect().adjusted(10, 4, -10, -4), Qt.AlignCenter | Qt.TextWordWrap, self.tier["name"])
        p.end()

    def mouseDoubleClickEvent(self, event):
        self.on_edit(self.tier)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            self.on_edit(self.tier)
        else:
            super().keyPressEvent(event)


def tier_font(name, scale=1):
    return look.font(round((19 if len(name) <= 3 else 13) * scale), bold=True)


class Arrow(look.Lit, QAbstractButton):
    """Moves a tier up or down."""

    def __init__(self, way, tooltip):
        super().__init__()
        self._way = way
        self.setFixedSize(30, 24)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip(tooltip)
        self.setAccessibleName(tooltip)

    def paintEvent(self, _event):
        p = look.painter(self, smooth=False)
        active = self.isEnabled() and (self.underMouse() or self.hasFocus())
        if active:
            p.fillPath(rounded(look.snap(p, look.snap(p, self.rect())), 6, 6, 6, 6), QColor(look.TILE))
        look.chevron(p, self.width() / 2, self.height() / 2, self._way,
                     look.HIGHLIGHT if active else look.SOFT if self.isEnabled() else look.LINE)
        p.end()


class Swatch(look.Lit, QAbstractButton):
    """A colour to pick for a tier."""

    def __init__(self, color):
        super().__init__()
        self.color = color
        self.setCheckable(True)
        self.setFixedSize(34, 34)
        self.setCursor(Qt.PointingHandCursor)
        self.setAccessibleName(f"Colour {color}")

    def paintEvent(self, _event):
        p = look.painter(self, smooth=False)
        on = self.isChecked() or self.underMouse() or self.hasFocus()
        p.setPen(QPen(QColor(look.HIGHLIGHT), 2.5 if self.isChecked() else 1.5) if on else Qt.NoPen)
        p.setBrush(QColor(look.mix(self.color, look.CARD, 0.24)))
        look.box(p, look.snap(p, self.rect()).adjusted(1.5, 1.5, -1.5, -1.5), 9)
        p.end()


class TierSample(QWidget):
    """The tier's name on its colour, as the list shows it."""

    def __init__(self):
        super().__init__()
        self.setFixedSize(128, 92)
        self.name, self.color = "", "#cfcfcf"

    def paintEvent(self, _event):
        p = look.painter(self, smooth=False)
        shade = _soft(self.color)
        p.fillPath(rounded(look.snap(p, look.snap(p, self.rect())), 12, 12, 12, 12), QColor(shade))
        p.setPen(_ink(shade))
        p.setFont(look.font(14, bold=True))
        p.setClipRect(self.rect().adjusted(8, 6, -8, -6))
        p.drawText(self.rect().adjusted(8, 6, -8, -6), Qt.AlignCenter | Qt.TextWordWrap, self.name)
        p.end()


class TierDialog(Popup):
    """Rename a tier, pick its colour, or delete it."""

    def __init__(self, tier, parent=None, delete=True):
        super().__init__(parent, "Edit tier", 500)
        self.color = tier["color"]
        self.deleted = False
        top = look.hbox(spacing=16)
        self.preview = TierSample()
        top.addWidget(self.preview)
        words = look.vbox(spacing=6)
        words.addWidget(label("Name"))
        self.name = QLineEdit(tier["name"])
        self.name.setObjectName("LkInput")
        self.name.setMinimumHeight(42)
        self.name.setPlaceholderText("Tier name")
        self.name.textChanged.connect(lambda _: self._show())
        words.addWidget(self.name)
        words.addStretch()
        top.addLayout(words, 1)
        self.body.addLayout(top)
        self.body.addSpacing(4)
        self.body.addWidget(label("Colour", "LkTitle"))
        swatches = look.hbox(spacing=0)
        self.swatch_buttons = []
        for n, color in enumerate(SWATCHES):
            if n:
                swatches.addStretch()
            button = Swatch(color)
            button.clicked.connect(lambda _=False, c=color: self._pick(c))
            self.swatch_buttons.append(button)
            swatches.addWidget(button)
        self.body.addLayout(swatches)
        self.body.addWidget(push_button("Custom colour", "LkTileSmall", self._custom), 0, Qt.AlignLeft)
        self.body.itemAt(self.body.count() - 1).widget().setMinimumHeight(32)
        self.body.addSpacing(6)
        self.foot("Save", left=push_button("Delete tier", "LkDanger", self._delete) if delete else None)
        self._pick(self.color)
        self.name.setFocus()
        self.name.selectAll()

    def _show(self):
        self.preview.name, self.preview.color = self.name.text().strip(), self.color
        self.preview.update()

    def _pick(self, color):
        self.color = color
        for button in self.swatch_buttons:
            button.setChecked(button.color == color)
        self._show()

    def _custom(self):
        color = QColorDialog.getColor(QColor(self.color), self, "Tier colour")
        if color.isValid():
            self._pick(color.name())

    def _delete(self):
        self.deleted = True
        self.accept()


class IconButton(look.Lit, QAbstractButton):
    """A tier list's icon (a character), or a + to choose one."""

    def __init__(self, size, action):
        super().__init__()
        self._size, self._picture, self._char = size, None, None
        self.setFixedSize(size, size)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip("Change this list's icon")
        self.setAccessibleName("Change this list's icon")
        self.clicked.connect(lambda: action())

    def show_character(self, info):
        self._char, self._picture = info, None
        if info is not None:
            def loaded(pm, info=info):
                if pm is not None and self._char is info:
                    self._picture = look.tile_pixmap(pm, self._size, self._size * 0.22)
                    self.update()

            gamedata.load_pixmap(info.icon, loaded)
        self.update()

    def paintEvent(self, _event):
        p = look.painter(self, smooth=False)
        area, r = look.snap(p, self.rect()), self._size * 0.22
        if self._picture is not None:
            look.put(p, area, self._picture)
        else:
            draw_pressed(p, area, r, look.TILE)
            look.write(p, look.font(19, bold=True), look.SOFT, self.rect(), Qt.AlignCenter, "+")
        if self.underMouse() or self.hasFocus():
            look.ring(p, area, r, 2, 1)
        p.end()


class MoreButton(look.Lit, QAbstractButton):
    """The three dots on a folder: what else can be done with it."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setFixedSize(32, 32)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip("Rename it, change its cover or delete it")
        self.setAccessibleName("More")

    def paintEvent(self, _event):
        p = look.painter(self, smooth=False)
        on = self.underMouse() or self.hasFocus() or self.isDown()
        p.setPen(QPen(QColor(look.HIGHLIGHT), 1.6) if on else Qt.NoPen)
        p.setBrush(clear(look.CARD, 235 if on else 190))
        p.drawEllipse(QRectF(1, 1, 30, 30))
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(look.TEXT))
        for k in (-1, 0, 1):
            p.drawEllipse(QRectF(14.4 + k * 6, 14.4, 3.2, 3.2))
        p.end()


class _Folder(look.Lit):
    """Mixed into a folder: Enter opens it, as a click does."""

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            self.click()
        else:
            super().keyPressEvent(event)


class ListFolder(_Folder, Raised, QAbstractButton):
    """A saved list as a folder: its title on the tab, its first tiers beside its cover's art. A type without named places
    shows its pictures instead, best first. Click to open it; the dots or a right-click for the rest."""

    TAB, HIGH, ZOOM = 38, 322, 1.6
    ROWS, EACH = 4, 4  # tiers shown, and pictures of each
    KEPT = 24
    _covers = {}  # (whose, how high) -> their art and namecard, as large as they're shown
    _kept = {}  # (whose, the size, the look…) -> the folder drawn, without its words and pictures

    def __init__(self, tier_list, items, cover, actions):
        """items: every picture there is. cover: the character picked for it, if any. actions: [(text, what it does)]
        for the menu, opening it first."""
        super().__init__()
        self.tier_list, self.actions = tier_list, actions
        self._kind = tier_list.get("type", "tier")
        self._named = self._kind in ("tier", "pyramid", "align", "ktc")
        ranked = [k for k in list_types.in_order(self._kind, tier_list["tiers"]) if k in items]
        self.placed = len(ranked)
        if self._named:
            places = [(t["name"], t["color"], [k for z in (t, *t.get("cols", ())) for k in z["items"] if k in items])
                      for t in tier_list["tiers"]]
            if self._kind == "align":  # (nine squares: those with someone in them)
                places = [t for t in places if t[2]] or places
            self.more = max(0, len(places) - self.ROWS)
            self.places = places[:self.ROWS]
            shown = [k for _n, _c, keys in self.places for k in keys[:self.EACH]]
        else:
            self.places, self.more, self.wall = [], 0, ranked
            shown = ranked[:40]
        # its cover: the one picked, or the first character in it (or whatever is first)
        first = next((k for k in ranked if k[0] == "c"), ranked[0] if ranked else None)
        self.cover = cover or (items[first][2] if first else None)
        self._person = bool(getattr(self.cover, "element", None))
        self._thing = self._asked = self._drawn = None
        if self.cover is not None and not self._person:
            gamedata.load_pixmap(self.cover.icon, self._thing_loaded)
        self._pictures = {}
        for key in dict.fromkeys(shown):
            info = items[key][2]
            gamedata.load_pixmap(info.icon, lambda pm, k=key, i=info: self._loaded(k, i, pm), bulk=True)
        self.setFixedHeight(self.HIGH)
        self.setCursor(Qt.PointingHandCursor)
        self.setAccessibleName(f"{tier_list['title']}, {self.about()}")
        self.setToolTip(tier_list["title"])
        self.clicked.connect(lambda: actions[0][1]())
        self.dots = MoreButton(self)
        self.dots.clicked.connect(lambda: self.show_menu(self.dots.mapToGlobal(QPoint(0, 36))))

    def about(self):
        if self._kind == "tier":
            count = len(self.tier_list["tiers"])
            return f"{count} tier{'' if count == 1 else 's'}, {self.placed} placed"
        return f"{list_types.NAMES[self._kind]}, {self.placed} placed"

    def _loaded(self, key, info, pm):
        if pm is not None:
            self._pictures[key] = draw_picture(pm, info, key[0], 42, 2)
            self.update()

    def _thing_loaded(self, pm):
        self._thing = pm
        self._drawn = None
        self.update()

    def shadow_area(self):
        return QRectF(0, self.TAB, self.width(), self.height() - self.TAB)

    # ----- what it does -----
    def show_menu(self, at):
        menu = look.menu(self)
        does = {menu.addAction(text): action for text, action in self.actions}
        picked = menu.exec(at)
        menu.deleteLater()
        if picked in does:
            does[picked]()

    def contextMenuEvent(self, event):
        self.show_menu(event.globalPos())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.dots.move(self.width() - 48, self.TAB + 14)

    # ----- drawing -----
    def _cover_pictures(self, ratio):
        """The cover's (art, namecard, whether there's only their portrait), once they're in."""
        key = self.cover.id, round((self.HIGH - self.TAB) * self.ZOOM * ratio)
        if key in self._covers:
            return self._covers[key]
        if self._asked != key:
            self._asked = key
            info = self.cover

            def read():
                art = gamedata.read_image(info.splash)
                portrait = art is None or art.isNull()
                art = gamedata.read_image(info.icon) if portrait else art
                card = gamedata.read_image(namecard_url(info))
                return [None if i is None or i.isNull() else i.scaledToHeight(min(high, i.height()), Qt.SmoothTransformation)
                        for i, high in ((art, key[1]), (card, round(key[1] * 0.75)))] + [portrait]

            def done(found, _error):
                art, card, portrait = found or (None, None, False)
                while len(self._covers) >= self.KEPT:
                    self._covers.pop(next(iter(self._covers)))
                self._covers[key] = (QPixmap.fromImage(art) if art is not None else None,
                                     QPixmap.fromImage(card) if card is not None else None, portrait)
                self.update()

            gamedata.run_async(read, done)
        return None

    def _color(self):
        if self._person:
            return look.panel(self.cover.element)
        if self.cover is not None:
            return look.mix(look.RARITY.get(self.cover.rarity, look.RARITY[5])[1], look.CARD, 0.45)
        return look.CARD if look.DARK else look.TILE  # (a white one wouldn't show on the light page)

    def _folder(self, ratio, wide):
        """The folder and its art. wide: its tab."""
        pictures = self._cover_pictures(ratio) if self._person else None
        w, h = look.extent(self)
        key = (self.cover.id if self.cover else None, w, h, wide, ratio, look.DARK, self._thing is not None, pictures is not None)
        if self._drawn is not None and self._drawn[0] == key:
            return self._drawn[1]
        out = self._kept.get(key)
        if out is None:
            out = look.canvas(w, h, ratio)
            p = look.painter(out)
            top = whole(self.TAB, ratio)
            tab = QRectF(0.5, 0.5, wide, top)
            body = QRectF(0.5, top, w - 1, h - top - 0.5)
            color = self._color()
            draw_folder(p, tab, body, 16, color)
            if pictures is not None:
                scene = Scene(lambda: None)
                scene.show_pictures(self.cover, *pictures[:2])
                scene._icon = pictures[2]
                middle = 0.86 if self.width() < 480 else 0.76  # (a narrow one's pictures reach further across)
                scene.paint(p, body, (0, 16, 16, 16), self.ZOOM, middle, 0, ((0, 255), (0.34, 235), (0.58, 70), (0.8, 0)),
                            ((0, 255), (0.42, 225), (0.62, 0), (1, 0)), ratio, ((0, 0), (0.62, 0), (1, 150)))
            elif self._thing is not None:
                size = min(210, self.width() * 0.4)
                look.put(p, QRectF(self.width() * 0.78 - size / 2, body.center().y() - size / 2, size, size), self._thing)
            p.end()
            while len(self._kept) >= self.KEPT:
                self._kept.pop(next(iter(self._kept)))
            self._kept[key] = out
        self._drawn = key, out
        return out

    def paintEvent(self, _event):
        p = look.painter(self)
        title = self.tier_list["title"]
        p.setFont(look.font(14, bold=True))
        wide = min(self.width() - 70, p.fontMetrics().horizontalAdvance(title) + 41)
        look.paste(p, self._folder(self.devicePixelRatioF(), wide))
        quiet = look.mix(look.SOFT, look.TEXT, 0.5)
        _words(p, QRectF(20, 1, wide - 38, self.TAB), title, 14, look.TEXT, True)
        _words(p, QRectF(20, self.TAB + 14, self.width() - 80, 20), self.about(), 13, quiet)
        small = self.width() < 480  # (the art keeps some room of its own)
        size, step, name_wide, y = (38, 42, 104, self.TAB + 46) if small else (42, 46, 128, self.TAB + 46)
        for name, color, keys in self.places:
            plate = QRectF(20, y, name_wide, size)
            back = _soft(color)
            p.fillPath(rounded(look.snap(p, plate), 9, 9, 9, 9), gradient((0, y), (0, y + size), (
                (0, QColor(look.mix(back, "#ffffff", 0.14))), (1, QColor(look.mix(back, "#000000", 0.12))))))
            _words(p, plate.adjusted(10, 0, -8, 0), name, 12, look.TEXT, True)
            x = 20 + name_wide + 8
            for key in keys[:self.EACH]:
                self._draw_picture(p, key, x, y, size)
                x += step
            if len(keys) > self.EACH:
                _count(p, x, y + size / 2, len(keys) - self.EACH)
            y += step + 2
        if self.more:
            _words(p, QRectF(20, y + 1, 260, 20), f"+{self.more} more {'tier' if self._kind == 'tier' else 'place'}{'' if self.more == 1 else 's'}",
                   12, quiet, True)
        if not self._named:
            across = max(4, int(self.width() * 0.56 // step))
            shown = self.wall[:min(40, across * self.ROWS)]
            for n, key in enumerate(shown):
                self._draw_picture(p, key, 20 + n % across * step, y + n // across * (step + 2), size)
            if len(shown) < len(self.wall):
                _words(p, QRectF(20, y + self.ROWS * (step + 2) + 1, 260, 20), f"+{len(self.wall) - len(shown)} more", 12, quiet, True)
            if not shown:
                _words(p, QRectF(20, y, self.width() - 40, 22), "Nothing placed yet", 13, quiet)
        if self.underMouse() or self.hasFocus():
            p.setPen(QPen(QColor(look.HIGHLIGHT), 1.6))
            p.setBrush(Qt.NoBrush)
            p.drawPath(folder_path(QRectF(1, 1, wide - 1, self.TAB), QRectF(1, self.TAB, self.width() - 2, self.height() - self.TAB - 1), 16))
        p.end()

    def _draw_picture(self, p, key, x, y, size):
        pm = self._pictures.get(key)
        if pm is not None:
            look.put(p, QRectF(x, y, size, size), pm)
        else:
            p.fillPath(rounded(look.snap(p, QRectF(x, y, size, size)), *(size * 0.17,) * 4), clear(look.CARD, 120))


def folder_path(tab, body, r):
    """The outline of a folder and its tab."""
    return rounded(tab.adjusted(0, 0, 0, 2), 12, 12).united(rounded(body, 0, r, r, r))


def _words(p, area, words, px, color, bold=False):
    p.setFont(look.font(px, bold=bold))  # (before it's measured)
    p.setPen(QColor(color))
    p.drawText(area, Qt.AlignVCenter | Qt.TextDontClip, p.fontMetrics().elidedText(words, Qt.ElideRight, int(area.width())))


def _count(p, x, middle, count):
    """How many more there are, after the pictures shown."""
    text = f"+{count}"
    p.setFont(look.font(13, bold=True))
    area = QRectF(x, middle - 12, max(30, p.fontMetrics().horizontalAdvance(text) + 14), 24)
    p.fillPath(rounded(look.snap(p, area), 12, 12, 12, 12), clear(look.CARD, 215))
    p.setPen(QColor(look.TEXT))
    p.drawText(area, Qt.AlignCenter, text)


class NewFolder(_Folder, QAbstractButton):
    """The empty place after the last folder: starts a new list."""

    def __init__(self, action):
        super().__init__()
        self.setFixedHeight(ListFolder.HIGH)
        self.setCursor(Qt.PointingHandCursor)
        self.setAccessibleName("New list")
        self.setToolTip("Start a new list, of any type (Ctrl+N)")
        self.clicked.connect(lambda: action())

    def paintEvent(self, _event):
        p = look.painter(self, smooth=False)
        area = look.snap(p, self.rect()).adjusted(1, ListFolder.TAB + 1, -1, -1)
        on = self.underMouse() or self.hasFocus()
        p.setPen(QPen(QColor(look.HIGHLIGHT) if on else clear(look.SOFT, 120), 1.4, Qt.DashLine))
        p.setBrush(clear(look.CARD, 60))
        look.box(p, area, 16)
        y = area.center().y()
        for top, high, text, px, color, bold in ((y - 47, 34, "+", 30, look.HIGHLIGHT, True), (y - 9, 22, "New list", 15, look.TEXT, True),
                                                 (y + 14, 20, f"Any of the {len(list_types.TYPES)} types", 12, look.SOFT, False)):
            look.write(p, look.font(px, bold=bold), color,
                       QRectF(area.left(), top, area.width(), high), Qt.AlignCenter | Qt.TextDontClip, text)
        p.end()


class FolderGrid(QWidget):
    """The folders, as many to a row as fit, sharing its width."""

    LEAST, LEAST_OF_MANY, GAP, BELOW = 410, 500, 16, 20  # how narrow one may be: of two in a row, of more

    def __init__(self, folders):
        super().__init__()
        self.folders = folders
        self.columns = 0
        for folder in folders:
            folder.setParent(self)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        width = self.width()
        two = min(2, (width + self.GAP) // (self.LEAST + self.GAP))
        self.columns = columns = max(1, two, (width + self.GAP) // (self.LEAST_OF_MANY + self.GAP))
        each = (width - self.GAP * (columns - 1)) / columns
        for n, folder in enumerate(self.folders):
            row, column = divmod(n, columns)
            left = round(column * (each + self.GAP))
            folder.setGeometry(left, row * (ListFolder.HIGH + self.BELOW), round(column * (each + self.GAP) + each) - left, ListFolder.HIGH)
        rows = -(-len(self.folders) // columns)
        high = max(0, rows * (ListFolder.HIGH + self.BELOW) - self.BELOW)
        if self.height() != high:
            self.setFixedHeight(high)


class TierRow(Raised, Panel):
    """A tier: its name's plate and its pictures on a raised card."""

    def paintEvent(self, _event):
        p = look.painter(self, smooth=False)
        draw_raised(p, look.snap(p, self.rect()), 12)
        p.end()


class PoolBox(Panel):
    """What's left to place, on its folder."""


# ---------- the page ----------
class TierListPage(look.Page):
    message = Signal(str)
    done = Signal(str)  # something that worked
    undoable = Signal(str, object)  # something was taken away, and what puts it back

    def __init__(self, store):
        super().__init__()
        self.store = store
        self.index = None
        self.full_index = None  # (with both Traveler twins: set by the window)
        self.traveler = "Aether"
        self.lists = store.get_setting("tier_lists", []) or []
        self.current = None
        self._tiles = {}
        self._tier_rows = []
        self._save_timer = QTimer(self, singleShot=True, interval=400)
        self._save_timer.timeout.connect(lambda: self.store.set_setting("tier_lists", self.lists))

        self.stack = QStackedWidget()
        self.stack.addWidget(self._build_overview())
        self.stack.addWidget(self._build_editor())
        layout = look.vbox(self, 0)
        layout.addWidget(self.stack)

    def set_index(self, index):
        self.index = index
        self._tiles.clear()  # pictures are made again from the new data when needed
        self._fill_overview()
        if self.current is not None and self.stack.currentIndex() == 1:
            self._open(self.current)

    def _changed(self):
        self._save_timer.start()

    # ----- the overview: every saved list -----
    def _build_overview(self):
        page = QWidget()
        v = look.vbox(page, (24, 6, 24, 0), 12)
        top = look.hbox(spacing=12)
        heading = label("Tier lists", "LkHeading")
        heading.setMinimumHeight(35)  # (as on the pages with buttons beside it)
        top.addWidget(heading)
        self.count_label = label()
        top.addWidget(self.count_label)
        top.addStretch(1)
        self.search = QLineEdit(placeholderText="Search tier lists")
        self.search.setObjectName("LkInput")
        self.search.setMaximumWidth(240)
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(lambda _: self._fill_overview())
        top.addWidget(self.search, 2)
        self.new_button = push_button("+ New list", "LkRaised", self._new_list, "Start a new list, of any type (Ctrl+N)")
        top.addWidget(self.new_button)
        v.addLayout(top)
        self.overview_scroll = look.scroll_area(bar=False)  # (the wheel scrolls it, as on Home)
        host = PageGround()
        self.cards = look.vbox(host, (0, 0, 0, 20), 16)
        self.overview_scroll.setWidget(host)
        v.addWidget(self.overview_scroll, 1)
        return page

    def _fill_overview(self):
        clear_layout(self.cards)
        many = len(self.lists) >= SEARCH_FROM or bool(self.search.text())
        self.search.setVisible(many)
        self.new_button.setVisible(many)  # (with a few, the place after the last folder starts one)
        text = self.search.text().strip()
        items = self._items() if self.index else {}
        folders = [self._folder(t, items) for t in self.lists if not text or matches(text, t["title"])]
        if not many:
            folders.append(NewFolder(self._new_list))
        if folders:
            self.cards.addWidget(FolderGrid(folders))
        else:
            self.cards.addWidget(label("No tier list matches that."))
        self.cards.addStretch()
        self.count_label.setText(f"{len(self.lists)} saved")

    def _folder(self, tier_list, items):
        picked = tier_list.get("icon")
        actions = [("Open", lambda: self._open(tier_list)), ("Rename", lambda: self._rename(tier_list)),
                   ("Change cover", lambda: self._pick_icon(tier_list))]
        if picked:
            actions.append(("Use the first character as the cover", lambda: self._clear_icon(tier_list)))
        actions.append(("Delete", lambda: self._delete_list(tier_list)))
        return ListFolder(tier_list, items, self.index.characters.get(picked) if self.index and picked else None, actions)

    def _rename(self, tier_list):
        dialog = list_types.RenameDialog("Rename tier list", tier_list["title"], self)
        if dialog.exec() and dialog.text():
            tier_list["title"] = self._unique_title(dialog.text(), ignore=tier_list)
            self._changed()
            self._fill_overview()

    def _clear_icon(self, tier_list):
        tier_list["icon"] = None
        self._changed()
        self._fill_overview()

    def _find(self, list_id):
        return next((t for t in self.lists if t["id"] == list_id), None)

    def _unique_title(self, title, ignore=None):
        taken = {t["title"].lower() for t in self.lists if t is not ignore}
        title = title.strip() or "Tier List"
        if title.lower() not in taken:
            return title
        base = re.sub(r"\s+\d+$", "", title)
        n = 2
        while f"{base} {n}".lower() in taken:
            n += 1
        return f"{base} {n}"

    def start_list(self):
        """Ctrl+N: a new list, unless one is being edited."""
        if self.current is None:
            self._new_list()

    def _new_list(self):
        dialog = list_types.NewListDialog(self)
        if dialog.exec() and dialog.chosen:
            self.add_list(dialog.chosen)

    def add_list(self, kind):
        """A new list of a type, open to fill."""
        tiers, data = list_types.fresh(kind)
        tier_list = {
            "id": f"{int(time.time() * 1000)}",
            "title": self._unique_title("Tier List 1" if kind == "tier" else list_types.NAMES[kind]),
            "icon": None,
            "type": kind,
            "tiers": tiers,
            "data": data,
            "pool": [],
            "kinds": ["c"],
            "tags": True,
            "order": "release",
        }
        self.lists.append(tier_list)
        self._changed()
        self._fill_overview()
        self._open(tier_list)

    def _delete_list(self, tier_list):
        if not confirm(self, f"Delete {tier_list['title'] or 'this tier list'}?",
                       "This deletes the tier list and everything placed in it. You can undo it right after, but not later.", "Delete list"):
            return
        self.moving()
        at = self.lists.index(tier_list)
        self.lists.remove(tier_list)
        self._changed()
        if self.current is tier_list:
            self.current = None
            self.stack.setCurrentIndex(0)
        self._fill_overview()

        def undo():
            self.lists.insert(at, tier_list)
            self._changed()
            self._fill_overview()

        self.undoable.emit(f"{tier_list['title'] or 'Tier list'} deleted", undo)

    def _pick_icon(self, tier_list):
        if not self.index:
            return
        dialog = CharacterSearchDialog(list(self.index.characters.values()), None, self, title="Tier list icon")
        if dialog.exec() and dialog.chosen:
            tier_list["icon"] = dialog.chosen
            self._changed()
            self._fill_overview()
            if self.current is tier_list:
                self._show_icon()

    # ----- the editor -----
    def _build_editor(self):
        page = QWidget()
        outer = look.vbox(page, 0)
        scroll = look.scroll_area()
        outer.addWidget(scroll)
        self.editor_scroll = scroll
        content = DragCatcher(self)
        v = look.vbox(content, (24, 6, 14, 24), 12)
        scroll.setWidget(content)

        # where this is; the picture of it to keep
        top = look.hbox(spacing=10)
        top.addWidget(link("Tier lists", self._close_editor))
        top.addWidget(label("›", "LkTitle"))
        self.crumb = Elided("", "LkTitle")
        top.addWidget(self.crumb, 1)
        top.addWidget(push_button("Copy", "LkTile", self._copy, "Copy a picture of the tier list to the clipboard"))
        top.addWidget(push_button("Save PNG", "LkRaised", self._save_image,
                              "Save a picture of the list as a PNG: you choose where"))
        v.addLayout(top)

        # its icon and title
        names = look.hbox(spacing=12)
        self.icon_button = IconButton(42, lambda: self.current and self._pick_icon(self.current))
        names.addWidget(self.icon_button)
        self.title_edit = QLineEdit()
        self.title_edit.setObjectName("LkTitleInput")
        self.title_edit.setPlaceholderText("Tier list title")
        self.title_edit.setMinimumWidth(180)
        self.title_edit.setMaximumWidth(360)
        self.title_edit.editingFinished.connect(self._title_done)
        names.addWidget(self.title_edit, 3)
        names.addSpacing(4)
        self.hint = Elided()
        names.addWidget(self.hint, 4)
        self.controls = QHBoxLayout()  # what this type has to set
        self.controls.setSpacing(8)
        names.addLayout(self.controls)
        v.addLayout(names)

        self.type_row = list_types.TypeRow()
        self.type_row.picked.connect(self._set_type)
        v.addWidget(self.type_row)
        self.board = list_types.Board(self)
        v.addWidget(self.board)

        self.tiers_box = PageGround()
        self.tiers_layout = look.vbox(self.tiers_box, 0, 8)
        v.addWidget(self.tiers_box)

        # the pictures not placed yet, a tab for each kind; then Reorder, Add / Remove twin, Show / Hide tags
        self.pool_part = QWidget()
        pool = look.vbox(self.pool_part, 0, 0)
        controls = look.hbox(spacing=8)
        self.kind_tabs = FileTabs()
        self.kind_tabs.picked.connect(lambda n: self._show_kind(KINDS[n][0]))
        controls.addWidget(self.kind_tabs, 1)
        self.twin_button = push_button("Add twin", "LkTileSmall", self._toggle_twin)  # the other Traveler twin's pictures
        self.tag_button = push_button("", "LkTileSmall", self._toggle_tags, "The element and weapon symbols on the pictures")
        for button in (push_button("Reorder", "LkTileSmall", self._reorder_pool, "Put the pictures left here back in order, the newest first"),
                       self.twin_button, self.tag_button):
            button.setFixedHeight(30)
            controls.addWidget(button, 0, Qt.AlignTop)
        pool.addLayout(controls)
        self.pool_box = PoolBox(look.TILE, corners=FileTabs.UNDER)
        inside = look.vbox(self.pool_box, (6, 6, 6, 6))
        self.pool = Flow(self, "pool")
        inside.addWidget(self.pool)
        pool.addWidget(self.pool_box)
        v.addWidget(self.pool_part)
        v.addStretch()
        return page

    def moving(self):
        """Another place on this page is about to open. (history.History takes this over.)"""

    def place(self):
        """Which list is open (None: all of them): for history.History."""
        if self.stack.currentIndex() == 0 or self.current is None:
            return None, {}
        return self.current["id"], {"title": self.current["title"]}

    def still_there(self, list_id):
        return list_id is None or self._find(list_id) is not None

    def go_to(self, list_id, _details):
        if list_id == self.place()[0]:
            return
        if list_id is None:
            self._close_editor()
        else:
            self._open(self._find(list_id))

    def _close_editor(self):
        self.moving()
        self._title_done()
        self.stack.setCurrentIndex(0)
        self._fill_overview()

    def _open(self, tier_list):
        if tier_list is None or not self.index:
            return
        self.moving()
        self.current = tier_list
        self.title_edit.setText(tier_list["title"])
        self._show_icon()
        tier_list["kinds"] = (tier_list.get("kinds") or ["c"])[:1]  # (one kind at a time, each under its own tab)
        self._show_tabs()
        self.crumb.set_full(tier_list["title"])
        self._show_tag_button()
        self._show_twin_button()
        tier_list.setdefault("type", "tier")
        tier_list.setdefault("data", {})
        self._sync_pool()
        if tier_list.get("order") != "release":  # (kept from when the grid was alphabetical)
            tier_list["order"] = "release"
            self._sort_pool()
        self._show_type()
        self.stack.setCurrentIndex(1)
        self.editor_scroll.verticalScrollBar().setValue(0)

    def _set_type(self, kind):
        """Make the open list another type (what it was is kept: switching back finds it again)."""
        if self.current is None or kind == self.current["type"]:
            return
        list_types.switch(self.current, kind)
        self._sync_pool()
        self._sort_pool()
        self._changed()
        self._show_type()

    def _show_type(self):
        """The open list as its type shows it."""
        kind = self.current["type"]
        self.type_row.set_current(kind)
        self.hint.set_full(list_types.HINTS[kind])
        self.tiers_box.setVisible(kind == "tier")
        self.board.setVisible(kind != "tier")
        self.pool_part.setVisible(kind not in list_types.GAMES)
        self._show_controls()
        self._render_tiers()
        self.board.ready()
        self.board.fit()
        self.board.update()
        if kind == "h2h":
            self.board.setFocus()

    def _show_controls(self):
        clear_layout(self.controls)
        if self.current["type"] == "tier":
            found = [("pick", [(n, f"{n} columns" if n else "No columns") for n in (0, 2, 3, 4)], len(self.current["data"].get("cols") or ()),
                      self._set_columns), ("button", "+ Add tier", self._add_tier, "Another tier, at the bottom")]
        else:
            found = self.board.controls()
        for control in found:
            if control[0] == "button":
                self.controls.addWidget(push_button(control[1], "LkTile", control[2], control[3]))
                continue
            _, options, current, action = control
            box = Combo()
            for value, text in options:
                box.addItem(text)
            box.setCurrentIndex(next((n for n, (value, _) in enumerate(options) if value == current), 0))
            box.activated.connect(lambda n, o=options, a=action: QTimer.singleShot(0, self, lambda: a(o[n][0])))  # (once it's closed)
            self.controls.addWidget(box)

    # ----- what the board asks for -----
    def board_changed(self):
        self._sync_pool()
        self._changed()
        self._relayout()

    def board_resized(self):
        """The list has other places now: its buttons follow."""
        self.board_changed()
        self.board.fit()
        self.board.update()
        self._show_controls()

    def picture_loaded(self):
        if self.current is not None and self.current.get("type", "tier") != "tier":
            self.board.update()

    def draw(self, tile, kind, size, ratio):
        return draw_picture(tile.source, tile.info, kind, size, ratio, tile.symbol)

    def items_now(self):
        """Every picture there is (see _items), made once for as long as the page is busy with it."""
        if getattr(self, "_items_kept", None) is None:
            self._items_kept = self._items()
            QTimer.singleShot(0, self, lambda: setattr(self, "_items_kept", None))
        return self._items_kept

    def log_dps(self):
        """{picture key: highest DPS} of the logged characters, the highest first."""
        mode = self.store.get_setting("home_dps_mode", "abyss")
        best = {f"c:{char_id}": dps for char_id, dps in self.store.best_of_everyone(mode).items()}
        return dict(sorted(((k, v) for k, v in best.items() if v), key=lambda pair: -pair[1]))

    def group(self, name):
        """The pictures a game deals."""
        items, twins = self.items_now(), self._twin_keys()
        kind = name if name in ("w", "a") else "c"
        keys = [k for k in items if k[0] == kind and k not in twins]
        if name == "log":
            logged = {f"c:{r['char_id']}" for r in self.store.characters()}
            return [k for k in items if k in logged]
        return [k for k in keys if name in ("all", "a") or items[k][2].rarity == 5]

    def edit_place(self, place):
        """Rename or recolour one of the board's places."""
        dialog = TierDialog(place, self, delete=False)
        if dialog.exec():
            place["name"] = dialog.name.text().strip() or place["name"]
            place["color"] = dialog.color
            self.board.changed()

    # ----- the size of the pictures -----
    def base_size(self):
        """About how large they are: larger in a wider window, where more of them fit too."""
        room = max(300, self.editor_scroll.viewport().width() - 62)
        return (44 + room * 0.018) * 1.25

    def flow_placed(self, flow):
        """A row of pictures knows its height: a tier's columns are all as high as the highest."""
        row = next((r for r in self._tier_rows if flow in r.flows), None) if flow is not self.pool else None
        flows = row.flows if row else [flow]
        high = max(f.natural for f in flows)
        for f in flows:
            if f.minimumHeight() != high or f.maximumHeight() != high:
                f.setFixedHeight(high)

    def _show_icon(self):
        self.icon_button.show_character(self.index.characters.get(self.current.get("icon")) if self.current.get("icon") else None)

    def _show_tabs(self):
        """The kinds of pictures as file tabs over the ones left to place."""
        kind = self.current["kinds"][0]
        n = next((i for i, (k, _) in enumerate(KINDS) if k == kind), 0)
        self.kind_tabs.set_tabs([name for _, name in KINDS], n, look.TILE)
        self.pool_box.set_look(look.TILE, FileTabs.UNDER)

    def _title_done(self):
        if self.current is None:
            return
        title = self._unique_title(self.title_edit.text() or "Tier List", ignore=self.current)
        if title != self.title_edit.text():
            self.title_edit.setText(title)
        if title != self.current["title"]:
            self.current["title"] = title
            self.crumb.set_full(title)
            self._changed()

    # ----- the pictures -----
    def _other_twin(self):
        """The Traveler twin not chosen in Settings (whose pictures "Add twin" brings in)."""
        return "Lumine" if self.traveler == "Aether" else "Aether"

    def _twin_keys(self):
        prefix = f"{self._other_twin()} ("
        return {f"c:{c.id}" for c in (self.full_index or self.index).characters.values() if c.name.startswith(prefix)}

    def _items(self):
        """Every picture there is: {key: (kind order, name, info)} (the other twin's too, which the grid
        only shows with "Add twin")."""
        idx = self.index
        out = Items()
        for c in idx.characters.values():
            out[f"c:{c.id}"] = (0, c.name, c)
        if self.full_index is not None:
            for key in self._twin_keys():
                c = self.full_index.characters[key[2:]]
                out[key] = (0, c.name, c)
        for w in idx.weapons.values():
            out[f"w:{w.id}"] = (1, w.name, w)
        for a in idx.artifacts.values():
            out[f"a:{a.id}"] = (2, a.name, a)
        return out

    def _sort_key(self, key, items):
        """The newest first (those with no date yet are the newest), then by name."""
        kind, name, info = items.get(key, (9, key, None))
        when = getattr(info, "release", None)
        if kind == 0:
            when = (when.year, when.month, when.day) if when is not None else (9999, 0, 0)
        return kind, tuple(-n for n in when or ()), name.lower()

    def _sync_pool(self):
        """Every picture not placed is in the pool, once (new ones join at the front, the newest first). Duplicates never are."""
        items = self._items()
        placed = {k for z in list_types.zones_of(self.current) for k in z["items"]}
        pool = [k for k in dict.fromkeys(self.current["pool"]) if k in items and k not in placed and k == original(k)]
        there = {original(k) for k in placed} | set(pool)
        missing = sorted((k for k in items if k not in there), key=lambda k: self._sort_key(k, items))
        self.current["pool"] = missing + pool

    PREPARED = 12  # how many pictures are drawn at a time

    def prepare(self):
        """Draw a few of the characters' pictures before a list is opened. Returns whether there was anything to do."""
        if self.index is None or not self.lists or self.current is not None:
            return False
        items = self._items()
        todo = [k for k in items if k[0] == "c" and k not in self._tiles][:self.PREPARED]
        self._items_cache = items
        for key in todo:
            self.tile(key)
        self._items_cache = None
        return bool(todo)

    def tile(self, key):
        tile = self._tiles.get(key)
        if tile is None:
            items = self._items_cache if getattr(self, "_items_cache", None) else self._items()
            if key not in items:
                return None
            kind, name, info = items[key]
            tile = Tile(key, name, self)
            tile.info = info
            tile.tagged = None
            self._tiles[key] = tile
        if tile.tagged != self._tags():  # made, or the tags were switched since
            tile.tagged = self._tags()
            self._load_picture(tile, key[0], tile.info, tile.tagged)
        return tile

    def _load_picture(self, tile, kind, info, tagged=True):
        """The picture, with (tagged) the character's element or the weapon's type in the corner."""
        def show(pm, symbol=None):
            if pm is not None and tile.tagged == tagged:
                tile.show_picture(pm, symbol)

        def fetch(symbol=None):
            gamedata.load_pixmap(info.icon, lambda pm: show(pm, symbol), bulk=True)

        def weapon_symbol(pm):
            if pm is not None and info.type not in _type_symbols:
                _type_symbols[info.type] = tint(pm, look.TEXT)
            fetch(_type_symbols.get(info.type))

        if tagged and kind == "c":
            look.element_symbol(info.element, 72, fetch)
        elif tagged and kind == "w":
            gamedata.load_pixmap(gamedata.weapon_type_icon_url(info.type), weapon_symbol)
        else:
            fetch()

    def _shown(self, tier):
        """A tier's pictures that exist right now (unreleased ones are left out while they're hidden in
        Settings; they come back in their places when shown)."""
        items = self._items_cache if getattr(self, "_items_cache", None) else self._items()
        return [k for k in tier["items"] if k in items]

    def _pool_keys(self):
        twins = set() if self.current.get("twin") else self._twin_keys()
        return [k for k in self.current["pool"] if k[0] in self.current["kinds"] and k not in twins]

    def _relayout(self):
        """Put every picture where the list says (the ones filtered out of the grid hidden)."""
        self._items_cache = self._items()
        flows = [flow for row in self._tier_rows for flow in row.flows]
        shown = set(self._pool_keys()) | {k for flow in flows for k in self._shown(flow.owner)}
        for key, tile in self._tiles.items():
            if key not in shown:
                tile.hide()
        for flow in flows:
            flow.set_keys(self._shown(flow.owner))
        self.pool.set_keys(self._pool_keys())
        self._items_cache = None

    def _show_kind(self, kind):
        """The pictures of this kind under the tabs."""
        if self.current is not None and self.current["kinds"] != [kind]:
            self.current["kinds"] = [kind]
            self._show_tabs()
            self._changed()
            self._relayout()

    def _tags(self):
        return self.current is None or self.current.get("tags", True)

    def _show_tag_button(self):
        self.tag_button.setText("Hide tags" if self._tags() else "Show tags")

    def _toggle_tags(self):
        self.current["tags"] = not self._tags()
        self._show_tag_button()
        self._changed()
        self._relayout()
        self.board.update()

    def _show_twin_button(self):
        twin = self._other_twin()
        on = bool(self.current and self.current.get("twin"))
        self.twin_button.setText("Remove twin" if on else "Add twin")
        self.twin_button.setToolTip(f"{'Hide' if on else 'Show'} {twin}'s pictures in the grid below "
                                    f"(the Traveler in Settings is {self.traveler})")

    def _toggle_twin(self):
        self.current["twin"] = not self.current.get("twin")
        self._show_twin_button()
        self._changed()
        self._relayout()

    def _reorder_pool(self):
        self._sort_pool()
        self._changed()
        self._relayout()

    def _sort_pool(self):
        items = self._items()
        self.current["pool"].sort(key=lambda k: self._sort_key(k, items))

    # ----- dragging -----
    def drag_started(self, tile):
        if not hasattr(self, "_edge_timer"):
            self._edge_timer = QTimer(self, interval=EDGE_SCROLL_MS)
            self._edge_timer.timeout.connect(self._edge_scroll)
        self._edge_timer.start()

    def drag_ended(self, tile, dropped=True):
        self._edge_timer.stop()
        if not dropped:  # let go off the chart: back to the grid below
            self._return_to_pool(tile.key)

    def _edge_scroll(self):
        """While a picture is dragged near (or past) the top or bottom of the page, the page scrolls that way,
        faster the further in, so it can be carried to a tier or the grid that's off screen."""
        viewport = self.editor_scroll.viewport()
        y = viewport.mapFromGlobal(QCursor.pos()).y()
        height = viewport.height()
        if y < EDGE_SCROLL_ZONE:
            step = -min(EDGE_SCROLL_MAX, (EDGE_SCROLL_ZONE - y) // 3 + 4)
        elif y > height - EDGE_SCROLL_ZONE:
            step = min(EDGE_SCROLL_MAX, (y - height + EDGE_SCROLL_ZONE) // 3 + 4)
        else:
            return
        bar = self.editor_scroll.verticalScrollBar()
        bar.setValue(bar.value() + step)

    def _return_to_pool(self, key):
        """A picture taken off a tier goes back into the grid, first in it (easy to find again). One of several just goes."""
        if self.current is None or not any(key in z["items"] for z in list_types.zones_of(self.current)):
            return
        for place in list_types.zones_of(self.current):
            if key in place["items"]:
                place["items"].remove(key)
        self.current["source"] = self.current["type"]
        last = not self._others(key)
        if last:
            self.current["pool"].insert(0, original(key))
        if last and key[0] not in self.current["kinds"]:  # (its tab, so it can be seen)
            self.current["kinds"] = [key[0]]
            self._show_tabs()
        self._changed()
        self._relayout()
        self.board.update()

    # ----- duplicates -----
    def _others(self, key):
        """Whether what this is a picture of is somewhere else in the list too (the grid included)."""
        places = [z["items"] for z in list_types.zones_of(self.current)] + [self.current["pool"]]
        return any(k != key and original(k) == original(key) for items in places for k in items)

    def _new_copy(self, key):
        """A key for one more of a picture."""
        taken = {k for z in list_types.zones_of(self.current) for k in z["items"]}
        n = 2
        while f"{original(key)}#{n}" in taken:
            n += 1
        return f"{original(key)}#{n}"

    def duplicate(self, key, place, after=None):
        """Another of a picture in a place, right after one that's there or at its end."""
        items = place["items"]
        items.insert(items.index(after) + 1 if after in items else len(items), self._new_copy(key))
        self.current["source"] = self.current["type"]
        self._changed()
        self._relayout()

    def _picture_menu(self, key):
        """(the menu for a picture, {what's in it: what it does})."""
        menu, does = look.menu(self), {}
        tiers = self.current["tiers"]
        # which tier it's in, and which of its columns (one from the grid goes in the first)
        tier, column = next(((t, n) for t in tiers for n, z in enumerate((t, *t.get("cols", ()))) if key in z["items"]), (None, 0))
        if tier is not None:
            here = (tier, *tier.get("cols", ()))[column]
            does[menu.addAction("Duplicate here")] = lambda: self.duplicate(key, here, key)
        to = look.menu(menu)
        to.setTitle("Duplicate to")
        for t in tiers:
            place = (t, *t.get("cols", ()))[column]
            name = t["name"] if len(t["name"]) <= 40 else t["name"][:39] + "…"
            does[to.addAction(name.replace("&", "&&"))] = lambda place=place: self.duplicate(key, place)
        menu.addMenu(to)
        if tier is not None:
            text = "Remove this one" if self._others(key) else "Send back to the grid"
            does[menu.addAction(text)] = lambda: self._return_to_pool(key)
        return menu, does

    def show_picture_menu(self, key, at):
        if self.current is None or self.current["type"] != "tier":
            return
        menu, does = self._picture_menu(key)
        picked = menu.exec(at)
        menu.deleteLater()
        if picked in does:
            does[picked]()

    def move_item(self, key, owner, index, shown_keys, copying=False):
        """A picture dropped at a place (index among what that flow shows) in a tier or the grid. copying: it stays where it
        was too, and another goes there."""
        if self.current is None or copying and owner == "pool":
            return
        if copying:
            key = self._new_copy(key)
        self.current["source"] = self.current["type"]
        # where it was (in the same flow, an index after it moves up by one once it's taken out)
        if owner == "pool":
            before = shown_keys[:index]
        else:
            before = self._shown(owner)[:index]
        placed = [z["items"] for z in list_types.zones_of(self.current) if key in z["items"]]
        for items in placed:
            items.remove(key)
        if key in self.current["pool"]:
            self.current["pool"].remove(key)
        before = [k for k in before if k != key]
        if owner == "pool" and placed and self._others(key):
            pass  # (one of several: it just goes)
        elif owner == "pool":
            key = original(key)
            pool = self.current["pool"]
            if before:  # right after the shown picture it landed after (hidden ones keep their places)
                pool.insert(pool.index(before[-1]) + 1, key)
            else:
                first = next((k for k in pool if k[0] in self.current["kinds"]), None)
                pool.insert(pool.index(first) if first else 0, key)
            if key[0] not in self.current["kinds"]:  # dropped a picture of another kind: show its tab
                self.current["kinds"] = [key[0]]
                self._show_tabs()
        else:
            items = owner["items"]  # right after the shown picture it landed after (hidden ones keep their places)
            items.insert(items.index(before[-1]) + 1 if before else 0, key)
        self._changed()
        self._relayout()
        self.board.update()

    # ----- tiers -----
    def _render_tiers(self):
        layout = self.tiers_layout
        while layout.count():
            item = layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                # the pictures inside belong to the page, not to this row: keep them
                for flow in widget.findChildren(Flow):
                    flow.keys = []  # (resized once more before it's gone, it would take them back)
                for tile in widget.findChildren(Tile):
                    tile.hide()
                    tile.setParent(None)
                widget.hide()
                widget.deleteLater()
        self._tier_rows = []
        tiers = self.current["tiers"] if self.current["type"] == "tier" else []
        names = self.current["data"].get("cols") or []
        if tiers and names:
            heads = QWidget()
            h = look.hbox(heads, (LABEL_WIDTH, 0, 52, 0), COLUMN_GAP)
            for n, name in enumerate(names):
                button = push_button(name, "LkQuiet", lambda n=n: self._rename_column(n), "Click to rename it")
                button.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
                h.addWidget(button, 1)
            layout.addWidget(heads)
        for n, tier in enumerate(tiers):
            top, bottom = 14 if n == 0 else 0, 14 if n == len(tiers) - 1 else 0  # (the first and last round the table off)
            row = TierRow(look.CARD, 12)
            h = look.hbox(row, 0, 0)
            name = TierLabel(tier, self._edit_tier, (top, 0, 0, bottom))
            h.addWidget(name)
            flows = [Flow(self, place) for place in (tier, *tier.get("cols", ()))]
            for i, flow in enumerate(flows):
                if i:
                    line = QFrame()
                    line.setFixedWidth(COLUMN_GAP)
                    line.setObjectName("LkColumnLine")
                    line.setStyleSheet(f"#LkColumnLine {{ background: {look.LINE}; margin: 8px 2px; }}")
                    h.addWidget(line)
                h.addWidget(flow, 1, Qt.AlignTop)
            arrows = QWidget()
            a = look.vbox(arrows, (8, 0, 14, 0), 0)
            a.addStretch()
            for way, step, tip in (("up", -1, "Move this tier up"), ("down", 1, "Move this tier down")):
                arrow = Arrow(way, tip)
                arrow.setEnabled(0 <= n + step < len(tiers))
                arrow.clicked.connect(lambda _=False, t=tier, s=step: self._move_tier(t, s))
                a.addWidget(arrow)
            a.addStretch()
            h.addWidget(arrows)
            row.tier, row.flow, row.flows, row.label, row.arrows = tier, flows[0], flows, name, arrows
            self._tier_rows.append(row)
            layout.addWidget(row)
        self._relayout()

    def _move_tier(self, tier, step):
        tiers = self.current["tiers"]
        n = tiers.index(tier)
        if 0 <= n + step < len(tiers):
            tiers[n], tiers[n + step] = tiers[n + step], tiers[n]
            self._changed()
            self._render_tiers()

    def _edit_tier(self, tier):
        dialog = TierDialog(tier, self)
        if not dialog.exec():
            return
        if dialog.deleted:
            if len(self.current["tiers"]) == 1:
                self.message.emit("A tier list needs at least one tier.")
                return
            whole, at = self.current, self.current["tiers"].index(tier)
            self.current["tiers"].remove(tier)
            still = {original(k) for z in list_types.zones_of(self.current) for k in z["items"]} | set(self.current["pool"])
            back = dict.fromkeys(original(k) for z in (tier, *tier.get("cols", ())) for k in z["items"])
            freed = [k for k in back if k not in still]
            self.current["pool"] = freed + self.current["pool"]  # to the grid, if it was the last

            def undo():
                """The tier, with what was on it, but not what has been put in another one since."""
                for zone in (tier, *tier.get("cols", ())):
                    zone["items"] = [k for k in zone["items"] if original(k) not in freed or original(k) in whole["pool"]]
                whole["pool"] = [k for k in whole["pool"] if k not in freed]
                whole["tiers"].insert(at, tier)
                self._changed()
                if self.current is whole:
                    self._match_columns()
                    self._render_tiers()

            self.undoable.emit(f"Tier {tier['name']} deleted", undo)
        else:
            tier["name"] = dialog.name.text().strip() or tier["name"]
            tier["color"] = dialog.color
        self._changed()
        self._render_tiers()

    def _add_tier(self):
        if self.current is None:
            return
        used = {t["name"] for t in self.current["tiers"]}
        name = next((n for n in ("S", "A", "B", "C", "D", "E", "F") if n not in used), f"Tier {len(used) + 1}")
        self.current["tiers"].append({"name": name, "color": SWATCHES[len(self.current["tiers"]) % len(SWATCHES)],
                                      "items": []})
        self._match_columns()
        self._changed()
        self._render_tiers()

    def _set_columns(self, count):
        """Divide the tiers into columns (0: none). A column taken away leaves its pictures in the one before it."""
        names = self.current["data"].get("cols") or []
        self.current["data"]["cols"] = (names + COLUMN_NAMES[len(names):])[:count]
        self._match_columns()
        self._changed()
        self._render_tiers()

    def _match_columns(self):
        """Every tier has the list's columns. Its own pictures are the first one's; the others are in its "cols"."""
        extra = max(0, len(self.current["data"].get("cols") or ()) - 1)
        for tier in self.current["tiers"]:
            cols = tier.setdefault("cols", [])
            while len(cols) > extra:
                gone = cols.pop()
                (cols[-1] if cols else tier)["items"] += gone["items"]
            while len(cols) < extra:
                cols.append({"items": []})

    def _rename_column(self, n):
        names = self.current["data"]["cols"]
        dialog = list_types.RenameDialog("Column", names[n], self)
        if dialog.exec() and dialog.text():
            names[n] = dialog.text()
            self._changed()
            self._render_tiers()

    # ----- a picture of the list -----
    def _capture(self):
        """The title over the tiers, drawn at CAPTURE_COLUMNS pictures a row (whatever the window's width)."""
        self._title_done()
        if self.current["type"] not in ("tier", "ktc"):
            return self.board.capture(self.current["title"])
        pad, title_h, between, step, edge = 20, 64, 2, CAPTURE_TILE + 6, 8
        names = self.current["data"].get("cols") or [] if self.current["type"] == "tier" else []
        across = {0: CAPTURE_COLUMNS, 2: 5, 3: 4, 4: 3}[len(names)]  # pictures a row, in each column
        each = across * step - 6 + 2 * edge
        inner, heads = each * max(1, len(names)), 34 if names else 0
        rows = []
        for tier in self.current["tiers"]:
            font = tier_font(tier["name"], 1.5)
            text_h = QFontMetrics(font).boundingRect(QRect(0, 0, CAPTURE_LABEL - 24, 10000), Qt.AlignCenter | Qt.TextWordWrap,
                                                     tier["name"]).height() + 16
            places = [self._shown(z) for z in (tier, *tier.get("cols", ()))]
            lines = max(1, *(-(-len(keys) // across) for keys in places))
            rows.append((tier, places, font, max(lines * step - 6 + 2 * edge, text_h)))
        width, height = CAPTURE_LABEL + inner, heads + sum(h for *_, h in rows) + between * (len(rows) - 1)
        ratio = 2
        image = QImage((width + 2 * pad) * ratio, (height + title_h + pad) * ratio, QImage.Format_ARGB32_Premultiplied)
        image.setDevicePixelRatio(ratio)
        image.fill(QColor(look.PAGE))
        p = look.painter(image)
        look.write(p, look.font(26, bold=True), look.TEXT,
                   QRect(pad, 0, width, title_h), Qt.AlignVCenter | Qt.AlignLeft, self.current["title"])
        p.setPen(QColor(look.SOFT))
        p.setFont(look.font(16, bold=True))
        for c, name in enumerate(names):
            p.drawText(QRect(pad + CAPTURE_LABEL + c * each, title_h, each, heads - 6), Qt.AlignCenter, name)
        y = title_h + heads
        for n, (tier, places, font, h) in enumerate(rows):
            top, bottom = 18 if n == 0 else 0, 18 if n == len(rows) - 1 else 0
            color = _soft(tier["color"])
            p.fillPath(rounded(look.snap(p, QRectF(pad, y, width, h)), top, top, bottom, bottom), QColor(look.PANEL))
            p.fillPath(rounded(look.snap(p, QRectF(pad, y, CAPTURE_LABEL, h)), top, 0, 0, bottom), QColor(color))
            look.write(p, font, _ink(color),
                       QRect(pad + 12, y + 6, CAPTURE_LABEL - 24, h - 12), Qt.AlignCenter | Qt.TextWordWrap, tier["name"])
            for c, keys in enumerate(places):
                left = pad + CAPTURE_LABEL + c * each
                if c:
                    p.fillRect(QRectF(left - 1, y + 10, 2, h - 20), QColor(look.LINE))
                for i, key in enumerate(keys):
                    tile = self.tile(key)
                    if tile is None or tile.source is None:
                        continue
                    pm = draw_picture(tile.source, tile.info, key[0], CAPTURE_TILE, ratio, tile.symbol)
                    line, column = divmod(i, across)
                    look.put(p, QRectF(left + edge + column * step, y + edge + line * step, CAPTURE_TILE, CAPTURE_TILE), pm)
            y += h + between
        p.end()
        return image

    def _copy(self):
        if self.current is None:
            return
        QApplication.clipboard().setImage(self._capture())
        self.done.emit(f"Copied a picture of “{self.current['title']}” to the clipboard")

    def _save_image(self):
        if self.current is None:
            return
        SAVE_DIR.mkdir(exist_ok=True)
        name = re.sub(r'[<>:"/\\|?*]+', "_", self.current["title"]).strip(" .") or "Tier List"
        path = SAVE_DIR / f"{name}.png"
        n = 2
        while path.exists():  # (the suggested name: one that's free in the folder)
            path = SAVE_DIR / f"{name} ({n}).png"
            n += 1
        # ask where (starting in "Saved Tier Lists", or wherever the last one was saved)
        start = pathlib.Path(self.store.get_setting("tier_save_dir", str(SAVE_DIR)))
        if not start.is_dir():
            start = SAVE_DIR
        chosen, _ = QFileDialog.getSaveFileName(self, "Save tier list as PNG", str(start / path.name), "PNG image (*.png)")
        if not chosen:
            return  # cancelled
        if not chosen.lower().endswith(".png"):
            chosen += ".png"
        path = pathlib.Path(chosen)
        self.store.set_setting("tier_save_dir", str(path.parent))
        if self._capture().save(str(path)):
            self.done.emit(f"Saved {path.name} in {path.parent.name}")
        else:
            self.message.emit(f"Couldn't save {path}")
