"""Popups: pickers, editors and confirmations.

Every popup is a Popup: no window frame, a black see-through box centred over the app, which is
dimmed behind it. Clicking outside the box (or pressing Esc) closes it.
"""

from PySide6.QtCore import QEvent, QSize, Qt
from PySide6.QtGui import QColor, QIcon, QPainter
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

import gamedata
from search import matches, signature_query
from widgets import ImageTile, card_pixmap

DIM = QColor(0, 0, 0, 150)  # how dark the app gets behind a popup
MARGIN = 24  # smallest gap between the box and the window edge
NAME_ROLE = Qt.UserRole + 1


class Popup(QDialog):
    """A frameless popup over the dimmed main window. Put content in self.body.

    width/height size the box (height None: as tall as its content); it shrinks to fit small windows.
    """

    def __init__(self, parent=None, title="", width=440, height=None):
        super().__init__(parent)
        self.setObjectName("Popup")
        self.setWindowFlags(Qt.Dialog | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setModal(True)
        self._box_size = (width, height)
        self._host = parent.window() if parent else None

        outer = QVBoxLayout(self)
        outer.setContentsMargins(MARGIN, MARGIN, MARGIN, MARGIN)
        self.panel = QFrame()
        self.panel.setObjectName("PopupPanel")
        outer.addWidget(self.panel, 0, Qt.AlignCenter)
        self.body = QVBoxLayout(self.panel)
        self.body.setContentsMargins(20, 16, 20, 20)
        self.body.setSpacing(10)
        if title:
            head = QHBoxLayout()
            label = QLabel(title)
            label.setObjectName("PopupTitle")
            close = QPushButton("✕")
            close.setObjectName("PopupClose")
            close.setCursor(Qt.PointingHandCursor)
            close.setAutoDefault(False)
            close.setToolTip("Close (Esc)")
            close.clicked.connect(self.reject)
            head.addWidget(label, 1)
            head.addWidget(close)
            self.body.addLayout(head)

    # ----- cover the main window -----
    def _cover(self):
        if not self._host:
            return
        self.setGeometry(self._host.geometry())
        width, height = self._box_size
        self.panel.setFixedWidth(min(width, self.width() - 2 * MARGIN))
        if height:
            self.panel.setFixedHeight(min(height, self.height() - 2 * MARGIN))
        else:
            self.panel.setMaximumHeight(self.height() - 2 * MARGIN)

    def showEvent(self, event):
        self._cover()
        if self._host:
            self._host.installEventFilter(self)
        super().showEvent(event)

    def done(self, result):
        if self._host:
            self._host.removeEventFilter(self)
        super().done(result)

    def eventFilter(self, obj, event):
        # follow the main window if it's moved, resized or maximized while the popup is open
        if obj is self._host and event.type() in (QEvent.Move, QEvent.Resize, QEvent.WindowStateChange):
            self._cover()
        return False

    def paintEvent(self, event):
        QPainter(self).fillRect(self.rect(), DIM)

    def mousePressEvent(self, event):
        if not self.panel.geometry().contains(event.position().toPoint()):
            self.reject()  # clicked outside the box
            return
        super().mousePressEvent(event)


def _buttons(dialog, ok_text="OK", cancel_text="Cancel"):
    """OK / Cancel row (OK in blue) wired to the dialog's accept / reject."""
    buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
    ok = buttons.button(QDialogButtonBox.Ok)
    ok.setText(ok_text)
    ok.setObjectName("Primary")
    buttons.button(QDialogButtonBox.Cancel).setText(cancel_text)
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    return buttons


def confirm(parent, title, text, yes="Yes", no="Cancel"):
    """Ask a yes/no question in a popup; True if confirmed."""
    dialog = Popup(parent, title, width=420)
    label = QLabel(text)
    label.setWordWrap(True)
    label.setMinimumHeight(label.sizeHint().height())
    dialog.body.addWidget(label)
    dialog.body.addSpacing(6)
    dialog.body.addWidget(_buttons(dialog, yes, no))
    return dialog.exec() == QDialog.Accepted


class _IconList(QListWidget):
    """A list of game items with icons that load in the background. weapons: its items are weapons (data: the
    weapon id), so a search can also ask for a character's signature ("chiori sig")."""

    def __init__(self, parent=None, weapons=False):
        super().__init__(parent)
        self.setIconSize(QSize(48, 48))
        self.setUniformItemSizes(True)
        self.weapons = weapons
        self.keep_checked = False  # (a pick of several: its ticked items are always listed)

    def add(self, text, icon_url, data, tooltip="", rarity=0, name=None):
        """rarity puts the icon on Prydwen's rarity-colored card background; name is what the
        search box matches (default: the first line of text)."""
        item = QListWidgetItem(text)
        item.setData(Qt.UserRole, data)
        item.setData(NAME_ROLE, name or text.split("\n")[0])
        if tooltip:
            item.setToolTip(tooltip)
        self.addItem(item)

        def loaded(pm, item=item):
            if pm:
                item.setIcon(QIcon(card_pixmap(pm, None, rarity, 48) if rarity else pm))

        gamedata.load_pixmap(icon_url, loaded)
        return item

    def filter(self, text):
        """Show items matching the search, shorthand included ("VV", "TotM", "Childe"), and for weapons
        signatures ("Nefer sig", "HT signature", "sig" on its own: every signature weapon)."""
        who = signature_query(text) if self.weapons else None
        first = None
        for i in range(self.count()):
            item = self.item(i)
            if who is None:
                hidden = not matches(text, item.data(NAME_ROLE))
            else:
                owners = gamedata.SIGNATURES.get(item.data(Qt.UserRole)) or []
                hidden = not owners or bool(who) and not any(matches(who, name) for name in owners)
            if self.keep_checked:  # ticked items stay listed in every search (and alone with nothing typed)
                ticked = item.checkState() == Qt.Checked
                hidden = not ticked and (hidden or not text.strip())
                if not hidden and not ticked and first is None:
                    first = item  # (Enter picks the top match, not one already ticked)
            elif not hidden and first is None:
                first = item
            item.setHidden(hidden)
        current = self.currentItem()
        if text.strip() and first and (current is None or current.isHidden()):
            self.setCurrentItem(first)  # so Enter picks the top match


def _stars(n):
    return "★" * n


SEARCH_WIDTH = 620  # the search overlay's bar and results
SEARCH_HEIGHT = 10_000  # (as tall as the window: the bar sits near its middle, the matches fill the space below)
SEARCH_RAISE = 0.35  # how far the bar sits above the middle: this share of the way from the middle to the top


class SearchPopup(Popup):
    """A search over the dimmed app: no box, just a big search bar and, as you type, the matches under it
    (names, the community's shorthand, and for weapons signatures: "chiori sig"). Clicking a match or Enter
    picks it (accept() reads self.list's current item); Esc or a click on the dimmed app closes it.
    self.controls is a row under the bar for anything else the pick needs (a weapon's refinement)."""

    def __init__(self, parent, placeholder, weapons=False, picks=True, hint="", width=SEARCH_WIDTH):
        super().__init__(parent, "", width, SEARCH_HEIGHT)
        self.panel.setObjectName("SearchPanel")
        self.body.setContentsMargins(0, 0, 0, 0)
        self.body.setSpacing(8)
        self._above = QWidget()  # (as tall as puts the bar in the middle of the screen: see _centre)
        self._above.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.body.addWidget(self._above)
        self.search = QLineEdit(placeholderText=placeholder)
        self.search.setObjectName("SearchBar")
        self.search.setClearButtonEnabled(True)
        self.body.addWidget(self.search)
        self.controls = QHBoxLayout()
        self.controls.setSpacing(8)
        self.body.addLayout(self.controls)
        self._idle_hint = hint or "Start typing to search  ·  Enter picks the top match  ·  Esc closes"
        self.hint = QLabel(self._idle_hint)
        self.hint.setObjectName("SearchHint")
        self.hint.setAlignment(Qt.AlignCenter)
        self.hint.setWordWrap(True)
        self.body.addWidget(self.hint)
        self.list = _IconList(weapons=weapons)
        self.list.setObjectName("SearchResults")
        self.list.hide()  # (shown once there's something typed)
        self.body.addWidget(self.list, 1)
        self.body.addStretch()  # (keeps the bar at the top while there are no results)
        self.search.textChanged.connect(self._typed)
        if picks:
            self.list.itemClicked.connect(lambda _: self.accept())
        self.search.setFocus()

    def _cover(self):
        super()._cover()
        self._centre()

    def _centre(self):
        """The bar a little above the middle of the screen (SEARCH_RAISE of the way up from it), the matches below
        it (the box covers the window's height)."""
        bar = self.search.sizeHint().height()
        box = min(SEARCH_HEIGHT, self.height() - 2 * MARGIN)  # (the box's height, as _cover just set it)
        self._above.setFixedHeight(max(0, int((box - bar) / 2 * (1 - SEARCH_RAISE))))

    def _typed(self, text):
        self.list.filter(text)
        typed = bool(text.strip())
        listed = typed or self.list.keep_checked  # (with nothing typed, a pick of several still lists what's ticked)
        shown = sum(1 for i in range(self.list.count()) if not self.list.item(i).isHidden()) if listed else 0
        found = shown > 0
        if found:  # as tall as its matches (the rest of the screen stays the dimmed app)
            row = self.list.sizeHintForRow(0) if self.list.count() else 56
            self.list.setMaximumHeight(shown * max(row, 1) + 2 * self.list.frameWidth() + 12)
        self.list.setVisible(found)
        self.hint.setVisible(not found)
        self.hint.setText("No matches" if typed else self._idle_hint)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            self.accept()  # (the top match, or the one picked with the arrow keys)
            return
        if event.key() in (Qt.Key_Down, Qt.Key_Up) and self.search.hasFocus() and self.list.isVisible():
            self.list.setFocus()
            self.list.keyPressEvent(event)
            return
        super().keyPressEvent(event)

    def mousePressEvent(self, event):
        # the box itself is see-through: a click anywhere that isn't the bar, the results or a control closes it
        spot = self.panel.mapFrom(self, event.position().toPoint())
        if not self.panel.rect().contains(spot) or self.panel.childAt(spot) in (None, self.hint):
            self.reject()
            return
        QDialog.mousePressEvent(self, event)

    def picked(self):
        """The match to use: the current one, if it's showing."""
        item = self.list.currentItem()
        return item if item is not None and not item.isHidden() and self.list.isVisible() else None


class CharacterSearchDialog(SearchPopup):
    """Type to search, then pick one character to add."""

    def __init__(self, characters, element, parent=None, title=None):
        title = title or f"Add {gamedata.pretty(element)} character"
        super().__init__(parent, f"{title}: search characters…  (e.g. Childe, HT, Kazu)",
                         hint="" if characters else "Every character of this element is already logged.")
        self.chosen = None
        for c in sorted(characters, key=lambda c: c.name):
            self.list.add(f"{c.name}\n{_stars(c.rarity)}  {gamedata.weapon_type_name(c.weapon_type)}", c.icon, c.id, rarity=c.rarity)

    def accept(self):
        item = self.picked()
        if item is None:
            return
        self.chosen = item.data(Qt.UserRole)
        super().accept()


class WeaponDialog(SearchPopup):
    """Pick a weapon of the character's type and a refinement R1–R5 (Enter with nothing typed keeps the
    current weapon, at the refinement chosen)."""

    def __init__(self, weapons, current_id=None, refinement=1, parent=None):
        current = next((w for w in weapons if w.id == current_id), None)
        super().__init__(parent, "Choose weapon: search weapons…  (e.g. Homa, PJWS, EL, Chiori sig)", weapons=True,
                         hint=(f"Now: {current.name}  ·  type to search  ·  Enter keeps it" if current else ""))
        self.weapon_id = None
        self.refinement = refinement
        self.current_id = current_id
        for w in sorted(weapons, key=lambda w: (-w.rarity, w.name)):
            self.list.add(f"{w.name}\n{_stars(w.rarity)}", w.icon, w.id, rarity=w.rarity)
        label = QLabel("Refinement")
        label.setObjectName("SearchHint")
        self.refine = QComboBox()
        self.refine.addItems([f"R{i}" for i in range(1, 6)])
        self.refine.setCurrentIndex(refinement - 1)
        self.controls.addStretch()
        self.controls.addWidget(label)
        self.controls.addWidget(self.refine)

    def accept(self):
        item = self.picked()
        if item is None and not self.current_id:
            return  # nothing picked yet
        self.weapon_id = item.data(Qt.UserRole) if item is not None else self.current_id
        self.refinement = self.refine.currentIndex() + 1
        super().accept()


class ArtifactDialog(SearchPopup):
    """Pick one artifact set (4-piece) or two sets (2-piece + 2-piece): click (or Enter) ticks a match, OK
    keeps the choice."""

    def __init__(self, artifacts, current_ids=(), parent=None):
        super().__init__(parent, "Choose artifact sets: search…  (e.g. VV, TotM, EoSF)", picks=False,
                         hint="Tick 1 set for 4-piece, or 2 sets for 2-piece + 2-piece")
        self.chosen = []
        self._order = [i for i in current_ids if i]  # selection order: first chosen is the base picture
        for a in sorted(artifacts, key=lambda a: (-a.rarity, a.name)):
            tip = "\n".join(f"{n}-piece: {b}" for n, b in zip((2, 4), a.bonuses))
            item = self.list.add(a.name, a.icon, a.id, tooltip=tip, rarity=a.rarity)
            # Not ItemIsUserCheckable: clicks anywhere on the row toggle it via _clicked instead.
            item.setFlags(item.flags() & ~Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Checked if a.id in self._order else Qt.Unchecked)
        self.list.keep_checked = True  # (the ticked sets stay listed, to untick without searching again)
        self.list.itemChanged.connect(self._changed)
        self.list.itemClicked.connect(self._clicked)
        self.summary = QLabel()
        self.summary.setObjectName("SearchSummary")
        buttons = _buttons(self)
        self.ok = buttons.button(QDialogButtonBox.Ok)
        self.controls.addWidget(self.summary, 1)
        self.controls.addWidget(buttons)
        self._refresh()
        self._typed("")  # (lists what's ticked already)

    def keyPressEvent(self, event):
        # Enter ticks the top match instead of closing
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            item = self.picked()
            if item:
                self._clicked(item)
            return
        super().keyPressEvent(event)

    def _clicked(self, item):
        item.setCheckState(Qt.Unchecked if item.checkState() == Qt.Checked else Qt.Checked)

    def _changed(self, item):
        set_id = item.data(Qt.UserRole)
        if item.checkState() == Qt.Checked and set_id not in self._order:
            self._order.append(set_id)
            if len(self._order) > 2:  # keep the two most recent picks
                dropped = self._order.pop(0)
                for i in range(self.list.count()):
                    if self.list.item(i).data(Qt.UserRole) == dropped:
                        self.list.blockSignals(True)
                        self.list.item(i).setCheckState(Qt.Unchecked)
                        self.list.blockSignals(False)
        elif item.checkState() == Qt.Unchecked and set_id in self._order:
            self._order.remove(set_id)
        self._refresh()
        self._typed(self.search.text())  # (what's ticked now is what stays listed)

    def _refresh(self):
        names = {self.list.item(i).data(Qt.UserRole): self.list.item(i).text() for i in range(self.list.count())}
        if not self._order:
            self.summary.setText("Nothing selected")
        elif len(self._order) == 1:
            self.summary.setText(f"4p  {names[self._order[0]]}")
        else:
            self.summary.setText(f"2p2p  {names[self._order[0]]} + {names[self._order[1]]}")
        self.ok.setEnabled(bool(self._order))

    def accept(self):
        if not self._order:
            return
        self.chosen = list(self._order)
        super().accept()


def _field_label(text):
    label = QLabel(text)
    label.setObjectName("FieldLabel")
    return label


def relabel_talent_box(box, plus):
    """A talent's level picker (its index: the base level - 1) listing the levels as they show with the
    constellation's plus levels added, highlighted when there are some (Nefer's Skill at C3: 4 … 15)."""
    index = box.currentIndex()
    box.blockSignals(True)
    box.clear()
    box.addItems([str(base + plus) for base in range(1, 16 - plus)])
    box.setMaxVisibleItems(box.count())
    box.setCurrentIndex(max(0, min(index, box.count() - 1)))
    box.blockSignals(False)
    box.setProperty("boosted", "true" if plus else "false")
    box.style().unpolish(box)
    box.style().polish(box)
    box.setToolTip(box.toolTip().split("  (")[0] + (f"  (+{plus} from the constellation)" if plus else ""))
    if box.currentIndex() != index:
        box.currentIndexChanged.emit(box.currentIndex())


def _level_box(items, index, tooltip):
    box = QComboBox()
    box.setObjectName("TalentBox")
    box.setCursor(Qt.PointingHandCursor)
    box.addItems(items)
    box.setMaxVisibleItems(len(items))  # the whole list without scrolling
    box.view().setMinimumWidth(56)
    box.setCurrentIndex(index)
    box.setToolTip(tooltip)
    return box


class BuildDialog(Popup):
    """A character's build: weapon (with refinement), artifact sets, constellation and talent levels.
    adding=True for a character being added (they need a weapon and artifacts first).
    After exec(), `values` holds the fields to save."""

    def __init__(self, index, info, record, parent=None, adding=False):
        super().__init__(parent, f"Add {info.name}" if adding else f"{info.name}  ·  Build", 520)
        self.index, self.info, self.adding = index, info, adding
        self.values = {
            "weapon_id": record.get("weapon_id"),
            "refinement": record.get("refinement") or 1,
            "artifact1": record.get("artifact1"),
            "artifact2": record.get("artifact2"),
            "constellation": record.get("constellation") or 0,
            "talent1": record.get("talent1") or 1,
            "talent2": record.get("talent2") or 1,
            "talent3": record.get("talent3") or 1,
        }

        gear = QHBoxLayout()
        gear.setSpacing(18)
        self.weapon_tile = ImageTile(104)
        self.weapon_tile.clicked.connect(self._pick_weapon)
        self.weapon_name = QLabel()
        self.artifact_tile = ImageTile(104)
        self.artifact_tile.clicked.connect(self._pick_artifacts)
        self.artifact_name = QLabel()
        for label, tile, name in (("WEAPON", self.weapon_tile, self.weapon_name),
                                  ("ARTIFACTS", self.artifact_tile, self.artifact_name)):
            col = QVBoxLayout()
            col.setSpacing(4)
            col.addWidget(_field_label(label))
            col.addWidget(tile)
            name.setWordWrap(True)
            name.setFixedWidth(200)
            name.setStyleSheet("font-size: 9pt; color: #d6d9df;")
            col.addWidget(name)
            col.addStretch()
            gear.addLayout(col)
        gear.addStretch()
        self.body.addLayout(gear)

        levels = QHBoxLayout()
        levels.setSpacing(24)
        cons_col = QVBoxLayout()
        cons_col.setSpacing(4)
        cons_col.addWidget(_field_label("CONSTELLATION"))
        self.cons_box = _level_box([f"C{n}" for n in range(7)], self.values["constellation"], "Constellation level")
        cons_col.addWidget(self.cons_box)
        levels.addLayout(cons_col)
        talent_col = QVBoxLayout()
        talent_col.setSpacing(4)
        talent_col.addWidget(_field_label("TALENT LEVEL"))
        talents = QHBoxLayout()
        talents.setSpacing(4)
        self.talent_boxes = []
        for i, name in enumerate(("Normal Attack", "Elemental Skill", "Elemental Burst")):
            if i:
                slash = QLabel("/")
                slash.setStyleSheet("font-size: 14pt; color: rgba(255,255,255,0.55);")
                talents.addWidget(slash)
            box = _level_box([str(n) for n in range(1, 16)], self.values[f"talent{i + 1}"] - 1, name)
            self.talent_boxes.append(box)
            talents.addWidget(box)
        talents.addStretch()
        self.cons_box.currentIndexChanged.connect(self._relabel_talents)
        self._relabel_talents()
        talent_col.addLayout(talents)
        levels.addLayout(talent_col, 1)
        self.body.addSpacing(6)
        self.body.addLayout(levels)

        self.missing = QLabel(f"Choose a weapon and artifacts to add {info.name}.")
        self.missing.setStyleSheet("color: rgba(255,255,255,0.55);")
        self.body.addSpacing(4)
        self.body.addWidget(self.missing)
        buttons = _buttons(self, "Add" if adding else "Save")
        self.ok = buttons.button(QDialogButtonBox.Ok)
        self.body.addWidget(buttons)
        self._refresh()

    def _refresh(self):
        dim = "<span style='color:rgba(255,255,255,0.55)'>{}</span>"
        weapon = self.index.weapons.get(self.values["weapon_id"]) if self.values["weapon_id"] else None
        if weapon:
            ref = self.values["refinement"]
            self.weapon_tile.set_content([weapon.icon], weapon.rarity, f"R{ref}")
            self.weapon_name.setText(f"{weapon.name}<br>{dim.format(f'Refinement {ref}')}")
        else:
            self.weapon_tile.clear()
            self.weapon_name.setText(dim.format("Click to choose a weapon"))
        sets = [self.index.artifacts.get(self.values[k]) for k in ("artifact1", "artifact2") if self.values[k]]
        sets = [s for s in sets if s]
        if sets:
            self.artifact_tile.set_content([s.icon for s in sets], max(s.rarity for s in sets), "4p" if len(sets) == 1 else "2p2p")
            self.artifact_name.setText("<br>".join(s.name for s in sets))
        else:
            self.artifact_tile.clear()
            self.artifact_name.setText(dim.format("Click to choose artifact sets"))
        ready = bool(self.values["weapon_id"] and self.values["artifact1"])
        self.ok.setEnabled(ready)
        self.missing.setVisible(not ready)

    def _relabel_talents(self):
        """The talent pickers list levels with this constellation's levels added (the base level is kept)."""
        added = gamedata.talent_boosts_at(self.info.id, self.cons_box.currentIndex())
        for box, plus in zip(self.talent_boxes, added):
            relabel_talent_box(box, plus)

    def _pick_weapon(self):
        weapons = [w for w in self.index.weapons.values() if w.type == self.info.weapon_type]
        dialog = WeaponDialog(weapons, self.values["weapon_id"], self.values["refinement"], self)
        if dialog.exec() and dialog.weapon_id:
            self.values.update(weapon_id=dialog.weapon_id, refinement=dialog.refinement)
            self._refresh()

    def _pick_artifacts(self):
        current = (self.values["artifact1"], self.values["artifact2"])
        dialog = ArtifactDialog(self.index.artifacts.values(), current, self)
        if dialog.exec() and dialog.chosen:
            chosen = dialog.chosen + [None]
            self.values.update(artifact1=chosen[0], artifact2=chosen[1])
            self._refresh()

    def accept(self):
        if not (self.values["weapon_id"] and self.values["artifact1"]):
            return
        self.values["constellation"] = self.cons_box.currentIndex()
        for i, box in enumerate(self.talent_boxes):
            self.values[f"talent{i + 1}"] = box.currentIndex() + 1
        super().accept()
