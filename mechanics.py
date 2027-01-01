"""Which region a character is from, and the team mechanics their kit has a part in (Moonsign, Stellar, Hexerei, Enlightened),
for the Characters page's filters.

The mechanics are read from the kits. Everyone's up to SEED_VERSION are written down here, so the filter works at once; when the
game is a version further, all kits are read again in the background, and what's found is saved."""

import re

import gamedata

KEY = "team_mechanics"  # setting: {"game": the version they were read in, "kits": {char_id: [mechanic]}}
KINDS = {  # mechanic -> (its name, what it asks of a team)
    "moonsign": ("Moonsign", "Nod-Krai: each Moonsign character raises the party's Moonsign level"),
    "stellar": ("Stellar", "Snezhnaya: their kit has a part in the Stellar reactions and Radiance"),
    "hexerei": ("Hexerei", "Stronger with 2 or more Hexerei characters in the party"),
    "enlightened": ("Enlightened", "Liyue: stronger with a Radiant Yang and a Profound Yin character in the party"),
}
_PASSIVES = {"moonsign": "Moonsign Benediction", "stellar": "Stellar Jubilee", "hexerei": "Witch's Eve Rite", "enlightened": "Enlightenment:"}
_REWORKED = {"stellar": re.compile(r"\bStellar\b"), "hexerei": re.compile(r"\bHexerei\b"), "enlightened": re.compile(r"\bAccord\b")}

SEED_VERSION = "7.3"
SEED = {
    "moonsign": "10000116 10000119 10000120 10000121 10000122 10000124 10000125 10000126 10000127 "
                "10000130",
    "stellar": "10000133 10000136 10000143 10000147 10000149 10000150 10000007-cryo 10000024 10000035 "
               "10000039 10000058 10000071 10000086 10000109 10000005-cryo",
    "hexerei": "10000020 10000022 10000029 10000031 10000038 10000041 10000043 10000123 10000128 "
               "10000129 10000131 10000132",
}

REGIONS = ["Mondstadt", "Liyue", "Inazuma", "Sumeru", "Fontaine", "Natlan", "Nod-Krai", "Snezhnaya", "Other"]
_REGION_NAMES = {"NODKRAI": "Nod-Krai", "FATUI": "Snezhnaya"}


def region(info, kinds=()):
    """One of REGIONS. kinds: the character's mechanics (an unreleased one's region isn't known, but the Enlightened are Liyue's)."""
    first = (info.region or "").split("_")[0]  # (NODKRAI_ZIBAI, SNEZHNAYA_STAR)
    name = _REGION_NAMES.get(first) or gamedata.pretty(first)
    if name in REGIONS:
        return name
    return "Liyue" if not first and "enlightened" in kinds else "Other"


def of_kit(texts, buffed):
    """The mechanics of a kit. texts, buffed: as gamedata.fetch_character_markup has them."""
    found = {kind for kind, passive in _PASSIVES.items() if any(name.startswith(passive) for name in texts)}
    words = " ".join(map(gamedata.clean, buffed.values()))
    return found | {kind for kind, pattern in _REWORKED.items() if pattern.search(words)}


def known(store):
    """{char_id: {mechanic}} as far as it's known now."""
    out = {}
    for kind, ids in SEED.items():
        for char_id in ids.split():
            out.setdefault(char_id, set()).add(kind)
    for char_id, kinds in ((store.get_setting(KEY) or {}).get("kits") or {}).items():
        out[char_id] = set(kinds) & set(KINDS)
    return out


def read_missing(store, index, done):
    """Read the kits that aren't known yet away from the window, then done()."""
    saved = store.get_setting(KEY) or {}
    kits, game = dict(saved.get("kits") or {}), index.news.get("version")
    if game and game not in (SEED_VERSION, saved.get("game")):
        todo = list(index.characters)
    else:
        todo = [i for i in index.characters if i in index.unreleased and i not in kits]
    if not todo:
        return

    def read():
        found, failed = {}, False
        for char_id in todo:
            try:
                found[char_id] = sorted(of_kit(*gamedata.fetch_character_markup(char_id)))
            except Exception:  # (another try the next time)
                failed = True
        return found, failed

    def finish(result, error):
        if error:
            return
        found, failed = result
        kits.update(found)
        store.set_setting(KEY, {"game": saved.get("game") if failed else game or saved.get("game"), "kits": kits})
        done()

    gamedata.run_async(read, finish, bulk=True, after_start=True)