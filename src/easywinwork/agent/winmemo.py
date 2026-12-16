"""대화별 창 기억(G8): 대화마다 쓰던 창을 '다시 찾을 수 있는 정보'로 적어 두고, 대화를 다시 열 때 그 창을 찾는다.

창 번호(hwnd)는 프로그램을 다시 켜면 바뀌므로 프로그램(실행 파일 이름)·창 클래스·제목·화면 지도 앱 이름·권한으로 적는다.
찾을 때는 추측하지 않는다: 적어 둔 바로 그 창이 그대로 있거나, 조건에 맞는 열린 창이 정확히 하나일 때만 찾은 것으로 본다.
Qt도 Windows API도 쓰지 않는다(열린 창 목록은 부르는 쪽이 준다). 두 AI 연결이 같이 쓰는 공통 층이다.
"""
from __future__ import annotations

MAX_SPECS = 12  # 한 대화가 기억하는 창 수 상한(닫혀서 지금은 붙어 있지 않은 창 포함)
WEB_BROWSER = "webbrowser"  # 전용 웹 브라우저(창 번호 없이 붙는 대상)


def _norm(s) -> str:
    return " ".join(str(s or "").split())


def _exe(s) -> str:
    s = str(s or "").strip().lower()
    return "" if s.startswith("(") else s  # '(알 수 없음)'은 이름이 없는 것으로 본다


def make_spec(target, win=None) -> dict | None:
    """대상(Target) 하나를 기록으로 만든다. win은 그 창의 정보(exe_name·cls·title·pid가 있는 것, 모르면 None).
    다시 찾을 방법이 없는 대상(창 번호도 없고 전용 웹 브라우저도 아님)은 None."""
    hwnd = int(getattr(target, "hwnd", 0) or 0)
    access = "read" if getattr(target, "access", "write") == "read" else "write"
    if not hwnd:
        if not getattr(target, "web", False):
            return None
        return {"kind": WEB_BROWSER, "name": target.name, "access": access, "exe": "", "cls": "", "title": "", "app": "",
                "hwnd": 0, "pid": 0}
    kind = ("excel" if getattr(target, "excel", False) else "web" if getattr(target, "web", False)
            else "generic" if getattr(target, "generic", False) else "mapped")
    return {"kind": kind, "name": target.name, "access": access,
            "exe": _exe(getattr(win, "exe_name", "")), "cls": str(getattr(win, "cls", "") or ""),
            "title": _norm(getattr(win, "title", "") or getattr(target, "title", "")),
            "app": str(getattr(target, "program", "") or "") if kind == "mapped" else "",
            "hwnd": hwnd, "pid": int(getattr(win, "pid", 0) or 0)}


def _key(s: dict) -> tuple:
    app = str(s.get("app") or "")
    return _exe(s.get("exe")), str(s.get("cls") or ""), app, "" if app else _norm(s.get("title"))


def same_window(a: dict, b: dict) -> bool:
    """두 기록이 같은 창을 가리키는가: 창 번호·프로세스 번호가 같거나, 다시 찾는 조건(프로그램·클래스·화면 지도 앱 또는 제목)이 같다."""
    if a.get("kind") == WEB_BROWSER or b.get("kind") == WEB_BROWSER:
        return a.get("kind") == b.get("kind")
    if a.get("hwnd") and a.get("hwnd") == b.get("hwnd") and int(a.get("pid") or 0) == int(b.get("pid") or 0):
        return True
    return bool(_exe(a.get("exe"))) and _key(a) == _key(b)


def merge(old: list[dict], cur: list[dict], limit: int = MAX_SPECS) -> list[dict]:
    """지금 붙어 있는 창의 기록(cur)과 전에 적어 둔 기록(old)을 합친다. cur가 앞에 오고, old 가운데 cur의 어느 것과도 같은 창이
    아닌 것(닫혀서 지금은 붙어 있지 않은 창)은 뒤에 남긴다 — 대화를 다시 열 때 찾아보려고.
    사용자가 직접 뺀 창은 부르는 쪽이 forget으로 old에서 먼저 지운다."""
    out: list[dict] = list(cur)  # 지금 붙어 있는 창끼리는 조건이 같아도(같은 제목의 창 둘) 서로 다른 창이다
    for s in old:
        if not any(same_window(s, c) for c in out):
            out.append(s)
    return out[:limit]


