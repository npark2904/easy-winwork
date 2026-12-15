"""R9: 워드·파워포인트·원노트 COM 코드 실행(com_state·com_run). 이 PC에는 오피스가 없어 가짜 COM 객체로 시험한다(실제 확인은 USER_CHECKLIST).
모든 문서 내용은 가상이다."""
from __future__ import annotations

import json
from pathlib import Path

from easywinwork.automation.com import ALLOWED, ComToolbox, kind_of
from easywinwork.automation.safety import StopSwitch


# ------------------------------------------------------------------ 가짜 워드
class Paragraphs:
    def __init__(self, doc):
        self.doc = doc

    @property
    def Count(self):
        return len(self.doc.text.split("\n"))


class Content:
    def __init__(self, doc):
        self.doc = doc

    @property
    def Text(self):
        return self.doc.text

    def InsertAfter(self, t):
        self.doc.text += t
        self.doc.Saved = False

    def ExportFragment(self, path, fmt):
        Path(path).write_text("사본:" + self.doc.text, encoding="utf-8")


class WordDoc:
    def __init__(self):
        self.Name, self.Path, self.Saved, self.text = "주간보고.docx", "C:\\가상", True, "첫 문단"
        self.Content = Content(self)
        self.Paragraphs = Paragraphs(self)
        self.saved_calls = 0

    def ComputeStatistics(self, what):
        return 1

    def Save(self):
        self.saved_calls += 1


class WordApp:
    def __init__(self, doc):
        self.Selection = object()
        self.ActiveDocument = doc


class WordWin:
    def __init__(self, doc, app):
        self.Document, self.Application = doc, app


# ------------------------------------------------------------------ 가짜 파워포인트
class Slides:
    def __init__(self):
        self.items = ["표지"]

    @property
    def Count(self):
        return len(self.items)

    def AddSlide(self, i, layout):
        self.items.insert(i - 1, "새 슬라이드")


class Pres:
    def __init__(self):
        self.Name, self.Path, self.Saved = "발표.pptx", "C:\\가상", True
        self.Slides = Slides()
        self.copies = []

    def SaveCopyAs(self, path):
        self.copies.append(path)
        Path(path).write_text("ppt-copy", encoding="utf-8")


class View:
    Slide = "현재 슬라이드"


class PptWin:
    def __init__(self, pres):
        self.Presentation, self.Application, self.View = pres, object(), View()


# ------------------------------------------------------------------ 가짜 원노트
class OneWin:
    CurrentPageId = "{page-1}"


class OneWins:
    CurrentWindow = OneWin()


class OneNote:
    def __init__(self):
        self.Windows = OneWins()
        self.xml = '<one:Page><one:Title><one:OE><one:T><![CDATA[회의 메모]]></one:T></one:OE></one:Title></one:Page>'
        self.updates = []

    def GetPageContent(self, pid):
        assert pid == "{page-1}"
        return self.xml

    def UpdatePageContent(self, xml):
        self.updates.append(xml)
        self.xml = xml


def box(kind, tmp_path, **kw):
    if kind == "word":
        doc = WordDoc()
        app = WordApp(doc)
        objs = (app, WordWin(doc, app))
        handle = doc
    elif kind == "powerpoint":
        pres = Pres()
        objs = (object(), PptWin(pres))
        handle = pres
    else:
        app = OneNote()
        objs = (app, None)
        handle = app
    t = ComToolbox(1, kind, attach_fn=lambda h, k: objs, backup_dir=str(tmp_path / "bk"), **kw)
    return t, handle


def approve(t, args):
    r = t.call("com_run", args)
    assert r["ok"] is False and r["error"]["code"] == "needs_approval", r
    tok = t.approvals.issue(r["error"]["action"], "")
    return r, t.call("com_run", {**args, "approval": tok})


def test_allowed_programs_exclude_mail():
    assert kind_of("WINWORD.EXE") == "word" and kind_of("powerpnt.exe") == "powerpoint" and kind_of("onenote.exe") == "onenote"
    assert kind_of("outlook.exe") == "" and kind_of("excel.exe") == "" and "outlook.exe" not in ALLOWED


def test_word_state_and_run_with_card_and_backup(tmp_path):
    t, doc = box("word", tmp_path)
    st = t.call("com_state", {})
    assert st["ok"] and st["name"] == "주간보고.docx" and st["paragraphs"] == 1
    code = 'doc.Content.InsertAfter("\\n둘째 문단\\n셋째 문단")\nresult = doc.Paragraphs.Count'
    card, r = approve(t, {"code": code, "description": "문단 두 개 더하기"})
    detail = "\n".join(card["error"]["detail"])
    assert "doc.Content.InsertAfter" in detail and "사본" in detail and "문단 두 개 더하기" in detail
    assert r["ok"] and r["result"] == 3 and doc.text == "첫 문단\n둘째 문단\n셋째 문단"
    bk = Path(r["backup"])
    assert bk.read_text(encoding="utf-8") == "사본:첫 문단"  # 실행 전 상태
    assert doc.saved_calls == 0 and "저장되지 않았습니다" in r["note"]


def test_approval_is_bound_to_the_exact_code(tmp_path):
    t, doc = box("word", tmp_path)
    r = t.call("com_run", {"code": "result = 1", "description": "x"})
    tok = t.approvals.issue(r["error"]["action"], "")
    other = t.call("com_run", {"code": "result = 2", "description": "x", "approval": tok})
    assert other["error"]["code"] == "needs_approval"


