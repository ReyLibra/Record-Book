"""Record Book: log your Genshin Impact characters, builds and DPS.

Run with:  python record_book.py   (or "Record Book.exe", built with build.py)
Data is stored in record_book.db next to the program. Game data comes from
Project Amber (gi.yatta.moe).
"""

import json
import os
import shutil
import sys


def _instance_name():
    import getpass

    return f"RecordBook-{getpass.getuser()}"


def _hand_over_to_running_copy():
    """True when Record Book is already open: it's asked to come to the front, and this copy should quit."""
    from PySide6.QtNetwork import QLocalSocket

    socket = QLocalSocket()
    socket.connectToServer(_instance_name())
    if not socket.waitForConnected(500):
        return False
    socket.write(b"show")
    socket.waitForBytesWritten(500)
    socket.disconnectFromServer()
    return True


# only one Record Book at a time: checked before loading the rest of the app, so a second launch is instant
if __name__ == "__main__" and _hand_over_to_running_copy():
    sys.exit(0)

# the look (dark / light, element theme) is read before the pages' modules, which use its colours
import theme
from store import DB_PATH



def _own_taskbar_button():
    """Run from source, Windows would put the app under Python's button, with Python's icon. (The exe has its own.)"""
    if sys.platform == "win32" and not getattr(sys, "frozen", False):
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("RecordBook.FromSource")


def _first_steps():
    """Make the application and show its loading screen, before the rest of the app is loaded."""
    from PySide6.QtGui import QFontDatabase
    from PySide6.QtWidgets import QApplication

    theme.apply_size()
    _own_taskbar_button()
    app = QApplication(sys.argv)
    app.setFont(theme.spaced(app.font()))
    from loading_screen import LoadingScreen
    from widgets import STYLESHEET

    # (with a second font to fall back on, the first words drawn wait for all of the PC's to be looked through)
    second = f", '{theme.STANDARD_FONT}'"
    app.setStyleSheet(theme.css(STYLESHEET.replace(second, "") if QFontDatabase.hasFamily(theme.FONT) else STYLESHEET))
    screen = LoadingScreen()
    screen.show()
    app.processEvents()
    return app, screen


if __name__ == "__main__":  # (when imported, e.g. by a test, the caller sets the look)
    theme.load(DB_PATH)
    _app, _loading_screen = _first_steps()
_LAUNCH = [os.path.abspath(sys.argv[0])] + sys.argv[1:]  # to start again after changing the look

from PySide6.QtCore import QEvent, QMimeData, QObject, QProcess, QProcessEnvironment, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QDrag, QKeySequence, QShortcut
from PySide6.QtWidgets import QApplication, QFrame, QLabel, QPushButton, QSizePolicy, QStackedWidget, QToolButton, QWidget

import gamedata
import look
from app_icon import app_icon
from app_info import APP_DIR, APP_NAME, VERSION
import buff_scan
import buffs_page
import weapon_sources
from buffs_page import BuffsPage
import servers
from character_page import CharacterPage
from database_pages import BrowsePage
from dialogs import SearchPopup
from dps_log_page import DpsLogPage
from endgame_page import EndGamePage
from history import Arrows, History, SideButtons
from home_page import HomePage, support_counts
from log_page import LogPage
from messages import Pill
from nav_panel import MODES, PAGES, NavPanel
from settings_dialog import SettingsDialog
from shortcuts import follow_theme
from updates import CAN_INSTALL, Updater, clean_up
from store import Store
from tier_list_page import TierListPage
from todo_page import TodoPage
from whats_new_page import WhatsNewPage
from widgets import (STYLESHEET, AppEvents, KeyboardFocus, SelectableText, SmoothScroller, idle_seconds, lay_out_unseen, scrolling,
                     shape_icon)
from window_frame import FramedWindow, WindowButtons

PIN_MIME = "application/x-recordbook-pin"
MAX_RECENT_SHOWN = 3
SEARCH_WIDTH, SEARCH_MIN_WIDTH = 240, 150  # recent characters give way to the first, pinned ones to the second
LATE_PAGES = [7, 1, 2, 3, 6, 5, 10]  # filled in after the window is up, in this order (Home needs nothing from them)
PAGE_GAP_MS = 60  # the pause between two of them
PREPARE_MS, PREPARE_IDLE_S = 400, 0.8  # pages are drawn before they're opened, once the mouse has been still this long
UPDATE_CHECK_MS = 6000  # after the window is up
UPDATED_KEY = "updated_from"  # the version that was replaced by an update, until the new one has opened
BUFF_SCAN_DELAY_MS = 1500  # after the window comes up, before any kits that need reading are read
TALENT_BOOSTS_KEY = "talent_boosts"  # gamedata.TALENT_BOOSTS, saved
TALENTS_BASE_KEY = "talents_base"  # the saved talent levels are base ones (constellation levels added when shown)
BUFF_SCAN_GAME_KEY = "buff_scan_game"  # the game version the kits were last read for
BUFF_SCAN_SHOWN_AT = 20, 60  # the first time, the list shows what there is after this many kits
BUFF_SCAN_SAVE_EVERY = 8  # kits read between saves (a scan cut short carries on from there next time)


def _discard(widget):
    """Remove a widget from its layout right away (deleteLater alone leaves it visible until idle).

    It must stay parented until Qt deletes it: un-parenting hands it to Python, which frees it the
    moment nothing references it - even when it's the chip whose click is still being handled,
    which crashed the app (access violation).
    """
    from PySide6.QtWidgets import QToolTip

    QToolTip.hideText()
    widget.hide()
    parent = widget.parentWidget()
    if parent is not None and parent.layout() is not None:
        parent.layout().removeWidget(widget)
    widget.deleteLater()


