"""원/달러 환율 가져오기(사용 통계의 원화 환산용). 개인 정보는 보내지 않는다.

출처: api.frankfurter.app(유럽중앙은행 고시 환율, 키 없음). 못 가져오면 None을 돌려주고 호출한 쪽이 지난 값을 쓴다.
"""
from __future__ import annotations

import json
import urllib.request

URL = "https://api.frankfurter.app/latest?from=USD&to=KRW"


def fetch_usd_krw(timeout: float = 6.0) -> int | None:
    try:
        req = urllib.request.Request(URL, headers={"User-Agent": "EasyWinWork"})
        with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310 - 고정 https 주소
            rate = float(json.load(r)["rates"]["KRW"])
    except Exception:  # noqa: BLE001 - 사내망 차단 등: 지난 값을 그대로 쓴다
        return None
    return int(round(rate)) if 500 <= rate <= 3000 else None
