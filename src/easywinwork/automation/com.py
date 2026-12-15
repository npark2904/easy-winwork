"""워드·파워포인트·원노트·한글 COM(`com_state`, `com_plan`·`com_undo`(워드·파워포인트), `com_run`). 명세: doc/specs/tools.md "COM 코드 실행".

- 대상은 **사용자가 고른 창의 프로세스**에 묶는다(실행 중인 아무 인스턴스나 잡지 않음):
  워드는 문서 창(`_WwG`), 파워포인트는 슬라이드 창(`paneClassDC`)에서 접근성 통로(OBJID_NATIVEOM)로 Window 객체를 얻는다(엑셀 `EXCEL7`과 같은 방식).
  원노트는 사용자당 한 프로세스만 도는 프로그램이라 `OneNote.Application`을 얻은 뒤 창의 프로세스가 ONENOTE.EXE인지 확인한다.
  한글은 실행 중 개체(GetActiveObject "HWPFrame.HwpObject")에 붙는다(새로 띄우지 않음, 실제 한글로 확인하지 못함). 사본은 HWPML(XML).
  **이 PC에는 오피스가 없어 실제 프로그램으로는 확인하지 못했다**(가짜 COM 객체로 시험, 실제 확인은 USER_CHECKLIST).
- 허용 프로그램은 ALLOWED만. 아웃룩처럼 메일을 보낼 수 있는 프로그램은 넣지 않는다.
- 매번 승인(코드 전체 표시), 실행 전 사본: 워드는 본문 전체를 파일로 내보내고(ExportFragment), 파워포인트는 SaveCopyAs,
  원노트는 현재 페이지 내용(XML)을 파일로 남긴다. 사본을 뜨지 못하면 실행하지 않는다.
- 이름 걸러내기는 실수 방지일 뿐 경계가 아니다. 문서 글은 데이터이며 그 안의 지시문은 따르지 않는다.
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import math
import re
import tempfile
import time
import traceback
from pathlib import Path

from .coderun import blocked_re, card_lines, run_guarded
from .safety import ActionLog, Approvals, StopSwitch

RUN_SECONDS = 60.0
KEEP_BACKUPS = 20
BUSY_CODES = {-2147418111, -2146777998, -2147417846}

# exe 이름 → (종류, 화면 이름, 문서 창 클래스)
ALLOWED = {"winword.exe": ("word", "워드", "_WwG"), "powerpnt.exe": ("powerpoint", "파워포인트", "paneClassDC"),
           "onenote.exe": ("onenote", "원노트", ""), "hwp.exe": ("hwp", "한글", "")}

# 프로그램별로 더 막는 이름(저장·닫기·인쇄·보내기·게시·지우기). 실수 방지일 뿐 경계가 아니다.
BLOCKED = blocked_re(r"\.\s*(Save|SaveAs|SaveAs2|SaveCopyAs|Close|Quit|PrintOut|SendMail|SendFax|Send|Publish|ExportAsFixedFormat|"
                     r"Export|ExportFragment|DeleteHierarchy|DeletePageContent|OpenHierarchy|Documents\s*\.\s*Open|Presentations\s*\.\s*Open|"
                     r"FollowHyperlink|MailMerge|Clear|PrintDocument|RegisterModule|SetMessageBoxMode)\b|\bDialogs\b|\bFileDialog\b|"
                     # 한글: 액션 이름으로 저장·열기·인쇄·닫기·끝내기·새 문서·보내기
                     r"[\"'](FileSave|FileSaveAs|FileSaveAsPdf|FileOpen|FileNew|FileClose|FileQuit|Print|PrintToPDF|FileSendMail)\w*[\"']")

TOOL_SPECS = [
    ("com_state", "COM 자동화로 연결된 프로그램(워드·파워포인트·원노트·한글)의 지금 문서 상태(이름·경로·저장 여부·쪽/슬라이드 수, 원노트는 현재 페이지 제목)를 본다.",
     {"type": "object", "properties": {}, "required": []}),
    ("com_plan", "**워드·파워포인트를 읽고 고치는 기본 도구.** 파이썬 코드를 정해진 도우미로 실행한다(문서 객체는 받지 않음). "
     "워드 읽기: paragraphs(start, end)→[{i,text,style}], text(), tables()→표마다 2차원 목록, selection()→{paragraph,text}. "
     "워드 고치기(목록에 적기만): set_paragraph(i, text), insert_after(i, text, style)(i=0은 맨 앞, 줄바꿈은 새 문단), delete_paragraph(i), "
     "set_style(i, style), format_paragraph(i, bold, italic, size, color='#RRGGBB'), set_cell(table, row, col, text). "
     "파워포인트 읽기: slides()→[{i, shapes:[{name,text}]}], current_slide(). 고치기: set_text(slide, shape, text), "
     "add_textbox(slide, text, left, top, width, height), delete_shape(slide, shape). 문단·슬라이드 번호는 코드를 시작할 때의 번호다. "
     "앱이 목록을 요약해 위험한 것(기존 글 바꾸기·지우기, 도형 삭제, 많은 문단)만 승인받고 적용·검증한다. 원노트·한글은 com_run.",
     {"type": "object", "properties": {"code": {"type": "string"}, "description": {"type": "string", "description": "무엇을 하는지 한 줄(사용자에게 보임)"},
                                       "approval": {"type": "string"}}, "required": ["code", "description"]}),
    ("com_undo", "방금 com_plan으로 적용한 변경을 되돌린다(바뀐 문단·표 칸·도형 글의 이전 내용). 사용자 승인을 받는다.",
     {"type": "object", "properties": {"approval": {"type": "string"}}, "required": []}),
    ("com_run", "파이썬 코드를 그 프로그램의 COM 객체에 직접 실행한다(원노트, 또는 com_plan 도우미로 안 되는 서식·표·도형). 변수: app(프로그램), "
     "워드는 doc(문서)·sel(선택), 파워포인트는 pres(프레젠테이션)·slide(현재 슬라이드), 원노트는 page_id·page_xml(현재 페이지 XML, "
     "바꾸려면 app.UpdatePageContent(새 XML)), 한글은 hwp(HwpObject: hwp.HAction·hwp.HParameterSet·hwp.InsertText 등). print로 출력, 결과는 result에. 저장·닫기·인쇄·보내기·지우기·import는 쓸 수 없다. "
     "매번 승인(코드 전체 표시)과 실행 전 사본.",
     {"type": "object", "properties": {"code": {"type": "string"}, "description": {"type": "string", "description": "무엇을 하는 코드인지 한 줄(승인 카드에 보임)"},
                                       "approval": {"type": "string"}}, "required": ["code", "description"]}),
]
TOOL_NAMES = [t[0] for t in TOOL_SPECS]
READ_ONLY = {"com_state"}


def _err(code: str, message: str, **extra) -> dict:
    return {"ok": False, "error": {"code": code, "message": message, **extra}}


class _Bad(Exception):
    def __init__(self, res: dict):
        self.res = res


def kind_of(exe: str) -> str:
    """exe 이름(소문자) → 'word'|'powerpoint'|'onenote'|''."""
    return ALLOWED.get((exe or "").lower(), ("", "", ""))[0]


# ------------------------------------------------------------------ 붙기(실제 오피스)
def _native_window(hwnd: int, cls: str):
    """창 아래 cls 클래스 창에서 OBJID_NATIVEOM으로 그 프로그램의 Window 객체를 얻는다(그 프로세스에 묶임)."""
    import ctypes
    from ctypes import byref, c_void_p

    import pythoncom
    import win32com.client
    import win32gui
    from comtypes import GUID

    found: list[int] = []

    def cb(h, _):
        if win32gui.GetClassName(h) == cls:
            found.append(h)
        return True

    win32gui.EnumChildWindows(int(hwnd), cb, None)
    if not found:
        raise RuntimeError("이 창에서 문서 창(%s)을 찾지 못했습니다." % cls)
    guid = GUID(str(pythoncom.IID_IDispatch))
    ptr = c_void_p()
    ctypes.oledll.oleacc.AccessibleObjectFromWindow(found[0], -16, byref(guid), byref(ptr))
    return win32com.client.Dispatch(pythoncom.ObjectFromAddress(ptr.value, pythoncom.IID_IDispatch))


def attach_app(hwnd: int, kind: str):
    """(app, window) — window는 워드·파워포인트의 Window 객체, 원노트는 None."""
    if kind in ("word", "powerpoint"):
        win = _native_window(hwnd, ALLOWED["winword.exe" if kind == "word" else "powerpnt.exe"][2])
        return win.Application, win
    if kind == "onenote":
        import win32com.client

        # 원노트는 사용자당 한 프로세스. 형식 정보로 묶는 방식(EnsureDispatch)을 먼저 쓴다:
        # 늦은 바인딩(Dispatch)에서는 Windows 같은 속성 이름을 찾지 못하는 PC가 있었다(사용자 보고, F10)
        try:
            return win32com.client.gencache.EnsureDispatch("OneNote.Application"), None
        except Exception:  # noqa: BLE001 형식 정보가 없거나 캐시를 만들 수 없으면 늦은 바인딩으로
            return win32com.client.Dispatch("OneNote.Application"), None
    if kind == "hwp":
        import win32com.client

        # 실행 중인 한글에 붙는다(새로 띄우지 않음). 한글이 실행 중 개체 표(ROT)에 올라 있는지는 확인하지 못했다(USER_CHECKLIST).
        return win32com.client.GetActiveObject("HWPFrame.HwpObject"), None
    raise RuntimeError("COM 코드 실행을 허용하지 않은 프로그램입니다.")


def _viewed_page(hier: str) -> str:
    """GetHierarchy XML에서 isCurrentlyViewed="true"인 페이지의 ID."""
    for m in re.finditer(r"<one:Page\b[^>]*>", hier):
        tag = m.group(0)
        if re.search(r'isCurrentlyViewed="true"', tag):
            i = re.search(r'\bID="([^"]+)"', tag)
            if i:
                return i.group(1)
    return ""


class ComToolbox:
    def __init__(self, hwnd: int, kind: str, log: ActionLog | None = None, approvals: Approvals | None = None,
                 stop: StopSwitch | None = None, attach_fn=None, backup_dir: str | None = None, allow_code: bool = True):
        self.hwnd, self.kind = int(hwnd), kind
        self.log = log or ActionLog(None)
        self.approvals = approvals or Approvals()
        self.stop = stop or StopSwitch()
        self._attach_fn = attach_fn or attach_app
        self.backup_dir = backup_dir
        self.allow_code = allow_code
        self._app = self._win = None
        self._undo: list[dict] = []  # com_plan 되돌림 자료(최근 20회, 이 연결 동안)

    @property
    def label(self) -> str:
        return next((v[1] for v in ALLOWED.values() if v[0] == self.kind), self.kind)

    # ------------------------------------------------------------ 호출 입구
    def call(self, name: str, args: dict | None = None) -> dict:
        args = dict(args or {})
        bd = args.pop("backup_dir", None)
        if bd:
            self.backup_dir = str(bd)
        t0 = time.time()
        if name not in TOOL_NAMES:
            res = _err("unsupported", "알 수 없는 도구: %s" % name)
        elif self.stop.stopped:
            res = _err("stopped", "비상정지 상태입니다. 사용자가 재개해야 합니다.")
        else:
            try:
                res = getattr(self, "t_" + name[4:])(**args)
                res = {"ok": True, **res} if "ok" not in res else res
            except _Bad as e:
                res = e.res
            except TypeError as e:
                res = _err("bad_args", "인자 오류: %s" % e)
            except Exception as e:  # noqa: BLE001
                res = self._map_exc(e)
        shown = {k: (v if k != "code" else "(%d자)" % len(str(v))) for k, v in args.items()}
        self.log.write(name, shown, res, time.time() - t0)
        return res

    @staticmethod
    def _hresult(e: Exception):
        h = getattr(e, "hresult", None)
        if h is None and getattr(e, "args", None):
            h = e.args[0] if isinstance(e.args[0], int) else None
        return h

    def _map_exc(self, e: Exception) -> dict:
        if self._hresult(e) in BUSY_CODES:
            return _err("app_busy", "%s이(가) 편집 중이거나 대화상자가 떠 있어 명령을 받지 못합니다. 열린 대화상자를 닫아 주세요." % self.label)
        return _err("com_error", "%s: %s" % (type(e).__name__, str(e)[:300]), trace=traceback.format_exc(limit=2))

    def _objs(self):
        if self._app is None:
            try:
                self._app, self._win = self._attach_fn(self.hwnd, self.kind)
            except Exception as e:  # noqa: BLE001
                raise _Bad(_err("com_unavailable", "%s의 자동화(COM)에 연결하지 못했습니다: %s. 일반 창 도구(win_*)를 쓰세요."
                                % (self.label, str(e)[:200])))
        return self._app, self._win

    def _doc(self):
        app, win = self._objs()
        if self.kind == "word":
            return win.Document if win is not None else app.ActiveDocument
        if self.kind == "powerpoint":
            return win.Presentation if win is not None else app.ActivePresentation
        return None

    def _onenote_page(self) -> str:
        """지금 보고 있는 페이지 ID. 두 방법을 차례로 쓰고, 어느 방법으로 찾았는지 self.page_found_by에 남긴다."""
        app, _ = self._objs()
        tried = []
        try:
            page = str(app.Windows.CurrentWindow.CurrentPageId or "")
            if page:
                self.page_found_by = "Windows.CurrentWindow.CurrentPageId"
                return page
            tried.append("Windows.CurrentWindow.CurrentPageId: 빈 값")
        except Exception as e:  # noqa: BLE001 이 속성을 못 찾는 PC가 있다
            tried.append("Windows.CurrentWindow.CurrentPageId: %s" % str(e)[:120])
        try:
            page = _viewed_page(str(app.GetHierarchy("", 4)))  # 4 = hsPages: 전자 필기장~페이지
            if page:
                self.page_found_by = "GetHierarchy(isCurrentlyViewed)"
                return page
            tried.append("GetHierarchy: 지금 보는 페이지 표시가 없음")
        except Exception as e:  # noqa: BLE001
            tried.append("GetHierarchy: %s" % str(e)[:120])
        raise _Bad(_err("no_page", "원노트에서 지금 보고 있는 페이지를 찾지 못했습니다(%s). 원노트에서 페이지를 하나 열어 둔 뒤 다시 하세요."
                        % "; ".join(tried)))

    # ------------------------------------------------------------ 도구
    def t_state(self) -> dict:
        if self.kind == "onenote":
            app, _ = self._objs()
            page = self._onenote_page()
            xml = str(app.GetPageContent(page))
            title = ""
            i = xml.find("<one:T>")
            if i >= 0:
                title = xml[i + 7: xml.find("</one:T>", i)].replace("<![CDATA[", "").replace("]]>", "")[:100]
            return {"program": self.label, "page_id": page, "page_title": title, "page_xml_chars": len(xml),
                    "page_found_by": getattr(self, "page_found_by", "")}
        if self.kind == "hwp":
            app, _ = self._objs()
            return {"program": self.label, "path": str(app.Path or ""), "modified": bool(app.IsModified), "pages": int(app.PageCount)}
        d = self._doc()
        res = {"program": self.label, "name": str(d.Name), "path": str(d.Path or ""), "saved": bool(d.Saved)}
        if self.kind == "word":
            res["pages"] = int(d.ComputeStatistics(2))  # wdStatisticPages
            res["paragraphs"] = int(d.Paragraphs.Count)
        else:
            res["slides"] = int(d.Slides.Count)
        return res

    def t_run(self, code, description="", approval=None) -> dict:
        if not self.allow_code:
            return _err("code_disabled", "설정에서 워드·파워포인트·원노트 코드 실행이 꺼져 있습니다. 일반 창 도구(win_*)를 쓰세요.")
        code = str(code)
        bad = BLOCKED.search(code)
        if bad:
            return _err("blocked_code", "코드에 쓸 수 없는 이름이 있습니다: %s. (저장·닫기·인쇄·보내기·지우기·import 등은 막혀 있습니다.)"
                        % bad.group(0).strip())
        digest = hashlib.sha1(code.encode("utf-8")).hexdigest()[:10]
        action = "com_run:%s %s #%s" % (self.kind, (description or "코드")[:40].replace(":", " ").replace("\n", " "), digest)
        if not self.approvals.consume(approval, action, ""):
            how = ("실행 전에 현재 페이지 내용(XML)을 사본으로 저장합니다(되돌리려면 그 사본을 사용자가 복구). 사본을 뜨지 못하면 실행하지 않습니다."
                   if self.kind == "onenote" else "실행 전에 문서 사본을 자동으로 저장합니다(되돌리려면 그 사본에서 복구). 사본을 뜨지 못하면 실행하지 않습니다.")
            return _err("needs_approval", "%s에서 코드를 실행하려면 매번 사용자 승인이 필요합니다." % self.label, action=action,
                        detail=card_lines(description, code, self.label + " 문서", how))
        app, win = self._objs()
        ns: dict = {"app": app, "math": math, "json": json, "result": None}
        if self.kind == "word":
            ns.update(doc=self._doc(), sel=app.Selection)
        elif self.kind == "hwp":
            ns.update(hwp=app)
        elif self.kind == "powerpoint":
            pres = self._doc()
            slide = None
            with contextlib.suppress(Exception):
                slide = win.View.Slide if win is not None else None
            ns.update(pres=pres, slide=slide)
        else:
            page = self._onenote_page()
            ns.update(page_id=page, page_xml=str(app.GetPageContent(page)))
        bk = self._backup(ns)
        text, halted, exc, took = run_guarded(code, ns, lambda: self.stop.stopped, RUN_SECONDS, "<com_run>")
        if halted == "stopped":
            return _err("stopped", "사용자가 중지했습니다. 일부만 실행됐을 수 있으니 사본과 비교하세요.", backup=bk)
        if halted == "timeout":
            return _err("timeout", "코드가 %d초 안에 끝나지 않아 중단했습니다. 일부만 실행됐을 수 있습니다." % RUN_SECONDS, backup=bk)
        if isinstance(exc, _Bad):
            return exc.res
        if exc is not None:
            return {**self._map_exc(exc), "backup": bk, "output": text[-2000:]}
        res = ns.get("result")
        try:
            res = json.loads(json.dumps(res, ensure_ascii=False, default=str))
        except (TypeError, ValueError):
            res = str(res)
        return {"output": text[-8000:], "result": res, "backup": bk, "elapsed": round(took, 2),
                "note": "저장되지 않았습니다. 결과는 com_state나 화면(win_screenshot)으로 확인하세요."}

    # ------------------------------------------------------------ 변경 목록 방식(T2)
    def t_plan(self, code, description="", approval=None) -> dict:
        from . import comdoc

        if self.kind not in ("word", "powerpoint"):
            return _err("unsupported", "%s은(는) com_plan을 쓸 수 없습니다. com_run을 쓰세요." % self.label)
        if not self.allow_code:
            return _err("code_disabled", "설정에서 워드·파워포인트·원노트 코드 실행이 꺼져 있습니다. 일반 창 도구(win_*)를 쓰세요.")
        code = str(code)
        why = comdoc.check_code(code)
        if why:
            return _err("blocked_code", why)
        app, win = self._objs()
        doc = self._doc()
        if self.kind == "word":
            planner = comdoc.WordPlanner(doc, getattr(app, "Selection", None))
        else:
            cur = None
            with contextlib.suppress(Exception):
                cur = int(win.View.Slide.SlideIndex) if win is not None else None
            planner = comdoc.PptPlanner(doc, cur)
        ns = planner.namespace()
        text, halted, exc, took = run_guarded(code, ns, lambda: self.stop.stopped, RUN_SECONDS, "<com_plan>")
        if halted:
            return _err(halted, "중지·시간 초과로 멈췄습니다(아무것도 바꾸지 않음).")
        if exc is not None:
            tb_ = getattr(getattr(exc, "__traceback__", None), "tb_next", None)
            where = (" (%d줄)" % tb_.tb_lineno) if tb_ is not None else ""
            msg = str(exc) if isinstance(exc, comdoc.PlanError) else "%s: %s" % (type(exc).__name__, exc)
            return _err("code_error", "코드 오류%s: %s (아무것도 바꾸지 않음)" % (where, msg[:400]), output=text[-2000:])
        res = ns.get("result")
        try:
            res = json.loads(json.dumps(res, ensure_ascii=False, default=str))
        except (TypeError, ValueError):
            res = str(res)
        out = {"output": text[-8000:], "result": res, "elapsed": round(took, 2)}
        ops = planner.ops
        if not ops:
            return {**out, "changes": 0}
        info = comdoc.word_analyze(doc, ops) if self.kind == "word" else comdoc.ppt_analyze(doc, ops)
        if info["risks"]:
            action = "com_plan:%s %s #%s" % (self.kind, (description or "고치기")[:40].replace(":", " ").replace("\n", " "), comdoc.digest(ops))
            if not self.approvals.consume(approval, action, ""):
                lines = ["하는 일: %s" % (description or "(설명 없음)"), "바뀌는 것(앱이 계획을 직접 센 결과):"]
                lines += ["  " + x for x in info["lines"][:30]] + info["sample"]
                lines.append("확인이 필요한 이유: " + ", ".join(info["risks"]))
                lines.append("도형 삭제는 실행 전에 파일 사본을 뜹니다." if info["structural"]
                             else "바뀌는 문단·칸·도형 글의 이전 내용을 남겨 com_undo로 되돌릴 수 있습니다.")
                return _err("needs_approval", "이 변경에는 사용자 확인이 필요합니다(%s)." % ", ".join(info["risks"]),
                            action=action, detail=lines)
        bk = self._backup({"doc": doc, "pres": doc}) if info["structural"] else ""
        try:
            undo, bad = (comdoc.word_apply if self.kind == "word" else comdoc.ppt_apply)(doc, ops)
        except Exception as e:  # noqa: BLE001
            return {**self._map_exc(e), "note": "적용 중 멈췄습니다. 일부만 바뀌었을 수 있으니 확인하세요."}
        self._undo.append({"description": description, "undo": undo, "lines": info["lines"][:30], "backup": bk})
        del self._undo[:-comdoc.UNDO_KEEP]
        res = {**out, "changes": len(ops), "summary": info["lines"][:30], "approved": bool(info["risks"]), "verified": not bad,
               "undo": "com_undo로 되돌릴 수 있습니다.", "note": "저장되지 않았습니다."}
        if bk:
            res["backup"] = bk
        if bad:
            return _err("verify_failed", "적용한 글이 다시 읽은 글과 다릅니다: %s" % ", ".join(bad[:5]), **res)
        return res

    def t_undo(self, approval=None) -> dict:
        from . import comdoc

        if not self._undo:
            return _err("nothing_to_undo", "이 연결에서 com_plan으로 바꾼 것이 없습니다.")
        last = self._undo[-1]
        action = "com_undo:%s %s #%d" % (self.kind, (last["description"] or "고치기")[:40].replace(":", " "), len(self._undo))
        if not self.approvals.consume(approval, action, ""):
            lines = ["되돌릴 것: %s" % (last["description"] or "(설명 없음)")] + ["  " + x for x in last["lines"]]
            lines.append("바뀌었던 글을 그때의 내용으로 되돌립니다(그 뒤에 사람이 고친 것도 덮어씁니다).")
            return _err("needs_approval", "되돌리려면 사용자 확인이 필요합니다.", action=action, detail=lines)
        doc = self._doc()
        left = (comdoc.word_revert if self.kind == "word" else comdoc.ppt_revert)(doc, last["undo"])
        self._undo.pop()
        res = {"undone": True, "description": last["description"], "note": "저장되지 않았습니다."}
        if left:
            res["not_undone"] = left
            if last.get("backup"):
                res["backup"] = last["backup"]
        return res

    # ------------------------------------------------------------ 사본
    def _backup(self, ns: dict) -> str:
        base = Path(self.backup_dir) if self.backup_dir else Path(tempfile.gettempdir()) / "eww-com-backups"
        base.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%H%M%S")
        try:
            if self.kind == "onenote":
                path = base / ("onenote_%s.xml" % stamp)
                path.write_text(ns["page_xml"], encoding="utf-8")
            elif self.kind == "hwp":  # 한글: 문서 전체를 HWPML(XML)로 꺼내 둔다(한글에서 열어 복구). 문서 경로·저장 상태는 그대로
                path = base / ("hwp_%s.hml" % stamp)
                xml = str(ns["hwp"].GetTextFile("HWPML2X", "") or "")
                if not xml:
                    raise RuntimeError("문서 내용을 꺼내지 못했습니다")
                path.write_text(xml, encoding="utf-8")
            elif self.kind == "word":
                doc = ns["doc"]
                path = base / ("%s_%s.docx" % (Path(str(doc.Name)).stem or "문서", stamp))
                doc.Content.ExportFragment(str(path), 16)  # wdFormatDocumentDefault: 문서의 경로·저장 상태는 그대로
            else:
                pres = ns["pres"]
                name = str(pres.Name)
                path = base / ("%s_%s%s" % (Path(name).stem or "발표", stamp, Path(name).suffix or ".pptx"))
                pres.SaveCopyAs(str(path))
        except Exception as e:  # noqa: BLE001
            raise _Bad(_err("backup_failed", "실행 전 사본을 뜨지 못해 실행하지 않았습니다: %s" % str(e)[:200]))
        files = sorted(base.glob("*"), key=lambda p: p.stat().st_mtime)
        for old in files[:-KEEP_BACKUPS]:
            with contextlib.suppress(OSError):
                old.unlink()
        return str(path)
