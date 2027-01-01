"""Home: the top logged DPS of each element (file tabs over a banner, rotating), the current wishes and the top of the
To Do List under it; on the right the supports used most in your teams and the End Game timers."""

import html
import math
import random
import time
from datetime import datetime, timedelta, timezone

from PySide6.QtCore import QEvent, QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFontMetrics, QPainter, QPainterPath, QPen, QPolygonF, QRadialGradient
from PySide6.QtWidgets import QFrame, QHBoxLayout, QPushButton, QSizePolicy, QToolTip, QVBoxLayout, QWidget

import gamedata
import look
import servers
from database_parts import two_lines
from depth import (DeepButton, DeepFrame, Ground, Meter, PageGround, ShadedElided, ShadedLabel, Stage, clear, draw_lit,
                   draw_pressed)
from look import Combo, Elided, Picture, label, rounded
from widgets import clear_layout, talents_text

ELEMENT_ORDER = ["PYRO", "HYDRO", "DENDRO", "ELECTRO", "ANEMO", "CRYO", "GEO"]
ROTATE_MS = 7000  # each element's top DPS, and each wish, stays this long
ENDING_SOON_DAYS = 7  # an endgame mode with this little time left is highlighted
TODO_ROW, TODO_LEAST = 60, 54  # a goal's row on Home's To Do card, and how low it may get for one more to fit
TODO_WIDE = 330  # a narrower card says "Open", not "Domain open"
SIDE_WIDTH, SIDE_NARROW = 352, 300  # the right side, in a wide and a narrow window
NARROW = 1080  # (a page narrower than this)
SHORT = 760  # a page lower than this gets slimmer timers and bottom row, so the smallest window never scrolls
MODE_NAMES = {"abyss": "Spiral Abyss", "fearless": "Stygian Fearless", "dire": "Stygian Dire"}
MODE_ICONS = {  # Lunaris's pictures for each End Game mode
    "abyss": "https://api.lunaris.moe/data/assets/icons/tower-card.png",
    "stygian": "https://api.lunaris.moe/data/assets/icons/leyline-card.png",
    "theater": "https://api.lunaris.moe/data/assets/icons/roleplay-card.png",
}


def _day(moment):
    return f"{moment:%b} {moment.day}"


def _heading(text, *right):
    """A section's title with what goes on its right."""
    row = look.hbox(spacing=8)
    row.addWidget(label(text, "LkHeading"))
    row.addStretch()
    for widget in right:
        if widget.objectName().startswith("LkPill"):
            widget.setFixedHeight(26)
        row.addWidget(widget, 0, Qt.AlignVCenter)
    return row


# ---------- the top DPS of each element ----------
class ElementTabs(QWidget):
    """A file tab per element with its symbol and top DPS; the open one joins the banner under it."""

    picked = Signal(int)
    GAP, HEIGHT, LOWER = 4, 54, 8  # the closed ones start this much lower

    def __init__(self):
        super().__init__()
        self.setFixedHeight(self.HEIGHT)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.TabFocus)
        self.setCursor(Qt.PointingHandCursor)
        self.setAccessibleName("Elements")
        self._dps, self._current, self._hover = [0] * len(ELEMENT_ORDER), 0, None
        self._symbols = {}
        for element in ELEMENT_ORDER:
            look.element_symbol(element, 44, lambda pm, e=element: self._symbol_loaded(e, pm))

    def _symbol_loaded(self, element, pm):
        self._symbols[element] = pm
        self.update()

    def set_values(self, dps, current):
        self._dps, self._current = dps, current
        self.update()

    def _tab(self, n):
        width = (self.width() - self.GAP * (len(ELEMENT_ORDER) - 1)) / len(ELEMENT_ORDER)
        top = 0 if n == self._current else self.LOWER
        return QRectF(n * (width + self.GAP), top, width, self.HEIGHT - top)

    def _at(self, pos):
        return next((n for n in range(len(ELEMENT_ORDER)) if self._tab(n).contains(pos)), None)

    def mousePressEvent(self, event):
        n = self._at(event.position())
        if n is not None and event.button() == Qt.LeftButton:
            self.picked.emit(n)

    def mouseMoveEvent(self, event):
        n = self._at(event.position())
        if n != self._hover:
            self._hover = n
            self.update()

    def leaveEvent(self, event):
        self._hover = None
        self.update()

    def keyPressEvent(self, event):
        step = {Qt.Key_Left: -1, Qt.Key_Right: 1}.get(event.key())
        if step is None:
            super().keyPressEvent(event)
        else:
            self.picked.emit((self._current + step) % len(ELEMENT_ORDER))

    def paintEvent(self, _event):
        p = look.painter(self)
        for n, element in enumerate(ELEMENT_ORDER):
            tab, current = self._tab(n), n == self._current
            fill = look.panel(element) if current else look.tint(element)
            if n == self._hover and not current:
                fill = look.head(element)
            p.fillPath(rounded(look.snap(p, tab).adjusted(0, 0, 0, 4), 12, 12), QColor(fill))
            if current and self.hasFocus():
                p.setPen(QPen(QColor(look.HIGHLIGHT), 1.5))
                p.drawPath(rounded(tab.adjusted(2, 2, -2, 6), 10, 10))
            left = tab.left() + 12
            pm = self._symbols.get(element)
            if pm is not None and tab.width() >= 104:  # (a narrow window: just the words)
                look.put(p, QRectF(left, tab.center().y() - 11, 22, 22), pm)
                left += 30
            room = tab.right() - left - 6
            p.setPen(QColor(look.TEXT))
            p.setFont(look.font(14, bold=True))
            p.drawText(QRectF(left, tab.top() + 5, room, 20), Qt.AlignVCenter,
                       p.fontMetrics().elidedText(gamedata.pretty(element), Qt.ElideRight, int(room)))
            p.setPen(QColor(look.SOFT))
            p.setFont(look.font(13))
            p.drawText(QRectF(left, tab.top() + 24, room, 18), Qt.AlignVCenter,
                       f"{self._dps[n]:,.0f}" if self._dps[n] else "None yet")
        p.end()