def forget(specs: list[dict], spec: dict | None) -> list[dict]:
    return [s for s in specs if spec is None or not same_window(s, spec)]


def resolve(spec: dict, wins, extra=(), app_of=None, taken=frozenset()) -> tuple[str, object | None, int]:
    """기록 하나에 맞는 지금의 창을 찾는다. (상태, 창, 조건에 맞은 창 수)를 돌려준다.

    - "same": 적어 둔 바로 그 창(창 번호·프로세스 번호·프로그램·클래스가 모두 같음)이 그대로 있다.
    - "found": 그 창은 없지만, 프로그램·클래스가 같고 (화면 지도 앱이면 그 앱의 창, 아니면 제목이 같은) 열린 창이 정확히 하나다.
    - "ambiguous": 조건에 맞는 창이 여럿이다. 고르지 않는다(추측 금지).
    - "missing": 없다.
    wins는 평소 목록의 열린 창, extra는 목록 규칙에는 안 맞지만 살아 있는 창(다른 가상 데스크톱의 창 등: 바로 그 창인지 볼 때와
    조건에 맞는 창이 여럿인지 셀 때만 쓰고, 조건이 맞는다는 것만으로 붙이지는 않는다),
    app_of(클래스, 제목)는 화면 지도 앱 이름을 돌려주는 함수, taken은 다른 기록이 이미 차지한 창 번호."""
    exe, cls = _exe(spec.get("exe")), str(spec.get("cls") or "")
    hwnd, pid = int(spec.get("hwnd") or 0), int(spec.get("pid") or 0)
    if hwnd and pid and hwnd not in taken:
        for w in list(wins) + list(extra):
            if int(w.hwnd) == hwnd:
                if int(getattr(w, "pid", 0) or 0) == pid and _exe(getattr(w, "exe_name", "")) == exe and (getattr(w, "cls", "") or "") == cls:
                    return "same", w, 1
                break
    if not exe:
        return "missing", None, 0
    app, title = str(spec.get("app") or ""), _norm(spec.get("title"))

    def fits(w) -> bool:
        if int(w.hwnd) in taken or _exe(getattr(w, "exe_name", "")) != exe or (getattr(w, "cls", "") or "") != cls:
            return False
        if app:
            return app_of is not None and app_of(w.cls, w.title) == app
        return bool(title) and _norm(w.title) == title

    cands = {int(w.hwnd): w for w in wins if fits(w)}
    if not cands:
        return "missing", None, 0
    n = len(cands.keys() | {int(w.hwnd) for w in extra if fits(w)})
    return ("found", next(iter(cands.values())), 1) if n == 1 else ("ambiguous", None, n)


def plan(specs: list[dict], wins, extra=(), app_of=None) -> list[dict]:
    """대화의 창 기록 전체를 찾은 결과: [{"spec", "status", "win", "count"}] (기록 순서 그대로).
    한 창을 두 기록이 함께 차지하지 않는다: 바로 그 창인 기록이 먼저 차지하고, 나머지는 남은 창에서 찾는다.
    전용 웹 브라우저 기록은 창 목록으로 찾을 수 없어 status가 "webbrowser"다(부르는 쪽이 따로 다룬다)."""
    out: list[dict | None] = [None] * len(specs)
    taken: set[int] = set()
    for i, s in enumerate(specs):
        if s.get("kind") == WEB_BROWSER:
            out[i] = {"spec": s, "status": WEB_BROWSER, "win": None, "count": 0}
            continue
        st, w, n = resolve(s, wins, extra, app_of, taken)
        if st == "same":
            taken.add(int(w.hwnd))
            out[i] = {"spec": s, "status": st, "win": w, "count": n}
    for i, s in enumerate(specs):
        if out[i] is not None:
            continue
        st, w, n = resolve(dict(s, hwnd=0), wins, extra, app_of, taken)  # 바로 그 창은 위에서 이미 봤다
        if st == "found":
            taken.add(int(w.hwnd))
        out[i] = {"spec": s, "status": st, "win": w, "count": n}
    return [r for r in out if r is not None]


