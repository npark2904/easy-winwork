"""창 고르기 화면 부품(PySide6). 검사기 GUI와 본 앱(P4)의 창 선택기에서 같이 쓴다.

- WindowPicker: 열린 창 목록(아이콘·프로그램·32비트·관리자 표시) + 실시간 미리보기 + "화면에서 클릭해서 고르기"
- ThumbnailView: DWM 실시간 썸네일(대상 창을 캡처하거나 파일로 남기지 않고 화면에만 비춤)
- ClickPicker: 화면 전체에 거의 투명한 덮개를 씌우고 마우스 아래 창을 빨간 테두리로 표시.
  클릭은 덮개가 받으므로 대상 프로그램의 버튼이 눌리지 않는다.
"""
from __future__ import annotations

import ctypes
import os
from ctypes import wintypes as wt

from PySide6.QtCore import QFileInfo, QPoint, QRect, QSize, Qt, QTimer, Signal, QObject
from PySide6.QtGui import QColor, QFont, QGuiApplication, QIcon, QPainter, QPen
from PySide6.QtWidgets import (QAbstractItemView, QFileIconProvider, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QPushButton, QSizePolicy, QStyle, QVBoxLayout, QWidget)

from . import wininfo as wi

# ------------------------------------------------------------------ DWM 썸네일
dwm = wi.dwmapi


class DWM_THUMBNAIL_PROPERTIES(ctypes.Structure):
    _fields_ = [('dwFlags', wt.DWORD), ('rcDestination', wt.RECT), ('rcSource', wt.RECT), ('opacity', ctypes.c_ubyte),
                ('fVisible', wt.BOOL), ('fSourceClientAreaOnly', wt.BOOL)]


if dwm is not None:
    DwmRegisterThumbnail = wi._f(dwm, 'DwmRegisterThumbnail', ctypes.c_long, wt.HWND, wt.HWND,
                                 ctypes.POINTER(wt.HANDLE))
    DwmUnregisterThumbnail = wi._f(dwm, 'DwmUnregisterThumbnail', ctypes.c_long, wt.HANDLE)
    DwmUpdateThumbnailProperties = wi._f(dwm, 'DwmUpdateThumbnailProperties', ctypes.c_long, wt.HANDLE,
                                         ctypes.POINTER(DWM_THUMBNAIL_PROPERTIES))
    DwmQueryThumbnailSourceSize = wi._f(dwm, 'DwmQueryThumbnailSourceSize', ctypes.c_long, wt.HANDLE,
                                        ctypes.POINTER(wt.SIZE))

TNP_RECTDESTINATION, TNP_OPACITY, TNP_VISIBLE, TNP_CLIENTONLY = 0x1, 0x4, 0x8, 0x10