# ---------- header: search, pinned and recent characters ----------
class Chip(QFrame):
    """A character name with a pin button. Pinned chips can be dragged to reorder."""

    clicked = Signal(str)
    pin_toggled = Signal(str)

    def __init__(self, char_id, name, pinned):
        super().__init__()
        self.char_id = char_id
        self.pinned = pinned
        self._press = None
        self.setObjectName("Chip")
        self.setProperty("pinned", "true" if pinned else "false")
        self.setCursor(Qt.OpenHandCursor if pinned else Qt.PointingHandCursor)
        self.setToolTip("Drag to reorder · click to open their log" if pinned else "Click to open their log and record runs")

        self.setFocusPolicy(Qt.TabFocus)  # (Enter opens it, like a click)
        self.setAccessibleName(f"{name}'s character log")

        layout = look.hbox(self, (12, 3, 4, 3), 2)
        label = QLabel(name)
        label.setAttribute(Qt.WA_TransparentForMouseEvents)
        pin = QToolButton()
        pin.setObjectName("ChipPin")
        pin.setIcon(shape_icon("pin", theme.accent_hex() if pinned else theme.color("#8c909b")))
        pin.setIconSize(QSize(14, 14))
        pin.setMinimumSize(26, 26)
        pin.setCursor(Qt.PointingHandCursor)
        pin.setToolTip("Unpin" if pinned else "Pin to the left")
        pin.clicked.connect(lambda: self.pin_toggled.emit(self.char_id))
        layout.addWidget(label)
        layout.addWidget(pin)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            self.clicked.emit(self.char_id)
        else:
            super().keyPressEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._press = event.position().toPoint()

    def mouseMoveEvent(self, event):
        if not (self.pinned and self._press and event.buttons() & Qt.LeftButton):
            return
        if (event.position().toPoint() - self._press).manhattanLength() < QApplication.startDragDistance():
            return
        self._press = None
        drag = QDrag(self)
        mime = QMimeData()
        mime.setData(PIN_MIME, self.char_id.encode())
        drag.setMimeData(mime)
        drag.setPixmap(self.grab())
        drag.setHotSpot(event.position().toPoint())
        drag.exec(Qt.MoveAction)

    def mouseReleaseEvent(self, event):
        if self._press is not None and self.rect().contains(event.position().toPoint()):
            self.clicked.emit(self.char_id)
        self._press = None


class PinBar(QWidget):
    """Holds the pinned chips and accepts drops to reorder them."""

    reordered = Signal(list)  # new order of char_ids

    def __init__(self):
        super().__init__()
        self.setAcceptDrops(True)
        self.layout_ = look.hbox(self, 0, 6)
        self.chips = []

    def set_chips(self, chips):
        for chip in self.chips:
            _discard(chip)
        self.chips = chips
        for chip in chips:
            self.layout_.addWidget(chip)

    def dragEnterEvent(self, event):
        if event.mimeData().hasFormat(PIN_MIME):
            event.acceptProposedAction()

    def dragMoveEvent(self, event):
        if event.mimeData().hasFormat(PIN_MIME):
            event.acceptProposedAction()

    def dropEvent(self, event):
        dragged = bytes(event.mimeData().data(PIN_MIME)).decode()
        x = event.position().x()
        order = [c.char_id for c in self.chips if c.char_id != dragged]
        others = [c for c in self.chips if c.char_id != dragged]
        insert_at = sum(1 for c in others if c.geometry().center().x() < x)
        order.insert(insert_at, dragged)
        event.acceptProposedAction()
        self.reordered.emit(order)


class SearchEverything(SearchPopup):
    """The header's search: every character, weapon and artifact set; picking one opens its page."""

    def __init__(self, index, parent=None):
        super().__init__(parent, "Search characters, weapons, artifacts", row_height=54,
                         hint="Type a name or its shorthand, like Childe, PJWS or VV.",
                         tip="Arrow keys move, Enter opens the page, Esc closes")
        self.chosen = None  # (kind, id)
        for kind, title, entries in (("character", "Characters", index.characters), ("weapon", "Weapons", index.weapons),
                                     ("artifact", "Artifacts", index.artifacts)):
            self.list.heading(title)
            for entry in sorted(entries.values(), key=lambda e: e.name):
                what = (f"{gamedata.pretty(entry.element)} {gamedata.weapon_type_name(entry.weapon_type)}" if kind == "character"
                        else gamedata.weapon_type_name(entry.type) if kind == "weapon" else "Artifact set")
                self.list.add(entry.name, f"{what}, {entry.rarity}-star", entry.icon, f"{kind}:{entry.id}", rarity=entry.rarity,
                              element=entry.element if kind == "character" else None)

    def accept(self):
        item = self.picked()
        if item is None:
            return
        kind, _, item_id = item.data(Qt.UserRole).partition(":")
        self.chosen = (kind, item_id if kind == "character" else int(item_id))
        super().accept()


class SearchButton(QPushButton):
    """Says as much of what it searches as there's room for."""

    HINTS = ("Search characters, weapons, artifacts", "Search everything", "Search")

    def __init__(self):
        super().__init__(self.HINTS[0])
        self.setToolTip("Search characters, weapons and artifacts (Ctrl+F)")
        self.setAccessibleName(self.HINTS[0])

    def resizeEvent(self, event):
        super().resizeEvent(event)
        room = self.width() - 64  # (its padding and the picture)
        text = next((t for t in self.HINTS if self.fontMetrics().horizontalAdvance(t) <= room), self.HINTS[-1])
        if text != self.text():
            self.setText(text)


