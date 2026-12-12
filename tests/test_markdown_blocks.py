"""마크다운 블록 나누기 시험(스트리밍 중 미완성 블록 처리 포함)."""
from easywinwork.agent.markdown_blocks import split_blocks


def types(text, final=True):
    return [b.type for b in split_blocks(text, final)]


def test_basic_blocks():
    md = "# 제목\n\n문단 한 줄\n계속\n\n- 가\n- 나\n\n> 인용\n\n---\n\n```py\nprint(1)\n```\n"
    assert types(md) == ["heading", "para", "list", "quote", "hr", "code"]
    code = split_blocks(md)[-1]
    assert code.text == "print(1)" and code.lang == "py" and code.complete


def test_table_parsed_into_rows():
    md = "| 칸 | 값 |\n|---|---|\n| Style No | TEST-001 |\n| 일자 | 비어 있음 |\n"
    b = split_blocks(md)[0]
    assert b.type == "table"
    assert b.rows == [["칸", "값"], ["Style No", "TEST-001"], ["일자", "비어 있음"]]


def test_streaming_unclosed_code_is_raw_then_code():
    part = "설명입니다.\n\n```\nset_field(a)\nset_f"
    bs = split_blocks(part, final=False)
    assert [b.type for b in bs] == ["para", "raw"] and not bs[-1].complete
    assert split_blocks(part + "ield(b)\n```", final=False)[-1].type == "code"
    # 말이 끝났는데 안 닫혔다면 코드로 처리
    assert split_blocks(part, final=True)[-1].type == "code"


def test_streaming_trailing_table_is_raw_until_final():
    md = "앞 문단\n\n| a | b |\n|---|---|\n| 1 | 2 |"
    assert types(md, final=False) == ["para", "raw"]
    assert types(md, final=True) == ["para", "table"]
    # 표 뒤에 문단이 이어지면 표는 완성
    assert types(md + "\n\n다음 문단", final=False) == ["para", "table", "para"]


def test_list_with_indent_and_paragraph_interrupted_by_list():
    assert types("항목들:\n- 하나\n- 둘") == ["para", "list"]
    assert types("- a\n  - 안쪽\n- b") == ["list"]


def test_empty_and_crlf():
    assert split_blocks("") == []
    assert types("a\r\n\r\nb") == ["para", "para"]


def test_table_pads_short_rows():
    md = "|a|b|c|\n|-|-|-|\n|1|2|\n"
    assert split_blocks(md)[0].rows[1] == ["1", "2", ""]
