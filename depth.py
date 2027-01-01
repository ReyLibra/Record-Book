"""Depth for a character's page: raised cards with a soft shadow, boxes pressed into them, symbols on small keys, and
the character standing in front of their namecard.

A card can't draw outside itself, so its shadow is drawn by the Ground it lies on.
"""

import math
import weakref

import shiboken6
from PySide6.QtCore import QEasingCurve, QEvent, QPoint, QPointF, QRectF, QSize, QSizeF, Qt, QTimer, QVariantAnimation
from PySide6.QtGui import (QBrush, QColor, QFontMetrics, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QPolygonF,
                           QRadialGradient)
from PySide6.QtWidgets import QAbstractButton, QApplication, QFrame, QLabel, QPushButton, QSizePolicy, QWidget

import faces
import gamedata
import look
from database_parts import Card, Columns, link, prose, two_lines
from look import Panel, painter, rounded

STRENGTH = 0.28  # of the depth under the banner (the banner's own is full)
SHADE = "#000000" if look.DARK else "#1f2a5a"
INK = "#151517"  # on an element's full colour
GOLD = "#f0b94a" if look.DARK else "#c98a14"
SPREAD, DROP = 22, 8  # how far a shadow reaches around its card, and down
NAMECARD = gamedata.ASSETS + "namecard/UI_NameCardPic_{}_P.png"
NAMECARD_AHEAD = "https://api.lunaris.moe/data/assets/namecardpic/UI_NameCardPic_{}_P.webp"  # of a character who isn't out yet
NAMECARD_NAMES = {"Momoka": "Kirara", "Yae": "Yae1", "PlayerBoy": "0", "PlayerGirl": "0"}  # whose card isn't called what their
# portrait is (the Traveler has none of their own: the one every player starts with)


def clear(color, alpha):
    """The colour at this opacity (0-255)."""
    out = QColor(color)
    out.setAlpha(max(0, min(255, round(alpha))))
    return out


def gradient(start, end, stops):
    out = QLinearGradient(QPointF(*start), QPointF(*end))
    for at, color in stops:
        out.setColorAt(at, QColor(color))
    return out


def whole(y, ratio):
    """A height on the nearest whole pixel of the screen. An edge between two (at 125%, say) is drawn half see-through, and
    shows as a line where art crosses it."""
    return round(y * ratio) / ratio


