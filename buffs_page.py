"""Buffs page: who gives the team each kind of damage buff or RES/DEF shred, and how much of it, from one constellation to
another, as picked for 5-stars and for 4-stars (buffs_data.py, buff_combined.py). The one picked has every line it comes from in the side panel."""

import html
import math
import re
import time

from PySide6.QtCore import QEvent, QPointF, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFontMetrics, QFontMetricsF, QImage, QPainter, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import (QAbstractButton, QFrame, QLabel, QLineEdit, QScrollArea, QSizePolicy, QStackedWidget, QToolTip,
                               QWidget)

import buff_combined
import buff_totals
import gamedata
import look
from buffs_data import ELEMENT_TAGS, FLAGS, LEGEND, LEGEND_TIP, TYPES, WHO, source_kind
from depth import GOLD, DeepFrame, PageGround, RaisedBar, clear, draw_lit, draw_pressed, draw_raised, eased, gradient, namecard_url
from dps_log_page import SidePanel
from look import Combo, Elided, FileTabs, Panel, SnugTabs, label, painter, push_button, rounded
from search import matches
from widgets import ACCENT, glossary_tooltips, scrolling

# settings: what buff_scan read from each character's kit, and which scanner version read it
AUTO_KEY = "auto_buffs"  # {char_id: {"name": str, "entries": [[...]], "terms": {term: [explanation, source]}}}
KNOWN_KEY = "buff_known_chars"  # (older saves) [char_id]: characters whose kits had been read
SCAN_KEY = "buff_scan_version"  # (older saves) the buff_scan.VERSION all of those came from
RANGE_KEY = "buff_constellations"  # {"5": [first, last], "4": …}: the constellations the list compares
VERSIONS_KEY = "buff_scan_versions"  # {char_id: buff_scan.VERSION their saved reading came from}

TAG_LEAST, PILL = 46, 24  # how wide a source's or a target's tag is at least, and how high
CARD_LEAST, CARD_MOST, CARD_GAP = 82, 108, 8  # how high a card is: the same under every tab, so that whole rows fill the page
CARD_WORDS = 14  # the size of the amounts on them
CARD_WIDE, CARD_NARROW = 400, 290  # three to a row where they'd be this wide, two where they'd be that
NAMECARD_OPACITY = 0.3
STRIP_WIDE = round(CARD_MOST * 4.5)  # a namecard's picture, as large as any card shows it
PANEL_WIDE, PANEL, PANEL_NARROW = 430, 350, 300  # the side panel, by the page's width
SORTS = [("Largest at end", "last"), ("Largest at start", "first"), ("Element", "element"), ("Name A–Z", "name"), ("Rarity", "rarity")]

_TALENT_NAMES = {"N": "Normal Attack", "E": "Elemental Skill", "Q": "Elemental Burst"}


def _source_tip(source):
    kind = source_kind(source)
    if kind == "constellation":
        return f"Constellation {source[1:]}"
    if kind == "special":
        return "Passive talent" if source == "Passive" else f"{source} passive"
    if re.fullmatch(r"A\d", source):
        return f"Ascension passive ({source})"
    parts = []
    for piece in source.split("+"):
        m = re.fullmatch(r"([NEQ])(?:\((\d+)\))?", piece)
        if m:
            parts.append(_TALENT_NAMES[m[1]] + (f" at talent level {m[2]}" if m[2] else ""))
    return " + ".join(parts) or source


# ----- coloring the buff text: numbers bright, element names in their colors -----
_ELEMENT_WORDS = {"Pyro": "PYRO", "Hydro": "HYDRO", "Electro": "ELECTRO", "Cryo": "CRYO",
                  "Anemo": "ANEMO", "Geo": "GEO", "Dendro": "DENDRO"}
_PATTERN = re.compile(
    # numbers, but not the digits of labels like C1, A4 or Q(13)
    r"(?P<num>(?<![A-Za-z\d])(?<![QE]\()\d[\d.,]*(?:/\d[\d.,]*)*%?(?:K\b)?)|(?P<el>\b(?:" + "|".join(_ELEMENT_WORDS) + r")\b)"
    r"|(?P<shred>\b(?:Res|Def) Shred\b)"
)


def buff_html(text, terms=None):
    """The buff text as HTML: numbers bright, element names in color, and kit terms ({term: glossary
    key}, plus the game mechanics Record Book explains) as links that explain themselves on hover."""
    terms = dict(terms or {})
    for term, key in gamedata._MECHANIC_KEYS.items():
        terms.setdefault(term, key)
    pattern = _PATTERN
    if terms:
        names = "|".join(re.escape(t) for t in sorted(terms, key=len, reverse=True))
        pattern = re.compile(rf"(?P<term>(?<![\w-])(?:{names})(?![\w-]))|" + _PATTERN.pattern)
    out, pos = [], 0
    for m in pattern.finditer(text):
        out.append(html.escape(text[pos:m.start()]))
        word = html.escape(m.group())
        if m.groupdict().get("term"):
            out.append(f"<a href='term:{terms[m['term']]}' style='color:{gamedata.LINK_COLOR}; "
                       f"text-decoration:underline'>{word}</a>")
        elif m["num"]:
            out.append(f"<b style='color:#ffffff'>{word}</b>")
        elif m["el"]:
            out.append(f"<span style='color:{gamedata.ELEMENT_COLORS[_ELEMENT_WORDS[m['el']]]}'>{word}</span>")
        else:
            out.append(f"<b style='color:{ACCENT}'>{word}</b>")
        pos = m.end()
    out.append(html.escape(text[pos:]))
    return "".join(out).replace("\n", "<br>")


class _Buff:
    """One line of the list, with its tags split into types and elements."""

    def __init__(self, source, tags, who, text, condition="", flag=""):
        self.source = source
        self.text = text
        self.tags = tags
        self.who = who
        self.condition = condition
        self.flag = flag if flag in FLAGS else ""
        assert who in WHO, f"unknown target {who!r} in {text!r}"
        words = tags.split()
        self.types = {w for w in words if w in TYPES}
        self.constellation = source_kind(source) == "constellation"
        unknown = set(words) - set(TYPES) - set(ELEMENT_TAGS) - {"any"}
        assert not unknown, f"unknown buff tags {unknown} in {text!r}"


def source_order(source):
    """Where a source sits in the kit: Skill, Burst, passives, then constellations."""
    if source.startswith("N"):
        return (0, 0)
    if source.startswith("E"):
        return (1, 0)
    if source.startswith("Q"):
        return (2, 0)
    if re.fullmatch(r"A\d", source):
        return (3, int(source[1]))
    if m := re.fullmatch(r"C(\d)", source):
        return (5, int(m[1]))
    return (4, 0)  # Lunar / Stellar / Hexerei / other passives


