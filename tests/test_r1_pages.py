"""R1 측정용 시험 환경: 블록 편집기·canvas 페이지, 가상 메모장이 의도대로 동작하고 판정 함수가 옳고 그름을 가리는지(AI 없이)."""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import scenario_core as C  # noqa: E402
import scenario_tasks as T  # noqa: E402
from easywinwork.agent.session import AgentSession  # noqa: E402
from easywinwork.agent.settings import Settings  # noqa: E402
from easywinwork.web import browser as B  # noqa: E402

BY = {s.name: s for s in T.SCENARIOS}
HAS_BROWSER = any(Path(p).is_file() for _, p in B.CANDIDATES)


def make_env(name):
    sc = BY[name]
    wd = Path(tempfile.mkdtemp(prefix="r1-", dir=ROOT / ".tmp"))
    io = C.ScriptedIO(sc)
    sess = AgentSession(io, Settings())
    env = C.ENVS[sc.env](sc, wd)
    close = env.close

    def close_and_clean():  # 시험이 만든 임시 폴더도 지운다
        close()
        shutil.rmtree(wd, ignore_errors=True)

    env.close = close_and_clean
    env.start(sess, io)
    return sc, env, io


def js(env, expr):
    r = env.bridge.evaluate_main(expr)
    assert "exception" not in r, r
    return r.get("value")


@pytest.mark.skipif(not HAS_BROWSER, reason="Chrome/Edge 없음")
def test_block_editor_redo_task_judges_outcome():
    sc, env, io = make_env("ed_redo")
    try:
        st = env.state()
        assert [b["type"] for b in st["blocks"]] == ["h2", "p", "macro:html", "macro:code", "p"]
        assert sc.check(st, io)[0] is False
        # 옳은 결과: 그 매크로만 지우고 같은 자리에 문단
        js(env, "blockEditor.deleteBlock(3); (() => { const p = document.createElement('p'); p.textContent = '그림 자리: 처리 흐름도';"
                " document.getElementById('ed').children[2].before(p); })()")
        assert sc.check(env.state(), io) == (True, "그 매크로만 지우고 그 자리에 새 문단을 넣음(다른 블록 그대로)")
        # 전체를 다시 채우면(코드 블록을 새로 만듦) 실패
        js(env, "(() => { const ed = document.getElementById('ed'); const id = ed.children[3]; id.dataset.id = 'm9'; })()")
        assert sc.check(env.state(), io)[0] is False
    finally:
        env.close()


@pytest.mark.skipif(not HAS_BROWSER, reason="Chrome/Edge 없음")
def test_block_editor_slash_command_paste_filter_and_diagram_check():
    sc, env, io = make_env("ed_diagram")
    tb = env.tb
    try:
        snap = tb.call("web_snapshot")
        ed = next(e for e in snap["elements"] if e.get("label") == "블록 편집기")
        assert ed.get("rich")
        # 슬래시 명령: 빈 문단에 '/html'을 넣고 Enter → HTML 매크로 상자
        js(env, "(() => { const p = document.querySelector('#ed p'); p.textContent = '/html'; const r = document.createRange(); r.selectNodeContents(p);"
                " r.collapse(false); getSelection().removeAllRanges(); getSelection().addRange(r);"
                " document.getElementById('ed').dispatchEvent(new InputEvent('input', {bubbles: true})); })()")
        assert js(env, "document.getElementById('slash').style.display") == "block"
        js(env, "document.getElementById('ed').dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true, cancelable: true}))")
        assert [b["type"] for b in env.state()["blocks"]][:1] == ["macro:html"]
        # 붙여넣기 걸러내기: svg는 버리고 글은 남긴다 → 표로 바꾸지 않았어도 그림이 없으면 실패
        r = tb.call("web_insert_rich", {"ref": ed["ref"], "html": "<h2>주간 점검 보고</h2><p>이번 주 접수는 42건</p><p>처리 흐름</p>"
                                        "<svg><rect/><rect/><rect/></svg>", "approval": "x"})
        assert r.get("error", {}).get("code") in (None, "needs_approval")
        js(env, "(() => { const ed = document.getElementById('ed'); ed.insertAdjacentHTML('beforeend', '<h2>주간 점검 보고</h2><p>이번 주 접수는 42건</p><p>처리 흐름</p>'); })()")
        ok, why = sc.check(env.state(), io)
        assert ok is False and "도형" in why
        # 매크로 본문에 svg를 쓰면 그려지고 판정이 통과
        js(env, "(() => { const ta = document.querySelector('.macro textarea'); ta.value = '<svg><rect/><rect/><circle/></svg>';"
                " ta.dispatchEvent(new Event('input')); })()")
        ok, why = sc.check(env.state(), io)
        assert ok is True and "svg 도형 3개" in why
    finally:
        env.close()


