"""Shared widgets, icons and the dark theme for Record Book."""

import ctypes
import math
import re
import threading
import time

import shiboken6
from PySide6.QtCore import (
    QEvent,
    QObject,
    QPoint,
    QPointF,
    QRect, QRectF,
    QSize,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QIcon,
    QImage,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPolygonF,
    QRegion,
)
from PySide6.QtWidgets import (
    QAbstractButton,
    QAbstractItemView,
    QAbstractScrollArea,
    QAbstractSlider,
    QAbstractSpinBox,
    QApplication,
    QBoxLayout,
    QComboBox,
    QLabel,
    QLayout,
    QListWidget,
    QPlainTextEdit,
    QScrollArea,
    QScrollBar,
    QWidget,
)

import gamedata
import theme


class AppEvents(QObject):
    """One event filter for the whole app, handing each event to the filters that want that kind (their WANTS). Qt calls
    into Python for every event and every filter, so with each of them installed by itself all of the app was slower.
    The filters are asked in the order they're given."""

    def __init__(self, app, *filters):
        super().__init__(app)
        self._wanted = {}
        for one in filters:
            for kind in one.WANTS:
                self._wanted.setdefault(kind, []).append(one.eventFilter)
        app.installEventFilter(self)

    def eventFilter(self, obj, event):
        for wants in self._wanted.get(event.type(), ()):
            if wants(obj, event):
                return True
        return False


class KeyboardFocus(QObject):
    """Marks the button reached with Tab (its property "keys"), for the look to put a line around it. Not one that was clicked."""

    WANTS = (QEvent.FocusIn, QEvent.FocusOut)

    def eventFilter(self, obj, event):
        if isinstance(obj, QAbstractButton):
            on = event.type() == QEvent.FocusIn and event.reason() in (Qt.TabFocusReason, Qt.BacktabFocusReason)
            if on != bool(obj.property("keys")):
                obj.setProperty("keys", on)
                obj.style().unpolish(obj)
                obj.style().polish(obj)
        return False


class _Refresh(QObject):
    """Says when the screen has shown a frame, while it's asked to: a timer runs a little faster or slower than the screen,
    so now and then a step would be seen twice, or not at all."""

    shown = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._go, self._heard = threading.Event(), True
        self.at = 0.0  # when the last one was
        self.works = QApplication.platformName() == "windows"
        if self.works:
            threading.Thread(target=self._watch, name="screen refresh", daemon=True).start()

    def start(self):
        self._heard = True
        self._go.set()

    def stop(self):
        self._go.clear()

    def heard(self):
        """The last one was dealt with. (One that comes before that is left out: they'd pile up.)"""
        self._heard = True

    def _watch(self):
        wait = ctypes.WinDLL("dwmapi").DwmFlush
        while True:
            self._go.wait()
            before = time.perf_counter()
            failed = wait()
            now = time.perf_counter()
            if failed or now - before < 0.0005:  # (no desktop to wait for, as while it's locked)
                time.sleep(0.004)
                now = time.perf_counter()
            if self._go.is_set() and self._heard:
                self._heard, self.at = False, now
                try:
                    self.shown.emit()
                except RuntimeError:  # the app is closing
                    return


