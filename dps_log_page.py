"""DPS Log page: a lane per element with its logged characters, highest DPS first, and a side panel for the selected
one (DPS, best logged team, splash art)."""

import random
import re

from PySide6.QtCore import QEasingCurve, QRectF, Qt, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QAbstractButton, QPushButton, QSizePolicy, QWidget

import gamedata
import look
from dialogs import BuildDialog, CharacterSearchDialog, confirm
from depth import (DeepFrame, Ground, NameAndNumber, PressedButton, Raised, Stage, clear, draw_lit, eased, gradient, draw_meter, draw_raised,
                   key_pixmap, namecard_url)
from look import Combo, Elided, Picture, label, rounded
from widgets import clear_layout, talents_text, tint

BOARD_ORDER = look.ELEMENTS
DPS_MODES = [("abyss", "Spiral Abyss"), ("fearless", "Stygian Fearless"), ("dire", "Stygian Dire")]
LANE_MIN, LANE_MAX, LANE_GAP = 64, 130, 8
CARD_MIN, CARD_MAX, CARD_GAP = 100, 216, 6
SHARE = 5  # the cards are sized so this many fit a lane (or as many as the fullest lane has, down to CARD_MIN)
ADD_WIDTH = 36
CARD_OPACITY, ENTRY_OPACITY = 0.3, 0.55  # the name card behind a lane's entries; their faces, which it shows through
PANEL_WIDTH, PANEL_NARROW, PANEL_WIDE = 360, 270, 420  # the side panel, by the page's width
GEAR_WIDTH = 320  # a narrower one leaves out the pictures of the teammates' gear
SHORT_PAGE = 700  # a page lower than this gets the smaller team portraits


# ---------- the lanes ----------
class CharCard(Raised, QAbstractButton):
    """A logged character on a raised card in a lane: portrait, DPS, overall rank, name and a bar of their DPS against your highest.
    Outlined when they're the one in the side panel."""

    hovered = Signal(object)  # char_id
    picked = Signal(str)
    open_log = Signal(str)  # clicked (anywhere on the card)
    remove_requested = Signal(str)
    shadow_radius = 12

    def __init__(self, record, icon_url, selected, rank, share, parent):
        """rank: among everyone logged (0: no DPS yet); share: their DPS against the highest (0-1)."""
        super().__init__(parent)
        self.char_id = record["char_id"]
        self.element = record["element"]
        self.selected = selected
        self._name, self._rank, self._share = record["name"], rank, share
        self._dps = f"{record['best_dps']:,.0f}" if record["best_dps"] else "No data"
        self._icons = {size: look.tile_pixmap(None, size) for size in (32, 40, 58)}
        if icon_url:
            gamedata.load_pixmap(icon_url, self._loaded)
        self.setCursor(Qt.PointingHandCursor)
        self.setAccessibleName(f"{self._name}, {self._dps}" + (f", rank {rank}" if rank else ""))
        self.setToolTip(f"{self._name}\nClick to open the character log, right-click to remove")
        self.clicked.connect(self._clicked)

    def _loaded(self, pm):
        if pm is not None:
            self._icons = {size: look.tile_pixmap(pm, size) for size in self._icons}
            self.update()

    def _clicked(self):
        self.picked.emit(self.char_id)
        self.open_log.emit(self.char_id)

    def set_selected(self, on):
        if on != self.selected:
            self.selected = on
            self.update()

    def enterEvent(self, event):
        super().enterEvent(event)
        self.hovered.emit(self.char_id)

    def focusInEvent(self, event):  # (moving through the lanes with Tab shows each character too)
        super().focusInEvent(event)
        if event.reason() in (Qt.TabFocusReason, Qt.BacktabFocusReason):
            self.hovered.emit(self.char_id)

    def contextMenuEvent(self, event):
        menu = look.menu(self, danger=True)
        menu.addAction("Remove from Record Book", lambda: self.remove_requested.emit(self.char_id))
        menu.exec(event.globalPos())

    def paintEvent(self, _event):
        p = look.painter(self)
        p.setOpacity(ENTRY_OPACITY)
        draw_raised(p, look.snap(p, self.rect()), 12)
        p.setOpacity(1)
        if self.selected:
            p.setPen(QPen(QColor(look.outline(self.element)), 2))
            p.setBrush(Qt.NoBrush)
            look.box(p, look.snap(p, self.rect()).adjusted(1, 1, -1, -1), 11.5)
        small = self.height() < 80 or self.width() < 122
        large = self.width() >= 180 and self.height() >= 104  # (a maximized window)
        size, side = (32, 7) if small else (58, 12) if large else (40, 9)
        name_high, gap, bar = (16, 2, 5) if small else (22, 4, 7) if large else (20, 4, 6)
        top = (self.height() - (size + gap + name_high + gap + bar)) / 2
        room = self.width() - 2 * side
        icon = self._icons[size]
        look.put(p, QRectF(side, top, size, size), icon)
        left, line = side + size + (12 if large else 6), size / 2
        has_dps = self._share > 0
        p.setPen(QColor(look.TEXT if has_dps else look.SOFT))
        p.setFont(look.font((13 if small else 17 if large else 14) if has_dps else 15 if large else 12, bold=has_dps))
        p.drawText(QRectF(left, top, self.width() - left, line), Qt.AlignVCenter, self._dps)
        p.setPen(QColor(look.SOFT))
        if self._rank or large:
            p.setFont(look.font(12 if small else 14 if large else 13))
            p.drawText(QRectF(left, top + line, self.width() - left, line), Qt.AlignVCenter, f"Rank {self._rank}" if self._rank else "Not ranked")
        p.setPen(QColor(look.TEXT))
        for pixels in (13, 12, 11, 10) if small else (15, 14, 13) if large else (14, 13, 12, 11):  # (a long name is written smaller before it's cut)
            p.setFont(look.font(pixels, bold=True))
            if p.fontMetrics().horizontalAdvance(self._name) <= room:
                break
        p.drawText(QRectF(side, top + size + gap, room, name_high), Qt.AlignVCenter,
                   p.fontMetrics().elidedText(self._name, Qt.ElideRight, int(room)))
        track = QRectF(side, top + size + 2 * gap + name_high, room, bar)
        panel = look.panel(self.element)
        draw_meter(p, track, self._share, look.bar(self.element),
                   look.mix(panel, "#ffffff", 0.1) if look.DARK else look.mix(panel, "#1f2a5a", 0.05))
        p.end()


