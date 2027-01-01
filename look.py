"""The redesigned look: its colours (dark and light), its style sheet, and the pieces the redesigned pages share
(the left panel, Home and the DPS Log).

The colours follow Settings: the surfaces come from dark / light, the accent and highlight from the theme. They're
worked out when this module is imported, after theme.load(). Everything here is already in its final colours, so
its style sheet is added after theme.css() has run (style()), not passed through it.
"""

import base64
import colorsys
import math
import threading
import time
import weakref
from array import array
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from itertools import groupby, repeat
from operator import add, floordiv, mul

from PySide6.QtCore import QObject, QPoint, QPointF, QRect, QRectF, QSize, QSizeF, QStringListModel, Qt, QTimer, Signal
from PySide6.QtGui import (QColor, QFont, QFontMetrics, QGuiApplication, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap,
                           QPolygonF, QRegion)
from PySide6.QtWidgets import (QAbstractButton, QButtonGroup, QComboBox, QDateEdit, QFrame, QHBoxLayout, QLabel, QMenu,
                               QPushButton, QScrollArea, QSizePolicy, QStyle, QStyledItemDelegate, QToolTip, QVBoxLayout, QWidget)
import shiboken6

import gamedata
import map_lines
import theme
from element_art import SYMBOLS

DARK = theme.mode() == "dark"
ACCENT, ON_ACCENT, HIGHLIGHT = theme.accent_hex(), theme.on_accent_hex(), theme.highlight_hex()
if DARK:
    PAGE, PANEL, CARD, TILE, LINE = "#161617", "#1b1b1d", "#232326", "#313135", "#38383d"  # graphite: next to no colour
    LOW = "#19191b"  # a shade under it: what isn't unlocked
    WORDS = 0.7  # how near the longer texts come to TEXT, from SOFT
    TEXT, SOFT = "#f4f4f5", "#b9b9c0"
    BAR, QUIET = "#525256", "#7d7d83"  # chart bars, progress bars that need no attention
    URGENT = "#f69e1c"
    PICTURE = ("#525256", "#3c3c40")  # behind portraits
    INSET = "#434347"  # behind weapons and artifacts
    DANGER, DANGER_LINE, DANGER_BACK = "#f58b9b", "#cc324c", "transparent"
else:
    PAGE, PANEL, CARD, TILE, LINE = "#ffffff", "#f7f9fd", "#ffffff", "#edf0fb", "#e4e8f4"
    TEXT, SOFT = "#1b2550", "#4c567e"
    WORDS = 0.25
    BAR, QUIET = "#7fdcf0", ACCENT
    URGENT = "#d6334f"
    PICTURE = ("#e9edfb", "#c9d3f5")
    INSET = "#ffffff"
    DANGER, DANGER_LINE, DANGER_BACK = "#c42743", "#fde8ea", "#fde8ea"

DELETE = "#cc324c" if DARK else "#d6334f"  # the button that deletes something

# behind a character, weapon or artifact set of this many stars
RARITY = {5: ("#6f5a41", "#453a39"), 4: ("#574b74", "#393451"), 3: ("#42607f", "#2f435b"), 2: ("#436954", "#2f4a3d"),
          1: ("#5a5a60", "#3e3e42")} if DARK else {
          5: ("#fff3dc", "#f4cd8b"), 4: ("#f1e9fc", "#cbb4ec"), 3: ("#e6f1fc", "#b3d1f0"), 2: ("#e8f6ec", "#bfe0c8"),
          1: ("#f0f1f5", "#d5d8e2")}

ELEMENTS = ["PYRO", "HYDRO", "DENDRO", "ELECTRO", "ANEMO", "CRYO", "GEO"]
# the element colours are the game's (gamedata.ELEMENT_COLORS) with a quarter of their saturation taken off; Electro and
# Anemo are quiet to begin with, so they stop at QUIETEST instead of going grey
SATURATION, QUIETEST = 0.75, 0.38


def mix(a, b, share):
    """Colour a with this share (0-1) of b."""
    a, b = QColor(a), QColor(b)
    return "#%02x%02x%02x" % tuple(round(x + (y - x) * share) for x, y in (
        (a.red(), b.red()), (a.green(), b.green()), (a.blue(), b.blue())))


def _light(color):
    """How bright a colour looks (0-1)."""
    linear = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
              for c in (QColor(color).redF(), QColor(color).greenF(), QColor(color).blueF())]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def contrast(a, b):
    """How far apart two colours are to the eye: 1 (the same) to 21 (black on white)."""
    low, high = sorted((_light(a), _light(b)))
    return (high + 0.05) / (low + 0.05)


def _hls(element):
    c = QColor(gamedata.ELEMENT_COLORS[element])
    h, l, s = colorsys.rgb_to_hls(c.redF(), c.greenF(), c.blueF())
    return h, l, max(QUIETEST, s * SATURATION)


def _hex(h, l, s):
    return "#%02x%02x%02x" % tuple(round(c * 255) for c in colorsys.hls_to_rgb(h, l, s))


@lru_cache(maxsize=None)
def colour(element):
    """An element's colour: its symbol, DPS bar and outline."""
    return _hex(*_hls(element))


@lru_cache(maxsize=None)
def shade(element, light):
    """An element's colour, as dark or pale as looks this bright (0-1): the same for every element, which the same
    lightness isn't (a yellow looks far brighter than a blue)."""
    h, _, s = _hls(element)
    low, high = 0.0, 1.0
    for _ in range(18):
        middle = (low + high) / 2
        low, high = (middle, high) if _light(_hex(h, middle, s)) < light else (low, middle)
    return _hex(h, low, s)


def _back(element, dark, light):
    """How bright it looks in the dark look (Cryo a step more, to stay apart from Hydro) and in the light one."""
    return shade(element, dark * (1.5 if element == "CRYO" else 1) if DARK else light)


def tint(element):
    """An element's quiet background: its tab, its column's rows."""
    return _back(element, 0.02, 0.83)


def panel(element):
    """An element's banner, and its open tab."""
    return _back(element, 0.03, 0.8)


def row(element):
    """An element's row in a long list."""
    return _back(element, 0.028, 0.81)


def head(element):
    """An element's column heading."""
    return shade(element, 0.054 if DARK else 0.68)


def outline(element):
    """The line around what's picked in an element's column."""
    return mix(colour(element), "#ffffff", 0.1) if DARK else gamedata.ELEMENT_COLORS[element]


def bar(element):
    """An element's DPS bar."""
    if DARK:
        return colour(element)
    return mix(gamedata.ELEMENT_COLORS[element], "#1f4a7a", 0.3 if element == "CRYO" else 0.06)  # (Cryo's is pale)


_TAGS = {"constellation": "ELECTRO", "special": "GEO", "team": "ANEMO", "others": "ANEMO", "active": "HYDRO", "self_active": "HYDRO"}


@lru_cache(maxsize=None)
def tag(kind):
    """(fill, words) of a small tag: where a buff is from (talent, constellation, special) or who gets it. Its fill is as far from
    the cards it lies on (an element's or plain ones) as it takes to be seen at a glance."""
    light = 0.36 if DARK else 0.1
    if kind in _TAGS:
        fill = shade(_TAGS[kind], light)
    elif kind == "enemy":
        fill = _hue_at(DANGER_LINE, light)
    else:  # (a talent's, or only for themselves: a plain grey)
        fill = _hue_at("#94949b" if DARK else "#8d92a3", light)
    return fill, "#141416" if DARK else "#ffffff"


def _hue_at(color, light):
    """A colour, as dark or pale as looks this bright (0-1)."""
    h, s, _l, _a = QColor(color).getHslF()
    low, high = 0.0, 1.0
    for _ in range(18):
        middle = (low + high) / 2
        low, high = (middle, high) if _light(QColor.fromHslF(max(0, h), s, middle).name()) < light else (low, middle)
    return QColor.fromHslF(max(0, h), s, low).name()


@lru_cache(maxsize=None)
def ink(element):
    """An element's colour for words on its banner or on a card: as strong as it takes to be read there."""
    if not DARK:
        return shade(element, 0.11)
    color, share = colour(element), 0.0
    while contrast(mix(color, "#ffffff", share), panel(element)) < theme.READABLE:
        share += 0.02
    return mix(color, "#ffffff", share)


def divider(element):
    """A line on an element's banner: the element's own colour, as strong as it takes to be seen there."""
    back = panel(element)
    color = colour(element) if DARK else mix(gamedata.ELEMENT_COLORS[element], "#1f2a5a", 0.4)
    share = 0.2
    while share < 1 and contrast(back, mix(back, color, share)) < 2.1:
        share += 0.02
    return mix(back, color, min(1, share))


# ---------- style sheet ----------
def _tag_rules():
    """The buff tags' colours, by what they say."""
    rules = []
    for name, prop, kinds in (("BuffChip", "kind", ("talent", "constellation", "special")),
                              ("BuffWho", "who", ("team", "others", "active", "self_active", "enemy", "self"))):
        for kind in kinds:
            fill, words = tag(kind)
            rules.append(f'#{name}[{prop}="{kind}"] {{ background: {fill}; color: {words}; }}')
    return "\n".join(rules)


def _pressed_rules():
    """Buttons go a little darker while they're held down."""
    rules = [f"#NavPanel QPushButton#LkMain:pressed {{ background: {mix(ACCENT, '#000000', 0.12)}; }}",
             f"QPushButton#LkDelete:pressed {{ background: {mix(DELETE, '#000000', 0.14)}; }}",
             f"QPushButton#LkDanger:pressed {{ background: {mix(CARD, DANGER_LINE, 0.4) if DARK else mix(DANGER_BACK, DANGER, 0.22)}; }}"]
    for back, names in ((CARD, ("LkSecond", "LkGlass", "LkSearch", "LkQuiet", "LkArrow")),
                        (TILE, ("LkTile", "LkTileSmall", "LkPillButton", "LkSegment", "LkClose", "LkPopupClose", "LkAddMate"))):
        rules.append(", ".join(f"QPushButton#{name}:pressed" for name in names) + f" {{ background: {mix(back, '#000000', 0.22 if DARK else 0.08)}; }}")
    rules.append(f"QFrame#LkArrows QToolButton:pressed, #NavToggle:pressed, #ChipPin:pressed "
                 f"{{ background: {mix(TILE, '#000000', 0.22 if DARK else 0.08)}; }}")
    return "\n".join(rules)


