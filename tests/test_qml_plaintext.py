"""화면 글 부품은 글자 그대로만 그린다(5차 G1). 명세: doc/specs/chat-ui.md.

형식을 정하지 않은 `Text`·`Label`은 글 안의 `<img src=주소>`를 HTML로 해석해 **앱이 스스로 그 주소로 요청을 보낸다**
(승인 카드가 뜨는 순간, 승인 전에). 그래서 QML의 모든 글 부품이 `textFormat: Text.PlainText`인지 여기서 지킨다.
마크다운으로 그리는 곳은 AI 답 글과 표 칸 두 곳뿐이고, 그 글은 `safe_inline`을 거친다.
"""
from __future__ import annotations

import re
from pathlib import Path

from easywinwork.agent.markdown_blocks import ZW, safe_inline, split_blocks

QML = Path(__file__).resolve().parents[1] / "src" / "easywinwork" / "app" / "qml"
OPEN = re.compile(r"(?<![\w.])(Text|Label)(\s*)\{")
MARKDOWN_OK = {"AiMessage.qml", "TableBlock.qml"}  # 마크다운으로 그리는 TextEdit(글은 safe_inline을 거친다)
STATIC_MENU_OK = {"WindowBar.qml"}  # MenuItem의 글이 고정 글뿐인 파일(바깥에서 온 글을 넣지 않는다)


def _mask(src: str) -> str:
    """문자열과 주석 안의 글자를 공백으로 바꾼 사본(길이는 같다)."""
    out, i, n = list(src), 0, len(src)
    while i < n:
        c = src[i]
        if c in "\"'`":
            j = i + 1
            while j < n and src[j] != c:
                j += 2 if src[j] == "\\" else 1
            for k in range(i + 1, min(j, n)):
                if out[k] != "\n":
                    out[k] = " "
            i = j + 1
        elif src.startswith("//", i):
            j = src.find("\n", i)
            j = n if j < 0 else j
            for k in range(i, j):
                out[k] = " "
            i = j
        elif src.startswith("/*", i):
            j = src.find("*/", i)
            j = n if j < 0 else j + 2
            for k in range(i, j):
                if out[k] != "\n":
                    out[k] = " "
            i = j
        else:
            i += 1
    return "".join(out)


def _blocks(src: str):
    m = _mask(src)
    for hit in OPEN.finditer(m):
        a = hit.end() - 1
        depth, j, top = 0, a, []
        while j < len(m):
            ch = m[j]
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    break
            if depth == 1 and ch not in "{}":
                top.append(ch)
            j += 1
        yield hit.group(1), src.count("\n", 0, a) + 1, "".join(top)


def test_every_text_and_label_is_plain_text():
    bad, total = [], 0
    for f in sorted(QML.glob("*.qml")):
        for name, line, top in _blocks(f.read_text(encoding="utf-8")):
            total += 1
            m = re.search(r"textFormat\s*:\s*([\w.]+)", top)
            if not m or m.group(1) != "Text.PlainText":
                bad.append("%s:%d %s (%s)" % (f.name, line, name, m.group(1) if m else "형식 없음"))
    assert total > 150, total
    assert not bad, ("글 부품은 textFormat: Text.PlainText여야 합니다(바깥에서 온 글이 HTML로 해석되면 앱이 스스로 요청을 보냅니다):\n"
                     + "\n".join(bad))


def test_rich_formats_only_where_text_is_sanitized():
    bad = []
    for f in sorted(QML.glob("*.qml")):
        src = _mask(f.read_text(encoding="utf-8"))
        for m in re.finditer(r"textFormat\s*:\s*([\w.]+)", src):
            v = m.group(1)
            if v == "Text.PlainText" or v == "TextEdit.PlainText":
                continue
            if v == "TextEdit.MarkdownText" and f.name in MARKDOWN_OK:
                continue
            bad.append("%s: %s" % (f.name, v))
        if re.search(r"(?<![\w.])(MenuItem|Action)\s*\{", src) and f.name not in STATIC_MENU_OK:
            bad.append("%s: MenuItem/Action(글이 고정인지 확인하고 STATIC_MENU_OK에 더할 것)" % f.name)
    assert not bad, "\n".join(bad)


def test_tooltips_are_plain_text():
    main = (QML / "Main.qml").read_text(encoding="utf-8")
    assert "inputBar.ToolTip.toolTip" in main and "tip.contentItem.textFormat = Text.PlainText" in main
    for f in sorted(QML.glob("*.qml")):  # 따로 만든 ToolTip 부품은 없다(붙임 속성의 공용 툴팁 하나만 쓴다)
        assert not re.search(r"(?<![\w.])ToolTip\s*\{", _mask(f.read_text(encoding="utf-8"))), f.name


