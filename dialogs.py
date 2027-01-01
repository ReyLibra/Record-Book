"""Popups: pickers, editors and confirmations.

Every popup is a Popup: no window frame, a rounded box centred over the app, which is dimmed behind it. Clicking
outside the box (or pressing Esc) closes it. The pickers are SearchPopups: a search bar with the matches under it.
"""

from PySide6.QtCore import QEvent, QPointF, QRectF, QSize, QStringListModel, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import (QAbstractButton, QAbstractItemView, QDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QPushButton, QSizePolicy, QStyle, QStyledItemDelegate, QWidget)

import gamedata
import look
from database_parts import two_lines
from look import Elided, LevelBox, Panel, Picture, Segments, label, rounded
from search import matches, signature_query
from widgets import shape_icon
from window_frame import corner_radius

DIM = QColor(8, 8, 9, 158) if look.DARK else QColor(31, 42, 90, 115)  # over the app, behind a popup
MARGIN = 24  # smallest gap between the box and the window edge
CORNERS = 20
NAME_ROLE = Qt.UserRole + 1
UNDER_ROLE = Qt.UserRole + 2
URL_ROLE = Qt.UserRole + 3
RARITY_ROLE = Qt.UserRole + 4
ELEMENT_ROLE = Qt.UserRole + 5
HEADING_ROLE = Qt.UserRole + 6


