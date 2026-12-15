"""4차 F19: 답변 글의 번호 보기를 단추로 바꾸는 안전망(오인식을 좁게)."""
from easywinwork.app.choices import find_choices


def test_numbered_options_after_a_question_become_choices():
    t = "두 가지 방법이 있습니다.\n\n어느 쪽으로 할까요?\n1. **마크업 삽입**으로 넣기\n2. 캡처해서 붙이기\n3. 그만두기\n\n번호로 답해 주세요."
    assert find_choices(t) == ("어느 쪽으로 할까요?", ["마크업 삽입으로 넣기", "캡처해서 붙이기", "그만두기"])
    assert find_choices("어떤 바이어인가요?\n- ACME APPAREL\n- ACME KIDS") == ("어떤 바이어인가요?", ["ACME APPAREL", "ACME KIDS"])


def test_plain_lists_and_reports_are_not_choices():
    assert find_choices("한 일:\n1. 칸 입력\n2. 등록\n3. 확인") is None  # 물음이 아님
    assert find_choices("어떻게 됐나요? 아래와 같습니다.\n1. 칸 입력\n2. 등록") is None  # 물음표로 끝나지 않음
    assert find_choices("어느 쪽?\n1. 하나") is None  # 보기가 하나
    assert find_choices("고를까요?\n" + "\n".join("%d. 보기" % i for i in range(1, 9))) is None  # 7개 이상
    assert find_choices("어느 쪽일까요?\n1. 하나\n2. 둘\n\n둘 다 해 보았지만 결과가 달라 이유를 길게 설명하면 이렇습니다.") is None  # 목록이 끝에 있지 않음
    assert find_choices("어느 쪽일까요?\n3. 하나\n7. 둘") is None  # 번호가 차례가 아님
    assert find_choices("어느 쪽일까요?\n1. " + "가" * 100 + "\n2. 둘") is None  # 보기가 너무 김


def test_reminder_is_added_once_after_the_screen_turned_text_options_into_buttons():
    from easywinwork.agent import toolexec as TE

    from easywinwork.agent.session import AgentSession

    ex = TE.ToolExecutor([], None, catalogs=AgentSession.catalogs())
    ex.augment_request("처음")  # 첫 요청에는 [사용 중인 창] 줄이 붙는다
    assert ex.augment_request("다음") == "다음"
    ex.remind_ask = True
    assert ex.augment_request("캡처해서 붙이기").endswith(TE.REMIND_ASK)
    assert ex.augment_request("그다음") == "그다음"
