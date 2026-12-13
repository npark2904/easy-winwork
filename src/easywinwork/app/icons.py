"""선 아이콘 한 세트(24x24 격자, 둥근 끝)와 QML용 이미지 제공자. 화면에서는 Icon.qml이 image://icon/<이름>/<색>/<굵기>[/f] 로 부른다.

이모지 대신 쓴다(이모지는 환경에 따라 깨진다). 아이콘을 더하려면 PATHS에 SVG 경로를 추가하면 된다.
"""
from __future__ import annotations

from PySide6.QtCore import QByteArray, QObject, QSize, Qt, Slot
from PySide6.QtGui import QColor, QImage, QPainter, QTextCharFormat, QTextCursor
from PySide6.QtQuick import QQuickImageProvider, QQuickTextDocument
from PySide6.QtSvg import QSvgRenderer

PATHS = {
    "plus": "M12 5v14M5 12h14",
    "send": "M12 19V5M5 12l7-7 7 7",
    "stop": "M7 7h10v10H7z",
    "clip": "M20 11.5l-8.2 8.2a5 5 0 0 1-7.1-7.1l8.5-8.5a3.3 3.3 0 0 1 4.7 4.7l-8.5 8.5a1.7 1.7 0 0 1-2.4-2.4l7.8-7.8",
    "globe": "M12 3a9 9 0 1 0 0 18a9 9 0 0 0 0-18zM3 12h18M12 3c2.5 2.7 3.8 5.7 3.8 9s-1.3 6.3-3.8 9c-2.5-2.7-3.8-5.7-3.8-9S9.5 5.7 12 3z",
    "trash": "M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3",
    "sliders": "M4 8h8M16 8h4M4 16h4M12 16h8M14 5v6M10 13v6",
    "book": "M5 4h13a1 1 0 0 1 1 1v14a1 1 0 0 1-1 1H7a2 2 0 0 1-2-2zM5 18a2 2 0 0 1 2-2h12",
    "map": "M9 4L3 6v14l6-2 6 2 6-2V4l-6 2zM9 4v14M15 6v14",
    "down": "M6 9l6 6 6-6",
    "up": "M6 15l6-6 6 6",
    "check": "M5 12.5l4.5 4.5L19 7",
    "x": "M6 6l12 12M18 6L6 18",
    "alert": "M12 4L2.5 20h19zM12 10v4M12 17v.01",
    "info": "M12 3a9 9 0 1 0 0 18a9 9 0 0 0 0-18zM12 11v5M12 8v.01",
    "shield": "M12 3l8 3v6c0 4.5-3.2 8-8 9-4.8-1-8-4.5-8-9V6zM9 12l2 2 4-4",
    "pointer": "M5 3l14 7-6 2-2 6z",
    "eye": "M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12zM12 9.5a2.5 2.5 0 1 0 0 5a2.5 2.5 0 0 0 0-5z",
    "window": "M3 5h18v14H3zM3 9h18",
    "panel": "M3 5h18v14H3zM15 5v14",
    "search": "M11 4a7 7 0 1 0 0 14a7 7 0 0 0 0-14zM21 21l-5-5",
    "arrowdown": "M12 5v14M5 12l7 7 7-7",
    "help": "M12 3a9 9 0 1 0 0 18a9 9 0 0 0 0-18zM9.5 9.5a2.5 2.5 0 0 1 5 .3c0 1.6-2.5 2-2.5 3.7M12 17v.01",
    "target": "M12 6a6 6 0 1 0 0 12a6 6 0 0 0 0-12zM12 2v4M12 18v4M2 12h4M18 12h4",
    "copy": "M9 9h11v11H9zM5 15V4h11",
    "spinner": "M12 3a9 9 0 0 1 9 9",
    "pin": "M12 21s-6-5.6-6-11a6 6 0 0 1 12 0c0 5.4-6 11-6 11zM12 7.5a2.5 2.5 0 1 0 0 5a2.5 2.5 0 0 0 0-5z",
    "circle": "M12 5a7 7 0 1 0 0 14a7 7 0 0 0 0-14z",
    "minus": "M5 12h14",
    "minimize": "M4 14h6v6M20 10h-6V4M14 10l7-7M3 21l7-7",
    "pushpin": "M12 17v5M9 10.8a2 2 0 0 1-1.1 1.8l-1.8.9A2 2 0 0 0 5 15.2V16a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1v-.8a2 2 0 0 0-1.1-1.8l-1.8-.9A2 2 0 0 1 15 10.8V7a1 1 0 0 1 1-1 2 2 0 0 0 0-4H8a2 2 0 0 0 0 4 1 1 0 0 1 1 1z",
    "star": "M12 3l2.7 5.6 6.1.9-4.4 4.3 1 6.1L12 17l-5.4 2.9 1-6.1-4.4-4.3 6.1-.9z",
    "bell": "M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9M10.3 21a1.9 1.9 0 0 0 3.4 0",
    "quote": "M3 21c3 0 7-1 7-8V5H4v8h4M14 21c3 0 7-1 7-8V5h-6v8h4",
    "refresh": "M3 12a9 9 0 0 1 15-6.7L21 8M21 3v5h-5M21 12a9 9 0 0 1-15 6.7L3 16M3 21v-5h5",
    "download": "M12 3v12M7 10l5 5 5-5M4 20h16",
}


