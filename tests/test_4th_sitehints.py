"""4차 F7 알려진 서비스 기본 요령과 2026-12-15 승인 줄이기(web_run 코드 검사)."""

from easywinwork.agent import sitehints
from easywinwork.web.tools import run_sends


def test_detect_confluence_by_title_host_and_path():
    assert sitehints.detect("https://wiki.example.co.kr/pages/viewpage.action?pageId=1", "") == "confluence"
    assert sitehints.detect("https://docs.example.com/x", "회의록 - 팀 공간 - Confluence") == "confluence"
    assert sitehints.detect("https://confluence.example.com/", "") == "confluence"
    assert sitehints.detect("https://acme.atlassian.net/wiki/spaces/TEAM/pages/1", "") == "confluence"
    assert sitehints.detect("https://acme.atlassian.net/jira/software/projects/A", "A - Jira") == ""
    assert sitehints.detect("https://www.google.com/search?q=confluence", "confluence - Google 검색") == ""


def test_render_is_reference_not_order():
    text = sitehints.render(["confluence"])
    assert "참고일 뿐" in text and "마크업" in text and "HTML 매크로" in text
    assert len(sitehints.HINTS["confluence"]) < 900
    assert sitehints.render([]) == ""


class _Web:
    def __init__(self, url, title):
        self.url, self.title = url, title

    def call_tool(self, name, **a):
        assert name == "web_state"
        return {"tab": 1, "tabs": [{"tab": 1, "url": self.url, "title": self.title}]}


def _exec(url, title):
    from test_escalate import IO
    from easywinwork.agent.toolexec import Target, ToolExecutor

    t = Target("위키", _Web(url, title), "d", generic=True)
    t.web = True
    return ToolExecutor([t], IO(0), worker_specs=[])


def test_executor_adds_confluence_hints_once_per_connection():
    ex = _exec("https://wiki.example.com/display/TEAM/Home", "Home - Confluence")
    ex.begin_request(False)
    first = ex.augment_request("이 표를 옮겨 줘")
    assert "[기본 요령" in first and "컨플루언스" in first
    ex.begin_request(False)
    assert "[기본 요령" not in ex.augment_request("계속")  # 대화에 이미 있으면 다시 싣지 않는다


def test_executor_no_hints_for_other_sites():
    ex = _exec("https://example.com/", "Example")
    ex.begin_request(False)
    assert "[기본 요령" not in ex.augment_request("읽어 줘")


def test_web_run_asks_only_for_sending_code():
    assert run_sends("return document.querySelector('h1').innerText") == []
    assert run_sends("document.querySelector('.editor').innerHTML = '<p>a</p>'") == []
    assert run_sends("document.querySelector('#next').click()") == []  # 위험 글자 없는 단추
    assert "폼 제출" in run_sends("document.forms[0].submit()")
    assert "서버 전송" in run_sends("await fetch('/rest/api/content', {method: 'PUT'})")
    assert run_sends("[...document.querySelectorAll('button')].find(b => b.innerText == '게시').click()")