def test_safe_inline_turns_images_into_links_and_tags_into_text():
    assert safe_inline("![도표](http://a/b.png) 끝") == "[그림: 도표](http://a/b.png) 끝"
    assert safe_inline("![](http://a/b.png)") == "[그림](http://a/b.png)"
    assert safe_inline("![ref][1]") == "[그림: ref][1]"
    assert safe_inline('글 <img src="http://a/b"> 뒤') == '글 <' + ZW + 'img src="http://a/b"> 뒤'
    assert safe_inline("<b>굵게</b>") == "<" + ZW + "b>굵게<" + ZW + "/b>"
    assert safe_inline("<!-- 주석 -->") == "<" + ZW + "!-- 주석 -->"
    assert safe_inline("a < b, 3 <= 4") == "a < b, 3 <= 4"  # 태그 꼴이 아니면 그대로
    assert safe_inline("<https://example.com>") == "<https://example.com>"  # 자동 링크는 둔다(누르면 확인 창)
    # 코드 표시 안도 똑같이 끊는다(보이는 글은 같다). 경계를 따로 따지면 화면 부품과 어긋난 틈으로 그림이 살아남는다
    assert safe_inline("`<img src=x>` 와 ``![a](b)``").replace(ZW, "") == "`<img src=x>` 와 ``[그림: a](b)``"
    assert "![" not in safe_inline("!![a](http://x/y.png) ![a\nb](http://x/z.png)")
    assert safe_inline("보통 글 **굵게** [링크](https://example.com)") == "보통 글 **굵게** [링크](https://example.com)"


def test_blocks_drawn_as_markdown_are_sanitized_but_code_is_kept():
    md = ("# 제목 <img src=h>\n\n문단 ![p](http://x/p.png)\n\n- 항목 <b>x</b>\n\n> 인용 ![q](http://x/q.png)\n\n"
          "| a | b |\n|---|---|\n| ![c](http://x/c.png) | <img src=z> |\n\n```html\n<img src=keep>\n```\n")
    blocks = {b.type: b for b in split_blocks(md)}
    assert "<img" not in blocks["heading"].text and "<" + ZW + "img" in blocks["heading"].text
    assert blocks["para"].text == "문단 [그림: p](http://x/p.png)"
    assert "<" + ZW + "b>" in blocks["list"].text
    assert "[그림: q]" in blocks["quote"].text
    assert blocks["table"].rows[1] == ["[그림: c](http://x/c.png)", "<" + ZW + "img src=z>"]
    assert blocks["code"].text == "<img src=keep>"  # 코드 블록은 화면이 글자 그대로 그린다
    raw = split_blocks("```\n<img src=still-typing>", final=False)[0]
    assert raw.type == "raw" and "<img src=still-typing>" in raw.text


HOSTILE_MD = {  # 독립 검토에서 그림이 살아남았던 모양들(주소는 아무도 듣지 않는 곳)
    "반듯한 그림": "![a](%(u)s)",
    "느낌표 둘": "!![a](%(u)s)",
    "이름 안의 코드 표시": "![a `c` b](%(u)s)",
    "이름 안의 줄바꿈": "![a\nb](%(u)s)",
    "그림 안의 그림": "![a ![b](%(u)s) c](%(u)s)",
    "막은 역따옴표 + 그림": "\\`![a](%(u)s)\\`",
    "막은 역따옴표 + 태그": "\\`<img src=\"%(u)s\"/>\\`",
    "목록에 걸친 코드 표시": "- a ` b\n- <img src=\"%(u)s\"/> ` c",
    "인용에 걸친 코드 표시": "> a ` b\n>\n> <img src=\"%(u)s\"/> ` c",
    "닫힌 태그": "<img src=\"%(u)s\"/>",
    "참조 그림": "![a][r]\n\n[r]: %(u)s",
    "서버의 파일": "![a](file://198.51.100.7/share/x.png)",
    "표 칸": "| a |\n|---|\n| ![c](%(u)s) <img src=\"%(u)s\"/> |",
}


def _doc_images(md: str) -> int:
    """화면 부품(Qt)이 이 마크다운을 그릴 때 생기는 그림 수."""
    import os

    from PySide6.QtGui import QGuiApplication, QTextDocument
    from PySide6.QtWidgets import QApplication

    if QGuiApplication.instance() is None:
        # 위젯도 되는 QApplication으로 만들고, 화면 없음 설정은 만드는 동안만 둔다: 위젯 없는 QGuiApplication이 남거나 설정이 남으면
        # 뒤의 시험(창 고르기 위젯, 진짜 창이 필요한 모의 폼·화면 시험)이 프로세스째 끝나거나 창이 뜨지 않는다(전체 시험에서 실측)
        had = os.environ.get("QT_QPA_PLATFORM")
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        try:
            QApplication([])
        finally:
            if had is None:
                os.environ.pop("QT_QPA_PLATFORM", None)
    doc = QTextDocument()
    doc.setMarkdown(md)
    n, block = 0, doc.begin()
    while block.isValid():
        it = block.begin()
        while not it.atEnd():
            frag = it.fragment()
            if frag.isValid() and frag.charFormat().isImageFormat():
                n += 1
            it += 1
        block = block.next()
    return n


def test_no_hostile_markdown_becomes_a_picture_when_the_screen_draws_it():
    for name, src in HOSTILE_MD.items():
        md = src % {"u": "http://127.0.0.1:9/x.png"}
        if name != "표 칸":
            assert _doc_images(md) >= 1, name  # 거르지 않으면 실제로 그림이 된다(이 시험이 살아 있다는 증거)
        for b in split_blocks(md):
            texts = [b.text] if b.type != "table" else [c for row in b.rows for c in row]
            for t in texts:
                assert _doc_images(t) == 0, "%s: %r" % (name, t)


def test_filter_keeps_what_the_reader_sees():
    shown = safe_inline("a `<b>` ![x](http://x/y.png) 4-space:\n    <tag>")
    assert shown.replace(ZW, "") == "a `<b>` [그림: x](http://x/y.png) 4-space:\n    <tag>"
    assert "&lt;" not in shown  # 코드 안에서 `&lt;`가 글자 그대로 보이던 문제(검토 지적)를 만들지 않는다
