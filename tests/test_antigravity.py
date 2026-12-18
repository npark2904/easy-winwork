"""Antigravity CLI 연결(N6): 가짜 CLI(fake_agy.py)와 진짜 로컬 HTTP MCP 서버로 Runner를 시험한다. 실제 agy·구글 계정은 쓰지 않는다."""
from __future__ import annotations

import asyncio
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from easywinwork.agent.backends import antigravity_cli as A
from easywinwork.agent.backends.mcp_http import McpHttpServer, split_pages
from easywinwork.agent.types import ToolOutput, ToolSpec

FAKE = str(Path(__file__).with_name("fake_agy.py"))
SPEC = ToolSpec("get_thing", "가짜 조회", {"type": "object", "properties": {"zq_code": {"type": "string"}}, "required": ["zq_code"]})


class IO:
    def __init__(self):
        self.events = []

    def event(self, ev):
        self.events.append(ev)

    def of(self, kind):
        return [e.data for e in self.events if e.kind == kind]


class FakeExec:
    """ToolExecutor 대신: Runner가 쓰는 부분만."""

    def __init__(self):
        self.io = IO()
        self.calls, self.begun = [], []
        self.escalate_cb = "이전 Runner가 남긴 것"
        self.result = ToolOutput(json.dumps({"ok": True, "value": "X-1"}))
        self.dynamic, self.targets, self.plan_first = True, {}, False
        self.store, self.kinds = None, set()

    def families(self):
        return set(self.kinds)

    def specs_for(self, families, specs):
        return list(specs)

    def specs(self):
        return [SPEC]

    def describe_targets(self):
        return "(시험)"

    def augment_request(self, text):
        return text

    def begin_request(self, precise=False):
        self.begun.append(precise)

    def run(self, name, args):
        self.calls.append((name, args))
        return self.result


def make(tmp_path, stream=False, ex=None, resume=""):
    ex = ex or FakeExec()
    r = A.AntigravityCliRunner(ex, "m-base", stream=stream, precise_model="m-precise",
                               command=[sys.executable, FAKE], home=tmp_path / "home", resume=resume)
    return ex, r


def run(coro):
    return asyncio.run(asyncio.wait_for(coro, 90))


def texts(ex):
    return [d["text"] for d in ex.io.of("text")]


def test_tool_call_goes_through_executor_with_usage(tmp_path):
    ex, r = make(tmp_path)

    async def go():
        await r.start()
        used = await r.send('CALL get_thing {"zq_code": "AB"}')
        await r.close()
        return used

    used = run(go())
    assert ex.calls == [("get_thing", {"zq_code": "AB"})] and "X-1" in texts(ex)[0]
    assert (used.input_tokens, used.output_tokens, used.cache_read_tokens) == (300, 12, 50)
    u = ex.io.of("usage")[0]
    assert u["num_turns"] == 2 and u["last_context"] == 250 and u["models"] == ["m-base"]  # 도구 단계와 글 응답이 각각 모델 호출 1번
    assert ex.io.of("done") == [{"subtype": "success"}]
    assert ex.escalate_cb is None and ex.begun == [False]  # 대화 도중 모델을 못 바꾸므로 승격 신호는 끈다


def test_home_config_restricts_tools_and_history_is_kept(tmp_path):
    ex, r = make(tmp_path)
    home = tmp_path / "home"

    async def go():
        await r.start()
        cli, cfg = home / ".gemini" / "antigravity-cli", home / ".gemini" / "config"
        settings = json.loads((cli / "settings.json").read_text(encoding="utf-8"))
        assert settings["agentMode"] == "" and "command(*)" in settings["permissions"]["deny"]
        agent = (cfg / "agents" / "eww" / "agent.md").read_text(encoding="utf-8")
        assert "tools: []" in agent and "enable_mcp_tools: true" in agent
        assert "get_thing" in agent and "zq_code" in agent  # 입력 형식을 지시문에 넣는다
        server = json.loads((cfg / "mcp_config.json").read_text(encoding="utf-8"))["mcpServers"]["eww"]
        assert server["serverUrl"].startswith("http://127.0.0.1:") and server["headers"]["Authorization"].startswith("Bearer ")
        await r.send("ECHO hi")
        assert list((cli / "brain").iterdir())
        conv = r.session_ref
        await r.close()
        # 대화 기록은 CLI 기본 정책대로 남긴다(이어받기용, R2). 1회용 인증값 파일만 지운다
        assert (cli / "brain" / conv).is_dir() and not (cfg / "mcp_config.json").exists()

    run(go())


