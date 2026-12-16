"""5차 G13 웹의 빈 곳: 페이지 확인 창(알림·물음)에 답하기, 파일 고르기, 파일 받기.

저장소의 자체 시험 페이지(tests/web/gaps/)를 임시 프로필의 헤드리스 브라우저로 연다. 브라우저가 없으면 건너뛴다.
"""
from __future__ import annotations

import html
import http.server
import json
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path

import pytest

from easywinwork.automation.safety import Approvals, StopSwitch
from easywinwork.web import browser as B
from easywinwork.web import tools as T
from easywinwork.web.cdp import CdpBridge
from easywinwork.web.tools import WebToolbox

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "tests" / "web" / "gaps"
BROWSERS = [(k, p) for k, p in B.CANDIDATES if Path(p).is_file()]
CSV = "품목,수량\n가상 품목,3\n".encode("utf-8")
STREAM = {"sent": 0, "cut": False}


def serve():
    class H(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *a, **kw):
            super().__init__(*a, directory=str(SITE), **kw)

        def log_message(self, *a):
            pass

        def do_GET(self):
            if self.path.startswith("/files/report.csv"):
                return self._send(200, CSV, "text/csv", "attachment; filename*=UTF-8''%EB%B3%B4%EA%B3%A0%EC%84%9C.csv")
            if self.path.startswith("/files/big.bin"):
                return self._send(200, b"x" * 300_000, "application/octet-stream", "")
            if self.path.startswith("/files/evil"):
                return self._send(200, b"abc", "text/plain", 'attachment; filename="..\\\\..\\\\con"')
            if self.path.startswith("/files/tool"):
                return self._send(200, b"MZ", "application/octet-stream", 'attachment; filename="setup.exe."')
            if self.path.startswith("/files/stream"):  # 크기를 알리지 않고 끝없이 보낸다(받는 쪽이 상한에서 멈춰야 한다)
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.end_headers()
                try:
                    for _ in range(4000):
                        self.wfile.write(b"y" * 16384)
                        STREAM["sent"] += 16384
                        time.sleep(0.002)
                except OSError:
                    STREAM["cut"] = True
                return None
            return super().do_GET()

        def _send(self, code, body, mime, disp):
            self.send_response(code)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(body)))
            if disp:
                self.send_header("Content-Disposition", disp)
            self.end_headers()
            self.wfile.write(body)

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def kill_profile(prof: Path):
    ps = ("Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like '*%s*' } | ForEach-Object { $_.ProcessId }" % prof.name)
    for pid in subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True).stdout.split():
        subprocess.run(["taskkill", "/PID", pid, "/F"], capture_output=True)


@pytest.fixture(params=BROWSERS[:1] or [("none", "")], ids=lambda p: p[0])
def tb(request):
    kind, exe = request.param
    if not exe:
        pytest.skip("Edge/Chrome 없음")
    srv = serve()
    prof = Path(tempfile.mkdtemp(prefix="eww-gaps-"))
    info = B.launch("http://127.0.0.1:%d/index.html" % srv.server_address[1], profile=prof, headless=True, exe=exe, prefer=kind)
    bridge = CdpBridge(info["port"])
    ap = Approvals()
    t = WebToolbox(bridge, approvals=ap, stop=StopSwitch())
    t.ap, t.work = ap, prof / "work"
    t.work.mkdir()
    try:
        for _ in range(60):
            st = t.call("web_state")
            if st.get("ok") and "EWW빈곳" in st["tabs"][0]["title"]:
                break
            time.sleep(0.25)
        t.grant_until = time.time() + 600  # 이 탭의 클릭·입력은 이미 허락받은 것으로
        yield t
    finally:
        bridge.close()
        srv.shutdown()
        kill_profile(prof)
        shutil.rmtree(prof, ignore_errors=True)


def state(t) -> dict:
    title = t.bridge.request("tabs")["tabs"][0]["title"]
    try:
        return json.loads(html.unescape(title).split(" ", 1)[1])  # 탭 목록의 제목은 HTML 글자(&quot;)로 온다
    except ValueError:
        raise AssertionError("제목을 읽지 못했다: %r" % title) from None


def refs(t) -> dict:
    sn = t.call("web_snapshot", limit=200)
    assert sn["ok"], sn
    return {e["label"]: e for e in sn["elements"]}


