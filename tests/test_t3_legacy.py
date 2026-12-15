"""T3·T7: 옛 형식 첨부(.xls·.doc·.ppt·.hwp)를 숨은 별도 인스턴스로 바꾸기. 이 PC에는 오피스·한글이 없어 가짜 COM으로 순서만 본다."""
from __future__ import annotations

import zipfile
from pathlib import Path

import pytest

from easywinwork.agent import attachments as A
from easywinwork.agent import legacy as L
from easywinwork.agent.attach_store import describe


class Rec:
    """부른 순서와 설정을 기록하는 가짜 COM 객체."""

    def __init__(self, log, name):
        object.__setattr__(self, "_log", log)
        object.__setattr__(self, "_name", name)

    def __setattr__(self, k, v):
        self._log.append(("set", self._name, k, v))

    def __getattr__(self, k):
        log, name = self._log, self._name

        def call(*a):
            log.append(("call", name + "." + k, a))
            if k in ("SaveAs", "SaveAs2"):
                Path(a[0]).write_bytes(b"PK new")
                return True
            if k == "Open" and name == "hwp":
                return True
            return Rec(log, k)
        if k in ("Workbooks", "Documents", "Presentations"):
            return Rec(log, k)
        return call


@pytest.mark.parametrize("ext,prog", [(".xls", "Excel.Application"), (".doc", "Word.Application"),
                                      (".ppt", "PowerPoint.Application"), (".hwp", "HWPFrame.HwpObject")])
def test_convert_file_uses_hidden_instance_macros_off_readonly(tmp_path, ext, prog):
    log = []
    src, dst = tmp_path / ("a" + ext), tmp_path / ("a" + L.LEGACY[ext][1])
    src.write_bytes(b"old")
    L.convert_file(str(src), str(dst), dispatch=lambda p: (log.append(("new", p)), Rec(log, "hwp" if "HWP" in p else "app"))[1])
    assert log[0] == ("new", prog) and dst.is_file()
    if ext != ".hwp":
        assert ("set", "app", "AutomationSecurity", 3) in log  # 매크로 강제 끔
        opened = next(e for e in log if e[0] == "call" and e[1].endswith(".Open"))
        assert True in opened[2] or (ext == ".ppt" and opened[2][1] is True)  # 읽기 전용
    assert any(e[0] == "call" and e[1].endswith(".Quit") for e in log)  # 띄운 인스턴스는 닫는다
    assert not any(e[0] == "call" and "RegisterModule" in e[1] for e in log)  # 한글 보안 승인은 우회하지 않음


def test_convert_copies_and_reports_missing_program(tmp_path):
    src = tmp_path / "견적.xls"
    src.write_bytes(b"old")
    seen = []

    def ok(a, b):
        seen.append(a)
        Path(b).write_bytes(b"PK")
        return ""
    out, note = L.convert(str(src), ok)
    assert Path(out).name == "견적.xlsx" and "매크로는 끈" in note and seen[0] != str(src)  # 원본이 아니라 사본을 연다
    att, n2 = A.convert_legacy(A.check(src), ok)
    assert att.name == "견적.xlsx" and not att.legacy and att.kind == "sheet"
    with pytest.raises(A.AttachmentError, match="엑셀이\\(가\\) 없어"):
        A.convert_legacy(A.check(src), lambda a, b: "com_error: (-2147221005, 'Invalid class string')")
    with pytest.raises(A.AttachmentError, match="120초"):
        A.convert_legacy(A.check(src), lambda a, b: "timeout")


def test_hwpx_is_readable_directly(tmp_path):
    p = tmp_path / "보고.hwpx"
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("mimetype", "application/hwp+zip")
        z.writestr("Contents/section0.xml", "<hs:sec><hp:p><hp:run><hp:t>가상 보고</hp:t></hp:run></hp:p></hs:sec>")
    att = A.check(p)
    assert att.kind == "doc" and not att.legacy
    assert "구역 1개" in describe(p, "doc")


# ------------------------------------------------------------------ T7: 열린 한글 창(com_state·com_run)
def test_hwp_window_state_run_backup_and_blocked_actions(tmp_path):
    from easywinwork.automation.com import ComToolbox, kind_of

    class Hwp:
        Path, IsModified, PageCount = "C:\\가상\\보고.hwp", False, 2

        def __init__(self):
            self.text = "가상 보고"

        def GetTextFile(self, fmt, opt):
            return "<HWPML>%s</HWPML>" % self.text

        def InsertText(self, t):
            self.text += t

    hwp = Hwp()
    assert kind_of("hwp.exe") == "hwp"
    tb = ComToolbox(5, "hwp", attach_fn=lambda h, k: (hwp, None), backup_dir=str(tmp_path / "bk"))
    assert tb.call("com_state")["pages"] == 2
    r = tb.call("com_run", {"code": "hwp.InsertText(' 끝')", "description": "글 넣기"})
    r = tb.call("com_run", {"code": "hwp.InsertText(' 끝')", "description": "글 넣기", "approval": tb.approvals.issue(r["error"]["action"], "")})
    assert r["ok"] and hwp.text == "가상 보고 끝" and Path(r["backup"]).read_text(encoding="utf-8") == "<HWPML>가상 보고</HWPML>"
    for code in ("hwp.HAction.Run('FileSave')", 'hwp.Run("FileSaveAs_S")', "hwp.Clear(1)", "hwp.RegisterModule('x', 'y')",
                 "hwp.HAction.Run('Print')"):
        assert tb.call("com_run", {"code": code, "description": "x"})["error"]["code"] == "blocked_code", code
    assert tb.call("com_plan", {"code": "result = 1", "description": "x"})["error"]["code"] == "unsupported"
