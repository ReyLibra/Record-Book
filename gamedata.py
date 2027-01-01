"""Genshin game data from Project Amber (gi.yatta.moe, read by amber.py), plus an image cache.

The fetch_* functions block, so the UI calls them through run_async(), which runs
them on a worker thread and hands the result back on the UI thread.
Answers are kept for an hour; images are cached on disk forever.
"""

import hashlib
import html
import pickle
import re
import time
import urllib.error
import urllib.request
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime
from functools import lru_cache

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import QImage, QImageReader, QPixmap

import amber
import net
from app_info import APP_DIR, VERSION

HERE = APP_DIR
CACHE_DIR = HERE / ".cache"
IMG_DIR = CACHE_DIR / "img"
ASSETS = "https://gi.yatta.moe/assets/UI/"

ELEMENTS = ["PYRO", "HYDRO", "DENDRO", "ELECTRO", "ANEMO", "CRYO", "GEO"]  # the DPS Log's column order
ELEMENT_COLORS = {
    "PYRO": "#ef7a35",
    "HYDRO": "#4cc2f1",
    "ELECTRO": "#b08fc2",
    "CRYO": "#9fd6e3",
    "ANEMO": "#74c2a8",
    "GEO": "#fab632",
    "DENDRO": "#a5c83b",
}

_MARKUP = re.compile(r"<[^>]+>|\{LINK#\w+\}|\{/LINK\}")


_LAYOUT_PC = re.compile(r"\{LAYOUT_PC#([^}]*)\}")
_LAYOUT_OTHER = re.compile(r"\{LAYOUT_[A-Z]+#[^}]*\}")


def resolve_layout(text):
    """Fill in the game's text placeholders.

    - Platform wording: '#{LAYOUT_MOBILE#Tap}{LAYOUT_PC#Press}{LAYOUT_PS#Press} DMG' -> 'Press DMG'
    - '{TIMEZONE}' (your server's time zone) -> 'server time'
    A leading '#' only marks that the text contains placeholders, so it is dropped.
    """
    text = (text or "").removeprefix("#")  # (some sources have filled in the placeholders but left it)
    if "{" not in text:
        return text
    text = _LAYOUT_PC.sub(r"\1", text)
    text = _LAYOUT_OTHER.sub("", text)
    return text.replace("{TIMEZONE}", "server time")


def clean(text):
    """Strip Project Amber's color/link markup and platform placeholders from game text."""
    return _MARKUP.sub("", resolve_layout(text)).replace("\\n", "\n").strip()


def html_text(text):
    """Game text as safe HTML with line breaks kept."""
    return html.escape(clean(text)).replace("\n", "<br>")


_COLOR_TAG = re.compile(r"&lt;color=#([0-9A-Fa-f]{6})[0-9A-Fa-f]{0,2}&gt;(.*?)&lt;/color&gt;", re.S)
_ITALIC_TAG = re.compile(r"&lt;i&gt;(.*?)&lt;/i&gt;", re.S)
_OTHER_TAG = re.compile(r"&lt;/?[a-zA-Z][^&]*?&gt;")
_LINK_TAG = re.compile(r"\{LINK#(\w+)\}(.*?)\{/LINK\}", re.S)
_HTML_TAG = re.compile(r"(<[^>]+>)")
_NUMBER = re.compile(r"(?<![\w#&.])(\d+(?:\.\d+)?(?:%|s\b)?)")
_ELEMENT_WORD = re.compile(r"\b(Pyro|Hydro|Electro|Cryo|Anemo|Geo|Dendro)\b")
LINK_COLOR = "#e6c88f"

# Terms explained on hover. The game's own glossary entries ("N..." keys) are added per character by
# fetch_character_glossary(); MECHANICS are short Record Book summaries of recurring game systems
# the game text mentions without explaining.
GLOSSARY = {}
CHAR_GLOSSARY = {}  # char_id -> [(term, description)] from that character's game glossary
MECHANICS = {
    "Nightsoul's Blessing": "Natlan's special state. While in it, the character's attacks are Nightsoul-aligned and "
    "most of their abilities drain Nightsoul points; the state ends when the points run out or its duration ends.",
    "Nightsoul points": "The resource a Natlan character spends while in Nightsoul's Blessing.",
    "Phlogiston": "Natlan's energy resource, consumed by some characters' special movement and abilities while in "
    "Nightsoul's Blessing.",
    "Bond of Life": "A marker that absorbs healing: incoming healing first clears the Bond of Life before restoring "
    "any HP. Some abilities grow stronger with the amount of Bond of Life.",
    "Ousia": "One of Fontaine's two kinds of Arkhe (the other is Pneuma). Some attacks are aligned with one of them "
    "and periodically trigger an extra Arkhe attack.",
    "Pneuma": "One of Fontaine's two kinds of Arkhe (the other is Ousia). Some attacks are aligned with one of them "
    "and periodically trigger an extra Arkhe attack.",
    "Moonsign": "Nod-Krai's party-wide mechanic. Each Moonsign character in the party raises the Moonsign level "
    "(Nascent Gleam, then Ascendant Gleam at 2 or more), unlocking extra effects and Lunar reactions.",
    "Lunar-Charged": "A Lunar reaction: Electro-Charged transformed by Moonsign characters, dealing its own reaction "
    "DMG.",
    "Lunar-Bloom": "A Lunar reaction: Bloom transformed by Moonsign characters, dealing its own reaction DMG.",
    "Lunar-Crystallize": "A Lunar reaction: Crystallize transformed by Moonsign characters, dealing its own "
    "reaction DMG.",
}
_MECHANIC_KEYS = {term: "m" + str(i) for i, term in enumerate(MECHANICS)}
_MECHANIC_WORD = re.compile(
    r"(?<![\w-])(" + "|".join(re.escape(html.escape(t)) for t in sorted(MECHANICS, key=len, reverse=True)) + r")(?![\w-])"
)
for _term, _key in _MECHANIC_KEYS.items():
    GLOSSARY[_key] = (_term, MECHANICS[_term], "Record Book summary")


