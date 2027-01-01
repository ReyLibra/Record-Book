"""The types a tier list can be: a pyramid, a bracket, a quadrant chart and so on. The row of them over a list, the popup a
new list starts with, and the board that draws and plays every type but the plain tiers (those are tier_list_page's rows).

A list keeps its places in "tiers" ([{"name", "color", "items": [picture keys]}]) whatever its type, and what else the type
needs in "data". How it was in the types it isn't now is in "kept", so switching back finds it as it was left.
"""

import math
import random

from PySide6.QtCore import QEvent, QMimeData, QPoint, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QDrag, QPainterPath, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import QAbstractButton, QApplication, QGridLayout, QLineEdit, QToolTip, QWidget

import look
from depth import Scene, draw_lit, draw_pressed, draw_raised, draw_shadow, gradient
from dialogs import Popup
from look import rounded

MIME = "application/x-recordbook-tier-item"
RED, ORANGE, YELLOW, GREEN, BLUE, PURPLE, GREY = "#ff7f7f", "#ffbf7f", "#ffdf7f", "#8fe08a", "#7fbfff", "#b79bff", "#cfcfcf"
MEDALS = (YELLOW, "#d5dbe8", ORANGE)
TYPES = [  # (key, name, what it is)
    ("tier", "Tier list", "Your tiers, with columns if you want them."),
    ("pyramid", "Pyramid", "One at the top, and one more on each level below."),
    ("grid", "Grid", "Up to 25 squares, each with a label you write."),
    ("top", "Top 9", "Your top nine in a square, or up to 25."),
    ("ranked", "Ranked list", "A numbered top 10, 25, 50 or 100."),
    ("h2h", "Head to head", "Pick the better of two until they're all ranked."),
    ("bracket", "Bracket", "Pick winners until one is left."),
    ("rushmore", "Mount Rushmore", "Your four, carved into the mountain."),
    ("ktc", "Keep, trade, cut", "Three at a time: keep one, trade one, cut one."),
    ("blind", "Blind ranking", "Place each one before you see the next."),
    ("align", "Alignment chart", "Lawful to chaotic, good to evil, or your own labels."),
    ("quad", "Quadrant chart", "Place them on two axes you name."),
    ("draft", "Snake draft", "Take turns picking teams with friends."),
    ("face", "Face-off", "Two sides, row by row: pick the better, or call it even."),
]
NAMES = {key: name for key, name, _ in TYPES}
HINTS = {  # what to do, beside the title
    "tier": "Drag pictures into a tier. Ctrl + drag or right-click to duplicate.",
    "pyramid": "Drag pictures into a level. Click a level's name to change it.",
    "grid": "Drag a picture into a square. Click a label to change it.",
    "top": "Drag pictures in. Drop one on another to swap them.",
    "ranked": "Drag pictures to their place.",
    "h2h": "Click the one you like better, or use the left and right arrow keys.",
    "bracket": "Drag pictures into the first round, then click the winner of each match.",
    "rushmore": "Drag your four onto the mountain.",
    "ktc": "Give each of the three a label. The next three follow.",
    "blind": "Click the place for the one shown. It can't be changed afterwards.",
    "align": "Drag pictures into a square. Click a label to change it.",
    "quad": "Drag pictures anywhere on the chart. Click a label to change it.",
    "draft": "Click a picture below to pick it for whoever's turn it is.",
    "face": "Drag a picture to each side, then pick the better. Click a side's name to change it.",
}
GAMES = {"h2h", "ktc", "blind"}  # (these deal the pictures themselves, so there's no grid of them to drag from)
GROUPS = [("log", "Logged characters"), ("five", "5-star characters"), ("all", "All characters"), ("w", "5-star weapons"),
          ("a", "Artifact sets")]
PYRAMID = [("The best", RED), ("Great", ORANGE), ("Good", YELLOW), ("Decent", GREEN), ("The rest", BLUE), ("Hmm", PURPLE), ("No", GREY)]
SQUARES = ["Favourite design", "Best story", "Most used", "Best burst", "Want next", "Underrated", "Overrated", "Best voice",
           "Best idle", "First five-star"]
PLAYERS = (BLUE, RED, GREEN, PURPLE, YELLOW, ORANGE)
CHART = ((BLUE, "#8fc8d8", "#a8b0e8"), (GREEN, GREY, ORANGE), (YELLOW, "#ff9f8f", RED))
DESIGNED = 1184  # the page's width the boards are drawn for: a wider one shows them larger
LANE, NEXT = 78, 88  # how high a row of a ranking, a draft or a face-off is, and from one to the next


# ---------- what a list holds ----------
def original(key):
    """What a picture is of: a duplicate's key is the picture's own with "#2", "#3"… after it."""
    return key.partition("#")[0]


def zone(name="", color=GREY, items=()):
    return {"name": name, "color": color, "items": list(items)}


def zones_of(tier_list):
    """Everywhere a picture can be in a list (a tier's columns are places of their own)."""
    return [z for tier in tier_list["tiers"] for z in (tier, *tier.get("cols", ()))]


def fresh(kind, data=None):
    """(places, data) of an empty list of a type. data: the sizes and labels to start with."""
    d = dict(data or {})
    if kind == "tier":
        return [zone(n, c) for n, c in (("S", RED), ("A", ORANGE), ("B", YELLOW), ("C", "#ffff7f"), ("D", "#bfff7f"))], d
    if kind == "pyramid":
        d.setdefault("levels", 5)
        return [zone(*PYRAMID[n]) for n in range(d["levels"])], d
    if kind == "grid":
        d.setdefault("size", [5, 2])
        return [zone(SQUARES[n] if n < len(SQUARES) else f"Square {n + 1}") for n in range(d["size"][0] * d["size"][1])], d
    if kind == "top":
        d.setdefault("across", 3)
        return [zone("Top")], d
    if kind == "ranked":
        d.setdefault("count", 10)
        return [zone("Ranking")], d
    if kind == "bracket":
        d.setdefault("count", 8)
        d["won"] = {}
        return [zone() for _ in range(d["count"])], d
    if kind == "rushmore":
        return [zone("Mount Rushmore")], d
    if kind == "ktc":
        d.setdefault("group", "log")
        d.update(queue=None, three=[], marks={}, past=[])
        return [zone("Keep", GREEN), zone("Trade", YELLOW), zone("Cut", RED)], d
    if kind == "h2h":
        d.setdefault("group", "log")
        d.update(queue=None, lo=0, hi=0, past=[])
        return [zone("Ranking")], d
    if kind == "blind":
        d.setdefault("group", "log")
        d.setdefault("count", 10)
        d.update(queue=None)
        return [zone() for _ in range(d["count"])], d
    if kind == "align":
        d.setdefault("cols", ["Lawful", "Neutral", "Chaotic"])
        d.setdefault("rows", ["Good", "Neutral", "Evil"])
        return [zone(f"{r} {c}", CHART[y][x]) for y, r in enumerate(d["rows"]) for x, c in enumerate(d["cols"])], d
    if kind == "quad":
        d.setdefault("labels", ["Strong", "Weak", "Hard to build", "Easy to build"])
        d["at"] = {}
        return [zone("Chart")], d
    if kind == "draft":
        d.setdefault("players", ["You", "Player 2", "Player 3", "Player 4"])
        d.setdefault("rounds", 4)
        return [zone("Picks")], d
    if kind == "face":
        d.setdefault("rows", 5)
        d.setdefault("sides", ["Left side", "Right side"])
        d["marks"] = [""] * d["rows"]
        return [zone() for _ in range(2 * d["rows"])], d
    raise ValueError(kind)


def most(kind, n, data):
    """How many pictures the nth place takes, or None for any number."""
    return {"pyramid": n + 1, "grid": 1, "face": 1, "bracket": 1, "blind": 1, "rushmore": 4, "top": data.get("across", 3) ** 2,
            "ranked": data.get("count", 10), "draft": len(data.get("players", ())) * data.get("rounds", 0)}.get(kind)


def seeding(count):
    """The places in a bracket from the first seed's to the last's (the best two can only meet in the final)."""
    order = [0]
    while len(order) < count:
        order = [x for s in order for x in (s, 2 * len(order) - 1 - s)]
    return [order.index(s) for s in range(count)]


def in_order(kind, tiers):
    """A list's pictures, best first."""
    if kind == "bracket":
        tiers = [tiers[n] for n in seeding(len(tiers))]
    return [k for tier in tiers for z in (tier, *tier.get("cols", ())) for k in z["items"]]


def fill(kind, tiers, data, items, groups=None):
    """Put pictures (best first) in a new list's places; those there's no room for stay out. groups: the places they were
    in, for a type whose places take any number."""
    if kind in GAMES or kind == "draft":
        return
    if most(kind, 0, data) is not None:
        places = [tiers[n] for n in seeding(len(tiers))] if kind == "bracket" else tiers
        left = list(items)
        for n, place in enumerate(places):
            room = most(kind, n, data)
            place["items"], left = left[:room], left[room:]
        return
    if not groups or len([g for g in groups if g]) < 2 or len(tiers) == 1:  # (from one long ranking: an even share each)
        share = max(1, math.ceil(len(items) / len(tiers)))
        groups = [items[n:n + share] for n in range(0, len(items), share)]
    for n, group in enumerate(groups):
        tiers[min(n, len(tiers) - 1)]["items"] += group


