"""Pieces shared by the database pages (Characters, a character's page, Weapons, Artifacts): the filter
buttons, the level slider, long text with "Read more", and cards in as many columns as fit."""

from PySide6.QtCore import QObject, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPen
from PySide6.QtWidgets import QAbstractButton, QGridLayout, QHBoxLayout, QLabel, QLayout, QSizePolicy, QSlider, QStyle, QWidget

import gamedata
import look
from look import Elided, Panel, label
from widgets import glossary_tooltips, tint


def two_lines(text, metrics, width, lines=2):
    """The text on up to this many lines, broken at words, with "…" when there's more."""
    out, words = [], text.split()
    while words and len(out) < lines:
        line = words.pop(0)
        if len(out) == lines - 1:
            return out + [metrics.elidedText(" ".join([line] + words), Qt.ElideRight, int(width))]
        while words and metrics.horizontalAdvance(f"{line} {words[0]}") <= width:
            line += " " + words.pop(0)
        out.append(metrics.elidedText(line, Qt.ElideRight, int(width)))
    return out


# ---------- filters ----------
_type_symbols = {}  # (weapon type, colour) -> its symbol


class PickButton(look.Lit, QAbstractButton):
    """A filter: a word, an element's symbol or a weapon type's."""

    def __init__(self, text="", element=None, weapon=None, tooltip="", size=34):
        super().__init__()
        self.setCheckable(True)
        self.setText(text)
        self.setToolTip(tooltip or text)
        self.setAccessibleName(text or tooltip)
        self.setCursor(Qt.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self._size = size
        self._pixels, self._pad = (12, 22) if size <= 30 else (13, 30)  # (small ones: long rows of filters)
        self.show_kind(element, weapon)

    def show_kind(self, element=None, weapon=None):
        self.element, self.weapon, self._symbol = element, weapon, None
        if element:
            look.element_symbol(element, 44, self._loaded)
        elif weapon:
            gamedata.load_pixmap(gamedata.weapon_type_icon_url(weapon), self._weapon_loaded)
        self.updateGeometry()
        self.update()

    def _loaded(self, pm):
        self._symbol = pm
        self.update()

    def _weapon_loaded(self, pm):
        if pm is not None:
            for color in (look.SOFT, look.TEXT):
                if (self.weapon, color) not in _type_symbols:
                    _type_symbols[self.weapon, color] = tint(pm, color)
            self._loaded(pm)

    def sizeHint(self):
        if self.element or self.weapon:
            return QSize(self._size, self._size)
        from PySide6.QtGui import QFontMetrics

        width = QFontMetrics(look.font(self._pixels, bold=True)).horizontalAdvance(self.text())
        return QSize(max(self._size, width + self._pad), self._size)

    def paintEvent(self, _event):
        p = look.painter(self)
        on, active = self.isChecked(), self.underMouse() or self.hasFocus()
        words = not (self.element or self.weapon)
        back = look.ACCENT if on and words else look.head(self.element) if self.element and (on or look.DARK) else (
            look.tint(self.element) if self.element else look.TILE)
        area = look.snap(p, self.rect()).adjusted(1, 1, -1, -1)
        p.setPen(QPen(QColor(look.HIGHLIGHT), 2) if (on and not words) or (active and not on) else Qt.NoPen)
        p.setBrush(QColor(back))
        look.box(p, area, 12)
        if words:
            p.setPen(QColor(look.ON_ACCENT if on else look.TEXT if look.DARK else look.HIGHLIGHT))
            p.setFont(look.font(self._pixels, bold=True))
            p.drawText(self.rect(), Qt.AlignCenter, self.text())
        elif self._symbol is not None:
            pm = self._symbol if self.element else _type_symbols[self.weapon, look.TEXT if on or active else look.SOFT]
            s = 20
            look.put(p, QRectF((self.width() - s) / 2, (self.height() - s) / 2, s, s), pm)
        p.end()


class PickGroup(QObject):
    """Filters of which at most one is on (.value; None when there's none). Pressing the one that's on clears it."""

    changed = Signal(object)

    def __init__(self, buttons, parent):
        """buttons: {value: PickButton}."""
        super().__init__(parent)
        self.value = None
        self.buttons = buttons
        for value, button in buttons.items():
            button.clicked.connect(lambda _=False, v=value: self._press(v))

    def _press(self, value):
        self.set_value(None if value == self.value else value)
        self.changed.emit(self.value)

    def set_value(self, value):
        self.value = value
        for key, button in self.buttons.items():
            button.setChecked(key == value)


def gap(width):
    """Some room between two groups of filters."""
    out = QWidget()
    out.setFixedSize(width, 1)
    return out


# ---------- levels ----------
class Slider(QSlider):
    """A slider in the theme's colour with a ring for a handle. The wheel scrolls the page, not the level."""

    def __init__(self, least, most, value, element=None):
        """element: in its colour rather than the theme's."""
        super().__init__(Qt.Horizontal)
        self._element = element
        self.setRange(least, most)
        self.setPageStep(max(1, (most - least) // 9))
        self.setValue(value)
        self.setFixedHeight(24)
        self.setCursor(Qt.PointingHandCursor)

    def wheelEvent(self, event):
        event.ignore()

    def _pick(self, x):
        self.setValue(QStyle.sliderValueFromPosition(self.minimum(), self.maximum(), round(x - 8), self.width() - 16))

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._pick(event.position().x())

    def mouseMoveEvent(self, event):
        if event.buttons() & Qt.LeftButton:
            self._pick(event.position().x())

    def mouseReleaseEvent(self, event):
        event.accept()

    def paintEvent(self, _event):
        p = look.painter(self, smooth=False)
        x = 8 + QStyle.sliderPositionFromValue(self.minimum(), self.maximum(), self.value(), self.width() - 16)
        middle = self.height() / 2
        p.setPen(Qt.NoPen)
        if self._element:
            color, panel = look.colour(self._element) if look.DARK else look.shade(self._element, 0.24), look.panel(self._element)
            p.setBrush(QColor(look.mix(panel, "#ffffff", 0.1) if look.DARK else look.mix(panel, "#1f2a5a", 0.08)))
            look.box(p, QRectF(0, middle - 4, self.width(), 8), 4)
            p.setBrush(QColor(color))
            look.box(p, QRectF(0, middle - 4, x, 8), 4)
            p.setPen(QPen(QColor(look.HIGHLIGHT), 2) if self.hasFocus() else Qt.NoPen)
            p.setBrush(QColor(look.mix(color, "#ffffff", 0.55)))
            p.drawEllipse(QRectF(x - 8, middle - 8, 16, 16))
            p.end()
            return
        p.setBrush(QColor(look.BAR if look.DARK else look.mix(look.TILE, look.SOFT, 0.15)))
        look.box(p, QRectF(0, middle - 3, self.width(), 6), 3)
        p.setBrush(QColor(look.ACCENT))
        look.box(p, QRectF(0, middle - 3, x, 6), 3)
        p.setPen(QPen(QColor(look.HIGHLIGHT), 3))
        p.setBrush(QColor(look.TILE if self.hasFocus() else look.CARD))
        p.drawEllipse(QRectF(x - 6.5, middle - 6.5, 13, 13))
        p.end()


class LevelRow(QWidget):
    """A title, the level it's at, and the slider that changes it."""

    def __init__(self, title, least, most, value, shown, changed, style="LkTitle", pill="LkPill", element=None):
        """shown(level): what the pill says; changed(level): called now and whenever it changes."""
        super().__init__()
        self._shown, self._changed = shown, changed
        v = look.vbox(self, 0, 6)
        head = QHBoxLayout()
        head.addWidget(Elided(title, style), 1)
        self.pill = label("", pill)
        head.addWidget(self.pill)
        v.addLayout(head)
        self.slider = Slider(least, most, value, element)
        self.slider.setAccessibleName(title)
        self.slider.valueChanged.connect(self._show)
        v.addWidget(self.slider)
        self._show(value)

    def _show(self, value):
        self.pill.setText(self._shown(value))
        self._changed(value)


class Fact(Panel):
    """A small box with a name and its value."""

    def __init__(self, key, value, color, style="LkFigure"):
        super().__init__(color, 12)
        v = look.vbox(self, (14, 9, 10, 10), 1)
        v.addWidget(Elided(key))
        self.value = Elided(value, style)
        v.addWidget(self.value)


# ---------- text ----------
def prose(rich):
    """A paragraph of the game's text: its colours, and terms explained on hover."""
    out = QLabel()
    out.setObjectName("LkProse")
    out.setTextFormat(Qt.RichText)
    out.setWordWrap(True)
    out.setAlignment(Qt.AlignLeft | Qt.AlignTop)
    out.setText(rich)
    glossary_tooltips(out)
    return out


def link(text, action):
    return look.push_button(text, "LkCrumb", action)


class LongText(QWidget):
    """The start of a long text, with "Read more" for the rest."""

    def __init__(self, rich, lines):
        super().__init__()
        self._lines, self._opened = lines, False
        v = look.vbox(self, 0, 6)
        self.text = prose(rich)
        v.addWidget(self.text)
        self.more = link("Read more", self._toggle)
        self.more.hide()
        v.addWidget(self.more, 0, Qt.AlignLeft)

    def _short(self):
        self.text.ensurePolished()
        return self.text.fontMetrics().lineSpacing() * self._lines + 2

    def _toggle(self):
        self._opened = not self._opened
        self.more.setText("Show less" if self._opened else "Read more")
        self._fit()

    def _fit(self):
        short, full = self._short(), self.text.heightForWidth(max(60, self.width()))
        long = full > short * 1.25  # (one more line isn't worth hiding)
        self.text.setMaximumHeight(short if long and not self._opened else 16777215)
        self.more.setVisible(long)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if event.size().width() != event.oldSize().width():
            QTimer.singleShot(0, self, self._fit)


class Columns(QWidget):
    """Cards side by side, in as many columns as there's room for (the ones in a row are equally tall)."""

    def __init__(self, items, least, most, spacing=14):
        """least: a column's least width; most: columns at most."""
        super().__init__()
        self.items, self._least, self._most = list(items), least, most
        self.columns = 0
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(spacing)
        self.grid.setSizeConstraint(QLayout.SetNoConstraint)  # (our own least width, not the current columns')
        self._arrange(min(most, max(1, len(self.items))))

    def minimumSizeHint(self):
        return QSize(min(self._least, 200), super().minimumSizeHint().height())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        space = self.grid.spacing()
        columns = max(1, min(self._most, (event.size().width() + space) // (self._least + space)))
        self._arrange(2 if columns == 3 and len(self.items) == 4 else columns)  # (never one left on its own line)

    def _arrange(self, columns):
        if columns == self.columns:
            return
        self.columns = columns
        for item in self.items:
            self.grid.removeWidget(item)
        for c in range(self._most):
            self.grid.setColumnStretch(c, 1 if c < columns else 0)
        for n, item in enumerate(self.items):
            self.grid.addWidget(item, n // columns, n % columns)
        self.updateGeometry()


class Card(Panel):
    """A card on a character's page."""

    def __init__(self, title=None, spacing=10):
        super().__init__(look.CARD, 12)
        self.body = look.vbox(self, (18, 14, 18, 16), spacing)
        if title:
            self.body.addWidget(label(title, "LkCardTitle"))