_NUMBER_FIRST = re.compile(r"([+-]\d[\d.,]*(?:%|s\b)?)\s+(.*)")
_STUCK = re.compile(r"(?<=[a-z.)])(?=[A-Z][a-z])|(?<=[a-z]{3})(?=\d)")  # words with no space between ("DustWhen a", "opponent1 stack")


class Amounts(QWidget):
    """What a buff gives, a row for each amount: the number on the left, and beside it what it's of."""

    GAP, HIGH, BETWEEN = 10, 24, 3  # after the numbers; a row with one line; between two rows

    def __init__(self, amount):
        super().__init__()
        self.rows = []  # [(the number or "", the words)]
        # (a sentence with numbers in it stays one: "Q's form bonuses: +120% (Cleaner), +100% (Royal Guard)")
        for part in _parts([amount]) if _NUMBER_FIRST.match(amount) else [amount]:
            options = re.split(r" or (?=\+)", part)
            for n, option in enumerate(options):
                found = _NUMBER_FIRST.fullmatch(option)
                number, words = found.groups() if found else ("", option)
                self.rows.append((number, words + (" or" if n < len(options) - 1 else "")))
        self._number, self._words = look.font(16, bold=True), look.font(13, bold=True)
        widest = max(QFontMetrics(self._number).horizontalAdvance(number) for number, _words in self.rows)
        self._left = widest + self.GAP if widest else 0
        self._places = []
        self.setAccessibleName(amount)

    def height_for(self, width):
        """The height the rows need at a width (this becomes the height it has)."""
        number, words = QFontMetrics(self._number), QFontMetrics(self._words)
        # the first line of the words stands on the same line as the number
        drop = (self.HIGH + number.ascent() - number.descent()) // 2 - words.ascent()
        self._places, y = [], 0
        for value, text in self.rows:
            left = self._left if value else 0
            high = words.boundingRect(QRect(0, 0, width - left, 2000), int(Qt.TextWordWrap), text).height()
            self._places.append((value, text, y, QRectF(left, y + drop, width - left, high + 2)))
            y += max(self.HIGH, drop + high + 3) + self.BETWEEN
        y -= self.BETWEEN
        if self.maximumHeight() != y:
            self.setFixedHeight(y)
        self.update()
        return y

    def paintEvent(self, _event):
        p = painter(self)
        for value, text, y, area in self._places:
            p.setPen(QColor(look.TEXT))
            if value:
                p.setFont(self._number)
                p.drawText(QRectF(0, y, self._left, self.HIGH), Qt.AlignVCenter | Qt.AlignLeft, value)
                p.setPen(QColor(look.mix(look.TEXT, look.SOFT, 0.35)))
            p.setFont(self._words)
            p.drawText(area, int(Qt.TextWordWrap | Qt.AlignLeft | Qt.AlignTop), text)
        p.end()


class BuffLine(QWidget):
    """One buff: a line with where it's from (E, A1, C2…) and who gets it, what it gives, and its text underneath. Placed by hand:
    word-wrapped labels don't tell layouts their heights."""

    SPACE = 5  # between those

    def __init__(self, buff, amount, terms=None):
        """amount: what it gives, in a few words. terms: {kit term: glossary key} to explain on hover."""
        super().__init__()
        self.buff = buff
        self.chip = self._tag(buff.source, _source_tip(buff.source), "BuffChip", "kind", source_kind(buff.source))
        words, tip = WHO[buff.who]
        self.who = self._tag(words, tip, "BuffWho", "who", buff.who)
        self.amounts = Amounts(amount)
        self.amounts.setParent(self)
        self.text = QLabel(f"<p style='margin:0; line-height:128%'>{buff_html(_STUCK.sub(' ', buff.text), terms)}</p>", self)
        self.text.setTextFormat(Qt.RichText)
        self.text.setWordWrap(True)
        self.text.setAlignment(Qt.AlignLeft | Qt.AlignTop)
        self.text.setObjectName("BuffText")
        glossary_tooltips(self.text)  # underlined kit terms explain themselves on hover
        self.meta = None
        # under the text: what else it takes
        meta = ([buff.condition if buff.condition.startswith("Depends") else f"Needs {buff.condition}"] if buff.condition else []) + ([FLAGS[buff.flag][0]] if buff.flag else [])
        if meta:
            self.meta = QLabel(", ".join(meta), self)
            self.meta.setTextFormat(Qt.PlainText)
            self.meta.setWordWrap(True)
            self.meta.setObjectName("BuffMeta")

    def _tag(self, words, tip, name, key, value):
        """A small tag (its colour, by key and value, is from look.style())."""
        tag = QLabel(words, self)
        tag.setAlignment(Qt.AlignCenter)
        tag.setToolTip(tip)
        tag.setObjectName(name)
        tag.setProperty(key, value)
        tag.setFixedSize(max(TAG_LEAST, QFontMetrics(look.font(12, bold=True)).horizontalAdvance(words) + 26), PILL)
        return tag

    def height_for(self, width):
        """Puts everything in its place at a width; returns the height it all needs."""
        self.who.move(width - self.who.width(), 0)
        y = PILL + self.SPACE
        high = self.amounts.height_for(width)
        self.amounts.setGeometry(0, y, width, high)
        y += high + self.SPACE
        for part in (self.text, self.meta):
            if part is not None:
                part.ensurePolished()
                high = part.heightForWidth(width)
                part.setGeometry(0, y, width, high)
                y += high + self.SPACE
        return y - self.SPACE


class BuffRow(QWidget):
    """Every buff a source gives, one under the other."""

    EDGE, BETWEEN = 5, 16  # over the first and under the last; between two

    def __init__(self, source, lines, terms=None):
        """lines: [(buff, what it gives)]"""
        super().__init__()
        self.source = source
        self.lines = [BuffLine(b, amount, terms) for b, amount in lines]
        for line in self.lines:
            line.setParent(self)

    def height_for(self, width):
        """Puts the buffs in their places at a width; returns the height they need."""
        y = self.EDGE
        for line in self.lines:
            high = line.height_for(width)
            line.setGeometry(0, y, width, high)
            y += high + self.BETWEEN
        return y - self.BETWEEN + self.EDGE


