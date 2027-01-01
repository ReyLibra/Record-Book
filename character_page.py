"""Characters page: every character as a grid of portraits or a list of builds to edit in place, and each one's own
page: a banner over tabs for their profile, skills, constellations and your build, with a rail of the others."""

import html
import re
import time
from datetime import date
from types import SimpleNamespace

from PySide6.QtCore import QEvent, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QPainter, QPen
from PySide6.QtWidgets import (QAbstractButton, QApplication, QBoxLayout, QFrame, QGridLayout, QHBoxLayout, QLayout, QLineEdit,
                               QListWidgetItem, QSizePolicy, QStackedWidget, QToolButton, QVBoxLayout, QWidget)

import gamedata
import kit_changes
import look
import materials
import mechanics
from picture_grid import ELEMENT_ROLE, PICTURE_ROLE, CardGrid, CardRail
from database_parts import Columns, LevelRow, PickButton, PickGroup, Slider, gap, link, prose
from depth import (BigName, Chain, CutText, DarkBar, DeepCard, DeepFolder, ElementChip, KeyPicture, KitKey, Meter,
                   Multiplier, PageGround, PressedPanel, Quote, Raised, RaisedBar, RunBars, Scene, SkillCards, Stars, settle)
from fit import FitLevel, FitMate, FitSet, FitStat, FitWeapon
from gamedata import pretty, rich_html
from kit_switch import Highlight, KitSwitch, merge
from look import Combo, Elided, FileTabs, GearTile, Panel, Picture, Segments, label, push_button
from profile_cards import (BAND, GAP, HEAD, PAD, Fact, FitText, KeyRows, MaterialList, SmallCard, UprightLine, gear_picture,
                           key_picture, run_day)
from search import matches
from widgets import (FlowLayout, clear_layout, glide_to, idle_seconds, lay_out_unseen, scrolling, shape_icon,
                     talents_text)

TABS = ["Profile", "Skills", "Constellations", "My build"]
SORTS = [("Newest first", "newest"), ("Oldest first", "oldest"), ("Name (A–Z)", "name"), ("Rarity", "rarity")]
MODES = {"abyss": "Spiral Abyss", "fearless": "Stygian Fearless", "dire": "Stygian Dire"}
VOICES = {"EN": "English", "CHS": "Chinese", "JP": "Japanese", "KR": "Korean"}
MARGIN = 24  # the page's sides
GRID_PICTURE = 116
RAIL_PICTURE, RAIL_CELL = 58, QSize(64, 66)
VIEW_KEY = "characters_view"  # "grid" or "list"
BUILD_SAVED_DELAY_MS = 800
SWITCH_ROOM = 72  # kept free under a kit for the switch that floats over it
KIT_TABS = 1, 2  # skills and constellations
# where a passive stands among the others: the two from ascending, what's special to the character (their team mechanic's), and
# last the one for exploring, cooking or crafting
PASSIVE_ORDER, SPECIAL = {"1st Ascension Passive": 0, "4th Ascension Passive": 1, "Utility Passive": 3}, 2
UTILITY = re.compile(r"\bExpedition\b|mini-map|(?:swimming|gliding|climbing|sprinting) Stamina|\bswim for\b|Perfect Cooking|healing food|"
                     r"\bcraft(?:s|ing)\b|playing an instrument", re.I)

LOADING_CARD = 120  # the portrait in the middle while a character loads
LOADING_AFTER_MS = 150  # a character who's ready sooner than this is shown without the loading view
LOADING_MIN_MS = 300  # once it's up it stays this long, so that it never only flashes by
THREE_COLUMNS = 900  # a tab this wide has its skills beside each other
KEPT = 24  # the characters looked at last, whose data is kept at hand
FILL_MS, IDLE_S = 120, 0.35  # the tabs that aren't open are made one at a time, when the mouse has been still this long
IMAGE_WAIT_MS = 8000  # longest the loading view waits on the page's images before showing it anyway

MAX_LEVEL = 100  # the stat curves go to 100
START_LEVEL = 90
BANNER_FULL, BANNER_COMPACT = 300, 176  # over the profile, and over the other tabs
BANNER_ABOVE = 18  # room over the banner for the character's head
TALENT_TOP = 10  # the level talents are raised to with materials
BASE_STATS = ("FIGHT_PROP_BASE_HP", "FIGHT_PROP_BASE_ATTACK", "FIGHT_PROP_BASE_DEFENSE")
SKILL_LINES = 7  # how much of a skill's text shows before "Read more"
FEW_MULTIPLIERS = 4


def _day(moment):
    return f"{moment:%b} {moment.day}, {moment.year}"


def _sorted_characters(characters, sort):
    """Order for the grid and the rail. Same-day releases fall back to rarity, then name."""
    by_name = sorted(characters, key=lambda c: c.name)
    if sort == "name":
        return by_name
    if sort == "rarity":
        return sorted(by_name, key=lambda c: -c.rarity)
    by_rarity = sorted(by_name, key=lambda c: -c.rarity)
    # characters without a date sort as the oldest
    return sorted(by_rarity, key=lambda c: c.release.timestamp() if c.release else 0, reverse=(sort == "newest"))


# ---------- the rail's element filter ----------
class _HoverFrame(QFrame):
    """A frame that reports when the mouse leaves it."""

    left = Signal()

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self.left.emit()


class ElementFilter(_HoverFrame):
    """Shows only the chosen element; hovering (or pressing it) slides every option out to the left.

    The options live in a strip parented to `overlay_parent` (the page), so they float over
    the guide instead of pushing the rail's list around.
    """

    changed = Signal(object)  # element name, or None for all

    def __init__(self, overlay_parent):
        super().__init__()
        self.value = None
        layout = look.vbox(self, (5, 5, 5, 5))
        self.current = PickButton("All", tooltip="Filter by element", size=40)
        self.current.clicked.connect(self._open)
        self.current.setFixedWidth(RAIL_PICTURE)
        layout.addWidget(self.current, 0, Qt.AlignCenter)

        self.strip = _HoverFrame(overlay_parent)
        self.strip.setObjectName("LkCard")
        row = look.hbox(self.strip, (6, 6, 6, 6), 5)
        self.buttons = {}
        # elements read left to right, with "All" on the right next to the rail
        for key in gamedata.ELEMENTS + [None]:
            button = PickButton("" if key else "All", element=key, tooltip=pretty(key) if key else "All elements", size=40)
            button.clicked.connect(lambda _=False, k=key: self._choose(k))
            self.buttons[key] = button
            row.addWidget(button)
        self.strip.hide()

        self._close_timer = QTimer(self, singleShot=True, interval=120)
        self._close_timer.timeout.connect(self._close_if_away)
        self.left.connect(self._close_timer.start)
        self.strip.left.connect(self._close_timer.start)
        self._sync()

    def enterEvent(self, event):
        super().enterEvent(event)
        self._open()

    def _open(self):
        self._sync()
        self._close_timer.stop()
        self.strip.adjustSize()
        parent = self.strip.parentWidget()
        top_right = self.mapTo(parent, self.rect().topRight())
        self.strip.move(top_right.x() - self.strip.width() + 1, top_right.y())
        self.strip.show()
        self.strip.raise_()

    def _close_if_away(self):
        cursor = QCursor.pos()
        for widget in (self, self.strip):
            if widget.isVisible() and widget.rect().contains(widget.mapFromGlobal(cursor)):
                return
        self.strip.hide()

    def _choose(self, key):
        self.set_value(key)
        self.strip.hide()  # picking an option closes the strip; hover again to change it
        self.changed.emit(key)

    def set_value(self, key):
        self.value = key
        self._sync()

    def _sync(self):
        for key, button in self.buttons.items():
            button.setChecked(key == self.value)
        self.current.setText("" if self.value else "All")
        self.current.show_kind(self.value)
        self.current.setChecked(bool(self.value))


# ---------- the list of builds ----------
ROW_HEIGHT = 56
NARROW = 1000  # a list narrower than this has tighter columns


def _has_build(build):
    return bool(build.get("weapon_id") or build.get("artifact1"))


class _LevelPick(QToolButton):
    """A level on the list view (constellation, talent, refinement): the value, and a menu of the choices when
    clicked. (Far lighter than a combo box, with 100+ rows of them; and the mouse wheel scrolls the list rather
    than changing a level.)"""

    changed = Signal(int)  # the new index

    def __init__(self, labels, index, tooltip, width):
        super().__init__()
        self.setObjectName("LevelPick")
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(width, 30)
        self._tip = tooltip
        self._labels = labels
        self._index = index
        self.setToolTip(tooltip)
        self.setText(labels[index])
        self.clicked.connect(self._menu)

    def index(self):
        return self._index

    def _mark(self, name, on):
        if on != (self.property(name) == "true"):
            self.setProperty(name, "true" if on else "false")
            self.style().unpolish(self)
            self.style().polish(self)

    def set_quiet(self, on):
        """Greyed: nothing's been filled out for this character."""
        self._mark("quiet", on)

    def set_labels(self, labels, plus=0):
        """New labels for the same choices (a talent's levels with the constellation's levels added)."""
        self._labels = labels
        self._index = min(self._index, len(labels) - 1)
        self.setText(labels[self._index])
        self._mark("boosted", bool(plus))
        self.setToolTip(self._tip + (f"  (+{plus} from the constellation)" if plus else ""))

    def set_index(self, index):
        self._index = index
        self.setText(self._labels[index])

    def _menu(self):
        menu = look.menu(self)
        for i, text in enumerate(self._labels):
            action = menu.addAction(text)
            action.setCheckable(True)
            action.setChecked(i == self._index)
            action.setData(i)
        picked = menu.exec(self.mapToGlobal(self.rect().bottomLeft()))
        if picked is not None and picked.data() != self._index:
            self.set_index(picked.data())
            self.changed.emit(self._index)


class _Who(look.Lit, QAbstractButton):
    """A character on the list: portrait, name and stars. Opens their page."""

    PORTRAIT = 42

    def __init__(self, info, logged, width):
        super().__init__()
        self._name, self._under = info.name, f"{info.rarity}-star{', logged' if logged else ''}"
        self._icon = look.tile_pixmap(None, self.PORTRAIT)
        self.setFixedSize(width, ROW_HEIGHT - 2)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip(f"Open {info.name}'s page")
        self.setAccessibleName(info.name)
        gamedata.load_pixmap(info.icon, self._loaded, bulk=True)

    def _loaded(self, pm):
        if pm is not None:
            self._icon = look.tile_pixmap(pm, self.PORTRAIT)
            self.update()

    def paintEvent(self, _event):
        p = look.painter(self)
        size, top = self.PORTRAIT, (self.height() - self.PORTRAIT) / 2
        look.put(p, QRectF(0, top, size, size), self._icon)
        left, room = size + 10, self.width() - size - 14
        active = self.underMouse() or self.hasFocus()
        p.setPen(QColor(look.HIGHLIGHT if active else look.TEXT))
        for pixels in (13, 12, 11):
            p.setFont(look.font(pixels, bold=True))
            if p.fontMetrics().horizontalAdvance(self._name) <= room:
                break
        p.drawText(QRectF(left, top + 2, room, 20), Qt.AlignVCenter,
                   p.fontMetrics().elidedText(self._name, Qt.ElideRight, int(room)))
        look.write(p, look.font(13), look.SOFT, QRectF(left, top + 21, room, 18), Qt.AlignVCenter, self._under)
        p.end()


def _list_row(cells, narrow):
    """Lays out a row of the list, its heading or a character's: cells is [who, constellation, talents, weapon tile,
    weapon name, refinement, artifact tile, artifact names]."""
    row = look.hbox(margins=(14, 0, 14, 0), spacing=0)
    space = 12 if narrow else 30
    after = (10, space, space, 10, 8, space, 10, 0)
    for n, (cell, room) in enumerate(zip(cells, after)):
        row.addWidget(cell, {4: 3, 7: 4}.get(n, 0))
        if room:
            row.addSpacing(room)
    return row


def _widths(narrow):
    """(who, a level, the space between talents)"""
    return (156, 32, 5) if narrow else (212, 36, 7)


