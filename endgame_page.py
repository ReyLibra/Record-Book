"""End Game page: Spiral Abyss, Stygian Onslaught and Imaginarium Theater, one at a time.

Each opens on what's live now, with how long it has left. "View all" lists every past one,
and the upcoming ones (dates To Be Decided, line-ups from the test server) when unreleased content is
shown in Settings. Dates are in the chosen server's time.
"""

from datetime import timedelta

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import (QAbstractButton, QFrame, QHBoxLayout, QLabel, QScrollArea, QSizePolicy, QToolTip, QVBoxLayout,
                               QWidget)

import endgame
import gamedata
import look
import servers
from database_parts import Columns, LongText, link, prose
from depth import (OwnHeights, DeepCard as Card, DeepFolder, Ground, Meter, PageGround, PressedBox, Raised, RaisedPanel, clear,
                   draw_lit, gradient, settle)
from dialogs import Popup
from look import Combo, Elided, FileTabs, Panel, Picture, Segments, label, rounded
from widgets import clear_layout

MODES = [("abyss", "Spiral Abyss"), ("stygian", "Stygian Onslaught"), ("theater", "Imaginarium Theater")]
TINTS = {"abyss": "ELECTRO", "stygian": "HYDRO", "theater": "GEO"}  # each mode's folder takes an element's colour
FLOORS = [9, 10, 11, 12]
ENDING_SOON_DAYS = 7  # with this little time left, it's highlighted (as on Home)
WIDE = 1700  # a page this wide (a maximized window) has larger pictures and words
NARROW = 1000  # a page narrower than this gives its banner's pictures less room, and puts the Theater's note under its characters
BANNER = {"abyss": 178, "stygian": 132, "theater": 196}  # its height, at least
MONSTER, MONSTER_WIDE, ACT_MONSTER, FACE = 76, 112, 60, 56  # pictures: an Abyss opponent, a Theater one, a character
BOSS_ART = 170  # a Stygian opponent's picture height
TLDR_SHOWN = 2  # points of stygian.moe's notes before "Show more"


def date_text(day):
    return f"{day:%b} {day.day}, {day.year}"


def entry_title(mode, entry):
    if mode == "theater":
        return f"Season {entry['season']}"
    if mode == "stygian":
        return f"{entry['name']}  ·  {entry['version']}" if not entry["name"].startswith("Version") else entry["name"]
    return entry["name"]


def live_entry(entries):
    """What's running now. The data can list a test entry with no name of its own over the same dates as the real
    one, so a named one is preferred."""
    live = [e for e in entries if e.get("status") == "live"]
    return next((e for e in live if e.get("name") != "Unnamed Moon"), live[0] if live else None)


def dates(entry, server):
    """'Oct 16, 2026 – Nov 16, 2026', or TBD for one that hasn't started (its dates are placeholders)."""
    if entry.get("status") == "upcoming":
        return "TBD"
    return f"{date_text(entry['start'])} – {date_text(entry['end'] + timedelta(seconds=1))}"


