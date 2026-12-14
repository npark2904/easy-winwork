"""비상정지(Esc): AI가 작업 중일 때만 지켜본다. 한 번 누르면 확인 창, 빠르게 5번 누르면 바로 중지.

- 키를 **가로채지 않고 훅도 걸지 않는다.** Esc가 눌려 있는지만 짧은 간격으로 묻는다. 누른 Esc는 앞에 있는 프로그램에도 그대로 간다.
- 관리자 권한 창이 앞에 있으면 일반 권한 앱은 키 상태를 볼 수 없어, 관리자 워커에게도 묻는다.
- 확인 창은 포커스를 가져가지 않는다(대상 창이 맨 앞을 잃지 않게). 마우스로 누르며, 잠시 뒤 저절로 닫힌다.
"""
from __future__ import annotations

import ctypes
import time

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import QCursor, QGuiApplication
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from .overlay import HWND_TOPMOST, SWP_NOACTIVATE, user32

VK_ESCAPE = 0x1B
TAPS = 5            # 이만큼 빠르게 누르면 묻지 않고 중지
TAP_WINDOW = 2.0    # '빠르게'의 범위(초)
POLL_MS = 25
PROMPT_SECONDS = 8


def local_esc_down() -> bool:
    return bool(ctypes.windll.user32.GetAsyncKeyState(VK_ESCAPE) & 0x8000)


class EscTaps:
    """눌림 상태를 차례로 받아 할 일을 정한다: "" | "ask"(확인 창) | "stop"(바로 중지)."""

    def __init__(self):
        self.reset()

    def reset(self, down: bool = False) -> None:
        self.down, self.times = down, []  # 시작할 때 이미 눌려 있던 것은 세지 않는다

    def feed(self, down: bool, now: float) -> str:
        pressed, self.down = down and not self.down, down
        if not pressed:
            return ""
        self.times = [t for t in self.times if now - t <= TAP_WINDOW] + [now]
        if len(self.times) >= TAPS:
            self.times = []
            return "stop"
        return "ask"


class StopPrompt(QWidget):
    stopClicked = Signal()

    def __init__(self):
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool
                         | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setObjectName("stopPrompt")
        frame = QFrame(self)
        frame.setStyleSheet("QFrame{background:#2b2b2b;border:1px solid #b03a2e;border-radius:10px}"
                            "QLabel{color:white;border:0;font-family:'Malgun Gothic'}"
                            "QPushButton{padding:6px 22px;border-radius:6px;border:1px solid #777;background:#3d3d3d;color:white;"
                            "font-family:'Malgun Gothic'}"
                            "QPushButton#stop{background:#b03a2e;border-color:#b03a2e;font-weight:bold}")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(frame)
        box = QVBoxLayout(frame)
        box.setContentsMargins(20, 14, 20, 14)
        title = QLabel("AI 작업을 멈출까요?")
        title.setStyleSheet("font-size:15px;font-weight:bold")
        hint = QLabel("Esc를 빠르게 %d번 누르면 바로 멈춥니다" % TAPS)
        hint.setStyleSheet("font-size:11px;color:#c9c9c9")
        row = QHBoxLayout()
        self.stop_button, self.keep_button = QPushButton("멈추기"), QPushButton("계속하기")
        self.stop_button.setObjectName("stop")
        for b in (self.stop_button, self.keep_button):
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        row.addStretch(1)
        row.addWidget(self.stop_button)
        row.addWidget(self.keep_button)
        for w in (title, hint):
            box.addWidget(w)
        box.addLayout(row)
        self.stop_button.clicked.connect(self.stopClicked.emit)
        self.keep_button.clicked.connect(self.hide)
        self._timer = QTimer(self, singleShot=True, interval=PROMPT_SECONDS * 1000, timeout=self.hide)

    def ask(self) -> None:
        screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        area = screen.availableGeometry()
        self.adjustSize()
        width = max(360, self.sizeHint().width())
        self.setGeometry(area.x() + (area.width() - width) // 2, area.y() + 80, width, self.sizeHint().height())
        self.show()
        user32.SetWindowPos(int(self.winId()), HWND_TOPMOST, 0, 0, 0, 0, 0x0001 | 0x0002 | SWP_NOACTIVATE)  # NOSIZE|NOMOVE
        self._timer.start()


class EscStop(QObject):
    stopRequested = Signal()

    def __init__(self, clients_fn=lambda: [], parent: QObject | None = None, down_fn=local_esc_down, paused_fn=lambda: False):
        super().__init__(parent)
        self.clients_fn = clients_fn  # 지금 연결된 워커들
        self.down_fn = down_fn
        self.paused_fn = paused_fn  # 참이면 Esc를 세지 않는다(화면 찍기처럼 Esc가 '취소'인 동안)
        self.taps = EscTaps()
        self.prompt: StopPrompt | None = None
        self.timer = QTimer(self, interval=POLL_MS, timeout=self.poll)

    def _down(self) -> bool:
        if self.down_fn():
            return True
        for c in list(self.clients_fn()):
            if getattr(c, "elevated", False):
                try:
                    if c.control("esc_down")["down"]:
                        return True
                except Exception:  # noqa: BLE001 - 끊긴 워커는 건너뜀
                    pass
        return False

    def start(self) -> None:
        self.taps.reset(self._down())
        self.timer.start()

    def stop(self) -> None:
        self.timer.stop()
        if self.prompt is not None:
            self.prompt.hide()

    def poll(self) -> None:
        if self.paused_fn():
            self.taps.reset(self._down())
            return
        what = self.taps.feed(self._down(), time.monotonic())
        if what == "stop":
            self._request()
        elif what == "ask":
            if self.prompt is None:
                self.prompt = StopPrompt()
                self.prompt.stopClicked.connect(self._request)
            self.prompt.ask()

    def _request(self) -> None:
        # 감시는 계속한다: 중지가 먹지 않고 작업이 이어지면 다시 누를 수 있어야 한다(작업이 끝나면 컨트롤러가 끈다)
        if self.prompt is not None:
            self.prompt.hide()
        self.taps.reset(self._down())
        self.stopRequested.emit()