class BannerStage(Stage):
    """The banner: the character in front of their namecard, coming out of the element's colour on the left. Between the words
    and the character is the element's emblem: its symbol in a ring like a compass's. Without the room for that, the symbol is
    large and faint under the words."""

    SYMBOL = 512  # pixels it's kept at
    MOST = 210  # the ring's radius at most

    def __init__(self):
        super().__init__((0, 0, 20, 20))
        self._symbols = {}  # element -> its symbol, in the emblem's colour
        self._words, self._low = 0, 0

    def set_room(self, words, low):
        """words: where the name and DPS end; low: how much of the bottom the bar covers."""
        self._words, self._low = words, low
        self.update()

    def emblem(self):
        """(the middle across, the middle down, the radius) of its ring, or None where there's no clear space for it."""
        wide, high = self.width(), self.height() - self._low
        radius = min(high / 2 - 12, self.MOST)
        across = max(wide * 0.37, self._words + radius + 14)
        return (across, high / 2, radius) if radius >= 70 and across + radius * 0.5 <= wide * 0.5 else None

    def placing(self):
        over = ((0, 70), (0.3, 30), (0.45, 0), (1, 0)) if self.emblem() else ((0, 255), (0.36, 225), (0.55, 0), (1, 0))
        return 1.2, 0.755, 0.05, ((0, 255), (0.38, 238), (0.58, 104), (0.78, 0)), over, None

    def behind(self):
        place, element = self.emblem(), self.scene.element
        if place is None or element is None:
            return None
        return (place, element in self._symbols), lambda p, frame: self._draw_emblem(p, frame, element, *place)

    def front(self):
        element = self.scene.element
        if self.emblem() or element not in self._symbols:
            return None
        return (element, self._low), lambda p, frame: self._draw_mark(p, frame, self._symbols[element])

    def _draw_mark(self, p, frame, symbol):
        high = frame.height() - self._low
        size = high * 1.35  # (its top and bottom run out of the banner)
        p.setOpacity(0.16)
        look.put(p, QRectF(frame.x() + frame.width() * 0.3 - size / 2, frame.y() + high * 0.34 - size / 2, size, size), symbol)

    def show_character(self, info, animate=True):
        if info is not None and info.element in look.ELEMENTS and info.element not in self._symbols:
            look.element_symbol(info.element, self.SYMBOL, lambda pm: self._symbols.__setitem__(info.element, pm), self._ink(info.element))
        super().show_character(info, animate)

    @staticmethod
    def _ink(element):
        return look.mix(look.colour(element), "#ffffff", 0.3) if look.DARK else look.shade(element, 0.2)

    def _draw_emblem(self, p, frame, element, across, down, radius):
        middle, ink = QPointF(frame.x() + across, frame.y() + down), self._ink(element)
        strong = 1 if look.DARK else 1.25
        glow = QRadialGradient(middle, radius * 1.5)
        glow.setColorAt(0, clear(look.colour(element) if look.DARK else "#ffffff", 56 if look.DARK else 120))
        glow.setColorAt(1, clear(look.colour(element) if look.DARK else "#ffffff", 0))
        p.fillRect(frame, glow)
        p.setBrush(Qt.NoBrush)
        for share, opacity, width in ((1, 120, 1.4), (0.93, 64, 1), (0.66, 84, 1)):
            p.setPen(QPen(clear(ink, round(opacity * strong)), width))
            p.drawEllipse(middle, radius * share, radius * share)
        for n in range(72):  # the marks around it, every sixth a longer one
            angle, long = math.radians(5 * n), n % 6 == 0
            way = QPointF(math.cos(angle), math.sin(angle)) * radius
            p.setPen(QPen(clear(ink, round((120 if long else 64) * strong)), 1.4))
            p.drawLine(middle + way * (0.87 if long else 0.9), middle + way * 0.93)
        for n in range(4):
            angle = math.radians(90 * n + 45)
            self._draw_star(p, middle + QPointF(math.cos(angle), math.sin(angle)) * radius, 8, ink)
        symbol = self._symbols.get(element)
        if symbol is not None:
            p.setOpacity(0.5)
            size = radius * 1.04
            p.drawPixmap(QRectF(middle.x() - size / 2, middle.y() - size / 2, size, size), symbol, QRectF(symbol.rect()))

    @staticmethod
    def _draw_star(p, at, size, color):
        """A small four-pointed star, shining."""
        shine = QRadialGradient(at, size * 3)
        shine.setColorAt(0, clear(color, 90))
        shine.setColorAt(1, clear(color, 0))
        p.fillRect(QRectF(at.x() - size * 3, at.y() - size * 3, size * 6, size * 6), shine)
        points = [at + QPointF(math.sin(math.pi / 4 * n), -math.cos(math.pi / 4 * n)) * (size if n % 2 == 0 else size * 0.24) for n in range(8)]
        path = QPainterPath()
        path.addPolygon(QPolygonF(points))
        path.closeSubpath()
        p.fillPath(path, QColor(color))


