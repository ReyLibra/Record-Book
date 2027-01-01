"""Character log: a logged character's banner and their runs.

"+ Add run" opens a form with the team (the logged character plus up to three teammates, each with
weapon, artifacts, talents and constellation), notes, the mode and the total damage. Submitting saves
the whole thing as a run. The saved runs are one table under file tabs (all of them, or one mode's);
clicking a run opens it in place, and changes there are saved as they're made.
"""

import re
from collections import deque
from datetime import date, datetime

from PySide6.QtCore import QDate, QEvent, QPoint, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFontMetrics, QDoubleValidator, QPen
from PySide6.QtWidgets import (QAbstractButton, QCompleter, QFrame, QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit, QPushButton,
                               QSizePolicy, QToolTip, QVBoxLayout, QWidget)

import gamedata
import depth
import look
from dialogs import ArtifactDialog, CharacterSearchDialog, WeaponDialog, relabel_talent_box
from depth import (BigName, DarkBar, ElementChip, PageGround, PressedBox, SceneBanner, ShadedLabel, Stars, draw_raised, draw_shadow)
from look import (DateBox, Elided, FileTabs, GearTile, LevelBox, Panel, Picture, Segments, SlidingTabs, label,
                  rounded)
from store import BUILD_FIELDS
from widgets import clear_layout, glide_to, idle_seconds, lay_out_unseen, scrolling, talents_text, themed_calendar

# DPS = total damage ÷ the mode's time (seconds)
MODES = [("abyss", "Spiral Abyss", 90), ("fearless", "Stygian Fearless", 120), ("dire", "Stygian Dire", 120)]
MODE_NAMES = {key: name for key, name, _ in MODES}
DIVISORS = {key: seconds for key, _, seconds in MODES}
TEAM_SIZE = 3  # teammates besides the logged character
SORT_KEY = "log_sort"  # the runs' order (one setting for every character's log)
RUN_SORTS = [("best", "Best", "Each mode's highest run first, then the rest newest first"),
             ("date", "Date", "Newest first"),
             ("damage", "Highest damage", "Highest total damage first"),
             ("team", "Team name", "A tab for each team, the one with the highest damage first")]
MARGIN = 24  # the page's sides
READY, READY_MS, IDLE_S = 4, 150, 0.35  # this many runs can be opened at once: they're made ready when the mouse has been still
NARROW = 1000  # narrower than this, a run's team cards use short labels
LANE = 90  # every closed run's height, whatever it has to show
WIDE_ROOM, WIDE_LANE = 1680, 108  # rows this wide (a maximized window) are taller, with larger pictures and words
NOTES_ROOM = 958  # rows narrower than this don't show the notes (they're still in the run, and on hovering over it)
BANNER_FULL, BANNER_SLIM = 208, 84  # the character banner, and while a run is open or being added


def _team_key(run):
    """Runs of the same team: the same name, however it's capitalized."""
    return (run.get("team_name") or "").strip().casefold()


def _parse_number(text):
    try:
        return float(text.replace(",", "").strip())
    except ValueError:
        return None


def _millions(value):
    return f"{value / 1_000_000:,.2f}M"


def _day(text):
    """'2026-12-24' -> 'Dec 24, 2026'."""
    try:
        day = datetime.strptime((text or "")[:10], "%Y-%m-%d")
    except ValueError:
        return text or ""
    return f"{day:%b} {day.day}, {day.year}"


def _member(info, build=None, constellation=0):
    """A team member dict for a character, from a saved build when there is one."""
    build = build or {}
    member = {"char_id": str(info.id), "name": info.name, "constellation": build.get("constellation", constellation) or 0}
    member.update({f: build.get(f) for f in BUILD_FIELDS})
    for f in ("refinement", "talent1", "talent2", "talent3"):
        member[f] = member[f] or 1
    return member


# ---------- a run's editor ----------
class TeamCard(PressedBox):
    """One of the team in a run's editor: portrait, weapon (refinement) and artifact set, talents and constellation."""

    changed = Signal()
    remove_requested = Signal(str)

    def __init__(self, member, info, index, main, back, box_back, narrow):
        super().__init__(back)
        self.member = dict(member)
        self.info = info
        self.index = index
        self._narrow = narrow
        self.setMinimumWidth(140)
        v = QVBoxLayout(self)
        side = 8 if narrow else 12
        v.setContentsMargins(side, 8, side, 12)
        v.setSpacing(0)

        top = QHBoxLayout()
        top.addStrut(24)  # (as tall without the ✕, so the cards line up)
        top.addWidget(Elided("Logged character" if main else "Teammate"), 1)
        if not main:
            remove = look.push_button("✕", "LkClose", lambda: self.remove_requested.emit(str(info.id)),
                                      f"Remove {info.name} from the team")
            remove.setFixedSize(24, 24)
            top.addWidget(remove)
        v.addLayout(top)
        v.addWidget(Elided(info.name, "LkTitle"))
        v.addSpacing(8)

        # portrait | weapon over artifact set (click one to change it; hover it for what it is)
        row = look.hbox(spacing=8)
        row.addWidget(Picture(info.icon, 58 if narrow else 72, 12))
        gear = look.vbox(spacing=4)
        self.weapon_tile, self.artifact_tile = GearTile(), GearTile()
        self.weapon_tile.clicked.connect(self._edit_weapon)
        self.artifact_tile.clicked.connect(self._edit_artifacts)
        self.weapon_text, self.artifact_text = Elided("", "LkStrong"), Elided("", "LkStrong")
        for tile, text in ((self.weapon_tile, self.weapon_text), (self.artifact_tile, self.artifact_text)):
            line = look.hbox(spacing=6)
            line.addWidget(tile)
            line.addWidget(text, 1)
            gear.addLayout(line)
        row.addLayout(gear, 1)
        v.addLayout(row)
        v.addSpacing(8)

        levels = look.hbox(spacing=8 if narrow else 14)
        self.talent_boxes = []
        for title, stretch, boxes in (("Talents", 34, 3), ("Const.", 14, 1)):
            column = look.vbox(spacing=4)
            column.addWidget(Elided(title))
            line = look.hbox(spacing=3 if narrow else 6)
            for i in range(boxes):
                if boxes == 1:
                    box = self.cons_box = LevelBox([f"C{n}" for n in range(7)], self.member.get("constellation") or 0,
                                                   "Constellation level", box_back)
                else:
                    box = LevelBox([str(n) for n in range(1, 16)], (self.member.get(f"talent{i + 1}") or 1) - 1,
                                   ["Normal Attack", "Elemental Skill", "Elemental Burst"][i], box_back)
                    box.currentIndexChanged.connect(lambda idx, i=i: self._set(**{f"talent{i + 1}": idx + 1}))
                    self.talent_boxes.append(box)
                line.addWidget(box, 1)
            column.addLayout(line)
            levels.addLayout(column, stretch)
        self._relabel_talents(self.member.get("constellation") or 0)
        self.cons_box.currentIndexChanged.connect(lambda idx: (self._relabel_talents(idx), self._set(constellation=idx)))
        v.addLayout(levels)
        v.addStretch()
        self._show_gear()

    def _show_gear(self):
        weapon, sets = gamedata.gear(self.index, self.member)
        ref = self.member.get("refinement") or 1
        self.weapon_tile.set_urls([weapon.icon] if weapon else [])
        self.weapon_tile.setToolTip(f"{weapon.name}, R{ref}\nClick to change" if weapon else "Choose a weapon")
        self.weapon_text.set_full(f"R{ref}" if weapon else "")
        self.artifact_tile.set_urls([s.icon for s in sets])
        if len(sets) > 1:  # two 2-piece sets: what each one's 2-piece bonus gives
            effects = [f"{s.name}: {(s.bonuses[0] if s.bonuses else '2-piece bonus').rstrip('. ')}" for s in sets]
            self.artifact_tile.setToolTip("\n".join(effects) + "\nClick to change")
        else:
            self.artifact_tile.setToolTip(f"{sets[0].name}, 4-piece\nClick to change" if sets else "Choose artifact sets")
        full, short = (("2 + 2", "2+2") if len(sets) > 1 else ("4-piece", "4p")) if sets else ("", "")
        self.artifact_text.set_full(short if self._narrow else full)

    def _relabel_talents(self, constellation):
        """The talent pickers list levels with the constellation's levels added (the base level is kept)."""
        for box, plus in zip(self.talent_boxes, gamedata.talent_boosts_at(self.info.id, constellation)):
            relabel_talent_box(box, plus)

    def _set(self, **fields):
        self.member.update(fields)
        self._show_gear()
        self.changed.emit()

    def _edit_weapon(self):
        weapons = [w for w in self.index.weapons.values() if w.type == self.info.weapon_type]
        dialog = WeaponDialog(weapons, self.member.get("weapon_id"), self.member.get("refinement") or 1, self)
        if dialog.exec() and dialog.weapon_id:
            self._set(weapon_id=dialog.weapon_id, refinement=dialog.refinement)

    def _edit_artifacts(self):
        current = (self.member.get("artifact1"), self.member.get("artifact2"))
        dialog = ArtifactDialog(self.index.artifacts.values(), current, self)
        if dialog.exec() and dialog.chosen:
            chosen = dialog.chosen + [None]
            self._set(artifact1=chosen[0], artifact2=chosen[1])


