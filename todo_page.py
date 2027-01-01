"""To Do List page: a planner for leveling characters and weapons.

Add a character (level, and the three talents, from now to the goal) or a weapon (level), and every goal
lists the materials it needs. On the right: everything added up, and the domains open today. The goals'
order is their priority (Reorder: drag and drop), and Home shows the first ones.
"""

import uuid

from PySide6.QtCore import QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtWidgets import (QAbstractButton, QAbstractItemView, QFrame, QGridLayout, QHBoxLayout, QLayout, QLineEdit,
                               QListWidget, QListWidgetItem, QPlainTextEdit, QSizePolicy, QSpinBox, QStyle, QStyledItemDelegate,
                               QVBoxLayout, QWidget)
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen

import gamedata
import look
import materials
import servers
from dialogs import CharacterSearchDialog, PickBox, PickOne, Popup, confirm, constellation_row
from depth import DeepFrame, Meter, PageGround, Raised, Scene, draw_folder, whole
from look import Elided, Panel, Picture, label, push_button, rounded
from search import matches
from widgets import FlowLayout, clear_layout

TASKS_KEY = "todo"
OWNED_KEY = "todo_owned"  # {material id: how many you have}, taken off the summary's totals
CARD_WIDTH = 256  # a goal's card, at least
PAUSED_OPACITY = 0.45  # a paused goal's card
RENDER_BATCH_MS = 120  # goals that finish loading within this of each other are drawn together
MAT_ICON = 40
ART, ART_TOP = 262, 112  # how high a goal's character stands, and the room for its levels beside them
SIDE, SIDE_NARROW, NARROW = 352, 300, 1080  # the right side's width (with its margins), by the page's
MATERIALS_SHOWN = 6  # rows of the materials altogether, before "Show all"
DAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
SHORT_DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def short_count(n):
    if n >= 1_000_000:
        return f"{n / 1_000_000:.2f}M".replace(".00M", "M")
    if n >= 10_000:
        return f"{n / 1000:.1f}K".replace(".0K", "K")
    return f"{n:,}"


class MaterialTile(look.Lit, QAbstractButton):
    """A material's picture on its rarity's colour with how many are still needed under it, ✓ once you have
    enough; clicking it asks how many you have."""

    picked = Signal(int)

    def __init__(self, item_id, count, owned=0, crafted=0, size=MAT_ICON):
        """crafted: how many of owned are crafted from leftovers of the tier below (a ⚒ badge on the picture)."""
        super().__init__()
        self.item_id, self._size = item_id, size
        self._left = max(0, count - owned)
        self._crafted = crafted
        rank = (materials.items().get(item_id) or {}).get("rank", 1)
        self._back = look.RARITY.get(rank)
        self._picture = None
        self.setFixedSize(size + 6, size + 22)
        self.setCursor(Qt.PointingHandCursor)
        name = materials.name(item_id)
        have = f"have {owned - crafted:,} + craft {crafted:,}" if crafted else f"have {owned:,}"
        self.setToolTip(f"{name}\nNeeded {count:,}, {have}, still needed {self._left:,}\nClick to enter how many you have")
        self.setAccessibleName(f"{name}: {self._left:,} still needed")
        url = materials.icon_url(item_id)
        if url:
            gamedata.load_pixmap(url, self._loaded)
        if self._picture is None:  # an empty tile until it's in
            self._picture = look.tile_pixmap(None, size, 9, self._back)
        self.clicked.connect(lambda: self.picked.emit(self.item_id))

    def _loaded(self, pm):
        if pm is not None:
            self._picture = look.tile_pixmap(pm, self._size, 9, self._back, whole=True)
            self.update()

    def paintEvent(self, _event):

        p = look.painter(self)
        tile = QRectF(3, 1, self._size, self._size)
        if not self._left:  # (covered: it steps back)
            p.setOpacity(0.55)
        look.put(p, tile, self._picture)
        p.setOpacity(1)
        if self.underMouse() or self.hasFocus():
            look.ring(p, tile, 9, 2, 1)
        if self._crafted:
            p.setFont(look.font(12, bold=True))
            words = f"⚒{short_count(self._crafted)}"
            badge = QRectF(tile.left(), tile.bottom() - 15, p.fontMetrics().horizontalAdvance(words) + 6, 15)
            p.fillPath(rounded(look.snap(p, badge), 4, 4, 4, 4), QColor(look.CARD))
            p.setPen(QColor(look.HIGHLIGHT))
            p.drawText(badge, Qt.AlignCenter, words)
        p.setPen(QColor(look.TEXT if self._left else look.HIGHLIGHT))
        p.setFont(look.font(13, bold=True))
        p.drawText(QRectF(0, tile.bottom() + 2, self.width(), 17), Qt.AlignCenter,
                   short_count(self._left) if self._left else "✓")
        p.end()


