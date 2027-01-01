"""What one build of the game changes from another: talents, constellations, weapon effects and artifact sets, word by word,
and the team buffs Liyue's Enlightenment brings. For the What's New page.

Both builds are read from Lunaris (unreleased.py), which keeps every version, so the two are written the same way and only
real changes differ. That's a few hundred small files, so what's found is saved and read once per build."""

import difflib
import itertools
import json
import re
import threading
import urllib.error
from concurrent.futures import ThreadPoolExecutor

import gamedata
import net
import unreleased

FORMAT = 2  # raise it when what's saved, or TEAM_BUFFS, changes
AT_LEVEL = 10  # the talent level whose numbers are compared
THREADS = 6
_one_at_a_time = threading.Lock()  # (two pages can ask for the same build: the second finds it saved)

_SLOTS = {"Normal Attack": "Normal Attack", "Elemental Skill": "Skill", "Elemental Burst": "Burst",
          "1st Ascension Passive": "A1", "4th Ascension Passive": "A4"}

# Who gives the team what through Enlightenment, or gives more since it came: {character: [(where in the kit, its tag, what the
# text says, what that gives, who gets it)]}. The numbers come from the text, and a line whose text isn't there is left out,
# so this keeps up with the test builds.
ENLIGHTENED = "Enlightened"
TEAM_BUFFS = {
    "10000030": [  # Zhongli
        ("p4", "Accord", r"All Elemental and Physical RES by [\d.]+% for every 1,000 points of Zhongli's Max HP \(Max ([\d.]+%)\)",
         "Up to +{0} shred of every RES", "Enemies"),
        ("p4", "Grand Accord", r"all other Enlightened characters in the party is increased by (\d+%)", "+{0} Max HP", ENLIGHTENED),
        ("const2", "C2", r"Accord:.*Lithic Unity deal (\d+%) increased DMG", "+{0} DMG near a Stone Stele (Accord)", "Active"),
        ("const6", "C6", r"Accord:.*gain (\d+%) CRIT DMG", "+{0} CRIT DMG near a Stone Stele (Accord)", "Active"),
    ],
    "10000037": [  # Ganyu
        ("p2", "A4", r"grants a (\d+%) Cryo DMG Bonus to all party members", "+{0} Cryo DMG Bonus in her Burst", "Team"),
        ("p2", "A4", r"all Enlightened characters gain a (\d+%) Elemental DMG Bonus", "+{0} Elemental DMG Bonus", ENLIGHTENED),
    ],
    "10000042": [  # Keqing
        ("const4", "C4", r"All Enlightened party members' Elemental Skill and Elemental Burst DMG is increased by (\d+%)",
         "+{0} Skill & Burst DMG (Accord)", ENLIGHTENED),
    ],
    "10000046": [  # Hu Tao
        ("p1", "A1", r"CRIT Rate increased by (\d+%).*All Enlightened party members also gain", "+{0} CRIT Rate during her Skill too",
         ENLIGHTENED),
    ],
    "10000060": [  # Yelan
        ("p2", "A4", r"Accord:.*while off-field at (\d+%) effectiveness", "Her DMG bonus off-field, at {0} (Accord)", "Team"),
        ("const1", "C1", r"party members' Elemental Mastery is increased by (\d+)", "+{0} EM", "Team"),
        ("const2", "C2", r"Adapt With Ease and its cap increase by \d+%\. Both can be increased to a max of (\d+%)",
         "Her A4 DMG bonus grows by up to {0} (Accord)", "Active"),
        ("const4", "C4", r"maximum increase of (\d+%) Max HP", "Up to +{0} Max HP", "Team"),
    ],
    "10000063": [  # Shenhe
        ("p4", "Accord", r"Enlightened characters also trigger Icy Quills when .* deals Hydro DMG", "Icy Quills also work on Hydro DMG",
         ENLIGHTENED),
        ("p2", "A4", r"Press: Normal Attack, Charged Attack, Plunging Attack, Elemental Skill, and Elemental Burst DMG increases by (\d+%)",
         "+{0} DMG with every kind of attack", "Team"),
        ("const1", "C1", r"triggered an additional (\d+)/(\d+) times", "Icy Quills trigger {0} (tap) or {1} (hold) more times", "Team"),
        ("const2", "C2", r"Accord:.*Elemental Bursts increases by (\d+%)", "+{0} DMG with every kind of attack (Accord)", "Team"),
        ("const6", "C6", r"Icy Quill's effects also gain (\d+%) CRIT DMG", "+{0} CRIT DMG on Icy Quill hits (Accord)", "Team"),
    ],
    "10000093": [  # Xianyun
        ("p1", "A1", r"CRIT Rate and CRIT DMG to increase by [\d%/]*/(\d+%) and [\d%/]*/(\d+%)",
         "Plunging: up to +{0} CRIT Rate, +{1} CRIT DMG", "Team"),
        ("p4", "Grand Accord", r"decrease the Elemental RES of opponents by (\d+%)", "+{0} RES shred (active element)", "Enemies"),
        ("const2", "C2", r"ATK of other Enlightened party members increases by (\d+%)", "+{0} ATK after her Skill (Accord)", ENLIGHTENED),
        ("const6", "C6", r"Accord:.*decrease opponents' DEF by (\d+%)", "+{0} DEF shred (Accord)", "Enemies"),
    ],
    "10000142": [  # Pingmo
        ("p4", "Accord", r"grant other Enlightened party members an identical number of Cleansing", "The same Cleansing stacks she gains",
         ENLIGHTENED),
        ("p4", "Grand Accord", r"all Enlightened party members gain (\d+%) ATK", "+{0} ATK", ENLIGHTENED),
    ],
    "10000144": [  # Qingping
        ("p4", "Grand Accord", r"other Enlightened party members will obtain (\d+%) of their effects",
         "{0} of her stacking DMG, CRIT Rate and Energy Recharge buffs", ENLIGHTENED),
    ],
}


