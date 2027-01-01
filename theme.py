"""Light / dark mode and the element colour themes.

The app's styles are written once, in greys with Prydwen's blue. Every stylesheet and coloured label goes
through css() here, which turns that palette into the chosen one:

- the greys become the graphite surfaces of the dark look or the white ones of the light look (SURFACES), and in
  the light look bright colours get a little darker so they stay readable;
- the blue accent becomes the theme's colour (crimson by default, royal blue in the light look), and blue
  text the theme's highlight (amber by default).

The redesigned pages take their colours from look.py, which is built on the same palette.

The look is set once at startup (configure(), before the pages are built); Settings restarts the app to
change it. Colours drawn in code go through color().
"""

import colorsys
import json
import re
import sqlite3
from functools import lru_cache

MODES = ("dark", "light")
THEMES = ["default", "PYRO", "HYDRO", "DENDRO", "ELECTRO", "ANEMO", "CRYO", "GEO",
          "FURINA", "MAVUIKA", "MONA", "KEQING"]
THEME_NAMES = {"default": "Default", "PYRO": "Pyro", "HYDRO": "Hydro", "DENDRO": "Dendro",
               "ELECTRO": "Electro", "ANEMO": "Anemo", "CRYO": "Cryo", "GEO": "Geo",
               "FURINA": "Furina", "MAVUIKA": "Mavuika", "MONA": "Mona", "KEQING": "Keqing"}
ELEMENT_ACCENTS = {
    "PYRO": (239, 122, 53),
    "HYDRO": (76, 194, 241),
    "DENDRO": (165, 200, 59),
    "ELECTRO": (176, 143, 194),
    "ANEMO": (116, 194, 168),
    "CRYO": (159, 214, 227),
    "GEO": (250, 182, 50),
    # characters: their outfit's main colour
    "FURINA": (70, 112, 224),  # the royal blue of her coat
    "MAVUIKA": (232, 70, 48),  # her fiery red
    "MONA": (112, 92, 232),  # the astral indigo of her hat and stars
    "KEQING": (182, 122, 236),  # her lilac
}
BLUE = (0, 158, 236)  # the accent the styles are written with
_BLUES = {BLUE, (26, 170, 240)}  # it and its hover shade
LIGHT_BLUE = (108, 198, 245)  # the accent's light shade (text on a faint accent background: Home's tags)
# "Default" theme: its accent, and the highlight for links, picks and what needs attention
DEFAULT_ACCENTS = {"dark": (204, 50, 76), "light": (66, 87, 196)}
DEFAULT_HIGHLIGHTS = {"dark": (246, 158, 28), "light": (66, 87, 196)}
# the greys the styles are written with -> the surfaces of each look
SURFACES = {
    "dark": {(35, 36, 42): (22, 22, 23),  # the page
             (28, 29, 33): (27, 27, 29),  # bars and panels
             (28, 29, 34): (35, 35, 38), (28, 29, 35): (35, 35, 38),  # cards
             (44, 45, 51): (49, 49, 53),  # buttons
             (51, 52, 58): (56, 56, 61), (55, 58, 67): (56, 56, 61), (48, 50, 60): (56, 56, 61),  # borders
             (58, 61, 70): (76, 76, 82)},  # scrollbars, slider tracks
    "light": {(35, 36, 42): (255, 255, 255),
              (28, 29, 33): (247, 249, 253),
              (28, 29, 34): (247, 249, 253), (28, 29, 35): (247, 249, 253),
              (44, 45, 51): (237, 240, 251),
              (51, 52, 58): (221, 226, 241), (55, 58, 67): (221, 226, 241), (48, 50, 60): (221, 226, 241),
              (58, 61, 70): (201, 208, 230),
              (12, 13, 16): (228, 232, 246), (14, 15, 18): (228, 232, 246),
              (255, 255, 255): (31, 42, 90)},  # text
}
READABLE = 5.5  # the least contrast of coloured text (4.5 is the usual minimum)
NAVY_HUE = 0.64  # the hue every other grey takes, and how much of it
TINT = {"dark": 0.03, "light": 0.24}

