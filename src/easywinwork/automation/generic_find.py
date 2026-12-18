"""일반 모드 화면 글자 찾기(win_find_text)와 그 결과로 누르기(win_click found=N).

이름·번호가 없는 곳(라벨 옆 단추, 직접 그린 화면)에서 AI가 그림을 눈대중으로 보고 좌표를 짐작하는 대신, **무엇을 누를지(글자)만 고르고
위치는 Windows 글자 인식이 픽셀 단위로 잡는다.** 찾은 자리는 `self.found`에 두고(창을 바꾸거나 스크롤하면 비운다), 누를 때는 그 자리가
그대로인지 다시 확인한다(둘레 픽셀이 같으면 통과, 다르면 그 둘레만 다시 읽어 같은 글자가 같은 자리에 있어야 통과). 누르기 자체는 좌표
누르기(t_click)와 같은 길을 지난다: 승인·세션 게이트·보기만 권한은 하나도 비켜 가지 않는다.

- 글자 없이 부른 줄 목록(lines)은 읽기용이다. 번호로 누를 수 없다(줄 전체의 가운데를 누르게 되므로).
- 비슷한 글자(near, approx)는 인식 오류일 수 있어 누를 때 label을 꼭 받는다.
- 엔진이 큰 기울기를 잡은 읽기(TILT_MAX 초과)의 상자는 믿지 않는다(clickable=false).
"""
from __future__ import annotations

import time

from . import win32 as w

FIND_MAX = 20  # 글자를 줄 때 돌려주는 맞은 자리 상한
NEAR_MAX = 5  # 정확히 맞는 것이 없을 때 돌려주는 비슷한 것 상한
LIST_LINES = 150  # 글자 없이 부를 때 돌려주는 줄 상한
LIST_CHARS = 6000  # 그 줄들의 글자 합 상한
LINE_CHARS = 80  # 결과에 싣는 한 줄 글자 상한
CTX_CHARS = 30  # 위험 판단·승인 카드에 쓰는 줄 글자: 맞은 글자 앞뒤로 이만큼만
FOUND_TTL = 300.0  # 찾은 지 이만큼(초) 지나면 오래된 것으로 보고 다시 찾게 한다
CROP_MARGIN = 6  # 누르기 직전에 같은지 보는 줄 상자 둘레 여유(픽셀). 줄 밖의 이웃 낱말이 섞여 들어오지 않을 만큼만
SAME_PX = 0.004  # 둘레 픽셀이 이 비율(최소 4개)보다 적게 다르면 같은 화면으로 본다(커서 깜박임 정도)
REREAD_PAD = 16  # 다시 읽을 때 조각 둘레를 바탕색으로 넓히는 폭(픽셀)
PX_DIFF = 48  # 두 점의 색 차이(세 채널 합)가 이보다 크면 다른 점
LINES_NOTE = "줄 목록은 읽기용입니다. 번호로 누를 수 없으니 누를 글자로 win_find_text(text=)를 다시 부르세요."
TILT_NOTE = ("글자 인식이 그림의 기울기를 크게 잡아 위치를 믿을 수 없습니다(clickable=false). x, y(win_screenshot 그림 좌표)로 누르거나 "
             "region을 좁혀 win_find_text를 다시 부르세요.")


def _diff_px(a: bytes, b: bytes) -> int:
    """같은 크기 BGRA 두 조각에서 다른 점의 수(크기가 다르면 전부)."""
    if len(a) != len(b):
        return max(len(a), len(b)) // 4
    if a == b:
        return 0
    n = 0
    for i in range(0, len(a) - 3, 4):
        if abs(a[i] - b[i]) + abs(a[i + 1] - b[i + 1]) + abs(a[i + 2] - b[i + 2]) > PX_DIFF:
            n += 1
    return n


def _pad(cw: int, ch: int, bgra: bytes, pad: int) -> tuple[int, int, bytes]:
    """조각 둘레를 왼쪽 위 점의 색(바탕색)으로 pad만큼 넓힌다."""
    bg = bgra[0:4]
    nw = cw + 2 * pad
    edge = bg * pad
    rows = [bg * nw] * pad
    rows += [edge + bgra[r * cw * 4:(r + 1) * cw * 4] + edge for r in range(ch)]
    rows += [bg * nw] * pad
    return nw, ch + 2 * pad, b"".join(rows)


def _ctx(line: str, match: str) -> str:
    """줄 글자에서 맞은 글자 앞뒤 CTX_CHARS자만."""
    i = line.find(match)
    i = max(0, i)
    return line[max(0, i - CTX_CHARS): i + len(match) + CTX_CHARS]