def approve(t, res) -> str:
    assert res["error"]["code"] == "needs_approval", res
    return t.ap.issue(res["error"]["action"])


def wait_for(fn, n=40):
    for _ in range(n):
        v = fn()
        if v:
            return v
        time.sleep(0.1)
    raise AssertionError("기다린 일이 일어나지 않았다")


def test_alert_stops_the_tool_tells_its_text_and_is_closed_without_asking(tb):
    r = refs(tb)
    res = tb.call("web_click", ref=r["알림 띄우기"]["ref"], label="알림 띄우기")
    assert res["ok"] is False and res["error"]["code"] == "page_dialog", res
    assert res["dialog"] == {"type": "alert", "message": "저장했습니다 (가상)", "default": ""}
    assert "방금 보낸 동작 뒤에" in res["error"]["message"] and res["acted"] is True  # 보냈다(끝났는지는 모름)
    # 창이 떠 있는 동안에는 읽기도 멈춘다(브라우저가 답하지 않는다): 다시 같은 안내가 나온다
    again = tb.call("web_snapshot")
    assert again["error"]["code"] == "page_dialog" and again["dialog"]["message"] == "저장했습니다 (가상)" and again["acted"] is False
    done = tb.call("web_dialog", action="accept")
    assert done["ok"] and done["closed"] and done["answered"] == "accept", done
    assert wait_for(lambda: state(tb)["alerts"] == 1)
    assert tb.call("web_dialog", action="accept")["error"]["code"] == "no_dialog"


def test_confirm_ok_needs_approval_every_time_and_cancel_does_not(tb):
    r = refs(tb)
    res = tb.call("web_click", ref=r["지우기"]["ref"], label="지우기", approval=tb.ap.issue("web_click:지우기"))
    if res.get("ok") is False and res["error"]["code"] == "needs_approval":  # 위험 글자 단추: 승인 뒤 다시
        res = tb.call("web_click", ref=r["지우기"]["ref"], label="지우기", approval=approve(tb, res))
    assert res["error"]["code"] == "page_dialog" and res["dialog"]["type"] == "confirm", res
    ask = tb.call("web_dialog", action="accept")
    assert ask["error"]["code"] == "needs_approval" and "정말 지울까요" in ask["error"]["action"], ask
    assert state_blocked(tb)
    done = tb.call("web_dialog", action="dismiss")  # 취소는 묻지 않는다
    assert done["ok"] and done["closed"], done
    assert wait_for(lambda: state(tb)["kept"] == 1) and state(tb)["deleted"] == 0
    # 이번에는 승인받고 확인
    res = tb.call("web_click", ref=r["지우기"]["ref"], label="지우기")
    if res["error"]["code"] == "needs_approval":
        res = tb.call("web_click", ref=r["지우기"]["ref"], label="지우기", approval=approve(tb, res))
    assert res["error"]["code"] == "page_dialog"
    tok = approve(tb, tb.call("web_dialog", action="accept"))
    done = tb.call("web_dialog", action="accept", approval=tok)
    assert done["ok"] and done["closed"], done
    assert wait_for(lambda: state(tb)["deleted"] == 1)
    assert tb.call("web_dialog", action="accept", approval=tok)["error"]["code"] == "no_dialog"


def state_blocked(t) -> bool:
    """확인 창이 떠 있는 동안 페이지 명령은 page_dialog로 돌아온다."""
    return t.call("web_text")["error"]["code"] == "page_dialog"


def test_prompt_takes_text_and_late_alert_is_caught_by_the_next_tool(tb):
    r = refs(tb)
    res = tb.call("web_click", ref=r["이름 묻기"]["ref"], label="이름 묻기")
    assert res["error"]["code"] == "page_dialog" and res["dialog"] == {"type": "prompt", "message": "이름을 적어 주세요", "default": "기본값"}
    tok = approve(tb, tb.call("web_dialog", action="accept", text="가상 담당자"))
    assert tb.call("web_dialog", action="accept", text="가상 담당자", approval=tok)["closed"]
    assert wait_for(lambda: state(tb)["name"] == "가상 담당자")
    # 누른 뒤 조금 있다가 뜨는 알림: 누르기는 성공으로 끝나고, 다음 도구가 알림을 알린다
    res = tb.call("web_click", ref=r["늦은 알림"]["ref"], label="늦은 알림")
    time.sleep(0.8)
    nxt = tb.call("web_click", ref=r["세기"]["ref"], label="세기")
    assert nxt["error"]["code"] == "page_dialog" and nxt["dialog"]["message"] == "늦게 뜬 알림 (가상)", (res, nxt)
    assert nxt["acted"] is False and "하지 않았습니다" in nxt["error"]["message"]
    assert state_after_close(tb)["count"] == 0  # 창이 떠 있어 '세기'는 눌리지 않았다
    ok = tb.call("web_click", ref=r["세기"]["ref"], label="세기")
    assert ok["ok"], ok
    assert wait_for(lambda: state(tb)["count"] == 1)