class _Film(QWidget):
    """Laid over what's scrolling while it moves, and gone a moment after: it slides what's been drawn already, and has only
    the strip that comes into view drawn.

    Qt can do that itself, but not where a pixel of the app isn't a whole number of the screen's (Windows at 125%): there it
    draws the whole page again for each step, 10 to 20 ms with a new frame due every 4 (at 240 Hz). This also moves by the
    screen's pixels, not the app's. What's under it isn't drawn meanwhile: it's opaque.

    Over a picture (the art behind a side panel's list) only what's scrolled slides: the picture stays where it is behind it."""

    LEAST = 240  # a smaller area is quick enough without it
    TIE = 0.004  # what's halfway between two pixels goes to the lower one, as when the page is drawn
    KEPT = 2.5  # how much is kept, of the area's height: turning back finds it drawn
    PIECES = 4
    BAND, RUN = 32, 48  # where it's solid is looked up for this many rows at a time, and counts from this many pixels across

    def __init__(self, area):
        super().__init__(area)
        self.area, self.view = area, area.viewport()
        self.ensurePolished()  # (the app's styles take the next one back when they're applied)
        self.setAttribute(Qt.WA_OpaquePaintEvent)
        self.setAttribute(Qt.WA_NoSystemBackground)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setGeometry(self.view.geometry())
        self.ratio = self.devicePixelRatioF()
        self.unit = whole_pixels(self.ratio)
        spot = self.view.mapTo(self.window(), QPoint(0, 0))  # (it can start partway into a pixel of the screen)
        self.into_x, self.into_y = (at * self.ratio - math.floor(at * self.ratio + 1e-6) for at in (spot.x(), spot.y()))
        self.wide = math.ceil(self.view.width() * self.ratio + self.into_x - 1e-6)
        self.high = math.ceil(self.view.height() * self.ratio + self.into_y - 1e-6)
        # its first and last row can be there in part only: they're drawn, but not counted as drawn, so the next strip has them
        self.whole_from = math.ceil(self.into_y - 1e-6)
        self.whole_to = math.floor(self.view.height() * self.ratio + self.into_y + 1e-6)
        self.room = -int(-self.high * self.KEPT // self.BAND) * self.BAND  # (whole bands: none goes over its end)
        self.solid = {}  # band -> where it covers the picture behind it, as [(from, to)] across
        self.ring = QPixmap(self.wide, self.room)  # (a row of what's scrolled is at its place modulo this height)
        self.behind = self._behind()  # the picture it's over, or None for one plain colour
        self.back = QColor(Qt.transparent) if self.behind is not None else self._plain
        self.ring.fill(self.back)
        self.top = self.bottom = 0  # which of its rows are drawn, in the screen's pixels
        self.at = 0
        self.last = area.verticalScrollBar().value()  # where the page stood when it was last drawn
        self._page = area.widget() if isinstance(area, QScrollArea) else None
        if self._page is not None:
            self._page.installEventFilter(self)

    def eventFilter(self, _watched, event):
        """The page got longer or shorter while it moves: what's drawn of it isn't how it looks any more."""
        if event.type() == QEvent.Type.Resize and event.size().height() != event.oldSize().height():
            QTimer.singleShot(0, self, self.redraw)
        return False

    def redraw(self):
        """Something on the page changed: draw all of it that's in view again."""
        if self.isVisible() and self.geometry() == self.view.geometry():
            value = self.area.verticalScrollBar().value()
            self.solid.clear()
            self.top = self.bottom = math.floor(value * self.ratio + 1e-6) + self.whole_from
            at, self.at = self.at, None
            self.show_at(value)
            self.move_to(at / self.ratio)

    @classmethod
    def fits(cls, area):
        """Whether an area is worth one: a large one, in a window that's on screen."""
        view = area.viewport()
        return (view.isVisible() and not isinstance(area, QPlainTextEdit) and view.width() >= cls.LEAST and view.height() >= cls.LEAST
                and whole_pixels(area.devicePixelRatioF()) is not None)

    def _behind(self):
        """What's behind the area, as everything it's in draws it there: None if that's one plain colour (self._plain)."""
        chain, widget = [], self.view
        if not isinstance(self.area, QScrollArea):  # (a list or grid draws what's in it along with its background, which is clear)
            widget = self.area
        while widget is not None:
            chain.append(widget)
            widget = None if widget.isWindow() or getattr(widget, "covers", False) else widget.parentWidget()
        image = QImage(self.wide, self.high, QImage.Format_ARGB32_Premultiplied)
        image.setDevicePixelRatio(self.ratio)
        image.fill(QColor("#000000"))
        p = QPainter(image)
        p.translate((self.into_x + self.TIE) / self.ratio, (self.into_y + self.TIE) / self.ratio)
        for widget in reversed(chain):
            spot = self.view.mapTo(widget, QPoint(0, 0)) if widget is not self.view else QPoint(0, 0)
            widget.render(p, QPoint(0, 0), QRegion(QRect(spot, self.view.size())), QWidget.RenderFlag.DrawWindowBackground)
        p.end()
        image.setDevicePixelRatio(1)
        self._plain = image.pixelColor(image.width() // 2, image.height() // 2)
        inner = image.copy(1, 1, max(1, self.wide - 2), max(1, self.high - 2))  # (its edges can be there in part only)
        plain = QImage(inner.size(), inner.format())
        plain.fill(self._plain)
        return None if inner == plain else QPixmap.fromImage(image)

    def _covered(self):
        """Whether something lies over part of the area (the switch over a character's kit)."""
        widget = self.area
        while not widget.isWindow() and widget.parentWidget() is not None:
            parent, above = widget.parentWidget(), False
            place = QRect(self.view.mapTo(parent, QPoint(0, 0)), self.view.size())
            for other in parent.children():  # (in the order they're drawn)
                if other is widget:
                    above = True
                elif above and isinstance(other, QWidget) and other.isVisible() and not other.isWindow() and other.geometry().intersects(place):
                    return True
            widget = parent
        return False

    def start_at(self, value):
        """Begin with what's on screen, the area standing at value."""
        if self.behind is not None or self._covered():  # (what's on screen has the picture in it, or what floats over the page)
            self.show_at(value)
            return
        store = self.window().backingStore()
        screen = store.paintDevice() if store is not None else None
        if not isinstance(screen, QImage) or screen.devicePixelRatio() != self.ratio:
            self.show_at(value)
            return
        spot = self.view.mapTo(self.window(), QPoint(0, 0))
        x, y = (math.floor(at * self.ratio + 1e-6) for at in (spot.x(), spot.y()))
        top = math.floor(value * self.ratio + 1e-6)
        picture = screen.copy(x, y, self.wide, self.high)
        picture.setDevicePixelRatio(1)
        p = QPainter(self.ring)
        p.setCompositionMode(QPainter.CompositionMode_Source)
        at = top % self.room
        p.drawImage(0, at, picture)
        if at + self.high > self.room:
            p.drawImage(0, at - self.room, picture)
        p.end()
        self.top, self.bottom = top + self.whole_from, top + self.whole_to

    def show_at(self, value):
        """The area stands at a value: have what's new there drawn."""
        top = math.floor(value * self.ratio + 1e-6)
        first, last = top + self.whole_from, top + self.whole_to
        if first >= self.bottom or last <= self.top:  # (nothing of it yet)
            self.top = self.bottom = first
            self._draw(value, top, top + self.high)
            self.top, self.bottom = first, last
        elif last > self.bottom:
            self._draw(value, self.bottom, top + self.high)
            self.bottom = last
            self.top = max(self.top, self.bottom + 2 - self.room)
        elif first < self.top:
            self._draw(value, top, self.top)
            self.top = first
            self.bottom = min(self.bottom, self.top - 2 + self.room)

    def _draw(self, value, start, end):
        """Rows start to end, all of them in view with the area standing at value."""
        lower = value * self.ratio + self.into_y - start  # where the area's top edge comes in the strip
        first = max(0, math.floor(-lower / self.ratio))
        last = min(self.view.height(), math.ceil((end - start - lower) / self.ratio))
        strip = QPixmap(self.wide, end - start)
        strip.setDevicePixelRatio(self.ratio)
        strip.fill(self.back)
        p = QPainter(strip)
        p.translate((self.into_x + self.TIE) / self.ratio, first + (lower + self.TIE) / self.ratio)
        self.view.render(p, QPoint(0, 0), QRegion(0, first, self.view.width(), last - first), QWidget.RenderFlag.DrawChildren)
        p.end()
        strip.setDevicePixelRatio(1)
        p = QPainter(self.ring)
        p.setCompositionMode(QPainter.CompositionMode_Source)
        at = start % self.room
        p.drawPixmap(0, at, strip)
        if at + end - start > self.room:  # (over the end: the rest goes to the beginning)
            p.drawPixmap(0, at - self.room, strip)
        p.end()

    def move_to(self, at):
        """at: in the app's pixels, between two as well."""
        row = max(self.top - self.whole_from, min(self.bottom - self.whole_to, round(at * self.ratio)))
        if row != self.at:
            self.at = row
            self.update()

    def paintEvent(self, _event):
        p = QPainter(self)
        if self.behind is not None:
            self._paint_over(p)
            p.end()
            return
        start = self.at % self.room
        part = min(self.high, self.room - start)
        k = self.ratio
        x, y = -self.into_x / k, -self.into_y / k
        p.drawPixmap(QRectF(x, y, self.wide / k, part / k), self.ring, QRectF(0, start, self.wide, part))
        if part < self.high:
            p.drawPixmap(QRectF(x, y + part / k, self.wide / k, (self.high - part) / k), self.ring, QRectF(0, 0, self.wide, self.high - part))
        p.end()

    def _paint_over(self, p):
        """What's scrolled, over the picture that stays. Where it's solid it's only copied: mixing the two takes much longer,
        and most of a page is cards."""
        k, x, y = self.ratio, -self.into_x / self.ratio, -self.into_y / self.ratio

        def piece(pm, left, wide, high, to, come_from):
            p.drawPixmap(QRectF(x + left / k, y + to / k, wide / k, high / k), pm, QRectF(left, come_from, wide, high))

        row, end = self.at, self.at + self.high
        while row < end:
            band = row // self.BAND
            runs, last = self._solid(band), band + 1
            while last * self.BAND < end and last * self.BAND % self.room and self._solid(last) == runs:  # (more of the same)
                last += 1
            high, to, come_from = min(end, last * self.BAND) - row, row - self.at, row % self.room
            left = 0
            for start, stop in (*runs, (self.wide, self.wide)):
                if start > left:
                    p.setCompositionMode(QPainter.CompositionMode_Source)
                    piece(self.behind, left, start - left, high, to, to)
                    p.setCompositionMode(QPainter.CompositionMode_SourceOver)
                    piece(self.ring, left, start - left, high, to, come_from)
                if stop > start:
                    p.setCompositionMode(QPainter.CompositionMode_Source)
                    piece(self.ring, start, stop - start, high, to, come_from)
                left = stop
            row += high

    def _solid(self, band):
        """Where across nothing of what's behind shows through these rows (known once all of them are drawn)."""
        if band in self.solid:
            return self.solid[band]
        first = band * self.BAND
        if first < self.top or first + self.BAND > self.bottom:
            return ()
        rows = self.ring.copy(0, first % self.room, self.wide, self.BAND).toImage().convertToFormat(QImage.Format_Alpha8)
        bits, line = bytes(rows.constBits()), rows.bytesPerLine()
        every = int.from_bytes(bits[:self.wide], "little")
        for n in range(1, self.BAND):  # (255 in every row is all that's left as 255)
            every &= int.from_bytes(bits[n * line:n * line + self.wide], "little")
        found = tuple(m.span() for m in re.finditer(rb"\xff{%d,}" % self.RUN, every.to_bytes(self.wide, "little")))
        self.solid[band] = found = found if len(found) <= self.PIECES else ()  # (many small pieces take longer than mixing it all)
        return found


def whole_pixels(ratio):
    """The fewest pixels of the app that are a whole number of the screen's (4 at 125%), or None."""
    return next((n for n in range(1, 21) if abs(n * ratio - round(n * ratio)) < 1e-6), None)


class _Glide:
    """A scrollbar on its way somewhere."""

    def __init__(self, bar):
        self.bar = bar
        self.shown = bar.value()  # what it was last set to (anything else: something else moved it)
        self.at, self.speed = float(self.shown), 0.0
        self.target = self.aim = self.shown  # (aim: before it's rounded, or a touchpad's small moves would come to nothing)
        self.film = None


class SmoothScroller(QObject):
    """App-wide smooth scrolling: the mouse wheel, Page Up / Down, a click beside a scrollbar's handle and jumps to a place
    (glide_to) all glide there instead of jumping. One of the app's AppEvents.

    It moves as often as the screen refreshes, and by a spring that keeps its speed: turning the wheel again on the way
    carries on from there, where an animation started over would stop and start each time.

    When an area is already at its end, the wheel event is left alone so it scrolls the area around it, as normal.
    """

    WANTS = (QEvent.Type.Show, QEvent.Type.Wheel)
    LINE_PX = 40  # per line of the wheel's setting in Windows (3 lines a notch, unless it's been changed)
    STIFFNESS = 22  # how quickly it gets there: most of the way in a tenth of a second
    REST_MS = 140  # how long a film stays when it's there: the next turn of the wheel goes on with it
    current = None

    def __init__(self, parent=None):
        super().__init__(parent)
        SmoothScroller.current = self
        self._glides = {}  # scrollbar -> its _Glide
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.PreciseTimer)
        self._timer.timeout.connect(self._step)
        self._time = 0.0
        self._moving = False
        self._refresh = _Refresh(self)
        self._refresh.shown.connect(self._shown)
        self._films = {}  # scrollbar -> the _Film over its area, while it moves and a moment longer
        self._rest = QTimer(self, singleShot=True, interval=self.REST_MS)
        self._rest.timeout.connect(self._lift)

    # ----- what starts it -----
    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.Show:
            if isinstance(obj, QAbstractScrollArea):
                self._reserve_scrollbar(obj)
                for bar in (obj.verticalScrollBar(), obj.horizontalScrollBar()):
                    self._watch(bar)
            return False
        if event.modifiers() & Qt.ControlModifier:
            return False
        if isinstance(obj, QScrollBar):
            return self._turn(obj, event)
        area = obj.parent()
        if isinstance(obj, QAbstractSpinBox) or (isinstance(obj, QComboBox) and not obj.view().isVisible()):
            # the wheel over a dropdown or number box scrolls the page instead of changing its value
            while area is not None and not isinstance(area, QAbstractScrollArea):
                area = area.parent()
            if area is not None:
                self._scroll(area, event)
            return True
        if not isinstance(area, QAbstractScrollArea) or area.viewport() is not obj:
            return False
        return self._scroll(area, event)

    @staticmethod
    def _reserve_scrollbar(area):
        """Keep the vertical scrollbar's room permanently, so content never re-flows (and pages
        never jump) when the bar appears or disappears. When there's nothing to scroll the bar is
        disabled, which the stylesheet draws as an empty gutter. Popups (dropdown lists) are left alone."""
        if area.window().windowType() == Qt.Popup or area.verticalScrollBarPolicy() != Qt.ScrollBarAsNeeded:
            return
        area.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOn)
        bar = area.verticalScrollBar()

        def idle(minimum, maximum):
            value = "true" if maximum <= minimum else "false"
            if bar.property("idle") != value:
                bar.setProperty("idle", value)
                bar.style().unpolish(bar)
                bar.style().polish(bar)

        bar.rangeChanged.connect(idle)
        idle(bar.minimum(), bar.maximum())

    def _watch(self, bar):
        """Have the scrollbar's own steps (its keys, and clicks beside its handle) glide too."""
        if bar.property("glides"):
            return
        bar.setProperty("glides", True)

        def dragged(value):
            film = self._films.get(bar)
            if film is not None and bar.isSliderDown() and shiboken6.isValid(film) and film.geometry() == film.view.geometry():
                film.last = value
                film.show_at(value)
                film.move_to(value)
                self._rest.start()

        bar.valueChanged.connect(dragged)

        def stepped(action):
            if action == QAbstractSlider.SliderMove.value and bar.isSliderDown():  # dragged: it follows the mouse
                self._glides.pop(bar, None)
                self._film(bar)
                self._rest.start()
                return
            if action in (QAbstractSlider.SliderNoAction.value, QAbstractSlider.SliderMove.value):
                return
            wanted, now = bar.sliderPosition(), bar.value()
            if wanted == now:
                return
            bar.setSliderPosition(now)
            ends = action in (QAbstractSlider.SliderToMinimum.value, QAbstractSlider.SliderToMaximum.value)
            self.glide(bar, wanted if ends else self._heading(bar) + wanted - now)

        bar.actionTriggered.connect(stepped)

    def _scroll(self, area, event):
        delta = event.angleDelta()
        vertical = abs(delta.y()) >= abs(delta.x())
        if isinstance(area, QAbstractItemView):  # pixel scrolling, or each notch jumps a whole row
            if vertical:
                area.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
            else:
                area.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        return self._turn(area.verticalScrollBar() if vertical else area.horizontalScrollBar(), event)

    def _turn(self, bar, event):
        """The wheel turned over what a scrollbar moves; returns whether it can move that way."""
        delta = event.angleDelta()
        notches = (delta.y() if abs(delta.y()) >= abs(delta.x()) else delta.x()) / 120
        if not notches or bar.maximum() <= bar.minimum():
            return False
        lines = min(20, max(1, QApplication.wheelScrollLines()))
        area = bar.parent()
        while area is not None and not isinstance(area, QAbstractScrollArea):
            area = area.parent()
        line = 1 if isinstance(area, QPlainTextEdit) else self.LINE_PX  # (a text box's scrollbar counts lines, not pixels)
        return self.glide(bar, self._heading(bar) - notches * lines * line)

    # ----- the movement -----
    def _heading(self, bar):
        """Where it is, or is on its way to."""
        moving = self._glides.get(bar)
        return moving.aim if moving is not None and bar.value() == moving.shown else bar.value()

    def glide(self, bar, target, changed=False):
        """Move a scrollbar there; returns False if it's there already. changed: what's on the page isn't what's on screen."""
        target = max(bar.minimum(), min(bar.maximum(), target))
        moving = self._glides.get(bar)
        if moving is None or bar.value() != moving.shown:
            if abs(target - bar.value()) < 1:
                return False
            moving = self._glides[bar] = _Glide(bar)
            moving.film = self._film(bar, changed)
        moving.aim = target
        if moving.film is not None and bar.minimum() < target < bar.maximum():  # it stops where the page's pixels are the screen's
            unit = moving.film.unit
            target = max(bar.minimum(), min(bar.maximum(), round(target / unit) * unit))
        moving.target = target
        if self._refresh.works:
            if not self._moving:
                self._moving = True
                self._time = time.perf_counter()
                self._refresh.start()
        elif not self._timer.isActive():
            screen = bar.screen()
            self._timer.setInterval(max(4, int(1000 / max(60, screen.refreshRate() if screen else 60))))
            self._time = time.perf_counter()
            self._timer.start()
        return True

    def _shown(self):
        if self._moving:
            self._step(self._refresh.at)
        self._refresh.heard()

    def _film(self, bar, changed=False):
        """A film over what a vertical scrollbar moves, or None where it goes without."""
        area = bar.parent()
        while area is not None and not isinstance(area, QAbstractScrollArea):
            area = area.parent()
        old = self._films.get(bar)
        if old is not None:
            if (not changed and shiboken6.isValid(old) and old.isVisible() and old.geometry() == old.view.geometry()
                    and old.last == bar.value()):
                return old
            self._drop(bar)
        if area is None or bar is not area.verticalScrollBar() or not _Film.fits(area):
            return None
        film = self._films[bar] = _Film(area)
        (film.show_at if changed else film.start_at)(bar.value())
        film.move_to(bar.value())
        film.last = bar.value()
        film.show()
        film.setAttribute(Qt.WA_OpaquePaintEvent)
        film.raise_()
        return film

    def _drop(self, bar):
        film = self._films.pop(bar, None)
        if film is not None and shiboken6.isValid(film):
            film.hide()
            film.deleteLater()

    def _lift(self):
        """Nothing has moved for a moment: what's under the films is drawn again."""
        for bar in [b for b in self._films if b not in self._glides]:
            self._drop(bar)

    def _step(self, now=None):
        now = now or time.perf_counter()

        passed, self._time = max(0.0, min(0.05, now - self._time)), now
        k = self.STIFFNESS
        fade = math.exp(-k * passed)
        for bar, g in list(self._glides.items()):
            if not shiboken6.isValid(bar) or bar.value() != g.shown:  # gone, or moved by something else: that wins
                del self._glides[bar]
                self._drop(bar)
                continue
            g.target = max(bar.minimum(), min(bar.maximum(), g.target))  # (what it scrolls may have changed)
            away = g.at - g.target
            pull = g.speed + k * away
            g.at = g.target + (away + pull * passed) * fade
            g.speed = (g.speed - k * pull * passed) * fade
            there = abs(g.at - g.target) < 0.5 and abs(g.speed) < 20
            film = g.film if g.film is not None and shiboken6.isValid(g.film) and g.film.isVisible() else None
            if film is not None and film.geometry() != film.view.geometry():  # (the window's size changed)
                self._drop(bar)
                film = g.film = None
            if there:
                g.at = g.target
                del self._glides[bar]
                self._rest.start()
            if film is None:
                g.shown = round(g.at)
            else:  # the page itself goes in steps of whole pixels, a little ahead
                unit, down = film.unit, g.at > bar.value()
                ahead = (math.ceil if down else math.floor)(g.at / unit) * unit
                g.shown = max(bar.minimum(), min(bar.maximum(), int(g.target) if there else ahead))
            if bar.value() != g.shown:
                bar.setValue(g.shown)
                g.shown = bar.value()
            if film is not None:
                film.last = g.shown
                film.show_at(g.shown)
                film.move_to(g.at)
        if not self._glides:
            self._timer.stop()
            self._refresh.stop()
            self._moving = False