# ---------- who gives what ----------
class Giver:
    """A character who gives the team something: the lines of their kit that do, and what those come to."""

    def __init__(self, info, buffs, terms):
        self.info, self.terms = info, terms
        beside = {}
        for b in buffs:
            beside.setdefault(b.source, []).append(b)
        self.lines = [(b, buff_totals.headline(b, info.name, beside[b.source]) or _kinds(b))
                      for b in sorted(buffs, key=lambda b: source_order(b.source))]
        self._combined = {}  # (which lines pass the filters, the constellations) -> {kind: Combined}
        self.shown = {}  # the ones for the filters now
        self.count = 0  # how many lines pass them
        self.first, self.last = 0, 6
        self.apply(lambda _buff: True)

    def apply(self, test, ranges=None):
        """ranges: {rarity: (first constellation, last)}"""
        if ranges:
            self.first, self.last = ranges[rarity_of(self.info)]
        passing = tuple(test(b) for b, _amount in self.lines)
        key = passing, self.first, self.last
        if key not in self._combined:
            self._combined[key] = buff_combined.combine([x for x, ok in zip(self.lines, passing) if ok], self.info.name, self.first, self.last)
        self.shown = self._combined[key]
        self.count = sum(ok and self.reaches(b) for (b, _amount), ok in zip(self.lines, passing))

    def reaches(self, buff):
        """Whether they have the buff by the last constellation."""
        return buff_combined.level(buff.source) <= self.last

    def totals(self, combined):
        """[(tag, amounts, its colour's kind)]: at the first constellation, and at the last if that's another one."""
        ends = [(self.first, combined.first)] + ([(self.last, combined.last)] if self.last != self.first else [])
        return [(f"C{n}", words, "constellation" if n else "talent") for n, words in ends]


def rarity_of(info):
    return 4 if info.rarity == 4 else 5


def _kinds(buff):
    """The kinds of buff it is, for a line with no amount in its text."""
    return ", ".join(text for key, (text, _tip) in TYPES.items() if key in buff.types)


# ---------- drawing ----------
def _pill(p, x, y, words, kind, pixels=11, pad=7, high=18):
    """A small tag (kind: as look.tag has them); returns how wide it is."""
    fill, ink = look.tag(kind)
    f = look.font(pixels, bold=True)
    wide = QFontMetricsF(f).horizontalAdvance(words) + 2 * pad
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(fill))
    look.box(p, QRectF(x, y, wide, high), high / 2)
    look.write(p, f, ink, QRectF(x, y, wide, high), Qt.AlignCenter, words)
    return wide


def _line(p, x, y, room, high, words, bold, color, sizes=(15, 14, 13, 12)):
    """Words on one line, in the largest of the sizes they fit in, cut short if there's none; returns whether they're all there."""
    for pixels in sizes:
        f = look.font(pixels, bold=bold)
        m = QFontMetricsF(f)
        if m.horizontalAdvance(words) <= room:
            break
    p.setFont(f)
    p.setPen(QColor(color))
    shown = m.elidedText(words, Qt.ElideRight, room)
    p.drawText(QRectF(x, y, room + 2, high), Qt.AlignVCenter | Qt.AlignLeft, shown)
    return shown == words


def _parts(amounts):
    """The amounts of a total, one by one."""
    return [part for amount in amounts for part in re.split(r", (?=[+-][\d.])", amount)] or ["None"]


def _shorten(parts, metrics, room):
    """(the amounts, what's added in small) for one line: all of them, or as many as fit and how many more there are. Of a first
    one that's too long by itself, what's in brackets goes before it's cut."""
    def wide(words, rest):
        return metrics.horizontalAdvance(words) + (metrics.horizontalAdvance(rest) if rest else 0)

    for n in range(len(parts), 0, -1):
        words, rest = ", ".join(parts[:n]), f"  +{len(parts) - n} more" if n < len(parts) else ""
        if wide(words, rest) <= room:
            return words, rest
    words, rest = re.sub(r" \([^)]*\)", "", parts[0]), f"  +{len(parts) - 1} more" if len(parts) > 1 else ""
    if words != parts[0]:
        words += "…"
    if wide(words, rest) > room:
        words = metrics.elidedText(words, Qt.ElideRight, room - (metrics.horizontalAdvance(rest) if rest else 0))
    return words, rest


def _wrap(parts, metrics, room):
    """[(the amounts, what's added in small)] on up to two lines, for a card with one total."""
    whole = ", ".join(parts)
    if metrics.horizontalAdvance(whole) <= room:
        return [(whole, "")]
    for n in range(len(parts) - 1, 0, -1):  # (rather between two amounts than inside one)
        words = ", ".join(parts[:n]) + ","
        if metrics.horizontalAdvance(words) <= room:
            return [(words, ""), _shorten(parts[n:], metrics, room)]
    first, words = parts[0].split(" "), ""
    while first and metrics.horizontalAdvance(f"{words} {first[0]}".strip()) <= room:
        words = f"{words} {first.pop(0)}".strip()
    if words.count("(") > words.count(")") and words.rfind(" (") > 0:  # (nor inside brackets)
        at = words.rfind(" (")
        first, words = [words[at + 1:], *first], words[:at]
    if not words or not first:
        return [_shorten(parts, metrics, room)]
    return [(words, ""), _shorten([" ".join(first), *parts[1:]], metrics, room)]


def _strip(url, wide, high, ratio):
    """The character's namecard for the right end of their card, faint and fading out to the left (made away from the window)."""
    image = gamedata.read_image(url)
    if image is None or image.isNull():
        return None
    out = QImage(round(wide * ratio), round(high * ratio), QImage.Format_ARGB32_Premultiplied)
    out.setDevicePixelRatio(ratio)
    out.fill(Qt.transparent)
    p = painter(out)
    shown = max(wide, high * image.width() / image.height())  # how wide the whole namecard is drawn
    tall = shown * image.height() / image.width()
    p.drawImage(QRectF(wide - shown, (high - tall) * 0.42, shown, tall), image, QRectF(image.rect()))
    p.setCompositionMode(QPainter.CompositionMode_DestinationIn)
    p.fillRect(QRectF(0, 0, wide, high), gradient((0, 0), (wide * 0.75, 0),
                                                  [(at, clear("#000000", a)) for at, a in eased(0, 1, 255 * NAMECARD_OPACITY)]))
    p.end()
    return out