def _keyboard_rules():
    """The line around a button reached with Tab (widgets.KeyboardFocus). Its padding makes up for the thicker border."""
    return "\n".join(f'{button}[keys="true"] {{ border: 2px solid {TEXT}; padding: {padding}; }}' for button, padding in (
        ("QPushButton#LkMain", "7px 18px"), ("#NavPanel QPushButton#LkMain", "0"), ("QPushButton#LkSecond", "7px 18px"),
        ("QPushButton#LkPillButton", "3px 12px"), ("QPushButton#LkSearch", "9px 15px"), ("QPushButton#LkDanger", "8px 19px"),
        ("QPushButton#LkUndo", "3px 13px"), ("QToolButton#NavToggle", "0 6px"), ("QToolButton#ChipPin", "0 2px"))) + f"""
QToolButton#NavToggle, QToolButton#ChipPin {{ border-radius: 6px; }}
#Chip:focus {{ border-color: {TEXT}; }}"""


def style():
    return f"""
#Header {{ background: {PAGE}; border: none; }}
#Footer {{ background: {PANEL}; border-top: 1px solid {LINE}; }}
#NavPanel {{ background: {PANEL}; border: none; border-right: 1px solid {LINE}; }}
#NavPanel QScrollArea, #NavPanel QScrollArea > QWidget > QWidget {{ background: transparent; }}
#LkBrand {{ font-size: 16px; font-weight: 700; color: {TEXT}; }}
#LkCaption {{ color: {SOFT}; font-size: 12px; font-weight: 600; letter-spacing: 0.6px; }}
#LkHeading {{ color: {TEXT}; font-size: 19px; font-weight: 600; }}
#LkCardTitle {{ color: {TEXT}; font-size: 16px; font-weight: 600; }}
#LkProse {{ color: {mix(SOFT, TEXT, WORDS)}; font-size: 14px; }}
#LkStrong {{ color: {TEXT}; font-size: 14px; font-weight: 600; }}
#LkTitle {{ color: {TEXT}; font-size: 14px; font-weight: 600; }}
#LkBody {{ color: {mix(SOFT, TEXT, WORDS / 2) if DARK else SOFT}; font-size: 13px; }}
#LkBody[snug="true"], #LkStrong[snug="true"], #LkTitle[snug="true"] {{ font-size: 12px; }}
#LkBannerText {{ color: {mix(TEXT, SOFT, 0.25)}; font-size: 14px; }}
#LkName {{ color: {TEXT}; font-size: 26px; font-weight: 700; }}
#LkHero {{ color: {TEXT}; font-size: 42px; font-weight: 700; }}
#LkBig {{ color: {TEXT}; font-size: 32px; font-weight: 700; }}
#LkFigure {{ color: {TEXT}; font-size: 16px; font-weight: 700; }}
#LkEpithet {{ color: {TEXT}; font-size: 14px; font-weight: 600; }}
#LkSlim {{ color: {TEXT}; font-size: 19px; font-weight: 700; }}
#LkFigure[urgent="true"] {{ color: {URGENT}; }}
#LkTag {{ background: {CARD}; color: {TEXT}; border-radius: 12px; padding: 4px 14px; font-size: 12px; font-weight: 600; }}
#LkPill {{ background: {TILE}; color: {HIGHLIGHT}; border-radius: 12px; padding: 4px 14px; font-size: 12px;
           font-weight: 600; }}
#LkGood {{ background: {tint("ANEMO")}; color: {TEXT}; border-radius: 11px; padding: 4px 10px; font-size: 12px;
           font-weight: 600; }}
#LkCard {{ background: {CARD}; border: 1px solid {LINE}; border-radius: 16px; }}
#LkSide {{ background: {PANEL}; }}
#LkTagPill {{ background: {CARD}; color: {HIGHLIGHT}; border-radius: 11px; padding: 3px 12px; font-size: 12px; font-weight: 600; }}
QPushButton#LkMain {{ background: {ACCENT}; color: {ON_ACCENT}; border: none; border-radius: 12px; padding: 9px 20px;
                      font-size: 14px; font-weight: 600; }}
#NavPanel QPushButton#LkMain {{ background: {ACCENT}; color: {ON_ACCENT}; border-radius: 12px; padding: 0; text-align: center;
                                font-size: 14px; font-weight: 600; }}
#NavPanel QPushButton#LkMain:hover {{ background: {mix(ACCENT, "#ffffff", 0.12)}; }}
#Chip {{ background: {CARD}; border: 1px solid {LINE}; border-radius: 9px; }}
#Chip:hover {{ border-color: {HIGHLIGHT}; }}
#Chip[pinned="true"] {{ background: {TILE}; border-color: {LINE}; }}
QPushButton#LkMain:hover {{ background: {mix(ACCENT, "#ffffff", 0.12)}; }}
QPushButton#LkMain:pressed {{ background: {mix(ACCENT, "#000000", 0.12)}; }}
QPushButton#LkRaised {{ background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 {mix(ACCENT, "#ffffff", 0.2)}, stop:0.5 {ACCENT},
                        stop:1 {mix(ACCENT, "#000000", 0.16)}); color: {ON_ACCENT}; border: 1px solid {mix(ACCENT, "#ffffff", 0.28)};
                        border-radius: 12px; padding: 8px 17px; font-size: 14px; font-weight: 600; }}
QPushButton#LkRaised:hover, QPushButton#LkRaised:focus {{ background: {mix(ACCENT, "#ffffff", 0.14)}; }}
QPushButton#LkRaised:focus {{ border-color: {TEXT}; }}
QPushButton#LkRaised:pressed {{ background: {mix(ACCENT, "#000000", 0.12)}; }}
QPushButton#LkRaised:disabled {{ background: {mix(ACCENT, PAGE, 0.55)}; color: {mix(ON_ACCENT, mix(ACCENT, PAGE, 0.55), 0.45)};
                                 border-color: {mix(ACCENT, PAGE, 0.55)}; }}
QPushButton#LkGlass {{ background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 {mix(CARD, "#ffffff", 0.06)}, stop:1 {CARD});
                       color: {HIGHLIGHT}; border: 1px solid {mix(CARD, "#ffffff", 0.1) if DARK else LINE}; border-radius: 12px;
                       padding: 8px 17px; font-size: 14px; font-weight: 600; }}
QPushButton#LkGlass:hover, QPushButton#LkGlass:focus {{ border-color: {HIGHLIGHT}; }}
QPushButton#LkSecond {{ background: {CARD}; color: {HIGHLIGHT}; border: none; border-radius: 12px; padding: 9px 20px;
                        font-size: 14px; font-weight: 600; }}
QPushButton#LkSecond:hover {{ background: {TILE}; }}
QPushButton#LkPillButton {{ background: {TILE}; color: {HIGHLIGHT}; border: none; border-radius: 12px; padding: 5px 14px;
                            font-size: 12px; font-weight: 600; }}
QPushButton#LkUndo {{ background: {mix(TILE, SOFT, 0.16)}; color: {HIGHLIGHT}; border: none; border-radius: 12px; padding: 5px 15px;
                      font-size: 13px; font-weight: 600; }}
QPushButton#LkUndo:hover {{ background: {mix(TILE, SOFT, 0.3)}; }}
QPushButton#LkUndo:pressed {{ background: {TILE}; }}
QPushButton#LkPillButton:hover {{ background: {mix(TILE, HIGHLIGHT, 0.18)}; }}
QPushButton#LkMain:focus, QPushButton#LkSecond:focus, QPushButton#LkPillButton:focus {{ outline: none; }}
QPushButton#LkSearch {{ background: {CARD}; color: {SOFT}; border: 1px solid {LINE}; border-radius: 12px;
                        padding: 10px 16px; font-size: 14px; font-weight: 400; text-align: left; }}
QPushButton#LkSearch:hover {{ border-color: {HIGHLIGHT}; }}
QFrame#LkArrows {{ background: {CARD}; border: 1px solid {LINE}; border-radius: 12px; }}
QFrame#LkArrows QToolButton {{ background: transparent; border: none; border-radius: 9px; padding: 0; }}
QFrame#LkArrows QToolButton:hover:enabled, QFrame#LkArrows QToolButton:focus {{ background: {TILE}; }}
QFrame#LkArrowsLine {{ background: {LINE}; border: none; }}
QComboBox#LkCombo {{ background: {CARD}; color: {TEXT}; border: 1px solid {LINE}; border-radius: 9px;
                     padding: 7px 32px 7px 14px; font-size: 14px; font-weight: 600; }}
QComboBox#LkCombo:hover, QComboBox#LkCombo:focus {{ border-color: {HIGHLIGHT}; }}
QComboBox#LkCombo QAbstractItemView {{ background: {CARD}; color: {TEXT}; border: 1px solid {LINE}; border-radius: 12px;
                                       padding: 5px; outline: 0; }}
QPushButton#LkMain:disabled {{ background: {mix(ACCENT, PAGE, 0.55)}; color: {mix(ON_ACCENT, mix(ACCENT, PAGE, 0.55), 0.45)}; }}
QPushButton#LkDanger {{ background: {DANGER_BACK}; color: {DANGER}; border: 1px solid {DANGER_LINE}; border-radius: 12px;
                        padding: 9px 20px; font-size: 14px; font-weight: 600; }}
QPushButton#LkDanger:hover {{ background: {mix(CARD, DANGER_LINE, 0.25) if DARK else mix(DANGER_BACK, DANGER, 0.12)}; }}
QPushButton#LkBannerMore {{ background: transparent; color: {TEXT}; border: none; padding: 4px 2px; font-size: 14px; text-align: left; }}
QPushButton#LkBannerMore:hover, QPushButton#LkBannerMore:focus {{ color: {HIGHLIGHT}; text-decoration: underline; }}
QPushButton#LkCrumb {{ background: transparent; color: {HIGHLIGHT}; border: none; padding: 2px 0; font-size: 14px;
                       font-weight: 400; min-height: 20px; }}
QPushButton#LkCrumb:hover, QPushButton#LkCrumb:focus {{ text-decoration: underline; }}
#LkBadge {{ background: {ACCENT}; color: {ON_ACCENT}; border-radius: 10px; padding: 3px 13px; font-size: 12px; font-weight: 600; }}
#LkSegments {{ background: {CARD}; border: 1px solid {LINE}; border-radius: 12px; }}
QPushButton#LkSegment {{ background: transparent; color: {SOFT}; border: 1px solid transparent; border-radius: 9px;
                         padding: 5px 15px; font-size: 13px; font-weight: 600; }}
QPushButton#LkSegment:hover, QPushButton#LkSegment:focus {{ border-color: {LINE}; color: {TEXT}; }}
QPushButton#LkSegment:checked {{ background: {TILE}; color: {HIGHLIGHT}; }}
QLineEdit#LkInput, QDateEdit#LkInput {{ background: {CARD}; color: {TEXT}; border: 1px solid {LINE}; border-radius: 12px;
                                        padding: 7px 13px; font-size: 14px; font-weight: 400;
                                        placeholder-text-color: {SOFT}; }}
QLineEdit#LkInput:focus, QDateEdit#LkInput:focus {{ border: 2px solid {HIGHLIGHT}; padding: 6px 12px; }}
QLineEdit#LkTitleInput {{ background: {CARD}; color: {TEXT}; border: 1px solid {LINE}; border-radius: 12px; padding: 8px 15px;
                          font-size: 16px; font-weight: 600; placeholder-text-color: {SOFT}; }}
QLineEdit#LkTitleInput:focus {{ border: 2px solid {HIGHLIGHT}; padding: 7px 14px; }}
QPlainTextEdit#LkNotes {{ background: transparent; color: {TEXT}; border: none; padding: 0; font-size: 14px;
                          placeholder-text-color: {SOFT}; }}
QPushButton#LkClose {{ background: transparent; color: {SOFT}; border: none; border-radius: 6px; padding: 0; font-size: 13px; }}
QPushButton#LkClose:hover, QPushButton#LkClose:focus {{ background: {TILE}; color: {DANGER}; }}
QPushButton#LkAddMate {{ background: transparent; color: {HIGHLIGHT}; border: 1px dashed {mix(LINE, SOFT, 0.5)};
                         border-radius: 12px; font-size: 14px; font-weight: 600; }}
QPushButton#LkAddMate:hover, QPushButton#LkAddMate:focus {{ border-color: {HIGHLIGHT}; }}
QComboBox#LkLevel QAbstractItemView {{ background: {CARD}; color: {TEXT}; border: 1px solid {LINE}; border-radius: 12px;
                                       padding: 5px; outline: 0; }}
QPushButton#LkTile {{ background: {TILE}; color: {TEXT if DARK else HIGHLIGHT}; border: 1px solid transparent; border-radius: 12px;
                      padding: 8px 15px; font-size: 14px; font-weight: 600; }}
QPushButton#LkTile:hover, QPushButton#LkTile:focus {{ background: {mix(TILE, SOFT, 0.14)}; border-color: {HIGHLIGHT}; }}
QPushButton#LkTileSmall {{ background: {TILE}; color: {TEXT if DARK else HIGHLIGHT}; border: 1px solid transparent;
                           border-radius: 9px; padding: 0 14px; font-size: 13px; font-weight: 600; }}
QPushButton#LkTileSmall:hover, QPushButton#LkTileSmall:focus {{ background: {mix(TILE, SOFT, 0.14)}; border-color: {HIGHLIGHT}; }}
QPushButton#LkQuiet {{ background: {CARD}; color: {TEXT if DARK else HIGHLIGHT}; border: 1px solid transparent; border-radius: 12px;
                       padding: 6px 15px; font-size: 13px; font-weight: 600; }}
QPushButton#LkQuiet:hover, QPushButton#LkQuiet:focus {{ border-color: {HIGHLIGHT}; }}
QPushButton#LkSegment:disabled {{ color: {mix(SOFT, CARD, 0.55)}; }}
QPushButton#LkTile:disabled {{ color: {SOFT}; }}
#LkPopup {{ background: {CARD}; border: none; border-radius: 20px; }}
#LkPopup[deep="true"] {{ background: {PANEL if DARK else mix(PAGE, TILE, 0.9)}; }}
#LkPopupTitle {{ color: {TEXT}; font-size: 19px; font-weight: 700; }}
QPushButton#LkPopupClose {{ background: {TILE}; color: {SOFT}; border: 1px solid transparent; border-radius: 9px; padding: 0;
                            font-size: 13px; }}
QPushButton#LkPopupClose:hover, QPushButton#LkPopupClose:focus {{ color: {TEXT}; border-color: {HIGHLIGHT}; }}
QPushButton#LkDelete {{ background: {DELETE}; color: #ffffff; border: none; border-radius: 12px; padding: 9px 20px;
                        font-size: 14px; font-weight: 600; }}
QPushButton#LkDelete:hover {{ background: {mix(DELETE, "#ffffff", 0.12)}; }}
QPushButton#LkDelete:focus {{ border: 2px solid {TEXT}; padding: 7px 18px; }}
#LkFind {{ background: {CARD}; border: 2px solid {HIGHLIGHT}; border-radius: 16px; }}
QLineEdit#LkFindText {{ background: transparent; color: {TEXT}; border: none; padding: 0; font-size: 16px; font-weight: 600;
                        placeholder-text-color: {SOFT}; }}
QListWidget#LkResults {{ background: transparent; border: none; padding: 0; outline: 0; }}
QListWidget#LkResults::item {{ border: none; padding: 0; }}
QSpinBox#LkAmount {{ background: {CARD}; color: {TEXT}; border: 1px solid {LINE}; border-radius: 9px; padding: 0; font-size: 14px;
                     font-weight: 600; }}
QSpinBox#LkAmount:hover {{ border-color: {HIGHLIGHT}; }}
QSpinBox#LkAmount:focus {{ border: 2px solid {HIGHLIGHT}; }}
QSpinBox#LkAmount::up-button, QSpinBox#LkAmount::down-button {{ width: 0; border: none; }}
QSpinBox#LkAmount::up-arrow, QSpinBox#LkAmount::down-arrow {{ image: none; width: 0; }}
QMenu#LkMenu {{ background: {CARD}; border: 1px solid {LINE}; border-radius: 12px; padding: 5px; }}
QMenu#LkMenu::item {{ background: transparent; color: {TEXT}; border-radius: 9px; padding: 8px 18px 8px 14px; margin: 1px 0;
                      font-size: 14px; font-weight: 600; }}
QMenu#LkMenu::item:selected {{ background: {TILE}; }}
QMenu#LkMenu::item:checked {{ color: {HIGHLIGHT}; }}
QMenu#LkMenu::indicator {{ width: 0; }}
QMenu#LkMenu[danger="true"]::item {{ color: {DANGER}; }}
QMenu#LkMenu[danger="true"]::item:selected {{ background: {mix(CARD, DELETE, 0.25) if DARK else DANGER_BACK}; }}
QComboBoxPrivateContainer {{ background: transparent; border: none; }}
#BuffName {{ color: {TEXT}; font-size: 26px; font-weight: 600; }}
#BuffText {{ color: {mix(SOFT, TEXT, 0.45)}; font-size: 14px; }}
#BuffMeta {{ color: {mix(SOFT, TEXT, 0.45)}; font-size: 14px; }}
#BuffChip, #BuffWho {{ border-radius: 12px; padding: 0; font-weight: 600; font-size: 12px; }}
{_tag_rules()}
#LkCellName {{ color: {TEXT}; font-size: 12px; font-weight: 600; }}
#LkBoosted {{ color: {HIGHLIGHT}; font-size: 14px; font-weight: 600; }}
QPushButton#LkArrow {{ background: {CARD}; color: {HIGHLIGHT}; border: 1px solid {LINE}; border-radius: 9px; padding: 0 0 3px 0;
                       font-size: 16px; font-weight: 600; }}
QPushButton#LkArrow:hover {{ border-color: {HIGHLIGHT}; }}
QToolButton#LevelPick {{ background: {CARD}; color: {TEXT}; border: 1px solid {LINE}; border-radius: 9px; padding: 0;
                         font-size: 14px; font-weight: 600; }}
QToolButton#LevelPick:hover, QToolButton#LevelPick:focus {{ background: {TILE}; border-color: {HIGHLIGHT}; }}
QToolButton#LevelPick[boosted="true"] {{ color: {HIGHLIGHT}; }}
QToolButton#LevelPick[quiet="true"] {{ color: {SOFT}; }}
QScrollBar::handle:vertical {{ background: {mix(TILE, SOFT, 0.18)}; border-radius: 3px; margin-left: 4px; }}
QScrollBar::handle:vertical:hover {{ background: {mix(TILE, SOFT, 0.5)}; }}
QScrollBar::handle:vertical:disabled, QScrollBar[idle="true"]::handle:vertical {{ background: transparent; }}
#NavToggle {{ color: {SOFT}; }}
{_pressed_rules()}
{_keyboard_rules()}
"""


