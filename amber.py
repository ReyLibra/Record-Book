"""Project Amber's game data (gi.yatta.moe): its answers, kept on disk for an hour, in the shapes the app reads.

Everything here blocks; gamedata.py asks it from worker threads."""

import json
import re
import threading
import time
import urllib.error
from datetime import datetime
from types import SimpleNamespace as NS

import net
from app_info import APP_DIR

API = "https://gi.yatta.moe/api/v2/"
ASSETS = "https://gi.yatta.moe/assets/UI/"
DIR = APP_DIR / ".cache" / "api"
MAX_AGE = 3600
ELEMENTS = {"Wind": "ANEMO", "Rock": "GEO", "Electric": "ELECTRO", "Fire": "PYRO", "Water": "HYDRO", "Ice": "CRYO", "Grass": "DENDRO"}
_TAGS = re.compile(r"<.*?>|\{SPRITE_PRESET#[^\}]+\}|\{/?LINK(?:#[^\}]+)?\}")
_locks = {}  # path -> its lock: what two threads want at once is downloaded once


class Incomplete(Exception):
    """Something is missing from an answer, as with brand new entries."""


# ---------- answers ----------
def ask(path, static=False):
    """The answer for a path ("avatar/10000046"). An old one does when the site can't be reached."""
    name = ("static_" if static else "") + path.replace("/", "_")
    file = DIR / f"{name}.json"
    with _locks.setdefault(name, threading.Lock()):
        try:
            if time.time() - file.stat().st_mtime < MAX_AGE:
                return json.loads(file.read_bytes())["data"]
        except (OSError, ValueError, KeyError):
            pass  # none yet, or damaged
        try:
            # (the version of the data is part of the address: without it, an old answer can come from along the way)
            version = "" if path == "version" else f"?vh={ask('version', static=True)['vh']}"
            data = net.get(f"{API}{'static' if static else 'en'}/{path}{version}", {"User-Agent": "RecordBook/1.0"}, timeout=30)
            answer = json.loads(data)
        except urllib.error.HTTPError as e:
            if e.code == 404:
                raise
            return _old(file)
        except (OSError, ValueError):
            return _old(file)
        if answer.get("data") is None:
            raise Incomplete(path)
        net.save(file, data)
        return answer["data"]


def _old(file):
    """The last answer, inside an except: without one, the error goes on."""
    try:
        return json.loads(file.read_bytes())["data"]
    except (OSError, ValueError, KeyError):
        pass
    raise  # noqa: PLE0704


def forget():
    """Have everything read again."""
    for file in DIR.glob("*.json"):
        try:
            file.unlink()
        except OSError:  # (being read)
            pass


# ---------- shapes ----------
def _text(text):
    return _TAGS.sub("", str(text)).replace("\\n", "\n")


def _each(entries, make):
    """The entries in our shape, without any that lack something."""
    out = []
    for entry in entries.values():
        try:
            out.append(make(entry))
        except (KeyError, TypeError, ValueError):
            pass
    return out


def _whole(path, make):
    data = ask(path)
    try:
        return make(data)
    except (KeyError, TypeError, ValueError, AttributeError, IndexError) as e:
        raise Incomplete(path) from e


def _day(seconds):
    return datetime.fromtimestamp(seconds) if seconds is not None else None


def characters():
    return _each(ask("avatar")["items"], lambda c: NS(
        id=str(c["id"]), name=_text(c["name"]), element=ELEMENTS[c["element"]] if c["element"] else "NONE", weapon_type=c["weaponType"],
        rarity=int(c["rank"]), icon=f"{ASSETS}{c['icon']}.png", region=str(c["region"]), release=_day(c.get("release")),
        beta=bool(c.get("beta"))))


def weapons():
    return _each(ask("weapon")["items"], lambda w: NS(
        id=int(w["id"]), name=_text(w["name"]), type=w["type"], rarity=int(w["rank"]), icon=f"{ASSETS}{w['icon']}.png"))


def artifact_sets():
    return _each(ask("reliquary")["items"], lambda a: NS(
        id=int(a["id"]), name=_text(a["name"]), rarity_list=[int(n) for n in a["levelList"]],
        affix_list=[NS(id=str(k), effect=str(v)) for k, v in a["affixList"].items()], icon=f"{ASSETS}reliquary/{a['icon']}.png"))


def _upgrade(raw):
    """How the stats grow, of a character or a weapon."""
    return NS(
        base_stats=[NS(prop_type=s.get("propType"), init_value=float(s["initValue"]), growth_type=str(s["type"])) for s in raw["prop"]],
        promotes=[NS(promote_level=int(p["promoteLevel"]), unlock_max_level=int(p["unlockMaxLevel"]),
                     add_stats=None if p.get("addProps") is None else [NS(id=k, value=float(v)) for k, v in p["addProps"].items()])
                  for p in raw["promote"]])


def _talent(raw):
    upgrades, cooldown, cost = raw.get("promote"), raw.get("cooldown"), raw.get("cost")
    return NS(
        name=_text(raw["name"]), description=_text(raw["description"]), icon=f"{ASSETS}{raw['icon']}.png",
        upgrades=None if upgrades is None else [
            NS(level=int(u["level"]), description=[str(line) for line in u["description"]], params=u["params"]) for u in upgrades.values()],
        cooldown=None if cooldown is None else float(cooldown), cost=None if cost is None else int(cost))


def character(char_id):
    def make(raw):
        about, (month, day) = raw["fetter"], raw["birthday"][:2]
        return NS(
            id=str(raw["id"]), name=_text(raw["name"]), region=str(raw["region"]), release=_day(raw.get("release")),
            birthday=NS(month=int(month), day=int(day)), special_stat=str(raw["specialProp"]), upgrade=_upgrade(raw["upgrade"]),
            info=NS(title=_text(about["title"]), detail=str(about["detail"]), constellation=str(about["constellation"]),
                    native=str(about["native"]), cv=[NS(lang=lang, va=str(va)) for lang, va in about["cv"].items()]),
            talents=[_talent(t) for t in raw["talent"].values()],
            constellations=[NS(name=_text(c["name"]), description=_text(c["description"]), icon=f"{ASSETS}{c['icon']}.png")
                            for c in (raw["constellation"] or {}).values()])

    return _whole(f"avatar/{char_id}", make)


def weapon(weapon_id):
    def make(raw):
        affix = next(iter(raw["affix"].values())) if raw["affix"] is not None else None
        return NS(
            id=int(raw["id"]), rarity=int(raw["rank"]), type=raw["type"], name=_text(raw["name"]), description=_text(raw["description"]),
            icon=f"{ASSETS}{raw['icon']}.png", upgrade=_upgrade(raw["upgrade"]),
            affix=affix and NS(name=_text(affix["name"]),
                               upgrades=[NS(level=int(k), description=_text(v)) for k, v in affix["upgrade"].items()]))

    return _whole(f"weapon/{int(weapon_id)}", make)


def artifact_set(set_id):
    return _whole(f"reliquary/{int(set_id)}", lambda raw: NS(
        id=int(raw["id"]), name=_text(raw["name"]), rarity_list=[int(n) for n in raw["levelList"]],
        affix_list=[NS(id=str(k), effect=str(v)) for k, v in raw["affixList"].items()], icon=f"{ASSETS}reliquary/{raw['icon']}.png",
        artifacts=[NS(pos=pos, name=_text(p["name"]), description=_text(p["description"]), icon=f"{ASSETS}reliquary/{p['icon']}.png")
                   for pos, p in raw["suit"].items()]))