def _list_heading(narrow):
    bar = Panel(look.TILE, corners=(12, 12, 0, 0))
    bar.setFixedHeight(36)
    who, level, between = _widths(narrow)
    cells = []
    for text, width in (("Character", who), ("Const.", level), ("Talents", 3 * level + 2 * between), ("Weapon", 40), ("", None),
                        ("", level), ("Artifacts", 40), ("", None)):
        cell = QWidget()
        if width:
            cell.setFixedWidth(width)
        else:
            cell.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        if text:  # (wider than its column: it runs on over the next)
            words = label(text, "LkStrong")
            words.setParent(cell)
            words.adjustSize()
            words.move(0, 9)
            cell.setFixedHeight(36)
            cell.words = words
        cells.append(cell)
    bar.setLayout(_list_row(cells, narrow))
    for cell in cells:  # (shown over their neighbours instead of being cut off by their own cell)
        if hasattr(cell, "words"):
            cell.words.setParent(bar)
            cell.words.raise_()
    bar.cells = cells
    return bar


class _Heading(QWidget):
    """The list's column headings, kept over their columns."""

    def __init__(self, narrow):
        super().__init__()
        v = look.vbox(self, 0)
        self.bar = _list_heading(narrow)
        v.addWidget(self.bar)

    def _line_up(self):
        self.bar.layout().activate()
        for cell in self.bar.cells:
            if hasattr(cell, "words"):
                cell.words.move(cell.x(), 9)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        QTimer.singleShot(0, self, self._line_up)

    def showEvent(self, event):
        super().showEvent(event)
        QTimer.singleShot(0, self, self._line_up)


class BuildRow(QFrame):
    """One character on the list view: their portrait and name, constellation, talent levels, weapon (with its
    refinement) and artifact sets, each edited right there (saved as it changes)."""

    open = Signal(str)  # the character's page
    saved = Signal(str, dict)  # char_id, the whole build

    def __init__(self, index, info, build, logged, narrow):
        super().__init__()
        self.setFixedHeight(ROW_HEIGHT)
        self.index, self.info = index, info
        self.values = {
            "weapon_id": build.get("weapon_id"),
            "refinement": build.get("refinement") or 1,
            "artifact1": build.get("artifact1"),
            "artifact2": build.get("artifact2"),
            "constellation": build.get("constellation") or 0,
            **{f"talent{i}": build.get(f"talent{i}") or 1 for i in (1, 2, 3)},
        }
        who_width, level, between = _widths(narrow)
        who = _Who(info, logged, who_width)
        who.clicked.connect(lambda: self.open.emit(info.id))
        self.cons_box = _LevelPick([f"C{n}" for n in range(7)], self.values["constellation"], "Constellation", level)
        self.cons_box.changed.connect(self._cons_changed)
        talents = QWidget()
        t = look.hbox(talents, 0, between)
        self.talent_boxes = []
        for i, text in enumerate(("Normal Attack", "Elemental Skill", "Elemental Burst")):
            box = _LevelPick([str(n) for n in range(1, 16)], self.values[f"talent{i + 1}"] - 1, text, level)
            box.changed.connect(self._levels_changed)
            self.talent_boxes.append(box)
            t.addWidget(box)
        self._relabel()
        self.weapon_tile, self.artifact_tile = GearTile(40), GearTile(40)
        self.weapon_tile.clicked.connect(self._pick_weapon)
        self.artifact_tile.clicked.connect(self._pick_artifacts)
        self.weapon_name = Elided("", "LkStrong")
        self.refine_box = _LevelPick([f"R{n}" for n in range(1, 6)], self.values["refinement"] - 1, "Refinement", level)
        self.refine_box.changed.connect(self._refine_changed)
        policy = self.refine_box.sizePolicy()
        policy.setRetainSizeWhenHidden(True)  # (the columns stay lined up without a weapon)
        self.refine_box.setSizePolicy(policy)
        names = QWidget()
        names.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        a = look.vbox(names, 0, 0)
        a.addStretch()
        self.artifact_name, self.artifact_kind = Elided("", "LkStrong"), Elided()
        a.addWidget(self.artifact_name)
        a.addWidget(self.artifact_kind)
        a.addStretch()
        self.setLayout(_list_row([who, self.cons_box, talents, self.weapon_tile, self.weapon_name, self.refine_box,
                                  self.artifact_tile, names], narrow))
        self._show_gear()

    def paintEvent(self, _event):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(look.row(self.info.element)))
        p.fillRect(look.hairline(p, self.height(), self.width(), up=True), QColor(look.PAGE))
        p.end()

    @staticmethod
    def _name(widget, text, chosen):
        name = "LkStrong" if chosen else "LkBody"
        if widget.objectName() != name:
            widget.setObjectName(name)
            widget.style().unpolish(widget)
            widget.style().polish(widget)
        widget.set_full(text)

    def _show_gear(self):
        weapon, sets = gamedata.gear(self.index, self.values)
        self.weapon_tile.set_urls([weapon.icon] if weapon else [])
        self.weapon_tile.setToolTip("Change weapon" if weapon else "Choose a weapon")
        self._name(self.weapon_name, weapon.name if weapon else "Choose a weapon", weapon)
        self.refine_box.setVisible(bool(weapon))
        self.artifact_tile.set_urls([s.icon for s in sets])
        self.artifact_tile.setToolTip("Change artifact sets" if sets else "Choose artifact sets")
        self._name(self.artifact_name, sets[0].name if sets else "Choose artifact sets", sets)
        self._name(self.artifact_kind, sets[1].name if len(sets) > 1 else "4-piece", len(sets) > 1)
        self.artifact_kind.setVisible(bool(sets))
        for box in (self.cons_box, *self.talent_boxes):
            box.set_quiet(not _has_build(self.values))

    def _relabel(self):
        """The talent levels as they show with the constellation's levels added (the base level is kept)."""
        added = gamedata.talent_boosts_at(self.info.id, self.cons_box.index())
        for box, plus in zip(self.talent_boxes, added):
            box.set_labels([str(base + plus) for base in range(1, 16 - plus)], plus)

    def _save(self):
        self.saved.emit(self.info.id, dict(self.values))

    def _cons_changed(self, n):
        self.values["constellation"] = n
        self._relabel()  # (the base levels stay; what's listed shows the constellation's levels)
        for i, box in enumerate(self.talent_boxes):  # (a base level above what's listed now comes down to it)
            self.values[f"talent{i + 1}"] = box.index() + 1
        self._save()

    def _levels_changed(self, _=None):
        for i, box in enumerate(self.talent_boxes):
            self.values[f"talent{i + 1}"] = box.index() + 1
        self._save()

    def _refine_changed(self, i):
        self.values["refinement"] = i + 1
        self._show_gear()
        self._save()

    def _pick_weapon(self):
        from dialogs import WeaponDialog

        weapons = [w for w in self.index.weapons.values() if w.type == self.info.weapon_type]
        dialog = WeaponDialog(weapons, self.values["weapon_id"], self.values["refinement"], self.window())
        if dialog.exec() and dialog.weapon_id:
            self.values.update(weapon_id=dialog.weapon_id, refinement=dialog.refinement)
            self.refine_box.set_index(dialog.refinement - 1)
            self._show_gear()
            self._save()

    def _pick_artifacts(self):
        from dialogs import ArtifactDialog

        dialog = ArtifactDialog(self.index.artifacts.values(), (self.values["artifact1"], self.values["artifact2"]),
                                self.window())
        if dialog.exec() and dialog.chosen:
            chosen = dialog.chosen + [None]
            self.values.update(artifact1=chosen[0], artifact2=chosen[1])
            self._show_gear()
            self._save()


# ---------- a character's page ----------
class ProfileBanner(Raised, QWidget):
    """The character standing in front of their namecard, with their name, and a bar of facts and the page's button along
    the bottom. Compact over the tabs that are long reads, where the bar says what matters on that tab."""

    shadow_radius, shadow_strength = 20, 1.0

    def __init__(self):
        super().__init__()
        self._tab = None
        self._drawn = None  # (size, the banner drawn at it)
        self.scene = Scene(self._redraw)
        v = look.vbox(self, 0, 0)
        v.addSpacing(BANNER_ABOVE)
        self.actions = QWidget()
        self.buttons = look.hbox(self.actions, 0, 10)
        self.names, self.stars, self.titles, self.chips = [], [], [], []
        self._views = [self._build_full(), self._build_compact()]
        for view in self._views:
            v.addWidget(view)
        self.set_tab(0)

    def _parts(self, size, star, chip):
        """A name, stars, title and chip, filled in together with the other view's."""
        out = BigName(size), Stars(star), Elided("", "LkEpithet"), ElementChip(chip)
        for known, new in zip((self.names, self.stars, self.titles, self.chips), out):
            known.append(new)
        return out

    def _build_full(self):
        view = QWidget()
        v = look.vbox(view, (14, 18, 14, 14), 0)
        name, stars, title, chip = self._parts(46, 17, 28)
        self.quote = Quote()
        words = look.vbox(margins=(14, 0, 14, 0), spacing=0)
        words.addWidget(stars, 0, Qt.AlignLeft)
        words.addWidget(name)
        words.addWidget(title)
        words.addSpacing(9)
        words.addWidget(chip, 0, Qt.AlignLeft)
        words.addSpacing(10)
        words.addWidget(self.quote)
        v.addLayout(words)
        v.addStretch()
        self.bar = DarkBar()
        self.bar.setFixedHeight(56)
        self._bar_row = look.hbox(self.bar, (20, 0, 14, 0), 16)
        self.facts = {}
        for key in ("Region", "Affiliation", "Birthday", "Constellation", "Released"):
            column = look.vbox(spacing=1)
            column.addStretch()
            column.addWidget(Elided(key))
            self.facts[key] = Elided("", "LkStrong")
            column.addWidget(self.facts[key])
            column.addStretch()
            self._bar_row.addLayout(column, 1)
        v.addWidget(self.bar)
        return view

    def _build_compact(self):
        view = QWidget()
        v = look.vbox(view, (12, 10, 12, 12), 0)
        name, stars, title, chip = self._parts(36, 15, 27)
        name.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
        first = look.hbox(margins=(14, 0, 0, 0), spacing=12)
        first.addWidget(name)
        first.addWidget(stars)
        first.addStretch()
        v.addLayout(first)
        v.addSpacing(4)
        second = look.hbox(margins=(14, 0, 0, 0), spacing=14)
        second.addWidget(chip)
        title.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Preferred)
        second.addWidget(title)
        second.addStretch(1)
        v.addLayout(second)
        v.addStretch()
        self.tab_bar = DarkBar()
        self.tab_bar.setFixedHeight(52)
        self._tab_row = look.hbox(self.tab_bar, (18, 0, 12, 0), 20)
        self._tab_facts = {n: QWidget() for n in (1, 2, 3)}  # tab: what the bar says on it
        for widget in self._tab_facts.values():
            look.hbox(widget, 0, 14)
            self._tab_row.addWidget(widget, 1)
        self.edit = QWidget()  # (My build's button, in place of the others)
        self.edit_row = look.hbox(self.edit, 0)
        self._tab_row.addWidget(self.edit, 0, Qt.AlignVCenter)
        v.addWidget(self.tab_bar)
        self._spare = []  # facts a narrow window leaves out
        return view

    def set_facts(self, tab, facts):
        """facts: [(widget, its share of the room, whether a narrow window can do without it)]"""
        row = self._tab_facts[tab].layout()
        self._spare = [w for w in self._spare if w.parent() is not self._tab_facts[tab]]
        clear_layout(row)
        for widget, share, spare in facts:
            row.addWidget(widget, share)
            if spare:
                self._spare.append(widget)
        self._fit()

    def show_character(self, info, title, facts):
        """facts: {what: value} for the bar."""
        self.scene.show_character(info)
        self.bar.set_element(info.element)
        self.tab_bar.set_element(info.element)
        color = look.ink(info.element)
        for name, stars, epithet, chip in zip(self.names, self.stars, self.titles, self.chips):
            name.set_full(info.name, info.element)
            stars.set_count(info.rarity)
            epithet.set_full(title)
            epithet.setStyleSheet(f"color: {color}; /* fixed */")
            chip.set_kind(info.element, f"{pretty(info.element)} {gamedata.weapon_type_name(info.weapon_type)}")
        for n, (key, value) in enumerate(self.facts.items()):
            value.set_full(facts.get(key) or "Unknown")
            # (each as wide as what's in it needs, when there isn't room for them all)
            self._bar_row.setStretch(n, max(60, value.sizeHint().width()))
        self.update()

    def set_tab(self, n):
        """0: the profile."""
        if n == self._tab:
            return
        self._tab = n
        for row in (self._bar_row, self._tab_row):
            row.removeWidget(self.actions)
        (self._tab_row if n else self._bar_row).addWidget(self.actions, 0, Qt.AlignVCenter)
        self.actions.setVisible(n != 3)
        self.edit.setVisible(n == 3)
        for tab, widget in self._tab_facts.items():
            widget.setVisible(tab == n)
        for view, on in zip(self._views, (not n, bool(n))):
            view.setVisible(on)
        self.setFixedHeight(BANNER_ABOVE + (BANNER_COMPACT if n else BANNER_FULL))
        self.update()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit()

    def _fit(self):
        narrow = self.width() < 900  # (the art is closer: the words keep to their side)
        self.names[0].setMaximumWidth(round(self.width() * 0.42) if narrow else 620)
        self.names[1].setMaximumWidth(round(self.width() * 0.36) if narrow else 480)
        self.titles[1].setMaximumWidth(round(self.width() * 0.26) if narrow else 420)
        self.quote.setMaximumWidth(round(self.width() * 0.42) if narrow else 420)
        self._bar_row.setSpacing(8 if narrow else 16)
        self._bar_row.setContentsMargins(16 if narrow else 20, 0, 10 if narrow else 14, 0)
        self._tab_row.setSpacing(12 if narrow else 20)
        for widget in self._tab_facts.values():
            widget.layout().setSpacing(8 if narrow else 14)
        for widget in self._spare:
            widget.setVisible(not narrow)

    def frame(self):
        """The banner itself, without the room above it."""
        return QRectF(0, BANNER_ABOVE, self.width(), self.height() - BANNER_ABOVE)

    def shadow_area(self):
        return self.frame()

    def _redraw(self):
        self._drawn = None
        self.update()

    def paintEvent(self, _event):
        ratio = self.devicePixelRatioF()
        w, h = look.extent(self)
        key = w, h, ratio
        if self._drawn is None or self._drawn[0] != key:  # (kept: pointing at a button in it repaints it)
            picture = look.canvas(w, h, ratio)
            self._draw(picture, ratio)
            self._drawn = key, picture
        p = QPainter(self)
        look.paste(p, self._drawn[1])
        p.end()

    def _draw(self, picture, ratio):
        p = look.painter(picture)
        if self._tab:
            place = 2.05, 0.72, 0.18, ((0, 255), (0.3, 232), (0.52, 90), (0.73, 0))
        else:
            place = 1.42, 0.7, 0.16, ((0, 255), (0.28, 228), (0.5, 90), (0.72, 0))
        over = (0, 255), (0.26, 190), (0.42, 0), (1, 0)
        if self.width() < 900:  # (the words reach further into the art)
            place = *place[:3], ((0, 255), (0.4, 235), (0.58, 110), (0.76, 0))
            over = (0, 255), (0.36, 215), (0.54, 0), (1, 0)
        frame = self.frame()
        frame.setBottomRight(look.whole_of(p).bottomRight())
        self.scene.paint(p, frame, 20, *place, over, ratio)
        p.end()