def scrolling():
    """Whether something is being scrolled just now: what can wait, waits."""
    current = SmoothScroller.current
    return current is not None and bool(current._glides or current._films)


class _LastInput(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]


def idle_seconds():
    """How long the mouse and keyboard have been left alone (what makes the window wait for a moment is done then)."""
    try:
        last = _LastInput(ctypes.sizeof(_LastInput))
        ctypes.windll.user32.GetLastInputInfo(ctypes.byref(last))
        return ((ctypes.windll.kernel32.GetTickCount() - last.dwTime) & 0xFFFFFFFF) / 1000
    except (AttributeError, OSError):  # (not on Windows)
        return 0


def lay_out_unseen(widget, width, height=None):
    """Have a hidden widget styled and arranged at this size, so that showing it is quick. (Qt leaves both until it's shown,
    unless it's asked to draw it: a single pixel will do.)"""
    if height is None:
        height = widget.heightForWidth(width) if widget.hasHeightForWidth() else widget.sizeHint().height()
    # Qt counts it as shown meanwhile: still in its layout, it would take its room from what's in view beside it
    around = widget.parentWidget().layout() if widget.parentWidget() is not None else None
    place = around.indexOf(widget) if isinstance(around, QBoxLayout) else -1
    if place >= 0:
        stretch = around.stretch(place)
        around.removeWidget(widget)
    try:
        widget.resize(width, max(1, height))
        widget.render(QPixmap(1, 1), QPoint(), QRegion(0, 0, 1, 1))
    finally:
        if place >= 0:
            around.insertWidget(place, widget, stretch)


