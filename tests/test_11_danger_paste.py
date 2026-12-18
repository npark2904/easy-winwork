"""6차 11번: 위험 단어 '보내기'(내보내기는 제외)와 그림 붙여넣기 신뢰성(모든 그림 → CF_DIB, 붙은 뒤 화면 비교).

사용자 클립보드를 건드리는 시험은 없다: 클립보드·입력 함수는 가짜로 바꾸고, 시험 창은 가상 메모장(tests/mock_note.py)을 쓴다.
"""
from __future__ import annotations

import base64
import contextlib
import struct
import zlib

import pytest

from easywinwork.automation import generic as gen
from easywinwork.automation import win32 as w
from easywinwork.automation.generic import GenericToolbox, changed_pixels, screen_changed
from easywinwork.automation.picking import button_is_danger
from easywinwork.automation.screenmap import is_danger_text
from easywinwork.imgutil import png_crop, png_decode, png_encode
from easywinwork.web.tools import is_web_danger
from test_r7_generic import _box, note  # noqa: F401  (가상 메모장 장치와 도우미를 같이 쓴다)


# ------------------------------------------------------------------ A. 위험 단어 '보내기'
@pytest.mark.parametrize("text", ["보내기", "다시 보내기", "보내기(S)", "메일 보내기", "&보내기", "보 내 기", "내보내기 후 보내기",
                                  "저장", "보내기 (&S)..."])
def test_send_word_is_danger(text):
    assert is_danger_text(text), text
    assert is_web_danger(text), text
    assert gen.is_danger_name(text), text


@pytest.mark.parametrize("text", ["내보내기(E)...", "PDF로 내보내기", "내보내기", "&내보내기", "조회", "닫기(&C)", ""])
def test_export_word_is_not_danger(text):
    assert not is_danger_text(text), text
    assert not gen.is_danger_name(text), text


def test_send_word_in_temp_button_check():
    assert button_is_danger("보내기") and button_is_danger("다시 보내기")
    assert not button_is_danger("조회")  # (임시 단추는 안전 단어 목록에 없는 글도 위험으로 보므로 '내보내기'는 여기서 따지지 않는다)
    assert button_is_danger("등록")  # 다른 단어의 동작은 그대로


# ------------------------------------------------------------------ B. PNG 읽기(색상표·흑백·16비트·비월)
def _chunk(t: bytes, d: bytes) -> bytes:
    return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)


def _pack(samples: list[int], depth: int) -> bytes:
    """한 줄의 표본(깊이 비트)을 바이트로."""
    if depth == 16:
        return b"".join(struct.pack(">H", s) for s in samples)
    if depth == 8:
        return bytes(samples)
    per, out = 8 // depth, bytearray()
    for i in range(0, len(samples), per):
        chunk, b = samples[i:i + per], 0
        for k in range(per):
            b = (b << depth) | (chunk[k] if k < len(chunk) else 0)
        out.append(b)
    return bytes(out)


def _filter(f: int, line: bytes, prev: bytes, bpp: int) -> bytes:
    out = bytearray()
    for x, v in enumerate(line):
        a = line[x - bpp] if x >= bpp else 0
        b = prev[x]
        c = prev[x - bpp] if x >= bpp else 0
        if f == 0:
            p = 0
        elif f == 1:
            p = a
        elif f == 2:
            p = b
        elif f == 3:
            p = (a + b) >> 1
        else:
            pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
            p = a if pa <= pb and pa <= pc else b if pb <= pc else c
        out.append((v - p) & 255)
    return bytes(out)


CH = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}
ADAM7 = ((0, 0, 8, 8), (4, 0, 8, 8), (0, 4, 4, 8), (2, 0, 4, 4), (0, 2, 2, 4), (1, 0, 2, 2), (0, 1, 1, 2))