def switch(tier_list, kind):
    """Make a list another type: as it was when it last was that type, else with its pictures in the same order. They come from
    the type that was last changed (its "source"), not from one only looked at, which may have had room for few of them."""
    old = tier_list.get("type", "tier")
    if kind == old:
        return
    kept = tier_list.setdefault("kept", {})
    kept[old] = {"tiers": tier_list["tiers"], "data": tier_list.get("data") or {}}
    state = kept.pop(kind, None)
    if state is None:
        source = tier_list.get("source") if tier_list.get("source") in kept else old
        tiers, data = fresh(kind)
        groups = [[k for z in (t, *t.get("cols", ())) for k in z["items"]] for t in kept[source]["tiers"]]
        fill(kind, tiers, data, in_order(source, kept[source]["tiers"]), None if most(source, 0, kept[source]["data"]) else groups)
        tier_list["source"] = source
        state = {"tiers": tiers, "data": data}
    tier_list.update(type=kind, tiers=state["tiers"], data=state["data"])


def resize(tier_list, **sizes):
    """Give a list another size (its "data" entries), keeping its names, labels and the pictures that still fit."""
    kind, old = tier_list["type"], tier_list["tiers"]
    tiers, data = fresh(kind, {**tier_list["data"], **sizes})
    for new, was in zip(tiers, old):
        new["name"], new["color"] = was["name"], was["color"]
    if kind == "draft":
        tiers[0]["items"] = old[0]["items"][:most(kind, 0, data)]
    elif kind == "face":  # (row by row, as they were)
        data["marks"] = (tier_list["data"]["marks"] + [""] * data["rows"])[:data["rows"]]
        for new, was in zip(tiers, old):
            new["items"] = was["items"]
    elif kind == "grid":
        for new, was in zip(tiers, old):
            new["items"] = was["items"]
    else:
        fill(kind, tiers, data, in_order(kind, old))
    tier_list.update(tiers=tiers, data=data)


# ---------- drawing ----------
def soft(color):
    """A place's colour as it's shown: the one picked, quietened for the look."""
    return look.mix(color, look.CARD, 0.58) if look.DARK else look.mix(look.mix(color, "#8089ab", 0.28), "#ffffff", 0.4)


def ink(color):
    c = QColor(color)
    return "#1f2a5a" if 0.299 * c.red() + 0.587 * c.green() + 0.114 * c.blue() > 140 else "#ffffff"


def write(p, area, words, px=13, bold=False, color=None, align=Qt.AlignCenter):
    p.setFont(look.font(px, bold=bold))  # (before it's measured)
    p.setPen(QColor(color or look.TEXT))
    p.drawText(area, int(align), p.fontMetrics().elidedText(words, Qt.ElideRight, max(0, int(area.width()))))


def raised(p, area, r=12):
    draw_shadow(p, area, r, 0.28)
    draw_raised(p, area, r)


def lit(p, area, color, r=12, strength=0.6):
    draw_shadow(p, area, r, 0.24)
    draw_lit(p, area, r, soft(color), strength)


def outline(p, area, r, color, wide=2.0, style=Qt.SolidLine):
    p.setPen(QPen(QColor(color), wide, style))
    p.setBrush(Qt.NoBrush)
    look.box(p, area.adjusted(wide / 2, wide / 2, -wide / 2, -wide / 2), r - 1)


def pill(p, area, words, on=False):
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(look.ACCENT if on else look.TILE))
    look.box(p, area, area.height() / 2)
    write(p, area, words, 13, True, look.ON_ACCENT if on else look.TEXT)


def chevron(p, x, y, way, color):
    pen = QPen(QColor(color), 2)
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    p.setPen(pen)
    d = -2.5 if way == "left" else 2.5
    p.drawPolyline([QPointF(x - d, y - 5), QPointF(x + d, y), QPointF(x - d, y + 5)])