class BuildBar(QWidget):
    """Along the bottom of the banner: the weapon, the artifacts and the run's teammates, with a button on the right.
    A narrow window keeps the pictures (their names on hover); a wide one adds the teammates' gear."""

    WIDE, WORDS = 1000, 640  # room for the teammates' gear; for the gear's names

    def __init__(self):
        super().__init__()
        self._slide, self._pictures, self._tips = {}, {}, []
        self.setMouseTracking(True)
        self.button = QPushButton("Open log", self)
        self.button.setObjectName("LkRaised")
        self.button.setCursor(Qt.PointingHandCursor)

    def show_slide(self, slide):
        self._slide = slide
        self.setAccessibleName(", ".join(i.name for i in [slide["weapon"], *slide["sets"], *(m[0] for m in slide["mates"])] if i))
        self.update()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        high = min(38, self.height() - 20)
        wide = max(104, self.button.sizeHint().width())
        self.button.setGeometry(self.width() - 14 - wide, (self.height() - high) // 2, wide, high)

    def _picture(self, p, info, x, y, size, portrait=False):
        """A character, weapon or artifact set, and its name on hover."""
        key = (info.icon, round(size), portrait)
        if key not in self._pictures:
            self._pictures[key] = None

            def loaded(pm):
                if pm is not None:
                    self._pictures[key] = look.tile_pixmap(pm, round(size), size * 0.21,
                                                           None if portrait else look.RARITY.get(info.rarity), whole=not portrait)
                    self.update()

            gamedata.load_pixmap(info.icon, loaded)
        area, pm = QRectF(x, y, size, size), self._pictures[key]
        if pm is not None:
            look.put(p, area, pm)
        else:
            r = size * 0.21
            p.fillPath(rounded(look.snap(p, area), r, r, r, r), QColor(look.TILE))
        self._tips.append((area, info.name))

    @staticmethod
    def _name(p, name, room, least=10):
        """Set the size a name fits at (a long one goes by its last part); returns what to write."""
        for text in dict.fromkeys((name, name.split()[-1])):
            for pixels in range(13, least - 1, -1):
                p.setFont(look.font(pixels, bold=True))
                if p.fontMetrics().horizontalAdvance(text) <= room:
                    return text
        return p.fontMetrics().elidedText(name.split()[-1], Qt.ElideRight, int(room))

    def paintEvent(self, _event):
        slide = self._slide
        if not slide:
            return
        self._tips = []
        p = look.painter(self)
        back = QColor(look.mix(look.panel(slide["element"]), "#0b0b0c", 0.42) if look.DARK else "#ffffff")
        back.setAlpha(230)
        p.fillPath(rounded(look.snap(p, look.snap(p, self.rect())), 12, 12, 12, 12), back)
        high, middle = self.height(), self.height() / 2
        room = self.button.x() - 14 - 14  # (between the bar's edge and the button)
        words = room >= self.WORDS - 140
        size = min(64, high - 28) if room >= self.WIDE - 140 else min(48, high - 20)
        gear = []
        if slide["weapon"]:
            gear.append(([slide["weapon"]], slide["weapon"].name, f"Refinement {slide['refinement']}"))
        if slide["sets"]:
            gear.append((slide["sets"], " and ".join(s.name for s in slide["sets"]),
                         "4-piece" if len(slide["sets"]) == 1 else "2-piece each"))
        x, mates = 14, slide["mates"]
        part = room * (0.29 if mates else 0.44)
        for infos, name, under in gear:
            shown = size if len(infos) == 1 else size * 0.72  # (two sets: one over the other's corner)
            for n, info in enumerate(infos):
                self._picture(p, info, x + n * (size - shown), middle - size / 2 + n * (size - shown), shown)
            if not words:
                x += size + 8
                continue
            left, space = x + size + 10, part - size - 20
            for pixels in (13, 12, 11, 10):  # (smaller before a word is broken or a name cut)
                p.setFont(look.font(pixels, bold=True))
                metrics = p.fontMetrics()
                lines = two_lines(name, metrics, space, 3 if high >= 88 else 2)
                if not any("…" in line for line in lines):
                    break
            step = metrics.height()
            y = middle - (len(lines) * step + 17) / 2
            p.setPen(QColor(look.TEXT))
            for line in lines:
                p.drawText(QRectF(left, y, space + 8, step), Qt.AlignVCenter, line)
                y += step
            look.write(p, look.font(13), look.SOFT, QRectF(left, y, space + 8, 17), Qt.AlignVCenter, under)
            x += part
        if not mates:
            p.end()
            return
        if gear:
            x += 0 if words else 6
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(look.divider(slide["element"])))
            look.box(p, QRectF(x, 14, 2, high - 28), 1)
            x += 14
        each = (14 + room - x) / len(mates)
        if words:
            each = min(each, 230)
        for info, member, items in mates:
            if each >= 142 and high >= 70:  # beside their portrait: their name, gear and constellation
                self._picture(p, info, x, middle - size / 2, size, portrait=True)
                left = x + size + 9
                p.setPen(QColor(look.TEXT))
                name = self._name(p, info.name, each - size - 15)
                p.drawText(QRectF(left, middle - 25, each - size - 9, 20), Qt.AlignVCenter, name)
                for item in items[:2]:
                    self._picture(p, item, left, middle, 24)
                    left += 28
                look.write(p, look.font(13), look.SOFT,
                           QRectF(left + 2, middle, 40, 24), Qt.AlignVCenter, f"C{member.get('constellation') or 0}")
            else:
                named = high >= 72 and each >= 58
                shown = min(size, each - 6, high - 38 if named else high - 16)
                self._picture(p, info, x + (each - shown) / 2, (high - shown - (19 if named else 0)) / 2, shown, portrait=True)
                if named:
                    p.setPen(QColor(look.TEXT))
                    name = self._name(p, info.name, each - 4)
                    p.drawText(QRectF(x, (high + shown - 19) / 2 + 2, each, 18), Qt.AlignCenter, name)
            x += each
        p.end()

    def event(self, event):
        if event.type() == QEvent.ToolTip:
            tip = next((name for area, name in reversed(self._tips) if area.contains(QPointF(event.pos()))), "")
            if tip:
                QToolTip.showText(event.globalPos(), tip, self)
            else:
                QToolTip.hideText()
            return True
        return super().event(event)