def log_view(res: dict) -> dict:
    """동작 기록에 남길 모양: 화면 글자(줄·맞은 글자)는 빼고 개수만."""
    if not isinstance(res, dict) or not res.get("ok"):
        return res
    out = {k: v for k, v in res.items() if k not in ("found", "near", "lines")}
    for k in ("found", "near", "lines"):
        if k in res:
            out[k] = len(res[k])
    return out


class FindMixin:
    """GenericToolbox에 섞는 글자 찾기 묶음. self.cur·self.shot·self.found·self.stop는 GenericToolbox의 것."""

    def _region_px(self, region) -> tuple[int, int, int, int]:
        """region(직전 win_screenshot 그림 좌표 [x, y, 너비, 높이]) → 창 픽셀 (x, y, 너비, 높이). win_screenshot과 같은 계산."""
        from . import generic as G

        s = self.shot
        rx, ry, rw, rh = [float(v) for v in region]
        if not s or s["hwnd"] != self.cur:
            raise G._Bad(G._err("need_screenshot", "region은 직전 win_screenshot 그림의 좌표입니다. 먼저 전체 그림을 찍으세요."))
        k = s["src_w"] / s["shown_w"]  # 직전 그림 → 창 픽셀
        return int(s["ox"] + rx * k), int(s["oy"] + ry * k), max(1, int(rw * k)), max(1, int(rh * k))

    def _crop_of(self, W: int, H: int, img: bytes, box) -> tuple[tuple[int, int, int, int], bytes]:
        """상자(여기서는 맞은 글자가 든 **줄 전체** 상자) 둘레(여유 포함)의 영역과 그 픽셀."""
        x, y, bw, bh = box
        m = CROP_MARGIN
        x0, y0 = max(0, int(x) - m), max(0, int(y) - m)
        cw, ch = min(W - x0, int(bw) + 2 * m), min(H - y0, int(bh) + 2 * m)
        cw, ch, part = w.crop(W, H, img, x0, y0, cw, ch)
        return (x0, y0, cw, ch), part

    def _shot_space(self, W: int, H: int):
        """직전 win_screenshot 그림을 기준으로 상자를 알릴 수 있나(그 그림이 있고 창 위치·크기가 그대로) → 변환 함수나 None."""
        s = self.shot
        if not s or s["hwnd"] != self.cur or tuple(s["win"]) != tuple(w.rect(self.cur)) or tuple(s.get("cap", (W, H))) != (W, H):
            return None
        k = s["src_w"] / s["shown_w"]
        return lambda b: [round((b[0] - s["ox"]) / k), round((b[1] - s["oy"]) / k), max(1, round(b[2] / k)), max(1, round(b[3] / k))]

    def t_find_text(self, text: str = "", region=None) -> dict:
        from . import generic as G
        from . import ocr

        ok, why = ocr.available()
        if not ok:
            return G._err("unavailable", "화면 글자 찾기를 쓸 수 없습니다: %s x, y(win_screenshot 그림 좌표)로 누르세요." % why)
        text = "" if text is None else str(text).strip()
        W, H, img = w.capture(self.cur)
        ox = oy = 0
        cw, ch, part = W, H, img
        if region:
            ox, oy, rw, rh = self._region_px(region)
            cw, ch, part = w.crop(W, H, img, ox, oy, rw, rh)
            if cw <= 0 or ch <= 0:
                return G._err("bad_args", "region이 창 밖입니다.")
            ox, oy = max(0, ox), max(0, oy)
        deadline = time.time() + ocr.DEADLINE  # 읽기 전체(다시 읽기 포함)의 시간 상한
        stopped = lambda: bool(self.stop.stopped)  # noqa: E731 - 조각 사이에 비상정지를 본다
        try:
            lines = ocr.recognize(cw, ch, part, deadline=deadline, stop=stopped)
            exact = ocr.find_exact(lines, text) if text else []
            for k in ((4, 1) if text and not exact else ()):
                # 못 찾았으면 더 키워서(아주 작은 글자) 또는 원래 크기로(큰 글자) 한 번씩 더 읽는다. 처음 읽은 줄은 비슷한 글자(near) 후보로 남는다
                more = ocr.recognize(cw, ch, part, scale=k, deadline=deadline, stop=stopped)
                exact = ocr.find_exact(more, text)
                if exact:
                    lines = more
                    break
        except ocr.OcrStopped as e:
            raise w.Stopped("글자 찾기") from e
        except ocr.OcrError as e:
            return G._err("failed", "화면 글자를 읽지 못했습니다: %s 이 창은 x, y 좌표로 누르세요." % e)
        res: dict = {"lang": ocr.language(), "lines_read": len(lines)}
        conv = self._shot_space(W, H)
        res["box_space"] = "screenshot" if conv else "window"
        if conv is None:
            res["note"] = "직전 win_screenshot 그림이 없거나 창이 바뀌어, box는 창 픽셀 좌표입니다(누를 때는 found 번호를 쓰세요)."
        items: dict[int, dict] = {}
        tilted = False

        def put(n: int, h, approx: bool = False) -> dict:
            nonlocal tilted
            b = tuple(int(round(v)) for v in (h.box[0] + ox, h.box[1] + oy, h.box[2], h.box[3]))
            lb = h.line_box
            rect, crop = self._crop_of(W, H, img, (lb[0] + ox, lb[1] + oy, lb[2], lb[3]))  # 맞은 글자만이 아니라 그 줄 전체를 지킨다
            ok_pos = abs(h.tilt) <= ocr.TILT_MAX
            tilted = tilted or not ok_pos
            items[n] = {"box": b, "cx": b[0] + b[2] // 2, "cy": b[1] + b[3] // 2, "text": h.match, "line_text": h.line, "ctx": _ctx(h.line, h.match),
                        "query": text, "rect": rect, "crop": crop, "approx": approx, "clickable": ok_pos}
            d = {"n": n, "box": conv(b) if conv else list(b), "match": h.match, "line": h.line[:LINE_CHARS]}
            if h.partial:
                d["partial"] = True
            if approx:
                d.update(approx=True, ratio=h.ratio)
            if not ok_pos:
                d["clickable"] = False
            return d

        if text:
            res["found"] = [put(i + 1, h) for i, h in enumerate(exact[:FIND_MAX])]
            if len(exact) > FIND_MAX:
                res["more"] = len(exact) - FIND_MAX
            if not exact:
                near = ocr.find_near(lines, text, NEAR_MAX)
                if near:
                    res["near"] = [put(i + 1, h, approx=True) for i, h in enumerate(near)]  # 정확히 맞는 것이 없을 때만 있으니 번호가 겹치지 않는다
                    res["hint"] = ("정확히 맞는 글자는 없고 비슷한 것(near)만 있습니다. approx=true는 인식 오류일 수 있으니 눌러도 되는 것인지 "
                                   "match·line·box 위치로 확인하고, 누를 때는 label에 무엇을 누르는지 꼭 적으세요.")
                else:
                    res["hint"] = ("화면에서 그 글자를 찾지 못했습니다(글자가 아니라 그림이거나 너무 작을 수 있습니다). 이름·번호(win_find)나 "
                                   "win_screenshot의 x, y로 하세요.")
        else:
            rows, total, trunc = [], 0, False
            for ln in lines:
                if len(rows) >= LIST_LINES or total + len(ln.text) > LIST_CHARS:
                    trunc = True
                    break
                total += len(ln.text)
                x, y, bw, bh = ln.box
                b = tuple(int(round(v)) for v in (x + ox, y + oy, bw, bh))
                rows.append({"n": len(rows) + 1, "text": ln.text, "box": conv(b) if conv else list(b)})
            res["lines"] = rows
            res["note_lines"] = LINES_NOTE  # 번호로 누를 수 없다(items는 비워 둔다)
            if trunc:
                res["truncated"] = True
                res["total_lines"] = len(lines)
        if tilted:
            res["tilt_note"] = TILT_NOTE
        self.found = {"hwnd": self.cur, "win": tuple(w.rect(self.cur)), "cap": (W, H), "items": items, "t": time.time(), "lines": not text,
                      "query": text}
        res["window_size"] = [W, H]
        return res

    def _recognizes_same(self, it: dict, W: int, H: int, img: bytes) -> bool:
        """누르기 직전 확인: 맞은 글자가 든 **줄 전체**의 둘레 픽셀이 찾을 때와(거의) 같으면 같은 화면. 다르면 그 줄 둘레를 다시 읽어
        ① 맞은 글자가 같은 자리에 있고 ② 정규화한 줄 글자가 찾을 때의 줄 글자와 같을 때만 같은 화면(마우스를 올려 색만 바뀐 단추 등).
        '행 3 삭제'가 '행 4 삭제'로 바뀐 것처럼 같은 자리에 같은 글자가 와도 줄 글자가 다르면 바뀐 것이다. 통과하면 위험 판단에 쓰는
        줄 글자(ctx)를 다시 읽은 것으로 바꾼다(통과했으니 저장한 것과 같다). 다시 읽지 못하면 바뀐 것으로 본다(안전한 쪽)."""
        from . import ocr

        x0, y0, cw, ch = it["rect"]
        cw, ch, part = w.crop(W, H, img, x0, y0, cw, ch)
        if (cw, ch) == (it["rect"][2], it["rect"][3]) and _diff_px(it["crop"], part) <= max(4, int(cw * ch * SAME_PX)):
            return True
        bx, by, bw, bh = it["box"]
        want = ocr.norm(it["line_text"])
        pw, ph, padded = _pad(cw, ch, part, REREAD_PAD)  # 작은 조각은 잘 안 읽히니 바탕색으로 둘레를 넓혀 읽는다
        deadline = time.time() + 5.0
        for k in (None, 4, 1):  # 찾을 때와 같이 2배 → 4배 → 원래 크기로(같은 글자가 한 가지 크기에서만 읽히기도 한다)
            try:
                lines = ocr.recognize(pw, ph, padded, scale=k, deadline=deadline, stop=lambda: bool(self.stop.stopped))
            except ocr.OcrStopped as e:
                raise w.Stopped("글자 찾기") from e
            except ocr.OcrError:
                return False
            for ln in lines:
                if ocr.norm(ln.text) != want:
                    continue
                for h in ocr.find_exact([ln], it["text"]):
                    hx, hy = h.box[0] + x0 - REREAD_PAD, h.box[1] + y0 - REREAD_PAD
                    t = 3  # 같은 자리의 작은 허용 오차
                    if hx < bx + bw + t and bx < hx + h.box[2] + t and hy < by + bh + t and by < hy + h.box[3] + t:
                        it["ctx"] = _ctx(ln.text, h.match)
                        return True
        return False

    def _resolve_found(self, found, label: str = "") -> tuple[int, int, dict]:
        """win_click의 found=N → (화면 x, y, 찾은 자리). 좌표 누르기(_resolve_point)와 같은 계산: 창 사각형 원점 + 캡처 픽셀.
        누르기 직전 확인: 같은 창, 창 위치·크기, 그 자리 둘레가 그대로(_recognizes_same). 아니면 _Bad."""
        from . import generic as G

        f = self.found
        try:
            n = int(found)
        except (TypeError, ValueError):
            raise G._Bad(G._err("bad_args", "found는 win_find_text가 돌려준 번호(정수)입니다.")) from None
        if f and f["hwnd"] == self.cur and f.get("lines") and time.time() - f["t"] <= FOUND_TTL:
            raise G._Bad(G._err("need_find", LINES_NOTE))
        if not f or f["hwnd"] != self.cur or time.time() - f["t"] > FOUND_TTL or n not in f["items"]:
            raise G._Bad(G._err("need_find", "그 번호로 찾은 글자가 없거나 오래됐습니다(창을 바꾸거나 스크롤한 뒤에는 비워집니다). "
                                             "누를 글자로 win_find_text(text=)를 다시 부르세요."))
        it = f["items"][n]
        if not it.get("clickable", True):
            raise G._Bad(G._err("unclickable", TILT_NOTE))
        if it.get("approx") and not (label or "").strip():
            raise G._Bad(G._err("bad_args", "비슷한 글자(approx)로 누를 때는 label에 무엇을 누르는지 적어 주세요(인식 오류일 수 있어 인식 글자를 "
                                            "이름으로 쓰지 않습니다)."))
        wx, wy, rw, rh = w.rect(self.cur)
        if (wx, wy, rw, rh) != tuple(f["win"]):
            raise G._Bad(G._err("window_moved", "창 위치·크기가 글자를 찾은 뒤 바뀌었습니다. win_find_text를 다시 부르세요."))
        W, H, img = w.capture(self.cur)
        if (W, H) != tuple(f["cap"]):
            raise G._Bad(G._err("window_moved", "창 위치·크기가 글자를 찾은 뒤 바뀌었습니다. win_find_text를 다시 부르세요."))
        if not self._recognizes_same(it, W, H, img):
            raise G._Bad(G._err("screen_changed", "글자를 찾은 뒤 그 자리의 화면이 바뀌었습니다. win_find_text를 다시 부르세요."))
        return int(wx + it["cx"]), int(wy + it["cy"]), it
