"""동작 목록(5차 G9): 한 번의 호출로 여러 동작을 차례로 하고, 동작마다 기존 도구가 돌려준 확인 결과로 맞는지 본다. 명세: doc/specs/tools.md

일반 창(win_do)과 웹(web_do)이 같이 쓴다. 두 도구 상자는 '동작 이름 → 기존 도구 이름' 표와 몇 가지 훅(_step_*)만 넘기고,
동작 하나의 실제 실행은 **기존 도구의 코드를 그대로** 탄다(찾기·통로·다시 읽기·비밀번호 거절·위험 승인 검사를 다시 만들지 않는다).

승인(워커 코드가 강제한다):
- 위험할 수 있는 동작(⚠)이 든 목록은 실행 전에 목록 전체를 한 번 승인받는다. 승인 동작 글 끝의 지문(#8자리)은 목록 전체를 정렬 키
  JSON으로 만든 해시라, 토큰은 정확히 그 목록에만 듣는다(값 하나만 바꿔도 다시 묻는다).
- 실행 중 위험 동작이 기존 도구의 승인 검사(_need)에 걸리면, 카드에 ⚠로 보인 바로 그 단계이고 대상도 미리 보기 때와 같을 때만
  그 동작 글로 일회용 내부 토큰을 만들어 바로 쓴다(Approvals.issue → consume). 아니면 그 단계에서 멈춘다(step_needs_approval).
  목록이 낱개 도구보다 느슨해지는 길은 만들지 않는다. 대상이 없는 ⚠ 단계(조합키·메뉴)는 미리 볼 때의 창(웹은 문서)과 같을 때만.
- 승인 글의 지문에는 미리 보기 결과(단계 줄·위험 동작 글 전부)도 들어간다. 카드가 떠 있는 동안 화면이 바뀌어 미리 보기가 달라지면
  토큰이 맞지 않아 다시 묻는다.
- 눌렸는지·끝났는지 모르는 단계(uncertain·busy) 뒤에는 가지 않는다.
"""
from __future__ import annotations

import hashlib
import json
import time
import unicodedata
from dataclasses import dataclass, field

MAX_STEPS = 20
LIST_LIMIT = 120.0  # 목록 전체 시간(초)
RESUME_TTL = 60.0  # 실제 입력으로 이어 하기 기록을 기억하는 시간(초)
EXPECT_WAIT = 5.0  # expect {text}를 기다리는 시간(초)
VALUE_SHOW = 60  # 승인 카드에 보이는 값 길이
READ_MAX = 500  # 결과에 싣는 읽은 값 길이
DROP = ("approval", "real", "program", "hold")  # 항목 안에 있으면 버리는 인자(승인·실제 입력은 목록 단위로만)


def _err(code, message, **extra):
    return {"ok": False, "error": {"code": code, "message": message, **extra}}


def clip(v, n: int = VALUE_SHOW) -> str:
    s = " ".join(str(v).split()) if not isinstance(v, str) else v.replace("\r\n", "\n").replace("\n", "⏎")
    return s if len(s) <= n else s[: n - 1] + "…"


def _hidden(c: str) -> bool:
    cat = unicodedata.category(c)
    return cat in ("Cf", "Co", "Cs") or (cat == "Cc" and c not in "\r\n\t")


def show(v, n: int = VALUE_SHOW) -> str:
    """승인 카드에 보일 값: 보이지 않는 글자(폭 없는 글자·방향 바꾸기 등)는 ⟨U+XXXX⟩로 드러내고, 자르면 전체 글자 수를 붙인다."""
    raw = "" if v is None else str(v)
    vis = "".join(("⟨U+%04X⟩" % ord(c)) if _hidden(c) else c for c in raw)
    out = clip(vis, n)
    return out if len(vis) <= n else "%s (모두 %d자)" % (out, len(raw))


