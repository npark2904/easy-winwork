"""API 방식 백엔드가 같이 쓰는 작은 HTTP 도구(표준 라이브러리만 사용 — 새 패키지를 설치하지 않는다).

- JSON 한 번 보내고 받기. 429·5xx·연결 오류는 잠깐 쉬고 다시 시도한다.
- 키는 요청 머리글에만 넣고, 오류 메시지·로그에는 절대 넣지 않는다.
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.request


class ApiError(RuntimeError):
    """사용자에게 그대로 보여 줘도 되는 오류 설명(키 값은 들어 있지 않다)."""


def post_json(url: str, headers: dict[str, str], body: dict, timeout: float = 300.0, retries: int = 2,
              sleep=time.sleep) -> dict:
    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    req_headers = {"content-type": "application/json", **headers}
    last = ""
    for attempt in range(retries + 1):
        req = urllib.request.Request(url, data=data, headers=req_headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            raw = ""
            try:
                raw = e.read().decode("utf-8", "replace")
            except Exception:  # noqa: BLE001
                pass
            last = "HTTP %d %s" % (e.code, _api_message(raw))
            if e.code in (429, 500, 502, 503, 504, 529) and attempt < retries:
                sleep(_wait(e, attempt))
                continue
            raise ApiError(_friendly(e.code, last)) from None
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as e:
            last = "연결 실패: %s" % (getattr(e, "reason", None) or type(e).__name__)
            if attempt < retries:
                sleep(1.5 * (attempt + 1))
                continue
            raise ApiError(last) from None
    raise ApiError(last)


def _wait(e: urllib.error.HTTPError, attempt: int) -> float:
    try:
        return min(20.0, float(e.headers.get("retry-after")))
    except (TypeError, ValueError):
        return 2.0 * (attempt + 1)


def _api_message(raw: str) -> str:
    try:
        d = json.loads(raw)
        e = d.get("error", d)
        if isinstance(e, dict):
            return str(e.get("message") or e.get("status") or "")[:300]
    except ValueError:
        pass
    return raw[:200]


def _friendly(code: int, detail: str) -> str:
    hint = {400: "요청 형식 또는 모델 이름을 확인하세요", 401: "API 키가 올바르지 않습니다", 403: "이 키로는 쓸 수 없습니다(권한·지역·결제 확인)",
            404: "모델 이름이 없는 것 같습니다(설정에서 모델을 확인하세요)", 429: "사용 한도에 걸렸습니다. 잠시 뒤 다시 하세요"}.get(code, "")
    return detail + ((" — " + hint) if hint else "")