def _decorate(s):
    """Bold numbers, color bare element names and link known mechanics in the text between tags."""
    out = []
    span_depth = anchor_depth = 0
    for part in _HTML_TAG.split(s):
        if part.startswith("<"):
            if part.startswith("<span"):
                span_depth += 1
            elif part == "</span>":
                span_depth -= 1
            elif part.startswith("<a "):
                anchor_depth += 1
            elif part == "</a>":
                anchor_depth -= 1
            out.append(part)
            continue
        part = _NUMBER.sub(r"<b>\1</b>", part)  # first, so it never touches the markup added below
        if not anchor_depth:
            part = _MECHANIC_WORD.sub(
                lambda m: f"<a href='term:{_MECHANIC_KEYS[html.unescape(m.group(1))]}' "
                f"style='color:{LINK_COLOR}; text-decoration:underline'><b>{m.group(1)}</b></a>",
                part,
            )
        if not span_depth:
            part = _ELEMENT_WORD.sub(
                lambda m: f"<span style='color:{ELEMENT_COLORS[m.group(1).upper()]}'><b>{m.group(1)}</b></span>", part
            )
        out.append(part)
    return "".join(out)


def rich_html(text):
    """Game text as HTML: the game's colored keywords in bold, numbers in bold, element names in their
    color, and glossary terms as links whose explanation shows on hover (see glossary_html)."""
    s = html.escape(resolve_layout(text).replace("\\n", "\n"))

    def link(m):
        key, inner = m.group(1), m.group(2)
        if key not in GLOSSARY:
            return inner
        return f"<a href='term:{key}' style='color:{LINK_COLOR}; text-decoration:underline'>{inner}</a>"

    s = _LINK_TAG.sub(link, s)
    s = _COLOR_TAG.sub(r"<span style='color:#\1'><b>\2</b></span>", s)
    s = _ITALIC_TAG.sub(r"<i>\1</i>", s)
    s = _OTHER_TAG.sub("", s)
    return _decorate(s.strip()).replace("\n", "<br>")


def glossary_html(href):
    """Tooltip HTML for a 'term:<key>' link, or '' if unknown."""
    if not href.startswith("term:"):
        return ""
    entry = GLOSSARY.get(href[5:])
    if not entry:
        return ""
    name, description, source = entry
    body = description if source != "Game glossary" else _GLOSSARY_LINK.sub(r"\1", description)
    return (
        "<table width='340'><tr><td>"
        f"<b style='color:{LINK_COLOR}'>{html.escape(name)}</b><br>"
        f"{rich_html(body) if source == 'Game glossary' else html.escape(body).replace(chr(10), '<br>')}"
        f"<br><span style='color:#8a91a0; font-size:8pt'>{source}</span>"
        "</td></tr></table>"
    )


_GLOSSARY_LINK = re.compile(r"\{LINK#\w+\}(.*?)\{/LINK\}", re.S)
_GLOSSARY_PARAM = re.compile(r"\{PARAM#([^}]+)\}")


def _fill_params(text, params):
    """'{PARAM#P1222101|6S100}' -> the value from the entry's params (times the multiplier)."""
    values = {}
    for p in params or []:
        sp = p.get("skillParam") or {}
        value = (sp.get("paramValue") or 0) * (sp.get("paramMultiplier") or 1)
        values[p.get("skillFull")] = f"{value:.1f}".rstrip("0").rstrip(".")
    return _GLOSSARY_PARAM.sub(lambda m: values.get(m.group(1), "?"), text)


@lru_cache(maxsize=None)
def fetch_character_markup(char_id):
    """Talent and constellation descriptions with the game's markup intact, keyed by cleaned name,
    as (texts, buffed). `buffed` holds the updated text of kits the game has reworked
    ("descriptionBuff", what Project Amber's Buff toggle shows), only where it differs.

    amber.character leaves the color and link tags out, so this reads the same answer directly. It also loads the character's glossary of linked terms (newer characters
    have one) into GLOSSARY.
    """
    import unreleased

    if unreleased.is_character(char_id):
        texts, buffed, glossary = unreleased.character_markup(char_id)
        CHAR_GLOSSARY[char_id] = []
        for key, name, description in glossary:
            GLOSSARY[key] = (clean(name or key), description, "Game glossary")
            CHAR_GLOSSARY[char_id].append((clean(name or key), description))
        return texts, buffed
    data = amber.ask(f"avatar/{char_id}")
    effects = (data.get("dictionary") or {}).get("effectsInfo") or {}
    CHAR_GLOSSARY[char_id] = []
    for key, e in effects.items():
        description = _fill_params(e.get("description") or "", e.get("params"))
        GLOSSARY[key] = (clean(e.get("name") or key), description, "Game glossary")
        CHAR_GLOSSARY[char_id].append((clean(e.get("name") or key), description))
    texts, buffed = {}, {}
    for section in ("talent", "constellation"):
        entries = data.get(section) or {}
        for entry in entries.values() if isinstance(entries, dict) else entries:
            if entry.get("name") and entry.get("description"):
                name = clean(entry["name"])
                texts[name] = entry["description"]
                buff = entry.get("descriptionBuff")
                if buff and clean(buff) != clean(entry["description"]):
                    buffed[name] = buff
    return texts, buffed


@lru_cache(maxsize=None)
def fetch_weapon_markup(weapon_id):
    """A weapon's refinement descriptions (R1 first) with the game's color markup intact."""
    import unreleased

    if unreleased.is_weapon(weapon_id):
        return unreleased.weapon_markup(weapon_id)
    data = amber.ask(f"weapon/{int(weapon_id)}")
    affix = next(iter((data.get("affix") or {}).values()), None) or {}
    upgrades = affix.get("upgrade") or {}
    return [upgrades[k] for k in sorted(upgrades, key=int)]


def pretty(name):
    return name.replace("_", " ").title()


