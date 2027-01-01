"""Settings popup (from the left panel): the look, the Traveler twin, unreleased content, what the app opens on,
and updating the game data and Record Book itself."""

from PySide6.QtCore import QRectF, Qt, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QPen
from PySide6.QtWidgets import QAbstractButton, QButtonGroup, QGridLayout, QSizePolicy, QWidget

import gamedata
import look
import theme
import updates
from app_info import VERSION
from depth import Meter, PageGround, RaisedPanel, draw_lit, draw_pressed, draw_raised, draw_shadow
from dialogs import MARGIN, Popup
from look import Panel, Segments, label, rounded

WIDTH = 720
THEMES_ACROSS = 6


class ThemeButton(look.Lit, QAbstractButton):
    """A theme to pick: its colour and name."""

    def __init__(self, key):
        super().__init__()
        self.key = key
        self.setText(theme.THEME_NAMES[key])
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(40)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.color = QColor(look.ACCENT)

    def set_mode(self, mode):
        """The standard theme's colour is its own in dark and light."""
        self.color = QColor(*theme.ELEMENT_ACCENTS.get(self.key, theme.DEFAULT_ACCENTS[mode]))
        self.update()

    def paintEvent(self, _event):
        p = look.painter(self, smooth=False)
        on, active = self.isChecked(), self.underMouse() or self.hasFocus()
        area = look.snap(p, self.rect()).adjusted(1, 0, -1, -4)
        draw_shadow(p, area, 12, 0.25)
        draw_pressed(p, area, 12, look.TILE, 0.4) if on else draw_raised(p, area, 12)
        draw_lit(p, QRectF(area.x() + 8, area.y() + 8, 22, area.height() - 16), 7, self.color.name(), 0.8)
        if on or active:
            look.ring(p, area, 11, 2 if on else 1.2, 1)
        p.setPen(QColor(look.TEXT))
        p.setFont(look.font(13, bold=True))
        room = area.width() - 42
        p.drawText(QRectF(area.x() + 37, area.y(), room, area.height()), Qt.AlignVCenter,
                   p.fontMetrics().elidedText(self.text(), Qt.ElideRight, int(room)))
        p.end()


class LookPreview(QAbstractButton):
    """Light or dark to pick: a small picture of the app in it."""

    #       page       left panel  a box      a line     words
    LOOKS = {"dark": ("#161617", "#1b1b1d", "#28282b", "#3e3e43", "#94949b", ("#3d2350", "#22484f", "#4b2a14")),
             "light": ("#ffffff", "#f4f7ff", "#eef1fd", "#dde3f8", "#9aa3c4", ("#eadcf6", "#d3eef3", "#f6dfd0"))}

    def __init__(self, mode, tooltip):
        super().__init__()
        self.mode, self.accent = mode, QColor(look.ACCENT)
        self.setText(mode.title())
        self.setToolTip(tooltip)
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_Hover)
        self.setFixedHeight(128)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)

    def set_accent(self, color):
        self.accent = color
        self.update()

    def paintEvent(self, _event):
        p = look.painter(self, smooth=False)
        a = look.snap(p, self.rect()).adjusted(2, 2, -2, -30)
        page, side, box, line, words, colours = self.LOOKS[self.mode]
        draw_shadow(p, a, 12, 0.3)
        p.setClipPath(rounded(a, 12, 12, 12, 12))
        p.fillRect(a, QColor(page))
        panel = a.width() * 0.2
        p.fillRect(QRectF(a.x(), a.y(), panel, a.height()), QColor(side))
        p.setPen(Qt.NoPen)

        def bar(x, y, w, h, color, r=4):
            p.setBrush(QColor(color))
            look.box(p, QRectF(x, y, w, h), r)

        for n in range(4):
            bar(a.x() + 8, a.y() + 10 + n * 14, panel - 16, 8, box if n else self.accent, 3)
        left, wide = a.x() + a.width() * 0.24, a.width() * 0.72
        bar(left, a.y() + 9, wide * 0.55, 9, line)
        bar(left + wide - 38, a.y() + 9, 38, 9, self.accent)
        each = (wide - 12) / 3
        for n, color in enumerate(colours):
            x = left + n * (each + 6)
            bar(x, a.y() + 26, each, a.height() - 36, color, 6)
            bar(x + 7, a.bottom() - 24, each * 0.5, 5, words, 2)
        p.setClipping(False)
        on, active = self.isChecked(), self.underMouse() or self.hasFocus()
        p.setPen(QPen(QColor(look.HIGHLIGHT if on or active else look.LINE), 2.4 if on else 1.2))
        p.setBrush(Qt.NoBrush)
        look.box(p, a, 12)
        look.write(p, look.font(13, bold=True), look.TEXT if on else look.SOFT,
                   QRectF(0, self.height() - 26, self.width(), 24), Qt.AlignCenter, self.text())
        p.end()


