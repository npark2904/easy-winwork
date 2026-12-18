"""붙일 그림을 8비트 RGB/RGBA PNG(필터 없음)로 바꾼다(앱 프로세스에서만: Qt의 그림 읽기를 쓴다).

워커(`automation/win32.png_to_dib`)는 클립보드에 CF_DIB를 만들려면 PNG를 읽어야 하고, 스토어 앱(원노트 등)은 CF_DIB가 있어야 붙는다.
JPEG·GIF·WEBP·BMP·팔레트·흑백·16비트·비월 PNG를 모두 같은 모양으로 맞춰 보낸다. `QGuiApplication` 없이도 동작한다(그림 읽기·쓰기만 씀).
"""
from __future__ import annotations

import struct

from ..imgutil import MAX_PIXELS, png_encode

MAX_SIDE = 2560  # 이보다 긴 변은 줄인다(붙일 그림에 충분하고, 워커가 파이썬으로 읽는 시간·파이프 크기를 묶는다)
KEEP_PIXELS = 1_000_000  # 이 이하의 8비트 RGB/RGBA PNG는 그대로 보낸다(워커가 바로 읽을 수 있고, 줄 필터를 푸는 시간도 짧다)


def _plain_png(data: bytes) -> bool:
    if not data.startswith(b"\x89PNG\r\n\x1a\n") or len(data) < 29 or data[12:16] != b"IHDR":
        return False
    w, h, depth, ctype, _, _, inter = struct.unpack(">IIBBBBB", data[16:29])
    return depth == 8 and ctype in (2, 6) and not inter and w * h <= KEEP_PIXELS


def normalize_png(data: bytes) -> bytes:
    """어떤 그림 바이트든 8비트 RGBA(투명이 없으면 RGB) PNG로. 열 수 없거나 너무 크면 ValueError."""
    if _plain_png(data):
        return data
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice
    from PySide6.QtGui import QImage, QImageReader

    ba = QByteArray(data)
    buf = QBuffer(ba)
    buf.open(QIODevice.OpenModeFlag.ReadOnly)
    reader = QImageReader(buf)
    size = reader.size()
    if size.isValid() and size.width() * size.height() > MAX_PIXELS:
        raise ValueError("그림이 너무 큽니다(%dx%d 픽셀)." % (size.width(), size.height()))
    reader.setAutoTransform(True)  # 휴대폰 사진의 회전 정보
    img = reader.read()
    if img.isNull():
        raise ValueError("그림을 열지 못했습니다(깨졌거나 지원하지 않는 형식: %s)." % (reader.errorString() or "알 수 없음"))
    alpha = img.hasAlphaChannel()
    if max(img.width(), img.height()) > MAX_SIDE:
        from PySide6.QtCore import Qt

        side = Qt.AspectRatioMode.KeepAspectRatio
        img = img.scaled(MAX_SIDE, MAX_SIDE, side, Qt.TransformationMode.SmoothTransformation)
    img = img.convertToFormat(QImage.Format.Format_RGBA8888 if alpha else QImage.Format.Format_RGB888)
    w, h, bpp = img.width(), img.height(), 4 if alpha else 3
    raw, stride = bytes(img.constBits()), img.bytesPerLine()
    return png_encode(w, h, bpp, [raw[y * stride:y * stride + w * bpp] for y in range(h)])