STAT_NAMES = {
    "FIGHT_PROP_BASE_HP": "Base HP",
    "FIGHT_PROP_BASE_ATTACK": "Base ATK",
    "FIGHT_PROP_BASE_DEFENSE": "Base DEF",
    "FIGHT_PROP_HP_PERCENT": "HP",
    "FIGHT_PROP_ATTACK_PERCENT": "ATK",
    "FIGHT_PROP_DEFENSE_PERCENT": "DEF",
    "FIGHT_PROP_CRITICAL": "CRIT Rate",
    "FIGHT_PROP_CRITICAL_HURT": "CRIT DMG",
    "FIGHT_PROP_ELEMENT_MASTERY": "Elemental Mastery",
    "FIGHT_PROP_CHARGE_EFFICIENCY": "Energy Recharge",
    "FIGHT_PROP_HEAL_ADD": "Healing Bonus",
    "FIGHT_PROP_PHYSICAL_ADD_HURT": "Physical DMG Bonus",
    "FIGHT_PROP_FIRE_ADD_HURT": "Pyro DMG Bonus",
    "FIGHT_PROP_WATER_ADD_HURT": "Hydro DMG Bonus",
    "FIGHT_PROP_ELEC_ADD_HURT": "Electro DMG Bonus",
    "FIGHT_PROP_ICE_ADD_HURT": "Cryo DMG Bonus",
    "FIGHT_PROP_WIND_ADD_HURT": "Anemo DMG Bonus",
    "FIGHT_PROP_ROCK_ADD_HURT": "Geo DMG Bonus",
    "FIGHT_PROP_GRASS_ADD_HURT": "Dendro DMG Bonus",
}
FLAT_STATS = {"FIGHT_PROP_BASE_HP", "FIGHT_PROP_BASE_ATTACK", "FIGHT_PROP_BASE_DEFENSE", "FIGHT_PROP_ELEMENT_MASTERY"}


def stat_name(prop):
    return STAT_NAMES.get(prop, pretty((prop or "").replace("FIGHT_PROP_", "")))


def format_stat(prop, value):
    return f"{value:,.0f}" if prop in FLAT_STATS else f"{value * 100:.1f}%"


def _ascension_bonus(detail, level):
    """What a character's or weapon's ascensions have added by a level: {prop: value}."""
    promotes = sorted(detail.upgrade.promotes, key=lambda p: p.unlock_max_level)
    promote = next((p for p in promotes if p.unlock_max_level >= level), promotes[-1])
    return {s.id: s.value for s in (promote.add_stats or [])}


def character_stats(detail, curve, level):
    """Base HP/ATK/DEF and the ascension stat at a level (1–90), as {prop: value}."""
    if getattr(detail, "level_stats", None):
        import unreleased

        return unreleased.stats_at(detail.level_stats, level)
    bonus = _ascension_bonus(detail, level)
    stats = {}
    for base in detail.upgrade.base_stats:
        mult = curve[str(level)]["curveInfos"][base.growth_type]
        stats[base.prop_type] = base.init_value * mult + bonus.get(base.prop_type, 0)
    special = getattr(detail.special_stat, "value", detail.special_stat)
    stats[special] = bonus.get(special, 0)
    return stats


def real_talents(talents):
    """Talents without the blank placeholder entries some characters have (Vesna's data, for example,
    includes empty ones for the Sprint and Jump buttons)."""
    return [t for t in talents if (t.name or "").strip() or (t.description or "").strip()]


def talent_labels(talents):
    """In-game category for each talent. The data's own `type` doesn't match, so go by order.
    Pass real_talents(...) so blank placeholders don't shift the labels."""
    levelled = [i for i, t in enumerate(talents) if t.upgrades]
    burst = levelled[-1] if levelled else -1
    labels = []
    # up to the burst: Normal Attack, Elemental Skill, then special movement (Ayaka's sprint, Ororon's jump)
    for i in range(burst + 1):
        if i == 0:
            labels.append("Normal Attack")
        elif i == burst:
            labels.append("Elemental Burst")
        elif i == 1:
            labels.append("Elemental Skill")
        else:
            labels.append("Special Jump" if "jump" in (talents[i].name or "").lower() else "Alternate Sprint")
    # after it: the two ascension passives, then the rest. Special passives are named by their category
    # ("Night Realm's Gift: ..."). A single other one is the utility passive; when there are two, their
    # order doesn't say which is which, so both get the neutral label.
    passives = talents[burst + 1:]

    def category(t):
        name = clean(t.name)
        return next((c for c in PASSIVE_CATEGORIES if name.startswith(c + ":")), None)

    others = [t for t in passives[2:] if not category(t)]
    for n, t in enumerate(passives):
        if n < 2:
            labels.append(("1st", "4th")[n] + " Ascension Passive")
        else:
            labels.append(category(t) or ("Utility Passive" if len(others) == 1 else "Passive Talent"))
    return labels


# Passive kinds the game names with a prefix, like "Night Realm's Gift: Exhaust Mode".
PASSIVE_CATEGORIES = ("Night Realm's Gift", "Moonsign Benediction", "Witch's Eve Rite", "Stellar Jubilee")
ACTIVE_LABELS = ("Normal Attack", "Elemental Skill", "Alternate Sprint", "Special Jump", "Elemental Burst")


# ---------- constellation talent boosts ----------
# Saved talent levels are the base ones (1-10); a constellation that raises a talent (C3 / C5: "Increases the
# Level of <talent> by 3") adds its levels wherever they're shown.
TALENT_BOOSTS = {}  # character id (str) -> {constellation (str "3"): [talent 0-2, levels]}; record_book keeps it saved
TALENTS = {"base": False}  # base: the saved levels have been converted to base levels (until then they show as saved)
# the ways a kit says it: "Increases the Level of Guide to Afterlife by 3", "Increases Elemental Skill Windbound
# Execution Level by 3" (Varka), "Elemental Burst Memo: Survival Guide… increases by 3 Levels" (Linnea)
_LEVEL_UP = (re.compile(r"Increases the Level of (.+?) by (\d+)", re.I),
             re.compile(r"Increases (.+?) Level by (\d+)", re.I),
             re.compile(r"^(.+?) increases by (\d+) Levels?", re.I | re.M))
_TALENT_SLOT = {"Normal Attack": 0, "Elemental Skill": 1, "Elemental Burst": 2}


def _talent_key(name):
    return re.sub(r"^the ", "", re.sub(r"[^a-z0-9: ]", "", name.lower())).strip()