def test_resume_continues_saved_conversation_and_old_history_is_purged(tmp_path):
    ex, r = make(tmp_path)

    async def first():
        await r.start()
        await r.send("ECHO one")
        conv = r.session_ref
        await r.close()
        return conv

    conv = run(first())
    cli = tmp_path / "home" / ".gemini" / "antigravity-cli"
    old = cli / "brain" / "conv-old"
    old.mkdir(parents=True)
    t = time.time() - 40 * 86400
    os.utime(old, (t, t))
    ex2, r2 = make(tmp_path, resume=conv)

    async def again():
        await r2.start()  # 시작할 때 보관 기간(30일)이 지난 기록만 지운다
        assert not old.exists() and (cli / "brain" / conv).is_dir()
        await r2.send("ECHO two")
        assert r2.session_ref == conv  # 같은 대화(--conversation)로 이어 붙였다
        await r2.close()

    run(again())
    lines = (cli / "brain" / conv / "transcript.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2
    A.forget_conversation(tmp_path / "home", conv)  # 앱에서 대화를 지우면 CLI 기록도 지운다
    assert not (cli / "brain" / conv).exists()


def test_second_instance_uses_another_home(tmp_path):
    (_, a), (_, b) = make(tmp_path), make(tmp_path)

    async def go():
        await a.start()
        await b.start()
        assert a.home == tmp_path / "home" and b.home == tmp_path / "home-2"
        await a.send("ECHO one")
        await b.close()
        assert list((a.home / ".gemini" / "antigravity-cli" / "brain").iterdir())  # 남의 기록을 지우지 않는다
        await a.close()

    run(go())
    _, c = make(tmp_path)

    async def again():
        await c.start()
        assert c.home == tmp_path / "home"  # 닫으면 잠금이 풀린다
        await c.close()

    run(again())


def test_stream_deltas_and_images_tool(tmp_path):
    ex, r = make(tmp_path, stream=True)

    async def go():
        await r.start()
        await r.send("CALL get_request_images {}", images=[("image/png", "QUJD")])
        await r.send("CALL get_request_images {}")  # 다음 요청에는 이전 그림이 남지 않는다
        await r.close()

    run(go())
    deltas = ex.io.of("text_delta")
    first = "".join(d["delta"] for d in deltas if d["msg_id"] == deltas[0]["msg_id"])
    assert "images=1" in first and len(ex.io.of("text_end")) == 2 and not ex.io.of("text")
    assert "붙인 그림이 없습니다" in "".join(d["delta"] for d in deltas)


def test_precise_restarts_with_same_conversation(tmp_path):
    ex, r = make(tmp_path)

    async def go():
        await r.start()
        await r.send("ECHO a")
        await r.send("ECHO b", precise=True)
        await r.send("ECHO c")
        await r.close()

    run(go())
    got = [t.split("|") for t in texts(ex)]
    assert [g[1] for g in got] == ["model=m-base", "model=m-precise", "model=m-base"]
    assert len({g[2] for g in got}) == 1  # 같은 대화
    assert ex.begun == [False, True, False]


def test_interrupt_is_quick_and_next_request_resumes(tmp_path):
    ex, r = make(tmp_path, stream=True)

    async def go():
        await r.start()
        await r.send("ECHO first")
        conv = r.conversation_id
        task = asyncio.create_task(r.send("HANG"))
        for _ in range(200):
            await asyncio.sleep(0.02)
            if any(d["delta"] == "생각 중" for d in ex.io.of("text_delta")):
                break
        t0 = time.monotonic()
        await r.interrupt()
        await task
        assert time.monotonic() - t0 < 1.0
        assert ex.io.of("done")[-1] == {"subtype": "interrupted"} and not ex.io.of("error")
        await r.send("ECHO again")
        assert r.conversation_id == conv
        await r.close()

    run(go())


def test_crash_raises_with_stderr(tmp_path):
    ex, r = make(tmp_path)

    async def go():
        await r.start()
        with pytest.raises(RuntimeError, match="fake crash"):
            await r.send("DIE")
        await r.close()

    run(go())


def test_unexpected_tool_cuts_the_connection(tmp_path):
    ex, r = make(tmp_path)

    async def go():
        await r.start()
        with pytest.raises(RuntimeError, match="run_command"):
            await r.send("BADTOOL")
        assert r.proc is None
        await r.close()

    run(go())


@pytest.mark.parametrize("mode,match", [("noagent", "도구를 제한"), ("autoapprove", "자동 승인")])
def test_refuses_to_run_without_restrictions(tmp_path, monkeypatch, mode, match):
    monkeypatch.setenv("FAKE_AGY", mode)
    ex, r = make(tmp_path)

    async def go():
        try:
            with pytest.raises(RuntimeError, match=match):
                await r.start()
                await r.send("ECHO x")
        finally:
            await r.close()

    run(go())


def test_auth_status_uses_exit_code_only(tmp_path, monkeypatch):
    monkeypatch.setattr(A.I, "DATA_ROOT", tmp_path)
    monkeypatch.setattr(A, "agy_exe", lambda: "agy.exe")
    seen = []

    class R:
        returncode = 0

    monkeypatch.setattr(A.subprocess, "run", lambda args, **kw: (seen.append((args, kw["env"])), R)[1])
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    st = A.auth_status()
    assert st == {"logged_in": True, "method": "google", "plan": "", "error": ""}
    args, env = seen[0]
    assert args[1:] == ["login", "--status"] and env["USERPROFILE"] == str(tmp_path / "agy" / "home")
    assert "GEMINI_API_KEY" not in env and env["AGY_CLI_DISABLE_AUTO_UPDATE"] == "true"
    R.returncode = 1
    assert A.auth_status()["logged_in"] is False


# ---------------------------------------------------------------- 로컬 MCP 서버
def _post(url, body, token):
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"Authorization": "Bearer " + token,
                                                                             "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=10) as r:
        return r.status, (json.loads(r.read() or b"null"))


def test_mcp_requires_token_and_pages_long_results():
    long = "".join("%05d 가나다라마바사아자차\n" % i for i in range(1500))  # 약 56KB
    srv = McpHttpServer([SPEC], lambda n, a: ToolOutput(long, [("image/png", "QUJD")]))
    srv.start()
    try:
        with pytest.raises(urllib.error.HTTPError) as e:
            _post(srv.url, {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, "wrong")
        assert e.value.code == 401
        _, r = _post(srv.url, {"jsonrpc": "2.0", "id": 1, "method": "server/discover"}, srv.token)
        assert r["error"]["code"] == -32601
        _, r = _post(srv.url, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, srv.token)
        assert [t["name"] for t in r["result"]["tools"]] == ["get_thing", "read_more"]
        call = {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "get_thing", "arguments": {}}}
        _, r = _post(srv.url, call, srv.token)
        content = r["result"]["content"]
        assert content[1]["type"] == "image"
        got, page = [], content[0]["text"]
        while True:
            assert len(page.encode("utf-8")) <= 8000
            body, _, note = page.rpartition("\n[긴 결과를 나눠 보냄: ")
            got.append(body)
            if "read_more" not in note:
                break
            rid = note.split('result_id="')[1].split('"')[0]
            part = int(note.split("part=")[1].split(")")[0])
            _, r = _post(srv.url, {"jsonrpc": "2.0", "id": 4, "method": "tools/call",
                                   "params": {"name": "read_more", "arguments": {"result_id": rid, "part": part}}}, srv.token)
            page = r["result"]["content"][0]["text"]
        assert "".join(got) == long and len(got) > 5
        _, r = _post(srv.url, {"jsonrpc": "2.0", "id": 5, "method": "tools/call",
                               "params": {"name": "nope", "arguments": {}}}, srv.token)
        assert r["result"]["isError"]
    finally:
        srv.stop()


def test_split_pages_keeps_every_character():
    s = "가" * 10 + "abc\n" + "나" * 10
    parts = split_pages(s, 12)
    assert "".join(parts) == s and all(len(p.encode("utf-8")) <= 12 for p in parts)


def test_instructions_follow_window_kinds(tmp_path):
    """지시문에는 지금 쓰는 창 종류의 안내만 싣는다. 대화 시작 전이면 지시문을 다시 쓰고, 시작한 뒤에는 요청 글·도구 결과에 덧붙인다."""
    ex, r = make(tmp_path)
    ex.result = ToolOutput(json.dumps({"ok": True, "name": "메모장"}))
    md = lambda: next((tmp_path / "home").rglob("agent.md")).read_text(encoding="utf-8")
    sent = lambda: next((tmp_path / "home").rglob("transcript.jsonl")).read_text(encoding="utf-8")

    async def go():
        await r.start()
        before = md()
        ex.kinds = {"web"}  # 첫 요청 전에 웹 창이 붙었다
        await r.send("ECHO a")
        first = md()
        ex.kinds = {"web", "excel"}  # 대화 도중에 엑셀이 붙었다
        await r.send("ECHO b")
        log, same = sent(), md()
        ex.kinds = {"web", "excel", "generic"}
        out = r._call("request_window", {"reason": "x"})
        again = r._call("request_window", {"reason": "x"})
        await r.close()
        return before, first, same, log, out, again

    before, first, same, log, out, again = run(go())
    assert "## 브라우저 탭" not in before and "## 브라우저 탭" in first and "## 엑셀" not in first
    assert same == first and "## 엑셀 통합 문서" in log and log.count("[추가 안내와 도구]") == 1
    assert "## 화면 지도가 없는" in out.text and "## 엑셀" not in out.text and "[추가 안내" not in again.text


def test_real_instructions_are_compact():
    from easywinwork.agent.session import AgentSession
    from easywinwork.agent.toolexec import ToolExecutor

    ex = ToolExecutor([], IO(), catalogs=AgentSession.catalogs())
    specs = ex.specs() + [A.IMAGES_TOOL]
    # 일반 모드 8800: 작업 요령 규칙(약 50토큰)을 더함. 요령 하나가 도구 호출을 몇 번만 줄여도 그보다 훨씬 많이 아낀다(SCENARIOS.md)
    # 2차 개선(R4~R7): 웹 도구 7개(타자·조합키·마우스·블록·그림·코드)와 창 도구 2개(조합키·그림)를 더해 설명을 줄인 뒤의 크기로 올림
    # 4차(F1·F2·F5): 원본 그대로 옮기기 공통 지침(약 100토큰), 엑셀 layout·copy_from·테두리·크기·병합·그림 도우미, 목록 항목 편집·web_replace_text를 더해 올림
    # 화면 글자 찾기(win_find_text와 win_click found): 일반 13900→14350(도구 한 개와 안내 한 줄. 눈대중 좌표로 빗나가 그림을 다시 찍는 호출이 줄어 그보다 많이 아낀다)
    # 프로그램 사이 복사해 붙이기(win_paste_from): 일반 12930→13900(도구 한 개와 규칙 한 줄. 서식·그림을 AI가 다시 쓰는 호출이 줄어 그보다 많이 아낀다)
    for fam, limit in (([], 5200), (["mapped"], 8200), (["generic"], 14750), (["web"], 13800), (["excel"], 8800)):  # 6차 17번: 일반 14600→14750(조합키 거절·메뉴 되풀이 안내. 글자 두 번·Ctrl 없는 글자로 문서가 바뀌는 호출이 줄어 그보다 많이 아낀다).  # 6차 18번: 웹 13400→13800(web_drag 도구 한 개와 프레임·결제 화면 안내 한 줄. 카드 옮기기·정렬을 좌표 그림으로 더듬는 호출이 줄어 그보다 많이 아낀다).  # 5차 G9: 일반 12850→12930, 웹 13050→13120(win_do·web_do 두 도구와 안내 한 줄씩. 겹치는 승인 안내를 도구 설명에서 빼고 남은 만큼). 5차 G15·G22: 일반 12300→12850, 웹 12500→13050, 엑셀 8100→8550(모든 창 공통 work_ledger·read_material 두 도구, 붙이기 도구의 file·web_read_blocks의 as_file. 다시 읽기·중복 등록이 줄어 그보다 많이 아낀다). 5차 G13·G14: 웹 11400→12500(web_dialog·web_upload·web_download·web_grab_image 네 도구와 안내 두 줄). 5차 G11·G12·G23: 일반 모드 11700→12300(win_paste_rich·win_changes 두 도구, 뜬 창 안내). 5차 G24: 웹 10700→11350(web_outline·web_read_blocks 두 도구와 안내 한 문장). 5차 G5~G7: 일반 모드 9900→11600(win_find·win_select·win_table·win_menu·win_wait 다섯 도구, 이름으로 정하는 규칙. 그림·다시 읽기 호출이 줄어 그보다 많이 아낀다)
        text = A._guides(ex, specs, set(fam), False)
        assert len(text) < limit, (fam, len(text))
        assert ("win_click" in text) == ("generic" in fam) and ("web_fill" in text) == ("web" in fam)
        assert ("xl_write" in text) == ("excel" in fam) and ("set_fields(" in text) == ("mapped" in fam)
    full = A._guides(ex, specs, {"mapped", "generic", "web", "excel"}, True)
    assert len(full) < 32600  # PDF 쪽 그림 안내로 31550→31650. 화면 글자 찾기로 31100→31550. 프로그램 사이 복사해 붙이기(win_paste_from)로 29700→31100. 5차 G9: 29550→29700(동작 목록 두 도구와 안내 두 줄). 5차 G15·G22(work_ledger·read_material 두 도구, file·as_file 인자)로 28950→29550. 5차 G13·G14(웹 도구 넷)로 27850→28950. 5차 G11·G12·G23로 27250→27850. 5차 G5~G7(일반 창 도구 다섯 개와 검토 뒤 넣기·고르기 규칙)로 25450→27250. 3차 개선(T1): 엑셀 xl_plan·xl_undo 두 도구를 더해 올림. 4차(F1·F2·F5)로 다시 올림. 5차 G24(웹 구조 읽기 두 도구)로 25000→25450
    for s in specs:  # 줄인 표기에도 모든 인자 이름이 남아 있어야 한다
        line = A.tool_line(s)
        assert all(k in line for k in (s.input_schema.get("properties") or {}) if k != "program"), line


def test_howto_saved_and_sent_through_antigravity_like_claude(tmp_path):
    """작업 요령은 두 AI 연결이 함께 쓰는 실행층에 있다: Antigravity에서도 save_rule(howto)이 MCP로 불려 승인 뒤 저장되고,
    다음 요청 글 앞에 [작업 메모]가 실려 CLI로 넘어간다(Claude CLI와 같은 augment_request)."""
    from easywinwork.agent.toolexec import Target, ToolExecutor
    from easywinwork.automation.tools import TOOL_SPECS
    from easywinwork.knowledge.rules import RuleStore

    class W:
        def request(self, method, **p):
            return [{"name": n, "description": d, "input_schema": s} for n, d, s in TOOL_SPECS]

        def call_tool(self, name, **a):
            return {"ok": True}

    class UIO(IO):
        def __init__(self):
            super().__init__()
            self.approvals = []

        def approve(self, title, lines, reject="action"):
            self.approvals.append(title)
            return True, ""

        def ask(self, q, options):
            return options[0] if options else ""

    io = UIO()
    ex = ToolExecutor([Target("notes.txt — Code", W(), generic=True, program="Code")], io)
    ex._versions["notes.txt — Code"] = "1.150.0"
    ex.rules = RuleStore(tmp_path / "r.json")
    ex, r = make(tmp_path, ex=ex)
    sent = lambda: next((tmp_path / "home").rglob("transcript.jsonl")).read_text(encoding="utf-8")
    tip = "- 모두 바꾸기: Edit > Replace 클릭 후 Replace All"

    async def go():
        await r.start()
        await r.send("CALL save_rule " + json.dumps({"kind": "howto", "note": tip, "match": []}, ensure_ascii=False))
        await r.send("ECHO 다음 요청")
        log = sent()  # 닫으면 대화 기록이 지워진다
        await r.close()
        return log

    log = run(go())
    assert io.approvals == ["이 작업 요령을 저장할까요?"]
    assert [x.note for x in ex.rules.all()] == [tip]
    assert "[작업 메모" in log and tip in log and log.index("[작업 메모") < log.index("ECHO 다음 요청")
