"""What's New, in two tabs: the current game version, and what's unreleased when that's shown (Settings). Each has a banner for
every new character, the new weapons and artifact sets, and a card for every character it changes: what they give the team
through Liyue's Enlightenment, and their texts before and after."""

from PySide6.QtCore import QEvent, QPoint, QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFontMetrics, QPen, QPixmap
from PySide6.QtWidgets import (QAbstractButton, QApplication, QFrame, QHBoxLayout, QScrollArea, QSizePolicy, QStackedWidget,
                               QWidget)

import buff_combined
import gamedata
import kit_changes
import look
import theme
from buffs_data import TYPES, source_kind
from buffs_page import CARD_MOST, STRIP_WIDE, Other, _line, _pill, _strip
from database_parts import Columns, LongText, link, prose
from depth import DeepFrame, PageGround, PressedBox, Stage, draw_lit, namecard_url
from gamedata import rich_html
from look import Elided, FileTabs, Panel, label, push_button, rounded
from widgets import FlowLayout, glide_to

FACE = 60  # a picture's size
ROOMY = 1500  # a tab this wide has the weapons and artifact sets on one line
# behind the words a build takes out and puts in
GONE, ADDED = (color + theme.FIXED for color in (("#6b2f3d", "#1f5a45") if look.DARK else ("#fbcdd5", "#bdeacd")))

GAINS = "what the party gains"
# what's a team buff and what's a change, wherever the two are named
ON_BAR = "#141416" if look.DARK else "#ffffff"  # words on either
BUFF, CHANGE = (look.shade(element, 0.36 if look.DARK else 0.13) for element in ("ANEMO", "PYRO"))


