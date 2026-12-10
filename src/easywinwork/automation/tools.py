"""의미 단위 도구. 에이전트(AI)는 이 도구만 호출한다. 명세: doc/specs/tools.md"""
from __future__ import annotations

import base64
import time
import traceback

from . import inputs
from . import win32 as w
from .driver import DriverError, Session
from .safety import ActionLog, Approvals, StopSwitch
from .screenmap import AppMap, Field, UnknownName, norm


class ToolError(DriverError):
    pass


def _err(code, message, **extra):
    return {"ok": False, "error": {"code": code, "message": message, **extra}}


def _num(s):
    try:
        return float(str(s).replace(",", "").strip())
    except ValueError:
        return None


def same_value(kind: str, expected, got) -> bool:
    if kind == "check":
        return bool(expected) == bool(got)
    e, g = str(expected).strip(), str(got).strip()
    if e == g:
        return True
    if kind in ("number", "text") and _num(e) is not None and _num(e) == _num(g):
        return True
    if kind == "date":
        try:
            return inputs.parse_date(e) == inputs.parse_date(g)
        except inputs.InputError:
            return False
    return False


# 에이전트에게 보여 줄 도구 정의(이름, 설명, 입력 스키마)
def _obj(props: dict, required=()):
    return {"type": "object", "properties": props, "required": list(required)}


S = {"type": "string"}
TOOL_SPECS = [
    ("get_state", "현재 화면 요약(보이는 탭의 칸 이름과 값, 탭, 대화상자). all_tabs=true면 모든 탭.",
     _obj({"all_tabs": {"type": "boolean"}})),
    ("open_screen", "메뉴로 업무 화면을 연다.", _obj({"screen": S}, ["screen"])),
    ("read_field", "칸 값 읽기.", _obj({"field": S}, ["field"])),
    ("set_field", "칸에 값을 넣고 다시 읽어 검증한다. 콤보·날짜(YYYY-MM-DD)·체크(true/false)·검색 연동 칸 모두 가능.",
     _obj({"field": S, "value": {}}, ["field", "value"])),
    ("set_fields", "여러 칸을 한 번에 입력(탭 전환 포함). 실패한 칸 목록을 돌려준다.",
     _obj({"items": {"type": "array", "items": _obj({"field": S, "value": {}}, ["field", "value"])}}, ["items"])),
    ("select_option", "콤보 항목 선택.", _obj({"field": S, "option": S}, ["field", "option"])),
    ("list_options", "콤보 항목 목록.", _obj({"field": S}, ["field"])),
    ("toggle", "체크 켜기/끄기.", _obj({"field": S, "on": {"type": "boolean"}}, ["field", "on"])),
    ("set_date", "날짜 입력(YYYY-MM-DD).", _obj({"field": S, "date": S}, ["field", "date"])),
    ("switch_tab", "탭 전환(안쪽 탭이면 바깥 탭부터).", _obj({"tab": S}, ["tab"])),
    ("lookup", "돋보기 검색 팝업으로 값을 찾아 선택. 결과가 여럿이면 후보를 돌려주므로 choose(번호 1부터 또는 글자)로 다시 호출.",
     _obj({"field": S, "keyword": S, "choose": {"type": ["integer", "string"]}}, ["field", "keyword"])),
    ("click", "버튼·도구 모음 클릭. 위험 동작(등록 등)은 사용자 승인 후 받은 approval 토큰이 필요.",
     _obj({"button": S, "approval": S}, ["button"])),
    ("read_grid", "표(그리드) 읽기.", _obj({"grid": S, "max_rows": {"type": "integer"}}, ["grid"])),
    ("read_dialog", "떠 있는 메시지박스·팝업 읽기.", _obj({})),
    ("answer_dialog", "메시지박스 버튼 누르기(예: 확인, 예, 아니요).", _obj({"button": S}, ["button"])),
    ("wait_for", "조건 대기: dialog | no_dialog | field_value.",
     _obj({"what": S, "field": S, "value": {}, "timeout": {"type": "number"}}, ["what"])),
    ("screenshot", "필요한 영역만 캡처(form 또는 칸 이름).",
     _obj({"target": S, "margin": {"type": "integer"}, "max_side": {"type": "integer"}})),
]
TOOL_NAMES = [t[0] for t in TOOL_SPECS]
# 확인 대화상자에서 누르면 곧바로 위험 동작이 실행되는 버튼(승인 토큰 필요): 지금은 없음.
# 등록 확인창의 "예"는 등록 버튼을 승인받아 누른 뒤에만 나타나므로 따로 막지 않는다.