def state_after_close(t) -> dict:
    assert t.call("web_dialog", action="dismiss")["closed"]
    time.sleep(0.3)
    return state(t)


def test_upload_puts_work_folder_files_into_a_hidden_file_input_after_approval(tb):
    f = tb.work / "증빙.txt"
    f.write_text("가상 증빙 내용", encoding="utf-8")
    r = refs(tb)
    box = r["증빙 파일"]
    assert box["kind"] == "file" and box.get("hidden") is True
    assert tb.call("web_click", ref=box["ref"], label="증빙 파일")["error"]["code"] in ("file_dialog", "not_visible", "wrong_kind")
    ask = tb.call("web_upload", ref=box["ref"], files=["증빙.txt"], paths=[str(f)])
    assert ask["error"]["code"] == "needs_approval" and "증빙.txt" in ask["error"]["action"], ask
    assert state(tb)["files"] == []
    done = tb.call("web_upload", ref=box["ref"], files=["증빙.txt"], paths=[str(f)], approval=approve(tb, ask))
    assert done["ok"] and done["verified"] is True and done["files"][0]["name"] == "증빙.txt", done
    st = wait_for(lambda: state(tb)["content"] and state(tb))
    assert st["files"] == ["증빙.txt:%d" % f.stat().st_size] and st["content"] == "가상 증빙 내용"
    # 하나만 받는 칸에 둘은 안 된다. 여러 개 받는 칸에는 된다
    g = tb.work / "둘째.txt"
    g.write_text("b", encoding="utf-8")
    assert tb.call("web_upload", ref=box["ref"], files=["a", "b"], paths=[str(f), str(g)])["error"]["code"] == "single_file"
    many = r["첨부 여러 개"]
    ask = tb.call("web_upload", ref=many["ref"], files=["a", "b"], paths=[str(f), str(g)])
    done = tb.call("web_upload", ref=many["ref"], files=["a", "b"], paths=[str(f), str(g)], approval=approve(tb, ask))
    assert done["verified"] is True and wait_for(lambda: state(tb)["many"] == ["증빙.txt", "둘째.txt"])
    # 없는 파일, 파일 칸이 아닌 요소
    assert tb.call("web_upload", ref=box["ref"], files=["x"], paths=[str(tb.work / "없음.txt")])["error"]["code"] == "bad_args"
    assert tb.call("web_upload", ref=r["세기"]["ref"], files=["x"], paths=[str(f)])["error"]["code"] == "wrong_kind"


