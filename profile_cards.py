"""The cards of a character's Profile tab: small ones that all share one layout, and the list of what it takes to level
them up; and the facts in the banner's bar."""

import re
from collections import Counter

import shiboken6
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFontMetrics, QPainter
from PySide6.QtWidgets import QSizePolicy, QWidget

import gamedata
import look
import materials
from database_parts import two_lines
from depth import DeepCard, KeyPicture
from look import Elided, Picture, Segments, label, rounded
from widgets import clear_layout

PAD, GAP = 16, 14  # inside every card's sides; between the cards
HEAD = 28  # the height of a large card's title row
BAND = 70  # the middle of a small card, which its content is centred in
WEEK = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


class FitText(QWidget):
    """Words written as large as fits, on up to this many lines."""

    def __init__(self, text, most, least=9, lines=1):
        super().__init__()
        self._text, self._most, self._least, self._lines = text, most, least, lines
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Expanding)
        self.setAccessibleName(text)

    def text(self):
        return self._text

    def _font(self, pixels):
        out = look.font(pixels, bold=True)
        if self._most > 20:
            out.setBold(True)
        return out

    def fitted(self):
        """(the size it's written in, its lines)"""
        room = max(20, self.width())
        for pixels in range(self._most, self._least - 1, -1):
            lines = two_lines(self._text, QFontMetrics(self._font(pixels)), room, self._lines)
            if not any("…" in line for line in lines):
                break
        return pixels, lines

    def paintEvent(self, _event):
        p = QPainter(self)
        pixels, lines = self.fitted()
        p.setFont(self._font(pixels))
        p.setPen(QColor(look.TEXT))
        step = p.fontMetrics().height()
        top = (self.height() - step * len(lines)) / 2
        for n, line in enumerate(lines):
            p.drawText(QRectF(0, top + n * step, self.width() + 2, step), Qt.AlignVCenter, line)
        p.end()