class TalentCard(DeepCard):
    """A talent or constellation: symbol, what it is, name and text; a skill's multipliers at a level."""

    def __init__(self, icon, element, kicker, name, rich, cut=False, notes=(), upgrades=None, level=1, number=None, unlocked=None):
        """cut: only the start of the text shows at first; notes: cooldown, energy; number: which constellation it is;
        unlocked: whether they have it (None: not known)."""
        super().__init__(spacing=12)
        self._element, self._number, self._unlocked = element, number, unlocked
        self.box, self.extra, self.more, self.opened = None, [], None, False  # the multipliers: those past the first few, their link
        head = look.hbox(spacing=14)
        size = 56 if cut or number else 46
        head.addWidget(KeyPicture(icon, element, size, circle=bool(number), unlit=unlocked is False), 0, Qt.AlignTop)
        names = look.vbox(spacing=1)
        what = label("Unlocked" if unlocked else kicker)
        if unlocked:
            what.setStyleSheet(f"color: {look.ink(element)}; /* fixed */")
        names.addWidget(what)
        title = label(name, "LkTitle")
        title.setWordWrap(True)  # (some constellations are a whole sentence)
        names.addWidget(title)
        names.addStretch()
        head.addLayout(names, 1)
        if number:
            head.addSpacing(34)  # (its number is there)
        self.body.addLayout(head)
        if notes:
            row = look.hbox(spacing=6)
            for note in notes:
                row.addWidget(label(note, "LkPill"))
            row.addStretch()
            self.body.addLayout(row)
        self.cut, self.words = CutText(rich) if cut else None, None
        if not cut:
            self.words = prose(rich)
        self.body.addWidget(self.cut or self.words)
        rows = [d for d in upgrades[0].description if d and "|" in d] if upgrades else []
        if rows:
            self.box = self._multipliers(rows, upgrades, level, element)
            self.body.addWidget(self.box, 1)
        else:
            self.body.addStretch(1)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        words = self.text_label()
        sheet = "font-size: 15px" if self.width() >= 480 and not self._number else ""
        if words.styleSheet() != sheet:
            words.setStyleSheet(sheet)

    def text_label(self):
        return self.cut.text if self.cut else self.words

    def set_text(self, rich):
        self.text_label().setText(rich)
        if self.cut:
            self.cut.refit()

    def few(self):
        """Only the first few multipliers (unless all of them were asked for)."""
        if self.extra and not self.opened:
            for line in self.extra:
                line.hide()
            self.more.show()

    def fill_up(self):
        """As many more of the multipliers as there's room for beside a taller card."""
        if not self.extra or self.opened:
            return
        spare = self.box.height() - self.box.layout().heightForWidth(self.box.width())
        for line in self.extra:
            need = line.heightForWidth(self.box.width() - 28)
            if need > spare:
                return
            spare -= need
            line.show()
        self.more.hide()

    def paintEvent(self, event):
        super().paintEvent(event)
        if not self._number:
            return
        p = look.painter(self, smooth=False)
        big = look.font(56, bold=True)
        big.setBold(True)
        p.setFont(big)
        p.setPen(QColor(look.mix(look.CARD, look.colour(self._element), (0.12 if look.DARK else 0.24) if self._unlocked is False else 0.34)))
        p.drawText(QRectF(self.width() - 76, 4, 60, 66), Qt.AlignRight | Qt.AlignVCenter, str(self._number))
        if self._unlocked:
            p.setPen(QPen(QColor(look.colour(self._element) if look.DARK else look.shade(self._element, 0.3)), 1.5))
            p.setBrush(Qt.NoBrush)
            look.box(p, look.snap(p, self.rect()).adjusted(0.75, 0.75, -0.75, -0.75), 11.5)
        p.end()

    def _multipliers(self, rows, upgrades, level, element):
        """The talent's numbers at the level the slider is on (the first few, until asked for them all)."""
        box = PressedPanel(element)
        v = look.vbox(box, (14, 10, 14, 8), 0)
        lines, extra = [], []
        for n, text in enumerate(rows):
            name, template = text.split("|", 1)
            line = Multiplier(gamedata.clean(name), [gamedata.format_multiplier(template, u.params) for u in upgrades])
            lines.append(line)
            if n >= FEW_MULTIPLIERS:
                extra.append(line)
            rows[n] = line

        def show(at):
            for line in lines:
                line.show_level(at)

        v.addWidget(LevelRow("Multipliers", 1, len(upgrades), max(1, min(level, len(upgrades))),
                             lambda n: f"Level {upgrades[n - 1].level} / {upgrades[-1].level}", show, "LkStrong", "LkTagPill",
                             element))
        rows[0].first = True
        for line in rows:
            v.addWidget(line, 1)
        v.addStretch()
        if len(extra) > 1:  # (one more fits as well as the link would)
            def toggle():
                opened = self.opened = extra[-1].isHidden()
                for line in extra:
                    line.setVisible(opened)
                more.setText("Show fewer" if opened else f"All {len(rows)} multipliers")
                settle(box)

            more = link("", toggle)
            for line in extra:
                line.hide()
            more.setText(f"All {len(rows)} multipliers")
            v.addWidget(more, 0, Qt.AlignLeft)
            self.extra, self.more = extra, more
        return box


class PassiveRow(DeepCard):
    """A passive talent on a row of its own: its symbol and name on the left, and all of its text beside them (or under them,
    in a narrow window)."""

    SIDE, NARROW = 270, 720  # how wide the left part is; a row narrower than this has the text under it
    cut = None  # (nothing of the text is ever cut off: see TalentCard)

    def __init__(self, icon, element, kicker, name, rich):
        super().__init__(spacing=0)
        self.body.setContentsMargins(18, 13, 20, 13)
        self._row = QBoxLayout(QBoxLayout.LeftToRight)
        self._side = QWidget()
        head = look.hbox(self._side, 0, 14)
        head.addWidget(KeyPicture(icon, element, 46), 0, Qt.AlignTop)
        names = look.vbox(spacing=1)
        names.addWidget(label(kicker))
        title = label(name.removeprefix(f"{kicker}: "), "LkTitle")
        title.setWordWrap(True)
        names.addWidget(title)
        names.addStretch()
        head.addLayout(names, 1)
        self._row.addWidget(self._side, 0, Qt.AlignTop)
        self.words = prose(rich)
        beside = look.vbox(spacing=0)
        beside.addStretch()  # (a text of a line or two stands in the middle of the row)
        beside.addWidget(self.words)
        beside.addStretch()
        self._row.addLayout(beside, 1)
        self.body.addLayout(self._row)
        self._stack(False)

    def _stack(self, narrow):
        self._row.setDirection(QBoxLayout.TopToBottom if narrow else QBoxLayout.LeftToRight)
        self._row.setSpacing(10 if narrow else 24)
        self._side.setMinimumWidth(0 if narrow else self.SIDE)
        self._side.setMaximumWidth(16777215 if narrow else self.SIDE)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        narrow = event.size().width() < self.NARROW
        if narrow != (self._row.direction() == QBoxLayout.TopToBottom):
            self._stack(narrow)

    def text_label(self):
        return self.words

    def set_text(self, rich):
        self.words.setText(rich)


class LevelStats(DeepCard):
    """Base stats and the ascension stat (which stands out) at the level the slider is on."""

    def __init__(self, detail, curve, element):
        super().__init__(spacing=8)
        self.body.setContentsMargins(PAD, 14, PAD, 16)
        self.values = {}
        tiles = []
        for prop in gamedata.character_stats(detail, curve, START_LEVEL):
            ascension = prop not in BASE_STATS
            tile = FitStat(gamedata.stat_name(prop), "", element, lit=ascension)
            if ascension:
                tile.setToolTip("Ascension stat: grows each time they ascend")
            self.values[prop] = tile
            tiles.append(tile)
        pill = label("", "LkPill")
        pill.setFixedWidth(80)
        pill.setAlignment(Qt.AlignCenter)

        def show(level):
            pill.setText(f"Level {level}")
            for prop, value in gamedata.character_stats(detail, curve, level).items():
                if prop in self.values:
                    self.values[prop].set_full(gamedata.format_stat(prop, value))

        # up to level 100 (the game's levels past 90), starting at the usual 90
        slider = Slider(1, MAX_LEVEL, START_LEVEL, element)
        slider.setAccessibleName("Level stats")
        slider.valueChanged.connect(show)
        top = QWidget()
        top.setFixedHeight(HEAD)
        head = look.hbox(top, 0, 18)
        head.addWidget(label("Level stats", "LkCardTitle"))
        head.addWidget(slider, 1)
        head.addWidget(pill)
        self.body.addWidget(top)
        self.body.addWidget(Columns(tiles, 100, 4, 8))
        show(START_LEVEL)


