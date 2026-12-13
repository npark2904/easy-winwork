"""의미 단위 도구. 에이전트(AI)는 이 도구만 호출한다. 명세: doc/specs/tools.md"""
from __future__ import annotations

import base64
import time
import traceback

from . import inputs
from . import win32 as w
from .driver import DriverError, Session, button_label
from .safety import ActionLog, Approvals, StopSwitch
from .screenmap import AppMap, Field, UnknownName, is_danger_text, norm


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
    ("read_dialog", "떠 있는 메시지박스·팝업 읽기. 팝업의 입력 칸(번호, 종류, 이름, 값)과 위험 버튼 포함.",
     _obj({})),
    ("set_dialog_field", "지도에 없는 팝업의 칸에 값 넣기(다시 읽어 검증). field는 read_dialog의 칸 번호 또는 이름. "
     "dialog는 여러 창이 떠 있을 때 번호나 제목.",
     _obj({"field": {"type": ["integer", "string"]}, "value": {}, "dialog": {"type": ["integer", "string"]}},
          ["field", "value"])),
    ("answer_dialog", "메시지박스·팝업 버튼 누르기(예: 확인, 예, 아니요, 취소). 저장·삭제 같은 위험 버튼은 사용자 승인 "
     "후 받은 approval 토큰이 필요.",
     _obj({"button": S, "approval": S, "dialog": {"type": ["integer", "string"]}}, ["button"])),
    ("wait_for", "조건 대기: dialog | no_dialog | field_value.",
     _obj({"what": S, "field": S, "value": {}, "timeout": {"type": "number"}}, ["what"])),
    ("screenshot", "필요한 영역만 캡처(form, dialog 또는 칸 이름).",
     _obj({"target": S, "margin": {"type": "integer"}, "max_side": {"type": "integer"},
           "dialog": {"type": ["integer", "string"]}})),
]
TOOL_NAMES = [t[0] for t in TOOL_SPECS]
# 같은 인자로 다시 불러도 결과가 같은 도구. 호출 도중 사용자가 대상 창을 최소화해 실패하면 한 번 다시 한다.
# click·lookup·answer_dialog·open_screen은 두 번 실행되면 안 되므로 넣지 않는다.
RETRY_SAFE = {"get_state", "read_field", "set_field", "set_fields", "select_option", "list_options", "toggle",
              "set_date", "switch_tab", "read_grid", "read_dialog", "wait_for", "screenshot", "set_dialog_field"}
# 대화상자 버튼은 글자에 위험 단어(저장·삭제·등록 등, screenmap.DANGER_WORDS)가 있으면 승인 토큰이 필요하다.
# 등록 확인창의 "예"는 등록 버튼을 승인받아 누른 뒤에만 나타나므로 따로 막지 않는다.


