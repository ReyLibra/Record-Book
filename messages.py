"""The message at the bottom of the page: what was just done, what's in the way, what can be done now, or what was taken
away, with Undo."""

from PySide6.QtCore import QEasingCurve, QEvent, QPointF, QRectF, Qt, QTimer, QVariantAnimation
from PySide6.QtGui import QColor, QFontMetrics, QPen
from PySide6.QtWidgets import QWidget

import look
from depth import draw_shadow

HIGH, AROUND = 48, 20  # the pill; the room its shadow has on every side
FROM_BOTTOM = 18  # of the page
SHORT_MS, UNDO_MS = 4000, 8000  # how long it stays: a message, and one with Undo
RISE = 14  # it comes up this far


class Pill(QWidget):
    """One message at a time. It waits while the mouse is on it."""

    def __init__(self, parent, page):
        """page: the widget it stands at the bottom of."""
        super().__init__(parent)
        self._page, self._text, self._shown, self._kind = page, "", "", "note"
        self._undo = self._action = None
        self._way = 0.0  # how far it has come up
        self.button = look.push_button("Undo", "LkUndo", self._pressed)
        self.button.setParent(self)
        self.button.setFocusPolicy(Qt.TabFocus)
        self.button.setFixedHeight(32)
        self._stay = QTimer(self, singleShot=True)
        self._stay.timeout.connect(self.leave)
        self._move = QVariantAnimation(self, duration=160, easingCurve=QEasingCurve.OutCubic)
        self._move.valueChanged.connect(self._moved)
        self._move.finished.connect(self._arrived)
        page.installEventFilter(self)
        self.hide()

    def tell(self, text):
        """Something to know, or to do first. Nothing ("") takes down the last one."""
        self._show(text, "note")

    def done(self, text):
        self._show(text, "done")

    def undoable(self, text, undo):
        """Something was taken away; undo() puts it back."""
        self._show(text, "gone", undo)

    def offer(self, text, button, action, tooltip=""):
        """Something that can be done now: the button does action()."""
        self._show(text, "note", action=action, button=button, tooltip=tooltip)

    def _pressed(self):
        action = self._action
        if action is None:
            self.undo()
        else:
            self.leave()
            action()

    def undo(self):
        """Put back what was taken away last, while the pill still offers it."""
        undo, self._undo = self._undo, None
        if undo is not None:
            undo()
            self.done("It's back")

    def _show(self, text, kind, undo=None, action=None, button="Undo", tooltip="Put it back (Ctrl+Z)"):
        if not text:
            self.leave()
            return
        self._text, self._kind, self._undo, self._action = text, kind, undo, action
        pressable = bool(undo or action)
        self.setAccessibleName(text)
        self.button.setText(button)
        self.button.setToolTip(tooltip)
        self.button.setVisible(pressable)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, not pressable)  # (what it covers can still be clicked)
        self._place()
        self.show()
        self.raise_()
        self._stay.start(UNDO_MS if pressable else SHORT_MS)
        self._go(1.0)
        self.update()

    def leave(self):
        self._stay.stop()
        self._undo = self._action = None
        if self.isVisible():
            self._go(0.0)

    def _go(self, to):
        self._move.stop()
        if self._way == to:
            self._moved(to)
            return
        self._move.setStartValue(self._way)
        self._move.setEndValue(to)
        self._move.start()

    def _moved(self, way):
        self._way = way
        self._place()
        self.update()

    def _arrived(self):
        if self._way == 0:
            self.hide()

    def _place(self):
        """In the middle of the page's bottom, as wide as its words (but no wider than the page)."""
        area, metrics = self._page.geometry(), QFontMetrics(look.font(14, bold=True))
        room = area.width() - 60 - 50 - 20
        pressable = bool(self._undo or self._action)
        side = self.button.sizeHint().width() + 20 if pressable else 0
        self._shown = metrics.elidedText(self._text, Qt.ElideRight, room - side)
        self.setToolTip(self._text if self._shown != self._text else "")
        wide = 50 + metrics.horizontalAdvance(self._shown) + (side + 8 if pressable else 22)
        self.setGeometry(area.x() + (area.width() - wide) // 2 - AROUND,
                         area.bottom() + 1 - FROM_BOTTOM - HIGH - AROUND + round((1 - self._way) * RISE), wide + 2 * AROUND, HIGH + 2 * AROUND)
        self.button.setGeometry(self.width() - AROUND - 8 - self.button.sizeHint().width(), AROUND + 8, self.button.sizeHint().width(), 32)

    def eventFilter(self, _page, event):
        if event.type() in (QEvent.Resize, QEvent.Move) and self.isVisible():
            self._place()
        return False

    def enterEvent(self, event):
        super().enterEvent(event)
        self._stay.stop()

    def leaveEvent(self, event):
        super().leaveEvent(event)
        if self.isVisible() and (self._undo or self._action):
            self._stay.start(SHORT_MS)

    def paintEvent(self, _event):
        p = look.painter(self, smooth=False)
        p.setOpacity(self._way)
        area = look.snap(p, QRectF(AROUND, AROUND, self.width() - 2 * AROUND, HIGH))
        draw_shadow(p, area, HIGH / 2, 0.9)
        p.setPen(QPen(QColor(look.mix(look.TILE, look.SOFT, 0.2)), 1))
        p.setBrush(QColor(look.TILE if look.DARK else look.CARD))
        look.box(p, area.adjusted(0.5, 0.5, -0.5, -0.5), HIGH / 2 - 0.5)
        self._sign(p, area.x() + 14, area.y() + 12)
        look.write(p, look.font(14, bold=True), look.TEXT, area.adjusted(50, 0, 0, 0), Qt.AlignVCenter | Qt.AlignLeft, self._shown)
        p.end()

    def _sign(self, p, x, y):
        """A tick, a minus or an i, on a disc."""
        done = self._kind == "done"
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(look.shade("ANEMO", 0.3 if look.DARK else 0.16) if done else look.mix(look.TILE, look.SOFT, 0.22)))
        p.drawEllipse(QRectF(x, y, 24, 24))
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(("#141416" if look.DARK else "#ffffff") if done else look.TEXT), 2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        if done:
            p.drawPolyline([QPointF(x + 7, y + 12.5), QPointF(x + 10.6, y + 16), QPointF(x + 17, y + 8.5)])
        elif self._kind == "gone":
            p.drawLine(QPointF(x + 7.5, y + 12), QPointF(x + 16.5, y + 12))
        else:
            p.drawPoint(QPointF(x + 12, y + 7.5))
            p.drawLine(QPointF(x + 12, y + 11.5), QPointF(x + 12, y + 16.5))