class Header(QFrame):
    """The row over every page: the panel's toggle, back and forward, search, the pinned and recent characters, and the window's buttons."""

    toggle_nav = Signal()
    open_character = Signal(str)
    search_requested = Signal()

    def __init__(self, store):
        super().__init__()
        self.setObjectName("Header")
        self.store = store
        self.pins = store.get_setting("pins", [])  # [{"id", "name"}], in display order
        self.recent = store.get_setting("recent", [])  # [{"id", "name"}], newest first
        self._forgotten = None  # who was last dropped from them, and where they were

        outer = look.hbox(self, (14, 14, 24, 10), 16)
        self.content = QWidget()  # (in a box of its own: whatever is in it, the window's buttons keep their place)
        self.content.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        outer.addWidget(self.content, 1)
        self.buttons = WindowButtons()
        outer.addWidget(self.buttons, 0, Qt.AlignVCenter)
        layout = look.hbox(self.content, 0, 10)
        toggle = QToolButton()
        toggle.setObjectName("NavToggle")
        toggle.setText("☰")
        toggle.setCursor(Qt.PointingHandCursor)
        toggle.setToolTip("Show or hide the navigation panel")
        toggle.clicked.connect(self.toggle_nav)
        layout.addWidget(toggle)
        self.arrows = Arrows()
        layout.addWidget(self.arrows)
        self.search = SearchButton()
        self.search.setObjectName("LkSearch")
        self.search.setCursor(Qt.PointingHandCursor)
        self.search.setIcon(shape_icon("search", look.TEXT))
        self.search.setIconSize(QSize(18, 18))
        self.search.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.search.setMinimumWidth(SEARCH_MIN_WIDTH)
        self.search.clicked.connect(self.search_requested)
        layout.addWidget(self.search, 1)
        self.pin_bar = PinBar()
        self.pin_bar.reordered.connect(self._reordered)
        layout.addWidget(self.pin_bar)
        self.hint = QLabel("Recent")
        self.hint.setObjectName("HeaderHint")
        layout.addWidget(self.hint)
        self.recent_row = look.hbox(spacing=6)
        layout.addLayout(self.recent_row)
        self._recent_chips = []
        self.rebuild()

    def visit(self, char_id, name):
        self.recent = [{"id": char_id, "name": name}] + [r for r in self.recent if r["id"] != char_id]
        self.recent = self.recent[:10]
        self.store.set_setting("recent", self.recent)
        self.rebuild()

    def forget(self, char_id):
        """Drop a character from pins and recents (e.g. after it is removed)."""
        self._forgotten = (char_id, *([(n, e) for n, e in enumerate(those) if e["id"] == char_id] for those in (self.pins, self.recent)))
        self.pins = [p for p in self.pins if p["id"] != char_id]
        self.recent = [r for r in self.recent if r["id"] != char_id]
        self._save()
        self.rebuild()

    def remember(self, char_id):
        """Undo of that: back where they were."""
        if self._forgotten and self._forgotten[0] == char_id:
            for those, gone in zip((self.pins, self.recent), self._forgotten[1:]):
                for n, entry in gone:
                    if all(e["id"] != char_id for e in those):
                        those.insert(n, entry)
            self._forgotten = None
            self._save()
            self.rebuild()

    def _toggle_pin(self, char_id):
        if any(p["id"] == char_id for p in self.pins):
            self.pins = [p for p in self.pins if p["id"] != char_id]
        else:
            name = next((r["name"] for r in self.recent if r["id"] == char_id), char_id)
            self.pins.append({"id": char_id, "name": name})
        self._save()
        self.rebuild()

    def _reordered(self, order):
        by_id = {p["id"]: p for p in self.pins}
        self.pins = [by_id[i] for i in order if i in by_id]
        self._save()
        self.rebuild()

    def _save(self):
        self.store.set_setting("pins", self.pins)
        self.store.set_setting("recent", self.recent)

    def _chip(self, entry, pinned):
        chip = Chip(entry["id"], entry["name"], pinned)
        chip.clicked.connect(self.open_character)
        chip.pin_toggled.connect(self._toggle_pin)
        return chip

    def rebuild(self):
        self.pin_bar.set_chips([self._chip(p, True) for p in self.pins])
        self.pin_bar.setVisible(bool(self.pins))
        for chip in self._recent_chips:
            _discard(chip)
        pinned_ids = {p["id"] for p in self.pins}
        # logged characters only (older lists also hold database pages that were browsed)
        recent = [r for r in self.recent if r["id"] not in pinned_ids and self.store.character(r["id"])][:MAX_RECENT_SHOWN]
        self._recent_chips = [self._chip(r, False) for r in recent]
        for chip in self._recent_chips:
            self.recent_row.addWidget(chip)
        self._fit()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit()

    def _fit(self):
        """In a narrow window the oldest recent characters give way, so the search keeps its room; with more pinned ones than
        fit, so do the last of those."""
        around = 60 + Arrows.WIDTH + 10  # the panel's toggle, the arrows, and the spaces between
        room = self.content.width() - SEARCH_MIN_WIDTH - around
        pins = 0
        for chip in self.pin_bar.chips:
            wide = chip.sizeHint().width() + 6
            chip.setVisible(pins + wide <= room)
            pins += wide
        room = self.content.width() - SEARCH_WIDTH - around - pins - self.hint.sizeHint().width() - 10
        shown = 0
        for chip in self._recent_chips:
            room -= chip.sizeHint().width() + 6
            chip.setVisible(room >= 0)
            shown += room >= 0
        self.hint.setVisible(shown > 0)

    def minimumSizeHint(self):  # (many pins never widen the window)
        return QSize(SEARCH_MIN_WIDTH + 240 + Arrows.WIDTH + 10, super().minimumSizeHint().height())


class Footer(QFrame):
    def __init__(self):
        super().__init__()
        self.setObjectName("Footer")
        layout = look.hbox(self, (24, 5, 24, 5))
        self.status = QLabel("")
        source = QLabel(f"Game data: Project Amber (gi.yatta.moe)  ·  v{VERSION}")
        layout.addWidget(self.status)
        layout.addStretch()
        layout.addWidget(source)


