"""Windows 기본 글자 인식(OCR)으로 화면 그림에서 글자와 그 자리(픽셀 상자)를 읽는다.

AI는 '무엇을 누를지(글자)'만 고르고, 위치는 이 모듈이 픽셀 단위로 잡는다(win_find_text). 새 프로그램을 깔지 않고 Windows에
들어 있는 Windows.Media.Ocr만 쓴다(winrt-* 패키지로 부른다). 이 PC에 인식 언어가 없으면 `available()`이 이유를 돌려준다.

입력 그림: win32.capture()가 돌려주는 BGRA 바이트(줄 간격 = 너비 x 4, 위에서 아래 순서). 돌려주는 상자는 모두 **입력 그림의 픽셀 좌표**다.
어떤 예외도 워커를 죽이지 않게 `OcrError`(한국어 메시지)로만 낸다.
"""
from __future__ import annotations

import math
import struct
import sys
import threading
import time
from dataclasses import dataclass, field

TIMEOUT = 10.0  # 한 번 인식에 기다리는 상한(초)
CAP = 20_000_000  # 확대한 그림 한 장의 픽셀 수 상한(약 80MB). 넘으면 겹치는 조각으로 나눠 읽는다
OVERLAP = 128  # 조각끼리 겹치는 폭(원래 픽셀): 경계에 걸린 낱말은 버리고 안쪽 조각에서 온전히 읽는다(낱말이 이보다 짧아야 한다)
TILT_MAX = 15.0  # 엔진이 잡은 글자 기울기가 이(도)를 넘으면 되돌린 좌표를 믿지 않는다
RETRY_AFTER = 60.0  # 처음 준비에 실패했으면 이 시간(초) 뒤에 다시 확인한다
DEADLINE = 15.0  # 글자 찾기 한 번(여러 조각·다시 읽기 모두)의 전체 시간 상한(초)
UPSCALE = 2  # 작은 글자 확대 배수: 실측(2026-12-18)으로 2배 부드러운 확대가 9~13px 글자를 가장 올린다(1=확대 안 함, 4는 두 번 확대)
MIN_SIDE = 4  # 이보다 작은 그림은 읽지 않는다


class OcrError(Exception):
    """글자 인식을 할 수 없거나 실패했다(메시지는 사용자·AI가 읽는 한국어)."""


class OcrStopped(OcrError):
    """사용자 중지·비상정지로 그만두었다."""


@dataclass
class Word:
    text: str
    x: float
    y: float
    w: float
    h: float
    tilt: float = 0.0  # 읽을 때 엔진이 잡은 글자 기울기(도). 상자는 이미 되돌려 놓았다


@dataclass
class Line:
    text: str
    words: list[Word] = field(default_factory=list)

    @property
    def box(self) -> tuple[float, float, float, float]:
        if not self.words:
            return (0.0, 0.0, 0.0, 0.0)
        x0 = min(v.x for v in self.words)
        y0 = min(v.y for v in self.words)
        x1 = max(v.x + v.w for v in self.words)
        y1 = max(v.y + v.h for v in self.words)
        return (x0, y0, x1 - x0, y1 - y0)


_engines: dict[str, object] = {}
_lock = threading.Lock()
_avail: tuple[bool, str] | None = None
_avail_at = 0.0


def _import():
    """winrt 부품을 불러온다. 없으면 OcrError."""
    try:
        from winrt.windows.globalization import Language
        from winrt.windows.graphics.imaging import BitmapAlphaMode, BitmapPixelFormat, SoftwareBitmap
        from winrt.windows.media.ocr import OcrEngine
        from winrt.windows.storage.streams import DataWriter
    except Exception as e:  # noqa: BLE001 - 설치 안 됨·32비트 등
        raise OcrError("Windows 글자 인식 부품(winrt)을 불러오지 못했습니다(%s)." % type(e).__name__) from e
    return Language, BitmapAlphaMode, BitmapPixelFormat, SoftwareBitmap, OcrEngine, DataWriter


