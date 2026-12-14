"""실제 화면에서 칸 찍기(대상 지정 3번 방법). 명세: doc/specs/chat-ui.md 6장.

대상 창 위에 거의 투명한 덮개를 씌운다. 마우스를 올린 칸을 워커의 `identify_at`으로 알아내 테두리로 강조하고,
클릭하면 그 화면 좌표를 돌려준다. **클릭은 덮개가 받으므로 대상 프로그램에는 전달되지 않는다.**
좌표는 모두 물리 픽셀(워커와 같은 좌표계). Esc·오른쪽 클릭은 취소.
"""
from __future__ import annotations

import ctypes
import threading
from ctypes import wintypes as wt

from PySide6.QtCore import QObject, QPoint, QRect, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import QWidget

user32 = ctypes.windll.user32
user32.GetCursorPos.argtypes = [ctypes.POINTER(wt.POINT)]
user32.GetWindowRect.argtypes = [wt.HWND, ctypes.POINTER(wt.RECT)]
user32.SetWindowPos.argtypes = [wt.HWND, wt.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.UINT]
HWND_TOPMOST = wt.HWND(-1)
SWP_NOACTIVATE, SWP_SHOWWINDOW = 0x0010, 0x0040


def cursor_pos() -> tuple[int, int]:
    p = wt.POINT()
    user32.GetCursorPos(ctypes.byref(p))
    return p.x, p.y


def window_rect(hwnd: int) -> tuple[int, int, int, int]:
    r = wt.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(r))
    return r.left, r.top, r.right, r.bottom