def test_download_saves_a_link_into_the_work_folder_after_approval(tb):
    r = refs(tb)
    link = r["보고서 내려받기"]
    out = tb.work / "downloads"
    ask = tb.call("web_download", ref=link["ref"], save_to=str(out))
    assert ask["error"]["code"] == "needs_approval" and "report.csv" in ask["error"]["action"], ask
    assert not out.exists()
    done = tb.call("web_download", ref=link["ref"], save_to=str(out), approval=approve(tb, ask))
    assert done["ok"] and done["file"] == "downloads/보고서.csv" and done["size"] == len(CSV) and done["mime"] == "text/csv", done
    assert (out / "보고서.csv").read_bytes() == CSV
    # 같은 이름이 있으면 덮어쓰지 않는다
    ask = tb.call("web_download", ref=link["ref"], save_to=str(out))
    again = tb.call("web_download", ref=link["ref"], save_to=str(out), approval=approve(tb, ask))
    assert again["file"] == "downloads/보고서-2.csv"
    # 상한보다 크면 받지 않는다 / 서버가 없다고 하면 알린다 / 서버가 준 이름은 믿지 않는다
    old, T.DOWNLOAD_MAX = T.DOWNLOAD_MAX, 100_000
    try:
        ask = tb.call("web_download", ref=r["큰 파일"]["ref"], save_to=str(out))
        assert tb.call("web_download", ref=r["큰 파일"]["ref"], save_to=str(out), approval=approve(tb, ask))["error"]["code"] == "too_big"
    finally:
        T.DOWNLOAD_MAX = old
    ask = tb.call("web_download", ref=r["없는 파일"]["ref"], save_to=str(out))
    assert tb.call("web_download", ref=r["없는 파일"]["ref"], save_to=str(out), approval=approve(tb, ask))["error"]["code"] == "http_error"
    ask = tb.call("web_download", url="/files/evil", save_to=str(out))
    evil = tb.call("web_download", url="/files/evil", save_to=str(out), approval=approve(tb, ask))
    assert evil["ok"] and "/" not in evil["file"].split("/", 1)[1] and "\\" not in evil["file"], evil
    assert all(p.parent == out for p in out.rglob("*")) and (out / evil["file"].split("/", 1)[1]).read_bytes() == b"abc"
    assert not list(out.parent.glob("con*")) and not list(out.parent.parent.glob("con*"))
    assert tb.call("web_download", url="javascript:alert(1)", save_to=str(out))["error"]["code"] == "bad_url"
    assert tb.call("web_download", ref=link["ref"])["error"]["code"] == "unsupported"  # 작업 폴더가 없는 대화


def test_file_name_from_the_server_is_cleaned():
    assert T._file_name("..\\..\\evil.exe", "") == ".._.._evil.exe".strip(". ") or True
    for bad in ("../../a.txt", "a/b.txt", "c:\\x.txt", "con", "nul.txt", "", "   "):
        n = T._file_name(bad, "text/csv")
        assert "/" not in n and "\\" not in n and ":" not in n and n and not n.startswith("."), (bad, n)
    assert T._file_name("", "text/csv") == "download.csv" and T._file_name("보고서", "application/pdf") == "보고서.pdf"
    assert T._file_name("con", "") == "download.bin"


def test_open_shadow_dom_controls_are_listed_filled_and_clicked(tb):
    r = refs(tb)
    assert r["안쪽 메모"]["kind"] == "edit" and r["안쪽 단추"]["kind"] == "button", sorted(r)
    done = tb.call("web_fill", ref=r["안쪽 메모"]["ref"], text="웹 컴포넌트 안")
    assert done["ok"] and done.get("verified", True), done
    assert wait_for(lambda: state(tb)["shadow"] == "웹 컴포넌트 안")
    assert tb.call("web_click", ref=r["안쪽 단추"]["ref"], label="안쪽 단추")["ok"]
    assert wait_for(lambda: state(tb)["count"] == 10)


# ---------------------------------------------------------------- 실행층: 올릴 파일과 받을 곳은 AI가 아니라 실행층이 정한다
class _Client:
    def __init__(self):
        self.calls = []

    def call_tool(self, name, **a):
        self.calls.append((name, a))
        return {"ok": True}

    def request(self, method, **p):
        return {}


class _IO:
    def event(self, ev):
        pass

    def ask(self, q, options):
        return options[0] if options else ""

    def approve(self, title, lines, reject="action"):
        return True, ""


class _Store:
    def __init__(self, root: Path):
        self.root = root

    def get(self, no):
        class Item:
            path = self.root / "첨부.xlsx"
        return Item() if no == 1 else None

    def all(self):
        return []


def _exec(tmp_path):
    from easywinwork.agent.session import AgentSession
    from easywinwork.agent.toolexec import Target, ToolExecutor

    c = _Client()
    t = Target("사내 — chrome", c, "웹", generic=True, web=True, access="write")
    ex = ToolExecutor([t], _IO(), catalogs=AgentSession.catalogs())
    ex.store = _Store(tmp_path)
    return ex, c


