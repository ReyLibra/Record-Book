"""Going back and forward: the places you've been in the app (a page, and who or what was open on it), the two arrows in the top
bar that walk through them, and the list of them on a right-click.

A page with more than one place on it calls its moving() before it opens another, and has
    place()         -> (which place it is, a dict of what else to put back)
    go_to(which, details)
    still_there(which)"""

from PySide6.QtCore import QEvent, QObject, QPoint, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QIcon, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (QAbstractScrollArea, QApplication, QFrame, QPlainTextEdit, QSizePolicy, QTextEdit, QToolButton,
                               QWidget)
from shiboken6 import isValid

import gamedata
import look
from widgets import shape_icon

MOST = 60  # places kept
SETTLE_MS, SETTLE_TRIES = 30, 60  # a page put back is as long as it was a moment later: until then it's scrolled again


class Place:
    def __init__(self, page, which, details, scrolled, words):
        self.page, self.which, self.details = page, which, details
        self.scrolled = scrolled  # [(what scrolls, how far)]
        self.title, self.note, self.icon, self.back, self.whole = words

    def same(self, other):
        return (self.page, self.which) == (other.page, other.which)


class History(QObject):
    """The places, and which one of them is open."""

    changed = Signal()

    def __init__(self, window, describe):
        """describe(page's number, which) -> (title, note, picture's address or a shape's name, the picture's back, whether it's
        shown whole)."""
        super().__init__(window)
        self.window, self._describe = window, describe
        self.places, self.at = [], -1
        self._walking = False
        self._arriving = QTimer(self, singleShot=True, interval=0)  # (one press can open a page and then something on it)
        self._arriving.timeout.connect(self._arrive)
        self._settling = QTimer(self, interval=SETTLE_MS)
        self._settling.timeout.connect(self._settle)
        self._left = []
        for page in window.pages:
            page.moving = self.moving

    # ----- keeping track -----
    def _here(self):
        n = self.window.stack.currentIndex()
        page = self.window.pages[n]
        which, details = page.place() if hasattr(page, "place") else (None, {})
        scrolled = [(area, area.verticalScrollBar().value()) for area in page.findChildren(QAbstractScrollArea)
                    if area.isVisible() and not isinstance(area, (QPlainTextEdit, QTextEdit))]
        return Place(n, which, details, scrolled, self._describe(n, which, details))

    def moving(self):
        """Another place is about to open: remember how this one was left."""
        if self._walking or self._arriving.isActive():
            return
        self._settling.stop()
        if self.places:
            self.places[self.at] = self._here()
        self._arriving.start()

    def _arrive(self):
        self._arriving.stop()
        here = self._here()
        if self.places and here.same(self.places[self.at]):
            self.places[self.at] = here
        else:
            self.places[self.at + 1:] = [here]
            self.places = self.places[-MOST:]
            self.at = len(self.places) - 1
        self.changed.emit()

    # ----- going there -----
    def _open_still(self, place):
        page = self.window.pages[place.page]
        return not hasattr(page, "still_there") or page.still_there(place.which)

    def next(self, step):
        """The number of the place before (-1) or after (1) this one, or None. What's gone since (a deleted tier list) is passed."""
        n = self.at + step
        while 0 <= n < len(self.places):
            if not self.places[n].same(self.places[self.at]) and self._open_still(self.places[n]):
                return n
            n += step
        return None

    def listed(self):
        """[(number, place)] to choose from, the latest first."""
        out = []
        for n, place in enumerate(self.places):
            if n != self.at and (not self._open_still(place) or out and place.same(out[-1][1])):
                continue
            if n == self.at and out and place.same(out[-1][1]):
                out.pop()
            out.append((n, place))
        return out[::-1]

    def walk(self, step):
        if self._arriving.isActive():
            self._arrive()
        n = self.next(step)
        if n is not None:
            self.open(n)

    def open(self, n):
        if n == self.at or not 0 <= n < len(self.places):
            return
        if self._arriving.isActive():
            self._arrive()
        self.places[self.at] = self._here()
        self.at, place = n, self.places[n]
        self._walking = True
        try:
            self.window.show_place(place)
        finally:
            self._walking = False
        self._left = [[area, value, None] for area, value in place.scrolled]
        self._tries = SETTLE_TRIES
        self._settle()
        self._settling.start()
        self.changed.emit()

    def _settle(self):
        """Scroll what's open to where it was. (Some of a page comes in later, and it's too short for that until then.)"""
        left = []
        for area, value, last in self._left:
            if not isValid(area):
                continue
            bar = area.verticalScrollBar()
            if not area.isVisible():  # (a character that's still loading)
                left.append([area, value, None])
            elif last is not None and bar.value() not in (0, last):
                continue  # (scrolled by hand meanwhile)
            else:
                there = last == value == bar.value()
                bar.setValue(value)
                if not there:
                    left.append([area, value, bar.value()])
        self._left = left
        self._tries -= 1
        if not left or self._tries <= 0:
            self._settling.stop()