def _section(title=""):
    """(a raised card, its layout) for some settings that belong together."""
    box = RaisedPanel(look.CARD, 12)
    v = look.vbox(box, (20, 15, 20, 17), 13)
    if title:
        v.addWidget(label(title, "LkCardTitle"))
    return box, v


def _setting(title, about, control=None):
    """A setting's name and what it does, with its choices on the right."""
    row = look.hbox(spacing=16)
    words = look.vbox(spacing=1)
    words.addWidget(label(title, "LkTitle"))
    words.addWidget(label(about))
    row.addLayout(words, 1)
    if control is not None:
        row.addWidget(control, 0, Qt.AlignVCenter)
    return row


def _choice(options, current, on_pick):
    """options: [(value, text, tooltip)]."""
    out = Segments([(str(value), text, tip) for value, text, tip in options], str(current))
    values = {str(value): value for value, _text, _tip in options}
    out.picked.connect(lambda key: on_pick(values[key]))
    return out


class UpdateRow(QWidget):
    """Record Book's own version: whether there's a newer one, and getting it."""

    def __init__(self, window):
        super().__init__()
        self.window_, self.updater = window, window.updater
        v = look.vbox(self, 0, 10)
        self.about = label("")
        self.about.setWordWrap(True)
        self.page = look.push_button("Release notes", "LkTile", lambda: QDesktopServices.openUrl(QUrl(updates.PAGE)), updates.PAGE)
        self.check = look.push_button("Check for updates", "LkTile", self._check, "Look for a newer version on GitHub")
        self.go = look.push_button("", "LkMain", self._go)
        row = look.hbox(spacing=8)
        words = look.vbox(spacing=1)
        words.addWidget(label(f"Record Book {VERSION}", "LkTitle"))
        words.addWidget(self.about)
        row.addLayout(words, 1)
        row.addSpacing(8)
        for button in (self.page, self.check, self.go):
            row.addWidget(button, 0, Qt.AlignVCenter)
        v.addLayout(row)
        self.bar = Meter(0, look.HIGHLIGHT)
        v.addWidget(self.bar)
        self.updater.changed.connect(self.sync)
        self.sync()

    def _check(self):
        self.updater.cancel() if self.updater.state == "downloading" else self.updater.check()

    def _go(self):
        self.updater.get() if self.updater.state == "available" else self.window_.install_update()

    def sync(self):
        u, can = self.updater, updates.CAN_INSTALL
        state, new = u.state, u.release.version if u.release else ""
        self.about.setText({"idle": "See whether there's a newer version", "checking": "Looking on GitHub…",
                            "newest": "You have the newest version", "failed": u.problem,
                            "available": f"Version {new} is available" + ("" if can else ". Get it from the download page"),
                            "downloading": f"Downloading version {new}, {u.share:.0%}",
                            "ready": f"Version {new} is ready to install",
                            "installing": f"Installing version {new}. Record Book restarts in a moment…"}[state])
        self.page.setVisible(state in ("available", "failed"))
        self.page.setText("Release notes" if state == "available" and can else "Download page")
        self.check.setVisible(state not in ("available", "ready", "installing"))
        self.check.setEnabled(state != "checking")
        self.check.setText({"downloading": "Cancel", "checking": "Checking…", "failed": "Try again"}.get(state, "Check for updates"))
        self.go.setVisible(state == "ready" or state == "available" and can)
        self.go.setText("Restart and update" if state == "ready" else f"Update to {new}")
        self.go.setToolTip("Record Book closes and opens again as the new version" if state == "ready" else
                           "Download it, then Record Book restarts. Your records stay as they are.")
        self.bar.setVisible(state == "downloading")
        self.bar.set_share(u.share)


