"""The left panel: the pages by what they're for (your own records, then the game's data, some of them with what's in them:
characters by element, weapons by type, the End Game modes), and at the bottom links to other Genshin sites, Settings, how much
is logged, and "Log a character"."""

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QPainter, QPen
from PySide6.QtWidgets import QAbstractButton, QFrame, QHBoxLayout, QSizePolicy, QWidget

import gamedata
import look
from app_icon import SIMPLE, draw_icon
from widgets import shape_icon

LINKS = [
    ("Keqing Mains (KQM)", "https://keqingmains.com", "Theorycrafting guides and calcs"),
    ("Project Amber", "https://gi.yatta.moe", "Game data: characters, weapons, artifacts"),
    ("Lunaris", "https://lunaris.moe", "Upcoming and unreleased content"),
    ("stygian.moe", "https://stygian.moe", "Stygian Onslaught"),
]
# (page, its icon, its name)
TOP = [(0, "house", "Home"), (10, "new", "What's New")]
RECORDS = [(7, "chart", "DPS Log"), (8, "todo", "To Do List"), (6, "tiers", "Tier List Maker")]
GAME = [(1, "person", "Characters"), (2, "sword", "Weapons"), (3, "flower", "Artifacts"), (5, "buff", "Buff/Shred List"), (9, "crown", "End Game")]
PAGES = TOP + RECORDS + GAME
MODES = [("abyss", "Spiral Abyss"), ("stygian", "Stygian Onslaught"), ("theater", "Imaginarium Theater")]
OPEN_KEY = "nav_open"  # setting: which branches of the tree are open
SHORT = 750  # a panel lower than this has slimmer rows, so the smallest window shows every page
ARROW_WIDTH = 46  # clicking this much of a branch's right side opens or closes it (the rest opens its page)


