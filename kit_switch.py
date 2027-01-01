"""The switch between a character's normal kit and the one a team mechanic changes (Hexerei, Stellar, Enlightened), and the
marks on what a press changed: what came in on green, what went on red, both fading out."""

import difflib
import re

from PySide6.QtCore import QObject, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFontMetrics, QPen
from PySide6.QtWidgets import QWidget

import gamedata
import look
import theme
from depth import draw_pressed, draw_raised
from widgets import page_changed

ADDED, REMOVED = ("#1f6b4c", "#7a3040") if look.DARK else ("#a9e6c2", "#f9b9c4")
CHANCE = 3  # up to this many words the same between two changes are part of the change: it's easier to read
_SPLIT = re.compile(r"(<[^>]+>|\s+)")
_IN, _OUT, _END = "\x01", "\x02", "\x03"  # where the marks go in a merged text


def _tokens(text):
    """(the pieces of the text's HTML, which of them are words)"""
    pieces = [x for x in _SPLIT.split(gamedata.rich_html(text)) if x] if text else []
    return pieces, [n for n, x in enumerate(pieces) if not x.isspace() and not x.startswith("<")]


def merge(old, new):
    """The new text's HTML with the words that went still in it, and marks around those and around the ones that came."""
    (a, words_a), (b, words_b) = _tokens(old), _tokens(new)
    blocks = difflib.SequenceMatcher(None, [a[n].lower() for n in words_a], [b[n].lower() for n in words_b], autojunk=False).get_opcodes()
    joined = []  # [whether it's changed, from, to (of the old words), from, to (of the new)]
    for n, (what, a0, a1, b0, b1) in enumerate(blocks):
        changed = what != "equal" or 0 < n < len(blocks) - 1 and a1 - a0 <= CHANCE
        if joined and changed and joined[-1][0]:
            joined[-1][2], joined[-1][4] = a1, b1
        else:
            joined.append([changed, a0, a1, b0, b1])
    out, at = [], 0
    for changed, a0, a1, b0, b1 in joined:
        first = words_b[b0] if b0 < len(words_b) else len(b)
        out += b[at:first]
        at = first
        if changed and a1 > a0:
            gone = " ".join(re.sub(r"\s+([.,;:])", r"\1", " ".join(a[n] for n in words_a[a0:a1])).split())
            before = next((x for x in reversed(out) if not x.startswith("<") or x == "<br>"), " ")
            out.append(("" if before.isspace() or before == "<br>" else " ") + f"{_OUT}{gone}{_END} ")
        if b1 > b0:
            last = words_b[b1 - 1] + 1
            out += [f"{_IN}{x}{_END}" if changed and not x.startswith("<") else x for x in b[at:last]]
            at = last
    return "".join(out + b[at:])


def marked(merged, strength):
    """A merged text with its marks this strong (0 to 1)."""
    def back(color):
        return f"background-color:{look.mix(look.CARD, color, strength)}{theme.FIXED}"

    ink = look.mix(look.CARD, look.TEXT, 0.15 + 0.75 * strength)
    return (merged.replace(_IN, f"<span style='{back(ADDED)}'>")
            .replace(_OUT, f"<span style='{back(REMOVED)}; color:{ink}; text-decoration:line-through'>").replace(_END, "</span>"))


class Highlight(QObject):
    """Shows the marks in some labels for a moment, then fades them out."""

    HOLD_MS, STEP_MS, STEPS = 1500, 90, 10

    def __init__(self, parent):
        super().__init__(parent)
        self._texts, self._finish, self._left = [], None, 0
        self._timer = QTimer(self, singleShot=True)
        self._timer.timeout.connect(self._step)

    def play(self, texts, finish):
        """texts: [(label, its merged text)]; finish(): puts the plain texts in."""
        self.stop()
        self._texts, self._finish, self._left = texts, finish, self.STEPS
        self._show(1)
        self._timer.start(self.HOLD_MS)

    def _show(self, strength):
        for text_label, merged in self._texts:
            text_label.setText(marked(merged, strength))
        if self._texts:
            page_changed(self._texts[0][0])

    def _step(self):
        self._left -= 1
        if self._left <= 0:
            self.stop()
        else:
            self._show(self._left / self.STEPS)
            self._timer.start(self.STEP_MS)

    def stop(self):
        """End it now, if it's going on."""
        self._timer.stop()
        shown = self._texts[0][0] if self._texts else None
        finish, self._finish, self._texts = self._finish, None, []
        if finish is not None:
            finish()
            if shown is not None:
                page_changed(shown)

    def drop(self):
        """Its labels are about to go: forget them."""
        self._timer.stop()
        self._finish, self._texts = None, []