class ThumbnailView(QWidget):
    """고른 창을 실시간으로 비추는 미리보기. 창을 캡처하지 않는다(DWM이 화면에만 그림)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._src = 0
        self._thumb = None
        self._message = '왼쪽 목록에서 창을 고르세요'
        self.setMinimumSize(260, 180)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._timer = QTimer(self, interval=400, timeout=self._update)

    def set_source(self, hwnd: int, message: str = '') -> None:
        if hwnd == self._src and self._thumb:
            return
        self._unregister()
        self._src = hwnd or 0
        self._message = message or ('미리보기를 표시할 수 없습니다' if hwnd else '왼쪽 목록에서 창을 고르세요')
        if self._src and self.isVisible():
            self._register()
        self.update()

    def _register(self) -> None:
        if dwm is None or not self._src:
            return
        dest = int(self.window().winId())
        h = wt.HANDLE()
        if DwmRegisterThumbnail(dest, self._src, ctypes.byref(h)) == 0:
            self._thumb = h
            self._update()
            self._timer.start()

    def _unregister(self) -> None:
        self._timer.stop()
        if self._thumb is not None:
            DwmUnregisterThumbnail(self._thumb)
            self._thumb = None

    def _update(self) -> None:
        if self._thumb is None:
            return
        if not wi.IsWindow(self._src):
            self._unregister()
            self._message = '창이 닫혔습니다'
            self.update()
            return
        size = wt.SIZE()
        DwmQueryThumbnailSourceSize(self._thumb, ctypes.byref(size))
        dpr = self.devicePixelRatioF()
        pos = self.mapTo(self.window(), QPoint(0, 0))
        W, H = int(self.width() * dpr) - 8, int(self.height() * dpr) - 8
        x0, y0 = int(pos.x() * dpr) + 4, int(pos.y() * dpr) + 4
        visible = self.isVisible() and size.cx > 0 and size.cy > 0 and not wi.IsIconic(self._src)
        if visible:
            k = min(W / size.cx, H / size.cy, 1.0)
            w, h = int(size.cx * k), int(size.cy * k)
            x, y = x0 + (W - w) // 2, y0 + (H - h) // 2
        else:
            x = y = w = h = 0
        p = DWM_THUMBNAIL_PROPERTIES()
        p.dwFlags = TNP_RECTDESTINATION | TNP_VISIBLE | TNP_OPACITY | TNP_CLIENTONLY
        p.rcDestination = wt.RECT(x, y, x + w, y + h)
        p.opacity = 255
        p.fVisible = visible
        p.fSourceClientAreaOnly = False
        DwmUpdateThumbnailProperties(self._thumb, ctypes.byref(p))
        msg = '' if visible else ('최소화된 창입니다. 작업 표시줄에서 그 창을 열어 주세요.'
                                  if wi.IsIconic(self._src) else self._message)
        if msg != getattr(self, '_shown_msg', None):
            self._shown_msg = msg
            self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.fillRect(self.rect(), self.palette().alternateBase())
        p.setPen(QPen(self.palette().mid().color(), 1))
        p.drawRect(self.rect().adjusted(0, 0, -1, -1))
        msg = getattr(self, '_shown_msg', None) if self._thumb is not None else self._message
        if msg:
            p.setPen(self.palette().placeholderText().color())
            p.drawText(self.rect().adjusted(12, 12, -12, -12), Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
                       msg)

    def showEvent(self, e):
        super().showEvent(e)
        if self._src and self._thumb is None:
            QTimer.singleShot(0, self._register)

    def hideEvent(self, e):
        super().hideEvent(e)
        self._unregister()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._update()

    def moveEvent(self, e):
        super().moveEvent(e)
        self._update()

    def closeEvent(self, e):
        self._unregister()
        super().closeEvent(e)


class ThumbOverlay:
    """QML 화면용 DWM 썸네일: 창(dest)의 지정 영역(물리 픽셀)에 다른 창(src)을 비춘다. 캡처하거나 파일로 남기지 않는다."""

    def __init__(self):
        self.dest = self.src = 0
        self._thumb = None

    def show(self, dest: int, src: int, rect: tuple[int, int, int, int]) -> str:
        """'ok' | 'minimized' | 'closed' | 'failed'"""
        if dwm is None:
            return 'failed'
        if not wi.IsWindow(src):
            self.hide()
            return 'closed'
        if (dest, src) != (self.dest, self.src) or self._thumb is None:
            self.hide()
            h = wt.HANDLE()
            if DwmRegisterThumbnail(dest, src, ctypes.byref(h)) != 0:
                return 'failed'
            self._thumb, self.dest, self.src = h, dest, src
        size = wt.SIZE()
        DwmQueryThumbnailSourceSize(self._thumb, ctypes.byref(size))
        x0, y0, W, H = rect
        visible = size.cx > 0 and size.cy > 0 and W > 0 and H > 0 and not wi.IsIconic(src)
        if visible:
            k = min(W / size.cx, H / size.cy, 1.0)
            w, h = int(size.cx * k), int(size.cy * k)
            x, y = x0 + (W - w) // 2, y0 + (H - h) // 2
        else:
            x = y = w = h = 0
        p = DWM_THUMBNAIL_PROPERTIES()
        p.dwFlags = TNP_RECTDESTINATION | TNP_VISIBLE | TNP_OPACITY | TNP_CLIENTONLY
        p.rcDestination = wt.RECT(x, y, x + w, y + h)
        p.opacity = 255
        p.fVisible = visible
        p.fSourceClientAreaOnly = False
        DwmUpdateThumbnailProperties(self._thumb, ctypes.byref(p))
        return 'ok' if visible else 'minimized' if wi.IsIconic(src) else 'failed'

    def hide(self) -> None:
        if self._thumb is not None:
            DwmUnregisterThumbnail(self._thumb)
        self._thumb, self.dest, self.src = None, 0, 0


# ------------------------------------------------------------------ 화면에서 클릭해서 고르기
class _Highlight(QWidget):
    """마우스 아래 창을 감싸는 빨간 테두리. 클릭을 통과시키고 포커스를 가져가지 않는다."""

    def __init__(self):
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.Tool | Qt.WindowType.WindowTransparentForInput
                         | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)

    def place(self, rect):
        l, t, r, b = rect
        wi.SetWindowPos(int(self.winId()), -1, l - 3, t - 3, r - l + 6, b - t + 6, 0x0010 | 0x0040)  # NOACTIVATE|SHOW

    def paintEvent(self, e):
        p = QPainter(self)
        p.setPen(QPen(QColor(230, 40, 40), 5))
        p.drawRect(self.rect().adjusted(2, 2, -3, -3))


class _Overlay(QWidget):
    def __init__(self, owner: 'ClickPicker', screen):
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.Tool)
        self.owner = owner
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setScreen(screen)
        self.setGeometry(screen.geometry())

    def paintEvent(self, e):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(0, 0, 0, 1))  # 거의 투명하지만 클릭은 받음
        title = self.owner.hover_title
        lines = ['고를 프로그램 창을 클릭하세요   (취소: Esc 또는 오른쪽 클릭)']
        if title:
            lines.append('▶ ' + title)
        f = QFont(self.font())
        f.setPointSize(13)
        p.setFont(f)
        fm = p.fontMetrics()
        w = max(fm.horizontalAdvance(s) for s in lines) + 40
        h = fm.height() * len(lines) + 24
        box = QRect((self.width() - w) // 2, 24, w, h)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setBrush(QColor(30, 30, 30, 225))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRoundedRect(box, 10, 10)
        p.setPen(QColor(255, 255, 255))
        p.drawText(box, Qt.AlignmentFlag.AlignCenter, '\n'.join(lines))

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.owner.finish(True)
        else:
            self.owner.finish(False)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Escape:
            self.owner.finish(False)


class ClickPicker(QObject):
    """start() 후 사용자가 화면의 창을 클릭하면 picked(hwnd), 취소하면 cancelled."""
    picked = Signal(int)
    cancelled = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.overlays: list[_Overlay] = []
        self.frame: _Highlight | None = None
        self.hover = 0
        self.hover_title = ''
        self._timer = QTimer(self, interval=60, timeout=self._track)

    def start(self) -> None:
        self.overlays = [_Overlay(self, s) for s in QGuiApplication.screens()]
        for o in self.overlays:
            o.show()
        self.frame = _Highlight()
        self.overlays[0].activateWindow()
        self.overlays[0].setFocus()
        self._timer.start()

    def _own(self) -> set[int]:
        own = {int(o.winId()) for o in self.overlays}
        if self.frame is not None:
            own.add(int(self.frame.winId()))
        return own

    def _track(self) -> None:
        x, y = wi.cursor_pos()
        h = wi.top_window_at(x, y, self._own(), exclude_pid=os.getpid())
        if h != self.hover:
            self.hover = h
            self.hover_title = wi.text_of(h) if h else ''
            if h:
                if not self.frame.isVisible():
                    self.frame.show()  # 먼저 보여야 Qt가 크기를 기본값으로 되돌리지 않음
                self.frame.place(wi.window_rect(h))
            else:
                self.frame.hide()
            for o in self.overlays:
                o.update()

    def finish(self, ok: bool) -> None:
        self._timer.stop()
        if ok:
            self._track()
        h = self.hover if ok else 0
        for o in self.overlays:
            o.close()
            o.deleteLater()
        if self.frame is not None:
            self.frame.close()
            self.frame.deleteLater()
        self.overlays, self.frame, self.hover, self.hover_title = [], None, 0, ''
        if h:
            self.picked.emit(h)
        else:
            self.cancelled.emit()


# ------------------------------------------------------------------ 창 목록 + 미리보기
class WindowPicker(QWidget):
    """열린 창을 고르는 부품. selectionChanged(WinInfo|None), activated(WinInfo)(더블클릭)."""
    selectionChanged = Signal(object)
    activated = Signal(object)

    def __init__(self, parent=None, exclude_pids: set[int] | None = None, refresh_ms: int = 2000,
                 exclude_hwnds: set[int] | None = None):
        super().__init__(parent)
        self.exclude_pids = {os.getpid()} if exclude_pids is None else set(exclude_pids)
        self.exclude_hwnds = set(exclude_hwnds or ())  # 이미 사용 중인 창 등 목록에서 뺄 창
        self._infos: dict[int, wi.WinInfo] = {}
        self._icons: dict[str, QIcon] = {}
        self._iconer = QFileIconProvider()
        self._sig = None
        self._extra: set[int] = set()  # 목록 규칙엔 안 맞지만 사용자가 클릭으로 고른 창

        self.filter = QLineEdit(placeholderText='창 이름이나 프로그램 이름으로 찾기')
        self.filter.textChanged.connect(self._apply_filter)
        self.list = QListWidget()
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.list.setIconSize(QSize(32, 32))
        self.list.setSpacing(2)
        self.list.setUniformItemSizes(True)
        self.list.currentItemChanged.connect(self._on_current)
        self.list.itemDoubleClicked.connect(lambda it: self.activated.emit(self._infos.get(it.data(Qt.ItemDataRole.UserRole))))
        self.btn_click = QPushButton('🎯  화면에서 클릭해서 고르기')
        self.btn_click.setToolTip('이 창이 잠시 사라지고, 고를 프로그램 창을 마우스로 클릭하면 됩니다.')
        self.btn_click.clicked.connect(self.pick_by_click)
        self.btn_refresh = QPushButton('새로고침')
        self.btn_refresh.clicked.connect(self.refresh)
        self.preview = ThumbnailView()
        self.detail = QLabel()
        self.detail.setWordWrap(True)
        self.detail.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)

        left = QVBoxLayout()
        left.addWidget(self.filter)
        left.addWidget(self.list, 1)
        row = QHBoxLayout()
        row.addWidget(self.btn_click, 1)
        row.addWidget(self.btn_refresh)
        left.addLayout(row)
        right = QVBoxLayout()
        right.addWidget(self.preview, 1)
        right.addWidget(self.detail)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addLayout(left, 5)
        lay.addLayout(right, 6)

        self.clicker = ClickPicker(self)
        self.clicker.picked.connect(self._on_clicked)
        self.clicker.cancelled.connect(self._restore_window)
        self._timer = QTimer(self, interval=refresh_ms, timeout=self.refresh)
        self.refresh()
        self._timer.start()

    # -- 공개
    def current(self) -> wi.WinInfo | None:
        it = self.list.currentItem()
        return self._infos.get(it.data(Qt.ItemDataRole.UserRole)) if it else None

    def select_hwnd(self, hwnd: int) -> bool:
        if hwnd not in self._infos:
            self.refresh()
        for i in range(self.list.count()):
            it = self.list.item(i)
            if it.data(Qt.ItemDataRole.UserRole) == hwnd:
                it.setHidden(False)
                self.list.setCurrentItem(it)
                self.list.scrollToItem(it)
                return True
        return False

    def pick_by_click(self) -> None:
        self.window().hide()
        QTimer.singleShot(200, self.clicker.start)

    def set_auto_refresh(self, on: bool) -> None:
        self._timer.start() if on else self._timer.stop()

    # -- 내부
    def _icon(self, path: str) -> QIcon:
        if path not in self._icons:
            ic = self._iconer.icon(QFileInfo(path)) if path else QIcon()
            if ic.isNull():
                ic = self.style().standardIcon(QStyle.StandardPixmap.SP_ComputerIcon)
            self._icons[path] = ic
        return self._icons[path]

    def refresh(self) -> None:
        infos = [i for i in wi.list_windows(self.exclude_pids) if i.hwnd not in self.exclude_hwnds]
        listed = {i.hwnd for i in infos}
        self._extra = {h for h in self._extra if wi.IsWindow(h)}
        infos += [wi.window_info(h) for h in sorted(self._extra - listed - self.exclude_hwnds)]
        sig = [(i.hwnd, i.title, tuple(i.badges())) for i in infos]
        if sig == self._sig:
            return
        self._sig = sig
        cur = self.current()
        self._infos = {i.hwnd: i for i in infos}
        self.list.blockSignals(True)
        self.list.clear()
        for i in infos:
            meta = ' · '.join([i.exe_name] + i.badges())
            it = QListWidgetItem(self._icon(i.exe_path), f'{i.title}\n{meta}')
            it.setData(Qt.ItemDataRole.UserRole, i.hwnd)
            it.setToolTip(f'{i.title}\n{i.exe_path or i.exe_name}')
            self.list.addItem(it)
        self.list.blockSignals(False)
        self._apply_filter(self.filter.text())
        if cur and cur.hwnd in self._infos:
            self.select_hwnd(cur.hwnd)
        elif cur:
            self.list.setCurrentItem(None)
            self._on_current(None, None)

    def _apply_filter(self, text: str) -> None:
        t = text.strip().lower()
        for i in range(self.list.count()):
            it = self.list.item(i)
            it.setHidden(bool(t) and t not in it.text().lower())

    def _on_current(self, it, _prev) -> None:
        info = self._infos.get(it.data(Qt.ItemDataRole.UserRole)) if it else None
        if info:
            l, t, r, b = info.rect
            lines = [f'<b>{_esc(info.title)}</b>', f'프로그램: {_esc(info.exe_name)}',
                     f'크기: {r - l} × {b - t}']
            if info.badges():
                lines.append('표시: ' + ', '.join(info.badges()))
            if info.needs_admin:
                lines.append('<span style="color:#c0392b">이 프로그램은 관리자 권한으로 실행 중입니다. '
                             '조작하려면 관리자 권한 확인이 필요합니다.</span>')
            self.detail.setText('<br>'.join(lines))
            self.preview.set_source(info.hwnd)
        else:
            self.detail.setText('')
            self.preview.set_source(0)
        self.selectionChanged.emit(info)

    def _restore_window(self) -> None:
        w = self.window()
        w.show()
        w.raise_()
        w.activateWindow()

    def _on_clicked(self, hwnd: int) -> None:
        self._restore_window()
        self.filter.clear()
        if hwnd not in self._infos:
            self._extra.add(hwnd)
            self._sig = None
            self.refresh()
        if not self.select_hwnd(hwnd):
            self.detail.setText('고른 창은 목록에 올릴 수 없는 창입니다(작은 도구 창 등). 프로그램의 큰 창을 골라 주세요.')


def _esc(s: str) -> str:
    return s.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')
