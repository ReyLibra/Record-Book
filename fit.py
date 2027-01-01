"""My build's boxes. What's in them is drawn for a certain width; it grows a little with the box (numbers stay about as large
as a heading) and the box's height follows, so little of them is empty however wide the window is."""

import re

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFontMetricsF
from PySide6.QtWidgets import QSizePolicy, QWidget

import gamedata
import look
from depth import KeyPicture, draw_lit, draw_pressed


def painter(widget):
    p = look.painter(widget)
    return p


def write(p, x, y, room, words, px, color, bold=False, least=10):
    """Words on a line of their own height at y, smaller if they need to be."""
    while px > least and QFontMetricsF(look.font(round(px), bold)).horizontalAdvance(words) > room:
        px -= 1
    f = look.font(max(1, round(px)), bold)
    m = QFontMetricsF(f)
    p.setFont(f)
    p.setPen(QColor(color))
    p.drawText(QRectF(x, y, room, m.height()), Qt.AlignVCenter | Qt.AlignLeft | Qt.TextDontClip, m.elidedText(words, Qt.ElideRight, room))


class Fit(QWidget):
    WIDE, HIGH, MOST = 112, 84, 2.0  # what it's drawn for, and how much larger it can be

    def __init__(self, element, lit=False):
        super().__init__()
        self.element, self.lit, self.k = element, lit, 1.0
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setFixedHeight(self.HIGH)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.k = max(0.8, min(self.MOST, self.width() / self.WIDE))
        high = round(self.HIGH * self.k)
        if high != self.height():
            self.setFixedHeight(high)
        self.placed()

    def placed(self):
        pass

    def back(self, p):
        area = QRectF(self.rect())
        if self.lit:
            draw_lit(p, area, 12, look.colour(self.element))
        else:
            draw_pressed(p, area, 12, look.panel(self.element))


class FitLevel(Fit):
    """A talent's level or the constellation, out of the most it can be, beside its symbol."""

    WIDE, HIGH, MOST = 116, 56, 1.35

    def __init__(self, title, value, most, icon, element, circle=False, raised=False):
        """raised: the constellation adds to it (it's in the highlight colour)."""
        super().__init__(element)
        self.title, self.value, self.most, self.raised = title, value, most, raised
        self.key = KeyPicture(icon, element, self.HIGH - 14, circle=circle) if icon else None
        if self.key:
            self.key.setParent(self)
            self.key.move(7, 7)
        self.setAccessibleName(f"{title}: {value} of {most}")
        self.setToolTip("Raised by a constellation" if raised else "")

    def placed(self):
        if self.key:
            self.key.setFixedSize(self.height() - 14, self.height() - 14)

    def paintEvent(self, _event):
        p, k = painter(self), self.k
        self.back(p)
        left = self.height() + 2
        room = self.width() - left - 4
        big = look.font(20 if k < 1.05 else 22 if k < 1.35 else 24, True)
        small = 13 if k < 1.05 else 14 if k < 1.35 else 15
        m, s = QFontMetricsF(big), QFontMetricsF(look.font(small))
        y = (self.height() - s.height() - m.height() + 3) / 2
        fits = QFontMetricsF(look.font(11)).horizontalAdvance(self.title) <= room
        write(p, left, y, room, self.title if fits else "Const.", small, look.SOFT)
        y += s.height() - 3
        look.write(p, big, look.HIGHLIGHT if self.raised else look.TEXT,
                   QRectF(left, y, room, m.height()), Qt.AlignVCenter | Qt.AlignLeft | Qt.TextDontClip, self.value)
        after = m.horizontalAdvance(self.value) + 5
        write(p, left + after, y + m.ascent() - s.ascent(), room - after, f"of {self.most}" if self.width() >= 140 else f"/ {self.most}",
              small, look.SOFT)
        p.end()