def compute_talent_boosts(char_id):
    """{constellation: [talent 0-2, levels]} from a character's kit (blocks: reads their detail)."""
    detail = fetch_character_detail(char_id)
    talents = real_talents(detail.talents)
    slots = {_talent_key(clean(t.name)): _TALENT_SLOT[label] for t, label in zip(talents, talent_labels(talents))
             if label in _TALENT_SLOT}
    found = {}
    for n, con in enumerate(detail.constellations, 1):
        text = clean(con.description or "")
        m = next((m for pattern in _LEVEL_UP if (m := pattern.search(text))), None)
        if not m:
            continue
        said = re.sub(r"^the\s+(?=normal attack|elemental skill|elemental burst)", "", m.group(1).strip(), flags=re.I)
        kind = re.match(r"(normal attack|elemental skill|elemental burst)\b", said, re.I)
        if kind:  # it names the talent's kind: that's the one
            slot = _TALENT_SLOT[kind.group(1).title()]
        else:
            key = _talent_key(said)
            slot = slots.get(key, next((s for t, s in slots.items() if t.startswith(key) or key.startswith(t)), None))
        if slot is not None:
            found[str(n)] = [slot, int(m.group(2))]
    return found


def talent_boosts_at(char_id, constellation, always=False):
    """[levels added to Normal Attack, Skill, Burst] at a constellation (always: even before the saved levels
    are converted to base ones)."""
    added = [0, 0, 0]
    if TALENTS["base"] or always:
        for cons, (slot, extra) in (TALENT_BOOSTS.get(str(char_id)) or {}).items():
            if (constellation or 0) >= int(cons):
                added[slot] += extra
    return added


def talent_levels(char_id, constellation, levels):
    """(the levels to show, [whether each is raised by the constellation]) for saved talent levels."""
    added = talent_boosts_at(char_id, constellation)
    return [(lv or 1) + plus for lv, plus in zip(levels, added)], [bool(plus) for plus in added]


_PARAM = re.compile(r"\{param(\d+):([A-Z0-9]+)\}")


def format_multiplier(template, params):
    """Fill a talent attribute template like '{param1:F1P}+{param2:F1P}' with level values."""

    def one(m):
        value = params[int(m.group(1)) - 1]
        fmt = m.group(2)
        if fmt == "I":
            return f"{value:,.0f}"
        decimals = int(fmt[1]) if fmt.startswith("F") and fmt[1:2].isdigit() else 0
        if fmt.endswith("P"):
            return f"{value * 100:.{decimals}f}%"
        return f"{value:,.{decimals}f}"

    return _PARAM.sub(one, template)


_WEAPON_TYPE_NAMES = {"WEAPON_SWORD_ONE_HAND": "Sword", "WEAPON_CLAYMORE": "Claymore", "WEAPON_POLE": "Polearm",
                      "WEAPON_BOW": "Bow", "WEAPON_CATALYST": "Catalyst"}


def weapon_type_name(raw):
    return _WEAPON_TYPE_NAMES.get(raw, raw)


# Weapon types in the game's own order, for filter buttons.
WEAPON_TYPES = ["WEAPON_SWORD_ONE_HAND", "WEAPON_CLAYMORE", "WEAPON_POLE", "WEAPON_BOW", "WEAPON_CATALYST"]


def weapon_type_icon_url(raw):
    name = {"Polearm": "Pole"}.get(weapon_type_name(raw), weapon_type_name(raw))
    return f"{ASSETS}UI_GachaTypeIcon_{name}.png"


@dataclass
class CharInfo:
    id: str
    name: str
    element: str  # one of ELEMENTS
    weapon_type: str  # raw WeaponType value, e.g. WEAPON_SWORD_ONE_HAND
    rarity: int
    icon: str
    region: str
    release: object = None  # datetime, or None if Project Amber has no date

    @property
    def splash(self):
        return self.icon.replace("UI_AvatarIcon_", "UI_Gacha_AvatarImg_")


@dataclass
class WeaponInfo:
    id: int
    name: str
    type: str
    rarity: int
    icon: str
    release: tuple = (0, 0)  # sort key, larger = newer (see _release_order)


@dataclass
class ArtifactInfo:
    id: int
    name: str
    rarity: int  # highest rarity the set comes in
    icon: str
    bonuses: list  # set effect texts, 2-piece first
    release: tuple = (0, 0)  # sort key, larger = newer (see _release_order)


@dataclass
class GameIndex:
    characters: dict  # id -> CharInfo
    weapons: dict  # id -> WeaponInfo
    artifacts: dict  # id -> ArtifactInfo
    unreleased: set = field(default_factory=set)  # ids of the unreleased characters and weapons (unreleased.py)
    signatures: dict = field(default_factory=dict)  # weapon id -> [names of the characters it's the signature of]
    news: dict = field(default_factory=dict)  # what the current version added (see _news)
    complete: bool = field(default=True, compare=False)  # False: a site was down, so something may be missing


# ---------- the lists ----------
def _release_order(changelog, kind):
    """{item id: changelog entry number} from Project Amber's changelog, which lists the weapons and
    artifact sets each game version added (from 3.0 on). Items older than 3.0 aren't listed."""
    order = {}
    for key, entry in (changelog or {}).items():
        for item_id in (entry.get("items") or {}).get(kind) or []:
            try:
                order[int(str(item_id).split("-")[0])] = int(key)
            except ValueError:
                pass
    return order


def _news(changelog, characters):
    """What the current version added: {"version": "7.3", "previous": "7.2", "characters": [ids], "updated": [ids of older characters it
    changed], "weapons": [ids], "artifacts": [ids]}, or {} without the changelog."""
    if not changelog:
        return {}
    earlier, latest = ([None] + sorted(changelog, key=int))[-2:]

    def named(key):
        return str(changelog[key].get("version") or f"{int(key) // 10}.{int(key) % 10}")

    def listed(key, kind):
        return (changelog[key].get("items") or {}).get(kind) or []

    def released(cid):
        date = characters[cid].release if cid in characters else None
        return date.replace(tzinfo=None) if isinstance(date, datetime) else None

    # older ones are listed again when a version changes them: they were out by the time of the version before
    before = max((d for key in changelog if key != latest for i in listed(key, "avatar") if (d := released(str(i)))),
                 default=datetime.min)
    ids = [str(i) for i in listed(latest, "avatar")]
    older = [i for i in ids if (released(i) or datetime.max) <= before]
    return {
        "version": named(latest), "previous": named(earlier) if earlier else "",
        "characters": [i for i in ids if i not in older], "updated": older,
        "weapons": list(_release_order({latest: changelog[latest]}, "weapon")),
        "artifacts": list(_release_order({latest: changelog[latest]}, "reliquary")),
    }