# ---------- pieces ----------
class Banner(Raised, QWidget):
    """What's shown: its name, dates and time left (laid out in it by the page), with who's in it at its end, each in a
    slanted panel."""

    shadow_radius, shadow_strength = 16, 1.0
    LEAN, GAP = 30, 5

    def __init__(self, tint, people, share, high, caption=""):
        """people: [(picture, element, name, whether it's shown whole)]; share: how much of the width they get;
        caption: what they are, which also writes their names under them."""
        super().__init__()
        base = look.panel(tint)
        self._color = look.mix(base, "#000000", 0.18) if look.DARK else look.mix(base, "#ffffff", 0.35)
        self._people, self._share, self._high, self._caption = people, share, high, caption
        self._pictures, self._drawn = [None] * len(people), None
        self.setAccessibleName(", ".join([caption] * bool(caption) + [name for _, _, name, _ in people]))
        for n, (url, *_) in enumerate(people):
            def loaded(pm, n=n):
                self._pictures[n], self._drawn = pm, None
                self.update()

            if url:
                gamedata.load_pixmap(url, loaded)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if event.size().width() != event.oldSize().width():  # (as tall as its words need at this width)
            self.setFixedHeight(max(self._high, self.layout().totalHeightForWidth(self.width())))

    def _panels(self):
        """(where the pictures start, how wide each one's panel is)."""
        start = self.width() * (1 - self._share)
        return start, (self.width() - start + self.LEAN - 4) / max(1, len(self._people))

    def event(self, event):
        if event.type() == QEvent.ToolTip and self._people:
            start, each = self._panels()
            lean = self.LEAN * (1 - event.pos().y() / max(1, self.height()))
            n = int((event.pos().x() - lean - start) // each)
            QToolTip.showText(event.globalPos(), self._people[n][2] if 0 <= n < len(self._people) else "", self)
            return True
        return super().event(event)

    def paintEvent(self, _event):
        ratio = self.devicePixelRatioF()
        w, h = look.extent(self)
        key = w, h, ratio
        if self._drawn is None or self._drawn[0] != key:
            picture = look.canvas(w, h, ratio)
            p = look.painter(picture)
            self._draw(p)
            p.end()
            self._drawn = key, picture
        p = QPainter(self)
        look.paste(p, self._drawn[1])
        p.end()

    def _draw(self, p):
        area, color = look.whole_of(p), self._color
        w, h = area.width(), area.height()
        shape = rounded(area, 16, 16, 16, 16)
        p.setClipPath(shape)
        p.fillRect(area, gradient((0, 0), (0, h), ((0, QColor(look.mix(color, "#ffffff", 0.05))),
                                                  (1, QColor(look.mix(color, "#000000", 0.12 if look.DARK else 0.03))))))
        if self._people:
            start, each = self._panels()
            lean, gap = self.LEAN, self.GAP
            for n, (_url, element, _name, whole) in enumerate(self._people):
                x = start + n * each
                panel = QPainterPath()
                panel.addPolygon(QPolygonF([QPointF(x + lean, 0), QPointF(x + each + lean - gap, 0), QPointF(x + each - gap, h),
                                            QPointF(x, h)]))
                panel.closeSubpath()
                p.save()
                p.setClipPath(shape.intersected(panel))
                low = look.panel(element)
                top = look.mix(look.colour(element), "#ffffff", 0.08 if look.DARK else 0.4)
                p.fillRect(area, gradient((0, 0), (0, h), ((0, QColor(look.mix(low, top, 0.55))), (1, QColor(low)))))
                pm = self._pictures[n]
                if pm is not None:
                    high = max(each + lean + 6, h * (0.98 if whole else 1.02))
                    wide = high * pm.width() / pm.height() if whole else high
                    look.put(p, QRectF(x + (each + lean - gap - wide) / 2, (h - high) * (0.5 if whole else 0.35), wide, high), pm)
                dark = 150 if self._caption else 90 if look.DARK else 30
                p.fillRect(area, gradient((0, 0), (0, h), ((0.55, clear("#000000", 0)), (1, clear("#000000", dark)))))
                p.restore()
            p.fillRect(area, gradient((start - 10, 0), (start + each * 1.15, 0), (
                (0, clear(color, 255)), (0.25, clear(color, 150)), (0.8, clear(color, 0)))))
            if self._caption:
                self._write(p, start, each, w, h)
        p.setClipping(False)
        edge = gradient((0, 0), (0, h), ((0, clear("#ffffff", 70)), (1, clear("#ffffff", 22))))
        look.edge(p, area, 16, edge)

    def _write(self, p, start, each, w, h):
        """Their names, and what they are."""
        room = each - self.GAP - 2
        for n, (_url, _element, name, _whole) in enumerate(self._people):
            last = n == len(self._people) - 1
            place = QRectF(start + n * each + 1, h - 24, room - (self.LEAN * 0.4 if last else 0), 17)  # (the corner's round)
            for pixels in (12, 11, 10):
                p.setFont(look.font(pixels, bold=True))
                if p.fontMetrics().horizontalAdvance(name) <= place.width():
                    break
            words = p.fontMetrics().elidedText(name, Qt.ElideRight, int(place.width()))
            p.setPen(QColor(0, 0, 0, 170))
            p.drawText(place.translated(0, 1), Qt.AlignCenter, words)
            p.setPen(QColor("#ffffff"))
            p.drawText(place, Qt.AlignCenter, words)
        p.setFont(look.font(12, bold=True))
        wide = p.fontMetrics().horizontalAdvance(self._caption) + 22
        box = QRectF(w - wide - 12, 11, wide, 22)
        p.setPen(Qt.NoPen)
        p.setBrush(clear(look.CARD, 225))
        look.box(p, box, 12)
        p.setPen(QColor(look.TEXT))
        p.drawText(box, Qt.AlignCenter, self._caption)


def moonlight():
    """(the Lunar stages' colour, for what's drawn in it; the one their cards are tinted with)."""
    return ("#a9bcf7", "#6d8bff") if look.DARK else ("#4d62c9", "#5e79f0")


def draw_crescent(p, x, y, size, color):
    moon, bite = QPainterPath(), QPainterPath()
    moon.addEllipse(QRectF(x, y, size, size))
    bite.addEllipse(QRectF(x + size * 0.34, y - size * 0.1, size * 0.88, size * 0.88))
    p.fillPath(moon.subtracted(bite), QColor(color))


class Crescent(QWidget):
    def __init__(self, size):
        super().__init__()
        self.setFixedSize(size, size)

    def paintEvent(self, _event):
        p = look.painter(self, smooth=False)
        draw_crescent(p, 1, 1, self.width() - 3, moonlight()[0])
        p.end()


class LunarCard(Card):
    """A Lunar stage: a card in moonlight."""

    shadow_strength = 0.5

    def paintEvent(self, _event):
        p = look.painter(self, smooth=False)
        area, (light, tint) = look.snap(p, self.rect()), moonlight()
        draw_lit(p, area, 12, look.mix(look.CARD, tint, 0.27 if look.DARK else 0.14), 0.35)
        p.setClipPath(rounded(area, 12, 12, 12, 12))
        p.setOpacity(0.1)
        draw_crescent(p, area.width() - 170, area.height() - 165, 210, light)
        p.end()


class LunarSection(Ground, Raised, QWidget):
    """The hardest difficulty's extra stages, apart from the acts."""

    def __init__(self, cards, note):
        super().__init__()
        v = look.vbox(self, (16, 13, 16, 16), 12)
        head = look.hbox(spacing=10)
        head.addWidget(Crescent(20))
        head.addWidget(label("Lunar stages", "LkHeading"))
        head.addWidget(Elided(note), 1)
        v.addLayout(head)
        v.addWidget(Columns(cards, 300, min(2, len(cards))))

    def paintEvent(self, event):
        p = look.painter(self, smooth=False)
        area, (light, tint) = look.snap(p, self.rect()), moonlight()
        color = look.mix(look.PAGE if look.DARK else "#ffffff", tint, 0.17 if look.DARK else 0.24)
        p.fillPath(rounded(look.snap(p, area), 16, 16, 16, 16), gradient((0, 0), (area.width(), 0), ((0, QColor(look.mix(color, light, 0.12))),
                                                                                      (1, QColor(color)))))
        p.setPen(QPen(clear(light, 110), 1))
        p.setBrush(Qt.NoBrush)
        look.box(p, area.adjusted(0.5, 0.5, -0.5, -0.5), 15.5)
        self.draw_shadows(p, event.rect())
        p.end()


class Portrait(QWidget):
    """A character's portrait with their element in the corner and their name under it."""

    def __init__(self, info):
        super().__init__()
        self._name = info.name
        self.setFixedSize(FACE + 10, FACE + 20)
        self.setToolTip(info.name)
        self._face, self._symbol = look.tile_pixmap(None, FACE, 12), None
        gamedata.load_pixmap(info.icon, self._loaded)
        look.element_symbol(info.element, 26, self._symbol_loaded)

    def _loaded(self, pm):
        if pm is not None:
            self._face = look.tile_pixmap(pm, FACE, 12)
            self.update()

    def _symbol_loaded(self, pm):
        self._symbol = pm
        self.update()

    def paintEvent(self, _event):
        p = look.painter(self)
        look.put(p, QRectF(5, 0, FACE, FACE), self._face)
        if self._symbol is not None:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(look.CARD))
            p.drawEllipse(QRectF(8, 3, 19, 19))
            look.put(p, QRectF(11, 6, 13, 13), self._symbol)
        p.setPen(QColor(look.TEXT))
        for pixels in (12, 11, 10):
            p.setFont(look.font(pixels, bold=True))
            if p.fontMetrics().horizontalAdvance(self._name) <= self.width():
                break
        p.drawText(QRectF(0, FACE + 2, self.width(), 17), Qt.AlignCenter,
                   p.fontMetrics().elidedText(self._name, Qt.ElideRight, self.width()))
        p.end()