class Voices(DeepCard):
    """Who voices them, in each language."""

    def __init__(self, voices):
        super().__init__()
        self.setMinimumHeight(48)
        self.setMaximumHeight(72)
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Expanding)  # (down to where the materials end)
        self.body.setContentsMargins(PAD, 0, PAD, 0)
        row = look.hbox(spacing=0)
        self.languages, self.names, self.pairs = [], [], []
        for n, cv in enumerate(voices):
            if n:
                row.addStretch(1)
            language = VOICES.get(str(cv.lang), str(cv.lang))
            short = label({"CHS": "CN"}.get(str(cv.lang), str(cv.lang)))
            name = Elided(cv.va, "LkStrong")
            name.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Preferred)
            name.setToolTip(f"{language} voice: {cv.va}")
            pair = QBoxLayout(QBoxLayout.LeftToRight)
            pair.setSpacing(6)
            pair.addWidget(short)
            pair.addWidget(name)
            row.addLayout(pair)
            self.pairs.append(pair)
            self.languages.append((short, short.text(), language))
            self.names.append(name)
        self.body.addLayout(row)
        self._large = False

    def resizeEvent(self, event):
        super().resizeEvent(event)
        large = self.width() >= 860
        if large != self._large:
            self._large = large
            for pair in self.pairs:  # (the language over the name)
                pair.setDirection(QBoxLayout.TopToBottom if large else QBoxLayout.LeftToRight)
                pair.setSpacing(0 if large else 6)
                pair.setContentsMargins(0, 10 if large else 0, 0, 10 if large else 0)
            for words, short, language in self.languages:
                words.setText(language if large else short)
                words.setStyleSheet("font-size: 14px" if large else "")
            for name in self.names:
                name.set_size(16 if large else None)


class ProfileCards(QWidget):
    """The profile's cards with the list of materials beside them, or under them when there's no room."""

    WIDE = 900

    def __init__(self, cards, needs):
        super().__init__()
        self._cards = cards, needs
        self._wide = None
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(GAP)
        self.grid.setSizeConstraint(QLayout.SetNoConstraint)
        for card in self._cards:
            card.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self._arrange(True)

    def minimumSizeHint(self):
        return QSize(200, super().minimumSizeHint().height())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._arrange(event.size().width() >= self.WIDE)
        if self._wide:
            self.grid.setColumnStretch(1, 395 if event.size().width() > 1400 else 464)

    def _arrange(self, wide):
        if wide == self._wide:
            return
        self._wide = wide
        for card in self._cards:
            self.grid.removeWidget(card)
        for n, card in enumerate(self._cards):
            self.grid.addWidget(card, 0 if wide else n, n if wide else 0)
        for column, share in enumerate((590, 464) if wide else (1, 0)):
            self.grid.setColumnStretch(column, share)
        self.updateGeometry()