class TileGrid(QWidget):
    """Material tiles in so many columns, spread over the width."""

    def __init__(self, tiles, columns):
        super().__init__()
        self.tiles, self.columns = tiles, columns
        for tile in tiles:
            tile.setParent(self)
        self._high = (tiles[0].height() if tiles else 0) + 4
        self.setFixedHeight(self._high * -(-len(tiles) // columns))
        self.setMinimumWidth(columns * (tiles[0].width() if tiles else 0))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        for n, tile in enumerate(self.tiles):
            row, column = divmod(n, self.columns)
            step = (self.width() - tile.width() + 6) / max(1, self.columns - 1)
            tile.move(round(column * step) - 3, row * self._high)


INVENTORY_ICON = 64
INVENTORY_GROUPS_PER_ROW = 2


CROWN = 104319
FAMILY_TYPES = {"characterAscensionMaterial", "characterTalentMaterial", "characterandWeaponEnhancementMaterial",
                "weaponAscensionMaterial"}


def family(item_id):
    """A material with the others it's crafted from / into (Teachings, Guide, Philosophies of Diligence; a mob's
    three drops; a gem's four sizes), lowest rarity first; most materials are on their own."""
    items = materials.items()
    item = items.get(item_id)
    if not item or item["type"] not in FAMILY_TYPES or item_id == CROWN:
        return [item_id]
    found = [item_id]
    step = item_id
    while (prev := items.get(step - 1)) and prev["type"] == item["type"] and prev["rank"] == items[step]["rank"] - 1:
        step -= 1
        found.insert(0, step)
    step = item_id
    while (nxt := items.get(step + 1)) and nxt["type"] == item["type"] and nxt["rank"] == items[step]["rank"] + 1 \
            and step + 1 != CROWN:
        step += 1
        found.append(step)
    return found


GEM_ELEMENTS = {"Agnidus": "Pyro", "Varunada": "Hydro", "Nagadus": "Dendro", "Vajrada": "Electro",
                "Vayuda": "Anemo", "Shivada": "Cryo", "Prithiva": "Geo"}


def boss_group(item_id):
    """A boss material with the others the same boss drops. A weekly boss drops three (their ids run in threes,
    counted from the start of each run of weekly drops); a normal boss, one."""
    items = materials.items()
    item = items.get(item_id) or {}
    if item.get("rank", 0) < 5:
        return [item_id]

    def weekly(i):
        it = items.get(i) or {}
        return it.get("type") == "characterLevelUpMaterial" and it.get("rank", 0) >= 5

    start = item_id
    while weekly(start - 1):
        start -= 1
    first = start + (item_id - start) // 3 * 3
    return [i for i in range(first, first + 3) if weekly(i)]


def inventory_groups(item_id, context=()):
    """[(heading, [material ids])] for the inventory popup of a material. A boss drop comes with the gems of the
    goal it was clicked in (bosses drop those too), and a gem with the goal's boss drop; anything else is one
    group, its family. context: the goal's materials."""
    items = materials.items()
    kind = (items.get(item_id) or {}).get("type")
    if kind not in ("characterLevelUpMaterial", "characterAscensionMaterial") or item_id == CROWN:
        return [(None, family(item_id))]
    in_goal = set(context) | {item_id}
    if kind == "characterLevelUpMaterial":
        bosses = [item_id]
    else:
        bosses = sorted(i for i in in_goal if (items.get(i) or {}).get("type") == "characterLevelUpMaterial"
                        and (items.get(i) or {}).get("rank", 0) < 5)
    gems = item_id if kind == "characterAscensionMaterial" else next(
        (i for i in sorted(in_goal) if (items.get(i) or {}).get("type") == "characterAscensionMaterial"), None)
    gem_families = [family(gems)] if gems else []
    groups = []
    for b in bosses:
        drops = materials.known_boss_drops(b)  # (looked up in the background when the page loads)
        heading = "Weekly Boss Material" if items[b]["rank"] >= 5 else "Boss Material"
        if drops:
            heading = f"{heading}  ·  {drops['boss']}"
            groups.append((heading, drops["materials"]))
            for gem in drops["gems"]:  # every gem it drops (the goal's own first)
                if not any(gem in f for f in gem_families):
                    gem_families.append(family(gem))
        else:  # not looked up yet: its drops by their ids, and the goal's gem
            groups.append((heading, boss_group(b)))
    for chain in gem_families:
        word = materials.name(chain[0]).split()[0]
        groups.append((f"{GEM_ELEMENTS[word]} Gems" if word in GEM_ELEMENTS else "Gems", chain))
    return groups


def boss_materials(item_ids):
    """The boss materials among some materials (looked up with materials.boss_drops in the background)."""
    items = materials.items()
    return [i for i in item_ids if (items.get(i) or {}).get("type") == "characterLevelUpMaterial" and i != CROWN]


def material_rows(counts, kind):
    """A goal's materials in rows, the way the game groups them. A character: Mora, EXP and specialty across
    the top, then two columns: boss drop, weekly boss drop and Crown over the gem; the mob drops over the talent
    books (that part is one ("columns", left rows, right rows) entry). A weapon: Mora and ore; its two kinds of
    mob drops (the one that starts grey first); its ascension materials."""
    items = materials.items()
    need = [i for i, n in counts.items() if n > 0]

    def of(test):
        return sorted((i for i in need if test(items.get(i) or {}, i)), key=lambda i: (items[i]["rank"], i))

    mob = of(lambda it, i: it.get("type") == "characterandWeaponEnhancementMaterial")
    mob_families = []
    for item_id in mob:
        if not any(item_id in f for f in mob_families):
            mob_families.append([i for i in family(item_id) if i in need])
    mob_families.sort(key=lambda f: (items[f[0]]["rank"], f[0]))
    if kind == "character":
        left = [r for r in [
            of(lambda it, i: it.get("type") == "characterLevelUpMaterial" and it.get("rank", 0) < 5)
            + of(lambda it, i: it.get("type") == "characterLevelUpMaterial" and it.get("rank", 0) >= 5)
            + [i for i in need if i == CROWN],
            of(lambda it, i: it.get("type") == "characterAscensionMaterial"),
        ] if r]
        right = [r for r in mob_families + [
            of(lambda it, i: it.get("type") == "characterTalentMaterial" and i != CROWN)] if r]
        rows = [[i for i in need if i == materials.MORA] + of(lambda it, i: it.get("type") == "characterEXPMaterial")
                + of(lambda it, i: str(it.get("type", "")).startswith("localSpecialty"))]
        placed = {i for row in rows + left + right for i in row}
        if left or right:
            rows.append(("columns", left, right))
    else:
        rows = [[i for i in need if i == materials.MORA] + of(lambda it, i: it.get("type") == "weaponEnhancementMaterial")]
        rows += mob_families
        rows.append(of(lambda it, i: it.get("type") == "weaponAscensionMaterial"))
        placed = {i for row in rows for i in row}
    rows.append(sorted(i for i in need if i not in placed))  # (anything else)
    return [row for row in rows if row]


CRAFT_RATIO = 3  # three of a tier craft one of the next (gems, talent books, mob drops, weapon materials)


def allocate(tasks, details, owned):
    """What you have, shared out to the goals one at a time in priority order: ({task id: {material: how many
    of it are covered}}, {task id: {material: how many of those are crafted}}).

    Each goal takes what it needs of what's left, then crafts up from what's left after that (three of a tier
    make one of the next, through as many tiers as it takes), before the next goal gets anything: 100 of a mob
    drop go to crafting for the top goal, not to a goal further down that needs them as they are."""
    left = {int(k): v for k, v in owned.items()}
    covered, crafted = {}, {}

    def obtainable(chain, i):
        """How many of chain[i] the leftovers give, its own and crafted from the tiers below."""
        below = obtainable(chain, i - 1) // CRAFT_RATIO if i else 0
        return left.get(chain[i], 0) + below

    def use(chain, i, n):
        own = min(n, left.get(chain[i], 0))
        left[chain[i]] = left.get(chain[i], 0) - own
        if n > own:
            use(chain, i - 1, (n - own) * CRAFT_RATIO)

    for task in tasks:
        costs = (details.get(task["id"]) or {}).get("costs")
        if not costs or task.get("paused"):  # (a paused goal gets nothing, and needs nothing)
            continue
        need = materials.total(costs)
        mine, made = {}, {}
        for item_id, count in need.items():  # what it needs, as it is
            take = min(count, left.get(item_id, 0))
            mine[item_id] = take
            left[item_id] = left.get(item_id, 0) - take
        covered[task["id"]] = mine
        for item_id in sorted(need, key=lambda i: (materials.items().get(i) or {}).get("rank", 0)):  # lowest first
            short = need[item_id] - mine.get(item_id, 0)
            chain = family(item_id)
            i = chain.index(item_id)
            if short <= 0 or i == 0:
                continue
            make = min(short, obtainable(chain, i - 1) // CRAFT_RATIO)
            if make:
                use(chain, i - 1, make * CRAFT_RATIO)
                mine[item_id] = mine.get(item_id, 0) + make
                made[item_id] = make
        crafted[task["id"]] = made
    return covered, crafted


def spend(owned, need):
    """The inventory after using what a goal needs: each material from what you have of it, and what's short
    from the tier below, three for one (as allocate counts crafting). owned: {id (str): count}; returns the same
    shape, without the zeros."""
    left = {int(k): v for k, v in owned.items()}

    def use(chain, i, n):
        own = min(n, left.get(chain[i], 0))
        left[chain[i]] = left.get(chain[i], 0) - own
        if n > own and i:
            use(chain, i - 1, (n - own) * CRAFT_RATIO)

    for item_id, count in sorted(need.items(), key=lambda kv: (materials.items().get(kv[0]) or {}).get("rank", 0)):
        chain = family(item_id)
        use(chain, chain.index(item_id) if item_id in chain else 0, count)
    return {str(k): v for k, v in left.items() if v > 0}


class Choice(look.Lit, QAbstractButton):
    """One of a popup's answers: what it does, and what that means."""

    def __init__(self, title, about, main=False):
        super().__init__()
        self._title, self._about, self._main = title, about, main
        self.setCursor(Qt.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.setFixedHeight(84 if main else 64)
        self.setAccessibleName(f"{title}. {about}")

    def paintEvent(self, _event):
        p = look.painter(self, smooth=False)
        active = self.underMouse() or self.hasFocus()
        p.setPen(QPen(QColor(look.HIGHLIGHT), 2 if self._main else 1) if self._main or active else Qt.NoPen)
        p.setBrush(QColor(look.mix(look.TILE, look.SOFT, 0.1) if active else look.TILE))
        look.box(p, look.snap(p, self.rect()).adjusted(1, 1, -1, -1), 11)
        look.write(p, look.font(14, bold=True), look.HIGHLIGHT if self._main else look.TEXT,
                   QRectF(18, 11, self.width() - 60, 20), Qt.AlignVCenter, self._title)
        look.write(p, look.font(13), look.SOFT,
                   QRectF(18, 33, self.width() - 66, self.height() - 38), Qt.AlignTop | Qt.TextWordWrap, self._about)
        look.chevron(p, self.width() - 24, self.height() / 2, "right", look.HIGHLIGHT if self._main or active else look.SOFT)
        p.end()


class FinishDialog(Popup):
    """Done: use up the materials (what the goal needs comes out of your inventory), just remove the goal, or
    cancel. After exec(), subtract says which. (A goal without materials is done without asking.)"""

    def __init__(self, name, parent=None):
        super().__init__(parent, f"Done with {name}?", 480, note="This takes it off your To Do List.")
        self.subtract = False
        self.use = Choice("Use up the materials", "Takes what the goal needed out of your inventory, crafting from lower "
                          "tiers where it has to.", main=True)
        self.use.clicked.connect(lambda: self._close(True))
        self.only = Choice("Just remove the goal", "Your inventory stays as it is.")
        self.only.clicked.connect(lambda: self._close(False))
        self.body.addWidget(self.use)
        self.body.addWidget(self.only)
        row = QHBoxLayout()
        row.addStretch()
        self.cancel = push_button("Cancel", "LkTile", self.reject)
        row.addWidget(self.cancel)
        self.body.addSpacing(4)
        self.body.addLayout(row)

    def _close(self, subtract):
        self.subtract = subtract
        self.accept()


def goal_materials(counts, kind, covered, on_click, crafted=None):
    """A goal's materials as tiles, in the order the game groups them (material_rows). covered ({material: how many
    you have for this goal}) turns the counts into what's still needed."""
    order = []
    for entry in material_rows(counts, kind):
        for row in (entry[1] + entry[2] if entry[0] == "columns" else [entry]):
            order += row
    tiles = []
    for item_id in order:
        tile = MaterialTile(item_id, counts[item_id], covered.get(item_id, 0), (crafted or {}).get(item_id, 0))
        tile.picked.connect(lambda i: on_click(i, tuple(counts)))  # (with the goal's materials)
        tiles.append(tile)
    return TileGrid(tiles, 5)


class AmountBox(QSpinBox):
    """How many of a material you have."""

    def __init__(self, item_id, value, width):
        super().__init__()
        self.setObjectName("LkAmount")
        self.setRange(0, 999_999_999)
        self.setGroupSeparatorShown(True)
        self.setAlignment(Qt.AlignCenter)  # (its step buttons stay, at no width: removed, the number vanishes)
        self.setFixedSize(width, 32)
        self.setValue(value)
        self.setToolTip(f"How many {materials.name(item_id)} you have")
        self.setAccessibleName(materials.name(item_id))

    def focusInEvent(self, event):
        super().focusInEvent(event)
        QTimer.singleShot(0, self, self.selectAll)  # (typing replaces the number)


def material_cell(item_id, value, width, tile=False):
    """(widget, its amount box): a material's picture and name over how many you have. tile: on a tile of its own."""
    cell = Panel(look.TILE, 12) if tile else QWidget()
    v = look.vbox(cell, (6, 12 if tile else 0, 6, 12 if tile else 4), 6)
    rank = (materials.items().get(item_id) or {}).get("rank", 1)
    picture = Picture(materials.icon_url(item_id), INVENTORY_ICON, 12, look.RARITY.get(rank), whole=True)
    picture.setToolTip(materials.name(item_id))
    v.addWidget(picture, 0, Qt.AlignHCenter)
    name = label(materials.name(item_id), "LkCellName")
    name.setWordWrap(True)
    name.setAlignment(Qt.AlignCenter)
    name.setFixedWidth(width - 8)
    name.setToolTip(materials.name(item_id))
    v.addWidget(name, 0, Qt.AlignHCenter)
    box = AmountBox(item_id, value, width - 24)
    v.addWidget(box, 0, Qt.AlignHCenter)
    cell.setFixedWidth(width)
    cell.name = name
    return cell, box


def level_names(cells):
    """Give every material's name the height the longest needs, so the boxes under them line up."""
    for cell in cells:
        cell.name.ensurePolished()
    tallest = max((cell.name.heightForWidth(cell.name.width()) for cell in cells), default=0)
    for cell in cells:
        cell.name.setFixedHeight(tallest)


FAMILY_NAMES = {"characterTalentMaterial": "Talent books", "characterandWeaponEnhancementMaterial": "Enemy drops",
                "weaponAscensionMaterial": "Weapon ascension materials", "characterAscensionMaterial": "Gems"}


class InventoryDialog(Popup):
    """How many of a material (and the others of its family, or the other drops of its boss: inventory_groups)
    you have: each group under its heading, each material with an amount box; Save keeps them."""

    def __init__(self, item_id, owned, parent=None, context=()):
        groups = inventory_groups(item_id, context)
        self.items = [m for _, ids in groups for m in ids]
        if len(groups) > 1:
            title = "Boss drops"
        elif len(self.items) > 1:
            title = FAMILY_NAMES.get((materials.items().get(item_id) or {}).get("type"), materials.name(self.items[-1]))
        else:
            title = materials.name(item_id)
        super().__init__(parent, title, 380, note="How many you have")
        self.inventory = {}
        wide = 130 if len(groups) == 1 else 108
        for start in range(0, len(groups), INVENTORY_GROUPS_PER_ROW):  # (a boss with three kinds of gems: two rows)
            row = look.hbox(spacing=28)
            row.addStretch()
            beside = []
            for heading, ids in groups[start:start + INVENTORY_GROUPS_PER_ROW]:
                column = look.vbox(spacing=8)
                room = len(ids) * wide + (len(ids) - 1) * 10
                if len(groups) > 1:
                    words = label((heading or "").replace("  ·  ", "\n"), "LkStrong")
                    words.setWordWrap(True)
                    words.setFixedWidth(max(room, 150))
                    column.addWidget(words)
                cells = look.hbox(spacing=10)
                for material in ids:
                    cell, self.inventory[material] = material_cell(material, owned.get(str(material), 0), wide, tile=True)
                    cells.addWidget(cell)
                    beside.append(cell)
                if len(groups) > 1:
                    cells.addStretch()
                column.addStretch()
                column.addLayout(cells)
                row.addLayout(column)
            row.addStretch()
            level_names(beside)
            self.body.addLayout(row)
        self.foot("Save")
        # as wide as what's in it (it used to guess from the number of pictures, and a long heading got cut off)
        self._box_size = (max(380, self.body.totalSizeHint().width()), None)
        self.inventory[item_id].setFocus()

    def values(self):
        """{material: how many you have now}."""
        return {m: self.inventory[m].value() for m in self.items}


def goal_text(task, steps):
    """'Lv. 20 → 90  ·  Normal Attack 1 → 10 …' for a goal (only the parts that change)."""
    parts = []
    a, b = task["level"]
    if steps and b > a:
        parts.append(f"Lv. {materials.step_label(steps, a)} → {materials.step_label(steps, b)}")
    for name, (x, y) in zip(("NA", "Skill", "Burst"), task.get("talents") or []):
        if y > x:
            parts.append(f"{name} {x} → {y}")
    return "   ·   ".join(parts) or "Nothing left to level"


def home_order(tasks, details, weekday):
    """The goals in the order Home lists them: the ones whose talent / weapon domain is open today first, then
    the rest; each part in priority order."""
    def open_today(task):
        days = (details.get(task["id"]) or {}).get("days") or {}
        return any(weekday in d for d in days.values())

    return sorted(tasks, key=lambda task: not open_today(task))  # (a stable sort keeps the priority order)


class WeaponPicker(PickOne):
    def __init__(self, weapons, parent=None):
        super().__init__(parent, "Add a weapon: type its name, like Homa, PJWS or Nefer sig", weapons=True,
                         tip="Type a character and \"sig\" to find their signature weapon")
        for w in sorted(weapons, key=lambda w: (-w.rarity, w.name)):
            self.list.add(w.name, f"{w.rarity}-star {gamedata.weapon_type_name(w.type).lower()}", w.icon, w.id, rarity=w.rarity)


def talent_boosts(boosts, constellation):
    """[levels added to Normal Attack, Skill, Burst] at a constellation (boosts: materials.constellation_boosts)."""
    added = [0, 0, 0]
    for cons, (talent, levels) in boosts.items():
        if constellation >= cons:
            added[talent] += levels
    return added


class _Arrow(QWidget):
    """Between a level now and its goal; lit when there's something to do."""

    def __init__(self):
        super().__init__()
        self.setFixedSize(24, 24)
        self.on = False

    def paintEvent(self, _event):
        p = look.painter(self, smooth=False)
        look.chevron(p, 12, 12, "right", look.HIGHLIGHT if self.on else look.SOFT)
        p.end()


class GoalDialog(Popup):
    """Current level and goal (and the three talents, for a character)."""

    def __init__(self, info, steps, task, talents=True, parent=None):
        super().__init__(parent, "", 520)
        name, rarity = info.name if info else "Goal", getattr(info, "rarity", 4)
        color = look.row(getattr(info, "element", None) or {5: "GEO", 4: "ELECTRO"}.get(rarity, "HYDRO"))
        self.banner(f"{name}'s goal" if talents else name, "Where they are, and where you want them" if talents
                    else "Its level now, and the one you want", color,
                    Picture(getattr(info, "icon", None), 60, 12, None if talents else look.RARITY.get(rarity), whole=not talents))
        self.steps = steps
        heads = look.hbox(margins=(0, 0, 14, 0), spacing=8)
        heads.addStretch()
        for text in ("Now", "Goal"):
            words = label(text)
            words.setFixedWidth(112)
            heads.addWidget(words)
            if text == "Now":
                heads.addSpacing(32)
        self.body.addLayout(heads)
        self.body.setSpacing(8)
        labels = [materials.step_label(steps, i) for i in range(len(steps))]
        self.level = self._pair("Level", labels, task["level"])
        self.talents, self._constellation = [], task.get("constellation") or 0
        if talents:
            for n, talent in enumerate(materials.TALENT_NAMES):
                self.talents.append(self._pair(talent, [str(i) for i in range(1, 11)], [x - 1 for x in task["talents"][n]]))
            # the constellation: C3 and C5 add 3 levels to a talent, shown on the card (the materials don't change)
            self.body.addSpacing(4)
            row = constellation_row(self._constellation, lambda n: setattr(self, "_constellation", n))
            self.cons = row.box
            self.cons.setToolTip("C3 and C5 each raise a talent by 3 (shown highlighted on the card)")
            self.body.addLayout(row)
        self.foot("Save")

    def _pair(self, name, options, values):
        tile = Panel(look.TILE, 12)
        row = look.hbox(tile, (14, 7, 14, 7), 8)
        row.addWidget(label(name, "LkStrong"), 1)
        start, end = (PickBox(options, max(0, min(len(options) - 1, value)), f"{name}, {when}", 112)
                      for value, when in zip(values, ("now", "the goal")))
        arrow = _Arrow()
        for piece in (start, arrow, end):
            row.addWidget(piece)

        def changed():
            arrow.on = end.currentIndex() > start.currentIndex()
            arrow.update()
            end.boost(arrow.on)

        start.currentIndexChanged.connect(lambda i: (end.currentIndex() < i and end.setCurrentIndex(i), changed()))
        end.currentIndexChanged.connect(lambda i: (start.currentIndex() > i and start.setCurrentIndex(i), changed()))
        changed()
        self.body.addWidget(tile)
        return [start, end]

    def values(self):
        level = [self.level[0].currentIndex(), self.level[1].currentIndex()]
        talents = [[a.currentIndex() + 1, b.currentIndex() + 1] for a, b in self.talents]
        return level, talents

    def constellation(self):
        return self._constellation


class _PriorityRows(QStyledItemDelegate):
    """Draws a goal in the priority list."""

    def __init__(self, view, pictures):
        super().__init__(view)
        self._pictures = pictures  # goal id -> its picture

    def sizeHint(self, _option, _index):
        return QSize(100, 60)

    def paint(self, p, option, index):
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        area = QRectF(option.rect).adjusted(1, 1, -1, -5)
        on, hover = option.state & QStyle.State_Selected, option.state & QStyle.State_MouseOver
        p.setPen(QPen(QColor(look.HIGHLIGHT), 2 if on else 1) if on or hover else Qt.NoPen)
        p.setBrush(QColor(look.CARD if on else look.TILE))
        look.box(p, area, 12)
        middle = area.center().y()
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(look.SOFT))
        for row in range(3):
            for column in range(2):
                p.drawEllipse(QRectF(area.left() + 13 + column * 6, middle - 7.5 + row * 6, 3, 3))
        tag = index.data(Qt.UserRole + 2)
        look.write(p, look.font(14, bold=True), look.SOFT,
                   QRectF(area.left() + 30, area.top(), 28, area.height()), Qt.AlignCenter, str(index.row() + 1))
        spot = QRectF(area.left() + 66, middle - 19, 38, 38)
        pm = self._pictures.get(index.data(Qt.UserRole))
        if pm is not None:
            look.put(p, spot, pm)
        else:
            p.fillPath(rounded(look.snap(p, spot), 9, 9, 9, 9), QColor(look.mix(look.TILE, look.SOFT, 0.12)))
        room = area.width() - 116 - (112 if tag else 14)
        p.setPen(QColor(look.TEXT))
        line = QRectF(area.left() + 116, middle - 20, room, 21)
        p.drawText(line, Qt.AlignVCenter, p.fontMetrics().elidedText(index.data(Qt.DisplayRole), Qt.ElideRight, int(room)))
        look.write(p, look.font(13), look.SOFT,
                   QRectF(area.left() + 116, middle + 1, room, 18), Qt.AlignVCenter, index.data(Qt.UserRole + 1))
        if tag:
            p.setFont(look.font(12, bold=True))
            wide = p.fontMetrics().horizontalAdvance(tag) + 24
            box = QRectF(area.right() - 12 - wide, middle - 12, wide, 24)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(look.TILE if on else look.CARD))
            look.box(p, box, 12)
            p.setPen(QColor(look.SOFT if tag == "Paused" else look.HIGHLIGHT))
            p.drawText(box, Qt.AlignCenter, tag)
        p.restore()


class ReorderDialog(Popup):
    """The goals as a list to drag into priority order (top = most important)."""

    def __init__(self, rows, parent=None):
        """rows: [(goal id, name, what it is, picture address, rarity, whether it's a portrait, its tag)]."""
        super().__init__(parent, "Priority", 500, 640, note="Drag into order. Home puts goals with a domain open today first.")
        self.body.setContentsMargins(24, 18, 14, 22)
        self.list = QListWidget()
        self.list.setObjectName("LkResults")
        self.list.setDragDropMode(QAbstractItemView.InternalMove)
        self.list.setDefaultDropAction(Qt.MoveAction)
        self.list.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.setCursor(Qt.OpenHandCursor)
        self.list.viewport().setAttribute(Qt.WA_Hover)
        pictures = {}
        self.list.setItemDelegate(_PriorityRows(self.list, pictures))
        for task_id, name, kind, url, rarity, portrait, tag in rows:
            item = QListWidgetItem(name)
            item.setData(Qt.UserRole, task_id)
            item.setData(Qt.UserRole + 1, kind)
            item.setData(Qt.UserRole + 2, tag)
            self.list.addItem(item)
            if url:
                def loaded(pm, task_id=task_id, rarity=rarity, portrait=portrait):
                    if pm is not None:
                        pictures[task_id] = look.tile_pixmap(pm, 38, 9, None if portrait else look.RARITY.get(rarity),
                                                             whole=not portrait)
                        self.list.viewport().update()

                gamedata.load_pixmap(url, loaded)
        self.body.addWidget(self.list, 1)
        self.foot("Save")
        self.body.itemAt(self.body.count() - 1).layout().setContentsMargins(0, 0, 10, 0)

    def order(self):
        return [self.list.item(i).data(Qt.UserRole) for i in range(self.list.count())]


NOTE_PICTURE = 56  # a note's pictures


class MaterialPicker(PickOne):
    """Search, then pick a material (for a note's pictures)."""

    def __init__(self, parent=None):
        super().__init__(parent, "Add a material: type its name, like Diligence, Agnidus or Crown")
        for item_id, item in sorted(materials.items().items(), key=lambda pair: (pair[1]["name"], pair[0])):
            if item.get("type") in MATERIAL_TYPES or str(item.get("type")).startswith("localSpecialty"):
                self.list.add(item["name"], f"{item.get('rank', 1)}-star material", materials.icon_url(item_id), item_id,
                              rarity=item.get("rank", 1))


class ArtifactPicker(PickOne):
    """Search, then pick an artifact set (for a note's pictures)."""

    def __init__(self, artifacts, parent=None):
        super().__init__(parent, "Add an artifact set: type its name, like Emblem, Codex or NO")
        for a in sorted(artifacts, key=lambda a: (-a.rarity, a.name)):
            self.list.add(a.name, f"Artifact set, {a.rarity}-star", a.icon, a.id, rarity=a.rarity)


MATERIAL_TYPES = {"commonCurrency", "characterEXPMaterial", "weaponEnhancementMaterial", "characterLevelUpMaterial",
                  "characterAscensionMaterial", "characterTalentMaterial", "characterandWeaponEnhancementMaterial",
                  "weaponAscensionMaterial"}  # (and local specialties: "localSpecialty…")


INVENTORY_SHOWN = 60  # the most materials the inventory popup lists at once (search to find others)


class AllInventoryDialog(Popup):
    """Everything you've entered as owned, and any other material by search, each with an amount box. Clear all
    empties it (after asking); Save keeps it."""

    def __init__(self, owned, parent=None):
        super().__init__(parent, "Inventory", 800, 580, note="What you already have. Goals only ask for the rest.")
        self.body.setContentsMargins(24, 18, 14, 22)  # (the scrollbar is beyond the rest)
        self.amounts = {int(k): v for k, v in owned.items() if v}  # material -> how many (what Save keeps)
        self.levelling = [i for i in materials.sort_items(list(materials.items()))
                          if (materials.items()[i].get("type") in MATERIAL_TYPES
                              or str(materials.items()[i].get("type")).startswith("localSpecialty"))]
        bar = look.hbox(margins=(0, 0, 10, 4), spacing=10)
        self.search = QLineEdit(placeholderText="Search any material to add it, like Diligence, Agnidus or Mora")
        self.search.setObjectName("LkInput")
        self.search.setMinimumHeight(40)
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(lambda _: self._show())
        bar.addWidget(self.search, 1)
        clear = push_button("Clear all", "LkDanger", self._clear, "Set every material you've entered back to 0")
        bar.addWidget(clear)
        self.body.addLayout(bar)
        self.scroll = look.scroll_area()
        host = QWidget()
        self.flow = FlowLayout(host, spacing=2)
        self.scroll.setWidget(host)
        self.body.addWidget(self.scroll, 1)
        self.empty = label("", "LkTitle")
        self.empty.setAlignment(Qt.AlignCenter)
        self.body.addWidget(self.empty, 1)
        self.foot("Save")
        self.body.itemAt(self.body.count() - 1).layout().setContentsMargins(0, 0, 10, 0)
        self._show()
        self.search.setFocus()

    def _show(self):
        clear_layout(self.flow)
        text = self.search.text().strip()
        if text:
            found = [i for i in self.levelling if matches(text, materials.name(i))]
        else:  # what you have
            found = [i for i in self.levelling if self.amounts.get(i)]
        self.note.setText("What you already have. Goals only ask for the rest." if not text
                          else f"{len(found)} found, the first {INVENTORY_SHOWN} shown: search more closely"
                          if len(found) > INVENTORY_SHOWN else f"{len(found)} found")
        self.empty.setText("No matches" if text else "Nothing entered yet. Search for a material to add it.")
        self.empty.setVisible(not found)
        self.scroll.setVisible(bool(found))
        cells = []
        for item_id in found[:INVENTORY_SHOWN]:
            cell, box = material_cell(item_id, self.amounts.get(item_id, 0), 103)
            box.valueChanged.connect(lambda n, i=item_id: self.amounts.__setitem__(i, n))
            cells.append(cell)
        level_names(cells)
        for cell in cells:
            self.flow.addWidget(cell)

    def _clear(self):
        if not any(self.amounts.values()):
            return
        if confirm(self, "Clear your inventory?", "This sets every material you've entered back to 0, once you press Save.",
                   "Clear all"):
            self.amounts = {}
            self.search.clear()
            self._show()

    def values(self):
        """{material id (str): how many}, without the zeros."""
        return {str(i): n for i, n in self.amounts.items() if n}


def picture_info(index, picture):
    """(icon url, rarity, name) of a note's picture ({"kind": character / weapon / artifact / material, "id"})."""
    kind, item_id = picture.get("kind"), picture.get("id")
    if kind == "material":
        item = materials.items().get(int(item_id)) or {}
        return materials.icon_url(item_id), item.get("rank", 1), item.get("name", "?")
    pools = {"character": "characters", "weapon": "weapons", "artifact": "artifacts"}
    pool = getattr(index, pools.get(kind, "weapons")) if index else {}
    info = pool.get(item_id) or pool.get(str(item_id)) or (pool.get(int(item_id)) if str(item_id).isdigit() else None)
    return (info.icon, info.rarity, info.name) if info else (None, 1, "?")


class NotePicture(look.Lit, QAbstractButton):
    """A note's picture in its editor; clicking it takes it off."""

    def __init__(self, index, picture):
        super().__init__()
        url, rarity, name = picture_info(index, picture)
        self.setFixedSize(NOTE_PICTURE, NOTE_PICTURE)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip(f"{name}\nClick to take it off")
        self.setAccessibleName(f"Take off {name}")
        portrait = picture.get("kind") == "character"
        look_ = (NOTE_PICTURE, 12, None if portrait else look.RARITY.get(rarity))
        self._pm = look.tile_pixmap(None, *look_)
        if url:
            def loaded(pm):
                if pm is not None:
                    self._pm = look.tile_pixmap(pm, *look_, whole=not portrait)
                    self.update()

            gamedata.load_pixmap(url, loaded)

    def paintEvent(self, _event):
        p = look.painter(self)
        area = look.snap(p, self.rect())
        look.put(p, area, self._pm)
        if self.underMouse() or self.hasFocus():
            p.fillPath(rounded(look.snap(p, area), 12, 12, 12, 12), QColor(8, 9, 13, 150))
            look.write(p, look.font(19, bold=True), "#ffffff", area, Qt.AlignCenter, "✕")
        p.end()


class NoteDialog(Popup):
    """A note on the To Do List: a title, text, and pictures of characters, weapons or materials (click a picture
    to take it off)."""

    def __init__(self, index, note=None, parent=None):
        super().__init__(parent, "Edit note" if note else "Add note", 560)
        note = note or {}
        self.index = index
        self.pictures = list(note.get("pictures") or [])
        self.title_box = QLineEdit(note.get("title", ""), placeholderText="Title, like Farm for Mavuika")
        self.title_box.setObjectName("LkTitleInput")
        self.body.addWidget(self.title_box)
        paper = Panel(look.TILE, 12)
        inside = look.vbox(paper, (14, 11, 8, 11))
        self.text = QPlainTextEdit(note.get("text", ""))
        self.text.setObjectName("LkNotes")
        self.text.setPlaceholderText("Anything to remember")
        self.text.setTabChangesFocus(True)
        self.text.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)  # (its lines wrap)
        self.text.setFixedHeight(108)
        inside.addWidget(self.text)
        self.body.addWidget(paper)
        head = look.hbox(spacing=14)
        head.addWidget(label("Pictures", "LkTitle"))
        self.picture_note = label("")
        head.addWidget(self.picture_note, 1)
        self.body.addSpacing(2)
        self.body.addLayout(head)
        self.picture_row = QWidget()
        self.picture_flow = FlowLayout(self.picture_row, spacing=8)
        self.body.addWidget(self.picture_row)
        adds = look.hbox(spacing=8)
        for text, slot in (("+ Character", self._add_character), ("+ Weapon", self._add_weapon),
                           ("+ Artifact", self._add_artifact), ("+ Material", self._add_material)):
            button = push_button(text, "LkTileSmall", slot)
            button.setMinimumHeight(32)
            adds.addWidget(button)
        adds.addStretch()
        self.body.addLayout(adds)
        self.body.addSpacing(4)
        self.foot("Save")
        self._show_pictures()
        self.title_box.setFocus()

    def _show_pictures(self):
        clear_layout(self.picture_flow)
        for picture in self.pictures:
            button = NotePicture(self.index, picture)
            button.clicked.connect(lambda _=False, p=picture: self._remove(p))
            self.picture_flow.addWidget(button)
        self.picture_row.setVisible(bool(self.pictures))
        self.picture_note.setText("Click one to take it off" if self.pictures else "None yet")
        self.refit()

    def _remove(self, picture):
        self.pictures.remove(picture)
        self._show_pictures()

    def _add(self, kind, item_id):
        if item_id is not None:
            self.pictures.append({"kind": kind, "id": item_id})
            self._show_pictures()

    def _add_character(self):
        if not self.index:
            return
        dialog = CharacterSearchDialog(list(self.index.characters.values()), "", self, title="Add character")
        if dialog.exec():
            self._add("character", dialog.chosen)

    def _add_weapon(self):
        if not self.index:
            return
        dialog = WeaponPicker(list(self.index.weapons.values()), self)
        if dialog.exec():
            self._add("weapon", dialog.chosen)

    def _add_artifact(self):
        if not self.index:
            return
        dialog = ArtifactPicker(list(self.index.artifacts.values()), self)
        if dialog.exec():
            self._add("artifact", dialog.chosen)

    def _add_material(self):
        dialog = MaterialPicker(self)
        if dialog.exec():
            self._add("material", dialog.chosen)

    def values(self):
        return {"title": self.title_box.text().strip(), "text": self.text.toPlainText().strip(),
                "pictures": self.pictures}


class TodoPage(look.Page):
    message = Signal(str)
    done = Signal(str)  # something that worked
    undoable = Signal(str, object)  # something was taken away, and what puts it back
    changed = Signal()  # goals added, edited, done or reordered (Home lists the top three)

    def __init__(self, store):
        super().__init__()
        self.store = store
        self.index = None
        self.server = store.get_setting("server", servers.DEFAULT)
        self.tasks = store.get_setting(TASKS_KEY, []) or []
        self.details = {}  # task id -> {"steps", "costs", "days"} or {"error"}
        self._render_due = False  # drawn again in a moment (_render_soon)
        self._render_pending = False  # out of date, but not on screen: drawn when it's shown
        self._domains_ready = False  # True once the domain schedule is loaded (None: it couldn't be)

        self._show_all = False  # every material altogether, not just the first rows
        layout = look.hbox(self, 0, 0)
        left = look.vbox(margins=(24, 6, 14, 0), spacing=12)
        bar = look.hbox(margins=(0, 0, 10, 0), spacing=8)  # (the list's scrollbar is beyond this)
        bar.addWidget(label("To Do List", "LkHeading"))
        self.count_label = label()
        bar.addSpacing(4)
        bar.addWidget(self.count_label)
        bar.addStretch()
        for text, name, slot, tip in (
                ("Reorder", "LkTile", self._reorder, "Drag and drop the goals into priority order (Home shows the first ones)"),
                ("+ Note", "LkTile", self._add_note, "A note of your own, with pictures of characters, weapons or materials"),
                ("+ Weapon", "LkTile", self._add_weapon, "Plan a weapon's level"),
                ("+ Character", "LkRaised", self._add_character, "Plan a character's level and talents (Ctrl+N)")):
            bar.addWidget(push_button(text, name, slot, tip))
        left.addLayout(bar)
        self.list_scroll = look.scroll_area()  # the cards wrap instead
        host = PageGround()
        self.list_layout = look.vbox(host, (0, 0, 0, 20), 8)
        self.list_scroll.setWidget(host)
        left.addWidget(self.list_scroll, 1)
        layout.addLayout(left, 1)

        self.side = QFrame()
        self.side.setObjectName("LkSide")
        s = look.vbox(self.side, (24, 6, 24, 0), 16)
        s.addWidget(push_button("Inventory", "LkGlass", self._open_inventory,
                            "Every material you've entered, and any other by search (Clear all is in there too)"))
        self.summary_scroll = look.scroll_area(bar=False)  # (the wheel scrolls it)
        side = PageGround()
        self.summary = look.vbox(side, (0, 0, 0, 20), 8)
        self.summary_scroll.setWidget(side)
        s.addWidget(self.summary_scroll, 1)
        layout.addWidget(self.side)
        self.side.setFixedWidth(SIDE)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        width = SIDE_NARROW if self.width() < NARROW else SIDE
        self.count_label.setVisible(width == SIDE)  # (the buttons need the room)
        if width != self.side.width():
            self.side.setFixedWidth(width)
            QTimer.singleShot(0, self._render)  # (fewer materials to a row)

    # ----- outside -----
    def set_index(self, index):
        self.index = index
        if not self._domains_ready:
            def ready(_result, error):
                self._domains_ready = None if error else True
                self._render()
                self.changed.emit()

            gamedata.run_async(materials.domains, ready)
        self._load_all()

    def set_server(self, server):
        self.server = server
        self._render()

    def weekday(self):
        return servers.game_weekday(self.server)

    def top_tasks(self, n=3):
        """[(task, info, goal text, detail)] for Home: the first n in Home's order."""
        out = []
        for task in home_order([t for t in self.tasks if not t.get("paused")], self.details, self.weekday()):
            if task["kind"] == "note":  # its first picture (a Dull Blade without one), its first line of text
                info = self._note_info(task)
                if info:
                    text = (task.get("text") or "").strip()
                    out.append((task, info, text.splitlines()[0] if text else "Note", {}))
                    if len(out) == n:
                        break
                continue
            info = self._info(task)
            if info is None:
                continue
            detail = self.details.get(task["id"]) or {}
            out.append((task, info, goal_text(task, detail.get("steps")), detail))
            if len(out) == n:
                break
        return out

    # ----- data -----
    def _save(self):
        self.store.set_setting(TASKS_KEY, self.tasks)
        self.changed.emit()

    def _info(self, task):
        if not self.index or task["kind"] == "note":
            return None
        pool = self.index.characters if task["kind"] == "character" else self.index.weapons
        item = task["item"]
        return pool.get(item) or pool.get(str(item)) or (pool.get(int(item)) if str(item).isdigit() else None)

    def _load_all(self):
        for task in self.tasks:
            if task["id"] not in self.details and task["kind"] != "note":
                self._load(task)
        self._render()

    def _render_soon(self):
        """Redraw (and tell Home) once the goals that are loading have had a moment to arrive together."""
        if self._render_due:
            return
        self._render_due = True

        def go():
            self._render_due = False
            self._render()
            self.changed.emit()

        QTimer.singleShot(RENDER_BATCH_MS, go)

    def _load(self, task):
        info = self._info(task)
        rarity = getattr(info, "rarity", 4)

        def work(task=task):
            boosts = {}
            if task["kind"] == "character":
                detail = materials.character(task["item"])
                steps = materials.level_steps(detail)
                costs = materials.character_costs(task["item"], *task["level"], task["talents"])
                boosts = materials.constellation_boosts(detail)
            else:
                steps = materials.level_steps(materials.weapon(task["item"]))
                costs = materials.weapon_costs(task["item"], rarity, *task["level"])
            materials.domains()
            return {"steps": steps, "costs": costs, "days": materials.domain_days(costs), "boosts": boosts}

        def done(result, error, task_id=task["id"]):
            self.details[task_id] = result or {"error": str(error)}
            self._render_soon()  # (several goals loading together: drawn once, not once per goal)
            if result:  # which gems its bosses drop, for the inventory popup (a download the first time)
                bosses = boss_materials(materials.total(result["costs"]))
                gamedata.run_async(lambda: [materials.boss_drops(b) for b in bosses], lambda *_: None)

        gamedata.run_async(work, done)

    def warm_pictures(self):
        """Have the goals' material pictures ready for when the page is opened."""
        for item_id in {i for detail in self.details.values() for i in materials.total(detail.get("costs") or {})}:
            url = materials.icon_url(item_id)
            if url:
                gamedata.load_pixmap(url, lambda pm: None, bulk=True)

    # ----- adding, editing, finishing -----
    def _add_character(self):
        if not self.index:
            self.message.emit("Game data is still loading…")
            return
        dialog = CharacterSearchDialog(list(self.index.characters.values()), "", self, title="Add character")
        if dialog.exec() and dialog.chosen:
            self._new_goal("character", dialog.chosen)

    def _add_weapon(self):
        if not self.index:
            self.message.emit("Game data is still loading…")
            return
        dialog = WeaponPicker(list(self.index.weapons.values()), self)
        if dialog.exec() and dialog.chosen:
            self._new_goal("weapon", dialog.chosen)

    def _add_note(self):
        dialog = NoteDialog(self.index, None, self)
        if dialog.exec():
            note = {"id": uuid.uuid4().hex, "kind": "note", **dialog.values()}
            self.tasks.append(note)
            self._save()
            self._render()
            self.done.emit("Added a note to the To Do List")

    def _note_info(self, task):
        """What Home shows a note as (name, icon, rarity, like a character's or weapon's info)."""
        from types import SimpleNamespace

        if not self.index:
            return None
        pictures = task.get("pictures") or []
        if pictures:
            url, rarity, _ = picture_info(self.index, pictures[0])
        else:
            blade = next((w for w in self.index.weapons.values() if w.name == "Dull Blade"), None)
            url, rarity = (blade.icon, blade.rarity) if blade else (None, 1)
        return SimpleNamespace(name=self._task_name(task), icon=url, rarity=rarity, element=None)

    def _task_name(self, task):
        if task["kind"] == "note":
            return task.get("title") or "Note"
        info = self._info(task)
        return info.name if info else "this goal"

    def _new_goal(self, kind, item_id):
        """Read the item's levels (a download the first time), then ask for the goal."""
        self.message.emit("Reading level-up data…")

        def work():
            detail = materials.character(item_id) if kind == "character" else materials.weapon(item_id)
            boosts = materials.constellation_boosts(detail) if kind == "character" else {}
            return materials.level_steps(detail), boosts

        def done(result, error):
            steps, boosts = result or (None, {})
            if error or not steps:
                self.message.emit(f"Couldn't read the level-up data: {error}")
                return
            self.message.emit("")
            build = (self.store.my_build(item_id) or {}) if kind == "character" else {}
            constellation = build.get("constellation") or 0
            # the goal counts the levels you raise: saved talents are base levels (before they were converted,
            # a build's talents included the constellation's levels: 13 at C3)
            added = [0, 0, 0] if gamedata.TALENTS["base"] else talent_boosts(boosts, constellation)
            talents = [[max(1, min(10, (build.get(f"talent{n + 1}") or 1) - added[n])), 10] for n in range(3)]
            task = {"id": uuid.uuid4().hex, "kind": kind, "item": item_id, "level": [0, len(steps) - 1],
                    "talents": talents if kind == "character" else [], "constellation": constellation}
            if self._edit(task, steps):
                self.tasks.append(task)
                self._save()
                self._load(task)
                info = self._info(task)
                self.done.emit(f"Added {info.name if info else 'goal'} to the To Do List")

        gamedata.run_async(work, done)

    def _edit(self, task, steps):
        info = self._info(task)
        dialog = GoalDialog(info, steps, task, task["kind"] == "character", self)
        if not dialog.exec():
            return False
        task["level"], talents = dialog.values()
        if task["kind"] == "character":
            task["talents"] = talents
            task["constellation"] = dialog.constellation()
        return True

    def _edit_existing(self, task):
        if task["kind"] == "note":
            dialog = NoteDialog(self.index, task, self)
            if dialog.exec():
                task.update(dialog.values())
                self._save()
                self._render()
            return
        steps = (self.details.get(task["id"]) or {}).get("steps")
        if not steps:
            return
        if self._edit(task, steps):
            self.details.pop(task["id"], None)
            self._save()
            self._load(task)

    def _finish(self, task):
        """Remove/Done: take the goal off the list, and (if asked) the materials it needs out of the inventory."""
        name = self._task_name(task)
        need = materials.total((self.details.get(task["id"]) or {}).get("costs") or {})
        used = {}  # {material id (str): how many came out of the inventory}
        if need and task["kind"] != "note":
            dialog = FinishDialog(name, self)
            if not dialog.exec():
                return
            if dialog.subtract:
                owned = self.store.get_setting(OWNED_KEY, {}) or {}
                left = spend(owned, need)
                used = {k: n - left.get(k, 0) for k, n in owned.items() if n != left.get(k, 0)}
                self.store.set_setting(OWNED_KEY, left)
        at = next(n for n, t in enumerate(self.tasks) if t["id"] == task["id"])
        self.tasks = [t for t in self.tasks if t["id"] != task["id"]]
        details = self.details.pop(task["id"], None)

        def undo():
            if used:  # (added back, rather than set: some may have been entered since)
                owned = self.store.get_setting(OWNED_KEY, {}) or {}
                self.store.set_setting(OWNED_KEY, {**owned, **{k: owned.get(k, 0) + n for k, n in used.items()}})
            self.tasks.insert(at, task)
            if details is not None:
                self.details[task["id"]] = details
            self._save()
            self._render()
            if details is None:
                self._load(task)

        self._save()
        self._render()
        self.undoable.emit(f"{name} done, materials used" if used else f"{name} done", undo)

    def _reorder(self):
        if len(self.tasks) < 2:
            self.message.emit("Add at least two goals to set their priority")
            return
        rows = []
        for task in self.tasks:
            days = (self.details.get(task["id"]) or {}).get("days") or {}
            tag = ("Paused" if task.get("paused") else
                   "Domain open" if any(self.weekday() in d for d in days.values()) else "")
            if task["kind"] == "note":  # (its first picture, if any)
                pictures = task.get("pictures") or []
                url, rarity, _ = picture_info(self.index, pictures[0]) if pictures else (None, 1, "")
                rows.append((task["id"], self._task_name(task), "Note", url, rarity,
                             bool(pictures) and pictures[0].get("kind") == "character", tag))
                continue
            info = self._info(task)
            person = task["kind"] == "character"
            rows.append((task["id"], info.name if info else "?", "Character" if person else "Weapon",
                         getattr(info, "icon", None), getattr(info, "rarity", 1), person, tag))
        dialog = ReorderDialog(rows, self)
        if dialog.exec():
            by_id = {t["id"]: t for t in self.tasks}
            self.tasks = [by_id[i] for i in dialog.order() if i in by_id]
            self._save()
            self._render()

    # ----- drawing -----
    def showEvent(self, event):
        super().showEvent(event)
        if self._render_pending:
            self._render()

    def prepare(self):
        """Draw it before it's opened. Returns whether there was anything to do."""
        if not self._render_pending or self.index is None or any(t["kind"] != "note" and t["id"] not in self.details for t in self.tasks):
            return False
        self._render(unseen=True)
        return True

    def _render(self, unseen=False):
        # off screen it's only noted (drawn when the page is shown): while the goals loaded at startup it was
        # drawn three times over, unseen, for 2.6s
        if not self.isVisible() and not unseen:
            self._render_pending = True
            return
        self._render_pending = False
        # rebuilt unseen and put back where it was scrolled to (it used to flash a one-column list)
        bars = [self.list_scroll.verticalScrollBar(), self.summary_scroll.verticalScrollBar()]
        scrolled = [bar.value() for bar in bars]
        self.setUpdatesEnabled(False)
        try:
            clear_layout(self.list_layout)
            clear_layout(self.summary)
            self.count_label.setText(f"{len(self.tasks)} goal{'s' if len(self.tasks) != 1 else ''}")
            weekday = self.weekday()
            # what you have goes to the goals in priority order: each card shows what it still needs
            # (and leftovers crafted up a tier where that covers what a goal still needs)
            self._covered, self._crafted = allocate(self.tasks, self.details,
                                                    self.store.get_setting(OWNED_KEY, {}) or {})
            if not self.tasks:
                empty = label("Nothing planned yet. Add a character or a weapon to see the materials they need.", "LkTitle")
                empty.setAlignment(Qt.AlignCenter)
                empty.setContentsMargins(20, 60, 20, 60)
                empty.setWordWrap(True)
                self.list_layout.addWidget(empty)
            else:  # the goals as cards, as many to a row as fit
                cards = [self._card(n, task, weekday) for n, task in enumerate(self.tasks, 1)]
                margins = self.list_layout.contentsMargins()
                room = self.list_scroll.viewport().width() - margins.left() - margins.right()
                self.list_layout.addWidget(CardGrid(cards, room))
            self.list_layout.addStretch()
            self._render_summary(weekday)
            self.layout().activate()
        finally:
            self.setUpdatesEnabled(True)
        for bar, value in zip(bars, scrolled):
            QTimer.singleShot(0, lambda bar=bar, value=value: bar.setValue(value))

    def _set_owned(self, item_id, context=()):
        """Inventory popup for a material (its family, or its boss's drops); saving updates every card and the
        summary. context: the goal's materials, when it was clicked in a goal."""
        owned = self.store.get_setting(OWNED_KEY, {}) or {}
        dialog = InventoryDialog(item_id, owned, self, context)
        if dialog.exec():
            for material, count in dialog.values().items():
                if count:
                    owned[str(material)] = count
                else:
                    owned.pop(str(material), None)
            self.store.set_setting(OWNED_KEY, owned)
            self._render()

    def _card(self, n, task, weekday):
        """A goal's card, a folder with its priority and name on the tab: who it's for (or the weapon), with what it's
        levelling beside them and when its domain is open, then how much of it is ready and the materials it still needs."""
        if task["kind"] == "note":
            return self._note_card(n, task)
        info = self._info(task)
        detail = self.details.get(task["id"]) or {}
        paused = bool(task.get("paused"))
        element = getattr(info, "element", None)
        # (a weapon takes its stars' colour: gold, purple, blue)
        kind = element or {5: "GEO", 4: "ELECTRO"}.get(getattr(info, "rarity", 4), "HYDRO")
        card = FolderCard(n, (info.name if info else "Unknown") + (", paused" if paused else ""),
                          look.panel(kind) if element else look.row(kind), info)
        v = card.body
        v.setSpacing(9)
        top = QWidget()
        top.setFixedHeight(ART_TOP)
        t = look.vbox(top, 0, 0)
        goals = QGridLayout()
        goals.setHorizontalSpacing(12)
        goals.setVerticalSpacing(3)
        steps, row = detail.get("steps"), 0
        a, b = task["level"]
        if steps and b > a:
            row = _goal_row(goals, row, "Level", materials.step_label(steps, a), materials.step_label(steps, b))
        if task["kind"] == "character":
            # with C3 / C5, the boosted talent shows its levels with the +3 (highlighted)
            added = talent_boosts(detail.get("boosts") or {}, task.get("constellation") or 0)
            for what, (x, y), plus in zip(("Attack", "Skill", "Burst"), task.get("talents") or [], added):
                if y > x:
                    row = _goal_row(goals, row, what, str(x + plus), str(y + plus),
                                    boosted=f"+{plus} from your constellation" if plus else None)
        if steps and not row:
            goals.addWidget(label("Nothing left\nto level", "LkBannerText"), 0, 0)
        goals.setColumnStretch(2, 1)
        t.addLayout(goals)
        t.addStretch()
        days = sorted((detail.get("days") or {}).items())
        if days:
            opened = [domain for (domain, _kind), on in days if weekday in on]
            (domain, _kind), on = days[0]
            tag = label("Domain open today" if opened else "Opens " + ", ".join(SHORT_DAYS[d] for d in sorted(on) if d != 6),
                        "LkTag")
            tag.setToolTip("\n".join(opened) if opened else domain)
            t.addWidget(tag, 0, Qt.AlignLeft)
        v.addWidget(top)

        if "costs" in detail:
            total = {i: count for i, count in materials.total(detail["costs"]).items() if count}
            if total:  # what you have (by priority) is taken off, ✓ once covered
                covered = getattr(self, "_covered", {}).get(task["id"], {})
                share = sum(min(1, covered.get(i, 0) / count) for i, count in total.items()) / len(total)
                ready = look.hbox(spacing=10)
                ready.addWidget(Meter(share, look.colour(kind)), 1)
                # (rounded down: 100% only once there's nothing left to get)
                ready.addWidget(label(f"{int(share * 100 + 1e-9)}% ready", "LkBannerText"))
                v.addLayout(ready)
                v.addWidget(goal_materials(total, task["kind"], covered, self._set_owned,
                                           getattr(self, "_crafted", {}).get(task["id"], {})))
        else:
            words = label("Couldn't read this one's materials (no data yet for unreleased items)." if detail.get("error")
                          else "Working out the materials…", "LkBannerText")
            words.setWordWrap(True)
            v.addWidget(words)
        v.addStretch(1)
        card.add_buttons([
            ("Edit", lambda: self._edit_existing(task), "Change the levels it's going from and to"),
            ("Resume" if paused else "Pause", lambda: self._toggle_pause(task),
             "Count this goal's materials again" if paused else
             "Set this goal aside: its materials leave the totals until you resume it"),
            ("Done", lambda: self._finish(task),
             "Take it off the list (and, if it's done, the materials it used out of your inventory)")])
        if paused:
            from PySide6.QtWidgets import QGraphicsOpacityEffect

            fade = QGraphicsOpacityEffect(card)
            fade.setOpacity(PAUSED_OPACITY)
            card.setGraphicsEffect(fade)
        return card

    def _open_inventory(self):
        dialog = AllInventoryDialog(self.store.get_setting(OWNED_KEY, {}) or {}, self)
        if dialog.exec():
            self.store.set_setting(OWNED_KEY, dialog.values())
            self._render()

    def _toggle_pause(self, task):
        task["paused"] = not task.get("paused")
        if not task["paused"]:
            task.pop("paused")
        self._save()
        self._render()
        self.done.emit(f"{self._task_name(task)} " + ("paused" if task.get("paused") else "resumed"))

    def _note_card(self, n, task):
        """A note's card: its pictures, its text, Edit and Done (in the goals' priority order)."""
        card = FolderCard(n, self._task_name(task), look.TILE)
        if task.get("pictures"):
            holder = QWidget()
            pictures = FlowLayout(holder, spacing=6)
            for picture in task["pictures"]:
                url, rarity, name = picture_info(self.index, picture)
                tile = Picture(url, 48, 12, look.RARITY.get(rarity), whole=True)
                tile.setToolTip(name)
                pictures.addWidget(tile)
            card.body.addWidget(holder)
        if task.get("text"):
            words = label(task["text"], "LkProse")
            words.setTextFormat(Qt.PlainText)
            words.setWordWrap(True)
            card.body.addWidget(words)
        card.body.addStretch(1)
        card.add_buttons([("Edit", lambda: self._edit_existing(task), "Change the note"),
                          ("Done", lambda: self._finish(task), "Take it off the list")])
        return card

    def _render_summary(self, weekday):
        """Everything the goals still need, added up; then the domains open today."""
        total = {}
        needed_domains = {}
        for task in self.tasks:
            if task.get("paused"):  # left out of the totals (and today's domains) until it's resumed
                continue
            detail = self.details.get(task["id"]) or {}
            for item_id, count in materials.total(detail.get("costs") or {}).items():
                total[item_id] = total.get(item_id, 0) + count
            info = self._info(task)
            for key in detail.get("days") or {}:
                needed_domains.setdefault(key[0], []).append(info.name if info else "?")
        used = DeepFrame()
        inside = QVBoxLayout(used)
        sides = 10 if self.side.width() == SIDE_NARROW else 14  # (its pictures need the room)
        inside.setContentsMargins(sides, 12, sides, 14)
        inside.setSpacing(8)
        self.summary.addWidget(used)
        inside.addWidget(label("All materials", "LkCardTitle"))
        note = label("Still needed. Click one to enter what you have." if total else
                     "Add goals to see what they need altogether.")
        note.setWordWrap(True)
        inside.addWidget(note)
        columns = 5 if self.side.width() == SIDE_NARROW else 6
        if total:
            owned = self.store.get_setting(OWNED_KEY, {}) or {}
            crafted = {}
            for made in getattr(self, "_crafted", {}).values():
                for item_id, n in made.items():
                    crafted[item_id] = crafted.get(item_id, 0) + n
            needed = materials.sort_items([i for i, n in total.items() if n > 0])
            some = columns * MATERIALS_SHOWN
            tiles = []
            for item_id in needed if self._show_all else needed[:some]:
                made = crafted.get(item_id, 0)
                tile = MaterialTile(item_id, total[item_id], owned.get(str(item_id), 0) + made, made)
                tile.picked.connect(self._set_owned)
                tiles.append(tile)
            inside.addWidget(TileGrid(tiles, columns))
            if len(needed) > some:
                inside.addWidget(push_button("Show fewer" if self._show_all else f"Show all {len(needed)}", "LkTile",
                                               self._toggle_all, ""))

        self.summary.addSpacing(10)
        self.summary.addWidget(label("Today's domains", "LkHeading"))
        try:
            opened = materials.open_domains(weekday) if self._domains_ready else []
        except Exception:
            opened = []
        text = "Loading…" if self._domains_ready is False else "Couldn't load the domain schedule."
        if opened:
            text = "Sunday, every domain is open" if weekday == 6 else f"{DAY_NAMES[weekday]}, the ones your goals need first"
        self.summary.addWidget(label(text))
        # the domains your goals need first
        opened.sort(key=lambda d: (d[0] not in needed_domains, d[1], d[0]))
        for domain, kind, item_ids in opened:
            needed = domain in needed_domains
            if weekday == 6 and not needed:
                continue
            box = DeepFrame()
            h = look.hbox(box, (9, 9, 12, 9), 11)
            best = item_ids[0]  # its best material
            rank = (materials.items().get(best) or {}).get("rank", 1)
            h.addWidget(Picture(materials.icon_url(best), 36, 9, look.RARITY.get(rank), whole=True))
            names = look.vbox(spacing=1)
            names.addWidget(Elided(_family(item_ids), "LkStrong"))  # the materials it drops: "Philosophies of Diligence"
            names.addWidget(Elided("For " + ", ".join(sorted(set(needed_domains[domain]))) if needed else _kind_name(kind)))
            h.addLayout(names, 1)
            box.setToolTip(f"{_short_domain(domain)}\n" + "\n".join(materials.name(i) for i in reversed(item_ids)))
            self.summary.addWidget(box)
        self.summary.addStretch()

    def _toggle_all(self):
        self._show_all = not self._show_all
        self._render()


class FolderCard(Raised, QWidget):
    """A goal's card: its number and name on a file tab, joined to the folder under it. With the character or weapon it's
    for, the folder has their picture in it, a character's head over its top edge."""

    TAB = 34
    KEPT = 40
    _kept = {}  # (whose, its size, colours and words) -> the folder drawn: the page is rebuilt with every change

    def __init__(self, number, name, color, info=None):
        super().__init__()
        self.setMinimumWidth(CARD_WIDTH)  # (a row's cards share its width)
        self._number, self._name, self._color, self._info = str(number), name, color, info
        self._scene = self._weapon = self._drawn = None
        if getattr(info, "element", None):
            self._scene = Scene(self._redraw)
            self._scene.show_character(info)
        elif info is not None:
            gamedata.load_pixmap(info.icon, self._weapon_loaded)
        self.setAccessibleName(f"{number}, {name}")
        self.body = look.vbox(self, (13, self.TAB + 14, 13, 12), 11)

    def _weapon_loaded(self, pm):
        self._weapon = pm
        self._redraw()

    def _redraw(self):
        self._drawn = None
        self.update()

    def shadow_area(self):
        return QRectF(0, self.TAB, self.width(), self.height() - self.TAB)

    def add_buttons(self, buttons):
        """[(text, what it does, tooltip)], along the bottom."""
        row = look.hbox(spacing=6)
        for text, action, tip in buttons:
            row.addWidget(push_button(text, "LkQuiet", action, tip))
        row.addStretch()
        self.body.addLayout(row)

    def paintEvent(self, _event):
        ratio = self.devicePixelRatioF()
        w, h = look.extent(self)
        key = (getattr(self._info, "id", None), w, h, ratio, self._color, look.DARK, self._number, self._name)
        drawn = self._drawn[1] if self._drawn is not None and self._drawn[0] == key else self._kept.get(key)
        if drawn is None:
            drawn = look.canvas(w, h, ratio)
            p = QPainter(drawn)
            self._draw(p, ratio)
            p.end()
            if all(self._scene.loaded()) if self._scene else self._weapon is not None or self._info is None:
                while len(self._kept) >= self.KEPT:
                    self._kept.pop(next(iter(self._kept)))
                self._kept[key] = drawn
        self._drawn = key, drawn
        p = QPainter(self)
        look.paste(p, drawn)
        p.end()

    def _draw(self, p, ratio):
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        high = whole(self.TAB, ratio)
        p.setFont(look.font(13, bold=True))
        metrics = p.fontMetrics()
        left = 14 + metrics.horizontalAdvance(self._number) + 11
        name = metrics.elidedText(self._name, Qt.ElideRight, int(self.width() - left - 40))
        wide = left + metrics.horizontalAdvance(name) + 24
        tab = QRectF(0.5, 0.5, wide, high)
        whole_card = look.whole_of(p)
        body = QRectF(0.5, high, whole_card.width() - 1, whole_card.height() - high - 0.5)
        p.save()
        if self._scene is not None:  # (its outline reaches a little above the folder, and would show through the art there)
            inside = QPainterPath()
            inside.addRect(tab.adjusted(-1, -1, 1, 0))
            inside.addRect(QRectF(0, high, whole_card.width(), whole_card.height() - high))
            p.setClipPath(inside)
        draw_folder(p, tab, body, 12, QColor(self._color).name())
        p.restore()
        clear_of_tab = QPainterPath()
        clear_of_tab.addRect(whole_card)
        p.save()
        p.setClipPath(clear_of_tab.subtracted(rounded(tab.adjusted(-1, -1, 1, 0), 12, 12)))  # (beside the name, not over it)
        if self._scene is not None:
            tall = body.height()
            end = min(1, (ART_TOP + 26) / tall)  # down to the materials (all the way, on a card that's still short)
            self._scene.paint(p, body, (0, 12, 12, 12), ART / tall, 0.74, 0.13,
                              ((0, 255), (0.32, 235), (0.55, 80), (0.8, 0)), ((0, 255), (0.36, 225), (0.56, 0), (1, 0)), ratio,
                              ((0, 0), (end * 0.55, 0), (end, 245), (1, 255)))
        elif self._weapon is not None:
            look.put(p, QRectF(self.width() - 150, high - 14, 142, 142), self._weapon)
        p.restore()
        p.setPen(QColor(look.SOFT))
        p.drawText(QRectF(14, 0, left, high + 2), Qt.AlignVCenter, self._number)
        p.setPen(QColor(look.TEXT))
        p.drawText(QRectF(left, 0, wide - left, high + 2), Qt.AlignVCenter, name)


def _goal_row(grid, row, what, start, end, boosted=None):
    """"Attack   1 → 10" in the card's goals; returns the next row. boosted: why the numbers include a
    constellation's levels (they're highlighted)."""
    grid.addWidget(label(what, "LkBannerText"), row, 0)
    levels = label(f"{start} → {end}", "LkBoosted" if boosted else "LkStrong")
    if boosted:
        levels.setToolTip(boosted)
    grid.addWidget(levels, row, 1)
    return row + 1


def _kind_name(kind):
    return "Talent books" if kind == "talent" else "Weapon ascension"


def _short_domain(domain):
    return domain.replace("Domain of Mastery: ", "").replace("Domain of Forgery: ", "")


def _family(item_ids):
    """The name a domain's materials go by: its best one's ("Philosophies of Diligence")."""
    return materials.name(item_ids[0]) if item_ids else ""


class CardGrid(QWidget):
    """The goals' cards (each at least CARD_WIDTH wide), as many to a row as fit, sharing the row's width."""

    def __init__(self, cards, width=0):
        """width: the room it will have (so it starts with the right columns, not one, and doesn't flicker)."""
        super().__init__()
        self.cards = cards
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(16)
        self.grid.setVerticalSpacing(18)
        self.grid.setAlignment(Qt.AlignTop)
        self.grid.setSizeConstraint(QLayout.SetNoConstraint)
        self.columns = 0
        self._arrange(self._columns_for(width))

    def _columns_for(self, width):
        spacing = self.grid.horizontalSpacing()
        return max(1, (width + spacing) // (CARD_WIDTH + spacing))

    def minimumSizeHint(self):
        return QSize(CARD_WIDTH, super().minimumSizeHint().height())

    def sizeHint(self):
        return QSize(CARD_WIDTH, super().sizeHint().height())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._arrange(self._columns_for(event.size().width()))

    def _arrange(self, columns):
        columns = min(columns, max(1, len(self.cards)))
        if columns == self.columns:
            return
        self.columns = columns
        for card in self.cards:
            self.grid.removeWidget(card)
        for n, card in enumerate(self.cards):
            self.grid.addWidget(card, n // columns, n % columns)
        for c in range(len(self.cards) + 1):  # the cards fill the row between them
            self.grid.setColumnStretch(c, 1 if c < columns else 0)
