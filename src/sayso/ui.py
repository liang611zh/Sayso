"""The floating status panel and tray icon (PySide6)."""

from __future__ import annotations

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QGuiApplication, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from . import system

COLORS = {
    "idle": "#8a8f98",
    "loading": "#8a8f98",
    "listening": "#ff5a4f",
    "transcribing": "#f5a524",
    "thinking": "#f5a524",
    "acting": "#3b9eff",
    "confirming": "#f5a524",
    "done": "#30c85e",
    "error": "#ff5a4f",
}
BUSY = {"transcribing", "thinking", "acting", "confirming"}

STYLE = """
#panel { background: rgba(24, 25, 28, 236); border: 1px solid rgba(255, 255, 255, 28); border-radius: 14px; }
QLabel { color: #f2f3f5; font-size: 13px; }
#title { font-weight: 600; }
#transcript { color: #c9ccd1; }
#detail { color: #9aa0a8; }
QLineEdit { background: rgba(255, 255, 255, 18); border: 1px solid rgba(255, 255, 255, 24); border-radius: 8px;
            padding: 6px 9px; color: #f2f3f5; font-size: 13px; selection-background-color: #3b9eff; }
QLineEdit:focus { border: 1px solid #3b9eff; }
QPushButton { background: rgba(255, 255, 255, 26); border: none; border-radius: 7px; padding: 5px 12px;
              color: #f2f3f5; font-size: 12px; font-weight: 600; }
QPushButton:hover { background: rgba(255, 255, 255, 44); }
#approve { background: #3b9eff; }
#approve:hover { background: #5badff; }
#stop { background: rgba(255, 90, 79, 210); }
"""


class Bridge(QObject):
    """Thread-safe way for worker threads to update the panel."""

    phase = Signal(str, str)  # phase, title
    transcript = Signal(str)
    detail = Signal(str)
    ask = Signal(str)  # show a confirmation
    ask_done = Signal()


def _dot_icon(color: str) -> QIcon:
    pix = QPixmap(64, 64)
    pix.fill(Qt.transparent)
    painter = QPainter(pix)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setBrush(QColor(color))
    painter.setPen(Qt.NoPen)
    painter.drawEllipse(12, 12, 40, 40)
    painter.end()
    return QIcon(pix)


class Panel(QWidget):
    submitted = Signal(str)
    stop_clicked = Signal()
    answered = Signal(bool)

    def __init__(self, bridge: Bridge, hint: str) -> None:
        super().__init__()
        self.hint = hint
        self.focus = system.FocusKeeper()
        self.setWindowTitle("Sayso")
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_MacAlwaysShowToolWindow)
        self.setStyleSheet(STYLE)
        self.setFixedWidth(440)

        frame = QFrame(objectName="panel")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(frame)
        box = QVBoxLayout(frame)
        box.setContentsMargins(14, 12, 14, 12)
        box.setSpacing(8)

        header = QHBoxLayout()
        header.setSpacing(8)
        self.dot = QLabel()
        self.dot.setFixedSize(9, 9)
        self.title = QLabel("Sayso", objectName="title")
        self.stop = QPushButton("Stop", objectName="stop")
        self.stop.setCursor(Qt.PointingHandCursor)
        self.stop.clicked.connect(self.stop_clicked)
        header.addWidget(self.dot)
        header.addWidget(self.title, 1)
        header.addWidget(self.stop)
        box.addLayout(header)

        self.transcript = QLabel(objectName="transcript")
        self.detail = QLabel(objectName="detail")
        for label in (self.transcript, self.detail):
            label.setWordWrap(True)
            label.setTextFormat(Qt.PlainText)
            box.addWidget(label)

        self.confirm_row = QWidget()
        row = QHBoxLayout(self.confirm_row)
        row.setContentsMargins(0, 0, 0, 0)
        row.addStretch(1)
        cancel = QPushButton("Cancel")
        approve = QPushButton("Approve", objectName="approve")
        cancel.clicked.connect(lambda: self.answered.emit(False))
        approve.clicked.connect(lambda: self.answered.emit(True))
        row.addWidget(cancel)
        row.addWidget(approve)
        box.addWidget(self.confirm_row)

        self.input = QLineEdit()
        self.input.setPlaceholderText(hint)
        self.input.returnPressed.connect(self._submit)
        box.addWidget(self.input)

        bridge.phase.connect(self.set_phase)
        bridge.transcript.connect(self.set_transcript)
        bridge.detail.connect(self.set_detail)
        bridge.ask.connect(self.show_confirmation)
        bridge.ask_done.connect(lambda: self._confirming(False))

        # Remember who had focus, so typing into the panel does not strand the keyboard here.
        self._focus_timer = QTimer(self)
        self._focus_timer.timeout.connect(self.focus.remember)
        self._focus_timer.start(400)

        self.set_phase("idle", "Sayso")
        self.set_transcript("")
        self.set_detail("")
        self._confirming(False)

    # -- updates --------------------------------------------------------------

    def set_phase(self, phase: str, title: str) -> None:
        self.dot.setStyleSheet(f"background: {COLORS.get(phase, COLORS['idle'])}; border-radius: 4px;")
        self.title.setText(title)
        self.stop.setVisible(phase in BUSY)
        if phase != "confirming":
            self._confirming(False)
        self._relayout()

    def set_transcript(self, text: str) -> None:
        self.transcript.setText(text)
        self.transcript.setVisible(bool(text))
        self._relayout()

    def set_detail(self, text: str) -> None:
        self.detail.setText(text[-400:])
        self.detail.setVisible(bool(text))
        self._relayout()

    def show_confirmation(self, summary: str) -> None:
        self.set_detail(summary)
        self._confirming(True)

    def _confirming(self, on: bool) -> None:
        self.confirm_row.setVisible(on)
        self._relayout()

    def _submit(self) -> None:
        text = self.input.text().strip()
        if not text:
            return
        self.input.clear()
        self.input.clearFocus()
        self.focus.restore()  # give the keyboard back to the app being controlled
        QTimer.singleShot(120, lambda: self.submitted.emit(text))

    def _relayout(self) -> None:
        self.adjustSize()
        screen = QGuiApplication.primaryScreen()
        if screen is not None:
            area = screen.availableGeometry()
            self.move(area.x() + (area.width() - self.width()) // 2, area.y() + 14)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        # Only real native windows have a handle the OS call understands.
        if QGuiApplication.platformName() in ("cocoa", "windows"):
            system.hide_from_capture(int(self.winId()))
        self._relayout()


def make_tray(app: QApplication, panel: Panel) -> QSystemTrayIcon:
    tray = QSystemTrayIcon(_dot_icon("#3b9eff"), app)
    tray.setToolTip("Sayso")
    menu = QMenu()
    toggle = QAction("Show / hide panel", menu)
    toggle.triggered.connect(lambda: panel.setVisible(not panel.isVisible()))
    quit_action = QAction("Quit Sayso", menu)
    quit_action.triggered.connect(app.quit)
    menu.addAction(toggle)
    menu.addSeparator()
    menu.addAction(quit_action)
    tray.setContextMenu(menu)
    tray._menu = menu  # keep a reference
    tray.show()
    return tray
