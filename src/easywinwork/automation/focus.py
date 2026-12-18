"""진행 칸 강조용: AI가 지금 조작하는 칸의 화면 위치(물리 픽셀)를 알려 준다(S4, 2026-12-12).

GUI가 도구 시작 때 제어 연결로 부른다(AI 도구가 아님). **읽기만** 하고 아무것도 바꾸지 않는다.
- 화면 지도 대상: 칸 이름 → 컨트롤 사각형, 도구 모음 버튼 → 대략적인 사각형.
- 일반 모드: 컨트롤 번호 → 사각형, UIA 요소 번호 → 요소 사각형, 좌표(x, y; 직전 그림 좌표) → 작은 상자.
- exposed: 대상 창이 그 자리에서 실제로 보이는가(다른 창에 가려졌거나 최소화됐으면 False → GUI는 표시하지 않음).
"""
from __future__ import annotations

from . import win32 as w
from .picking import _phys

MAX_BOXES = 8
HINT_FIELD_KEYS = ("field", "button", "grid", "tab")


def _exposed(frame: int, rect: list[int]) -> bool:
    if not frame or not w.IsWindow(frame) or w.IsIconic(frame) or not w.IsWindowVisible(frame):
        return False
    cx, cy = (rect[0] + rect[2]) // 2, (rect[1] + rect[3]) // 2
    with w.dpi_aware():
        under = w.WindowFromPoint(w.POINT(cx, cy))
    return bool(under) and w.root_of(under) == w.root_of(frame)


def _mapped_boxes(worker, hint: dict) -> tuple[list[dict], int]:
    tb = worker.tools
    s = tb.s
    frame = s.frame
    boxes: list[dict] = []
    if not frame or not w.IsWindow(frame):
        return boxes, 0
    try:
        form, sc = s.current()
    except Exception:  # noqa: BLE001 - 화면이 없거나 바뀌는 중
        return boxes, frame
    for name in (hint.get("fields") or [])[:MAX_BOXES]:
        try:
            f = sc.field(str(name))
        except Exception:  # noqa: BLE001
            f = None
        if f is not None:
            try:
                h = s.locate(f)
                if w.IsWindowVisible(h) and s.on_screen(h):
                    boxes.append({"rect": list(_phys(h)), "label": f.name})
                    continue
            except Exception:  # noqa: BLE001
                pass
        # 도구 모음 버튼
        tbar = tb.map.toolbar
        if tbar and str(name) in tbar.buttons:
            try:
                bar = s.bar_window(tbar.window)
                boxes.append({"rect": worker.picker._toolbar_rect(tbar.buttons[str(name)], bar), "label": str(name)})
            except Exception:  # noqa: BLE001
                pass
    return boxes, frame


def _generic_boxes(worker, hint: dict) -> tuple[list[dict], int]:
    g = worker.generic
    boxes: list[dict] = []
    frame = g.frame
    if not frame or not w.IsWindow(frame):
        return boxes, 0
    label = hint.get("label") or ""
    if hint.get("control") is not None or hint.get("name"):
        it = None
        try:
            if hint.get("control") is not None:
                it = g._items.get(int(hint["control"]))
            else:  # 이름으로 정한 대상: 이미 훑어 둔 항목에서만 찾는다(표시하려고 창을 다시 훑지 않는다)
                from .finder import pick

                it, _ = pick([i for i in g._items.values() if i.extra.get("win") == g.cur], str(hint["name"]))
        except (TypeError, ValueError):
            it = None
        if it is not None and it.extra.get("win") == g.cur:
            name = label or it.title() or "컨트롤 %s" % it.extra.get("n", "")
            if it.via == "win":
                if w.IsWindow(it.h):
                    boxes.append({"rect": list(_phys(it.h)), "label": name})
            else:
                try:
                    with w.dpi_aware():
                        r = it.elem.CurrentBoundingRectangle
                        if r.right > r.left and r.bottom > r.top:
                            boxes.append({"rect": [int(r.left), int(r.top), int(r.right), int(r.bottom)], "label": name})
                except Exception:  # noqa: BLE001 - 요소가 사라짐
                    pass
    elif hint.get("element") is not None:
        try:
            e = g.uia.get(int(hint["element"]))
            with w.dpi_aware():
                r = e.CurrentBoundingRectangle
                boxes.append({"rect": [int(r.left), int(r.top), int(r.right), int(r.bottom)],
                              "label": label or (e.CurrentName or "요소")})
        except Exception:  # noqa: BLE001
            pass
    elif hint.get("point") and g.shot and g.shot.get("hwnd") == g.cur:
        try:
            s = g.shot
            k = s["src_w"] / s["shown_w"]
            wx, wy, _, _ = w.rect(g.cur)
            with w.dpi_aware():
                l, t, _, _ = w.screen_rect(g.cur)
            px, py = l + s["ox"] + float(hint["point"][0]) * k, t + s["oy"] + float(hint["point"][1]) * k
            boxes.append({"rect": [round(px - 14), round(py - 14), round(px + 14), round(py + 14)], "label": label or "클릭 위치"})
        except Exception:  # noqa: BLE001
            pass
    elif hint.get("found") is not None:  # win_find_text로 찾은 글자(캡처 픽셀 상자)
        try:
            fd = g.found
            it = fd["items"].get(int(hint["found"])) if fd and fd.get("hwnd") == g.cur else None
            if it:
                with w.dpi_aware():
                    l, t, _, _ = w.screen_rect(g.cur)
                bx, by, bw, bh = it["box"]
                boxes.append({"rect": [l + bx, t + by, l + bx + bw, t + by + bh], "label": label or it["text"][:20]})
        except Exception:  # noqa: BLE001
            pass
    elif hint.get("window"):
        boxes.append({"rect": list(_phys(g.cur)), "label": label or "창"})
    return boxes, frame


def focus_rects(worker, hint: dict) -> dict:
    """hint: {fields:[이름…]} 또는 {control|element|point|window, label}. 결과: {boxes:[{rect,label}], frame, exposed}."""
    try:
        if worker.mode == "generic":
            boxes, frame = _generic_boxes(worker, hint or {})
        else:
            boxes, frame = _mapped_boxes(worker, hint or {})
    except Exception:  # noqa: BLE001 - 강조는 부가 기능: 어떤 실패도 작업을 방해하지 않는다
        return {"boxes": [], "frame": 0, "exposed": False}
    if not boxes:
        return {"boxes": [], "frame": frame, "exposed": False}
    visible = [b for b in boxes if _exposed(frame, b["rect"])]
    with w.dpi_aware():
        fr = list(w.screen_rect(frame)) if frame and w.IsWindow(frame) else None
    return {"boxes": visible, "frame": frame, "frame_rect": fr, "exposed": bool(visible)}