class Popup(QDialog):
    """A frameless popup over the dimmed main window. Put content in self.body.

    width/height size the box (height None: as tall as its content); it shrinks to fit small windows. note: a line
    under the title (self.note).
    """

    def __init__(self, parent=None, title="", width=440, height=None, note=""):
        super().__init__(parent)
        self.setObjectName("Popup")
        self.setWindowFlags(Qt.Dialog | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setModal(True)
        self._box_size = (width, height)
        self._host = parent.window() if parent else None
        self.main = self.cancel = self.close_button = None

        outer = look.vbox(self, (MARGIN, MARGIN, MARGIN, MARGIN))
        self.panel = QFrame()
        self.panel.setObjectName("LkPopup")
        outer.addWidget(self.panel, 0, Qt.AlignCenter)
        self.frame = look.vbox(self.panel, 0, 0)
        self.body = look.vbox(margins=(24, 18, 24, 22), spacing=12)
        self.frame.addLayout(self.body, 1)
        if title:
            self.body.addLayout(self._head(title, note))

    def _head(self, title, note):
        head = look.hbox(spacing=12)
        words = look.vbox(spacing=2)
        self.title = Elided(title, "LkPopupTitle")
        words.addWidget(self.title)
        self.note = label(note)
        self.note.setVisible(bool(note))
        words.addWidget(self.note)
        head.addLayout(words, 1)
        self.close_button = look.close_button(self.reject)
        head.addWidget(self.close_button, 0, Qt.AlignTop)
        return head

    def banner(self, title, note, color, picture):
        """A coloured top with a picture, in place of the plain title."""
        top = Panel(color, corners=(CORNERS, CORNERS, 0, 0))
        row = look.hbox(top, (24, 16, 24, 16), 14)
        row.addWidget(picture)
        row.addLayout(self._head(title, note), 1)
        self.frame.insertWidget(0, top)

    def foot(self, main, danger=False, left=None):
        """Cancel and what the popup does (self.main: accepts it), at the bottom right. left: a widget across from them."""
        self.body.addSpacing(4)
        row = look.hbox(spacing=10)
        if left is not None:
            row.addWidget(left)
        row.addStretch()
        self.cancel = QPushButton("Cancel")
        self.cancel.setObjectName("LkTile")
        self.cancel.clicked.connect(self.reject)
        self.main = QPushButton(main)
        self.main.setObjectName("LkDelete" if danger else "LkMain")
        self.main.clicked.connect(self.accept)
        for button in (self.cancel, self.main):
            button.setCursor(Qt.PointingHandCursor)
            button.setMinimumHeight(38)
            row.addWidget(button)
        self.body.addLayout(row)
        return self.main

    # ----- cover the main window -----
    def _cover(self):
        if not self._host:
            return
        self.setGeometry(self._host.geometry())
        width, height = self._box_size
        width, room = min(width, self.width() - 2 * MARGIN), self.height() - 2 * MARGIN
        self.panel.setFixedWidth(width)
        if not height:
            self.frame.activate()
            height = (self.frame.totalHeightForWidth(width) if self.frame.hasHeightForWidth()
                      else self.frame.totalSizeHint().height())
        self.panel.setFixedHeight(min(height, room))

    def refit(self):
        """What's in it changed: as tall as that needs."""
        if self.isVisible():
            self._cover()

    def showEvent(self, event):
        for button in self.findChildren(QPushButton):  # (Enter presses the main button, not whichever is first)
            button.setAutoDefault(False)
        danger = self.main is not None and self.main.objectName() == "LkDelete"
        if self.main is not None:  # (deleting something is never one key away)
            (self.cancel if danger else self.main).setDefault(True)
        if self.focusWidget() in (None, self.close_button):
            (self.cancel if danger else self).setFocus()
        self._cover()
        if self._host:
            self._host.installEventFilter(self)
        super().showEvent(event)

    def done(self, result):
        if self._host:
            self._host.removeEventFilter(self)
        super().done(result)

    def eventFilter(self, obj, event):
        # follow the main window if it's moved, resized or maximized while the popup is open
        if obj is self._host and event.type() in (QEvent.Move, QEvent.Resize, QEvent.WindowStateChange):
            self._cover()
        return False

    def paintEvent(self, event):
        p = look.painter(self, smooth=False)
        r = corner_radius(self._host)  # (dims the window, not what's around its corners)
        p.fillPath(rounded(look.snap(p, look.snap(p, self.rect())), r, r, r, r), DIM)
        p.end()

    def mousePressEvent(self, event):
        if not self.panel.geometry().contains(event.position().toPoint()):
            self.reject()  # clicked outside the box
            return
        super().mousePressEvent(event)


def paragraph(text):
    out = label(text, "LkProse")
    out.setWordWrap(True)
    return out


def confirm(parent, title, text, yes="Yes"):
    """Ask before something is removed; True if confirmed."""
    dialog = Popup(parent, title, width=440)
    dialog.body.addWidget(paragraph(text))
    dialog.foot(yes, danger=True)
    return dialog.exec() == QDialog.Accepted


# ---------- the search pickers ----------
_tiles = {}  # (address, rarity, element) -> the picture as the lists show it
PICTURE = 44


class _Rows(QStyledItemDelegate):
    """Draws a match: its picture, name and what it is; a box to tick when several can be picked."""

    def __init__(self, view):
        super().__init__(view)
        self.view = view
        self._asked, self._symbols = set(), {}

    def sizeHint(self, _option, index):
        return QSize(100, 30 if index.data(HEADING_ROLE) else self.view.row_height)

    def _update(self):
        try:
            self.view.viewport().update()
        except RuntimeError:  # (closed before the picture came)
            pass

    def _tile(self, index):
        """The picture (asked for when it's first drawn: most matches never are)."""
        url, rarity, element = index.data(URL_ROLE), index.data(RARITY_ROLE), index.data(ELEMENT_ROLE)
        key = (url, rarity, element)
        if key not in _tiles and url and key not in self._asked:
            self._asked.add(key)

            def loaded(pm):
                if pm is not None:
                    _tiles[key] = look.tile_pixmap(pm, PICTURE, 12, None if element else look.RARITY.get(rarity),
                                                   whole=not element)
                    self._update()

            gamedata.load_pixmap(url, loaded)
        return _tiles.get(key)

    def _symbol(self, element):
        if element not in self._symbols:
            self._symbols[element] = None

            def loaded(pm):
                self._symbols[element] = pm
                self._update()

            look.element_symbol(element, 24, loaded)
        return self._symbols[element]

    def paint(self, p, option, index):
        area = QRectF(option.rect)
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        heading = index.data(HEADING_ROLE)
        if heading:
            look.write(p, look.font(13), look.SOFT, area.adjusted(12, 4, 0, -2), Qt.AlignVCenter, heading)
            p.restore()
            return
        current = bool(option.state & QStyle.State_Selected)
        if current or option.state & QStyle.State_MouseOver:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(look.TILE if current else look.mix(look.CARD, look.TILE, 0.5)))
            look.box(p, area.adjusted(0, 1, 0, -1), 12)
        middle = area.center().y()
        spot = QRectF(area.left() + 10, middle - PICTURE / 2, PICTURE, PICTURE)
        pm = self._tile(index)
        if pm is not None:
            look.put(p, spot, pm)
        else:
            p.fillPath(look.rounded(look.snap(p, spot), 12, 12, 12, 12), QColor(look.TILE))
        element = index.data(ELEMENT_ROLE)
        symbol = self._symbol(element) if element in look.ELEMENTS else None
        if symbol is not None:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(look.CARD))
            p.drawEllipse(QRectF(spot.left() + 2, spot.top() + 2, 16, 16))
            look.put(p, QRectF(spot.left() + 4.5, spot.top() + 4.5, 11, 11), symbol)
        ticked = self.view.ticked
        left, right = spot.right() + 14, area.right() - (44 if ticked is not None else 106 if current else 14)
        under = index.data(UNDER_ROLE)
        p.setPen(QColor(look.TEXT))
        p.setFont(look.font(14, bold=True))
        line = QRectF(left, middle - (20 if under else 11), right - left, 22)
        p.drawText(line, Qt.AlignVCenter, p.fontMetrics().elidedText(index.data(NAME_ROLE), Qt.ElideRight, int(line.width())))
        p.setPen(QColor(look.SOFT))
        p.setFont(look.font(13))
        if under:
            line = QRectF(left, middle + 1, right - left, 18)
            p.drawText(line, Qt.AlignVCenter, p.fontMetrics().elidedText(under, Qt.ElideRight, int(line.width())))
        if ticked is not None:
            draw_tick(p, QRectF(area.right() - 34, middle - 11, 22, 22), index.data(Qt.UserRole) in ticked)
        elif current:
            p.drawText(area.adjusted(0, 0, -14, 0), Qt.AlignVCenter | Qt.AlignRight, "Enter to pick")
        p.restore()


