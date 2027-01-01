"""The app's icon: three book spines on a shelf, rising like the bars of a chart. It's drawn in code, so it's sharp at every
size and takes the theme's accent: in the title bar and taskbar, on the loading screen, in the left panel, and for the exe."""

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QIcon, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap

EXE_COLOR = "#a5c83b"  # the exe's own icon can't follow the theme (shortcuts to it can: shortcuts.py)
SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)
SIMPLE = 40  # up to this many pixels, the small marks on the books are left out and the books are larger
INK, SHELF = "#171a24", "#e2e4dc"
TILE = "#34384c", "#1e212d"  # at its top, and behind the shortest book
DEEP = 0.36  # how much darker than the accent that one is
SEEN = 2  # the contrast it has with the tile, at least
SIDE = 256  # what the numbers below are measured in
BOOKS = ((40, 128), (102, 90), (164, 48))  # (left, top) of each
WIDE, FLOOR = 52, 204


def _mix(color, other, share):
    a, b = QColor(color), QColor(other)
    return QColor(*(round(x + (y - x) * share) for x, y in zip(a.getRgb()[:3], b.getRgb()[:3])))


def _light(color):
    """How light a colour looks, from 0 to 1."""
    parts = (c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in QColor(color).getRgbF()[:3])
    return sum(part * share for part, share in zip(parts, (0.2126, 0.7152, 0.0722)))


def _seen(color):
    """The accent, lightened as far as it takes for the darkest book to stand out from the dark tile (the light look's accents
    are made for a white page)."""
    color = QColor(color)
    while _light(_mix(color, "#000000", DEEP)) + 0.05 < SEEN * (_light(TILE[1]) + 0.05):
        color = _mix(color, "#ffffff", 0.06)
    return color


def _down(top, bottom, first, last):
    out = QLinearGradient(0, top, 0, bottom)
    out.setColorAt(0, QColor(first))
    out.setColorAt(1, QColor(last))
    return QBrush(out)


def _star(x, y, r):
    """A star with four points."""
    near = r * 0.16
    path = QPainterPath(QPointF(x, y - r))
    for (cx, cy), (px, py) in (((near, -near), (r, 0)), ((near, near), (0, r)), ((-near, near), (-r, 0)), ((-near, -near), (0, -r))):
        path.quadTo(QPointF(x + cx, y + cy), QPointF(x + px, y + py))
    return path


def draw_icon(p, area, color, simple=False):
    """The icon in a square. color: the books'. simple: for a small one."""
    color = _seen(color)
    light, dark = _mix(color, "#ffffff", 0.22), _mix(color, "#000000", 0.1)
    brightest, deepest = _mix(color, "#ffffff", 0.58), _mix(color, "#000000", DEEP)
    p.save()
    p.setRenderHint(QPainter.Antialiasing)
    p.translate(area.topLeft())
    p.scale(area.width() / SIDE, area.height() / SIDE)
    p.setPen(Qt.NoPen)
    p.setBrush(_down(8, 248, TILE[0], INK))
    p.drawRoundedRect(QRectF(8, 8, 240, 240), 56, 56)
    edge = QColor("#4a4f68")
    edge.setAlphaF(0.7)
    p.setPen(QPen(edge, 4))
    p.setBrush(Qt.NoBrush)
    p.drawRoundedRect(QRectF(10, 10, 236, 236), 54, 54)
    if simple:
        p.translate(SIDE / 2, SIDE / 2)
        p.scale(1.16, 1.16)
        p.translate(-SIDE / 2, -SIDE / 2)
    marks = QColor(INK)
    marks.setAlphaF(0.75)
    for (left, top), (first, last) in zip(BOOKS, ((deepest, deepest), (light, dark), (brightest, light))):
        p.setPen(Qt.NoPen)
        p.setBrush(_down(top, FLOOR, first, last))
        p.drawRoundedRect(QRectF(left, top, WIDE, FLOOR - top), 11, 11)
        if not simple:
            p.setPen(QPen(marks, 7, Qt.SolidLine, Qt.RoundCap))
            for y in (top + 24, 182):
                p.drawLine(QPointF(left + 12, y), QPointF(left + WIDE - 12, y))
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(SHELF))
    p.drawRoundedRect(QRectF(38, 208, 180, 10), 5, 5)
    if not simple:
        p.fillPath(_star(190, 126, 21), QColor(INK))
    p.restore()


def icon_image(size, color):
    """The icon as a picture, this many pixels wide."""
    out = QImage(size, size, QImage.Format_ARGB32_Premultiplied)
    out.fill(Qt.transparent)
    p = QPainter(out)
    draw_icon(p, QRectF(0, 0, size, size), color, size <= SIMPLE)
    p.end()
    return out


def ico_file(color):
    """The icon as a Windows .ico file, in several sizes for Explorer and the taskbar to get a sharp one."""
    pngs = []
    for size in SIZES:
        data = QByteArray()
        buffer = QBuffer(data)
        buffer.open(QIODevice.WriteOnly)
        icon_image(size, color).save(buffer, "PNG")
        pngs.append(bytes(data))
    header = (0).to_bytes(2, "little") + (1).to_bytes(2, "little") + len(SIZES).to_bytes(2, "little")
    entries, offset = b"", 6 + 16 * len(SIZES)
    for size, png in zip(SIZES, pngs):
        side = 0 if size == 256 else size  # 0 means 256 in the .ico format
        entries += bytes([side, side, 0, 0]) + (1).to_bytes(2, "little") + (32).to_bytes(2, "little")
        entries += len(png).to_bytes(4, "little") + offset.to_bytes(4, "little")
        offset += len(png)
    return header + entries + b"".join(pngs)


def app_icon(color):
    """The icon for a window, drawn for each size Windows asks for."""
    out = QIcon()
    for size in SIZES:
        out.addPixmap(QPixmap.fromImage(icon_image(size, color)))
    return out