class _Overlay(QWidget):
    moved = Signal(int, int)
    clicked = Signal(int, int)
    escaped = Signal()

    def __init__(self, rect: tuple[int, int, int, int]):
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.Tool)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.rect_phys = rect  # 덮개가 덮는 물리 픽셀 영역(l, t, r, b)
        self.highlight: tuple[int, int, int, int] | None = None  # 물리 픽셀
        self.label = ""

    def place(self) -> None:
        l, t, r, b = self.rect_phys
        self.show()
        hwnd = int(self.winId())
        user32.SetWindowPos(hwnd, HWND_TOPMOST, l, t, r - l, b - t, SWP_SHOWWINDOW)  # 물리 픽셀로 직접 배치
        self.activateWindow()
        self.setFocus()

    def _to_local(self, x: int, y: int) -> QPoint:
        dpr = self.devicePixelRatioF()
        return QPoint(round((x - self.rect_phys[0]) / dpr), round((y - self.rect_phys[1]) / dpr))

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(0, 0, 0, 14))  # 거의 투명(완전 투명이면 클릭이 통과해 버린다)
        if self.highlight:
            a = self._to_local(self.highlight[0], self.highlight[1])
            b = self._to_local(self.highlight[2], self.highlight[3])
            box = QRect(a, b)
            p.fillRect(box, QColor(47, 111, 237, 50))
            p.setPen(QPen(QColor(47, 111, 237), 3))
            p.drawRect(box)
            if self.label:
                f = QFont("Malgun Gothic", 10)
                f.setBold(True)
                p.setFont(f)
                w = p.fontMetrics().horizontalAdvance(self.label) + 14
                tag = QRect(box.left(), max(0, box.top() - 24), w, 22)
                p.fillRect(tag, QColor(47, 111, 237))
                p.setPen(QColor("white"))
                p.drawText(tag, Qt.AlignmentFlag.AlignCenter, self.label)
        # 안내 띠
        f = QFont("Malgun Gothic", 11)
        p.setFont(f)
        msg = "조작할 칸을 클릭하세요   (Esc 또는 오른쪽 클릭: 취소)"
        w = p.fontMetrics().horizontalAdvance(msg) + 24
        bar = QRect((self.width() - w) // 2, 8, w, 28)
        p.fillRect(bar, QColor(30, 34, 42, 220))
        p.setPen(QColor("white"))
        p.drawText(bar, Qt.AlignmentFlag.AlignCenter, msg)

    def mouseMoveEvent(self, _e) -> None:
        self.moved.emit(*cursor_pos())

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(*cursor_pos())
        else:
            self.escaped.emit()

    def keyPressEvent(self, e) -> None:
        if e.key() == Qt.Key.Key_Escape:
            self.escaped.emit()


class FocusMarker(QWidget):
    """AI가 지금 조작 중인 칸을 대상 창 위에 테두리로 보여 준다(S4). **클릭·키 입력을 가로채지 않는다**(입력 투명, 포커스 없음).

    좌표는 모두 물리 픽셀. 대상 창이 가려져 있으면 워커가 exposed=False로 알려 주므로 표시하지 않는다."""

    def __init__(self):
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool
                         | Qt.WindowType.WindowTransparentForInput | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.area = (0, 0, 1, 1)  # 덮는 물리 픽셀 영역
        self.boxes: list[dict] = []

    def show_boxes(self, area, boxes: list[dict]) -> None:
        self.area, self.boxes = tuple(area), list(boxes)
        l, t, r, b = self.area
        self.show()
        user32.SetWindowPos(int(self.winId()), HWND_TOPMOST, l, t, r - l, b - t, SWP_NOACTIVATE | SWP_SHOWWINDOW)
        self.update()

    def _local(self, x: int, y: int) -> QPoint:
        dpr = self.devicePixelRatioF()
        return QPoint(round((x - self.area[0]) / dpr), round((y - self.area[1]) / dpr))

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        f = QFont("Malgun Gothic", 9)
        f.setBold(True)
        p.setFont(f)
        for b in self.boxes:
            r = b["rect"]
            box = QRect(self._local(r[0], r[1]), self._local(r[2], r[3])).adjusted(-2, -2, 2, 2)
            p.fillRect(box, QColor(47, 111, 237, 40))
            p.setPen(QPen(QColor(47, 111, 237), 3))
            p.drawRect(box)
            label = b.get("label") or ""
            if label:
                w = p.fontMetrics().horizontalAdvance(label) + 12
                tag = QRect(box.left(), max(0, box.top() - 20), w, 18)
                p.fillRect(tag, QColor(47, 111, 237))
                p.setPen(QColor("white"))
                p.drawText(tag, Qt.AlignmentFlag.AlignCenter, label)


class InputWarning(QObject):
    """AI가 실제 키보드·마우스로 입력하는 동안 모든 화면 위쪽에 띄우는 "건드리지 마세요" 띠.

    **클릭·키 입력을 가로채지 않고 포커스를 가져가지 않는다**(그러면 입력 중인 대상 창이 맨 앞을 잃어 입력이 멈춘다)."""

    def __init__(self, hotkey: str = "", parent: QObject | None = None):
        super().__init__(parent)
        self.hotkey = hotkey
        self.bars: list[_WarningBar] = []

    def isVisible(self) -> bool:  # noqa: N802
        return any(b.isVisible() for b in self.bars)

    def show(self) -> None:
        if self.isVisible():
            return
        self.hide()
        for screen in QGuiApplication.screens():
            bar = _WarningBar(self.hotkey)
            area = screen.availableGeometry()
            width = min(620, area.width() - 40)
            bar.setGeometry(area.x() + (area.width() - width) // 2, area.y() + 6, width, 62)
            bar.show()
            user32.SetWindowPos(int(bar.winId()), HWND_TOPMOST, 0, 0, 0, 0, 0x0001 | 0x0002 | SWP_NOACTIVATE)  # NOSIZE|NOMOVE
            self.bars.append(bar)

    def hide(self) -> None:
        for bar in self.bars:
            bar.hide()
            bar.deleteLater()
        self.bars = []


class _WarningBar(QWidget):
    TEXT = "AI가 입력 중입니다 — 키보드·마우스를 건드리지 마세요"

    def __init__(self, hotkey: str):
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool
                         | Qt.WindowType.WindowTransparentForInput | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.sub = "마우스를 움직이는 것은 괜찮습니다" + ("   ·   " + hotkey if hotkey else "")  # hotkey: 멈추는 방법 안내

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(176, 58, 46, 242))
        p.drawRoundedRect(self.rect(), 10, 10)
        p.setPen(QColor("white"))
        f = QFont("Malgun Gothic", 13)
        f.setBold(True)
        p.setFont(f)
        p.drawText(QRect(0, 8, self.width(), 26), Qt.AlignmentFlag.AlignCenter, self.TEXT)
        p.setFont(QFont("Malgun Gothic", 9))
        p.drawText(QRect(0, 34, self.width(), 20), Qt.AlignmentFlag.AlignCenter, self.sub)


class LivePicker(QObject):
    picked = Signal(int, int)  # 화면 좌표(물리 픽셀)
    cancelled = Signal()
    _result = Signal(object, object)  # (좌표, identify 결과) — 스레드에서 메인으로

    def __init__(self, client, parent: QObject | None = None):
        super().__init__(parent)
        self.client = client
        self.overlay: _Overlay | None = None
        self._busy = False
        self._want: tuple[int, int] | None = None
        self._last: tuple[int, int] | None = None
        self._done = False
        self._result.connect(self._on_result)

    def start(self) -> None:
        try:
            frame = int(self.client.request("status")["frame"])
        except Exception:  # noqa: BLE001
            self.cancelled.emit()
            return
        self.overlay = _Overlay(window_rect(frame))
        self.overlay.moved.connect(self._on_move)
        self.overlay.clicked.connect(self._on_click)
        self.overlay.escaped.connect(self._on_cancel)
        self.overlay.place()
        self._timer = QTimer(self, interval=80, timeout=self._poll)  # 마우스가 안 움직여도 갱신(창이 바뀐 경우)
        self._timer.start()
        self._on_move(*cursor_pos())

    # --- 마우스 아래 칸 알아내기: 워커 호출은 느릴 수 있어 스레드에서, 최신 위치만 처리
    def _poll(self) -> None:
        if self.overlay is not None:
            self._on_move(*cursor_pos())

    def _on_move(self, x: int, y: int) -> None:
        if (x, y) == self._last:
            return
        self._last = (x, y)
        self._want = (x, y)
        self._kick()

    def _kick(self) -> None:
        if self._busy or self._want is None:
            return
        pt, self._want = self._want, None
        self._busy = True

        def work():
            try:
                res = self.client.request("identify_at", x=pt[0], y=pt[1])
            except Exception:  # noqa: BLE001
                res = {"found": False}
            self._result.emit(pt, res)

        threading.Thread(target=work, daemon=True).start()

    def _on_result(self, pt, res) -> None:
        self._busy = False
        if self.overlay is None:
            return
        c = res.get("control") if res.get("found") else None
        if c:
            self.overlay.highlight = tuple(c["rect"])
            kind = c.get("kind") or ""
            self.overlay.label = ((c.get("label") or c.get("class") or "이름 없음") + (" · " + kind if kind else ""))
        else:
            self.overlay.highlight, self.overlay.label = None, ""
        self.overlay.update()
        self._kick()

    def _on_click(self, x: int, y: int) -> None:
        if self._done:
            return
        self._done = True
        self._close()
        self.picked.emit(x, y)

    def _on_cancel(self) -> None:
        if self._done:
            return
        self._done = True
        self._close()
        self.cancelled.emit()

    def _close(self) -> None:
        if hasattr(self, "_timer"):
            self._timer.stop()
        if self.overlay is not None:
            self.overlay.hide()
            self.overlay.deleteLater()
            self.overlay = None
