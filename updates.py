"""Newer versions of Record Book: what's on its GitHub page, downloading it, and putting it in the place of this one.

Nothing is installed unless it came from that page and is exactly the file GitHub has there (by its fingerprint). Windows lets a
program that's running be renamed, so the new exe takes the old one's place without any helper: the old one stays beside it as
"Record Book.old.exe" until the new one has opened."""

import hashlib
import json
import os
import re
import shutil
import sqlite3
import sys
import threading
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from typing import NamedTuple

from PySide6.QtCore import QObject, QTimer, Signal

import gamedata
import net
from app_info import APP_DIR, VERSION

REPO = "ReyLibra/Record-Book"
LATEST = f"https://api.github.com/repos/{REPO}/releases/latest"
FILES = f"https://github.com/{REPO}/releases/download/"  # where a release's files have to be
PAGE = f"https://github.com/{REPO}/releases/latest"
HEADERS = {"User-Agent": "RecordBook/1.0"}
FOLDER = APP_DIR / ".cache" / "update"
EXE_NAME = "Record Book.exe"  # in the release's zip
MOST = 600 * 1_048_576  # no release is anywhere near this large
PIECE = 262_144
CAN_INSTALL = bool(getattr(sys, "frozen", False))  # (run from source there's no exe to replace)


class Release(NamedTuple):
    version: str
    url: str  # its zip or exe; "" if there's none that can be checked
    size: int
    sha256: str
    page: str


class Problem(Exception):
    """What went wrong, as it's told to the user."""


class Stopped(Exception):
    """The download was cancelled."""


def _order(version):
    """A version to compare: "2.0" is the same as "v2.0.0"."""
    found = re.search(r"\d+(?:\.\d+)*", version)
    numbers = [int(n) for n in found.group().split(".")] if found else []
    while numbers and not numbers[-1]:
        numbers.pop()
    return numbers


def is_newer(version, than=VERSION):
    return _order(version) > _order(than)


def latest():
    """The newest release on GitHub."""
    try:
        data = json.loads(net.get(LATEST, HEADERS | {"Accept": "application/vnd.github+json"}))
    except urllib.error.HTTPError as e:
        raise Problem("GitHub is busy. Try again in an hour." if e.code in (403, 429) else f"GitHub answered with an error ({e.code}).") from e
    except (OSError, ValueError) as e:
        raise Problem("Couldn't reach GitHub. Check your internet connection.") from e
    url, size, digest = "", 0, ""
    for file in sorted(data.get("assets") or [], key=lambda f: not f["name"].lower().endswith(".zip")):
        kind, _, print_ = (file.get("digest") or "").partition(":")
        if (file["name"].lower().endswith((".zip", ".exe")) and file["browser_download_url"].startswith(FILES)
                and kind == "sha256" and 0 < file["size"] < MOST):
            url, size, digest = file["browser_download_url"], file["size"], print_.lower()
            break
    return Release(re.sub(r"^v(?=\d)", "", data["tag_name"]), url, size, digest, PAGE)


def _open(url):
    return urllib.request.urlopen(urllib.request.Request(url, headers=HEADERS), timeout=30, context=net.secure())


def download(release, progress, stop):
    """Download a release and check it. Returns its exe, ready to be installed. progress(0-1); stop: an Event that ends it."""
    shutil.rmtree(FOLDER, ignore_errors=True)
    try:
        FOLDER.mkdir(parents=True, exist_ok=True)
        file, seen, size = FOLDER / release.url.rsplit("/", 1)[-1], hashlib.sha256(), 0
        with _open(release.url) as answer, open(file, "wb") as out:
            while piece := answer.read(PIECE):
                if stop.is_set():
                    raise Stopped
                size += len(piece)
                if size > release.size:
                    break
                seen.update(piece)
                out.write(piece)
                progress(size / release.size)
        if size != release.size or seen.hexdigest() != release.sha256:
            raise Problem("The download didn't arrive complete, so it wasn't used. Try again.")
        exe = FOLDER / "new.exe"
        if file.suffix.lower() == ".zip":
            with zipfile.ZipFile(file) as z:
                inside = [i for i in z.infolist() if Path(i.filename).name.lower() == EXE_NAME.lower() and i.file_size < MOST]
                if not inside:
                    raise Problem("There's no Record Book.exe in that release.")
                with z.open(inside[0]) as packed, open(exe, "wb") as out:
                    shutil.copyfileobj(packed, out, PIECE)
            file.unlink()
        else:
            os.replace(file, exe)
        _check(exe)
        return exe
    except (Problem, Stopped):
        shutil.rmtree(FOLDER, ignore_errors=True)
        raise
    except urllib.error.URLError as e:
        shutil.rmtree(FOLDER, ignore_errors=True)
        raise Problem("The download stopped. Check your internet connection and try again.") from e
    except (OSError, zipfile.BadZipFile) as e:
        lost = isinstance(e, (TimeoutError, ConnectionError))
        shutil.rmtree(FOLDER, ignore_errors=True)
        raise Problem("The download stopped. Check your internet connection and try again." if lost else
                      "The update couldn't be saved. Your antivirus may have blocked it, or the disk is full.") from e