class SideButtons(QObject):
    """A mouse's back and forward buttons, anywhere in the window. (For widgets.AppEvents.)"""

    WANTS = (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonDblClick)

    def eventFilter(self, _obj, event):
        step = {Qt.BackButton: -1, Qt.ForwardButton: 1}.get(event.button())
        if step is None:
            return False
        history = getattr(QApplication.activeWindow(), "history", None)  # (a popup has none)
        if history is not None and QApplication.activePopupWidget() is None:
            history.walk(step)
        return True


class Arrows(QFrame):
    """Back and forward."""

    WIDTH = 78

    def __init__(self):
        super().__init__()
        self.setObjectName("LkArrows")
        self.setFixedWidth(self.WIDTH)
        self.history = None
        row = look.hbox(self, (3, 3, 3, 3), 2)
        self.buttons = {}
        for step, side, name in ((-1, "left", "Back"), (1, "right", "Forward")):
            button = QToolButton()
            button.setAccessibleName(name)
            button.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
            button.setIconSize(QSize(18, 18))
            icon = QIcon(self._drawn(side, look.TEXT))
            icon.addPixmap(self._drawn(side, look.mix(look.CARD, look.SOFT, 0.4)), QIcon.Disabled)
            button.setIcon(icon)
            button.clicked.connect(lambda _=False, step=step: self.history.walk(step))
            row.addWidget(button)
            self.buttons[step] = button
            if step < 0:
                line = QFrame()
                line.setObjectName("LkArrowsLine")
                line.setFixedSize(1, 18)
                row.addWidget(line)

    @staticmethod
    def _drawn(side, color):
        pm = QPixmap(72, 72)
        pm.fill(Qt.transparent)
        p = look.painter(pm, smooth=False)
        p.scale(4, 4)
        look.chevron(p, 9, 9, side, color)
        p.end()
        return pm

    def follow(self, history):
        self.history = history
        history.changed.connect(self.show_state)
        for step, keys in ((-1, ("Alt+Left", Qt.Key_Back)), (1, ("Alt+Right", Qt.Key_Forward))):
            for key in keys:
                QShortcut(QKeySequence(key), history.window, activated=lambda step=step: history.walk(step))
        self.show_state()

    def show_state(self):
        for step, button in self.buttons.items():
            n = self.history.next(step)
            button.setEnabled(n is not None)
            button.setCursor(Qt.ArrowCursor if n is None else Qt.PointingHandCursor)
            name = button.accessibleName()
            if n is None:
                button.setToolTip(f"{name}: nowhere to go yet")
                continue
            place = self.history.places[n]
            button.setToolTip(f"{name} to {place.title}{f' ({place.note})' if place.note else ''}\n"
                              f"Alt+{'Left' if step < 0 else 'Right'}, or right-click for everywhere you've been")

    def contextMenuEvent(self, event):
        places = self.history.listed()
        if len(places) > 1:
            PlaceList(self.history, places, self).open_under(self)
        event.accept()