def svg_for(name: str, color: str = "#000000", weight: float = 2.0, filled: bool = False) -> str:
    fill = color if filled else "none"
    return ("<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='%s' stroke='%s' stroke-width='%s' "
            "stroke-linecap='round' stroke-linejoin='round'><path d='%s'/></svg>") % (fill, color, weight, PATHS.get(name, ""))


class IconProvider(QQuickImageProvider):
    """image://icon/<이름>/<#색(# 없이 6자리)>/<굵기>[/f]  → 투명 바탕의 선 아이콘(동기 렌더링이라 처음부터 보인다)."""

    def __init__(self) -> None:
        super().__init__(QQuickImageProvider.ImageType.Image)

    def requestImage(self, id: str, size: QSize, requested: QSize):  # noqa: A002
        parts = id.split("?")[0].split("/")
        name = parts[0] if parts else ""
        color = "#" + (parts[1] if len(parts) > 1 and len(parts[1]) == 6 else "000000")
        try:
            weight = float(parts[2]) if len(parts) > 2 else 2.0
        except ValueError:
            weight = 2.0
        w = requested.width() if requested.width() > 0 else 24
        h = requested.height() if requested.height() > 0 else 24
        img = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(Qt.GlobalColor.transparent)
        r = QSvgRenderer(QByteArray(svg_for(name, color, weight, "f" in parts[3:]).encode("utf-8")))
        p = QPainter(img)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r.render(p)
        p.end()
        size.setWidth(w)
        size.setHeight(h)
        return img


class DocStyler(QObject):
    """TextEdit(마크다운) 안의 링크 색을 테마 색으로 바꾼다(TextEdit에는 링크 색 속성이 없다). QML: docStyler.linkColor(textDocument, color)"""

    @Slot(QQuickTextDocument, QColor)
    def linkColor(self, qdoc, color) -> None:
        doc = qdoc.textDocument() if qdoc is not None else None
        if doc is None:
            return
        block = doc.begin()
        while block.isValid():
            it = block.begin()
            while not it.atEnd():
                frag = it.fragment()
                if frag.isValid() and frag.charFormat().isAnchor():
                    cur = QTextCursor(doc)
                    cur.setPosition(frag.position())
                    cur.setPosition(frag.position() + frag.length(), QTextCursor.MoveMode.KeepAnchor)
                    fmt = QTextCharFormat()
                    fmt.setForeground(color)
                    cur.mergeCharFormat(fmt)
                it += 1
            block = block.next()
