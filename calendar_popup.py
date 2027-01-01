"""The calendar a date box opens: a month at a time, click a day to pick it."""

import calendar
from datetime import date, timedelta

from PySide6.QtCore import QLocale, QPoint, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPen
from PySide6.QtWidgets import QWidget

import look

SIDE, TOP, CELL_W, CELL_H = 16, 74, 36, 34


class CalendarPopup(QWidget):
    """The arrows (or the wheel, Page Up and Down) change the month; the arrow keys and Enter pick a day."""

    picked = Signal(object)  # a datetime.date

    def __init__(self, day, first, last, parent=None):
        """day: the one picked now; first, last: the earliest and latest allowed."""
        super().__init__(parent, Qt.Popup | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setMouseTracking(True)
        self.setAccessibleName("Calendar")
        self.day, self._first, self._last = day, first, last
        self.at = day  # the day the arrow keys are on; its month is the one shown
        self._hover = None
        self._start = QLocale().firstDayOfWeek().value % 7  # 0: Sunday
        self._size()

    def _size(self):
        self.setFixedSize(2 * SIDE + 7 * CELL_W, TOP + 6 * CELL_H + 12)  # (six weeks: it doesn't jump between months)

    def _weeks(self):
        return calendar.Calendar((self._start + 6) % 7).monthdatescalendar(self.at.year, self.at.month)

    def _cell(self, row, column):
        return QRectF(SIDE + column * CELL_W, TOP + row * CELL_H, CELL_W, CELL_H)

    def _arrow(self, step):
        return QRectF(self.width() - 78 + (34 if step > 0 else 0), 12, 30, 30)

    def _allowed(self, day):
        return self._first <= day <= self._last

    def _spot(self, pos):
        """What's there: -1 or 1 (an arrow), a day, or None."""
        for step in (-1, 1):
            if self._arrow(step).contains(pos):
                return step
        for r, week in enumerate(self._weeks()):
            for c, day in enumerate(week):
                if self._cell(r, c).contains(pos):
                    return day if self._allowed(day) else None
        return None

    def turn(self, months):
        month = self.at.year * 12 + self.at.month - 1 + months
        year, month = month // 12, month % 12 + 1
        if not 1 <= year <= 9998:
            return
        self._go(date(year, month, min(self.at.day, calendar.monthrange(year, month)[1])))

    def _go(self, day):
        self.at = max(self._first, min(self._last, day))
        self._hover = None
        self.update()

    def _pick(self, day):
        if self._allowed(day):
            self.picked.emit(day)
            self.close()

    def mousePressEvent(self, event):
        if not self.rect().contains(event.position().toPoint()):
            super().mousePressEvent(event)  # (outside: Qt closes it)
            return
        spot = self._spot(event.position())
        if isinstance(spot, date):
            self._pick(spot)
        elif spot:
            self.turn(spot)

    def mouseMoveEvent(self, event):
        spot = self._spot(event.position())
        self.setCursor(Qt.PointingHandCursor if spot else Qt.ArrowCursor)
        if spot != self._hover:
            self._hover = spot
            self.update()

    def wheelEvent(self, event):
        if event.angleDelta().y():
            self.turn(-1 if event.angleDelta().y() > 0 else 1)
        event.accept()

    def keyPressEvent(self, event):
        days = {Qt.Key_Left: -1, Qt.Key_Right: 1, Qt.Key_Up: -7, Qt.Key_Down: 7}.get(event.key())
        if days:
            self._go(self.at + timedelta(days=days))
        elif event.key() in (Qt.Key_PageUp, Qt.Key_PageDown):
            self.turn((-1 if event.key() == Qt.Key_PageUp else 1) * (12 if event.modifiers() & Qt.ShiftModifier else 1))
        elif event.key() in (Qt.Key_Return, Qt.Key_Enter):
            self._pick(self.at)
        elif event.key() == Qt.Key_Escape:
            self.close()
        else:
            super().keyPressEvent(event)

    def paintEvent(self, _event):
        p = look.painter(self, smooth=False)
        p.setPen(QPen(QColor(look.LINE), 1))
        p.setBrush(QColor(look.CARD))
        look.box(p, look.snap(p, self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 16)
        look.write(p, look.font(16, bold=True), look.TEXT, QRectF(SIDE + 6, 12, 180, 30), Qt.AlignVCenter, f"{self.at:%B %Y}")
        for step in (-1, 1):
            area = self._arrow(step)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(look.mix(look.TILE, look.SOFT, 0.2) if self._hover == step else look.TILE))
            look.box(p, area, 9)
            p.save()
            p.translate(area.center())
            if step < 0:
                p.rotate(180)
            look.chevron(p, 0, 0, "right", look.HIGHLIGHT)
            p.restore()
        p.setFont(look.font(13))
        p.setPen(QColor(look.SOFT))
        for c in range(7):
            name = ("Su", "Mo", "Tu", "We", "Th", "Fr", "Sa")[(self._start + c) % 7]
            p.drawText(QRectF(SIDE + c * CELL_W, 48, CELL_W, 24), Qt.AlignCenter, name)
        today = date.today()
        for r, week in enumerate(self._weeks()):
            for c, day in enumerate(week):
                area = self._cell(r, c)
                box = area.adjusted(3, 2, -3, -2)
                on, inside = day == self.day, day.month == self.at.month
                if on or day == today or day == self._hover:
                    p.setPen(Qt.NoPen)
                    p.setBrush(QColor(look.ACCENT if on else look.TILE))
                    look.box(p, box, 9)
                if day == self.at and not on:
                    look.ring(p, box, 9, 1.5, 0)
                color = look.ON_ACCENT if on else look.TEXT if inside else look.SOFT
                p.setPen(QColor(color if self._allowed(day) else look.mix(look.SOFT, look.CARD, 0.6)))
                p.setFont(look.font(13, bold=on or day == today))
                p.drawText(area, Qt.AlignCenter, str(day.day))
        p.end()


def open_calendar(edit):
    """The calendar under (or, with no room there, above) a QDateEdit; picking a day sets it."""
    from PySide6.QtCore import QDate

    plain = lambda d: date(d.year(), d.month(), d.day())
    popup = CalendarPopup(plain(edit.date()), plain(edit.minimumDate()), min(plain(edit.maximumDate()), date(9998, 12, 31)), edit)
    popup.picked.connect(lambda d: edit.setDate(QDate(d.year, d.month, d.day)))
    below = edit.mapToGlobal(QPoint(edit.width() - popup.width(), edit.height() + 4))
    screen = edit.screen().availableGeometry()
    if below.y() + popup.height() > screen.bottom():
        below.setY(edit.mapToGlobal(QPoint(0, 0)).y() - popup.height() - 4)
    below.setX(max(screen.left(), min(below.x(), screen.right() - popup.width())))
    popup.move(below)
    popup.show()
    return popup