def _busy_part(image):
    """Where the drawing is in a picture with see-through edges, as shares of its size (left, top, right, bottom)."""
    small = image.scaled(72, 72, Qt.IgnoreAspectRatio, Qt.FastTransformation).convertToFormat(QImage.Format_Alpha8)
    data, line = bytes(small.constBits()), small.bytesPerLine()
    solid = [(x, y) for y in range(72) for x in range(72) if data[y * line + x] > 60]
    if not solid:
        return 0, 0, 1, 1
    xs, ys = [x for x, _ in solid], [y for _, y in solid]
    return min(xs) / 72, min(ys) / 72, (max(xs) + 1) / 72, (max(ys) + 1) / 72


class BossArt(QWidget):
    """A Stygian opponent's picture across the top of its card."""

    def __init__(self, url):
        super().__init__()
        self.setFixedHeight(BOSS_ART)
        self._pm, self._busy, self._shown = None, None, None
        if url:
            gamedata.load_pixmap(url, self._loaded)

    def _loaded(self, pm):
        if pm is not None:
            self._pm, self._busy, self._shown = pm, _busy_part(pm.toImage()), None
            self.update()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._shown = None

    def _fitted(self):
        """The drawn part, as wide as the card; its upper part when it's taller."""
        if self._shown is None:
            w, h = self._pm.width(), self._pm.height()
            left, top, right, bottom = self._busy
            x, y, wide, tall = left * w, top * h, (right - left) * w, (bottom - top) * h
            need = wide * self.height() / max(1, self.width())
            if need < tall:
                y, tall = y + (tall - need) * 0.15, need
            ratio = self.devicePixelRatioF()
            self._shown = self._pm.copy(round(x), round(y), round(wide), round(tall)).scaled(
                round(self.width() * ratio), round(self.height() * ratio), Qt.KeepAspectRatio, Qt.SmoothTransformation)
            self._shown.setDevicePixelRatio(ratio)
        return self._shown

    def paintEvent(self, _event):
        p = look.painter(self, smooth=False)
        area = look.snap(p, self.rect())
        p.setClipPath(rounded(area, 12, 12, 0, 0))
        back = QLinearGradient(area.topLeft(), area.bottomLeft())
        back.setColorAt(0, QColor("#31477d"))
        back.setColorAt(1, QColor("#1b2750"))
        p.fillRect(area, back)
        if self._pm is not None:
            shown = self._fitted()
            size = shown.deviceIndependentSize()
            look.paste(p, shown, (self.width() - size.width()) / 2, self.height() - size.height())
        p.end()


class Fold(QWidget):
    """A titled box that opens to show its text."""

    def __init__(self, title, rich, color, opened, on_toggle):
        super().__init__()
        v = look.vbox(self, 0)
        box = PressedBox(color, 12)
        v.addWidget(box)
        inside = look.vbox(box, 0, 0)
        self.head = _FoldHead(title)
        self.head.clicked.connect(self._toggle)
        inside.addWidget(self.head)
        self.text = prose(rich)
        self.text.setContentsMargins(14, 0, 14, 13)
        inside.addWidget(self.text)
        self._on_toggle = on_toggle
        self._set(opened)

    def _set(self, opened):
        self.head.opened = opened
        self.head.update()
        self.text.setVisible(opened)

    def _toggle(self):
        self._set(not self.head.opened)
        self._on_toggle(self.head.opened)