class FitStat(Fit):
    """A stat's name and its value: at the two ends of one line, or one over the other when it's given a tall place."""

    WIDE, HIGH, MOST = 150, 45, 1.14

    def __init__(self, name, value, element, lit=False):
        super().__init__(element, lit)
        self.name, self.words, self.held = name, value, None
        self.setAccessibleName(f"{name}: {value}")

    def set_full(self, value):
        self.words = value
        self.setAccessibleName(f"{self.name}: {value}")
        self.update()

    def hold(self, wide, high):
        """A size given to it, rather than its own."""
        self.held = high
        self.setFixedSize(round(wide), round(high))
        self.k = 1.0
        self.update()

    def resizeEvent(self, event):
        if self.held is None:
            super().resizeEvent(event)

    def paintEvent(self, _event):
        p, k = painter(self), self.k
        self.back(p)
        ink = "#151517" if self.lit else look.TEXT
        f = look.font(round(20 * k), True)
        m = QFontMetricsF(f)
        small = 13.5 * k
        h = QFontMetricsF(look.font(round(small))).height()
        if self.height() >= 52:
            y = (self.height() - h - m.height() + 2) / 2
            write(p, 12, y, self.width() - 16, self.name, small, ink if self.lit else look.SOFT)
            p.setFont(f)
            p.setPen(QColor(ink))
            p.drawText(QRectF(12, y + h - 2, self.width() - 14, m.height()), Qt.AlignVCenter | Qt.AlignLeft | Qt.TextDontClip, self.words)
        else:
            wide = m.horizontalAdvance(self.words)
            p.setFont(f)
            p.setPen(QColor(ink))
            p.drawText(QRectF(self.width() - wide - 12 * k, 0, wide + 2, self.height()), Qt.AlignVCenter | Qt.AlignLeft | Qt.TextDontClip, self.words)
            write(p, 12 * k, (self.height() - h) / 2, self.width() - wide - 30 * k, self.name, small, ink if self.lit else look.SOFT)
        p.end()


class FitMate(Fit):
    """One of a team: portrait, name and levels, and their weapon and artifact set at the end."""

    HIGH, MOST = 62, 1.2

    def __init__(self, info, levels, gear, element):
        """levels: as rich text; gear: (picture, what it is) of their weapon and artifacts."""
        super().__init__(element)
        self.info, self.gear, self.pictures = info, [g for g in gear if g[0]], {}
        self.levels = look.label()
        self.levels.setText(levels)
        self.levels.setParent(self)
        self.levels.setAttribute(Qt.WA_TransparentForMouseEvents)
        plain = re.sub(r"<[^>]+>", "", levels)
        self.setAccessibleName(f"{info.name}, {plain}")
        self.setToolTip("\n".join([f"{info.name}  {plain}"] + [what for _, what in self.gear]))
        for url in {info.icon, *(url for url, _ in self.gear)}:
            gamedata.load_pixmap(url, lambda pm, url=url: self._loaded(url, pm))

    def _loaded(self, url, pm):
        self.pictures[url] = pm
        self.update()

    def resizeEvent(self, event):
        self.across = self.width() >= 270  # (narrow: the weapon is over the artifacts)
        self.WIDE = 250 if self.across else 196
        super().resizeEvent(event)

    def placed(self):
        k = self.k
        self.levels.setStyleSheet(f"font-size: {round(13 * min(k, 1.1))}px")
        self.levels.adjustSize()
        self.levels.move(round(67 * k), round(31 * k))

    def _picture(self, p, url, x, y, size, whole=False):
        pm = self.pictures.get(url)
        if pm is not None:
            tile = look.tile_pixmap(pm, size, size * 0.17, look.INSET if whole else None, self.devicePixelRatioF(), whole=whole)
            look.put(p, QRectF(x, y, size, size), tile)

    def paintEvent(self, _event):
        p, k = painter(self), self.k
        self.back(p)
        self._picture(p, self.info.icon, round(5 * k), round(5 * k), round(52 * k))
        size = round((32 if self.across else 25) * k)
        taken = (2 * size + 4 * k if self.across else size) + 12 * k
        write(p, 67 * k, 9 * k, self.width() - 67 * k - taken, self.info.name, 16 * min(k, 1.12), look.TEXT, True)
        for n, (url, _what) in enumerate(self.gear[:2]):
            if self.across:
                self._picture(p, url, round(self.width() - 6 * k - (2 - n) * size - (1 - n) * 4 * k), round(15 * k), size, True)
            else:
                self._picture(p, url, round(self.width() - 6 * k - size), round(5 * k + n * (size + 2 * k)), size, True)
        p.end()


