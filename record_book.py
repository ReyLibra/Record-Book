"""Record Book: log your Genshin Impact characters, builds and DPS.

Run with:  python record_book.py   (or "Record Book.exe", built with build.py)
Data is stored in record_book.db next to the program. Game data comes from
Project Amber (gi.yatta.moe) through ambr-py.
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

if __name__ == "__main__":  # (when imported, e.g. by a test, the caller sets the look)
    theme.load(DB_PATH)
_LAUNCH = [os.path.abspath(sys.argv[0])] + sys.argv[1:]  # to start again after changing the look

from PySide6.QtCore import QEvent, QMimeData, QObject, QProcess, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QDrag
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

import gamedata
from app_info import APP_DIR, APP_NAME, VERSION
import buff_scan
import buffs_page
import weapon_sources
from buffs_page import BuffsPage
import servers
from character_page import CharacterPage
from database_pages import BrowsePage
from dps_log_page import DpsLogPage
from endgame_page import EndGamePage
from home_page import HomePage
from log_page import LogPage
from settings_dialog import SettingsDialog
from store import Store
from tier_list_page import TierListPage
from todo_page import TodoPage
from widgets import BAR_BORDER, ICON_SIZE, STYLESHEET, SelectableText, SmoothScroller, shape_icon

PIN_MIME = "application/x-recordbook-pin"
LINKS = [
    ("Keqing Mains (KQM)", "https://keqingmains.com", "Theorycrafting guides and calcs"),
    ("Project Amber", "https://gi.yatta.moe", "Game data: characters, weapons, artifacts"),
    ("Lunaris", "https://lunaris.moe", "Upcoming and unreleased content"),
    ("stygian.moe", "https://stygian.moe", "Stygian Onslaught"),
]
NAV_ICON = theme.color("#d8d9db")
MAX_RECENT_SHOWN = 3
BUFF_SCAN_DELAY_MS = 1500  # after the window comes up, before any kits that need reading are read
TALENT_BOOSTS_KEY = "talent_boosts"  # gamedata.TALENT_BOOSTS, saved
TALENTS_BASE_KEY = "talents_base"  # the saved talent levels are base ones (constellation levels added when shown)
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


# ---------- left navigation ----------
class NavPanel(QFrame):
    navigate = Signal(int)
    settings_requested = Signal()

    COLLAPSED_WIDTH = 60

    def __init__(self):
        super().__init__()
        self.setObjectName("NavPanel")
        self.collapsed = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 14, 0, 14)
        layout.setSpacing(2)

        self.group = QButtonGroup(self)
        self.buttons = []
        self.sections = []  # the DATABASE / TOOLS headings (hidden when the panel is collapsed)
        self.rule = QFrame()
        self.rule.setFrameShape(QFrame.HLine)
        self.rule.setStyleSheet(f"color: {BAR_BORDER};")

        entries = [(0, "house", "Home"), "DATABASE", (1, "circle", "Characters"), (2, "square", "Weapons"),
                   (3, "triangle", "Artifacts"), (9, "crown", "End Game"), "TOOLS", (7, "chart", "DPS Log"),
                   (5, "buff", "Buff/Shred List"), (6, "tiers", "Tier List Maker"), (8, "todo", "To Do List")]
        for entry in entries:
            if isinstance(entry, str):
                if not self.sections:
                    layout.addWidget(self.rule)
                section = QLabel(entry)
                section.setObjectName("NavSection")
                self.sections.append(section)
                layout.addWidget(section)
                continue
            index, shape, text = entry
            btn = QPushButton(shape_icon(shape, NAV_ICON), text)
            btn.setIconSize(ICON_SIZE)
            btn.setCheckable(True)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setToolTip(text)
            btn.setProperty("label", text)
            btn.setProperty("shape", shape)
            btn.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            btn.toggled.connect(lambda on, b=btn: self._recolor(b, on))
            self.group.addButton(btn, index)
            self.buttons.append(btn)
            layout.addWidget(btn)
        layout.addStretch()
        # links to other Genshin sites, under a heading that opens and closes them (closed to start)
        self.links_toggle = QPushButton()
        self.links_toggle.setObjectName("NavLinks")
        self.links_toggle.setCursor(Qt.PointingHandCursor)
        self.links_toggle.setToolTip("Links to other Genshin sites")
        self.links_toggle.clicked.connect(lambda: self._show_links(not self.links.isVisible()))
        layout.addWidget(self.links_toggle)
        self.links = QWidget()
        links = QVBoxLayout(self.links)
        links.setContentsMargins(0, 0, 0, 4)
        links.setSpacing(0)
        for name, url, tip in LINKS:
            btn = QPushButton(f"{name}  ↗")
            btn.setObjectName("NavLink")
            btn.setCursor(Qt.PointingHandCursor)
            btn.setToolTip(f"{tip}\n{url}")
            btn.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            btn.clicked.connect(lambda _=False, url=url: QDesktopServices.openUrl(QUrl(url)))
            links.addWidget(btn)
        layout.addWidget(self.links)
        self._show_links(False)
        # the settings popup: look, Traveler, unreleased content, launch, Update data
        self.settings_button = QPushButton(shape_icon("gear", NAV_ICON), "Settings")
        self.settings_button.setIconSize(ICON_SIZE)
        self.settings_button.setCursor(Qt.PointingHandCursor)
        self.settings_button.setToolTip("Settings")
        self.settings_button.setProperty("label", "Settings")
        self.settings_button.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.settings_button.clicked.connect(self.settings_requested)
        layout.addWidget(self.settings_button)
        self.group.idClicked.connect(self.navigate)
        self.buttons[0].setChecked(True)

    @staticmethod
    def _recolor(btn, active):
        """The current page's icon turns blue with its label, like Prydwen's sidebar."""
        btn.setIcon(shape_icon(btn.property("shape"), theme.accent_hex() if active else NAV_ICON))

    def set_current(self, index):
        self.group.button(index).setChecked(True)

    def _show_links(self, shown):
        self.links.setVisible(shown and not self.collapsed)
        arrow = "▾" if shown else "▸"
        self.links_toggle.setText(f"LINKS  {arrow}")
        self._links_open = shown

    def set_collapsed(self, collapsed):
        self.collapsed = collapsed
        for btn in self.buttons + [self.settings_button]:
            btn.setText("" if collapsed else btn.property("label"))
        for section in self.sections:
            section.setVisible(not collapsed)
        self.links_toggle.setVisible(not collapsed)
        self._show_links(self._links_open)


# ---------- header: title, pinned and recent characters ----------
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

        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 3, 4, 3)
        layout.setSpacing(2)
        label = QLabel(name)
        label.setAttribute(Qt.WA_TransparentForMouseEvents)
        pin = QToolButton()
        pin.setObjectName("ChipPin")
        pin.setIcon(shape_icon("pin", theme.accent_hex() if pinned else theme.color("#8c909b")))
        pin.setIconSize(QSize(14, 14))
        pin.setCursor(Qt.PointingHandCursor)
        pin.setToolTip("Unpin" if pinned else "Pin to the left")
        pin.clicked.connect(lambda: self.pin_toggled.emit(self.char_id))
        layout.addWidget(label)
        layout.addWidget(pin)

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
        self.layout_ = QHBoxLayout(self)
        self.layout_.setContentsMargins(0, 0, 0, 0)
        self.layout_.setSpacing(6)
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


class Header(QFrame):
    toggle_nav = Signal()
    open_character = Signal(str)

    def __init__(self, store):
        super().__init__()
        self.setObjectName("Header")
        self.store = store
        self.pins = store.get_setting("pins", [])  # [{"id", "name"}], in display order
        self.recent = store.get_setting("recent", [])  # [{"id", "name"}], newest first

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 8, 16, 8)
        layout.setSpacing(6)

        top = QHBoxLayout()
        toggle = QToolButton()
        toggle.setObjectName("NavToggle")
        toggle.setText("☰")
        toggle.setCursor(Qt.PointingHandCursor)
        toggle.setToolTip("Show or hide the navigation panel")
        toggle.clicked.connect(self.toggle_nav)
        title = QLabel("Record Book")
        title.setObjectName("Title")
        top.addWidget(toggle)
        top.addWidget(title)
        top.addStretch()

        bottom = QHBoxLayout()
        bottom.setContentsMargins(6, 0, 0, 0)
        self.pin_bar = PinBar()
        self.pin_bar.reordered.connect(self._reordered)
        self.recent_row = QHBoxLayout()
        self.recent_row.setSpacing(6)
        self.hint = QLabel()
        self.hint.setObjectName("HeaderHint")
        bottom.addWidget(self.pin_bar)
        bottom.addStretch()
        bottom.addWidget(self.hint)
        bottom.addLayout(self.recent_row)

        layout.addLayout(top)
        layout.addLayout(bottom)
        self._recent_chips = []
        self.rebuild()

    def visit(self, char_id, name):
        self.recent = [{"id": char_id, "name": name}] + [r for r in self.recent if r["id"] != char_id]
        self.recent = self.recent[:10]
        self.store.set_setting("recent", self.recent)
        self.rebuild()

    def forget(self, char_id):
        """Drop a character from pins and recents (e.g. after it is removed)."""
        self.pins = [p for p in self.pins if p["id"] != char_id]
        self.recent = [r for r in self.recent if r["id"] != char_id]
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
        for chip in self._recent_chips:
            _discard(chip)
        pinned_ids = {p["id"] for p in self.pins}
        # logged characters only (older lists also hold database pages that were browsed)
        recent = [r for r in self.recent if r["id"] not in pinned_ids and self.store.character(r["id"])][:MAX_RECENT_SHOWN]
        self._recent_chips = [self._chip(r, False) for r in recent]
        for chip in self._recent_chips:
            self.recent_row.addWidget(chip)
        self.hint.setText("Recently visited:" if recent else "Characters whose log you open will show up here")


class Footer(QFrame):
    def __init__(self):
        super().__init__()
        self.setObjectName("Footer")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 5, 16, 5)
        self.status = QLabel("")
        self.count = QLabel("")
        source = QLabel(f"Game data: Project Amber (gi.yatta.moe)  ·  v{VERSION}")
        layout.addWidget(self.status)
        layout.addStretch()
        layout.addWidget(self.count)
        layout.addSpacing(20)
        layout.addWidget(source)


# ---------- main window ----------
class MainWindow(QMainWindow):
    updating = Signal(bool)  # Update data started / finished (the Settings popup's button follows it)
    index_ready = Signal(bool)  # the game data arrived (False: it couldn't be loaded); the loading screen waits for it

    def __init__(self, store):
        super().__init__()
        self.store = store
        # the game data loads in the background while the pages are built (it's handed to them when it arrives,
        # once the window is finished)
        gamedata.run_async(gamedata.fetch_index, self.index_loaded)
        # which talent each constellation raises (filled in after startup), and whether the saved talent levels
        # are base ones yet (then the constellation's levels are added wherever they're shown)
        gamedata.TALENT_BOOSTS.update(store.get_setting(TALENT_BOOSTS_KEY, {}) or {})
        gamedata.TALENTS["base"] = bool(store.get_setting(TALENTS_BASE_KEY, False))
        self.setWindowTitle(f"{APP_NAME} {VERSION}")
        self.setWindowIcon(shape_icon("book", theme.accent_hex(), 64))
        self.resize(1440, 860)
        self.setMinimumSize(1100, 700)

        root = QWidget()
        root.setObjectName("Root")
        self.setCentralWidget(root)
        outer = QHBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        self.nav = NavPanel()
        self.header = Header(store)
        self.footer = Footer()
        self.server = store.get_setting("server", servers.DEFAULT)
        self.home = HomePage(store, self.server)
        self.dps_log = DpsLogPage(store)
        self.todo = TodoPage(store)
        self.endgame = EndGamePage(store)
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
        ]
        self.log_page = self.pages[4]
        self.pages[5].open_character.connect(self.open_guide)
        self.stack = QStackedWidget()
        for page in self.pages:
            self.stack.addWidget(page)

        right = QVBoxLayout()
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(0)
        right.addWidget(self.header)
        right.addWidget(self.stack, 1)
        right.addWidget(self.footer)
        outer.addWidget(self.nav)
        outer.addLayout(right, 1)

        self.nav.navigate.connect(self.go)
        self.nav.settings_requested.connect(self.open_settings)
        self.traveler = store.get_setting("traveler", "Aether")
        if self.traveler not in gamedata.TWINS:
            self.traveler = "Aether"
        self.show_unreleased = bool(store.get_setting("show_unreleased", False))
        self._updating = False
        self.header.toggle_nav.connect(self.toggle_nav)
        self.header.open_character.connect(self.open_from_header)
        # "Recently visited" is the log pages (where runs are recorded), so only open_log() adds to it
        self.home.message.connect(self.footer.status.setText)
        self.dps_log.roster_changed.connect(self.roster_changed)
        self.dps_log.removed.connect(self.header.forget)
        self.dps_log.open_log.connect(self.open_log)
        self.dps_log.selector.mode_changed.connect(lambda _mode: self.home.refresh())
        self.log_page.back_home.connect(lambda: self.go(7))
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
        self.endgame.loaded.connect(lambda: self.home.set_timers(self.endgame.timers()))
        self.todo.changed.connect(self._todo_changed)
        characters_page = self.pages[1]
        # (browsing the database's character pages isn't a visit: "Recently visited" is for logged characters)
        characters_page.add_requested.connect(self.add_from_database)
        characters_page.open_home.connect(self.open_character)
        characters_page.open_log.connect(self.open_log)
        characters_page.build_saved.connect(self._builds_changed)
        for page in self.pages[1:]:
            page.message.connect(self.footer.status.setText)

        self.roster_changed()
        self.footer.status.setText("Loading game data…")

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
        if getattr(self, "_revealed", False):  # (Update data: new characters' constellations, then their kits)
            self._fill_talent_boosts(self.full_index, then=lambda: self._scan_buffs(self.full_index))
        else:
            self._scan_buffs(self.full_index)  # (waits for the window: see revealed())
        self._refresh_sources()
        self.index_ready.emit(True)

    def _refresh_sources(self, force=False):
        """Read the weapons' sources (event, wish, crafting…) from the wiki again in the background, when the
        saved copy is old or a weapon (new, upcoming, unreleased) still has none; force: Update data."""
        if getattr(self, "_sources_running", False):
            return
        if not force and not weapon_sources.needs_refresh(self.full_index.weapons.values()):
            return
        self._sources_running = True

        def done(_count, error):
            self._sources_running = False
            if not error:
                self.pages[2].sources_updated()

        gamedata.run_async(weapon_sources.refresh, done)

    def _show_index(self):
        """Hand every page the game index with only the chosen Traveler twin, and unreleased characters and
        weapons only when they're shown (a logged character stays either way, so its record still works)."""
        logged = {r["char_id"] for r in self.store.characters()}
        self.index = gamedata.for_traveler(self.full_index, self.traveler, keep=logged,
                                           show_unreleased=self.show_unreleased)
        tiers = self.pages[6]  # the Tier List Maker can add the other twin's pictures
        tiers.full_index, tiers.traveler = self.full_index, self.traveler
        self.endgame.set_full_index(self.full_index)  # its line-ups can show unreleased characters
        for page in self.pages:
            page.set_index(self.index)
        self._todo_changed()

    def open_settings(self):
        SettingsDialog(self).exec()

    def restart(self):
        """Start Record Book again (to apply a new look): this copy stops listening for new copies first,
        so the new one doesn't just hand over to it."""
        app = QApplication.instance()
        server = getattr(app, "instance_server", None)
        if server is not None:
            server.close()
        if getattr(sys, "frozen", False):
            QProcess.startDetached(sys.executable, sys.argv[1:])
        else:
            QProcess.startDetached(sys.executable, _LAUNCH)
        app.quit()

    def set_traveler(self, twin):
        """Settings' Traveler toggle: show Aether or Lumine everywhere."""
        if twin == self.traveler:
            return
        self.traveler = twin
        self.store.set_setting("traveler", twin)
        if getattr(self, "full_index", None):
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
        if getattr(self, "full_index", None):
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
        old = getattr(self, "full_index", None)
        self._updating = True
        self.updating.emit(True)
        self.footer.status.setText("Updating game data…")

        def done(index, error):
            self._updating = False
            self.updating.emit(False)
            if error:
                self.footer.status.setText(f"Couldn't update game data (check your internet connection): {error}")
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
        if getattr(self, "full_index", None) and getattr(self, "_scan_waiting", False):
            self._scan_waiting = False
            # (which talents constellations raise first: what's shown depends on it)
            QTimer.singleShot(BUFF_SCAN_DELAY_MS, lambda: self._fill_talent_boosts(
                self.full_index, then=lambda: self._scan_buffs(self.full_index)))

    def _fill_talent_boosts(self, index, then=None):
        """Read which talent each character's constellations raise, for the ones not read yet (one kit at a
        time, after startup), save it, then turn saved talent levels into base ones once."""
        todo = [cid for cid in index.characters if str(cid) not in gamedata.TALENT_BOOSTS]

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
        self.home.refresh()
        log = self.pages[4]
        if getattr(log, "char_id", None):
            log.show_character(log.char_id)

    def _scan_buffs(self, index):
        """Read characters' kits for the buffs and shreds they give the team (buff_scan) and save them for the
        Buffs page: only the kits not read yet by this version of the scanner (new characters, or all of them
        after the scanner changed), and unreleased ones (their kits change between test builds). One kit at a
        time, saved as it goes, so the window stays smooth and a scan cut short carries on next time."""
        if getattr(self, "_buff_scan_running", False):  # e.g. Update data pressed during a scan
            return
        if not getattr(self, "_revealed", False):  # (during startup it waits for the window: see revealed())
            self._scan_waiting = True
            return
        buffs = self.pages[5]
        versions = buffs.scan_versions()
        todo = [
            (cid, c.name) for cid, c in index.characters.items()
            if (versions.get(str(cid)) != buff_scan.VERSION or cid in index.unreleased)
            and not c.name.startswith("Lumine (")  # Lumine has the same kits as Aether
        ]
        if not todo:
            return
        status = self.footer.status.text()
        saved = self.store.get_setting(buffs_page.AUTO_KEY, {}) or {}
        before = json.dumps(saved, sort_keys=True)
        self._buff_scan_running = True
        total = len(todo)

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
                next_kit(n + 1)

            gamedata.run_async(lambda: buff_scan.scan_character(cid, name), done)

        def finish():
            self._buff_scan_running = False
            save()
            if json.dumps(saved, sort_keys=True) != before:  # (a rebuild only when a buff actually changed)
                buffs.reload()
                self.footer.status.setText(f"{status} · Buffs: read {total} kit(s), the list is up to date")
            else:
                self.footer.status.setText(status)

        next_kit()

    def go(self, index):
        if index == 1:  # entering Characters always starts at the all-characters grid
            self.pages[1].show_grid()
        self.stack.setCurrentIndex(index)
        self.nav.set_current(7 if index == 4 else index)  # the character log belongs to the DPS Log
        crumbs = getattr(QApplication.instance(), "breadcrumbs", None)
        if crumbs:
            crumbs.note(f"page   {type(self.pages[index]).__name__}")

    def open_log(self, char_id):
        self.log_page.show_character(char_id)
        self.go(4)
        self.visit(char_id)

    def _log_changed(self):
        self.dps_log.reload_roster()
        self.dps_log.refresh_card()
        self.home.refresh()
        self.roster_changed()

    def _builds_changed(self):
        """Builds edited on the Characters list: the pages showing them catch up."""
        self.dps_log.reload_roster()
        self.dps_log.refresh_card()
        self.home.refresh()

    def _todo_changed(self):
        self.home.set_tasks(self.todo.top_tasks(20), self.todo.weekday())  # (Home shows as many as fit)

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
        if self.nav.collapsed:
            width = NavPanel.COLLAPSED_WIDTH
        else:  # 10% of the window, but never clipping a label
            width = max(130, round(self.width() * 0.10), max(b.sizeHint().width() for b in self.nav.buttons))
        self.nav.setFixedWidth(width)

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
        n = len(self.store.characters())
        self.footer.count.setText(f"{n} character{'s' if n != 1 else ''} logged")
        self.pages[1].refresh_detail()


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

    def __init__(self, log, parent=None):
        super().__init__(parent)
        self.log = log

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
            if event.timestamp() != getattr(self, "_last_click", None):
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
    # ambr-py keeps a small cache in "./.cache"; make "." the app's folder however it was started
    os.chdir(APP_DIR)
    app = QApplication(sys.argv)
    app.instance_server = _listen_for_new_copies(app)  # kept for the app's lifetime
    _crash_log = _log_crashes()  # keep the file open for the app's lifetime
    app.gc_timer = _collect_garbage_on_main_thread(app)
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(VERSION)
    app.setStyleSheet(theme.css(STYLESHEET))
    theme.install(app)
    scroller = SmoothScroller(app)
    app.installEventFilter(scroller)
    app.installEventFilter(SelectableText(app))  # text anywhere can be highlighted and copied
    breadcrumbs = _Breadcrumbs(_crash_log, app)
    app.installEventFilter(breadcrumbs)
    app.breadcrumbs = breadcrumbs  # MainWindow.go() notes page changes through this
    # a loading screen while the window is built and everything it shows is loaded; the window appears
    # once it's all ready
    from loading_screen import Preloader

    preloader = Preloader(lambda: MainWindow(Store()))
    preloader.finished.connect(lambda: setattr(app, "main_window", preloader.window))
    QTimer.singleShot(0, preloader.start)
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
