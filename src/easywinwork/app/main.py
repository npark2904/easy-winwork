"""GUI 시작점: Qt 앱 + QML 화면 + 컨트롤러 + 트레이 아이콘. 명세: doc/specs/chat-ui.md"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from PySide6.QtCore import QObject, QUrl, Qt
from PySide6.QtGui import QAction, QGuiApplication, QIcon, QPainter, QPixmap, QColor, QFont
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkProxy
from PySide6.QtQml import QQmlApplicationEngine, QQmlNetworkAccessManagerFactory
from PySide6.QtQuick import QQuickWindow
from PySide6.QtQuickControls2 import QQuickStyle
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from .controller import ChatController
from .icons import DocStyler, IconProvider
from .models import ImageStore

QML_DIR = Path(__file__).resolve().parent / "qml"


def _icon() -> QIcon:
    pm = QPixmap(64, 64)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setBrush(QColor("#2f6fed"))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawRoundedRect(4, 4, 56, 56, 14, 14)
    p.setPen(QColor("white"))
    f = QFont("Malgun Gothic", 26)
    f.setBold(True)
    p.setFont(f)
    p.drawText(pm.rect(), Qt.AlignmentFlag.AlignCenter, "E")
    p.end()
    return QIcon(pm)


class NoNetworkFactory(QQmlNetworkAccessManagerFactory):
    """화면(QML)이 스스로 바깥에 요청을 보내지 못하게 한다(5차 G1의 둘째 방어선).

    화면의 그림·글꼴·부품은 모두 로컬이다. 글 부품이 실수로 서식 글이 되어 `<img src=주소>`를 받으려 해도
    받는 곳이 없는 프록시로 보내 바로 실패하게 한다. 링크 열기·웹 조작은 화면이 아니라 다른 길(확인 창, 워커)로 간다."""

    def __init__(self):
        super().__init__()
        self._made: list[QNetworkAccessManager] = []  # 파이썬 쪽 참조를 잡아 둔다(엔진이 쓰는 동안 사라지지 않게)

    def create(self, parent):
        nam = QNetworkAccessManager(parent)
        nam.setProxy(QNetworkProxy(QNetworkProxy.ProxyType.HttpProxy, "127.0.0.1", 9))
        self._made.append(nam)
        return nam


class App(QObject):
    """엔진·컨트롤러·트레이를 묶어 둔다(테스트에서도 같은 조립을 쓴다)."""

    def __init__(self, controller: ChatController | None = None, images: ImageStore | None = None,
                 tray: bool = True):
        super().__init__()
        # 글자를 Windows 고유 방식(ClearType)으로 그린다. Qt Quick 기본(거리장)은 작은 글자가 번져 보인다. 창을 만들기 전에 정해야 한다.
        # 다만 배율이 125·150%처럼 소수이면 고유 방식은 '-'·'—' 같은 가는 획이 사라지거나 줄이 어긋나, 그때는 Qt 방식을 쓴다.
        fractional = any(abs(s.devicePixelRatio() - round(s.devicePixelRatio())) > 0.01 for s in QGuiApplication.screens())
        QQuickWindow.setTextRenderType(QQuickWindow.TextRenderType.QtTextRendering if fractional
                                       else QQuickWindow.TextRenderType.NativeTextRendering)
        self.images = images or ImageStore()
        self.controller = controller or ChatController(images=self.images)
        self.images = self.controller.images
        self.engine = QQmlApplicationEngine()
        self._no_net = NoNetworkFactory()
        self.engine.setNetworkAccessManagerFactory(self._no_net)
        self.qml_warnings: list[str] = []
        self.engine.warnings.connect(self._on_warnings)
        self.engine.addImageProvider("eww", self.images)
        self.engine.addImageProvider("icon", IconProvider())
        self.engine.addImportPath(str(QML_DIR.parent))
        ctx = self.engine.rootContext()
        c = self.controller
        ctx.setContextProperty("controller", c)
        self.styler = DocStyler()
        ctx.setContextProperty("docStyler", self.styler)
        ctx.setContextProperty("chatModel", c.chat)
        ctx.setContextProperty("convModel", c.convs)
        ctx.setContextProperty("attachModel", c.attach)
        ctx.setContextProperty("useModel", c.use)
        ctx.setContextProperty("openWinModel", c.openwins)
        ctx.setContextProperty("runLogModel", c.runlog)
        ctx.setContextProperty("learn", c.learn)
        ctx.setContextProperty("wizard", c.wizard)
        self.engine.load(QUrl.fromLocalFile(str(QML_DIR / "Main.qml")))
        if not self.engine.rootObjects():
            raise RuntimeError("화면(QML)을 불러오지 못했습니다.")
        self.window = self.engine.rootObjects()[0]
        self.tray = self._make_tray() if tray and QSystemTrayIcon.isSystemTrayAvailable() else None
        self._quitting = False
        self.window.closing.connect(self._on_closing)
        self.notifications: list[tuple[str, str]] = []
        self.controller.attentionRequested.connect(self._on_attention)

    def _on_warnings(self, warnings) -> None:
        for w in warnings:
            msg = w.toString()
            self.qml_warnings.append(msg)
            print("QML:", msg, file=sys.stderr)

    def _on_attention(self, title: str, msg: str) -> None:
        """창이 활성(앞에서 보는 중)이 아닐 때만 알린다: 작업표시줄 깜박임 + 트레이 말풍선."""
        if self.window.isActive() and self.window.isVisible():
            return
        self.notifications.append((title, msg))
        del self.notifications[:-20]
        try:
            self.window.alert(0)
        except Exception:  # noqa: BLE001
            pass
        if self.tray is not None:
            self.tray.showMessage(title, msg, QSystemTrayIcon.MessageIcon.Information, 4000)

    def _make_tray(self) -> QSystemTrayIcon:
        t = QSystemTrayIcon(_icon(), self)
        m = QMenu()
        a_open = QAction("열기", m)
        a_open.triggered.connect(self.show_window)
        a_stop = QAction("중지", m)
        a_stop.triggered.connect(self.controller.stop)
        a_quit = QAction("종료", m)
        a_quit.triggered.connect(self.quit)
        for a in (a_open, a_stop, a_quit):
            m.addAction(a)
        t._menu = m  # 파이썬 쪽 참조 유지
        t._actions = (a_open, a_stop, a_quit)
        t.setContextMenu(m)
        t.setToolTip("EasyWinWork")
        t.activated.connect(lambda r: self.show_window() if r == QSystemTrayIcon.ActivationReason.Trigger else None)
        t.messageClicked.connect(self.show_window)
        t.show()
        return t

    def show_window(self) -> None:
        if self.window.windowStates() & Qt.WindowState.WindowMinimized:
            self.window.showNormal()
        self.window.show()
        self.window.raise_()
        self.window.requestActivate()

    def _on_closing(self, close) -> None:
        if self.tray is not None and self.controller.settings.hide_to_tray and not self._quitting:
            close.setAccepted(False)  # 닫지 않고 트레이로
            self.window.hide()
            if not getattr(self, "_told", False):
                self._told = True
                self.tray.showMessage("EasyWinWork", "트레이에서 계속 실행 중입니다. 완전히 끝내려면 아이콘을 우클릭 → 종료",
                                      QSystemTrayIcon.MessageIcon.Information, 4000)
        else:
            self.quit()

    def quit(self) -> None:
        self._quitting = True
        self.controller.shutdown()
        if self.tray is not None:
            self.tray.hide()
        QGuiApplication.quit()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="easywinwork gui")
    ap.add_argument("--demo", action="store_true", help="AI 없이 모든 종류의 카드를 보여 주는 시연 화면")
    ap.add_argument("--auto-attach", action="store_true", help="실행 중인 창 중 화면 지도가 있는 첫 프로그램에 바로 연결")
    a = ap.parse_args(argv)
    QQuickStyle.setStyle("Basic")
    app = QApplication(sys.argv[:1])
    app.setQuitOnLastWindowClosed(False)
    app.setApplicationName("EasyWinWork")
    app.setWindowIcon(_icon())
    f = app.font()
    f.setFamily("Malgun Gothic")
    app.setFont(f)
    gui = App()
    if a.demo:
        gui.controller.loadDemo()
    else:
        gui.controller.startupAuthCheck()
        gui.controller.wizard.startupCheck()
        gui.controller.startWindowWatch()
    if a.auto_attach:
        _auto_attach(gui.controller)
    try:
        return app.exec()
    finally:
        gui.controller.shutdown()


def _auto_attach(c: ChatController) -> None:
    from ..agent.session import find_app_for_window
    from ..winpick.wininfo import list_windows

    for w in list_windows():
        if find_app_for_window(w.cls, w.title):
            c.attachWindow(w.hwnd, w.cls, w.title, bool(w.elevated))
            return


if __name__ == "__main__":
    sys.exit(main())