class KeyRows(QWidget):
    """Keys on one row, or on two when they're larger that way."""

    def __init__(self, keys):
        super().__init__()
        self.keys = keys
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Expanding)
        for key in keys:
            key.setParent(self)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        sizes = {}
        for rows in (1, 2):
            across = max(1, -(-len(self.keys) // rows))
            sizes[rows] = min(self.width() / across - 8, self.height() / rows - 5, 64)
        rows = max(sizes, key=sizes.get)
        across = max(1, -(-len(self.keys) // rows))
        for n, key in enumerate(self.keys):
            key.most = 64
            key.set_size(int(sizes[rows]))
            wide, high = self.width() / across, self.height() / rows
            key.move(round((n % across + 0.5) * wide - key.width() / 2), round((n // across + 0.5) * high - key.height() / 2))


class SmallCard(DeepCard):
    """A label on top, a band of content under it and a caption: at the same heights and with the same padding in every
    card. The content goes in .band."""

    HEIGHT = 144  # (two rows of them, and what's over and under, end where the materials do)

    def __init__(self, title, caption=None, note=None, edge=0):
        """note: what's on the label's right; edge: how much of its own padding the content brings."""
        super().__init__(spacing=0)
        self._many = []
        self.setFixedHeight(self.HEIGHT)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.body.setContentsMargins(PAD - edge, 13, PAD - edge, 13)
        head = look.hbox(margins=(edge, 0, edge, 0))
        self.title = Elided(title)
        self.title.setFixedHeight(18)
        head.addWidget(self.title, 1)
        if note:
            head.addWidget(label(note, "LkBoosted"))
        self.body.addLayout(head)
        self.body.addStretch()  # (the content is in the middle of what the words leave)
        holder = QWidget()
        holder.setFixedHeight(BAND if caption is not None else BAND + 23)
        self.band = look.hbox(holder, 0, 0)
        self.body.addWidget(holder)
        if caption is not None:
            self.body.addStretch()
            self.caption = Elided(caption)
            self.caption.setFixedHeight(18)
            self.body.addWidget(self.caption)
        else:
            self.body.addStretch()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        many = self._many
        if many:  # (as large as they fit beside each other)
            tight = self.width() < 60 * len(many) + 60
            m = self.body.contentsMargins()
            side = 9 if tight else PAD - 2
            self.body.setContentsMargins(side, m.top(), side, m.bottom())
            room = (self.width() - 2 * side - 5 * (len(many) - 1)) / len(many) - (4 if hasattr(many[0], 'set_size') else 0)
            for widget in many:
                if hasattr(widget, "set_size"):
                    widget.set_size(int(min(room, widget.most)))
                else:
                    size = int(min(room, BAND))
                    widget.setFixedSize(size, size)
                    if hasattr(widget, "setScaledContents"):
                        widget.setScaledContents(True)

    def spread(self, widgets, align=Qt.AlignVCenter):
        """Side by side, as large as they fit there, the first and last touching the padding."""
        self._many = widgets
        for n, widget in enumerate(widgets):
            if n:
                self.band.addStretch(1)
            self.band.addWidget(widget, 0, align)


# ---------- the banner's bar ----------
class Fact(QWidget):
    """In the banner's bar: what it is over its value, beside its picture (or pictures)."""

    def __init__(self, key, value, *pictures, raised=False):
        """raised: the value is in the highlight colour."""
        super().__init__()
        row = look.hbox(self, 0, 9)
        for picture in pictures:
            if picture is not None:
                row.addWidget(picture, 0, Qt.AlignVCenter)
        column = look.vbox(spacing=0)
        column.addStretch()
        column.addWidget(Elided(key))
        self.value = Elided(value, "LkBoosted" if raised else "LkStrong")
        column.addWidget(self.value)
        column.addStretch()
        row.addLayout(column, 1)
        self.setToolTip(value)


def key_picture(icon, element):
    return KeyPicture(icon, element, 34)


def gear_picture(item):
    return Picture(item.icon, 34, 9, look.RARITY.get(item.rarity), whole=True)


class UprightLine(QWidget):
    """Between two groups of facts."""

    def __init__(self, element):
        super().__init__()
        self._element = element
        self.setFixedSize(2, 28)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.fillRect(look.snap(p, self.rect()), QColor(look.divider(self._element)))
        p.end()


# ---------- what it takes to level up ----------
class CountTile(QWidget):
    """A material, with how many of it are needed on a strip along its bottom, as in the game."""

    SIZE, STRIP = 48, 16

    def __init__(self, item_id, count):
        super().__init__()
        self.item_id, self.count, self._pm = item_id, count, None
        self._drawn = None  # (scrolling paints it again for each step)
        self.setFixedSize(self.SIZE, self.SIZE)
        self.setToolTip(f"{materials.name(item_id)}: {count:,}")
        self.setAccessibleName(self.toolTip())
        self._back = look.RARITY.get((materials.items().get(item_id) or {}).get("rank"), look.RARITY[1])
        gamedata.load_pixmap(materials.icon_url(item_id), self._loaded)

    def _loaded(self, pm):
        self._pm = pm
        self._drawn = None
        self.update()

    def paintEvent(self, _event):
        ratio = self.devicePixelRatioF()
        size = look.extent(self)
        if self._drawn is None or self._drawn[0] != (size, ratio):
            self._drawn = (size, ratio), self._draw(*size, ratio)
        p = QPainter(self)
        look.paste(p, self._drawn[1])
        p.end()

    def _draw(self, w, h, ratio):
        out = look.canvas(w, h, ratio)
        p = look.painter(out)
        s, strip = self.SIZE, self.STRIP
        area = look.whole_of(p)
        p.setClipPath(rounded(area, 6, 6, 6, 6))
        look.put(p, area, look.tile_pixmap(None, s, 0, self._back, ratio))
        if self._pm is not None:
            room = s - strip + 3
            pm = self._pm.scaled(round(room * ratio), round(room * ratio), Qt.KeepAspectRatio, Qt.SmoothTransformation)
            w, h = pm.width() / ratio, pm.height() / ratio
            look.put(p, QRectF((s - w) / 2, (s - strip - h) / 2, w, h), pm)
        back = QColor("#0c0c0d" if look.DARK else "#ffffff")
        back.setAlpha(205 if look.DARK else 232)
        p.fillRect(look.snap(p, QRectF(0, s - strip, area.width(), strip)), back)
        look.write(p, look.font(14 if self.count < 1000 else 12, bold=True), look.TEXT,
                   QRectF(-4, s - strip - 1, s + 8, strip + 1), Qt.AlignCenter, f"{self.count:,}")
        p.end()
        return out


class Family:
    """The materials on one line: one kind in all the rarities that are needed."""

    ORDER = ("exp", "gem", "boss", "local", "common", "book", "weekly", "crown", "other")

    def __init__(self, ids):
        self.ids = ids
        item = materials.items()[ids[-1]]
        self.kind = self._kind(ids[-1], item)
        name = item["name"]
        if self.kind == "gem":  # "Nagadus Emerald Gemstone": the family's name
            name = name.rsplit(" ", 1)[0]
        elif self.kind == "book" and " of " in name:  # "Philosophies of Elysium"
            name = name.split(" of ", 1)[1] + " books"
        self.name = name

    @staticmethod
    def _kind(item_id, item):
        kind = item.get("type") or ""
        if kind == "characterEXPMaterial":
            return "exp"
        if kind == "characterAscensionMaterial":
            return "gem"
        if kind == "characterLevelUpMaterial":
            return "weekly" if item.get("rank") == 5 else "boss"
        if kind.startswith("localSpecialty"):
            return "local"
        if kind == "characterTalentMaterial":
            return "crown" if item.get("rank") == 5 else "book"
        return "common" if "EnhancementMaterial" in kind else "other"

    def source(self):
        """Where it comes from."""
        if self.kind in ("boss", "weekly"):
            found = materials.known_boss_drops(self.ids[0])
            return found["boss"] if found else "Weekly boss" if self.kind == "weekly" else "Boss"
        if self.kind == "book":
            try:
                days = (materials.domains().get(self.ids[0]) or {}).get("days")
            except Exception:  # (offline)
                days = None
            return ", ".join(WEEK[d] for d in sorted(days)) if days else "Talent domain"
        return {"exp": "Ley Lines", "gem": "Bosses", "local": "Local specialty", "common": "Common enemies",
                "crown": "Events"}.get(self.kind, "")


def _rank(item_id):
    return materials.items()[item_id].get("rank") or 0


def families(ids):
    """The materials by family, in the order they're listed. (A family's rarities have ids in a row.)"""
    groups = []
    for item_id in sorted(ids):
        last = groups[-1][-1] if groups else None
        if last is not None and item_id == last + 1 and _rank(item_id) == _rank(last) + 1:
            groups[-1].append(item_id)
        else:
            groups.append([item_id])
    return sorted((Family(g) for g in groups), key=lambda f: (Family.ORDER.index(f.kind), f.ids))


class _Line(QWidget):
    """A family of materials: its name and where it's from, and how many of each."""

    HEIGHT = CountTile.SIZE + 7

    def __init__(self, family, need, first):
        super().__init__()
        self.setFixedHeight(self.HEIGHT)
        self._first = first
        row = look.hbox(self, (0, 1, 0, 0), 5)
        words = look.vbox(spacing=0)
        words.addStretch()
        self.name, self._large = Elided(family.name, "LkStrong"), False
        words.addWidget(self.name)
        self.source = Elided(family.source())
        words.addWidget(self.source)
        words.addStretch()
        row.addLayout(words, 1)
        self.tiles = [CountTile(i, need[i]) for i in family.ids]
        for tile in self.tiles:
            row.addWidget(tile, 0, Qt.AlignVCenter)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        large = self.width() >= 560
        if large != self._large:
            self._large = large
            self.name.set_size(16 if large else None)
            self.source.set_size(14 if large else None)

    def paintEvent(self, _event):
        if not self._first:
            p = QPainter(self)
            p.fillRect(look.hairline(p, 0, self.width()), QColor(look.LINE))
            p.end()


class MaterialList(DeepCard):
    """Everything it takes to level a character up fully: a line for each kind of material, with exact amounts."""

    def __init__(self, needs):
        """needs: (the highest level, the highest talent level, materials.character_costs()), or None when it isn't known."""
        super().__init__(spacing=0)
        self.body.setContentsMargins(PAD, 14, PAD, 9)
        self._needs = needs
        top = QWidget()
        top.setFixedHeight(HEAD)
        head = look.hbox(top, 0, 8)
        head.addWidget(Elided("Level up materials", "LkCardTitle"), 1)
        self.body.addWidget(top)
        self.lines = []
        if needs is None:
            self.body.addSpacing(8)
            words = label("Not known yet. They show up here once the character is in the game data.")
            words.setWordWrap(True)
            self.body.addWidget(words)
            self.body.addStretch()
            return
        level, talents, _costs = needs
        self.part = Segments([("all", "Everything", f"Level 1 to {level} and all three talents to {talents}"),
                              ("level", "Level", f"Level 1 to {level}"),
                              ("talents", "Talents", f"All three talents, 1 to {talents}")], "all")
        self.part.layout().setContentsMargins(3, 2, 3, 2)
        for button in self.part.buttons.values():
            button.setFixedHeight(24)
            button.setStyleSheet("padding: 0 10px; font-size: 12px;")
        self.part.picked.connect(self.show_part)
        head.addWidget(self.part)
        self.body.addSpacing(5)
        self._rows = look.vbox(spacing=0)
        self.body.addLayout(self._rows)
        foot = QWidget()
        foot.setFixedHeight(30)
        f = look.hbox(foot, 0)
        f.addWidget(label("Mora", "LkStrong"))
        f.addStretch()
        self.mora = label("", "LkFigure")
        f.addWidget(self.mora)
        self.body.addStretch()
        self.body.addWidget(foot)
        self.show_part("all")
        self.setMinimumHeight(self.sizeHint().height())  # (it stays as tall when a shorter part is picked)
        self._look_up_bosses()

    def need(self, part):
        costs = self._needs[2]
        return Counter(costs["level"]) + Counter(costs["talents"]) if part == "all" else costs[part]

    def show_part(self, part):
        need = self.need(part)
        clear_layout(self._rows)
        self.lines = [_Line(family, need, n == 0) for n, family in enumerate(
            families([i for i, count in need.items() if count and i != materials.MORA and i in materials.items()]))]
        for line in self.lines:
            self._rows.addWidget(line)
        self.mora.setText(f"{need[materials.MORA]:,}")

    def _look_up_bosses(self):
        """Which boss drops what, looked up once the page is there."""
        ids = [i for i in self.need("all") if (materials.items().get(i) or {}).get("type") == "characterLevelUpMaterial"
               and materials.known_boss_drops(i) is None]
        if not ids:
            return

        def work():
            for item_id in ids:
                try:
                    materials.boss_drops(item_id)
                except Exception:  # (offline: it just says "Boss")
                    pass

        def done(_result, _error):
            if shiboken6.isValid(self):
                for line in self.lines:
                    line.source.set_full(Family([t.item_id for t in line.tiles]).source())

        gamedata.run_async(work, done)


def run_day(run):
    """(year, month, day) of a run, or None."""
    found = re.match(r"(\d{4})-(\d\d)-(\d\d)", str((run or {}).get("run_date") or ""))
    return tuple(map(int, found.groups())) if found else None
