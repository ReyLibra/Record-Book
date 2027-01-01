"""Weapons / Artifacts pages: browse the game database, newest releases first, with the picked one's details beside it."""

from PySide6.QtCore import QPointF, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPixmap, QRadialGradient, QTransform
from PySide6.QtWidgets import QFrame, QLineEdit, QListWidgetItem, QWidget

import amber
import gamedata
import look
import weapon_sources
from depth import PressedBox, RaisedBar, Stars, blurred, clear, draw_pressed, draw_raised, draw_shadow, gradient
from database_parts import Fact, LevelRow, PickButton, PickGroup, gap, prose
from gamedata import html_text, rich_html
from look import Combo, Elided, Picture, label, rounded
from picture_grid import PICTURE_ROLE, CardGrid
from search import matches, signature_query
from widgets import FlowLayout, clear_layout

PICTURE = 116
TITLES = {"weapon": "Weapons", "artifact": "Artifacts"}
NEW = "new"  # source filter: weapons the wiki doesn't list yet
SIDE, SIDE_NARROW, NARROW = 388, 324, 1080  # the details' width (with its margins), by the page's

# Artifact piece slots, in the game's order
PIECE_SLOTS = {
    "EQUIP_BRACER": "Flower of Life",
    "EQUIP_NECKLACE": "Plume of Death",
    "EQUIP_SHOES": "Sands of Eon",
    "EQUIP_RING": "Goblet of Eonothem",
    "EQUIP_DRESS": "Circlet of Logos",
}


def _weapon_extras(weapon_id):
    """Refinement texts with the game's colors and the stat curve; each optional (plain text / no
    level slider without them)."""
    try:
        markup = gamedata.fetch_weapon_markup(weapon_id)
    except Exception:
        markup = []
    try:
        curve = gamedata.fetch_weapon_curve()
    except Exception:
        curve = None
    return markup, curve