FONT = "Segoe UI Variable Text"  # the app's, everywhere (it comes with Windows 11)
SIZES = (0.8, 0.9, 1.0, 1.1, 1.2, 1.3)  # how large everything can be shown (Settings' App scaling), besides "auto"
DRAWN_FOR = 2048, 1152  # the screen the app is laid out for: 2560 x 1440 at Windows' 125%
AUTO_LEAST = 0.85  # "auto" goes no smaller, for the words to stay readable
LEAST_WINDOW = 1100, 700  # the least a window takes, at size 1
STANDARD_FONT = "Segoe UI"  # in its place on Windows 10

_state = {"mode": "dark", "theme": "default", "size": 1.0, "picked": "auto"}
_accent = BLUE
_accent_light = LIGHT_BLUE
_on_accent = (255, 255, 255)

_COLOR = re.compile(r"#[0-9a-fA-F]{6}\b|rgba?\(\s*\d+\s*,\s*\d+\s*,\s*\d+\s*(?:,\s*[\d.]+\s*)?\)")


def configure(mode="dark", theme="default"):
    """Choose the look: its accent, the accent's highlight shade and the text colour on the accent."""
    global _accent, _accent_light, _on_accent
    _state["mode"] = mode if mode in MODES else "dark"
    _state["theme"] = theme if theme in THEMES else "default"
    base = ELEMENT_ACCENTS.get(_state["theme"], DEFAULT_ACCENTS[_state["mode"]])
    h, l, s = colorsys.rgb_to_hls(*(c / 255 for c in base))
    if _state["mode"] == "light" and l > 0.5 and _state["theme"] != "default":
        l = 0.42  # a deeper accent on the light background
    _accent = tuple(round(c * 255) for c in colorsys.hls_to_rgb(h, l, s))
    pale = _luminance(_accent) > 0.55
    if pale and _state["mode"] == "light":  # (deep enough for its buttons to stand out from the page)
        _accent = _until(_accent, (255, 255, 255), 3.2)
    # white text on it has to be readable: a deeper accent where it isn't (a pale one gets dark text)
    if not pale:
        _accent = _until(_accent, (255, 255, 255), 5.0)
        h, l, s = colorsys.rgb_to_hls(*(c / 255 for c in _accent))
    # its light shade: lighter on the dark background, the accent itself on the light one
    light = l if _state["mode"] == "light" else max(l, 0.69)
    _accent_light = tuple(round(c * 255) for c in colorsys.hls_to_rgb(h, light, s))
    if _state["theme"] == "default":
        _accent_light = DEFAULT_HIGHLIGHTS[_state["mode"]]
    _accent_light = _until(_accent_light, SURFACES[_state["mode"]][(44, 45, 51)], READABLE)  # (on a button: its hardest place)
    # text on accent-coloured buttons: white, or dark on a pale accent
    _on_accent = (21, 23, 28) if pale else (255, 255, 255)
    css.cache_clear()


def contrast(a, b):
    """How far apart two colours (r, g, b) are to the eye: 1 (the same) to 21 (black on white)."""
    low, high = sorted(_brightness(*(c / 255 for c in x)) for x in (a, b))
    return (high + 0.05) / (low + 0.05)


def _until(color, against, wanted):
    """A colour, as much deeper or lighter as it takes to be read against another. It keeps its hue."""
    h, l, s = colorsys.rgb_to_hls(*(c / 255 for c in color))
    step = 0.005 if _brightness(*(c / 255 for c in against)) < 0.18 else -0.005
    while contrast(color, against) < wanted and 0 < l + step < 1:
        l += step
        color = tuple(round(c * 255) for c in colorsys.hls_to_rgb(h, l, s))
    return color


def load(db_path):
    """Read the saved look from the database (before any Qt module is imported)."""
    saved = {}
    try:
        conn = sqlite3.connect(db_path)
        for key, value in conn.execute("SELECT key, value FROM settings WHERE key IN ('appearance', 'theme', 'size', 'scale')"):
            saved[key] = json.loads(value)
        conn.close()
    except (sqlite3.Error, ValueError):
        pass  # first launch, or no settings yet
    # ("size" is from before there was "auto": its 1.0 was saved with any change of the look, so it says nothing)
    picked = saved.get("scale", saved.get("size"))
    _state["picked"] = picked if picked in SIZES and ("scale" in saved or picked != 1) else "auto"
    configure(saved.get("appearance", "dark"), saved.get("theme", "default"))


def size():
    """How large everything is shown: 1 is the standard size."""
    return _state["size"]


def picked_size():
    """What's picked in Settings: one of SIZES, or "auto"."""
    return _state["picked"]