class FitWeapon(Fit):
    """The weapon: its picture as tall as the card, its name, and its stats."""

    WIDE, HIGH, MOST = 484, 56, 1.2  # (as tall as the level boxes beside it)

    def __init__(self, weapon, under, element):
        super().__init__(element)
        self.weapon, self.under, self.stats, self.pm, self.free, self.face = weapon, under, [], None, 100, 84
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setMinimumHeight(self.HIGH)
        self.setMaximumHeight(16777215)
        self.setAccessibleName(f"{weapon.name}, {under}")
        gamedata.load_pixmap(weapon.icon, self._loaded)

    def _loaded(self, pm):
        self.pm = pm
        self.update()

    def show_stats(self, stats):
        for tile in self.stats:
            tile.deleteLater()
        self.stats = [FitStat(name, value, self.element) for name, value in stats]
        for tile in self.stats:
            tile.setParent(self)
            tile.show()
        self.placed()

    def resizeEvent(self, event):
        QWidget.resizeEvent(self, event)
        self.k = max(0.8, min(self.MOST, self.width() / self.WIDE))
        self.placed()
        self.update()

    def placed(self):
        k, high = self.k, self.height()
        self.stacked = high > self.width() * 0.42  # (a narrow, tall card: the stats go under)
        if self.stacked:
            stat = min(48.0, high * 0.24)
            each = (self.width() - 8) / max(1, len(self.stats))
            for n, tile in enumerate(self.stats):
                tile.hold(each, stat)
                tile.move(round(n * (each + 8)), round(high - stat))
            self.face = min(high - stat - 10, self.width() * 0.5)
            self.free = self.width() - self.face - 12
            return
        self.face = high
        left, wide = high + 14 * k, 0
        if self.stats:
            # (at the end, beside its name)
            name = QFontMetricsF(look.font(20, True)).horizontalAdvance(self.weapon.name)
            count = len(self.stats)
            each = max(96, min(124, (self.width() - left - min(name, self.width() * 0.4) - 20) / count - 8))
            wide = count * each + (count - 1) * 8
            for n, tile in enumerate(self.stats):
                tile.hold(each, high)
                tile.move(round(self.width() - wide + n * (each + 8)), 0)
        self.free = self.width() - left - wide - 12 * k

    def paintEvent(self, _event):
        p, k, high, free = painter(self), self.k, self.face, self.free
        if self.pm is not None:
            tile = look.tile_pixmap(self.pm, high, 12, look.RARITY.get(self.weapon.rarity), self.devicePixelRatioF(), whole=True)
            look.put(p, QRectF(0, 0, high, high), tile)
        left, px, lines = high + (12 if self.stacked else 14 * k), 20 if k < 1.15 else 22, []
        while px >= 12:  # (its name as large as it fits on two lines)
            m = QFontMetricsF(look.font(px, True))
            lines, line = [], ""
            for word in self.weapon.name.split():
                if line and m.horizontalAdvance(f"{line} {word}") > free:
                    lines.append(line)
                    line = word
                else:
                    line = f"{line} {word}".strip()
            lines.append(line)
            if (len(lines) <= 2 and max(m.horizontalAdvance(part) for part in lines) <= free
                    and m.height() * len(lines) + QFontMetricsF(look.font(13)).height() <= high + 2):
                break
            px -= 1
        small = 13
        h, sh = QFontMetricsF(look.font(max(px, 12), True)).height(), QFontMetricsF(look.font(round(small))).height()
        y = (high - h * len(lines) - sh) / 2
        for part in lines:
            write(p, left, y, free + 4, part, max(px, 12), look.TEXT, True)
            y += h
        write(p, left, y, free, self.under, small, look.SOFT)
        p.end()


class FitSet(QWidget):
    """An artifact set: its picture and name on the left, what it does on the right. The text follows the width."""

    def __init__(self, found, prose, pieces=4):
        super().__init__()
        self.found, self.k, self.picture = found, 0, None
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        row = look.hbox(self, 0, 20)
        self.who = QWidget()
        self.head = look.hbox(self.who, 0, 14)
        words = look.vbox(spacing=1)
        words.addStretch()
        self.kind, self.title, self.under = look.label("Artifacts"), look.label(found.name, "LkHeading"), look.label(f"{pieces}-piece set")
        self.title.setWordWrap(True)
        for part in (self.kind, self.title, self.under):
            words.addWidget(part)
        words.addStretch()
        self.head.addLayout(words, 1)
        row.addWidget(self.who, 0, Qt.AlignVCenter)
        does = look.vbox(spacing=8)
        does.addStretch()
        self.does = [prose(f"<span style='color:{look.HIGHLIGHT}'><b>{n}-piece</b></span>&nbsp;&nbsp; {gamedata.rich_html(bonus)}")
                     for n, bonus in zip((2, 4), found.bonuses) if n <= pieces]
        for text in self.does:
            does.addWidget(text)
        does.addStretch()
        row.addLayout(does, 1)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        k = round(max(0.9, min(1.1, self.width() / 1030)), 1)
        self.who.setFixedWidth(round(min(380, self.width() * (0.45 if self.width() < 560 else 0.36 if k < 0.95 else 0.29))))
        if k == self.k:
            return
        self.k = k
        if self.picture:
            self.picture.deleteLater()
        self.picture = look.Picture(self.found.icon, round(88 * k), 12, look.RARITY.get(self.found.rarity), whole=True)
        self.head.insertWidget(0, self.picture, 0, Qt.AlignVCenter)
        for part, size in [(self.kind, 13), (self.title, 19), (self.under, 13)] + [(text, 15) for text in self.does]:
            part.setStyleSheet(f"font-size: {max(12, round(size * k))}px")