class Showcase(QWidget):
    """One element at a time, every few seconds: the logged character with its highest DPS over their splash art,
    with the run's team name, date and notes, and their build and team in a bar along the bottom. An element with
    nobody logged shows a random character of it, asking you to log one."""

    open_log = Signal(str)
    add_requested = Signal(str)  # element

    def __init__(self):
        super().__init__()
        self.slides = []
        self.current = 0
        v = look.vbox(self, 0, 0)
        self.tabs = ElementTabs()
        self.tabs.picked.connect(lambda n: self.show_slide(n, restart=True))
        v.addWidget(self.tabs)
        self.card = BannerStage()
        self.card.setMinimumHeight(250)  # (its rows give way when it's short: see _fit)
        v.addWidget(self.card, 1)

        column = look.vbox(self.card, (14, 18, 14, 14), 0)
        self.words = QWidget()
        self.words.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
        column.addWidget(self.words, 1)
        d = look.vbox(self.words, (10, 0, 0, 0), 0)
        top = look.hbox(spacing=12)
        self.rank = label("", "LkTag")
        self.build = Elided("", "LkBannerText")
        top.addWidget(self.rank)
        top.addWidget(self.build, 1)
        d.addLayout(top)
        d.addStretch()
        self.name = ShadedElided("", "LkName")
        d.addWidget(self.name)
        dps = look.hbox(spacing=10)
        self.dps, self.unit = ShadedLabel(), label("DPS", "LkTitle")
        self.dps.setObjectName("LkHero")
        dps.addWidget(self.dps)
        dps.addWidget(self.unit, 0, Qt.AlignBottom)
        dps.addStretch()
        d.addLayout(dps)
        self.note = label("", "LkProse")
        self.note.setWordWrap(True)
        d.addWidget(self.note)
        d.addSpacing(2)
        self.team = Elided("", "LkTitle")
        self.date = Elided("", "LkBannerText")
        self.notes = label("", "LkBannerText")
        self.notes.setTextFormat(Qt.PlainText)
        for line in (self.team, self.date, self.notes):
            d.addWidget(line)
        self.add = look.push_button("Log a character", "LkRaised", self._open)
        d.addSpacing(10)
        d.addWidget(self.add, 0, Qt.AlignLeft)
        d.addStretch()
        self.bar = BuildBar()
        self.view = self.bar.button
        self.view.setToolTip("Open their character log")
        self.view.clicked.connect(self._open)
        column.addWidget(self.bar)

        self.timer = QTimer(self, interval=ROTATE_MS)
        self.timer.timeout.connect(self._next)

    def _next(self):
        if self.slides and not self.underMouse() and not self.tabs.hasFocus():  # (never while it's being read)
            self.show_slide((self.current + 1) % len(self.slides))

    def set_slides(self, slides):
        """slides: one per element, in ELEMENT_ORDER (see HomePage.refresh)."""
        first = not self.slides
        self.slides = slides
        if first:  # start on an element with someone logged
            self.current = next((n for n, s in enumerate(slides) if s["record"]), 0)
        self.show_slide(self.current, animate=not first)
        self.timer.start()

    def show_slide(self, n, restart=False, animate=True):
        if not self.slides:
            return
        if restart:
            self.timer.start()
        self.current = n
        slide = self.slides[n]
        element, record = slide["element"], slide["record"]
        name = gamedata.pretty(element)
        self.tabs.set_values([s["dps"] for s in self.slides], n)
        self.card.show_character(slide["info"], animate)
        self.rank.setVisible(bool(record and slide["rank"]))
        if record:
            self.rank.setText(f"Rank {slide['rank']} of {slide['ranked']}")
            self.rank.setToolTip(f"By {slide['mode']} DPS, among your logged characters")
            talents = talents_text(record["char_id"], record.get("constellation"),
                                   [record.get(f"talent{i}") for i in (1, 2, 3)], " / ")
            self._build = f"C{record.get('constellation') or 0}, talents {_plain(talents)}"
            self._title = record["name"]
            self.dps.setText(f"{slide['dps']:,.0f}")
            self.note.setText("" if slide["dps"] else f"No {slide['mode']} runs logged yet")
            self.bar.show_slide(slide)
        else:
            info = slide["info"]
            self._build = f"Showing {info.name}" if info else ""
            self._title = f"No {name} DPS yet"
            self.note.setText(f"Log a {name} character to see their DPS here.")
            self.add.setToolTip(f"Add a {name} character on the DPS Log")
        self.bar.setVisible(bool(record))
        self.add.setVisible(not record)
        for widget in (self.dps, self.unit):
            widget.setVisible(bool(slide["dps"]))
        self.note.setVisible(not slide["dps"])
        self._fit()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit()

    def _fit(self):
        """Everything as large as the banner allows; a short one gives up the notes, the date, then the team's name."""
        wide, high = self.width(), max(self.card.minimumHeight(), self.height() - self.tabs.height())
        name, dps, bar = next(sizes for least, sizes in ((430, (40, 72, 104)), (375, (32, 56, 92)), (320, (28, 48, 80)),
                                                         (0, (24, 38, 64))) if high >= least)
        if wide < 620:
            name, dps = min(name, 28), min(dps, 44)
        self.bar.setFixedHeight(bar)
        room = round(wide * (0.46 if look.DARK else 0.42)) - 10
        self.words.setMaximumWidth(room + 24)
        small = 16 if high >= 430 and wide >= 1000 else 13
        for widget, pixels in ((self.name, name), (self.dps, dps), (self.team, small + 1), (self.date, small), (self.notes, small)):
            style = f"font-size: {pixels}px;"
            if widget is self.team and self.slides:  # (in the element's colour)
                element = self.slides[self.current]["element"]
                style += f" color: {look.ink(element)}; /* fixed */"
            if widget.property("look") != style:
                widget.setProperty("look", style)
                widget.setStyleSheet(style)
        logged = bool(self.slides and self.slides[self.current]["record"])
        self.card.set_room(24 + (round(dps * 3.6) + 38 if logged else name * 9), bar + 14 if logged else 0)
        self.unit.setContentsMargins(0, 0, 0, round(dps * 0.2))
        self.name.set_full(getattr(self, "_title", ""))
        build = getattr(self, "_build", "")
        self.build.set_full(build.replace("talents ", "") if wide < 620 else build)
        slide = self.slides[self.current] if self.slides else None
        facts = slide if slide and slide["dps"] else {}
        left = high - 18 - 24 - name * 1.35 - dps * 1.35 - bar - 14 - 14  # what's left for the lines under the DPS
        team, day, notes = facts.get("team") or "", facts.get("logged") or "", " ".join((facts.get("notes") or "").split())
        for widget, text, needs in ((self.team, team, small * 1.7),
                                    (self.date, f"Date logged: {day}" if day else "", small * 1.55)):
            shown = bool(text) and left >= needs
            widget.setVisible(shown)
            widget.set_full(text)
            left -= needs if shown else 0
        self.notes.ensurePolished()
        metrics = self.notes.fontMetrics()
        beside = self.card.emblem()  # (the notes stay out of it)
        lines = min(4 if beside else 3, int(left // metrics.lineSpacing())) if notes else 0
        self.notes.setVisible(lines > 0)
        if lines > 0:
            text = f"Notes: {notes}"
            shown = two_lines(text, metrics, round(beside[0] - beside[2]) - 30 if beside else room - 6, lines)
            self.notes.setText("\n".join(shown))
            self.notes.setToolTip(f"<p style='white-space: pre-wrap'>{html.escape(facts['notes'].strip())}</p>" if "…" in shown[-1] and "…" not in text[-3:] else "")

    def _open(self):
        if not self.slides:
            return
        slide = self.slides[self.current]
        if slide["record"]:
            self.open_log.emit(slide["record"]["char_id"])
        else:
            self.add_requested.emit(slide["element"])


def _plain(rich):
    import re

    return re.sub(r"<[^>]+>", "", rich)


# ---------- the supports used most ----------
class SupportsChart(QWidget):
    """A bar for each of the supports in the most logged teams, over their portraits; click one for their page."""

    open_character = Signal(str)
    MOST, PORTRAIT, PADDING = 5, 40, 14  # how many are shown

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(150)
        self.setMouseTracking(True)
        self._listed, self._total = [], 0  # [(info, teams)]
        self._portraits = {}
        self._hover = None

    def set_counts(self, counts, total, character):
        """counts: [(char_id, teams)] most first; total: how many different teams are logged."""
        found = ((character(char_id), teams) for char_id, teams in counts)
        self._listed, self._total = [(info, n) for info, n in found if info][:self.MOST], total
        for info, _n in self._listed:
            if info.id not in self._portraits:
                self._portraits[info.id] = look.tile_pixmap(None, self.PORTRAIT)
                gamedata.load_pixmap(info.icon, lambda pm, i=info.id: self._loaded(i, pm))
        self.update()

    def _loaded(self, char_id, pm):
        if pm is not None:
            self._portraits[char_id] = look.tile_pixmap(pm, self.PORTRAIT)
            self.update()

    def _shown(self):
        return self._listed

    def _spread(self, count):
        """(the middle of the first, how far to the next): the outer portraits are at the card's padding."""
        first = self.PADDING + self.PORTRAIT / 2
        return (first, (self.width() - 2 * first) / (count - 1)) if count > 1 else (self.width() / 2, self.width())

    def _at(self, pos):
        shown = self._shown()
        first, step = self._spread(len(shown))
        n = round((pos.x() - first) / step)
        return n if 0 <= n < len(shown) else None

    def mouseMoveEvent(self, event):
        n = self._at(event.position())
        if n != self._hover:
            self._hover = n
            self.setCursor(Qt.PointingHandCursor if n is not None else Qt.ArrowCursor)
            self.update()

    def leaveEvent(self, _event):
        self._hover = None
        self.update()

    def mouseReleaseEvent(self, event):
        n = self._at(event.position())
        if n is not None and event.button() == Qt.LeftButton:
            self.open_character.emit(self._shown()[n][0].id)

    def event(self, event):
        if event.type() == QEvent.ToolTip:
            n = self._at(QPointF(event.pos()))
            if n is not None:
                info, teams = self._shown()[n]
                QToolTip.showText(event.globalPos(), f"{info.name}: in {teams} of your {self._total} logged teams\n"
                                                     "Click to open their page", self)
            return True
        return super().event(event)

    def paintEvent(self, _event):
        p = look.painter(self)
        shown = self._shown()
        if not shown:
            look.write(p, look.font(13), look.SOFT,
                       self.rect(), Qt.AlignCenter | Qt.TextWordWrap, "Log runs with teammates to see who you lean on most.")
            p.end()
            return
        first, wide = self._spread(len(shown))
        room = min(wide, 2 * first - 12)  # a name's: the outer ones stay clear of the card's edge
        for pixels in (12, 11, 10, 9):  # (they're all written as small as the longest needs)
            if max(QFontMetrics(look.font(pixels)).horizontalAdvance(info.name) for info, _n in shown) <= room:
                break
        base = self.height() - self.PORTRAIT - 26  # where the bars stand
        tallest = base - 22
        most = shown[0][1]
        thick = min(34, wide - 14)
        for n, (info, teams) in enumerate(shown):
            middle = first + wide * n
            height = max(14, tallest * teams / most)
            color = look.ACCENT if n == 0 else look.mix(look.BAR, look.SOFT, 0.15) if look.DARK else look.BAR
            if n == self._hover:
                color = look.mix(color, "#ffffff", 0.18)
            draw_pressed(p, QRectF(middle - thick / 2, base - tallest, thick, tallest), 9, look.TILE)
            draw_lit(p, QRectF(middle - thick / 2, base - height, thick, height), 9, color)
            look.write(p, look.font(13, bold=True), look.TEXT,
                       QRectF(middle - wide / 2, 0, wide, 18), Qt.AlignCenter, f"{round(100 * teams / max(1, self._total))}%")
            pm = self._portraits[info.id]
            look.put(p, QRectF(middle - 20, base + 8, 40, 40), pm)
            p.setPen(QColor(look.SOFT))
            p.setFont(look.font(pixels))
            p.drawText(QRectF(middle - room / 2, base + 50, room, 18), Qt.AlignCenter,
                       p.fontMetrics().elidedText(info.name, Qt.ElideRight, int(room) + 1))
        p.end()


def support_counts(runs):
    """How many different teams each support is in, and how many different teams there are: runs of the
    same character with the same three teammates on the same weapons and artifacts count once."""
    teams = set()
    for run in runs:
        members = (run.get("team") or [])[1:]
        key = frozenset((str(m.get("char_id")), m.get("weapon_id"), m.get("artifact1"), m.get("artifact2"))
                        for m in members if m.get("char_id"))
        if key:
            teams.add((str(run["char_id"]), key))
    counts = {}
    for _main, members in teams:
        for char_id, *_ in members:
            counts[char_id] = counts.get(char_id, 0) + 1
    return sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])), len(teams)


