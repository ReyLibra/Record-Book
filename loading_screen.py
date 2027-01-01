"""The loading screen shown while Record Book starts: the window is built, the game data loaded, and Home and
its pictures made ready before the window appears. The other pages are filled in right after, behind Home
(MainWindow.revealed), or at once when one is opened sooner."""

import time

from PySide6.QtCore import QObject, QSize, Qt, QTimer, Signal
from PySide6.QtWidgets import QApplication, QFrame, QLabel, QProgressBar, QVBoxLayout, QWidget

import gamedata
import theme
from app_icon import app_icon
from app_info import APP_NAME, VERSION

HOME_TIMEOUT_S = 3  # past this, the window opens anyway (what's still loading comes in as it arrives)


class LoadingScreen(QWidget):
    """A small window with the app's name, what's being done and a progress bar."""

    def __init__(self):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setFixedSize(440, 230)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        panel = QFrame()
        panel.setObjectName("LoadingPanel")
        outer.addWidget(panel)
        v = QVBoxLayout(panel)
        v.setContentsMargins(32, 26, 32, 26)
        v.setSpacing(8)
        icon = QLabel()
        icon.setPixmap(app_icon(theme.accent_hex()).pixmap(QSize(56, 56), self.devicePixelRatioF()))
        v.addWidget(icon, 0, Qt.AlignHCenter)
        title = QLabel(APP_NAME)
        title.setObjectName("LoadingTitle")
        v.addWidget(title, 0, Qt.AlignHCenter)
        version = QLabel(f"v{VERSION}")
        version.setObjectName("LoadingNote")
        v.addWidget(version, 0, Qt.AlignHCenter)
        v.addStretch()
        self.status = QLabel("Starting…")
        self.status.setObjectName("LoadingNote")
        v.addWidget(self.status, 0, Qt.AlignHCenter)
        self.bar = QProgressBar()
        self.bar.setObjectName("LoadingBar")
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(6)
        self.bar.setRange(0, 100)
        v.addWidget(self.bar)
        screen = QApplication.primaryScreen().availableGeometry()
        self.move(screen.center() - self.rect().center())

    def step(self, text, percent):
        self.status.setText(text)
        self.bar.setValue(int(percent))
        QApplication.processEvents()


class Preloader(QObject):
    """Runs the start: build the window, wait for the game data, then preload; finished when it's shown."""

    finished = Signal()

    def __init__(self, make_window, screen=None):
        """screen: the loading screen, if it's shown already."""
        super().__init__()
        self.make_window = make_window
        self.screen = screen or LoadingScreen()
        self.window = None

    def start(self):
        gamedata.hold_background()
        self.screen.show()
        self.screen.step("Building pages…", 10)
        self.window = self.make_window()  # (blocks for a moment: the pages are built)
        here = bool(self.window.full_index)
        if not here:  # (before step(), where it can already come in. Once: Update data loads it again later)
            self.window.index_ready.connect(self._data_ready, Qt.SingleShotConnection)
        self.screen.step("Loading game data…", 60)
        if here:
            self._data_ready(True)

    # ----- 1: game data -----
    def _data_ready(self, ok):
        if not ok:  # offline: open the window, which says what went wrong
            self._reveal()
            return
        self._lay_out()

    # ----- 2: Home, laid out unseen -----
    def _lay_out(self):
        """Show the window fully see-through behind the loading screen, so Home is laid out and its pictures are
        asked for."""
        self.screen.step("Preparing Home…", 75)
        window = self.window
        window.setWindowOpacity(0.0)
        window.setUpdatesEnabled(False)  # nothing to paint while it's unseen
        window.show()
        window.go(0)
        QApplication.processEvents()
        self._until = time.perf_counter() + HOME_TIMEOUT_S
        self._wait_for_home()

    def _wait_for_home(self):
        if self.window.home_ready() and not gamedata.pending_images() or time.perf_counter() > self._until:
            self._reveal()
        else:
            QTimer.singleShot(15, self._wait_for_home)

    # ----- 3: the window -----
    def _reveal(self):
        self.screen.step("Ready", 100)
        window = self.window
        window.setUpdatesEnabled(True)
        window.setWindowOpacity(1.0)
        window.show()
        window.raise_()
        window.activateWindow()
        self.screen.close()
        QApplication.processEvents()  # (drawn before anything else is started)
        gamedata.release_background()
        window.revealed()  # (its background work waits for this)
        self.finished.emit()