class Entry(QAbstractButton):
    """A character, weapon or artifact set: its picture, its name and what it is. A character's is a card in their element's
    colour with their namecard; the others are the top of a card."""

    def __init__(self, info, about, tag="", element=None):
        super().__init__()
        self._info, self._about, self._tag, self._element = info, about, tag, element
        self._face = self._card = None
        self.setFixedHeight(FACE + (24 if element else 4))
        self.setCursor(Qt.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setAttribute(Qt.WA_Hover)
        self.setAccessibleName(f"{info.name}, {about}" + (f", {tag}" if tag else ""))
        self.setToolTip(f"Open {info.name}")
        gamedata.load_pixmap(info.icon, self._loaded)
        if element:
            ratio = self.devicePixelRatioF()
            gamedata.run_async(lambda: _strip(namecard_url(info), STRIP_WIDE, CARD_MOST, ratio), self._card_loaded)

    def sizeHint(self):
        return QSize(260, self.height())

    def _loaded(self, pm):
        if pm is not None:
            self._face = look.tile_pixmap(pm, FACE, 12, None if self._element else look.RARITY.get(self._info.rarity),
                                          whole=not self._element)
            self.update()

    def _card_loaded(self, image, _error):
        if image is not None:
            self._card = QPixmap.fromImage(image)
            self.update()

    def paintEvent(self, _event):
        p = look.painter(self)
        area, active = look.snap(p, self.rect()), self.underMouse() or self.hasFocus()
        inset = 12 if self._element else 0
        if self._element:
            draw_lit(p, area, 12, look.panel(self._element))
            if self._card is not None:
                wide = min(area.width(), self._card.width() * area.height() / self._card.height())
                part = wide * self._card.height() / area.height()
                p.save()
                p.setClipPath(rounded(area, 12, 12, 12, 12))
                p.drawPixmap(QRectF(area.right() - wide, 0, wide, area.height()), self._card,
                             QRectF(self._card.width() - part, 0, part, self._card.height()))
                p.restore()
            if active:
                look.ring(p, area, 11.5)
        spot = QRectF(inset, (area.height() - FACE) / 2, FACE, FACE)
        if self._face is not None:
            look.put(p, spot, self._face)
        else:
            p.fillPath(rounded(look.snap(p, spot), 12, 12, 12, 12), QColor(look.TILE))
        left = spot.right() + 13
        room = area.width() - left - max(inset, 2)
        y = area.height() / 2 - 22
        named = room - (90 if self._tag else 0)
        _line(p, left, y, named, 22, self._info.name, True, look.HIGHLIGHT if active and not self._element else look.TEXT,
              (16, 15, 14, 13))
        if self._tag:
            _pill(p, left + min(named, p.fontMetrics().horizontalAdvance(self._info.name)) + 9, y + 3, self._tag, "special")
        _line(p, left, y + 23, room, 19, self._about, False, look.SOFT, (13, 12))
        p.end()


class Gives(Other):
    """What a character gives through Enlightenment, on one line (it isn't on the Buff/Shred List)."""

    def __init__(self, tag, amount, who):
        QAbstractButton.__init__(self)
        self._source, self._amount, self._who = tag, amount, who
        self.setFixedHeight(34)
        self.setFocusPolicy(Qt.NoFocus)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.setAccessibleName(f"{tag}: {amount}, {who}")
        self.setToolTip(amount)
        self.setEnabled(False)

    def underMouse(self):  # (nothing happens on a click, so it doesn't light up)
        return False


class Heading(QWidget):
    """Says whether what's under it is team buffs or changes: each has its own sign and colour."""

    SIGNS = {BUFF: [[(0.15, 0.5), (0.5, 0.15), (0.85, 0.5)], [(0.15, 0.88), (0.5, 0.53), (0.85, 0.88)]],  # (as the Buff/Shred List's)
             CHANGE: [[(0.05, 0.3), (0.95, 0.3)], [(0.7, 0.05), (0.95, 0.3), (0.7, 0.55)],
                      [(0.95, 0.75), (0.05, 0.75)], [(0.3, 0.5), (0.05, 0.75), (0.3, 1)]]}
    SIGN = 12  # its size

    def __init__(self, color, words, about="", large=False, on_bar=False):
        """color: BUFF or CHANGE. about: more, in small; left out where there's no room. on_bar: it lies on that colour."""
        super().__init__()
        self._color, self._words, self._about, self._large = color, words, about, large
        self._inks = (ON_BAR,) * 3 if on_bar else (color, look.TEXT if large else color, look.SOFT)  # the sign, words and the rest
        self.setFixedHeight(26 if large else 22)
        self.setMinimumWidth(60)
        self.setAccessibleName(f"{words}. {about}" if about else words)

    def paintEvent(self, _event):
        p = look.painter(self, smooth=False)
        sign, words, rest = self._inks
        p.setPen(QPen(QColor(sign), 2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        top = (self.height() - self.SIGN) / 2
        for line in self.SIGNS[self._color]:
            p.drawPolyline([QPointF(1 + x * self.SIGN, top + y * self.SIGN) for x, y in line])
        bold, small, left = look.font(16 if self._large else 13, bold=True), look.font(12), 22
        look.write(p, bold, words, QRectF(left, 0, self.width() - left, self.height()), Qt.AlignVCenter, self._words)
        left += QFontMetrics(bold).horizontalAdvance(self._words) + 10
        if self._about and left + QFontMetrics(small).horizontalAdvance(self._about) <= self.width():
            look.write(p, small, rest, QRectF(left, 0, self.width() - left, self.height()), Qt.AlignVCenter, self._about)
        p.end()


class Tag(QWidget):
    """Where a change is (Skill, A4, C2), as a small tag."""

    def __init__(self, words):
        super().__init__()
        self._words = words
        self.setAccessibleName(words)
        self.setFixedSize(QFontMetrics(look.font(12, bold=True)).horizontalAdvance(words) + 18, 22)

    def paintEvent(self, _event):
        p = look.painter(self, smooth=False)
        _pill(p, 0, 1, self._words, source_kind(self._words), pixels=12, pad=9, high=20)
        p.end()


class Change(DeepFrame):
    """A talent, constellation or effect before and after, the words that changed marked; one that's new by itself."""

    def __init__(self, change, before, after):
        """before, after: what to call the two."""
        super().__init__()
        v = look.vbox(self, (14, 12, 14, 14), 10)
        head = look.hbox(spacing=10)
        head.addWidget(Tag(change["tag"]))
        head.addWidget(Elided(change["name"], "LkCardTitle"), 1)
        fresh = not change["old"]
        if fresh:
            head.addWidget(label("New", "LkBadge"))
        v.addLayout(head)
        sides = look.hbox(spacing=10)
        v.addLayout(sides)
        if fresh:
            sides.addWidget(self._side(after, rich_html(change["new"])))
            return
        old, new = kit_changes.side_by_side(change["old"], change["new"], GONE, ADDED)
        for title, text, color, n in ((before, old, GONE, 1), (after, new, ADDED, 2)):
            rows = [f"{row[0]}: <span style='background-color:{color}'><b>{row[n]}</b></span>" for row in change["rows"] if row[n]]
            if rows:
                text += "<br><br>" + "<br>".join(rows)
            sides.addWidget(self._side(title, text), 1)

    @staticmethod
    def _side(title, rich):
        box = PressedBox(look.TILE, 12)
        v = look.vbox(box, (13, 10, 13, 12), 4)
        v.addWidget(label(title))
        v.addWidget(prose(rich))
        v.addStretch()
        return box


class Text(QWidget):
    """A small title ("2-piece", an effect's name) with its text under it."""

    def __init__(self, title, rich):
        super().__init__()
        v = look.vbox(self, 0, 3)
        v.addWidget(Elided(title, "LkTitle"))
        v.addWidget(prose(rich))


class Excerpt(LongText):
    """A weapon's or set's text, as many lines of it as the tab has room for."""

    def set_lines(self, lines):
        if lines != self._lines:
            self._lines = lines
            self._fit()

    def lines_in(self, width):
        """How many lines it is at a width."""
        self.text.ensurePolished()
        return -(-self.text.heightForWidth(max(60, width)) // self.text.fontMetrics().lineSpacing())

    def line_height(self):
        return self.text.fontMetrics().lineSpacing()


class Banner(Stage):
    """A new character: their art, and the first of what they give the team (as many as its height has room for)."""

    LEAST, MOST = 300, 520  # how high it is
    LINE = 39  # a buff, and the gap under it
    AROUND = 167  # the name and heading above the buffs, the button under them, and the edges

    def __init__(self, info, about, lines, open_character, open_rest):
        """lines: a button for each buff. open_rest(n): what "more buffs" does, from the nth on."""
        super().__init__()
        self._lines, self._rest = lines, len(lines)
        v = look.vbox(self, (18, 14, 18, 14), 0)
        v.addWidget(Elided(info.name, "LkBig"))
        v.addWidget(Elided(about, "LkBannerText"))
        v.addSpacing(8)
        listed = QWidget()
        listed.setMaximumWidth(306)  # (their art is on the right)
        column = look.vbox(listed, 0, 5)
        if lines:
            column.addWidget(Heading(BUFF, "Team buffs", GAINS))
        for line in lines:
            column.addWidget(line)
        if not lines:
            column.addWidget(label("Nothing on the Buff/Shred List yet", "LkBannerText"))
        v.addWidget(listed)
        v.addStretch(1)
        foot = look.hbox(spacing=12)
        foot.addWidget(push_button("Open character", "LkRaised", open_character, "Their page, with their whole kit"))
        self.more = push_button("", "LkBannerMore", lambda: open_rest(self._rest), "See them on the Buff/Shred List")
        foot.addWidget(self.more)
        foot.addStretch()
        v.addLayout(foot)
        self.show_character(info, animate=False)

    def placing(self):
        return (1.15, 0.78, 0.04, ((0, 255), (0.36, 236), (0.6, 110), (0.82, 0)), ((0, 255), (0.36, 225), (0.55, 0), (1, 0)), None)

    def set_height(self, height):
        if height == self.maximumHeight():
            return
        self.setFixedHeight(height)
        self._rest = min(len(self._lines), max(1, (height - self.AROUND) // self.LINE))
        for n, line in enumerate(self._lines):
            line.setVisible(n < self._rest)
        left = len(self._lines) - self._rest
        self.more.setText(f"{left} more buff{'' if left == 1 else 's'}")
        self.more.setVisible(left > 0)


class Tab(QScrollArea):
    """What's under one of the tabs."""

    def __init__(self, inside):
        super().__init__()
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setWidget(inside)
        self._fits = getattr(inside, "fit", None)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self._fits:
            self._fits(event.size())


class Version(PageGround):
    """The characters, weapons and artifact sets of a version. The banners and the texts are as long as fills the tab."""

    GAP = 12
    SHORT = 3  # a text has at least this many lines
    CARD = 128, 164  # a weapon's card and a set's, without the lines of its text (or its "Read more")
    MORE = 32  # that
    PEEK = 130  # how much shows of what's under them

    def __init__(self, banners, weapons, sets):
        """weapons, sets: (card, [its Excerpts])."""
        super().__init__()
        self._banners, self._weapons, self._sets = banners, weapons, sets
        self._size, self._roomy, self._rows = None, None, []
        self._column = look.vbox(self, (2, 0, 8, 6), self.GAP)
        if banners:
            self._column.addWidget(Columns(banners, 440, 3 if len(banners) == 3 else min(2, len(banners)), self.GAP))
        self._gear = look.vbox(spacing=self.GAP)
        self._column.addLayout(self._gear)
        self._column.addStretch()
        self._extra = 0  # how much of the tab's height is kept for what's under them

    def add(self, widget):
        """Something under them; the start of it shows without scrolling, when there's room."""
        self._column.insertWidget(self._column.count() - 1, widget)
        self._extra = self.PEEK

    def fit(self, size=None):
        self._size = size or self._size
        if self._size is None:
            return
        width, height = self._size.width() - 10, self._size.height() - 8
        self._arrange(width >= ROOMY)
        across = 1 if width < 2 * 440 + self.GAP else 3 if len(self._banners) == 3 and width >= 3 * 440 + 2 * self.GAP else 2
        rows = -(-len(self._banners) // across)
        room = height - self._extra - (rows * (Banner.LEAST + self.GAP) if rows else 0)
        most = max([1] + [t.lines_in(self._text_width(row, width)) for row in self._rows for _card, texts in row.items_ for t in texts])
        lines = next((n for n in range(most, self.SHORT, -1) if self._gear_height(width, n) <= room), self.SHORT)
        for row in self._rows:
            for _card, texts in row.items_:
                for text in texts:
                    text.set_lines(lines)
        if rows:
            spare = (height - self._extra - self._gear_height(width, lines)) // rows - self.GAP
            for banner in self._banners:
                banner.set_height(max(Banner.LEAST, min(Banner.MOST, spare)))

    def _text_width(self, row, width):
        across = max(1, min(row._most, (width + self.GAP) // (row._least + self.GAP)))
        return (width - (across - 1) * self.GAP) // across - 30

    def _gear_height(self, width, lines):
        """About how high the weapons and sets are, with up to so many lines of text each."""
        total = 0
        for row in self._rows:
            across = max(1, min(row._most, (width + self.GAP) // (row._least + self.GAP)))
            inner, heights = self._text_width(row, width), []
            for card, texts in row.items_:
                needs = [(t, t.lines_in(inner)) for t in texts]
                heights.append(self.CARD[len(texts) > 1] + sum(
                    min(n, lines) * t.line_height() + (self.MORE if n > lines else 0) for t, n in needs))
            total += sum(max(heights[n:n + across]) + self.GAP for n in range(0, len(heights), across))
        return total

    def _arrange(self, roomy):
        """The weapons and the sets on a line each, or all on one."""
        if roomy == self._roomy:
            return
        self._roomy = roomy
        groups = [self._weapons + self._sets] if roomy else [self._weapons, self._sets]
        old, self._rows = self._rows, []
        for found in groups:
            if found:
                row = Columns([card for card, _texts in found], 270 if roomy else 340, min(6 if roomy else 3, len(found)), self.GAP)
                row.items_ = found
                self._gear.addWidget(row)
                self._rows.append(row)
        for row in old:
            self._gear.removeWidget(row)
            row.deleteLater()


class Person(DeepFrame):
    """A changed character (or weapon, or set): what they give the team through Enlightenment, and under it which of their texts
    change, with a button to see those."""

    toggled = Signal()

    def __init__(self, entry, buffs, words, changes):
        """buffs: what goes under that heading. words: what the changes are called."""
        super().__init__()
        self.opened = False
        v = look.vbox(self, (14, 11, 14, 12), 6)
        v.addWidget(entry)
        if buffs:
            v.addSpacing(2)
            v.addWidget(Heading(BUFF, "Team buffs", GAINS if isinstance(buffs[0], Gives) else ""))
        for line in buffs:
            v.addWidget(line)
        v.addStretch()
        v.addSpacing(4)
        v.addWidget(look.Rule(look.mix(look.TILE, look.SOFT, 0.3)))
        head = QHBoxLayout()
        head.addWidget(Heading(CHANGE, f"{words}  {len(changes)}"), 1)
        self.button = link("Before and after", self.toggled.emit)
        head.addWidget(self.button)
        v.addLayout(head)
        tags = QWidget()
        row = FlowLayout(tags, spacing=5)
        for tag in dict.fromkeys(change["tag"] for change in changes):
            row.addWidget(Tag(tag))
        v.addWidget(tags)

    def set_opened(self, opened):
        self.opened = opened
        self.button.setText("Hide changes" if opened else "Before and after")
        self.update()

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.opened:
            p = look.painter(self, smooth=False)
            p.setPen(QPen(QColor(CHANGE), 2))
            look.box(p, look.snap(p, self.rect()).adjusted(1, 1, -1, -1), 11)
            p.end()


class Opened(PageGround):
    """The box with someone's changes: it starts with a bar that says whose they are, and ends with one that says so."""

    back, closed = Signal(), Signal()
    BAR, END, EDGE = 42, 40, 16  # how high the two are, and the room at the sides

    def __init__(self, name, about, changes):
        super().__init__()
        v = look.vbox(self, (self.EDGE, 0, self.EDGE, 0), 12)
        head = Heading(CHANGE, name, about, large=True, on_bar=True)
        head.setFixedHeight(self.BAR)
        v.addWidget(head)
        for change in changes:
            v.addWidget(change)
        end = QWidget()
        end.setFixedHeight(self.END)
        row = look.hbox(end, 0, 20)
        row.addWidget(Elided(f"End of {name}", "LkTitle"), 1)
        row.addWidget(push_button("Back to the card", "LkBannerMore", self.back.emit))
        row.addWidget(push_button("Hide changes", "LkBannerMore", self.closed.emit))
        v.addWidget(end)

    def paintEvent(self, event):
        p = look.painter(self, smooth=False)
        area = look.snap(p, self.rect()).adjusted(1, 1, -1, -1)
        box = rounded(area, 12, 12, 12, 12)
        p.fillPath(box, QColor(look.mix(look.CARD, CHANGE, 0.06)))
        p.save()
        p.setClipPath(box)
        p.fillRect(QRectF(0, 0, self.width(), self.BAR), QColor(CHANGE))
        p.fillRect(QRectF(0, self.height() - self.END, self.width(), self.END), QColor(look.mix(look.CARD, CHANGE, 0.3)))
        p.restore()
        p.setPen(QPen(QColor(CHANGE), 2))
        p.drawPath(box)
        self.draw_shadows(p, event.rect())
        p.end()


class Changed(QWidget):
    """Everyone a build changes, a card each; the changes of the one that's opened are under their row."""

    picked = Signal(object)  # whose changes are open now, or None
    LEAST, MOST, GAP = 340, 4, 12
    ABOVE = 8  # the room over a card that's scrolled to

    def __init__(self, cards, changes):
        """cards: {who: their Person}. changes(who): the Opened under the row once they are."""
        super().__init__()
        self.cards, self._changes, self.opened = cards, changes, None
        self.columns, self._rows, self._under = 0, [], None
        self._column = look.vbox(self, 0, self.GAP)
        for who, card in cards.items():
            card.toggled.connect(lambda who=who: self.open(None if who == self.opened else who))
        self._arrange(2)

    def minimumSizeHint(self):
        return QSize(200, super().minimumSizeHint().height())

    def paintEvent(self, _event):
        """The arrow from the box up to the card it's about."""
        if self._under is None:
            return
        card = self.cards[self.opened]
        foot, top = card.mapTo(self, QPoint(card.width() // 2, card.height())), self._under.y()
        p = look.painter(self, smooth=False)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(CHANGE))
        p.drawPolygon([QPointF(foot.x() - 13, top + 1.5), QPointF(foot.x(), foot.y()), QPointF(foot.x() + 13, top + 1.5)])
        p.end()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._arrange(max(1, min(self.MOST, (event.size().width() + self.GAP) // (self.LEAST + self.GAP))))

    def _arrange(self, columns):
        if columns == self.columns:
            return
        self.columns = columns
        old, cards = self._rows, list(self.cards.values())
        self._rows = []
        for n in range(0, len(cards), columns):
            row = QWidget()
            across = look.hbox(row, 0, self.GAP)
            for card in cards[n:n + columns]:
                across.addWidget(card, 1)
            for _ in range(columns - len(cards[n:n + columns])):  # (the last row's cards are as wide as the others)
                across.addWidget(QWidget(), 1)
            for widget in [across.itemAt(k).widget() for k in range(columns)]:
                widget.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            self._rows.append(row)
        for row in old:
            self._column.removeWidget(row)
            row.deleteLater()
        for n, row in enumerate(self._rows):
            self._column.insertWidget(n, row)
        self._place()

    def _place(self):
        """What's open goes under its row."""
        if self._under is not None:
            self._column.removeWidget(self._under)
            self._column.insertWidget(list(self.cards).index(self.opened) // self.columns + 1, self._under)

    def open(self, who):
        """Show someone's changes, or None's; the card stays where it is on screen."""
        if who == self.opened:
            return
        anchor, tab = self.cards[who if who is not None else self.opened], self._tab()
        before = anchor.mapTo(tab, anchor.rect().topLeft()).y() if tab is not None else 0
        if who is None:  # (closed from the end of a long box: the card comes back into view)
            before = max(before, self.ABOVE)
        if self._under is not None:
            self._column.removeWidget(self._under)
            self._under.hide()
            self._under.deleteLater()
            self._under = None
        self.opened = who
        for name, card in self.cards.items():
            card.set_opened(name == who)
        if who is not None:
            self._under = self._changes(who)
            self._under.closed.connect(lambda: self.open(None))
            self._under.back.connect(self._go_back)
            self._place()
            self._under.show()  # (Qt would only do that later, and the page has to have its new height now)
        if tab is not None:
            bar = tab.verticalScrollBar()
            tab.setUpdatesEnabled(False)
            try:
                for _ in range(10):  # (the page's height follows from the texts', and theirs from their widths)
                    was = tab.widget().height()
                    for widget in (self, tab.widget()):
                        widget.updateGeometry()
                    QApplication.sendPostedEvents(None, QEvent.Type.LayoutRequest)
                    moved = anchor.mapTo(tab, anchor.rect().topLeft()).y() - before
                    bar.setValue(bar.value() + moved)
                    if not moved and tab.widget().height() == was:
                        break
            finally:
                tab.setUpdatesEnabled(True)
        self.update()
        self.picked.emit(who)

    def _tab(self):
        tab = self.parentWidget()
        while tab is not None and not isinstance(tab, Tab):
            tab = tab.parentWidget()
        return tab

    def _go_back(self):
        tab, card = self._tab(), self.cards[self.opened]
        bar = tab.verticalScrollBar()
        glide_to(bar, bar.value() + card.mapTo(tab, QPoint(0, 0)).y() - self.ABOVE)


class WhatsNewPage(look.Page):
    message = Signal(str)
    open_character = Signal(str)
    open_weapon = Signal(int)
    open_artifact = Signal(int)
    open_buff = Signal(str, str, int)  # a character, the kind of buff, and the constellation it takes

    def __init__(self, store):
        super().__init__()
        self.store = store
        self.index = None
        self.givers = {}  # char_id -> their buffs (buffs_page.Giver)
        self._stale = False  # something changed while another page was on screen
        self._builds = {}  # group -> what its build changes (kit_changes.load)
        self._asked = {}  # group -> which builds were asked for
        self._shown = {}  # group -> whose changes are open: (kind, id)
        self._tabs = []  # [(key, its name, what it says beside the page's, what makes it)]
        self._made = {}  # key -> its Tab
        self.current = "now"
        layout = look.vbox(self, (24, 6, 24, 16), 0)
        top = look.hbox(spacing=12)
        top.addWidget(label("What's New", "LkHeading"))
        self.about = Elided("Loading game data…")
        top.addWidget(self.about, 1)
        layout.addLayout(top)
        layout.addSpacing(12)
        self.tabs = FileTabs()
        self.tabs.picked.connect(lambda n: self.show_tab(self._tabs[n][0]))
        layout.addWidget(self.tabs)
        folder = Panel(look.CARD, corners=FileTabs.UNDER)
        inside = look.vbox(folder, (12, 12, 8, 12))
        self.area = QStackedWidget()
        inside.addWidget(self.area)
        layout.addWidget(folder, 1)

    # ----- data -----
    def set_index(self, index):
        self.index = index
        self._changed()

    def set_givers(self, givers):
        """Everyone's buffs, whenever the Buff/Shred List has put them together."""
        self.givers = {g.info.id: g for g in givers}
        self._changed()

    def _changed(self):
        self._stale = True
        if self.isVisible():
            self._read_changes()
            self._build()

    def showEvent(self, event):
        super().showEvent(event)
        self._read_changes()
        self._build()

    def prepare(self):
        """Build it before it's opened. Returns whether there was anything to do."""
        if not self._stale or self.index is None:
            return False
        self._read_changes()
        self._build()
        return True

    def _read_changes(self):
        """Compare the builds of the game behind the page: the current version with the one before it for the characters it
        changed, and the newest test build with the current version when unreleased content is shown."""
        news = self.index.news if self.index is not None else {}
        if not news:
            return
        now = f"{news['version']}.0"
        wanted = {}
        if news["updated"] and news["previous"]:
            wanted["now"] = f"{news['previous']}.0", now, tuple(news["updated"])
        if self.store.get_setting("show_unreleased", False):
            wanted["next"] = now, None, None
        for group, builds in wanted.items():
            if self._asked.get(group) == builds:
                continue
            self._asked[group] = builds

            def done(found, error, group=group, builds=builds):
                if self._asked.get(group) != builds:
                    return
                if error:
                    self._asked.pop(group)  # (another try the next time the page is opened)
                    self.message.emit(f"Couldn't read the talent changes (check your internet connection): {error}")
                    return
                self._builds[group] = found
                self._changed()

            gamedata.run_async(lambda b=builds: kit_changes.load(*b), done)

    # ----- the page -----
    def _build(self):
        """Work out the tabs again, and make the open one."""
        if not self._stale or self.index is None:
            return
        self._stale = False
        index, news = self.index, self.index.news
        showing = self.store.get_setting("show_unreleased", False)
        # (a logged unreleased character is in the index either way, so the setting is what counts)
        unreleased = index.unreleased if showing else set()
        lists = index.characters, index.weapons, index.artifacts
        tabs = []
        if news:
            fresh = [self._pick(entries, news[kind]) for entries, kind in zip(lists, ("characters", "weapons", "artifacts"))]
            updated = self._pick(index.characters, news["updated"])
            tabs.append(("now", f"Version {news['version']}", f"In the game now: {self._count(*fresh, updated)}",
                         lambda: self._version("now", *fresh, updated)))
        else:
            tabs.append(("now", "This version", "", lambda: self._words(
                "Couldn't read what the current version added. Check your connection, then use Update data in Settings.")))
        changed = self._changed_by("next") if showing else []
        if unreleased or changed:
            coming = [self._pick(entries, unreleased) for entries in lists]
            found = [self._count(*coming)] * any(coming) + [f"{len(changed)} changed"] * bool(changed)
            tabs.append(("next", "Unreleased", f"Datamined, may change before release: {', '.join(found)}",
                         lambda: self._version("next", *coming)))
        self._tabs = tabs
        at = self._made[self.current].verticalScrollBar().value() if self.current in self._made else 0
        old, self._made = self._made, {}
        self.show_tab(self.current if any(key == self.current for key, *_ in tabs) else "now")
        for tab in old.values():
            self.area.removeWidget(tab)
            tab.deleteLater()
        if at:
            tab = self._made[self.current]
            tab.widget().layout().activate()
            tab.verticalScrollBar().setValue(at)

    def place(self):
        """How the page is left: for history.History."""
        return None, {"tab": self.current}

    def go_to(self, _which, details):
        if details["tab"] != self.current and any(key == details["tab"] for key, *_ in self._tabs):
            self.show_tab(details["tab"])

    def show_tab(self, key):
        """Open a tab (it's made the first time)."""
        n, about, make = next((n, about, make) for n, (k, _name, about, make) in enumerate(self._tabs) if k == key)
        self.current = key
        self.tabs.set_tabs([name for _key, name, _about, _make in self._tabs], n, look.CARD)
        self.about.set_full(about)
        if key not in self._made:
            tab = self._made[key] = Tab(make())
            self.area.addWidget(tab)
        self.area.setCurrentWidget(self._made[key])

    @staticmethod
    def _pick(entries, ids):
        """Those of the ids that are listed (not the other Traveler, or weapon skins): the rarest first."""
        found = [entries[i] for i in ids if i in entries]
        return sorted(found, key=lambda e: (-e.rarity, e.name))

    @staticmethod
    def _count(characters, weapons, artifacts, updated=()):
        parts = ((len(characters), "character"), (len(updated), "updated character"), (len(weapons), "weapon"), (len(artifacts), "artifact set"))
        return ", ".join(f"{n} {word}{'' if n == 1 else 's'}" for n, word in parts if n) or "nothing yet"

    @staticmethod
    def _column():
        """A tab's contents, one under the other; returns them and their layout."""
        page = PageGround()
        column = look.vbox(page, (2, 0, 8, 8), 12)
        return page, column

    def _words(self, text):
        page, column = self._column()
        words = label(text)
        words.setWordWrap(True)
        column.addWidget(words)
        column.addStretch()
        return page

    # ----- a version -----
    def _version(self, group, characters, weapons, artifacts, updated=()):
        page = Version([self._banner(c, group) for c in characters], [], [])
        page._weapons = [self._weapon(w, page) for w in weapons]
        page._sets = [self._artifact(a) for a in artifacts]
        changed = self._changed_by(group)
        people = [x for x in changed if x[0] == "char"]
        things = [x for x in changed if x[0] != "char"]
        if people:
            page.add(label("Changed characters" if group == "next" else "Updated characters", "LkCardTitle"))
            rules = self._rules(self._builds[group])
            if rules is not None:
                page.add(rules)
            page.add(self._cards(group, people))
        elif updated:  # (their changes aren't read yet, or couldn't be)
            page.add(label("Updated characters", "LkCardTitle"))
            page.add(Columns([self._character(c, "Updated") for c in updated], 300, 3, Version.GAP))
        if things:
            page.add(label("Changed weapons and artifact sets", "LkCardTitle"))
            page.add(self._cards(group, things))
        if group in self._asked and group not in self._builds:
            page.add(label("Comparing talents…"))
        return page

    def _rules(self, build):
        """What Accord and Grand Accord are, if anyone's texts mention them."""
        texts = [Text(gamedata.clean(name), rich_html(text)) for name, text in build["terms"].values()
                 if gamedata.clean(name) in ("Accord", "Grand Accord")]
        if not texts or not build["buffs"]:
            return None
        box = DeepFrame()
        row = look.hbox(box, (14, 11, 14, 13), 18)
        for text in texts:
            row.addWidget(text, 1, Qt.AlignTop)
        return box

    def _cards(self, group, found):
        """A card for everyone (or everything) in what _changed_by() found: those who give the team the most first."""
        build, cards, texts, names = self._builds[group], {}, {}, {}
        opens = {"char": self.open_character, "weapon": self.open_weapon, "artifact": self.open_artifact}
        gives = {info.id: build["buffs"].get(info.id, []) if kind == "char" else [] for kind, info, _changes in found}
        if found[0][0] == "char":
            found = sorted(found, key=lambda x: (-len(gives[x[1].id]), x[1].name))
        for kind, info, changes in found:
            about = (self._what(info) if kind == "char" else f"Artifact set, up to {info.rarity}-star" if kind == "artifact"
                     else f"{info.rarity}-star {gamedata.weapon_type_name(info.type)}")
            entry = Entry(info, about)
            entry.clicked.connect(lambda _=False, k=kind, i=info.id: opens[k].emit(i))
            lines = [Gives(*line) for line in gives[info.id]]
            if kind == "char" and info.id in build["alone"]:
                lines = [label("Their Enlightenment gives the rest of the team nothing.")]
                lines[0].setWordWrap(True)
            words = "Talent changes" if kind == "char" else "Text changes"
            cards[kind, info.id], texts[kind, info.id] = Person(entry, lines, words, changes), changes
            names[kind, info.id] = f"{info.name}'s {words.lower()}"
        old, new = (build[k].removesuffix(".0") for k in ("old", "new"))
        titles = (f"Now ({old})", f"Test build ({new})") if group == "next" else (f"Before ({old})", f"Now ({new})")

        right = "the test build" if group == "next" else f"version {new}"
        about = f"Left: version {old}. Right: {right}. The words that changed are marked."

        def under(who):
            return Opened(names[who], about, [Change(change, *titles) for change in texts[who]])

        out = Changed(cards, under)
        if self._shown.get(group) in cards:
            out.open(self._shown[group])

        def picked(who):
            if who is not None:
                self._shown[group] = who
            elif self._shown.get(group) in cards:
                self._shown.pop(group)

        out.picked.connect(picked)
        return out

    def _changed_by(self, group):
        """[("char", "weapon" or "artifact", who or what, its changes)] of a group's build, the most changed first."""
        build = self._builds.get(group)
        lists = {"char": self.index.characters, "weapon": self.index.weapons, "artifact": self.index.artifacts}
        found = []
        for kind, item_id, changes in build["changed"] if build else ():
            info = lists[kind].get(item_id if kind == "char" else int(item_id))
            if info is not None:
                found.append((kind, info, changes))
        return sorted(found, key=lambda x: (list(lists).index(x[0]), -len(x[2]), x[1].name))

    @staticmethod
    def _what(info):
        return f"{gamedata.pretty(info.element)} {gamedata.weapon_type_name(info.weapon_type)}, {info.rarity}-star"

    def _banner(self, info, group):
        giver = self.givers.get(info.id)
        lines = [Gives(*line) for line in ((self._builds.get(group) or {}).get("buffs") or {}).get(info.id, ())]
        kinds, already = [(None, 0)] * len(lines), {line._amount for line in lines}
        if giver is not None:
            found = buff_combined.combine(giver.lines, info.name)  # {kind: what's under its tab on the Buff/Shred List}
            for buff, amount in giver.lines:
                if amount in already:  # (the list has it as a passive's)
                    continue
                line = Other(buff, amount)
                kind = next((k for k in TYPES if k in found and (buff, amount) in found[k].lines), None)
                needs = f"\nNeeds {buff.condition}" if buff.condition else ""
                line.setToolTip(f"{amount}{needs}" + ("\nClick to see it on the Buff/Shred List" if kind else ""))
                line.setEnabled(kind is not None)
                kinds.append((kind, buff_combined.level(buff.source)))
                if kind:
                    line.clicked.connect(lambda _=False, k=kind, c=kinds[-1][1]: self.open_buff.emit(info.id, k, c))
                lines.append(line)

        def open_rest(n):
            kind, constellation = next((x for x in kinds[n:] + kinds if x[0]), (None, 0))
            if kind:
                self.open_buff.emit(info.id, kind, constellation)

        return Banner(info, self._what(info), lines, lambda: self.open_character.emit(info.id), open_rest)

    def _character(self, info, tag=""):
        entry = Entry(info, self._what(info), tag, info.element)
        entry.clicked.connect(lambda: self.open_character.emit(info.id))
        return entry

    @staticmethod
    def _card(entry):
        """A raised card with the entry at its top; returns it and the layout for what goes under."""
        card = DeepFrame()
        v = look.vbox(card, (14, 11, 14, 14), 10)
        v.addWidget(entry)
        return card, v

    def _weapon(self, info, page):
        """(its card, [the text in it, once that's read])"""
        owners = (self.index.signatures or {}).get(info.id)
        about = f"{info.rarity}-star {gamedata.weapon_type_name(info.type)}" + (f", {' and '.join(owners)}'s signature" if owners else "")
        entry = Entry(info, about)
        entry.clicked.connect(lambda: self.open_weapon.emit(info.id))
        card, v = self._card(entry)
        words = QWidget()
        inside = look.vbox(words, 0, 4)
        v.addWidget(words)
        v.addStretch()
        texts = []

        def fetch():
            detail = gamedata.fetch_weapon_detail(info.id)
            try:
                markup = gamedata.fetch_weapon_markup(info.id)
            except Exception:  # (the plain text does)
                markup = []
            return detail, markup

        def done(found, error):
            if error or not found[0].affix:
                return
            affix, markup = found[0].affix, found[1]
            inside.addWidget(Elided(gamedata.clean(affix.name) or "Effect", "LkTitle"))
            texts.append(Excerpt(rich_html(markup[0] if markup else affix.upgrades[0].description), Version.SHORT))
            inside.addWidget(texts[0])
            page.fit()

        gamedata.run_async(fetch, done)
        return card, texts

    def _artifact(self, info):
        entry = Entry(info, f"Artifact set, up to {info.rarity}-star")
        entry.clicked.connect(lambda: self.open_artifact.emit(info.id))
        card, v = self._card(entry)
        texts = []
        for pieces, bonus in zip((2, 4), info.bonuses):
            part = look.vbox(spacing=4)
            part.addWidget(Elided(f"{pieces}-piece", "LkTitle"))
            texts.append(Excerpt(rich_html(bonus), Version.SHORT))
            part.addWidget(texts[-1])
            v.addLayout(part)
        v.addStretch()
        return card, texts