class _FoldHead(look.Lit, QAbstractButton):
    def __init__(self, title):
        super().__init__()
        self.setText(title)
        self.setToolTip(title)
        self.setFixedHeight(38)
        self.setCursor(Qt.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.opened = False

    def paintEvent(self, _event):
        p = look.painter(self, smooth=False)
        active = self.underMouse() or self.hasFocus()
        if self.hasFocus():
            p.setPen(QPen(QColor(look.HIGHLIGHT), 1.5))
            look.box(p, look.snap(p, self.rect()).adjusted(1, 1, -1, -1), 11)
        p.setPen(QColor(look.TEXT))
        p.setFont(look.font(13, bold=True))
        room = self.width() - 50
        p.drawText(QRectF(14, 0, room, self.height()), Qt.AlignVCenter,
                   p.fontMetrics().elidedText(self.text(), Qt.ElideRight, room))
        look.chevron(p, self.width() - 20, self.height() / 2, "up" if self.opened else "down",
                     look.HIGHLIGHT if active else look.SOFT)
        p.end()


def _monster_picture(monster, size):
    picture = Picture(endgame.monster_icon(monster.get("icon")), size, round(size * 0.2))
    picture.setToolTip(monster.get("name", ""))
    return picture


def _wrapped(text, style):
    words = label(text, style)
    words.setWordWrap(True)
    return words


class EntryRow(look.Lit, QAbstractButton):
    """An Abyss, Stygian or Theater entry in the list of all of them."""

    def __init__(self, mode, entry, server, current):
        super().__init__()
        self.current, self._live = current, entry["status"] == "live"
        self._title = entry_title(mode, entry).replace("  ·  ", ", ")
        self._pill = "Live" if self._live else "Testing" if entry["status"] == "upcoming" else ""
        self._when = "Dates to be decided" if entry["status"] == "upcoming" else dates(entry, server).replace(" – ", " to ")
        self._back = look.row(TINTS[mode]) if self._live else look.TILE
        self._symbols = [None] * len(entry.get("elements") or [])  # a Theater season's three
        for n, element in enumerate(entry.get("elements") or []):
            def loaded(pm, n=n):
                self._symbols[n] = pm
                self.update()

            look.element_symbol(element, 40, loaded)
        self.setFixedHeight(44)
        self.setCursor(Qt.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.setAccessibleName(f"{self._title}, {self._when}")
        self.setToolTip(", ".join(gamedata.pretty(e) for e in entry.get("elements") or []))

    def paintEvent(self, _event):
        p = look.painter(self)
        area, middle = look.snap(p, self.rect()), self.height() / 2
        active = self.underMouse() or self.hasFocus()
        p.setPen(QPen(QColor(look.HIGHLIGHT), 2 if self.current else 1) if self.current or active else Qt.NoPen)
        p.setBrush(QColor(self._back))
        look.box(p, area.adjusted(1, 1, -1, -1), 12)
        p.setFont(look.font(13))
        date_room = p.fontMetrics().horizontalAdvance(self._when) + 6
        p.setPen(QColor(look.SOFT))
        p.drawText(area.adjusted(0, 0, -16, 0), Qt.AlignVCenter | Qt.AlignRight, self._when)
        p.setFont(look.font(14, bold=True))
        extra = len(self._symbols) * 26 + (76 if self._pill else 0)
        title = p.fontMetrics().elidedText(self._title, Qt.ElideRight, int(self.width() - 40 - date_room - extra))
        p.setPen(QColor(look.TEXT))
        p.drawText(area.adjusted(16, 0, 0, 0), Qt.AlignVCenter, title)
        x = 16 + max(p.fontMetrics().horizontalAdvance(title), 74 if self._symbols else 0) + 14
        for symbol in self._symbols:
            if symbol is not None:
                look.put(p, QRectF(x, middle - 10, 20, 20), symbol)
            x += 26
        if self._pill:
            p.setFont(look.font(12, bold=True))
            box = QRectF(x + 4, middle - 11, p.fontMetrics().horizontalAdvance(self._pill) + 24, 22)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(look.ACCENT if self._live else look.CARD))
            look.box(p, box, 12)
            p.setPen(QColor(look.ON_ACCENT if self._live else look.HIGHLIGHT))
            p.drawText(box, Qt.AlignCenter, self._pill)
        p.end()


class AllEntriesDialog(Popup):
    """Every Abyss / Stygian / Theater entry, newest first: click one to open it."""

    def __init__(self, mode, entries, server, current, parent=None):
        super().__init__(parent, f"All {dict(MODES)[mode]}" + (" seasons" if mode == "theater" else ""), 560, 640)
        self.body.setContentsMargins(24, 18, 14, 14)  # (the scrollbar is beyond the rows)
        self.chosen = None
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        host = QWidget()
        column = look.vbox(host, (0, 0, 4, 8), 6)
        self.rows = []
        for entry in reversed(entries):
            row = EntryRow(mode, entry, server, entry is current)
            row.clicked.connect(lambda _=False, e=entry: self._pick(e))
            column.addWidget(row)
            self.rows.append(row)
        column.addStretch()
        scroll.setWidget(host)
        self.body.addWidget(scroll, 1)
        shown = next((r for r in self.rows if r.current), None)
        if shown is not None:
            QTimer.singleShot(0, self, lambda: scroll.ensureWidgetVisible(shown))

    def _pick(self, entry):
        self.chosen = entry
        self.accept()


class EndGamePage(look.Page):
    message = Signal(str)
    server_changed = Signal(str)
    mode_changed = Signal(str)
    loaded = Signal()  # the schedules are in (or their live entries changed): Home's timers follow

    def __init__(self, store):
        super().__init__()
        self.store = store
        self.index = None
        self.full_index = None
        self.server = store.get_setting("server", servers.DEFAULT)
        self.show_upcoming = bool(store.get_setting("show_unreleased", False))
        self.mode = store.get_setting("endgame_mode", "abyss")
        self.data = None  # {"abyss": [...], ...} once loaded
        self.selected = {}  # mode -> entry shown
        self.floor = 12
        self.level = {"stygian": "Dire", "theater": None}  # Theater: its hardest by default
        self._details = {}  # (mode, id) -> detail
        self._loading = False
        self._early = None  # the schedules, when they came in before the game data
        self.moe = {}  # stygian.moe's current bosses: {name: {"url", "tldr"}}
        self._stygian_level = None
        self._folds = {}  # the Stygian mechanics and notes opened or closed by hand (on a wide page they start open)
        self._narrow = self._wide = False

        v = look.vbox(self, (24, 6, 14, 0), 0)
        top = look.hbox(margins=(0, 0, 10, 0), spacing=12)  # (the scrollbar is beyond this)
        top.addWidget(label("End Game", "LkHeading"))
        self.note = Elided()
        top.addWidget(self.note, 1)
        self.all_button = look.push_button("View all", "LkTile", self._view_all,
                                           "Every past one (and the upcoming ones when unreleased content is shown)")
        top.addWidget(self.all_button)
        self.server_box = Combo()
        for name, _offset in servers.SERVERS:
            self.server_box.addItem(f"Server: {name}", name)
        self.server_box.setCurrentIndex(max(0, self.server_box.findData(self.server)))
        self.server_box.setToolTip("Dates and timers follow this server's clock")
        self.server_box.activated.connect(lambda n: self._server_picked(self.server_box.itemData(n)))
        top.addWidget(self.server_box)
        v.addLayout(top)
        v.addSpacing(12)
        tabs = look.hbox(margins=(0, 0, 10, 0))
        self.tabs = FileTabs()
        self.tabs.picked.connect(lambda n: self.set_mode(MODES[n][0]))
        tabs.addWidget(self.tabs)
        v.addLayout(tabs)

        self.scroll = look.scroll_area()
        self.content = PageGround()
        page = look.vbox(self.content, (0, 0, 0, 20))
        self.folder = DeepFolder(look.CARD)
        page.addWidget(self.folder, 1)
        self.body = look.vbox(self.folder, (18, 18, 18, 18), 14)
        self.scroll.setWidget(self.content)
        v.addWidget(self.scroll, 1)
        self._show_tabs()
        self.body.addWidget(label("Loading…"))
        self.body.addStretch()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        narrow, wide = self.width() < NARROW, self.width() >= WIDE
        if (narrow, wide) != (self._narrow, self._wide):
            self._narrow, self._wide = narrow, wide
            if self.data is not None:
                QTimer.singleShot(0, self._render)

    def _show_tabs(self):
        n = next((i for i, (key, _) in enumerate(MODES) if key == self.mode), 0)
        color = self._color()
        self.tabs.set_tabs([text for _, text in MODES], n, color)
        self.folder.set_look(color, FileTabs.UNDER)

    def _color(self):
        return look.row(TINTS.get(self.mode, "ELECTRO"))

    # ----- outside -----
    def set_index(self, index):
        self.index = index
        if self._early is not None:
            early, self._early = self._early, None
            self._loaded(*early)
        elif self.data is None and not self._loading:
            self.load()

    def set_full_index(self, index):
        self.full_index = index

    def set_unreleased(self, show):
        self.show_upcoming = show
        if self.data is not None:
            if not show:  # an upcoming one on screen goes back to the live one
                for mode, entry in list(self.selected.items()):
                    if entry and entry["status"] == "upcoming":
                        self.selected.pop(mode)
            self._render()

    def set_server(self, server):
        if server == self.server:
            return
        self.server = server
        self.server_box.setCurrentIndex(max(0, self.server_box.findData(server)))
        if self.data is not None:
            self._mark()
            self._render()

    def _server_picked(self, server):
        self.server = server
        self.store.set_setting("server", server)
        self.server_changed.emit(server)
        if self.data is not None:
            self._mark()
            self._render()

    def load(self):
        """Read the schedules. (As the app starts, before the game data is in: Home waits for both.)"""
        self._loading = True
        gamedata.run_async(endgame.fetch_all, self._loaded)

        def moe(bosses, error):
            self.moe = bosses or {}
            if self.data is not None and self.mode == "stygian":
                self._render()

        gamedata.run_async(endgame.fetch_stygian_moe, moe)

    def _loaded(self, data, error):
        self._loading = False
        if self.index is None:
            self._early = data, error
            return
        if error or not data:
            clear_layout(self.body)
            self.body.addWidget(_wrapped(f"Couldn't load the End Game schedules from Lunaris: {error}", "LkTitle"))
            self.body.addStretch()
            return
        self.data = data
        self._mark()
        self._render()

    def _mark(self):
        now = servers.now(self.server).replace(tzinfo=None)
        for entries in self.data.values():
            endgame.mark(entries, now)
        self.loaded.emit()

    # ----- choosing what's shown -----
    def moving(self):
        """Another place on this page is about to open. (history.History takes this over.)"""

    def place(self):
        """Which mode is open: for history.History."""
        return self.mode, {}

    def go_to(self, mode, _details):
        if mode != self.mode:
            self.set_mode(mode)

    def set_mode(self, mode):
        self.moving()
        self.mode = mode
        self.store.set_setting("endgame_mode", mode)
        self._render()
        self.mode_changed.emit(mode)

    def _entries(self, mode=None):
        entries = (self.data or {}).get(mode or self.mode) or []
        return [e for e in entries if self.show_upcoming or e["status"] != "upcoming"]

    def current(self, mode=None):
        """The entry shown for a mode: the one picked in View all, else the live one (else the newest)."""
        mode = mode or self.mode
        entries = self._entries(mode)
        picked = self.selected.get(mode)
        if picked in entries:
            return picked
        return live_entry(entries) or (entries[-1] if entries else None)

    def _view_all(self):
        if not self.data:
            return
        dialog = AllEntriesDialog(self.mode, self._entries(), self.server, self.current(), self)
        if dialog.exec() and dialog.chosen:
            self.selected[self.mode] = dialog.chosen
            self._render()

    # ----- drawing -----
    def _render(self):
        bar = self.scroll.verticalScrollBar()
        same = getattr(self, "_drawn", None) == self.mode  # (another floor or level: it stays where it was scrolled to)
        position = bar.value() if same else 0
        self._drawn = self.mode
        self.setUpdatesEnabled(False)
        try:
            self._show_tabs()
            clear_layout(self.body)
            self._draw()
            self.body.addStretch(1)
            settle(self.folder)  # (the texts' heights follow from their widths)
        finally:
            self.setUpdatesEnabled(True)
        QTimer.singleShot(0, lambda: bar.setValue(position))

    def _draw(self):
        entry = self.current()
        self.note.set_full(f"Times follow the {self.server} server")
        if entry is None:
            self.body.addWidget(label("Nothing to show yet.", "LkTitle"))
            return
        key = (self.mode, entry["id"])
        if self.mode == "stygian":
            self._show_stygian(entry)
        elif key in self._details:
            detail = self._details[key]
            if detail.get("error"):
                self.body.addWidget(self._header(entry))
                self.body.addWidget(label("Couldn't load this line-up from Lunaris.", "LkTitle"))
            elif self.mode == "abyss":
                self._show_abyss(entry, detail)
            else:
                self._show_theater(entry, detail)
        else:
            self.body.addWidget(self._header(entry))
            self.body.addWidget(label("Loading the line-up…"))
            fetch = endgame.fetch_abyss if self.mode == "abyss" else endgame.fetch_theater
            mode = self.mode

            def done(detail, error, key=key, mode=mode):
                self._details[key] = detail or {"error": str(error)}
                if self.mode == mode and self.current() is entry:
                    self._render()

            gamedata.run_async(lambda: fetch(entry["id"]), done)

    def _header(self, entry, people=(), caption="", description=None, elements=(), under=None):
        """The entry's banner: its name, dates and (while it's live) the time left, and who's in it (people and caption: see
        Banner). under: a layout for under those."""
        tint = TINTS[self.mode]
        share = (0.48 if caption else 0.4) if self._narrow else 0.5
        card = Banner(tint, list(people), share, BANNER[self.mode], caption)
        row = look.hbox(card, (24, 16, 0, 16), 0)
        side = QWidget()
        side.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        row.addWidget(side, round((1 - share) * 100))
        row.addStretch(round(share * 100))
        words = look.vbox(side, 0, 4)
        head = look.hbox(spacing=10)
        title = Elided(entry_title(self.mode, entry).replace("  ·  ", ", "), "LkHeading")
        title.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Preferred)
        head.addWidget(title)
        for element in elements:  # (the Theater season's)
            symbol = QLabel()
            symbol.setFixedSize(22, 22)
            symbol.setScaledContents(True)
            symbol.setToolTip(gamedata.pretty(element))
            look.element_symbol(element, 44, symbol.setPixmap)
            head.addWidget(symbol, 0, Qt.AlignVCenter)
        live, upcoming = entry["status"] == "live", entry["status"] == "upcoming"
        if live or upcoming:
            head.addWidget(label("Live" if live else "Testing", "LkBadge" if live else "LkPill"), 0, Qt.AlignVCenter)
        head.addStretch()
        words.addLayout(head)
        if live:
            start, end = (endgame.to_utc(entry[k], servers.offset(self.server)) for k in ("start", "end"))
            now = servers.now(self.server)
            soon = end - now <= timedelta(days=ENDING_SOON_DAYS)
            line = look.hbox(spacing=12)
            left = label(f"{servers.countdown(end)} left", "LkFigure")
            left.setProperty("urgent", "true" if soon else "false")
            line.addWidget(left)
            bar = Meter((end - now) / (end - start) if end > start else 0, look.URGENT if soon else look.colour(tint))
            bar.setFixedWidth(120 if self._narrow else 170)
            line.addWidget(bar)
            last = entry["end"] + timedelta(seconds=1)  # (this year's, plainly)
            line.addWidget(Elided(f"{entry['start']:%b} {entry['start'].day} to {last:%b} {last.day}", "LkBannerText"), 1)
            words.addLayout(line)
        else:
            words.addWidget(label("Dates to be decided" if upcoming else dates(entry, self.server).replace(" – ", " to "),
                                  "LkBannerText"))
        if description:
            words.addSpacing(4)
            words.addWidget(prose(gamedata.rich_html(description)))
        words.addStretch()
        if under is not None:
            words.addLayout(under)
        return card

    def _choice(self, options, current, on_pick, note=""):
        """The floors or difficulties to pick from, with what goes beside them."""
        row = look.hbox(spacing=14)
        box = Segments([(str(value), text, "") for value, text in options], str(current))
        values = {str(value): value for value, _ in options}
        box.picked.connect(lambda key: QTimer.singleShot(0, lambda: on_pick(values[key])))  # (once it's done being clicked)
        row.addWidget(box)
        row.addWidget(Elided(note), 1)
        return row

    @staticmethod
    def _columns(cards, least):
        return Columns(cards, least, min(3, len(cards)))

    def _character_info(self, char_id):
        return gamedata.find_character(self.full_index, char_id) or gamedata.find_character(self.index, char_id)

    # ----- Spiral Abyss -----
    def _show_abyss(self, entry, detail):
        blessing = (detail.get("monthlyBuff") or {}).get("description")
        floors = {f["floorIndex"]: f for f in detail.get("floors") or []}
        options = [(n, f"Floor {n}") for n in FLOORS if n in floors]
        if options and self.floor not in floors:
            self.floor = options[-1][0]
        self.body.addWidget(self._header(entry, self._opponents(floors.get(self.floor)), description=blessing))
        if not options:
            self.body.addWidget(label("No floor line-ups for this one yet.", "LkTitle"))
            return
        self.body.addLayout(self._choice(options, self.floor, self._pick_floor))
        floor = floors[self.floor]
        buffs = []
        for title, key in (("Ley line disorder", "floorLevelConfig"), ("First half buff", "firstHalfBuff"),
                           ("Second half buff", "secondHalfBuff")):
            words = (floor.get(key) or {}).get("description")
            if words:
                card = Card(spacing=4)
                text = prose(f"<b style='color:{look.TEXT}'>{title}</b>&nbsp;&nbsp; {gamedata.rich_html(words)}")
                if self._wide:
                    text.setStyleSheet("font-size: 19px")
                card.body.addWidget(text)
                card.body.addStretch()
                buffs.append(card)
        if buffs:
            self.body.addWidget(self._columns(buffs, 280))
        chambers = [self._chamber(n, chamber) for n, chamber in enumerate(floor.get("chambers") or [], 1)]
        if chambers:
            self.body.addWidget(self._columns(chambers, 240))

    @staticmethod
    def _opponents(floor):
        """The banner's: the first opponent of each half of a floor's chambers, each once."""
        people = {}
        for chamber in (floor or {}).get("chambers") or []:
            for key in ("firstHalfMonsters", "secondHalfMonsters"):
                for monster in (chamber.get(key) or [])[:1]:
                    people.setdefault(monster.get("icon"), (endgame.monster_icon(monster.get("icon")), TINTS["abyss"],
                                                            monster.get("name", "?"), False))
        return list(people.values())

    def _chamber(self, n, chamber):
        card = Card(spacing=12)
        head = QHBoxLayout()
        head.addWidget(label(f"Chamber {n}", "LkCardTitle"), 1)
        head.addWidget(label(f"Level {chamber.get('monsterLevel', '?')}", "LkPill"))
        card.body.addLayout(head)
        times = sorted(c.get("value") for c in chamber.get("conditions") or [] if c.get("completionCondition") == "timeRemaining")
        if times:
            row = look.hbox(spacing=6)
            for stars, seconds in enumerate(times, 1):
                box = PressedBox(self._color(), 9)
                v = QHBoxLayout(box) if self._wide else QVBoxLayout(box)
                v.setContentsMargins(*((12, 7, 12, 8) if self._wide else (4, 6, 4, 7)))
                v.setSpacing(4 if self._wide else 0)
                for words, style in ((f"{stars} star{'' if stars == 1 else 's'}", "LkBody"),
                                     (f"{seconds // 60}:{seconds % 60:02d} left", "LkStrong")):
                    line = label(words, style)
                    line.setAlignment(Qt.AlignCenter if not self._wide else Qt.AlignVCenter | (Qt.AlignLeft if style == "LkBody" else Qt.AlignRight))
                    v.addWidget(line)
                row.addWidget(box, 1)
            card.body.addLayout(row)
        halves = QHBoxLayout() if self._wide else QVBoxLayout()  # (beside each other when their names have room)
        halves.setSpacing(12)
        card.body.addLayout(halves)
        for half, key in (("First half", "firstHalfMonsters"), ("Second half", "secondHalfMonsters")):
            monsters = chamber.get(key) or []
            if not monsters:
                continue
            part = look.vbox(spacing=8)
            halves.addLayout(part, 1)
            part.addWidget(label(half))
            for monster in monsters:
                row = look.hbox(spacing=12)
                big = self._wide
                row.addWidget(_monster_picture(monster, MONSTER_WIDE if big else MONSTER))
                words = look.vbox(spacing=2)
                words.addStretch()
                name = _wrapped(monster.get("name", "?"), "LkTitle")
                words.addWidget(name)
                if monster.get("hp"):
                    hp = label(f"HP {monster['hp']:,.0f}")
                    words.addWidget(hp)
                    if big:
                        hp.setStyleSheet("font-size: 14px")
                if big:
                    name.setStyleSheet("font-size: 16px")
                words.addStretch()
                row.addLayout(words, 1)
                part.addLayout(row)
            part.addStretch()
        card.body.addStretch()
        return card

    def _pick_floor(self, floor):
        self.floor = floor
        self._render()

    # ----- Imaginarium Theater -----
    def _show_theater(self, entry, detail):
        config = detail.get("avatarConfig") or {}
        guests = config.get("bonusAvatars") or []
        stars = [info for info in (self._character_info(g["avatarId"]) for g in guests) if info]
        opening = [info for info in (self._character_info(i) for i in config.get("featuredAvatars") or []) if info]
        words = guests[0].get("description") if guests else ""
        note = prose(gamedata.rich_html(words)) if words else None
        under = look.vbox(spacing=8)
        beside = look.hbox(spacing=18)
        if opening:
            column = look.vbox(spacing=6)
            column.addWidget(label("Opening characters", "LkStrong"))
            faces = look.hbox(spacing=2)
            for info in opening:
                faces.addWidget(Portrait(info))
            faces.addStretch()
            column.addLayout(faces)
            beside.addLayout(column)
        if note is not None and not self._narrow:
            beside.addWidget(note, 1, Qt.AlignVCenter)
        else:
            beside.addStretch(1)
        under.addLayout(beside)
        if note is not None and self._narrow:
            under.addWidget(note)
        self.body.addWidget(self._header(entry, [(i.icon, i.element, i.name, False) for i in stars],
                                         "Special guest stars" if stars else "", elements=entry.get("elements") or [], under=under))

        levels = detail.get("difficultyConfig") or {}
        options = [(k, endgame.THEATER_LEVELS.get(str(k), f"Difficulty {k}")) for k in sorted(levels, key=int)]
        if not options:
            return
        if self.level["theater"] not in levels:
            self.level["theater"] = options[-1][0]
        level = levels[self.level["theater"]]
        self.body.addLayout(self._choice(options, self.level["theater"], self._pick_theater_level, (
            f"{level.get('roomCount', '?')} acts, characters level {level.get('minAvatarLevel', '?')}+, "
            f"{level.get('invitePoolSize', '?')} trial characters")))
        rooms, hard = level.get("rooms") or {}, level.get("hardRooms") or {}
        # (an act of regular opponents has no boss to name; the hardest difficulty's extra Lunar stages go first)
        named = lambda acts: [(act, acts[act]) for act in sorted(acts, key=int) if acts[act] and acts[act].get("bossName")]
        lunar = [self._act(f"Lunar stage {n}", room, lunar=True) for n, (_, room) in enumerate(named(hard), 1)]
        acts = [self._act(f"Act {act}", room) for act, room in named(rooms)]
        if lunar:
            name = dict(options)[self.level["theater"]]
            self.body.addWidget(LunarSection(lunar, f"Only on {name}, the hardest difficulty" if self.level["theater"] == options[-1][0]
                                             else f"Only on {name}"))
            if acts:
                head = look.hbox(spacing=10)
                head.addWidget(label("Acts", "LkHeading"))
                head.addWidget(Elided("The ones with a named boss"), 1)
                self.body.addSpacing(4)
                self.body.addLayout(head)
        if acts:
            self.body.addWidget(Columns(acts, 300, min(2 if lunar else 3, len(acts))))

    @staticmethod
    def _act(title, room, lunar=False):
        card = (LunarCard if lunar else Card)(spacing=8)
        head = QHBoxLayout()
        name = label(title, "LkStrong" if lunar else "LkBody")
        if lunar:
            name.setStyleSheet(f"color: {moonlight()[0]}; /* fixed */")
            head.setSpacing(8)
            head.addWidget(Crescent(18))
        head.addWidget(name, 1)
        head.addWidget(label(f"Level {room.get('monsterLevel', '?')}", "LkPill"))
        card.body.addLayout(head)
        card.body.addWidget(_wrapped(room["bossName"], "LkCardTitle"))
        monsters = room.get("monsters") or []
        words = LongText(gamedata.rich_html(room["bossDescription"]), 7) if room.get("bossDescription") else None
        row = look.hbox(spacing=6)
        for monster in monsters:
            row.addWidget(_monster_picture(monster, ACT_MONSTER), 0, Qt.AlignTop)
        if len(monsters) == 1 and words is not None:  # beside its only opponent
            row.addSpacing(6)
            row.addWidget(words, 1, Qt.AlignTop)
        else:
            row.addStretch()
        card.body.addLayout(row)
        if words is not None and len(monsters) != 1:
            card.body.addWidget(words)
        card.body.addStretch(1)
        return card

    def _pick_theater_level(self, level):
        self.level["theater"] = level
        self._render()

    # ----- Stygian Onslaught -----
    def _show_stygian(self, entry):
        levels = endgame.stygian_levels(entry)
        if not levels:
            self.body.addWidget(self._header(entry))
            self.body.addWidget(label("No line-up for this one yet.", "LkTitle"))
            return
        names = [name for name, _ in levels]
        if self.level["stygian"] not in names:
            self.level["stygian"] = names[-1]
        bosses = dict(levels)[self.level["stygian"]].get("levelConfigs") or []
        self.body.addWidget(self._header(entry, [(endgame.stygian_image(b.get("specialMonsterIcon")), TINTS["stygian"],
                                                  (b.get("enLevelName") or "?").partition(": ")[0], True) for b in bosses]))
        self.body.addLayout(self._choice([(n, n) for n in names], self.level["stygian"], self._pick_stygian_level))
        level = dict(levels)[self.level["stygian"]]
        self._stygian_level = level.get("monsterLevel")
        cards = [self._stygian_boss(boss) for boss in level.get("levelConfigs") or []]
        if cards:
            self.body.addWidget(OwnHeights(cards, 240, 3))

    def _keep(self, key, opened):
        self._folds[key] = opened

    def _is_open(self, key):
        return self._folds.get(key, self._wide)

    def _stygian_boss(self, boss):
        full = boss.get("enLevelName") or ""
        card = RaisedPanel(look.CARD, 12)
        outer = look.vbox(card, 0, 0)
        art = BossArt(endgame.stygian_image(boss.get("specialMonsterIcon")))
        if boss.get("enMonsterSpecialDesc"):
            art.setToolTip(gamedata.clean(boss["enMonsterSpecialDesc"]))
        outer.addWidget(art)
        v = look.vbox(margins=(18, 14, 18, 18), spacing=8)
        outer.addLayout(v)
        name, _, under = full.partition(": ")
        names = look.vbox(spacing=1)
        names.addWidget(Elided(name, "LkCardTitle"))
        top = look.hbox(spacing=12)
        top.addWidget(Elided(under), 1)
        names.addLayout(top)
        v.addLayout(names)
        stats = boss.get("monsterStats") or {}
        top.addWidget(label(f"Level {stats.get('level') or self._stygian_level or '?'}"))
        top.addWidget(label(f"HP {stats['hp']:,.0f}" if stats.get("hp") else "HP unknown", "LkStrong"))
        v.addSpacing(2)
        self._notes(v, full)
        texts = boss.get("enLevelMaxDescription") or []
        mechanics = [(n, texts[i] if i < len(texts) else "") for i, n in enumerate(boss.get("enMonsterSpecialMechanicName") or []) if n]
        if mechanics:
            v.addSpacing(4)
            v.addWidget(label("Mechanics", "LkStrong"))
            for title, words in mechanics:
                title = gamedata.clean(title)
                key = (full, title)
                v.addWidget(Fold(title, gamedata.rich_html(words or "No description."), self._color(), self._is_open(key),
                                 lambda on, k=key: self._keep(k, on)))
        v.addStretch(1)
        return card

    def _notes(self, v, name):
        """stygian.moe's "Insider's TLDR" of the fight (the current bosses only), with a link to the boss's page
        there for its resistances."""
        v.addWidget(label("Insider's TLDR, stygian.moe", "LkStrong"))
        entry = endgame.stygian_moe_entry(self.moe, name) if name else None
        points = (entry or {}).get("tldr") or []
        if not points:
            v.addWidget(_wrapped("stygian.moe only has notes on the current Stygian Onslaught's opponents.", "LkBody"))
        lines = []
        for point in points:
            line = QWidget()
            row = look.hbox(line, 0, 9)
            dot = Panel(look.ACCENT, 2.5)
            dot.setFixedSize(5, 5)
            side = look.vbox(margins=(2, 6, 0, 0))
            side.addWidget(dot)
            side.addStretch()
            row.addLayout(side)
            row.addWidget(prose(point), 1)
            v.addWidget(line)
            lines.append(line)
        extra = lines[TLDR_SHOWN:]
        if extra:
            key = (name, "notes")

            def show(opened):
                for line in extra:
                    line.setVisible(opened)
                more.setText("Show fewer" if opened else f"Show {len(extra)} more")

            def toggle():
                opened = not self._is_open(key)
                self._keep(key, opened)
                show(opened)

            more = link("", toggle)
            v.addWidget(more, 0, Qt.AlignLeft)
            show(self._is_open(key))
        url = entry["url"] if entry else endgame.STYGIAN_MOE
        page = link("Boss resistances on stygian.moe ↗", lambda: QDesktopServices.openUrl(QUrl(url)))
        page.setToolTip(url)
        v.addWidget(page, 0, Qt.AlignLeft)

    def _pick_stygian_level(self, level):
        self.level["stygian"] = level
        self._render()

    # ----- for Home -----
    def timers(self):
        """[(mode, its name, entry title, ends at, started at)] for what's live in each mode (times aware, or None)."""
        out = []
        for key, text in MODES:
            live = live_entry((self.data or {}).get(key) or [])
            start, end = (endgame.to_utc(live[k], servers.offset(self.server)) if live else None for k in ("start", "end"))
            title = entry_title(key, live) if live else "Not running"
            if live and live.get("elements"):  # the theater: which elements can play says more than the season
                title = ", ".join(gamedata.pretty(e) for e in live["elements"])
            out.append((key, text, title, end, start))
        return out