def draw_tick(p, box, on):
    if on:
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(look.ACCENT))
        look.box(p, box, 6)
        p.setPen(QPen(QColor(look.ON_ACCENT), 2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        x, y = box.center().x(), box.center().y()
        p.drawPolyline(QPolygonF([QPointF(x - 5, y), QPointF(x - 1.5, y + 3.5), QPointF(x + 5, y - 4)]))
    else:
        p.setPen(QPen(QColor(look.SOFT), 1.5))
        p.setBrush(Qt.NoBrush)
        look.box(p, box.adjusted(0.75, 0.75, -0.75, -0.75), 6)


class _Item(QListWidgetItem):
    """A match, or a heading: sorted by its place (group, whether it's a lesser match, as added)."""

    place = (0, 0, 0)

    def __lt__(self, other):
        return self.place < other.place


class _IconList(QListWidget):
    """The matches. weapons: its items are weapons (data: the weapon id), so a search can also ask for a
    character's signature ("chiori sig"). ticked: the ids picked so far, when several can be (None: just one)."""

    def __init__(self, weapons=False, row_height=58):
        super().__init__()
        self.setObjectName("LkResults")
        self.weapons, self.row_height, self.ticked = weapons, row_height, None
        self._items, self._group = [], 0
        self.setItemDelegate(_Rows(self))
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.NoFocus)  # (typing always goes to the search bar; it passes the arrow keys on)
        self.viewport().setAttribute(Qt.WA_Hover)

    def add(self, name, under, icon_url, data, tooltip="", rarity=0, element=None):
        """element: a character's (their portrait gets its symbol)."""
        item = _Item(name)
        for role, value in ((Qt.UserRole, data), (NAME_ROLE, name), (UNDER_ROLE, under), (URL_ROLE, icon_url),
                            (RARITY_ROLE, rarity), (ELEMENT_ROLE, element)):
            item.setData(role, value)
        if tooltip:
            item.setToolTip(tooltip)
        return self._put(item, 1)

    def heading(self, text):
        self._group += 1
        item = _Item(text)
        item.setData(HEADING_ROLE, text)
        item.setFlags(Qt.NoItemFlags)
        return self._put(item, 0)

    def _put(self, item, rank):
        item.place = (self._group, rank, len(self._items))
        self._items.append(item)
        self.addItem(item)
        return item

    def clear(self):
        super().clear()
        self._items, self._group = [], 0

    def filter(self, text, keep=False):
        """Show items matching the search, shorthand included ("VV", "TotM", "Childe"), and for weapons
        signatures ("Nefer sig", "HT signature", "sig" on its own: every signature weapon). Names that start with
        the search come before ones that only have it inside. The first match becomes the current one, unless keep and the current one still shows. Returns how many match."""
        who = signature_query(text) if self.weapons else None
        typed = bool(text.strip())
        shown, first, heading, start = 0, None, None, text.strip().lower()
        for item in self._items:
            if not item.data(HEADING_ROLE):
                group, _, n = item.place
                item.place = (group, 1 if typed and item.data(NAME_ROLE).lower().startswith(start) else 2, n)
        self.sortItems()
        for i in range(self.count()):
            item = self.item(i)
            if item.data(HEADING_ROLE):
                item.setHidden(True)  # (until something under it shows)
                heading = item
                continue
            ticked = self.ticked is not None and item.data(Qt.UserRole) in self.ticked  # (always listed)
            name = item.data(NAME_ROLE)
            if who is None:
                found = typed and matches(text, name)
            else:
                owners = gamedata.SIGNATURES.get(item.data(Qt.UserRole)) or []
                found = bool(owners) and (not who or any(matches(who, owner) for owner in owners))
            item.setHidden(not (found or ticked))
            if not (found or ticked):
                continue
            shown += 1
            if heading is not None:
                heading.setHidden(False)
            if found and not ticked:
                first = first or item
        current = self.currentItem()
        if not (keep and current is not None and not current.isHidden()):
            self.setCurrentItem(first)
            self.scrollToTop()
        return shown

    def content_height(self):
        return sum(30 if self.item(i).data(HEADING_ROLE) else self.row_height
                   for i in range(self.count()) if not self.item(i).isHidden())


def _kind(info):
    """'Cryo Sword, 5-star'."""
    return f"{gamedata.pretty(info.element)} {gamedata.weapon_type_name(info.weapon_type)}, {info.rarity}-star"


SEARCH_WIDTH = 620  # the search bar and results
SEARCH_HEIGHT = 10_000  # (as tall as the window: the bar sits near its middle, the matches fill the space below)
SEARCH_RAISE = 0.35  # how far the bar sits above the middle: this share of the way from the middle to the top
BAR = 54


class SearchPopup(Popup):
    """A search over the dimmed app: a big search bar and, as you type, the matches under it (names, the
    community's shorthand, and for weapons signatures: "chiori sig"). Clicking a match or Enter picks it (accept()
    reads self.list's current item); Esc or a click on the dimmed app closes it. self.controls is a row under the
    bar for anything else the pick needs (a weapon's refinement): show self.control_card to use it.
    hint: said while nothing is typed; tip: under the matches."""

    def __init__(self, parent, placeholder, weapons=False, picks=True, hint="", tip="", row_height=58):
        super().__init__(parent, "", SEARCH_WIDTH, SEARCH_HEIGHT)
        self.panel.setObjectName("SearchPanel")
        self.body.setContentsMargins(0, 0, 0, 0)
        self.body.setSpacing(10)
        self._above = QWidget()  # (as tall as puts the bar in the middle of the screen: see _centre)
        self._above.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.body.addWidget(self._above)
        self.bar = QFrame()
        self.bar.setObjectName("LkFind")
        self.bar.setFixedHeight(BAR)
        row = look.hbox(self.bar, (18, 2, 14, 2), 12)
        glass = QLabel()
        glass.setPixmap(shape_icon("search", look.TEXT, 40).pixmap(20, 20))
        row.addWidget(glass)
        self.search = QLineEdit(placeholderText=placeholder)
        self.search.setObjectName("LkFindText")
        row.addWidget(self.search, 1)
        self.clear = look.push_button("✕", "LkPopupClose", self._clear)
        self.clear.setFixedSize(26, 26)
        self.clear.setFocusPolicy(Qt.NoFocus)
        row.addWidget(self.clear)
        self.body.addWidget(self.bar)

        self.control_card = Panel(look.CARD, 16)
        self.controls = look.hbox(self.control_card, (14, 11, 14, 11), 12)
        self.control_card.hide()
        self.body.addWidget(self.control_card)

        self.results = Panel(look.CARD, 16)
        inside = look.vbox(self.results, (8, 8, 0, 0), 0)
        self.list = _IconList(weapons, row_height)
        inside.addWidget(self.list)
        self.line = look.Rule()
        inside.addWidget(self.line)
        self._idle_hint = hint or "Type to search. Enter picks the top match, Esc closes."
        self._tip = tip or "Arrow keys move, Enter picks, Esc closes"
        self.hint = label(self._idle_hint)
        self.hint.setAlignment(Qt.AlignCenter)
        self.hint.setFixedHeight(34)
        inside.addWidget(self.hint)
        self.body.addWidget(self.results)
        self.body.addStretch()  # (keeps the bar at the top while there are no results)
        self.search.textChanged.connect(self._typed)
        if picks:
            self.list.itemClicked.connect(lambda _: self.accept())
        self.search.setFocus()
        self._typed("")

    def _clear(self):
        if self.search.text():
            self.search.clear()
            self.search.setFocus()
        else:
            self.reject()

    def _cover(self):
        super()._cover()
        self._centre()

    def _centre(self):
        """The bar a little above the middle of the screen (SEARCH_RAISE of the way up from it), the matches below
        it (the box covers the window's height)."""
        box = self.height() - 2 * MARGIN
        above = max(0, int((box - BAR) / 2 * (1 - SEARCH_RAISE)))
        self._above.setFixedHeight(above)
        room = box - above - BAR - 2 * self.body.spacing() - 43
        if not self.control_card.isHidden():
            room -= self.control_card.sizeHint().height() + self.body.spacing()
        self.list.setFixedHeight(max(self.list.row_height, min(self.list.content_height(), room)))

    def _typed(self, text, keep=False):
        found = self.list.filter(text, keep)
        self.list.setVisible(found > 0)
        self.line.setVisible(found > 0)
        self.hint.setText(self._tip if found else "No matches" if text.strip() else self._idle_hint)
        self.clear.setToolTip("Clear" if text else "Close (Esc)")
        self.clear.setAccessibleName("Clear" if text else "Close")
        if self.isVisible():
            self._centre()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            self.accept()  # (the top match, or the one picked with the arrow keys)
        elif event.key() in (Qt.Key_Down, Qt.Key_Up, Qt.Key_PageDown, Qt.Key_PageUp) and not self.list.isHidden():
            self.list.keyPressEvent(event)
        else:
            super().keyPressEvent(event)

    def mousePressEvent(self, event):
        # the box itself is see-through: a click anywhere that isn't the bar, the results or a control closes it
        spot = self.panel.mapFrom(self, event.position().toPoint())
        if not self.panel.rect().contains(spot) or self.panel.childAt(spot) is None:
            self.reject()
            return
        QDialog.mousePressEvent(self, event)

    def picked(self):
        """The match to use: the current one, if it's showing."""
        item = self.list.currentItem()
        return item if item is not None and not item.isHidden() and not self.list.isHidden() else None


class PickOne(SearchPopup):
    """Search, then pick one item (self.chosen: its id)."""

    chosen = None

    def accept(self):
        item = self.picked()
        if item is None:
            return
        self.chosen = item.data(Qt.UserRole)
        super().accept()


class CharacterSearchDialog(PickOne):
    """Type to search, then pick one character to add."""

    def __init__(self, characters, element, parent=None, title=None, tip=""):
        title = title or f"Add {gamedata.pretty(element)} character"
        super().__init__(parent, f"{title}: type a name, like Childe, HT or Kazu", tip=tip,
                         hint="" if characters else "Every character of this element is already logged.")
        for c in sorted(characters, key=lambda c: c.name):
            self.list.add(c.name, _kind(c), c.icon, c.id, rarity=c.rarity, element=c.element)


class WeaponDialog(SearchPopup):
    """Pick a weapon of the character's type and a refinement R1–R5 (Enter with nothing typed keeps the
    current weapon, at the refinement chosen; so does Save, which shows once the refinement is changed)."""

    def __init__(self, weapons, current_id=None, refinement=1, parent=None):
        current = next((w for w in weapons if w.id == current_id), None)
        super().__init__(parent, "Type a weapon, like Homa, PJWS or Chiori sig", weapons=True,
                         tip="Type a character and \"sig\" to find their signature weapon",
                         hint="Type to search, or press Enter to keep this weapon." if current else "")
        self.weapon_id = None
        self.refinement = self._before = refinement
        self.current_id = current_id
        for w in sorted(weapons, key=lambda w: (-w.rarity, w.name)):
            self.list.add(w.name, f"{w.rarity}-star {gamedata.weapon_type_name(w.type).lower()}", w.icon, w.id, rarity=w.rarity)
        if current:
            self.controls.addWidget(Picture(current.icon, 40, 9, look.RARITY.get(current.rarity), whole=True))
        words = look.vbox(spacing=1)
        words.addWidget(Elided(current.name if current else "No weapon yet", "LkStrong"))
        words.addWidget(Elided("Equipped now" if current else "Pick a refinement, then a weapon"))
        self.controls.addLayout(words, 1)
        self.controls.addWidget(label("Refinement"))
        self.refine = Segments([(str(n), f"R{n}", f"Refinement {n}") for n in range(1, 6)], str(refinement))
        self.refine.picked.connect(self._refined)
        self.controls.addWidget(self.refine)
        self.keep = look.push_button("Save", "LkMain", self._keep, "Keep this weapon at the new refinement")
        self.keep.hide()
        self.controls.addWidget(self.keep)
        self.control_card.show()

    def _refined(self, key):
        self.refinement = int(key)
        self.keep.setVisible(bool(self.current_id) and self.refinement != self._before)
        self.search.setFocus()

    def _keep(self):
        self.weapon_id = self.current_id
        QDialog.accept(self)

    def accept(self):
        item = self.picked()
        if item is None and (not self.current_id or self.search.text().strip()):
            return  # nothing picked yet
        self.weapon_id = item.data(Qt.UserRole) if item is not None else self.current_id
        super().accept()


class ArtifactDialog(SearchPopup):
    """Pick one artifact set (4-piece) or two sets (2-piece + 2-piece): click (or Enter) ticks a match, Done
    keeps the choice."""

    def __init__(self, artifacts, current_ids=(), parent=None):
        super().__init__(parent, "Type an artifact set, like VV, TotM or EoSF", picks=False,
                         tip="One set is 4-piece, two sets are 2-piece each",
                         hint="Type to search. One set is 4-piece, two sets are 2-piece each.")
        self.chosen = []
        self._sets = {a.id: a for a in sorted(artifacts, key=lambda a: (-a.rarity, a.name))}
        self._order = [i for i in current_ids if i in self._sets]  # selection order: first chosen is the base picture
        self.list.ticked = self._order
        self.list.itemClicked.connect(self._clicked)
        self.pictures = look.hbox(spacing=6)
        self.controls.addLayout(self.pictures)
        words = look.vbox(spacing=1)
        self.summary, self.names = Elided("", "LkStrong"), Elided()
        words.addWidget(self.summary)
        words.addWidget(self.names)
        self.controls.addLayout(words, 1)
        cancel = QPushButton("Cancel")
        cancel.setObjectName("LkTile")
        cancel.clicked.connect(self.reject)
        self.ok = QPushButton("Done")
        self.ok.setObjectName("LkMain")
        self.ok.clicked.connect(self.accept)
        for button in (cancel, self.ok):
            button.setCursor(Qt.PointingHandCursor)
            button.setFocusPolicy(Qt.NoFocus)
            self.controls.addWidget(button)
        self.control_card.show()
        self._show()

    def keyPressEvent(self, event):
        # Enter ticks the top match instead of closing; with nothing typed, it's done
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            item = self.picked()
            if not self.search.text().strip():
                self.accept()
            elif item:
                self._clicked(item)
            return
        super().keyPressEvent(event)

    def _clicked(self, item):
        set_id = item.data(Qt.UserRole)
        if set_id is None:  # (a heading)
            return
        if set_id in self._order:
            self._order.remove(set_id)
        else:
            self._order.append(set_id)
            del self._order[:-2]  # (the two most recent picks)
        QTimer.singleShot(0, self, lambda: self._show(set_id))  # (once the list is done with the click)

    def _show(self, current=None):
        """List what's ticked first, then the rest."""
        self.list.clear()
        rest = [i for i in self._sets if i not in self._order]
        for title, ids in (("Chosen", self._order), ("Matches", rest)):
            self.list.heading(title)
            for set_id in ids:
                a = self._sets[set_id]
                bonuses = [gamedata.clean(b).strip() for b in a.bonuses]
                item = self.list.add(a.name, f"2-piece: {' '.join(bonuses[0].split())}" if bonuses else "Artifact set", a.icon,
                                     a.id, tooltip="\n".join(f"{n}-piece: {b}" for n, b in zip((2, 4), bonuses)), rarity=a.rarity)
                if set_id == current:
                    self.list.setCurrentItem(item)
        while self.pictures.count():
            self.pictures.takeAt(0).widget().deleteLater()
        for set_id in self._order:
            a = self._sets[set_id]
            self.pictures.addWidget(Picture(a.icon, 40, 9, look.RARITY.get(a.rarity), whole=True))
        self.summary.set_full(("Nothing chosen yet", "4-piece", "2-piece and 2-piece")[len(self._order)])
        self.names.set_full(", ".join(self._sets[i].name for i in self._order) or "Pick one set, or two")
        self.ok.setEnabled(bool(self._order))
        self._typed(self.search.text(), keep=True)

    def accept(self):
        if not self._order:
            return
        self.chosen = list(self._order)
        super().accept()


# ---------- a character's build ----------
def relabel_talent_box(box, plus):
    """A talent's level picker (its index: the base level - 1) listing the levels as they show with the
    constellation's plus levels added, highlighted when there are some (Nefer's Skill at C3: 4 … 15)."""
    index, levels = box.currentIndex(), [str(base + plus) for base in range(1, 16 - plus)]
    if [box.itemText(n) for n in range(box.count())] == levels and (box.property("boosted") or "false") == ("true" if plus else "false"):
        return
    box.blockSignals(True)
    if isinstance(box.model(), QStringListModel):
        box.model().setStringList(levels)
    else:
        box.clear()
        box.addItems(levels)
    box.setMaxVisibleItems(box.count())
    box.setCurrentIndex(max(0, min(index, box.count() - 1)))
    box.blockSignals(False)
    box.setProperty("boosted", "true" if plus else "false")
    box.style().unpolish(box)
    box.style().polish(box)
    box.setToolTip(box.toolTip().split("  (")[0] + (f"  (+{plus} from the constellation)" if plus else ""))
    if box.currentIndex() != index:
        box.currentIndexChanged.emit(box.currentIndex())


class PickBox(LevelBox):
    """A level picker with an arrow; its level is highlighted when the "boosted" property says so."""

    def __init__(self, items, index, tooltip, width):
        super().__init__(items, index, tooltip)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.setFixedSize(width, 34)
        self.view().setMinimumWidth(max(64, width))

    def boost(self, on):
        self.setProperty("boosted", "true" if on else "false")
        self.update()

    def paintEvent(self, _event):
        p = look.painter(self, smooth=False)
        active = self.hasFocus() or self.underMouse()
        p.setPen(QPen(QColor(look.HIGHLIGHT if active else look.LINE), 1))
        p.setBrush(QColor(look.CARD))
        look.box(p, look.snap(p, self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 9)
        look.write(p, look.font(13, bold=True), look.HIGHLIGHT if self.property("boosted") == "true" else look.TEXT,
                   self.rect().adjusted(12, 0, -20, 0), Qt.AlignVCenter, self.currentText())
        look.chevron(p, self.width() - 15, self.height() / 2, "down", look.SOFT, size=4)
        p.end()


class GearCard(look.Lit, QAbstractButton):
    """The build's weapon or artifacts, to click and change."""

    def __init__(self, title):
        super().__init__()
        self._title, self._name, self._under, self._pictures = title, "", "", []
        self.setFixedHeight(118)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.setCursor(Qt.PointingHandCursor)

    def show_gear(self, items, name, under):
        """items: the weapon, or one or two artifact sets ([]: nothing chosen)."""
        self._name, self._under = name, under
        size = 64 if len(items) < 2 else 44
        self._pictures = [None] * len(items)
        self.setAccessibleName(f"{self._title}: {name}")
        self.setToolTip("\n".join(i.name for i in items) + ("\nClick to change" if items else "Click to choose"))
        for n, item in enumerate(items):
            def loaded(pm, n=n, item=item, pictures=self._pictures):
                if pm is not None:
                    pictures[n] = look.tile_pixmap(pm, size, size * 0.2, look.RARITY.get(item.rarity), whole=True)
                    self.update()

            gamedata.load_pixmap(item.icon, loaded)
        self.update()

    def paintEvent(self, _event):
        p = look.painter(self)
        active = self.underMouse() or self.hasFocus()
        p.setPen(QPen(QColor(look.HIGHLIGHT), 1.5) if active else Qt.NoPen)
        p.setBrush(QColor(look.TILE))
        look.box(p, look.snap(p, self.rect()).adjusted(1, 1, -1, -1), 11)
        look.write(p, look.font(13), look.SOFT, QRectF(14, 9, 120, 20), Qt.AlignVCenter, self._title)
        spot = QRectF(14, 38, 64, 64)
        if self._pictures:
            look.write(p, look.font(13, bold=True), look.HIGHLIGHT,
                       QRectF(self.width() - 94, 9, 80, 20), Qt.AlignVCenter | Qt.AlignRight, "Change")
            for n, pm in enumerate(self._pictures):
                size = 64 if len(self._pictures) == 1 else 44
                at = QRectF(spot.left() + n * 20, spot.top() + n * 20, size, size)
                if n:  # (a gap around the one in front)
                    p.fillPath(look.rounded(look.snap(p, at.adjusted(-2, -2, 2, 2)), 12, 12, 12, 12), QColor(look.TILE))
                if pm is not None:
                    look.put(p, at, pm)
        else:
            p.setPen(QPen(QColor(look.HIGHLIGHT if active else look.SOFT), 1))
            p.setBrush(QColor(look.CARD))
            look.box(p, spot.adjusted(0.5, 0.5, -0.5, -0.5), 12)
            look.write(p, look.font(26, bold=True), look.HIGHLIGHT, spot, Qt.AlignCenter, "+")
        p.setPen(QColor(look.TEXT))
        p.setFont(look.font(13, bold=True))
        room = self.width() - 102
        lines = two_lines(self._name, p.fontMetrics(), room)
        y = spot.center().y() - (len(lines) * 17 + 19) / 2
        for line in lines:
            p.drawText(QRectF(90, y, room, 17), Qt.AlignVCenter, line)
            y += 17
        look.write(p, look.font(13), look.SOFT, QRectF(90, y + 1, room, 18), Qt.AlignVCenter, self._under)
        p.end()


def constellation_row(current, on_pick):
    """'Constellation' and C0–C6 to pick from."""
    row = QHBoxLayout()
    row.addWidget(label("Constellation", "LkTitle"), 1)
    box = Segments([(str(n), f"C{n}", f"Constellation {n}") for n in range(7)], str(current))
    for button in box.buttons.values():
        button.setStyleSheet("padding-left: 11px; padding-right: 11px;")
    box.picked.connect(lambda key: on_pick(int(key)))
    row.addWidget(box)
    row.box = box
    return row


class BuildDialog(Popup):
    """A character's build: weapon (with refinement), artifact sets, constellation and talent levels.
    adding=True for a character being added (they need a weapon and artifacts first).
    After exec(), `values` holds the fields to save."""

    def __init__(self, index, info, record, parent=None, adding=False):
        super().__init__(parent, "", 560)
        self.banner(f"Log {info.name}" if adding else f"{info.name}'s build", _kind(info),
                    look.row(info.element) if info.element in look.ELEMENTS else look.TILE, Picture(info.icon, 60, 12))
        self.index, self.info, self.adding = index, info, adding
        self.values = {
            "weapon_id": record.get("weapon_id"),
            "refinement": record.get("refinement") or 1,
            "artifact1": record.get("artifact1"),
            "artifact2": record.get("artifact2"),
            "constellation": record.get("constellation") or 0,
            "talent1": record.get("talent1") or 1,
            "talent2": record.get("talent2") or 1,
            "talent3": record.get("talent3") or 1,
        }
        gear = look.hbox(spacing=12)
        self.weapon_card, self.artifact_card = GearCard("Weapon"), GearCard("Artifacts")
        self.weapon_card.clicked.connect(self._pick_weapon)
        self.artifact_card.clicked.connect(self._pick_artifacts)
        gear.addWidget(self.weapon_card, 1)
        gear.addWidget(self.artifact_card, 1)
        self.body.addLayout(gear)
        self.body.addSpacing(2)
        row = constellation_row(self.values["constellation"], self._constellation)
        self.cons = row.box
        self.body.addLayout(row)

        head = look.hbox(spacing=16)
        head.addWidget(label("Talents", "LkTitle"))
        self.boost_note = label("Highlighted levels include the constellation's bonus")
        head.addWidget(self.boost_note, 1)
        self.body.addLayout(head)
        talents = look.hbox(spacing=12)
        self.talent_boxes = []
        for i, (short, name) in enumerate((("Attack", "Normal Attack"), ("Skill", "Elemental Skill"), ("Burst", "Elemental Burst"))):
            tile = Panel(look.TILE, 12)
            inside = look.hbox(tile, (14, 8, 8, 8), 6)
            inside.addWidget(Elided(short), 1)
            box = PickBox([str(n) for n in range(1, 16)], self.values[f"talent{i + 1}"] - 1, name, 60)
            self.talent_boxes.append(box)
            inside.addWidget(box)
            talents.addWidget(tile, 1)
        self.body.addLayout(talents)
        self._relabel_talents()
        self.missing = label("Choose a weapon and artifacts first.")
        self.ok = self.foot("Log character" if adding else "Save", left=self.missing)
        self._refresh()
        if adding:
            self.weapon_card.setFocus()  # (the first thing to choose)

    def _refresh(self):
        weapon, sets = gamedata.gear(self.index, self.values)
        self.weapon_card.show_gear([weapon] if weapon else [], weapon.name if weapon else "Choose a weapon",
                                   f"Refinement {self.values['refinement']}" if weapon else "None yet")
        self.artifact_card.show_gear(sets, ", ".join(s.name for s in sets) or "Choose artifact sets",
                                     ("None yet", "4-piece", "2-piece and 2-piece")[len(sets)])
        ready = bool(self.values["weapon_id"] and self.values["artifact1"])
        self.ok.setEnabled(ready)
        self.missing.setVisible(not ready)

    def _constellation(self, n):
        self.values["constellation"] = n
        self._relabel_talents()

    def _relabel_talents(self):
        """The talent pickers list levels with this constellation's levels added (the base level is kept)."""
        added = gamedata.talent_boosts_at(self.info.id, self.values["constellation"])
        for box, plus in zip(self.talent_boxes, added):
            relabel_talent_box(box, plus)
        self.boost_note.setText("Highlighted levels include the constellation's bonus" if any(added) else "")

    def _pick_weapon(self):
        weapons = [w for w in self.index.weapons.values() if w.type == self.info.weapon_type]
        dialog = WeaponDialog(weapons, self.values["weapon_id"], self.values["refinement"], self)
        if dialog.exec() and dialog.weapon_id:
            self.values.update(weapon_id=dialog.weapon_id, refinement=dialog.refinement)
            self._refresh()

    def _pick_artifacts(self):
        current = (self.values["artifact1"], self.values["artifact2"])
        dialog = ArtifactDialog(self.index.artifacts.values(), current, self)
        if dialog.exec() and dialog.chosen:
            chosen = dialog.chosen + [None]
            self.values.update(artifact1=chosen[0], artifact2=chosen[1])
            self._refresh()

    def accept(self):
        if not (self.values["weapon_id"] and self.values["artifact1"]):
            return
        for i, box in enumerate(self.talent_boxes):
            self.values[f"talent{i + 1}"] = box.currentIndex() + 1
        super().accept()