def auto_size(width, height, dots=1):
    """The size that gives everything the share it has of the screen it's drawn for, on a smaller one with this much room.
    1920 x 1080 at 100%: 0.9375. dots: Windows' scale there. The two together come to sixteenths, for a few pixels of the app to
    be a whole number of the screen's (smooth scrolling needs that)."""
    share = min(width / DRAWN_FOR[0], height / DRAWN_FOR[1])
    return 1.0 if share >= 1 else min(1.0, round(max(AUTO_LEAST, share) * dots * 16) / 16 / dots)


def sizes_for(width, height):
    """The sizes at which a window still fits a screen with this much room (as it is at size 1)."""
    return [size for size in SIZES if size <= 1 or width / size >= LEAST_WINDOW[0] and height / size >= LEAST_WINDOW[1]]


def apply_size():
    """Show everything at the chosen size, or the largest that fits this screen. Before the QApplication is made: Qt reads it then."""
    import ctypes
    import os
    from ctypes import wintypes

    try:
        user32 = ctypes.WinDLL("user32")
        user32.SetThreadDpiAwarenessContext.argtypes, user32.SetThreadDpiAwarenessContext.restype = [ctypes.c_void_p], ctypes.c_void_p
        before = user32.SetThreadDpiAwarenessContext(-4)  # (to be told the screen's own pixels)
        room = wintypes.RECT()
        user32.SystemParametersInfoW(0x30, 0, ctypes.byref(room), 0)  # (the screen without the taskbar)
        dots = user32.GetDpiForSystem() / 96
        fitting = sizes_for((room.right - room.left) / dots, (room.bottom - room.top) / dots)
        auto = auto_size(*(user32.GetSystemMetrics(n) / dots for n in (0, 1)), dots)  # (the whole screen)
        user32.SetThreadDpiAwarenessContext(before)
    except (AttributeError, OSError):
        fitting, auto = list(SIZES), 1.0
    picked = _state["picked"]
    _state["size"] = auto if picked == "auto" else max(size for size in fitting if size <= picked)
    if _state["size"] != 1:
        os.environ["QT_SCALE_FACTOR"], os.environ["RECORD_BOOK_SIZE"] = (str(_state["size"]),) * 2
    elif os.environ.pop("RECORD_BOOK_SIZE", None):  # (started again by a copy of another size)
        os.environ.pop("QT_SCALE_FACTOR", None)


def spaced(font):
    """The font with its letters evenly apart where a pixel of the app is less than one of the screen's: there, Windows would put
    each on a whole one of the app's."""
    from PySide6.QtGui import QGuiApplication

    screen = QGuiApplication.primaryScreen()
    if screen is not None and screen.devicePixelRatio() < 1:
        font.setHintingPreference(font.HintingPreference.PreferNoHinting)
    return font


def mode():
    return _state["mode"]


def theme():
    return _state["theme"]


def _luminance(rgb):
    return 0.299 * rgb[0] / 255 + 0.587 * rgb[1] / 255 + 0.114 * rgb[2] / 255


def _brightness(r, g, b):
    """How bright a colour looks (0-1), from its parts (0-1): on white, text above about 0.25 is hard to read."""
    linear = [c / 12.92 if c <= 0.04 else ((c + 0.055) / 1.055) ** 2.4 for c in (r, g, b)]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def _transform(r, g, b):
    if (r, g, b) in _BLUES:
        return _accent
    if (r, g, b) == LIGHT_BLUE:
        return _accent_light
    if (r, g, b) in SURFACES[_state["mode"]]:
        return SURFACES[_state["mode"]][(r, g, b)]
    h, l, s = colorsys.rgb_to_hls(r / 255, g / 255, b / 255)
    light = _state["mode"] == "light"
    neutral = s < 0.22 or l < 0.06 or l > 0.94
    if neutral:
        if 0.04 < l < 0.9:
            h, s = NAVY_HUE, TINT[_state["mode"]]
        if light:
            l = 0.97 - 0.78 * l  # dark backgrounds -> soft light ones; white text -> dark grey
    elif light:
        if l > 0.55:
            l = 0.38 + (l - 0.55) * 0.4  # bright colours, a little deeper for the light background
        while l > 0.2 and _brightness(*colorsys.hls_to_rgb(h, l, s)) > 0.24:  # (cyans and golds: deeper still)
            l -= 0.02
    return tuple(round(c * 255) for c in colorsys.hls_to_rgb(h, l, s))