def _check(exe):
    """An antivirus takes files away without saying so."""
    try:
        with open(exe, "rb") as f:
            if f.read(2) == b"MZ":
                return
    except OSError:
        pass
    raise Problem("The update couldn't be opened. Your antivirus may have blocked it.")


def _old(exe):
    return exe.with_name(f"{exe.stem}.old.exe")


def install(new, records, exe=None):
    """Put the new exe in the place of the one that's running. records: the database, copied first."""
    exe = Path(exe or sys.executable)
    _check(new)
    try:
        if records.exists():
            copy = records.with_name(f"{records.stem}.backup-before-update.db")
            half = copy.with_suffix(".tmp")
            half.unlink(missing_ok=True)
            source, target = sqlite3.connect(records), sqlite3.connect(half)
            try:
                source.backup(target)
            finally:
                source.close()
                target.close()
            os.replace(half, copy)
    except (OSError, sqlite3.Error) as e:
        raise Problem("Your records couldn't be backed up, so nothing was updated.") from e
    old = _old(exe)
    try:
        old.unlink(missing_ok=True)
        os.replace(exe, old)
    except OSError as e:
        raise Problem("Windows wouldn't let Record Book.exe be replaced. Nothing was changed.") from e
    try:
        os.replace(new, exe)
        _check(exe)
    except (OSError, Problem) as e:
        os.replace(old, exe)  # (as it was; if the new one was taken away, this is where it would have been)
        raise Problem("The new version was blocked, maybe by your antivirus. Nothing was changed.") from e


def put_back(exe=None):
    """The new version wouldn't start: the one that's running gets its place again."""
    exe = Path(exe or sys.executable)
    if _old(exe).exists():
        os.replace(_old(exe), exe)


def clean_up(exe=None):
    """This version has opened, so the one before it can go (once it has closed)."""
    old = _old(Path(exe or sys.executable))
    for _ in range(20):
        try:
            old.unlink(missing_ok=True)
            break
        except OSError:
            time.sleep(1)
    shutil.rmtree(FOLDER, ignore_errors=True)


class Updater(QObject):
    """Where the app is with its updates. Settings shows it, and it goes on while Settings is closed."""

    changed = Signal()
    found = Signal()  # a check nobody asked for has found a newer version
    ready = Signal()  # it's downloaded
    failed = Signal()  # it couldn't be put in place

    def __init__(self, parent=None):
        super().__init__(parent)
        self.state, self.problem = "idle", ""  # idle, checking, newest, available, downloading, ready, installing or failed
        self.release, self.file, self.share = None, None, 0.0
        self._stop = threading.Event()
        self._watch = QTimer(self, interval=100)  # (the download runs beside the app's own thread)
        self._watch.timeout.connect(self.changed)

    def _now(self, state, problem=""):
        self.state, self.problem = state, problem
        (self._watch.start if state == "downloading" else self._watch.stop)()
        self.changed.emit()

    def check(self, quiet=False):
        """quiet: nobody asked, so only a newer version is worth a word."""
        if self.state in ("checking", "downloading", "ready", "installing"):
            return
        self._now("checking")

        def done(release, error):
            if error:
                self._now("idle" if quiet else "failed", "" if quiet else self._words(error))
                return
            self.release = release
            newer = is_newer(release.version)
            self._now("available" if newer else "newest")
            if newer and quiet:
                self.found.emit()

        gamedata.run_async(latest, done)

    def get(self):
        """Download the newer version."""
        if self.state in ("downloading", "installing") or self.release is None:
            return
        if not self.release.url:
            self._now("failed", "This release can't be installed from here. Get it from the download page.")
            return
        self.share = 0.0
        stop = self._stop = threading.Event()
        self._now("downloading")

        def done(file, error):
            if isinstance(error, Stopped):
                self._now("available")
            elif error:
                self._now("failed", self._words(error))
            else:
                self.file = file
                self._now("ready")
                self.ready.emit()

        gamedata.run_async(lambda: download(self.release, lambda share: setattr(self, "share", share), stop), done)

    def cancel(self):
        self._stop.set()

    def install(self, records, then):
        """Put the new version in place, then then(): the app has to start again. (It takes seconds when an antivirus looks at it.)"""
        if self.state != "ready":
            return
        self._now("installing")

        def done(_result, error):
            if error:
                self._now("failed", self._words(error))
                self.failed.emit()
            else:
                then()

        gamedata.run_async(lambda: install(self.file, records), done)

    def not_started(self):
        try:
            put_back()
            self._now("failed", "The new version wouldn't start, maybe because of your antivirus. You still have this one.")
        except OSError:
            self._now("failed", f"The new version wouldn't start. This one is now called {_old(Path(sys.executable)).name}.")
        self.failed.emit()

    @staticmethod
    def _words(error):
        return str(error) if isinstance(error, Problem) else "Something went wrong with the update. Try again."