class PlaceList(QWidget):
    """Where you've been, the latest at the top; picking one goes there."""

    WIDE, ROW, PAD, PICTURE, SHOWN = 330, 46, 8, 36, 10

    def __init__(self, history, places, parent):
        super().__init__(parent, Qt.Popup | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setMouseTracking(True)
        self.setAccessibleName("Where you've been")
        now = next(k for k, (n, _place) in enumerate(places) if n == history.at)
        first = max(0, min(now - self.SHOWN // 2, len(places) - self.SHOWN))  # (those around the open one, when they don't all fit)
        self.history, self.places = history, places[first:first + self.SHOWN]
        self.now = now - first
        self.over = self.now
        self._pictures = {}
        self.setFixedSize(self.WIDE, 2 * self.PAD + self.ROW * len(self.places))
        for k, (_n, place) in enumerate(self.places):
            if "/" in place.icon:
                gamedata.load_pixmap(place.icon, lambda pm, k=k, place=place: self._loaded(k, place, pm))

    def _loaded(self, k, place, pm):
        if pm is not None and isValid(self):
            self._pictures[k] = look.tile_pixmap(pm, self.PICTURE, 9, place.back, self.devicePixelRatioF(), whole=place.whole)
            self.update()

    def open_under(self, widget):
        self.move(widget.mapToGlobal(QPoint(0, widget.height() + 6)))
        self.show()

    def _row(self, k):
        return QRectF(self.PAD, self.PAD + k * self.ROW, self.width() - 2 * self.PAD, self.ROW)

    def _at(self, point):
        return next((k for k in range(len(self.places)) if self._row(k).contains(point)), None)

    def _go(self, k):
        history, n = self.history, self.places[k][0]
        self.close()
        QTimer.singleShot(0, history, lambda: history.open(n))

    def mouseMoveEvent(self, event):
        over = self._at(event.position())
        if over is not None and over != self.over:
            self.over = over
            self.update()

    def mouseReleaseEvent(self, event):
        k = self._at(event.position())
        if k is not None and event.button() == Qt.LeftButton:
            self._go(k)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Up, Qt.Key_Down):
            self.over = max(0, min(len(self.places) - 1, self.over + (1 if event.key() == Qt.Key_Down else -1)))
            self.update()
        elif event.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            self._go(self.over)
        else:
            super().keyPressEvent(event)  # (Esc closes it)

    def paintEvent(self, _event):
        p = look.painter(self)
        p.setPen(QColor(look.LINE))
        p.setBrush(QColor(look.CARD))
        look.box(p, look.snap(p, self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 12)
        for k, (_n, place) in enumerate(self.places):
            row = self._row(k)
            if k == self.over:
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(look.TILE))
                look.box(p, row.adjusted(0, 1, 0, -1), 9)
            box = QRectF(row.left() + 8, row.center().y() - self.PICTURE / 2, self.PICTURE, self.PICTURE)
            if k in self._pictures:
                look.put(p, box, self._pictures[k])
            elif "/" not in place.icon:
                pm = shape_icon(place.icon, look.SOFT, 80).pixmap(80, 80)
                look.put(p, box.adjusted(8, 8, -8, -8), pm)
            words = QRectF(box.right() + 12, row.top(), row.right() - 14 - box.right() - 12, row.height())
            p.setFont(look.font(13))
            note = "Open now" if k == self.now else place.note
            p.setPen(QColor(look.HIGHLIGHT if k == self.now else look.SOFT))
            p.drawText(words, Qt.AlignVCenter | Qt.AlignRight, note)
            words.setRight(words.right() - (p.fontMetrics().horizontalAdvance(note) + 12 if note else 0))
            p.setFont(look.font(14, bold=True))
            p.setPen(QColor(look.TEXT))
            p.drawText(words, Qt.AlignVCenter | Qt.AlignLeft, p.fontMetrics().elidedText(place.title, Qt.ElideRight, int(words.width())))
        p.end()