def _format(match, rgb):
    text = match.group(0)
    if text.startswith("#"):
        return "#%02x%02x%02x" % rgb
    numbers = re.findall(r"[\d.]+", text)
    if text.startswith("rgba"):
        return f"rgba({rgb[0]},{rgb[1]},{rgb[2]},{numbers[3]})"
    return f"rgb({rgb[0]}, {rgb[1]}, {rgb[2]})"


def _parse(text):
    if text.startswith("#"):
        return int(text[1:3], 16), int(text[3:5], 16), int(text[5:7], 16)
    return tuple(int(float(n)) for n in re.findall(r"[\d.]+", text)[:3])


def _recolor(text):
    return _COLOR.sub(lambda m: _format(m, _transform(*_parse(m.group(0)))), text)


_BLOCK = re.compile(r"\{[^{}]*\}")
FIXED = "/* fixed */"  # put in a style block, or after the colour behind some words, to keep it the same in every look
_FIXED_BACK = re.compile(r"(background-color:#[0-9a-f]{6})" + re.escape(FIXED), re.I)
_ON_BLUE = re.compile(r"background(?:-color)?\s*:\s*(?:#009eec|#1aaaf0)\b", re.I)
_WHITE_TEXT = re.compile(r"(?<![-\w])color\s*:\s*#ffffff", re.I)
_BLUE_TEXT = re.compile(r"(?<![-\w])color\s*:\s*#009eec\b", re.I)


@lru_cache(maxsize=8192)
def css(text):
    """A stylesheet, or rich text with inline colours, in the current look."""
    if not text or ("#" not in text and "rgb" not in text):
        return text
    on_accent = "#%02x%02x%02x" % _on_accent
    kept = []

    def block(m):
        part = m.group(0)
        if FIXED in part:  # drawn on a picture-like colour (a rarity band): its colours stay as written
            kept.append(part)
            return f"{{@@KEEP{len(kept) - 1}@@}}"
        if _ON_BLUE.search(part):  # text on an accent-coloured button stays readable on it
            part = _WHITE_TEXT.sub("color: @@ON_ACCENT@@", part)
        return part

    def back(m):
        kept.append(m.group(1))
        return f"{{@@KEEP{len(kept) - 1}@@}}"

    text = _FIXED_BACK.sub(back, text)
    text = _BLUE_TEXT.sub("color: @@HIGHLIGHT@@", _BLOCK.sub(block, text))  # (text takes the brighter highlight)
    text = _recolor(text).replace("@@ON_ACCENT@@", on_accent).replace("@@HIGHLIGHT@@", highlight_hex())
    for i, part in enumerate(kept):
        text = text.replace(f"{{@@KEEP{i}@@}}", part)
    return text


def color(hex_text):
    """One '#rrggbb' colour in the current look."""
    return css(hex_text)


def accent_hex():
    return "#%02x%02x%02x" % _accent


def highlight_hex():
    """The accent's brighter companion: links, what's picked, small coloured text."""
    return "#%02x%02x%02x" % _accent_light


def on_accent_hex():
    """Text on an accent-coloured button."""
    return "#%02x%02x%02x" % _on_accent


# ---------- applying it everywhere ----------
def install(app):
    """Route the app's styles and coloured labels through css(). Returns the filters this needs among the app's AppEvents."""
    from PySide6.QtCore import QEvent, QObject
    from PySide6.QtWidgets import QLabel, QTextEdit, QWidget

    set_style = QWidget.setStyleSheet
    set_text = QLabel.setText
    set_html = QTextEdit.setHtml
    QWidget.setStyleSheet = lambda self, text: set_style(self, css(text))

    def label_text(self, text):
        themed = css(text) if isinstance(text, str) else text
        set_text(self, themed)
        self.setProperty("_themed", themed)

    QLabel.setText = label_text
    QTextEdit.setHtml = lambda self, text: set_html(self, css(text))

    class _Labels(QObject):
        """Labels given their text when created (not through setText) are recoloured when first shown."""

        WANTS = (QEvent.Type.Polish,)

        def eventFilter(self, obj, event):
            if isinstance(obj, QLabel):
                text = obj.text()
                if text and obj.property("_themed") != text and ("#" in text or "rgb" in text):
                    label_text(obj, text)
            return False

    return [_Labels(app)]