def page_changed(widget):
    """Something on a page looks different now (words that fade): shown at once also where the page is just being scrolled."""
    current = SmoothScroller.current
    for film in list(current._films.values()) if current is not None else ():
        if shiboken6.isValid(film) and film.view.isAncestorOf(widget):
            film.redraw()


def glide_to(bar, value):
    """Scroll there smoothly."""
    if SmoothScroller.current is None or not bar.isVisible():
        bar.setValue(value)
    else:
        SmoothScroller.current.glide(bar, value, changed=True)


class SelectableText(QObject):
    """App-wide: any label with text can be highlighted and copied (links keep working). Labels that are
    clicked themselves (rows, chips, tiles) are left alone, so clicking them still works.
    One of the app's AppEvents. (Not left until the mouse is on a label: selectable text is drawn a pixel higher or lower, so
    it would jump.)"""

    WANTS = (QEvent.Type.Polish, QEvent.Type.Show)  # (also on Show: many labels get their text after they're made)

    def eventFilter(self, obj, event):
        if isinstance(obj, QLabel) and obj.text():
            if (obj.testAttribute(Qt.WA_TransparentForMouseEvents)
                    or "mousePressEvent" in vars(obj)  # given its own click (Home's showcase name)
                    or type(obj).mousePressEvent is not QLabel.mousePressEvent
                    or obj.window().windowType() == Qt.ToolTip
                    or isinstance(obj.parent(), QAbstractButton)
                    or _in_clickable(obj)):
                return False
            flags = obj.textInteractionFlags()
            if not flags & Qt.TextSelectableByMouse:
                obj.setTextInteractionFlags(flags | Qt.TextSelectableByMouse | Qt.LinksAccessibleByMouse)
        return False


