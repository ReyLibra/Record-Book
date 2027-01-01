"""The desktop and Start menu shortcuts to Record Book in the theme's colour. The exe's own icon is fixed when it's built, but a
shortcut can show a picture from a file: one is drawn for each colour (Windows remembers what a file looked like, so a new colour
is a new file)."""

import ctypes
import os
import sys
from ctypes import wintypes
from pathlib import Path
from uuid import UUID

from PySide6.QtCore import QStandardPaths

from app_icon import ico_file
from app_info import APP_DIR, APP_NAME

ICONS = APP_DIR / ".cache" / "icons"
EXE = Path(sys.executable).resolve() if getattr(sys, "frozen", False) else APP_DIR / f"{APP_NAME}.exe"
# which function of Windows' IShellLinkW and IPersistFile is which
RELEASE, ASK = 2, 0
GET_PATH, GET_ICON, SET_ICON = 3, 16, 17
LOAD, SAVE = 5, 6
READ_WRITE, RAW_PATH = 2, 4


def _folders():
    """Where shortcuts are: the desktop, the Start menu, and what's pinned to the taskbar."""
    places = [Path(p) for kind in (QStandardPaths.DesktopLocation, QStandardPaths.ApplicationsLocation)
              for p in QStandardPaths.standardLocations(kind)[:1]]
    if os.environ.get("APPDATA"):
        places.append(Path(os.environ["APPDATA"], "Microsoft/Internet Explorer/Quick Launch/User Pinned/TaskBar"))
    return places


def _id(text):
    return ctypes.create_string_buffer(UUID(text).bytes_le, 16)


def _call(thing, n, kinds, *values):
    """Function n of one of Windows' objects. An error is raised as OSError."""
    table = ctypes.cast(thing, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    return ctypes.WINFUNCTYPE(ctypes.HRESULT, ctypes.c_void_p, *kinds)(table[n])(thing, *values)


def _release(thing):
    if thing:
        table = ctypes.cast(thing, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(table[RELEASE])(thing)


def _same(a, b):
    return os.path.normcase(os.path.abspath(os.path.expandvars(a))) == os.path.normcase(os.path.abspath(b))


def _recolour(shortcut, icon):
    """Give a shortcut the icon, if it's one to this Record Book and nobody picked another icon for it. Whether it changed."""
    link, file = ctypes.c_void_p(), ctypes.c_void_p()
    make = ctypes.oledll.ole32.CoCreateInstance
    make.argtypes = (ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p, ctypes.c_void_p)
    make(_id("00021401-0000-0000-C000-000000000046"), None, 1, _id("000214F9-0000-0000-C000-000000000046"), ctypes.byref(link))
    try:
        _call(link, ASK, (ctypes.c_void_p, ctypes.c_void_p), _id("0000010B-0000-0000-C000-000000000046"), ctypes.byref(file))
        _call(file, LOAD, (wintypes.LPCWSTR, wintypes.DWORD), str(shortcut), READ_WRITE)
        text, number = ctypes.create_unicode_buffer(1024), ctypes.c_int()
        _call(link, GET_PATH, (wintypes.LPWSTR, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD), text, 1024, None, RAW_PATH)
        if not text.value or not _same(text.value, EXE):
            return False
        text.value = ""
        _call(link, GET_ICON, (wintypes.LPWSTR, ctypes.c_int, ctypes.POINTER(ctypes.c_int)), text, 1024, ctypes.byref(number))
        now = text.value
        if now and (_same(now, icon) or not _same(now, EXE) and not _same(os.path.dirname(os.path.expandvars(now)), ICONS)):
            return False
        _call(link, SET_ICON, (wintypes.LPCWSTR, ctypes.c_int), str(icon), 0)
        _call(file, SAVE, (wintypes.LPCWSTR, wintypes.BOOL), str(shortcut), True)
        return True
    finally:
        _release(file)
        _release(link)


def follow_theme(color, folders=None):
    """Every shortcut to Record Book in this colour. Returns the ones that changed. (Not on the app's own thread: files are read.)"""
    if sys.platform != "win32" or not EXE.exists():
        return []
    icon = ICONS / f"{color.lstrip('#').lower()}.ico"
    if not icon.exists():
        ICONS.mkdir(parents=True, exist_ok=True)
        half = icon.with_suffix(".tmp")
        half.write_bytes(ico_file(color))
        os.replace(half, icon)
    changed, missed = [], False
    started = ctypes.windll.ole32.CoInitializeEx(None, 2) >= 0
    try:
        for folder in _folders() if folders is None else folders:
            for shortcut in folder.rglob("*.lnk") if folder.name != "Desktop" else folder.glob("*.lnk"):
                try:
                    if _recolour(shortcut, icon):
                        changed.append(shortcut)
                        ctypes.windll.shell32.SHChangeNotify(0x2000, 0x1005, ctypes.c_wchar_p(str(shortcut)), None)  # (it's drawn again)
                except OSError:  # (one that's read-only or broken stays as it is)
                    missed = True
    finally:
        if started:
            ctypes.windll.ole32.CoUninitialize()
    if not missed:
        for other in ICONS.glob("*.ico"):
            if other != icon:
                other.unlink(missing_ok=True)
    return changed