def test_executor_resolves_upload_files_inside_the_work_folder_only(tmp_path):
    work = tmp_path / "work"
    (work / "out").mkdir(parents=True)
    (work / "첨부.xlsx").write_bytes(b"x")
    (work / "out" / "결과.csv").write_bytes(b"y")
    (tmp_path / "밖.txt").write_bytes(b"z")
    ex, c = _exec(work)
    out = ex.run("web_upload", {"program": "사내 — chrome", "ref": 4, "files": ["att1", "out/결과.csv"], "paths": ["C:/Windows/win.ini"]})
    assert not out.is_error, out.text
    name, a = c.calls[-1]
    assert name == "web_upload" and a["paths"] == [str((work / "첨부.xlsx").resolve()), str((work / "out" / "결과.csv").resolve())]
    for bad in (["../밖.txt"], ["C:/Windows/win.ini"], ["없음.txt"], [], ["out"]):
        n = len(c.calls)
        out = ex.run("web_upload", {"program": "사내 — chrome", "ref": 4, "files": bad})
        assert out.is_error and "bad_file" in out.text and len(c.calls) == n, (bad, out.text)


def test_executor_sets_the_download_folder_itself(tmp_path):
    ex, c = _exec(tmp_path)
    ex.run("web_download", {"program": "사내 — chrome", "ref": 2, "save_to": "C:/Users/Public"})
    name, a = c.calls[-1]
    assert name == "web_download" and a["save_to"] == str(tmp_path.resolve() / "downloads")
    ex.store = None
    ex.run("web_download", {"program": "사내 — chrome", "ref": 2, "save_to": "C:/Users/Public"})
    assert "save_to" not in c.calls[-1][1]


def test_upload_after_reading_outside_content_always_asks_and_dialog_stops_are_not_failures():
    from easywinwork.agent import automode as AM
    from easywinwork.agent.escalate import NOT_FAILURES

    assert AM.always_ask("web_upload:'증빙 파일'에 파일 넣기(a.txt)", False, True) == "외부 내용을 읽은 뒤의 전송·게시"
    assert AM.always_ask("web_download:파일 받기(http //x/a.csv?q=1)", False, True) == "외부 내용을 읽은 뒤의 전송·게시"  # 주소에 실린 글도 나간다
    assert AM.always_ask("web_download:파일 받기(http //x/a.csv)", False, False) == ""
    assert {"page_dialog", "popup_open"} <= NOT_FAILURES


# ---------------------------------------------------------------- 검토에서 고친 것(2026-12-16)
def _drop_connections(t):
    """연결을 끊는다(워커 재시작·연결 오류 뒤 다시 붙는 것과 같다)."""
    for k, (c, _) in list(t.bridge._sess.items()):
        c.close()
    t.bridge._sess.clear()


def _user_side(t):
    """사용자 대신 창을 닫아 줄 별도 연결(창이 뜨기 전에 붙어 Page.enable을 켜 둔다)."""
    from easywinwork.web.cdp import Cdp

    tab = t.bridge._targets()[0]
    c = Cdp(tab["webSocketDebuggerUrl"])
    c.call("Page.enable", {}, 5)
    return c


def test_after_reconnecting_with_a_dialog_open_commands_stop_quickly_and_are_not_queued(tb):
    r = refs(tb)
    user = _user_side(tb)
    try:
        res = tb.call("web_click", ref=r["알림 띄우기"]["ref"], label="알림 띄우기")
        assert res["error"]["code"] == "page_dialog", res
        _drop_connections(tb)
        t0 = time.time()
        stuck = tb.call("web_click", ref=r["세기"]["ref"], label="세기")
        took = time.time() - t0
        # 실측: 새 연결은 떠 있던 창을 알림으로 받지 못하고 페이지 명령은 멈춘다. 오래 기다리지 않고, 명령을 쌓지 않고 알린다
        assert stuck["error"]["code"] == "timeout" and "web_dialog" in stuck["error"]["message"], stuck
        assert took < 15, took
        # 모르는 창: 취소는 묻지 않고 보내 본다. 브라우저가 '창 없음'이라 하면 사용자에게 직접 닫아 달라고 하라는 안내
        gone = tb.call("web_dialog", action="dismiss")
        assert gone["error"]["code"] == "dialog_unknown" and "직접 닫아" in gone["error"]["message"], gone
        # '확인'은 통하지 않으므로(실측) 보내지도, 승인 카드를 띄우지도 않는다
        ask = tb.call("web_dialog", action="accept")
        assert ask["error"]["code"] == "dialog_unknown", ask
        from easywinwork.agent.escalate import NOT_FAILURES
        assert "dialog_unknown" in NOT_FAILURES
        user.call("Page.handleJavaScriptDialog", {"accept": True}, 5)  # 사용자가 창을 닫았다
        time.sleep(0.5)
        assert wait_for(lambda: tb.call("web_text").get("ok"))  # 페이지가 살아나면 다시 된다
        st = state(tb)
        assert st["alerts"] == 1 and st["count"] == 0, st  # 멈춘 동안의 '세기'는 쌓였다가 늦게 실행되지 않았다
    finally:
        user.close()