def _languages() -> list[str]:
    """시도할 언어 순서: ko, 사용자 프로필 언어, en-US(중복 없이)."""
    out = ["ko"]
    try:
        from winrt.windows.globalization import ApplicationLanguages

        out += [str(t) for t in ApplicationLanguages.languages]
    except Exception:  # noqa: BLE001 - 프로필 언어를 못 읽어도 ko·en-US는 시도한다
        pass
    out.append("en-US")
    return list(dict.fromkeys(out))


def _engine(lang: str | None = None):
    """언어별 엔진(한 번 만들어 둔다) → (엔진, 언어 태그)."""
    Language, _, _, _, OcrEngine, _ = _import()
    order = [lang] if lang else _languages()
    for tag in order:
        with _lock:
            if tag in _engines:
                eng = _engines[tag]
                if eng is not None:
                    return eng, tag
                continue
        eng = None
        try:
            if OcrEngine.is_language_supported(Language(tag)):
                eng = OcrEngine.try_create_from_language(Language(tag))
        except Exception:  # noqa: BLE001 - 잘못된 태그 등은 다음 언어로
            eng = None
        with _lock:
            _engines[tag] = eng
        if eng is not None:
            return eng, tag
    raise OcrError("이 PC에는 쓸 수 있는 글자 인식 언어가 없습니다(Windows 설정의 언어 기능에서 한국어 또는 영어를 더하세요).")


def available() -> tuple[bool, str]:
    """(쓸 수 있나, 못 쓸 때의 이유). 예외로 죽지 않는다. 쓸 수 있다는 결과는 계속 쓰고, 못 쓴다는 결과는 RETRY_AFTER초 뒤 다시 확인한다
    (처음 한 번 일시적으로 실패해도 워커가 끝날 때까지 못 쓰는 것으로 굳지 않게)."""
    global _avail, _avail_at
    if _avail is not None and (_avail[0] or time.time() - _avail_at < RETRY_AFTER):
        return _avail
    if sys.platform != "win32":
        res = (False, "Windows가 아니라 글자 인식을 쓸 수 없습니다.")
    elif struct.calcsize("P") * 8 != 64:
        res = (False, "32비트 프로그램이라 Windows 글자 인식을 쓸 수 없습니다.")
    else:
        try:
            with _lock:
                for k in [k for k, v in _engines.items() if v is None]:
                    del _engines[k]  # 못 만든 엔진 기록은 지우고 다시 시도한다
            _engine()
            res = (True, "")
        except OcrError as e:
            res = (False, str(e))
        except Exception as e:  # noqa: BLE001
            res = (False, "글자 인식을 준비하지 못했습니다(%s)." % type(e).__name__)
    _avail, _avail_at = res, time.time()
    return res


def language() -> str:
    """지금 쓰는 인식 언어 태그(쓸 수 없으면 빈 글자)."""
    try:
        return _engine()[1]
    except Exception:  # noqa: BLE001
        return ""