class Board(QWidget):
    """A card for everyone who gives the kind of buff that's open: what it comes to at the first constellation and at the last."""

    picked = Signal(object)  # Giver
    opened = Signal(object)  # Giver (double-clicked, or Enter)

    def __init__(self):
        super().__init__()
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAccessibleName("Characters")
        self.found = []  # [(Giver, Combined)]
        self.current = self._over = None
        self.logged = set()
        self.columns, self.high, self.view = 1, CARD_LEAST, 0
        self._strips, self._tiles = {}, {}  # (character, scale) -> namecard; (character, size, scale) -> portrait
        self._asked = set()  # the namecards that are made or on their way
        self._cut = {}  # n -> what didn't fit on its card

    # ----- what's on it -----
    def show_cards(self, found, current):
        self.found, self.current, self._over = found, current, None
        self._cut.clear()
        self.place()

    def set_view(self, high):
        """high: how much of it is on screen at once."""
        if high != self.view:
            self.view = high
            self.place()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if event.size().width() != event.oldSize().width():
            self.place()

    def place(self):
        room = self.width() + CARD_GAP
        self.columns = 3 if room // 3 - CARD_GAP >= CARD_WIDE else 2 if room // 2 - CARD_GAP >= CARD_NARROW else 1
        rows = max(1, -(-len(self.found) // self.columns))
        whole = max(1, (self.view + CARD_GAP) // (CARD_LEAST + CARD_GAP))  # how many rows are on screen at once
        self.high = max(CARD_LEAST, min(CARD_MOST, (self.view + CARD_GAP) // whole - CARD_GAP))
        self.setFixedHeight(rows * (self.high + CARD_GAP) - CARD_GAP)
        self._cut.clear()
        self.update()

    def area(self, n):
        wide = (self.width() - (self.columns - 1) * CARD_GAP) / self.columns
        row, column = divmod(n, self.columns)
        return QRectF(column * (wide + CARD_GAP), row * (self.high + CARD_GAP), wide, self.high)

    def at(self, position):
        return next((n for n in range(len(self.found)) if self.area(n).contains(QPointF(position))), None)

    # ----- pictures -----
    def prepare(self, everyone):
        """Get everyone's pictures ready behind the page, so that none has to be waited for once a tab is opened."""
        for info in everyone:
            self._ask_strip(info, bulk=not self.isVisible())
            self._portrait(info, min(80, self.high - 20))

    def _ask_strip(self, info, bulk=False):
        key = info.id, self.devicePixelRatioF()
        if key in self._asked:
            return
        self._asked.add(key)

        def done(image, error):
            if image is not None:
                self._strips[key] = QPixmap.fromImage(image)
                self.update()
            elif error is not None:  # (no connection: another try the next time they're shown after a while)
                QTimer.singleShot(15000, self, lambda: self._asked.discard(key))

        gamedata.run_async(lambda: _strip(namecard_url(info), STRIP_WIDE, CARD_MOST, key[1]), done, bulk=bulk)

    def _draw_strip(self, p, area, info):
        """The namecard at the right end of a card: all of its height, and as much of its width as there's room for."""
        self._ask_strip(info)
        strip = self._strips.get((info.id, self.devicePixelRatioF()))
        if strip is None:
            return
        scale = area.height() / strip.height()
        wide = min(area.width(), strip.width() * scale)
        p.save()
        p.setClipPath(rounded(QRectF(area.right() - wide, area.top(), wide, area.height()), 0 if wide < area.width() else 12, 12, 12,
                              0 if wide < area.width() else 12), Qt.IntersectClip)
        p.drawPixmap(QRectF(area.right() - wide, area.top(), wide, area.height()), strip,
                     QRectF(strip.width() - wide / scale, 0, wide / scale, strip.height()))
        p.restore()

    def _portrait(self, info, size):
        key = info.id, size, self.devicePixelRatioF()
        if key not in self._tiles:
            self._tiles[key] = look.tile_pixmap(None, size, size * 0.2, None, key[2])

            def loaded(pm):
                if pm is not None:
                    self._tiles[key] = look.tile_pixmap(pm, size, size * 0.2, None, key[2])
                    self.update()

            gamedata.load_pixmap(info.icon, loaded)
        return self._tiles[key]

    def paintEvent(self, event):
        p, dirty = painter(self), QRectF(event.rect())
        for n, (giver, combined) in enumerate(self.found):
            area = self.area(n)
            if not area.intersects(dirty):
                continue
            info = giver.info
            element = info.element if info.element in look.ELEMENTS else look.ELEMENTS[0]
            draw_lit(p, area, 12, look.panel(element))
            self._draw_strip(p, area, info)
            on = giver is self.current
            if on or n == self._over:
                p.setPen(QPen(QColor(look.outline(element)) if on else clear(look.TEXT, 70), 2))
                p.setBrush(Qt.NoBrush)
                look.box(p, area.adjusted(1, 1, -1, -1), 11)
            face = min(80, self.high - 20)
            spot = QRectF(area.x() + 10, area.y() + (self.high - face) / 2, face, face)
            tile = self._portrait(info, face)
            look.put(p, spot, tile)
            if info.id in self.logged:
                self._tick(p, spot.right() - 5, spot.top() + 5)
            left = spot.right() + 11
            room, y = area.right() - 11 - left, area.y() + (self.high - 65) / 2
            _line(p, left, y - 1, room, 18, info.name, False, look.TEXT if on else look.SOFT, (13, 12))
            self._cut[n] = self._amounts(p, left, y + 20, room, giver.totals(combined))
        p.end()

    @staticmethod
    def _amounts(p, left, y, room, totals):
        """The totals: the last one (what they give at the end) in bold, the one before it quiet. Every card has them in the same
        places and at the same size; one that's alone may go on in the other's place. Returns those that aren't all there."""
        cut = []
        for n, (tag, amounts, kind) in enumerate(totals):
            strong, parts = n == len(totals) - 1 and bool(amounts), _parts(amounts)
            f = look.font(CARD_WORDS, bold=strong)
            metrics = QFontMetricsF(f)
            lines = _wrap(parts, metrics, room - 38) if len(totals) == 1 else [_shorten(parts, metrics, room - 38)]
            _pill(p, left, y + 1, tag, kind)
            for words, rest in lines:
                look.write(p, f, look.TEXT if strong else look.SOFT,
                           QRectF(left + 38, y, room - 36, 20), Qt.AlignVCenter | Qt.AlignLeft, words)
                if rest:
                    p.setFont(look.font(CARD_WORDS))
                    p.setPen(QColor(look.SOFT))
                    p.drawText(QRectF(left + 38 + metrics.horizontalAdvance(words), y, room, 20), Qt.AlignVCenter | Qt.AlignLeft, rest)
                y += 23
            if lines[-1][1] or "…" in lines[-1][0]:
                cut.append(f"{tag}: {', '.join(parts)}")
        return "\n".join(cut)

    @staticmethod
    def _tick(p, x, y):
        """They're in the DPS Log."""
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(look.ACCENT))
        p.drawEllipse(QRectF(x - 8, y - 8, 16, 16))
        p.setPen(QPen(QColor(look.ON_ACCENT), 1.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.drawLine(QPointF(x - 3, y), QPointF(x - 1, y + 3))
        p.drawLine(QPointF(x - 1, y + 3), QPointF(x + 4, y - 2))

    # ----- mouse and keys -----
    def _pick(self, n):
        self.current = self.found[n][0]
        self.update()
        self.picked.emit(self.current)

    def mouseMoveEvent(self, event):
        over = self.at(event.position())
        if over != self._over:
            self._over = over
            self.setCursor(Qt.ArrowCursor if over is None else Qt.PointingHandCursor)
            self.update()

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self._over = None
        self.update()

    def mousePressEvent(self, event):
        n = self.at(event.position())
        if event.button() == Qt.LeftButton and n is not None:
            self._pick(n)

    def mouseDoubleClickEvent(self, event):
        n = self.at(event.position())
        if event.button() == Qt.LeftButton and n is not None:
            self.opened.emit(self.found[n][0])

    def keyPressEvent(self, event):
        now = next((n for n, (giver, _c) in enumerate(self.found) if giver is self.current), None)
        step = {Qt.Key_Left: -1, Qt.Key_Right: 1, Qt.Key_Up: -self.columns, Qt.Key_Down: self.columns}.get(event.key())
        if now is None or step is None and event.key() not in (Qt.Key_Return, Qt.Key_Enter):
            super().keyPressEvent(event)
        elif step is None:
            self.opened.emit(self.current)
        elif 0 <= now + step < len(self.found):
            self._pick(now + step)

    def event(self, event):
        if event.type() == QEvent.ToolTip:
            n = self.at(event.pos())
            if n is None:
                QToolTip.hideText()
            else:
                info = self.found[n][0].info
                more = [self._cut.get(n), "In your DPS Log" if info.id in self.logged else "", "Double-click to open the character"]
                QToolTip.showText(event.globalPos(), "\n".join([info.name] + [m for m in more if m]), self, self.area(n).toRect())
            return True
        return super().event(event)


# ---------- the side panel ----------
class Sum(DeepFrame):
    """What the picked character's buffs of the kind come to, at the first constellation and at the last."""

    def __init__(self, giver, combined):
        super().__init__()
        totals = giver.totals(combined)[:2 if combined.grows else 1]
        self._rows = [(tag, words, kind) for tag, amounts, kind in totals for words in amounts or ["None"]]
        self._main = totals[-1][0]  # (the one that says it all)
        self.setAccessibleName(", ".join(f"{tag} {words}" for tag, words, _kind in self._rows))
        self._places = []

    def height_for(self, width):
        """Works out where the lines go (a long amount takes several)."""
        self._places, y = [], 9
        metrics = QFontMetrics(look.font(14, bold=True))
        for tag, words, kind in self._rows:
            high = max(20, metrics.boundingRect(QRect(0, 0, width - 64, 2000), int(Qt.TextWordWrap), words).height())
            self._places.append((tag, words, kind, QRectF(54, y, width - 62, high)))
            y += high + 5
        return y + 4

    def paintEvent(self, event):
        super().paintEvent(event)
        p, before = painter(self), None
        for tag, words, kind, area in self._places:
            if tag != before:
                _pill(p, 11, area.y() + 1, tag, kind, pad=8)
            before = tag
            look.write(p, look.font(14, bold=True), look.TEXT if tag == self._main else look.SOFT,
                       area, int(Qt.TextWordWrap | Qt.AlignLeft | Qt.AlignTop), words)
        p.end()


class Other(look.Lit, QAbstractButton):
    """Another of the character's buffs, on one line; pressing it opens its kind."""

    def __init__(self, buff, amount):
        super().__init__()
        self._amount, self._source, self._who = amount, buff.source, WHO[buff.who][0]
        self.setFixedHeight(34)
        self.setCursor(Qt.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.setAccessibleName(f"{self._source}: {amount}, {self._who}")
        self.setToolTip(f"{amount}\nClick to compare it with everyone else's")

    def paintEvent(self, _event):
        p = painter(self)
        area = look.snap(p, self.rect())
        p.setOpacity(0.72)
        draw_raised(p, area, 9)
        p.setOpacity(1)
        if self.underMouse() or self.hasFocus():
            look.ring(p, area, 8.5)
        left = 18 + _pill(p, 10, 8, self._source, source_kind(self._source))
        who = self._who
        f = look.font(12, bold=True)
        wide = QFontMetricsF(f).horizontalAdvance(who)
        look.write(p, f, look.SOFT, QRectF(area.right() - 11 - wide, 0, wide + 2, area.height()), Qt.AlignVCenter, who)
        _line(p, left, 0, area.right() - 21 - wide - left, area.height(), self._amount, True, look.TEXT, (13, 12))
        p.end()


class _Roll(QScrollArea):
    """The panel's list: as high as what's in it, scrolling when there's less room."""

    def __init__(self):
        super().__init__()
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setStyleSheet("QScrollArea, QWidget#BuffRoll { background: transparent; }")
        self.viewport().setAutoFillBackground(False)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.setMinimumHeight(80)
        self.high = 80

    def sizeHint(self):
        return QSize(200, self.high)


class _List(PageGround):
    """What's in the panel's list, with its boxes' shadows (so they scroll along); it says when its width changes."""

    resized = Signal()

    def __init__(self):
        super().__init__()
        self.setObjectName("BuffRoll")

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if event.size().width() != event.oldSize().width():
            self.resized.emit()


class Details(SidePanel):
    """The picked character: what their buffs of the open kind come to, each line of the kit they come from, and what else they give."""

    open_character = Signal(str)
    kind_picked = Signal(str)

    def __init__(self):
        super().__init__()
        self._now = None  # (giver, kind, Combined) that's shown
        v = look.vbox(self, 0, 0)
        v.addWidget(self.free, 1)
        words = look.vbox(margins=(14, 0, 14, 14), spacing=0)
        v.addLayout(words)
        self.name, self.about = Elided("", "BuffName"), Elided("", "LkBannerText")
        words.addWidget(self.name)
        words.addWidget(self.about)
        words.addSpacing(8)
        self.roll = _Roll()
        words.addWidget(self.roll)
        words.addSpacing(10)
        self.button = push_button("Open character", "LkRaised", lambda: self._now and self.open_character.emit(self._now[0].info.id),
                                  "Their page, with their whole kit")
        words.addWidget(self.button)

    def show_giver(self, giver, kind, combined):
        if self._now == (giver, kind, combined):
            return
        self._now = giver, kind, combined
        info = giver.info
        self.name.set_full(info.name)
        self.about.set_full(f"{gamedata.pretty(info.element)} {gamedata.weapon_type_name(info.weapon_type)}, {info.rarity}-star")
        self.show_character(info)
        inside = _List()
        column = look.vbox(inside, (0, 0, 0, 2), 6)
        column.addWidget(label(f"{TYPES[kind][0]} in all", "LkTitle"))
        self.sum = Sum(giver, combined)
        column.addWidget(self.sum)
        column.addSpacing(5)
        column.addWidget(label("Where it comes from", "LkTitle"))
        groups = {}
        for buff, amount in combined.lines:
            groups.setdefault(buff.source, []).append((buff, amount))
        self.rows = []
        for source, lines in groups.items():
            box = DeepFrame()
            b = look.vbox(box, (10, 4, 12, 5))
            row = BuffRow(source, lines, giver.terms)
            b.addWidget(row)
            self.rows.append(row)
            column.addWidget(box)
        others = [x for x in giver.lines if x not in combined.lines and giver.reaches(x[0])]
        if others:
            column.addSpacing(5)
            column.addWidget(label("Also gives", "LkTitle"))
            for buff, amount in others:
                other = Other(buff, amount)
                kinds = [k for k, c in giver.shown.items() if (buff, amount) in c.lines]
                other.setEnabled(bool(kinds))
                if kinds:
                    other.clicked.connect(lambda _=False, k=kinds[0]: self.kind_picked.emit(k))
                column.addWidget(other)
        column.addStretch()
        self.roll.setWidget(inside)
        inside.resized.connect(self._fit)
        self.roll.verticalScrollBar().setValue(0)
        self._fit()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.free.setMinimumHeight(130 if self.height() >= 700 else 96 if self.height() >= 520 else 44)

    def _fit(self):
        """The heights for the width the list has (word-wrapped labels don't tell layouts theirs)."""
        inside = self.roll.widget()
        if self._now is None or inside is None:
            return
        for part in inside.findChildren(QLabel):
            part.ensurePolished()
        self.sum.setFixedHeight(self.sum.height_for(inside.width()))
        for row in self.rows:
            margins = row.parentWidget().layout().contentsMargins()
            row.setFixedHeight(row.height_for(inside.width() - margins.left() - margins.right()))
        inside.layout().activate()
        self.roll.high = inside.layout().sizeHint().height()
        self.roll.updateGeometry()
        self.sum.update()


# ---------- the constellations to compare ----------
class Stars(QWidget):
    """Which characters the strip beside it is for."""

    def __init__(self, rarity):
        super().__init__()
        self._rarity = rarity
        self.setMinimumWidth(30)
        self.setMaximumWidth(62)
        self.setFixedHeight(34)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def sizeHint(self):
        return QSize(62, 34)

    def paintEvent(self, _event):
        p, short = painter(self), self.width() < 60
        middle, y = (20 if short else 8), self.height() / 2
        points = [(7 if k % 2 == 0 else 3.2, k * math.pi / 5) for k in range(10)]
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(GOLD))
        p.drawPolygon(QPolygonF([QPointF(middle + r * math.sin(a), y - r * math.cos(a)) for r, a in points]))
        p.setFont(look.font(13, bold=True))
        p.setPen(QColor(look.TEXT))
        p.drawText(QRectF(1 if short else 20, 0, 60, self.height()), Qt.AlignVCenter, str(self._rarity) if short else f"{self._rarity}-star")
        p.end()


class Range(QWidget):
    """C0 to C6 on a strip, with the first and last one to compare lit. Pressing one moves the nearer end there, and either end
    can be dragged; a double-click picks just the one."""

    changed = Signal()
    COUNT, INSET = 7, 3

    def __init__(self, rarity, first, last):
        super().__init__()
        self.rarity, self.first, self.last = rarity, first, last
        self._held = self._over = None  # while an end is moved: where the other one is; the one pointed at
        self.setFixedHeight(34)
        self.setMinimumWidth(self.COUNT * 21 + 2 * self.INSET)
        self.setMaximumWidth(self.COUNT * 36 + 2 * self.INSET)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setMouseTracking(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.TabFocus)
        self.setToolTip(f"The constellations of {rarity}-stars to compare: press or drag either end.\nDouble-click for just one.")
        self._name()

    def sizeHint(self):
        return QSize(self.maximumWidth(), 34)

    def _name(self):
        self.setAccessibleName(f"{self.rarity}-star constellations, C{self.first} to C{self.last}")

    def area(self, n):
        wide = (self.width() - 2 * self.INSET) / self.COUNT
        return QRectF(self.INSET + n * wide, self.INSET, wide, self.height() - 2 * self.INSET)

    def at(self, x):
        return max(0, min(self.COUNT - 1, int((x - self.INSET) / self.area(0).width())))

    def set_range(self, one, other):
        now = min(one, other), max(one, other)
        if now != (self.first, self.last) and 0 <= now[0] and now[1] < self.COUNT:
            self.first, self.last = now
            self._name()
            self.update()
            self.changed.emit()

    def paintEvent(self, _event):
        p = painter(self)
        draw_pressed(p, look.snap(p, self.rect()), 9, look.TILE)
        p.setPen(Qt.NoPen)
        p.setBrush(clear(look.ACCENT, 70))
        look.box(p, self.area(self.first).united(self.area(self.last)), 9)
        for n in range(self.COUNT):
            area, end, inside = self.area(n), n in (self.first, self.last), self.first < n < self.last
            if end or n == self._over:
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(look.ACCENT) if end else clear(look.TEXT, 28))
                look.box(p, area, 9)
            p.setFont(look.font(12, bold=end or inside))
            p.setPen(QColor(look.ON_ACCENT if end else look.TEXT if inside or n == self._over else look.SOFT))
            p.drawText(area, Qt.AlignCenter, f"C{n}")
        if self.hasFocus():
            look.ring(p, look.snap(p, self.rect()), 8.5)
        p.end()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            n = self.at(event.position().x())
            self._held = self.last if abs(n - self.first) < abs(n - self.last) else self.first
            self.set_range(self._held, n)

    def mouseMoveEvent(self, event):
        n = self.at(event.position().x())
        if self._held is not None:
            self.set_range(self._held, n)
        if n != self._over:
            self._over = n
            self.update()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._held = None

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.LeftButton:
            n = self.at(event.position().x())
            self.set_range(n, n)

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self._over = None
        self.update()

    def keyPressEvent(self, event):
        """The arrows move the last one, with Shift the first."""
        step = {Qt.Key_Left: -1, Qt.Key_Right: 1}.get(event.key())
        if step is None:
            super().keyPressEvent(event)
        elif event.modifiers() & Qt.ShiftModifier:
            if self.first + step <= self.last:
                self.set_range(self.first + step, self.last)
        elif self.last + step >= self.first:
            self.set_range(self.first, self.last + step)


# ---------- the page ----------
class BuffsPage(look.Page):
    message = Signal(str)
    open_character = Signal(str)
    built = Signal()  # everyone's kit is read in
    TYPING_MS = 120  # the list is filtered this long after the last key, so typing never waits for it

    def __init__(self, store):
        super().__init__()
        self.store = store
        self.index = None
        self.givers = []
        self.kind = next(iter(TYPES))
        self._picked = None  # the character picked, by id (they stay picked from tab to tab)
        self._pending = []  # the kits still to put together
        self._making = []  # the givers made so far
        self._generation = 0  # counts reloads, so a newer one stops the one under way
        self._filter_soon = QTimer(self, singleShot=True, interval=self.TYPING_MS)  # restarted by every key typed
        self._filter_soon.timeout.connect(self.apply_filter)

        layout = look.vbox(self, (24, 6, 24, 16), 0)
        top = look.hbox(spacing=12)
        top.addWidget(label("Team buffs and shreds", "LkHeading"))
        self.count_label = Elided()
        top.addWidget(self.count_label, 1)
        self.search = QLineEdit(placeholderText="Filter by name or buff")
        self.search.setObjectName("LkInput")
        self.search.setToolTip("A character, or words in a buff: Kazuha, swirl, Lunar…")
        self.search.setClearButtonEnabled(True)
        self.search.setFixedWidth(210)
        self.search.textChanged.connect(lambda _: self._filter_soon.start())
        top.addWidget(self.search)
        self.sort_box = Combo()
        for text, key in SORTS:
            self.sort_box.addItem(f"Sort: {text}", key)
        self.sort_box.setToolTip("The order of the characters")
        self.sort_box.currentIndexChanged.connect(lambda _: self._show_kind())
        top.addWidget(self.sort_box)
        layout.addLayout(top)
        layout.addSpacing(12)

        picks = look.hbox(spacing=5)
        self.ranges = {}  # rarity -> its strip
        for rarity in (5, 4):
            strip = self.ranges[rarity] = Range(rarity, *self._saved_range(rarity))
            strip.changed.connect(self._range_changed)
            picks.addWidget(Stars(rarity), 2)
            picks.addWidget(strip, 9)
            picks.addSpacing(8)
        picks.addStretch(1)
        self.who_box, self.needs_box = Combo(), Combo()
        self.who_box.addItem("Target: anyone", None)
        for key, (text, _tip) in WHO.items():
            self.who_box.addItem(f"Target: {text}", key)
        self.who_box.setToolTip("Who receives it")
        self.needs_box.addItem("Team restrictions: shown", True)
        self.needs_box.addItem("Team restrictions: hidden", False)
        self.needs_box.setToolTip("Buffs with special requirements (team makeup, Moonsign, Hexerei…)")
        for box in (self.who_box, self.needs_box):
            box.currentIndexChanged.connect(lambda _: self.apply_filter())
            picks.addWidget(box)
        layout.addWidget(RaisedBar(picks))
        layout.addSpacing(8)

        self.tabs = SnugTabs()
        self.tabs.picked.connect(lambda n: self.show_kind(list(TYPES)[n]))
        self.board = Board()
        self.board.picked.connect(self._pick)
        self.board.opened.connect(lambda giver: self.open_character.emit(giver.info.id))
        host = QWidget()
        inside = look.vbox(host, (0, 0, 6, 0))
        inside.addWidget(self.board)
        inside.addStretch()
        self.scroll = look.scroll_area(host)
        self.scroll.verticalScrollBar().valueChanged.connect(lambda _: self.board.update())
        self.scroll.viewport().installEventFilter(self)
        self.empty = label("", "LkTitle")
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.setWordWrap(True)
        self.area = QStackedWidget()
        self.area.addWidget(self.scroll)
        self.area.addWidget(self.empty)
        self.details = Details()
        self.details.open_character.connect(self.open_character)
        self.details.kind_picked.connect(self.show_kind)
        folder = Panel(look.CARD, corners=FileTabs.UNDER)
        f = look.hbox(folder, (12, 12, 12, 12), 8)
        f.addWidget(self.area, 1)
        f.addWidget(self.details)
        self.tabs.join(folder)
        layout.addWidget(self.tabs)
        layout.addWidget(folder, 1)
        self._show_message("Loading game data…")

    def resizeEvent(self, event):
        super().resizeEvent(event)
        width = self.width()
        self.details.setFixedWidth(PANEL_WIDE if width >= 1600 else PANEL if width >= 1080 else PANEL_NARROW)
        self._show_tabs()

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Resize:
            self.board.set_view(event.size().height())
        return super().eventFilter(watched, event)

    def _show_message(self, text):
        """Words in place of the cards."""
        self.empty.setText(text)
        self.area.setCurrentWidget(self.empty)
        self.details.hide()

    # ----- data -----
    def set_index(self, index):
        self.index = index
        if not self.givers:
            self.reload()

    def scan_versions(self):
        """{char_id: the scanner version their saved reading came from} (from an older save: everyone it
        listed as read, at the version it was read with)."""
        versions = self.store.get_setting(VERSIONS_KEY)
        if versions is None:
            old = self.store.get_setting(SCAN_KEY)
            versions = {str(c): old for c in self.store.get_setting(KNOWN_KEY) or []} if old else {}
        return dict(versions)

    def reload(self):
        """Put everyone's buffs together from the saved kit readings, a few at a time. What's shown stays until they're all in."""
        if not self.index:
            return
        # (readings from an older scanner still show while that kit is read again)
        saved = self.store.get_setting(AUTO_KEY, {}) or {}
        # kits are read once per Traveler element (as Aether); show them under whichever twin is chosen
        by_name = {c.name: c for c in self.index.characters.values()}
        self._pending, self._making = [], []
        for char_id, data in saved.items():
            if not data.get("entries"):
                continue
            info = self.index.characters.get(char_id)
            name = data.get("name") or ""
            if name.startswith("Aether ("):
                info = by_name.get(name) or by_name.get("Lumine" + name[len("Aether"):])
            if info:
                self._pending.append((info, data["entries"], data.get("terms") or {}))
        self._generation += 1
        if not self.givers:
            self._show_message("Loading buffs…" if self._pending else "Reading every character's kit for buffs… (only the first time)")
        if self._pending:
            self._build_more(self._generation)

    BUILD_MS = 12  # how long a pass of the event loop spends on them…
    BUILD_GAP_MS = 12  # …and the pause after it while another page is on screen, so that page stays smooth

    def _build_more(self, generation):
        if generation != self._generation:  # a newer reload took over
            return
        if scrolling() and not self.isVisible():  # (another page is: it stays smooth)
            QTimer.singleShot(100, self, lambda: self._build_more(generation))
            return
        until = time.perf_counter() + self.BUILD_MS / 1000
        while self._pending and time.perf_counter() < until:
            self._making.append(self._giver(*self._pending.pop(0)))
        if self._pending:
            QTimer.singleShot(0 if self.isVisible() else self.BUILD_GAP_MS, self, lambda: self._build_more(generation))
            return
        self.givers, self._making = self._making, []
        self._refresh_logged()
        self.apply_filter()
        self.board.prepare([g.info for g, _c in self.board.found] + [g.info for g in self.givers])  # (the ones on screen first)
        self.built.emit()

    @staticmethod
    def _giver(info, entries, terms):
        # register the kit terms the entries mention, so hovering them explains what they are
        keys = {}
        for n, (term, (explanation, source)) in enumerate(sorted(terms.items())):
            key = f"kit{info.id}_{n}"
            gamedata.GLOSSARY[key] = (term, explanation, f"From {source}")
            keys[term] = key
        return Giver(info, [_Buff(*e) for e in entries], keys)

    def showEvent(self, event):
        super().showEvent(event)
        self._refresh_logged()

    def _refresh_logged(self):
        self.board.logged = {r["char_id"] for r in self.store.characters()}
        self.board.update()

    # ----- filters -----
    def _saved_range(self, rarity):
        """The constellations picked for a rarity the last time: all of them until then."""
        try:
            first, last = (self.store.get_setting(RANGE_KEY) or {})[str(rarity)]
            return (first, last) if 0 <= first <= last <= 6 else (0, 6)
        except (KeyError, TypeError, ValueError):
            return 0, 6

    def _range_changed(self):
        self.store.set_setting(RANGE_KEY, {str(rarity): [r.first, r.last] for rarity, r in self.ranges.items()})
        self.apply_filter()

    def apply_filter(self):
        self._filter_soon.stop()
        if not self.givers:
            return
        who, restricted = self.who_box.currentData(), self.needs_box.currentData()
        ranges = {rarity: (r.first, r.last) for rarity, r in self.ranges.items()}
        for giver in self.givers:
            giver.apply(lambda b: (who is None or b.who == who) and (restricted or not b.condition), ranges)
        self._show_kind()

    def _found(self, giver):
        """Whether the character, or something they give, is what's typed."""
        query = self.search.text().strip()
        return not query or matches(query, giver.info.name) or any(
            query.lower() in f"{b.text} {b.condition} {amount}".lower() for b, amount in giver.lines)

    def _sorted(self, found):
        key = self.sort_box.currentData()
        order = {e: n for n, e in enumerate(gamedata.ELEMENTS)}
        found.sort(key=lambda x: x[0].info.name)
        if key == "element":
            found.sort(key=lambda x: order.get(x[0].info.element, 99))
        elif key == "rarity":
            found.sort(key=lambda x: -x[0].info.rarity)
        elif key in ("first", "last"):
            found.sort(key=lambda x: max(map(buff_combined.size, getattr(x[1], key)), default=(False, -1)), reverse=True)
        return found

    def _show_tabs(self):
        counts = {kind: sum(kind in g.shown for g in self._here) for kind in TYPES}
        roomy = self.width() >= 1600
        self.tabs.set_tabs([f"{text}  {counts[kind]}" if roomy and self.givers else text for kind, (text, _tip) in TYPES.items()],
                           list(TYPES).index(self.kind), look.CARD)

    @property
    def _here(self):
        return [g for g in self.givers if self._found(g)]

    def show_kind(self, kind):
        """Open a kind of buff's tab."""
        if kind != self.kind:
            self.kind = kind
            self._show_kind()
            self.scroll.verticalScrollBar().setValue(0)

    def place(self):
        """How the page is left: for history.History."""
        return None, {"kind": self.kind, "picked": self._picked}

    def go_to(self, _which, details):
        if (details["kind"], details["picked"]) != (self.kind, self._picked):
            self.kind, self._picked = details["kind"], details["picked"]
            self._show_kind()

    def show_buff(self, char_id, kind, constellation=0):
        """Open a kind of buff with this character picked (from What's New). Whatever filter would hide it is lifted: the
        constellations compared reach the one it needs (until the next start: what was picked stays saved)."""
        self._picked = char_id
        self.search.clear()
        for box in (self.who_box, self.needs_box):
            box.setCurrentIndex(0)
        info = next((g.info for g in self.givers if g.info.id == char_id), None)
        if info is not None:
            strip = self.ranges[rarity_of(info)]
            if strip.last < constellation:
                strip.blockSignals(True)
                strip.set_range(strip.first, constellation)
                strip.blockSignals(False)
        self.show_kind(kind)
        self.apply_filter()
        giver = next((g for g, _c in self.board.found if g.info.id == char_id), None)
        if giver is not None:
            QTimer.singleShot(0, self, lambda: any(g is giver for g, _c in self.board.found) and self._pick(giver))

    def _show_kind(self):
        if not self.givers:
            return
        here = self._here
        self._show_tabs()
        people = [g for g in here if g.count]
        self.count_label.set_full(f"{sum(g.count for g in people)} buffs from {len(people)} characters.  {LEGEND}")
        self.count_label.setToolTip(LEGEND_TIP)
        found = self._sorted([(g, g.shown[self.kind]) for g in here if self.kind in g.shown])
        if not found:
            self._show_message(f"No one gives {TYPES[self.kind][0]} with these filters." if people else "No buffs match these filters.")
            self.board.show_cards([], None)
            return
        giver, combined = next((x for x in found if x[0].info.id == self._picked), found[0])
        self.board.show_cards(found, giver)
        self.area.setCurrentWidget(self.scroll)
        self.details.show()
        self.details.show_giver(giver, self.kind, combined)

    def _pick(self, giver):
        self._picked, self.board.current = giver.info.id, giver
        self.board.update()
        self.details.show_giver(giver, self.kind, giver.shown[self.kind])
        n = next(n for n, (g, _c) in enumerate(self.board.found) if g is giver)
        area = self.board.area(n)
        self.scroll.ensureVisible(0, round(area.center().y()), 0, round(area.height() / 2) + 4)