class NavItem(look.Lit, QAbstractButton):
    """A row of the panel: a page with its icon, one that opens (a branch: with an arrow on its right), or something in one
    (depth 1). outside: it opens in the browser."""

    toggle_branch = Signal()

    def __init__(self, text, shape=None, depth=0, branch=False, outside=False):
        super().__init__()
        self.setText(text)
        self.setToolTip(text)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.TabFocus)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.shape, self.depth, self.branch, self.outside = shape, depth, branch, outside
        self.current = self.opened = self.narrow = False
        self.set_short(False)

    def set_short(self, short):
        self.setFixedHeight((30 if short else 32) if self.depth else (33 if short else 36))

    def set_current(self, on):
        if on != self.current:
            self.current = on
            self.update()

    def sizeHint(self):
        return QSize(180, self.height())

    def mouseReleaseEvent(self, event):
        if self.branch and not self.narrow and event.position().x() >= self.width() - ARROW_WIDTH and self.isDown():
            self.setDown(False)
            self.toggle_branch.emit()
            return
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event):
        if self.branch and event.key() in (Qt.Key_Left, Qt.Key_Right) and self.opened != (event.key() == Qt.Key_Right):
            self.toggle_branch.emit()
            return
        super().keyPressEvent(event)

    def paintEvent(self, _event):
        p = look.painter(self, smooth=False)
        boxed = self.depth or self.opened and not self.narrow  # (in an open section's box: see Section)
        box = look.snap(p, self.rect()).adjusted(*((14, 0 if self.depth else 4, -14, 0) if boxed else (10, 0, -10, 0)))
        if self.current or self.underMouse():
            fill = QColor(look.mix(look.TILE, look.SOFT, 0.16) if boxed else look.TILE)
            fill.setAlpha(255 if self.current or self.isDown() else 120)
            p.setPen(Qt.NoPen)
            p.setBrush(fill)
            look.box(p, box, 9)
        if self.hasFocus():
            look.ring(p, box, 8, 1.5, 1)
        middle = self.height() / 2
        if self.narrow:
            icon = shape_icon(self.shape or "circle", look.HIGHLIGHT if self.current else look.SOFT, 44)
            icon.paint(p, round(self.width() / 2 - 11), round(middle - 11), 22, 22)
            p.end()
            return
        if not self.depth:
            icon = shape_icon(self.shape, look.HIGHLIGHT if self.current else look.TEXT if self.opened else look.SOFT, 44)
            icon.paint(p, 22, round(middle - 11), 22, 22)
        if self.branch:
            look.chevron(p, self.width() - 27, middle, "down" if self.opened else "right", look.TEXT if self.opened else look.SOFT)
        if self.outside:
            x, y = self.width() - 30, middle - 4
            p.setPen(QPen(QColor(look.mix(look.PANEL, look.SOFT, 0.75)), 1.5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.drawLine(QPointF(x, y + 7), QPointF(x + 7, y))
            p.drawPolyline([QPointF(x + 1.5, y), QPointF(x + 7, y), QPointF(x + 7, y + 5.5)])
        p.setPen(QColor(look.TEXT if self.current or self.opened else look.SOFT))
        p.setFont(look.font(13, bold=not self.depth))
        room = QRectF(52, 0, self.width() - 52 - (40 if self.branch else 33 if self.outside else 16), self.height())
        p.drawText(room, Qt.AlignVCenter | Qt.AlignLeft,
                   p.fontMetrics().elidedText(self.text(), Qt.ElideRight, int(room.width())))
        p.end()


class Section(QWidget):
    """A branch's row with what's in it under it: in a box of their own while it's open."""

    def __init__(self, item, inside):
        super().__init__()
        self.item, self.inside = item, inside
        column = look.vbox(self, 0, 2)
        for row in (item, *inside):
            column.addWidget(row)

    def set_open(self, opened, collapsed):
        self.item.opened = opened
        for row in self.inside:
            row.setVisible(opened and not collapsed)
        self._boxed = opened and not collapsed
        self.layout().setContentsMargins(0, 0, 0, 7 if self._boxed else 0)  # (the box, and a gap to what's next)
        self.item.update()
        self.update()

    def paintEvent(self, _event):
        if self._boxed:
            p = look.painter(self, smooth=False)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(look.mix(look.PANEL, look.TILE, 0.55)))
            look.box(p, look.snap(p, self.rect().adjusted(10, 0, -10, -2)), 12)
            p.end()


class Logo(QWidget):
    """The app's icon beside its name."""

    SIDE = 30

    def __init__(self):
        super().__init__()
        self.setFixedSize(self.SIDE, self.SIDE)

    def paintEvent(self, _event):
        p = QPainter(self)
        # (a little larger than the widget: the icon has a margin of its own)
        draw_icon(p, look.snap(p, self.rect()).adjusted(-1, -1, 1, 1), look.ACCENT, self.SIDE * self.devicePixelRatioF() <= SIMPLE)
        p.end()


class NavPanel(QFrame):
    navigate = Signal(int)  # a page's number
    open_element = Signal(str)  # Characters, showing this element
    open_weapon_type = Signal(str)  # Weapons, showing this type
    open_mode = Signal(str)  # an End Game mode
    settings_requested = Signal()
    log_requested = Signal()

    WIDTH, COLLAPSED_WIDTH = 208, 60

    def __init__(self, store):
        super().__init__()
        self.setObjectName("NavPanel")
        self.store = store
        self.collapsed = False
        self._open = set(store.get_setting(OPEN_KEY, ["endgame"]) or [])
        self._page, self._mode = 0, None
        outer = look.vbox(self, (0, 22, 0, 18), 0)

        brand = self._brand_row = QHBoxLayout()
        brand.setContentsMargins(24, 0, 12, 16)
        brand.setSpacing(10)
        logo = Logo()
        self.title = look.label("Record Book", "LkBrand")
        brand.addWidget(logo)
        brand.addWidget(self.title, 1)
        self.brand = logo, self.title  # (the window can be dragged by them)
        outer.addLayout(brand)

        rows = QWidget()
        self.rows = look.vbox(rows, (0, 0, 0, 8), 2)
        self.pages = {}  # page number -> its row
        self.modes = {}  # End Game mode -> its row
        self.branches = {}  # branch -> (its row, what's in it)
        self.sections = {}  # branch -> the Section they're in
        inside = {1: ("characters", [(gamedata.pretty(e), lambda e=e: self.open_element.emit(e)) for e in look.ELEMENTS]),
                  2: ("weapons", [(gamedata.weapon_type_name(t), lambda t=t: self.open_weapon_type.emit(t)) for t in gamedata.WEAPON_TYPES]),
                  9: ("endgame", [(text, lambda m=mode: self.open_mode.emit(m)) for mode, text in MODES])}
        self.captions = []
        for title, pages in (("", TOP), ("MY RECORDS", RECORDS), ("GAME DATA", GAME)):
            if title:
                caption = QWidget()
                look.vbox(caption).addWidget(look.label(title, "LkCaption"))
                self.captions.append(caption)
                self.rows.addWidget(caption)
            for number, shape, text in pages:
                if number in inside:
                    self._branch(self.rows, number, text, shape, *inside[number])
                else:
                    self._add_page(number, NavItem(text, shape))
                    self.rows.addWidget(self.pages[number])
        self.modes = dict(zip((mode for mode, _ in MODES), self.branches["endgame"][1]))
        self.rows.addStretch()
        self.scroll = look.scroll_area(rows, bar=False)  # (the wheel scrolls it when the window is short)
        outer.addWidget(self.scroll, 1)

        foot = look.vbox(margins=(0, 6, 0, 6), spacing=2)
        self._branch(foot, None, "Genshin sites", "globe", "links",
                     [(name, lambda url=url: QDesktopServices.openUrl(QUrl(url))) for name, url, _tip in LINKS])
        for item, (_name, url, tip) in zip(self.branches["links"][1], LINKS):
            item.setToolTip(f"{tip}\n{url}")
        settings = NavItem("Settings", "gear")
        settings.clicked.connect(self.settings_requested)
        foot.addWidget(settings)
        outer.addLayout(foot)
        self.items = [settings, *self.pages.values(), self.branches["links"][0]]

        self.counts = QWidget()
        counts = look.vbox(self.counts, (24, 8, 12, 12), 1)
        self.logged, self.runs = look.label("", "LkTitle"), look.label("", "LkBody")
        counts.addWidget(self.logged)
        counts.addWidget(self.runs)
        outer.addWidget(self.counts)
        self.log_button = look.push_button("Log a character", "LkMain", self.log_requested.emit,
                                           "Add a character to your Record Book")
        self.log_button.setFixedHeight(42)
        self._button_row = look.hbox(margins=(24, 0, 24, 0))
        self._button_row.addWidget(self.log_button)
        outer.addLayout(self._button_row)
        self._short = False
        self._space_captions()
        self._show_branches()
        self.set_current(0)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        short = self.height() < SHORT
        if short != self._short:
            self._short = short
            for item in self.findChildren(NavItem):
                item.set_short(short)
            self._space_captions()

    def _space_captions(self):
        for caption in self.captions:
            caption.layout().setContentsMargins(24, 12 if self._short else 18, 0, 4 if self._short else 6)

    def _add_page(self, number, item):
        item.clicked.connect(lambda _=False, n=number: self.navigate.emit(n))
        self.pages[number] = item

    def _branch(self, rows, number, text, shape, key, children):
        """A row that opens its page, with an arrow that shows what's in it (number None: only the arrow)."""
        item = NavItem(text, shape, branch=True)
        item.toggle_branch.connect(lambda: self._toggle(key))
        if number is None:
            item.clicked.connect(lambda: self._toggle(key))
        else:
            self._add_page(number, item)
        inside = []
        for name, action in children:
            child = NavItem(name, depth=1, outside=number is None)
            child.clicked.connect(lambda _=False, a=action: a())
            inside.append(child)
        self.branches[key] = (item, inside)
        self.sections[key] = Section(item, inside)
        rows.addWidget(self.sections[key])

    def _toggle(self, key):
        self._open ^= {key}
        self.store.set_setting(OPEN_KEY, sorted(self._open))
        self._show_branches()
        if key in self._open and key != "links":
            QTimer.singleShot(0, lambda: self._show_inside(key))

    def _show_inside(self, key):
        """What was just opened comes into view, where the panel is too low for it (its own row stays there, too)."""
        item, inside = self.branches[key]
        self.scroll.ensureWidgetVisible(inside[-1], 0, 8)
        self.scroll.ensureWidgetVisible(item, 0, 0)

    def _show_branches(self):
        for key, section in self.sections.items():
            section.set_open(key in self._open, self.collapsed)
        self._show_current()

    # ----- what the window tells it -----
    def set_current(self, number, mode=None):
        """The page on screen (mode: which End Game mode it shows)."""
        self._page, self._mode = number, mode
        self._show_current()

    def _show_current(self):
        inside = self._page == 9 and self._mode in self.modes and "endgame" in self._open and not self.collapsed
        for number, item in self.pages.items():
            item.set_current(number == self._page and not inside)
        for mode, item in self.modes.items():
            item.set_current(inside and mode == self._mode)

    def set_counts(self, characters, runs, teams):
        plural = lambda n, word: f"{n} {word}{'' if n == 1 else 's'}"
        self.logged.setText(f"{plural(characters, 'character')} logged")
        self.runs.setText(f"{plural(runs, 'run')} in {plural(teams, 'team')}")

    def set_collapsed(self, collapsed):
        self.collapsed = collapsed
        for item in self.items:
            item.narrow = collapsed
            item.update()
        for widget in (self.title, self.counts, *self.captions):
            widget.setVisible(not collapsed)
        self.log_button.setText("+" if collapsed else "Log a character")
        side = 10 if collapsed else 24
        self._brand_row.setContentsMargins(15 if collapsed else 24, 0, 12, 16)
        self._button_row.setContentsMargins(side, 0, side, 0)
        self._show_branches()