class RunEditor(QWidget):
    """Everything about one run: mode, team, notes and total damage.

    new=True shows Submit/Cancel; otherwise every edit emits `changed` (the page saves it).
    """

    changed = Signal()
    submitted = Signal()
    cancelled = Signal()
    delete_requested = Signal()  # a saved run's "Delete run"

    def __init__(self, store, index, data, element, new=False, narrow=False):
        super().__init__()
        self.store = store
        self.index = index
        self.data = {
            "run_date": data.get("run_date") or date.today().isoformat(),
            "mode": data.get("mode") or MODES[0][0],
            "damage": data.get("damage"),
            "notes": data.get("notes") or "",
            "team": [dict(m) for m in data.get("team") or []],
            "team_name": data.get("team_name") or "",
        }
        self.new = new
        self._narrow = narrow
        # the cards stand out from what the editor is on: the element's colour (a new run) or a plain card
        self._card_back = look.CARD if new else look.panel(element)
        v = look.vbox(self, 0, 14)

        # mode, an optional team name (suggesting names used before) and, for saved runs, the date
        top = look.hbox(spacing=10)
        self.modes = Segments([(key, text, f"DPS = total damage ÷ {seconds}") for key, text, seconds in MODES], self.data["mode"])
        self.modes.picked.connect(self._mode_changed)
        top.addWidget(self.modes)
        top.addStretch(1)
        self._name_label = label("Team name")
        top.addWidget(self._name_label)
        self.team_name = QLineEdit(self.data["team_name"])
        self.team_name.setObjectName("LkInput")
        self.team_name.setMinimumWidth(110)
        self.team_name.setMaximumWidth(232)
        self.team_name.setToolTip("Optional: a name for this team")
        completer = QCompleter(store.team_names(), self.team_name)
        completer.setCaseSensitivity(Qt.CaseInsensitive)
        completer.setFilterMode(Qt.MatchContains)
        self.team_name.setCompleter(completer)
        self.team_name.textChanged.connect(self._team_name_edited)
        self.team_name.editingFinished.connect(self._committed)  # saves a logged run
        top.addWidget(self.team_name, 3)
        if not new:
            self._date_label = label("Date")
            top.addWidget(self._date_label)
            self.date_edit = DateBox(QDate.fromString(self.data["run_date"], "yyyy-MM-dd"))
            themed_calendar(self.date_edit)
            self.date_edit.setMinimumWidth(144)
            self.date_edit.dateChanged.connect(self._date_changed)
            top.addWidget(self.date_edit)
        v.addLayout(top)

        # 5 columns: the logged character, three teammates (alphabetical), notes
        self.columns = look.hbox(spacing=12)
        v.addLayout(self.columns)
        self._notes_timer = QTimer(self, singleShot=True, interval=500)
        self._notes_timer.timeout.connect(self.changed)
        self._render_team()

        # one row: total damage, the DPS it works out to, and the buttons
        bottom = look.hbox(spacing=14)
        bottom.addWidget(label("Total damage", "LkStrong"))
        self.damage_input = QLineEdit()
        self.damage_input.setObjectName("LkInput")
        self.damage_input.setPlaceholderText("e.g. 108000000")
        self.damage_input.setMinimumWidth(130)
        self.damage_input.setMaximumWidth(240)
        self.damage_input.setFixedHeight(40)
        validator = QDoubleValidator(0, 1e15, 2, self.damage_input)
        validator.setNotation(QDoubleValidator.StandardNotation)
        self.damage_input.setValidator(validator)
        if self.data["damage"]:
            self.damage_input.setText(f"{self.data['damage']:.0f}")
        self.damage_input.textEdited.connect(self._damage_edited)
        self.damage_input.editingFinished.connect(self._committed)
        if new:
            self.damage_input.returnPressed.connect(self.submitted)
        bottom.addWidget(self.damage_input, 2)
        self.dps_label = label("", "LkFigure")
        bottom.addWidget(self.dps_label)
        self.sum_label = Elided()
        bottom.addWidget(self.sum_label, 3)
        buttons = [("Cancel", "LkSecond", self.cancelled, "Close without saving this run"),
                   ("Save run", "LkMain", self.submitted, "Add it to their log (Enter in the damage box does too)")] if new else [
                   ("Delete run", "LkDanger", self.delete_requested, "Delete this run (you can undo it right after)")]
        for text, name, signal, tip in buttons:
            button = QPushButton(text)
            button.setObjectName(name)
            button.setCursor(Qt.PointingHandCursor)
            button.setToolTip(tip)
            button.setFixedHeight(40)
            button.clicked.connect(lambda _=False, s=signal: s.emit())
            bottom.addWidget(button)
        v.addLayout(bottom)
        self._update_numbers()
        self._fit_labels()

    def set_narrow(self, narrow):
        if narrow != self._narrow:
            self._narrow = narrow
            self._fit_labels()
            self._render_team()

    def _fit_labels(self):
        """A narrow window: the fields say what they are inside instead of beside them."""
        self._name_label.setVisible(not self._narrow)
        self.team_name.setPlaceholderText("Team name" if self._narrow else "e.g. Mavuika National")
        if not self.new:
            self._date_label.setVisible(not self._narrow)

    # ----- the numbers -----
    def dps(self):
        return (self.data["damage"] or 0) / DIVISORS[self.data["mode"]]

    def payload(self):
        return {**self.data, "dps": self.dps(), "notes": self.notes.toPlainText()}

    def flush(self):
        """Save notes typed a moment ago (they're saved after a short pause in typing)."""
        if self._notes_timer.isActive():
            self._notes_timer.stop()
            self.changed.emit()

    def _update_numbers(self):
        damage, seconds = self.data["damage"], DIVISORS[self.data["mode"]]
        self.dps_label.setVisible(bool(damage))
        self.dps_label.setText(f"{self.dps():,.0f} DPS")
        self.sum_label.set_full(f"{_millions(damage)} ÷ {seconds} seconds" if damage
                                else f"DPS is worked out for you: damage ÷ {seconds} seconds")

    def _damage_edited(self, text):
        self.data["damage"] = _parse_number(text)
        self._update_numbers()

    def _team_name_edited(self, text):
        self.data["team_name"] = text

    def _committed(self):
        if not self.new:
            self.changed.emit()

    def _mode_changed(self, mode):
        self.data["mode"] = mode
        self._update_numbers()
        self._committed()

    def _date_changed(self, d):
        self.data["run_date"] = d.toString("yyyy-MM-dd")
        self.changed.emit()

    # ----- team -----
    def _render_team(self):
        notes_text = self.notes.toPlainText() if hasattr(self, "notes") else self.data["notes"]
        clear_layout(self.columns)
        team = self.data["team"]
        main, mates = team[0], sorted(team[1:], key=lambda m: m["name"])
        self.data["team"] = [main] + mates
        box_back = look.PAGE if self.new and look.DARK else look.CARD
        for n, member in enumerate(self.data["team"]):
            info = gamedata.find_character(self.index, member["char_id"])
            if info is None:
                continue
            card = TeamCard(member, info, self.index, n == 0, self._card_back, box_back, self._narrow)
            card.changed.connect(lambda c=card, n=n: self._member_changed(n, c))
            card.remove_requested.connect(self._remove_member)
            self.columns.addWidget(card, 1)
        for _ in range(TEAM_SIZE - len(mates)):
            add = look.push_button("+\nAdd teammate", "LkAddMate", self._add_member)
            add.setMinimumSize(140, 190)
            add.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Expanding)
            self.columns.addWidget(add, 1)
        box = PressedBox(self._card_back)
        box.setMinimumWidth(140)
        nv = look.vbox(box, (13, 12, 10, 12), 6)
        nv.addWidget(label("Notes", "LkTitle"))
        self.notes = QPlainTextEdit(notes_text)
        self.notes.setObjectName("LkNotes")
        self.notes.document().setDocumentMargin(0)
        self.notes.viewport().setAutoFillBackground(False)
        self.notes.setMinimumHeight(60)
        self.notes.setPlaceholderText("Rotation, buffs, what went wrong…")
        self.notes.setTabChangesFocus(True)
        self.notes.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)  # (its lines wrap)
        self.notes.textChanged.connect(self._notes_changed)
        nv.addWidget(self.notes, 1)
        self.columns.addWidget(box, 1)

    def _notes_changed(self):
        self.data["notes"] = self.notes.toPlainText()
        if not self.new:
            self._notes_timer.start()

    def _member_changed(self, n, card):
        self.data["team"][n] = card.member
        self._committed()

    def _remove_member(self, char_id):
        self.data["team"] = [m for m in self.data["team"] if m is self.data["team"][0] or str(m["char_id"]) != char_id]
        self._render_team()
        self._committed()

    def _add_member(self):
        taken = {str(m["char_id"]) for m in self.data["team"]}
        candidates = [c for c in self.index.characters.values() if str(c.id) not in taken]
        dialog = CharacterSearchDialog(candidates, None, self, title="Add teammate")
        if not dialog.exec() or dialog.chosen is None:
            return
        info = gamedata.find_character(self.index, dialog.chosen)
        # filled in from the build this character last had on a team (or their own logged build)
        self.data["team"].append(_member(info, self.store.saved_build(str(info.id))))
        self._render_team()
        self._committed()