class Toolbox:
    def __init__(self, appmap: AppMap, log: ActionLog | None = None, approvals: Approvals | None = None,
                 stop: StopSwitch | None = None, allow_foreground: bool = False):
        self.map = appmap
        self.s = Session(appmap)
        self.s.fg.allow = allow_foreground
        self.log = log or ActionLog(None)
        self.approvals = approvals or Approvals()
        self.stop = stop or StopSwitch()
        self._depth = 0
        self._tin = 0  # 바깥 호출을 시작할 때의 마지막 사용자 입력 시각
        self._seen_fills: dict[tuple[str, str], str] = {}  # (화면, 칸) → 그 칸을 채우는 것을 실제로 본 검색 칸(지도에 fills가 없을 때)

    @property
    def allow_foreground(self) -> bool:
        return self.s.fg.allow

    @allow_foreground.setter
    def allow_foreground(self, v: bool):
        self.s.fg.allow = bool(v)

    # ------------------------------------------------------------ 호출 입구
    def call(self, name: str, args: dict | None = None) -> dict:
        """도구 호출. 대상 창이 최소화·비활성·가려진 상태여도 사용자 화면을 건드리지 않게 한다.

        - 최소화돼 있으면 호출 동안만 투명하게 펼쳤다가 다시 최소화한다(Session.workable).
        - 호출 중 대상 프로그램이 맨 앞으로 나오면(메시지박스, 팝업, 포커스 이동) 사용자가 그 사이 입력하지 않은 경우
          원래 맨 앞 창을 되돌린다. 실제 키 입력을 허용해 썼을 때도 끝나면 되돌린다.
        """
        args = dict(args or {})
        t0 = time.time()
        outer = self._depth == 0
        fg0, tin = (w.fg(), w.last_input_tick()) if outer else (0, 0)
        if outer:
            self.s.fg.used = False
            self._tin = tin
        self._depth += 1
        try:
            iconic0 = bool(self.s.frame and w.IsIconic(self.s.frame))
            res = self._call_once(name, args)
            if (res.get("ok") is False and name in RETRY_SAFE and not iconic0 and self.s.frame
                    and w.IsWindow(self.s.frame) and w.IsIconic(self.s.frame)):
                res = self._call_once(name, args)  # 호출 도중 최소화됨: 펼친 상태로 다시
                res["retried"] = "minimized"
        finally:
            self._depth -= 1
            if outer:
                self._restore_foreground(fg0, tin)
        self.log.write(name, args, res, time.time() - t0)
        return res

    def _restore_foreground(self, fg0: int, tin: int):
        cur = w.fg()
        if not fg0 or cur == fg0 or not w.IsWindow(fg0) or not self.s.pid:
            return
        if w.pid_of(fg0) == self.s.pid:
            return  # 사용자가 원래 대상 프로그램을 쓰고 있었음
        took = self.s.fg.used
        if not took and (w.pid_of(cur) != self.s.pid or w.last_input_tick() != tin):
            return  # 다른 프로그램이 나왔거나 사용자가 그 사이 직접 창을 바꿈
        w.give_foreground(fg0)

    def _call_once(self, name: str, args: dict) -> dict:
        if name not in TOOL_NAMES:
            return _err("unsupported", "알 수 없는 도구: %s" % name)
        if self.stop.stopped:
            return _err("stopped", "비상정지 상태입니다. 사용자가 재개해야 합니다.")
        try:
            with self.s.workable():
                top = self._depth == 1  # set_fields 안의 set_field 같은 안쪽 호출은 제외
                snap = self._snapshot() if top else None
                res = getattr(self, "t_" + name)(**args)
                res = {"ok": True, **res} if "ok" not in res else res
                if snap:
                    self._after_call(snap, res)
            return res
        except UnknownName as e:
            return _err("not_found", str(e), candidates=e.candidates)
        except DriverError as e:
            return _err(e.code, str(e), **e.extra)
        except inputs.ForegroundNeeded as e:
            return _err("needs_foreground", str(e))
        except inputs.InputError as e:
            return _err("invalid_value", str(e))
        except w.Stopped as e:
            return _err("stopped", "사용자가 중지했습니다. 하던 동작을 멈췄습니다: %s" % e)
        except w.ForegroundLost as e:
            return _err("foreground_lost", str(e))
        except w.CaptureError as e:
            return _err("capture_failed", str(e))
        except w.AccessDenied as e:
            return _err("access_denied", str(e))
        except w.TargetHung as e:
            return _err("target_hung", "대상 프로그램이 응답하지 않습니다: %s" % e)
        except TypeError as e:
            return _err("bad_args", "인자 오류: %s" % e)
        except Exception as e:  # noqa: BLE001
            return _err("internal", "%s: %s" % (type(e).__name__, e), trace=traceback.format_exc(limit=3))

    # ------------------------------------------------------------ 호출 전후 비교(새 창, 화면 바뀜)
    def _snapshot(self):
        if not self.s.frame or not w.IsWindow(self.s.frame):
            return None
        try:
            return self.s.active_form(), set(self.s.dialogs()), self.s.bound
        except (DriverError, w.TargetHung):
            return None

    def _after_call(self, snap, res: dict):
        """호출 동안 생긴 대화상자를 알리고, 프로그램이 스스로 업무 화면을 바꿨으면 작업 화면을 옮긴다."""
        act0, dl0, bound0 = snap
        try:
            act1 = self.s.active_form()
            new = [h for h in self.s.dialogs() if h not in dl0]
        except (DriverError, w.TargetHung):
            return
        if new and "dialogs" not in res:
            res["new_dialogs"] = [self.s.dialog_info(h) for h in new]
        if act1 == act0 or self.s.bound != bound0 or bound0 not in (0, act0):
            return  # 바뀌지 않았거나, 도구가 직접 작업 화면을 정함(open_screen), 또는 원래 다른 화면이었음
        old = w.caption(act0) if act0 and w.IsWindow(act0) else self.s.bound_title
        now = w.caption(act1) if act1 else ""
        user = w.last_input_tick() != self._tin and not self.s.fg.used
        if user:  # 호출 중 사용자가 키보드·마우스를 썼다: 누가 바꿨는지 모르므로 다음 호출에서 멈춘다
            res["warning"] = "호출 도중 활성 화면이 '%s'(으)로 바뀌었습니다(사용자 조작일 수 있음)." % (now or "없음")
            return
        self.s.bind(act1)
        res["screen_changed"] = {"from": old, "to": now or None,
                                 "mapped": bool(now and self.map.screen_by_title(now))}

    # ------------------------------------------------------------ 도우미
    def field(self, name: str) -> Field:
        _, sc = self.s.current()
        return sc.field(name)

    def _no_dialog(self):
        ds = self.s.dialogs()
        if ds:
            raise DriverError("대화상자가 떠 있습니다. 먼저 read_dialog로 보고 set_dialog_field/answer_dialog로 "
                              "처리하세요.", "dialog_open",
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

    def _try_methods(self, f: Field, kind: str, h: int, value, ctx, verify, describe) -> tuple[str | None, list, bool]:
        return self._try(self._methods(f), kind, h, value, ctx, verify, describe)

    @staticmethod
    def _try(methods, kind: str, h: int, value, ctx, verify, describe) -> tuple[str | None, list, bool]:
        """입력 방식을 차례로 시도하고 검증한다. (성공한 방식, 실패 메모, 맨 앞 필요로 건너뛴 방식이 있었는지)"""
        notes, need_fg = [], False
        for m in methods:
            try:
                inputs.METHODS[kind][m](h, value, ctx)
            except inputs.ForegroundNeeded:
                need_fg = True
                notes.append("%s 방식: 화면 맨 앞이 필요해 건너뜀" % m)
                continue
            if w.wait(verify, 1.0):
                return m, notes, need_fg
            notes.append("%s 방식 검증 실패(읽은 값 %r)" % (m, describe()))
        return None, notes, need_fg

    @staticmethod
    def _fail(name: str, what: str, notes, need_fg, value):
        if need_fg:
            return _err("needs_foreground", "'%s' %s: 메시지 방식이 통하지 않아 실제 키 입력이 필요합니다. 사용자가 "
                        "'화면 사용'을 허용해야 합니다." % (name, what), notes=notes, value=value)
        return _err("verify_failed", "'%s' %s 검증 실패" % (name, what), notes=notes, value=value)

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
                buttons.append(f.name + ("(임시)" if f.temp else "") + ("(위험)" if f.danger else "") +
                               ("" if w.IsWindowEnabled(h) else "(비활성)"))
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
                   ("(목록)" if f.kind == "combo" else "") + ("(날짜)" if f.kind == "date" else "")+ \
                   ("(임시)" if f.temp else "") + ("(자동)" if self._filled_by(sc, n) else "")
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
            lines.append("도구 모음: " + ", ".join(n + ("(임시)" if b.temp else "") + ("(위험)" if b.danger else "") for n, b in
                                               self.map.toolbar.buttons.items() if b.enabled))
        return {"text": "\n".join(lines), "screen": sc.title, "tabs": tabs, "fields": fields, "dialogs": dialogs}

    def t_open_screen(self, screen: str) -> dict:
        self.s.ensure()
        sc = self.map.screen(screen)
        same = [h for h in self.s.forms() if w.caption(h) == sc.match.title]
        if same:
            h = self.s.bound if self.s.bound in same else same[0]  # 같은 화면이 여럿이면 작업하던 것
            if self.s.active_form() != h:
                w.send(self.s.mdi_client(), 0x0222, h, 0)  # WM_MDIACTIVATE
                if not w.wait(lambda: self.s.active_form() == h, 2.0):
                    raise DriverError("화면을 앞으로 가져오지 못했습니다: %s" % sc.title, "open_failed")
            self.s.bind(h)
            res = {"screen": sc.title, "opened": False}
            if len(same) > 1:
                res["note"] = "같은 화면이 %d개 열려 있습니다. 작업 화면으로 고정한 것에만 입력합니다." % len(same)
            return res
        self._no_dialog()
        if not sc.open or not sc.open.menu:
            raise DriverError("이 화면을 여는 방법이 지도에 없습니다.", "unsupported")
        self.s.open_menu(sc.open.menu)
        ok = w.wait(lambda: w.caption(self.s.active_form()) == sc.match.title, 5.0)
        if not ok:
            raise DriverError("화면이 열리지 않았습니다: %s" % sc.title, "open_failed")
        self.s.bind(self.s.active_form())
        return {"screen": sc.title, "opened": True}

    def t_read_field(self, field: str) -> dict:
        f = self.field(field)
        if f.kind == "button":
            raise DriverError("버튼은 읽을 수 없습니다.", "unsupported")
        if f.kind == "grid":
            return self.t_read_grid(field)
        return {"field": f.name, "value": self.read(f)}

    def _auto_filled(self, f: Field, value) -> dict | None:
        """검색이 채워 주는 칸(업체명 등)은 직접 쓰지 않는다. 덮어쓰면 코드와 이름이 어긋난 채 저장될 수 있다.
        쓸 값이 이미 들어 있으면 그대로 성공으로 돌려주고(None이면 써도 되는 칸), 아니면 거절한다."""
        _, sc = self.s.current()
        owner = self._filled_by(sc, f.name)
        if owner is None:
            return None
        cur = self.read(f, self._prepare(f))
        if f.kind != "check" and value is not None and str(value) != "" and same_value(f.kind, str(value), cur):
            return {"field": f.name, "value": cur, "verified": True, "method": "unchanged"}
        raise DriverError("'%s'은(는) '%s' 검색이 채워 주는 칸이라 직접 쓸 수 없습니다. '%s'를 lookup으로 검색해 고르세요. "
                          "원하는 값이 검색에 없으면 사용자에게 알리고 묻습니다." % (f.name, owner, owner), "auto_filled")

    def t_set_field(self, field: str, value) -> dict:
        f = self.field(field)
        if (same := self._auto_filled(f, value)) is not None:
            return same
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
        m, notes, need_fg = self._try_methods(f, f.kind, h, value, ctx,
                                              lambda: same_value(f.kind, value, self.read(f, h)),
                                              lambda: self.read(f, h))
        if m is None:
            return self._fail(f.name, "입력", notes, need_fg, self.read(f, h))
        res = {"field": f.name, "value": self.read(f, h), "verified": True, "method": m}
        if f.kind == "lookup":
            return self._after_lookup_text(f, value, res)
        return res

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
        if (same := self._auto_filled(f, option)) is not None:
            return same
        h = self._prepare(f)
        idx = inputs.combo_find(h, option)
        want = w.combo_items(h)[idx]
        ctx = self.s.ctx(self.s.active_form())
        m, notes, need_fg = self._try_methods(f, "combo", h, option, ctx, lambda: inputs.read_combo(h) == want,
                                              lambda: inputs.read_combo(h))
        if m is None:
            return self._fail(f.name, "선택", notes, need_fg, inputs.read_combo(h))
        return {"field": f.name, "value": want, "verified": True, "method": m}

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
        self._auto_filled(f, on)
        h = self._prepare(f)
        ctx = self.s.ctx(self.s.active_form())
        m, notes, need_fg = self._try_methods(f, "check", h, bool(on), ctx,
                                              lambda: inputs.read_check(h, ctx) == bool(on),
                                              lambda: inputs.read_check(h, ctx))
        if m is None:
            return self._fail(f.name, "체크", notes, need_fg, inputs.read_check(h, ctx))
        return {"field": f.name, "value": bool(on), "verified": True, "method": m}

    def t_set_date(self, field: str, date: str) -> dict:
        f = self.field(field)
        if f.kind != "date":
            raise DriverError("'%s'은 날짜 칸이 아닙니다." % f.name, "unsupported")
        d = inputs.parse_date(date)
        if (same := self._auto_filled(f, d.isoformat())) is not None:
            return same
        h = self._prepare(f)
        ctx = self.s.ctx(self.s.active_form())
        m, notes, need_fg = self._try_methods(f, "date", h, d, ctx,
                                              lambda: same_value("date", d.isoformat(), inputs.read_date(h)),
                                              lambda: inputs.read_date(h))
        if m is None:
            return self._fail(f.name, "날짜", notes, need_fg, inputs.read_date(h))
        w.focus(ctx.form)
        return {"field": f.name, "value": inputs.read_date(h), "verified": True, "method": m}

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
        _, sc = self.s.current()
        before = None if f.lookup.fills else self._text_values(sc, f)  # 지도에 적혀 있지 않으면 무엇이 채워지는지 지켜본다
        prev = self.read(f, h)
        w.set_text(h, keyword)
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
            ctx = inputs.Ctx(form=pop, frame=pop, fg=self.s.fg)
            rows = inputs.read_grid(grid, ctx, "ctrl_c_attach")
            if rows is None:
                rows = inputs.read_grid(grid, ctx, "ctrl_c_sendinput")  # 허용 안 됐으면 ForegroundNeeded
            if rows is None:
                raise DriverError("검색 결과를 읽지 못했습니다(그리드 복사 차단). screenshot으로 확인하세요.",
                                  "unsupported")
            pick = self._pick_row(rows, keyword, choose)
            if isinstance(pick, dict):
                if pick["error"]["code"] == "no_result":  # 없는 값을 칸에 남겨 두지 않는다
                    w.post(pop, w.WM_CLOSE)
                    w.wait(lambda: not w.IsWindow(pop), 2.0)
                    pop = 0
                    w.set_text(h, "")
                    left = self.read(f, h)
                    pick["error"]["message"] += (" 칸에 남은 검색어는 지웠습니다." if not left else " 칸에 검색어가 남아 있으니 확인하세요.")
                    if prev and prev != keyword:
                        pick["error"]["message"] += " (검색 전 값: %s)" % prev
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
            if before is not None:
                filled = [n for n, v in self._text_values(sc, f).items() if v and v != before.get(n)]
                for n in filled:
                    self._seen_fills[(sc.screen, n)] = f.name
                if filled:
                    res["filled"] = filled  # 검색이 함께 채운 칸(이후 직접 쓰기를 막는다)
            return res
        finally:
            if pop and w.IsWindow(pop):
                w.post(pop, w.WM_CLOSE)
                w.wait(lambda: not w.IsWindow(pop), 2.0)

    def _text_values(self, sc, search: Field) -> dict[str, str]:
        """검색 전후를 견줄 글자·숫자 칸의 값(검색 칸 자신과 숨은 코드 칸은 뺀다)."""
        out = {}
        for x in sc.fields:
            if x.kind not in ("text", "number", "lookup") or x.hidden or x.name in (search.name, search.lookup.code):
                continue
            try:
                h = self.s.locate(x)
                if not w.is_password(h):
                    out[x.name] = str(self.read(x, h))
            except (DriverError, w.TargetHung):
                continue
        return out

    def _filled_by(self, sc, name: str) -> str | None:
        return sc.filled_by(name) or self._seen_fills.get((sc.screen, name))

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
        self.s.check_bound()  # 도구 모음 버튼은 활성 화면에 작용하므로, 다른 화면이 활성이면 누르지 않는다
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
        ds = self.s.dialogs()
        return {"dialogs": [self.s.dialog_info(h, detail=True, no=i + 1) for i, h in enumerate(ds)]}

    def _live_dialog(self, dialog=None) -> int:
        h = self.s.pick_dialog(dialog)
        if not w.IsWindowEnabled(h):
            raise DriverError("'%s' 위에 다른 대화상자가 떠 있습니다. 위의 창부터 처리하세요." % w.caption(h),
                              "dialog_blocked", dialogs=[self.s.dialog_info(x) for x in self.s.dialogs()])
        return h

    def t_answer_dialog(self, button: str, approval: str | None = None, dialog=None) -> dict:
        h = self._live_dialog(dialog)
        info = self.s.dialog_info(h)
        hit = [b for b in info["buttons"] if norm(b) == norm(button_label(button))]
        if not hit:
            raise UnknownName(button, info["buttons"])
        label = hit[0]
        if is_danger_text(label):
            action = "dialog:%s:%s" % (info["title"], label)
            if not self.approvals.consume(approval, action, ""):
                return _err("needs_approval", "'%s' 창의 '%s' 버튼은 위험 동작입니다. 사용자 승인(토큰)이 필요합니다."
                            % (info["title"], label), action=action)
        if not self.s.press_dialog_button(h, label):
            raise UnknownName(button, info["buttons"])
        w.wait(lambda: not w.IsWindow(h) or not w.IsWindowVisible(h) or not w.IsWindowEnabled(h), 3.0)
        time.sleep(0.15)
        return {"pressed": label, "closed": not (w.IsWindow(h) and w.IsWindowVisible(h)),
                "dialogs": [self.s.dialog_info(x) for x in self.s.dialogs()]}

    def t_set_dialog_field(self, field, value, dialog=None) -> dict:
        h = self._live_dialog(dialog)
        f = self.s.dialog_field(h, field)
        name = f.label or "칸 %d" % f.no
        if f.password:
            raise DriverError("'%s'은 비밀번호 칸이라 다루지 않습니다. 사용자가 직접 입력해야 합니다." % name,
                              "unsupported")
        if f.kind == "grid":
            raise DriverError("표에는 값을 넣을 수 없습니다.", "unsupported")
        if not w.IsWindowEnabled(f.hwnd):
            raise DriverError("'%s' 칸이 비활성입니다." % name, "disabled")
        ctx = inputs.Ctx(form=h, frame=h, fg=self.s.fg)
        if f.kind in ("check", "radio", "afxcheck"):
            on = value if isinstance(value, bool) else str(value).strip().lower() in (
                "1", "true", "y", "yes", "on", "켜기", "예", "체크", "선택", "v")
            if f.kind == "radio" and not on:
                raise DriverError("선택 단추는 끌 수 없습니다. 같은 묶음의 다른 단추를 고르세요.", "invalid_value")
            if f.kind == "afxcheck":
                kind, methods, value = "check", inputs.DEFAULT["check"], on
            else:
                kind, value = "button_check", on
                methods = ["bm_click"]
        elif f.kind == "combo":
            kind, methods = "combo", inputs.DEFAULT["combo"]
            value = w.combo_items(f.hwnd)[inputs.combo_find(f.hwnd, str(value))]
        elif f.kind == "date":
            kind, methods = "date", inputs.DEFAULT["date"]
            value = inputs.parse_date(value)
        else:
            kind, methods = "text", inputs.DEFAULT["text"]
            value = "" if value is None else str(value)
        if kind == "button_check":
            def setter(hh, on, c):
                if (w.send(hh, w.BM_GETCHECK) == 1) != on:
                    w.post(hh, w.BM_CLICK)
                    time.sleep(c.settle)
            m, notes, need_fg = self._try_setters([("bm_click", setter)], f.hwnd, value, ctx,
                                                  lambda: f.read(ctx) == value, lambda: f.read(ctx))
        else:
            want = value.isoformat() if kind == "date" else value
            m, notes, need_fg = self._try(methods, kind, f.hwnd, value, ctx,
                                          lambda: same_value("check" if kind == "check" else kind, want, f.read(ctx)),
                                          lambda: f.read(ctx))
        if m is None:
            return self._fail(name, "입력", notes, need_fg, f.read(ctx))
        res = {"dialog": w.caption(h), "field": f.no, "value": f.read(ctx), "verified": True, "method": m}
        if f.label:
            res["label"] = f.label
        return res

    @staticmethod
    def _try_setters(setters, h, value, ctx, verify, describe):
        notes = []
        for m, fn in setters:
            fn(h, value, ctx)
            if w.wait(verify, 1.0):
                return m, notes, False
            notes.append("%s 방식 검증 실패(읽은 값 %r)" % (m, describe()))
        return None, notes, False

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
        rows, need_fg = None, False
        for m in ([method] if method else ["ctrl_c_attach", "ctrl_c_sendinput"]):
            try:
                rows = inputs.read_grid(h, ctx, m)
            except inputs.ForegroundNeeded:
                need_fg = True
                continue
            if rows is not None:
                break
        if rows is None:
            if need_fg:
                raise inputs.ForegroundNeeded("메시지 방식 표 복사가 통하지 않아 실제 키 입력(Ctrl+C)이 필요합니다. "
                                              "사용자가 '화면 사용'을 허용해야 합니다.")
            raise DriverError("표를 읽지 못했습니다(복사 차단). screenshot으로 확인하세요.", "unsupported")
        return {"grid": f.name, "columns": f.columns or [], "rows": rows[:max_rows], "total": len(rows), "method": m}

    def t_screenshot(self, target: str = "form", margin: int = 8, max_side: int = 800, dialog=None) -> dict:
        self.s.ensure()
        if target == "dialog" or dialog is not None:  # 대화상자는 그 창만 캡처(가려져 있어도 됨)
            h = self.s.pick_dialog(dialog)
            cw2, ch2, part = w.capture(h)
            png = w.png_bytes(cw2, ch2, part, max_side)
            return {"png_base64": base64.b64encode(png).decode("ascii"), "w": cw2, "h": ch2, "bytes": len(png),
                    "dialog": w.caption(h)}
        fw, fh, img = w.capture(self.s.frame)
        fx, fy, _, _ = w.rect(self.s.frame)
        if target in ("form", "", None):
            h = self.s.check_bound() or self.s.frame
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
