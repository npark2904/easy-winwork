"""대상 지정 지원(doc/specs/chat-ui.md 6장): 후보 제시, 좌표로 컨트롤 식별, 임시 칸 등록.

GUI/실행층이 워커 JSON-RPC(`pick_candidates`, `identify_at`, `register_temp`, `clear_temp`)로만 부른다.
AI 도구 목록(TOOL_SPECS)에는 없다. 좌표는 모두 **물리 화면 픽셀**(배율 적용 후 실제 픽셀)이다.

- 좌표 계산은 이 스레드만 잠깐 화면 배율 인식(`w.dpi_aware()`)으로 바꿔서 한다. 프로세스 전체를 바꾸지 않는다
  (기존 도구가 쓰는 화면 지도 좌표가 어긋나지 않도록).
- 좌표로 컨트롤을 찾을 때는 화면 위 창을 보는 `WindowFromPoint`를 쓰지 않는다(GUI 오버레이가 위에 있으므로).
  대상 창에서 시작해 `ChildWindowFromPointEx`로 안쪽으로 내려간다.
- 비밀번호 칸(ES_PASSWORD)은 값을 읽지 않고(value=""), 임시 칸으로 등록하지도 않는다.
"""
from __future__ import annotations

import base64
import ctypes
import difflib
from typing import Any

from . import inputs
from . import win32 as w
from .driver import (_CONTAINER_FIELD, DriverError, _row_sorted, button_label, control_kind, pair_labels,
                     scan_dialog)
from .screenmap import Field, Locate, ToolButton, has_danger_word, norm
from .tools import Toolbox

MAX_NAMED = 12  # 이름(query)을 줄 때 돌려줄 후보 수
MAX_ALL = 30  # 이름이 없을 때
UNMAPPED_SLOTS = 6  # 이름으로 찾을 때 지도에 없는 칸에 따로 주는 자리
TOOLBAR_HALF = (26, 20)  # 도구 모음 버튼 대략 반크기(논리 픽셀). 크기를 지도에서 알 수 없어 근사값을 쓴다.

# 후보의 종류 이름(GUI가 쓰는 하나의 어휘). 지도의 칸 종류는 `field_kind`로 따로 준다.
KIND_OF_FIELD = {"text": "edit", "number": "edit", "lookup": "edit", "code": "edit", "combo": "combo",
                 "date": "date", "check": "check", "button": "button", "grid": "grid"}
KIND_OF_CONTROL = {"text": "edit", "combo": "combo", "date": "date", "check": "check", "radio": "check",
                   "afxcheck": "check", "button": "button", "grid": "grid", "static": "label"}
FIELD_KIND_OF = {"edit": "text", "combo": "combo", "date": "date", "check": "check", "button": "button",
                 "grid": "grid"}
KNOWN_FIELD_KINDS = {"text", "number", "combo", "date", "check", "lookup", "button", "grid"}
SAFE_BUTTON_WORDS = ("조회", "검색", "찾기", "닫기", "취소", "보기", "새로고침", "다음", "이전", "열기")
NO_ID = (0, -1, 0xFFFF)


def is_secret(h: int) -> bool:
    """비밀번호 칸인가(ES_PASSWORD). 이런 칸은 읽지도, 지정(등록)하지도 않는다."""
    return bool(w.is_password(h))


def guess_kind(h: int) -> str:
    """창 클래스·스타일로 후보 종류 추정(edit|combo|date|check|button|grid|label|other)."""
    return KIND_OF_CONTROL.get(control_kind(h) or "", "other")


def button_is_danger(label: str) -> bool:
    """임시 버튼은 안전해 보이는 글자가 아니면 위험으로 본다(애매하면 위험)."""
    t = button_label(label or "")
    if not t:
        return True
    if has_danger_word(t) or any(wd in t for wd in ("확인", "제출", "추가", "복사")):
        return True
    return not any(x in t for x in SAFE_BUTTON_WORDS)


def _phys(h: int) -> tuple[int, int, int, int]:
    """창 사각형(왼쪽, 위, 오른쪽, 아래)을 물리 화면 픽셀로. 좌표 측정에만 잠깐 배율 인식 모드를 쓴다.

    화면 지도 위치 비교(FormIndex 등)는 기존처럼 논리 좌표로 해야 하므로, 칸 찾기·인덱스 만들기는 이 모드 밖에서 한다.
    """
    with w.dpi_aware():
        return w.screen_rect(h)


