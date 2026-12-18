"""결제·구매·주문 단추 글 판정. 이런 단추는 누르면 돈이 나가므로 승인을 매번 사용자에게 받는다(자동 모드에서도 판단 AI에 넘기지 않음).

- 한글은 글자 포함(결제·구매·주문). '결재'(전자결재)는 다른 글자라 걸리지 않는다.
- 영어는 **낱말 단위**로 본다: pay·payment·checkout·purchase·buy·order(단수)·place order. payload·company·happy·buyer·orders(목록)는 걸리지 않는다.
- '조회성' 글(내역·조회·목록·보기·상세·history·status·details·tracking …)이 함께 있으면 읽기 링크라 묻지 않는다. 단추의 동작 글(결제하기·주문하기·Place order·Pay now)은 묻는다.
"""
from __future__ import annotations

import re

_PAY_KO = re.compile(r"결제|구매|주문")
_PAY_EN = re.compile(r"(?<![a-z0-9])(pay|payment|checkout|check\s*out|purchase|buy|order)(?![a-z0-9])", re.I)
_LOOKUP_KO = re.compile(r"내역|조회|목록|리스트|이력|현황|상세|영수증|보기|확인서|안내|방법|수단\s*관리|설정")
_LOOKUP_EN = re.compile(r"(?<![a-z0-9])(history|status|details?|list|view|track(ing)?|summary|receipts?|invoices?|settings?|methods?|help|faq|order\s+by|sort)(?![a-z0-9])", re.I)


def is_pay_button(text: str) -> bool:
    t = " ".join(str(text or "").split())
    if not t:
        return False
    hit = bool(_PAY_KO.search(t) or _PAY_EN.search(t))
    if not hit:
        return False
    return not (_LOOKUP_KO.search(t) or _LOOKUP_EN.search(t))