ACCESS_TEXT = {"read": "참조 전용", "write": "조작 가능"}
_PROBLEM = {
    "missing": "'%(name)s' 창은 지금 열려 있지 않거나 제목이 바뀌어 찾지 못했습니다.",
    "ambiguous": "'%(name)s' 창은 같은 프로그램·같은 제목의 창이 %(count)d개라 어느 것인지 알 수 없어 연결하지 않았습니다.",
    "admin": "'%(name)s' 창은 관리자 권한 확인이 필요해 자동으로 연결하지 않았습니다.",
    "browser": "'%(name)s' 창은 브라우저의 허용 창이 필요해 자동으로 연결하지 않았습니다.",
    "timeout": "'%(name)s' 창은 연결하는 데 오래 걸려 그만두었습니다.",
    WEB_BROWSER: "전용 웹 브라우저는 꺼져 있어 연결하지 않았습니다('＋ 창 추가'의 '웹 브라우저 열기'로 다시 엽니다).",
    "failed": "'%(name)s' 창에 다시 연결하지 못했습니다(%(error)s).",
}


def window_note(rows: list[dict], recorded: bool = True, pending: int = 0) -> tuple[str, bool]:
    """대화를 불러온 뒤의 창 상태를 사실대로 적은 글과, 사용자가 손볼 것이 있는지(True면 경고로 보인다).

    rows: [{"name", "state", "access", "count", "error", "lowered"}]. lowered는 기록은 조작이었지만 보기만으로 낮춰 붙였다는 뜻. state는 "on"(지금 연결돼 있음), "attaching"(이 대화에서 앞서 시작한
    연결이 아직 진행 중) 또는 _PROBLEM의 열쇠.
    recorded=False면 이 대화에 창 기록이 없는 것(이 기능 전에 한 대화), pending은 아직 연결 중인 창 수."""
    on = [r for r in rows if r.get("state") == "on"]
    going = [r for r in rows if r.get("state") == "attaching"]
    bad = [r for r in rows if r.get("state") in _PROBLEM]
    parts = []
    if not recorded:
        parts.append("이 대화에는 창 기록이 없어 지금 쓰던 창을 그대로 둡니다.")
    if on:
        parts.append("연결된 창: %s." % ", ".join("'%s'(%s)" % (r.get("name", ""), ACCESS_TEXT.get(r.get("access"), "조작 가능"))
                                                for r in on))
        low = [r for r in on if r.get("lowered")]
        if low:  # 적어 둔 바로 그 창이 아니라 다시 찾은 창: 조작 권한은 사용자가 직접 줄 때만 생긴다
            parts.append("%s 창은 프로그램을 다시 켠 창이라 참조 전용으로 연결했습니다. 조작하려면 창 칩에서 바꾸세요."
                         % ", ".join("'%s'" % r.get("name", "") for r in low))
    elif not pending and not going:
        parts.append("이 대화에서 쓰던 창이 없고, 지금 연결된 창도 없습니다." if recorded and not rows else "지금 연결된 창은 없습니다.")
    if going:
        parts.append("연결하는 중인 창: %s(끝나면 알립니다)." % ", ".join("'%s'" % r.get("name", "") for r in going))
    if pending:
        parts.append("이 대화에서 쓰던 창 %d개를 다시 연결하는 중입니다(끝나면 알립니다)." % pending)
    for r in bad:
        parts.append(_PROBLEM[r["state"]] % {"name": r.get("name", ""), "count": int(r.get("count") or 0),
                                             "error": str(r.get("error") or "알 수 없는 오류")[:120]})
    if any(r["state"] != WEB_BROWSER for r in bad):
        parts.append("필요하면 '＋ 창 추가'로 다시 골라 주세요.")
    return " ".join(parts), bool(bad)


def memory_note(ref: dict | None, provider: str) -> str:
    """대화를 불러온 뒤 AI의 기억이 어떻게 이어지는지 사실대로 적은 글. ref는 그 대화의 AI(CLI) 쪽 대화 번호 기록."""
    if ref and ref.get("id") and ref.get("provider") == provider:
        return "AI 기억: 다음 요청 때 AI가 이 대화를 이어받습니다(이어받지 못하면 그때 알리고 위 대화 글을 참고로 전달합니다)."
    if ref and ref.get("id"):
        return "AI 기억: 이 대화는 다른 AI 연결로 한 것이라 이어받지 못합니다. 다음 요청 때 위 대화 글을 참고용으로 전달합니다."
    return "AI 기억: 이어받을 AI 쪽 대화 기록이 없습니다. 다음 요청 때 위 대화 글을 참고용으로 전달합니다."