def _in_clickable(widget):
    """Whether a widget sits in one of Record Book's own clickable rows or cards (a class of ours that
    handles the mouse itself): selectable text there would take the click."""
    parent = widget.parentWidget()
    while parent is not None:
        for cls in type(parent).__mro__:
            if cls.__module__.startswith("PySide6"):
                break
            if "mousePressEvent" in vars(cls) or "mouseReleaseEvent" in vars(cls):
                return True
        parent = parent.parentWidget()
    return False


def clear_layout(layout):
    """Remove and delete every widget in a layout (recursing into nested layouts).

    Any tooltip is hidden first: Qt's tooltip keeps a plain pointer to the widget it belongs to, so
    deleting that widget while its tooltip is up can crash the app later.
    """
    from PySide6.QtWidgets import QToolTip

    QToolTip.hideText()
    while layout.count():
        item = layout.takeAt(0)
        if item.widget():
            item.widget().hide()
            item.widget().deleteLater()
        elif item.layout():
            clear_layout(item.layout())


def glossary_tooltips(widget):
    """Show a term's explanation while hovering a glossary link ('term:...') in a QLabel or
    QTextBrowser; clicking the link shows it too."""
    from PySide6.QtGui import QCursor
    from PySide6.QtWidgets import QToolTip

    def hovered(href):
        text = gamedata.glossary_html(href.toString() if hasattr(href, "toString") else href)
        if text:
            QToolTip.showText(QCursor.pos(), text, widget)
        else:
            QToolTip.hideText()

    if isinstance(widget, QLabel):
        widget.setTextInteractionFlags(Qt.LinksAccessibleByMouse)
        widget.setOpenExternalLinks(False)
        widget.linkHovered.connect(hovered)
        widget.linkActivated.connect(hovered)
    else:  # QTextBrowser
        widget.highlighted.connect(hovered)
        widget.anchorClicked.connect(hovered)
        widget.setOpenLinks(False)
    return widget


