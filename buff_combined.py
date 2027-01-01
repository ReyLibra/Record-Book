"""A character's buffs of one kind put together, at the constellation they're compared from and the one they're compared to.

From each line's amount (buff_totals.headline):
- an amount with several parts ("+15% ATK, +60 EM") is split, and each part counts for its own kind;
- a talent a constellation raises (C3 / C5) takes the talent's place;
- the same stat for the same people adds up (Bennett's C1 on his Burst), also when it needs something more but its text says
  it comes on top ("further decreased by 15%");
- the rest stand beside each other.
It's with everything the kit asks for going on at once. Kits whose constellations change another buff instead of adding an
amount are in BY_HAND (and BETWEEN), for as long as the kit's own amounts are the ones they were written from.
"""

import re
import zlib

import buff_totals
from buffs_data import TYPES, source_kind

_RAISES = re.compile(r" \(replaces ([NEQ])\)")
_QUILLS = " (Quills)"
_NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")
_ON_TOP = re.compile(r"\bfurther (?:in|de)creas|\badditional \d|\badditionally (?:in|de)creas|\ban additional\b", re.I)
_REACTIONS = re.compile("|".join(re.escape(r) for r in sorted(buff_totals.REACTIONS, key=len, reverse=True))
                        + r"|Lunar Reaction|[\w-]+-related reactions?|Dendro Core|Bountiful Core|\breactions?\b")
_ELEMENTS = re.compile(r"\b(?:" + "|".join(buff_totals.ELEMENTS) + r"|Elemental)\b")


def kinds_of(words, types):
    """The kinds of buff (TYPES keys) one part of an amount is; types: its line's, for what its words don't say."""
    if words[:1] not in "+-":  # (no amount of its own: "Cryo Infusion", "Cleansing counts up to 2,500 ATK")
        return set(types)
    if "CRIT" in words:
        return {"crit"}
    for stat, kind in (("ATK SPD", "spd"), ("RES shred", "res"), ("DEF shred", "defshred"), ("DEF ignored", "defshred"), ("DMG taken", "taken")):
        if stat in words:
            return {kind}
    given = re.sub(r"\([^)]*\)|\bper\b.*", "", words.split(" as ")[-1])
    if "DMG" in given or "Elevation" in given:
        named = _REACTIONS.search(given)
        out = {"reaction"} if named else {"dmg"}
        if named and "DMG Bonus" in given and _ELEMENTS.search(_REACTIONS.sub("", given)):
            out.add("dmg")  # (Yae Miko's C1: Electro and Stellar-Conduct)
        return out
    out = {kind for stat, kind in (("ATK", "atk"), ("DEF", "def"), ("Max HP", "hp"), ("EM", "em")) if re.search(rf"\b{stat}\b", given)}
    return out or set(types)


def parts_of(amount, types):
    """[(words, kinds)] an amount is made of. One that's a choice ("+50% DMG Bonus or +45% ATK") gives each kind its own options."""
    amount = _RAISES.sub("", amount)
    quills = amount.endswith(_QUILLS)
    amount = amount.removesuffix(_QUILLS)
    out = []
    for part in re.split(r", (?=[+-][\d.])", amount):
        options = re.split(r" or (?=\+)", part)
        kinds = [kinds_of(o, types) for o in options]
        if quills:  # flat damage that's used up: Quills, and Reaction when it's a reaction's
            kinds = [{"quills"} | (k & {"reaction"} & set(types)) for k in kinds]
        for kind in TYPES:
            mine = [o for o, k in zip(options, kinds) if kind in k]
            if mine:
                words = " or ".join(mine) + (_QUILLS if quills else "")
                found = next((n for n, (w, _k) in enumerate(out) if w == words), None)
                if found is None:
                    out.append((words, {kind}))
                else:
                    out[found][1].add(kind)
    return out


def _pattern(words):
    return _NUMBER.sub("#", words)


