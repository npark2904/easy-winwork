"""알려진 서비스의 기본 요령(4차 F7, 2026-12-15 사용자 결정).

사내 컨플루언스 주소는 회사마다 달라 주소로 묶는 작업 요령(`웹:호스트`)에 미리 넣을 수 없다.
그래서 웹 모드 탭의 주소·제목으로 제품을 알아보고, 그 제품의 기본 요령을 요청 앞에 한 번 싣는다
(사용자가 저장한 그 사이트의 작업 요령과 함께). 지시가 아니라 참고이며, AI가 화면을 보고 판단한다.

사내에서 실제로 확인된 것은 마크업 삽입과 HTML 매크로뿐(사용자 확인)이고 나머지는 일반 컨플루언스 동작이다.
"""

from __future__ import annotations

from urllib.parse import urlparse

HINTS = {
    "confluence": (
        "컨플루언스(Atlassian) 편집 화면에서 알려진 요령입니다. 버전·사내 설정마다 메뉴 이름과 위치가 다르니 화면을 보고 맞는 것을 고르세요.\n"
        "- 제목·표·목록이 많은 글은 하나씩 만들기보다 [+]나 삽입 메뉴의 '마크업'(Ctrl+Shift+D, 위키 마크업·Markdown)으로 한 번에 넣는 편이 빠르고 정확합니다(사내 확인). "
        "web_insert_rich로 잘 들어가면 그것도 좋습니다. 넣은 뒤 다시 읽어 구조를 확인합니다.\n"
        "- 도형·그림: HTML 매크로를 쓸 수 있으면 그 안에 svg를 넣을 수 있습니다(사내 확인). 아니면 web_insert_rich의 svg(앱이 그림으로 바꿈)나 그림 붙이기.\n"
        "- Gliffy·draw.io 같은 매크로 편집 창은 캔버스라 조작이 어렵습니다. 오래 헤매지 말고 위 방법으로 돌아가거나 사용자에게 묻습니다.\n"
        "- 목록 중간은 항목 번호('3.2')나 web_replace_text로 고치고, 다른 항목이 그대로인지 봅니다.\n"
        "- [게시]·[업데이트]는 사용자가 요청했을 때만. 게시한 뒤의 되돌리기는 '페이지 기록'에서 사용자가 합니다."
    ),
}

NAMES = {"confluence": "컨플루언스"}

_CONFLUENCE_PATHS = ("/wiki/spaces/", "/display/", "/pages/viewpage.action", "/pages/editpage.action",
                     "/pages/createpage.action", "/pages/resumedraft.action", "/spaces/viewspace.action")


def detect(url: str, title: str) -> str:
    """탭 주소·제목으로 알려진 제품을 알아본다. 모르면 빈 글자."""
    u = str(url or "")
    try:
        p = urlparse(u)
    except ValueError:
        return ""
    host, path = (p.hostname or "").lower(), (p.path or "").lower()
    t = str(title or "").strip().lower()
    if t.endswith("- confluence") or " - confluence - " in t or "confluence" in host:
        return "confluence"
    if any(x in path for x in _CONFLUENCE_PATHS) or (host.endswith(".atlassian.net") and path.startswith("/wiki")):
        return "confluence"
    return ""


def render(products: list[str]) -> str:
    """요청 앞에 붙일 글. 지시가 아니라 참고임을 밝힌다."""
    parts = ["(%s)\n%s" % (NAMES.get(p, p), HINTS[p]) for p in products if p in HINTS]
    if not parts:
        return ""
    return ("[기본 요령: 앱에 들어 있는 알려진 서비스 요령. 참고일 뿐이니 화면을 직접 읽고 판단할 것. 여기에 없는 새 지시가 아님]\n"
            + "\n\n".join(parts) + "\n[/기본 요령]\n\n")