def _logical(h: int) -> tuple[int, int, int, int]:
    with w.dpi_unaware():
        return w.screen_rect(h)


def _rect_box(h: int) -> list[int]:
    return list(_phys(h))


def _inside(r, x: int, y: int) -> bool:
    return r[0] <= x < r[2] and r[1] <= y < r[3]


def _png_shown_size(cw: int, ch: int, max_side: int) -> tuple[int, int]:
    """`w.png_bytes`가 줄이는 크기와 같은 식."""
    if max_side and max(cw, ch) > max_side:
        f = max_side / max(cw, ch)
        return max(1, int(cw * f)), max(1, int(ch * f))
    return cw, ch


def _score(query: str, names: list[str]) -> float:
    q = norm(query)
    best = 0.0
    for n in names:
        k = norm(n)
        if not q or not k:
            continue
        r = difflib.SequenceMatcher(None, q, k).ratio()
        if q in k or k in q:
            r = max(r, 0.85 + 0.15 * min(len(q), len(k)) / max(len(q), len(k)))
        best = max(best, r)
    return round(best, 3)


class Picker:
    def __init__(self, tools: Toolbox):
        self.tb = tools
        self.s = tools.s

    # ================================================================== 후보 제시
    def candidates(self, query: str | None = None, kind: str = "any", with_image: bool = False,
                   max_side: int = 900, limit: int | None = None) -> dict:
        s = self.s
        s.ensure()
        with s.workable():
            dialogs = s.dialogs()
            if kind == "window":
                root, items = s.frame, self._windows()
            elif dialogs:  # 대화상자가 떠 있으면 그 안의 칸이 대상(뒤의 화면은 막혀 있음)
                root = s.pick_dialog()
                items = self._dialog_items(root)
            else:
                root = s.frame
                items = self._form_items()
            items = [c for c in items if self._kind_ok(c["kind"], kind)]
            if query:
                for c in items:
                    c["score"] = _score(query, c["_names"])
                items.sort(key=lambda c: -c["score"])  # 파이썬 정렬은 안정적: 동점이면 읽는 순서 그대로
                items = self._with_unmapped_slots(items)
            else:
                items = items[:int(limit or MAX_ALL)]
            items = [self._strip(c) for c in items]
            res: dict[str, Any] = {"window_rect": _rect_box(root), "candidates": items,
                                   "scale": self._scale(root), "scope": "dialog" if root != s.frame else "window"}
            if with_image:
                res["image"] = self._image(root, max_side, res)
            return res

    @staticmethod
    def _with_unmapped_slots(ranked: list[dict]) -> list[dict]:
        """이름으로 찾는 경우 최대 12개. 지도에 없는 칸은 이름표를 알 수 없어 점수가 낮으므로(VB6 라벨은 창이 아님)
        최대 UNMAPPED_SLOTS개 자리를 따로 둔다. 못 찾은 칸이 바로 이 안에 있을 가능성이 크기 때문이다."""
        un = [c for c in ranked if not c["mapped"]][:UNMAPPED_SLOTS]
        ids = {c["id"] for c in un}
        rest = [c for c in ranked if c["id"] not in ids][:MAX_NAMED - len(un)]
        return sorted(un + rest, key=lambda c: -c["score"])

    @staticmethod
    def _kind_ok(ckind: str, want: str) -> bool:
        if want in ("any", "", None):
            return ckind not in ("label", "other", "window")
        if want == "field":
            return ckind not in ("button", "label", "other", "window")
        return ckind == want

    # ---- 화면(폼)의 칸: 지도에 있는 것 + 없는 것
    def _form_items(self) -> list[dict]:
        s, tb = self.s, self.tb
        form, sc = s.current()
        idx = s._index
        items, used = [], set()
        for f in sc.fields:
            if f.hidden:
                continue
            try:
                h = s.locate(f)
            except DriverError:
                continue
            if h in used or not s.on_screen(h):
                continue
            used.add(h)
            items.append(self._mapped(f, h))
        # 도구 모음 버튼(창 핸들이 없어 대략적인 위치만 안다)
        if self.tb.map.toolbar:
            try:
                bar = s.bar_window(self.tb.map.toolbar.window)
            except DriverError:
                bar = 0
            if bar:
                for name, b in self.tb.map.toolbar.buttons.items():
                    items.append(self._toolbar_cand(name, b, bar))
        # 지도에 없는 보이는 컨트롤
        raw = []
        for c in idx.ctls:
            h = c.hwnd
            if h in used or not w.IsWindowVisible(h) or c.x < -1000 or c.w <= 0 or c.h <= 0:
                continue
            k = control_kind(h)
            if k is None or k == "static":
                continue
            parent = w.hv(w.GetParent(h))
            if parent != form and control_kind(parent) in _CONTAINER_FIELD:
                continue  # 콤보 안의 Edit 등
            raw.append(h)
        labels = self._labels(form, raw)
        mapped_items = [c for c in items if not c["id"].startswith("m:toolbar:")]
        for h in raw:
            c = self._unmapped(h, labels.get(h, ""))
            c["near"] = self._near(c["rect"], mapped_items)
            items.append(c)
        return self._reading_order(items)

    @staticmethod
    def _near(rect, mapped: list[dict]) -> dict:
        """이름표를 알 수 없는 칸의 힌트: 왼쪽 같은 줄·바로 위에 있는 지도 칸의 이름."""
        l, t, r, b = rect
        h = max(1, b - t)
        left = above = None
        lx = ab = -10 ** 9
        for m in mapped:
            ml, mt, mr, mb = m["rect"]
            if mr <= l + 2 and min(b, mb) - max(t, mt) > h / 2 and mr > lx:
                left, lx = m["label"], mr
            if mb <= t + 2 and min(r, mr) - max(l, ml) > 0 and mb > ab:
                above, ab = m["label"], mb
        return {"left": left, "above": above}

    def _mapped(self, f: Field, h: int) -> dict:
        kind = KIND_OF_FIELD.get(f.kind, "other")
        secret = kind == "edit" and is_secret(h)
        value: Any = None
        if secret:
            value = ""
        elif f.kind not in ("button", "grid"):
            try:
                value = self.tb.read(f, h)
            except Exception:  # noqa: BLE001  읽기 실패는 값 없음으로(후보 제시가 멈추면 안 됨)
                value = None
        return self._cand("m:" + f.name, f.name, kind, value, _rect_box(h), True, secret,
                          _names=[f.name, *f.aliases], field_kind=f.kind, danger=f.danger,
                          enabled=bool(w.IsWindowEnabled(h)), temp=f.temp, cls=w.class_name(h),
                          ctrl_id=int(w.GetDlgCtrlID(h)))

    def _unmapped(self, h: int, label: str) -> dict:
        kind = guess_kind(h)
        secret = kind == "edit" and is_secret(h)
        cls = w.class_name(h)
        if not label:
            label = button_label(w.caption(h)) if kind in ("button", "check", "grid") else ""
        return self._cand("w:%d" % h, label or cls, kind, self._read_value(h, kind, secret), _rect_box(h), False,
                          secret, _names=[label, cls], enabled=bool(w.IsWindowEnabled(h)), cls=cls,
                          ctrl_id=int(w.GetDlgCtrlID(h)))

    def _toolbar_cand(self, name: str, b: ToolButton, bar: int) -> dict:
        r = self._toolbar_rect(b, bar)
        return self._cand("m:toolbar:" + name, name, "button", None, r, True, False, _names=[name],
                          field_kind="button", danger=b.danger, enabled=b.enabled, temp=b.temp, approx_rect=True)

    def _toolbar_rect(self, b: ToolButton, bar: int) -> list[int]:
        l, t, r, bm = _phys(bar)
        lr = _logical(bar)
        sc = (r - l) / (lr[2] - lr[0]) if lr[2] > lr[0] else 1.0
        cx, cy = l + b.x * sc, t + b.y * sc
        hx, hy = TOOLBAR_HALF[0] * sc, TOOLBAR_HALF[1] * sc
        return [round(cx - hx), round(cy - hy), round(cx + hx), round(cy + hy)]

    def _windows(self) -> list[dict]:
        out = []
        for h in w.top_windows(self.s.pid):
            if w.class_name(h) == "#32768":
                continue
            out.append(self._cand("w:%d" % h, w.caption(h) or w.class_name(h), "window", None, _rect_box(h), False,
                                  False, _names=[w.caption(h)], cls=w.class_name(h), ctrl_id=0))
        return out

    def _dialog_items(self, dlg: int) -> list[dict]:
        sc = scan_dialog(dlg)
        items = []
        for f in sc.fields:
            kind = KIND_OF_CONTROL.get(f.kind, "other")
            secret = f.password
            items.append(self._cand("w:%d" % f.hwnd, f.label or w.class_name(f.hwnd), kind,
                                    "" if secret else self._read_value(f.hwnd, kind, False), _rect_box(f.hwnd), False,
                                    secret, _names=[f.label, w.class_name(f.hwnd)], enabled=bool(w.IsWindowEnabled(f.hwnd)),
                                    cls=w.class_name(f.hwnd), ctrl_id=int(w.GetDlgCtrlID(f.hwnd)), in_dialog=True))
        for b in sc.buttons:
            items.append(self._cand("w:%d" % b.hwnd, b.label, "button", None, _rect_box(b.hwnd), False, False,
                                    _names=[b.label], enabled=bool(w.IsWindowEnabled(b.hwnd)),
                                    cls=w.class_name(b.hwnd), ctrl_id=int(w.GetDlgCtrlID(b.hwnd)), in_dialog=True,
                                    danger=button_is_danger(b.label)))
        return self._reading_order(items)

    @staticmethod
    def _cand(id_, label, kind, value, rect, mapped, secret, _names=None, **extra) -> dict:
        d = {"id": id_, "label": label, "kind": kind, "value": value, "rect": list(rect), "mapped": bool(mapped),
             "secret": bool(secret)}
        d.update(extra)
        d["_names"] = [n for n in (_names or [label]) if n]
        return d

    @staticmethod
    def _reading_order(items: list[dict]) -> list[dict]:
        return _row_sorted(items, lambda c: (c["rect"][0], c["rect"][1], c["rect"][2] - c["rect"][0],
                                             c["rect"][3] - c["rect"][1]))

    @staticmethod
    def _read_value(h: int, kind: str, secret: bool) -> Any:
        """바로 보이는 값만 빠르게 읽는다(느린 대상에서 마우스 이동이 멈추지 않도록 짧은 제한 시간)."""
        if secret:
            return ""
        try:
            if kind == "edit":
                v = w.get_text(h, timeout_ms=700)
                return v if len(v) <= 200 else v[:200] + "…"
            if kind == "combo":
                return inputs.read_combo(h)
            if kind == "date":
                return inputs.read_date(h)
            if kind == "check" and control_kind(h) in ("check", "radio"):
                return w.send(h, w.BM_GETCHECK, 0, 0, 700) == 1
        except Exception:  # noqa: BLE001
            return None
        return None

    def _labels(self, form: int, hwnds: list[int]) -> dict[int, str]:
        """칸 옆의 이름표(Static) 짝짓기. 간격 기준(픽셀)이 논리 좌표라서 배율 무시 모드에서 계산한다."""
        with w.dpi_unaware():
            statics = []
            for c in w.children(form):
                if w.IsWindowVisible(c) and control_kind(c) == "static" and w.caption(c):
                    statics.append((w.caption(c), *w.rect_in(c, form)))
            pairable = [h for h in hwnds if control_kind(h) in ("text", "combo", "date")]
            rects = [w.rect_in(h, form) for h in pairable]
            return dict(zip(pairable, pair_labels(rects, statics)))

    def _scale(self, root: int) -> float:
        l, _, r, _ = _phys(root)
        ll, _, lr, _ = _logical(root)
        return round((r - l) / (lr - ll), 3) if lr > ll else 1.0

    # ---- 캡처
    def _image(self, root: int, max_side: int, res: dict) -> dict:
        """후보 사각형(res['window_rect'])과 같은 영역의 그림. 창이 가려져 있어도 찍힌다(PrintWindow).

        그림 좌표 (ix, iy) → 화면 좌표: origin + (ix, iy) * src_size / shown_size.
        """
        l, t, r, b = _phys(root)
        # 배율을 모르는(인식 안 함) 프로그램은 자기 논리 크기로 그려 주므로 그 크기로 찍는다
        ctx = w.dpi_unaware() if w.window_dpi_awareness(root) == 0 else w.dpi_aware()
        with ctx:
            cw, ch, data = w.capture(root)
        png = w.png_bytes(cw, ch, data, max_side)
        sw, sh = _png_shown_size(cw, ch, max_side)
        res["window_rect"] = [l, t, r, b]
        return {"png_base64": base64.b64encode(png).decode("ascii"), "origin": [l, t],
                "src_size": [r - l, b - t], "shown_size": [sw, sh], "bytes": len(png)}

    # ================================================================== 좌표로 컨트롤 식별
    def identify_at(self, x: int, y: int) -> dict:
        s = self.s
        s.ensure()
        x, y = int(x), int(y)
        if w.IsIconic(s.frame):
            return {"found": False, "reason": "minimized", "control": None}
        root = 0
        for d in s.dialogs():  # 앱의 대화상자가 맨 앞에 있으면 그 안을 먼저 본다
            if w.IsWindowVisible(d) and _inside(_phys(d), x, y):
                root = d
                break
        if not root:
            if not _inside(_phys(s.frame), x, y):
                return {"found": False, "reason": "outside", "control": None}
            root = s.frame
        chain = self._chain(root, x, y)
        return {"found": True, "reason": None, "control": self._classify(chain, root, x, y)}

    @staticmethod
    def _chain(root: int, x: int, y: int) -> list[int]:
        """root에서 점 아래의 가장 안쪽 자식 창까지 내려간 목록(화면의 맨 위 창은 보지 않는다)."""
        chain, h = [root], root
        flags = w.CWP_SKIPINVISIBLE | w.CWP_SKIPTRANSPARENT
        with w.dpi_aware():  # 점은 물리 픽셀, ScreenToClient·ChildWindowFromPointEx도 같은 기준
            for _ in range(32):
                pt = w.POINT(x, y)
                w.ScreenToClient(h, ctypes.byref(pt))
                c = w.hv(w.ChildWindowFromPointEx(h, pt, flags))
                if not c or c == h:
                    break
                chain.append(c)
                h = c
        return chain

    def _classify(self, chain: list[int], root: int, x: int, y: int) -> dict:
        s, tb = self.s, self.tb
        if root != s.frame:  # 대화상자 안
            return self._dialog_control(chain, root)
        mapped: dict[int, Field] = {}
        form = 0
        try:
            form, sc = s.current()
            for f in sc.fields:
                if not f.hidden:
                    try:
                        mapped.setdefault(s.locate(f), f)
                    except DriverError:
                        pass
        except DriverError:
            pass
        for h in reversed(chain):  # 1) 지도에 있는 칸(콤보 안쪽 Edit 등은 바깥 칸으로 올라가 찾음)
            if h in mapped:
                return self._strip(self._mapped(mapped[h], h))
        hit = chain[-1]
        if tb.map.toolbar:  # 2) 도구 모음(창 핸들 없는 버튼): 클릭한 위치 가까이에 있는 버튼
            try:
                bar = s.bar_window(tb.map.toolbar.window)
            except DriverError:
                bar = 0
            if bar and bar in chain:
                for name, b in tb.map.toolbar.buttons.items():
                    r = self._toolbar_rect(b, bar)
                    if _inside(r, x, y):
                        return self._strip(self._toolbar_cand(name, b, bar))
        for h in reversed(chain):  # 3) 알려진 종류의 컨트롤(지도에 없음)
            if h == s.frame:
                break
            k = control_kind(h)
            if k is None:
                continue
            parent = w.hv(w.GetParent(h))
            if parent != form and control_kind(parent) in _CONTAINER_FIELD:
                continue  # 바깥(콤보 등)을 먼저 본다 = 한 칸 위로
            label = self._labels(form, [h]).get(h, "") if form else ""
            return self._strip(self._unmapped(h, label))
        if form:  # 4) 창 핸들이 없는 칸(라벨 그림 등): 지도 칸 중 사각형이 점을 포함하는 것
            for f in sc.fields:
                if f.hidden:
                    continue
                try:
                    h = s.locate(f)
                except DriverError:
                    continue
                if w.IsWindowVisible(h) and _inside(_phys(h), x, y):
                    return self._strip(self._mapped(f, h))
        # 5) 그 밖: 점 아래의 컨테이너(폼, 탭 묶음 등)
        d = self._cand("w:%d" % hit, w.caption(hit) or w.class_name(hit), "other", None, _rect_box(hit), False, False,
                       cls=w.class_name(hit), ctrl_id=int(w.GetDlgCtrlID(hit)))
        return self._strip(d)

    def _dialog_control(self, chain: list[int], dlg: int) -> dict:
        sc = scan_dialog(dlg)
        by_hwnd = {f.hwnd: f for f in sc.fields}
        by_hwnd.update({b.hwnd: b for b in sc.buttons})
        for h in reversed(chain):
            it = by_hwnd.get(h)
            if it is not None:
                break
        else:
            h = chain[-1]
            it = None
        if it is None:
            kind = guess_kind(h)
            return self._strip(self._cand("w:%d" % h, w.caption(h) or w.class_name(h), kind, None, _rect_box(h),
                                          False, False, cls=w.class_name(h), ctrl_id=int(w.GetDlgCtrlID(h)),
                                          in_dialog=True))
        is_btn = hasattr(it, "label") and not hasattr(it, "kind")
        kind = "button" if is_btn else KIND_OF_CONTROL.get(it.kind, "other")
        secret = (not is_btn) and it.password
        return self._strip(self._cand("w:%d" % h, it.label or w.class_name(h), kind,
                                      "" if secret or is_btn else self._read_value(h, kind, False), _rect_box(h),
                                      False, secret, cls=w.class_name(h), ctrl_id=int(w.GetDlgCtrlID(h)),
                                      in_dialog=True))

    @staticmethod
    def _strip(c: dict) -> dict:
        c.pop("_names", None)
        c.setdefault("cls", c.get("cls", ""))
        c["class"] = c.pop("cls", "")  # 요청 형식: class
        return c

    # ================================================================== 임시 칸
    def register_temp(self, id: str, name: str, kind: str | None = None) -> dict:  # noqa: A002
        name = (name or "").strip()
        try:
            return self._register(str(id), name, kind)
        except _Refused as e:
            return {"ok": False, "name": name, "error": e.code, "message": str(e)}

    def clear_temp(self) -> dict:
        return {"cleared": self.tb.map.clear_temp()}

    def _register(self, id_: str, name: str, kind: str | None) -> dict:
        s, tb = self.s, self.tb
        if not name or len(name) > 40:
            raise _Refused("bad_name", "이름은 1~40자여야 합니다.")
        if kind is not None and FIELD_KIND_OF.get(kind, kind) not in KNOWN_FIELD_KINDS:
            raise _Refused("bad_kind", "지원하지 않는 종류입니다: %s" % kind)
        s.ensure()
        if id_.startswith("m:toolbar:"):
            return self._alias_toolbar(id_[len("m:toolbar:"):], name)
        try:
            form, sc = s.current()
        except DriverError as e:
            raise _Refused("no_screen", str(e))
        if id_.startswith("m:"):
            src = id_[2:]
            try:
                f0 = sc.field(src)
            except KeyError:
                raise _Refused("not_found", "지도에서 '%s' 칸을 찾지 못했습니다." % src)
            if norm(name) == norm(f0.name):
                return {"ok": True, "name": f0.name, "error": None, "kind": f0.kind, "danger": f0.danger}
            f = f0.model_copy(update={"name": name, "aliases": [], "temp": True, "description": "사용자가 붙인 임시 이름"})
            self._add(sc, f)
            return {"ok": True, "name": name, "error": None, "kind": f.kind, "danger": f.danger}
        if not id_.startswith("w:"):
            raise _Refused("bad_id", "알 수 없는 id 형식: %s" % id_)
        try:
            h = int(id_[2:])
        except ValueError:
            raise _Refused("bad_id", "알 수 없는 id 형식: %s" % id_)
        if not w.IsWindow(h):
            raise _Refused("gone", "그 컨트롤이 이미 없습니다. 다시 지정해 주세요.")
        if h in set(s.dialogs()) or any(h in w.children(d) for d in s.dialogs()):
            raise _Refused("dialog", "대화상자 안의 칸은 임시 칸으로 등록하지 않습니다(대화상자 도구를 쓰세요).")
        idx = s._index
        if h not in {c.hwnd for c in idx.ctls}:
            raise _Refused("not_in_form", "현재 업무 화면 안의 컨트롤이 아닙니다.")
        ck = control_kind(h)
        if is_secret(h):
            raise _Refused("secret", "비밀번호 칸은 지정하지 않습니다.")
        gk = guess_kind(h)
        fk = FIELD_KIND_OF.get(kind, kind) if kind else FIELD_KIND_OF.get(gk)
        if not fk:
            raise _Refused("bad_kind", "이 컨트롤의 종류를 알 수 없습니다(%s). kind를 지정하세요." % w.class_name(h))
        if norm(name) in {norm(n) for ff in sc.fields if not ff.temp for n in [ff.name, *ff.aliases]}:
            raise _Refused("name_taken", "지도에 이미 있는 이름입니다: %s" % name)
        cls, cid = w.class_name(h), int(w.GetDlgCtrlID(h))
        same = [c for c in idx.ctls if c.cls == cls]
        if cid not in NO_ID and sum(1 for c in same if c.cid == cid) == 1:
            loc = Locate(cls=cls, id=cid)
        else:
            loc = Locate(cls=cls, nth=[c.hwnd for c in same].index(h))
        danger = button_is_danger(button_label(w.caption(h))) if fk == "button" else False
        f = Field(name=name, kind=fk, locate=loc, temp=True, danger=danger, tab=self._tabs_of(sc, h),
                  description="사용자가 지정한 칸(임시)")
        self._add(sc, f)
        try:
            ok = s.locate(f) == h  # 창을 다시 열어도 같은 방법으로 찾아지는지 지금 확인
        except DriverError:
            ok = False
        if not ok:
            sc.fields = [x for x in sc.fields if x is not f]
            sc._reindex()
            raise _Refused("unresolvable", "이 컨트롤을 다시 찾을 방법이 없습니다. 다른 칸을 지정하세요.")
        return {"ok": True, "name": name, "error": None, "kind": fk, "danger": danger, "class": cls, "ctrl_id": cid}

    def _add(self, sc, f: Field) -> None:
        try:
            sc.add_temp(f)
        except ValueError as e:
            raise _Refused("name_taken", str(e))

    def _alias_toolbar(self, src: str, name: str) -> dict:
        tbar = self.tb.map.toolbar
        if not tbar or src not in tbar.buttons:
            raise _Refused("not_found", "도구 모음에 '%s' 버튼이 없습니다." % src)
        if norm(name) == norm(src):
            return {"ok": True, "name": src, "error": None, "kind": "button", "danger": tbar.buttons[src].danger}
        old = tbar.buttons.get(name)
        if old is not None and not old.temp:
            raise _Refused("name_taken", "이미 있는 도구 모음 이름입니다: %s" % name)
        b = tbar.buttons[src].model_copy(update={"temp": True})
        tbar.buttons[name] = b
        return {"ok": True, "name": name, "error": None, "kind": "button", "danger": b.danger}

    def _tabs_of(self, sc, h: int) -> dict[str, str]:
        """그 컨트롤이 어느 탭 안에 있는지(탭 묶음 사각형 안 + 지금 활성인 탭). 바깥 → 안쪽 순서."""
        s = self.s
        out: dict[str, str] = {}
        l, t, r, b = _phys(h)
        cx, cy = (l + r) // 2, (t + b) // 2
        depth = {}
        for name, ts in sc.tabsets.items():
            d, p = 0, ts.parent
            while p:
                d += 1
                p = sc.tabsets[p.tabset].parent
            depth[name] = d
        for name in sorted(sc.tabsets, key=lambda n: depth[n]):
            th = s._index.find(sc.tabsets[name].locate)
            if not th or not w.IsWindowVisible(th) or h == th:
                continue
            if _inside(_phys(th), cx, cy):
                active = s.tab_active(sc, name)
                if active:
                    out[name] = active
        return out


class _Refused(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
