"""테스트 사용 후 불편 사항 수정: 창 이름 규칙, CLI 터미널 창 숨김(CREATE_NO_WINDOW)."""
import asyncio
import subprocess

import pytest

from easywinwork.agent.session import AgentSession


@pytest.mark.parametrize("title,program,want", [
    ("시험관리 - 접수", "fiti", "시험관리 - 접수 — fiti"),
    ("", "fiti", "fiti"),                                   # 제목이 없으면 프로그램 이름만
    ("Fiti 시험관리", "fiti", "Fiti 시험관리"),               # 제목에 프로그램 이름이 이미 있으면 제목만
    ("메모장", None, "메모장"),
    ("", None, "프로그램"),
    ("  여러   칸    공백  ", "x", "여러 칸 공백 — x"),         # 공백 정리
    ("가" * 40, "p", "가" * 27 + "… — p"),                    # 긴 제목은 줄인다
])
def test_display_name(title, program, want):
    assert AgentSession.display_name(title, program) == want


def test_names_stay_unique():
    s = AgentSession.__new__(AgentSession)
    s.targets = []
    from easywinwork.agent.toolexec import Target
    s.targets.append(Target("메모장 — notepad", None))
    assert s.unique_name("메모장 — notepad") == "메모장 — notepad 2"


def test_cli_children_get_no_console_window(monkeypatch):
    """콘솔 없는 pythonw로 뜬 앱이 Claude CLI를 띄울 때 새 터미널 창이 안 생기도록 creationflags가 붙는다."""
    import anyio

    from easywinwork.agent.backends import claude_cli as cc

    seen = {}

    async def fake_open_process(*a, **kw):
        seen.update(kw)
        return "proc"

    monkeypatch.setattr(anyio, "open_process", fake_open_process)
    monkeypatch.setattr(cc, "_NO_WINDOW_DONE", False)
    cc.hide_child_consoles()
    cc.hide_child_consoles()  # 두 번 불러도 포장은 한 겹
    assert asyncio.run(anyio.open_process(["x"], stdin=-1)) == "proc"
    assert seen["creationflags"] & subprocess.CREATE_NO_WINDOW
    seen.clear()
    asyncio.run(anyio.open_process(["x"], creationflags=0x200))  # 이미 있는 플래그는 보존
    assert seen["creationflags"] == 0x200 | subprocess.CREATE_NO_WINDOW