# ---------- main window ----------
class MainWindow(FramedWindow):
    updating = Signal(bool)  # Update data started / finished (the Settings popup's button follows it)
    index_ready = Signal(bool)  # the game data arrived (False: it couldn't be loaded); the loading screen waits for it

    def __init__(self, store):
        super().__init__()
        self.store = store
        self._updating = False  # Update data is under way
        self._in_settings = False
        self.updater = Updater(self)  # newer versions of Record Book itself
        self.updater.found.connect(self._update_found)
        self.updater.ready.connect(self._update_ready)
        self.updater.failed.connect(self._update_failed)
        self._preparing = QTimer(self, interval=PREPARE_MS)
        self._preparing.timeout.connect(self._prepare_pages)
        # the game data as it was last time (then checked for changes once the window is up); the first start, or
        # the first of a new version, has none and loads it in the background while the pages are built
        saved_index = gamedata.load_saved_index()
        if saved_index is None:
            gamedata.run_async(gamedata.fetch_index, self.index_loaded)
        self.full_index = None  # the game data with both twins and everything unreleased
        self._index_was_saved = saved_index is not None  # (to be checked for changes: see _check_index)
        self._revealed = False  # the window is up
        self._scan_waiting = self._buff_scan_running = self._sources_running = False
        self._unfed = set()  # pages (by number) still waiting for the game data: see _show_index
        # which talent each constellation raises (filled in after startup), and whether the saved talent levels
        # are base ones yet (then the constellation's levels are added wherever they're shown)
        gamedata.TALENT_BOOSTS.update(store.get_setting(TALENT_BOOSTS_KEY, {}) or {})
        gamedata.TALENTS["base"] = bool(store.get_setting(TALENTS_BASE_KEY, False))
        self.setWindowTitle(f"{APP_NAME} {VERSION}")
        self.setWindowIcon(app_icon(theme.accent_hex()))
        self.resize(1440, 860)
        self.setMinimumSize(*theme.LEAST_WINDOW)

        root = QWidget()
        root.setObjectName("Root")
        self.setCentralWidget(root)
        outer = look.hbox(root, 0, 0)

        self.endgame = EndGamePage(store)
        self.endgame.load()  # (first: it reads while the other pages are built)
        self.nav = NavPanel(store)
        self.header = Header(store)
        self.footer = Footer()
        self.server = store.get_setting("server", servers.DEFAULT)
        self.home = HomePage(store, self.server)
        self.dps_log = DpsLogPage(store)
        self.todo = TodoPage(store)
        self.pages = [
            self.home,
            CharacterPage(store),
            BrowsePage("weapon", store),
            BrowsePage("artifact", store),
            LogPage(store),  # not in the nav: opened from a character's name on the DPS Log
            BuffsPage(store),
            TierListPage(store),
            self.dps_log,
            self.todo,
            self.endgame,
            WhatsNewPage(store),
        ]
        self.log_page = self.pages[4]
        self.pages[5].open_character.connect(self.open_guide)
        news = self.pages[10]
        self.pages[5].built.connect(lambda: news.set_givers(self.pages[5].givers))
        news.open_character.connect(self.open_guide)
        news.open_weapon.connect(self.open_weapon)
        news.open_artifact.connect(self.open_artifact)
        news.open_buff.connect(self.open_buff)
        self.stack = QStackedWidget()
        for page in self.pages:
            self.stack.addWidget(page)
        self.pill = Pill(root, self.stack)
        self.history = History(self, self._describe)
        self.header.arrows.follow(self.history)

        right = look.vbox(margins=0, spacing=0)
        right.addWidget(self.header)
        right.addWidget(self.stack, 1)
        right.addWidget(self.footer)
        outer.addWidget(self.nav)
        outer.addLayout(right, 1)
        self.use_frame(self.header.buttons, self.header, (self.header, self.header.content, self.header.pin_bar, self.header.hint,
                                                          self.header.buttons, self.nav, *self.nav.brand))

        self.nav.navigate.connect(self.go)
        self.nav.settings_requested.connect(self.open_settings)
        self.nav.open_element.connect(self._open_element)
        self.nav.open_weapon_type.connect(self._open_weapon_type)
        self.nav.open_mode.connect(self._open_endgame)
        self.nav.log_requested.connect(self._log_a_character)
        self.header.search_requested.connect(self.search_everything)
        self.traveler = store.get_setting("traveler", "Aether")
        if self.traveler not in gamedata.TWINS:
            self.traveler = "Aether"
        self.show_unreleased = bool(store.get_setting("show_unreleased", False))
        self.header.toggle_nav.connect(self.toggle_nav)
        for keys, action in (("Ctrl+F", self.search_everything), ("Ctrl+N", self.add_new), ("Ctrl+Z", self.pill.undo)):  # (not with a popup open)
            QShortcut(QKeySequence(keys), self, activated=action)
        self.header.open_character.connect(self.open_from_header)
        # "Recently visited" is the log pages (where runs are recorded), so only open_log() adds to it
        self.dps_log.roster_changed.connect(self.roster_changed)
        self.dps_log.removed.connect(self.header.forget)
        self.dps_log.restored.connect(self.header.remember)
        self.dps_log.open_log.connect(self.open_log)
        self.dps_log.selector.mode_changed.connect(lambda _mode: self.home.refresh())
        self.home.mode_picked.connect(self.dps_log.set_mode)
        self.log_page.open_guide.connect(self.open_guide)
        self.log_page.changed.connect(self._log_changed)
        self.home.open_log.connect(self.open_log)
        self.home.open_character.connect(self.open_guide)
        self.home.open_weapon.connect(self.open_weapon)
        self.home.add_requested.connect(self._add_on_dps_log)
        self.home.open_todo.connect(lambda: self.go(8))
        self.home.open_endgame.connect(self._open_endgame)
        self.home.server_picked.connect(self.set_server)
        self.endgame.server_changed.connect(self.set_server)
        self.endgame.mode_changed.connect(lambda _mode: self._mark_page())
        self.endgame.loaded.connect(lambda: self.home.set_timers(self.endgame.timers()))
        self.todo.changed.connect(self._todo_changed)
        characters_page = self.pages[1]
        # (browsing the database's character pages isn't a visit: "Recently visited" is for logged characters)
        characters_page.add_requested.connect(self.add_from_database)
        characters_page.open_home.connect(self.open_character)
        characters_page.open_log.connect(self.open_log)
        characters_page.build_saved.connect(self._builds_changed)
        for page in self.pages:
            page.message.connect(self.pill.tell)
            if hasattr(page, "done"):
                page.done.connect(self.pill.done)
            if hasattr(page, "undoable"):
                page.undoable.connect(self.pill.undoable)

        look.set_sway(bool(store.get_setting("moving_lines", True)))
        self.roster_changed()
        self.history.moving()  # (Home is the first place)
        self.footer.status.setText("Loading game data…")
        if saved_index is not None:
            self.index_loaded(saved_index, None)

    def index_loaded(self, index, error):
        if error:
            self.footer.status.setText(f"Couldn't load game data (check your internet connection): {error}")
            self.index_ready.emit(False)
            return
        self.full_index = index
        self._show_index()
        self.footer.status.setText(
            f"Loaded {len(self.index.characters)} characters, {len(self.index.weapons)} weapons, "
            f"{len(self.index.artifacts)} artifact sets"  # what's shown (not the hidden unreleased ones)
        )
        # the Buffs page comes from the kits: read the ones this version of the scanner hasn't (after startup)
        if self._revealed:  # (Update data: new characters' constellations, then their kits)
            self._fill_talent_boosts(self.full_index, then=lambda: self._scan_buffs(self.full_index))
        else:
            self._scan_buffs(self.full_index)  # (waits for the window: see revealed())
        self._refresh_sources()
        self.index_ready.emit(True)

    def _refresh_sources(self, force=False):
        """Read the weapons' sources (event, wish, crafting…) from the wiki again in the background, when the
        saved copy is old or a weapon (new, upcoming, unreleased) still has none; force: Update data."""
        if self._sources_running:
            return
        if not force and not weapon_sources.needs_refresh(self.full_index.weapons.values()):
            return
        self._sources_running = True

        def done(_count, error):
            self._sources_running = False
            if not error:
                self.pages[2].sources_updated()

        gamedata.run_async(weapon_sources.refresh, done, after_start=True)

    def _show_index(self):
        """Hand every page the game index with only the chosen Traveler twin, and unreleased characters and
        weapons only when they're shown (a logged character stays either way, so its record still works)."""
        logged = {r["char_id"] for r in self.store.characters()}
        self.index = gamedata.for_traveler(self.full_index, self.traveler, keep=logged,
                                           show_unreleased=self.show_unreleased)
        tiers = self.pages[6]  # the Tier List Maker can add the other twin's pictures
        tiers.full_index, tiers.traveler = self.full_index, self.traveler
        self.endgame.set_full_index(self.full_index)  # its line-ups can show unreleased characters
        # starting up, only what Home shows is filled in: the others get the data once the window is up (or when
        # they're opened, if that's sooner)
        self._unfed = set() if self._revealed else set(LATE_PAGES)
        for n, page in enumerate(self.pages):
            if n not in self._unfed:
                page.set_index(self.index)
        self._todo_changed()

    def _feed(self, n):
        """Give page n the game data if it's still waiting for it."""
        if n in self._unfed:
            self._unfed.discard(n)
            self.pages[n].set_index(self.index)

    def home_ready(self):
        """Whether what Home shows from the other pages (its goals, the timers) has been read."""
        goals = [t for t in self.todo.tasks if t["kind"] != "note"]
        return self.endgame.data is not None and all(t["id"] in self.todo.details for t in goals)

    def _fill_pages(self, then):
        """After the window is up: fill in the pages left out of startup, one at a time with a pause between
        them, so Home stays responsive; then call then()."""
        if scrolling():
            QTimer.singleShot(PAGE_GAP_MS, lambda: self._fill_pages(then))
            return
        left = [n for n in LATE_PAGES if n in self._unfed]
        if not left:
            then()
            return
        self._feed(left[0])
        QTimer.singleShot(PAGE_GAP_MS, lambda: self._fill_pages(then))

    def _check_index(self, then):
        """If the window opened with the last run's game data: read the current lists, and hand them to the pages
        if anything changed (which also reads any new kits); otherwise then()."""
        if not self._index_was_saved:
            then()
            return
        self._index_was_saved = False

        def done(index, error):
            if error or self._updating or not index.complete or index == self.full_index:
                then()  # (offline, or nothing new)
            else:
                self.index_loaded(index, None)

        gamedata.run_async(gamedata.fetch_index, done)

    def open_settings(self):
        self._in_settings = True
        try:
            SettingsDialog(self).exec()
        finally:
            self._in_settings = False

    def _update_found(self):
        if not self._in_settings:  # (it says so there)
            self.pill.offer(f"Record Book {self.updater.release.version} is available", "See update", self.open_settings, "Open Settings")

    def _update_ready(self):
        """The new version is downloaded: it's put in place at once if Settings is still open, where it was asked for."""
        if self._in_settings:
            self.install_update()
        else:
            self.pill.offer(f"Record Book {self.updater.release.version} is ready", "Restart", self.install_update,
                            "Record Book closes and opens again as the new version")

    def install_update(self):
        def restart():
            self.store.set_setting(UPDATED_KEY, VERSION)
            if not self.restart():
                self.store.set_setting(UPDATED_KEY, None)
                self.updater.not_started()

        def then():  # (starting the new exe takes seconds when an antivirus looks at it: what Settings says is drawn first)
            QTimer.singleShot(150, restart)

        self.updater.install(DB_PATH, then)

    def _update_failed(self):
        if not self._in_settings:
            self.pill.tell(self.updater.problem)

    def _after_update(self):
        """Once the window is up: the version before this one goes, and whether there's a newer one is looked up."""
        if CAN_INSTALL:
            before = self.store.get_setting(UPDATED_KEY)
            if before:
                self.store.set_setting(UPDATED_KEY, None)
                if before != VERSION:
                    self.pill.done(f"Record Book is now version {VERSION}")
            gamedata.run_async(clean_up, lambda _result, _error: None, bulk=True)
        QTimer.singleShot(UPDATE_CHECK_MS, lambda: self.updater.check(quiet=True))

    def restart(self):
        """Start Record Book again (to apply a new look, or as a new version): this copy stops listening for new copies first,
        so the new one doesn't just hand over to it. Whether it started."""
        app = QApplication.instance()
        server = getattr(app, "instance_server", None)
        if server is not None:
            server.close()
        if not _start_another_copy():
            if server is not None:
                server.listen(_instance_name())
            return False
        app.quit()
        return True

    def set_traveler(self, twin):
        """Settings' Traveler toggle: show Aether or Lumine everywhere."""
        if twin == self.traveler:
            return
        self.traveler = twin
        self.store.set_setting("traveler", twin)
        if self.full_index:
            self._show_index()
            self.pages[5].reload()  # the Traveler cards change hands
        self.footer.status.setText(f"Showing {twin} as the Traveler")

    def set_unreleased(self, show):
        """Settings' Unreleased toggle: show or hide unreleased characters and weapons everywhere."""
        if show == self.show_unreleased:
            return
        self.show_unreleased = show
        self.store.set_setting("show_unreleased", show)
        self.endgame.set_unreleased(show)  # upcoming Abyss / Stygian / Theater entries
        if self.full_index:
            self._show_index()
            self.pages[5].reload()
            names = sorted(c.name for cid, c in self.full_index.characters.items() if cid in self.full_index.unreleased)
            names += sorted(x.name for wid, x in self.full_index.weapons.items() if wid in self.full_index.unreleased)
            self.footer.status.setText(
                f"Showing unreleased content: {', '.join(names) or 'none right now'}" if show else "Unreleased content hidden"
            )

    def update_data(self):
        """Nav 'Update data': re-download the game lists, then tell every page; reports what's new."""
        if self._updating:
            return
        old = self.full_index
        self._updating = True
        self.updating.emit(True)
        self.footer.status.setText("Updating game data…")

        def done(index, error):
            self._updating = False
            self.updating.emit(False)
            if error:
                self.footer.status.setText(f"Couldn't update game data (check your internet connection): {error}")
                self.pill.tell("Couldn't update the game data. Check your internet connection.")
                return
            self.index_loaded(index, None)
            self._refresh_sources(force=True)  # Update data also re-reads where weapons come from
            if old:
                new = [
                    f"{len(set(getattr(index, k)) - set(getattr(old, k)))} {label}"
                    for k, label in (("characters", "characters"), ("weapons", "weapons"), ("artifacts", "artifact sets"))
                ]
                self.footer.status.setText(f"Game data updated · new: {', '.join(new)}")

        gamedata.run_async(gamedata.refresh_index, done)

    def revealed(self):
        """The loading screen is gone and the window is up: now start the background work that was waiting
        (a kit scan running during startup fought the window's own work for Python's time, and the pictures
        alone took 10s instead of under one)."""
        self._revealed = True
        self._after_update()
        color = theme.accent_hex()
        gamedata.run_async(lambda: follow_theme(color), lambda _changed, _error: None, bulk=True)  # (the desktop's shortcut)
        if not self.full_index:
            return

        def scan():
            if self._scan_waiting:
                self._scan_waiting = False
                # (which talents constellations raise first: what's shown depends on it)
                self._fill_talent_boosts(self.full_index, then=lambda: self._scan_buffs(self.full_index))

        def filled():
            self.todo.warm_pictures()
            self._preparing.start()
            QTimer.singleShot(BUFF_SCAN_DELAY_MS, lambda: self._check_index(then=scan))

        QTimer.singleShot(PAGE_GAP_MS, lambda: self._fill_pages(then=filled))

    def _prepare_pages(self):
        """While nothing's going on: one of the pages that take a moment to open is drawn, unseen."""
        if scrolling() or idle_seconds() < PREPARE_IDLE_S or QApplication.activeModalWidget() is not None:
            return
        for page in (self.pages[6], self.todo, self.pages[10]):
            if page.isVisible():
                continue
            if page.size() != self.stack.size():
                page.resize(self.stack.size())
            if page.prepare():
                if page is not self.pages[6]:
                    lay_out_unseen(page, self.stack.width(), self.stack.height())
                return

    def _fill_talent_boosts(self, index, then=None):
        """Read which talent each character's constellations raise, for the ones not read yet (one kit at a
        time, after startup), save it, then turn saved talent levels into base ones once."""
        todo = [cid for cid in index.characters if str(cid) not in gamedata.TALENT_BOOSTS]
        gamedata.read_ahead(todo)

        def finish():
            self.store.set_setting(TALENT_BOOSTS_KEY, gamedata.TALENT_BOOSTS)
            if not gamedata.TALENTS["base"]:
                self._convert_talents()
            if then:
                then()

        def next_one(n=0):
            if n >= len(todo):
                finish()
                return

            def done(found, error):
                if not error:
                    gamedata.TALENT_BOOSTS[str(todo[n])] = found
                next_one(n + 1)

            gamedata.run_async(lambda cid=todo[n]: gamedata.compute_talent_boosts(cid), done)

        next_one()

    def _convert_talents(self):
        """Once: the saved talent levels become base ones (a copy of the database is kept first), and what's on
        screen is shown again with the constellations' levels added."""
        from pathlib import Path

        path = Path(self.store.conn.execute("PRAGMA database_list").fetchone()[2] or "")
        backup = path.with_name(f"{path.stem}.backup-before-talents{path.suffix}")
        if path.is_file() and not backup.exists():
            try:
                shutil.copyfile(path, backup)
            except OSError:
                pass
        self.store.convert_talents_to_base(
            lambda cid, cons: gamedata.talent_boosts_at(cid, cons, always=True))
        self.store.set_setting(TALENTS_BASE_KEY, True)
        gamedata.TALENTS["base"] = True
        self.roster_changed()
        log = self.pages[4]
        if getattr(log, "char_id", None):
            log.show_character(log.char_id)

    def _scan_buffs(self, index):
        """Read characters' kits for the buffs and shreds they give the team (buff_scan) and save them for the
        Buffs page: only the kits not read yet by this version of the scanner (new characters, or all of them
        after the scanner changed), and unreleased ones (their kits change between test builds). One kit at a
        time, saved as it goes, so the window stays smooth and a scan cut short carries on next time."""
        if self._buff_scan_running:  # e.g. Update data pressed during a scan
            return
        if not self._revealed:  # (during startup it waits for the window: see revealed())
            self._scan_waiting = True
            return
        buffs = self.pages[5]
        versions = buffs.scan_versions()
        # a new game version changed some kits (its older characters): those are read again too
        game = index.news.get("version", "")
        changed = set(index.news.get("updated", ())) if game != self.store.get_setting(BUFF_SCAN_GAME_KEY, game) else set()
        todo = [
            (cid, c.name) for cid, c in index.characters.items()
            if (versions.get(str(cid)) != buff_scan.VERSION or cid in index.unreleased or str(cid) in changed)
            and not c.name.startswith("Lumine (")  # Lumine has the same kits as Aether
        ]
        if not todo:
            if game:
                self.store.set_setting(BUFF_SCAN_GAME_KEY, game)
            return
        gamedata.read_ahead(cid for cid, _name in todo)
        status = self.footer.status.text()
        saved = self.store.get_setting(buffs_page.AUTO_KEY, {}) or {}
        before = json.dumps(saved, sort_keys=True)
        self._buff_scan_running = True
        total, first_time = len(todo), not buffs.givers

        def save():
            self.store.set_setting(buffs_page.AUTO_KEY, saved)
            self.store.set_setting(buffs_page.VERSIONS_KEY, versions)

        def next_kit(n=0):
            if n >= total:
                finish()
                return
            cid, name = todo[n]
            self.footer.status.setText(f"{status} · reading kits for buffs ({n + 1} / {total})…")

            def done(result, error):
                if not error:  # (one that failed is read again next time)
                    if result["entries"]:
                        saved[str(cid)] = {"name": name, **result}
                    else:
                        saved.pop(str(cid), None)
                    if cid not in index.unreleased:
                        versions[str(cid)] = buff_scan.VERSION
                if (n + 1) % BUFF_SCAN_SAVE_EVERY == 0:
                    save()
                if first_time and n + 1 in BUFF_SCAN_SHOWN_AT:
                    save()
                    buffs.reload()
                next_kit(n + 1)

            gamedata.run_async(lambda: buff_scan.scan_character(cid, name), done)

        def finish():
            self._buff_scan_running = False
            save()
            if game:
                self.store.set_setting(BUFF_SCAN_GAME_KEY, game)
            if json.dumps(saved, sort_keys=True) != before:  # (a rebuild only when a buff actually changed)
                buffs.reload()
                self.footer.status.setText(f"{status} · Buffs: read {total} kit(s), the list is up to date")
            else:
                self.footer.status.setText(status)

        next_kit()

    def go(self, index):
        self.history.moving()
        self._feed(index)
        if index == 1:  # entering Characters always starts at the all-characters grid
            self.pages[1].show_grid()
        self._open_page(index)

    def _open_page(self, index):
        self.stack.setCurrentIndex(index)
        self._mark_page()
        crumbs = getattr(QApplication.instance(), "breadcrumbs", None)
        if crumbs:
            crumbs.note(f"page   {type(self.pages[index]).__name__}")

    def show_place(self, place):
        """Back or forward: a page the way it was left (history.Place)."""
        self._feed(place.page)
        page = self.pages[place.page]
        if hasattr(page, "go_to"):
            page.go_to(place.which, place.details)
        self._open_page(place.page)

    def _describe(self, n, which, details):
        """What a place is called in the list of them, and its picture (see history.History)."""
        shapes = {number: (shape, name) for number, shape, name in PAGES}
        index = getattr(self, "index", None)
        info = None
        if index and (n == 4 or n == 1 and which[0] == "one"):
            char_id = which if n == 4 else which[1]
            info = index.characters.get(char_id) or gamedata.find_character(index, char_id)
        elif index and n in (2, 3):
            info = (index.weapons if n == 2 else index.artifacts).get(which[0])
        if info is not None:
            if n in (1, 4):
                return info.name, "Character page" if n == 1 else "Character log", info.icon, None, False
            return info.name, "Weapon" if n == 2 else "Artifact set", info.icon, look.RARITY.get(info.rarity), True
        if n == 1:
            return "Characters", gamedata.pretty(which[1]) if which[0] == "all" and which[1] else "", "grid", None, False
        if n in (2, 3):
            return "Weapons" if n == 2 else "Artifacts", "", "grid", None, False
        if n == 9:
            return dict(MODES).get(which, "End Game"), "End Game", "crown", None, False
        shape, name = shapes.get(n, ("chart", "Character log"))
        if n == 6 and details.get("title"):
            return details["title"], "Tier list", shape, None, False
        return name, buffs_page.TYPES[details["kind"]][0] if n == 5 else "", shape, None, False

    def _mark_page(self):
        """Show in the left panel which page is open."""
        index = self.stack.currentIndex()
        self.nav.set_current(7 if index == 4 else index,  # the character log belongs to the DPS Log
                             self.endgame.mode if index == 9 else None)

    def search_everything(self):
        if not getattr(self, "index", None):
            self.pill.tell("Game data is still loading…")
            return
        dialog = SearchEverything(self.index, self)
        if not dialog.exec() or not dialog.chosen:
            return
        kind, item_id = dialog.chosen
        if kind == "character":
            self.open_guide(item_id)
        else:
            page = 2 if kind == "weapon" else 3
            self.go(page)
            self.pages[page].show_item(item_id)

    def _open_element(self, element):
        self.go(1)
        self.pages[1].clear_filters()
        self.pages[1].set_element_filter(element)

    def _open_weapon_type(self, kind):
        self.go(2)
        self.pages[2].show_type(kind)

    def add_new(self):
        """Ctrl+N: what the open page's "+" adds; on a page without one, a character to log."""
        page = self.stack.currentWidget()
        if page is self.log_page:
            page.start_run()
        elif page is self.todo:
            page._add_character()
        elif isinstance(page, TierListPage):
            page.start_list()
        else:
            self._log_a_character()

    def _log_a_character(self):
        self.go(7)
        self.dps_log._on_add(None)

    def open_log(self, char_id):
        self.log_page.show_character(char_id)
        self.go(4)
        self.visit(char_id)

    def _log_changed(self):
        self._feed(7)
        self.dps_log.reload_roster()
        self.dps_log.refresh_card()
        self.roster_changed()

    def _builds_changed(self):
        """Builds edited on the Characters list: the pages showing them catch up."""
        self._feed(7)
        self.dps_log.reload_roster()
        self.dps_log.refresh_card()
        self.home.refresh()

    def _todo_changed(self):
        self.home.set_tasks(self.todo.top_tasks(20), self.todo.weekday(), len(self.todo.tasks))  # (as many as fit)

    def _open_endgame(self, mode):
        self.endgame.set_mode(mode)
        self.go(9)

    def _add_on_dps_log(self, element):
        """Home's "Log a character" for an element with nobody logged: the DPS Log's add popup."""
        self.go(7)
        self.dps_log._on_add(element)

    def set_server(self, server):
        """The server whose clock the End Game timers, schedules and domain days follow (Home and End Game)."""
        self.server = server
        self.store.set_setting("server", server)
        self.home.set_server(server)
        self.todo.set_server(server)
        self.endgame.set_server(server)
        self.home.set_timers(self.endgame.timers())
        self._todo_changed()

    def toggle_nav(self):
        self.nav.set_collapsed(not self.nav.collapsed)
        self._size_nav()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._size_nav()

    def _size_nav(self):
        self.nav.setFixedWidth(NavPanel.COLLAPSED_WIDTH if self.nav.collapsed else NavPanel.WIDTH)

    def visit(self, char_id):
        """A logged character's log page was opened: add them to "Recently visited" (others aren't listed)."""
        record = self.store.character(char_id)
        if not record:
            return
        info = getattr(self, "index", None) and self.index.characters.get(char_id)
        name = record["name"] or (info and info.name) or char_id
        self.header.visit(char_id, name)

    def open_guide(self, char_id):
        """A character's page on the Characters tab (from the Home banners)."""
        self.go(1)
        self.pages[1].show_item(char_id)

    def open_weapon(self, weapon_id):
        self.go(2)
        self.pages[2].show_item(weapon_id)

    def open_artifact(self, set_id):
        self.go(3)
        self.pages[3].show_item(set_id)

    def open_buff(self, char_id, kind, constellation):
        """A character's buff on the Buff/Shred List."""
        self.go(5)
        self.pages[5].show_buff(char_id, kind, constellation)

    def open_from_header(self, char_id):
        """A pinned or recent chip: a logged character's log page, to record runs; an unlogged pin opens
        its page on Characters."""
        if self.store.character(char_id):
            self.open_log(char_id)
        else:
            self.open_guide(char_id)

    def open_character(self, char_id):
        if self.store.character(char_id):
            self.go(7)
            self.dps_log.select(char_id)
        else:
            self.go(1)
            self.pages[1].show_item(char_id)

    def add_from_database(self, char_id):
        self.go(7)
        self.dps_log.start_add(char_id)

    def roster_changed(self):
        runs = self.store.all_runs()
        self.nav.set_counts(len(self.store.characters()), len(runs), support_counts(runs)[1])
        self.home.refresh()
        self.pages[1].refresh_detail()
        self.history.changed.emit()  # (the log of someone who was removed can't be gone back to)