class EvenGrid(QListWidget):
    """Icon grid that stretches its cells so the columns fill the full width
    instead of leaving a gap on the right."""

    def __init__(self, cell):
        super().__init__()
        self._cell = cell
        self.setGridSize(cell)

    def resizeEvent(self, event):
        # Always leave room for the scrollbar: if the cell width depended on whether it's showing,
        # a list that only just overflows would flip between the two layouts forever (jitter).
        bar = self.verticalScrollBar()
        extent = self.style().pixelMetric(self.style().PixelMetric.PM_ScrollBarExtent)
        width = self.viewport().width() + (bar.width() if bar.isVisible() else 0) - extent - 1
        columns = max(1, width // self._cell.width())
        size = QSize(max(self._cell.width(), width // columns), self._cell.height())
        if size != self.gridSize():
            self.setGridSize(size)
        super().resizeEvent(event)


# Prydwen's site palette (prydwen.gg): charcoal page, darker sidebar/top bar, square corners and
# their brand blue for active items and primary buttons.
ACCENT = "#009eec"
PAGE_BG = "#23242a"
BAR_BG = "#1c1d21"  # sidebar, top bar, footer
BAR_BORDER = "#33343a"
PANEL_BG = "#1c1d22"  # boxes on the page
PANEL_BORDER = "#373a43"
BUTTON_BG = "#2c2d33"
MUTED = "rgba(255,255,255,0.55)"

STYLESHEET = f"""
QWidget {{ background: transparent; color: #ffffff; font-family: '{theme.FONT}', '{theme.STANDARD_FONT}'; font-size: 10pt; }}
QMainWindow, #Root {{ background: {PAGE_BG}; }}
#NavPanel {{ background: {BAR_BG}; border-right: 1px solid {BAR_BORDER}; }}
#NavPanel QPushButton {{ background: transparent; border: none; border-radius: 0; padding: 10px 14px; text-align: left;
                         font-size: 11.5pt; color: rgba(255,255,255,0.75); }}
#NavPanel QPushButton:hover {{ color: #ffffff; background: rgba(255,255,255,0.03); }}
#NavPanel QPushButton:checked {{ color: {ACCENT}; font-weight: 600; }}
#Header {{ background: {BAR_BG}; border-bottom: 1px solid {BAR_BORDER}; }}
#NavToggle {{ border: none; font-size: 15pt; padding: 2px 8px; border-radius: 0; }}
#NavToggle:hover {{ background: rgba(255,255,255,0.06); }}
#Chip {{ background: {BUTTON_BG}; border: 1px solid {BAR_BORDER}; border-radius: 3px; }}
#Chip:hover {{ border-color: {ACCENT}; }}
#Chip[pinned="true"] {{ background: rgba(0,158,236,0.14); border-color: rgba(0,158,236,0.6); }}
#ChipPin {{ border: none; padding: 0 4px; font-size: 9pt; background: transparent; }}
#HeaderHint {{ color: {MUTED}; font-size: 9pt; }}
#Footer {{ background: {BAR_BG}; border-top: 1px solid {BAR_BORDER}; color: {MUTED}; font-size: 9pt; }}
#Footer QLabel {{ color: {MUTED}; font-size: 9pt; }}
/* the loading screen */
#LoadingPanel {{ background: {BAR_BG}; border: 1px solid {PANEL_BORDER}; border-radius: 10px; }}
#LoadingTitle {{ font-size: 18pt; font-weight: 800; color: #ffffff; }}
#LoadingNote {{ color: {MUTED}; font-size: 9pt; }}
QProgressBar#LoadingBar {{ background: rgba(255,255,255,0.08); border: none; border-radius: 3px; }}
QProgressBar#LoadingBar::chunk {{ background: {ACCENT}; border-radius: 3px; }}
QPushButton {{ background: {BUTTON_BG}; border: 1px solid {BAR_BORDER}; border-radius: 3px; padding: 7px 14px;
               color: rgba(255,255,255,0.9); font-weight: 600; }}
QPushButton:hover {{ border-color: {ACCENT}; }}
QPushButton:checked {{ background: {ACCENT}; border-color: {ACCENT}; color: #ffffff; }}
QPushButton:disabled {{ color: #5d6370; background: #25262b; border-color: #2c2d33; }}
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QDateEdit, QPlainTextEdit, QTextBrowser, QListWidget, QTableWidget {{
    background: rgba(0,0,0,0.28); border: 1px solid {BAR_BORDER}; border-radius: 4px; padding: 6px 10px;
    selection-background-color: rgba(0,158,236,0.45);
}}
QLineEdit:focus, QComboBox:focus, QPlainTextEdit:focus {{ border-color: {ACCENT}; }}
QComboBox {{ background: {BUTTON_BG}; }}
/* no arrow on any dropdown (like the talent levels): the box itself opens the list */
QComboBox::drop-down, QDateEdit::drop-down {{ width: 0; border: none; }}
QComboBox::down-arrow, QDateEdit::down-arrow {{ image: none; width: 0; }}
QDateEdit {{ background: {BUTTON_BG}; }}
QDateEdit::up-button, QDateEdit::down-button {{ width: 0; border: none; }}
QDateEdit::up-arrow, QDateEdit::down-arrow {{ image: none; width: 0; }}
/* the date picker's calendar, in the app's colours (so it follows light / dark and the theme too) */
QCalendarWidget QWidget {{ background: {PANEL_BG}; color: #ffffff; alternate-background-color: {BUTTON_BG}; }}
QCalendarWidget #qt_calendar_navigationbar {{ background: {BAR_BG}; border-bottom: 1px solid {PANEL_BORDER}; }}
QCalendarWidget QToolButton {{ background: transparent; border: none; color: #ffffff; font-weight: 700;
                               padding: 4px 8px; border-radius: 3px; }}
QCalendarWidget QToolButton:hover {{ background: rgba(0,158,236,0.18); }}
QCalendarWidget QToolButton::menu-indicator {{ image: none; width: 0; }}
QCalendarWidget QToolButton#qt_calendar_prevmonth, QCalendarWidget QToolButton#qt_calendar_nextmonth {{ font-size: 14pt; }}
QCalendarWidget QMenu {{ background: {PANEL_BG}; color: #ffffff; border: 1px solid {PANEL_BORDER}; }}
QCalendarWidget QMenu::item:selected {{ background: rgba(0,158,236,0.35); }}
QCalendarWidget QSpinBox {{ background: {BUTTON_BG}; color: #ffffff; border: 1px solid {PANEL_BORDER}; padding: 2px 6px;
                            selection-background-color: rgba(0,158,236,0.45); }}
QCalendarWidget QSpinBox::up-button, QCalendarWidget QSpinBox::down-button {{ width: 0; border: none; }}
QCalendarWidget QAbstractItemView {{ background: {PANEL_BG}; color: #ffffff; outline: 0; border: none;
                                     selection-background-color: {ACCENT}; selection-color: #ffffff; }}
QCalendarWidget QAbstractItemView:disabled {{ color: rgba(255,255,255,0.3); }}
QComboBox:disabled {{ background: #25262b; color: rgba(255,255,255,0.8); border-color: {BAR_BORDER}; }}
/* talent levels: just the number until hovered (blue), a 1-15 list when clicked */
QToolButton#LevelPick {{ background: transparent; border: 1px solid transparent; border-radius: 3px; padding: 2px 6px;
                         font-size: 13pt; font-weight: 700; color: #ffffff; }}
QToolButton#LevelPick:hover {{ background: rgba(0,158,236,0.18); border-color: {ACCENT}; }}
QToolButton#LevelPick[boosted="true"] {{ color: #6cc6f5; }}
QToolButton#LevelPick::menu-indicator {{ image: none; width: 0; }}
QComboBox QAbstractItemView {{ background: {PANEL_BG}; border: 1px solid {PANEL_BORDER}; selection-background-color: rgba(0,158,236,0.35); }}
QListWidget {{ outline: 0; }}
QListWidget::item {{ border: 1px solid transparent; border-radius: 0; padding: 4px; }}
QListWidget::item:hover {{ background: rgba(255,255,255,0.05); }}
QListWidget::item:selected {{ background: rgba(0,158,236,0.2); border: 1px solid {ACCENT}; color: #ffffff; }}
QHeaderView::section {{ background: {BUTTON_BG}; border: none; padding: 4px; }}
QDialog {{ background: {PAGE_BG}; }}
/* popups: no window frame, a black see-through box over the dimmed app */
QDialog#Popup {{ background: transparent; }}
/* the search overlay: no box, a big bar over the dimmed app and the matches under it */
#SearchPanel {{ background: transparent; border: none; }}
QToolTip {{ background: {PANEL_BG}; color: #e5e7ec; border: 1px solid {PANEL_BORDER}; padding: 6px; }}
QScrollBar:vertical {{ background: transparent; width: 10px; }}
QScrollBar::handle:vertical {{ background: #3a3d46; border-radius: 0; min-height: 30px; }}
QScrollBar::handle:vertical:hover {{ background: #4a4d57; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QScrollBar:vertical:disabled, QScrollBar:vertical[idle="true"] {{ background: transparent; }}
QScrollBar::handle:vertical:disabled, QScrollBar[idle="true"]::handle:vertical {{ background: transparent; }}
QSlider::groove:horizontal {{ height: 4px; background: #3a3d46; border: none; }}
QSlider::sub-page:horizontal {{ background: {ACCENT}; }}
QSlider::handle:horizontal {{ background: {ACCENT}; width: 14px; height: 14px; margin: -5px 0; border-radius: 7px; }}
"""


def themed_calendar(date_edit):
    """A date box with no arrow: clicking it opens a calendar in the app's look (it follows light / dark
    and the theme), and clicking a day picks it."""
    date_edit.setCalendarPopup(False)  # (its step buttons stay, at no width: hiding them squeezes the date to nothing)
    date_edit.setMinimumWidth(date_edit.fontMetrics().horizontalAdvance("0000-00-00") + 40)
    date_edit.setCursor(Qt.PointingHandCursor)
    date_edit._calendar_opener = _CalendarOpener(date_edit)
    date_edit.installEventFilter(date_edit._calendar_opener)
    date_edit.lineEdit().installEventFilter(date_edit._calendar_opener)
    return date_edit


class _CalendarOpener(QObject):
    def __init__(self, date_edit):
        super().__init__(date_edit)
        self.date_edit = date_edit

    def eventFilter(self, obj, event):
        kind = event.type()
        if kind == QEvent.Type.MouseButtonPress and event.button() == Qt.LeftButton:
            self.open()
            return True
        if kind in (QEvent.Type.MouseButtonRelease, QEvent.Type.MouseButtonDblClick):
            return True
        return False

    def open(self):
        from calendar_popup import open_calendar

        self.calendar = open_calendar(self.date_edit)


def shape_icon(shape, color="#e8e6e3", size=48):
    """Nav icons drawn in code: house, circle, square, triangle, buff…"""
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    pen = QPen(QColor(color), size * 0.08)
    pen.setJoinStyle(Qt.RoundJoin)
    p.setPen(pen)
    m = size * 0.18
    s = size - 2 * m
    if shape == "house":
        path = QPainterPath()
        path.moveTo(m, m + s * 0.45)
        path.lineTo(size / 2, m)
        path.lineTo(size - m, m + s * 0.45)
        path.moveTo(m + s * 0.15, m + s * 0.35)
        path.lineTo(m + s * 0.15, size - m)
        path.lineTo(size - m - s * 0.15, size - m)
        path.lineTo(size - m - s * 0.15, m + s * 0.35)
        path.addRect(QRectF(size / 2 - s * 0.12, size - m - s * 0.35, s * 0.24, s * 0.35))
        p.drawPath(path)
    elif shape == "circle":
        p.drawEllipse(QRectF(m, m, s, s))
    elif shape == "square":
        p.drawRoundedRect(QRectF(m, m, s, s), 3, 3)
    elif shape == "triangle":
        p.drawPolygon(QPolygonF([QPointF(size / 2, m), QPointF(size - m, size - m), QPointF(m, size - m)]))
    elif shape == "grid":
        cell = s * 0.42
        for gx in (m, size - m - cell):
            for gy in (m, size - m - cell):
                p.drawRoundedRect(QRectF(gx, gy, cell, cell), 2, 2)
    elif shape == "pin":  # push-pin: round head, short collar, needle
        p.setBrush(QColor(color))
        p.drawEllipse(QRectF(size * 0.3, size * 0.08, size * 0.4, size * 0.34))
        p.drawRect(QRectF(size * 0.2, size * 0.42, size * 0.6, size * 0.1))
        p.drawLine(QPointF(size / 2, size * 0.52), QPointF(size / 2, size * 0.94))
    elif shape == "person":  # a head and shoulders
        p.drawEllipse(QPointF(size / 2, m + s * 0.25), s * 0.22, s * 0.22)
        path = QPainterPath(QPointF(m + s * 0.08, size - m))
        path.cubicTo(m + s * 0.08, m + s * 0.52, size - m - s * 0.08, m + s * 0.52, size - m - s * 0.08, size - m)
        path.closeSubpath()
        p.drawPath(path)
    elif shape == "sword":  # pointing up to the right: its blade, guard and grip
        p.drawPolygon(QPolygonF([QPointF(size - m, m), QPointF(size - m - s * 0.04, m + s * 0.26), QPointF(m + s * 0.46, m + s * 0.76),
                                 QPointF(m + s * 0.24, m + s * 0.54), QPointF(m + s * 0.74, m + s * 0.04)]))
        p.drawLine(QPointF(m + s * 0.12, m + s * 0.52), QPointF(m + s * 0.48, m + s * 0.88))
        p.drawLine(QPointF(m + s * 0.28, m + s * 0.72), QPointF(m, size - m))
    elif shape == "flower":  # the first artifact of a set: five petals
        import math

        for n in range(5):
            a = math.radians(72 * n - 90)
            p.drawEllipse(QPointF(size / 2 + math.cos(a) * s * 0.3, size / 2 + math.sin(a) * s * 0.3), s * 0.19, s * 0.19)
        p.setBrush(QColor(color))
        p.drawEllipse(QPointF(size / 2, size / 2), s * 0.06, s * 0.06)
    elif shape == "globe":
        p.drawEllipse(QRectF(m, m, s, s))
        p.drawEllipse(QRectF(size / 2 - s * 0.22, m, s * 0.44, s))
        p.drawLine(QPointF(m, size / 2), QPointF(size - m, size / 2))
    elif shape == "refresh":  # circular arrow
        p.drawArc(QRectF(m, m, s, s), 60 * 16, 290 * 16)
        tip = QPointF(m + s * 0.75, m + s * 0.067)
        p.drawLine(tip, QPointF(tip.x() - s * 0.32, tip.y() + s * 0.02))
        p.drawLine(tip, QPointF(tip.x() - s * 0.02, tip.y() + s * 0.32))
    elif shape == "buff":  # two stacked up-chevrons
        for top in (m + s * 0.05, m + s * 0.5):
            p.drawPolyline(QPolygonF([QPointF(m + s * 0.1, top + s * 0.4), QPointF(size / 2, top), QPointF(size - m - s * 0.1, top + s * 0.4)]))
    elif shape == "tiers":  # three stacked bars, shorter going down (a tier list)
        for n, frac in enumerate((1.0, 0.75, 0.5)):
            y = m + s * (0.12 + n * 0.38)
            p.drawLine(QPointF(m, y), QPointF(m + s * frac, y))
    elif shape == "chart":  # a bar chart: three bars rising
        p.drawLine(QPointF(m, size - m), QPointF(size - m, size - m))
        for n, frac in enumerate((0.45, 0.7, 1.0)):
            x = m + s * (0.18 + n * 0.32)
            p.drawLine(QPointF(x, size - m - s * 0.1), QPointF(x, size - m - s * frac))
    elif shape == "todo":  # a checklist: a tick and two lines
        p.drawPolyline(QPolygonF([QPointF(m, m + s * 0.2), QPointF(m + s * 0.12, m + s * 0.32),
                                  QPointF(m + s * 0.32, m + s * 0.06)]))
        p.drawLine(QPointF(m + s * 0.45, m + s * 0.2), QPointF(size - m, m + s * 0.2))
        p.drawRect(QRectF(m + s * 0.02, m + s * 0.62, s * 0.22, s * 0.22))
        p.drawLine(QPointF(m + s * 0.45, m + s * 0.73), QPointF(size - m, m + s * 0.73))
    elif shape == "crown":  # end-game content: a crown
        p.drawPolygon(QPolygonF([QPointF(m, size - m - s * 0.15), QPointF(m, m + s * 0.25),
                                 QPointF(m + s * 0.28, m + s * 0.5), QPointF(size / 2, m + s * 0.1),
                                 QPointF(size - m - s * 0.28, m + s * 0.5), QPointF(size - m, m + s * 0.25),
                                 QPointF(size - m, size - m - s * 0.15)]))
    elif shape == "gear":  # cog: a ring with eight teeth
        import math

        centre = QPointF(size / 2, size / 2)
        for i in range(8):
            a = math.pi / 4 * i
            inner = QPointF(centre.x() + math.cos(a) * s * 0.33, centre.y() + math.sin(a) * s * 0.33)
            outer = QPointF(centre.x() + math.cos(a) * s * 0.5, centre.y() + math.sin(a) * s * 0.5)
            p.drawLine(inner, outer)
        p.drawEllipse(centre, s * 0.33, s * 0.33)
        p.drawEllipse(centre, s * 0.12, s * 0.12)
    elif shape == "search":  # a magnifying glass
        p.drawEllipse(QRectF(m, m, s * 0.72, s * 0.72))
        p.drawLine(QPointF(m + s * 0.64, m + s * 0.64), QPointF(size - m, size - m))
    elif shape == "new":  # a sparkle, with a small one beside it
        for x, y, r in ((m + s * 0.4, m + s * 0.56, s * 0.44), (m + s * 0.86, m + s * 0.14, s * 0.16)):
            path = QPainterPath(QPointF(x, y - r))
            for dx, dy in ((r, 0), (0, r), (-r, 0), (0, -r)):
                path.quadTo(QPointF(x, y), QPointF(x + dx, y + dy))
            p.drawPath(path)
    p.end()
    return QIcon(pm)


class FlowLayout(QLayout):
    """Widgets left to right, wrapping onto a new line when the row is full (Qt's flow layout example)."""

    def __init__(self, parent=None, spacing=6):
        super().__init__(parent)
        self._items = []
        self.setContentsMargins(0, 0, 0, 0)
        self.setSpacing(spacing)

    def addItem(self, item):
        self._items.append(item)

    def count(self):
        return len(self._items)

    def itemAt(self, i):
        return self._items[i] if 0 <= i < len(self._items) else None

    def takeAt(self, i):
        return self._items.pop(i) if 0 <= i < len(self._items) else None

    def expandingDirections(self):
        return Qt.Orientations()

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self._place(QRectF(0, 0, width, 0).toRect(), move=False)

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._place(rect, move=True)

    def sizeHint(self):
        return self.minimumSize()

    def minimumSize(self):
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        margins = self.contentsMargins()
        return size + QSize(margins.left() + margins.right(), margins.top() + margins.bottom())

    def _place(self, rect, move):
        margins = self.contentsMargins()
        left, top = rect.x() + margins.left(), rect.y() + margins.top()
        right = rect.right() - margins.right()
        x, y, line = left, top, 0
        for item in self._items:
            hint = item.sizeHint()
            if x + hint.width() > right + 1 and line > 0:
                x, y, line = left, y + line + self.spacing(), 0
            if move:
                from PySide6.QtCore import QRect

                item.setGeometry(QRect(x, y, hint.width(), hint.height()))
            x += hint.width() + self.spacing()
            line = max(line, hint.height())
        return y + line - rect.y() + margins.bottom()


BOOSTED = "#6cc6f5"  # a talent level raised by a constellation (the accent's light shade, in every theme)


def talents_text(char_id, constellation, levels, sep="/", pad=False):
    """Talent levels as rich text, with the constellation's levels added and those talents highlighted
    ("10/<13>/<13>" at C6). pad: two digits ("06/09/13", Home's showcase)."""
    shown, boosted = gamedata.talent_levels(char_id, constellation, levels)
    parts = []
    for level, up in zip(shown, boosted):
        text = f"{level:02d}" if pad else str(level)
        parts.append(f"<span style='color:{BOOSTED}'>{text}</span>" if up else text)
    return sep.join(parts)


def tint(pixmap, color):
    """Recolor a white-ish icon (element symbols are white) to a color."""
    out = QPixmap(pixmap.size())
    out.fill(Qt.transparent)
    p = QPainter(out)
    p.drawPixmap(0, 0, pixmap)
    p.setCompositionMode(QPainter.CompositionMode_SourceIn)
    p.fillRect(out.rect(), QColor(color))
    p.end()
    return out