# ---------- reading ----------
def _read(path):
    """A file of Lunaris', not kept in memory (these are large)."""
    return json.loads(net.get(unreleased.BASE + path, unreleased._HEADERS))


def _plain(text):
    return re.sub(r"\s+", " ", gamedata.clean(re.sub(r"\{/?LINK[^}]*\}", "", text or ""))).strip()


def _parts(raw):
    """[(key, tag, the talent or constellation)] of a character's kit."""
    levelled = [(k, raw["skills"][k]) for k in ("normalattack", "elementalskill", "elementalburst")
                if isinstance((raw.get("skills") or {}).get(k), dict)]
    passives = [(k, p) for k, p in sorted((raw.get("passives") or {}).items()) if isinstance(p, dict) and p.get("name")]
    labels = gamedata.talent_labels([unreleased._talent(s, True) for _k, s in levelled]
                                    + [unreleased._talent(p, False) for _k, p in passives])
    out = []
    for (key, part), name in zip(levelled + passives, labels):
        tag = "Enlightenment" if part["name"].startswith("Enlightenment:") else _SLOTS.get(name, "Passive")
        out.append((key, tag, part))
    cons = (raw.get("constellations") or {}).items()
    return out + [(k, f"C{re.sub(r'[^0-9]', '', k)}", c) for k, c in sorted(cons) if isinstance(c, dict)]


def _numbers(part):
    """{what: its amount} of a talent's table."""
    return {k: v[min(AT_LEVEL, len(v)) - 1] for k, v in (part.get("multipliers") or {}).items() if isinstance(v, list) and v}


def _change(tag, name, old, new, rows=()):
    """One change, or None if it's the same (a capital letter isn't a change)."""
    if _plain(old).lower() == _plain(new).lower() and not rows:
        return None
    return {"tag": tag, "name": gamedata.clean(name), "old": old or "", "new": new or "", "rows": list(rows)}