class Strip(QWidget):
    """The part of a lane its cards are in. When they don't all fit, the wheel or the arrows at its ends move them."""

    def __init__(self):
        super().__init__()
        self.cards = []
        self.add = None
        self.card_width = CARD_MIN
        self._offset = 0
        self._glide = QVariantAnimation(self, duration=180)
        self._glide.setEasingCurve(QEasingCurve.OutCubic)
        self._glide.valueChanged.connect(self._moved)
        self._arrows = []
        for text, way in (("‹", -1), ("›", 1)):
            arrow = QPushButton(text, self)
            arrow.setObjectName("LkArrow")
            arrow.setCursor(Qt.PointingHandCursor)
            arrow.setFocusPolicy(Qt.NoFocus)
            arrow.setToolTip("Show more")
            arrow.clicked.connect(lambda _=False, w=way: self.move_by(w * (self.card_width + CARD_GAP)))
            arrow.hide()
            self._arrows.append(arrow)

    def _most(self):
        return max(0, len(self.cards) * (self.card_width + CARD_GAP) + ADD_WIDTH - self.width())

    def place(self):
        self._offset = max(0, min(self._offset, self._most()))
        x, high = -round(self._offset), self.height()
        edge = 7 if high >= 90 else 4
        for card in self.cards:
            card.setGeometry(x, edge, self.card_width, high - 2 * edge)
            x += self.card_width + CARD_GAP
        if self.add is not None:
            self.add.setGeometry(x, edge, ADD_WIDTH, high - 2 * edge)
        for arrow, shown, left in zip(self._arrows, (self._offset > 0, self._offset < self._most()), (2, self.width() - 26)):
            arrow.setGeometry(left, (high - 30) // 2, 24, 30)
            arrow.setVisible(shown)
            arrow.raise_()

    def _moved(self, value):
        self._offset = value
        self.place()

    def move_by(self, pixels):
        target = max(0, min((self._glide.endValue() if self._glide.state() == QVariantAnimation.Running else self._offset)
                            + pixels, self._most()))
        self._glide.stop()
        self._glide.setStartValue(float(self._offset))
        self._glide.setEndValue(float(target))
        self._glide.start()

    def show_card(self, card):
        """Move just enough to have all of a card in view."""
        n = self.cards.index(card)
        left = n * (self.card_width + CARD_GAP)
        room = self.width() - 28  # (clear of the arrows)
        if left - 28 < self._offset:
            self._offset = max(0, left - 28)
        elif left + self.card_width > self._offset + room:
            self._offset = left + self.card_width - room
        self.place()

    def wheelEvent(self, event):
        step = event.angleDelta().y() or event.angleDelta().x()
        if self._most() and step:
            self.move_by(-step / 120 * (self.card_width + CARD_GAP))
            event.accept()
        else:
            event.ignore()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.place()


class Lane(Ground, Raised, QWidget):
    """An element's row: its symbol, name and how many are logged, then its characters and a + to add one."""

    add_requested = Signal(str)

    def __init__(self, element):
        super().__init__()
        self.element = element
        self.setMinimumHeight(LANE_MIN)
        self.setMaximumHeight(LANE_MAX)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self._symbol = None
        self._card = self._art = self._whose = None  # its best character's name card, behind its entries
        self._row = look.hbox(self, spacing=0)
        self.strip = Strip()
        self._row.addWidget(self.strip)
        self.set_head(104)
        add = PressedButton("+", element, self.strip)
        add.setCursor(Qt.PointingHandCursor)
        add.setToolTip(f"Add a {gamedata.pretty(element)} character to your Record Book")
        add.setAccessibleName(f"Add a {gamedata.pretty(element)} character")
        add.clicked.connect(lambda: self.add_requested.emit(element))
        self.strip.add = self.add = add
        look.element_symbol(element, 52, self._symbol_loaded)

    def _symbol_loaded(self, pm):
        self._symbol = tint(pm, "#ffffff")
        self.update()

    def show_best(self, info):
        url = namecard_url(info) if info is not None else None
        if url == self._whose:
            return
        self._whose, self._card, self._art = url, None, None

        def loaded(pm):
            if url == self._whose:
                self._card, self._art = pm, None
                self.update()

        if url:
            gamedata.load_pixmap(url, loaded)
        self.update()

    def _draw_art(self, p):
        """The name card behind the entries, faint, fading out to the left (as large in every lane)."""
        w, h = self.width(), self.height()
        if not self.strip.cards or self._card is None:
            return
        ratio = self.devicePixelRatioF()
        key = w, h, ratio
        if self._art is None or self._art[0] != key:
            card = self._card
            wide = min(w - self.head, h * 6)
            pm = look.canvas(wide, h, ratio)
            q = look.painter(pm)
            q.setClipPath(rounded(QRectF(0, 0, wide, h), 0, 12, 12, 0))
            shown = max(wide, h * card.width() / card.height())  # how wide the whole card is drawn
            tall = shown * card.height() / card.width()
            look.put(q, QRectF(wide - shown, (h - tall) * 0.42, shown, tall), card)
            q.setClipping(False)
            q.setCompositionMode(QPainter.CompositionMode_DestinationIn)
            q.fillRect(QRectF(0, 0, wide, h), gradient((0, 0), (wide * 0.8, 0),
                                                       [(at, clear("#000000", a)) for at, a in eased(0, 1, 255 * CARD_OPACITY)]))
            q.end()
            self._art = key, pm, wide
        look.paste(p, self._art[1], w - self._art[2])

    def set_head(self, width):
        self.head = width
        self._row.setContentsMargins(width + 7, 0, 7, 0)
        self.update()

    def paintEvent(self, _event):
        p = look.painter(self)
        draw_lit(p, look.snap(p, self.rect()), 12, look.panel(self.element))
        self._draw_art(p)
        p.save()
        shaded = QPainterPath()  # (cards moved out of view leave no shadow, and none shows through a card)
        shaded.addRect(QRectF(self.strip.geometry()))
        for card in self.strip.cards:
            shaded = shaded.subtracted(rounded(QRectF(card.geometry()).translated(self.strip.pos()), 12, 12, 12, 12))
        p.setClipPath(shaded)
        self.draw_shadows(p)
        p.restore()
        small = self.height() < 86
        size, gap = (28, 1) if small else (36, 3)
        top, left = (self.height() - (size + gap + 36)) / 2, 11 if self.head < 100 else 14
        if self._symbol is not None:
            pm = key_pixmap(self._symbol, "symbol", self.element, round(size * self.devicePixelRatioF()), False, 0.62)
            look.put(p, QRectF(left, top, size, size), pm)
        look.write(p, look.font(14, bold=True), look.TEXT,
                   QRectF(left, top + size + gap, self.head - left, 20), Qt.AlignVCenter, gamedata.pretty(self.element))
        look.write(p, look.font(12), look.SOFT,
                   QRectF(left, top + size + gap + 19, self.head - left, 16), Qt.AlignVCenter, f"{len(self.strip.cards)} logged")
        p.end()


class ElementBoard(QWidget):
    """The seven lanes. Their cards share one width, so they line up from lane to lane."""

    hovered = Signal(object)
    picked = Signal(str)
    open_log = Signal(str)
    add_requested = Signal(str)  # element
    remove_requested = Signal(str)
    mode_changed = Signal(str)  # 'abyss' / 'fearless' / 'dire'

    def __init__(self, mode="abyss"):
        super().__init__()
        self.records = []
        self.index = None
        self.selected_id = None
        self.mode = mode
        self._rows = []  # every card
        self.lanes = {}
        v = look.vbox(self, 0, LANE_GAP)
        for element in BOARD_ORDER:
            lane = self.lanes[element] = Lane(element)
            lane.add_requested.connect(self.add_requested)
            v.addWidget(lane, 1)
        v.addStretch()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit()

    def _fit(self):
        head = 104 if self.width() >= 700 else 78
        most = max([SHARE] + [len(lane.strip.cards) for lane in self.lanes.values()])
        width = (self.width() - head - 14 - ADD_WIDTH) // most - CARD_GAP
        width = max(CARD_MIN, min(CARD_MAX, width))
        for lane in self.lanes.values():
            if lane.head != head:
                lane.set_head(head)
            lane.strip.card_width = width
            lane.strip.place()

    def set_mode(self, mode):
        self.mode = mode
        self.mode_changed.emit(mode)

    def mark_selected(self, char_id):
        for card in self._rows:
            card.set_selected(card.char_id == char_id)

    def set_roster(self, records, selected_id):
        self.records = records
        self.selected_id = selected_id
        self.rebuild()

    def open_element(self, _element):
        """Highlight the selected character and bring them into view."""
        self.mark_selected(self.selected_id)
        for card in self._rows:
            if card.char_id == self.selected_id:
                self.lanes[card.element].strip.show_card(card)

    def rebuild(self):
        for card in self._rows:
            card.hide()
            card.deleteLater()
        self._rows = []
        ranking = sorted((r for r in self.records if r["best_dps"]), key=lambda r: -r["best_dps"])
        rank = {r["char_id"]: n for n, r in enumerate(ranking, 1)}
        top = ranking[0]["best_dps"] if ranking else 1
        for element, lane in self.lanes.items():
            # highest DPS (in the chosen mode) first; characters with no data after them, by name
            mine = sorted((r for r in self.records if r["element"] == element), key=lambda r: r["name"])
            mine.sort(key=lambda r: r["best_dps"] or 0, reverse=True)
            lane.strip.cards = []
            lane.show_best(self.index.characters.get(mine[0]["char_id"]) if mine and self.index else None)
            for record in mine:
                info = self.index.characters.get(record["char_id"]) if self.index else None
                card = CharCard(record, info.icon if info else None, record["char_id"] == self.selected_id,
                                rank.get(record["char_id"], 0), (record["best_dps"] or 0) / top, lane.strip)
                card.hovered.connect(self.hovered)
                card.picked.connect(self.picked)
                card.open_log.connect(self.open_log)
                card.remove_requested.connect(self.remove_requested)
                card.show()
                lane.strip.cards.append(card)
                self._rows.append(card)
            lane.update()
        # Tab goes along each lane and then to its +
        last = None
        for lane in self.lanes.values():
            for widget in lane.strip.cards + [lane.add]:
                if last is not None:
                    QWidget.setTabOrder(last, widget)
                last = widget
        self._fit()


# ---------- the page ----------
class SidePanel(Stage):
    """The selected character in front of their namecard, which turns into their element's colour behind the words."""

    def __init__(self):
        super().__init__()
        self.free = QWidget()  # the room left for the art, over the words

    def placing(self):
        w, h = max(1, self.width()), max(1, self.height())
        free = self.free.height()
        zoom = max(0.55, min(1.35 * free, 1.35 * w) / h)
        # (the art goes on faintly behind the name, and is gone before the picture's lower edge)
        down = (0, 0), *eased(0.42 * free / h, min(0.99, (free + 190) / h)), (1, 255)
        melt = 0.55 * free / h, (free + 130) / h
        return (round(zoom, 3), 0.5, 0.03, None, None, tuple((round(at, 3), alpha) for at, alpha in down),
                tuple(round(at, 3) for at in melt))


class DpsLogPage(Ground, QWidget):
    visited = Signal(str)
    message = Signal(str)
    done = Signal(str)  # something that worked
    undoable = Signal(str, object)  # something was taken away, and what puts it back
    restored = Signal(str)  # a removed character is back
    roster_changed = Signal()
    removed = Signal(str)
    open_log = Signal(str)  # the character log page for a logged character

    def __init__(self, store):
        super().__init__()
        self.store = store
        self.index = None
        self.selected_id = None
        self._titles = {}
        self._portrait, self._gear = 46, True

        self.selector = ElementBoard(store.get_setting("home_dps_mode", "abyss"))
        self.selector.mode_changed.connect(self._dps_mode_changed)
        self.selector.hovered.connect(self._on_hover)
        self.selector.picked.connect(self.select)
        self.selector.open_log.connect(self._open_log_for)
        self.selector.add_requested.connect(self._on_add)
        self.selector.remove_requested.connect(self._on_remove)

        v = look.vbox(self, (24, 6, 24, 20), 12)
        top = look.hbox(spacing=14)
        self.counts = label()
        self.mode_box = Combo()
        for key, name in DPS_MODES:
            self.mode_box.addItem(f"DPS mode: {name}", key)
        self.mode_box.setToolTip("Which runs the DPS here and on Home comes from")
        self.mode_box.activated.connect(lambda n: self.set_mode(self.mode_box.itemData(n)))
        top.addWidget(label("DPS Log", "LkHeading"))
        top.addWidget(self.counts)
        top.addStretch()
        top.addWidget(self.mode_box)
        v.addLayout(top)
        row = look.hbox(spacing=16)
        row.addWidget(self.selector, 1)
        row.addWidget(self._build_panel())
        v.addLayout(row, 1)
        self._show_mode()
        self.reload_roster()
        self.refresh_card()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        look.draw_ground(self, p, event.rect())
        self.draw_shadows(p, event.rect())
        p.end()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        look.ground_resized(self)
        width = self.width()
        self.panel.setFixedWidth(PANEL_NARROW if width < 1080 else PANEL_WIDE if width >= 1600 else PANEL_WIDTH)
        portrait = 38 if self.height() < SHORT_PAGE else 58 if self.height() >= 980 else 46
        gear = self.panel.width() >= GEAR_WIDTH
        if (portrait, gear) != (self._portrait, self._gear):
            self._portrait, self._gear = portrait, gear
            self._size_team()
            if self._shown():
                self.refresh_card()

    # ----- the selected character -----
    def _build_panel(self):
        self.panel = SidePanel()
        outer = look.vbox(self.panel, 0, 0)
        self.hint = label("Add your first character with a + in their element's lane, and their DPS and best team show "
                          "here.", "LkTitle")
        self.hint.setWordWrap(True)
        self.hint.setAlignment(Qt.AlignCenter)
        self.hint.setContentsMargins(24, 24, 24, 24)
        outer.addWidget(self.hint, 1)
        self.panel.free.setMinimumHeight(110)
        outer.addWidget(self.panel.free, 1)

        self.details = QWidget()
        d = look.vbox(self.details, (16, 0, 16, 16), 0)
        tags = look.hbox(spacing=12)
        self.rank, self.build = label("", "LkTag"), Elided("", "LkBannerText")
        tags.addWidget(self.rank)
        tags.addWidget(self.build, 1)
        d.addLayout(tags)
        d.addSpacing(5)
        # name and DPS on one line, title and damage under them: in the same places whatever the name or the window
        self.top_line = NameAndNumber()
        d.addWidget(self.top_line)
        self.title_label, self.damage = Elided("", "LkStrong"), label("", "LkBannerText")
        line = look.hbox(spacing=10)
        line.addWidget(self.title_label, 1)
        line.addWidget(self.damage)
        d.addLayout(line)
        d.addSpacing(11)
        head = look.hbox(spacing=10)
        self.team_name = Elided("", "LkBannerText")
        self.team_name.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        head.addWidget(label("Best logged team", "LkTitle"))
        head.addWidget(self.team_name, 1)
        d.addLayout(head)
        d.addSpacing(7)
        self.team = QWidget()  # (room for three however many there are, so the page never shifts)
        self.team_rows = look.vbox(self.team, 0)
        d.addWidget(self.team)
        d.addSpacing(11)
        buttons = look.hbox(spacing=12)
        self.edit_button = QPushButton("Edit build")
        self.edit_button.setObjectName("LkRaised")
        self.edit_button.setToolTip("Change this character's weapon, artifacts, constellation and talents")
        self.edit_button.clicked.connect(self._open_build)
        self.log_button = QPushButton("Open log")
        self.log_button.setObjectName("LkGlass")
        self.log_button.setToolTip("Every run you've logged for this character")
        self.log_button.clicked.connect(lambda: self._open_log_for(self.selected_id))
        for button in (self.edit_button, self.log_button):
            button.setCursor(Qt.PointingHandCursor)
            button.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            buttons.addWidget(button, 1)
        d.addLayout(buttons)
        outer.addWidget(self.details)
        self.panel.setFixedWidth(PANEL_WIDTH)
        self._size_team()
        return self.panel

    def _size_team(self):
        small = self._portrait < 46
        gap = 4 if small else 8
        self._row = self._portrait + 16
        self.team_rows.setSpacing(gap)
        self.team.setFixedHeight(3 * self._row + 2 * gap)

    def _shown(self):
        return self.store.character(self.selected_id) if self.selected_id else None

    def refresh_card(self):
        record = self._shown()
        self.hint.setVisible(record is None)
        self.panel.free.setVisible(record is not None)
        self.details.setVisible(record is not None)
        if record is None:
            self.panel.show_character(None)
            return
        char_id, mode = record["char_id"], self.selector.mode
        info = gamedata.find_character(self.index, char_id)
        ranking = sorted((r for r in self.selector.records if r["best_dps"]), key=lambda r: -r["best_dps"])
        place = next((n for n, r in enumerate(ranking, 1) if r["char_id"] == char_id), 0)
        self.rank.setVisible(bool(place))
        self.rank.setText(f"Rank {place} of {len(ranking)}")
        self.rank.setToolTip(f"By {dict(DPS_MODES)[mode]} DPS, among your logged characters")
        talents = re.sub(r"<[^>]+>", "", talents_text(char_id, record.get("constellation"),
                                                      [record.get(f"talent{i}") for i in (1, 2, 3)], " / "))
        self.build.set_full(f"C{record.get('constellation') or 0}, " + ("talents " if self._gear else "") + talents)
        color = look.ink(record["element"])
        self.title_label.setStyleSheet(f"color: {color}; /* fixed */")
        self._show_title(char_id)
        best = self.store.best_dps(char_id, mode)
        runs = sum(1 for r in self.store.runs(char_id) if r["mode"] == mode and r["dps"])
        self.top_line.set_values(record["name"], f"{best:,.0f}" if best else "No data", quiet=not best)
        self.top_line.setToolTip("Average DPS" + (f", the best of {runs} runs" if runs > 1 else "") if best else "")
        self._show_team(char_id, best)
        self.panel.show_character(info, animate=self.isVisible())

    def _show_team(self, char_id, best):
        """The teammates from the character's highest-DPS run: portrait, name, weapon and artifact set."""
        clear_layout(self.team_rows)
        run_id = self.store.best_run_id(char_id, self.selector.mode)
        run = self.store.run(run_id) if run_id else None
        damage = (run or {}).get("damage")
        text = f"{damage / 1e6:.2f}M over {damage / best:.0f}s" if damage and best else ""
        self.damage.setText(text)
        self.team_name.set_full((run or {}).get("team_name") or "")
        shown = 0
        for member in ((run or {}).get("team") or [])[1:]:  # the first member is the character themself
            info = gamedata.find_character(self.index, member.get("char_id"))
            if info is not None:
                self.team_rows.addWidget(self._mate(member, info))
                shown += 1
        if not shown:
            self.team_rows.addWidget(label("No teammates logged" if run else "No runs logged yet"))
        self.team_rows.addStretch()

    def _mate(self, member, info):
        row = DeepFrame()
        row.setFixedHeight(self._row)
        h = look.hbox(row, ((self._row - self._portrait) // 2, 0, 9, 0), 10)
        h.addWidget(Picture(info.icon, self._portrait, 12))
        weapon, sets = gamedata.gear(self.index, member)
        text = look.vbox(spacing=0)
        text.addStretch()
        text.addWidget(Elided(f"{info.name}, C{member.get('constellation') or 0}", "LkStrong"))
        text.addWidget(Elided(f"{weapon.name} R{member.get('refinement') or 1}" if weapon else "No weapon logged"))
        text.addWidget(Elided(("4p " if len(sets) == 1 else "") + " + ".join(a.name for a in sets) if sets
                              else "No artifacts logged"))
        text.addStretch()
        h.addLayout(text, 1)
        if self._gear:
            pictures = look.hbox(spacing=5)
            for item in ([weapon] if weapon else []) + sets[:1]:
                picture = Picture(item.icon, 30, 9, look.RARITY.get(item.rarity), whole=True)
                picture.setToolTip(item.name)
                pictures.addWidget(picture)
            h.addLayout(pictures)
        return row

    def _show_title(self, char_id):
        if char_id in self._titles:
            self.title_label.set_full(self._titles[char_id])
            return
        self.title_label.set_full("")

        def done(title, error):
            self._titles[char_id] = title or ""
            if self.selected_id == char_id:
                self.title_label.set_full(self._titles[char_id])

        gamedata.run_async(lambda: gamedata.clean(gamedata.fetch_character_detail(char_id).info.title), done)

    # ----- roster / selection -----
    def set_index(self, index):
        self.index = index
        self.selector.index = index
        self.reload_roster()
        self.refresh_card()
        if not self.selected_id:
            self._select_on_launch()
        for record in self.store.characters():  # warm the art cache so hovering is instant
            info = index.characters.get(record["char_id"])
            if info:
                gamedata.load_pixmap(info.splash, lambda pm: None, fallback=info.icon, bulk=True)
                gamedata.load_pixmap(namecard_url(info), lambda pm: None, bulk=True)

    def reload_roster(self):
        records = self.store.characters()
        best = self.store.best_of_everyone(self.selector.mode)
        for r in records:  # the lanes show (and sort by) the chosen mode's DPS
            r["best_dps"] = best[r["char_id"]]
        self.selector.set_roster(records, self.selected_id)
        n, runs = len(records), len(self.store.all_runs())
        self.counts.setText(f"{n} character{'' if n == 1 else 's'}, {runs} run{'' if runs == 1 else 's'} logged")

    def set_mode(self, mode):
        """Whose DPS to show: 'abyss', 'fearless' or 'dire' (Home follows)."""
        self.selector.set_mode(mode)

    def _show_mode(self):
        self.mode_box.setCurrentIndex(max(0, self.mode_box.findData(self.selector.mode)))

    def _dps_mode_changed(self, mode):
        self.store.set_setting("home_dps_mode", mode)
        self._show_mode()
        self.reload_roster()
        self.refresh_card()

    def select(self, char_id):
        record = self.store.character(char_id)
        if not record:
            return
        self.selected_id = char_id
        self.selector.selected_id = char_id
        self.selector.open_element(record["element"])
        self.visited.emit(char_id)
        self.refresh_card()

    def _on_hover(self, char_id):
        """Hovering a character selects them (quietly: no 'recently visited' entry), and they stay
        on the card after the mouse moves away."""
        if char_id is None or char_id == self.selected_id:
            return
        if not self.store.character(char_id):
            return
        self.selected_id = char_id
        self.selector.selected_id = char_id
        self.selector.mark_selected(char_id)  # in place: rebuilding would end the hover
        self.refresh_card()

    def _on_remove(self, char_id):
        record = self.store.character(char_id)
        if not record:
            return
        if not confirm(self, f"Remove {record['name']}?", "This takes them and their whole DPS log out of your Record Book. You can undo it right after, but not later.",
                       "Remove"):
            return
        taken, selected = self.store.delete_character(char_id), self.selected_id

        def undo():
            self.store.restore(taken)
            self.reload_roster()
            self.restored.emit(char_id)
            self.roster_changed.emit()
            if selected == char_id:
                self.select(char_id)
            else:
                self.refresh_card()

        if self.selected_id == char_id:
            self.selected_id = None
        self.reload_roster()
        self.refresh_card()
        self.roster_changed.emit()
        self.removed.emit(char_id)
        runs = sum(table == "runs" for table, _row in taken)
        self.undoable.emit(f"{record['name']} removed" + (f", with {runs} run{'' if runs == 1 else 's'}" if runs else ""), undo)

    # ----- adding a character -----
    def _on_add(self, element):
        """Search for a character to log (element None: of any element)."""
        if not self.index:
            self.message.emit("Game data is still loading…")
            return
        logged = {r["char_id"] for r in self.store.characters()}
        candidates = [c for c in self.index.characters.values() if element in (None, c.element) and c.id not in logged]
        dialog = CharacterSearchDialog(candidates, element, self, None if element else "Log a character",
                                       tip="Only characters you haven't logged yet")
        if dialog.exec() and dialog.chosen:
            self.start_add(dialog.chosen)

    def start_add(self, char_id):
        """Add a character: their build in a popup, saved when you press Add (also used by the Characters page)."""
        if not self.index or char_id not in self.index.characters:
            return
        if self.store.character(char_id):
            self.select(char_id)
            return
        info = self.index.characters[char_id]
        dialog = BuildDialog(self.index, info, {}, self, adding=True)
        if not dialog.exec():
            return
        self.store.save_character({"char_id": char_id, "name": info.name, "element": info.element, "notes": "",
                                   **dialog.values})
        self.reload_roster()
        self.roster_changed.emit()
        self.select(char_id)
        self.done.emit(f"Added {info.name} to your Record Book")

    def _open_build(self):
        """Edit the selected character's weapon, artifacts, constellation and talents in a popup."""
        record = self.store.character(self.selected_id) if self.selected_id else None
        info = self.index.characters.get(self.selected_id) if record and self.index else None
        if info is None:
            return
        dialog = BuildDialog(self.index, info, record, self)
        if dialog.exec():
            self.store.update_character(self.selected_id, **dialog.values)
            self.refresh_card()
            self.roster_changed.emit()

    def place(self):
        """How the page is left: for history.History."""
        return None, {"selected": self.selected_id}

    def go_to(self, _which, details):
        if details["selected"] != self.selected_id and details["selected"]:
            self.select(details["selected"])

    def _select_on_launch(self):
        """Open on a favourite character (Settings), else the most recently viewed one (else the first logged)."""
        logged = {r["char_id"] for r in self.store.characters()}
        if not logged:
            return
        favourites = [c for c in self.store.favourites() if c in logged]
        if favourites and self.store.get_setting("open_favourite", True):
            self.select(random.choice(favourites))  # one of several favourites at random
            return
        recent = [str(r.get("id")) for r in self.store.get_setting("recent", []) or []]
        pinned = [str(p.get("id")) for p in self.store.get_setting("pins", []) or []]
        choice = next((cid for cid in recent + pinned if cid in logged), None) or sorted(logged)[0]
        self.select(choice)

    def _open_log_for(self, char_id):
        """From a card in the lanes, or the side panel's button."""
        if char_id and self.store.character(char_id):
            self.open_log.emit(char_id)