def fitted(count, w, h, largest, gap=6):
    """(size, columns) of the largest pictures of which this many fit in a box."""
    best = 24.0, max(1, int((w + gap) // (24 + gap)))
    for columns in range(1, max(1, count) + 1):
        rows = math.ceil(max(1, count) / columns)
        size = min(largest, (w + gap) / columns - gap, (h + gap) / rows - gap)
        if size > best[0]:
            best = size, columns
    return best


def symbol(p, kind, area):
    """A type's symbol, drawn in a box 60 by 40."""
    p.save()
    p.translate(area.x(), area.y())
    p.scale(area.width() / 60, area.height() / 40)
    grey = QColor(look.mix(look.CARD, look.SOFT, 0.62))
    dim = QColor(look.mix(look.CARD, look.SOFT, 0.3))
    tone = [QColor(soft(c)) for c in (RED, ORANGE, YELLOW, GREEN, BLUE)]

    def box(x, y, w, h, color=grey, r=2):
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        look.box(p, QRectF(x, y, w, h), r)

    def word(x, y, w, h, text, px):
        look.write(p, look.font(px, bold=True), look.TEXT, QRectF(x, y, w, h), Qt.AlignCenter, text)

    if kind == "tier":
        for r, count in enumerate((4, 3, 2, 3)):
            box(4, 3 + r * 9, 10, 7, tone[r])
            for n in range(count):
                box(17 + n * 10, 3 + r * 9, 8, 7)
    elif kind == "pyramid":
        for r in range(4):
            box(30 - (r + 1) * 6, 2 + r * 9.4, (r + 1) * 12, 7.6, tone[r])
    elif kind == "grid":
        for r in range(2):
            for c in range(3):
                box(8 + c * 15.5, 3 + r * 18, 13, 11)
                box(8 + c * 15.5, 15.4 + r * 18, 13, 2.4, tone[2], 1)
    elif kind == "top":
        for n in range(9):
            box(13 + n % 3 * 12, 3 + n // 3 * 12, 10, 10, tone[2] if n == 0 else grey)
    elif kind == "ranked":
        for r in range(4):
            box(8, 3 + r * 9, 7, 7, tone[r])
            box(19, 5 + r * 9, 33 - r * 4, 3, grey, 1.5)
    elif kind == "h2h":
        box(4, 7, 19, 26, tone[4])
        box(37, 7, 19, 26, tone[0])
        word(20, 10, 20, 20, "vs", 9)
    elif kind == "bracket":
        for r in range(4):
            box(4, 3 + r * 9.4, 13, 6)
        for r in range(2):
            box(23, 7.6 + r * 18.8, 13, 6)
        box(43, 16.6, 13, 7, tone[2])
    elif kind == "rushmore":
        p.setPen(Qt.NoPen)
        p.setBrush(grey)
        p.drawPolygon(QPolygonF([QPointF(x, y) for x, y in ((2, 37), (15, 13), (24, 19), (34, 4), (44, 15), (49, 11), (58, 37))]))
        for n in range(4):
            box(10.5 + n * 10.5, 21, 8, 11, dim, 4)
    elif kind == "ktc":
        for n, color in enumerate((3, 2, 0)):
            box(5 + n * 18, 3, 14, 24)
            box(5 + n * 18, 30, 14, 6, tone[color], 3)
    elif kind == "blind":
        box(5, 5, 20, 30, tone[4])
        word(5, 5, 20, 30, "?", 16)
        for r in range(4):
            box(32, 5 + r * 8, 23, 6, grey if r % 2 else dim)
    elif kind == "align":
        for n, color in enumerate((4, 3, 2, 3, 2, 1, 2, 1, 0)):
            box(12 + n % 3 * 12.4, 2 + n // 3 * 12.4, 11, 11, tone[color])
    elif kind == "quad":
        box(29.2, 2, 1.8, 36)
        box(8, 19.2, 44, 1.8)
        for x, y, color in ((38, 6, 3), (16, 9, 4), (43, 26, 1), (20, 27, 0), (32.5, 11, 2)):
            box(x, y, 7, 7, tone[color])
    elif kind == "draft":
        for n in range(12):
            r, c = divmod(n, 4)
            c = c if r % 2 == 0 else 3 - c
            box(5 + c * 13.4, 3 + r * 12, 10, 8, tone[(4, 0, 3, 1)[c]] if n < 7 else grey)
    elif kind == "face":
        for r in range(3):
            box(5, 3 + r * 12, 16, 9, tone[1])
            box(39, 3 + r * 12, 16, 9, tone[4])
            word(21, 1 + r * 12, 18, 13, ">=<"[r], 11)
    p.restore()


# ---------- choosing a type ----------
class TypeRow(QWidget):
    """The types over a list, the open one lit. When they don't all fit, two arrows slide the row."""

    picked = Signal(str)
    HIGH, LEAST = 88, 78
    SOLID = True  # (the page's background doesn't show through it)

    def __init__(self):
        super().__init__()
        self.setFixedHeight(self.HIGH + 4)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.TabFocus)
        self.setAccessibleName("Type of list")
        self.current, self._first, self._hover = "tier", 0, None

    def set_current(self, kind):
        self.current = kind
        self.setAccessibleDescription(NAMES[kind])
        self._reveal(self._number())

    def _number(self):
        return next(n for n, t in enumerate(TYPES) if t[0] == self.current)

    def _shape(self):
        """(how many show, each one's width, whether the arrows are needed)"""
        room, count = self.width() - 16, len(TYPES)
        if (room + 3) / count - 3 >= self.LEAST:
            return count, (room + 3) / count - 3, False
        room -= 72
        shown = max(1, int((room + 3) // (self.LEAST + 3)))
        return shown, (room + 3) / shown - 3, True

    def _reveal(self, n):
        shown = self._shape()[0]
        self._first = max(0, min(self._first, n, len(TYPES) - shown))
        if n >= self._first + shown:
            self._first = n - shown + 1
        self.update()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._first = 0
        self._reveal(self._number())

    def _areas(self):
        shown, wide, _ = self._shape()
        return [(self._first + n, QRectF(8 + n * (wide + 3), 7, wide, 74)) for n in range(shown)]

    def _arrows(self):
        """[(which way, where, whether there's more that way)]"""
        shown, _, slides = self._shape()
        if not slides:
            return []
        x = self.width() - 70
        return [("left", QRectF(x, 30, 28, 28), self._first > 0),
                ("right", QRectF(x + 32, 30, 28, 28), self._first + shown < len(TYPES))]

    def _at(self, pos):
        for way, area, live in self._arrows():
            if live and area.contains(pos):
                return way
        return next((n for n, area in self._areas() if area.contains(pos)), None)

    def mouseMoveEvent(self, event):
        at = self._at(event.position())
        if at != self._hover:
            self._hover = at
            self.setCursor(Qt.ArrowCursor if at is None else Qt.PointingHandCursor)
            self.setToolTip(TYPES[at][2] if isinstance(at, int) else "")
            self.update()

    def leaveEvent(self, _event):
        self._hover = None
        self.update()

    def mousePressEvent(self, event):
        at = self._at(event.position())
        if event.button() != Qt.LeftButton or at is None:
            return
        if isinstance(at, int):
            self.picked.emit(TYPES[at][0])
        else:
            self._reveal(self._first - 1 if at == "left" else self._first + self._shape()[0])

    def keyPressEvent(self, event):
        step = {Qt.Key_Left: -1, Qt.Key_Right: 1}.get(event.key())
        if step is None:
            super().keyPressEvent(event)
        else:
            self.picked.emit(TYPES[(self._number() + step) % len(TYPES)][0])

    def shadow_area(self):
        return QRectF(0, 0, self.width(), self.HIGH)

    def paintEvent(self, event):
        if event.rect().top() >= self.HIGH:  # (only what's under the box, where the page's lines move)
            return
        p = look.painter(self, smooth=False)
        raised(p, QRectF(0, 0, self.width(), self.HIGH), 16)
        for n, area in self._areas():
            kind, name, _ = TYPES[n]
            on = kind == self.current
            if on or n == self._hover:
                draw_pressed(p, area, 12, look.TILE, 0.4)
            if on:
                outline(p, area, 11, look.HIGHLIGHT, 2.6 if self.hasFocus() else 1.8)
            symbol(p, kind, QRectF(area.center().x() - 25, area.y() + 7, 50, 33))
            p.setFont(look.font(12, bold=on))
            p.setPen(QColor(look.TEXT if on or n == self._hover else look.SOFT))
            p.drawText(QRectF(area.x() + 2, area.y() + 42, area.width() - 4, 30),
                       int(Qt.AlignHCenter | Qt.AlignVCenter | Qt.TextWordWrap), name)
        for way, area, live in self._arrows():
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(look.TILE))
            look.box(p, area, 9)
            chevron(p, area.center().x(), area.center().y(), way, look.HIGHLIGHT if live else look.mix(look.SOFT, look.TILE, 0.65))
        p.end()


class TypeCard(QAbstractButton):
    """A type in the popup a new list starts with."""

    def __init__(self, kind, name, about):
        super().__init__()
        self._kind, self._name, self._about = kind, name, about
        self.setFixedSize(214, 116)
        self.setCursor(Qt.PointingHandCursor)
        self.setAccessibleName(f"{name}. {about}")
        self.setAttribute(Qt.WA_Hover)

    def paintEvent(self, _event):
        p = look.painter(self, smooth=False)
        a = look.snap(p, self.rect()).adjusted(3, 2, -3, -6)
        raised(p, a, 12)
        draw_pressed(p, QRectF(a.x() + 10, a.y() + 10, 76, 46), 9, look.TILE, 0.4)
        symbol(p, self._kind, QRectF(a.x() + 18, a.y() + 13, 60, 40))
        look.write(p, look.font(14, bold=True), look.TEXT,
                   QRectF(a.x() + 96, a.y() + 10, a.width() - 104, 46), int(Qt.AlignVCenter | Qt.TextWordWrap), self._name)
        look.write(p, look.font(13), look.SOFT,
                   QRectF(a.x() + 12, a.y() + 62, a.width() - 22, 42), int(Qt.AlignTop | Qt.TextWordWrap), self._about)
        if self.underMouse() or self.hasFocus():
            outline(p, a, 13, look.HIGHLIGHT)
        p.end()


class NewListDialog(Popup):
    """Which type a new list is (self.chosen)."""

    def __init__(self, parent):
        across = 5 if parent.window().width() >= 1240 else 4
        super().__init__(parent, "New list", across * 220 + 42, note="Pick a type. You can switch it later in the row above the list.")
        self.chosen = None
        host = QWidget()
        grid = QGridLayout(host)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(6)
        for n, (kind, name, about) in enumerate(TYPES):
            card = TypeCard(kind, name, about)
            card.clicked.connect(lambda _=False, k=kind: self._pick(k))
            grid.addWidget(card, n // across, n % across)
        self.body.addWidget(host)

    def _pick(self, kind):
        self.chosen = kind
        self.accept()


class RenameDialog(Popup):
    """Change a label."""

    def __init__(self, title, text, parent):
        super().__init__(parent, title, 400)
        self.box = QLineEdit(text)
        self.box.setObjectName("LkInput")
        self.box.setMinimumHeight(42)
        self.box.setMaxLength(40)
        self.body.addWidget(self.box)
        self.foot("Save")
        self.box.returnPressed.connect(self.accept)
        self.box.setFocus()
        self.box.selectAll()

    def text(self):
        return self.box.text().strip()


# ---------- the board ----------
class Board(QWidget):
    """Draws a list of any type but the plain tiers, and takes the drops and clicks on it.

    Drawing it notes where everything is, in the units it's drawn in: the places to drop a picture (_cells), the pictures
    (_spots) and what can be clicked (_hot)."""

    def __init__(self, page):
        super().__init__()
        self.page = page
        self.setAcceptDrops(True)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self._cells, self._spots, self._hot = [], [], []
        self._over = self._pointed = self._press = None
        self._picture = False  # drawing the picture to save, not the page
        self._ratio = 2.0
        self._drawn, self._scenes, self._arts = {}, {}, {}

    # ----- the list -----
    @property
    def list(self):
        return self.page.current

    @property
    def kind(self):
        return self.list.get("type", "tier") if self.list else "tier"

    @property
    def zones(self):
        return self.list["tiers"]

    @property
    def data(self):
        return self.list["data"]

    def items(self):
        return self.page.items_now()

    def name(self, key):
        found = self.items().get(key)
        return found[1] if found else "Hidden"

    def changed(self):
        """Something on it changed: keep it, and draw it again."""
        if self.kind not in GAMES or self._finished():
            self.list["source"] = self.kind
        self.page.board_changed()
        self.fit()
        self.update()

    # ----- its size -----
    def scale(self):
        return max(1.0, (self.width() / DESIGNED) ** 0.75)

    def fit(self):
        if self.list and self.kind != "tier":
            k = self.scale()
            self.setFixedHeight(round(self.tall(self.width() / k) * k))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if event.size().width() != event.oldSize().width():
            self._arts.clear()
            self.fit()

    def tall(self, w):
        d, kind = self.data, self.kind
        if kind == "pyramid":
            return len(self.zones) * 90 + 6
        if kind == "grid":
            return d["size"][1] * (self._square(w) + 14) + 4
        if kind == "top":
            return 486 if d["across"] == 3 else 620
        if kind == "ranked":
            return self._lanes()[1] * NEXT + 4
        if kind == "h2h":
            return math.ceil(max(1, len(self.zones[0]["items"])) / 2) * NEXT + 4 if self._picture else 420
        if kind == "bracket":
            return max(330, d["count"] / 2 * self._bracket(w)[0] + 12)
        if kind == "ktc":
            return 480
        if kind == "blind":
            return max(420, math.ceil(d["count"] / 2) * 84 + 4)
        if kind == "align":
            return 32 + 3 * 146
        if kind == "quad":
            return 560
        if kind == "draft":
            return 56 + d["rounds"] * NEXT + 4
        if kind == "face":
            return 60 + d["rows"] * NEXT + 4
        return 440  # (Mount Rushmore)

    # ----- painting -----
    def paintEvent(self, _event):
        if not self.list or self.kind == "tier":
            return
        p = look.painter(self)
        k = self.scale()
        self._ratio = self.devicePixelRatioF() * k
        p.scale(k, k)
        self.draw(p, self.width() / k, self.height() / k)
        p.end()

    def draw(self, p, w, h):
        self._cells, self._spots, self._hot = [], [], []
        getattr(self, "_draw_" + self.kind)(p, w, h)
        if self._over is not None and not self._picture and self._over < len(self._cells):
            area = self._cells[self._over][0]
            outline(p, area, min(14, area.height() * 0.18), look.HIGHLIGHT)
        if self._pointed is not None and not self._picture and self._pointed < len(self._hot):
            area, _action, _tip, r = self._hot[self._pointed]
            if r:
                outline(p, area, r, look.HIGHLIGHT, 1.6)

    def capture(self, title):
        """A picture of it with its title, the same whatever the window's width."""
        pad, top, ratio, w = 20, 64, 2, DESIGNED
        self._picture, was = True, self._ratio
        try:
            self._ratio = ratio
            h = self.tall(w)
            image = QPixmap(round((w + 2 * pad) * ratio), round((h + top + pad) * ratio))
            image.setDevicePixelRatio(ratio)
            image.fill(QColor(look.PAGE))
            p = look.painter(image)
            write(p, QRectF(pad, 0, w, top), title, 26, True, None, Qt.AlignVCenter | Qt.AlignLeft)
            p.translate(pad, top)
            self.draw(p, w, h)
            p.end()
        finally:
            self._picture, self._ratio = False, was
            self.update()  # (which notes where things are on the page again)
        return image.toImage()

    def _pic(self, p, key, x, y, size, drag=True):
        """A picture of the list's, to drag."""
        area = QRectF(x, y, size, size)
        tile = self.page.tile(key)
        if tile is None:  # (an unreleased one, while those are hidden in Settings: it keeps its place)
            draw_pressed(p, area, size * 0.17, look.TILE)
            write(p, area, "?", int(size * 0.34), True, look.SOFT)
            return
        if tile.source is None:
            pm = look.tile_pixmap(None, size, size * 0.17, None, 1)
        else:
            mark = key, round(size * self._ratio), tile.tagged, look.DARK, tile.source.cacheKey()
            pm = self._drawn.get(mark)
            if pm is None:
                if len(self._drawn) > 700:
                    self._drawn.clear()
                pm = self._drawn[mark] = self.page.draw(tile, key[0], size, self._ratio)
        look.put(p, area, pm)
        self._spots.append((area, key, drag))

    def _slot(self, p, x, y, size):
        """An empty place."""
        if self._picture:
            return
        area = QRectF(x, y, size, size)
        draw_pressed(p, area, size * 0.18, look.TILE)
        outline(p, area.adjusted(1, 1, -1, -1), size * 0.17, look.mix(look.TILE, look.SOFT, 0.45), 1.4, Qt.DashLine)
        write(p, area, "+", int(size * 0.3), False, look.SOFT)

    def _cell(self, area, n, index=0):
        self._cells.append((area, n, index))

    def _click(self, area, action, tip="", r=0):
        """Somewhere to click. r: its corners, to outline it when it's pointed at."""
        if not self._picture:
            self._hot.append((area, action, tip, r))

    def _stand(self, p, key, a, zoom=1.35, lift=0, words=None):
        """A picture as large as a card: a character in front of their namecard, a weapon or set on its colour."""
        found = self.items().get(key)
        draw_shadow(p, a, 16, 0.3)
        if found is None:
            draw_pressed(p, a, 16, look.TILE)
            return
        info = found[2]
        mark = key, round(a.width()), round(a.height()), zoom, round(self._ratio, 3), look.DARK
        art = self._arts.get(mark)
        if art is None:
            art = look.canvas(a.width(), a.height(), self._ratio)
            q = look.painter(art)
            whole, here = False, QRectF(0, 0, a.width(), a.height())
            if key[0] == "c":
                if key not in self._scenes:
                    if len(self._scenes) > 8:
                        self._scenes.pop(next(iter(self._scenes)))
                    self._scenes[key] = Scene(self.update)
                    self._scenes[key].show_character(info)
                scene = self._scenes[key]
                scene.paint(q, here, 16, zoom, 0.5, 0.06, (), (), self._ratio, ((0, 0), (0.62, 0), (1, 235)))
                whole = all(scene.loaded())
            else:
                top, low = look.RARITY.get(info.rarity)
                q.fillPath(rounded(look.snap(q, here), 16, 16, 16, 16), gradient((0, 0), (0, here.height()), ((0, QColor(top)), (1, QColor(low)))))
                tile = self.page.tile(key)
                if tile is not None and tile.source is not None:
                    size = min(here.width(), here.height()) * 0.72
                    look.put(q, QRectF((here.width() - size) / 2, (here.height() - size) * 0.36, size, size), tile.source)
                    whole = True
            q.end()
            if whole:
                if len(self._arts) > 12:
                    self._arts.pop(next(iter(self._arts)))
                self._arts[mark] = art
        look.put(p, a, art)
        write(p, QRectF(a.x() + 14, a.bottom() - 58 - lift, a.width() - 28, 32), words or found[1], 19, True)

    # ----- the types you fill by dragging -----
    def _draw_pyramid(self, p, w, h):
        count, high, size = len(self.zones), 82, 68
        for r, place in enumerate(self.zones):
            wide = w * (0.36 + 0.64 * r / max(1, count - 1))
            area = QRectF((w - wide) / 2, r * 90 + 2, wide, high)
            lit(p, area, place["color"], 16)
            step = min(size + 14, (wide - 24) / (r + 1))
            across = step - (14 if step > size else 6)
            x = (w - (r + 1) * step + step - across) / 2
            name = QRectF(area.x() + 20, area.y() + 16, max(0, x - area.x() - 30), high - 32)
            if name.width() > 44:
                write(p, name, place["name"], 14, True, ink(soft(place["color"])), Qt.AlignVCenter | Qt.AlignLeft)
                self._click(name.adjusted(-8, 0, 4, 0), lambda z=place: self._edit_place(z), "Click to change it", 10)
            for n in range(r + 1):
                self._place(p, r, n, x + n * step, area.y() + (high - across) / 2, across)

    def _place(self, p, n, index, x, y, size):
        """The picture at a place, or that it's empty; either way somewhere to drop one."""
        items = self.zones[n]["items"]
        if index < len(items):
            self._pic(p, items[index], x, y, size)
        else:
            self._slot(p, x, y, size)
        self._cell(QRectF(x, y, size, size), n, index)

    def _square(self, w):
        across = self.data["size"][0]
        return min(260, (w - (across - 1) * 14) / across * 0.94)

    def _draw_grid(self, p, w, h):
        across, _ = self.data["size"]
        wide, high = (w - (across - 1) * 14) / across, self._square(w)
        size = min(wide - 28, high - 62)
        for n, place in enumerate(self.zones):
            area = QRectF(n % across * (wide + 14), n // across * (high + 14), wide, high)
            raised(p, area)
            self._place(p, n, 0, area.x() + (wide - size) / 2, area.y() + 15, size)
            name = QRectF(area.x() + 8, area.bottom() - 40, wide - 16, 30)
            write(p, name, place["name"], 13, True)
            self._click(name, lambda z=place: self._rename("Label", z["name"], lambda text, z=z: z.update(name=text)),
                        "Click to change it", 8)

    def _draw_top(self, p, w, h):
        across, items, gap = self.data["across"], self.zones[0]["items"], 12
        mid = min(h - 6, w * 0.52)
        side = (w - mid - 40) / 2
        size = (mid - 36 - gap * (across - 1)) / across
        first = QRectF(0, 0, side, h - 6)
        if items:
            self._stand(p, items[0], first, 1.25)
        else:
            raised(p, first, 16)
            write(p, first, "Your number one", 14, True, look.SOFT)
        raised(p, QRectF(side + 20, 0, mid, h - 6), 20)
        raised(p, QRectF(w - side, 0, side, h - 6), 20)
        top = (h - 6 - (size * across + gap * (across - 1))) / 2
        each = (h - 26) / across ** 2
        for n in range(across ** 2):
            x, y = side + 38 + n % across * (size + gap), top + n // across * (size + gap)
            self._place(p, 0, n, x, y, size)
            badge = QRectF(x + size * 0.95 - max(20, size * 0.21), y + size * 0.05, max(20, size * 0.21), max(20, size * 0.21))
            if n < len(items):
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(MEDALS[n] if n < 3 else look.CARD))
                p.drawEllipse(badge)
                write(p, badge, str(n + 1), max(11, int(badge.height() * 0.48)), True, "#1f2a5a" if n < 3 else look.TEXT)
            y = 10 + n * each
            write(p, QRectF(w - side + 10, y, 26, each), str(n + 1), min(14, int(each * 0.6)), True, look.SOFT)
            if n < len(items):
                face, left = min(46, each - 5), w - side + 42
                if face >= 26:
                    self._pic(p, items[n], left, y + (each - face) / 2, face)
                    left += face + 12
                write(p, QRectF(left, y, w - 12 - left, each), self.name(items[n]), min(14, int(each * 0.62)), True, None,
                      Qt.AlignVCenter | Qt.AlignLeft)

    def _lanes(self):
        """(how many places show, in how many rows): a long list only shows the next few empty ones."""
        have, count = len(self.zones[0]["items"]), self.data["count"]
        shown = min(count, max(10, have + (0 if self._picture else 4)))
        return shown, math.ceil(shown / 2)

    def _lane(self, p, area, n, key, dps=True, drag=True):
        """A numbered place: its picture, name and best DPS."""
        high, size = area.height(), area.height() - 16
        if key is None:
            draw_pressed(p, area, 12, look.TILE)
        else:
            raised(p, area)
        spot = QRectF(area.x() + 10, area.y() + (high - 46) / 2, 46, 46)
        if n < 3 and key is not None:
            lit(p, spot, MEDALS[n], 12)
        write(p, spot, str(n + 1), 19 if n < 99 else 15, True,
              ink(soft(MEDALS[n])) if n < 3 and key is not None else look.SOFT)
        if key is None:
            return
        self._pic(p, key, area.x() + 68, area.y() + 8, size, drag)
        left = area.x() + 68 + size + 16
        words = QRectF(left, area.y(), area.right() - left - 12, high)
        best = self.page.log_dps().get(original(key)) if dps else None
        if best:
            write(p, QRectF(left, area.center().y() - 23, words.width(), 24), self.name(key), 14, True, None, Qt.AlignVCenter | Qt.AlignLeft)
            write(p, QRectF(left, area.center().y() + 1, words.width(), 20), f"{best:,.0f} DPS in your log", 12, False, look.SOFT,
                  Qt.AlignVCenter | Qt.AlignLeft)
        else:
            write(p, words, self.name(key), 14, True, None, Qt.AlignVCenter | Qt.AlignLeft)

    def _draw_ranked(self, p, w, h):
        items, (shown, rows) = self.zones[0]["items"], self._lanes()
        wide = (w - 16) / 2
        for n in range(shown):
            area = QRectF(n // rows * (wide + 16), n % rows * NEXT, wide, LANE)
            self._lane(p, area, n, items[n] if n < len(items) else None)
            self._cell(area, 0, n)

    def _draw_rushmore(self, p, w, h):
        sky = QRectF(0, 0, w, h - 6)
        draw_shadow(p, sky, 20, 0.3)
        p.save()
        p.setClipPath(rounded(sky, 20, 20, 20, 20))
        top, low = ("#2c3a66", "#1c2340") if look.DARK else ("#cfe0fb", "#eef4ff")
        p.fillRect(sky, gradient((0, 0), (0, h), ((0, QColor(top)), (1, QColor(low)))))
        peaks = ((0, 0.72), (0.08, 0.5), (0.16, 0.56), (0.27, 0.2), (0.38, 0.27), (0.5, 0.06), (0.63, 0.22), (0.73, 0.15),
                 (0.84, 0.46), (0.92, 0.42), (1, 0.7))
        far, near = (("#4a5270", "#343a54"), ("#767d95", "#454b63")) if look.DARK else (("#c3cbdc", "#aab4ca"), ("#b0b8ca", "#8a93aa"))
        for shift, rise, (light, dark) in ((40, 0, far), (0, 26, near)):
            rock = QPainterPath()
            rock.addPolygon(QPolygonF([QPointF(0, h)] + [QPointF(x * w + shift, y * h + rise) for x, y in peaks] + [QPointF(w + 40, h)]))
            p.fillPath(rock, gradient((0, h * 0.1), (0, h), ((0, QColor(light)), (1, QColor(dark)))))
        items, size, gap = self.zones[0]["items"], min(200, w * 0.2), w * 0.022
        left, stone = (w - 4 * size - 3 * gap) / 2, QColor("#8d94aa" if look.DARK else "#a4acc0")
        for n in range(4):
            a = QRectF(left + n * (size + gap), (126, 100, 106, 132)[n], size, size * 1.12)
            head = QPainterPath()
            head.addRoundedRect(a, size * 0.42, size * 0.42)
            p.fillPath(head.translated(0, 7), QColor(0, 0, 0, 90))
            p.fillPath(head, stone if n < len(items) else QColor(look.mix(stone.name(), "#000000", 0.25)))
            tile = self.page.tile(items[n]) if n < len(items) else None
            if tile is not None and tile.source is not None:
                p.save()
                p.setClipPath(rounded(sky, 20, 20, 20, 20).intersected(head))
                look.put(p, QRectF(a.x() - size * 0.03, a.y() + size * 0.05, size * 1.06, size * 1.06), tile.source)
                p.fillPath(head, QColor(stone.red(), stone.green(), stone.blue(), 58))
                p.restore()
                self._spots.append((a, items[n], True))
            elif n >= len(items) and not self._picture:
                write(p, a, "+", 40, False, "#ffffff")
            p.setPen(QPen(QColor(255, 255, 255, 60), 2))
            p.setBrush(Qt.NoBrush)
            p.drawPath(head)
            if n < len(items):
                write(p, QRectF(a.x() - gap / 2, a.bottom() + 8, size + gap, 24), self.name(items[n]), 14, True,
                      "#ffffff" if look.DARK else "#1f2a5a")
            self._cell(a, 0, n)
        p.restore()

    def _draw_align(self, p, w, h):
        left, top, high = 92, 32, 134
        each = (w - left - 24) / 3
        for n, name in enumerate(self.data["cols"]):
            a = QRectF(left + n * (each + 12), 0, each, 26)
            write(p, a, name, 14, True, look.SOFT)
            self._click(a, lambda n=n: self._relabel("cols", n), "Click to change it", 8)
        for r, name in enumerate(self.data["rows"]):
            y = top + r * (high + 12)
            a = QRectF(0, y + high / 2 - 18, left - 8, 36)
            write(p, a.adjusted(4, 0, -4, 0), name, 14, True, look.SOFT, Qt.AlignVCenter | Qt.AlignRight)
            self._click(a, lambda n=r: self._relabel("rows", n), "Click to change it", 8)
            for c in range(3):
                n = r * 3 + c
                area, items = QRectF(left + c * (each + 12), y, each, high), self.zones[n]["items"]
                lit(p, area, CHART[r][c], 12, 0.45)
                self._cell(area, n, len(items))
                size, across = fitted(len(items), each - 20, high - 20, 88)
                lines = math.ceil(len(items) / across)
                for i, key in enumerate(items):
                    row, column = divmod(i, across)
                    in_row = min(across, len(items) - row * across)
                    self._pic(p, key, area.x() + (each - in_row * (size + 6) + 6) / 2 + column * (size + 6),
                              area.y() + (high - lines * (size + 6) + 6) / 2 + row * (size + 6), size)

    def _quad(self, w, h):
        """(the chart, its pictures' size, how many to a row when they're spread out)"""
        area = QRectF(34, 34, w - 68, h - 6 - 68)
        return area, *fitted(max(1, len(self.zones[0]["items"])), area.width() - 40, area.height() - 40, 74, 10)

    def _draw_quad(self, p, w, h):
        raised(p, QRectF(0, 0, w, h - 6), 20)
        q, size, across = self._quad(w, h)
        cx, cy = q.center().x(), q.center().y()
        for x, y, c in ((q.x(), q.y(), BLUE), (cx + 3, q.y(), GREEN), (q.x(), cy + 3, GREY), (cx + 3, cy + 3, ORANGE)):
            p.fillPath(rounded(look.snap(p, QRectF(x, y, q.width() / 2 - 3, q.height() / 2 - 3)), 12, 12, 12, 12), QColor(look.mix(look.TILE, c, 0.13)))
        p.setPen(QPen(QColor(look.mix(look.LINE, look.SOFT, 0.7)), 2))
        p.drawLine(QPointF(q.x(), cy), QPointF(q.right(), cy))
        p.drawLine(QPointF(cx, q.y()), QPointF(cx, q.bottom()))
        self._cell(q, 0, 0)
        items = self.zones[0]["items"]
        rows = math.ceil(len(items) / across)
        for n, key in enumerate(items):
            # (one brought from another type has no place yet: they're spread out in order)
            x, y = self.data["at"].setdefault(key, [(n % across + 0.5) / across, (n // across + 0.5) / max(1, rows)])
            self._pic(p, key, q.x() + x * (q.width() - size), q.y() + y * (q.height() - size), size)
        for n, (a, align) in enumerate(((QRectF(cx - 100, 5, 200, 26), Qt.AlignCenter), (QRectF(cx - 100, h - 37, 200, 26), Qt.AlignCenter),
                                        (QRectF(q.x() + 6, cy - 30, 150, 26), Qt.AlignVCenter | Qt.AlignLeft),
                                        (QRectF(q.right() - 156, cy - 30, 150, 26), Qt.AlignVCenter | Qt.AlignRight))):
            write(p, a.adjusted(6, 0, -6, 0), self.data["labels"][n], 13, True, look.SOFT, align)
            self._click(a, lambda n=n: self._relabel("labels", n), "Click to change it", 8)

    def _draw_face(self, p, w, h):
        middle = 210
        side, marks = (w - middle) / 2, self.data["marks"]
        for n, (x, mark, color) in enumerate(((0, ">", ORANGE), (w - side, "<", BLUE))):
            a = QRectF(x, 0, side, 48)
            lit(p, a, color, 12, 0.7)
            shade = ink(soft(color))
            write(p, a.adjusted(18, 0, -60, 0), self.data["sides"][n], 14, True, shade, Qt.AlignVCenter | Qt.AlignLeft)
            write(p, a.adjusted(18, 0, -18, 0), str(marks.count(mark)), 19, True, shade, Qt.AlignVCenter | Qt.AlignRight)
            self._click(a.adjusted(8, 7, -56, -7), lambda n=n: self._relabel("sides", n), "Click to change it", 9)
        even = marks.count("=")
        write(p, QRectF(side, 0, middle, 48), f"{even} even" if even else "", 13, True, look.SOFT)
        for r, mark in enumerate(marks):
            y = 60 + r * NEXT
            for right in (False, True):
                n = 2 * r + right
                area, items = QRectF(w - side if right else 0, y, side, LANE), self.zones[n]["items"]
                raised(p, area) if items else draw_pressed(p, area, 12, look.TILE)
                lost = mark == (">" if right else "<")
                p.setOpacity(0.5 if lost else 1)
                size = LANE - 16
                x = area.right() - size - 8 if right else area.x() + 8
                if items:
                    self._pic(p, items[0], x, y + 8, size)
                    words = area.adjusted(16, 0, -size - 24, 0) if right else area.adjusted(size + 24, 0, -16, 0)
                    write(p, words, self.name(items[0]), 14, True, None, Qt.AlignVCenter | (Qt.AlignRight if right else Qt.AlignLeft))
                else:
                    self._slot(p, x, y + 8, size)
                p.setOpacity(1)
                self._cell(area, n, 0)
            for k, sign in enumerate(">=<"):
                a = QRectF(side + 27 + k * 54, y + (LANE - 44) / 2, 46, 44)
                if sign == mark:
                    lit(p, a, YELLOW, 12, 0.7)
                elif self._picture:
                    continue
                else:
                    raised(p, a, 12)
                write(p, a, sign, 19, True, ink(soft(YELLOW)) if sign == mark else look.SOFT)
                self._click(a, lambda r=r, s=sign: self._mark(r, s), ("The left one", "Even", "The right one")[k], 12)

    def _mark(self, row, sign):
        marks = self.data["marks"]
        marks[row] = "" if marks[row] == sign else sign
        self.changed()

    # ----- a bracket -----
    def _bracket(self, w):
        """(the room each one of the first round gets, a box's height, how many rounds)"""
        count = self.data["count"]
        slot = {4: 120, 8: 72, 16: 60}.get(count, 52)
        return slot, slot - 12 if count > 4 else 60, round(math.log2(count))

    def entrant(self, level, n):
        """Who's nth in a round (0: the first), or None if it isn't decided."""
        if level == 0:
            items = self.zones[n]["items"]
            return items[0] if items else None
        side = self.data["won"].get(f"{level - 1}:{n}")
        return None if side is None else self.entrant(level - 1, 2 * n + side)

    def advance(self, level, n):
        """The nth of a round wins their match (again: takes it back). What followed from the other result goes."""
        if self.entrant(level, n) is None:
            return
        won, match, side = self.data["won"], n // 2, n % 2
        had = won.pop(f"{level}:{match}", None)
        if had is not None:  # (whoever had won is out of the later rounds)
            at, up = match, level + 1
            while won.get(f"{up}:{at // 2}") == at % 2:
                won.pop(f"{up}:{at // 2}")
                at, up = at // 2, up + 1
        if had != side:
            won[f"{level}:{match}"] = side
        self.changed()

    def _draw_bracket(self, p, w, h):
        slot, high, rounds = self._bracket(w)
        count, centre = self.data["count"], min(240, w * 0.2)
        wide = (w - centre) / (2 * (rounds - 1)) - 24
        top = max(0, (h - count / 2 * slot) / 2)

        def at(level, n):  # where the nth of a round is
            half = count >> (level + 1)
            right, n = n >= half, n % half
            x = level * (wide + 24)
            return QRectF(w - x - wide if right else x, top + (n + 0.5) * slot * 2 ** level - high / 2, wide, high), right

        lines = QPen(QColor(look.mix(look.LINE, look.SOFT, 0.5)), 2)
        for level in range(rounds - 1):
            for n in range(0, count >> level, 2):
                (a, right), (b, _) = at(level, n), at(level, n + 1)
                x1, turn = (a.x(), a.x() - 12) if right else (a.right(), a.right() + 12)
                end = (w + centre) / 2 if right else (w - centre) / 2
                if level < rounds - 2:
                    c, _ = at(level + 1, n // 2)
                    end = c.right() if right else c.x()
                middle = (a.center().y() + b.center().y()) / 2
                p.setPen(lines)
                p.drawPolyline([QPointF(x1, a.center().y()), QPointF(turn, a.center().y()), QPointF(turn, b.center().y()),
                                QPointF(x1, b.center().y())])
                p.drawLine(QPointF(turn, middle), QPointF(end, middle))
        for level in range(rounds - 1):
            for n in range(count >> level):
                area, _ = at(level, n)
                self._entrant(p, area, level, n)
        final = QRectF((w - centre) / 2, h / 2 - 140, centre, 280)
        raised(p, final, 20)
        outline(p, final, 18, soft(YELLOW))
        two = [self.entrant(rounds - 1, n) for n in (0, 1)]
        winner = self.entrant(rounds, 0)
        write(p, QRectF(final.x(), final.y() + 12, centre, 24), "Winner" if winner else "Final", 14, True, look.SOFT)
        if winner:
            size = min(150, centre - 40)
            self._pic(p, winner, final.center().x() - size / 2, final.y() + 48, size, drag=False)
            write(p, QRectF(final.x() + 10, final.y() + 58 + size, centre - 20, 28), self.name(winner), 16, True)
            again = QRectF(final.center().x() - 62, final.bottom() - 40, 124, 28)
            if not self._picture:
                pill(p, again, "Take it back")
                self._click(again, lambda: self.advance(rounds - 1, self.data["won"][f"{rounds - 1}:0"]), "", 14)
            return
        size = (centre - 36) / 2
        for n, key in enumerate(two):
            x = final.x() + 12 + n * (size + 12)
            a = QRectF(x, final.y() + 62, size, size)
            if key:
                self._pic(p, key, x, a.y(), size, drag=False)
                write(p, QRectF(x - 4, a.bottom() + 6, size + 8, 22), self.name(key), 12, True)
                self._click(a, lambda n=n: self.advance(rounds - 1, n), f"{self.name(key)} wins", size * 0.17)
            else:
                draw_pressed(p, a, size * 0.17, look.TILE)
        if not self._picture:
            write(p, QRectF(final.x() + 8, final.bottom() - 42, centre - 16, 24), "Click the winner" if all(two) else "Not decided yet",
                  13, True, look.HIGHLIGHT if all(two) else look.SOFT)

    def _entrant(self, p, area, level, n):
        """One of a match: its picture and name. A click makes it the winner."""
        key, high = self.entrant(level, n), area.height()
        side = self.data["won"].get(f"{level}:{n // 2}")
        if key is None:
            draw_pressed(p, area, 12, look.TILE)
            if level == 0 and not self._picture:
                write(p, area, "+", 19, False, look.SOFT)
        else:
            raised(p, area, 12)
            p.setOpacity(0.45 if side is not None and side != n % 2 else 1)
            size = high - 12
            named = area.width() - size - 24 >= 34
            self._pic(p, key, area.x() + 6 if named else area.center().x() - size / 2, area.y() + 6, size, drag=level == 0)
            if named:
                write(p, QRectF(area.x() + size + 15, area.y(), area.width() - size - 22, high), self.name(key), 13, True, None,
                      Qt.AlignVCenter | Qt.AlignLeft)
            p.setOpacity(1)
            if side == n % 2:
                outline(p, area, 11, look.HIGHLIGHT, 1.6)
            self._click(area, lambda: self.advance(level, n), f"{self.name(key)} wins", 11)
        if level == 0:
            self._cell(area, n, 0)

    # ----- a draft -----
    def turn(self):
        """(which pick is next, whose it is), or None when it's over."""
        n, players = len(self.zones[0]["items"]), len(self.data["players"])
        if n >= players * self.data["rounds"]:
            return None
        r, c = divmod(n, players)
        return n, c if r % 2 == 0 else players - 1 - c

    def pick(self, key):
        """A picture clicked in the grid under it: the draft's next pick."""
        if self.kind != "draft" or self.turn() is None:
            return
        if key in self.list["pool"]:
            self.list["pool"].remove(key)
        self.zones[0]["items"].append(key)
        self.changed()

    def _draw_draft(self, p, w, h):
        players, items = self.data["players"], self.zones[0]["items"]
        count = len(players)
        wide, turn = (w - (count - 1) * 14) / count, self.turn()
        for c, name in enumerate(players):
            a = QRectF(c * (wide + 14), 0, wide, 44)
            lit(p, a, PLAYERS[c], 12, 0.7)
            write(p, a.adjusted(8, 0, -8, 0), name, 14, True, ink(soft(PLAYERS[c])))
            self._click(a, lambda c=c: self._relabel("players", c), "Click to change the name", 12)
        for n in range(count * self.data["rounds"]):
            r, c = divmod(n, count)
            forth = r % 2 == 0
            c = c if forth else count - 1 - c
            area = QRectF(c * (wide + 14), 56 + r * NEXT, wide, LANE)
            done, on = n < len(items), turn is not None and turn[0] == n
            raised(p, area) if done else draw_pressed(p, area, 12, look.TILE)
            small = wide < 170
            number = QRectF(area.x() + 6, area.y() + (4 if small else 0), 26, 22 if small else LANE)
            write(p, number, str(n + 1), 13, True, look.SOFT)
            if done:
                size = LANE - 16 if not small else min(LANE - 16, wide - 44)
                self._pic(p, items[n], area.x() + 36, area.y() + (LANE - size) / 2, size, drag=False)
                if wide - size - 50 > 40:
                    write(p, QRectF(area.x() + size + 46, area.y(), wide - size - 54, LANE), self.name(items[n]), 14, True, None,
                          Qt.AlignVCenter | Qt.AlignLeft)
            elif on and not self._picture:
                write(p, QRectF(area.x() + 34, area.y(), wide - 40, LANE), "Picking now", 14, True, look.HIGHLIGHT, Qt.AlignVCenter | Qt.AlignLeft)
                outline(p, area, 14, look.HIGHLIGHT)
            if n % count != count - 1:
                chevron(p, area.right() + 7 if forth else area.x() - 7, area.center().y(), "right" if forth else "left", look.SOFT)

    # ----- the games that deal the pictures -----
    def ready(self):
        """Deal a game that hasn't started."""
        if self.kind in GAMES and self.data.get("queue") is None:
            self.start()

    def start(self):
        """Shuffle whoever's in it and begin again."""
        tiers, data = fresh(self.kind, {k: v for k, v in self.data.items() if k in ("group", "count")})
        keys = self.page.group(data["group"])
        random.shuffle(keys)
        self.list.update(tiers=tiers, data=data)
        if self.kind == "h2h":
            tiers[0]["items"], data["queue"] = keys[:1], keys[1:]
            data["hi"] = len(tiers[0]["items"])
        elif self.kind == "ktc":
            data["three"], data["queue"] = (keys[:3], keys[3:]) if len(keys) >= 3 else ([], keys)
        else:
            data["queue"] = keys
        self.changed()

    def _over_card(self, p, area, title, words):
        """What a finished game says."""
        raised(p, area, 16)
        write(p, QRectF(area.x() + 20, area.center().y() - 34, area.width() - 40, 34), title, 19, True)
        write(p, QRectF(area.x() + 20, area.center().y() + 4, area.width() - 40, 24), words, 13, False, look.SOFT)

    def _finished(self):
        """Whether a game has come to its result."""
        over = {"h2h": lambda: self.match() is None, "ktc": lambda: not self.data["three"], "blind": lambda: self.reveal() is None}
        return over[self.kind]() and any(z["items"] for z in self.zones)

    def match(self):
        """The two to choose between in a head to head (the new one, one already ranked), or None when it's over."""
        d = self.data
        return (d["queue"][0], self.zones[0]["items"][(d["lo"] + d["hi"]) // 2]) if d["queue"] else None

    def choose(self, new_one):
        """The new one is the better of the two, or isn't: it's halved each time where it can go, until that's one place."""
        two, d, ranking = self.match(), self.data, self.zones[0]["items"]
        if two is None:
            return
        was, middle = [d["lo"], d["hi"]], (d["lo"] + d["hi"]) // 2
        d["lo"], d["hi"] = (d["lo"], middle) if new_one else (middle + 1, d["hi"])
        placed = None
        if d["lo"] >= d["hi"]:
            placed = d["lo"]
            ranking.insert(placed, d["queue"].pop(0))
            d["lo"], d["hi"] = 0, len(ranking)
        d["past"].append([*was, placed])
        self.changed()

    def _matches(self):
        """(how many were played, about how many are left)"""
        d, have = self.data, len(self.zones[0]["items"])
        left = sum(math.ceil(math.log2(have + n + 1)) for n in range(len(d["queue"])))
        if d["queue"]:
            left += math.ceil(math.log2(d["hi"] - d["lo"] + 1)) - math.ceil(math.log2(have + 1))
        return len(d["past"]), max(0, left)

    def _draw_h2h(self, p, w, h):
        ranking, two = self.zones[0]["items"], self.match()
        if self._picture:
            return self._draw_result(p, w, ranking)
        side = max(210, w * 0.23)
        wide, high = (w - side - 36) / 2, h - 6
        played, left = self._matches()
        if two:
            pair = two if played % 2 == 0 else two[::-1]  # (the new one isn't always on the same side)
            for n, key in enumerate(pair):
                a = QRectF(n * (wide + 20), 0, wide, high)
                self._stand(p, key, a, 1.35, 22)
                pill(p, QRectF(a.center().x() - 60, a.bottom() - 48, 120, 32), "Pick", True)
                self._click(a, lambda new=key == two[0]: self.choose(new), f"Pick {self.name(key)}", 16)
            c = QRectF(wide + 10 - 32, high / 2 - 32, 64, 64)
            draw_shadow(p, c, 32, 0.6)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(look.ACCENT))
            p.drawEllipse(c)
            write(p, c, "VS", 19, True, look.ON_ACCENT)
        else:
            self._over_card(p, QRectF(0, 0, w - side - 16, high), "All ranked" if ranking else "Nobody to rank",
                            f"{len(ranking)} in {played} matches. Save PNG keeps the whole ranking." if ranking
                            else "Pick another group above.")
        x = w - side
        raised(p, QRectF(x, 0, side, high))
        write(p, QRectF(x + 16, 12, side - 32, 24), "Ranking so far" if two else "Ranking", 14, True, None, Qt.AlignVCenter | Qt.AlignLeft)
        write(p, QRectF(x + 16, 35, side - 32, 20), f"Match {played + 1}, about {left} to go" if two else f"{len(ranking)} ranked", 12, False,
              look.SOFT, Qt.AlignVCenter | Qt.AlignLeft)
        bar = QRectF(x + 16, 62, side - 32, 7)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(look.LINE))
        look.box(p, bar, 3.5)
        p.setBrush(QColor(look.ACCENT))
        bar.setWidth(max(7, bar.width() * played / max(1, played + left)))
        look.box(p, bar, 3.5)
        fit = int((high - 84) // 56)
        for n, key in enumerate(ranking[:fit if len(ranking) <= fit else fit - 1]):
            y = 80 + n * 56
            write(p, QRectF(x + 10, y, 26, 50), str(n + 1), 13, True, look.SOFT)
            self._pic(p, key, x + 40, y, 50, drag=False)
            write(p, QRectF(x + 102, y, side - 112, 50), self.name(key), 13, True, None, Qt.AlignVCenter | Qt.AlignLeft)
        if len(ranking) > fit:
            write(p, QRectF(x + 16, 80 + (fit - 1) * 56, side - 32, 50), f"and {len(ranking) - fit + 1} more", 13, False, look.SOFT)

    def _draw_result(self, p, w, keys):
        """A finished (or half finished) ranking, for the picture that's saved."""
        rows, wide = max(1, math.ceil(len(keys) / 2)), (w - 16) / 2
        for n, key in enumerate(keys):
            self._lane(p, QRectF(n // rows * (wide + 16), n % rows * NEXT, wide, LANE), n, key)

    def label(self, key, word):
        """Keep, trade or cut one of the three (0, 1, 2); each goes to one only. With all three given, the next three come."""
        d = self.data
        if d["marks"].get(key) == word:
            d["marks"].pop(key)
        else:
            d["marks"] = {k: m for k, m in d["marks"].items() if m != word}
            d["marks"][key] = word
        if len(d["marks"]) == 3:
            for k, m in d["marks"].items():
                self.zones[m]["items"].append(k)
            d["past"].append(d["three"])
            d["marks"] = {}
            d["three"], d["queue"] = (d["queue"][:3], d["queue"][3:]) if len(d["queue"]) >= 3 else ([], d["queue"])
        self.changed()

    def _draw_ktc(self, p, w, h):
        d, wide, high = self.data, (w - 40) / 3, 316
        words = (("Keep", GREEN), ("Trade", YELLOW), ("Cut", RED))
        for n, key in enumerate(d["three"]):
            a = QRectF(n * (wide + 20), 0, wide, high)
            self._stand(p, key, a, 1.4)
            mark = d["marks"].get(key)
            if mark is not None:
                outline(p, a, 16, soft(words[mark][1]), 3)
            each = (wide - 20) / 3
            for k, (word, color) in enumerate(words):
                b = QRectF(a.x() + k * (each + 10), high + 12, each, 42)
                lit(p, b, color, 12, 0.7) if mark == k else raised(p, b, 12)
                write(p, b, word, 14, True, ink(soft(color)) if mark == k else look.SOFT)
                self._click(b, lambda key=key, k=k: self.label(key, k), "", 12)
        if not d["three"]:
            over, done = len(d["queue"]), len(d["past"])
            self._over_card(p, QRectF(0, 0, w, high + 54), "That's everyone" if done else "Not enough to choose from",
                            (f"{done} rounds" + (f", with {over} left over" if over else "") + ". Save PNG keeps the result.") if done
                            else "Pick another group above.")
        y = high + 66
        raised(p, QRectF(0, y, w, 90))
        third = (w - 20) / 3
        for k, (word, color) in enumerate((("Kept", GREEN), ("Traded", YELLOW), ("Cut", RED))):
            x, items = 16 + k * third, self.zones[k]["items"]
            write(p, QRectF(x, y, 60, 90), word, 13, True, soft(color) if look.DARK else look.TEXT, Qt.AlignVCenter | Qt.AlignLeft)
            fit = max(1, int((third - 76) // 60))
            for n, key in enumerate(items[::-1][:fit if len(items) <= fit else fit - 1]):  # (the latest first)
                self._pic(p, key, x + 62 + n * 60, y + 18, 54, drag=False)
            if len(items) > fit:
                write(p, QRectF(x + 62 + (fit - 1) * 60, y, 54, 90), f"+{len(items) - fit + 1}", 14, True, look.SOFT)

    def reveal(self):
        """The one to place next in a blind ranking, or None when it's over."""
        return self.data["queue"][0] if self.data["queue"] and any(not z["items"] for z in self.zones) else None

    def put(self, n):
        key = self.reveal()
        if key is not None and not self.zones[n]["items"]:
            self.zones[n]["items"] = [self.data["queue"].pop(0)]
            self.changed()

    def _draw_blind(self, p, w, h):
        count, key = self.data["count"], self.reveal()
        placed = [z["items"][0] if z["items"] else None for z in self.zones]
        left = 0 if self._picture else min(360, w * 0.29)
        if not self._picture:
            a = QRectF(0, 0, left, h - 6)
            if key:
                self._stand(p, key, a, 1.2)
                pill(p, QRectF(14, 14, 128, 26), f"Reveal {sum(k is not None for k in placed) + 1} of {count}")
            else:
                self._over_card(p, a, "All placed" if any(placed) else "Nobody to place",
                                "Save PNG keeps the ranking." if any(placed) else "Pick another group above.")
            left += 20
        rows, wide = math.ceil(count / 2), (w - left - 12) / 2
        high = min(98, (h - 6) / rows - 10)
        for n, there in enumerate(placed):
            area = QRectF(left + n // rows * (wide + 12), n % rows * (high + 10), wide, high)
            self._lane(p, area, n, there, dps=False, drag=False)
            if there is None and key and not self._picture:
                on = self._pointed is not None and self._pointed == len(self._hot)
                write(p, area.adjusted(72, 0, -10, 0), f"Place {self.name(key)} here" if on else "Empty", 13, on,
                      look.HIGHLIGHT if on else look.SOFT, Qt.AlignVCenter | Qt.AlignLeft)
                self._click(area, lambda n=n: self.put(n), "", 14)

    # ----- buttons beside the title -----
    def controls(self):
        """[("pick", [(value, text)], which, what to do) or ("button", text, what to do, tooltip)]"""
        d, kind = self.data, self.kind
        groups = ("pick", GROUPS, d.get("group"), lambda g: (self.data.update(group=g), self.start()))
        again = ("button", "Start over", self.start, "Shuffle them and begin again")
        size = lambda name: lambda value: (resize(self.list, **{name: value}), self.page.board_resized())
        if kind == "pyramid":
            return [("pick", [(n, f"{n} levels") for n in range(3, 8)], d["levels"], size("levels"))]
        if kind == "grid":
            sizes = [[3, 3], [4, 3], [5, 2], [5, 3], [4, 4], [5, 4], [5, 5]]
            return [("pick", [(s, f"{s[0]} × {s[1]}") for s in sizes], d["size"], size("size"))]
        if kind == "top":
            return [("pick", [(n, f"Top {n * n}") for n in (3, 4, 5)], d["across"], size("across"))]
        log = ("button", "Fill from log", self.fill_from_log, "Your logged characters, by their highest DPS")
        if kind == "ranked":
            return [log, ("pick", [(n, f"Top {n}") for n in (10, 25, 50, 100)], d["count"], size("count"))]
        if kind == "bracket":
            return [log, ("button", "Clear results", lambda: (self.data["won"].clear(), self.changed()), "Play it again with the same ones"),
                    ("pick", [(n, f"{n} in it") for n in (4, 8, 16, 32)], d["count"], size("count"))]
        if kind == "h2h":
            return [("button", "Undo", self.undo, "Take back the last pick"), again, groups]
        if kind == "ktc":
            return [("button", "Undo", self.undo, "Take back the last three"), again, groups]
        if kind == "blind":
            return [again, ("pick", [(n, f"{n} places") for n in (5, 10, 16, 20)], d["count"], lambda n: (self.data.update(count=n), self.start())),
                    groups]
        if kind == "draft":
            names = lambda n: (self.data["players"] + [f"Player {i}" for i in range(len(self.data["players"]) + 1, 7)])[:n]
            return [("button", "Undo pick", self.undo, "Take back the last pick"),
                    ("pick", [(n, f"{n} players") for n in range(2, 7)], len(d["players"]),
                     lambda n: (resize(self.list, players=names(n)), self.page.board_resized())),
                    ("pick", [(n, f"{n} rounds") for n in (4, 6, 8, 10)], d["rounds"], size("rounds"))]
        if kind == "face":
            return [("button", "Remove row", lambda: self.data["rows"] > 1 and size("rows")(self.data["rows"] - 1), "Take the last row off"),
                    ("button", "+ Add row", lambda: size("rows")(self.data["rows"] + 1), "Another row, at the bottom")]
        return []

    def undo(self):
        d = self.data
        if self.kind == "draft":
            if self.zones[0]["items"]:
                self.list["pool"].insert(0, self.zones[0]["items"].pop())
        elif not d.get("past"):
            return
        elif self.kind == "h2h":
            lo, hi, placed = d["past"].pop()
            if placed is not None:
                d["queue"].insert(0, self.zones[0]["items"].pop(placed))
            d["lo"], d["hi"] = lo, hi
        else:
            d["queue"] = d["three"] + d["queue"]
            d["three"], d["marks"] = d["past"].pop(), {}
            for place in self.zones:
                place["items"] = [k for k in place["items"] if k not in d["three"]]
        self.changed()

    def fill_from_log(self):
        """The logged characters by their highest DPS, as many as fit (in a bracket, seeded so)."""
        items = self.items()
        best = [k for k in self.page.log_dps() if k in items]
        if not best:
            self.page.message.emit("Log a character's damage first, on the DPS Log.")
            return
        if self.kind == "bracket":
            self.data["won"].clear()
        for place in self.zones:
            place["items"] = []
        fill(self.kind, self.zones, self.data, best)
        self.page.board_resized()

    # ----- labels -----
    def _rename(self, title, text, keep):
        dialog = RenameDialog(title, text, self.page)
        if dialog.exec() and dialog.text():
            keep(dialog.text())
            self.changed()

    def _relabel(self, what, n):
        names = self.data[what]
        self._rename("Name" if what in ("players", "sides") else "Label", names[n], lambda text: names.__setitem__(n, text))

    def _edit_place(self, place):
        self.page.edit_place(place)

    # ----- the mouse -----
    def _find(self, pos, places):
        """The last of some places drawn at a point (the one on top)."""
        k = self.scale()
        at = QPointF(pos.x() / k, pos.y() / k)
        return next((n for n in range(len(places) - 1, -1, -1) if places[n][0].contains(at)), None)

    def mouseMoveEvent(self, event):
        pos = event.position()
        if self._press is not None and event.buttons() & Qt.LeftButton:
            start, key = self._press
            if key and (pos - start).manhattanLength() >= QApplication.startDragDistance():
                self._press = None
                self._drag(key)
            return
        n = self._find(pos, self._hot)
        spot = self._find(pos, self._spots)
        held = n is None and spot is not None and self._spots[spot][2]
        self.setCursor(Qt.PointingHandCursor if n is not None else Qt.OpenHandCursor if held else Qt.ArrowCursor)
        if n != self._pointed:
            self._pointed = n
            self.update()

    def leaveEvent(self, _event):
        if self._pointed is not None:
            self._pointed = None
            self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            spot = self._find(event.position(), self._spots)
            self._press = event.position(), self._spots[spot][1] if spot is not None and self._spots[spot][2] else None

    def mouseReleaseEvent(self, event):
        press, self._press = self._press, None
        if press is None or event.button() != Qt.LeftButton:
            return
        n = self._find(event.position(), self._hot)
        if n is not None and n == self._find(press[0], self._hot):
            self._pointed = None
            self._hot[n][1]()

    def keyPressEvent(self, event):
        new = {Qt.Key_Left: 0, Qt.Key_Right: 1}.get(event.key())
        if self.kind == "h2h" and new is not None and self.match():
            self.choose(new == self._matches()[0] % 2)
        else:
            super().keyPressEvent(event)

    def event(self, event):
        if event.type() == QEvent.ToolTip:
            n, spot = self._find(event.pos(), self._hot), self._find(event.pos(), self._spots)
            words = self._hot[n][2] if n is not None and self._hot[n][2] else self.name(self._spots[spot][1]) if spot is not None else ""
            QToolTip.showText(event.globalPos(), words, self)
            return True
        return super().event(event)

    def _drag(self, key):
        tile = self.page.tile(key)
        if tile is None:
            return
        drag, data = QDrag(self), QMimeData()
        data.setData(MIME, key.encode())
        drag.setMimeData(data)
        if tile.source is not None:
            size = round(self.page.base_size())
            drag.setPixmap(self.page.draw(tile, key[0], size, self.devicePixelRatioF()))
            drag.setHotSpot(QPoint(size // 2, size // 2))
        self.page.drag_started(tile)
        dropped = drag.exec(Qt.MoveAction) != Qt.IgnoreAction
        self.page.drag_ended(tile, dropped)

    def dragEnterEvent(self, event):
        if event.mimeData().hasFormat(MIME):
            event.acceptProposedAction()

    def dragMoveEvent(self, event):
        self.page._edge_scroll()
        n = None if self.kind == "draft" else self._find(event.position(), self._cells)
        if n != self._over:
            self._over = n
            self.update()
        event.acceptProposedAction() if n is not None or self.kind == "draft" and self.turn() else event.ignore()

    def dragLeaveEvent(self, _event):
        self._over = None
        self.update()

    def dropEvent(self, event):
        key = bytes(event.mimeData().data(MIME)).decode()
        cell, self._over = self._over, None
        event.acceptProposedAction()
        if self.kind == "draft":
            self.pick(key)
        elif cell is not None:
            _, n, index = self._cells[cell]
            if self.kind == "quad":
                k = self.scale()
                q, size, _ = self._quad(self.width() / k, self.height() / k)
                self.data["at"][key] = [max(0.0, min(1.0, (at / k - start - size / 2) / (room - size))) for at, start, room in (
                    (event.position().x(), q.x(), q.width()), (event.position().y(), q.y(), q.height()))]
            self.place(key, n, index)

    def place(self, key, n, index):
        """Put a picture somewhere. In a place that takes only so many, one that's already there swaps with it (or goes back
        to the grid, when it comes from there); a ranking makes room for it."""
        room, items, pool = most(self.kind, n, self.data), self.zones[n]["items"], self.list["pool"]
        source = next((z for z in self.zones if key in z["items"]), None)
        if index < len(items) and items[index] == key and self.kind != "quad":
            return
        if room is None or self.kind == "ranked":
            if source is not None:
                source["items"].remove(key)
            elif key in pool:
                pool.remove(key)
            if self.kind == "quad":
                index = len(items)  # (the last one dropped is on top)
            items.insert(min(index, len(items)), key)
            if room is not None and len(items) > room:
                pool.insert(0, items.pop())
        elif index < len(items):
            other = items[index]
            if source is not None:
                source["items"][source["items"].index(key)] = other
            else:
                if key in pool:
                    pool.remove(key)
                pool.insert(0, other)
            items[index] = key
        else:
            if source is not None:
                source["items"].remove(key)
            elif key in pool:
                pool.remove(key)
            items.append(key)
        self.changed()