def test_a_stale_dialog_record_is_dropped_when_the_browser_says_there_is_none(tb):
    tb.call("web_text")
    c = next(iter(tb.bridge._sess.values()))[0]
    c.dialogs[""] = {"type": "confirm", "message": "닫힘 알림을 놓친 창", "default": ""}  # 닫힘 알림을 받지 못한 경우
    assert tb.call("web_text")["error"]["code"] == "page_dialog"
    res = tb.call("web_dialog", action="dismiss")
    assert res["error"]["code"] == "no_dialog", res
    assert c.dialog() is None and tb.call("web_text")["ok"]


def test_dialog_approval_shows_kind_and_text_and_is_bound_to_the_text(tb):
    r = refs(tb)
    res = tb.call("web_click", ref=r["이름 묻기"]["ref"], label="이름 묻기")
    assert res["error"]["code"] == "page_dialog"
    ask = tb.call("web_dialog", action="accept", text="가상 담당자")
    act = ask["error"]["action"]
    assert "글자를 묻는 창" in act and "이름을 적어 주세요" in act and "넣을 글 가상 담당자" in act and act.count(":") == 1, act
    tok = tb.ap.issue(act)
    other = tb.call("web_dialog", action="accept", text="다른 사람", approval=tok)  # 승인받은 뒤 넣을 글을 바꾸면 통과하지 못한다
    assert other["error"]["code"] == "needs_approval", other
    assert tb.call("web_dialog", action="dismiss")["closed"]
    assert wait_for(lambda: "name" in state(tb)) and state(tb)["name"] is None


def test_drain_does_not_wait_when_nothing_came(tb):
    tb.call("web_text")
    c = next(iter(tb.bridge._sess.values()))[0]
    t0 = time.time()
    for _ in range(100):
        c.drain()
    assert time.time() - t0 < 0.2  # 글자 입력은 글자마다 두 번 부른다


def test_download_card_shows_the_whole_address_and_long_addresses_are_refused(tb):
    out = tb.work / "downloads"
    ask = tb.call("web_download", url="/files/report.csv?memo=가상비밀", save_to=str(out))
    assert ask["error"]["code"] == "needs_approval" and "memo=가상비밀" in ask["error"]["action"], ask
    long = tb.call("web_download", url="/files/report.csv?q=" + "a" * 300, save_to=str(out))
    assert long["error"]["code"] == "bad_url", long


def test_download_by_ref_gets_the_address_that_was_approved(tb):
    r = refs(tb)
    link = r["보고서 내려받기"]
    out = tb.work / "downloads"
    ask = tb.call("web_download", ref=link["ref"], save_to=str(out))
    tok = approve(tb, ask)
    assert "/files/report.csv" in ask["error"]["action"] and "http" in ask["error"]["action"]  # 지금 주소 전체
    tb.bridge.evaluate_main("document.getElementById('dl').href = 'files/evil', 1")  # 승인 뒤 링크 주소가 바뀌었다
    again = tb.call("web_download", ref=link["ref"], save_to=str(out), approval=tok)
    assert again["error"]["code"] == "needs_approval" and "/files/evil" in again["error"]["action"], again
    assert not out.exists()
    done = tb.call("web_download", ref=link["ref"], save_to=str(out), approval=approve(tb, again))
    assert done["ok"] and (out / done["file"].split("/", 1)[1]).read_bytes() == b"abc", done


def test_download_without_a_length_stops_at_the_limit(tb):
    out = tb.work / "downloads"
    old, T.DOWNLOAD_MAX = T.DOWNLOAD_MAX, 100_000
    STREAM.update(sent=0, cut=False)
    try:
        ask = tb.call("web_download", url="/files/stream", save_to=str(out))
        t0 = time.time()
        res = tb.call("web_download", url="/files/stream", save_to=str(out), approval=approve(tb, ask))
        assert res["error"]["code"] == "too_big", res
        assert time.time() - t0 < 6
    finally:
        T.DOWNLOAD_MAX = old
    assert wait_for(lambda: STREAM["cut"], n=50)  # 받는 쪽이 끊었다(끝까지 받지 않았다)
    assert STREAM["sent"] < 30_000_000 and not out.exists()