def _character(old, new):
    before = {key: part for key, _tag, part in _parts(old)}
    out = []
    for key, tag, part in _parts(new):
        was = before.get(key) or {}
        a, b = _numbers(was), _numbers(part)
        rows = [[k, a.get(k, ""), b.get(k, "")] for k in dict.fromkeys([*a, *b]) if a.get(k) != b.get(k)] if was else []
        out.append(_change(tag, part.get("name") or "", was.get("description"), part.get("description"), rows))
    return [c for c in out if c]


def _weapon(old, new):
    a, b = ((x.get("passive") or {}) for x in (old, new))
    texts = [((x.get("refinements") or {}).get("1") or {}).get("description") for x in (a, b)]
    return [c for c in [_change("Refinement 1", b.get("name") or "Effect", *texts)] if c]


def _artifact(old, new):
    a, b = (((x.get("info") or {}).get("setBonuses") or {}) for x in (old, new))
    return [c for k in sorted(b) if (c := _change(re.sub(r"\D", "", k) + "-piece", "Set bonus", (a.get(k) or {}).get("description"),
                                                  b[k].get("description")))]


def _team_buffs(char_id, raw):
    parts = {key: _plain(part.get("description")) for key, _tag, part in _parts(raw)}
    out = []
    for key, tag, says, gives, who in TEAM_BUFFS.get(char_id, ()):
        found = re.search(says, parts.get(key, ""))
        if found:
            out.append([tag, gives.format(*found.groups()), who])
    return out


# ---------- comparing ----------
def _compare(old, new, ids):
    """ids: only these characters (what a version is known to have changed), or None for everyone and everything."""
    now = _read(f"{new}/charlist.json")
    before = set(_read(f"{old}/charlist.json"))
    jobs = [("char", i, i in before) for i in now if ids is None or i in ids]
    if ids is None:
        kept = {"QUALITY_ORANGE", "QUALITY_PURPLE"}
        for kind in ("weapon", "artifact"):
            lists = [_read(f"{version}/{kind}list.json") for version in (old, new)]
            jobs += [(kind, i, True) for i, x in lists[1].items() if i in lists[0] and x.get("qualityType") in kept]
    check = {"char": _character, "weapon": _weapon, "artifact": _artifact}

    def one(job):
        kind, item_id, was_there = job
        try:
            b = _read(f"{new}/en/{kind}/{item_id}.json")
            a = _read(f"{old}/en/{kind}/{item_id}.json") if was_there else None
        except urllib.error.HTTPError:  # (listed, but there's nothing about it)
            return None
        changes = check[kind](a, b) if a else []
        if kind != "char" or not (changes or a is None):
            return kind, item_id, changes, None, [], []
        enlightened = any(tag == "Enlightenment" for _k, tag, _p in _parts(b))
        links = [[f"N{h.get('id')}", h.get("name") or "", h.get("description") or ""] for h in b.get("hyperlinks") or []]
        return kind, item_id, changes, enlightened, _team_buffs(item_id, b), links

    with ThreadPoolExecutor(THREADS) as pool:
        found = [x for x in pool.map(one, jobs) if x]
    return {
        "old": old, "new": new,
        "changed": [[kind, i, changes] for kind, i, changes, *_ in found if changes],
        "buffs": {i: buffs for _k, i, _c, enlightened, buffs, _l in found if enlightened and buffs},
        "alone": [i for _k, i, _c, enlightened, buffs, _l in found if enlightened and not buffs],
        "terms": {key: [name, text] for *_, links in found for key, name, text in links},
    }


def load(old, new=None, ids=None):
    """What build `new` (None: the newest there is) changes from `old`, or None when they're the same build. Blocks."""
    with _one_at_a_time:
        return _load(old, new, ids)