# ---------- the runs ----------
class MemberCell(QWidget):
    """One of the team in a run's row: portrait, weapon over artifact set; under them the name, constellation and talents."""

    WIDTH, WIDTH_WIDE = 104, 260

    def __init__(self, member, info, index, wide=False):
        """wide: with room to spare, everything larger and the words beside the pictures."""
        super().__init__()
        self.setFixedWidth(self.WIDTH_WIDE if wide else self.WIDTH)
        face, small = (80, 38) if wide else (40, 19)
        column = (look.hbox if wide else look.vbox)(self, 0, 0)
        row = look.hbox(spacing=3)
        row.addWidget(Picture(info.icon, face, face * 0.2))
        weapon, sets = gamedata.gear(index, member)
        gear = look.vbox(spacing=2)
        for found in (weapon, sets[0] if sets else None):
            gear.addWidget(Picture(found.icon if found else None, small, small * 0.24, look.INSET, whole=True))
        row.addLayout(gear)
        if not wide:
            row.addStretch(1)
        column.addLayout(row)
        if wide:
            column.addSpacing(8)
            words = look.vbox(spacing=1)
            words.addStretch()
            column.addLayout(words, 1)
            column = words
        column.addSpacing(1)
        column.addWidget(Elided(info.name, "LkStrong"))
        cons = member.get("constellation") or 0
        column.addWidget(label(f"C{cons}, " + talents_text(member.get("char_id"), cons,
                                                           [member.get(f"talent{i}") for i in (1, 2, 3)])))
        if wide:
            column.addStretch()
        self.tip = (f"{info.name}  C{cons}" + (f"\n{weapon.name}  R{member.get('refinement') or 1}" if weapon else "")
                    + (f"\n{'  +  '.join(a.name for a in sets)}" if sets else ""))