class KitSwitch(QWidget):
    """The bar that floats over a character's kit: their normal one, or the one with the mechanic."""

    toggled = Signal(bool)
    HIGH, EDGE, BETWEEN = 54, 16, 16

    def __init__(self, parent):
        super().__init__(parent)
        self.on, self._title, self._choices, self._over = False, "", ("Normal", ""), None
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.TabFocus)
        self.hide()

    def set_kit(self, title, kind, on):
        """title: whose kit; kind: what the other one is called."""
        self._title, self._choices, self.on = title, ("Normal", kind), on
        self._describe()
        self.resize(self.sizeHint())
        self.update()

    def _describe(self):
        self.setAccessibleName(f"{self._title}: {self._choices[self.on]}")

    def _parts(self):
        """(how wide the title is, the choices' areas, where the key to the colours starts)"""
        title = QFontMetrics(look.font(13)).horizontalAdvance(self._title)
        bold, x, areas = QFontMetrics(look.font(13, bold=True)), self.EDGE + title + self.BETWEEN, []
        for words in self._choices:
            wide = bold.horizontalAdvance(words) + 30
            areas.append(QRectF(x, 11, wide, 32))
            x += wide
        return title, areas, x + self.BETWEEN

    def _key(self):
        small = QFontMetrics(look.font(12))
        return [(words, color, small.horizontalAdvance(words)) for words, color in (("Added", ADDED), ("Removed", REMOVED))]

    def sizeHint(self):
        return QSize(int(self._parts()[2] + sum(17 + wide + 12 for _w, _c, wide in self._key()) - 12 + self.EDGE), self.HIGH)

    def paintEvent(self, _event):
        p = look.painter(self, smooth=False)
        area = look.snap(p, self.rect()).adjusted(1, 1, -1, -1)
        draw_raised(p, area, 16, 1.0)
        p.setPen(QPen(QColor(look.HIGHLIGHT), 2 if self.hasFocus() else 1.5))
        p.setBrush(Qt.NoBrush)
        look.box(p, area, 16)
        title, areas, x = self._parts()
        look.write(p, look.font(13), look.SOFT, QRectF(self.EDGE, 0, title + 2, self.HIGH), Qt.AlignVCenter, self._title)
        draw_pressed(p, areas[0].united(areas[1]).adjusted(-3, 0, 3, 0), 9, look.TILE)
        for n, (words, place) in enumerate(zip(self._choices, areas)):
            chosen = n == int(self.on)
            if chosen or n == self._over:
                p.setPen(Qt.NoPen)
                fill = QColor(look.ACCENT if chosen else look.TEXT)
                fill.setAlpha(255 if chosen else 26)
                p.setBrush(fill)
                look.box(p, place.adjusted(0, 3, 0, -3), 9)
            look.write(p, look.font(13, bold=True), look.ON_ACCENT if chosen else look.TEXT if n == self._over else look.SOFT,
                       place, Qt.AlignCenter, words)
        for words, color, wide in self._key():
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(color))
            look.box(p, QRectF(x, self.HIGH / 2 - 6, 12, 12), 3)
            look.write(p, look.font(12), look.SOFT, QRectF(x + 17, 0, wide + 2, self.HIGH), Qt.AlignVCenter, words)
            x += 17 + wide + 12
        p.end()

    def _at(self, position):
        return next((n for n, area in enumerate(self._parts()[1]) if area.contains(position)), None)

    def _choose(self, on):
        if on != self.on:
            self.on = on
            self._describe()
            self.update()
            self.toggled.emit(on)

    def mousePressEvent(self, event):
        n = self._at(event.position())
        if event.button() == Qt.LeftButton and n is not None:
            self._choose(not self.on)  # (a press on either side switches it)

    def mouseMoveEvent(self, event):
        over = self._at(event.position())
        if over != self._over:
            self._over = over
            self.setCursor(Qt.ArrowCursor if over is None else Qt.PointingHandCursor)
            self.update()

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self._over = None
        self.update()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Left, Qt.Key_Right):
            self._choose(event.key() == Qt.Key_Right)
        elif event.key() in (Qt.Key_Space, Qt.Key_Return, Qt.Key_Enter):
            self._choose(not self.on)
        else:
            super().keyPressEvent(event)