def _add(words, more):
    """Two amounts of the same stat, added up number by number."""
    numbers = iter(_NUMBER.findall(more))

    def one(m):
        total = round(float(m[0].replace(",", "")) + float(next(numbers).replace(",", "")), 3)
        return f"{total:,.3f}".rstrip("0").rstrip(".")

    return _NUMBER.sub(one, words)


def size(words):
    """What an amount is ordered by: a percentage before a flat amount, by the most it can reach."""
    top = re.search(r"(?:max|up to) \+?(\d[\d,.]*)%", words)
    first = top or re.search(r"(\d[\d,.]*)(%?)", words)
    if not first:
        return False, 0.0
    return bool(top) or first[2] == "%", float(first[1].rstrip(".,").replace(",", ""))


def _together(lines, kind):
    """The lines' amounts of a kind, put together: [words], the largest first."""
    raised = {}  # talent -> the patterns a constellation gives new amounts for
    for buff, amount in lines:
        m = _RAISES.search(amount)
        if m:
            raised.setdefault(m[1], set()).update(_pattern(w) for w, _k in parts_of(amount, buff.types))
    found = []  # [words, pattern, who, condition]
    for buff, amount in lines:
        if amount.endswith("(same as above)") or amount.startswith("Same "):
            continue
        talent = buff.source[0] if re.match(r"[NEQ]\(", buff.source) else None
        for words, kinds in parts_of(amount, buff.types):
            pattern = _pattern(words)
            if kind not in kinds or talent and pattern in raised.get(talent, ()):
                continue
            twin = next((f for f in found if f[1] == pattern and f[2] == buff.who
                         and (f[3] == buff.condition or _ON_TOP.search(buff.text))), None)
            if twin and words.startswith("+") and not re.search(r"\bper\b|\(max|up to|stack", pattern):
                twin[0] = _add(twin[0], words)
            elif not any(f[0] == words for f in found):
                found.append([words, pattern, buff.who, buff.condition])
    return sorted((f[0] for f in found), key=size, reverse=True)


def level(source):
    """The constellation a source takes: 0 for a talent or passive."""
    return int(source[1:]) if source_kind(source) == "constellation" else 0


class Combined:
    """A character's buffs of one kind: what they come to at the first constellation and at the last, and the lines they come from."""

    def __init__(self, first, last, lines):
        self.first, self.last, self.lines = first, last, lines
        self.grows = first != last  # the constellations from one to the other add to it


def _by_hand_at(name, kind, at):
    """A total by hand at a constellation."""
    none, every, sources = BY_HAND[name][kind]
    steps = {0: none, **BETWEEN.get(name, {}).get(kind, {})}
    steps[max(map(level, sources))] = every  # (from the last one that changes it)
    words = steps[max(n for n in steps if n <= at)]
    return [words] if words else []


def combine(lines, name="", first=0, last=6):
    """{kind: Combined} for a character's lines: [(buff, its amount)], from one constellation to another."""
    name = re.sub(r"^Lumine \(", "Aether (", name)
    sources = {b.source for b, _a in lines}
    out = {}
    for kind in TYPES:
        by_hand = BY_HAND.get(name, {}).get(kind)
        needs = set(by_hand[2]) if by_hand else set()
        mine = [x for x in lines if x[0].source in needs and kind in x[0].types | _kinds(x)
                or any(kind in kinds for _w, kinds in parts_of(x[1], x[0].types)) or x[0].source in needs and _lifts(x[1])]
        if not mine:
            continue
        if by_hand and needs <= sources and WRITTEN_FROM.get(name, {}).get(kind) == written_from(mine, needs):
            totals = [_by_hand_at(name, kind, at) for at in (first, last)]
        else:  # (or a filter leaves some of its lines out, or the kit has changed)
            totals = [_together([x for x in lines if level(x[0].source) <= at], kind) for at in (first, last)]
        if any(totals):
            out[kind] = Combined(*totals, [x for x in mine if level(x[0].source) <= last])
    return out


