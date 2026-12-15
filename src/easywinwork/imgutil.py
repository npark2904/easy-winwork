"""PNG 읽기·쓰기·자르기(표준 라이브러리만, 새 의존성 없음). 8비트 RGB/RGBA, 비월(non-interlaced)만 다룬다.

쓰는 곳: 그림 붙여넣기용 클립보드 DIB(`automation/win32.png_to_dib`), 다른 창 그림의 영역 자르기(`agent/toolexec`의 `region`).
"""
from __future__ import annotations

import struct
import zlib

MAX_PIXELS = 40_000_000


def png_decode(png: bytes) -> tuple[int, int, int, list[bytearray]] | None:
    """(너비, 높이, 픽셀당 바이트 3|4, 위에서 아래로 줄 목록). 다루지 않는 형식이면 None."""
    if not png.startswith(b"\x89PNG\r\n\x1a\n"):
        return None
    pos, idat, ihdr = 8, bytearray(), None
    while pos + 8 <= len(png):
        n, t = struct.unpack(">I4s", png[pos:pos + 8])
        d = png[pos + 8:pos + 8 + n]
        if t == b"IHDR":
            ihdr = struct.unpack(">IIBBBBB", d)
        elif t == b"IDAT":
            idat += d
        elif t == b"IEND":
            break
        pos += 12 + n
    if not ihdr:
        return None
    W, H, depth, ctype, _, _, inter = ihdr
    if depth != 8 or ctype not in (2, 6) or inter or W * H > MAX_PIXELS:
        return None
    bpp = 3 if ctype == 2 else 4
    raw, stride = zlib.decompress(bytes(idat)), W * bpp
    rows, prev, i = [], bytearray(stride), 0
    for _ in range(H):
        f, line = raw[i], bytearray(raw[i + 1:i + 1 + stride])
        i += 1 + stride
        if f == 1:
            for x in range(bpp, stride):
                line[x] = (line[x] + line[x - bpp]) & 255
        elif f == 2:
            for x in range(stride):
                line[x] = (line[x] + prev[x]) & 255
        elif f == 3:
            for x in range(stride):
                a = line[x - bpp] if x >= bpp else 0
                line[x] = (line[x] + ((a + prev[x]) >> 1)) & 255
        elif f == 4:
            for x in range(stride):
                a = line[x - bpp] if x >= bpp else 0
                b, c = prev[x], (prev[x - bpp] if x >= bpp else 0)
                pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
                line[x] = (line[x] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
        rows.append(line)
        prev = line
    return W, H, bpp, rows


def png_encode(W: int, H: int, bpp: int, rows: list[bytes]) -> bytes:
    def chunk(t, d):
        c = struct.pack(">I", len(d)) + t + d
        return c + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)

    raw = b"".join(b"\x00" + bytes(r) for r in rows)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", W, H, 8, 2 if bpp == 3 else 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))


def png_crop(png: bytes, x: float, y: float, w: float, h: float) -> bytes | None:
    """그림 좌표 [x, y, w, h] 영역만 남긴 PNG. 그림 밖은 잘라 맞춘다. 다루지 않는 형식이거나 영역이 비면 None."""
    dec = png_decode(png)
    if dec is None:
        return None
    W, H, bpp, rows = dec
    x0, y0 = max(0, int(x)), max(0, int(y))
    x1, y1 = min(W, int(x + w)), min(H, int(y + h))
    if x1 <= x0 or y1 <= y0:
        return None
    return png_encode(x1 - x0, y1 - y0, bpp, [r[x0 * bpp:x1 * bpp] for r in rows[y0:y1]])

def png_shrink(png: bytes, max_side: int) -> tuple[bytes, int, int]:
    """긴 변이 max_side를 넘으면 줄인 PNG(가까운 점 고르기). (PNG, 원래 너비, 원래 높이). 다루지 않는 형식이면 그대로."""
    dec = png_decode(png)
    if dec is None:
        return png, 0, 0
    W, H, bpp, rows = dec
    if max(W, H) <= max_side:
        return png, W, H
    f = max_side / max(W, H)
    nw, nh = max(1, int(W * f)), max(1, int(H * f))
    xs = [int(x / f) * bpp for x in range(nw)]
    out = []
    for y in range(nh):
        r = rows[min(H - 1, int(y / f))]
        out.append(b"".join(r[i:i + bpp] for i in xs))
    return png_encode(nw, nh, bpp, out), W, H
