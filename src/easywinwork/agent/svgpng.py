"""svg 그림을 PNG로 그린다(이미 있는 Qt의 QtSvg, 새 설치 없음). 웹 편집기는 대개 글 속 svg를 버리므로
web_insert_rich에 든 svg는 실행층이 PNG로 바꿔 그림 붙이기 경로로 넣는다(F3, doc/WEB_BROWSER.md).

그리기 전에 바깥 주소를 부르는 요소(image·use의 바깥 주소·foreignObject·script·style 안 url)를 지운다.
"""
from __future__ import annotations

import base64
import re
import threading

MAX_SIDE = 1600  # 그린 그림의 긴 변 상한(픽셀)
MAX_SVGS = 12    # 한 번에 바꾸는 svg 수
SVG_RE = re.compile(r"<svg\b[\s\S]*?</svg\s*>", re.I)
_DROP = re.compile(r"<(script|foreignObject|style|image|iframe)\b[\s\S]*?(</\1\s*>|/>)", re.I)
_ATTR_URL = re.compile(r"""\s(?:xlink:)?href\s*=\s*(["'])(?!#)[^"']*\1""", re.I)
_CSS_URL = re.compile(r"url\(\s*(?!#)[^)]*\)", re.I)
_EVENT = re.compile(r"""\son\w+\s*=\s*(["'])[\s\S]*?\1""", re.I)
_lock = threading.Lock()


class SvgError(Exception):
    pass


def clean(svg: str) -> str:
    """바깥 주소·스크립트를 지운 svg 글."""
    s = _DROP.sub("", svg)
    s = _ATTR_URL.sub("", s)
    s = _CSS_URL.sub("none", s)
    s = _EVENT.sub("", s)
    if "xmlns=" not in s[:300]:
        s = s.replace("<svg", '<svg xmlns="http://www.w3.org/2000/svg"', 1)
    return s


def _ensure_gui() -> None:
    """글자를 그리려면 QGuiApplication이 있어야 한다. 앱 안에서는 이미 있고, 없으면 주 스레드에서만 화면 없이 만든다.

    만들 때는 위젯도 되는 QApplication으로 만든다: 위젯 없는 QGuiApplication이 남으면 같은 프로세스가 나중에 위젯을 만들 때
    Qt가 프로세스를 끝낸다(실측: 전체 시험이 창 고르기 위젯 시험에서 요약 없이 끝남). 화면 없음(offscreen) 설정은 만드는 동안만
    두고 되돌린다: 환경 변수로 남기면 이 프로세스가 띄우는 자식(모의 폼·다른 Qt 프로그램)까지 창 없이 떠서 찾을 수 없다(실측)."""
    from PySide6.QtCore import QCoreApplication
    from PySide6.QtGui import QGuiApplication

    if isinstance(QCoreApplication.instance(), QGuiApplication):
        return
    if QCoreApplication.instance() is not None or threading.current_thread() is not threading.main_thread():
        raise SvgError("그림을 그릴 화면 환경이 없습니다")
    import os

    from PySide6.QtWidgets import QApplication

    had = os.environ.get("QT_QPA_PLATFORM")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    try:
        QApplication([])  # 프로세스가 끝날 때까지 둔다
    finally:
        if had is None:
            os.environ.pop("QT_QPA_PLATFORM", None)


def render_png(svg: str) -> tuple[bytes, int, int]:
    """svg 글 → (PNG 바이트, 너비, 높이). 그리지 못하면 SvgError."""
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QRectF
    from PySide6.QtGui import QColor, QImage, QPainter
    from PySide6.QtSvg import QSvgRenderer

    with _lock:
        _ensure_gui()
        r = QSvgRenderer(QByteArray(clean(svg).encode("utf-8")))
        if not r.isValid():
            raise SvgError("svg를 읽지 못했습니다(형식 오류)")
        size = r.defaultSize()
        w, h = size.width(), size.height()
        if w <= 0 or h <= 0:
            vb = r.viewBoxF()
            w, h = int(vb.width()) or 600, int(vb.height()) or 400
        k = min(1.0, MAX_SIDE / max(w, h))  # 원래 크기 그대로(편집기는 그림을 픽셀 크기대로 보이므로 키우면 모양이 달라짐)
        W, H = max(1, round(w * k)), max(1, round(h * k))
        img = QImage(W, H, QImage.Format.Format_ARGB32)
        img.fill(QColor("white"))  # 문서 바탕과 같게(투명하면 어두운 화면에서 글자가 안 보임)
        p = QPainter(img)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        r.render(p, QRectF(0, 0, W, H))
        p.end()
        ba = QByteArray()
        buf = QBuffer(ba)
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        img.save(buf, "PNG")
        return bytes(ba.data()), W, H


def split_html(html: str, start: int = 1, tag: str = "") -> tuple[str, list[dict], list[str]]:
    """html 속 svg를 그림 자리표(글자)로 바꾸고 각 svg를 PNG로 그린다.
    (자리표가 든 html, [{marker, png_base64, w, h}], 그리지 못한 svg의 이유 목록). 그리지 못한 svg는 html에 그대로 둔다.
    start는 첫 자리표 번호(앞에 다른 그림 자리표가 있으면 그 다음 번호부터, 5차 G25). tag는 실행층이 부를 때마다 만든 무작위 표(자리표에 넣는다)."""
    pics: list[dict] = []
    failed: list[str] = []

    def one(m: re.Match) -> str:
        if len(pics) >= MAX_SVGS:
            failed.append("svg가 %d개를 넘어 나머지는 바꾸지 않았습니다" % MAX_SVGS)
            return m.group(0)
        try:
            png, w, h = render_png(m.group(0))
        except Exception as e:  # noqa: BLE001 - 못 그리면 svg 그대로(편집기가 받으면 들어감)
            failed.append(str(e)[:120])
            return m.group(0)
        marker = "[[EWW-PIC-%s%d]]" % (tag + "-" if tag else "", len(pics) + start)
        pics.append({"marker": marker, "png_base64": base64.b64encode(png).decode("ascii"), "w": w, "h": h})
        return "<p>%s</p>" % marker

    return SVG_RE.sub(one, html), pics, failed