# ---------- setting up ----------
def _box(kind, owner, margins, spacing):
    out = kind(owner) if owner is not None else kind()
    if margins is not None:
        out.setContentsMargins(*((margins,) * 4 if isinstance(margins, int) else margins))
    if spacing is not None:
        out.setSpacing(spacing)
    return out


def hbox(owner=None, margins=None, spacing=None):
    """A row, laying out `owner` if there is one. margins: (left, top, right, bottom), or one for all."""
    return _box(QHBoxLayout, owner, margins, spacing)


def vbox(owner=None, margins=None, spacing=None):
    """A column; the same."""
    return _box(QVBoxLayout, owner, margins, spacing)


def scroll_area(content=None, bar=True):
    """What scrolls up and down, without a frame. bar=False: with the wheel only."""
    out = QScrollArea()
    out.setWidgetResizable(True)
    out.setFrameShape(QFrame.NoFrame)
    out.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    if not bar:
        out.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    if content is not None:
        out.setWidget(content)
    return out


# ---------- drawing ----------
def painter(device, smooth=True):
    """smooth: pictures too, not just edges."""
    p = QPainter(device)
    p.setRenderHint(QPainter.Antialiasing)
    if smooth:
        p.setRenderHint(QPainter.SmoothPixmapTransform)
    return p