TWINS = ("Aether", "Lumine")


def for_traveler(index, twin, keep=(), show_unreleased=False):
    """The index with only one Traveler twin's entries (the other's are left out of every list), and
    unreleased characters and weapons only when show_unreleased, except ids in keep (e.g. a logged
    Traveler of the other twin, so its record still shows)."""
    hidden = tuple(f"{t} (" for t in TWINS if t != twin)

    def kept(cid):
        return cid in keep or str(cid) in keep

    return GameIndex(
        characters={cid: c for cid, c in index.characters.items()
                    if (not c.name.startswith(hidden) and (show_unreleased or cid not in index.unreleased)) or kept(cid)},
        weapons={wid: w for wid, w in index.weapons.items()
                 if show_unreleased or wid not in index.unreleased or kept(wid)},
        artifacts={aid: a for aid, a in index.artifacts.items()
                   if show_unreleased or aid not in index.unreleased or kept(aid)},
        unreleased=index.unreleased,
        signatures=index.signatures,
        news=index.news,
    )


# Signature weapons the changelog can't pair up: everyone from before 3.0 (Project Amber's changelog starts
# there), and characters who came out together with two weapons of their type. Characters with no signature
# weapon of their own (Jean, Diluc, Keqing, Mona, Qiqi, Klee, Ganyu, Aloy…) aren't listed.
SIGNATURE_WEAPONS = {
    "Venti": ["Elegy for the End", "The Daybreak Chronicles"],  # (his 6.2 upgrade came with a new one)
    "Xiao": ["Primordial Jade Winged-Spear"],
    "Zhongli": ["Vortex Vanquisher"],
    "Tartaglia": ["Polar Star"],
    "Albedo": ["Cinnabar Spindle"],
    "Hu Tao": ["Staff of Homa"],
    "Eula": ["Song of Broken Pines"],
    "Kaedehara Kazuha": ["Freedom-Sworn"],
    "Kamisato Ayaka": ["Mistsplitter Reforged"],
    "Yoimiya": ["Thundering Pulse"],
    "Raiden Shogun": ["Engulfing Lightning"],
    "Sangonomiya Kokomi": ["Everlasting Moonglow"],
    "Arataki Itto": ["Redhorn Stonethresher"],
    "Shenhe": ["Calamity Queller"],
    "Yae Miko": ["Kagura's Verity"],
    "Kamisato Ayato": ["Haran Geppaku Futsu"],
    "Yelan": ["Aqua Simulacra"],
    "Neuvillette": ["Tome of the Eternal Flow"],
    "Wriothesley": ["Cashflow Supervision"],
    "Odette": ["Whitelake Frostfeather"],  # (7.0 also added Exaiphanes Blade; hers ran alongside her debut)
}
NEW_ERA = datetime(2022, 8, 20)  # version 3.0 (Aug 24, 2022), where Project Amber's changelog starts


SIGNATURES = {}  # the latest index's signatures (weapon id -> character names), for every weapon search


def _signatures(characters, weapons, changelog):
    """{weapon id: [character names]} (a character can have more than one): SIGNATURE_WEAPONS; for everyone
    from 3.0 on, the 5-star weapon of their type that their first version added (the changelog lists what each
    version added); and for anyone a later version lists again (an upgrade, like Venti's in 6.2), a 5-star
    weapon of their type that version added that no character new in it takes."""
    by_name = {w.name: wid for wid, w in weapons.items()}
    out = {}
    claimed = set()
    for name, names in SIGNATURE_WEAPONS.items():
        for weapon in names:
            if weapon in by_name:
                out.setdefault(by_name[weapon], []).append(name)
                claimed.add(by_name[weapon])
    listed = {}  # character id -> every version that listed them (the first: their release)
    for key, entry in (changelog or {}).items():
        for item_id in (entry.get("items") or {}).get("avatar") or []:
            try:
                listed.setdefault(int(str(item_id).split("-")[0]), set()).add(int(key))
            except ValueError:
                continue
    weapon_version = _release_order(changelog, "weapon")

    def added(version, wtype):
        return [wid for wid, w in weapons.items()
                if w.rarity == 5 and w.type == wtype and weapon_version.get(wid) == version and wid not in claimed]

    def give(wid, name):
        if name not in out.setdefault(wid, []):
            out[wid].append(name)

    eligible = {}
    for cid, c in characters.items():
        try:
            versions = listed.get(int(cid))
        except (TypeError, ValueError):
            continue
        if c.rarity >= 5 and versions and "(" not in c.name:
            eligible[cid] = (c, versions)
    # first: each new character takes the weapon of their type their version added
    new_in = {}  # (version, weapon type) -> weapons taken by characters new in that version
    for cid, (c, versions) in eligible.items():
        released = c.release.replace(tzinfo=None) if isinstance(c.release, datetime) else None
        if c.name in SIGNATURE_WEAPONS or not released or released < NEW_ERA:
            continue
        first = min(versions)
        for wid in added(first, c.weapon_type):
            give(wid, c.name)
            new_in.setdefault((first, c.weapon_type), set()).add(wid)
    # then upgrades: a later listing of a character with a weapon of their type nobody new took (for anyone from
    # before 3.0, every listing is a later one: the changelog starts at 3.0, so their first is already an update)
    for cid, (c, versions) in eligible.items():
        released = c.release.replace(tzinfo=None) if isinstance(c.release, datetime) else None
        launch = min(versions) if released and released >= NEW_ERA else None
        for version in sorted(versions - {launch}):
            for wid in added(version, c.weapon_type):
                if wid not in new_in.get((version, c.weapon_type), set()) and not out.get(wid):
                    give(wid, c.name)
    SIGNATURES.clear()
    SIGNATURES.update(out)
    return out


def find_character(index, char_id):
    """The CharInfo of an id, however it was saved (a number or text), or None."""
    if not index:
        return None
    found = index.characters.get(char_id) or index.characters.get(str(char_id))
    if found is None and str(char_id).isdigit():
        found = index.characters.get(int(char_id))
    return found