def blurred(image, amount):
    """Softened by shrinking and enlarging it twice."""
    w, h = image.width(), image.height()
    for k in (amount, amount * 0.6):
        image = image.scaled(max(2, round(w / k)), max(2, round(h / k)), Qt.IgnoreAspectRatio,
                             Qt.SmoothTransformation).scaled(w, h, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    return image


def _blank(w, h):
    out = QImage(max(1, round(w)), max(1, round(h)), QImage.Format_ARGB32_Premultiplied)
    out.fill(Qt.transparent)
    return out


def namecard_url(info):
    """The character's namecard (one that isn't there just doesn't load)."""
    name = (info.icon or "").rsplit("/", 1)[-1].rsplit(".", 1)[0].replace("UI_AvatarIcon_", "")
    return (NAMECARD_AHEAD if "lunaris.moe" in (info.icon or "") else NAMECARD).format(NAMECARD_NAMES.get(name, name))


# ---------- shadows ----------
_shadows = {}  # (corner radius, strength) -> a small card's shadow, stretched to fit any card


def draw_shadow(p, area, radius, strength):
    """The shadow of a card at `area`, on what's behind it."""
    edge = SPREAD + radius + 4  # what isn't stretched
    key = (radius, strength)
    if key not in _shadows:
        side = 2 * edge + 8
        image = _blank(side, side)
        q = painter(image)
        q.fillPath(rounded(QRectF(SPREAD, SPREAD, side - 2 * SPREAD, side - 2 * SPREAD), *(radius,) * 4),
                   clear(SHADE, (120 if look.DARK else 46) * strength))
        q.end()
        _shadows[key] = QPixmap.fromImage(blurred(image, 10))
    pm = _shadows[key]
    side = pm.width()
    out = area.adjusted(-SPREAD, -SPREAD + DROP, SPREAD, SPREAD + DROP)
    cut = min(edge, out.width() / 2, out.height() / 2)
    xs = (out.left(), out.left() + cut, out.right() - cut, out.right())
    ys = (out.top(), out.top() + cut, out.bottom() - cut, out.bottom())
    s = (0, edge, side - edge, side)
    for i in range(3):
        for j in range(3):
            if i == j == 1:  # (the card covers it, and it's most of the work)
                continue
            target = QRectF(QPointF(xs[i], ys[j]), QPointF(xs[i + 1], ys[j + 1]))
            if target.width() > 0 and target.height() > 0:
                p.drawPixmap(target, pm, QRectF(QPointF(s[i], s[j]), QPointF(s[i + 1], s[j + 1])))


class Ground:
    """Mixed into what raised cards lie on: call draw_shadows() while painting it."""

    def lay(self, card):
        """A card on it moved, grew, showed or hid."""
        if not hasattr(self, "_cards"):
            self._cards = weakref.WeakSet()
        self._cards.add(card)
        self.update()

    def draw_shadows(self, p, part=None):
        """part: the only part being painted."""
        for card in list(getattr(self, "_cards", ())):
            if not shiboken6.isValid(card) or not card.isVisibleTo(self) or card.ground() is not self:
                continue
            area = card.shadow_area().translated(QPointF(card.mapTo(self, QPoint(0, 0))))
            if part is None or area.adjusted(-SPREAD, -SPREAD, SPREAD, SPREAD + DROP).intersects(QRectF(part)):
                draw_shadow(p, area, card.shadow_radius, card.shadow_strength)


class Raised:
    """Mixed into a widget that lies raised on a Ground, which draws its shadow (again whenever it moves, grows, shows
    or hides)."""

    SOLID = True  # (the page's background doesn't show through its area)
    shadow_radius, shadow_strength = 12, STRENGTH

    def shadow_area(self):
        return QRectF(self.rect())

    def ground(self):
        up = self.parentWidget()
        while up is not None and not isinstance(up, Ground):
            up = up.parentWidget()
        return up

    def event(self, event):
        if event.type() in (QEvent.Move, QEvent.Resize, QEvent.Show, QEvent.Hide):
            ground = self.ground()
            if ground is not None:
                ground.lay(self)
        return super().event(event)


class PageGround(Ground, QWidget):
    """The page itself, under the banner."""

    def paintEvent(self, event):
        p = painter(self)
        self.draw_shadows(p, event.rect())
        p.end()


def settle(inside):
    """Finish laying out the page that `inside` is on now, before it's drawn: the texts' heights follow from their
    widths and the cards' from the texts', which otherwise takes a few passes, each of them seen."""
    page = inside
    while page is not None and not isinstance(page, PageGround):
        page = page.parentWidget()
    if page is None:
        return
    def shape():
        return [w.size() for w in page.findChildren(QWidget) if w.layout() is not None and w.isVisibleTo(page)]

    page.setUpdatesEnabled(False)
    try:
        before = shape()
        for _ in range(2):
            for cards in page.findChildren(SkillCards):
                if cards.isVisibleTo(page):
                    cards.line_up()
            for widget in reversed(page.findChildren(QWidget)):  # (the innermost first: each asks its contents again)
                if widget.layout() is not None and widget.isVisibleTo(page):
                    widget.layout().invalidate()
                    widget.updateGeometry()
            page.layout().invalidate()
            QApplication.postEvent(page, QEvent(QEvent.Type.LayoutRequest))
            QApplication.sendPostedEvents(None, QEvent.Type.LayoutRequest)
            after = shape()
            if after == before:  # (nothing moved: another pass wouldn't either)
                break
            before = after
    finally:
        page.setUpdatesEnabled(True)


# ---------- cards ----------
def draw_raised(p, area, radius, strength=STRENGTH):
    """A card's face, with a lit edge. In the dark look that edge is what tells it from what it lies on, all the way round."""
    area = look.snap(p, area)
    k = strength
    r = (radius,) * 4
    top, bottom = area.top(), area.bottom()
    face = (look.mix(look.CARD, "#ffffff", 0.02 * k), look.CARD) if look.DARK else ("#ffffff", look.mix("#ffffff", "#f6f9fd", k))
    path = rounded(area, *r)
    p.fillPath(path, gradient((0, top), (0, bottom), ((0, face[0]), (1, face[1]))))
    lit = gradient((0, top), (0, bottom), (
        (0, clear("#ffffff", (192 if look.DARK else 255) * k)), (0.35, clear("#ffffff", (156 if look.DARK else 150) * k)),
        (1, clear("#ffffff", 90 * k) if look.DARK else clear(SHADE, 12 * k))))
    look.edge(p, area, radius, lit)


def draw_pressed(p, area, radius, color, strength=STRENGTH):
    """A box pressed into a card: shaded under its top edge, lit along the bottom one."""
    area = look.snap(p, area)
    k = strength
    top, bottom = area.top(), area.bottom()
    path = rounded(area, *(radius,) * 4)
    if look.DARK:
        face = look.mix(color, "#000000", 0.42 * k), look.mix(color, "#000000", 0.14 * k)
    else:
        face = look.mix(color, "#1f2a5a", 0.12 * k), look.mix(color, "#ffffff", 0.25 * k)
    p.fillPath(path, gradient((0, top), (0, bottom), ((0, face[0]), (1, face[1]))))
    p.save()
    p.setClipPath(path)
    p.fillRect(QRectF(area.left(), top, area.width(), 8), gradient((0, top), (0, top + 8), (
        (0, clear(SHADE, (120 if look.DARK else 42) * k)), (1, clear(SHADE, 0)))))
    p.restore()
    edge = gradient((0, top), (0, bottom), ((0, clear(SHADE, 60 * k)), (0.6, clear("#ffffff", 0)),
                                            (1, clear("#ffffff", (46 if look.DARK else 220) * k))))
    look.edge(p, area, radius, edge)


def draw_lit(p, area, radius, color, strength=STRENGTH):
    """A box in a full colour, raised."""
    area = look.snap(p, area)
    k = strength
    top, bottom = area.top(), area.bottom()
    p.fillPath(rounded(area, *(radius,) * 4), gradient((0, top), (0, bottom), (
        (0, look.mix(color, "#ffffff", 0.22 * k)), (0.5, color), (1, look.mix(color, "#000000", 0.16 * k)))))
    edge = gradient((0, top), (0, bottom), ((0, clear("#ffffff", 150 * k)), (1, clear("#ffffff", 20 * k))))
    look.edge(p, area, radius, edge)


class _RaisedCard(Raised):
    """Raised, and nothing drawn on it: it's for what is laid out in it."""

    def paintEvent(self, _event):
        p = painter(self)
        draw_raised(p, look.snap(p, self.rect()), 12)
        p.end()


class DeepCard(_RaisedCard, Card):
    """A raised card."""


class DeepFrame(_RaisedCard, QFrame):
    """A raised card for whatever is laid out in it."""


class DeepButton(Raised, QPushButton):
    """A raised card to press, with whatever is laid out in it."""

    def paintEvent(self, _event):
        p = painter(self)
        draw_raised(p, look.snap(p, self.rect()), 12)
        if self.underMouse() or self.hasFocus():
            look.ring(p, look.snap(p, self.rect()), 11.5)
        p.end()


class PressedButton(QPushButton):
    """A button pressed into the element's colour it's on."""

    def __init__(self, text, element, parent=None):
        super().__init__(text, parent)
        self._element = element
        self.setAttribute(Qt.WA_Hover)

    def paintEvent(self, _event):
        p = painter(self)
        area, active = look.snap(p, self.rect()), self.underMouse() or self.hasFocus()
        draw_pressed(p, area, 9, look.panel(self._element))
        if active:
            look.ring(p, area, 8.5)
        look.write(p, look.font(19, bold=True), look.HIGHLIGHT, self.rect(), Qt.AlignCenter, self.text())
        p.end()


def draw_meter(p, area, share, color, track):
    """A bar in a track pressed into the card."""
    r = area.height() / 2
    draw_pressed(p, area, r, track)
    if share > 0:
        draw_lit(p, QRectF(area.x(), area.y(), max(area.height(), area.width() * min(1, share)), area.height()), r, color)


class Meter(QWidget):
    """How far along something is."""

    def __init__(self, share, color):
        super().__init__()
        self.setFixedHeight(7)
        self._share, self._color = share, color

    def set_share(self, share):
        if share != self._share:
            self._share = share
            self.update()

    def paintEvent(self, _event):
        p = painter(self)
        draw_meter(p, look.snap(p, self.rect()), self._share, self._color, look.LINE)
        p.end()


class Shaded:
    """Mixed into a label whose words stand out a little from the picture behind them."""

    def paintEvent(self, event):
        if look.DARK and self.text():
            p = QPainter(self)
            look.write(p, self.font(), clear("#000000", 150),
                       self.contentsRect().adjusted(0, 2, 0, 2), int(self.alignment()), self.text())
            p.end()
        super().paintEvent(event)


class ShadedLabel(Shaded, QLabel):
    pass


class ShadedElided(Shaded, look.Elided):
    pass


class PressedPanel(Panel):
    """A box pressed into a card, for whatever is laid out in it."""

    def __init__(self, element, radius=12):
        super().__init__(look.panel(element), radius)
        self._radius = radius

    def paintEvent(self, _event):
        p = painter(self)
        draw_pressed(p, look.snap(p, self.rect()), self._radius, self.color)
        p.end()


class DeepFolder(Ground, Panel):
    """The folder behind the tabs' cards; with a character, their namecard shows faintly in it, far out of focus."""

    def __init__(self, color):
        super().__init__(color)
        self._url = self._element = self._far = None

    def set_character(self, info):
        url = namecard_url(info)
        if url == self._url:
            return
        self._url, self._element, self._far = url, info.element, None

        def loaded(pm):
            if url != self._url or pm is None:
                return
            grey = blurred(pm.toImage().scaled(140, 67, Qt.IgnoreAspectRatio, Qt.SmoothTransformation), 9).convertToFormat(
                QImage.Format_Grayscale8).convertToFormat(QImage.Format_ARGB32_Premultiplied)
            q = QPainter(grey)
            q.setCompositionMode(QPainter.CompositionMode_Multiply)
            q.fillRect(grey.rect(), QColor(look.mix(look.colour(info.element), "#ffffff", 0 if look.DARK else 0.35)))
            q.end()
            self._far = QPixmap.fromImage(grey)
            self.update()

        gamedata.load_pixmap(url, loaded)

    def paintEvent(self, event):
        super().paintEvent(event)
        p = painter(self)
        area, k = look.snap(p, self.rect()), STRENGTH
        p.setClipPath(rounded(area, *self._corners))
        if self._far is not None:
            pm = self._far
            wide, tall = pm.width(), pm.height()
            scale = max(area.width() / wide, area.height() / tall)
            w, h = area.width() / scale, area.height() / scale
            p.setOpacity(0.75 * k)
            p.drawPixmap(area, pm, QRectF((wide - w) / 2, (tall - h) * 0.4, w, h))
            p.setOpacity(1)
            p.fillRect(area, clear(look.shade(self._element, 0.02), 120 * k) if look.DARK else clear(self.color, 150))
        # plain at the top, where its tab joins it
        p.fillRect(QRectF(0, 0, area.width(), 75), gradient((0, 0), (0, 75), (
            (0, clear(self.color, 255)), (0.2, clear(self.color, 235)), (1, clear(self.color, 0)))))
        if look.DARK:
            p.fillRect(area, gradient((0, area.height() / 2), (0, area.height()), ((0, clear(SHADE, 0)), (1, clear(SHADE, 110 * k)))))
        self.draw_shadows(p, event.rect())
        p.end()


# ---------- symbols ----------
_keys = {}  # (url, element, pixels, round) -> the symbol on its key


def key_pixmap(pm, url, element, pixels, circle, share=0.76):
    """A talent's or constellation's symbol (white) on a small raised key in the element's colour. share: how much of the
    key it takes up."""
    at = (url, element, pixels, circle)
    if at in _keys:
        return _keys[at]
    image = _blank(pixels, pixels)
    q = painter(image)
    k, w = STRENGTH, pixels
    r = w * (0.5 if circle else 0.22)
    base = look.shade(element, 0.15 if look.DARK else 0.26)
    lip = w * (0.01 + 0.06 * k)
    q.setPen(Qt.NoPen)
    q.setBrush(QColor(look.shade(element, 0.03 if look.DARK else 0.1)))
    look.box(q, QRectF(1, lip, w - 2, w - lip - 1), r)
    q.setBrush(gradient((0, 0), (0, w), ((0, look.mix(base, "#ffffff", 0.3 * k)), (0.45, base),
                                         (1, look.shade(element, 0.07 if look.DARK else 0.15)))))
    face = QRectF(1, 1, w - 2, w - 2 - lip)
    look.box(q, face, r)
    q.setPen(QPen(clear("#ffffff", 110 * k), max(1, w / 46)))
    q.setBrush(Qt.NoBrush)
    look.box(q, face.adjusted(0.5, 0.5, -0.5, -0.5), r)
    if pm is not None:
        symbol = pm.toImage().scaled(round(w * share), round(w * share), Qt.KeepAspectRatio, Qt.SmoothTransformation)
        under = symbol.convertToFormat(QImage.Format_ARGB32_Premultiplied)
        s = QPainter(under)
        s.setCompositionMode(QPainter.CompositionMode_SourceIn)
        s.fillRect(under.rect(), clear("#000000", 120))
        s.end()
        x, y = (w - symbol.width()) / 2, (w - lip - symbol.height()) / 2
        q.drawImage(QPointF(x, y + w / 40), under)
        q.drawImage(QPointF(x, y), symbol)
    q.end()
    out = QPixmap.fromImage(image)
    if pm is not None:
        if len(_keys) > 200:
            _keys.clear()
        _keys[at] = out
    return out


class KeyPicture(QWidget):
    """A symbol (its address, or an element for that one's) on its key; unlit: a constellation that isn't unlocked."""

    def __init__(self, icon, element, size, circle=False, unlit=False):
        super().__init__()
        self.setFixedSize(size, size)
        self._icon, self._element, self._circle, self._unlit, self._pm = icon, element, circle, unlit, None
        if icon in look.ELEMENTS:
            look.element_symbol(icon, 128, self._loaded, "#ffffff")
        else:
            gamedata.load_pixmap(icon, self._loaded)

    def _loaded(self, pm):
        self._pm = pm
        self.update()

    def paintEvent(self, _event):
        p = painter(self)
        ratio, size = self.devicePixelRatioF(), self.width()
        if not self._unlit:
            pm = key_pixmap(self._pm, self._icon, self._element, round(size * ratio), self._circle)
            look.put(p, look.snap(p, self.rect()), pm)
            p.end()
            return
        p.setPen(QPen(clear("#8a90a8", 120), 1))
        p.setBrush(QColor(look.mix(look.panel(self._element), look.LOW if look.DARK else "#ffffff", 0.45)))
        p.drawEllipse(QRectF(1, 1, size - 2, size - 2))
        if self._pm is not None:
            symbol = self._pm.toImage().scaled(round(size * 0.74 * ratio), round(size * 0.74 * ratio), Qt.KeepAspectRatio,
                                               Qt.SmoothTransformation).convertToFormat(QImage.Format_ARGB32_Premultiplied)
            if not look.DARK:  # (it's white)
                q = QPainter(symbol)
                q.setCompositionMode(QPainter.CompositionMode_SourceIn)
                q.fillRect(symbol.rect(), QColor(look.SOFT))
                q.end()
            w, h = symbol.width() / ratio, symbol.height() / ratio
            p.setOpacity(0.38 if look.DARK else 0.6)
            p.drawImage(QRectF((size - w) / 2, (size - h) / 2, w, h), symbol)
        p.end()


class Chain(QWidget):
    """The six constellations in a row, joined as far as they're unlocked. have: None when that isn't known."""

    SIZE = 34

    def __init__(self, constellations, element, have):
        """constellations: [(name, icon)]"""
        super().__init__()
        self._element, self._have = element, have
        self.setFixedHeight(self.SIZE)
        self.setMinimumWidth(len(constellations) * (self.SIZE + 6))
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        row = look.hbox(self, 0)
        self.keys = []
        for n, (name, icon) in enumerate(constellations, 1):
            key = KeyPicture(icon, element, self.SIZE, circle=True, unlit=have is not None and n > have)
            key.setToolTip(f"C{n}: {name}")
            if n > 1:
                row.addStretch(1)
            row.addWidget(key)
            self.keys.append(key)

    def paintEvent(self, _event):
        p = painter(self)
        for n, (a, b) in enumerate(zip(self.keys, self.keys[1:]), 2):
            on = self._have is not None and n <= self._have
            color = ((look.colour(self._element) if look.DARK else look.shade(self._element, 0.3)) if on
                     else look.mix(look.panel(self._element), "#8a90a8", 0.35))
            x = a.geometry().right() + 1
            p.fillRect(look.snap(p, QRectF(x, self.SIZE / 2 - 1.5, b.x() - x, 2.5)), QColor(color))
        p.end()


class Multiplier(QWidget):
    """A multiplier's name and its value at the level that's picked: beside each other, or the value under the name when
    one of the levels has no room beside it (so nothing jumps as the slider moves)."""

    GAP = 12

    def __init__(self, name, values):
        """values: at each level."""
        super().__init__()
        self._values = values
        self.name, self.value = QLabel(name, self), look.label("", "LkStrong")
        self.name.setObjectName("LkBody")
        self.name.setWordWrap(True)
        self.value.setParent(self)
        self.value.setWordWrap(True)
        self.value.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.first = False  # (the others have a line over them)
        self.setMaximumHeight(64)  # (in a much taller card they stay together)
        policy = QSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)
        self._need, self._high = None, {}  # what it takes to be on one line; width -> its height there

    def event(self, event):
        if event.type() in (QEvent.FontChange, QEvent.StyleChange, QEvent.ParentChange):
            self._need, self._high = None, {}
        return super().event(event)

    def paintEvent(self, _event):
        if not self.first:  # (a line leads from the name to its value)
            p = QPainter(self)
            p.fillRect(look.hairline(p, 0, self.width()), clear("#ffffff" if look.DARK else "#1f2a5a", 24))
            p.end()

    def show_level(self, level):
        """level: 1 and up"""
        self.value.setText(self._values[level - 1])

    def _fits(self, width):
        if self._need is None:  # (a page asks for this thousands of times while it's laid out)
            self.name.ensurePolished()
            self.value.ensurePolished()
            values = self.value.fontMetrics()
            self._widest = max(map(values.horizontalAdvance, dict.fromkeys(self._values)))
            self._need = self.name.fontMetrics().horizontalAdvance(self.name.text()) + self.GAP + self._widest + 4
        return self._need <= width

    def two_lines(self):
        return not self._fits(self.width())

    def _heights(self, width):
        """(the name's, the value's when it's under the name)"""
        lead = self.value.fontMetrics().lineSpacing()
        return self.name.heightForWidth(width), lead * (1 if self._widest + 4 <= width else 2) + 1

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        fits = self._fits(width)
        if width not in self._high:
            self._high[width] = (max(self.name.fontMetrics().height(), self.value.fontMetrics().height()) if fits
                                 else sum(self._heights(width))) + 7
        return self._high[width]

    def sizeHint(self):
        return QSize(200, self.heightForWidth(self.width()))

    def minimumSizeHint(self):
        return QSize(60, self.heightForWidth(self.width()))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        w, h = self.width(), self.height()
        if self._fits(w):
            self.name.setGeometry(0, 0, w, h)
            self.value.setGeometry(0, 0, w, h)
        else:
            above, under = self._heights(w)
            top = (h - above - under) // 2
            self.name.setGeometry(0, top, w, above)
            self.value.setGeometry(0, top + above, w, under)
        self.value.raise_()
        if event.size().width() != event.oldSize().width():
            self.updateGeometry()