def _start_another_copy():
    """Start Record Book again, on its own. The exe runs from a temporary folder it unpacks itself into, and tells the programs it
    starts to use that one too: a copy started like that lost its files as this one closed and cleared the folder away
    ("Failed to remove temporary directory"). So it's told to unpack its own."""
    process, environment = QProcess(), QProcessEnvironment.systemEnvironment()
    frozen = getattr(sys, "frozen", False)
    if frozen:
        environment.insert("PYINSTALLER_RESET_ENVIRONMENT", "1")
        paths = environment.value("PATH").split(os.pathsep)
        environment.insert("PATH", os.pathsep.join(p for p in paths if not p.startswith(sys._MEIPASS)))
    process.setProcessEnvironment(environment)
    process.setProgram(sys.executable)
    process.setArguments(sys.argv[1:] if frozen else _LAUNCH)
    return process.startDetached()


def _log_crashes():
    """Write native crashes and uncaught errors to crash.log next to the app, so a silent exit leaves
    a trace (without this a crash inside Qt just closes the window)."""
    import faulthandler
    import traceback
    from datetime import datetime

    path = APP_DIR / "crash.log"
    try:  # keep the file small: only the most recent lines
        lines = path.read_text(encoding="utf-8").splitlines()
        if len(lines) > 3000:
            path.write_text("\n".join(lines[-1500:]) + "\n", encoding="utf-8")
    except OSError:
        pass
    log = open(path, "a", encoding="utf-8")
    log.write(f"\n--- started {datetime.now():%Y-%m-%d %H:%M:%S} ---\n")
    log.flush()
    faulthandler.enable(file=log, all_threads=True)

    def excepthook(kind, value, tb):
        log.write(f"{datetime.now():%H:%M:%S} uncaught error:\n{''.join(traceback.format_exception(kind, value, tb))}")
        log.flush()
        sys.__excepthook__(kind, value, tb)

    sys.excepthook = excepthook
    return log