def _used(image):
    """The part of a picture that has something on it (a weapon's has a lot of room around it)."""
    k = max(1, max(image.width(), image.height()) // 256)  # (looked for on a smaller one: that's enough, and quick)
    small = image.scaled(max(1, image.width() // k), max(1, image.height() // k), Qt.IgnoreAspectRatio,
                         Qt.SmoothTransformation).convertToFormat(QImage.Format_Alpha8)
    data, wide, line = bytes(small.constBits()), small.width(), small.bytesPerLine()
    rows = [data[y * line:y * line + wide] for y in range(small.height())]
    down = [y for y, row in enumerate(rows) if max(row) > 24]
    if not down:
        return image
    across = [x for x in range(wide) if max(row[x] for row in rows) > 24]
    left, top, right, bottom = across[0] - 1, down[0] - 1, across[-1] + 2, down[-1] + 2
    return image.copy(QRect(left * k, top * k, (right - left) * k, (bottom - top) * k).intersected(image.rect()))


class Showcase(QWidget):
    """The picked one, large on its rarity's light, with its name under it."""

    HIGH, TALL = 232, 330  # an artifact's, a weapon's
    LEAN = 20  # how far a weapon leans, in degrees
    WIDEST = 168  # a catalyst's size (they're drawn small: any larger, and it shows)

    def __init__(self, splash):
        """splash: a weapon, with a larger picture than its icon (the wish screen's). It stands whole over its name."""
        super().__init__()
        self.setFixedHeight(self.TALL if splash else self.HIGH)
        self._splash = splash
        self._back, self._url, self._picture = look.RARITY[5], None, None
        self._weapon, self._long = None, False  # the weapon by itself, leaning; whether it's a long one
        self._made = None  # (the room it has, the screen's scale), it and its shadow at that size
        self.words = look.vbox(self, (18, 0, 18, 4), 2)
        self.words.addStretch()

    def show_item(self, entry):
        self._back, self._url, self._picture = look.RARITY.get(entry.rarity), entry.icon, None
        self._weapon = self._made = None
        self.update()

        def loaded(pm, url=entry.icon):
            if url == self._url and pm is not None:
                self._picture = pm
                if self._splash:
                    self._weapon = self._standing(pm)
                self.update()

        large = entry.icon.replace("UI_EquipIcon_", "UI_Gacha_EquipIcon_") if self._splash else entry.icon
        gamedata.load_pixmap(large, loaded, fallback=entry.icon)

    def _standing(self, pm):
        image = _used(pm.toImage())
        self._long = pm.height() > pm.width() * 1.4 and image.height() > image.width() * 1.4
        if self._long:  # (it's drawn nearly upright)
            image = _used(image.transformed(QTransform().rotate(self.LEAN), Qt.SmoothTransformation))
        return image

    def _room(self):
        """Where the weapon goes: over its name (which can take two lines)."""
        name = self.words.itemAt(1)
        bottom = min(self.height() - 104, name.geometry().top() - 8 if name is not None else self.height())
        return QRectF(24, 18, self.width() - 48, bottom - 18)

    def _fitted(self, room, ratio):
        """(where it goes, it), (where its shadow goes, that): made once for a size."""
        key = room, ratio
        if self._made is None or self._made[0] != key:
            image = self._weapon
            scale = min(room.width() / image.width(), room.height() / image.height())
            if not self._long:
                scale = min(scale, self.WIDEST / max(image.width(), image.height()))
            wide, high = image.width() * scale, image.height() * scale
            place = QRectF(room.center().x() - wide / 2, room.center().y() - high / 2, wide, high)
            image = image.scaled(max(1, round(wide * ratio)), max(1, round(high * ratio)), Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
            edge = 48 / ratio  # around the shadow, for it to soften into
            under = QImage(image.width() // 4 + 24, image.height() // 4 + 24, QImage.Format_ARGB32_Premultiplied)
            under.fill(Qt.transparent)
            q = QPainter(under)
            q.setRenderHint(QPainter.SmoothPixmapTransform)
            q.drawImage(QRectF(12, 12, image.width() / 4, image.height() / 4), image)
            q.setCompositionMode(QPainter.CompositionMode_SourceIn)
            q.fillRect(under.rect(), clear("#000000", 130 if look.DARK else 70))
            q.end()
            self._made = (key, (place, QPixmap.fromImage(image)),
                          (place.adjusted(5 - edge, 9 - edge, 5 + edge, 9 + edge), QPixmap.fromImage(blurred(under, 2))))
        return self._made[1:]

    def paintEvent(self, _event):
        p = look.painter(self)
        area, (top, low) = look.snap(p, self.rect()), self._back
        w, h = area.width(), area.height()
        room = self._room() if self._splash else None
        p.setClipPath(rounded(area, 15, 15, 0, 0))
        p.fillRect(area, gradient((0, 0), (0, h), ((0, QColor(look.mix(top, "#ffffff", 0.06))), (1, QColor(low)))))
        glow = QRadialGradient(room.center() if room else QPointF(w / 2, h * 0.4), w * 0.55)
        glow.setColorAt(0, clear("#ffffff", 74 if look.DARK else 190))
        glow.setColorAt(1, clear("#ffffff", 0))
        p.fillRect(area, glow)
        if self._splash:  # the fade behind the name first: the weapon stays clear of it
            foot = (room.bottom() - 14) / h
            fade = (foot - 0.2, 0), (foot + 0.12, 215), (1, 255)
        else:
            fade = (0.4, 0), (0.78, 226), (1, 255)
            if self._picture is not None:
                pm = self._picture
                high = h * 0.8
                wide = high * pm.width() / pm.height()
                look.put(p, QRectF((w - wide) / 2, h * 0.4 - high / 2, wide, high), pm)
        p.fillRect(area, gradient((0, 0), (0, h), [(at, clear(look.CARD, a)) for at, a in fade]))
        if self._weapon is not None and room.height() > 20:
            for place, pm in reversed(self._fitted(room, self.devicePixelRatioF())):
                look.put(p, place, pm)
        p.end()


class SideCard(QFrame):
    """The raised card the details are on."""

    def paintEvent(self, _event):
        p = look.painter(self, smooth=False)
        area = look.snap(p, self.rect()).adjusted(0, 0, 0, -6)
        draw_shadow(p, area, 16, 0.3)
        draw_raised(p, area, 16)
        p.end()


class PressedFact(Fact):
    def paintEvent(self, _event):
        p = look.painter(self, smooth=False)
        draw_pressed(p, look.snap(p, self.rect()), 12, self.color)
        p.end()


class BrowsePage(look.Page):
    message = Signal(str)

    def __init__(self, kind, store):
        super().__init__()
        self.kind = kind
        self.store = store
        self.index = None
        self.current_id = None
        self._request = 0
        self._loaded = None  # what the details are showing, for re-rendering on slider moves

        layout = look.hbox(self, 0, 0)

        # ----- left: heading, filters, grid -----
        left = look.vbox(margins=(24, 6, 14, 0), spacing=12)
        top = look.hbox(margins=(0, 0, 10, 0), spacing=12)  # (the grid's scrollbar is beyond this)
        top.addWidget(label(TITLES[kind], "LkHeading"))
        self.count_label = label()
        top.addWidget(self.count_label)
        top.addStretch(1)
        self.search = QLineEdit(placeholderText="Filter by name")
        self.search.setObjectName("LkInput")
        if kind == "weapon":
            self.search.setToolTip("A weapon's name, or whose signature it is: “Nefer sig”")
        self.search.setMinimumWidth(128)
        self.search.setMaximumWidth(220)
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.apply_filter)
        top.addWidget(self.search, 2)
        # where a weapon comes from (event, wish, crafting…), from the wiki (weapon_sources.py)
        # (a dropdown: ten sources don't fit as a row of buttons)
        self.source_box = None
        if kind == "weapon":
            weapon_sources.load_cache()
            self.source_box = Combo()
            self.source_box.setMinimumWidth(130)
            self.source_box.setMaximumWidth(230)
            self.source_box.setSizeAdjustPolicy(Combo.AdjustToMinimumContentsLengthWithIcon)
            self.source_box.setMinimumContentsLength(14)
            self.source_box.setToolTip("Where the weapon comes from (from the Genshin Impact wiki)")
            self.source_box.currentIndexChanged.connect(lambda _: self.apply_filter())
            top.addWidget(self.source_box)
        left.addLayout(top)

        filters = QWidget()
        row = FlowLayout(filters, spacing=6)
        self.all_button = PickButton("All", tooltip="Clear all filters")
        self.all_button.setChecked(True)
        self.all_button.clicked.connect(self.clear_filters)
        row.addWidget(self.all_button)
        rarities = (5, 4, 3, 2, 1) if kind == "weapon" else (5, 4, 3)
        tip = "{}-star weapons" if kind == "weapon" else "Sets that go up to {}-star"
        buttons = {r: PickButton(f"{r}-star", tooltip=tip.format(r)) for r in rarities}
        self.rarity_group = PickGroup(buttons, self)
        self.rarity_group.changed.connect(lambda _: self.apply_filter())
        for button in buttons.values():
            row.addWidget(button)
        self.type_group = None
        if kind == "weapon":
            row.addWidget(gap(4))
            buttons = {t: PickButton(weapon=t, tooltip=gamedata.weapon_type_name(t)) for t in gamedata.WEAPON_TYPES}
            self.type_group = PickGroup(buttons, self)
            self.type_group.changed.connect(lambda _: self.apply_filter())
            for button in buttons.values():
                row.addWidget(button)
        bar = look.hbox(margins=(0, 0, 10, 0))
        bar.addWidget(RaisedBar(filters))
        left.addLayout(bar)
        if self.source_box:
            self._fill_sources()

        self.grid = CardGrid(PICTURE, 2)
        self.plain_under(self.grid)
        self.grid.currentItemChanged.connect(lambda item, _prev: item and self.show_item(item.data(Qt.UserRole)))
        self.loading = label("Loading game data…")
        left.addWidget(self.loading)
        left.addWidget(self.grid, 1)
        layout.addLayout(left, 1)

        # ----- right: the picked one's details -----
        self.side = QFrame()
        self.side.setObjectName("LkSide")
        s = look.vbox(self.side, (24, 6, 24, 20))
        card = SideCard()
        s.addWidget(card)
        inside = look.vbox(card, (1, 1, 1, 7))
        self.scroll = look.scroll_area(bar=False)  # (the wheel scrolls it)
        inside.addWidget(self.scroll)
        content = QWidget()
        d = look.vbox(content, (0, 0, 0, 18), 14)
        self.showcase = Showcase(kind == "weapon")
        self.name_label = label("Select one", "LkHeading")
        self.stars = Stars(15)
        self.sub_label, self.under_label = label(), label()
        for widget in (self.name_label, self.stars, self.sub_label, self.under_label):
            if widget is not self.stars:
                widget.setWordWrap(True)
            self.showcase.words.addWidget(widget)
        d.addWidget(self.showcase)
        self.body = look.vbox(margins=(18, 0, 18, 0), spacing=14)
        d.addLayout(self.body)
        d.addStretch()
        self.scroll.setWidget(content)
        layout.addWidget(self.side)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.side.setFixedWidth(SIDE_NARROW if self.width() < NARROW else SIDE)

    # ----- data -----
    def set_index(self, index):
        self.index = index
        self.loading.hide()
        self.grid.blockSignals(True)
        self.grid.clear()
        # newest releases first; same release: higher rarity, then name
        entries = sorted(self._entries().values(), key=lambda e: e.name)
        entries.sort(key=lambda e: e.rarity, reverse=True)
        entries.sort(key=lambda e: e.release, reverse=True)
        for entry in entries:
            item = QListWidgetItem(entry.name)
            item.setData(Qt.UserRole, entry.id)
            item.setToolTip(entry.name)
            self.grid.addItem(item)
            gamedata.load_pixmap(entry.icon, lambda pm, item=item, r=entry.rarity: pm and item.setData(
                PICTURE_ROLE, look.tile_pixmap(pm, PICTURE, 12, look.RARITY.get(r), whole=True)), bulk=True)
        self.grid.blockSignals(False)
        self._fill_sources()  # the counts follow the listed weapons (Unreleased on / off)
        self.apply_filter()
        # never empty details: keep the item being shown, else open the first one in the grid
        current = self.current_id
        if current not in self._entries():
            current = next((self.grid.item(i).data(Qt.UserRole) for i in range(self.grid.count())
                            if not self.grid.item(i).isHidden()), None)
        if current is not None:
            self.show_item(current, visit=False)

    def _entries(self):
        return self.index.weapons if self.kind == "weapon" else self.index.artifacts

    def show_type(self, kind):
        """Only this weapon type (from the left panel)."""
        self.clear_filters()
        self.type_group.set_value(kind)
        self.apply_filter()

    def clear_filters(self):
        self.rarity_group.set_value(None)
        if self.type_group:
            self.type_group.set_value(None)
        if self.source_box:
            self.source_box.blockSignals(True)
            self.source_box.setCurrentIndex(0)
            self.source_box.blockSignals(False)
        self.apply_filter()

    def _fill_sources(self):
        """The source dropdown, with how many of the listed weapons come from each."""
        if not self.source_box:
            return
        weapons = list(self.index.weapons.values()) if self.index else []
        counts = {}
        for w in weapons:
            key = weapon_sources.source_of(w) or NEW
            counts[key] = counts.get(key, 0) + 1
        current = self.source_box.currentData()
        self.source_box.blockSignals(True)
        self.source_box.clear()
        self.source_box.addItem("All sources", None)
        for key, text, tip, _cat in weapon_sources.SOURCES:
            self.source_box.addItem(f"{text} ({counts.get(key, 0)})", key)
            self.source_box.setItemData(self.source_box.count() - 1, tip, Qt.ToolTipRole)
        if counts.get(NEW):  # new / upcoming / unreleased weapons the wiki hasn't filed yet
            self.source_box.addItem(f"{weapon_sources.UNKNOWN} ({counts[NEW]})", NEW)
        found = self.source_box.findData(current)
        self.source_box.setCurrentIndex(found if found >= 0 else 0)
        self.source_box.blockSignals(False)
        # the list is as wide as its longest name, however narrow the box is
        metrics = self.source_box.view().fontMetrics()
        longest = max(metrics.horizontalAdvance(self.source_box.itemText(i)) for i in range(self.source_box.count()))
        self.source_box.view().setMinimumWidth(longest + 40)

    def sources_updated(self):
        """The wiki's weapon sources were read again: refilter, and refresh the source in the details."""
        if self.kind != "weapon" or not self.index:
            return
        self._fill_sources()
        self.apply_filter()
        if self._loaded:
            self.under_label.setText(weapon_sources.label_of(self._loaded[0]))

    def apply_filter(self):
        if not self.index:
            return
        text = self.search.text()
        rarity = self.rarity_group.value
        wtype = self.type_group.value if self.type_group else None
        source = self.source_box.currentData() if self.source_box else None
        self.all_button.setChecked(rarity is None and wtype is None and source is None)
        entries = self._entries()
        # "nefer sig", "HT signature", "sig" on its own: the weapons that are those characters' signatures
        who = signature_query(text) if self.kind == "weapon" else None
        signatures = getattr(self.index, "signatures", {}) or {}

        def found(entry):
            if who is None:
                return matches(text, entry.name)
            owners = signatures.get(entry.id) or []
            return bool(owners) and (not who or any(matches(who, name) for name in owners))

        shown = 0
        for i in range(self.grid.count()):
            item = self.grid.item(i)
            entry = entries[item.data(Qt.UserRole)]
            hidden = (
                not found(entry)
                or bool(rarity and entry.rarity != rarity)
                or bool(wtype and entry.type != wtype)
                or bool(source and (weapon_sources.source_of(entry) or NEW) != source)
            )
            item.setHidden(hidden)
            shown += not hidden
        what = "weapon" if self.kind == "weapon" else "set"
        self.count_label.setText(f"{shown} {what}{'' if shown == 1 else 's'}")

    # ----- back and forward (history.History) -----
    def place(self):
        """Which one is open and the type listed, and how the page is left."""
        return (self.current_id, self.type_group.value if self.type_group else None), {"filters": self._filters()}

    def still_there(self, which):
        return which[0] is None or bool(self.index) and which[0] in self._entries()

    def go_to(self, which, details):
        if details["filters"] != self._filters():
            rarity, kind, source, text = details["filters"]
            self.rarity_group.set_value(rarity)
            if self.type_group:
                self.type_group.set_value(kind)
            for widget in filter(None, (self.search, self.source_box)):
                widget.blockSignals(True)
            self.search.setText(text)
            if self.source_box:
                self.source_box.setCurrentIndex(max(0, self.source_box.findData(source)))
            for widget in filter(None, (self.search, self.source_box)):
                widget.blockSignals(False)
            self.apply_filter()
        if which[0] is not None and which[0] != self.current_id:
            self.show_item(which[0])

    def _filters(self):
        return (self.rarity_group.value, self.type_group.value if self.type_group else None,
                self.source_box.currentData() if self.source_box else None, self.search.text())

    # ----- the details -----
    def show_item(self, item_id, visit=True):
        if not self.index or item_id not in self._entries():
            return
        self.current_id = item_id
        for i in range(self.grid.count()):
            if self.grid.item(i).data(Qt.UserRole) == item_id:
                self.grid.blockSignals(True)
                self.grid.setCurrentRow(i)
                self.grid.blockSignals(False)
                self.grid.scrollToItem(self.grid.item(i))
                break
        entry = self._entries()[item_id]
        self.showcase.show_item(entry)
        self.name_label.setText(entry.name)
        self.stars.set_count(entry.rarity)
        self.sub_label.setText("")
        self.under_label.setText("")
        self._loaded = None
        self._say("Loading…")

        self._request += 1
        request = self._request
        if self.kind == "weapon":
            def fetch():
                return (gamedata.fetch_weapon_detail(item_id),) + _weapon_extras(item_id)
        else:
            def fetch():
                return gamedata.fetch_artifact_detail(item_id)

        def done(detail, error):
            if request != self._request:
                return
            if isinstance(error, amber.Incomplete):  # (as brand-new items often are)
                self._say("Project Amber doesn't have complete details for this item yet.")
                return
            if error:
                self._say(f"Couldn't load details (check your connection): {error}")
                return
            clear_layout(self.body)
            if self.kind == "weapon":
                self._show_weapon(entry, *detail)
            else:
                self._show_artifact(entry, detail)
            self.scroll.verticalScrollBar().setValue(0)

        gamedata.run_async(fetch, done)

    def _say(self, text):
        clear_layout(self.body)
        words = label(text)
        words.setWordWrap(True)
        self.body.addWidget(words)

    def _unreleased(self, detail):
        """A tag for a weapon / artifact set from the datamined data."""
        if getattr(detail, "unreleased", False):
            row = look.hbox(spacing=10)
            row.addWidget(label("Unreleased", "LkBadge"))
            row.addWidget(Elided("Datamined: may change before release"), 1)
            self.body.addLayout(row)

    # ----- weapons: level slider for the stats, refinement slider for the passive -----
    def _show_weapon(self, info, w, markup, curve):
        self.sub_label.setText(f"{w.rarity}-star {gamedata.weapon_type_name(info.type)}")
        self.under_label.setText(weapon_sources.label_of(info))
        self._loaded = (info, w, markup)
        self._unreleased(w)

        if curve:
            values = {}
            max_level = gamedata.weapon_max_level(w)
            tiles = look.hbox(spacing=8)
            for prop in gamedata.weapon_stats(w, curve, max_level):
                tile = PressedFact(gamedata.stat_name(prop), "", look.TILE)
                values[prop] = tile.value
                tiles.addWidget(tile, 1)

            def show_level(level):
                for prop, value in gamedata.weapon_stats(w, curve, level).items():
                    if prop in values:
                        values[prop].set_full(gamedata.format_stat(prop, value))

            self.body.addWidget(LevelRow("Weapon stats", 1, max_level, max_level, lambda n: f"Level {n} / {max_level}",
                                         show_level))
            self.body.addLayout(tiles)

        if w.affix:
            title = label(gamedata.clean(w.affix.name), "LkCardTitle")
            title.setWordWrap(True)
            text = prose("")

            def show_refinement(refinement):
                n = refinement - 1
                up = w.affix.upgrades[min(n, len(w.affix.upgrades) - 1)]
                text.setText(rich_html(markup[n] if n < len(markup) else up.description))

            count = len(w.affix.upgrades)
            if count > 1:
                self.body.addWidget(LevelRow("Refinement", 1, count, 1, lambda n: f"R{n}", show_refinement))
            else:
                show_refinement(1)
            passive = look.vbox(spacing=4)
            passive.addWidget(title)
            passive.addWidget(text)
            self.body.addLayout(passive)
        if w.description:  # the lore goes last
            self.body.addWidget(look.Rule())
            lore = look.vbox(spacing=4)
            lore.addWidget(label("Description", "LkCardTitle"))
            lore.addWidget(prose(html_text(w.description)))
            self.body.addLayout(lore)

    # ----- artifacts: set bonuses, then the pieces -----
    def _show_artifact(self, info, a):
        rarities = sorted(a.rarity_list)
        self.sub_label.setText("Artifact set")
        self.under_label.setText(f"{rarities[0]}-star to {rarities[-1]}-star" if len(rarities) > 1 else f"{rarities[0]}-star")
        self._unreleased(a)
        order = list(PIECE_SLOTS)
        found = sorted(a.artifacts, key=lambda p: order.index(p.pos) if p.pos in order else len(order))
        pictures = look.hbox(spacing=6)
        size = 53 if self.side.width() == SIDE else 41
        for piece in found:
            picture = Picture(piece.icon, size, 12, look.RARITY.get(info.rarity), whole=True)
            picture.setToolTip(f"{gamedata.clean(piece.name)}\n{PIECE_SLOTS.get(piece.pos, piece.pos)}")
            pictures.addWidget(picture)
        pictures.addStretch()
        self.body.addLayout(pictures)
        for pieces, bonus in zip((2, 4), info.bonuses):
            box = PressedBox(look.TILE, 12)
            v = look.vbox(box, (14, 12, 14, 14), 6)
            v.addWidget(label(f"{pieces}-piece", "LkTagPill"), 0, Qt.AlignLeft)
            v.addWidget(prose(rich_html(bonus)))
            self.body.addWidget(box)
        self.body.addWidget(label("Pieces", "LkCardTitle"))
        for piece in found:
            row = look.hbox(spacing=10)
            slot = label(PIECE_SLOTS.get(piece.pos, piece.pos))
            slot.setFixedWidth(126)
            row.addWidget(slot)
            row.addWidget(Elided(gamedata.clean(piece.name), "LkStrong"), 1)
            self.body.addLayout(row)