# ---------- the current banners ----------
class WishGallery(QWidget):
    """The wish being shown, large, with the others in a strip beside it to pick from."""

    picked = Signal(int)
    opened = Signal()
    PAD, GAP, CAPTION, STRIP = 14, 12, 26, 3  # STRIP: how many fit the strip (more scroll with the one shown)

    def __init__(self):
        super().__init__()
        self.setMouseTracking(True)
        self.setMinimumHeight(138)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Expanding)
        self._pictures, self._whole, self._names, self._current = [], [], [], 0
        self._scaled = {}

    def set_wishes(self, names):
        """names: [(title, who's featured)]."""
        self._names, self._current = names, 0
        self._pictures, self._whole = [None] * len(names), [False] * len(names)
        self.update()

    def set_picture(self, n, pm, whole):
        """whole: a character or weapon icon, not the wish's own picture."""
        if n < len(self._pictures):
            self._pictures[n], self._whole[n] = pm, whole
            self.update()

    def set_current(self, n):
        self._current = n
        self.update()

    def _areas(self):
        """(the large picture, [(which wish, its place in the strip)])."""
        inside = QRectF(self.rect()).adjusted(self.PAD, self.PAD, -self.PAD, -self.PAD)
        count = len(self._names)
        if count < 2:
            return inside.adjusted(0, 0, 0, -self.CAPTION), []
        shown = min(count, self.STRIP)
        start = min(max(0, self._current - shown + 1), count - shown)
        tall = (inside.height() - self.GAP * (self.STRIP - 1)) / self.STRIP
        wide = min(tall * 16 / 9, inside.width() * 0.28)
        strip = [(start + k, QRectF(inside.right() - wide, inside.top() + k * (tall + self.GAP), wide, tall))
                 for k in range(shown)]
        return QRectF(inside.left(), inside.top(), inside.width() - wide - self.GAP, inside.height() - self.CAPTION), strip

    def _at(self, pos):
        large, strip = self._areas()
        if large.contains(pos) and self._names:
            return "open"
        return next((n for n, area in strip if area.contains(pos)), None)

    def mouseMoveEvent(self, event):
        at = self._at(event.position())
        self.setCursor(Qt.PointingHandCursor if at is not None else Qt.ArrowCursor)
        if at is None:
            self.setToolTip("")
        else:
            title, who = self._names[self._current if at == "open" else at]
            self.setToolTip(f"{who}: click to open their page" if at == "open" and who else title)

    def mouseReleaseEvent(self, event):
        at = self._at(event.position())
        if event.button() == Qt.LeftButton and at is not None:
            self.opened.emit() if at == "open" else self.picked.emit(at)

    def _draw(self, p, n, area, radius):
        p.save()
        p.setClipPath(rounded(area, radius, radius, radius, radius))
        p.fillRect(area, QColor(look.TILE))
        pm = self._pictures[n]
        if pm is not None:
            ratio = self.devicePixelRatioF()
            size = QSize(max(1, round(area.width() * ratio)), max(1, round(area.height() * ratio)))
            key = (pm.cacheKey(), size.width(), size.height())
            if key not in self._scaled:
                if len(self._scaled) > 24:
                    self._scaled.clear()
                self._scaled[key] = pm.scaled(size, Qt.KeepAspectRatio if self._whole[n] else Qt.KeepAspectRatioByExpanding,
                                              Qt.SmoothTransformation)
            fitted = self._scaled[key]
            w, h = fitted.width() / ratio, fitted.height() / ratio
            look.put(p, QRectF(area.center().x() - w / 2, area.center().y() - h / 2, w, h), fitted)
        p.restore()

    def paintEvent(self, _event):
        p = look.painter(self)
        if not self._names:
            p.end()
            return
        large, strip = self._areas()
        self._draw(p, self._current, large, 9)
        for n, area in strip:
            self._draw(p, n, area, 9)
            if n == self._current:
                p.setPen(QPen(QColor(look.HIGHLIGHT), 2.5))
                p.setBrush(Qt.NoBrush)
                p.drawPath(rounded(area.adjusted(-2, -2, 2, 2), 11, 11, 11, 11))
        title, who = self._names[self._current]
        caption = QRectF(large.left(), large.bottom() + 8, large.width(), self.CAPTION - 8)
        p.setFont(look.font(13))
        named = min(p.fontMetrics().horizontalAdvance(who), int(caption.width() * 0.45)) if who else 0
        p.setPen(QColor(look.SOFT))
        p.drawText(caption, Qt.AlignVCenter | Qt.AlignRight, p.fontMetrics().elidedText(who, Qt.ElideRight, named))
        p.setFont(look.font(13, bold=True))
        p.setPen(QColor(look.TEXT))
        room = int(caption.width() - named - (12 if named else 0))
        p.drawText(caption, Qt.AlignVCenter | Qt.AlignLeft, p.fontMetrics().elidedText(title, Qt.ElideRight, room))
        p.end()