def fingerprint(items) -> str:
    """목록 전체(정렬 키 JSON)의 해시 앞 8자리. 승인은 이 지문까지 같은 목록에만 듣는다."""
    return hashlib.sha256(json.dumps(items, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")).hexdigest()[:8]


def _flat(s) -> str:
    return " ".join(str(s if s is not None else "").split())


@dataclass
class Plan:
    """한 단계의 미리 보기(부작용 없이 정함)."""
    i: int  # 0부터
    do: str
    tool: str
    args: dict
    expect: dict | None
    line: str  # 승인 카드의 한 줄(번호·⚠ 없이)
    actions: list[str] = field(default_factory=list)  # 이 단계가 기존 도구의 승인 검사에 걸릴 때의 동작 글(⚠면 1개 이상)
    short: str = ""  # 목록 승인 동작 글에 넣는 짧은 이름("'저장' 누르기")
    key: object = None  # 미리 보기에서 찾은 대상(일반: (항목 식별값, 창), 웹: 요소 정체). 없으면 None
    asked: str = ""  # AI가 적은 대상 이름(미리 보기 때 대상이 없었으면 실행 때 이 이름과 정확히 같아야 한다)
    need_item: bool = False  # 대상(이름·번호·ref)을 정한 단계인가
    used: set = field(default_factory=set)  # 이번 단계에서 내부 토큰으로 통과시킨 동작 글
    secret: bool = False  # 미리 보기에서 찾은 대상이 비밀번호 칸이다(다음 넣기가 그 칸에 들어간다)
    scene: object = None  # 대상이 없는 단계: 미리 볼 때의 창(맨 위 창·제목, Space면 키를 받을 컨트롤) 또는 문서. 실행 때 같아야 통과


class Running:
    """실행 중인 목록. 도구 상자의 _need가 승인 토큰이 없을 때 grant()를 물어본다."""

    def __init__(self, plans: list[Plan], listed: bool, hold=()):
        self.plans, self.listed = plans, listed
        self.hold = {int(x) for x in hold or () if str(x).lstrip("-").isdigit()}  # 실행층이 장부를 보고 막은 단계(1부터)
        self.cur: int | None = None
        self.refused: list[str] = []  # 이번 단계에서 통과시키지 않은 동작 글
        self.session_ok = True  # 목록을 시작할 때 조작 시작 승인을 봤다(도는 동안 안쪽 도구가 다시 묻지 않게)

    def grant(self, tb, action: str) -> bool:
        """카드에 ⚠로 보인 이 단계의 이 동작이고 대상이 미리 보기 때와 같을 때만 일회용 내부 토큰을 만들어 바로 쓴다."""
        if self.cur is None:
            return False
        p = self.plans[self.cur]
        ok = (self.listed and (p.i + 1) not in self.hold and action in p.actions and action not in p.used
              and tb._step_same(p))
        if not ok:
            self.refused.append(action)
            return False
        p.used.add(action)
        tok = tb.approvals.issue(action)
        return tb.approvals.consume(tok, action, "")


# ---------------------------------------------------------------- 모양 검사
def _bad(message: str, step: int | None = None) -> dict:
    extra = {"step": step} if step else {}
    return _err("bad_args", message + " 아무것도 하지 않았습니다.", **extra)


def _check_expect(tb, i: int, e) -> str:
    locs = tb.STEP_LOCATORS
    form = "expect는 {text: 글, gone?: true} 또는 {%s: …, value 또는 contains: …} 모양입니다." % "|".join(locs)
    if not isinstance(e, dict) or not e:
        return "%d번째: %s" % (i, form)
    keys = set(e)
    if "text" in keys:
        if keys - {"text", "gone"} or not isinstance(e["text"], str) or not e["text"].strip() or not isinstance(e.get("gone", False), bool):
            return "%d번째: %s" % (i, form)
        return ""
    loc = [k for k in locs if k in keys]
    cmp = [k for k in ("value", "contains") if k in keys]
    if len(loc) != 1 or len(cmp) != 1 or keys - set(loc) - set(cmp):
        return "%d번째: %s" % (i, form)
    v = e[cmp[0]]
    if cmp[0] == "contains" and not isinstance(v, str):
        return "%d번째: contains는 글자입니다." % i
    if not isinstance(v, (str, bool, int, float)):
        return "%d번째: value는 글자·숫자·참거짓입니다." % i
    if loc[0] in ("control", "ref") and not _is_int(e[loc[0]]):
        return "%d번째: %s는 번호입니다." % (i, loc[0])
    return ""


def _is_int(v) -> bool:
    if isinstance(v, bool):
        return False
    try:
        int(v)
        return True
    except (TypeError, ValueError):
        return False


def validate(tb, steps) -> tuple[list[dict] | None, dict | None]:
    """목록 전체의 모양(동작 이름·필수 인자·개수)을 먼저 본다. 하나라도 틀리면 아무것도 하지 않고 몇 번째가 왜 틀렸는지 돌려준다."""
    if not isinstance(steps, list) or not 1 <= len(steps) <= MAX_STEPS:
        return None, _bad("steps는 동작 1~%d개의 목록입니다(받은 것: %s)." % (MAX_STEPS, "%d개" % len(steps) if isinstance(steps, list) else "목록 아님"))
    out = []
    for i, s in enumerate(steps, 1):
        if not isinstance(s, dict):
            return None, _bad("%d번째: 동작은 {do: 동작 이름, 그 도구의 인자} 모양입니다." % i, i)
        raw = str(s.get("do") or "").strip()
        do = raw[4:] if raw[:4] in ("win_", "web_") and raw[4:] in tb.STEP_TABLE else raw
        if do not in tb.STEP_TABLE:
            known = raw in tb.STEP_KNOWN or (tb.STEP_PREFIX[:4] + raw) in tb.STEP_KNOWN or raw in tb.STEP_ALONE
            if known:
                return None, _bad("%d번째: '%s'은(는) 목록에 넣을 수 없습니다. 이 동작은 따로 부르세요." % (i, raw), i)
            return None, _bad("%d번째: 모르는 동작 '%s'입니다. 쓸 수 있는 것: %s." % (i, raw, ", ".join(tb.STEP_TABLE)), i)
        tool = tb.STEP_TABLE[do]
        args = {k: v for k, v in s.items() if k not in ("do", "expect") + DROP}
        allowed = tb._step_allowed(tool)
        extra = sorted(set(args) - allowed)
        forbid = sorted(set(args) & set(tb.STEP_FORBID.get(do, ())))
        if forbid:
            return None, _bad("%d번째: 좌표(%s)로 누르는 것은 목록에 넣을 수 없습니다. 이 동작은 따로 부르세요." % (i, ", ".join(forbid)), i)
        if extra:
            return None, _bad("%d번째(%s): 이 동작에 없는 인자입니다: %s." % (i, do, ", ".join(extra)), i)
        for group in tb.STEP_NEED.get(do, ()):
            if not any(args.get(k) is not None and (k == "text" or args.get(k) != "") for k in group):
                return None, _bad("%d번째(%s): %s이(가) 필요합니다." % (i, do, " 또는 ".join(group)), i)
        for k in ("control", "ref"):
            if args.get(k) is not None and not _is_int(args[k]):
                return None, _bad("%d번째: %s는 번호입니다." % (i, k), i)
        item = {"do": do, **args}
        if s.get("expect") is not None:
            why = _check_expect(tb, i, s["expect"])
            if why:
                return None, _bad(why, i)
            item["expect"] = s["expect"]
        out.append(item)
    return out, None


# ---------------------------------------------------------------- 실행
def _list_action(prefix: str, plans: list[Plan], fp: str) -> str:
    danger = [p for p in plans if p.actions]
    names = [p.short.replace(":", " ") for p in danger[:5]] + (["외 %d개" % (len(danger) - 5)] if len(danger) > 5 else [])
    return "%s:동작 %d개 실행(위험 %d개 — %s)#%s" % (prefix, len(plans), len(danger), ", ".join(names), fp)


def _lines(plans: list[Plan]) -> list[str]:
    return ["%d. %s%s" % (p.i + 1, p.line, " ⚠" if p.actions else "") for p in plans]


def _row(p: Plan, res: dict) -> dict:
    r: dict = {"i": p.i + 1, "do": p.do, "ok": res.get("ok", True) is not False}
    for k in ("verified", "via"):
        if k in res:
            r[k] = res[k]
    for k in ("tried", "ctl"):  # 통로 기억(5차 G10): 멈춘 단계(오류)의 것도 싣는다(실행층이 단계마다 배운다)
        v = res.get(k, (res.get("error") or {}).get(k) if isinstance(res.get("error"), dict) else None)
        if v:
            r[k] = v
    if "verified" in res and res["verified"] is None:
        r["unverified"] = True
    for k in ("note", "warning", "channel_note", "new_windows", "busy", "uncertain"):
        if res.get(k):
            r[k] = res[k] if k != "note" else clip(res[k], 200)
    return r


def _stop(tb, plans, rows, p: Plan, res: dict, code: str, message: str, ran: bool, row_extra: dict | None = None, **extra) -> dict:
    """멈춘 결과: 멈춘 단계의 오류 코드, 'N개 중 M개를 하고 K번째에서 멈췄습니다', 한 것·안 한 것·지금 상태."""
    n, k = len(plans), p.i + 1
    row = {**_row(p, res), **(row_extra or {}), "ok": False, "code": code}
    if ran:
        row["ran"] = True  # 동작은 했지만 확인이 어긋났다
    done = len([r for r in rows if r.get("ok")]) + (1 if ran else 0)  # 동작은 한 단계도 '한 것'에 센다(다시 하지 않게)
    err = {"code": code, "message": "%d개 중 %d개를 하고 %d번째에서 멈췄습니다: %s" % (n, done, k, message), "step": k, **extra}
    out = {"ok": False, "error": err, "done": done, "total": n, "steps": rows + [row], "remaining_from": k + 1 if ran else k}
    try:
        st = tb._step_state()
        if st:
            out["state"] = st
    except Exception:  # noqa: BLE001 - 상태를 못 읽어도 결과는 돌려준다
        pass
    return out


def _expect(tb, e: dict) -> tuple[bool, dict]:
    """expect 확인: (맞는가, 결과 줄에 실을 것)."""
    if "text" in e:
        ok, info = tb._step_text(str(e["text"]), bool(e.get("gone")), EXPECT_WAIT)
        return ok, {"text": clip(e["text"]), **({"gone": True} if e.get("gone") else {}), "met": ok, **info}
    loc = next(k for k in tb.STEP_LOCATORS if k in e)
    got = tb._step_reread(loc, e[loc])
    if got.get("ok") is False:
        return False, {"read_error": (got.get("error") or {}).get("code", "failed")}
    text, checked = got.get("text"), got.get("checked")
    if "value" in e:
        v = e["value"]
        if isinstance(v, bool):
            ok = checked is not None and bool(checked) == v
        else:
            ok = _flat(text) == _flat(v)
    else:
        ok = _flat(e["contains"]) in _flat(text)
    info = {"got": clip(text if text is not None else "", READ_MAX)}
    if checked is not None:
        info["checked"] = checked
    return ok, info


def run(tb, steps, approval=None, real=False, hold=None) -> dict:
    """win_do·web_do의 본체. 순서: 모양 검사 → 조작 시작 승인(한 번) → 위험 미리 보기·목록 승인 → 차례로 실행."""
    t0 = time.time()
    items, bad = validate(tb, steps)
    if bad:
        return bad
    fp = fingerprint(items)
    rec, tb._steps_resume = tb._steps_resume, None  # 이어 하기 기록은 한 번만 쓴다
    resume = (bool(real) and rec is not None and rec["fp"] == fp and rec["win"] == tb._step_window() and time.time() < rec["until"])
    if resume:  # 실제 입력이 필요해 멈춘 같은 목록: 멈춘 자리부터(목록 승인·조작 시작 승인을 다시 묻지 않는다)
        plans, listed, start, rows = rec["plans"], rec["listed"], rec["at"], list(rec["rows"])
        hold = set(rec["hold"]) | set(Running([], False, hold).hold)  # 장부로 막은 단계는 이어 할 때도 막는다
    else:
        gate = tb._step_session(approval)
        if gate:
            return gate
        plans = []
        for i, it in enumerate(items):
            args = {k: v for k, v in it.items() if k not in ("do", "expect")}
            p = Plan(i, it["do"], tb.STEP_TABLE[it["do"]], args, it.get("expect"), "")
            stop = tb._step_preview(p, plans)
            if stop:
                return stop
            plans.append(p)
        listed = False
        if any(p.actions for p in plans):
            # 지문은 항목과 미리 보기 결과(단계 줄·위험 동작 글 전부)로 만든다: 카드에 보인 그대로일 때만 토큰이 맞는다
            afp = fingerprint({"items": items, "lines": _lines(plans), "actions": [p.actions for p in plans]})
            action = _list_action(tb.STEP_PREFIX, plans, afp)
            if not tb.approvals.consume(approval, action, ""):
                head = tb._step_card_head()
                return _err("needs_approval", "위험할 수 있는 동작(⚠)이 든 목록이라 실행 전에 목록 전체를 한 번 승인받습니다. 아직 아무것도 하지 "
                                              "않았습니다.", action=action, detail=head + _lines(plans), total=len(plans),
                            actions=[a for p in plans for a in p.actions], danger_steps=[p.i + 1 for p in plans for _ in p.actions])
            listed = True
        start, rows = 0, []
    ctx = Running(plans, listed, hold)
    tb._steps = ctx
    try:
        prev: dict | None = None
        for p in plans[start:]:
            if time.time() - t0 > LIST_LIMIT:
                return _stop(tb, plans, rows, p, {}, "list_timeout", "목록 전체 시간(%d초)을 넘겨 이 동작 전에 멈췄습니다." % LIST_LIMIT, False)
            if tb.stop.stopped:
                return _stop(tb, plans, rows, p, {}, "stopped", "비상정지 상태입니다. 사용자가 재개해야 합니다.", False)
            chk = tb._step_check(p, p.i > start, prev)
            if chk:
                e = chk.get("error") or {}
                more = {k: v for k, v in e.items() if k not in ("code", "message")}
                return _stop(tb, plans, rows, p, chk, e.get("code", "failed"), e.get("message", ""), False, **more)
            args = dict(p.args)
            if real and p.tool in tb.STEP_REAL and (not resume or p.i == start):
                args["real"] = True  # 이어 하기의 실제 입력은 멈춘 그 단계에만: 뒤 단계는 평소 통로로(또 필요하면 거기서 다시 멈춘다)
            ctx.cur, ctx.refused = p.i, []
            try:
                res = tb._step_call(p.tool, args)
            finally:
                ctx.cur = None
            if not isinstance(res, dict):
                res = _err("internal", "도구가 결과를 돌려주지 않았습니다.")
            tb._step_done(p, res)
            prev = res
            e = (res.get("error") or {}) if res.get("ok") is False else {}
            code = e.get("code", "")
            if code == "needs_approval":
                held = (p.i + 1) in ctx.hold
                why = ("이 단추는 진행 장부에 이미 넣었거나 넣었는지 모르는 건이라 목록 승인으로 누르지 않았습니다. 화면에서 확인한 뒤 낱개 도구로 부르세요."
                       if held else "이 동작은 따로 승인이 필요합니다(목록 카드에 없던 위험 동작이거나 대상이 미리 볼 때와 다름). 그 동작을 낱개 "
                                    "도구로 부르고, 남은 동작은 그 뒤에 보내세요.")
                return _stop(tb, plans, rows, p, res, "step_needs_approval", why, False, step_action=e.get("action", ""))
            if code == "needs_foreground" and e.get("retry_real"):
                tb._steps_resume = {"fp": fp, "win": tb._step_window(), "at": p.i, "rows": list(rows), "plans": plans, "listed": listed,
                                    "hold": set(ctx.hold), "until": time.time() + RESUME_TTL}
                more = {k: v for k, v in e.items() if k not in ("code", "message")}
                return _stop(tb, plans, rows, p, res, code, e.get("message", ""), False, **more)
            if code:
                more = {k: v for k, v in e.items() if k not in ("code", "message", "trace")}
                return _stop(tb, plans, rows, p, res, code, e.get("message", ""), False, **more)
            if res.get("verified") is False:
                return _stop(tb, plans, rows, p, res, "verify_failed", "넣은 뒤 다시 읽은 값이 기대와 다릅니다(%s)." % clip(res.get("value", ""), 80),
                             True)
            if res.get("met") is False:  # 일반 창의 기다리기: 조건이 안 됐는데 다음 동작을 하지 않는다
                return _stop(tb, plans, rows, p, res, "timeout", "기다린 조건이 채워지지 않았습니다. 같은 단추를 다시 누르지 마세요.", False)
            if res.get("uncertain") or res.get("busy"):  # 눌렸는지·끝났는지 모른다: 그 뒤(다음 ⚠ 단계 포함)를 하지 않는다
                return _stop(tb, plans, rows, p, res, "uncertain", "이 동작은 했을 수 있지만 프로그램이 답하지 않아 됐는지 모릅니다. 같은 동작을 다시 "
                                                                    "보내지 말고 화면(win_find·win_read)으로 확인한 뒤 남은 동작을 보내세요.", True)
            row = _row(p, res)
            if p.do == "read":
                row.update(tb._step_read_row(res))
            if p.expect:
                ok, info = _expect(tb, p.expect)
                row["expect"] = info
                if not ok:
                    return _stop(tb, plans, rows, p, res, "expect_failed", "동작은 했지만 확인(expect)이 기대와 다릅니다: %s"
                                 % json.dumps(info, ensure_ascii=False)[:200], True, row_extra=row)
            rows.append(row)
        out: dict = {"ok": True, "done": len(plans), "total": len(plans), "steps": rows}
        unsure = [r["i"] for r in rows if r.get("unverified")]
        if unsure:
            out["note"] = "다시 읽어 확인하지 못한 단계가 있습니다(%s번). 화면으로 확인하세요." % ", ".join(map(str, unsure))
        return out
    finally:
        tb._steps = None