class RunNotes(QWidget):
    """A run's notes, in a box pressed into its card: as many lines as fit, the last cut short when there's more."""

    SIZE = 14  # (every note's, however long)

    def __init__(self, text, element):
        super().__init__()
        self._text, self._element = text, element
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Expanding)

    def lines(self):
        """(the lines that fit, how high each is)"""
        metrics = QFontMetrics(look.font(self.SIZE))
        width, most = self.width() - 24, max(1, (self.height() - 2) // metrics.lineSpacing())

        def wrapped(text):
            out = []
            for part in text.splitlines():
                line = ""
                for word in part.split():
                    if line and metrics.horizontalAdvance(f"{line} {word}") > width:
                        out.append(line)
                        line = word
                    else:
                        line = f"{line} {word}".strip()
                out.append(line)
            return [line for line in out if line]

        out = wrapped(self._text)
        if len(out) > most:  # (as typed only while there's room for its own line breaks)
            out = wrapped(" ".join(self._text.split()))
        if len(out) > most:
            out = out[:most - 1] + [" ".join(out[most - 1:])]
        return [metrics.elidedText(line, Qt.ElideRight, width) for line in out], metrics.lineSpacing()

    def paintEvent(self, _event):
        p = look.painter(self, smooth=False)
        depth.draw_pressed(p, look.snap(p, self.rect()), 9, look.row(self._element), 0.4)
        lines, high = self.lines()
        p.setFont(look.font(self.SIZE))
        p.setPen(QColor(look.TEXT))
        y = (self.height() - high * len(lines)) / 2
        for line in lines:
            p.drawText(QRectF(13, y, self.width() - 22, high), Qt.AlignVCenter | Qt.AlignLeft, line)
            y += high
        p.end()


class RowHead(look.Lit, QAbstractButton):
    """A run's row, to click (or press Space on) to open and close it."""

    def __init__(self):
        super().__init__()
        self.setCursor(Qt.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setAccessibleName("Run")
        self.opened = False
        self.notes = ""
        self.title = None  # the team's name

    def sizeHint(self):
        return self.layout().sizeHint()

    def minimumSizeHint(self):
        return self.layout().minimumSize()

    def event(self, event):
        if event.type() == QEvent.ToolTip:
            cell = next((c for c in self.findChildren(MemberCell) if c.rect().contains(c.mapFrom(self, event.pos()))), None)
            about = [self.title.toolTip() if self.title else "", self.notes]  # (its name only when it's cut short)
            text = cell.tip if cell else ("\n".join(filter(None, about)) or
                                          f"Click to {'close' if self.opened else 'open and edit'} this run")
            QToolTip.showText(event.globalPos(), text, self)
            return True
        return super().event(event)

    def paintEvent(self, _event):
        p = look.painter(self, smooth=False)
        hover = self.underMouse() or self.hasFocus()
        look.chevron(p, self.width() - 26, self.height() / 2, "up" if self.opened else "down",
                     look.HIGHLIGHT if hover else look.SOFT)
        p.end()


class RunItem(QFrame):
    """A saved run in the table: a row (date, DPS, team, notes) that opens into its editor."""

    saved = Signal(int)  # run id
    delete_requested = Signal(int)
    toggled = Signal(object)  # this run, opened or closed

    SOLID = True  # (the page's background doesn't show through it)
    EDGE, BETWEEN = 12, 6  # around the cards on their panel; half of what's between two

    def __init__(self, store, index, run, element, mark="", expanded=False, narrow=False, show_notes=True, wide=False):
        """mark: what to call it when it's the highest in its mode ("" when it isn't)."""
        super().__init__()
        # never taller than it needs (with a single run it used to stretch to fill the page)
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Maximum)
        self.store, self.index, self.run, self.element = store, index, run, element
        self.run_id, self.char_id = run["id"], run["char_id"]
        self.mark = mark
        self._narrow, self._show_notes, self._wide = narrow, show_notes, wide
        self._corners = (0, 0, 0, 0)
        self._over = self._under = self.BETWEEN  # the room over and under its card
        v = self._outer = QVBoxLayout(self)
        v.setContentsMargins(self.EDGE, self._over, self.EDGE, self._under)
        v.setSpacing(0)
        self.head = RowHead()
        self.head.clicked.connect(self.toggle)
        self._head_layout = look.hbox(self.head, (14, 7, 44, 7), 0)
        v.addWidget(self.head)
        # the editor is built the first time the run is opened (building every run's editor up front, with its
        # team cards and their dozens of dropdowns, made opening a log freeze for half a second)
        self.editor = None
        self._expanded = False
        self.body = QWidget()
        self._body_layout = look.vbox(self.body, (14, 6, 14, 12))
        v.addWidget(self.body)
        self.set_expanded(expanded)

    def set_corners(self, *corners):
        """The table's outer corners this row is at (radii: top-left, top-right, bottom-right, bottom-left)."""
        self._corners = corners
        self._over, self._under = (self.EDGE if corners[1] else self.BETWEEN), (self.EDGE if corners[2] else self.BETWEEN)
        self._outer.setContentsMargins(self.EDGE, self._over, self.EDGE, self._under)
        self.update()

    def set_width(self, narrow, show_notes, wide):
        if narrow != self._narrow:
            self._narrow = narrow
            if self.editor is not None and self._expanded:
                self.editor.set_narrow(narrow)
            elif self.editor is not None:  # (it's made again before it's needed)
                self.run = {**self.run, **self.editor.payload()}
                self.editor.deleteLater()
                self.editor = None
        if (show_notes, wide) != (self._show_notes, self._wide):
            self._show_notes, self._wide = show_notes, wide
            self._render_head()

    def paintEvent(self, _event):
        p = look.painter(self, smooth=False)
        area = look.snap(p, self.rect())
        # (a little past the ones next to it: ending between two of the screen's pixels, a line would show)
        panel = area.adjusted(0, -2 * (self._over == self.BETWEEN), 0, 2 * (self._under == self.BETWEEN))
        p.fillPath(rounded(look.snap(p, panel), *self._corners), QColor(look.panel(self.element)))
        card = area.adjusted(self.EDGE, self._over, -self.EDGE, -self._under)
        pitch = card.height() + 2 * self.BETWEEN
        for there, way in ((self._over == self.BETWEEN, -pitch), (self._under == self.BETWEEN, pitch)):
            if there:  # (the part of its neighbours' shadows that reaches in here)
                draw_shadow(p, card.translated(0, way), 12, 0.28)
        draw_shadow(p, card, 12, 0.28)
        draw_raised(p, card, 12)
        if self.mark or self._expanded:
            p.setPen(QPen(QColor(look.outline(self.element)), 2))
            p.setBrush(Qt.NoBrush)
            look.box(p, card.adjusted(1, 1, -1, -1), 11)
        p.end()

    @property
    def expanded(self):
        return self._expanded

    def toggle(self):
        self.set_expanded(not self.expanded)
        self.toggled.emit(self)

    def make_editor(self):
        """(When the run is opened, or before, while nothing's going on.)"""
        if self.editor is not None:
            return
        self.editor = RunEditor(self.store, self.index, self.run, self.element, narrow=self._narrow)
        self.editor.changed.connect(self._save)
        self.editor.delete_requested.connect(lambda: self.delete_requested.emit(self.run_id))
        self._body_layout.addWidget(self.editor)
        if not self._expanded and self.body.isHidden():
            lay_out_unseen(self.body, self.width() or self.body.width())

    def set_expanded(self, on):
        if on:
            self.make_editor()
        if not on and self.editor is not None:
            self.editor.flush()
        if on == self._expanded and self._head_layout.count():  # (as it was: closing the others when one opens)
            return
        self._expanded = on
        self.body.setVisible(on)
        self._render_head()
        self.update()

    def _payload(self):
        """The run as it is now: from its editor once it has one, else as it was saved."""
        if self.editor is not None:
            return self.editor.payload()
        run = self.run
        mode = run.get("mode") or MODES[0][0]
        return {"run_date": run.get("run_date") or date.today().isoformat(), "mode": mode,
                "damage": run.get("damage"), "notes": run.get("notes") or "", "team": run.get("team") or [],
                "team_name": run.get("team_name") or "", "dps": (run.get("damage") or 0) / DIVISORS[mode]}

    def _render_head(self):
        d = self._payload()
        clear_layout(self._head_layout)
        row, name, notes = self._head_layout, (d["team_name"] or "").strip(), (d["notes"] or "").strip()
        self.head.opened, self.head.notes, self.head.title = self._expanded, notes, None
        day, mode = _day(d["run_date"]), MODE_NAMES[d["mode"]]
        dps = label(f"{d['dps']:,.0f}" if d["damage"] else "No data", "LkFigure")
        damage = label(f"{_millions(d['damage'])} damage" if d["damage"] else "No damage")
        if self._expanded:  # (the team, its name and the notes are in the editor below)
            self.head.setMinimumHeight(0)
            self.head.setMaximumHeight(16777215)
            row.addWidget(self._cell(120, label(day, "LkStrong"), label(mode)))
            row.addWidget(self._cell(118, dps, damage))
            if self.mark:
                row.addWidget(label(self.mark, "LkBadge"), 0, Qt.AlignVCenter)
            row.addStretch(1)
            row.addWidget(label("Changes save as you make them"), 0, Qt.AlignVCenter)
        else:
            wide = self._wide
            self.head.setFixedHeight(WIDE_LANE if wide else LANE)
            self.head.title = Elided(name or "No team name", "LkStrong" if name else "LkBody")
            row.addWidget(self._cell(212 if wide else 168, self.head.title, label(day), label(mode)))
            # (which mode it's the highest in is beside it)
            row.addWidget(self._cell(146 if wide else 124, *([label("Highest DPS", "LkBadge")] if self.mark else []), dps, damage))
            for member in d["team"]:
                info = gamedata.find_character(self.index, member["char_id"])
                if info:
                    row.addWidget(MemberCell(member, info, self.index, wide), 0, Qt.AlignVCenter)
            if notes and self._show_notes:
                row.addSpacing((MemberCell.WIDTH_WIDE if wide else MemberCell.WIDTH) * max(0, TEAM_SIZE + 1 - len(d["team"])) + 12)  # (a smaller team's: in line too)
                row.addWidget(RunNotes(notes, self.element), 1)
            else:
                row.addStretch(1)
        if self._wide and not self._expanded:
            for words in self.head.findChildren(QLabel):
                size = {"LkStrong": 16, "LkBody": 14, "LkFigure": 19}.get(words.objectName())
                if isinstance(words, Elided):
                    words.set_size(size)
                elif size and words.text():
                    words.setStyleSheet(f"font-size: {size}px")
        for w in self.head.findChildren(QWidget):
            w.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.head.setAccessibleName(f"Run, {name + ', ' if name else ''}{day}, {mode}, {d['dps']:,.0f} DPS")
        self.head.updateGeometry()
        self.head.update()

    @staticmethod
    def _cell(width, *parts):
        """Lines of text one over another, in a place of their own."""
        cell = QWidget()
        cell.setFixedWidth(width)
        column = look.vbox(cell, (0, 0, 10, 0), 3 if len(parts) > 2 else 1)
        column.addStretch()
        for part in parts:
            if part.objectName() == "LkBadge":
                column.addWidget(part, 0, Qt.AlignLeft)
            else:
                column.addWidget(part)
        column.addStretch()
        return cell

    def _save(self):
        self.store.save_run(self.char_id, self.editor.payload(), self.run_id)
        self._render_head()
        self.saved.emit(self.run_id)


# ---------- the banner ----------
class LogBanner(SceneBanner):
    """Who the log is for: name, rank and highest DPS, with their gear in a bar along the bottom; a slim strip while a run is
    open."""

    def __init__(self):
        super().__init__()
        self.art = self.scene
        self.full = QWidget()
        v = look.vbox(self.full, (12, 14, 12, 12), 0)
        row = look.hbox(margins=(14, 0, 0, 0), spacing=24)
        who = QWidget()
        who.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        w = look.vbox(who, 0, 0)
        first = look.hbox(spacing=12)
        self.name, self.stars = BigName(38), Stars(15)
        self.name.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
        first.addWidget(self.name)
        first.addWidget(self.stars)
        first.addStretch()
        w.addLayout(first)
        w.addSpacing(3)
        second = look.hbox(spacing=14)
        self.chip, self.title = ElementChip(27), Elided("", "LkEpithet")
        second.addWidget(self.chip)
        second.addWidget(self.title, 1)
        w.addLayout(second)
        w.addSpacing(11)
        tags = look.hbox(spacing=12)
        self.rank, self.build = label("", "LkTag"), Elided("", "LkBannerText")
        tags.addWidget(self.rank)
        tags.addWidget(self.build, 1)
        w.addLayout(tags)
        w.addStretch()
        row.addWidget(who, 36)
        self.best = best = QWidget()
        best.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        b = look.vbox(best, (0, 8, 0, 0), 0)
        self.best_note = Elided("", "LkBannerText")
        b.addWidget(self.best_note)
        self.dps = ShadedLabel()
        self.dps.setObjectName("LkHero")
        b.addWidget(self.dps)
        under = look.hbox(spacing=8)
        self.damage, self.when = label("", "LkStrong"), Elided("", "LkBannerText")
        self.damage.set_full = self.damage.setText
        under.addWidget(self.damage)
        under.addWidget(self.when, 1)
        b.addLayout(under)
        b.addStretch()
        row.addWidget(best, 26)
        row.addStretch(38)
        v.addLayout(row)
        v.addStretch()
        self.bar = DarkBar()
        self.bar.setFixedHeight(54)
        g = look.hbox(self.bar, (12, 0, 12, 0), 22)
        self.gear = []  # (picture, name, what it is)
        for _ in range(2):
            line = look.hbox(spacing=10)
            picture = Picture(None, 36, 9, look.RARITY[5], whole=True)
            text = look.vbox(spacing=0)
            name, what = Elided("", "LkStrong"), Elided()
            text.addStretch()
            text.addWidget(what)
            text.addWidget(name)
            text.addStretch()
            line.addWidget(picture)
            line.addLayout(text, 1)
            g.addLayout(line, 1)
            self.gear.append((picture, name, what))
        self.star = QPushButton()
        self.star.setCheckable(True)
        self.star.setObjectName("LkGlass")
        self.guide = QPushButton("Open character")
        self.guide.setObjectName("LkRaised")
        for button in (self.star, self.guide):
            button.setCursor(Qt.PointingHandCursor)
        buttons = look.hbox(spacing=10)
        buttons.addWidget(self.star)
        buttons.addWidget(self.guide)
        g.addLayout(buttons)
        v.addWidget(self.bar)
        self.inside.addWidget(self.full)

        self.slim = QWidget()
        s = look.hbox(self.slim, (26, 8, 16, 8), 24)
        self.slim_texts = []
        for _ in range(2):
            column = look.vbox(spacing=1)
            first, second = Elided("", "LkSlim"), Elided("", "LkBannerText")
            column.addStretch()
            column.addWidget(first)
            column.addWidget(second)
            column.addStretch()
            s.addLayout(column, 26)
            self.slim_texts += [first, second]
        s.addStretch(48)
        self.inside.addWidget(self.slim)
        self._slim = None
        self.set_slim(False)

    def show_who(self, info):
        self.name.set_full(info.name, info.element)
        self.stars.set_count(info.rarity)
        self.chip.set_kind(info.element, f"{gamedata.pretty(info.element)} {gamedata.weapon_type_name(info.weapon_type)}")
        self.bar.set_element(info.element)
        color = look.ink(info.element)
        self.title.setStyleSheet(f"color: {color}; /* fixed */")

    def set_slim(self, slim):
        if slim != self._slim:
            self._slim = slim
            self.full.setVisible(not slim)
            self.slim.setVisible(slim)
            self.set_height(BANNER_SLIM if slim else BANNER_FULL)

    def placing(self):
        if self._slim:
            return 3.4, 0.76, 0.2, ((0, 255), (0.4, 236), (0.6, 90), (0.78, 0)), ((0, 255), (0.36, 225), (0.55, 0), (1, 0))
        # the art starts where the words end, however wide the window and the splash
        words = max(self.best_note.sizeHint().width(), self.dps.sizeHint().width(),
                    self.damage.sizeHint().width() + 8 + self.when.sizeHint().width())
        end = self.best.mapTo(self, QPoint(0, 0)).x() + min(words, self.best.width())
        end = max(0.42, min(0.72, round((end + 10) / max(1, self.width()), 3)))
        zoom, middle, up = (1.6, 0.85, 0.15) if self.width() < NARROW else (1.85, 0.8, 0.17)
        return zoom, middle, up, ((0, 255), (end, 238), (min(0.9, end + 0.16), 100), (1, 0)), ((0, 255), (end, 238), (end + 0.13, 0), (1, 0))


# ---------- the page ----------
class LogPage(look.Page):
    open_guide = Signal(str)
    changed = Signal()  # a run was added, edited or deleted (Home's DPS may change)
    message = Signal(str)
    done = Signal(str)  # something that worked
    undoable = Signal(str, object)  # something was taken away, and what puts it back

    def __init__(self, store):
        super().__init__()
        self.store = store
        self.index = None
        self.char_id = None
        self.info = None
        self.new_editor = None
        self._best_ids = {}
        self._tab = None  # the mode whose runs are listed (None: all of them)
        self._team = None  # sorted by team: the open tab's
        self._titles = {}
        self._narrow, self._show_notes, self._wide = False, True, False
        self._to_come = deque()  # the runs below the ones in view, still to be added
        self._more_soon = QTimer(self, singleShot=True, interval=10)
        self._more_soon.timeout.connect(self._more_runs)
        self._ready_soon = QTimer(self, singleShot=True, interval=READY_MS)
        self._ready_soon.timeout.connect(self._make_editors)

        scroll = look.scroll_area(bar=False)  # everything fits the width; (the wheel scrolls it, as on Home)
        self.scroll = scroll
        content = PageGround()
        self.v = look.vbox(content, (MARGIN, 6, MARGIN, 24), 0)
        scroll.setWidget(content)
        outer = look.vbox(self, 0)
        outer.addWidget(scroll)

        self.banner = LogBanner()
        self.banner.guide.clicked.connect(lambda: self.info and self.open_guide.emit(str(self.info.id)))
        self.star = self.banner.star
        self.star.toggled.connect(self._favourite_toggled)
        self.v.addWidget(self.banner)
        self.v.addSpacing(16)

        # a new run, under its own tab
        self.new_section = QWidget()
        n = look.vbox(self.new_section, (0, 0, 0, 18), 0)
        self.new_tab = FileTabs()
        self.new_tab.setFocusPolicy(Qt.NoFocus)
        head = look.hbox(spacing=12)
        self.new_tab.setFixedWidth(120)
        head.addWidget(self.new_tab)
        self.new_hint = Elided()
        head.addWidget(self.new_hint, 1)
        n.addLayout(head)
        self.new_body = Panel(look.CARD, corners=FileTabs.UNDER)
        self.new_layout = look.vbox(self.new_body, (20, 14, 20, 18))
        n.addWidget(self.new_body)
        self.new_section.hide()
        self.v.addWidget(self.new_section)

        # which mode's runs, their order and Add run; then the teams' tabs, when they're sorted by team
        bar = look.hbox(spacing=12)
        self.modes = Segments([("", "All runs", "")] + [(key, name, "") for key, name, _ in MODES], "")
        self.modes.picked.connect(self._pick_mode)
        bar.addWidget(self.modes)
        bar.addStretch()
        self.sort_box = QWidget()
        s = look.hbox(self.sort_box, 0, 12)
        s.addWidget(label("Sort by"))
        self.sorts = Segments(RUN_SORTS, store.get_setting(SORT_KEY, "best"))
        self.sorts.picked.connect(self._set_sort)
        s.addWidget(self.sorts)
        bar.addWidget(self.sort_box)
        self.add_button = look.push_button("+ Add run", "LkRaised", self.start_run, "Log a run (Ctrl+N)")
        self.add_button.setMinimumWidth(116)
        bar.addWidget(self.add_button)
        self.v.addLayout(bar)
        self.bar, self.second_bar = bar, QHBoxLayout()  # (the order has a line of its own when they don't fit on one)
        self.second_bar.setContentsMargins(0, 0, 0, 0)
        self.v.addLayout(self.second_bar)
        self.v.addSpacing(12)
        self.tabs = SlidingTabs()
        self.tabs.picked.connect(self._pick_team)
        self.v.addWidget(self.tabs)
        self.runs_host = look.vbox(spacing=0)
        self.v.addLayout(self.runs_host)
        self.v.addStretch()

    def set_index(self, index):
        self.index = index

    def resizeEvent(self, event):
        super().resizeEvent(event)
        room = self.width() - 2 * MARGIN
        needed = sum(w.sizeHint().width() for w in (self.modes, self.sort_box, self.add_button)) + 3 * 12
        two = needed > room
        if two != (self.second_bar.count() > 0):
            (self.bar if two else self.second_bar).removeWidget(self.sort_box)
            if two:
                self.second_bar.addWidget(self.sort_box, 0, Qt.AlignLeft)
            else:
                self.bar.insertWidget(2, self.sort_box)
            self.second_bar.setContentsMargins(0, 10 if two else 0, 0, 0)
        narrow, notes, wide = room < NARROW, room >= NOTES_ROOM, room >= WIDE_ROOM
        if (narrow, notes, wide) != (self._narrow, self._show_notes, self._wide):
            self._narrow, self._show_notes, self._wide = narrow, notes, wide
            for item in self._items():
                item.set_width(narrow, notes, wide)
            self._ready_soon.start()
            if self.new_editor is not None:
                self.new_editor.set_narrow(narrow)

    def moving(self):
        """Another place on this page is about to open. (history.History takes this over.)"""

    def place(self):
        """Whose log is open, and how it's left: for history.History."""
        return self.char_id, {"tab": self._tab, "team": self._team}

    def still_there(self, char_id):
        return bool(self.store.character(char_id))

    def go_to(self, char_id, details):
        if char_id != self.char_id:
            self.show_character(char_id)
        elif self.info:  # (still as it was left: what an edit elsewhere changed is read again)
            self._render_runs(self._open_ids())
            self._show_banner()
        if details["tab"] != self._tab:
            self.modes.buttons[details["tab"] or ""].setChecked(True)
            self._pick_mode(details["tab"] or "")
        if details["team"] != self._team and details["team"] in self._teams:
            self._pick_team(self._teams.index(details["team"]))

    # ----- showing a character -----
    def show_character(self, char_id):
        record = self.store.character(char_id)
        if not record or not self.index:
            return
        info = gamedata.find_character(self.index, char_id)
        if info is None:
            return
        self.moving()
        for item in self._items():  # (notes typed just before leaving the last character)
            if item.editor is not None:
                item.editor.flush()
        if char_id != self.char_id:
            self._tab = self._team = None
            self.modes.buttons[""].setChecked(True)
        self.char_id, self.info = char_id, info
        self.star.blockSignals(True)
        self.star.setChecked(str(char_id) in self.store.favourites())
        self.star.blockSignals(False)
        self._show_star()
        self._close_new_run()
        self._render_runs()
        self._show_banner()
        self.scroll.verticalScrollBar().setValue(0)

    def _show_banner(self):
        b, info, char_id = self.banner, self.info, self.char_id
        record = self.store.character(char_id)
        if record is None:
            return
        # the open tab's mode, else the one picked for the DPS Log, else one they have runs in
        mode = self._tab or self.store.get_setting("home_dps_mode", "abyss")
        if not self._tab and mode not in self._best_ids and self._best_ids:
            mode = next(iter(self._best_ids))
        all_dps = self.store.best_of_everyone(mode)
        ranking = sorted((c for c in all_dps if all_dps[c]), key=lambda c: -all_dps[c])
        rank = f"Rank {ranking.index(char_id) + 1} of {len(ranking)}" if char_id in ranking else ""
        cons, best = record.get("constellation") or 0, all_dps.get(char_id) or 0
        run_id = self._best_ids.get(mode)
        run = self.store.run(run_id) if run_id else {}
        b.show_who(info)
        b.rank.setText(rank)
        b.rank.setVisible(bool(rank))
        b.rank.setToolTip(f"By {MODE_NAMES[mode]} DPS, among your logged characters")
        talents = re.sub(r"<[^>]+>", "", talents_text(char_id, cons, [record.get(f"talent{i}") for i in (1, 2, 3)], " / "))
        b.build.set_full(f"C{cons}, talents {talents}")
        b.best_note.set_full(f"Highest DPS, {MODE_NAMES[mode]}")
        b.dps.setText(f"{best:,.0f}" if best else "No data")
        b.damage.set_full(f"{_millions(run['damage'])} damage" if run.get("damage") else "")
        b.when.set_full(_day(run.get("run_date")) if run else "")
        weapon, sets = gamedata.gear(self.index, record)
        for (picture, name, what), (url, title, kind) in zip(b.gear, (
                (weapon.icon if weapon else None, weapon.name if weapon else "No weapon picked",
                 f"Weapon, R{record.get('refinement') or 1}" if weapon else "Weapon"),
                (sets[0].icon if sets else None, " + ".join(s.name for s in sets) or "No artifacts picked",
                 f"Artifacts, {'2-piece sets' if len(sets) > 1 else '4-piece set'}" if sets else "Artifacts"))):
            picture.set_back(look.RARITY.get(getattr(weapon if kind.startswith("Weapon") else sets[0] if sets else None, "rarity", 5)))
            picture.set_url(url)
            name.set_full(title)
            what.set_full(kind)
        for text, value in zip(b.slim_texts, (info.name, f"{rank + ', ' if rank else ''}C{cons}",
                                              f"{best:,.0f}" if best else "No data", f"Highest DPS, {MODE_NAMES[mode]}")):
            text.set_full(value)
        b.scene.show_character(info)
        b.title.set_full(self._titles.get(char_id, ""))
        if char_id not in self._titles:
            def done(title, _error):
                self._titles[char_id] = title or ""
                if self.char_id == char_id:
                    b.title.set_full(title or "")

            gamedata.run_async(lambda: gamedata.clean(gamedata.fetch_character_detail(info.id).info.title), done)

    def _favourite_toggled(self, on):
        self.store.set_favourite(self.char_id, on)
        self._show_star()
        self.done.emit(f"{self.info.name} {'added to' if on else 'removed from'} your favourites")

    def _show_star(self):
        on = self.star.isChecked()
        self.star.setText("\u2605 Favourite" if on else "\u2606 Favourite")
        self.star.setToolTip("Favourite: Record Book can open on your favourites (Settings)" if not on
                             else "A favourite (click to remove)")

    # ----- new run -----
    def _prefill(self):
        """The logged character's current build, plus the team from their latest run (with each
        teammate's latest saved build)."""
        record = self.store.character(self.char_id)
        # the most recently added run that has a team
        runs = sorted((r for r in self.store.runs(self.char_id) if r["team"]), key=lambda r: r["id"], reverse=True)
        last = runs[0] if runs else {}
        last_team = last.get("team") or []
        main_cons = last_team[0].get("constellation", 0) if last_team else 0
        team = [_member(self.info, record, main_cons)]
        for mate in last_team[1:]:
            info = gamedata.find_character(self.index, mate["char_id"])
            if info:
                saved = self.store.saved_build(str(info.id)) or mate
                team.append(_member(info, saved, mate.get("constellation", 0)))
        return {"mode": last.get("mode") or MODES[0][0], "team": team, "team_name": last.get("team_name") or ""}

    def start_run(self):
        if not self.info:
            return
        if self.new_editor is not None:
            self.new_editor.damage_input.setFocus()
            return
        for item in self._items():  # one run at a time
            item.set_expanded(False)
        data = self._prefill()
        color = look.panel(self.info.element)
        self.new_tab.set_tabs(["New run"], 0, color)
        self.new_body.color = color
        self.new_hint.set_full("Filled in from your latest run. Change what's different." if len(data["team"]) > 1
                               else "Add the team, then the total damage.")
        self.new_editor = RunEditor(self.store, self.index, data, self.info.element, new=True, narrow=self._narrow)
        self.new_editor.submitted.connect(self._submit)
        self.new_editor.cancelled.connect(self._close_new_run)
        self.new_layout.addWidget(self.new_editor)
        self.new_section.show()
        self.add_button.setEnabled(False)
        self.new_editor.damage_input.setFocus()
        self._update_focus()

    def _close_new_run(self):
        if self.new_editor is not None:
            self.new_editor.hide()
            self.new_editor.deleteLater()
            self.new_editor = None
        self.new_section.hide()
        self.add_button.setEnabled(True)
        self._update_focus()

    def _submit(self):
        data = self.new_editor.payload()
        if not data["damage"]:
            self.message.emit("Enter the total damage before saving the run.")
            self.new_editor.damage_input.setFocus()
            return
        run_id = self.store.save_run(self.char_id, data)
        self._close_new_run()
        if self._tab not in (None, data["mode"]):  # (show the tab it went to)
            self._tab = data["mode"]
            self.modes.buttons[self._tab].setChecked(True)
        self._team = _team_key(data)
        self._render_runs()
        self._show_banner()
        self.changed.emit()
        self.done.emit(f"Run saved: {data['dps']:,.0f} DPS ({MODE_NAMES[data['mode']]})")
        return run_id

    # ----- saved runs -----
    def _render_runs(self, keep_open=()):
        self._to_come.clear()
        clear_layout(self.runs_host)
        runs = self.store.runs(self.char_id)
        self._best_ids = self._bests()
        self._show_tabs(runs, keep_open)
        self.sort_box.setVisible(len(runs) > 1)
        element = self.info.element
        record = self.store.character(self.char_id)
        order = list(self._best_ids.values())
        shown = self._listed(runs, keep_open)
        top = 0 if self.tabs.isVisibleTo(self) else 12  # (square under the tabs)
        if not shown:
            empty = Panel(look.panel(element), corners=(top, 12, 12, 12))
            inside = look.vbox(empty, (20, 34, 20, 34))
            text = label(f"No {MODE_NAMES[self._tab]} runs yet." if self._tab and runs else
                         "No runs yet. Use “+ Add run” to log a team, its damage and the DPS it works out to.")
            text.setAlignment(Qt.AlignCenter)
            text.setWordWrap(True)
            inside.addWidget(text)
            self.runs_host.addWidget(empty)
        def add(n, run):
            if not run["team"]:  # DPS logged before the character log existed: no team saved
                run["team"] = [_member(self.info, record)]
            mark = ""
            if run["id"] in order:  # (which mode it's the highest in, when there's more than one)
                mark = "Highest DPS" if len(order) == 1 or self._tab else f"Highest, {MODE_NAMES[run['mode']]}"
            item = RunItem(self.store, self.index, run, element, mark, expanded=run["id"] in keep_open,
                           narrow=self._narrow, show_notes=self._show_notes, wide=self._wide)
            last = n == len(shown) - 1
            item.set_corners(0 if n else top, 0 if n else 12, 12 if last else 0, 12 if last else 0)
            item.saved.connect(self._run_saved)
            item.delete_requested.connect(self._delete_run)
            item.toggled.connect(self._run_toggled)
            self.runs_host.addWidget(item)

        # those in view first; the others follow right after
        lane = WIDE_LANE if self._wide else LANE
        first = len(shown) if keep_open else max(2, (max(self.height(), self.window().height() - 110) - BANNER_FULL - 60) // lane + 1)
        for n, run in enumerate(shown):
            if n < first:
                add(n, run)
            else:
                self._to_come.append(lambda n=n, run=run: add(n, run))
        if self._to_come:
            self._more_soon.start()
        self._update_focus()
        self._ready_soon.start()

    def _make_editors(self):
        """While the list is being looked at: the editors of the first few runs, one at a time."""
        if not self.isVisible():
            return
        item = next((i for i in self._items()[:READY] if i.editor is None), None)
        if item is None:
            return
        if not scrolling() and not self._to_come and self.new_editor is None and not self._open_ids() and idle_seconds() >= IDLE_S:
            item.make_editor()
        self._ready_soon.start()

    def showEvent(self, event):
        super().showEvent(event)
        self._ready_soon.start()

    def _more_runs(self):
        if self._to_come and not scrolling():
            self._to_come.popleft()()
        if self._to_come:
            self._more_soon.start()

    def _all_runs(self):
        """Every run that's listed is there."""
        while self._to_come:
            self._to_come.popleft()()

    def _listed(self, runs, keep_open=()):
        """The ones to list, in order: each mode's highest-DPS run is marked automatically, and by default those come first
        (Spiral Abyss, then the Stygian ones), the rest newest first."""
        sort, order = self.store.get_setting(SORT_KEY, "best"), list(self._best_ids.values())
        if sort == "date":  # (newest first; the same day: the one logged last)
            runs = sorted(runs, key=lambda r: (r.get("run_date") or "", r["id"]), reverse=True)
        elif sort in ("damage", "team"):
            runs = sorted(runs, key=lambda r: (r.get("damage") or 0, r["id"]), reverse=True)
        else:
            runs = sorted(runs, key=lambda r: order.index(r["id"]) if r["id"] in order else len(order))
        return [r for r in runs if r["id"] in keep_open or self._in_mode(r) and (sort != "team" or _team_key(r) == self._team)]

    def _in_mode(self, run):
        return self._tab in (None, run.get("mode") or MODES[0][0])

    def _show_tabs(self, runs, keep_open=()):
        """A tab for each team, by its highest damage, with the runs that have no team name last."""
        for key, button in self.modes.buttons.items():
            count = sum(1 for r in runs if key in ("", r.get("mode") or MODES[0][0]))
            button.setToolTip(f"{count} run{'' if count == 1 else 's'}")
        teams = {}
        if self.store.get_setting(SORT_KEY, "best") == "team":
            for run in runs:
                if self._in_mode(run) or run["id"] in keep_open:
                    teams.setdefault(_team_key(run), []).append(run)
        self._teams = sorted(teams, key=lambda t: (not t, -max(r.get("damage") or 0 for r in teams[t])))
        self.tabs.setVisible(bool(teams))
        if teams:
            if self._team not in teams:
                self._team = self._teams[0]
            self.tabs.set_tabs([f"{(max(teams[t], key=lambda r: r.get('damage') or 0).get('team_name') or '').strip() or 'No team name'} ({len(teams[t])})" for t in self._teams],
                               self._teams.index(self._team), look.panel(self.info.element))

    def _pick_mode(self, key):
        if self.info and (key or None) != self._tab:
            self._close_runs()
            self._tab, self._team = key or None, None
            self._render_runs()
            self._show_banner()

    def _pick_team(self, n):
        if self.info and self._teams[n] != self._team:
            self._close_runs()
            self._team = self._teams[n]
            self._render_runs()

    def _close_runs(self):
        for item in self._items():  # (saves notes just typed)
            item.set_expanded(False)

    def _set_sort(self, key):
        self.store.set_setting(SORT_KEY, key)
        self._team = None
        for run_id in self._open_ids():  # (the tab an open run is in)
            self._team = _team_key(self.store.run(run_id))
        if self.info:
            self._render_runs(keep_open=self._open_ids())

    def _bests(self):
        """{mode: id of its highest-DPS run} for the modes that have runs."""
        bests = {key: self.store.best_run_id(self.char_id, key) for key, _, _ in MODES}
        return {key: run_id for key, run_id in bests.items() if run_id}

    def _items(self):
        widgets = [self.runs_host.itemAt(i).widget() for i in range(self.runs_host.count())]
        return [w for w in widgets if isinstance(w, RunItem)]

    def _run_toggled(self, item):
        self._all_runs()
        if item.expanded:  # one run open at a time
            if self.new_editor is not None:
                self._close_new_run()
            for other in self._items():
                if other is not item:
                    other.set_expanded(False)
            self._team = _team_key(self.store.run(item.run_id))
        # what was edited may have moved a run to another place or another team's tab
        if [i.run_id for i in self._items()] != [r["id"] for r in self._listed(self.store.runs(self.char_id), self._open_ids())]:
            QTimer.singleShot(0, lambda: self._render_runs(self._open_ids()))
        self._update_focus()

    def _update_focus(self):
        """While a run is open, or a new one is being added, the banner is a slim strip, and the run is
        scrolled into view whole, so it can be filled in without scrolling."""
        target = self.new_section if self.new_editor is not None else next((i for i in self._items() if i.expanded), None)
        self.banner.set_slim(target is not None)
        if target is not None:
            QTimer.singleShot(0, self._show_open)

    def _show_open(self):
        widget = self.new_section if self.new_editor is not None else next((i for i in self._items() if i.expanded), None)
        if widget is None:
            return
        bar = self.scroll.verticalScrollBar()
        self.scroll.widget().layout().activate()
        top = widget.mapTo(self.scroll.widget(), widget.rect().topLeft()).y()
        view = self.scroll.viewport().height()
        if widget.height() <= view:  # all of it on screen: as little movement as needed
            if top < bar.value():
                glide_to(bar, top - 8)
            elif top + widget.height() > bar.value() + view:
                glide_to(bar, top + widget.height() - view + 8)
        else:
            glide_to(bar, top - 8)

    def _open_ids(self):
        return {item.run_id for item in self._items() if item.expanded}

    def _run_saved(self, run_id):
        self._team = _team_key(self.store.run(run_id))  # (renamed: its tab goes with it)
        if self._bests() != self._best_ids:  # a new highest: re-mark and re-order
            QTimer.singleShot(0, lambda: self._render_runs(self._open_ids()))
        self._best_ids, before = self._bests(), self._best_ids
        self._show_tabs(self.store.runs(self.char_id), self._open_ids())
        self._show_banner()
        self._best_ids = before
        self.changed.emit()

    def _delete_run(self, run_id):
        run = self.store.run(run_id)
        if run is None:
            return
        char_id, taken = self.char_id, self.store.delete_run(run_id)

        def undo():
            self.store.restore(taken)
            if self.char_id == char_id and self.info:
                self._team = _team_key(run)
                self._render_runs(self._open_ids())
                self._show_banner()
            self.changed.emit()

        self._render_runs(self._open_ids() - {run_id})
        self._show_banner()
        self.changed.emit()
        self.undoable.emit(f"Run deleted: {run['dps']:,.0f} DPS, {_day(run['run_date'])}", undo)
