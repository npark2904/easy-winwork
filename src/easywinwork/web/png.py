"""PNG 그림을 풀어 픽셀을 보는 작은 도우미(표준 라이브러리만). 찍은 그림이 빈 그림인지 검수하는 데 쓴다.

8비트 회색·RGB·RGBA(비월 아님)만 다룬다. 브라우저가 찍어 주는 그림은 이 형식이다.
"""
from __future__ import annotations

import struct
import zlib


def _head(data: bytes, limit: int) -> tuple[int, int, int, bytes]:
    """(가로, 세로, 채널 수, 압축된 그림 자료). 다룰 수 없는 그림이면 ValueError."""
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("PNG가 아닙니다")
    pos, idat, head = 8, [], None
    while pos + 8 <= len(data):
        n, tag = struct.unpack(">I4s", data[pos:pos + 8])
        body = data[pos + 8:pos + 8 + n]
        pos += 12 + n
        if tag == b"IHDR":
            head = struct.unpack(">IIBBBBB", body[:13])
        elif tag == b"IDAT":
            idat.append(body)
        elif tag == b"IEND":
            break
    if head is None:
        raise ValueError("그림 머리말이 없습니다")
    w, h, depth, ctype, _, _, inter = head
    ch = {0: 1, 2: 3, 4: 2, 6: 4}.get(ctype)
    if depth != 8 or ch is None or inter or w < 1 or h < 1 or w * h > limit:
        raise ValueError("다루지 않는 PNG 형식이거나 너무 큽니다")
    return w, h, ch, b"".join(idat)


def _unfilter(f: int, line: bytearray, prev: bytearray, ch: int) -> bytearray:
    """줄 필터를 풀어 픽셀 바이트로(line을 고쳐 돌려준다)."""
    stride = len(line)
    if f == 1:
        for i in range(ch, stride):
            line[i] = (line[i] + line[i - ch]) & 255
    elif f == 2:
        for i in range(stride):
            line[i] = (line[i] + prev[i]) & 255
    elif f == 3:
        for i in range(stride):
            line[i] = (line[i] + (((line[i - ch] if i >= ch else 0) + prev[i]) >> 1)) & 255
    elif f == 4:
        for i in range(stride):
            a = line[i - ch] if i >= ch else 0
            b = prev[i]
            c = prev[i - ch] if i >= ch else 0
            p = a + b - c
            pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
            line[i] = (line[i] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
    elif f != 0:
        raise ValueError("알 수 없는 줄 형식입니다")
    return line


def _rows(data: bytes, limit: int):
    """(가로, 세로, 채널 수, 줄을 하나씩 내주는 반복자). 압축은 조금씩 풀고, 그림 크기만큼만 푼다(부풀린 자료로 메모리를 채우지 않게)."""
    w, h, ch, packed = _head(data, limit)
    stride = w * ch

    def gen():
        d = zlib.decompressobj()
        src, buf, prev = packed, bytearray(), bytearray(stride)
        left = (stride + 1) * h  # 이보다 더 풀지 않는다
        for _ in range(h):
            while len(buf) < stride + 1:
                if not src or left <= 0:
                    raise ValueError("그림 자료가 모자랍니다")
                try:
                    piece = d.decompress(src, min(left, max(1 << 16, stride + 1)))
                except zlib.error:
                    raise ValueError("그림 자료가 깨졌습니다") from None
                src = d.unconsumed_tail
                left -= len(piece)
                buf += piece
                if not piece and not src:
                    raise ValueError("그림 자료가 모자랍니다")
            f, line = buf[0], bytearray(buf[1:stride + 1])
            del buf[:stride + 1]
            # 빠른 길: 바로 위 줄과 같은 줄(Up·Paeth 필터에 0만 있음, 위 줄이 한 색일 때 Paeth도 위 줄과 같다)
            if f in (2, 4) and not any(line) and (f == 2 or prev == prev[:ch] * w):
                line = bytearray(prev)
            elif f == 1 and not any(line[ch:]):
                line = line[:ch] * w
            else:
                line = _unfilter(f, line, prev, ch)
            yield bytes(line)
            prev = line

    return w, h, ch, gen()


def pixels(data: bytes, limit: int = 4_000_000) -> tuple[int, int, int, list[bytes]]:
    """(가로, 세로, 채널 수, 줄마다의 픽셀 바이트). 다룰 수 없는 그림이면 ValueError."""
    w, h, ch, rows = _rows(data, limit)
    return w, h, ch, list(rows)


def blank(data: bytes) -> bool | None:
    """거의 한 색뿐인 그림인가(작은 그림에만 쓴다). 볼 수 없으면 None."""
    try:
        w, h, ch, rows = pixels(data, 200_000)
    except (ValueError, zlib.error, struct.error):
        return None
    first, k, total, off = rows[0][:ch], min(ch, 3), 0, 0
    for row in rows:
        for x in range(0, len(row), ch):
            total += 1
            if any(abs(row[x + i] - first[i]) > 8 for i in range(k)):
                off += 1
    return off <= total * 0.005


def one_color(data: bytes, allow: float = 0.0001, limit: int = 50_000_000) -> bool | None:
    """원래 크기 그림이 한 색뿐인가: 첫 픽셀과 다른 픽셀이 allow 비율 이하(가는 선 하나라도 있으면 False). 볼 수 없으면 None.
    한 색인 줄은 바이트 비교로 넘겨서 큰 그림도 빠르게 본다."""
    try:
        w, h, ch, rows = _rows(data, limit)
        budget, off, k, first, plain = w * h * allow, 0, min(ch, 3), None, b""
        for row in rows:
            if first is None:
                first = row[:ch]
                plain = first * w
            if row == plain:
                continue
            for x in range(0, len(row), ch):
                if any(abs(row[x + i] - first[i]) > 8 for i in range(k)):
                    off += 1
            if off > budget:
                return False
        return True
    except (ValueError, zlib.error, struct.error):
        return None