class _Breadcrumbs(QObject):
    """Writes a short line to crash.log for every click and opened popup, so if the app ever crashes
    inside Qt (where there's no Python traceback) the log still shows what was done just before."""

    WANTS = (QEvent.Type.MouseButtonRelease, QEvent.Type.Show)

    def __init__(self, log, parent=None):
        super().__init__(parent)
        self.log = log
        self._last_click = None

    def note(self, text):
        from datetime import datetime

        self.log.write(f"{datetime.now():%H:%M:%S}  {text}\n")
        self.log.flush()

    @staticmethod
    def describe(obj):
        name = type(obj).__name__
        label = obj.objectName() or ""
        text = obj.text() if hasattr(obj, "text") and callable(obj.text) else ""
        if isinstance(text, str) and text:
            label = f"{label} '{text[:40]}'".strip()
        parent = obj.parent()
        owner = type(parent).__name__ if parent is not None else ""
        return f"{name} {label} (in {owner})".replace("  ", " ")

    def eventFilter(self, obj, event):
        kind = event.type()
        if kind == QEvent.Type.MouseButtonRelease and isinstance(obj, QWidget):
            # a click is passed up to each parent that ignores it; note only the widget clicked
            if event.timestamp() != self._last_click:
                self._last_click = event.timestamp()
                self.note(f"click  {self.describe(obj)}")
        elif kind == QEvent.Type.Show and isinstance(obj, QWidget) and obj.isWindow() and obj.windowType() in (Qt.Popup, Qt.Dialog):
            self.note(f"popup  {self.describe(obj)}")
        return False