def written_from(lines, sources):
    """A number for the amounts a total by hand was written from: another one once the game changes any of them."""
    return zlib.crc32("|".join(sorted(f"{b.source} {amount}" for b, amount in lines if b.source in sources)).encode())


def _kinds(line):
    return {kind for _w, kinds in parts_of(line[1], line[0].types) for kind in kinds}


def _lifts(amount):
    """Whether a line has no amount of its own, only what it does to another."""
    return not amount.startswith("+")


# {character: {kind: (at C0, with all of the constellations that change it, the sources that go into it)}}
BY_HAND = {
    "Aino": {"reaction": ("", "+35% Electro-Charged, Bloom & Lunar reaction DMG", ("C6",))},
    "Albedo": {"dmg": ("+4% DMG Bonus per 1,000 DEF (up to 12%; Hexerei characters: 30%)",
                       "+4% DMG Bonus per 1,000 DEF (up to 12%; Hexerei characters: 30%), +17% DMG Bonus, +30% Plunging Attack DMG",
                       ("Hexerei", "C4", "C6"))},
    "Alyosha": {"atk": ("+21.2% ATK", "+50% ATK (25% per stack, 2 stacks)", ("E(10)", "C2", "C3"))},
    "Anastasya": {"crit": ("+12% CRIT DMG", "+50% Stellar Glimmer CRIT DMG, +15.6% CRIT DMG", ("A1", "C2", "C4")),
                  "atk": ("", "+19.5% ATK (Cryo characters)", ("C1", "C4")),
                  "em": ("", "+78 EM (characters who aren't Cryo)", ("C1", "C4")),
                  "dmg": ("", "", ("C4",)),  # (Accolades raise no DMG Bonus)
                  "reaction": ("+30% Stellar Glimmer DMG, +14% Stellar-Conduct & Stellar Swirl Base DMG",
                               "+35.4% Stellar Glimmer DMG, +15% Stellar Glimmer DMG Elevation, +14% Stellar-Conduct & Stellar Swirl Base DMG",
                               ("Q(10)", "Stellar", "C2", "C3", "C6"))},
    "Danica": {"atk": ("+10% of ATK as ATK (up to 400 ATK)", "+11.8% of ATK as ATK (up to 472 ATK), doubled by C1", ("Q(10)", "C1", "C3"))},
    "Durin": {"res": ("+35% Pyro & corresponding Elemental RES shred (20% without Hexerei)",) * 2 + (("A1", "Hexerei"),)},
    "Fischl": {"atk": ("+22.5% ATK", "+45% ATK", ("Hexerei", "C6")), "em": ("+90 EM", "+180 EM", ("Hexerei", "C6"))},
    "Furina": {"dmg": ("+0.25% DMG Bonus per Fanfare (max +75%)", "+0.31% DMG Bonus per Fanfare (max +124%)", ("Q(10)", "C2", "C3"))},
    "Ifa": {"dmg": ("", "", ("C2",)),  # (it's the reactions')
            "reaction": ("+1.5% Swirl & Electro-Charged DMG, +0.2% Lunar-Charged & Stellar Swirl DMG per Rescue Essentials point",
                         "The same, with 4 more Rescue Essentials points per Nightsoul point above 60", ("A1", "C2"))},
    "Illuga": {"dmg": ("", "", ("Q(10)", "C3")),  # (Quills)
               "quills": ("+84.5% of EM as Geo DMG or +430.7% of EM as Lunar-Crystallize DMG (Quills)",
                          "+95.4% of EM as Geo DMG or +504.1% of EM as Lunar-Crystallize DMG (Quills)", ("Q(10)", "A4", "C3")),
               "reaction": ("+430.7% of EM as Lunar-Crystallize DMG (Quills)", "+504.1% of EM as Lunar-Crystallize DMG (Quills)",
                            ("Q(10)", "A4", "C3")),
               "crit": ("+10% Geo CRIT DMG, +5% Geo CRIT Rate", "+30% Geo CRIT DMG, +10% Geo CRIT Rate", ("A1", "C6")),
               "em": ("+50 EM", "+80 EM", ("A1", "C6"))},
    "Mavuika": {"defshred": ("", "+20% DEF shred", ("C2", "C6"))},  # (one or the other: on foot, or on the Flamestrider)
    "Mika": {"dmg": ("+30% Physical DMG Bonus (3 stacks)", "+40% Physical DMG Bonus (4 stacks)", ("A1", "C6"))},
    "Mitya": {"em": ("+30 EM per Gradient Beacon", "+30 EM per Gradient Beacon, +123 EM (Overloaded: +234 EM)", ("A1", "C2"))},
    "Mona": {"reaction": ("+5% Vaporize DMG per stack", "+15% Hydro-related reaction DMG (off-field: 24%), +5% Vaporize DMG per stack",
                          ("Hexerei", "C1"))},
    "Nicole": {"atk": ("+15% of ATK as ATK (up to 600 ATK), +300 Flat ATK (on the field)",
                       "+17.7% of ATK as ATK (up to 708 ATK), +600 Flat ATK (off the field: 300)", ("E(10)", "A1", "C2", "C3")),
               "quills": ("+300% of ATK as Arcane Projection DMG (Hexerei) (Quills)",
                          "+300% of ATK as Arcane Projection DMG (Hexerei), +70% of ATK as DMG (Quills)", ("Hexerei", "C4"))},
    "Odette": {"reaction": ("+60% Stellar Glimmer DMG (4 stacks), +14% Stellar-Conduct & Stellar Swirl Base DMG",
                            "+90% Stellar Glimmer DMG (6 stacks), +25% Stellar Glimmer DMG Elevation, +14% Stellar-Conduct & Stellar Swirl Base DMG",
                            ("A1", "Stellar", "C1", "C6")),
               "atk": ("", "+42% ATK (7% per stack, 6 stacks)", ("C1", "C2"))},
    "Pingmo": {"dmg": ("+131.33% of ATK as Normal, Charged & Plunging Attack DMG, +87.55% of ATK as off-field Skill & Burst DMG, "
                       "+40% Elemental DMG Bonus (max)",
                       "+248.06% of ATK as Normal, Charged & Plunging Attack DMG, +165.38% of ATK as off-field Skill & Burst DMG, "
                       "+40% Elemental DMG Bonus (max)", ("E(10)", "Q(10)", "A4", "C1", "C2", "C3")),
               "crit": ("", "+100% CRIT DMG", ("C6",))},
    "Sigewinne": {"dmg": ("+80 Flat Skill DMG per 1,000 Max HP (up to 2,800)", "+100 Flat Skill DMG per 1,000 Max HP (up to 3,500)", ("A1", "C1"))},
    "Sucrose": {"dmg": ("+5.71% DMG Bonus (Hexerei characters: 7.14% more)",
                        "+20% Elemental DMG Bonus, +5.71% DMG Bonus (Hexerei characters: 8.57% and 7.14% more)", ("Hexerei", "C6"))},
    "Valeriy": {"crit": ("", "+40% Stellar-Conduct CRIT DMG, +10% Electro CRIT Rate", ("C6",))},
    "Xianyun": {"quills": ("+200% of ATK as Plunging Attack DMG (up to 9,000) (Quills)", "+400% of ATK as Plunging Attack DMG (up to 18,000) (Quills)",
                           ("A4", "C2"))},
    "Yun Jin": {"dmg": ("", "+15% Normal Attack DMG", ("C2",)),  # (A4 is part of the Quills)
                "quills": ("+69.5% of DEF as Normal Attack DMG (4 Elemental Types) (Quills)",
                           "+79.5% of DEF as Normal Attack DMG (4 Elemental Types) (Quills)", ("Q(10)", "A4", "C3"))},
}

