"""The main window without Windows' title bar: its own round buttons in the top row, and a thin border in the accent colour.

It stays an ordinary window to Windows, which keeps doing the rest: the shadow, the rounded corners (Windows 11), resizing at
the edges, snapping (with the choice of layouts over the maximize button), and dragging and double-clicking the top row.
Only the title bar's space is taken over (WM_NCCALCSIZE), and Windows is told what is where (WM_NCHITTEST).
"""

import ctypes
import sys
from ctypes import wintypes

from PySide6.QtCore import QEvent, QPoint, QPointF, Qt, QTimer
from PySide6.QtGui import QColor, QCursor, QGuiApplication, QPen, QPolygonF
from PySide6.QtWidgets import QAbstractButton, QMainWindow, QWidget

import look

EDGE, CORNER = 6, 14  # how far inside the window its edges and corners can be dragged from
ROUNDED = 8  # Windows 11's corners

WM_NCCALCSIZE, WM_NCHITTEST = 0x83, 0x84
WM_NCLBUTTONDOWN, WM_NCLBUTTONUP, WM_NCLBUTTONDBLCLK = 0xA1, 0xA2, 0xA3
HTCLIENT, HTCAPTION, HTMAXBUTTON = 1, 2, 9
SIDES = {(-1, -1): 13, (0, -1): 12, (1, -1): 14, (-1, 0): 10, (1, 0): 11, (-1, 1): 16, (0, 1): 15, (1, 1): 17}
GWL_STYLE = -16
STYLES = 0x00C00000 | 0x00080000 | 0x00040000 | 0x00020000 | 0x00010000  # caption, system menu, sizing edges, both boxes
FRAME_CHANGED = 0x0020 | 0x0001 | 0x0002 | 0x0004 | 0x0010  # (and nothing moved, sized, raised or activated)
DWM_DARK, DWM_CORNERS, DWM_BORDER = 20, 33, 34


class _Point(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


class _Monitor(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("whole", wintypes.RECT), ("work", wintypes.RECT), ("flags", wintypes.DWORD)]


class _AppBar(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("hwnd", wintypes.HWND), ("message", wintypes.UINT), ("edge", wintypes.UINT),
                ("rect", wintypes.RECT), ("param", wintypes.LPARAM)]


class _Margins(ctypes.Structure):
    _fields_ = [("left", ctypes.c_int), ("right", ctypes.c_int), ("top", ctypes.c_int), ("bottom", ctypes.c_int)]


def _windows():
    """user32 with the types these calls need (a handle is wider than ctypes' usual int)."""
    user32 = ctypes.WinDLL("user32")
    user32.GetWindowLongPtrW.restype = user32.SetWindowLongPtrW.restype = ctypes.c_ssize_t
    user32.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
    user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND] + [ctypes.c_int] * 4 + [wintypes.UINT]
    user32.MonitorFromWindow.restype = wintypes.HMONITOR
    user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
    user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(_Monitor)]
    user32.IsZoomed.argtypes = [wintypes.HWND]
    user32.ScreenToClient.argtypes = [wintypes.HWND, ctypes.POINTER(_Point)]
    return user32