def _collect_garbage_on_main_thread(app):
    """Python's garbage collector runs in whichever thread happens to allocate when it's due, and when that's a
    download thread it can free Qt objects (pictures, widgets left in reference cycles) off the main thread, which
    crashes Qt. So it's turned off and run here instead, on the main thread, whenever it would have been due."""
    import gc

    gc.disable()

    def collect():
        if scrolling():  # (a full one takes a while)
            return
        count, threshold = gc.get_count(), gc.get_threshold()
        if count[0] > threshold[0]:
            gc.collect(2 if count[2] > threshold[2] else 1 if count[1] > threshold[1] else 0)

    timer = QTimer(app, interval=250)
    timer.timeout.connect(collect)
    timer.start()
    return timer


def _listen_for_new_copies(app):
    """Bring this copy's window to the front whenever Record Book is started again. Listens from the
    moment the app starts, so a second launch during loading is caught too; app.main_window is set once
    the window exists."""
    from PySide6.QtNetwork import QLocalServer

    server = QLocalServer(app)
    QLocalServer.removeServer(_instance_name())  # a leftover from a copy that crashed
    server.listen(_instance_name())

    def raise_window():
        while server.hasPendingConnections():
            server.nextPendingConnection().deleteLater()
        window = getattr(app, "main_window", None)
        if window is None:  # still starting up; it's about to appear anyway
            return
        if window.isMinimized():
            window.showNormal()
        # Windows only lets the app in front take focus; flipping "stay on top" brings this one forward
        window.setWindowFlag(Qt.WindowStaysOnTopHint, True)
        window.show()
        window.setWindowFlag(Qt.WindowStaysOnTopHint, False)
        window.show()
        window.raise_()
        window.activateWindow()

    server.newConnection.connect(raise_window)
    return server


def main():
    os.chdir(APP_DIR)  # however it was started
    app = _app
    app.instance_server = _listen_for_new_copies(app)  # kept for the app's lifetime
    _crash_log = _log_crashes()  # keep the file open for the app's lifetime
    app.gc_timer = _collect_garbage_on_main_thread(app)
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(VERSION)
    app.setStyleSheet(theme.css(STYLESHEET) + look.style())
    app.breadcrumbs = _Breadcrumbs(_crash_log, app)  # MainWindow.go() notes page changes through this
    AppEvents(app, app.breadcrumbs, SelectableText(app), SmoothScroller(app), SideButtons(app), KeyboardFocus(app), *theme.install(app))
    gamedata.fit_art(app.screens())
    # a loading screen while the window is built and everything it shows is loaded; the window appears
    # once it's all ready
    from loading_screen import Preloader

    preloader = Preloader(lambda: MainWindow(Store()), _loading_screen)
    preloader.finished.connect(lambda: setattr(app, "main_window", preloader.window))
    QTimer.singleShot(0, preloader.start)
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