def _load(old, new, ids):
    new = new or unreleased._version()
    if old == new:
        return None
    file = gamedata.CACHE_DIR / f"changes-{'all' if ids is None else 'version'}.json"  # (the last one only)
    key = [FORMAT, old, new, sorted(ids) if ids is not None else None]
    try:
        saved = json.loads(file.read_text(encoding="utf-8"))
        found = saved["found"] if saved["key"] == key else None
    except (OSError, ValueError, KeyError):
        found = None
    if found is None:
        found = _compare(old, new, ids)
        try:
            file.write_text(json.dumps({"key": key, "found": found}, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass
    for term, (name, text) in found["terms"].items():  # (explained on hover)
        gamedata.GLOSSARY.setdefault(term, (gamedata.clean(name or term), text, "Game glossary"))
    return found


# ---------- showing ----------
_SPLIT = re.compile(r"(<[^>]+>|\s+)")
KEPT_LINES = 4  # a text of up to this many lines is shown whole; a longer one only around what changed


def _lines(text):
    """The lines of a text, without the story in italics under it."""
    text = re.sub(r"<i>.*?</i>", "", gamedata.resolve_layout(text or "").replace("\\n", "\n"), flags=re.S)
    return [line for line in text.split("\n") if _plain(line)]


def _shorten(old, new):
    """Both texts' lines without the long unchanged stretches."""
    match = difflib.SequenceMatcher(None, [_plain(x).lower() for x in old], [_plain(x).lower() for x in new], autojunk=False)
    if max(len(old), len(new)) <= KEPT_LINES:
        return old, new
    sides, blocks = ([], []), match.get_opcodes()
    for n, (what, a0, a1, b0, b1) in enumerate(blocks):
        for side, lines in zip(sides, (old[a0:a1], new[b0:b1])):
            if what == "equal":  # the line before a change says what it's about
                lines = (["…"] if len(lines) > 1 else []) + lines[-1:] if n < len(blocks) - 1 else ["…"]
            side += lines
    return sides


def _mark(tokens, flags, color):
    """The HTML again, with the flagged words on a colour, and the spaces between two of them."""
    words = [n for n, t in enumerate(tokens) if not t.isspace() and not t.startswith("<")]
    flags = list(flags)
    for one, other in zip(words, words[1:]):
        if flags[one] and flags[other]:
            for n in range(one + 1, other):
                flags[n] = tokens[n].isspace()
    out = []
    for flag, group in itertools.groupby(zip(tokens, flags), key=lambda x: x[1]):
        text = "".join(token for token, _flag in group)
        out.append(f"<span style='background-color:{color}'>{text}</span>" if flag else text)
    return "".join(out)


def side_by_side(old, new, gone, added):
    """(old, new) as HTML, with the words that went on the colour `gone`, and the ones that came on `added`."""
    texts = [gamedata.rich_html("\n".join(lines)) for lines in _shorten(_lines(old), _lines(new))]
    tokens = [[t for t in _SPLIT.split(text) if t] for text in texts]
    places = [[n for n, t in enumerate(side) if not t.isspace() and not t.startswith("<")] for side in tokens]
    words = [[side[n].lower() for n in at] for side, at in zip(tokens, places)]
    flags = [[False] * len(side) for side in tokens]
    blocks = difflib.SequenceMatcher(None, *words, autojunk=False).get_opcodes()
    for n, (what, a0, a1, b0, b1) in enumerate(blocks):
        # (a word or two the same between two changes is chance: marked along, it's easier to read)
        if what == "equal" and not (0 < n < len(blocks) - 1 and a1 - a0 <= 2):
            continue
        for side, first, last in ((0, a0, a1), (1, b0, b1)):
            for at in places[side][first:last]:
                flags[side][at] = tokens[side][at] != "…"
    return tuple(_mark(t, f, c) for t, f, c in zip(tokens, flags, (gone, added)))