def gear(index, build):
    """(weapon or None, [artifact sets]) of a logged character, a teammate or a build being filled in."""
    sets = [index.artifacts.get(build.get(k)) for k in ("artifact1", "artifact2")]
    return index.weapons.get(build.get("weapon_id")), [s for s in sets if s]


INDEX_FILE = CACHE_DIR / "index.pickle"
INDEX_FORMAT = 3  # raise it when CharInfo / WeaponInfo / ArtifactInfo / GameIndex change


def save_index(index):
    """Keep the lists as they are for the next start (load_saved_index), which then needs no downloads or parsing."""
    import unreleased

    ids = (set(unreleased.CHARACTER_IDS), set(unreleased.WEAPON_IDS), set(unreleased.ARTIFACT_IDS))
    try:
        net.save(INDEX_FILE, pickle.dumps((INDEX_FORMAT, VERSION, index, ids)))
    except OSError:
        pass  # (the next start reads the lists the long way)


def load_saved_index():
    """The lists saved by the last run of this version of the app, or None. The window opens with these, then
    reads the current ones in the background (MainWindow._check_index)."""
    import unreleased

    try:
        saved_format, version, index, ids = pickle.loads(INDEX_FILE.read_bytes())
    except Exception:  # none yet, or damaged
        return None
    if saved_format != INDEX_FORMAT or version != VERSION:
        return None
    for known, saved in zip((unreleased.CHARACTER_IDS, unreleased.WEAPON_IDS, unreleased.ARTIFACT_IDS), ids):
        known.clear()
        known.update(saved)
    SIGNATURES.clear()
    SIGNATURES.update(index.signatures)
    return index


def _changelog():
    try:
        return amber.ask("changelog", static=True)
    except Exception:  # ordering falls back to ids without it
        return {}


def fetch_index():
    import unreleased

    with ThreadPoolExecutor(5) as pool:  # (side by side: each only waits for its site)
        coming = pool.submit(unreleased.read_lists)
        chars, weapons, artifacts, log = (job.result() for job in [
            pool.submit(read) for read in (amber.characters, amber.weapons, amber.artifact_sets, _changelog)])
        coming.exception()  # (waited for; without them the lists are the released ones)
    weapon_order = _release_order(log, "weapon")
    artifact_order = _release_order(log, "reliquary")
    characters = {}
    for c in chars:
        element = c.element
        if c.beta or element not in ELEMENTS:
            continue
        name = c.name
        if c.name == "Traveler":  # one entry per twin and element; 10000005 is Aether, 10000007 is Lumine
            twin = "Lumine" if str(c.id).startswith("10000007") else "Aether"
            name = f"{twin} ({pretty(element)})"
        characters[c.id] = CharInfo(c.id, name, element, c.weapon_type, c.rarity, c.icon, c.region, c.release)
    weapon_infos = {
        w.id: WeaponInfo(w.id, w.name, w.type, w.rarity, w.icon, (weapon_order.get(w.id, 0), w.id % 100))
        for w in weapons
        if w.id < 100000
    }
    artifact_infos = {
        a.id: ArtifactInfo(
            a.id, a.name, max(a.rarity_list), a.icon, [clean(x.effect) for x in a.affix_list],
            (artifact_order.get(a.id, 0), a.id),
        )
        for a in artifacts
    }
    # unreleased characters, weapons and artifact sets (shown when the nav's Unreleased toggle is on); the app
    # works without them if that site is down
    unreleased_ids = set()
    complete = False
    try:
        # only what Project Amber actually serves as released (not its beta entries): the moment it does,
        # that copy is used instead and the Lunaris one is dropped, same id, so logged records carry over
        new_chars, new_weapons = unreleased.fetch_lists(
            {c.name for c in chars if not c.beta and c.element in ELEMENTS},
            {w.name for w in weapon_infos.values()},
            set(characters) | set(weapon_infos),
        )
        characters.update(new_chars)
        weapon_infos.update(new_weapons)
        unreleased_ids = set(new_chars) | set(new_weapons)
        try:
            new_sets = unreleased.fetch_artifacts(set(artifact_infos), {a.name for a in artifact_infos.values()})
            artifact_infos.update(new_sets)
            unreleased_ids |= set(new_sets)
            complete = bool(log)
        except Exception:
            pass
    except Exception:
        pass
    index = GameIndex(
        characters=characters,
        # Release order: the version that added it, then (for pre-3.0 items, and within a version) the
        # id's running number, which the game assigns in release order within a weapon type and rarity.
        # Six-digit ids are weapon skins (e.g. "Serpent Devourer", "Exaiphanes Blade" 390002), not weapons.
        weapons=weapon_infos,
        artifacts=artifact_infos,
        unreleased=unreleased_ids,
        signatures=_signatures(characters, weapon_infos, log),
        news=_news(log, characters),
        complete=complete,
    )
    if complete:
        save_index(index)
    return index


@lru_cache(maxsize=None)
def fetch_character_detail(char_id):
    import unreleased

    if unreleased.is_character(char_id):
        return unreleased.character_detail(char_id)
    return amber.character(char_id)


@lru_cache(maxsize=None)
def fetch_avatar_curve():
    return amber.ask("avatarCurve", static=True)


@lru_cache(maxsize=None)
def fetch_weapon_detail(weapon_id):
    import unreleased

    if unreleased.is_weapon(weapon_id):
        return unreleased.weapon_detail(weapon_id)
    return amber.weapon(weapon_id)


@lru_cache(maxsize=None)
def fetch_artifact_detail(set_id):
    import unreleased

    if unreleased.is_artifact(set_id):
        return unreleased.artifact_detail(set_id)
    return amber.artifact_set(set_id)


@lru_cache(maxsize=None)
def fetch_weapon_curve():
    return amber.ask("weaponCurve", static=True)


def weapon_max_level(detail):
    if getattr(detail, "level_stats", None):
        return max(detail.level_stats)
    return max(p.unlock_max_level for p in detail.upgrade.promotes)


def weapon_stats(detail, curve, level):
    """Base ATK and the secondary stat at a level, as {prop: value} (same math as character_stats)."""
    if getattr(detail, "level_stats", None):
        import unreleased

        return unreleased.stats_at(detail.level_stats, level)
    bonus = _ascension_bonus(detail, level)
    stats = {}
    for base in detail.upgrade.base_stats:
        if not base.prop_type or base.prop_type == "FIGHT_PROP_NONE":
            continue
        mult = curve[str(level)]["curveInfos"].get(base.growth_type, 1)
        stats[base.prop_type] = base.init_value * mult + bonus.get(base.prop_type, 0)
    return stats