class WindowButton(QAbstractButton):
    """A round button in the top row: "min", "max" or "close"."""

    SIZE = 28

    def __init__(self, kind, name):
        super().__init__()
        self.kind, self.restores = kind, False
        self.lit = False  # pointed at (Windows, not Qt, follows the pointer over the maximize button)
        self.setFixedSize(self.SIZE, self.SIZE)
        self.setFocusPolicy(Qt.NoFocus)
        self.set_name(name)

    def set_name(self, name):
        self.setToolTip(name)
        self.setAccessibleName(name)

    def set_lit(self, lit):
        if lit != self.lit:
            self.lit = lit
            self.update()

    def enterEvent(self, event):
        super().enterEvent(event)
        self.set_lit(True)

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self.set_lit(False)

    def paintEvent(self, _event):
        p = look.painter(self, smooth=False)
        closing = self.kind == "close" and self.lit
        back = look.DELETE if closing else look.mix(look.TILE, look.SOFT, 0.22) if self.lit else (
            look.mix(look.PAGE, look.TILE, 0.75) if look.DARK else look.TILE)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(look.mix(back, "#000000", 0.12) if self.isDown() else back))
        p.drawEllipse(look.snap(p, self.rect()))
        p.setPen(QPen(QColor("#ffffff" if closing else look.TEXT), 1.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(Qt.NoBrush)
        p.translate(self.width() / 2, self.height() / 2)
        if self.kind == "min":
            p.drawLine(QPointF(-4.5, 2.5), QPointF(4.5, 2.5))
        elif self.kind == "close":
            p.drawLine(QPointF(-4, -4), QPointF(4, 4))
            p.drawLine(QPointF(-4, 4), QPointF(4, -4))
        else:
            for d in (1, -1):  # an arrow out to each corner; in from them when it's maximized
                tip, tail = (1.2, 4.8) if self.restores else (4.8, 1.2)
                arm = 3.8 if not self.restores else -3.6
                p.drawPolyline(QPolygonF([QPointF(d * (tip - arm), -d * tip), QPointF(d * tip, -d * tip),
                                          QPointF(d * tip, -d * (tip - arm))]))
                p.drawLine(QPointF(d * tip, -d * tip), QPointF(d * tail, -d * tail))
        p.end()


class WindowButtons(QWidget):
    """Minimize, maximize (or restore) and close."""

    def __init__(self):
        super().__init__()
        row = look.hbox(self, 0, 10)
        self.min = WindowButton("min", "Minimize")
        self.max = WindowButton("max", "Maximize")
        self.close_ = WindowButton("close", "Close")
        for button in (self.min, self.max, self.close_):
            row.addWidget(button)
        self.min.clicked.connect(lambda: self.window().showMinimized())
        self.max.clicked.connect(lambda: self.window().toggle_maximized())
        self.close_.clicked.connect(lambda: self.window().close())

    def show_state(self, maximized):
        self.max.restores = maximized
        self.max.set_name("Restore" if maximized else "Maximize")
        self.max.update()


class FramedWindow(QMainWindow):
    """A main window with WindowButtons in place of a title bar. Call use_frame() once its widgets are made."""

    def __init__(self):
        super().__init__()
        self._buttons, self._handles, self._user32 = None, (), None
        self._placed = False
        self._watch = QTimer(self, interval=60)  # notices the pointer leaving the maximize button
        self._watch.timeout.connect(self._still_on_max)

    def use_frame(self, buttons, row, handles):
        """buttons: the WindowButtons; row: the top row, as high as the window can be dragged by; handles: the widgets in it
        whose empty parts drag it."""
        self._buttons, self._row, self._handles = buttons, row, tuple(handles)
        if sys.platform == "win32" and QGuiApplication.platformName() == "windows":
            self._user32 = _windows()
            self.setWindowFlag(Qt.FramelessWindowHint, True)  # (so Qt counts no title bar either)

    def toggle_maximized(self):
        self.showNormal() if self.isMaximized() else self.showMaximized()

    # ----- telling Windows -----
    def _dress(self):
        """Give the window back what Qt took off with the title bar, and set its corners and border."""
        if self._user32 is None:
            return
        hwnd = int(self.winId())
        style = self._user32.GetWindowLongPtrW(hwnd, GWL_STYLE)
        if style & STYLES != STYLES:
            self._user32.SetWindowLongPtrW(hwnd, GWL_STYLE, style | STYLES)
        dwm = ctypes.WinDLL("dwmapi")
        color = QColor(look.ACCENT)
        for what, value in ((DWM_DARK, int(look.DARK)), (DWM_CORNERS, 2),
                            (DWM_BORDER, color.red() | color.green() << 8 | color.blue() << 16)):  # (Windows 10 has no such thing)
            dwm.DwmSetWindowAttribute(wintypes.HWND(hwnd), what, ctypes.byref(ctypes.c_int(value)), 4)
        dwm.DwmExtendFrameIntoClientArea(wintypes.HWND(hwnd), ctypes.byref(_Margins(0, 0, 1, 0)))  # (keeps the shadow)
        self._user32.SetWindowPos(hwnd, None, 0, 0, 0, 0, FRAME_CHANGED)

    def event(self, event):
        if event.type() == QEvent.WinIdChange and self._user32 is not None:
            self._dress()
        return super().event(event)

    def showEvent(self, event):
        if not self._placed:  # in the middle of the screen, and no larger than fits there
            self._placed = True
            room = self.screen().availableGeometry()
            if self._user32 is not None:
                self.resize(self.size().boundedTo(room.size()).expandedTo(self.minimumSize()))
                at = room.center() - self.rect().center()
                self.move(max(room.left(), at.x()), max(room.top(), at.y()))
        super().showEvent(event)
        self._dress()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.WindowStateChange and self._buttons is not None:
            self._buttons.show_state(self.isMaximized())

    # ----- answering Windows -----
    def nativeEvent(self, kind, message):
        if self._user32 is not None and kind == b"windows_generic_MSG":
            msg = wintypes.MSG.from_address(int(message))
            answer = self._answer(msg)
            if answer is not None:
                return True, answer
        return False, 0

    def _answer(self, msg):
        what = msg.message
        if what == WM_NCHITTEST:
            return self._hit(msg)
        if what == WM_NCCALCSIZE:
            return self._page_area(msg) if msg.wParam else None
        if what in (WM_NCLBUTTONDOWN, WM_NCLBUTTONUP, WM_NCLBUTTONDBLCLK) and msg.wParam == HTMAXBUTTON:
            if what == WM_NCLBUTTONUP:
                QTimer.singleShot(0, self, self.toggle_maximized)
            return 0
        return None

    def _page_area(self, msg):
        """The page fills the whole window. Maximized, only what's on the screen: Windows puts a maximized window a little
        past every side."""
        if self._user32.IsZoomed(msg.hWnd):
            monitor = _Monitor(size=ctypes.sizeof(_Monitor))
            if self._user32.GetMonitorInfoW(self._user32.MonitorFromWindow(msg.hWnd, 2), ctypes.byref(monitor)):
                area, whole, work = wintypes.RECT.from_address(msg.lParam), monitor.whole, monitor.work
                area.left, area.top, area.right, area.bottom = work.left, work.top, work.right, work.bottom
                if work.bottom == whole.bottom and work.top == whole.top and self._taskbar_hides():
                    area.bottom -= 2  # (leave the screen's edge free, or a taskbar that hides itself can't be called up)
        return 0

    @staticmethod
    def _taskbar_hides():
        state = ctypes.WinDLL("shell32").SHAppBarMessage
        state.restype = ctypes.c_size_t
        return bool(state(4, ctypes.byref(_AppBar(size=ctypes.sizeof(_AppBar)))) & 1)

    def _hit(self, msg):
        """What's under the pointer: an edge to resize at, the maximize button, the top row to drag, or the page."""
        at = _Point(ctypes.c_short(msg.lParam & 0xFFFF).value, ctypes.c_short(msg.lParam >> 16 & 0xFFFF).value)
        self._user32.ScreenToClient(msg.hWnd, ctypes.byref(at))
        ratio = self.devicePixelRatioF()
        x, y, w, h = at.x / ratio, at.y / ratio, self.width(), self.height()
        if not self.isMaximized():
            across = -1 if x < EDGE else 1 if x >= w - EDGE else 0
            down = -1 if y < EDGE else 1 if y >= h - EDGE else 0
            if across and not down:  # (a corner reaches further along each side)
                down = -1 if y < CORNER else 1 if y >= h - CORNER else 0
            elif down and not across:
                across = -1 if x < CORNER else 1 if x >= w - CORNER else 0
            if across or down:
                return SIDES[across, down]
        spot = QPoint(int(x), int(y))
        on_max = self._on_max(spot)
        self._buttons.max.set_lit(on_max)
        if on_max:
            self._watch.start()
            return HTMAXBUTTON
        if y < self._row.height() and self.childAt(spot) in self._handles:
            return HTCAPTION
        return HTCLIENT

    def _on_max(self, spot):
        button = self._buttons.max
        return button.isVisible() and button.rect().contains(button.mapFrom(self, spot))

    def _still_on_max(self):
        if not self._on_max(self.mapFromGlobal(QCursor.pos())):
            self._watch.stop()
            self._buttons.max.set_lit(False)


def corner_radius(window):
    """How round the window's corners are now (what covers it has to match)."""
    if getattr(window, "_user32", None) is None or window.isMaximized() or sys.getwindowsversion().build < 22000:
        return 0
    return ROUNDED
