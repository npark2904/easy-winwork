"""PNG 읽기·쓰기·자르기(표준 라이브러리만, 새 의존성 없음). 읽기는 어떤 PNG든 8비트 RGB/RGBA로 바꿔 주고, 쓰기는 필터 없는 8비트 RGB/RGBA만 만든다.

쓰는 곳: 그림 붙여넣기용 클립보드 DIB(`automation/win32.png_to_dib`), 다른 창 그림의 영역 자르기(`agent/toolexec`의 `region`).
"""
from __future__ import annotations

import struct
import zlib

MAX_PIXELS = 40_000_000


_CHANNELS = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}
_DEPTHS = {0: (1, 2, 4, 8, 16), 2: (8, 16), 3: (1, 2, 4, 8), 4: (8, 16), 6: (8, 16)}
_ADAM7 = ((0, 0, 8, 8), (4, 0, 8, 8), (0, 4, 4, 8), (2, 0, 4, 4), (0, 2, 2, 4), (1, 0, 2, 2), (0, 1, 1, 2))  # 시작 x, 시작 y, x 간격, y 간격
_UNPACK: dict[int, list[bytes]] = {d: [bytes((b >> (8 - d * (i + 1))) & ((1 << d) - 1) for i in range(8 // d)) for b in range(256)] for d in (1, 2, 4)}


def _unfilter(raw: bytes, pos: int, rowbytes: int, n: int, fbpp: int) -> tuple[list[bytearray], int]:
    """n줄의 필터를 풀어 (줄 목록, 다음 위치). 줄마다 맨 앞 1바이트가 필터 종류다."""
    rows, prev = [], bytearray(rowbytes)
    for _ in range(n):
        f, line = raw[pos], bytearray(raw[pos + 1:pos + 1 + rowbytes])
        if len(line) != rowbytes:
            raise ValueError("그림 자료가 모자랍니다")
        pos += 1 + rowbytes
        if f == 1:
            for x in range(fbpp, rowbytes):
                line[x] = (line[x] + line[x - fbpp]) & 255
        elif f == 2:
            for x in range(rowbytes):
                line[x] = (line[x] + prev[x]) & 255
        elif f == 3:
            for x in range(rowbytes):
                a = line[x - fbpp] if x >= fbpp else 0
                line[x] = (line[x] + ((a + prev[x]) >> 1)) & 255
        elif f == 4:
            for x in range(rowbytes):
                a = line[x - fbpp] if x >= fbpp else 0
                b, c = prev[x], (prev[x - fbpp] if x >= fbpp else 0)
                pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
                line[x] = (line[x] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
        elif f != 0:
            raise ValueError("알 수 없는 필터")
        rows.append(line)
        prev = line
    return rows, pos


def png_decode(png: bytes) -> tuple[int, int, int, list[bytearray]] | None:
    """(너비, 높이, 픽셀당 바이트 3|4, 위에서 아래로 줄 목록). 어떤 PNG든 8비트 RGB(투명이 있으면 RGBA)로 바꿔 돌려준다:
    흑백·흑백+알파·색상표(투명 정보 tRNS 포함)·1·2·4·16비트 깊이·비월(Adam7). 깨졌거나 너무 크면 None.
    (흑백·RGB의 투명 색 지정 tRNS는 무시하고 불투명으로 본다.)"""
    try:
        return _png_decode(png)
    except (zlib.error, struct.error, IndexError, ValueError):
        return None


def _png_decode(png: bytes) -> tuple[int, int, int, list[bytearray]] | None:
    if not png.startswith(b"\x89PNG\r\n\x1a\n"):
        return None
    pos, idat, ihdr, plte, trns = 8, bytearray(), None, b"", b""
    while pos + 8 <= len(png):
        n, t = struct.unpack(">I4s", png[pos:pos + 8])
        d = png[pos + 8:pos + 8 + n]
        if t == b"IHDR":
            ihdr = struct.unpack(">IIBBBBB", d)
        elif t == b"PLTE":
            plte = d
        elif t == b"tRNS":
            trns = d
        elif t == b"IDAT":
            idat += d
        elif t == b"IEND":
            break
        pos += 12 + n
    if not ihdr:
        return None
    W, H, depth, ctype, _, _, inter = ihdr
    if ctype not in _CHANNELS or depth not in _DEPTHS[ctype] or inter not in (0, 1) or W < 1 or H < 1 or W * H > MAX_PIXELS:
        return None
    if ctype == 3 and not plte:
        return None
    ch = _CHANNELS[ctype]
    bitspp = ch * depth
    fbpp = max(1, bitspp // 8)
    alpha = ctype in (4, 6) or (ctype == 3 and bool(trns))
    ob = 4 if alpha else 3
    raw = zlib.decompress(bytes(idat))
    if ctype == 3:
        pal = [plte[i * 3:i * 3 + 3].ljust(3, b"\x00") for i in range(256)]
        tabs = [bytes(p[c] for p in pal) for c in range(3)] + [bytes((trns[i] if i < len(trns) else 255) for i in range(256))]
    elif ctype == 0 and depth < 8:
        scale = 255 // ((1 << depth) - 1)
        tabs = [bytes(min(255, v * scale) for v in range(256))]

    def pixels(line: bytes, w: int) -> bytes:
        """디코딩한 한 줄(필터 해제 뒤)을 w픽셀의 8비트 RGB/RGBA 바이트로."""
        if depth < 8:
            s = b"".join(_UNPACK[depth][b] for b in line)[:w]
        elif depth == 16:
            s = bytes(line[0::2])
        else:
            s = bytes(line)
        if ctype == 2 or ctype == 6:
            return s
        out = bytearray(w * ob)
        if ctype == 3:
            for c in range(3):
                out[c::ob] = s.translate(tabs[c])
            if alpha:
                out[3::4] = s.translate(tabs[3])
        elif ctype == 0:
            g = s.translate(tabs[0]) if depth < 8 else s
            out[0::3] = out[1::3] = out[2::3] = g
        else:  # 4: 흑백+알파
            out[0::4] = out[1::4] = out[2::4] = s[0::2]
            out[3::4] = s[1::2]
        return bytes(out)

    def rowbytes(w: int) -> int:
        return (w * bitspp + 7) // 8

    if not inter:
        lines, _ = _unfilter(raw, 0, rowbytes(W), H, fbpp)
        return W, H, ob, [bytearray(pixels(ln, W)) for ln in lines]
    rows = [bytearray(W * ob) for _ in range(H)]
    pos = 0
    for xs, ys, dx, dy in _ADAM7:
        pw, ph = (W - xs + dx - 1) // dx, (H - ys + dy - 1) // dy
        if pw <= 0 or ph <= 0:
            continue
        lines, pos = _unfilter(raw, pos, rowbytes(pw), ph, fbpp)
        for j, ln in enumerate(lines):
            px, dest = pixels(ln, pw), rows[ys + j * dy]
            for c in range(ob):
                dest[xs * ob + c::dx * ob] = px[c::ob]
    return W, H, ob, rows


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