BANNER_URL = "https://api.ennead.cc/mihoyo/genshin/calendar"


def refresh_index():
    """Forget every cached API response and fetch the character/weapon/artifact lists again, so new
    releases show up without waiting for the hour-long cache to run out. Images stay cached."""
    for fn in (
        fetch_character_detail, fetch_avatar_curve, fetch_weapon_detail, fetch_artifact_detail,
        fetch_weapon_curve, fetch_character_markup, fetch_weapon_markup,
    ):
        fn.cache_clear()
    import unreleased

    unreleased.clear_cache()
    amber.forget()
    try:
        (CACHE_DIR / "ambr-cache.db").unlink(missing_ok=True)  # (where earlier versions of the app kept the answers)
    except OSError:
        pass
    return fetch_index()


def fetch_banners():
    """The wishes running right now, from a public Genshin event calendar (api.ennead.cc), as a list
    of {"name", "end", "characters": [(id, rarity)], "weapons": [(id, rarity)]}, characters first."""
    import json
    import time

    data = json.loads(net.get(BANNER_URL, {"User-Agent": "RecordBook/1.0"}))
    now = time.time()
    banners = []
    for b in data.get("banners") or []:
        if not (b.get("start_time", 0) <= now <= b.get("end_time", 0)):
            continue
        banners.append({
            "name": b.get("name") or "Event Wish",
            "start": b.get("start_time") or 0,
            "end": b["end_time"],
            "characters": [(c["id"], int(c.get("rarity") or 4)) for c in b.get("characters") or []],
            "weapons": [(w["id"], int(w.get("rarity") or 4)) for w in b.get("weapons") or []],
        })
    banners.sort(key=lambda b: (not b["characters"], b["name"]))
    return banners


WISH_LIST_URL = ("https://genshin-impact.fandom.com/api.php?action=parse&page=Wish/List&prop=text&format=json")


def fetch_wish_art():
    """The current wishes' banner pictures from the Genshin wiki (Fandom's Wish/List, its newest phase), as
    [{"title", "image", "kind": 'character' / 'weapon' / 'chronicled', "date": 'YYYY-MM-DD' or ""}] in the
    wiki's order (the date is in each picture's name: when that wish started)."""
    import json

    page = json.loads(net.get(WISH_LIST_URL, {"User-Agent": "RecordBook/1.0"}, timeout=30))["parse"]["text"]["*"]
    # from the "Current" section (the page's contents table before it has headings of its own, which read as
    # phases and stopped the search before the banners); the older layout's "Event Wishes" otherwise
    start = page.find('id="Current"')
    start = start if start >= 0 else page.find("Event Wishes")
    rows = re.findall(r"<tr>(.*?)</tr>", page[start:], re.S)
    found, phases = [], 0
    for row in rows:
        if "<th colspan" in row:  # a phase's heading: the newest one comes first
            phases += 1
            if phases > 1:
                break
            continue
        for name, attrs in re.findall(r'data-image-name="([^"]+)"([^>]*)', row):
            kind = ("weapon" if name.startswith("Epitome Invocation")
                    else "chronicled" if name.startswith("Chronicled") else "character")
            src = re.search(r'data-src="([^"]+)"', attrs)
            src = src.group(1) if src else None
            if src is None:
                tag = row[:row.find(f'data-image-name="{name}"')]
                src = re.findall(r'src="(https://static[^"]+)"', tag)
                src = src[-1] if src else None
            if not src:
                continue
            image = re.sub(r"/scale-to-width-down/\d+", "/scale-to-width-down/640", html.unescape(src))
            image += "&format=original"  # PNG (the wiki otherwise sends WebP)
            title = html.unescape(re.sub(r"\s*\d{4}-\d{2}-\d{2}.*$", "", name.rsplit(".", 1)[0]))
            date = re.search(r"\d{4}-\d{2}-\d{2}", name)
            found.append({"title": title, "image": image, "kind": kind, "date": date.group(0) if date else ""})
    return found


# ---------- images ----------
_UNCHECKED_IMAGE_HOSTS = ("https://static.wikia.nocookie.net/",)


def _image_file(url):
    return IMG_DIR / (hashlib.sha1(url.encode()).hexdigest()[:20] + ".png")


_not_there = set()  # addresses with no picture, so they aren't asked for again until the app is next opened


def fetch_image(url):
    """Return image bytes from the disk cache or the web, or None if it doesn't exist."""
    if url in _not_there:
        return None
    path = _image_file(url)
    if path.exists():
        return path.read_bytes()
    headers = {"User-Agent": "RecordBook/1.0"}
    if "lunaris.moe" in url:
        headers["Referer"] = "https://gi.yatta.moe/"
    try:
        data = net.get(url, headers, timeout=30)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            _not_there.add(url)
            return None
        raise
    except urllib.error.URLError as e:
        # the wiki's picture host has served an expired certificate: for its banner pictures only (no
        # sign-in or personal data involved), read them without the certificate check
        import ssl

        if not (isinstance(e.reason, ssl.SSLCertVerificationError) and url.startswith(_UNCHECKED_IMAGE_HOSTS)):
            raise
        context = ssl.create_default_context()
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=30, context=context) as resp:
            data = resp.read()
    net.save(path, data)
    return data


# ---------- running work off the UI thread ----------
class _Bridge(QObject):
    done = Signal(object, object, object)  # callback, result, error


_pool = ThreadPoolExecutor(max_workers=6)
_bulk_pool = ThreadPoolExecutor(max_workers=4)  # database-page thumbnails, so they never delay what you're looking at
_ahead_pool = ThreadPoolExecutor(max_workers=4)  # what's about to be needed (read_ahead)
_bridge = None


def read_ahead(char_ids):
    """Download these characters' kits, side by side: reading them one after another then finds each on the disk."""
    import unreleased

    for char_id in char_ids:
        if not unreleased.is_character(char_id):
            _ahead_pool.submit(amber.ask, f"avatar/{char_id}")  # (one that fails is asked for again when it's read)


