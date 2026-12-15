"""4차 F17(프로그램별 가이드)·F18(창 칩 프로그램 정보)."""
from easywinwork.app.progdesc import describe
from easywinwork.knowledge.rules import RuleStore


def test_program_list_records_use_and_merges_guides(tmp_path):
    rs = RuleStore(tmp_path / "rules.json")
    rs.touch_program("Notepad", "program")
    rs.touch_program("웹:wiki.example.test", "web")
    rs.touch_program("Notepad", "program")  # 같은 날 두 번은 한 줄
    rs.add("howto", [], note="- 모두 바꾸기: Ctrl+H → 결과 확인", app="VSCode", by="user")
    rs.add("howto", [], note="- 표 넣기: 마크업 삽입 → 미리보기", app="웹:wiki.example.test", by="user")
    progs = {p["app"]: p for p in rs.programs()}
    assert set(progs) == {"Notepad", "웹:wiki.example.test", "VSCode"}
    assert progs["웹:wiki.example.test"]["guides"] == 1 and progs["웹:wiki.example.test"]["kindLabel"] == "웹 사이트"
    assert progs["VSCode"]["last"] == "" and progs["Notepad"]["guides"] == 0
    assert "제목" not in (tmp_path / "programs.json").read_text(encoding="utf-8")


def test_user_edit_of_ai_guide_becomes_users(tmp_path):
    rs = RuleStore(tmp_path / "rules.json")
    r = rs.add("howto", [], note="- 저장: Ctrl+S → 제목 별표 사라짐", app="Notepad", by="ai_approved")
    rs.update(r.id, "howto", [], note="- 저장: Ctrl+S → 제목의 * 사라짐", by="user")
    got = rs.all()[0]
    assert got.source["by"] == "user" and got.app == "Notepad" and "*" in got.note


def test_excel_and_office_windows_get_guides_and_are_recorded(tmp_path):
    from easywinwork.agent import toolexec as TE
    from easywinwork.agent.session import AgentSession

    rs = RuleStore(tmp_path / "rules.json")
    rs.add("howto", [], note="- 피벗: 삽입 → 피벗 테이블 → 범위 확인", app="EXCEL", by="user")

    class C:
        def call_tool(self, name, **a):
            return {"ok": True}

        def request(self, m, **p):
            return {}

    ex = TE.ToolExecutor([TE.Target("엑셀", C(), "엑셀 통합 문서 '가상.xlsx'", generic=True, excel=True, program="excel")], None,
                         catalogs=AgentSession.catalogs())
    ex.rules = rs
    text = ex.augment_request("피벗 만들어 줘")
    assert "피벗 테이블" in text
    assert [p["app"] for p in rs.programs() if p["last"]] == ["excel"] and rs.programs()[0]["kindLabel"] == "엑셀"
    assert ex.suggest_howto is True


def test_program_info_explains_vision_with_reasons():
    st = {"adapter": "화면(비전) (주 방식 정확도: 낮음)", "class": "ThunderRT6FormDC", "controls": {"std": 0, "custom": 14, "edits": 0},
          "adapters": [{"adapter": "office_com", "status": "n/a", "accuracy": "-", "reason": "Office 프로그램이 아닙니다."},
                       {"adapter": "win32", "status": "unavailable", "accuracy": "-", "reason": "읽고 쓸 수 있는 표준 컨트롤이 없습니다(자식 창 14개)."},
                       {"adapter": "uia", "status": "unavailable", "accuracy": "-", "reason": "접근성 요소가 거의 없습니다(2개)."},
                       {"adapter": "vision", "status": "ready", "accuracy": "낮음", "reason": "화면 캡처를 AI가 읽고 좌표로 조작합니다."}]}
    d = describe("generic", "가상업무", st)
    rows = dict(d["rows"])
    assert d["visionOnly"] and rows["조작 방식"] == "화면 보고 좌표 클릭(비전)" and rows["정확도"] == "낮음"
    assert rows["만든 방식"].startswith("자체 그림 화면")
    assert any("표준 컨트롤이 없습니다" in r for r in d["reasons"]) and any("ThunderRT6FormDC" in r for r in d["reasons"])
    assert not any("Office 프로그램이 아닙니다" in r for r in d["reasons"])  # 해당 없음은 빼고
    w = dict(describe("generic", "메모장", {"class": "Notepad", "controls": {"std": 3, "custom": 0}, "adapters": [
        {"adapter": "win32", "status": "ready", "accuracy": "높음", "reason": "표준 컨트롤 3개"},
        {"adapter": "uia", "status": "ready", "accuracy": "보통", "reason": "요소 40개"},
        {"adapter": "vision", "status": "ready", "accuracy": "낮음", "reason": "항상 가능"}]})["rows"])
    assert w["조작 방식"] == "창 메시지(표준 컨트롤) + 화면 보고 좌표 클릭(비전)" and w["정확도"] == "높음"
    assert dict(describe("web", "Chrome")["rows"])["조작 방식"].startswith("웹 요소")
    assert dict(describe("excel", "excel")["rows"])["정확도"] == "높음"