# ---------- long text ----------
class CutLine(QWidget):
    """The line where a text is cut off."""

    def __init__(self):
        super().__init__()
        self.setFixedHeight(2)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(look.mix(look.LINE, look.SOFT, 0.4)))
        p.end()


class CutText(QWidget):
    """The start of a long text, with a line where it's cut off and "Read more" under it. SkillCards gives the ones
    beside each other their room, so those lines are level."""

    def __init__(self, rich):
        super().__init__()
        self._room, self._level, self._opened = 120, True, False
        v = look.vbox(self, 0, 0)
        self.window_ = QWidget()  # what the text shows in
        w = look.vbox(self.window_, 0)
        self.text = prose(rich)
        w.addWidget(self.text)
        w.addStretch()
        v.addWidget(self.window_)
        v.addSpacing(6)
        self.line = CutLine()
        v.addWidget(self.line)
        v.addSpacing(4)
        self.more = link("Read more", self._toggle)
        v.addWidget(self.more, 0, Qt.AlignLeft)

    def line_height(self):
        self.text.ensurePolished()
        return self.text.fontMetrics().lineSpacing()

    def full_height(self):
        return self.text.heightForWidth(max(60, self.width()))

    def set_room(self, room, level):
        """level: one beside it is cut off, so a short text leaves the place of its line and link empty."""
        if (room, level) != (self._room, self._level):
            self._room, self._level = room, level
            for widget in (self.line, self.more):
                policy = widget.sizePolicy()
                policy.setRetainSizeWhenHidden(level)
                widget.setSizePolicy(policy)
            self._fit()

    def _toggle(self):
        self._opened = not self._opened
        self.more.setText("Show less" if self._opened else "Read more")
        self._fit()
        settle(self)

    def refit(self):
        """Its text is another one now."""
        self._fit()

    def open_up(self):
        """Show all of it."""
        self._opened = True
        self.more.setText("Show less")
        self._fit()

    def _fit(self):
        full = self.full_height()
        long = full > self._room + 2
        line = self.line_height()
        self.text.setMaximumHeight(16777215 if self._opened or not long else self._room // line * line + 1)
        self.window_.setFixedHeight(max(full, self._room) if self._opened else self._room)
        self.line.setVisible(long)
        self.more.setVisible(long)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if event.size().width() != event.oldSize().width():
            self._fit()


class OwnHeights(QWidget):
    """Cards in as many columns as there's room for, each as tall as its text."""

    def __init__(self, items, least, most, spacing=14, shortest=False):
        """shortest: the next one goes under the shortest column (rather than in order, across)."""
        super().__init__()
        self._shortest = shortest
        self.items, self._least, self._most, self.columns = items, least, most, 0
        self.row = look.hbox(self, 0, spacing)
        self._arrange(min(most, len(items)))

    def minimumSizeHint(self):
        return QSize(200, super().minimumSizeHint().height())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        space = self.row.spacing()
        self._arrange(max(1, min(self._most, len(self.items), (event.size().width() + space) // (self._least + space))))

    def _arrange(self, columns):
        if columns == self.columns:
            return
        self.columns = columns
        while self.row.count():
            old = self.row.takeAt(0).layout()
            while old.count():
                old.takeAt(0)
            old.deleteLater()
        places = [self.items[c::columns] for c in range(columns)]
        if self._shortest:
            places, highs = [[] for _ in range(columns)], [0] * columns
            wide = (self.width() - (columns - 1) * self.row.spacing()) // columns
            for item in self.items:
                c = highs.index(min(highs))
                places[c].append(item)
                highs[c] += max(item.heightForWidth(wide), 60)
        for items in places:
            column = look.vbox(spacing=self.row.spacing())
            for item in items:
                item.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
                column.addWidget(item)
            column.addStretch(1)
            self.row.addLayout(column, 1)
        self.updateGeometry()


class SkillCards(Columns):
    """Cards with a CutText each (as .cut), as tall as the tallest in their row: the others show more of what's under the text
    (few() and fill_up())."""

    def __init__(self, cards, lines):
        """lines: how many of the text show at most."""
        self._lines = lines
        self._busy, self._lined = False, None  # (how they were when they were last lined up)
        super().__init__(cards, 290, 3)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if event.size().width() != event.oldSize().width():  # (lining them up changes the height)
            self.line_up()
            QTimer.singleShot(0, self, self.line_up)

    def showEvent(self, event):
        super().showEvent(event)
        QTimer.singleShot(0, self, self.line_up)

    def line_up(self):
        if self._busy:  # (it's what resized them)
            return
        self._busy = True
        try:
            if self._lined is None or self._lined != self._state():
                self._line_up()
                self._lined = self._state()
        finally:
            self._busy = False

    def _state(self):
        """What the lines depend on, and what came of them: the same as before, there's nothing to do."""
        self.grid.activate()
        return self.columns, [(card.width(), card.height(), card.cut.full_height(), card.cut._opened, card.cut._room, card.opened,
                               [line.isHidden() for line in card.extra]) for card in self.items]

    def _line_up(self):
        self.grid.activate()
        rows = {}
        for n, card in enumerate(self.items):
            card.layout().activate()
            rows.setdefault(n // self.columns, []).append(card)
        for cards in rows.values():
            for card in cards:  # (a short text leaves its room to the multipliers)
                card.few()
                card.cut.set_room(min(card.cut.full_height(), self._lines * card.cut.line_height()), False)
            self.grid.activate()
            for card in cards:
                card.layout().activate()
                card.fill_up()


class KitKey(look.Lit, QAbstractButton):
    """A talent (what it is under its symbol) or a constellation, to open; its name shows on hover."""

    TALENT, CONSTELLATION, EDGE = 62, 52, 2  # EDGE: room for the ring around it

    def __init__(self, icon, element, kicker, name, constellation=False, owned=None):
        """owned: for a constellation, whether they have it (None: not known)."""
        super().__init__()
        self._kicker, self._con = kicker, constellation
        self._size = self.most = self.CONSTELLATION if constellation else self.TALENT
        self.setCursor(Qt.PointingHandCursor)
        self.setAccessibleName(f"{kicker}: {name}")
        self.setToolTip(f"{kicker}: {name}" + (" (unlocked)" if owned else ""))
        self.setFixedSize(self._size + 2 * self.EDGE, self._size + 2 * self.EDGE + (0 if constellation else 19))
        self.key = KeyPicture(icon, element, self._size, circle=constellation, unlit=owned is False)
        self.key.setParent(self)
        self.key.setAttribute(Qt.WA_TransparentForMouseEvents)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.key.move((self.width() - self._size) // 2, self.EDGE)

    def set_size(self, size):
        """Its symbol's size, up to its largest."""
        size = min(size, self.most)
        if size == self._size:
            return
        self._size = size
        self.setFixedSize(size + 2 * self.EDGE, size + 2 * self.EDGE + (0 if self._con else 19))
        self.key.setFixedSize(size, size)
        self.key.move((self.width() - size) // 2, self.EDGE)
        self.key.update()

    def paintEvent(self, _event):
        p = painter(self)
        active = self.underMouse() or self.hasFocus()
        if active:
            ring = QRectF(self.key.geometry()).adjusted(-1, -1, 1, 1)
            r = ring.width() * (0.5 if self._con else 0.24)
            look.ring(p, ring, r, 2, 0)
        if not self._con:
            look.write(p, look.font(13), look.HIGHLIGHT if active else look.SOFT,
                       QRectF(-6, self._size + 2 * self.EDGE + 1, self.width() + 12, 18), Qt.AlignCenter, self._kicker)
        p.end()


class RunBars(QWidget):
    """The latest runs' DPS, oldest to newest; the best stands out."""

    MOST, WIDE = 6, 16

    def __init__(self, values, element):
        super().__init__()
        self._values, self._element = values[-self.MOST:], element
        self._best = max(values) if values else 1
        self.setFixedHeight(66)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.setToolTip("Oldest to newest: " + ", ".join(f"{v:,.0f}" for v in self._values))

    def paintEvent(self, _event):
        p = painter(self)
        full = look.colour(self._element) if look.DARK else look.shade(self._element, 0.17)
        rest = (look.mix(look.panel(self._element), full, 0.35) if look.DARK
                else look.mix(look.panel(self._element), look.shade(self._element, 0.3), 0.5))
        count, gap = max(1, len(self._values)), 12 if len(self._values) < 6 else 6
        wide = min(72, (self.width() - gap * (count - 1)) / count)  # (they share the width; a few aren't blocks)
        step = wide + gap
        for n, value in enumerate(self._values):
            tall = max(5, self.height() * value / (self._best or 1))
            draw_lit(p, QRectF(n * step, self.height() - tall, wide, tall), 5, full if value == self._best else rest)
        p.end()


# ---------- the banner's pieces ----------
def _star(x, y, size):
    """A five-pointed star with slightly soft points."""
    middle, points = size / 2, []
    for n in range(10):
        r = middle * (0.96 if n % 2 == 0 else 0.46)
        points.append(QPointF(x + middle + r * math.sin(n * math.pi / 5), y + middle * 1.05 - r * math.cos(n * math.pi / 5)))
    path = QPainterPath()
    path.addPolygon(QPolygonF(points))
    path.closeSubpath()
    return path


class Stars(QWidget):
    """A character's stars."""

    def __init__(self, size=16):
        super().__init__()
        self._size, self._count = size, 0
        self.setFixedHeight(size + 2)

    def set_count(self, count):
        self._count = count
        self.setFixedWidth(count * (self._size + 4))
        self.setAccessibleName(f"{count} stars")
        self.setToolTip(f"{count}-star")
        self.update()

    def paintEvent(self, _event):
        p = painter(self)
        for n in range(self._count):
            p.fillPath(_star(n * (self._size + 4), 1, self._size), QColor(GOLD))
        p.end()


class BigName(QWidget):
    """The character's name, as large as fits, standing out a little from the banner."""

    def __init__(self, most, least=20):
        super().__init__()
        self._most, self._least, self._text, self._element = most, least, "", "PYRO"
        self.setFixedHeight(round(most * 1.3))
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def set_full(self, text, element):
        self._text, self._element = text, element
        self.setAccessibleName(text)
        self.updateGeometry()
        self.update()

    def text(self):
        return self._text

    def _font(self, pixels):
        out = look.font(pixels, bold=True)
        out.setBold(True)
        return out

    def sizeHint(self):
        return QSize(QFontMetrics(self._font(self._most)).horizontalAdvance(self._text) + 6, self.height())

    def minimumSizeHint(self):
        return QSize(60, self.height())

    def paintEvent(self, _event):
        p = painter(self)
        size = self._most
        p.setFont(self._font(size))
        while size > self._least and p.fontMetrics().horizontalAdvance(self._text) > self.width() - 4:
            size -= 1
            p.setFont(self._font(size))
        text = p.fontMetrics().elidedText(self._text, Qt.ElideRight, self.width() - 2)
        if look.DARK:
            p.setPen(QColor(look.mix(look.shade(self._element, 0.012), "#000000", 0.4)))
            p.drawText(self.rect().adjusted(0, 2, 0, 2), Qt.AlignVCenter, text)
        p.setPen(QColor(look.TEXT))
        p.drawText(self.rect(), Qt.AlignVCenter, text)
        p.end()


class ElementChip(QWidget):
    """The element and weapon type, on the element's own colour."""

    def __init__(self, height=28):
        super().__init__()
        self._text, self._element, self._symbol = "", "PYRO", None
        self.setFixedHeight(height)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)

    def set_kind(self, element, text):
        self._element, self._text, self._symbol = element, text, None
        self.setFixedWidth(QFontMetrics(look.font(13, bold=True)).horizontalAdvance(text) + 48)
        self.setAccessibleName(text)

        def loaded(pm):
            if element == self._element:
                dark = pm.toImage().convertToFormat(QImage.Format_ARGB32_Premultiplied)
                q = QPainter(dark)
                q.setCompositionMode(QPainter.CompositionMode_SourceIn)
                q.fillRect(dark.rect(), QColor(INK))
                q.end()
                self._symbol = QPixmap.fromImage(dark)
                self.update()

        look.element_symbol(element, 44, loaded)
        self.update()

    def text(self):
        return self._text

    def paintEvent(self, _event):
        p = painter(self)
        h = self.height()
        draw_lit(p, look.snap(p, self.rect()), h / 2, look.colour(self._element), 1)
        if self._symbol is not None:
            look.put(p, QRectF(11, h / 2 - 9, 18, 18), self._symbol)
        look.write(p, look.font(13, bold=True), INK, QRectF(35, 0, self.width() - 40, h), Qt.AlignVCenter, self._text)
        p.end()


class Quote(QWidget):
    """The line about the character, on up to three lines (all of it on hover)."""

    LINES, LEAD = 3, 18

    def __init__(self):
        super().__init__()
        self._text = ""
        self.setFixedHeight(self.LINES * self.LEAD + 2)
        self.setMaximumWidth(420)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def set_full(self, text):
        self._text = text
        self.setAccessibleName(text)
        self._fit()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit()

    def _fit(self):
        self._shown = two_lines(self._text, QFontMetrics(look.font(13)), self.width(), self.LINES)
        self.setToolTip(self._text if any("…" in line for line in self._shown) else "")
        self.update()

    def paintEvent(self, _event):
        p = painter(self)
        p.setPen(QColor(look.TEXT))
        p.setFont(look.font(13))
        for n, line in enumerate(self._shown):
            p.drawText(QRectF(0, n * self.LEAD, self.width(), self.LEAD), Qt.AlignVCenter, line)
        p.end()


class DarkBar(QFrame):
    """The strip of facts along the bottom of the banner; the art shows through a little."""

    def __init__(self):
        super().__init__()
        self._element = "PYRO"

    def set_element(self, element):
        self._element = element
        self.update()

    def paintEvent(self, _event):
        p = painter(self)
        color = look.mix(look.panel(self._element), "#0b0b0c", 0.45) if look.DARK else "#ffffff"
        p.fillPath(rounded(look.snap(p, look.snap(p, self.rect())), 12, 12, 12, 12), clear(color, 230))
        p.end()


def eased(start, end, top=255, steps=8):
    """The stops of a fade from nothing at start to top at end that starts and ends gently, so neither shows as a line."""
    return tuple((start + (end - start) * n / steps, round(top * (n / steps) ** 2 * (3 - 2 * n / steps))) for n in range(steps + 1))


class Scene:
    """The character in front of their namecard: draws itself on a banner's frame, their head over its top edge.

    What takes time (scaling and softening) depends on the frame's height alone, so changing the width is quick."""

    def __init__(self, changed):
        self._changed = changed
        self._wanted = self.element = None
        self._art = self._card = None  # pictures
        self._icon = False  # only a portrait to show
        self._face = faces.USUAL  # where their face is in the art
        self._made = {}  # (height, zoom, ratio) -> (the art, its shadow)
        self._back = None  # the namecard, softened (made when it's first drawn)

    def show_character(self, info):
        if self._wanted == info.id:
            return
        self._wanted, self.element, self._face = info.id, info.element, faces.face(info.splash)
        self._art = self._card = self._back = None
        self._made.clear()

        def art(pm):
            if self._wanted == info.id and pm is not None:
                self._art, self._icon = pm, pm.width() < 600
                self._made.clear()
                self._changed()

        def card(pm):
            if self._wanted == info.id and pm is not None:
                self._card = pm
                self._changed()

        gamedata.load_pixmap(info.splash, art, fallback=info.icon)
        gamedata.load_pixmap(namecard_url(info), card)
        self._changed()

    def show_pictures(self, info, art, card):
        """Pictures already at hand (made as small as they're needed), not the full ones from load_pixmap."""
        self._wanted, self.element, self._face = info.id, info.element, faces.face(info.splash)
        self._art, self._card, self._icon, self._back = art, card, False, None
        self._made.clear()

    def _pictures(self, tall, ratio):
        key = (round(tall), ratio)
        if key not in self._made:
            pm = self._art
            high = max(1, round(tall * ratio))
            art = pm.toImage().scaled(max(1, round(high * pm.width() / pm.height())), high, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            under = art.scaled(max(2, art.width() // 8), max(2, art.height() // 8), Qt.IgnoreAspectRatio,
                               Qt.SmoothTransformation).convertToFormat(QImage.Format_ARGB32_Premultiplied)
            q = QPainter(under)
            q.setCompositionMode(QPainter.CompositionMode_SourceIn)
            q.fillRect(under.rect(), clear(SHADE, 170 if look.DARK else 90))
            q.end()
            if len(self._made) > 3:
                self._made.clear()
            self._made[key] = QPixmap.fromImage(art), QPixmap.fromImage(blurred(under, 2))
        return self._made[key]

    def loaded(self):
        """Which of its pictures are in."""
        return self._art is not None, self._card is not None

    def paint(self, p, frame, radius, zoom, middle, up, left, over, ratio, down=None, melt=None, behind=None, front=None):
        """frame: the banner's area (what's above it is room for the art); zoom: the art's height in frames; middle:
        where the character's face is across it; up: how much of a usual character's art is above the frame (the others are
        moved to have their face where that one's is, 0: nobody goes over its top); left: the fade behind the
        words, as (how far across, opacity); over: the same, over the art; down: a fade
        over the art from the top to the bottom, as over; radius: one for each corner, or one for all; melt: where down the
        frame the art itself starts to fade out, and where it's gone (at its own lower edge at the latest); behind(p, frame):
        draws something between the namecard and the art; front(p, frame): over the art and its fades."""
        if self.element is None:
            return
        frame = look.snap(p, frame)
        corners = radius if isinstance(radius, tuple) else (radius,) * 4
        element, path = self.element, rounded(frame, *corners)
        if self._back is None and self._card is not None:
            self._back = QPixmap.fromImage(blurred(self._card.toImage(), 3))
        color = look.panel(element)
        x0, y0, w, h = frame.x(), frame.y(), frame.width(), frame.height()

        def across(stops):
            p.fillRect(frame, gradient((x0, 0), (x0 + w, 0), [(at, clear(color, a)) for at, a in stops]))

        p.save()
        p.setClipPath(path)
        p.fillRect(frame, QColor(color))
        if self._back is not None:
            pm = self._back
            scale = max(w / pm.width(), h / pm.height())
            sw, sh = w / scale, h / scale
            p.drawPixmap(frame, pm, QRectF((pm.width() - sw) / 2, (pm.height() - sh) / 2, sw, sh))
            p.fillRect(frame, clear(look.shade(element, 0.014), 84) if look.DARK else clear("#ffffff", 30))
        if left:
            across(left)
        dim = QRadialGradient(QPointF(x0 + w * middle, y0 + h * 0.42), max(w, h) * 0.75)
        dim.setColorAt(0.35, clear(SHADE, 0))
        dim.setColorAt(1, clear(SHADE, 150 if look.DARK else 34))
        p.fillRect(frame, dim)
        if behind is not None:
            p.save()
            behind(p, frame)
            p.restore()
        if self._art is not None:
            tall = h * (0.95 if self._icon else zoom)
            art, under = self._pictures(tall, ratio)
            wide = tall * art.width() / art.height()
            if self._icon:
                place = QRectF(x0 + w * middle - wide * 0.51, y0 + h * 0.05, wide, tall)
            else:
                face_x, face_y = self._face
                # their face at the height a usual one is, with room for the hair (it may go halfway up what's above the frame)
                at = max(tall * (faces.USUAL[1] - up), tall * faces.HEAD + 5 - y0 * 0.5)
                place = QRectF(x0 + w * middle - wide * face_x, y0 + at - tall * face_y, wide, tall)
            place = QRectF(look.snap(p, place).topLeft(), QSizeF(art.size()) / ratio)  # (pixel for pixel)
            self._draw_art(p, frame, place, art, under, melt, ratio)
        if over:
            across(over)
        if down:
            p.fillRect(frame, gradient((0, y0), (0, y0 + h), [(at, clear(color, a)) for at, a in down]))
        if front is not None:
            p.save()
            front(p, frame)
            p.restore()
        p.restore()
        if self._art is not None and not self._icon and y0 > 0 and up > 0:
            self._draw_over_the_top(p, art, place, frame, ratio)
        lit = gradient((0, y0), (0, y0 + h), ((0, clear("#ffffff", 0)), (0.3, clear("#ffffff", 60)), (1, clear("#ffffff", 26))))
        look.edge(p, frame, corners, lit)

    @staticmethod
    def _draw_art(p, frame, place, art, under, melt, ratio):
        """The art and its shadow, fading out towards the edges of the picture that are inside the frame."""
        if melt is None:
            p.drawPixmap(place.translated(-9, 13), under, QRectF(under.rect()))
            p.drawPixmap(place, art, QRectF(art.rect()))
            return
        h = frame.height()
        end = min(melt[1], (place.bottom() - frame.y()) / h)
        start = min(melt[0], end - 0.05)
        sides = []
        if place.left() > frame.left():
            sides.append((place.left(), place.left() + place.width() * 0.07))
        if place.right() < frame.right():
            sides.append((place.right(), place.right() - place.width() * 0.07))
        layer = _blank(frame.width() * ratio, h * ratio)
        layer.setDevicePixelRatio(ratio)
        q = painter(layer)
        q.translate(-frame.x(), -frame.y())
        q.drawPixmap(place.translated(-9, 13), under, QRectF(under.rect()))
        q.drawPixmap(place, art, QRectF(art.rect()))
        q.setCompositionMode(QPainter.CompositionMode_DestinationIn)
        y = frame.y()
        q.fillRect(frame, gradient((0, y + h * start), (0, y + h * end), [(at, clear(SHADE, 255 - a)) for at, a in eased(0, 1)]))
        for edge, clear_of_it in sides:
            q.fillRect(frame, gradient((edge, 0), (clear_of_it, 0), [(at, clear(SHADE, a)) for at, a in eased(0, 1)]))
        q.end()
        p.drawImage(frame.topLeft(), layer)

    @staticmethod
    def _draw_over_the_top(p, art, place, frame, ratio):
        """The part of the art above the frame, fading out towards the top and the frame's ends."""
        w, h = frame.width(), frame.y()
        strip = _blank(w * ratio, h * ratio)
        strip.setDevicePixelRatio(ratio)
        q = painter(strip)
        q.drawPixmap(place.translated(-frame.x(), 0), art, QRectF(art.rect()))
        q.setCompositionMode(QPainter.CompositionMode_DestinationIn)
        q.fillRect(QRectF(0, 0, w, h), gradient((0, 0), (0, h), ((0, clear(SHADE, 0)), (0.5, clear(SHADE, 255)))))
        q.fillRect(QRectF(0, 0, w, h), gradient((0, 0), (w, 0), (
            (0, clear(SHADE, 0)), (0.06, clear(SHADE, 255)), (0.94, clear(SHADE, 255)), (1, clear(SHADE, 0)))))
        q.end()
        p.drawImage(QPointF(frame.x(), 0), strip)


class Stage(Ground, Raised, QWidget):
    """A banner or panel with the character in front of their namecard, for words and cards to be laid out on. A new
    character fades in over the last. Say where they stand in placing()."""

    shadow_radius, shadow_strength = 20, 1.0
    FADE_MS, KEPT = 450, 16  # KEPT: how many finished pictures are kept (pointing back at someone is instant)

    def __init__(self, corners=(20, 20, 20, 20)):
        super().__init__()
        self._corners = corners
        self._made, self._shown, self._before, self._share = {}, None, None, 1.0
        self.scene = Scene(self.update)
        self._fade = QVariantAnimation(self, startValue=0.0, endValue=1.0, duration=self.FADE_MS)
        self._fade.setEasingCurve(QEasingCurve.InOutSine)
        self._fade.valueChanged.connect(self._faded)

    def placing(self):
        """(zoom, middle, up, left, over, down), as Scene.paint takes them."""
        raise NotImplementedError

    def behind(self):
        """What's drawn behind the character, as (what it depends on, draw(p, frame)), or None."""
        return None

    def front(self):
        """The same, for what's drawn over them (and under the words)."""
        return None

    def show_character(self, info, animate=True):
        """info: None for nobody (a plain card)."""
        if info is None:
            self.scene = Scene(self.update)
            self._shown = self._before = None
            self.update()
            return
        if self.scene._wanted == info.id:
            return
        self._fade.stop()
        self._before = self._shown if animate and self.isVisible() else None
        self._share = 0.0 if self._before else 1.0
        self.scene.show_character(info)
        if self._before:
            self._fade.start()
        self.update()

    def _faded(self, value):
        self._share = value
        if value >= 1:
            self._before = None
        self.update()

    def _picture(self):
        ratio, placing, (w, h) = self.devicePixelRatioF(), self.placing(), look.extent(self)
        depends, behind = self.behind() or (None, None)
        also, front = self.front() or (None, None)
        key = self.scene._wanted, self.scene.loaded(), w, h, ratio, placing, depends, also
        if key not in self._made:
            pm = look.canvas(w, h, ratio)
            p = painter(pm)
            zoom, middle, up, left, over, down, *melt = placing
            self.scene.paint(p, QRectF(0, 0, w, h), self._corners, zoom, middle, up, left, over, ratio, down,
                             melt[0] if melt else None, behind, front)
            p.end()
            while len(self._made) >= self.KEPT:
                self._made.pop(next(iter(self._made)))
            self._made[key] = pm
        return self._made[key]

    def paintEvent(self, event):
        p = painter(self)
        if self.scene.element is None:
            draw_raised(p, look.snap(p, self.rect()), 20)
        else:
            now = self._picture()
            if self._before is not None and self._share < 1:
                look.paste(p, self._before)
                p.setOpacity(self._share)
            look.paste(p, now)
            p.setOpacity(1)
            if self._share >= 1 or self._before is None:
                self._shown = now
        self.draw_shadows(p, event.rect())
        p.end()


class NameAndNumber(QWidget):
    """A name on the left and a number on the right of one line. The number never moves: a long name is written smaller,
    then on two lines."""

    def __init__(self, height=42):
        super().__init__()
        self._name, self._number, self._quiet = "", "", False
        self.setFixedHeight(height)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)

    def set_values(self, name, number, quiet=False):
        """quiet: it isn't a number, only words saying there's none."""
        self._name, self._number, self._quiet = name, number, quiet
        self.setAccessibleName(f"{name}, {number}")
        self.update()

    @staticmethod
    def _font(pixels):
        out = look.font(pixels, bold=True)
        out.setBold(True)
        return out

    def number_area(self):
        """Where the number is."""
        width = QFontMetrics(self._font(16 if self._quiet else 26)).horizontalAdvance(self._number) + 2
        return QRectF(self.width() - width, 0, width, self.height())

    def name_lines(self):
        """(the size it's written in, its lines)"""
        room = self.number_area().left() - 12
        for pixels in range(26, 17, -1):
            if QFontMetrics(self._font(pixels)).horizontalAdvance(self._name) <= room:
                return pixels, [self._name]
        for pixels in range(17, 9, -1):
            metrics = QFontMetrics(self._font(pixels))
            lines = two_lines(self._name, metrics, room)
            if not any("…" in line for line in lines):
                break
        return pixels, lines

    def paintEvent(self, _event):
        p = painter(self)
        pixels, lines = self.name_lines()
        step = QFontMetrics(self._font(pixels)).height() if len(lines) > 1 else self.height()
        top = (self.height() - step * len(lines)) / 2
        words = [(QRectF(0, top + n * step, self.width(), step), Qt.AlignLeft, line, pixels) for n, line in enumerate(lines)]
        words.append((self.number_area(), Qt.AlignRight, self._number, 16 if self._quiet else 26))
        for area, side, text, size in words:
            p.setFont(self._font(size))
            if look.DARK:
                p.setPen(clear("#000000", 150))
                p.drawText(area.translated(0, 2), side | Qt.AlignVCenter, text)
            p.setPen(QColor(look.TEXT))
            p.drawText(area, side | Qt.AlignVCenter, text)
        p.end()


class SceneBanner(Raised, QWidget):
    """A banner with the character in front of their namecard, their head over its top edge. Say where they stand in
    placing(), and how high it is with set_height()."""

    shadow_radius, shadow_strength = 20, 1.0
    ABOVE = 18  # room over the banner for the character's head

    def __init__(self):
        super().__init__()
        self._drawn = None  # (size and placing, the banner drawn so)
        self.scene = Scene(self._redraw)
        self.inside = look.vbox(self, 0, 0)
        self.inside.addSpacing(self.ABOVE)

    def set_height(self, height):
        self.setFixedHeight(self.ABOVE + height)
        self._redraw()

    def placing(self):
        """(zoom, middle, up, left, over), as Scene.paint takes them."""
        raise NotImplementedError

    def frame(self):
        """The banner itself, without the room above it."""
        return QRectF(0, self.ABOVE, self.width(), self.height() - self.ABOVE)

    def shadow_area(self):
        return self.frame()

    def _redraw(self):
        self._drawn = None
        self.update()

    def paintEvent(self, _event):
        ratio = self.devicePixelRatioF()
        w, h = look.extent(self)
        key = w, h, ratio, self.placing()
        if self._drawn is None or self._drawn[0] != key:  # (kept: pointing at a button in it repaints it)
            picture = look.canvas(w, h, ratio)
            p = painter(picture)
            frame = self.frame()
            frame.setBottomRight(QPointF(w, h))
            self.scene.paint(p, frame, 18, *self.placing(), ratio)
            p.end()
            self._drawn = key, picture
        p = QPainter(self)
        look.paste(p, self._drawn[1])
        p.end()


class PressedBox(Panel):
    """A Panel pressed into the card it's on."""

    def paintEvent(self, _event):
        p = painter(self)
        draw_pressed(p, look.snap(p, self.rect()), self._corners[0], self.color)
        p.end()


def draw_folder(p, tab, body, radius, color):
    """A file tab and the folder it's joined to, raised as one."""
    k = STRENGTH
    (tab, thick), (body, _) = look.centred(p, tab, 1), look.centred(p, body, 1)
    path = rounded(tab.adjusted(0, 0, 0, 2), 12, 12).united(rounded(body, 0, radius, radius, radius))
    top, bottom = tab.top(), body.bottom()
    p.fillPath(path, gradient((0, top), (0, bottom), ((0, look.mix(color, "#ffffff", 0.1 * k)), (0.5, color),
                                                      (1, look.mix(color, "#000000", 0.3 * k if look.DARK else 0.08 * k)))))
    lit = gradient((0, top), (0, bottom), ((0, clear("#ffffff", (110 if look.DARK else 255) * k)), (0.4, clear("#ffffff", 40 * k)),
                                           (1, clear("#ffffff" if look.DARK else SHADE, 14 * k))))
    p.strokePath(path, QPen(QBrush(lit), thick))


class RaisedPanel(_RaisedCard, Panel):
    """A Panel that's a raised card."""


class RaisedBar(QWidget):
    """A raised strip for a page's filters, with the room its shadow takes."""

    SHADOW = 5

    def __init__(self, inside):
        """inside: a widget or a layout."""
        super().__init__()
        v = look.vbox(self, (14, 11, 14, 11 + self.SHADOW))
        if isinstance(inside, QWidget):
            v.addWidget(inside)
        else:
            v.addLayout(inside)

    def paintEvent(self, _event):
        p = painter(self)
        area = look.snap(p, self.rect()).adjusted(0, 0, 0, -self.SHADOW)
        draw_shadow(p, area, 12, 0.25)
        draw_raised(p, area, 12)
        p.end()