# {character: {kind: {constellation: the total from it on}}}, where more than one constellation changes a total above
BETWEEN = {
    "Albedo": {"dmg": {4: "+4% DMG Bonus per 1,000 DEF (up to 12%; Hexerei characters: 30%), +30% Plunging Attack DMG"}},
    "Alyosha": {"atk": {2: "+42.4% ATK (21.2% per stack, 2 stacks)"}},
    "Anastasya": {"crit": {2: "+50% Stellar Glimmer CRIT DMG, +12% CRIT DMG"},
                  "atk": {1: "+15% ATK (Cryo characters)"},
                  "em": {1: "+60 EM (characters who aren't Cryo)"},
                  "reaction": {2: "+30% Stellar Glimmer DMG, +5% Stellar Glimmer DMG Elevation, +14% Stellar-Conduct & Stellar Swirl Base DMG",
                               3: "+35.4% Stellar Glimmer DMG, +5% Stellar Glimmer DMG Elevation, +14% Stellar-Conduct & Stellar Swirl Base DMG"}},
    "Danica": {"atk": {1: "+10% of ATK as ATK (up to 400 ATK), doubled by C1"}},
    "Furina": {"dmg": {1: "+0.25% DMG Bonus per Fanfare (max +100%)"}},  # (C1: up to 400 Fanfare)
    "Mavuika": {"defshred": {2: "+20% DEF shred"}},
    "Nicole": {"atk": {2: "+15% of ATK as ATK (up to 600 ATK), +600 Flat ATK (off the field: 300)"}},
    "Odette": {"reaction": {1: "+90% Stellar Glimmer DMG (6 stacks), +14% Stellar-Conduct & Stellar Swirl Base DMG"},
               "atk": {1: ""}},  # (its stacks give no ATK yet)
    "Pingmo": {"dmg": {1: "+131.33% of ATK as Normal, Charged & Plunging Attack DMG, +87.55% of ATK as off-field Skill & Burst DMG, "
                          "+40% Elemental DMG Bonus (max)",
                       2: "+210.13% of ATK as Normal, Charged & Plunging Attack DMG, +140.08% of ATK as off-field Skill & Burst DMG, "
                          "+40% Elemental DMG Bonus (max)"}},
}