class CharacterPage(look.Page):
    visited = Signal(str)
    add_requested = Signal(str)
    open_home = Signal(str)
    open_log = Signal(str)  # a logged character's character log
    message = Signal(str)
    done = Signal(str)  # something that worked
    build_saved = Signal()  # a build was edited on the list (once the edits stop)

    def __init__(self, store):
        super().__init__()
        self.store = store
        self.index = None
        self._logged = set()
        self._built = set()  # characters with a build filled out (the "Has build" filter)
        self.current_id = None
        self.element_filter = None  # shared by the grid's buttons and the rail's hover filter
        self._request = 0
        self._pending = None  # the request still loading, if any
        self._markup = {}
        self._kinds = {}  # char_id -> their team mechanics (mechanics.KINDS)
        self._test_build = None  # what the newest test build changes (kit_changes.load), when unreleased content is shown
        self._test_asked = None  # the version it was asked for
        self._kit, self._kit_on, self._kit_tested = {}, False, False  # talent / constellation -> (its text, the updated one);
        # whether those are shown; whether they're the test build's
        self._kit_cards = {tab: {} for tab in KIT_TABS}  # tab -> {talent / constellation: its card}
        self._unseen = set()  # tabs that haven't shown what the switch changed yet
        self._detail = None
        self._info = None
        self._tab = 0
        self._on_page = False  # a character's page is open (the grid stays in view until it's ready)
        self._grid_at = 0  # when the grid was opened
        self._fetched = {}  # char_id -> what their page is made from
        self._unfilled = set()  # the tabs that haven't been made for this character yet
        self._arranged = {}  # tab -> the width it was last arranged at
        self._fill_timer = QTimer(self, singleShot=True, interval=FILL_MS)
        self._fill_timer.timeout.connect(self._fill_unseen)

        # Two modes: 0 = every character (landing), 1 = one character's page.
        self.mode = QStackedWidget()
        outer = look.vbox(self, 0)
        outer.addWidget(self.mode)
        self.mode.addWidget(self._build_browse_view())
        detail = QWidget()
        layout = look.hbox(detail, 0, 0)
        self.mode.addWidget(detail)

        self.scroll = look.scroll_area()
        content = PageGround()
        c = look.vbox(content, (MARGIN, 6, 14, 6), 0)

        self.banner = ProfileBanner()
        c.addWidget(self.banner)
        c.addSpacing(12)
        self.tabs = FileTabs()
        self.tabs.picked.connect(self.show_tab)
        c.addWidget(self.tabs)
        self.folder = DeepFolder(look.CARD)
        f = look.vbox(self.folder, (16, 14, 16, 14))
        # One widget per tab; only the open one is shown, so each tab is only as tall as its content.
        self.tab_pages, self.tab_layouts = [], []
        for _ in TABS:
            page = QWidget()
            v = look.vbox(page, 0, 14)
            page.hide()
            self.tab_pages.append(page)
            self.tab_layouts.append(v)
            f.addWidget(page)
        c.addWidget(self.folder)
        self.under_switch = QWidget()
        self.under_switch.setFixedHeight(0)
        c.addWidget(self.under_switch)
        c.addStretch()
        self.scroll.setWidget(content)
        # while a character's page is fetched and built: their portrait and "Loading …" in the middle, in place
        # of the page, which then appears complete (rather than the old character being swapped out piece by piece)
        self.detail_stack = QStackedWidget()
        self.detail_stack.addWidget(self._build_loading_view())
        self.detail_stack.addWidget(self.scroll)
        self.switch = KitSwitch(self.detail_stack)  # (over the page, so that it's at hand wherever that's scrolled to)
        self.switch.toggled.connect(self._switch_kit)
        self.detail_stack.installEventFilter(self)
        self.detail_stack.currentChanged.connect(lambda _: self._place_switch())
        self.highlight = Highlight(self)
        layout.addWidget(self.detail_stack, 1)
        layout.addWidget(self._build_rail())  # the other characters, on the right

    def _build_loading_view(self):
        view = QWidget()
        v = look.vbox(view, spacing=14)
        v.addStretch()
        self.loading_card = Picture(None, LOADING_CARD, 20)
        v.addWidget(self.loading_card, 0, Qt.AlignHCenter)
        self.loading_text = label("", "LkTitle")
        self.loading_text.setAlignment(Qt.AlignCenter)
        self.loading_text.setWordWrap(True)
        v.addWidget(self.loading_text)
        v.addStretch()
        return view

    def _show_loading(self, info, request, text=None):
        """Show the loading view for a character (or an error message), if that load is still the current one."""
        if request != self._request:
            return
        self.loading_text.setText(text or f"Loading {info.name}…")
        self.loading_card.set_url(info.icon)
        self.loading_card.show()
        self.detail_stack.setCurrentIndex(0)
        if self._on_page:
            self.mode.setCurrentIndex(1)
        self.detail_stack.setUpdatesEnabled(True)

    # ----- landing: every character at once -----
    def _build_browse_view(self):
        view = QWidget()
        v = look.vbox(view, (MARGIN, 6, 14, 0), 12)
        top = look.hbox(margins=(0, 0, 10, 0), spacing=12)  # (the grid's scrollbar is beyond this)
        top.addWidget(label("Characters", "LkHeading"))
        self.count_label = label()
        top.addWidget(self.count_label)
        top.addStretch(1)
        self.search = QLineEdit(placeholderText="Filter by name")
        self.search.setObjectName("LkInput")
        self.search.setMinimumWidth(120)
        self.search.setMaximumWidth(220)
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.apply_filter)
        top.addWidget(self.search, 2)
        self.sort_box = Combo()
        for text, key in SORTS:
            self.sort_box.addItem(text, key)
        self.sort_box.setToolTip("Sort by")
        self.sort_box.currentIndexChanged.connect(lambda _: self.index and self.populate())
        top.addWidget(self.sort_box)
        self.view_box = Segments([("grid", "Grid", "Character portraits"),
                                  ("list", "List", "Every character's build: constellation, talents, weapon and artifacts\n"
                                                   "(edit them right there)")], "grid")
        self.view_box.picked.connect(self._set_view)
        self.view_box.setFixedHeight(35)
        top.addWidget(self.view_box)
        v.addLayout(top)

        filters = QWidget()
        row = FlowLayout(filters, spacing=6)
        self.all_button = PickButton("All", tooltip="Clear all filters")
        self.all_button.setChecked(True)
        self.all_button.clicked.connect(self.clear_filters)
        rarity = {r: PickButton(f"{r}-star", tooltip=f"{r}-star characters") for r in (5, 4)}
        elements = {e: PickButton(element=e, tooltip=pretty(e)) for e in gamedata.ELEMENTS}
        weapons = {t: PickButton(weapon=t, tooltip=gamedata.weapon_type_name(t)) for t in gamedata.WEAPON_TYPES}
        self.rarity_group = PickGroup(rarity, self)
        self.rarity_group.changed.connect(lambda _: self.apply_filter())
        self.element_group = PickGroup(elements, self)
        self.element_group.changed.connect(self.set_element_filter)
        self.weapon_group = PickGroup(weapons, self)
        self.weapon_group.changed.connect(lambda _: self.apply_filter())
        self.built_button = PickButton("Has build", tooltip="Only characters you've filled out a build for")
        self.built_button.clicked.connect(lambda _=False: self.apply_filter())
        self.region_box, self.team_box = Combo(), Combo()
        self.region_box.setToolTip("Where they're from")
        self.team_box.setToolTip("The team mechanic their kit has a part in")
        for box in (self.region_box, self.team_box):
            box.setFixedHeight(34)
            box.currentIndexChanged.connect(lambda _: self.apply_filter())
        for widget in (self.all_button, *rarity.values(), gap(4), *elements.values(), gap(4), *weapons.values(), gap(4),
                       self.built_button, self.region_box, self.team_box):
            row.addWidget(widget)
        bar = look.hbox(margins=(0, 0, 10, 0))
        bar.addWidget(RaisedBar(filters))
        v.addLayout(bar)

        self.grid = CardGrid(GRID_PICTURE, 1)
        self.plain_under(self.grid)
        self.grid.itemClicked.connect(lambda item: self.show_item(item.data(Qt.UserRole)))
        # list view: one row per character with their build, edited in place (built the first time it's shown)
        listing = QWidget()
        table = look.vbox(listing, 0, 0)
        self.heading_row = QHBoxLayout()
        table.addLayout(self.heading_row)
        self.build_list = look.scroll_area()
        self.build_list.verticalScrollBar().valueChanged.connect(lambda _: self._fill_visible())
        self.build_list.viewport().installEventFilter(self)  # (resized: more rows may fit)
        table.addWidget(self.build_list, 1)
        self._rows = {}  # char_id -> its slot on the list
        self._list_stale = True
        self._narrow = False
        self._heading = None
        self.views = QStackedWidget()
        self.views.addWidget(self.grid)
        self.views.addWidget(listing)
        v.addWidget(self.views, 1)
        self._save_timer = QTimer(self, singleShot=True, interval=BUILD_SAVED_DELAY_MS)
        self._save_timer.timeout.connect(self.build_saved)
        self._set_view(self.store.get_setting(VIEW_KEY, "grid"), remember=False)
        return view

    def _set_view(self, view, remember=True):
        self.view_box.buttons[view].setChecked(True)
        if remember:
            self.store.set_setting(VIEW_KEY, view)
        self.views.setCurrentIndex(1 if view == "list" else 0)
        if view == "list":
            self._fill_list()
            QTimer.singleShot(0, self._fill_visible)

    def _fill_list(self):
        """(Re)build the list's rows, in the grid's order, if the characters or their builds changed."""
        if not self.index or not self._list_stale:
            return
        self._list_stale = False
        clear_layout(self.heading_row)
        self._heading = _Heading(self._narrow)
        self.heading_row.addWidget(self._heading)
        self._line_heading_up()
        bar = self.build_list.verticalScrollBar().value()
        content = QWidget()
        col = look.vbox(content, (0, 0, 0, 20), 0)
        # a row-sized slot per character; the row in it is only made once it scrolls near the view (styling 100+
        # rows of pickers and pictures at once takes seconds)
        self._rows = {}
        for i in range(self.grid.count()):
            slot = QWidget()
            slot.setFixedHeight(ROW_HEIGHT)
            QVBoxLayout(slot).setContentsMargins(0, 0, 0, 0)
            if self.grid.item(i).isHidden():  # (never setHidden(False) here: with no parent yet, that opens a window)
                slot.hide()
            self._rows[self.grid.item(i).data(Qt.UserRole)] = slot
            col.addWidget(slot)
        col.addStretch()
        self.build_list.setWidget(content)
        QTimer.singleShot(0, lambda: (self.build_list.verticalScrollBar().setValue(bar), self._fill_visible()))

    def _line_heading_up(self):
        """The heading ends where the rows do (they stop short of the scrollbar)."""
        self.heading_row.setContentsMargins(0, 0, max(0, self.build_list.width() - self.build_list.viewport().width()), 0)

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Resize and obj is self.build_list.viewport():
            QTimer.singleShot(0, self._list_resized)
        elif event.type() == QEvent.Resize and obj is getattr(self, "detail_stack", None):
            self._place_switch()
        return super().eventFilter(obj, event)

    def _list_resized(self):
        narrow = self.build_list.viewport().width() < NARROW
        if narrow != self._narrow:
            self._narrow, self._list_stale = narrow, True
            if self.views.currentIndex() == 1:
                self._fill_list()
        self._line_heading_up()
        self._fill_visible()

    def _fill_visible(self):
        """Make the rows in (or just past) the list's view."""
        if self.views.currentIndex() != 1 or not self._rows:
            return
        top = self.build_list.verticalScrollBar().value() - ROW_HEIGHT
        bottom = top + self.build_list.viewport().height() + 4 * ROW_HEIGHT
        for char_id, slot in self._rows.items():
            if slot.isHidden() or slot.layout().count() or not (top <= slot.y() + ROW_HEIGHT and slot.y() <= bottom):
                continue
            row = BuildRow(self.index, self.index.characters[char_id], self.store.my_build(char_id) or {},
                           char_id in self._logged, self._narrow)
            row.open.connect(self.show_item)
            row.saved.connect(self._row_saved)
            slot.layout().addWidget(row)

    def _row_saved(self, char_id, values):
        self.store.set_my_build(char_id, values)
        if _has_build(values):
            self._built.add(char_id)
        else:
            self._built.discard(char_id)
        self.done.emit(f"Saved {self.index.characters[char_id].name}'s build")
        self._save_timer.start()  # (other pages catch up once the edits stop)

    # ----- the rail beside a character's page -----
    def _build_rail(self):
        panel = QFrame()
        panel.setObjectName("LkSide")
        panel.setFixedWidth(88)
        v = look.vbox(panel, (8, 6, 8, 8), 6)
        back = push_button("", "LkSecond", self.show_grid, "All characters")
        back.setAccessibleName("All characters")
        back.setIcon(shape_icon("grid", look.HIGHLIGHT))
        back.setIconSize(QSize(20, 20))
        back.setFixedSize(RAIL_PICTURE, 38)
        self.rail_filter = ElementFilter(overlay_parent=self)
        self.rail_filter.changed.connect(self.set_element_filter)
        self.rail = CardRail(RAIL_PICTURE, RAIL_CELL)
        self.rail.picked.connect(lambda item: item.data(Qt.UserRole) != self.current_id and self.show_item(item.data(Qt.UserRole)))
        v.addWidget(back, 0, Qt.AlignHCenter)
        v.addWidget(self.rail_filter, 0, Qt.AlignHCenter)
        v.addWidget(self.rail, 1)
        return panel

    def moving(self):
        """Another place on this page is about to open. (history.History takes this over.)"""

    def place(self):
        """Which place is open (everyone or one character), and how it's left: for history.History."""
        if not self._on_page:
            return ("all", self.element_filter), {"filters": self._filters()}
        return ("one", self.current_id), {"filters": self._filters(), "tab": self._tab, "at": self.scroll.verticalScrollBar().value()}

    def still_there(self, which):
        return which[0] == "all" or bool(self.index) and which[1] in self.index.characters

    def go_to(self, which, details):
        self._set_filters(details["filters"])
        if which[0] == "all":
            self.show_grid()
            return
        if which[1] == self.current_id and self._info is not None and self._info.id == which[1]:
            if details["tab"] != self._tab:
                self.show_tab(details["tab"])
        else:
            self._tab = details["tab"]
        self.show_item(which[1], at=details["at"])

    def _filters(self):
        return (self.element_filter, self.rarity_group.value, self.weapon_group.value, self.built_button.isChecked(),
                self.region_box.currentData(), self.team_box.currentData(), self.search.text())

    def _set_filters(self, filters):
        if filters == self._filters():
            return
        element, rarity, weapon, built, region, team, text = filters
        self.rarity_group.set_value(rarity)
        self.weapon_group.set_value(weapon)
        self.built_button.setChecked(built)
        for box, value in ((self.region_box, region), (self.team_box, team)):
            box.blockSignals(True)
            box.setCurrentIndex(max(0, box.findData(value)))
            box.blockSignals(False)
        self.search.blockSignals(True)
        self.search.setText(text)
        self.search.blockSignals(False)
        self.set_element_filter(element)

    def show_grid(self):
        self.moving()
        self.rail_filter.strip.hide()
        self.apply_filter()
        if self.views.currentIndex() == 1:
            self._fill_list()  # (a build edited on a character's page)
        self._on_page, self._grid_at = False, time.perf_counter()
        self.mode.setCurrentIndex(0)

    def set_element_filter(self, element):
        self.element_filter = element
        self.element_group.set_value(element)
        self.rail_filter.set_value(element)
        self.apply_filter()

    def clear_filters(self):
        self.rarity_group.set_value(None)
        self.weapon_group.set_value(None)
        self.built_button.setChecked(False)
        for box in (self.region_box, self.team_box):
            box.blockSignals(True)
            box.setCurrentIndex(0)
            box.blockSignals(False)
        self.set_element_filter(None)

    def _kinds_of(self, char):
        """The character's team mechanics, the test build's among them when unreleased content is shown."""
        kinds = self._kinds.get(char.id, set())
        return kinds | {"enlightened"} if char.id in self._enlightened() else kinds

    def _enlightened(self):
        """Who the test build gives Enlightenment."""
        return {*self._test_build["buffs"], *self._test_build["alone"]} if self._test_build else set()

    def _fill_boxes(self):
        """The regions and mechanics there are characters of."""
        chars = [(c, self._kinds_of(c)) for c in self.index.characters.values()]
        regions = {mechanics.region(c, kinds) for c, kinds in chars}
        there = set().union(*(kinds for _c, kinds in chars)) if chars else set()
        for box, name, choices in (
                (self.region_box, "Region", [(r, r, "") for r in mechanics.REGIONS if r in regions]),
                (self.team_box, "Team", [(k, title, tip) for k, (title, tip) in mechanics.KINDS.items() if k in there])):
            now = box.currentData()
            box.blockSignals(True)
            box.clear()
            box.addItem(f"{name}: any", None)
            for key, title, tip in choices:
                box.addItem(f"{name}: {title}", key)
                box.setItemData(box.count() - 1, tip or None, Qt.ToolTipRole)
            box.setCurrentIndex(max(0, box.findData(now)))
            box.blockSignals(False)
            box.updateGeometry()

    def _read_kinds(self):
        """The team mechanics again, once more of them are known."""
        self._kinds = mechanics.known(self.store)
        self._fill_boxes()
        self.apply_filter()

    def showEvent(self, event):
        super().showEvent(event)
        self._read_test_build()
        if self._unfilled:
            self._fill_timer.start()

    def _read_test_build(self):
        """What the newest test build of the game changes, when unreleased content is shown (Settings)."""
        version = self.index.news.get("version") if self.index and self.store.get_setting("show_unreleased", False) else None
        if version == self._test_asked:
            return
        self._test_asked, before, self._test_build = version, self._test_build, None

        def done(found, error):
            if version != self._test_asked:
                return
            if error:  # (another try the next time the page is opened)
                self._test_asked = None
                return
            self._test_build = found
            if found or before:
                self._read_kinds()
                if self._info is not None and self._detail is not None and (self._info.id in self._enlightened() or self._kit_tested):
                    self._read_kit()
                    self._render_kit()

        if version:
            gamedata.run_async(lambda: kit_changes.load(f"{version}.0"), done, after_start=True)
        elif before:
            done(None, None)

    # ----- data -----
    def set_index(self, index):
        self.index = index
        self._fetched.clear()
        self._kinds = mechanics.known(self.store)
        self._fill_boxes()
        self.populate()
        mechanics.read_missing(self.store, index, self._read_kinds)
        if self.isVisible():
            self._read_test_build()

    def populate(self):
        logged = self._logged = {r["char_id"] for r in self.store.characters()}
        self._built = {cid for cid in self.index.characters if _has_build(self.store.my_build(cid) or {})}
        self._list_stale = True
        rail_at = self.rail.verticalScrollBar().value()
        for view in (self.grid, self.rail):
            view.blockSignals(True)
            view.clear()
        for char in _sorted_characters(self.index.characters.values(), self.sort_box.currentData()):
            tip = f"{char.name}\n{char.rarity}-star {pretty(char.element)}, {gamedata.weapon_type_name(char.weapon_type)}"
            if char.id in logged:
                tip += "\nIn your Record Book"
            items = QListWidgetItem(char.name), QListWidgetItem()
            for item in items:
                item.setData(Qt.UserRole, char.id)
                item.setData(ELEMENT_ROLE, char.element)
                item.setToolTip(tip)
            grid_item, rail_item = items
            self.grid.addItem(grid_item)
            self.rail.addItem(rail_item)
            if char.id == self.current_id:
                self.rail.setCurrentItem(rail_item)

            def loaded(pm, items=items, rarity=char.rarity):
                if pm is not None:
                    items[0].setData(PICTURE_ROLE, look.tile_pixmap(pm, GRID_PICTURE, 12, look.RARITY.get(rarity)))
                    items[1].setData(PICTURE_ROLE, look.tile_pixmap(pm, RAIL_PICTURE, 12))

            gamedata.load_pixmap(char.icon, loaded, bulk=True)
        for view in (self.grid, self.rail):
            view.blockSignals(False)
        self.apply_filter()
        self.rail.doItemsLayout()  # (filled again, it would be back at the top)
        self.rail.verticalScrollBar().setValue(rail_at)
        if self.views.currentIndex() == 1:
            self._fill_list()

    def apply_filter(self):
        if not self.index:
            return
        text = self.search.text()
        element = self.element_filter
        rarity = self.rarity_group.value
        weapon = self.weapon_group.value
        built = self.built_button.isChecked()
        region, team = self.region_box.currentData(), self.team_box.currentData()
        self.all_button.setChecked(all(x is None for x in (element, rarity, weapon, region, team)) and not built)
        shown = 0
        for i in range(self.grid.count()):
            char = self.index.characters[self.grid.item(i).data(Qt.UserRole)]
            wrong_element = bool(element and char.element != element)
            hidden = (
                wrong_element
                or not matches(text, char.name)
                or bool(rarity and char.rarity != rarity)
                or bool(weapon and char.weapon_type != weapon)
                or (built and char.id not in self._built)
                or bool(region and mechanics.region(char, self._kinds_of(char)) != region)
                or bool(team and team not in self._kinds_of(char))
            )
            self.grid.item(i).setHidden(hidden)
            if char.id in self._rows and self._rows[char.id].isHidden() != hidden:
                self._rows[char.id].setHidden(hidden)
            self.rail.item(i).setHidden(wrong_element)  # the rail only filters by element
            shown += not hidden
        self.count_label.setText(f"{shown} character{'' if shown == 1 else 's'}")
        if self._rows:
            QTimer.singleShot(0, self._fill_visible)  # (once the list has laid out what's shown now)

    # ----- showing a character -----
    def show_item(self, char_id, visit=True, at=0):
        """at: how far down to open a character who isn't open already."""
        if not self.index or char_id not in self.index.characters:
            return
        self.moving()
        first_time = char_id != self.current_id
        self.current_id = char_id
        # (the grid that was opened on the way here, by another page, hasn't been seen: neither should it be)
        unseen = not self.isVisible() or time.perf_counter() - self._grid_at < 0.03
        came_from_page, self._on_page = self._on_page, True
        for i in range(self.rail.count()):
            item = self.rail.item(i)
            if item.data(Qt.UserRole) == char_id:
                self.rail.blockSignals(True)
                self.rail.setCurrentRow(i)
                self.rail.blockSignals(False)
                self.rail.reveal(item)
        if visit:
            self.visited.emit(char_id)

        info = self.index.characters[char_id]
        self._request += 1
        request = self._request
        # what was open stays in view until the new character's page is whole, so one is never seen being swapped over to the
        # next; if that takes a moment, the loading view comes up
        # (a refresh of the same character keeps its page up while it updates)
        waiting = {"images"} if first_time else set()
        self._pending = request
        loading_since = []
        if first_time and unseen and not came_from_page and char_id not in self._fetched:
            self.loading_text.setText("")
            self.loading_card.hide()
            self.detail_stack.setCurrentIndex(0)
            self.mode.setCurrentIndex(1)

        def late():
            if request == self._request and self._pending == request:
                loading_since.append(time.perf_counter())
                self._show_loading(info, request)

        if first_time:
            QTimer.singleShot(LOADING_AFTER_MS, late)
        elif self._info is not None and self._info.id == info.id and self.detail_stack.currentWidget() is self.scroll:
            self._show_page()  # (it's still there: it's only brought up to date)

        def fetch():
            try:  # colors and glossary links; the page still works with the plain text without them
                markup = gamedata.fetch_character_markup(char_id)
            except Exception:
                markup = ({}, {})
            try:  # everything it takes to level them up fully (not known for unreleased characters)
                materials.items()
                steps = materials.level_steps(materials.character(char_id))
                needs = (steps[-1][0], TALENT_TOP,
                         materials.character_costs(char_id, 0, len(steps) - 1, [(1, TALENT_TOP)] * 3))
                materials.domains()  # (the days its books can be farmed on)
            except Exception:
                needs = None
            return gamedata.fetch_character_detail(char_id), gamedata.fetch_avatar_curve(), markup, needs

        def done(result, error):
            if request != self._request:
                return
            self._pending = None
            if error:
                self._show_loading(info, request, f"Couldn't load {info.name}: {error}")
                return
            self._fetched.pop(char_id, None)
            self._fetched[char_id] = result
            while len(self._fetched) > KEPT:
                del self._fetched[next(iter(self._fetched))]
            if not first_time:  # a refresh of the page already up: update it in place
                position = self.scroll.verticalScrollBar().value()
                self._render(info, *result)
                self._show_page()
                QTimer.singleShot(0, lambda: self.scroll.verticalScrollBar().setValue(position))
                return
            # built unseen until its images (art, icons) are in too, so the page appears whole instead of filling in
            # piece by piece
            self._pending = request
            if self.detail_stack.currentWidget() is self.scroll:
                self.detail_stack.setUpdatesEnabled(False)
            images = gamedata.track_images()
            try:
                self._render(info, *result)
            finally:
                gamedata.stop_tracking()
            QTimer.singleShot(IMAGE_WAIT_MS, lambda: ready("images"))  # don't wait forever on a slow image
            gamedata.when_loaded(images, lambda: ready("images"))

        def ready(what):
            waiting.discard(what)
            if not waiting:
                reveal()

        def reveal():
            if request != self._request or self._pending != request:
                return  # another character was picked meanwhile, or it's already shown
            if loading_since:
                left = LOADING_MIN_MS - 1000 * (time.perf_counter() - loading_since[0])
                if left > 0:
                    QTimer.singleShot(round(left), reveal)
                    return
            self._pending = None
            self._show_page()
            # arrange it before the first paint: built while hidden, its sections' layouts are only queued, and
            # it would show a frame of them piled on each other; run every queued layout update now
            settle(self.banner)
            self.scroll.verticalScrollBar().setValue(at)

        if first_time and char_id in self._fetched:
            done(self._fetched[char_id], None)
        else:
            gamedata.run_async(fetch, done)

    def _show_page(self):
        """The character's page is ready: in place of what was in view meanwhile (unless the grid was opened again)."""
        self.detail_stack.setCurrentWidget(self.scroll)
        if self._on_page:
            self.mode.setCurrentIndex(1)
        self.detail_stack.setUpdatesEnabled(True)

    def refresh_detail(self):
        if self.index:
            self.populate()
            if self.current_id and self._on_page:
                self.show_item(self.current_id, visit=False)

    def show_tab(self, n):
        """Open a tab of the character's page."""
        self._tab = n
        if self._info is None:
            return
        self._fill(n)
        color = look.panel(self._info.element)
        self.tabs.set_tabs(TABS, n, color)
        self.folder.set_look(color, FileTabs.UNDER)
        self.banner.set_tab(n)
        for i, page in enumerate(self.tab_pages):
            page.setVisible(i == n)
        self._place_switch()
        width = self.scroll.viewport().width()
        if self._arranged.get(n) == width:  # (as it was left: only the page around it changes)
            QApplication.sendPostedEvents(None, QEvent.Type.LayoutRequest)
        else:
            settle(self.banner)
            self._arranged[n] = width if self.scroll.isVisible() else None
        if n in KIT_TABS:
            self.highlight.stop()
            self._mark_kit(n)

    def _render(self, info, detail, curve, markup, needs):
        self._markup, self._buffed = markup
        self._detail, self._info, self._curve, self._needs = detail, info, curve, needs
        self._read_kit()
        self._render_banner(info, detail)
        self._empty(0, 1, 2, 3)
        self.show_tab(self._tab)
        self._fill_timer.start()

    def _empty(self, *tabs):
        """These tabs have to be made again: when they're opened, or while nothing's going on."""
        self.highlight.drop()
        for n in tabs:
            clear_layout(self.tab_layouts[n])
            if n in KIT_TABS:
                self._kit_cards[n] = {}
            self._arranged.pop(n, None)
        self._unfilled |= set(tabs)

    def _fill(self, n):
        if n not in self._unfilled:
            return
        self._unfilled.discard(n)
        info, detail = self._info, self._detail
        if n == 0:
            self._render_profile(info, detail, self._curve, self._needs)
        elif n == 1:
            self._render_skills(info, detail)
        elif n == 2:
            self._render_constellations(info, detail)
        else:
            self._render_build(info)

    def _fill_unseen(self):
        """Make a tab that isn't open yet, if the page is being read."""
        if self._info is None or not self._unfilled or not self.isVisible():  # (it goes on when the page is opened again)
            return
        if self._pending is None and not scrolling() and idle_seconds() >= IDLE_S:
            n = next(tab for tab in (1, 2, 0, 3) if tab in self._unfilled)
            self._fill(n)
            page, shown = self.tab_pages[n], self.tab_pages[self._tab]
            # (skills in fewer than three columns are left to be arranged when they're opened: how many multipliers show
            # then depends on what came before)
            if page.isHidden() and not (n == 1 and shown.width() < THREE_COLUMNS):
                before = None
                for again in range(7):  # (until nothing moves any more)
                    # (from its least height: with more, the cards would show more multipliers than they do when it's opened)
                    lay_out_unseen(page, shown.width(), None if again > 1 else 1)  # (twice: the first may change the columns)
                    for cards in page.findChildren(SkillCards):
                        cards.line_up()
                    lay_out_unseen(page, shown.width())
                    places = [w.geometry() for w in page.findChildren(QWidget)]
                    if again > 1 and places == before:
                        break
                    before = places
                self._arranged[n] = self.scroll.viewport().width()
        self._fill_timer.start()

    def _render_banner(self, info, detail):
        b = self.banner
        released = ("Unreleased" if getattr(detail, "unreleased", False) else _day(detail.release) if detail.release else "")
        b.show_character(info, gamedata.clean(detail.info.title), {
            "Region": pretty(detail.region) if detail.region else "", "Affiliation": gamedata.clean(detail.info.native),
            "Birthday": self._birthday(detail), "Constellation": gamedata.clean(detail.info.constellation), "Released": released})
        b.quote.set_full(gamedata.clean(detail.info.detail))
        self.folder.set_character(info)
        clear_layout(b.buttons)
        char_id = info.id
        if self.store.character(char_id):
            b.buttons.addWidget(push_button("Open log", "LkRaised", lambda: self.open_log.emit(str(char_id)),
                                        "In your Record Book: every run you've logged"))
        else:
            b.buttons.addWidget(push_button("Log this character", "LkRaised", lambda: self.add_requested.emit(char_id),
                                        "Add them to your Record Book, to log their runs"))
        self._render_bars(info, detail)

    def _render_bars(self, info, detail):
        """What the banner's bar says on Skills, Constellations and My build."""
        b, element, char_id = self.banner, info.element, str(info.id)
        build = self.store.my_build(char_id) or {}
        known = bool(self.store.character(char_id) or _has_build(build))
        have = (build.get("constellation") or 0) if known else None
        base = [build.get(f"talent{i}") or 1 for i in (1, 2, 3)]
        shown, _ = gamedata.talent_levels(info.id, have or 0, base)
        talents = gamedata.real_talents(detail.talents)
        by_kind = dict(zip(gamedata.talent_labels(talents), talents))
        facts = []
        kinds = ("Attack", "Normal Attack"), ("Skill", "Elemental Skill"), ("Burst", "Elemental Burst")
        for (short, kind), level, own in zip(kinds, shown, base):
            talent = by_kind.get(kind)
            if talent is not None:
                facts.append((Fact(short, f"Level {level}" if known else "Not set",
                                   key_picture(talent.icon, element), raised=known and level != own), 12, False))
        facts.append((UprightLine(element), 0, True))
        skill, burst = by_kind.get("Elemental Skill"), by_kind.get("Elemental Burst")
        for key, value, spare in (("Skill cooldown", f"{skill.cooldown:g}s" if skill and skill.cooldown else "None", True),
                                  ("Burst cooldown", f"{burst.cooldown:g}s" if burst and burst.cooldown else "None", True),
                                  ("Burst energy", str(burst.cost) if burst and burst.cost else "None", False)):
            facts.append((Fact(key, value), 10, spare))
        b.set_facts(1, facts)
        name = Fact(f"You have C{have}" if known else "Build not filled out", gamedata.clean(detail.info.constellation) or "Constellations")
        if not known:
            name.setToolTip("Fill out their build to mark the ones you have")
        b.set_facts(2, [(name, 3, False),
                        (Chain([(gamedata.clean(c.name), c.icon) for c in detail.constellations], element, have), 8, False)])
        weapon = self.index.weapons.get(build.get("weapon_id"))
        sets = [self.index.artifacts[a] for a in (build.get("artifact1"), build.get("artifact2")) if a in self.index.artifacts]
        if not _has_build(build):
            b.set_facts(3, [(Fact("My build", "Not filled out yet"), 1, False)])
        else:
            dps = self._best(char_id)[1] if self.store.character(char_id) else 0
            artifacts = (Fact("Artifacts, 4-piece", sets[0].name, gear_picture(sets[0])) if len(sets) == 1
                         else Fact("Artifacts", "2-piece each" if sets else "None", *map(gear_picture, sets)))
            artifacts.setToolTip(" + ".join(s.name for s in sets))
            b.set_facts(3, [
                (Fact(f"Weapon, R{build.get('refinement') or 1}" if weapon else "Weapon", weapon.name if weapon else "None",
                      gear_picture(weapon) if weapon else None), 27, False),
                (artifacts, 27, False),
                (UprightLine(element), 0, True), (Fact("Talents", " / ".join(map(str, shown))), 11, False),
                (Fact("Constellation", f"C{have or 0}"), 11, True), (Fact("Best DPS", f"{dps:,.0f}" if dps else "None"), 9, True)])
        clear_layout(b.edit_row)
        b.edit_row.addWidget(push_button(
            "Edit build" if _has_build(build) else "Fill out build", "LkRaised", lambda: self._edit_my_build(info),
            f"Weapon, artifacts, talent levels and constellation: used when you pick {info.name} as a teammate"
            + (f", and {info.name}'s Record Book build" if self.store.character(char_id) else "")))

    # ----- the normal kit and the updated one -----
    def _read_kit(self):
        """Work out which texts a team mechanic changes: the game's own (what Project Amber's Buff toggle shows), or the test
        build's for who gets Enlightenment."""
        info, kinds = self._info, self._kinds.get(self._info.id, set())
        kit, same = {}, self._kit_tested and self._kit
        self._kit_tested = False
        if self._buffed:
            kit = {name: (self._markup.get(name, ""), new) for name, new in self._buffed.items()}
            # the passive they became Hexerei (or got their Stellar effects) with isn't in the normal kit at all
            talents = gamedata.real_talents(self._detail.talents)
            for talent, kind in zip(talents, gamedata.talent_labels(talents)):
                name = gamedata.clean(talent.name)
                if kind not in gamedata.ACTIVE_LABELS and name not in kit and PASSIVE_ORDER.get(self._passive_kind(talent, kind), SPECIAL) == SPECIAL:
                    kit[name] = "", self._markup.get(name, talent.description)
        elif info.id in self._enlightened() and info.id not in self.index.unreleased:
            for kind, item_id, changes in self._test_build["changed"]:
                if (kind, item_id) != ("char", info.id):
                    continue
                for change in changes:
                    name = gamedata.clean(change["name"])
                    numbers = [f"{row[0]}: {row[2]}" for row in change["rows"] if row[2]]
                    kit[name] = (self._markup.get(name, change["old"]) if change["old"] else "",
                                 "\n\n".join([change["new"], *(["\n".join(numbers)] if numbers else [])]))
            self._kit_tested = bool(kit)
        self._kit = kit
        # (the test build's isn't in the game, so the normal kit shows first)
        self._kit_on = bool(kit) and ((bool(same) and self._kit_on) if self._kit_tested else self.store.get_setting("kit_buff", True))
        self._unseen = set()
        if kit:
            kind = "enlightened" if self._kit_tested else next((k for k in ("hexerei", "stellar", "enlightened", "moonsign") if k in kinds), None)
            self.switch.set_kit(f"{info.name}'s kit" + (" in the test build" if self._kit_tested else ""),
                                mechanics.KINDS[kind][0] if kind else "Updated", self._kit_on)
        self._place_switch()

    def _passive_kind(self, talent, kind):
        """What a passive is called over its name. kind: as gamedata.talent_labels has it."""
        name = gamedata.clean(talent.name)
        if name.startswith("Enlightenment: "):
            return "Enlightenment"
        if kind == "Passive Talent":  # (two that the game doesn't name a kind for: one's usually the utility passive)
            return "Utility Passive" if UTILITY.search(gamedata.clean(self._markup.get(name, talent.description))) else "Special Passive"
        return kind

    def _render_kit(self):
        position = self.scroll.verticalScrollBar().value()
        self._empty(*KIT_TABS)
        self.show_tab(self._tab)
        self._fill_timer.start()
        QTimer.singleShot(0, lambda: self.scroll.verticalScrollBar().setValue(position))

    def _place_switch(self):
        """The switch floats at the bottom of a kit that has two versions."""
        there = bool(self._kit) and self._tab in KIT_TABS and self.detail_stack.currentWidget() is self.scroll
        self.under_switch.setFixedHeight(SWITCH_ROOM if there else 0)
        self.switch.setVisible(there)
        if there:
            self.switch.move((self.detail_stack.width() - self.switch.width()) // 2, self.detail_stack.height() - self.switch.height() - 14)
            self.switch.raise_()

    def _switch_kit(self, on):
        """Show the other kit, with what's different marked for a moment."""
        self.highlight.stop()
        self._kit_on = on
        if not self._kit_tested:
            self.store.set_setting("kit_buff", on)
        self._unseen = set(KIT_TABS)
        for tab in KIT_TABS:
            if tab != self._tab:
                self._write_kit(tab)
        self._mark_kit(self._tab)

    def _write_kit(self, tab):
        """The plain texts of the kit that's picked."""
        for name, card in self._kit_cards[tab].items():
            text = self._kit[name][self._kit_on]
            card.set_text(rich_html(text))
            card.setVisible(bool(text))
        self._arranged.pop(tab, None)
        self._fit_kit(tab)

    def _mark_kit(self, tab):
        """What the switch changed on a tab, marked until it fades."""
        if tab not in self._unseen:
            return
        self._unseen.discard(tab)
        texts = []
        for name, card in self._kit_cards[tab].items():
            old, new = self._kit[name][not self._kit_on], self._kit[name][self._kit_on]
            texts.append((card.text_label(), merge(old, new)))
            card.show()
        if texts:
            self.highlight.play(texts, lambda: self._write_kit(tab))
            for card in self._kit_cards[tab].values():
                if card.cut:
                    card.cut.open_up()
            self._fit_kit(tab)

    def _fit_kit(self, tab):
        for cards in self.tab_pages[tab].findChildren(SkillCards):
            cards.line_up()
        if tab == self._tab:
            settle(self.banner)

    # ----- profile -----
    def _best(self, char_id):
        """(mode, DPS, the run) of their highest: in the DPS Log's mode, else one they have runs in."""
        modes = [self.store.get_setting("home_dps_mode", "abyss")] + list(MODES)
        for mode in modes:
            dps = self.store.best_dps(char_id, mode)
            if dps:
                return mode, dps, self.store.run(self.store.best_run_id(char_id, mode)) or {}
        return modes[0], 0, {}

    def _character(self, char_id):
        found = self.index.characters.get(char_id) or self.index.characters.get(str(char_id))
        if found is None and str(char_id).isdigit():
            found = self.index.characters.get(int(char_id))
        return found

    def _render_profile(self, info, detail, curve, needs):
        v = self.tab_layouts[0]
        cards = QWidget()
        c = look.vbox(cards, 0, GAP)
        c.addWidget(LevelStats(detail, curve, info.element))
        grid = QGridLayout()  # (both rows share their columns)
        grid.setSpacing(GAP)
        for column, share in enumerate((170, 230, 170)):
            grid.setColumnStretch(column, share)
        for column, card in enumerate((self._talents_card(info, detail), self._constellations_card(info, detail),
                                       self._signature_card(info))):
            grid.addWidget(card, 0, column)
        record = self._record_cards(info)
        for column, card in enumerate(record):
            grid.addWidget(card, 1, column, 1, 1 if len(record) > 1 else 3)
        c.addLayout(grid)
        if detail.info.cv:
            c.addWidget(Voices(detail.info.cv), 1)
        c.addStretch()
        v.addWidget(ProfileCards(cards, MaterialList(needs)))

    @staticmethod
    def _birthday(detail):
        import calendar

        try:
            month, day = detail.birthday.month, detail.birthday.day
            return f"{calendar.month_name[month]} {day}" if month and day else ""  # (the Traveler has none)
        except (AttributeError, IndexError):
            return ""

    def _talents_card(self, info, detail):
        """Their three talents; pressing one opens it on Skills."""
        card = SmallCard("Skills", edge=KitKey.EDGE)
        talents = gamedata.real_talents(detail.talents)
        kinds = gamedata.talent_labels(talents)
        short = {"Normal Attack": "Attack", "Elemental Skill": "Skill", "Elemental Burst": "Burst"}
        active = [kind for kind in kinds if kind in gamedata.ACTIVE_LABELS]
        keys = []
        for talent, kind in zip(talents, kinds):
            if kind in short:
                key = KitKey(talent.icon, info.element, short[kind], gamedata.clean(talent.name))
                key.clicked.connect(lambda _=False, n=active.index(kind): self._open_kit(1, n))
                keys.append(key)
        card.spread(keys, Qt.AlignTop)
        return card

    def _constellations_card(self, info, detail):
        """Their constellations; pressing one opens it on its tab."""
        build = self.store.my_build(str(info.id)) or {}
        known = bool(self.store.character(str(info.id)) or _has_build(build))
        have = build.get("constellation") or 0
        card = SmallCard("Constellations", note=f"You have C{have}" if known else "Build not filled out", edge=KitKey.EDGE)
        keys = []
        for n, con in enumerate(detail.constellations, 1):
            key = KitKey(con.icon, info.element, f"C{n}", gamedata.clean(con.name), constellation=True,
                         owned=n <= have if known else None)
            key.clicked.connect(lambda _=False, n=n - 1: self._open_kit(2, n))
            keys.append(key)
        card.band.addWidget(KeyRows(keys))
        return card

    def _open_kit(self, tab, n):
        """Open a talent (tab 1) or constellation (tab 2): its tab, scrolled to it."""
        self.show_tab(tab)
        cards = self.tab_pages[tab].findChildren(TalentCard)
        if n >= len(cards):
            return
        card = cards[n]

        def scroll():
            QApplication.sendPostedEvents(None, QEvent.Type.LayoutRequest)
            top = card.mapTo(self.scroll.widget(), card.rect().topLeft()).y()
            if top + min(card.height(), 300) > self.scroll.verticalScrollBar().value() + self.scroll.viewport().height():
                glide_to(self.scroll.verticalScrollBar(), top - 16)

        QTimer.singleShot(0, card, scroll)

    def _signature_card(self, info):
        """Their signature weapon."""
        found = next((self.index.weapons[k] for k, names in gamedata.SIGNATURES.items()
                      if info.name in (names or []) and k in self.index.weapons), None)
        card = SmallCard("Signature weapon", f"{found.rarity}-star {gamedata.weapon_type_name(found.type)}" if found else "")
        if found:
            card.band.addWidget(Picture(found.icon, BAND, 9, look.RARITY.get(found.rarity), whole=True))
            card.band.addSpacing(10)
        card.band.addWidget(FitText(found.name if found else "None", 19, lines=2), 1)
        if found:
            card.setToolTip(found.name)
        return card

    def _record_cards(self, info):
        """Their record on the DPS Log: highest DPS, best team and latest runs; or one card saying there's none."""
        char_id = str(info.id)
        mode, dps, run = self._best(char_id) if self.store.character(char_id) else (None, 0, {})
        if not dps:
            card = DeepCard(spacing=2)
            card.setFixedHeight(SmallCard.HEIGHT)
            card.body.setContentsMargins(PAD, 0, PAD, 0)
            card.body.addStretch()
            card.body.addWidget(label("Not on your DPS Log yet", "LkTitle"))
            card.body.addWidget(Elided("Log a run to see their highest DPS, best team and history here."))
            card.body.addStretch()
            return [card]
        highest = SmallCard("Your highest DPS", self._rank(dps, mode).split(",")[0])
        figure = look.vbox(spacing=6)
        figure.addWidget(FitText(f"{dps:,.0f}", 36, 14), 1)
        everyone = list(self.store.best_of_everyone(mode).values())
        figure.addWidget(Meter(dps / max(everyone + [dps]), look.bar(info.element)))
        highest.band.addLayout(figure, 1)
        highest.setToolTip(self._rank(dps, mode))
        when = run_day(run)
        team = SmallCard(run.get("team_name") or "Best team", _day(date(*when)) if when else "No date")
        mates = [mate for mate in (self._character(m.get("char_id")) for m in run.get("team") or []) if mate][:4]
        faces = []
        for n in range(4):  # (a smaller team keeps the same places)
            face = QWidget()
            if n < len(mates):
                face = Picture(mates[n].icon, BAND, 9)
                face.setToolTip(mates[n].name)
            face.setFixedSize(BAND, BAND)
            faces.append(face)
        team.spread(faces)
        own = next((m for m in run.get("team") or [] if str(m.get("char_id")) == char_id), None) or self.store.my_build(char_id) or {}
        cons = own.get("constellation") or 0
        shown, _ = gamedata.talent_levels(char_id, cons, [own.get(f"talent{i}") for i in (1, 2, 3)])
        runs = [r for r in reversed(self.store.runs(char_id)) if r["mode"] == mode and r["dps"]]  # (oldest first)
        history = SmallCard("Runs", f"C{cons}, " + " / ".join(map(str, shown)), note=str(len(runs)))
        history.caption.setToolTip("Constellation and talents on the best run")
        history.band.addWidget(RunBars([r["dps"] for r in runs], info.element), 1)
        return [highest, team, history]

    # ----- skills and constellations -----
    def _render_skills(self, info, detail):
        v = self.tab_layouts[1]
        self._kit_cards[1] = found = {}
        talents = gamedata.real_talents(detail.talents)
        record = self.store.character(str(info.id))
        logged = {}
        if record:  # start each slider at the level you've logged for that talent (with the constellation's levels)
            shown, _ = gamedata.talent_levels(record["char_id"], record.get("constellation"),
                                              [record["talent1"], record["talent2"], record["talent3"]])
            logged = dict(zip(("Normal Attack", "Elemental Skill", "Elemental Burst"), shown))
        active, passive = [], {}  # passive: {its place: [the rows there]}
        for talent, kind in zip(talents, gamedata.talent_labels(talents)):
            name, rich = gamedata.clean(talent.name), rich_html(self._text(talent))
            if kind in gamedata.ACTIVE_LABELS:
                notes = ([f"Cooldown {talent.cooldown:g}s"] if talent.cooldown else []) + (
                    [f"Energy {talent.cost}"] if talent.cost else [])
                card = TalentCard(talent.icon, info.element, kind, name, rich, True, notes, talent.upgrades, logged.get(kind, 1))
                active.append(card)
            else:
                kind = self._passive_kind(talent, kind)
                card = PassiveRow(talent.icon, info.element, kind, name, rich)
                if not self._kit_on and name in self._kit and not self._kit[name][0]:  # (never setVisible(True) here: with no
                    card.hide()  # parent yet, that opens a window)
                passive.setdefault(PASSIVE_ORDER.get(kind, SPECIAL), []).append(card)
            if name in self._kit:
                found[name] = card
        cons = {gamedata.clean(c.name) for c in detail.constellations}
        for name, (old, new) in self._kit.items():  # a passive only the updated kit has
            if not old and name not in found and name not in cons:
                card = found[name] = PassiveRow(info.element, info.element, "Enlightenment" if name.startswith("Enlightenment: ") else "New passive",
                                                name, rich_html(new))
                if not self._kit_on:
                    card.hide()
                passive.setdefault(SPECIAL, []).append(card)
        if active:
            v.addWidget(SkillCards(active, SKILL_LINES))
        if passive:
            rows = QWidget()
            column = look.vbox(rows, 0, 10)
            for place in sorted(passive):
                for row in passive[place]:
                    column.addWidget(row)
            v.addWidget(rows)
        self._render_glossary(v, talents, detail)

    def _render_glossary(self, v, talents, detail):
        """The terms this character's kit uses, with what they mean (closed to start with)."""
        keys = []
        updated = [SimpleNamespace(name="", description=new) for _old, new in self._kit.values()]
        for entry in list(talents) + list(detail.constellations) + updated:
            for key in re.findall(r"term:([\w-]+)", self._text(entry) or ""):
                if key not in keys:
                    keys.append(key)
        names = {gamedata.GLOSSARY[k][0] for k in keys if k in gamedata.GLOSSARY}
        for name, _description in gamedata.CHAR_GLOSSARY.get(self.current_id, []):
            key = next((k for k, (n, _d, src) in gamedata.GLOSSARY.items() if n == name and src == "Game glossary"), None)
            if key and name not in names:
                keys.append(key)
                names.add(name)
        terms = sorted({gamedata.GLOSSARY[k][0]: k for k in keys if k in gamedata.GLOSSARY}.items(), key=lambda t: t[0].lower())
        if not terms:
            return
        card = DeepCard()
        head = look.hbox(spacing=12)
        head.addWidget(label("Glossary", "LkCardTitle"))
        head.addWidget(label(f"{len(terms)} term{'' if len(terms) == 1 else 's'} in this kit"), 1)
        entries = []
        for name, key in terms:
            _name, description, source = gamedata.GLOSSARY[key]
            game = source == "Game glossary"
            entry = QWidget()
            e = look.vbox(entry, 0, 2)
            e.addWidget(label(name, "LkStrong"))
            e.addWidget(prose(rich_html(gamedata._GLOSSARY_LINK.sub(r"\1", description)) if game
                              else html.escape(description).replace("\n", "<br>")))
            e.addWidget(label(source))
            e.addStretch()
            entries.append(entry)
        body = Columns(entries, 340, 2, 18)

        def toggle():
            self._glossary_open = not getattr(self, "_glossary_open", False)
            show()

        def show():
            opened = getattr(self, "_glossary_open", False)
            body.setVisible(opened)
            button.setText("Hide" if opened else "Show")

        button = push_button("", "LkPillButton", toggle, "What the terms in this kit mean")
        head.addWidget(button)
        card.body.addLayout(head)
        card.body.addWidget(body)
        show()
        v.addWidget(card)

    def _text(self, entry):
        """A talent's or constellation's description with the game's colors and links, when available
        (the updated text when that kit is picked)."""
        name = gamedata.clean(entry.name)
        if self._kit_on and name in self._kit:
            return self._kit[name][1]
        return self._markup.get(name, entry.description)

    def _render_constellations(self, info, detail):
        v = self.tab_layouts[2]
        build = self.store.my_build(str(info.id)) or {}
        known = bool(self.store.character(str(info.id)) or _has_build(build))
        have = (build.get("constellation") or 0) if known else None
        cards = [TalentCard(con.icon, info.element, f"Constellation {n}", gamedata.clean(con.name),
                            rich_html(self._text(con)), number=n, unlocked=n <= have if known else None)
                 for n, con in enumerate(detail.constellations, 1)]
        self._kit_cards[2] = {gamedata.clean(con.name): card for con, card in zip(detail.constellations, cards)
                              if gamedata.clean(con.name) in self._kit}
        v.addWidget(Columns(cards, 290, 3))

    # ----- my build -----
    def _edit_my_build(self, info):
        from dialogs import BuildDialog

        dialog = BuildDialog(self.index, info, self.store.my_build(str(info.id)) or {}, self)
        if dialog.exec():
            self.store.set_my_build(str(info.id), dialog.values)
            self._built.add(str(info.id))
            self._list_stale = True
            self._render_bars(info, self._detail)
            self._empty(0, 2, 3)  # (which constellations are marked, too)
            self.show_tab(self._tab)
            self._fill_timer.start()
            if self.store.character(str(info.id)):
                self.done.emit(f"Saved {info.name}'s build")
            else:
                self.done.emit(f"Saved {info.name}'s build: used when you pick them as a teammate")

    def _render_build(self, info):
        """My build: weapon, artifacts, talents and constellation, for any character. A logged character's is
        their Record Book build; it's also the build they start with when picked as a teammate on the log."""
        v = self.tab_layouts[3]
        char_id = str(info.id)
        record = self.store.character(char_id)
        build = self.store.my_build(char_id) or {}
        if build.get("weapon_id"):
            v.addWidget(Columns([self._weapon_card(info, build), self._levels_card(info, build)], 340, 2))
            v.addWidget(self._artifact_card(build))  # (on its own row: how long its text is changes nothing else)
        if record:
            v.addWidget(self._runs_card(info, char_id))
        else:
            card = DeepCard()
            row = QHBoxLayout()
            words = label(f"{info.name} isn't in your Record Book yet.", "LkStrong")
            words.setWordWrap(True)
            row.addWidget(words, 1)
            row.addWidget(push_button("Log this character", "LkPillButton", lambda: self.add_requested.emit(info.id)))
            card.body.addLayout(row)
            v.addWidget(card)

    def _weapon_card(self, info, build):
        card = DeepCard()
        card.body.setContentsMargins(18, 18, 18, 18)
        weapon = self.index.weapons.get(build.get("weapon_id"))
        if weapon is None:
            card.body.addWidget(label("Weapon"))
            card.body.addWidget(label("This weapon isn't in the game data any more.", "LkStrong"))
            return card
        shown = FitWeapon(weapon, f"{weapon.rarity}-star, refinement {build.get('refinement') or 1}", info.element)
        card.body.addWidget(shown, 1)
        request = self._request

        def fetch():
            return gamedata.fetch_weapon_detail(weapon.id), gamedata.fetch_weapon_curve()

        def done(result, error):  # (its stats at its highest level; the card is fine without them)
            if error or request != self._request or not _alive(card):
                return
            detail, curve = result
            stats = gamedata.weapon_stats(detail, curve, gamedata.weapon_max_level(detail))
            shown.show_stats([(gamedata.stat_name(prop), gamedata.format_stat(prop, value)) for prop, value in stats.items()])

        gamedata.run_async(fetch, done)
        return card

    def _levels_card(self, info, build):
        card = DeepCard()
        cons = build.get("constellation") or 0
        base = [build.get(f"talent{i}") or 1 for i in (1, 2, 3)]
        shown, _boosted = gamedata.talent_levels(info.id, cons, base)
        talents = gamedata.real_talents(self._detail.talents)
        icons = {kind: t.icon for t, kind in zip(talents, gamedata.talent_labels(talents))}
        tiles = [FitLevel(title, str(level), TALENT_TOP + level - own, icons.get(kind), info.element, raised=level != own) for title, kind, level, own in zip(
            ("Attack", "Skill", "Burst"), ("Normal Attack", "Elemental Skill", "Elemental Burst"), shown, base)]
        stars = self._detail.constellations
        tiles.append(FitLevel("Constellation", f"C{cons}", 6, stars[max(0, cons - 1)].icon if stars else None, info.element, circle=True))
        card.body.setContentsMargins(18, 18, 18, 18)
        card.body.addWidget(Columns(tiles, 100, 4, 8))
        return card

    def _artifact_card(self, build):
        """The set, or the two sets beside each other, with what they do under their names."""
        card = DeepCard()
        card.body.setContentsMargins(18, 18, 18, 18)
        sets = [self.index.artifacts[a] for a in (build.get("artifact1"), build.get("artifact2")) if a in self.index.artifacts]
        if not sets:
            card.body.addWidget(label("Artifacts"))
            card.body.addWidget(label("No artifact sets picked.", "LkStrong"))
            return card
        card.body.setContentsMargins(16, 14, 18, 14)
        if len(sets) == 1:
            card.body.addWidget(FitSet(sets[0], prose))
        else:
            card.body.addWidget(Columns([FitSet(found, prose, 2) for found in sets], 380, 2, 24))
        return card

    def _rank(self, dps, mode):
        """Where this is among everyone's highest, as words."""
        everyone = sorted(filter(None, self.store.best_of_everyone(mode).values()), reverse=True)
        return f"Rank {everyone.index(dps) + 1} of {len(everyone)}, {MODES[mode]}"

    def _runs_card(self, info, char_id):
        """Their runs in short (the runs themselves, with their notes, are on the character log)."""
        mode, dps, run = self._best(char_id)
        runs = len(self.store.runs(char_id))
        card = DeepCard()
        row = look.hbox(spacing=24)
        left = look.vbox(spacing=2)
        left.addWidget(label(f"Your highest DPS, {runs} run{'' if runs == 1 else 's'}"))
        left.addWidget(label(f"{dps:,.0f}" if dps else "No data", "LkBig"))
        left.addWidget(label(self._rank(dps, mode) if dps else "Add a run on the character log."))
        left.addStretch()
        row.addLayout(left)
        team = [(m, self._character(m.get("char_id"))) for m in run.get("team") or []]
        tiles = [self._mate(m, mate, info.element) for m, mate in team if mate]
        if tiles:
            row.addWidget(Columns(tiles, 140, 4, 8), 1)
        else:
            row.addStretch(1)
        card.body.addLayout(row)
        return card

    def _mate(self, member, info, element):
        weapon, sets = gamedata.gear(self.index, member)
        cons = member.get("constellation") or 0
        levels = talents_text(member.get("char_id"), cons, [member.get(f"talent{i}") for i in (1, 2, 3)])
        return FitMate(info, f"C{cons}, {levels}",
                       [(weapon.icon if weapon else None, f"{weapon.name}, R{member.get('refinement') or 1}" if weapon else ""),
                        (sets[0].icon if sets else None, " + ".join(s.name for s in sets))], element)


def _alive(widget):
    """Whether a widget still exists (its page may have been rebuilt while something loaded)."""
    import shiboken6

    return shiboken6.isValid(widget)
