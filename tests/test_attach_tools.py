"""첨부 도구(run_python·view_attachment)와 지연 읽기 목록: ToolExecutor 쪽 동작. 가짜 워커로 시험(AI·MockApp 불필요)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
import xlsx_builder  # noqa: E402
from test_agent import FakeIO, FakeWorker, make  # noqa: E402

from easywinwork.agent import attach_store as S  # noqa: E402
from easywinwork.agent import attachments as A  # noqa: E402
from easywinwork.agent.pyrun import PythonRunner  # noqa: E402
from easywinwork.agent.toolexec import Target, ToolExecutor  # noqa: E402


def with_store(tmp_path, n_rows=60):
    ex, io, workers = make()
    store = S.AttachmentStore(tmp_path / "work")
    p = tmp_path / "접수.xlsx"
    xlsx_builder.build(p, n_rows)
    store.add(A.check(p))
    ex.store, ex.runner = store, PythonRunner(store.root)
    return ex, io, store


def test_attach_tools_are_listed_without_program_arg():
    ex, _, _ = make(n=2)  # 대상이 둘이어도 program 인자는 붙지 않는다
    by = {s.name: s for s in ex.specs()}
    for n in ("run_python", "view_attachment"):
        assert n in by and "program" not in by[n].input_schema["properties"]
    assert by["run_python"].input_schema["required"] == ["code"]


def test_attach_tools_in_dynamic_mode_have_no_program_arg():
    from easywinwork.agent.session import AgentSession

    ex = ToolExecutor([], FakeIO(), catalogs=AgentSession.catalogs())
    by = {s.name: s for s in ex.specs()}
    assert "program" not in by["run_python"].input_schema["properties"] and "program" in by["get_state"].input_schema["properties"]


def test_run_python_reads_attachment_and_reports(tmp_path):
    ex, io, store = with_store(tmp_path)
    code = ("import openpyxl\nwb = openpyxl.load_workbook('att1.xlsx', data_only=True)\nws = wb['접수대장']\n"
            "print(ws.max_row, ws['C4'].value is not None)\nopen('out/c.txt','w',encoding='utf-8').write('x')\n")
    out = ex.run("run_python", {"code": code})
    d = json.loads(out.text)
    assert d["ok"] and d["stdout"].split() == ["63", "True"] and d["new_files"] == [{"path": "out/c.txt", "size": 1}]
    assert not out.is_error
    # 실행 기록에는 코드의 앞부분이 남는다
    start = [e for e in io.events if e.kind == "tool_start" and e.data["name"] == "run_python"][0]
    assert "import openpyxl" in start.data["args"]["code"]


def test_run_python_error_is_tool_error(tmp_path):
    ex, _, _ = with_store(tmp_path)
    out = ex.run("run_python", {"code": "raise RuntimeError('x')"})
    d = json.loads(out.text)
    assert out.is_error and not d["ok"] and "RuntimeError" in d["stderr"]


def test_run_python_timeout_message(tmp_path):
    ex, _, _ = with_store(tmp_path)
    out = ex.run("run_python", {"code": "while True: pass", "timeout_s": 1})
    d = json.loads(out.text)
    assert out.is_error and "시간 제한" in d["error"]


def test_run_python_blocked_by_setting_and_without_store(tmp_path):
    ex, _, _ = with_store(tmp_path)
    ex.allow_code = False
    out = ex.run("run_python", {"code": "print(1)"})
    assert out.is_error and json.loads(out.text)["error"]["code"] == "blocked"
    ex2, _, _ = make()
    out = ex2.run("run_python", {"code": "print(1)"})
    assert out.is_error and json.loads(out.text)["error"]["code"] == "no_attachment"


def test_run_python_cannot_touch_windows_or_network(tmp_path):
    ex, _, _ = with_store(tmp_path)
    for mod in ("ctypes", "socket"):
        out = ex.run("run_python", {"code": "import %s" % mod})
        assert out.is_error and "쓸 수 없습니다" in json.loads(out.text)["stderr"]


def test_manifest_is_announced_once_and_again_for_a_new_ai_connection(tmp_path):
    ex, _, store = with_store(tmp_path)
    t1 = ex.augment_request("합계 알려줘")
    assert "첨부1: «접수.xlsx»" in t1 and "내용은 아직 읽지 않았습니다" in t1
    t2 = ex.augment_request("다음 질문")
    assert "첨부1" not in t2  # 이미 알렸다
    ex._announced = 0  # 새 AI 연결(설정 변경 등)은 앞선 첨부를 모른다
    assert "첨부1: «접수.xlsx»" in ex.augment_request("다시")


def test_manifest_never_contains_cell_values(tmp_path):
    ex, _, store = with_store(tmp_path)
    t = ex.augment_request("q")
    for secret in ("HIDDEN-9917", "의뢰업체", "00001", "시험 접수 대장"):
        assert secret not in t


def test_run_python_does_not_consume_plan_preapproval(tmp_path):
    ex, _, _ = with_store(tmp_path)
    ex._pre = {"action": "click:등록"}
    ex.run("run_python", {"code": "print(1)"})
    assert ex._pre is not None  # 읽기 전용 도구처럼 계획 승인을 무효로 만들지 않는다


def test_view_attachment_errors_and_images(tmp_path):
    ex, _, store = with_store(tmp_path)
    out = ex.run("view_attachment", {"att": 1})  # 엑셀: 문서 속 그림 목록(그림이 없으면 없다고, 오류는 아님)
    assert not out.is_error and "그림이 없습니다" in json.loads(out.text)["message"]
    t = store.root.parent / "t.txt"
    t.write_text("x", encoding="utf-8")
    store.add(A.check(t))
    out = ex.run("view_attachment", {"att": 2})
    assert out.is_error and "그림으로 볼 수 없는 형식" in json.loads(out.text)["message"]
    out = ex.run("view_attachment", {"att": "abc"})
    assert out.is_error and json.loads(out.text)["error"]["code"] == "bad_args"


def test_cancel_code_stops_running_python(tmp_path):
    import threading
    import time

    ex, _, _ = with_store(tmp_path)
    threading.Timer(0.8, ex.cancel_code).start()
    t0 = time.time()
    out = ex.run("run_python", {"code": "import time\ntime.sleep(30)", "timeout_s": 60})
    assert out.is_error and "사용자가 중지" in json.loads(out.text)["error"] and time.time() - t0 < 10