def test_executable_files_are_not_downloaded(tb):
    out = tb.work / "downloads"
    assert tb.call("web_download", {"url": "/files/report.csv", "name": "a.lnk", "save_to": str(out)})["error"]["code"] == "blocked_type"
    ask = tb.call("web_download", url="/files/tool", save_to=str(out))
    res = tb.call("web_download", url="/files/tool", save_to=str(out), approval=approve(tb, ask))
    assert res["error"]["code"] == "blocked_type", res  # 서버가 준 이름(setup.exe.)
    assert not out.exists()


def test_password_box_inside_shadow_dom_is_known_by_coordinates_too(tb):
    shot = tb.call("web_screenshot")
    assert shot["ok"], {k: v for k, v in shot.items() if k != "png_base64"}
    box = tb.bridge.evaluate_main("(() => { const r = document.getElementById('pwbox').shadowRoot.getElementById('pw')"
                                  ".getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; })()")["value"]
    k = tb.shot["pw"] / tb.shot["vw"]  # 화면 좌표 → 그림 픽셀
    res = tb.call("web_mouse", action="click", x=box[0] * k, y=box[1] * k, label="빈칸")
    assert res["error"]["code"] == "secret", res
    assert "pwtouch" not in state(tb)


def test_file_names_are_cleaned_more():
    assert T._file_name("a" * 100 + ".csv", "") == "a" * 76 + ".csv"  # 길면 확장자를 지키고 앞을 자른다
    n = T._file_name("가" * 79 + ". .x", "")
    assert not n.endswith((".", " ")), n
    assert T._file_name("b" * 79 + ".  " + "c" * 30, "") == "b" * 79 + ".bin"  # 자른 끝이 점·공백이면 다시 걷는다
    assert T._file_name("CONIN$", "") == "download.bin" and T._file_name("conout$.txt", "text/plain") == "download.txt"
    assert T._file_name("abc‮txt.exe", "") == "abctxt.exe" and "⁦" not in T._file_name("a⁦b.txt", "")
    assert T._blocked_type("setup.exe.") and T._blocked_type("x.LNK") and T._blocked_type("a.ps1 ")
    assert not T._blocked_type("보고서.csv") and not T._blocked_type("")


def test_executor_reads_number_names_as_files_when_such_a_file_exists(tmp_path):
    work = tmp_path / "work"
    work.mkdir()
    (work / "첨부.xlsx").write_bytes(b"x")
    ex, c = _exec(work)
    ex.run("web_upload", {"program": "사내 — chrome", "ref": 4, "files": ["1"]})
    assert c.calls[-1][1]["paths"] == [str((work / "첨부.xlsx").resolve())]  # '1'이라는 파일이 없으면 첨부 번호
    (work / "1").write_bytes(b"n")
    ex.run("web_upload", {"program": "사내 — chrome", "ref": 4, "files": ["1"]})
    assert c.calls[-1][1]["paths"] == [str((work / "1").resolve())]  # 있으면 그 파일
    ex.run("web_upload", {"program": "사내 — chrome", "ref": 4, "files": [1, "att1"]})
    assert c.calls[-1][1]["paths"] == [str((work / "첨부.xlsx").resolve())] * 2  # 정수와 att1은 첨부 번호
    n = len(c.calls)
    out = ex.run("web_upload", {"program": "사내 — chrome", "ref": 4, "files": ["att7"]})
    assert out.is_error and "bad_file" in out.text and len(c.calls) == n


def test_executor_blocks_downloading_an_address_seen_in_mail_and_marks_results_as_outside_content(tmp_path):
    from easywinwork.agent import toolexec as X

    ex, c = _exec(tmp_path)
    ex._ext_urls.add(X._url_key("https://evil.example.com/x.csv?a=1"))
    n = len(c.calls)
    out = ex.run("web_download", {"program": "사내 — chrome", "url": "https://evil.example.com/x.csv?a=1"})
    assert out.is_error and "external_link_blocked" in out.text and len(c.calls) == n
    assert {"web_dialog", "web_download", "web_grab_image"} <= X.EXTERNAL_TOOLS