# ---------------------------------------------------------------- 그림 다루기
def _fix_alpha(bgra: bytes) -> bytes:
    """PrintWindow·GetDIBits 그림의 알파 값은 0일 수 있다 → 255로 맞춘다(글자 인식이 투명으로 보지 않게)."""
    if not bgra or bgra[3::4].count(255) == len(bgra) // 4:
        return bgra
    b = bytearray(bgra)
    b[3::4] = b"\xff" * (len(b) // 4)
    return bytes(b)


_masks: dict[int, tuple[int, int]] = {}


def _avg(a: bytes, b: bytes) -> bytes:
    """두 바이트열의 같은 자리 평균(내림). 큰 정수 연산 한 번으로 처리해 순수 파이썬이어도 빠르다."""
    n = len(a)
    m = _masks.get(n)
    if m is None:
        if len(_masks) >= 16:  # 너비가 다양해도 캐시가 끝없이 커지지 않게
            _masks.clear()
        m = _masks[n] = (int.from_bytes(b"\x7f" * n, "little"), int.from_bytes(b"\x01" * n, "little"))
    x, y = int.from_bytes(a, "little"), int.from_bytes(b, "little")
    return ((((x >> 1) & m[0]) + ((y >> 1) & m[0])) + (x & y & m[1])).to_bytes(n, "little")


def _upscale(w: int, h: int, bgra: bytes, k: int) -> tuple[int, int, bytes]:
    """2배 확대(가로·세로 모두 이웃과 평균을 내는 부드러운 확대). 1이면 그대로. 2보다 크면 2로 본다."""
    if k <= 1:
        return w, h, bgra
    stride = w * 4
    rows = []
    for y in range(h):
        r = bgra[y * stride:(y + 1) * stride]
        mid = _avg(r, r[4:] + r[-4:])
        big = bytearray(stride * 2)
        for c in range(4):
            big[c::8] = r[c::4]
            big[c + 4::8] = mid[c::4]
        rows.append(bytes(big))
    out = []
    for y in range(h):
        out.append(rows[y])
        out.append(_avg(rows[y], rows[y + 1]) if y + 1 < h else rows[y])
    return w * 2, h * 2, b"".join(out)


def _crop(w: int, h: int, bgra: bytes, x: int, y: int, cw: int, ch: int) -> bytes:
    return b"".join(bgra[((y + r) * w + x) * 4:((y + r) * w + x + cw) * 4] for r in range(ch))


def _softbitmap(w: int, h: int, bgra: bytes):
    _, BitmapAlphaMode, BitmapPixelFormat, SoftwareBitmap, _, DataWriter = _import()
    dw = DataWriter()
    dw.write_bytes(bgra)
    return SoftwareBitmap.create_copy_from_buffer(dw.detach_buffer(), BitmapPixelFormat.BGRA8, w, h, BitmapAlphaMode.PREMULTIPLIED)


def _run_async(eng, bmp, timeout: float):
    """OcrEngine.recognize_async를 별도 스레드의 asyncio에서 돌린다(COM 아파트 충돌을 피하고 시간 상한을 둔다)."""
    import asyncio

    box: dict = {}

    def work():
        try:
            async def go():
                return await asyncio.wait_for(_await(eng.recognize_async(bmp)), timeout)

            box["res"] = asyncio.run(go())
        except BaseException as e:  # noqa: BLE001 - 스레드 밖으로 알린다
            box["err"] = e

    t = threading.Thread(target=work, daemon=True, name="ocr")
    t.start()
    t.join(timeout + 1.0)
    if t.is_alive():
        raise OcrError("글자 인식이 %d초 안에 끝나지 않았습니다." % int(timeout))
    err = box.get("err")
    if isinstance(err, (asyncio.TimeoutError, TimeoutError)):
        raise OcrError("글자 인식이 %d초 안에 끝나지 않았습니다." % int(timeout))
    if err is not None:
        raise OcrError("글자 인식에 실패했습니다(%s)." % type(err).__name__)
    return box["res"]


async def _await(op):
    return await op


def _read(eng, w: int, h: int, bgra: bytes, timeout: float) -> list[Line]:
    res = _run_async(eng, _softbitmap(w, h, bgra), timeout)
    try:
        ang = float(res.text_angle or 0.0)
    except (TypeError, ValueError):
        ang = 0.0
    # 엔진은 글자가 드문 그림에서 기울기를 자주 잘못 잡고(실제로는 0도), 그때 낱말 상자를 '기울기를 바로잡은 그림'의 좌표로 준다.
    # 그림 가운데를 기준으로 +기울기만큼 돌려 원래 자리로 되돌린다(실측: 오차 1.5px 이내). 상자 크기는 그대로 둔다
    a = math.radians(ang)
    ca, sa = math.cos(a), math.sin(a)
    ox, oy = w / 2, h / 2
    out: list[Line] = []
    for ln in res.lines:
        words = []
        for wd in ln.words:
            r = wd.bounding_rect
            x, y, ww, hh = float(r.x), float(r.y), float(r.width), float(r.height)
            if abs(ang) > 0.01:
                dx, dy = x + ww / 2 - ox, y + hh / 2 - oy
                x, y = ox + dx * ca - dy * sa - ww / 2, oy + dx * sa + dy * ca - hh / 2
            words.append(Word(str(wd.text), x, y, ww, hh, ang))
        if words:
            out.append(Line(str(ln.text), words))
    return out


def regroup(lines: list[Line], gap: float = 1.0) -> list[Line]:
    """엔진이 나눈 줄을 믿지 않고 낱말만 모아 다시 줄을 만든다(엔진은 같은 줄을 둘로 쪼개기도 한다).
    같은 높이에 있고(세로 가운데가 낱말 높이의 절반 안) 사이가 gap x 글자 높이 안이면 한 줄. 멀리 떨어진 칸(열)은 다른 줄이다."""
    words = [v for ln in lines for v in ln.words]
    words.sort(key=lambda v: (v.y + v.h / 2, v.x))
    rows: list[list[Word]] = []
    for v in words:
        cy = v.y + v.h / 2
        for r in rows:
            ry = sum(u.y + u.h / 2 for u in r) / len(r)
            rh = sum(u.h for u in r) / len(r)
            if abs(cy - ry) <= max(rh, v.h) * 0.5:
                r.append(v)
                break
        else:
            rows.append([v])
    out: list[Line] = []
    for r in rows:
        r.sort(key=lambda v: v.x)
        cur = [r[0]]
        for v in r[1:]:
            prev = cur[-1]
            if v.x - (prev.x + prev.w) <= gap * max(prev.h, v.h):
                cur.append(v)
            else:
                out.append(Line(" ".join(u.text for u in cur), cur))
                cur = [v]
        out.append(Line(" ".join(u.text for u in cur), cur))
    return out  # 위에서 아래로(같은 높이 줄은 왼쪽에서 오른쪽)


def _tiles(width: int, height: int, k: int, max_dim: int) -> list[tuple[int, int, int, int]]:
    """확대한 그림이 엔진 상한(한 변 max_dim)과 메모리 상한(CAP 픽셀)을 넘지 않게 나눈 조각 (x, y, 너비, 높이). 조각끼리 OVERLAP만큼 겹친다."""
    nx = max(1, -(-width * k // max_dim))
    ny = max(1, -(-height * k // max_dim))

    def size(n: int, total: int) -> int:
        return total if n == 1 else -(-total // n) + OVERLAP

    while size(nx, width) * size(ny, height) * k * k > CAP:
        if size(nx, width) >= size(ny, height):
            nx += 1
        else:
            ny += 1
    out = []
    for iy in range(ny):
        for ix in range(nx):
            x0 = 0 if nx == 1 else min(max(0, ix * (-(-width // nx)) - OVERLAP // 2), max(0, width - size(nx, width)))
            y0 = 0 if ny == 1 else min(max(0, iy * (-(-height // ny)) - OVERLAP // 2), max(0, height - size(ny, height)))
            out.append((x0, y0, min(size(nx, width), width - x0), min(size(ny, height), height - y0)))
    return out


def _overlap(a: Word, b: Word) -> bool:
    ix = min(a.x + a.w, b.x + b.w) - max(a.x, b.x)
    iy = min(a.y + a.h, b.y + b.h) - max(a.y, b.y)
    if ix <= 0 or iy <= 0:
        return False
    return ix * iy > 0.4 * min(a.w * a.h, b.w * b.h)


def recognize(width: int, height: int, pixels: bytes, lang: str | None = None, scale: int | None = None,
              timeout: float = TIMEOUT, deadline: float | None = None, stop=None) -> list[Line]:
    """그림(BGRA 바이트) → 글자 줄 목록. 상자는 입력 그림 픽셀 좌표. 못 하면 OcrError(어떤 예외도 OcrError로 바꾼다).
    scale: 작은 글자를 위해 키워 읽는 배수(1·2·4, 기본 UPSCALE). 위에서 아래, 왼쪽에서 오른쪽 순서로 돌려준다.
    deadline: 이 시각(time.time())까지만 읽는다(조각마다 확인, 기본 지금 + DEADLINE초). stop: 호출하면 중지 여부를 돌려주는 함수(조각 사이에 확인)."""
    try:
        return _recognize(int(width), int(height), pixels, lang, scale, timeout, deadline, stop)
    except OcrError:
        raise
    except Exception as e:  # noqa: BLE001 - winrt·메모리 등 어떤 예외도 워커를 죽이지 않고 한국어 오류로
        raise OcrError("글자 인식에 실패했습니다(%s)." % type(e).__name__) from e


def _recognize(width: int, height: int, pixels: bytes, lang, scale, timeout: float, deadline, stop) -> list[Line]:
    ok, why = available()
    if not ok:
        raise OcrError(why)
    if width < MIN_SIDE or height < MIN_SIDE or len(pixels) < width * height * 4:
        return []
    deadline = deadline or time.time() + DEADLINE
    eng, _tag = _engine(lang)
    k = int(scale or UPSCALE)
    k = 4 if k >= 3 else (2 if k == 2 else 1)
    px = _fix_alpha(pixels)
    max_dim = int(getattr(type(eng), "max_image_dimension", 10000) or 10000) - 16
    words: list[Word] = []
    edge = 3.0  # 조각 안쪽 경계에서 이만큼(원래 픽셀) 안에 닿은 낱말은 잘렸을 수 있어 버린다(경계 밖 조각이 온전히 읽는다)
    for tx, ty, cw, ch in _tiles(width, height, k, max_dim):
        if stop is not None and stop():
            raise OcrStopped("사용자가 중지했습니다.")
        left = max(0.0, deadline - time.time())
        if left <= 0.5:
            raise OcrError("글자 찾기가 정해진 시간(%d초) 안에 끝나지 않았습니다." % int(DEADLINE))
        part = px if (cw, ch) == (width, height) else _crop(width, height, px, tx, ty, cw, ch)
        bw, bh, big = cw, ch, part
        for _ in range({1: 0, 2: 1, 4: 2}[k]):
            bw, bh, big = _upscale(bw, bh, big, 2)
        if bw < MIN_SIDE or bh < MIN_SIDE:
            continue
        got = [v for ln in _read(eng, bw, bh, big, min(timeout, left)) for v in ln.words]
        for v in got:
            v.x, v.y, v.w, v.h = v.x / k + tx, v.y / k + ty, v.w / k, v.h / k
        got = [v for v in got if not ((tx > 0 and v.x < tx + edge) or (tx + cw < width and v.x + v.w > tx + cw - edge)
                                      or (ty > 0 and v.y < ty + edge) or (ty + ch < height and v.y + v.h > ty + ch - edge))]
        old = list(words)
        words += [v for v in got if not any(_overlap(v, u) for u in old)]  # 조각이 겹친 자리에서 두 번 읽힌 낱말은 한 번만
    return regroup([Line("", words)])


# ---------------------------------------------------------------- 글자 맞추기
def norm(text: str) -> str:
    """비교용 글자: NFKC, 대소문자 무시, 모든 공백 제거."""
    import unicodedata

    return "".join(unicodedata.normalize("NFKC", text or "").casefold().split())


@dataclass
class Hit:
    """찾은 자리 하나. box는 입력 그림 픽셀 (x, y, 너비, 높이)."""
    match: str  # 맞은 낱말들의 화면 글자
    line: str  # 그 줄의 글자
    box: tuple[float, float, float, float]
    partial: bool = False  # 낱말의 일부만 맞아 글자 위치 비율로 상자를 잘랐다
    ratio: float = 1.0  # 비슷한 정도(정확히 맞으면 1)
    tilt: float = 0.0  # 읽을 때 엔진이 잡은 기울기(도, 가장 큰 값). TILT_MAX를 넘으면 되돌린 좌표를 믿지 않는다
    line_box: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0)  # 그 줄 전체의 상자(누르기 직전 같은 줄인지 볼 때 쓴다)


def _spans(line: Line) -> tuple[str, list[tuple[int, int]]]:
    """줄의 정규화한 글자와 낱말별 (시작, 끝) 위치."""
    s, spans = "", []
    for v in line.words:
        n = norm(v.text)
        spans.append((len(s), len(s) + len(n)))
        s += n
    return s, spans


def _hit_of(line: Line, spans, a: int, b: int, ratio: float = 1.0) -> Hit | None:
    """줄의 정규화 글자 [a, b) 구간에 해당하는 상자: 걸친 낱말들의 합. 낱말의 일부만 걸치면 글자 수 비율로 그 낱말 상자를 자른다."""
    x0 = y0 = 1e18
    x1 = y1 = -1e18
    texts, partial, tilt = [], False, 0.0
    for v, (s, e) in zip(line.words, spans):
        if e <= s or e <= a or s >= b:
            continue
        vx0, vx1 = v.x, v.x + v.w
        if a > s:  # 낱말 가운데서 시작
            vx0 = v.x + v.w * (a - s) / (e - s)
            partial = True
        if b < e:  # 낱말 가운데서 끝
            vx1 = v.x + v.w * (b - s) / (e - s)
            partial = True
        x0, x1, y0, y1 = min(x0, vx0), max(x1, vx1), min(y0, v.y), max(y1, v.y + v.h)
        texts.append(v.text)
        tilt = max(tilt, abs(v.tilt))
    if not texts:
        return None
    return Hit(" ".join(texts), line.text, (x0, y0, x1 - x0, y1 - y0), partial, ratio, tilt, line.box)


def find_exact(lines: list[Line], text: str) -> list[Hit]:
    """줄 안에서(낱말 경계를 넘어서도) text가 맞는 자리를 모두. 겹치지 않게 앞에서부터."""
    q = norm(text)
    out: list[Hit] = []
    if not q:
        return out
    for ln in lines:
        s, spans = _spans(ln)
        i = s.find(q)
        while i >= 0:
            h = _hit_of(ln, spans, i, i + len(q))
            if h:
                out.append(h)
            i = s.find(q, i + len(q))
    return out


def _jamo(s: str) -> str:
    import unicodedata

    return unicodedata.normalize("NFD", s)


def find_near(lines: list[Line], text: str, limit: int = 5, min_ratio: float = 0.6) -> list[Hit]:
    """정확히 맞지 않을 때 비슷한 것. 줄마다 text와 길이가 비슷한 구간(앞뒤 한 글자 차이)을 모두 견주어 가장 비슷한 구간 하나씩.
    한글은 자모로 풀어 견준다(글자 인식이 흔히 틀리는 받침·모음 한 가지 차이를 비슷하게 본다). 비슷한 순서."""
    import difflib

    q = norm(text)
    if not q:
        return []
    qj = _jamo(q)
    found: list[Hit] = []
    for ln in lines:
        s, spans = _spans(ln)
        if not s:
            continue
        best = (0.0, 0, 0)
        for n in {max(1, len(q) - 1), len(q), len(q) + 1}:
            if n > len(s) and n != len(q):
                continue
            for a in range(0, max(1, len(s) - n + 1)):
                seg = s[a:a + n]
                r = difflib.SequenceMatcher(None, qj, _jamo(seg), autojunk=False).ratio()
                if r > best[0]:
                    best = (r, a, a + len(seg))
        if best[0] >= min_ratio:
            h = _hit_of(ln, spans, best[1], best[2], round(best[0], 2))
            if h:
                found.append(h)
    found.sort(key=lambda h: -h.ratio)
    return found[:limit]