def test_blocked_names_save_close_send_import(tmp_path):
    t, _ = box("word", tmp_path)
    for code in ("doc.Save()", "doc.SaveAs2('x')", "app.Quit()", "doc.PrintOut()", "doc.SendMail()", "import os",
                 "open('x')", "try:\n  pass\nexcept:\n  pass", "app.Run('macro')", "doc.Content.ExportFragment('x', 16)"):
        r = t.call("com_run", {"code": code, "description": "x"})
        assert r["error"]["code"] == "blocked_code", code


def test_powerpoint_backup_with_savecopyas(tmp_path):
    t, pres = box("powerpoint", tmp_path)
    assert t.call("com_state", {})["slides"] == 1
    _, r = approve(t, {"code": "pres.Slides.AddSlide(2, None)\nresult = [pres.Slides.Count, slide]", "description": "슬라이드 추가"})
    assert r["ok"] and r["result"] == [2, "현재 슬라이드"] and len(pres.copies) == 1


def test_onenote_page_xml_backup_and_update(tmp_path):
    t, app = box("onenote", tmp_path)
    st = t.call("com_state", {})
    assert st["page_title"] == "회의 메모" and st["page_id"] == "{page-1}"
    code = 'app.UpdatePageContent(page_xml.replace("회의 메모", "회의 메모(수정)"))\nresult = "ok"'
    card, r = approve(t, {"code": code, "description": "제목 고치기"})
    assert "페이지 내용(XML)" in "\n".join(card["error"]["detail"])
    assert r["ok"] and "회의 메모(수정)" in app.xml
    assert "회의 메모]]" in Path(r["backup"]).read_text(encoding="utf-8")  # 바꾸기 전 XML
    r = t.call("com_run", {"code": "app.DeleteHierarchy('{page-1}')", "description": "x"})
    assert r["error"]["code"] == "blocked_code"


def test_backup_failure_means_no_run(tmp_path):
    t, doc = box("word", tmp_path)

    def broken(path, fmt):
        raise OSError("디스크 가득")

    doc.Content.ExportFragment = broken
    _, r = approve(t, {"code": 'doc.Content.InsertAfter("x")', "description": "x"})
    assert r["error"]["code"] == "backup_failed" and doc.text == "첫 문단"


def test_code_disabled_setting_and_stop(tmp_path):
    t, _ = box("word", tmp_path, allow_code=False)
    assert t.call("com_run", {"code": "result=1", "description": "x"})["error"]["code"] == "code_disabled"
    stop = StopSwitch()
    t, doc = box("word", tmp_path, stop=stop)
    code = "n = 0\nwhile True:\n    n += 1\n    if n == 50000:\n        stopper()\n"
    r = t.call("com_run", {"code": code, "description": "x"})
    tok = t.approvals.issue(r["error"]["action"], "")
    t._objs()
    orig = t._backup

    def bk(ns):
        ns["stopper"] = stop.stop  # 실행 도중 비상정지(Esc·단축키와 같음)
        return orig(ns)

    t._backup = bk
    r = t.call("com_run", {"code": code, "description": "x", "approval": tok})
    assert r["error"]["code"] == "stopped", r


def test_unavailable_com_falls_back_to_window_tools(tmp_path):
    def fail(h, k):
        raise RuntimeError("문서 창 없음")

    t = ComToolbox(1, "word", attach_fn=fail)
    r = t.call("com_state", {})
    assert r["error"]["code"] == "com_unavailable" and "win_" in r["error"]["message"]


def test_executor_offers_com_tools_only_to_com_windows():
    from test_escalate import IO
    from easywinwork.agent.session import AgentSession
    from easywinwork.agent.toolexec import Target, ToolExecutor

    class W:
        def request(self, m, **p):
            return {"token": "t"}

        def call_tool(self, name, **a):
            return {"ok": True, "args": sorted(a)}

    ex = ToolExecutor([], IO(), catalogs=AgentSession.catalogs())
    ex.add_target(Target("보고서", W(), "d", generic=True, com="word"))
    ex.add_target(Target("메모장", W(), "d", generic=True))
    assert "com" in ex.families()
    out = ex.run("com_state", {"program": "메모장"})
    assert out.is_error
    ex.backup_dir = "C:\\가상\\backups"
    out = ex.run("com_run", {"program": "보고서", "code": "result=1", "description": "x", "backup_dir": "D:\\밖"})
    assert not out.is_error and "backup_dir" in json.loads(out.text)["args"]


def test_worker_routes_com_tools_for_office_windows(monkeypatch, tmp_path):
    """워커: 워드 창이면 com_* 도구가 목록에 생기고 그 창의 COM 도구로 간다. 다른 창이면 없다(가짜 창·가짜 COM)."""
    from easywinwork.automation import com as C
    from easywinwork.automation import adapters
    from easywinwork.automation.worker import Worker

    wk = Worker(app="generic", log_dir=None, hotkey=False)
    monkeypatch.setattr(wk.generic, "attach", lambda h: {"frame": h, "generic": True})
    doc = WordDoc()
    app = WordApp(doc)
    monkeypatch.setattr(C, "attach_app", lambda h, k: (app, WordWin(doc, app)))
    monkeypatch.setattr(adapters, "exe_name", lambda h: "winword.exe" if h == 7 else "notepad.exe")
    assert wk.m_attach_generic(7)["com"] == "word"
    names = {t["name"] for t in wk.m_list_tools()}
    assert {"com_state", "com_run"} <= names and "win_type" in names
    assert wk.m_call_tool("com_state", {})["name"] == "주간보고.docx"
    wk.m_set_code_options(com=False)
    assert wk.m_call_tool("com_run", {"code": "result=1", "description": "x"})["error"]["code"] == "code_disabled"
    assert "com" not in wk.m_attach_generic(8)
    assert "com_run" not in {t["name"] for t in wk.m_list_tools()}
    assert wk.m_call_tool("com_state", {})["error"]["code"] == "unsupported"