# {character: {kind: written_from() when the total above was checked}}
WRITTEN_FROM = {
    "Aino": {"reaction": 3339666113},
    "Albedo": {"dmg": 3032805419},
    "Alyosha": {"atk": 2462751644},
    "Anastasya": {"crit": 2938787775, "atk": 3442932035, "em": 3442932035, "dmg": 2379681662, "reaction": 491731605},
    "Danica": {"atk": 1063516088},
    "Durin": {"res": 1979052749},
    "Fischl": {"atk": 1902542107, "em": 752355858},
    "Furina": {"dmg": 142433356},
    "Ifa": {"dmg": 2877024924, "reaction": 2345466131},
    "Illuga": {"dmg": 1946823929, "quills": 502728688, "reaction": 1704696348, "crit": 3601645727, "em": 3687585491},
    "Mavuika": {"defshred": 2460462489},
    "Mika": {"dmg": 3244131419},
    "Mitya": {"em": 1198677691},
    "Mona": {"reaction": 1844500753},
    "Nicole": {"atk": 2589254858, "quills": 2083801928},
    "Odette": {"reaction": 356910808, "atk": 511014746},
    "Pingmo": {"dmg": 521287185, "crit": 777584002},
    "Sigewinne": {"dmg": 550026906},
    "Sucrose": {"dmg": 1522634575},
    "Valeriy": {"crit": 2375609333},
    "Xianyun": {"quills": 1128105882},
    "Yun Jin": {"dmg": 1744018411, "quills": 1074771577},
}