class BannerPanel(QWidget):
    """The current wishes in one card, with how long the one shown has left; they go round on their own."""

    open_character = Signal(str)
    open_weapon = Signal(int)

    def __init__(self):
        super().__init__()
        self.index = None
        self.banners = []
        self.current = 0
        v = look.vbox(self, 0, 10)
        self.left = label("Loading…", "LkPill")
        v.addLayout(_heading("Current banners", self.left))
        card = DeepFrame()
        inside = look.vbox(card, 0)
        self.gallery = WishGallery()
        self.gallery.picked.connect(lambda n: self._pick(n, by_hand=True))
        self.gallery.opened.connect(self._open_featured)
        inside.addWidget(self.gallery)
        self.empty = label("", "LkBody")
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.setWordWrap(True)
        self.empty.hide()
        inside.addWidget(self.empty)
        v.addWidget(card, 1)
        tick = QTimer(self, interval=30_000)
        tick.timeout.connect(self._show_time)
        tick.start()
        self.rotate = QTimer(self, interval=ROTATE_MS)
        self.rotate.timeout.connect(self._next)

    def _next(self):
        if len(self.banners) > 1 and not self.underMouse():
            self._pick((self.current + 1) % len(self.banners))

    def load(self, index):
        self.index = index

        def work():
            banners = gamedata.fetch_banners()
            try:
                art = gamedata.fetch_wish_art()
            except Exception:
                art = []
            return banners, art

        gamedata.run_async(work, self._loaded, after_start=True)

    def _loaded(self, result, error):
        if error or not result:
            self._nothing("Couldn't load the current banners. They need an internet connection.", "Offline")
            return
        banners, art = result
        self.banners = [b for b in banners if b["end"] > time.time()]
        if not self.banners:
            self._nothing("No banners are running right now.", "None")
            return
        # pair each wish with its picture: character wishes in order, the weapon wish with Epitome Invocation;
        # only a picture from the same phase (its date within a couple of days of the wish's start), so a page
        # that's behind or laid out differently shows the featured character instead of last phase's banner
        characters = [a for a in art if a["kind"] == "character"]
        weapons = [a for a in art if a["kind"] == "weapon"]
        names = []
        for banner in self.banners:
            pool = characters if banner["characters"] else weapons
            pick = pool.pop(0) if pool else None
            banner["art"] = pick if pick and _same_phase(pick.get("date"), banner.get("start")) else None
            featured = self._featured(banner)
            names.append((banner["art"]["title"] if banner["art"] else banner["name"], featured.name if featured else ""))
        self.gallery.set_wishes(names)
        for n, banner in enumerate(self.banners):
            featured = self._featured(banner)
            url = banner["art"]["image"] if banner["art"] else (featured.icon if featured else None)
            if url:
                gamedata.load_pixmap(url, lambda pm, n=n, whole=not banner["art"]: pm and self.gallery.set_picture(n, pm, whole))
        self.empty.hide()
        self.gallery.show()
        self._pick(0)
        self.rotate.start()

    def _nothing(self, text, tag):
        self.banners = []
        self.gallery.hide()
        self.empty.setText(text)
        self.empty.show()
        self.left.setText(tag)

    def _pick(self, n, by_hand=False):
        self.current = n
        self.gallery.set_current(n)
        self._show_time()
        if by_hand:
            self.rotate.start()  # (a fresh wait)

    def _featured(self, banner):
        if not self.index:
            return None
        for item_id, rarity in banner["characters"]:
            if rarity == 5:
                return self.index.characters.get(item_id) or self.index.characters.get(str(item_id))
        for item_id, rarity in banner["weapons"]:
            if rarity == 5:
                return self.index.weapons.get(item_id) or self.index.weapons.get(int(item_id))
        return None

    def _open_featured(self):
        banner = self.banners[self.current] if self.banners else None
        featured = self._featured(banner) if banner else None
        if featured is not None:
            (self.open_character if banner["characters"] else self.open_weapon).emit(featured.id)

    def _show_time(self):
        if self.banners:
            banner = self.banners[self.current]
            end = datetime.fromtimestamp(banner["end"], timezone.utc)
            self.left.setText(f"{servers.countdown(end)} left")
            start = banner.get("start")
            self.left.setToolTip((f"{_day(datetime.fromtimestamp(start))} to " if start else "Until ")
                                 + _day(end.astimezone()))