def canvas(w, h, ratio):
    """An empty picture to draw on, this large on the page and sharp on the screen."""
    out = QPixmap(round(w * ratio), round(h * ratio))
    out.setDevicePixelRatio(ratio)
    out.fill(Qt.transparent)
    return out


# A pixel of the app is rarely a whole number of the screen's (at 125%, or any App scaling but 100%). An edge that comes partway
# into one is drawn half see-through there: a border turns into a smudge, and a line shows where two boxes should meet. So boxes,
# borders and pictures go through these, which put them on whole pixels of the screen.
def _to_screen(p):
    """(how many of the screen's pixels one of the app's is, where the widget starts on it), or None if it's drawn turned."""
    t = p.deviceTransform()
    return None if t.m12() or t.m21() or t.m11() <= 0 else (t.m11(), t.m22(), t.dx(), t.dy())


def _nearest(x):
    return math.floor(x + 0.5 + 1e-6)


def snap(p, area):
    """The area with its edges on whole pixels of the screen. It never comes to nothing."""
    area, to = QRectF(area), _to_screen(p)
    if to is None:
        return area
    kx, ky, dx, dy = to
    x0, y0 = _nearest(area.left() * kx + dx), _nearest(area.top() * ky + dy)
    x1, y1 = _nearest(area.right() * kx + dx), _nearest(area.bottom() * ky + dy)
    x1, y1 = max(x1, x0 + (area.width() > 0)), max(y1, y0 + (area.height() > 0))
    return QRectF(QPointF((x0 - dx) / kx, (y0 - dy) / ky), QPointF((x1 - dx) / kx, (y1 - dy) / ky))


def centred(p, area, width):
    """(where a line this wide along the area goes, how wide it is then) to fill whole pixels of the screen."""
    to = _to_screen(p)
    if to is None:
        return QRectF(area), width
    half, wide = width / 2, max(1, round(width * to[0])) / to[0]
    return snap(p, area.adjusted(-half, -half, half, half)).adjusted(wide / 2, wide / 2, -wide / 2, -wide / 2), wide


def box(p, area, r):
    """drawRoundedRect, on whole pixels."""
    pen = p.pen()
    if pen.style() == Qt.NoPen:
        p.drawRoundedRect(snap(p, area), r, r)
        return
    place, wide = centred(p, QRectF(area), pen.widthF() or 1)
    if wide != pen.widthF():
        pen = QPen(pen)
        pen.setWidthF(wide)
        p.setPen(pen)
    p.drawRoundedRect(place, r, r)


def edge(p, area, r, brush):
    """A thin line just inside a box. r: its corners, or one for all."""
    place, wide = centred(p, QRectF(area).adjusted(0.5, 0.5, -0.5, -0.5), 1)
    p.strokePath(rounded(place, *(max(0, c - wide / 2) for c in (r if isinstance(r, tuple) else (r,) * 4))), QPen(brush, wide))


def hairline(p, y, width, up=False):
    """Where a thin line across goes: just under y, or (up) over it. At least a pixel."""
    k = (_to_screen(p) or (1,))[0]
    high = max(1, round(k)) / k
    at = snap(p, QRectF(0, y, width, high))
    return at.translated(0, -high) if up else at


def extent(widget):
    """(how wide, how high) a widget is on the screen, in the app's pixels: a whole number of the screen's."""
    k, at = widget.devicePixelRatioF(), widget.mapTo(widget.window(), QPoint(0, 0))
    return tuple((_nearest((start + size) * k) - _nearest(start * k)) / k
                 for start, size in ((at.x(), widget.width()), (at.y(), widget.height())))


def whole_of(p):
    """All of the picture that's being drawn on."""
    device = p.device()
    return QRectF(0, 0, device.width() / device.devicePixelRatio(), device.height() / device.devicePixelRatio())


def paste(p, pm, x=0, y=0):
    """A picture made for the screen's pixels, onto them one for one."""
    at = snap(p, QRectF(x, y, 1, 1)).topLeft()
    p.drawPixmap(QRectF(at, pm.deviceIndependentSize()), pm, QRectF(pm.rect()))


_put = {}  # (picture, size on the screen) -> it at that size
_put_size = [0]  # of them all, in pixels
PUT_KEPT = 10_000_000  # pixels (4 bytes each)