def make_png(ctype: int, depth: int, pixels: list[list[tuple]], plte: bytes = b"", trns: bytes = b"", interlace: bool = False) -> bytes:
    """pixels[y][x] = 표본 튜플(깊이 비트). 줄마다 필터 종류를 0~4로 돌려 가며 건다."""
    H, W = len(pixels), len(pixels[0])
    ch, bitspp = CH[ctype], CH[ctype] * depth
    fbpp = max(1, bitspp // 8)
    raw, n = bytearray(), 0
    passes = ADAM7 if interlace else ((0, 0, 1, 1),)
    for xs, ys, dx, dy in passes:
        sub = [[pixels[y][x] for x in range(xs, W, dx)] for y in range(ys, H, dy)]
        if not sub or not sub[0]:
            continue
        prev = bytes((len(sub[0]) * bitspp + 7) // 8)
        for row in sub:
            line = _pack([s for px in row for s in px], depth)
            raw += bytes([n % 5]) + _filter(n % 5, line, prev, fbpp)
            prev, n = line, n + 1
    ihdr = struct.pack(">IIBBBBB", W, H, depth, ctype, 0, 0, 1 if interlace else 0)
    out = b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr)
    if plte:
        out += _chunk(b"PLTE", plte)
    if trns:
        out += _chunk(b"tRNS", trns)
    return out + _chunk(b"IDAT", zlib.compress(bytes(raw))) + _chunk(b"IEND", b"")


def _rgb_of(dec, x, y):
    W, H, bpp, rows = dec
    return tuple(rows[y][x * bpp:x * bpp + bpp])


def _grid(W, H, f):
    return [[f(x, y) for x in range(W)] for y in range(H)]


@pytest.mark.parametrize("interlace", [False, True])
def test_decode_rgb_and_rgba_8_and_16(interlace):
    W, H = 11, 9  # 비월의 일곱 번 단계가 모두 나오는 크기
    px = _grid(W, H, lambda x, y: (x * 20, y * 25, (x + y) * 10))
    dec = png_decode(make_png(2, 8, px, interlace=interlace))
    assert dec[:3] == (W, H, 3) and all(_rgb_of(dec, x, y) == px[y][x] for y in range(H) for x in range(W))
    px16 = _grid(W, H, lambda x, y: (x * 5000, y * 6000, 65535 - x * 3000, 40000 + y * 100))
    dec = png_decode(make_png(6, 16, px16, interlace=interlace))
    assert dec[2] == 4 and all(_rgb_of(dec, x, y) == tuple(v >> 8 for v in px16[y][x]) for y in range(H) for x in range(W))
    px16 = _grid(W, H, lambda x, y: (x * 5000, y * 6000, 65535 - x * 3000))
    dec = png_decode(make_png(2, 16, px16, interlace=interlace))
    assert dec[2] == 3 and all(_rgb_of(dec, x, y) == tuple(v >> 8 for v in px16[y][x]) for y in range(H) for x in range(W))


@pytest.mark.parametrize("interlace", [False, True])
@pytest.mark.parametrize("depth", [1, 2, 4, 8, 16])
def test_decode_gray_all_depths(depth, interlace):
    W, H = 13, 10
    top = (1 << depth) - 1
    px = _grid(W, H, lambda x, y: ((x + y * 3) % (top + 1),))
    dec = png_decode(make_png(0, depth, px, interlace=interlace))
    assert dec is not None and dec[:3] == (W, H, 3)
    for y in range(H):
        for x in range(W):
            v = px[y][x][0]
            g = v >> 8 if depth == 16 else v * 255 // top
            assert _rgb_of(dec, x, y) == (g, g, g), (x, y)


@pytest.mark.parametrize("interlace", [False, True])
@pytest.mark.parametrize("depth", [8, 16])
def test_decode_gray_alpha(depth, interlace):
    W, H = 9, 7
    top = (1 << depth) - 1
    px = _grid(W, H, lambda x, y: (x * top // 9, y * top // 7))
    dec = png_decode(make_png(4, depth, px, interlace=interlace))
    assert dec[:3] == (W, H, 4)
    for y in range(H):
        for x in range(W):
            g, a = [v >> 8 if depth == 16 else v for v in px[y][x]]
            assert _rgb_of(dec, x, y) == (g, g, g, a)


@pytest.mark.parametrize("interlace", [False, True])
@pytest.mark.parametrize("depth", [1, 2, 4, 8])
def test_decode_palette_with_and_without_trns(depth, interlace):
    W, H = 12, 8
    n = min(1 << depth, 6)
    pal = [(10 * i + 5, 200 - 20 * i, 30 * i) for i in range(n)]
    plte = b"".join(bytes(c) for c in pal)
    px = _grid(W, H, lambda x, y: ((x + y) % n,))
    dec = png_decode(make_png(3, depth, px, plte=plte, interlace=interlace))
    assert dec[:3] == (W, H, 3)
    assert all(_rgb_of(dec, x, y) == pal[px[y][x][0]] for y in range(H) for x in range(W))
    trns = bytes([0, 128])  # 앞 두 색만 투명 정보가 있고 나머지는 불투명
    dec = png_decode(make_png(3, depth, px, plte=plte, trns=trns, interlace=interlace))
    assert dec[2] == 4
    for y in range(H):
        for x in range(W):
            i = px[y][x][0]
            assert _rgb_of(dec, x, y) == pal[i] + ((trns[i] if i < 2 else 255),)


def test_decode_rejects_garbage_and_oversize():
    assert png_decode(b"not a png") is None
    good = make_png(2, 8, _grid(4, 4, lambda x, y: (1, 2, 3)))
    assert png_decode(good) is not None
    assert png_decode(good[:-30]) is None  # 줄 자료가 모자란 PNG
    bad_palette = make_png(3, 8, _grid(4, 4, lambda x, y: (0,)), plte=b"")  # 색상표 없는 색상표 PNG
    assert png_decode(bad_palette) is None


def test_png_crop_works_on_palette_png():
    px = _grid(6, 6, lambda x, y: (x % 2,))
    cut = png_crop(make_png(3, 8, px, plte=bytes([255, 0, 0, 0, 0, 255])), 1, 1, 2, 2)
    dec = png_decode(cut)
    assert dec[:2] == (2, 2) and _rgb_of(dec, 0, 0) == (0, 0, 255) and _rgb_of(dec, 1, 0) == (255, 0, 0)


# ------------------------------------------------------------------ CF_DIB 만들기
def _dib_pixel(dib: bytes, x: int, y_from_top: int):
    W, H = struct.unpack("<ii", dib[4:12])
    stride = (W * 3 + 3) // 4 * 4
    o = 40 + (H - 1 - y_from_top) * stride + x * 3
    return tuple(dib[o:o + 3][::-1])  # BGR → RGB


@pytest.mark.parametrize("name,png,expect", [
    ("palette", make_png(3, 4, _grid(5, 3, lambda x, y: ((x + y) % 2,)), plte=bytes([9, 8, 7, 1, 2, 3])), (1, 2, 3)),
    ("gray", make_png(0, 8, _grid(5, 3, lambda x, y: (77,))), (77, 77, 77)),
    ("gray16", make_png(0, 16, _grid(5, 3, lambda x, y: (0x8000,))), (128, 128, 128)),
    ("rgb16", make_png(2, 16, _grid(5, 3, lambda x, y: (0x1000, 0x2000, 0x3000))), (16, 32, 48)),
    ("interlaced", make_png(2, 8, _grid(5, 3, lambda x, y: (4, 5, 6)), interlace=True), (4, 5, 6)),
    ("gray_alpha", make_png(4, 8, _grid(5, 3, lambda x, y: (50, 255))), (50, 50, 50)),
])
def test_png_to_dib_for_every_png_kind(name, png, expect):
    dib = w.png_to_dib(png)
    assert dib is not None, name
    assert struct.unpack("<ii", dib[4:12]) == (5, 3) and struct.unpack("<H", dib[14:16]) == (24,)
    assert len(dib) == 40 + (5 * 3 + 3) // 4 * 4 * 3
    assert _dib_pixel(dib, 4, 2) == expect or name == "palette"
    if name == "palette":
        assert {_dib_pixel(dib, x, 0) for x in range(5)} == {(9, 8, 7), (1, 2, 3)}


def test_png_to_dib_blends_transparent_over_white():
    px = [[(200, 0, 0, 0), (200, 0, 0, 255), (0, 0, 0, 128)]]
    dib = w.png_to_dib(make_png(6, 8, px))
    assert _dib_pixel(dib, 0, 0) == (255, 255, 255) and _dib_pixel(dib, 1, 0) == (200, 0, 0)
    r, g, b = _dib_pixel(dib, 2, 0)
    assert r == g == b and 126 <= r <= 129  # 반투명 검정 → 중간 회색


def test_image_clip_items_needs_dib():
    png = make_png(3, 8, _grid(4, 4, lambda x, y: (0,)), plte=bytes([1, 2, 3]))
    items = w.image_clip_items(png, "image/png")
    assert items is not None and [f for f, _ in items][1] == 8 and items[0][1] == png  # PNG 등록 형식 + CF_DIB
    assert w.image_clip_items(b"\xff\xd8\xff\xe0jpeg", "image/jpeg") is None
    assert w.image_clip_items(png, "image/gif") is None
    assert w.image_clip_items(b"junk", "image/png") is None
    assert w.clipboard_put_image(b"junk", "image/png") is False  # 클립보드를 열기 전에 거절(사용자 클립보드를 건드리지 않음)
    assert w.clipboard_put_image(b"\xff\xd8", "image/jpeg") is False


# ------------------------------------------------------------------ 실행층의 정규화(Qt)
@pytest.fixture(scope="module")
def qimg():
    pytest.importorskip("PySide6.QtGui")
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice
    from PySide6.QtGui import QColor, QImage

    def make(fmt_name: str, qfmt, W=40, H=30, transparent=False) -> bytes:
        im = QImage(W, H, qfmt)
        if qfmt == QImage.Format.Format_Indexed8:
            im.setColorCount(3)
            im.setColor(0, QColor(255, 0, 0).rgba())
            im.setColor(1, QColor(0, 255, 0).rgba())
            im.setColor(2, QColor(0, 0, 255).rgba())
            for y in range(H):
                for x in range(W):
                    im.setPixel(x, y, (x // 14) % 3)
        elif qfmt == QImage.Format.Format_Mono:
            im.setColorCount(2)
            im.setColor(0, QColor(0, 0, 0).rgba())
            im.setColor(1, QColor(255, 255, 255).rgba())
            for y in range(H):
                for x in range(W):
                    im.setPixel(x, y, x % 2)
        else:
            im.fill(QColor(30, 120, 220, 0 if transparent else 255))
        ba = QByteArray()
        buf = QBuffer(ba)
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        assert im.save(buf, fmt_name), fmt_name
        return bytes(ba.data())

    return make


def _all_formats(make):
    from PySide6.QtGui import QImage

    F = QImage.Format
    yield "palette", make("PNG", F.Format_Indexed8)
    yield "mono", make("PNG", F.Format_Mono)
    yield "gray8", make("PNG", F.Format_Grayscale8)
    yield "gray16", make("PNG", F.Format_Grayscale16)
    yield "rgba64", make("PNG", F.Format_RGBA64)
    yield "rgb32", make("PNG", F.Format_RGB32)
    yield "jpeg", make("JPEG", F.Format_RGB32)
    yield "bmp", make("BMP", F.Format_RGB32)
    yield "webp", make("WEBP", F.Format_RGB32)


def test_normalize_png_makes_every_format_dib_ready(qimg):
    from easywinwork.agent.imgnorm import normalize_png

    seen = []
    for name, data in _all_formats(qimg):
        out = normalize_png(data)
        dec = png_decode(out)
        assert dec is not None and dec[0] == 40 and dec[1] == 30 and dec[2] in (3, 4), name
        assert out[24:26] == b"\x08\x00" or out[24] == 8, name  # 깊이 8
        assert w.image_clip_items(out, "image/png") is not None, name
        seen.append(name)
    assert len(seen) == 9


def test_normalize_png_keeps_colors_and_alpha(qimg):
    from PySide6.QtGui import QImage

    from easywinwork.agent.imgnorm import normalize_png

    dec = png_decode(normalize_png(qimg("PNG", QImage.Format.Format_Indexed8)))
    assert _rgb_of(dec, 0, 0)[:3] == (255, 0, 0) and _rgb_of(dec, 20, 0)[:3] == (0, 255, 0) and _rgb_of(dec, 39, 0)[:3] == (0, 0, 255)
    dec = png_decode(normalize_png(qimg("PNG", QImage.Format.Format_ARGB32, transparent=True)))
    assert dec[2] == 4 and _rgb_of(dec, 3, 3)[3] == 0  # 투명은 그대로(PNG 형식으로는 투명이 남는다)
    dec = png_decode(normalize_png(qimg("PNG", QImage.Format.Format_RGB32)))
    assert dec[2] == 3 and _rgb_of(dec, 3, 3) == (30, 120, 220)


def test_normalize_png_shrinks_big_and_rejects_garbage(qimg):
    from PySide6.QtGui import QImage

    from easywinwork.agent.imgnorm import MAX_SIDE, normalize_png

    big = qimg("PNG", QImage.Format.Format_RGB32, W=MAX_SIDE + 640, H=500)
    dec = png_decode(normalize_png(big))
    assert dec[0] == MAX_SIDE and dec[1] == 400
    with pytest.raises(ValueError):
        normalize_png(b"this is not an image")
    with pytest.raises(ValueError):
        normalize_png(b"\x89PNG\r\n\x1a\n" + b"\x00" * 40)


def test_normalize_png_passes_plain_small_png_through():
    from easywinwork.agent.imgnorm import normalize_png

    png = png_encode(4, 4, 3, [bytes(12)] * 4)
    assert normalize_png(png) is png


class _Store:
    def __init__(self, root, item):
        self.root, self._item = root, item

    def get(self, n):
        return self._item


def test_executor_normalizes_win_paste_but_not_web_paste(qimg, tmp_path):
    """win_paste_image는 팔레트·JPEG도 8비트 PNG로 바꿔 워커에 넘기고, web_paste_image는 원본 바이트 그대로 둔다(웹은 브라우저가 형식을 다룸)."""
    from PySide6.QtGui import QImage

    from easywinwork.agent.toolexec import ToolExecutor

    ex = ToolExecutor.__new__(ToolExecutor)
    ex.store = _Store(tmp_path, None)
    ex._grabbed = {}
    ex._previewed = {}
    pal = qimg("PNG", QImage.Format.Format_Indexed8)
    jpg = qimg("JPEG", QImage.Format.Format_RGB32)
    for name, data in (("p.png", pal), ("j.jpg", jpg)):
        (tmp_path / name).write_bytes(data)
        win = ex._image_source({"file": name}, web=False)
        got = base64.b64decode(win["png_base64"])
        assert win["mime"] == "image/png" and png_decode(got) is not None and w.image_clip_items(got) is not None, name
        web = ex._image_source({"file": name}, web=True)
        assert base64.b64decode(web["png_base64"]) == data and web["mime"] in ("image/png", "image/jpeg"), name  # 원본 그대로
    (tmp_path / "bad.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"junk" * 10)
    with pytest.raises(ValueError):
        ex._image_source({"file": "bad.png"}, web=False)


def test_grabbed_fingerprint_uses_original_bytes(qimg, tmp_path):
    """web_grab_image로 받아 둔 그림은 정규화하지 않은 원본 바이트로 비교한다(웹은 정규화하지 않으므로 지문이 그대로 맞는다)."""
    from PySide6.QtGui import QImage

    from easywinwork.agent.toolexec import ToolExecutor

    ex = ToolExecutor.__new__(ToolExecutor)
    ex.store = _Store(tmp_path, None)
    ex._grabbed = {}
    ex._previewed = {}
    data = qimg("PNG", QImage.Format.Format_Indexed8)
    (tmp_path / "pictures").mkdir()
    (tmp_path / "pictures" / "a.png").write_bytes(data)
    ex._note_grabbed("pictures/a.png")
    assert "source_file" not in ex._image_source({"file": "pictures/a.png"}, web=True)  # 받아 둔 그림: 승인 없이
    (tmp_path / "pictures" / "a.png").write_bytes(data + b"\x00")
    assert ex._image_source({"file": "pictures/a.png"}, web=True)["source_file"] == "pictures/a.png"  # 바뀐 파일: 승인 대상


# ------------------------------------------------------------------ 화면 비교
def _shot(W=100, H=80, color=(10, 20, 30), spots=0, offset=0):
    img = bytearray(bytes(color + (255,)) * (W * H))
    for i in range(spots):
        o = ((i + offset) % (W * H)) * 4
        img[o:o + 3] = b"\xff\xff\xff"
    return (W, H, bytes(img))


def test_changed_pixels_counts_pixels_not_bytes():
    a, b = _shot(), _shot(spots=7)
    assert changed_pixels(a[2], a[2]) == 0
    assert changed_pixels(a[2], b[2]) == 7
    assert changed_pixels(a[2], _shot(W=50)[2]) > 0  # 크기가 다르면 바뀐 것


def test_screen_changed_ignores_caret_but_sees_image():
    base = _shot(W=1000, H=700)
    caret = _shot(W=1000, H=700, spots=40)  # 커서 깜빡임: 픽셀 40개
    pasted = _shot(W=1000, H=700, spots=60 * 60)  # 60x60 그림
    assert screen_changed(base, base) is False
    assert screen_changed(base, caret) is False
    assert screen_changed(base, pasted) is True
    assert screen_changed(base, _shot(W=900, H=700)) is True  # 창 크기가 달라짐
    assert screen_changed(None, base) is None and screen_changed(base, None) is None


def test_screen_verdict_fields():
    res: dict = {}
    GenericToolbox._screen_verdict(res, _shot(), _shot(), "그림이", "그림이 붙지 않았을 수 있습니다")
    assert res["verified"] is False and "화면이 바뀌지 않았습니다" in res["warning"] and "win_screenshot" in res["warning"]
    res = {}
    GenericToolbox._screen_verdict(res, _shot(), _shot(spots=5000), "그림이", "x")
    assert res["verified"] == "screen_changed" and "warning" not in res
    res = {}
    GenericToolbox._screen_verdict(res, None, _shot(), "그림이", "x")
    assert res["verified"] is None and "hint" in res


# ------------------------------------------------------------------ 붙이기 흐름(가짜 클립보드·키 입력)
@pytest.fixture
def faked(monkeypatch):
    """클립보드·실제 입력을 가짜로 바꾼다. 사용자 클립보드·키보드는 건드리지 않는다."""
    log = {"put": [], "chords": []}
    monkeypatch.setattr(w, "clipboard_snapshot", lambda: [])
    monkeypatch.setattr(w, "clipboard_put", lambda items: log["put"].append(items) or True)
    monkeypatch.setattr(w, "GetClipboardSequenceNumber", lambda: 7)
    monkeypatch.setattr(w, "chord", lambda *k: log["chords"].append(k))
    monkeypatch.setattr(w, "hands_down", lambda: None)
    monkeypatch.setattr(w, "focus", lambda h: None)
    monkeypatch.setattr(gen, "PASTE_WAIT", 0)
    monkeypatch.setattr(GenericToolbox, "_real_input", contextlib.contextmanager(lambda self: (yield)))
    monkeypatch.setattr(GenericToolbox, "_refuse_secret_focus", lambda self: None)
    return log


def _paste_box(h, shots):
    g, _ = _box(h)
    g.allow_real = True
    g.allow_paste = True
    it = iter(shots)
    g._grab_screen = lambda: next(it)
    return g


def _b64(png):
    return base64.b64encode(png).decode("ascii")


def test_paste_image_reports_screen_not_changed(note, faked):
    h, _ = note
    g = _paste_box(h, [_shot(), _shot()])
    png = make_png(3, 8, _grid(8, 8, lambda x, y: (0,)), plte=bytes([1, 2, 3]))
    r = g.call("win_paste_image", {"png_base64": _b64(png), "mime": "image/png"})
    assert r["pasted"] is True and r["verified"] is False and "화면이 바뀌지 않았습니다" in r["warning"], r
    assert "Ctrl+V를 보냈다는 뜻" in r["note"]
    assert faked["chords"] == [(w.VK_CONTROL, ord("V"))]
    assert [f for f, _ in faked["put"][0]][1] == 8  # 팔레트 PNG도 CF_DIB가 함께 올라갔다


def test_paste_image_reports_screen_changed(note, faked):
    h, _ = note
    g = _paste_box(h, [_shot(), _shot(spots=3000)])
    png = make_png(2, 8, _grid(8, 8, lambda x, y: (1, 2, 3)))
    r = g.call("win_paste_image", {"png_base64": _b64(png), "mime": "image/png"})
    assert r["pasted"] is True and r["verified"] == "screen_changed" and "warning" not in r, r


def test_paste_image_without_capture_is_unverified(note, faked):
    h, _ = note
    g = _paste_box(h, [None, None])
    png = make_png(2, 8, _grid(8, 8, lambda x, y: (1, 2, 3)))
    r = g.call("win_paste_image", {"png_base64": _b64(png), "mime": "image/png"})
    assert r["pasted"] is True and r["verified"] is None and "win_screenshot" in r["hint"]


def test_paste_image_refuses_picture_it_cannot_turn_into_dib(note, faked):
    h, _ = note
    g = _paste_box(h, [_shot(), _shot()])
    for data, mime in ((b"\xff\xd8\xff\xe0jpeg", "image/jpeg"), (b"junk", "image/png")):
        r = g.call("win_paste_image", {"png_base64": _b64(data), "mime": mime})
        assert r["error"]["code"] == "bad_image", r
    assert faked["put"] == [] and faked["chords"] == []  # 클립보드에 아무것도 올리지 않았고 Ctrl+V도 보내지 않았다