class SettingsDialog(Popup):
    def __init__(self, window):
        super().__init__(window, "", WIDTH)
        self.window_ = window
        store = window.store
        self._look = (store.get_setting("appearance", "dark"), store.get_setting("theme", "default"), theme.picked_size())
        self._chosen = list(self._look)

        self.panel.setProperty("deep", "true")  # (coloured by look.style(), for the cards to stand out from)
        self.body.setContentsMargins(24, 18, 10, 16)
        self.body.setSpacing(12)
        self.head = QWidget()
        head = look.hbox(self.head, (0, 0, 14, 0))  # (the scrollbar is beyond this, in a small window)
        head.addWidget(label("Settings", "LkName"), 1)
        head.addWidget(look.close_button(self.reject))
        self.body.addWidget(self.head)

        self.scroll = look.scroll_area()
        self.content = PageGround()
        page = look.vbox(self.content, (0, 0, 4, 10), 12)  # (the last card's shadow)
        self.scroll.setWidget(self.content)
        self.body.addWidget(self.scroll, 1)

        # ----- look -----
        box, v = _section("Look")
        page.addWidget(box)
        looks = look.hbox(spacing=16)
        self._look_group = QButtonGroup(self)
        self.looks = {}
        for mode, tip in (("dark", "The dark look (standard)"), ("light", "A soft light look, easy on the eyes")):
            button = self.looks[mode] = LookPreview(mode, tip)
            button.setChecked(mode == self._chosen[0])
            button.clicked.connect(lambda _=False, m=mode: self._pick_look(0, m))
            self._look_group.addButton(button)
            looks.addWidget(button, 1)
        v.addLayout(looks)
        v.addLayout(_setting("Theme", "The accent colour across the app"))
        grid = QGridLayout()
        grid.setSpacing(8)
        self._theme_group = QButtonGroup(self)
        self.themes = {}
        for n, key in enumerate(theme.THEMES):
            button = self.themes[key] = ThemeButton(key)
            button.setChecked(key == self._chosen[1])
            button.clicked.connect(lambda _=False, k=key: self._pick_look(1, k))
            self._theme_group.addButton(button)
            grid.addWidget(button, n // THEMES_ACROSS, n % THEMES_ACROSS)
        for column in range(THEMES_ACROSS):
            grid.setColumnStretch(column, 1)
        v.addLayout(grid)
        screen = window.screen()
        room, whole = (area.size() * theme.size() for area in (screen.availableGeometry(), screen.geometry()))  # (as at 100%)
        fitting, auto = theme.sizes_for(room.width(), room.height()), theme.auto_size(
            whole.width(), whole.height(), screen.devicePixelRatio() / theme.size())
        self.sizes = look.Combo()
        self.sizes.addItem(f"Auto ({auto:.0%})", "auto")
        for size in theme.SIZES:
            if size in fitting or size == theme.picked_size():
                self.sizes.addItem(f"{size:.0%}", size)
        self.sizes.setCurrentIndex(self.sizes.findData(theme.picked_size()))
        self.sizes.setToolTip("Auto makes everything smaller on a screen with less room.\nSizes too large for this screen aren't listed.")
        self.sizes.setAccessibleName("App scaling")
        self.sizes.activated.connect(lambda n: self._pick_look(2, self.sizes.itemData(n)))
        v.addLayout(_setting("App scaling", "How large everything is: text, pictures and buttons", self.sizes))
        v.addLayout(_setting("Moving background", "The map lines behind the pages sway and slowly change", _choice(
            [(True, "On", "They move while Record Book is the window in front"), (False, "Off", "They stay still")],
            bool(store.get_setting("moving_lines", True)), self._set_moving)))
        self.restart_bar = Panel(look.TILE, 12)
        row = look.hbox(self.restart_bar, (16, 9, 10, 9))
        row.addWidget(label("Record Book restarts to apply the new look."), 1)
        self.apply_button = look.push_button("Apply and restart", "LkMain", self._apply_look)
        row.addWidget(self.apply_button)
        v.addWidget(self.restart_bar)

        # ----- what shows up -----
        box, v = _section("Content")
        page.addWidget(box)
        v.addLayout(_setting("Traveler", "Which twin to show", _choice(
            [(t, t, f"Show {t} as the Traveler") for t in gamedata.TWINS], window.traveler, window.set_traveler)))
        v.addLayout(_setting("Unreleased content", "Datamined, and may change before release", _choice(
            [(False, "Hide", "Hide unreleased characters and weapons"), (True, "Show", "Show unreleased characters and weapons")],
            window.show_unreleased, window.set_unreleased)))
        v.addLayout(_setting("On launch", "Where Record Book opens", _choice(
            [(True, "A favourite", "Start on one of your favourite characters (★ on their log page), "
                                   "a random one if there are several"),
             (False, "Last visited", "Start on the character you last visited")],
            bool(store.get_setting("open_favourite", True)), lambda value: store.set_setting("open_favourite", value))))

        # ----- updates -----
        box, v = _section("Updates")
        page.addWidget(box)
        self.update_row = UpdateRow(window)
        window.updater.changed.connect(self._grow)
        v.addWidget(self.update_row)
        self.update_button = look.push_button("Update data", "LkTile", window.update_data,
                                              "Fetch the latest characters, weapons and artifacts")
        v.addLayout(_setting("Game data", "Get the latest characters, weapons and artifacts", self.update_button))
        page.addStretch()
        self._sync_look()
        self._updating(getattr(window, "_updating", False))
        window.updating.connect(self._updating)
        self.scroll.setFocus()  # (not on the close button: the arrow keys scroll)

    def _cover(self):
        """As tall as what's in it; it scrolls when the window is too small for that."""
        super()._cover()
        margins, self._tall = self.body.contentsMargins(), self.content.sizeHint().height()
        need = (margins.top() + self.head.sizeHint().height() + self.body.spacing()
                + self._tall + margins.bottom())
        self.panel.setFixedHeight(min(need, self.height() - 2 * MARGIN))

    def _grow(self):
        """What's in it has become taller or lower (the download's bar)."""
        if self.isVisible() and self.content.sizeHint().height() != self._tall:
            self._fit_again()

    def _fit_again(self):
        self.content.layout().invalidate()
        self.content.layout().activate()
        self._cover()

    def _updating(self, busy):
        self.update_button.setEnabled(not busy)
        self.update_button.setText("Updating…" if busy else "Update data")

    def _set_moving(self, on):
        self.window_.store.set_setting("moving_lines", on)
        look.set_sway(on)

    def _pick_look(self, i, value):
        self._chosen[i] = value
        self._sync_look()
        if self.isVisible():
            self.restart_bar.parentWidget().layout().activate()  # (the inner one first: its new height goes into the outer)
            self._fit_again()

    def _sync_look(self):
        self.restart_bar.setVisible(tuple(self._chosen) != self._look)
        for button in self.themes.values():
            button.set_mode(self._chosen[0])
        for mode, button in self.looks.items():  # (each with the picked theme's colour as it is there)
            button.set_accent(QColor(*theme.ELEMENT_ACCENTS.get(self._chosen[1], theme.DEFAULT_ACCENTS[mode])))

    def _apply_look(self):
        store = self.window_.store
        store.set_setting("appearance", self._chosen[0])
        store.set_setting("theme", self._chosen[1])
        store.set_setting("scale", self._chosen[2])
        self.accept()
        self.window_.restart()

    def done(self, result):
        for signal, slot in ((self.window_.updating, self._updating), (self.window_.updater.changed, self._grow),
                             (self.window_.updater.changed, self.update_row.sync)):
            try:
                signal.disconnect(slot)
            except (RuntimeError, TypeError):
                pass
        super().done(result)