def put(p, area, pm):
    """A picture, filling the area: made that size once, which is sharper than having the painter do it each time."""
    to = _to_screen(p)
    if to is None or pm.isNull():
        p.drawPixmap(QRectF(area), pm, QRectF(pm.rect()))
        return
    place = snap(p, area)
    w, h = round(place.width() * to[0]), round(place.height() * to[1])
    if abs(pm.width() - w) <= 1 and abs(pm.height() - h) <= 1:  # (made for it already, give or take the rounding)
        w, h = pm.width(), pm.height()
    else:
        key = pm.cacheKey(), w, h
        if key not in _put:
            _put_size[0] += w * h
            while _put and _put_size[0] > PUT_KEPT:
                _, wide, high = oldest = next(iter(_put))
                del _put[oldest]
                _put_size[0] -= wide * high
            made = pm.scaled(w, h, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
            made.setDevicePixelRatio(1)
            _put[key] = made
        pm = _put[key]
    p.drawPixmap(QRectF(place.topLeft(), QSizeF(w / to[0], h / to[1])), pm, QRectF(pm.rect()))


def ring(p, area, r, width=1.5, inset=0.75):
    """The highlight around what's pointed at or picked."""
    p.setPen(QPen(QColor(HIGHLIGHT), width))
    p.setBrush(Qt.NoBrush)
    box(p, QRectF(area).adjusted(inset, inset, -inset, -inset), r)


def write(p, kind, color, *where):
    """Words in this font (kind) and colour. where: as for drawText (worked out before the font is set: don't measure with p there)."""
    p.setFont(kind)
    p.setPen(QColor(color))
    p.drawText(*where)


# ---------- text and labels ----------
def label(text="", name="LkBody"):
    out = QLabel(text)
    out.setObjectName(name)
    return out


def push_button(text, name, action, tooltip=""):
    """A button in one of the look's styles (name), that does action()."""
    out = QPushButton(text)
    out.setObjectName(name)
    out.setCursor(Qt.PointingHandCursor)
    out.setToolTip(tooltip)
    out.clicked.connect(lambda: action())
    return out


class Lit:
    """Mixed into a widget that's drawn differently with the mouse over it."""

    def enterEvent(self, event):
        super().enterEvent(event)
        self.update()

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self.update()


# ---------- behind the pages ----------
# the lines of a map, fading out from the bottom right corner, and a few more in the top left one
LINES, LINES_SHOWN = ("#c9c9d2", 87) if DARK else ("#5a69a8", 124)  # their colour and how solid it is at most (of 255)
LINES_TOP_LEFT = 801, 488  # which place on the map is in that corner
_grounds = {}  # (width, height, ratio) -> what a page's background is drawn from: the last few sizes
SWAY_MS, SWAY_SECONDS = 33, 48  # how often they move, and how long until they've swayed to where they were
STAY_SECONDS, CHANGE_SECONDS = 30, 240  # how long the land keeps its shape, and how long it takes to become the next one
_sway = {"on": False, "at": 0.0, "moment": 0.0, "mover": None}  # (at: how far the sway is, 0-1; moment: of the land, see map_lines.Map)
_swaying = weakref.WeakSet()  # the pages with the lines on them
_resizing = {}  # pages that are changing their size -> the timer that waits for the end of it


def _eased(x):
    x = max(0, min(1, x))
    return x * x * (3 - 2 * x)


class _Lines:
    """The map's lines as they are now on a page of some size. All their points are worked out in one go: this is done for every
    picture of them, and point by point it takes five times as long."""

    OVER = 800  # (the map goes on past its edges)

    def __init__(self):
        self._map, self._lock = map_lines.Map(), threading.Lock()  # (pictures are drawn on two threads)
        self._for = None
        self._waves = [[math.sin(2 * math.pi * y / wave) for y in self._heights()] for wave in (380, 210)]
        self._across = [[math.cos(2 * math.pi * y / wave) for y in self._heights()] for wave in (380, 210)]

    def _heights(self):
        """(a height is its own place in lists of these, also one under 0)"""
        return *range(map_lines.HIGH + self.OVER), *range(-self.OVER, 0)

    def _aside(self):
        """How far to the side the lines are now, at every height."""
        turn, unit = 2 * math.pi * _sway["at"], map_lines.UNIT
        a, b, c, d = 9 * unit * math.cos(turn), 9 * unit * math.sin(turn), 5 * unit * math.cos(turn), -5 * unit * math.sin(turn)
        return [a * p + b * q + c * r + d * s for p, q, r, s in zip(self._waves[0], self._across[0], self._waves[1], self._across[1])]

    def _gather(self, lines, spots):
        """The lines that come into the spots during this step: their points one after the other."""
        unit = map_lines.UNIT
        room = 16 * unit  # (what they sway)
        self._xs, self._ys, self._dx, self._dy = [], [], [], []
        self._places = [[] for _ in spots]  # for each spot: [(which line, where its points start and end, whether it's cut)]
        for n, (_kind, xs, ys, across, down, _stretches, left, right, top, bottom) in enumerate(lines):
            start, found = len(self._xs), False
            for into, (part, cx, cy, wide, high, only) in zip(self._places, spots):
                if (left < part.right() * unit + room and right > part.left() * unit - room
                        and top < part.bottom() * unit and bottom > part.top() * unit):
                    found = True
                    into.append((n, start, start + len(xs), only or (left - room < (cx + wide) * unit and top < (cy + high) * unit)))
            if found:
                self._xs += xs
                self._ys += ys
                self._dx += across
                self._dy += down

    def at(self, moment, spots):
        """For each of the spots: [(how solid a line is, its points in map_lines.UNIT of a pixel)]. spots: [(the part of the map
        that's seen there, the page's top left corner as a place on the map, how far what's seen of that corner reaches across and
        down, whether the spot is that corner (or all but it)]."""
        with self._lock:
            step, share, lines = self._map.lines(moment)
            if self._for != (step, spots):
                self._gather(lines, spots)
                self._for = step, spots
            ys = list(map(add, self._ys, map(mul, self._dy, repeat(share))))
            xs = map(add, self._xs, map(mul, self._dx, repeat(share)))
            if _sway["on"]:
                aside = self._aside()
                xs = map(add, xs, map(aside.__getitem__, map(floordiv, map(int, ys), repeat(map_lines.UNIT))))
            xs = list(xs)
            both = array("d", bytes(16 * len(xs)))
            both[::2], both[1::2] = array("d", xs), array("d", ys)
            points, out = memoryview(both).cast("B"), []
            for places, (_part, cx, cy, wide, high, only) in zip(self._places, spots):
                cx, cy = cx * map_lines.UNIT, cy * map_lines.UNIT
                k, m = 1 / (wide * map_lines.UNIT), 1 / (high * map_lines.UNIT)
                found = []
                for n, start, end, cut in places:
                    kind, stretches = lines[n][0], lines[n][5]
                    runs = [(start, end, 1)]
                    if kind != map_lines.STAYS:  # (the one that goes until the middle of the step, the one that comes from there on)
                        there = (share < 0.5) == (kind == map_lines.GOES)
                        if not there:
                            continue
                        faint = _eased(abs(2 * share - 1))
                        runs = [(start + a, start + b, 1 if shared else faint) for a, b, shared in stretches if shared or faint > 0.01]
                    if cut:  # (here, not by the painter: with a round part to leave out, drawing takes twenty times as long)
                        inside = [(((x - cx) * k) ** 2 + ((y - cy) * m) ** 2 < 1) == only for x, y in zip(xs[start:end], ys[start:end])]
                        if not all(inside):
                            whole, runs = runs, []
                            for a, b, solid in whole:
                                for into, run in groupby(range(a, b), lambda i: inside[i - start]):
                                    if into:
                                        run = list(run)
                                        runs.append((run[0], run[-1] + 1, solid))
                    for first, last, solid in runs:
                        line = QPolygonF()
                        line.resize(last - first)
                        memoryview(shiboken6.VoidPtr(line.data(), 16 * (last - first), True)).cast("B")[:] = points[16 * first:16 * last]
                        found.append((solid, line))
                out.append(found)
            return out


@lru_cache(maxsize=None)
def _lines():
    return _Lines()


@lru_cache(maxsize=None)
def _map_fade(top_left):
    """How much of the lines shows, over the whole page (stretched to fit it)."""
    wide, high = 96, 54
    shown = bytearray()
    for y in range(high):
        for x in range(wide):
            u, v = x / (wide - 1), y / (high - 1)
            share = (0.5 * _eased(1 - math.hypot(u * 1.5, v * 1.25) / 0.82) if top_left
                     else _eased(1 - math.hypot((1 - u) * 1.15, 1 - v) / 0.95))
            shown.append(round(255 * share))
    return QImage(bytes(shown), wide, high, wide, QImage.Format_Alpha8).copy()


def _draw_lines(w, h, ratio, lines=None):
    """The map's lines as they are now, on a page this large. lines: a picture of that size to draw them on. (Mostly drawn beside
    the app's own thread.)"""
    if lines is None:
        lines = QImage(round(w * ratio), round(h * ratio), QImage.Format_RGB32)
        lines.setDevicePixelRatio(ratio)
    lines.fill(QColor(PAGE))
    k = max(1, w / map_lines.WIDE, h / map_lines.HIGH)  # (a page larger than the map has it larger)
    shown, wide = LINES_SHOWN, 1.1 * ratio
    if wide < 1.6:  # (a line of one pixel takes a quarter of the time: as much stronger as it's thinner, it looks the same)
        shown, wide = min(255, LINES_SHOWN * wide), 1
    places, spots = [], []
    corner = w * 0.82 / 1.5, h * 0.82 / 1.25  # how far the top left ones are seen
    for only, seen, x, y, size in ((False, QRectF(w * 0.17, h * 0.05, w * 0.83, h * 0.95), w - map_lines.WIDE * k, h - map_lines.HIGH * k, k),
                                   (True, QRectF(0, 0, *corner), -LINES_TOP_LEFT[0], -LINES_TOP_LEFT[1], 1)):
        places.append((x, y, size))
        part = QRectF((seen.x() - x) / size, (seen.y() - y) / size, seen.width() / size, seen.height() / size)
        spots.append((part, -x / size, -y / size, corner[0] / size, corner[1] / size, only))
    p = painter(lines)
    for (x, y, size), found in zip(places, _lines().at(_sway["moment"], spots)):
        p.save()
        p.translate(x, y)
        p.scale(size / map_lines.UNIT, size / map_lines.UNIT)
        last = None
        for solid, line in found:  # (one by one: much quicker than all of them as one path)
            if solid != last:
                ink, last = QColor(LINES), solid
                ink.setAlphaF(shown * solid / 255)
                pen = QPen(ink, wide, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
                pen.setCosmetic(True)  # (as wide on a page larger than the map)
                p.setPen(pen)
            p.drawPolyline(line)
        p.restore()
    p.end()
    return lines


def _draw_veil(w, h, ratio):
    """The page's colour over the lines, as far as they fade."""
    veil = canvas(w, h, ratio)
    veil.fill(QColor(PAGE))
    veil = veil.toImage().convertToFormat(QImage.Format_ARGB32_Premultiplied)
    p = painter(veil)
    p.setCompositionMode(QPainter.CompositionMode_DestinationOut)
    for top_left in (False, True):
        p.drawImage(QRectF(0, 0, w, h), _map_fade(top_left))
    p.end()
    return QPixmap.fromImage(veil)


def draw_ground(widget, p, part):
    """A page's background, or a part of it. While the page changes its size it's the last one, by the bottom right corner."""
    _swaying.add(widget)
    w, h = extent(widget)
    ratio = widget.devicePixelRatioF()
    key = w, h, ratio
    x = y = 0
    if key not in _grounds:
        last = next((size for size in reversed(_grounds) if size[2] == ratio), None)
        if last is not None and widget in _resizing:
            p.fillRect(part, QColor(PAGE))
            x, y, key = w - last[0], h - last[1], last
        else:
            while len(_grounds) >= 2:
                del _grounds[next(iter(_grounds))]
            _grounds[key] = _draw_lines(*key), _draw_veil(*key)
    lines, veil = _grounds[key]
    p.save()
    p.translate(snap(p, QRectF(x, y, 1, 1)).topLeft())
    p.drawImage(QPointF(0, 0), lines)
    p.drawPixmap(0, 0, veil)
    p.restore()


def _seen_lines(w, h):
    """The parts of a page where the lines aren't faded out."""
    out, rows = QRegion(), 16
    for n in range(rows):
        top, bottom = n / rows, (n + 1) / rows
        y, high = int(top * h), math.ceil(bottom * h) - int(top * h)
        left, right = 0.76 ** 2 - (top * 1.25) ** 2, 0.88 ** 2 - (1 - bottom) ** 2  # (see _map_fade: beyond these there's next to nothing)
        if left > 0:
            out += QRect(0, y, math.ceil(w * math.sqrt(left) / 1.5), high)
        if right > 0:
            wide = math.ceil(w * math.sqrt(right) / 1.15)
            out += QRect(w - wide, y, wide, high)
    return out


def _open_parts(page):
    """Where the lines show on a page: (all of it but the boxes, which aren't drawn again then; [the few pixels beside the round
    corners of each box])."""
    out = _seen_lines(page.width(), page.height())
    seen_at_all, corners, size = QRegion(out), [], 16

    def without(widget, left, top, seen):
        nonlocal out
        for child in widget.children():
            if not child.isWidgetType() or not child.isVisible() or child.isWindow():
                continue
            x, y = left + child.x(), top + child.y()
            inside = seen.intersected(QRect(x, y, child.width(), child.height()))
            if inside.isEmpty():
                continue
            if getattr(child, "SOLID", False):
                box = child.shadow_area().toAlignedRect() if hasattr(child, "shadow_area") else child.rect()
                box = box.translated(x, y).intersected(seen)
                out -= QRegion(box)
                beside = QRegion()
                for across in (box.left(), box.right() + 1 - size):
                    for down in (box.top(), box.bottom() + 1 - size):
                        beside += QRect(across, down, size, size)
                beside = beside.intersected(seen_at_all)
                if not beside.isEmpty():
                    corners.append(beside)
            else:
                without(child, x, y, inside)

    without(page, 0, 0, page.rect())
    return out, corners

class _Sway(QObject):
    """Moves the lines on the page that's in view, and has the land slowly become another. Not while another window is in front, or
    something is being scrolled. Each picture of them is drawn beside the app's own thread, for nothing to wait for it."""

    drawn = Signal(object, object, object)  # whose picture (a page, its key in _grounds), and it or what went wrong

    def __init__(self):
        super().__init__()
        self._last, self._parts, self._looked = 0.0, {}, 0
        self._time = 0.0  # since the land had its first shape
        self._drawing, self._spare = False, None  # a picture is being drawn; the one before the last, to draw the next one on
        self._beside = ThreadPoolExecutor(1)
        self.drawn.connect(self._show)
        self._timer = QTimer(self, interval=SWAY_MS)
        self._timer.setTimerType(Qt.PreciseTimer)
        self._timer.timeout.connect(self._tick)
        QGuiApplication.instance().applicationStateChanged.connect(self.follow)
        self.follow()

    def follow(self, _state=None):
        if _sway["on"] and QGuiApplication.applicationState() == Qt.ApplicationActive:
            self._timer.start()
        else:
            self._timer.stop()

    def _tick(self):
        from widgets import scrolling  # (it's read in after this)

        if self._drawing or scrolling():
            return
        page = next((page for page in _swaying if page.isVisible() and page not in _resizing and page.isActiveWindow()), None)
        if page is not None:
            self.move(page)

    def move(self, page):
        """Draw the lines on a page as they are by now."""
        key = (*extent(page), page.devicePixelRatioF())
        if key not in _grounds:
            return
        now = time.perf_counter()
        passed, self._last = min(0.1, now - self._last), now
        _sway["at"] = (_sway["at"] + passed / SWAY_SECONDS) % 1
        self._time += passed
        shape, part = divmod(self._time, STAY_SECONDS + CHANGE_SECONDS)
        _sway["moment"] = shape % map_lines.SHAPES + max(0, part - STAY_SECONDS) / CHANGE_SECONDS
        (size, spare), self._spare = self._spare or (None, None), None
        self._drawing = True

        def draw():
            try:
                found = _draw_lines(*key, spare if size == key else None)
            except Exception as e:
                found = e
            try:
                self.drawn.emit(page, key, found)
            except RuntimeError:  # the app is closing
                pass

        self._beside.submit(draw)

    def _show(self, page, key, found):
        from widgets import scrolling

        self._drawing = False
        if isinstance(found, Exception):
            raise found
        if not _sway["on"] or key not in _grounds or scrolling():  # (what's being scrolled has the last one behind it)
            self._spare = key, found
            return
        last, veil = _grounds[key]
        _grounds[key] = found, veil
        self._spare = key, last
        self._looked += 1
        if self._looked % 15 == 0:  # (what's on the page moves and changes)
            self._parts.clear()
        size = id(page), page.width(), page.height()
        if size not in self._parts:
            self._parts[size] = _open_parts(page)
        parts, corners = self._parts[size]
        page.update(parts + corners[self._looked % len(corners)] if corners else parts)  # (one box at a time: that takes longer)

    def settle(self):
        """The land as it was before it began to change, or as it's about to be."""
        whole = STAY_SECONDS + CHANGE_SECONDS
        self._time = (self._time + CHANGE_SECONDS / 2) // whole * whole
        _sway["moment"] = self._time // whole % map_lines.SHAPES
        _grounds.clear()


def set_sway(on):
    """Whether the lines behind the pages move."""
    _sway["on"] = on
    if _sway["mover"] is None:
        _sway["mover"] = _Sway()
    _sway["mover"].follow()
    if not on:
        _sway["mover"].settle()
    for page in _swaying:
        page.update()


def ground_resized(widget):
    """A page with that background got another size: drawing it anew waits until that's over."""
    if not widget.isVisible():
        return
    timer = _resizing.get(widget)
    if timer is None:
        timer = _resizing[widget] = QTimer(widget, singleShot=True, interval=120)

        def over():
            _resizing.pop(widget, None)
            timer.deleteLater()
            widget.update()

        timer.timeout.connect(over)
    timer.start()


class Page(QWidget):
    """A page, in the page's colour and with the lines of a map behind what's on it."""

    covers = True  # (nothing behind it shows: see widgets._Film)
    _grids = ()

    def plain_under(self, grid):
        """Without the lines while this grid fills the page: they'd hardly be seen in its gaps, and it scrolls quicker."""
        self._grids = (*self._grids, grid)
        grid.verticalScrollBar().rangeChanged.connect(lambda _least, _most: self.update())

    def paintEvent(self, event):
        p = QPainter(self)
        if any(grid.isVisible() and grid.verticalScrollBar().maximum() > 0 for grid in self._grids):
            _swaying.discard(self)
            p.fillRect(event.rect(), QColor(PAGE))
        else:
            draw_ground(self, p, event.rect())
        p.end()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        ground_resized(self)


def close_button(close):
    """The ✕ at the top of a popup."""
    button = QPushButton("✕")
    button.setObjectName("LkPopupClose")
    button.setFixedSize(32, 32)
    button.setCursor(Qt.PointingHandCursor)
    button.setToolTip("Close (Esc)")
    button.setAccessibleName("Close")
    button.clicked.connect(close)
    return button


class Elided(QLabel):
    """One line of text, cut short with "…" to fit its width instead of widening what it's in (all of it on hover)."""

    def __init__(self, text="", name="LkBody"):
        super().__init__()
        self.setObjectName(name)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.setMinimumWidth(16)
        self._full, self._size = "", None
        self.set_full(text)

    SNUG = {"LkBody": (13, 12, False), "LkStrong": (14, 12, True), "LkTitle": (14, 12, True)}  # size, when it's tight, bold

    def _metrics(self, snug=False):
        """How its words are measured: as they usually are, or (snug) in the smaller size they get rather than being cut."""
        if self._size:
            return QFontMetrics(font(max(12, self._size - 3) if snug else self._size, self.objectName() != "LkBody"))
        if self.objectName() not in self.SNUG:
            return self.fontMetrics()
        usual, tight, bold = self.SNUG[self.objectName()]
        return QFontMetrics(font(tight if snug else usual, bold))

    def set_full(self, text):
        self._full = text
        self._fit()

    def set_size(self, pixels):
        """Another size than its kind of text has (None: that one again); still smaller when it's tight."""
        if pixels != self._size:
            self._size = pixels
            if not pixels:
                self.setStyleSheet("")
            self._fit()

    def _fit(self):
        room, metrics = max(8, self.width()), self._metrics()
        snug = bool(self._size or self.objectName() in self.SNUG) and metrics.horizontalAdvance(self._full) > room
        if snug != bool(self.property("snug")):
            self.setProperty("snug", snug)
            self.style().unpolish(self)
            self.style().polish(self)
        if self._size:
            sheet = f"font-size: {max(12, self._size - 3) if snug else self._size}px"
            if sheet != self.styleSheet():
                self.setStyleSheet(sheet)
        shown = (self._metrics(snug) if snug else metrics).elidedText(self._full, Qt.ElideRight, room)
        self.setText(shown)
        self.setToolTip(self._full if shown != self._full else "")

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit()

    def sizeHint(self):  # (its full text's width, so a row can share its room fairly)
        hint = super().sizeHint()
        return QSize(self._metrics().horizontalAdvance(self._full) + 2, hint.height())


def font(pixels, bold=False):
    """The app's font, for text drawn in code."""
    out = QFont([theme.FONT, theme.STANDARD_FONT])
    out.setPixelSize(pixels)
    out.setWeight(QFont.DemiBold if bold else QFont.Normal)
    return theme.spaced(out)


class Rule(QWidget):
    """A thin line across."""

    def __init__(self, color=None):
        super().__init__()
        self._color = color or LINE
        self.setFixedHeight(1 if self.devicePixelRatioF() >= 1 else 2)  # (one could fall between the screen's pixels)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.fillRect(hairline(p, 0, self.width()), QColor(self._color))
        p.end()


# ---------- shapes and pictures ----------
def rounded(rect, tl=0, tr=0, br=0, bl=0):
    """A QPainterPath of rect with each corner rounded by its own radius."""
    path = QPainterPath()
    x0, y0, x1, y1 = rect.left(), rect.top(), rect.right(), rect.bottom()
    path.moveTo(x0 + tl, y0)
    path.lineTo(x1 - tr, y0)
    if tr:
        path.arcTo(QRectF(x1 - 2 * tr, y0, 2 * tr, 2 * tr), 90, -90)
    path.lineTo(x1, y1 - br)
    if br:
        path.arcTo(QRectF(x1 - 2 * br, y1 - 2 * br, 2 * br, 2 * br), 0, -90)
    path.lineTo(x0 + bl, y1)
    if bl:
        path.arcTo(QRectF(x0, y1 - 2 * bl, 2 * bl, 2 * bl), 270, -90)
    path.lineTo(x0, y0 + tl)
    if tl:
        path.arcTo(QRectF(x0, y0, 2 * tl, 2 * tl), 180, -90)
    path.closeSubpath()
    return path


def chevron(p, x, y, way="down", color=None, size=4.5, width=1.6):
    """A small arrow, drawn at its middle."""
    s = size
    points = {"down": ((-s, -s / 2), (0, s / 2), (s, -s / 2)), "up": ((-s, s / 2), (0, -s / 2), (s, s / 2)),
              "right": ((-s / 2, -s), (s / 2, 0), (-s / 2, s)), "left": ((s / 2, -s), (-s / 2, 0), (s / 2, s))}[way]
    p.setPen(QPen(QColor(color or SOFT), width, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.setBrush(Qt.NoBrush)
    p.drawPolyline(QPolygonF([QPointF(x + dx, y + dy) for dx, dy in points]))


_glyphs = {}  # (element, pixels, colour) -> its symbol


@lru_cache(maxsize=None)
def _element_shape(element):
    """An element's symbol, 512 pixels across, as how solid it is."""
    grey = QImage.fromData(base64.b64decode(SYMBOLS[element]), "PNG").convertToFormat(QImage.Format_Grayscale8)
    return QImage(bytes(grey.constBits()), grey.width(), grey.height(), grey.bytesPerLine(), QImage.Format_Alpha8).copy()


def element_symbol(element, pixels, callback, color=None):
    """callback(pixmap): the element's symbol, in a colour that shows on its tint (or this one)."""
    color = color or (mix(colour(element), "#ffffff", 0.2) if DARK else TEXT)
    key = (element, pixels, color)
    if key not in _glyphs:
        shape = _element_shape(element)
        out = QImage(shape.size(), QImage.Format_ARGB32_Premultiplied)
        out.fill(QColor(color))
        p = QPainter(out)
        p.setCompositionMode(QPainter.CompositionMode_DestinationIn)
        p.drawImage(0, 0, shape)
        p.end()
        _glyphs[key] = QPixmap.fromImage(out.scaled(pixels, pixels, Qt.KeepAspectRatio, Qt.SmoothTransformation))
    callback(_glyphs[key])


_tiles = {}  # what a small picture was drawn from -> it
TILES_KEPT = 400  # (up to 80 KB each)


def tile_pixmap(pm, size, radius=9, back=None, ratio=2.0, whole=False):
    if size > 80:
        return _tile_pixmap(pm, size, radius, back, ratio, whole)
    key = pm.cacheKey() if pm is not None else None, size, radius, back, ratio, whole
    if key not in _tiles:
        if len(_tiles) >= TILES_KEPT:
            del _tiles[next(iter(_tiles))]
        _tiles[key] = _tile_pixmap(pm, size, radius, back, ratio, whole)
    return QPixmap(_tiles[key])  # (a copy: some draw on theirs)


def _tile_pixmap(pm, size, radius, back, ratio, whole):
    """A picture on a rounded square (portraits; whole=True: weapons and artifacts, not cropped). back: a colour,
    or the two a gradient goes between (as standard, a portrait's)."""
    full = round(size * ratio)
    out = QPixmap(full, full)
    out.fill(Qt.transparent)
    p = painter(out)
    r = radius * ratio
    p.setClipPath(rounded(QRectF(0, 0, full, full), r, r, r, r))
    back = back or PICTURE
    if isinstance(back, tuple):
        gradient = QLinearGradient(0, 0, 0, full)
        gradient.setColorAt(0, QColor(back[0]))
        gradient.setColorAt(1, QColor(back[1]))
        p.fillRect(0, 0, full, full, gradient)
    else:
        p.fillRect(0, 0, full, full, QColor(back))
    if pm is not None:
        scaled = pm.scaled(full, full, Qt.KeepAspectRatio if whole else Qt.KeepAspectRatioByExpanding,
                           Qt.SmoothTransformation)
        p.drawPixmap((full - scaled.width()) // 2, (full - scaled.height()) // 2, scaled)
    p.end()
    out.setDevicePixelRatio(ratio)
    return out


class Picture(QLabel):
    """A game picture from its address on a rounded square."""

    def __init__(self, url=None, size=40, radius=9, back=None, whole=False):
        super().__init__()
        self.setFixedSize(size, size)
        self._look = (size, radius, back)
        self._whole = whole
        self._url = None
        self.set_url(url)

    def set_back(self, back):
        """What it's on, from the next picture."""
        self._look = (*self._look[:2], back)

    def set_url(self, url):
        self._url = url
        self._filled = False
        if url:
            gamedata.load_pixmap(url, lambda pm, url=url: self._loaded(url, pm))
        if not self._filled:  # an empty tile until it's in
            size, radius, back = self._look
            self.setPixmap(tile_pixmap(None, size, radius, back))

    def _loaded(self, url, pm):
        if url == self._url and pm is not None:
            self._filled = True
            size, radius, back = self._look
            self.setPixmap(tile_pixmap(pm, size, radius, back, whole=self._whole))

    def paintEvent(self, _event):
        p = painter(self)
        put(p, self.rect(), self.pixmap())
        p.end()


# ---------- widgets ----------
class _ListRows(QStyledItemDelegate):
    """The rows of a dropdown's list; the one picked now is in the highlight colour."""

    def __init__(self, box, centred):
        super().__init__(box)
        self._box, self._centred = box, centred

    def sizeHint(self, _option, index):
        width = QFontMetrics(font(13, bold=True)).horizontalAdvance(str(index.data()))
        return QSize(width + (24 if self._centred else 36), 28 if self._centred else 32)

    def paint(self, p, option, index):
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        if option.state & QStyle.State_Selected:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(TILE))
            box(p, QRectF(option.rect).adjusted(0, 1, 0, -1), 9)
        p.setPen(QColor(HIGHLIGHT if index.row() == self._box.currentIndex() else TEXT))
        p.setFont(font(13, bold=True))
        p.drawText(option.rect if self._centred else option.rect.adjusted(12, 0, -8, 0),
                   Qt.AlignCenter if self._centred else Qt.AlignVCenter, str(index.data()))
        p.restore()


def round_list(box, centred=False):
    """Give a dropdown's list rounded corners and our rows."""
    box.setItemDelegate(_ListRows(box, centred))
    holder = box.view().window()
    if holder is not box and holder is not box.window():
        holder.setWindowFlags(Qt.Popup | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint)
        holder.setAttribute(Qt.WA_TranslucentBackground)


def menu(parent, danger=False):
    """A right-click or level menu. danger: what's in it removes something."""
    out = QMenu(parent)
    out.setObjectName("LkMenu")
    out.setProperty("danger", "true" if danger else "false")
    out.setWindowFlags(out.windowFlags() | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint)
    out.setAttribute(Qt.WA_TranslucentBackground)
    return out


class Combo(QComboBox):
    """A dropdown with an arrow (the app's others have none)."""

    def __init__(self):
        super().__init__()
        self.setObjectName("LkCombo")
        self.setCursor(Qt.PointingHandCursor)
        round_list(self)

    def paintEvent(self, event):
        super().paintEvent(event)
        p = painter(self, smooth=False)
        chevron(p, self.width() - 18, self.height() / 2, "down", TEXT)
        p.end()


class FileTabs(QWidget):
    """File tabs over a panel: the open one takes the panel's colour and joins it. The first stands on the panel's
    top-left corner, open or not, so give the panel UNDER for its corners: that one stays square. Where the tabs can fill the
    whole row, join() the panel: its other top corner is square too while the last one stands on it."""

    picked = Signal(int)
    GAP, HEIGHT, LOWER, PAD = 4, 34, 4, 26  # the closed ones start LOWER down
    UNDER = (0, 12, 12, 12)

    def __init__(self):
        super().__init__()
        self.setFixedHeight(self.HEIGHT)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.TabFocus)
        self._texts, self._current, self._color, self._hover = [], 0, CARD, None
        self._panel = None

    def set_tabs(self, texts, current, color):
        self._texts, self._current, self._color = texts, current, color
        self.setAccessibleName(texts[current] if texts else "")
        self.update()
        self._meet()

    def join(self, panel):
        """The panel under them, for its corners to go with where the tabs end."""
        self._panel = panel
        self._meet()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._meet()

    def _meet(self):
        if self._panel is not None:
            left, right, *lower = self.UNDER
            end = max((area.right() for area in self._areas()), default=0)
            self._panel.set_look(self._panel.color, (left, 0 if end > self.width() - right else right, *lower))

    def _areas(self):
        metrics = QFontMetrics(font(13, bold=True))
        widths = [metrics.horizontalAdvance(t) + 2 * self.PAD for t in self._texts]
        room = self.width() - self.GAP * (len(widths) - 1)
        if sum(widths) > room:  # (a narrow window: less air around the words)
            spare = max(0, room - sum(w - 2 * self.PAD for w in widths))
            widths = [w - 2 * self.PAD + spare / len(widths) for w in widths]
        out, x = [], 0
        for n, wide in enumerate(widths):
            top = 0 if n == self._current else self.LOWER
            out.append(QRectF(x, top, wide, self.HEIGHT - top))
            x += wide + self.GAP
        return out

    def _at(self, pos):
        return next((n for n, area in enumerate(self._areas()) if area.contains(pos)), None)

    def mousePressEvent(self, event):
        n = self._at(event.position())
        if n is not None and event.button() == Qt.LeftButton:
            self.picked.emit(n)

    def mouseMoveEvent(self, event):
        n = self._at(event.position())
        self.setCursor(Qt.PointingHandCursor if n is not None and len(self._texts) > 1 else Qt.ArrowCursor)
        if n != self._hover:
            self._hover = n
            self.update()

    def leaveEvent(self, _event):
        self._hover = None
        self.update()

    def keyPressEvent(self, event):
        step = {Qt.Key_Left: -1, Qt.Key_Right: 1}.get(event.key())
        if step is None or not self._texts:
            super().keyPressEvent(event)
        else:
            self.picked.emit((self._current + step) % len(self._texts))

    def paintEvent(self, _event):
        p = painter(self, smooth=False)
        p.setFont(font(13, bold=True))
        for n, area in enumerate(self._areas()):
            if area.isEmpty():  # (slid out of view)
                continue
            current = n == self._current
            fill = self._color if current else mix(TILE, SOFT, 0.15) if n == self._hover else TILE
            # (on past the lower edge: that can come partway into a pixel of the screen, which would show as a line)
            p.fillPath(rounded(snap(p, area).adjusted(0, 0, 0, 4), 12, 12), QColor(fill))
            if current and self.hasFocus():
                p.setPen(QPen(QColor(HIGHLIGHT), 1.5))
                p.drawPath(rounded(area.adjusted(2, 2, -2, 4), 10, 10))
            p.setPen(QColor(TEXT if current else SOFT))
            p.drawText(area, Qt.AlignCenter, self._words(n, area))
        p.end()

    def _words(self, n, _area):
        return self._texts[n]


class TabArrow(QAbstractButton):
    """The arrow that slides a row of tabs along."""

    SIZE = 28

    def __init__(self, parent, step):
        super().__init__(parent)
        self._step = step
        self.setFixedSize(self.SIZE, self.SIZE)
        self.setFocusPolicy(Qt.NoFocus)  # (the arrow keys go through the tabs)
        self.setAttribute(Qt.WA_Hover)

    def paintEvent(self, _event):
        p = painter(self, smooth=False)
        on = self.isEnabled()
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(mix(TILE, SOFT, 0.15) if on and self.underMouse() else TILE if on else mix(TILE, PAGE, 0.55)))
        box(p, snap(p, self.rect()), 9)
        pen = QPen(QColor(HIGHLIGHT if on else mix(SOFT, PAGE, 0.65)), 2)
        pen.setCapStyle(Qt.RoundCap)
        pen.setJoinStyle(Qt.RoundJoin)
        p.setPen(pen)
        middle, d = self.SIZE / 2, 2.5 * self._step
        p.drawPolyline([QPointF(middle - d, middle - 5), QPointF(middle + d, middle), QPointF(middle - d, middle + 5)])
        p.end()


class SlidingTabs(FileTabs):
    """File tabs that keep their size however many there are. When they don't all fit, two arrows at the end of the row slide
    it along; only whole tabs show, never one over another."""

    WIDEST = 300  # a longer name is cut short, keeping its count

    def __init__(self):
        super().__init__()
        self._first = 0  # the first one in view
        self.back, self.forward = TabArrow(self, -1), TabArrow(self, 1)
        self.back.clicked.connect(lambda: self._reveal(self._first - 1))
        self.forward.clicked.connect(lambda: self._reveal(self._view()[-1] + 1))

    def set_tabs(self, texts, current, color):
        super().set_tabs(texts, current, color)
        self._reveal(current)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._first = 0
        self._reveal(self._current)

    def _widths(self):
        metrics = QFontMetrics(font(13, bold=True))
        return [min(metrics.horizontalAdvance(t) + 2 * self.PAD, self.WIDEST) for t in self._texts]

    def _needs(self, widths):
        return sum(widths) + self.GAP * (len(widths) - 1)

    def _room(self):
        """(the width for tabs, whether the arrows are needed)"""
        slides = self._needs(self._widths()) > self.width()
        return self.width() - (2 * TabArrow.SIZE + 4 + 12 if slides else 0), slides

    def _view(self):
        """The tabs in view, by number."""
        room, widths = self._room()[0], self._widths()
        out = [n for n in range(self._first, len(widths)) if self._needs(widths[self._first:n + 1]) <= room]
        return out or [self._first]

    def _reveal(self, n):
        """Slide as little as it takes to show that one whole."""
        if not self._texts:
            return
        n = max(0, min(n, len(self._texts) - 1))
        room, slides = self._room()
        widths = self._widths()
        last = next((f for f in range(len(widths)) if self._needs(widths[f:]) <= room), len(widths) - 1)
        self._first = min(self._first, n, last)  # (no further than the last one in view)
        while n not in self._view():
            self._first += 1
        view = self._view()
        for button, there, side, x in ((self.back, view[0], "left", 2 * TabArrow.SIZE + 4),
                                       (self.forward, len(widths) - 1 - view[-1], "right", TabArrow.SIZE)):
            button.setVisible(slides)
            button.setEnabled(there > 0)
            button.setCursor(Qt.PointingHandCursor if there else Qt.ArrowCursor)
            button.setToolTip(f"{there} more to the {side}" if there else "")
            button.setAccessibleName(f"Show tabs to the {side}")
            button.move(self.width() - x, 1)
        self._hover = None
        self.update()
        self._meet()

    def _areas(self):
        view, widths, out, x = self._view(), self._widths(), [], 0
        for n, wide in enumerate(widths):
            if n not in view:
                out.append(QRectF())
                continue
            top = 0 if n == self._current else self.LOWER
            wide = min(wide, self._room()[0])
            out.append(QRectF(x, top, wide, self.HEIGHT - top))
            x += wide + self.GAP
        return out

    def _words(self, n, area):
        metrics, text = QFontMetrics(font(13, bold=True)), self._texts[n]
        room = int(area.width()) - 32
        if metrics.horizontalAdvance(text) <= room:
            return text
        name, _, count = text.rpartition(" (")
        return metrics.elidedText(name, Qt.ElideRight, room - metrics.horizontalAdvance(" (" + count)) + " (" + count

    def mouseMoveEvent(self, event):
        super().mouseMoveEvent(event)
        n = self._hover
        self.setToolTip(self._texts[n] if n is not None and self._words(n, self._areas()[n]) != self._texts[n] else "")


class SnugTabs(SlidingTabs):
    """Sliding tabs that first move closer: with less air around their words they may all fit, and the arrows only come when
    there'd be too little."""

    LEAST = 9  # the air at each side of a word, before they slide
    EASY = 18  # and once they do

    def _widths(self):
        metrics = QFontMetrics(font(13, bold=True))
        words = [metrics.horizontalAdvance(t) for t in self._texts]
        spare = self.width() - self.GAP * (len(words) - 1) - sum(words)
        air = min(self.PAD, spare / (2 * max(1, len(words))) - 0.001)  # (a hair less, for the sum to fit)
        return [w + 2 * (air if air >= self.LEAST else self.EASY) for w in words]

    def _words(self, n, _area):
        return self._texts[n]


class Segments(QFrame):
    """A few choices side by side, one picked."""

    picked = Signal(str)

    def __init__(self, options, current):
        """options: [(key, text, tooltip)]."""
        super().__init__()
        self.setObjectName("LkSegments")
        row = hbox(self, (4, 4, 4, 4), 2)
        self._group = QButtonGroup(self)
        self.buttons = {}
        for key, text, tip in options:
            button = QPushButton(text)
            button.setObjectName("LkSegment")
            button.setCheckable(True)
            button.setChecked(key == current)
            button.setCursor(Qt.PointingHandCursor)
            button.setToolTip(tip)
            button.clicked.connect(lambda _=False, k=key: self.picked.emit(k))
            self._group.addButton(button)
            self.buttons[key] = button
            row.addWidget(button)


class LevelBox(QComboBox):
    """A small rounded level picker: just its number, in the highlight colour when a constellation raises it."""

    def __init__(self, items, index, tooltip, back=None):
        super().__init__()
        self.setObjectName("LkLevel")
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(31)
        self.setMinimumWidth(27)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.setModel(QStringListModel(items, self))  # (much quicker than adding them)
        self.setMaxVisibleItems(len(items))  # the whole list without scrolling
        self._rounded = False
        self.setCurrentIndex(index)
        self.setToolTip(tooltip)
        self._back = back or CARD

    def showPopup(self):
        if not self._rounded:  # (not before: a run has sixteen of these, and hardly any is ever opened)
            self._rounded = True
            round_list(self, centred=True)
            self.view().setMinimumWidth(64)
        super().showPopup()

    def wheelEvent(self, event):  # (scrolling the page never changes a level)
        event.ignore()

    def paintEvent(self, _event):
        p = painter(self, smooth=False)
        active = self.hasFocus() or self.underMouse()
        p.setPen(QPen(QColor(HIGHLIGHT if active else LINE), 1))
        p.setBrush(QColor(self._back))
        box(p, snap(p, self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 9)
        write(p, font(13, bold=True), HIGHLIGHT if self.property("boosted") == "true" else TEXT,
              self.rect(), Qt.AlignCenter, self.currentText())
        p.end()


class DateBox(QDateEdit):
    """A date with an arrow; clicking it opens the app's calendar (widgets.themed_calendar)."""

    def __init__(self, day):
        super().__init__(day)
        self.setObjectName("LkInput")
        self.setDisplayFormat("MMM d, yyyy")
        self.lineEdit().setTextMargins(11, 0, 0, 0)

    def wheelEvent(self, event):
        event.ignore()

    def paintEvent(self, event):
        super().paintEvent(event)
        p = painter(self, smooth=False)
        chevron(p, self.width() - 17, self.height() / 2, "down", TEXT)
        p.end()


class GearTile(QAbstractButton):
    """A weapon or artifact set on a rounded tile, to click and change ("+" when there's none; two sets are
    split corner to corner). Its tooltip shows at once."""

    def __init__(self, size=34):
        super().__init__()
        self.setFixedSize(size, size)
        self.setCursor(Qt.PointingHandCursor)
        self._urls, self._pictures = [], {}

    def set_urls(self, urls):
        self._urls = list(urls)
        for url in self._urls:
            gamedata.load_pixmap(url, lambda pm, url=url: self._loaded(url, pm))
        self.update()

    def _loaded(self, url, pm):
        if pm is not None:
            self._pictures[url] = pm
            self.update()

    def enterEvent(self, event):
        super().enterEvent(event)
        self.update()
        if self.toolTip():
            QToolTip.showText(event.globalPosition().toPoint(), self.toolTip(), self)

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self.update()
        QToolTip.hideText()

    def paintEvent(self, _event):
        p = painter(self)
        area = snap(p, self.rect()).adjusted(1, 1, -1, -1)
        shape = rounded(area, 9, 9, 9, 9)
        p.fillPath(shape, QColor(CARD if not self._urls else INSET if DARK else TILE))
        for n, url in enumerate(self._urls):
            pm = self._pictures.get(url)
            if pm is None:
                continue
            corner = QPainterPath()
            points = [area.topRight(), area.bottomLeft(), area.bottomRight() if n else area.topLeft()]
            corner.addPolygon(QPolygonF(points))
            corner.closeSubpath()
            p.setClipPath(shape.intersected(corner) if len(self._urls) > 1 else shape)
            ratio = self.devicePixelRatioF()
            fitted = pm.scaled(area.size().toSize() * ratio, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            w, h = fitted.width() / ratio, fitted.height() / ratio
            put(p, QRectF(area.center().x() - w / 2, area.center().y() - h / 2, w, h), fitted)
        p.setClipping(False)
        if len(self._urls) > 1:
            p.setPen(QPen(QColor(SOFT), 1))
            p.drawLine(area.topRight(), area.bottomLeft())
        if not self._urls:
            p.setPen(QPen(QColor(LINE), 1))
            p.drawPath(shape)
            write(p, font(19, bold=True), HIGHLIGHT if self.underMouse() or self.hasFocus() else SOFT,
                  self.rect(), Qt.AlignCenter, "+")
        if self.underMouse() or self.hasFocus():
            p.setPen(QPen(QColor(HIGHLIGHT), 1.5))
            p.drawPath(shape)
        p.end()


class Panel(QFrame):
    """A rounded box in one colour."""

    SOLID = True  # (the page's background doesn't show through it)

    def __init__(self, color, radius=12, corners=None):
        super().__init__()
        self.color = color
        self._corners = corners or (radius,) * 4

    def set_look(self, color, corners):
        self.color, self._corners = color, corners
        self.update()

    def paintEvent(self, _event):
        p = painter(self, smooth=False)
        p.fillPath(rounded(snap(p, snap(p, self.rect())), *self._corners), QColor(self.color))
        p.end()