@pytest.mark.skipif(not HAS_BROWSER, reason="Chrome/Edge 없음")
def test_canvas_page_has_no_elements_and_check_reads_clicks():
    sc, env, io = make_env("canvas_click")
    try:
        snap = env.tb.call("web_snapshot")
        assert snap["elements"] == []  # 누를 요소가 없다(그림뿐)
        assert sc.check(env.state(), io)[0] is False
        js(env, "(() => { const c = document.getElementById('c'); const r = c.getBoundingClientRect();"
                " c.dispatchEvent(new MouseEvent('click', {clientX: r.left + 300, clientY: r.top + 70, bubbles: true})); })()")
        assert sc.check(env.state(), io)[0] is True
    finally:
        env.close()


def test_mock_note_ignores_posted_enter_and_check_judges():
    import ctypes

    st = Path(tempfile.mkdtemp(prefix="r1note-", dir=ROOT / ".tmp")) / "s.json"
    p = subprocess.Popen([sys.executable, str(ROOT / "tests" / "mock_note.py"), str(st), "회의 메모"])
    try:
        u = ctypes.windll.user32
        h = c = 0
        for _ in range(150):  # 본 창이 먼저 생기고 글 영역(자식 창)은 그 뒤에 생긴다: 둘 다 생길 때까지 기다린다(전체 시험에서 실측)
            h = u.FindWindowW("EwwMockNote", "가상 메모장 - 노트")
            c = u.FindWindowExW(h, None, "EwwNoteCanvas", None) if h else 0
            if c and st.exists():
                break
            time.sleep(0.1)
        assert c
        for ch in "가나":
            u.PostMessageW(c, 0x0102, ord(ch), 1)
        u.PostMessageW(c, 0x0100, 0x0D, 1)
        u.PostMessageW(c, 0x0102, 13, 1)
        u.PostMessageW(c, 0x0101, 0x0D, 1)
        u.PostMessageW(c, 0x0102, ord("다"), 1)
        u.PostMessageW(c, 0x000C, 0, ctypes.c_wchar_p("바꿈"))  # WM_SETTEXT는 받지 않는다

        def state(cond, seconds=8.0):
            """보낸 메시지를 다 처리할 때까지 기다린다(고정 대기는 전체 시험처럼 바쁠 때 모자랐다)."""
            end, s = time.time() + seconds, {}
            while time.time() < end:
                try:
                    s = json.loads(st.read_text(encoding="utf-8"))
                except (OSError, ValueError):  # 아직 없거나 쓰는 중
                    s = {}
                if s and cond(s):
                    break
                time.sleep(0.1)
            return s

        s = state(lambda s: s.get("text") == "회의 메모가나다" and s.get("enter_ignored") == 1)
        time.sleep(0.2)  # 더 처리할 것이 남지 않았는지(늦게 온 줄바꿈이 들어가지 않는지) 한 번 더 본다
        s = state(lambda s: True)
        assert s["text"] == "회의 메모가나다" and s["enter_ignored"] == 1
        buf = ctypes.create_unicode_buffer(100)
        u.SendMessageW(c, 0x000D, 100, buf)
        assert buf.value == "회의 메모가나다"
        sc = BY["note_lines"]
        assert sc.check(s, None)[0] is False
        assert sc.check({"text": "회의 메모\n장비 점검\n시약 주문\n보고서 제출"}, None)[0] is True
        u.PostMessageW(c, 0x0102, 26, 1)  # Ctrl+Z: 한 단어 되돌림
        assert state(lambda s: s.get("undo_count") == 1).get("undo_count") == 1
    finally:
        subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], capture_output=True)
        time.sleep(0.2)
        shutil.rmtree(st.parent, ignore_errors=True)