class Toolbox:
    def __init__(self, appmap: AppMap, log: ActionLog | None = None, approvals: Approvals | None = None,
                 stop: StopSwitch | None = None):
        self.map = appmap
        self.s = Session(appmap)
        self.log = log or ActionLog(None)
        self.approvals = approvals or Approvals()
        self.stop = stop or StopSwitch()

    # ------------------------------------------------------------ 호출 입구
    def call(self, name: str, args: dict | None = None) -> dict:
        args = dict(args or {})
        t0 = time.time()
        if name not in TOOL_NAMES:
            res = _err("unsupported", "알 수 없는 도구: %s" % name)
        elif self.stop.stopped:
            res = _err("stopped", "비상정지 상태입니다. 사용자가 재개해야 합니다.")
        else:
            try:
                res = getattr(self, "t_" + name)(**args)
                res = {"ok": True, **res} if "ok" not in res else res
            except UnknownName as e:
                res = _err("not_found", str(e), candidates=e.candidates)
            except DriverError as e:
                res = _err(e.code, str(e), **e.extra)
            except inputs.InputError as e:
                res = _err("invalid_value", str(e))
            except w.AccessDenied as e:
                res = _err("access_denied", str(e))
            except w.TargetHung as e:
                res = _err("target_hung", "대상 프로그램이 응답하지 않습니다: %s" % e)
            except TypeError as e:
                res = _err("bad_args", "인자 오류: %s" % e)
            except Exception as e:  # noqa: BLE001
                res = _err("internal", "%s: %s" % (type(e).__name__, e), trace=traceback.format_exc(limit=3))
        self.log.write(name, args, res, time.time() - t0)
        return res

    # ------------------------------------------------------------ 도우미
    def field(self, name: str) -> Field:
        _, sc = self.s.current()
        return sc.field(name)

    def _no_dialog(self):
        ds = self.s.dialogs()
        if ds:
            raise DriverError("대화상자가 떠 있습니다. 먼저 read_dialog/answer_dialog로 처리하세요.", "dialog_open",
                              dialogs=[self.s.dialog_info(h) for h in ds])

    def _prepare(self, f: Field) -> int:
        self._no_dialog()
        self.s.ensure_tab(f)
        h = self.s.locate(f)
        if not w.IsWindowEnabled(h):
            raise DriverError("'%s' 칸이 비활성입니다." % f.name, "disabled")
        return h

    def read(self, f: Field, h: int | None = None):
        h = h or self.s.locate(f)
        if f.kind == "check":
            if not self.s.on_screen(h):
                self.s.ensure_tab(f)
            return inputs.read_check(h, self.s.ctx(self.s.active_form()))
        reader = inputs.READERS.get(f.kind)
        if reader is None:
            raise DriverError("'%s'(%s)은 값을 읽을 수 없는 칸입니다." % (f.name, f.kind), "unsupported")
        return reader(h)

    def _methods(self, f: Field) -> list[str]:
        if f.input and f.input.get("method"):
            m = f.input["method"]
            return [m] if isinstance(m, str) else list(m)
        return inputs.DEFAULT[f.kind]

    # ------------------------------------------------------------ 도구
    def t_get_state(self, all_tabs: bool = False) -> dict:
        form, sc = self.s.current()
        tabs = self.s.active_tabs()
        dialogs = [self.s.dialog_info(h) for h in self.s.dialogs()]
        lines = ["화면: %s" % sc.title,
                 "탭: " + (", ".join("%s=%s" % kv for kv in tabs.items()) or "없음") +
                 "  (전체 탭: " + "; ".join("%s[%s]" % (k, "/".join(v.tabs)) for k, v in sc.tabsets.items()) + ")"]
        if dialogs:
            lines.append("대화상자: " + " | ".join("%s: %s [%s]" % (d["title"], d["text"], "/".join(d["buttons"]))
                                               for d in dialogs))
        fields, buttons, grids = {}, [], []
        frame_img = None
        for f in sc.fields:
            if f.kind == "code" and not all_tabs:
                continue
            try:
                h = self.s.locate(f)
            except DriverError:
                continue
            visible = self.s.on_screen(h)
            if not visible and not all_tabs:
                continue
            if f.hidden and f.kind != "code":
                continue
            if f.kind == "button":
                buttons.append(f.name + ("(위험)" if f.danger else "") + ("" if w.IsWindowEnabled(h) else "(비활성)"))
                continue
            if f.kind == "grid":
                grids.append(f.name)
                continue
            if f.kind == "check":
                if not visible:
                    continue
                if frame_img is None:
                    frame_img = True
                v = inputs.read_check(h, self.s.ctx(form))
            else:
                v = self.read(f, h)
            fields[f.name] = v
        def show(n, v):
            f = sc.field(n)
            mark = ("*" if f.required else "") + ("(검색)" if f.kind == "lookup" else "") + \
                   ("(목록)" if f.kind == "combo" else "") + ("(날짜)" if f.kind == "date" else "")
            if isinstance(v, bool):
                v = "☑" if v else "☐"
            else:
                v = str(v)
                v = '"%s"' % (v[:60] + "…" if len(v) > 60 else v)
            return "%s%s=%s" % (n, mark, v)

        lines.append("칸(*필수): " + " | ".join(show(n, v) for n, v in fields.items()))
        if buttons:
            lines.append("버튼: " + ", ".join(buttons))
        if grids:
            lines.append("표: " + ", ".join(grids))
        if self.map.toolbar:
            lines.append("도구 모음: " + ", ".join(n + ("(위험)" if b.danger else "") for n, b in
                                               self.map.toolbar.buttons.items() if b.enabled))
        return {"text": "\n".join(lines), "screen": sc.title, "tabs": tabs, "fields": fields, "dialogs": dialogs}

    def t_open_screen(self, screen: str) -> dict:
        self.s.ensure()
        sc = self.map.screen(screen)
        for h in self.s.forms():
            if w.caption(h) == sc.match.title:
                mc = self.s.mdi_client()
                w.send(mc, 0x0222, h, 0)  # WM_MDIACTIVATE
                self.s.refresh()
                return {"screen": sc.title, "opened": False}
        self._no_dialog()
        if not sc.open or not sc.open.menu:
            raise DriverError("이 화면을 여는 방법이 지도에 없습니다.", "unsupported")
        self.s.open_menu(sc.open.menu)
        ok = w.wait(lambda: w.caption(self.s.active_form()) == sc.match.title, 5.0)
        if not ok:
            raise DriverError("화면이 열리지 않았습니다: %s" % sc.title, "open_failed")
        self.s.refresh()
        return {"screen": sc.title, "opened": True}

    def t_read_field(self, field: str) -> dict:
        f = self.field(field)
        if f.kind == "button":
            raise DriverError("버튼은 읽을 수 없습니다.", "unsupported")
        if f.kind == "grid":
            return self.t_read_grid(field)
        return {"field": f.name, "value": self.read(f)}

    def t_set_field(self, field: str, value) -> dict:
        f = self.field(field)
        if f.kind == "combo":
            return self.t_select_option(field, str(value))
        if f.kind == "check":
            on = value if isinstance(value, bool) else str(value).strip().lower() in ("1", "true", "y", "yes", "on",
                                                                                      "켜기", "예", "체크", "v")
            return self.t_toggle(field, on)
        if f.kind == "date":
            return self.t_set_date(field, str(value))
        if f.kind in ("code", "button", "grid"):
            raise DriverError("'%s'(%s)에는 값을 넣을 수 없습니다." % (f.name, f.kind), "unsupported")
        value = "" if value is None else str(value)
        h = self._prepare(f)
        ctx = self.s.ctx(self.s.active_form())
        notes = []
        for m in self._methods(f):
            inputs.METHODS[f.kind][m](h, value, ctx)
            got = w.wait(lambda: (lambda g: g if same_value(f.kind, value, g) else None)(self.read(f, h)), 1.0)
            if got is not None:
                res = {"field": f.name, "value": self.read(f, h), "verified": True, "method": m}
                if f.kind == "lookup":
                    return self._after_lookup_text(f, value, res)
                return res
            notes.append("%s 방식 검증 실패(읽은 값 %r)" % (m, self.read(f, h)))
        return _err("verify_failed", "'%s' 입력 검증 실패" % f.name, notes=notes, value=self.read(f, h))

    def _code_field(self, f: Field) -> Field | None:
        if f.lookup and f.lookup.code:
            _, sc = self.s.current()
            return sc.field(f.lookup.code)
        return None

    def _after_lookup_text(self, f: Field, value: str, res: dict) -> dict:
        """검색 연동 칸: 이름을 넣은 뒤 숨은 코드가 채워졌는지 확인하고, 안 채워졌으면 검색 팝업으로."""
        cf = self._code_field(f)
        if cf is None:
            return res
        code = self.read(cf)
        if code:
            return {**res, "code": code}
        if not (f.lookup and f.lookup.button):
            return _err("verify_failed", "'%s' 코드가 채워지지 않았습니다." % f.name)
        r = self.t_lookup(f.name, value)
        if r.get("ok") is False:
            return r
        return {**r, "method": "lookup_popup"}

    def t_select_option(self, field: str, option: str) -> dict:
        f = self.field(field)
        if f.kind != "combo":
            raise DriverError("'%s'은 목록(콤보) 칸이 아닙니다." % f.name, "unsupported")
        h = self._prepare(f)
        idx = inputs.combo_find(h, option)
        want = w.combo_items(h)[idx]
        ctx = self.s.ctx(self.s.active_form())
        for m in self._methods(f):
            inputs.METHODS["combo"][m](h, option, ctx)
            if w.wait(lambda: inputs.read_combo(h) == want, 1.0):
                return {"field": f.name, "value": want, "verified": True, "method": m}
        return _err("verify_failed", "'%s' 선택 검증 실패" % f.name, value=inputs.read_combo(h))

    def t_list_options(self, field: str) -> dict:
        f = self.field(field)
        if f.kind != "combo":
            raise DriverError("'%s'은 목록(콤보) 칸이 아닙니다." % f.name, "unsupported")
        h = self.s.locate(f)
        return {"field": f.name, "options": [x for x in w.combo_items(h)]}

    def t_toggle(self, field: str, on: bool) -> dict:
        f = self.field(field)
        if f.kind != "check":
            raise DriverError("'%s'은 체크 칸이 아닙니다." % f.name, "unsupported")
        h = self._prepare(f)
        ctx = self.s.ctx(self.s.active_form())
        for m in self._methods(f):
            inputs.METHODS["check"][m](h, bool(on), ctx)
            if w.wait(lambda: inputs.read_check(h, ctx) == bool(on), 1.0):
                return {"field": f.name, "value": bool(on), "verified": True, "method": m}
        return _err("verify_failed", "'%s' 체크 검증 실패" % f.name, value=inputs.read_check(h, ctx))

    def t_set_date(self, field: str, date: str) -> dict:
        f = self.field(field)
        if f.kind != "date":
            raise DriverError("'%s'은 날짜 칸이 아닙니다." % f.name, "unsupported")
        d = inputs.parse_date(date)
        h = self._prepare(f)
        ctx = self.s.ctx(self.s.active_form())
        for m in self._methods(f):
            inputs.METHODS["date"][m](h, d, ctx)
            if w.wait(lambda: same_value("date", d.isoformat(), inputs.read_date(h)), 1.0):
                w.focus(ctx.form)
                return {"field": f.name, "value": inputs.read_date(h), "verified": True, "method": m}
        return _err("verify_failed", "'%s' 날짜 검증 실패" % f.name, value=inputs.read_date(h))

    def t_set_fields(self, items: list) -> dict:
        results, failed = [], []
        _, sc = self.s.current()

        def tab_key(it):  # 탭 전환을 줄이도록 탭 순서로 정렬
            try:
                f = sc.field(it["field"])
            except UnknownName:
                return ("~",)
            return tuple(f.tab.values())

        for it in sorted(items, key=tab_key):
            if self.stop.stopped:
                failed.append({"field": it.get("field"), "error": {"code": "stopped"}})
                continue
            r = self.call("set_field", {"field": it["field"], "value": it.get("value")})
            results.append({"field": it["field"], **r})
            if not r.get("ok"):
                failed.append({"field": it["field"], "error": r["error"]})
        return {"ok": not failed, "count": len(items), "done": len(items) - len(failed), "failed": failed,
                "results": results}

    def t_switch_tab(self, tab: str) -> dict:
        self._no_dialog()
        _, sc = self.s.current()
        hit = sc.tab_of(tab)
        if not hit:
            raise UnknownName(tab, [t for ts in sc.tabsets.values() for t in ts.tabs])
        self.s.switch_tab(*hit)
        tabs = self.s.active_tabs()
        if tabs.get(hit[0]) != hit[1]:
            raise DriverError("'%s' 탭으로 전환하지 못했습니다." % hit[1], "tab_failed", tabs=tabs)
        return {"tabs": tabs}

    # ------------------------------------------------------------ 검색 팝업
    def t_lookup(self, field: str, keyword: str, choose=None) -> dict:
        f = self.field(field)
        if not (f.lookup and f.lookup.button):
            raise DriverError("'%s'에는 검색 버튼이 없습니다." % f.name, "unsupported")
        lp = self.map.lookup_popup
        if lp is None:
            raise DriverError("검색 팝업 정보가 지도에 없습니다.", "unsupported")
        h = self._prepare(f)
        w.set_text(h, keyword)
        _, sc = self.s.current()
        btn = self.s.locate(sc.field(f.lookup.button))
        w.post(btn, w.BM_CLICK)
        pop = self.s.wait_dialog(3.0, match=lp.match)
        if not pop:
            raise DriverError("검색 팝업이 열리지 않았습니다.", "lookup_failed")
        try:
            from .driver import FormIndex

            idx = FormIndex(pop)
            kw = idx.find(lp.keyword)
            w.set_text(kw, keyword)
            w.post(idx.find(lp.search), w.BM_CLICK)
            time.sleep(0.3)
            grid = idx.find(lp.grid)
            ctx = inputs.Ctx(form=pop, frame=pop)
            rows = inputs.read_grid(grid, ctx, "ctrl_c_attach")
            if rows is None:
                rows = inputs.read_grid(grid, ctx, "ctrl_c_sendinput")
            if rows is None:
                raise DriverError("검색 결과를 읽지 못했습니다(그리드 복사 차단). screenshot으로 확인하세요.",
                                  "unsupported")
            pick = self._pick_row(rows, keyword, choose)
            if isinstance(pick, dict):
                return pick
            w.post_click(grid, 40, lp.header_h + lp.row_h // 2)
            for _ in range(pick):
                w.post_key(grid, w.VK_DOWN)
            time.sleep(0.1)
            w.post(idx.find(lp.select), w.BM_CLICK)
            if not w.wait(lambda: not w.IsWindow(pop), 3.0):
                raise DriverError("검색 팝업이 닫히지 않았습니다.", "lookup_failed")
            pop = 0
            time.sleep(0.1)
            res = {"field": f.name, "value": self.read(f), "chosen": rows[pick], "verified": True}
            cf = self._code_field(f)
            if cf:
                res["code"] = self.read(cf)
                res["verified"] = bool(res["code"])
            return res
        finally:
            if pop and w.IsWindow(pop):
                w.post(pop, w.WM_CLOSE)
                w.wait(lambda: not w.IsWindow(pop), 2.0)

    @staticmethod
    def _pick_row(rows, keyword, choose):
        if not rows:
            return _err("no_result", "검색 결과가 없습니다: %s" % keyword)
        if isinstance(choose, int) or (isinstance(choose, str) and choose.isdigit()):
            i = int(choose) - 1
            if 0 <= i < len(rows):
                return i
            return _err("invalid_value", "번호 범위 밖: %s (1~%d)" % (choose, len(rows)))
        key = norm(choose or keyword)
        if len(rows) == 1:
            return 0
        exact = [i for i, r in enumerate(rows) if any(norm(c) == key for c in r)]
        if len(exact) == 1:
            return exact[0]
        if choose:
            part = [i for i, r in enumerate(rows) if any(key in norm(c) for c in r)]
            if len(part) == 1:
                return part[0]
        return _err("ambiguous", "검색 결과가 %d건입니다. choose로 번호를 지정하세요." % len(rows),
                    candidates=["%d. %s" % (i + 1, " | ".join(r)) for i, r in enumerate(rows[:20])])

    # ------------------------------------------------------------ 클릭·대화상자
    def t_click(self, button: str, approval: str | None = None) -> dict:
        self.s.ensure()
        tb = self.map.toolbar
        f = None
        try:
            f = self.field(button)
            if f.kind != "button":
                f = None
        except (UnknownName, DriverError):
            f = None
        if f is None and not (tb and button in tb.buttons):
            cands = []
            try:
                _, sc = self.s.current()
                cands = [x.name for x in sc.fields if x.kind == "button"]
            except DriverError:
                pass
            raise UnknownName(button, cands + (list(tb.buttons) if tb else []))
        danger = f.danger if f else tb.buttons[button].danger
        name = f.name if f else button
        screen = ""
        try:
            screen = self.s.current()[1].screen
        except DriverError:
            pass
        if danger and not self.approvals.consume(approval, "click:" + name, screen):
            return _err("needs_approval", "'%s'은 위험 동작입니다. 사용자 승인(토큰)이 필요합니다." % name,
                        action="click:" + name)
        self._no_dialog()
        if f:
            h = self._prepare(f)
            w.post(h, w.BM_CLICK)
        else:
            if not tb.buttons[button].enabled:
                pass  # 지도상 비활성이어도 실제 상태는 다를 수 있음: 그대로 시도
            self.s.click_toolbar(button)
        time.sleep(0.2)
        dlg = [self.s.dialog_info(h) for h in self.s.dialogs()]
        return {"clicked": name, "dialogs": dlg}

    def t_read_dialog(self) -> dict:
        self.s.ensure()
        return {"dialogs": [self.s.dialog_info(h) for h in self.s.dialogs()]}

    def t_answer_dialog(self, button: str) -> dict:
        ds = self.s.dialogs()
        if not ds:
            raise DriverError("떠 있는 대화상자가 없습니다.", "no_dialog")
        h = ds[-1]
        for d in reversed(ds):  # 메시지박스 우선
            if w.class_name(d) == "#32770":
                h = d
                break
        if not self.s.press_dialog_button(h, button):
            raise UnknownName(button, self.s.dialog_info(h)["buttons"])
        w.wait(lambda: not w.IsWindow(h), 3.0)
        time.sleep(0.15)
        return {"closed": not w.IsWindow(h), "dialogs": [self.s.dialog_info(x) for x in self.s.dialogs()]}

    def t_wait_for(self, what: str, field: str | None = None, value=None, timeout: float = 5.0) -> dict:
        timeout = min(float(timeout), 60.0)
        if what == "dialog":
            ok = bool(w.wait(lambda: self.s.dialogs(), timeout))
        elif what == "no_dialog":
            ok = bool(w.wait(lambda: not self.s.dialogs(), timeout))
        elif what == "field_value":
            f = self.field(field or "")
            ok = bool(w.wait(lambda: same_value(f.kind, value, self.read(f)), timeout))
        else:
            raise DriverError("what은 dialog, no_dialog, field_value 중 하나입니다.", "bad_args")
        return {"ok": ok, "what": what}

    # ------------------------------------------------------------ 그리드·캡처
    def t_read_grid(self, grid: str, max_rows: int = 200) -> dict:
        f = self.field(grid)
        if f.kind != "grid":
            raise DriverError("'%s'은 표가 아닙니다." % f.name, "unsupported")
        h = self._prepare(f)
        ctx = self.s.ctx(self.s.active_form())
        method = (f.input or {}).get("method")
        rows = None
        for m in ([method] if method else ["ctrl_c_attach", "ctrl_c_sendinput"]):
            rows = inputs.read_grid(h, ctx, m)
            if rows is not None:
                break
        if rows is None:
            raise DriverError("표를 읽지 못했습니다(복사 차단). screenshot으로 확인하세요.", "unsupported")
        return {"grid": f.name, "columns": f.columns or [], "rows": rows[:max_rows], "total": len(rows), "method": m}

    def t_screenshot(self, target: str = "form", margin: int = 8, max_side: int = 800) -> dict:
        self.s.ensure()
        fw, fh, img = w.capture(self.s.frame)
        fx, fy, _, _ = w.rect(self.s.frame)
        if target in ("form", "", None):
            h = self.s.active_form() or self.s.frame
        elif target == "window":
            h = self.s.frame
        else:
            f = self.field(target)
            self.s.ensure_tab(f)
            h = self.s.locate(f)
            fw, fh, img = w.capture(self.s.frame)
        x, y, cw, ch = w.rect(h)
        m = 0 if target in ("form", "window", "", None) else margin
        cw2, ch2, part = w.crop(fw, fh, img, x - fx - m, y - fy - m, cw + 2 * m, ch + 2 * m)
        png = w.png_bytes(cw2, ch2, part, max_side)
        return {"png_base64": base64.b64encode(png).decode("ascii"), "w": cw2, "h": ch2, "bytes": len(png)}