def _deliver(callback, result, error):
    try:
        callback(result, error)
    except RuntimeError as e:  # the widget that asked was closed meanwhile
        if "already deleted" not in str(e):
            raise


_held = None  # while the app starts: the work waiting for the window (see hold_background)


def hold_background():
    """The app is starting: run_async(…, after_start=True) waits for release_background()."""
    global _held
    _held = []


def release_background():
    """The window is up: start what was waiting for it."""
    global _held
    held, _held = _held or [], None
    for fn, callback, bulk in held:
        run_async(fn, callback, bulk)


def run_async(fn, callback, bulk=False, after_start=False):
    """Run fn() on a worker thread, then callback(result, error) on the UI thread. after_start: while the app
    is starting, wait until its window is up (for downloads, which would slow the window down)."""
    global _bridge
    if after_start and _held is not None:
        _held.append((fn, callback, bulk))
        return
    if _bridge is None:
        _bridge = _Bridge()
        _bridge.done.connect(_deliver)

    def work():
        try:
            result, error = fn(), None
        except Exception as e:
            result, error = None, e
        _bridge.done.emit(callback, result, error)

    (_bulk_pool if bulk else _pool).submit(work)


_pixmaps = {}  # url -> QPixmap or None
_waiting = {}  # url -> callbacks waiting for that url
_bulk_only = set()  # urls whose only pending fetch is in the slow bulk queue


_tracked = None  # while a page is being built: the images it asked for that weren't cached yet


def track_images():
    """Start recording the uncached images requested from now on; returns the set they go into.
    Call stop_tracking() when done, then when_loaded() to wait for them."""
    global _tracked
    _tracked = set()
    return _tracked


def stop_tracking():
    global _tracked
    _tracked = None


def when_loaded(urls, callback):
    """Call callback() once every url has finished loading (successfully or not)."""
    left = [url for url in urls if url not in _pixmaps]
    if not left:
        callback()
        return
    remaining = [len(left)]

    def one_done(_pm):
        remaining[0] -= 1
        if remaining[0] == 0:
            callback()

    for url in left:
        _waiting.setdefault(url, []).append(one_done)


def pending_images():
    """The pictures asked for that haven't arrived yet."""
    return list(_waiting)


def load_pixmap(url, callback, fallback=None, bulk=False):
    """Call callback(QPixmap or None) once the image is available (immediately if cached).

    bulk=True queues it behind everything else (for big thumbnail grids).
    """
    if url in _pixmaps:
        callback(_pixmaps[url])
        return
    if _tracked is not None and url:
        _tracked.add(url)
    if url in _waiting:
        _waiting[url].append(callback)
        if not bulk and url in _bulk_only:  # someone is looking at it now: jump the queue
            _bulk_only.discard(url)
            _start_fetch(url, fallback, bulk=False)
        return
    _waiting[url] = [callback]
    if bulk:
        _bulk_only.add(url)
    _start_fetch(url, fallback, bulk)


BULK_MS = 8  # how long a pass of the event loop spends on pictures that came in from the bulk queue
_bulk_done = deque()  # their deliveries still to make


def _deliver_bulk():
    """Hand over bulk pictures a few at a time: hundreds arriving together froze the window for over a second."""
    until = time.perf_counter() + BULK_MS / 1000
    while _bulk_done and time.perf_counter() < until:
        _bulk_done.popleft()()
    if _bulk_done:
        QTimer.singleShot(BULK_MS, _deliver_bulk)


def read_image(url):
    """The picture at an address as a QImage (null if it can't be read), or None if there isn't one. For a worker thread.

    A PNG (nearly all of them) is read from its file, and Qt is told it's a PNG. While Qt works out what kind of picture it
    has, it locks the others out, and with one in Python's hands it then waits for Python: with the window reading a picture
    at that moment, each waited for the other, and the app froze (now and then, as it started). QImage.fromData can't get
    into that, but nothing else runs while it decodes (up to 0.1s for a splash art): for the few of another kind."""
    data = fetch_image(url)
    if not data:
        return None
    if not data.startswith(b"\x89PNG"):
        return QImage.fromData(data)
    reader = QImageReader(str(_image_file(url)))
    reader.setAutoDetectImageFormat(False)
    reader.setFormat(b"png")
    return reader.read()


ART_SHARE = 0.56  # the tallest splash art is drawn (Home's banner, in a maximised window), as a share of the screen
_art_height = 0  # splash art is kept this tall (0: as it comes)


def fit_art(screens):
    """Keep splash art only as large as the sharpest of these screens can show it. Whole, each takes 8 MB, and there's one for every
    logged character (they're all kept, so pointing at one in the DPS Log shows them at once)."""
    global _art_height
    _art_height = round(max(s.size().height() * s.devicePixelRatio() for s in screens) * ART_SHARE)


def _fitted_art(url, image):
    if _art_height and "UI_Gacha" in url and image.height() > _art_height and image.width() * _art_height / image.height() > 700:
        return image.scaledToHeight(_art_height, Qt.SmoothTransformation)  # (a narrower one would pass for a portrait)
    return image


def _start_fetch(url, fallback, bulk):
    def fetch():
        image = read_image(url)
        if image is None and fallback:
            image = read_image(fallback)
        if image is None:
            return None
        # decoded, and turned into the format pictures are drawn in, off the UI thread (for splash art that second
        # step alone takes tens of ms)
        return image if image.isNull() else _fitted_art(url, image).convertToFormat(
            QImage.Format_ARGB32_Premultiplied if image.hasAlphaChannel() else QImage.Format_RGB32)

    def done(image, _error):
        if url in _pixmaps:  # the other queue's copy already delivered it
            return
        _bulk_only.discard(url)
        pixmap = QPixmap.fromImage(image) if image is not None and not image.isNull() else None
        _pixmaps[url] = pixmap
        for cb in _waiting.pop(url, []):
            _deliver(lambda r, e, cb=cb: cb(r), pixmap, None)

    def queued(image, error):
        _bulk_done.append(lambda: done(image, error))
        if len(_bulk_done) == 1:
            QTimer.singleShot(0, _deliver_bulk)

    run_async(fetch, queued if bulk else done, bulk=bulk)