def _same_phase(date_text, start):
    """A banner picture's date ('2026-11-04') is when the wish started (start: a timestamp), give or take the
    time zones; no date to go by counts as a match."""
    if not date_text or not start:
        return True
    try:
        picture = datetime.strptime(date_text, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    except ValueError:
        return True
    return abs(picture - datetime.fromtimestamp(start, timezone.utc)) <= timedelta(days=2)


# ---------- the top of the To Do List ----------
class TodoPanel(QWidget):
    """The goals at the top of the To Do List (Home's order): as many as fit the card, which they fill."""

    open_todo = Signal()

    def __init__(self):
        super().__init__()
        v = look.vbox(self, 0, 10)
        self.more = look.push_button("View all", "LkPillButton", self.open_todo, "Plan levels and talents, and see the materials")
        v.addLayout(_heading("To Do", self.more))
        self.card = DeepFrame()
        self.card.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Ignored)  # (it fills the room it's given)
        self.card.installEventFilter(self)
        self.rows = look.vbox(self.card, (14, 6, 14, 6), 0)
        v.addWidget(self.card, 1)
        self._tasks, self._weekday, self._shown, self._lines = [], 0, None, []

    def eventFilter(self, obj, event):
        if obj is self.card and event.type() == QEvent.Resize:
            self._render()
        return False

    def set_tasks(self, tasks, weekday, total=None):
        """tasks: [(task, info, goal text, detail)] in Home's order; total: how many are on the whole list."""
        self._tasks, self._weekday, self._shown = tasks, weekday, None
        self.more.setText(f"View all {total}" if total else "View all")
        self._render()

    def _render(self):
        room = self.card.height() - 12
        fits = max(1, (room + 1) // TODO_LEAST)
        tasks = self._tasks[:fits]
        key = [t[0]["id"] for t in tasks] + [self.card.width() >= TODO_WIDE]
        if key != self._shown:
            self._shown = key
            self._fill(tasks)
        for n, row in enumerate(self._lines):  # (a list that's shorter than the card leaves the rest of it empty)
            row.setFixedHeight(max(TODO_LEAST, (room + 1 + n) // fits if len(tasks) == fits else TODO_ROW) - 1)

    def _fill(self, tasks):
        clear_layout(self.rows)
        self._lines = []
        if not tasks:
            empty = label("Nothing planned. Add characters or weapons to the To Do List.")
            empty.setWordWrap(True)
            empty.setAlignment(Qt.AlignCenter)
            self.rows.addWidget(empty)
            return
        for n, (_task, info, goal, detail) in enumerate(tasks):
            if n:
                self.rows.addWidget(look.Rule())
            row = QWidget()
            self._lines.append(row)
            h = look.hbox(row, 0, 12)
            character = bool(getattr(info, "element", None))
            h.addWidget(Picture(info.icon, 44, whole=not character))
            text = look.vbox(spacing=1)
            text.addStretch()
            text.addWidget(Elided(info.name, "LkTitle"))
            text.addWidget(Elided(goal.replace("   ·   ", ", ")))
            text.addStretch()
            h.addLayout(text, 1)
            if any(self._weekday in d for d in ((detail or {}).get("days") or {}).values()):
                open_now = label("Domain open" if self.card.width() >= TODO_WIDE else "Open", "LkGood")
                open_now.setToolTip("A domain with its materials is open today")
                h.addWidget(open_now, 0, Qt.AlignVCenter)
            self.rows.addWidget(row)
        self.rows.addStretch()


# ---------- End Game timers ----------
class TimersPanel(QWidget):
    """What's running in each End Game mode: how far through it is and how long is left, soonest first."""

    open_mode = Signal(str)

    def __init__(self):
        super().__init__()
        self.rows = look.vbox(self, 0, 12)
        self._timers, self._short = [], False
        tick = QTimer(self, interval=30_000)
        tick.timeout.connect(self._render)
        tick.start()
        self._render()

    def set_short(self, short):
        """A slim row for each mode (the day it ends is in its tooltip)."""
        if short != self._short:
            self._short = short
            self.rows.setSpacing(8 if short else 12)
            self._render()

    def set_timers(self, timers):
        """[(mode key, mode name, what's live, ends at, started at)] (aware datetimes, or None)."""
        self._timers = timers
        self._render()

    def _render(self):
        clear_layout(self.rows)
        if not self._timers:
            self.rows.addWidget(label("Loading…"))
            return
        now = datetime.now(timezone.utc)
        never = datetime.max.replace(tzinfo=timezone.utc)
        for key, mode, title, end, start in sorted(self._timers, key=lambda t: t[3] or never):
            soon = end is not None and end - now <= timedelta(days=ENDING_SOON_DAYS)
            row = DeepButton()
            row.setCursor(Qt.PointingHandCursor)
            ends = f"Ends {_day(end.astimezone())}" if end else "Not running"
            row.setToolTip(f"{mode}: {ends[0].lower() + ends[1:]}\nOpen it on the End Game page")
            left = label(f"{servers.countdown(end)} left" if end else "", "LkFigure")
            left.setProperty("urgent", "true" if soon else "false")
            v = QVBoxLayout(row)
            v.setContentsMargins(*((12, 8, 12, 9) if self._short else (14, 12, 14, 10)))
            v.setSpacing(6 if self._short else 8)
            top = look.hbox(spacing=10 if self._short else 12)
            top.addWidget(Picture(MODE_ICONS.get(key), 38 if self._short else 44))
            names = look.vbox(spacing=1)
            names.addStretch()
            names.addWidget(Elided(mode, "LkTitle"))
            if self._short:  # (the time left goes beside what's live)
                under = look.hbox(spacing=6)
                under.addWidget(Elided(title), 1)
                left.setStyleSheet("font-size: 13px;")
                under.addWidget(left)
                names.addLayout(under)
            else:
                names.addWidget(Elided(title))
            names.addStretch()
            top.addLayout(names, 1)
            v.addLayout(top)
            share = (end - now) / (end - start) if end and start and end > start else 0  # (what's left: it empties to the left)
            v.addWidget(Meter(share, look.URGENT if soon else look.QUIET))
            if not self._short:
                bottom = QHBoxLayout()
                bottom.addWidget(label(ends))
                bottom.addStretch()
                bottom.addWidget(left)
                v.addLayout(bottom)
            for w in row.findChildren(QWidget):
                w.setAttribute(Qt.WA_TransparentForMouseEvents)
            row.setFixedHeight(70 if self._short else 118)
            row.clicked.connect(lambda _=False, k=key: self.open_mode.emit(k))
            self.rows.addWidget(row)


# ---------- the page ----------
class SideGround(Ground, QFrame):
    """The right side, which its cards lie on."""

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.fillRect(event.rect(), QColor(look.PANEL))
        self.draw_shadows(p, event.rect())
        p.end()


class HomePage(look.Page):
    message = Signal(str)
    open_log = Signal(str)
    open_character = Signal(str)  # its page on Characters
    open_weapon = Signal(int)
    add_requested = Signal(str)  # log a character of this element (on the DPS Log)
    open_todo = Signal()
    open_endgame = Signal(str)  # mode
    server_picked = Signal(str)
    mode_picked = Signal(str)  # which mode's DPS to show, here and on the DPS Log

    def __init__(self, store, server):
        super().__init__()
        self.store = store
        self.index = None
        self.server = server

        self.showcase = Showcase()
        self.showcase.open_log.connect(self.open_log)
        self.showcase.add_requested.connect(self.add_requested)
        self.banners = BannerPanel()
        self.banners.open_character.connect(self.open_character)
        self.banners.open_weapon.connect(self.open_weapon)
        self.todo = TodoPanel()
        self.todo.open_todo.connect(self.open_todo)
        self.supports = SupportsChart()
        self.supports.open_character.connect(self.open_character)
        self.timers = TimersPanel()
        self.timers.open_mode.connect(self.open_endgame)

        self.mode_box = Combo()
        for key, name in MODE_NAMES.items():
            self.mode_box.addItem(f"DPS mode: {name}", key)
        self.mode_box.setToolTip("Which runs the DPS here and on the DPS Log comes from")
        self.mode_box.activated.connect(lambda n: self.mode_picked.emit(self.mode_box.itemData(n)))
        self.server_box = Combo()
        for name, _offset in servers.SERVERS:
            self.server_box.addItem(f"Server: {name}", name)
        self.server_box.setToolTip("The timers and domains follow this server's resets")
        self.server_box.activated.connect(lambda n: self.server_picked.emit(self.server_box.itemData(n)))
        self.set_server(server)

        main = PageGround()
        left = self._left = QVBoxLayout(main)
        left.setContentsMargins(24, 6, 24, 22)
        left.setSpacing(0)
        left.addLayout(_heading("Top DPS by element", self.mode_box))
        left.addSpacing(10)
        left.addWidget(self.showcase, 10)
        left.addSpacing(16)
        under = self._under = QHBoxLayout()
        under.setSpacing(24)
        under.addWidget(self.banners, 1)
        under.addWidget(self.todo, 1)
        left.addLayout(under, 6)

        self.side = SideGround()
        right = self._right = QVBoxLayout(self.side)
        right.setContentsMargins(24, 6, 24, 22)
        right.setSpacing(0)
        right.addWidget(self.server_box)
        right.addSpacing(13)
        used = DeepFrame()
        u = look.vbox(used, (0, 12, 0, 10), 0)  # (the bars get all of its width: names have little enough)
        used_title = label("Most used supports", "LkCardTitle")
        u.addWidget(used_title)
        self.supports_note = label("", "LkBody")
        self.supports_note.setToolTip("A team with the same members and gear counts once")
        u.addWidget(self.supports_note)
        for words in (used_title, self.supports_note):
            words.setContentsMargins(14, 0, 14, 0)
        u.addSpacing(8)
        used.setMaximumHeight(370)
        u.addWidget(self.supports, 1)
        right.addWidget(used, 1)
        right.addSpacing(14)
        right.addLayout(_heading("End game timers"))
        right.addSpacing(12)
        right.addWidget(self.timers)
        right.addStretch()

        content = QWidget()
        page = look.hbox(content, 0, 0)
        page.addWidget(main, 1)
        page.addWidget(self.side)
        scroll = look.scroll_area(content, bar=False)  # (a short window scrolls with the wheel)
        layout = look.vbox(self, 0)
        layout.addWidget(scroll)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.side.setFixedWidth(SIDE_NARROW if self.width() < NARROW else SIDE_WIDTH)
        short = self.height() < SHORT
        self.timers.set_short(short)
        for column in (self._left, self._right):
            column.setContentsMargins(24, 6, 24, 14 if short else 22)
        self._left.setStretchFactor(self._under, 5 if short else 6)

    def set_index(self, index):
        first = self.index is None
        self.index = index
        if first:
            self.banners.load(index)
        else:
            self.banners.index = index
        self.refresh()

    def _facts(self, record, run):
        """What the banner says about a character: their gear, and their highest run's team, name, date and notes."""
        weapon, sets = gamedata.gear(self.index, record)
        run = run or {}
        mates = []
        for member in (run.get("team") or [])[1:]:
            info = gamedata.find_character(self.index, member.get("char_id"))
            if info:
                theirs, their_sets = gamedata.gear(self.index, member)
                mates.append((info, member, ([theirs] if theirs else []) + their_sets))
        try:
            logged = datetime.strptime((run.get("run_date") or "")[:10], "%Y-%m-%d")
        except ValueError:
            logged = None
        return {"weapon": weapon, "refinement": record.get("refinement") or 1, "sets": sets, "mates": mates,
                "team": (run.get("team_name") or "").strip(), "logged": f"{_day(logged)}, {logged.year}" if logged else "",
                "notes": run.get("notes") or ""}

    def refresh(self):
        """Re-read the logged characters and runs (after the log changes)."""
        if not self.index:
            return
        mode = self.store.get_setting("home_dps_mode", "abyss")
        self.mode_box.setCurrentIndex(max(0, self.mode_box.findData(mode)))
        records = self.store.characters()
        dps_of = self.store.best_of_everyone(mode)
        ranking = sorted((cid for cid in dps_of if dps_of[cid]), key=lambda cid: -dps_of[cid])
        slides = []
        for element in ELEMENT_ORDER:
            mine = [r for r in records if r["element"] == element]
            best = max(mine, key=lambda r: dps_of[r["char_id"]], default=None)
            slide = {"element": element, "mode": MODE_NAMES.get(mode, mode), "record": best, "dps": 0, "rank": 0,
                     "ranked": len(ranking)}
            if best is not None:
                char_id, dps = best["char_id"], dps_of[best["char_id"]]
                run_id = self.store.best_run_id(char_id, mode)
                run = self.store.run(run_id) if run_id else None
                slide.update(self._facts(best, run), info=gamedata.find_character(self.index, char_id), dps=dps,
                             rank=ranking.index(char_id) + 1 if char_id in ranking else 0)
            else:
                pool = [c for c in self.index.characters.values()
                        if c.element == element and not c.name.startswith(("Aether", "Lumine"))]
                slide["info"] = random.choice(pool) if pool else None
            slides.append(slide)
        self.showcase.set_slides(slides)
        counts, total = support_counts(self.store.all_runs())
        self.supports.set_counts(counts, total, lambda char_id: gamedata.find_character(self.index, char_id))
        self.supports_note.setText(f"Share of your {total} logged teams" if total else "From the runs you log")

    def set_tasks(self, tasks, weekday, total=None):
        self.todo.set_tasks(tasks, weekday, total)

    def set_timers(self, timers):
        self.timers.set_timers(timers)

    def set_server(self, server):
        self.server = server
        self.server_box.setCurrentIndex(max(0, self.server_box.findData(server)))
