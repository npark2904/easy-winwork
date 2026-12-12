"""전용 브라우저: 앱이 직접 Edge(없으면 Chrome)를 **전용 프로필**로 띄우고 원격 제어 통로(CDP, 이 PC 안 loopback 포트)를 연다.

- 사용자의 평소 브라우저·로그인·확장에는 아무것도 하지 않는다. 전용 프로필(`data/browser-profile`)에 사내 시스템에 한 번 로그인하면
  다음부터 유지된다(같은 PC·같은 사용자).
- 포트는 브라우저가 고르고(`--remote-debugging-port=0`) 프로필 폴더의 `DevToolsActivePort` 파일에 적는다. 외부 접속은 열지 않는다(loopback만).
- 확장·레지스트리·관리자 권한이 필요 없다.
"""
from __future__ import annotations

import json
import subprocess
import urllib.parse
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
CANDIDATES = [
    ("edge", r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
    ("edge", r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"),
    ("chrome", r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
    ("chrome", r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"),
]


class BrowserError(RuntimeError):
    pass


def find_browser(prefer: str | None = None) -> tuple[str, str] | None:
    """(종류, 경로). 기본은 Edge 먼저(Windows에 기본 설치), 없으면 Chrome."""
    items = [c for c in CANDIDATES if Path(c[1]).is_file()]
    if prefer:
        items.sort(key=lambda c: c[0] != prefer)
    return items[0] if items else None


def profile_dir() -> Path:
    return ROOT / "data" / "browser-profile"


def version_info(port: int, timeout: float = 2.0) -> dict | None:
    try:
        with urllib.request.urlopen("http://127.0.0.1:%d/json/version" % port, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except Exception:  # noqa: BLE001
        return None


def running_port(profile: Path) -> int | None:
    """이 프로필로 이미 떠 있는 전용 브라우저의 포트(응답하면). 없으면 None."""
    f = profile / "DevToolsActivePort"
    try:
        port = int(f.read_text(encoding="utf-8").split()[0])
    except (OSError, ValueError, IndexError):
        return None
    return port if version_info(port) else None


def launch(url: str | None = None, profile: Path | None = None, prefer: str | None = None, headless: bool = False,
           wait: float = 25.0, exe: str | None = None, extra_args: list[str] | None = None) -> dict:
    """전용 브라우저를 띄우거나(이미 떠 있으면 재사용) 포트를 돌려준다: {"port", "kind", "reused", "browser"}.

    url이 있으면 새 탭으로 연다. 사용자가 브라우저 창을 닫았다면 새로 띄운다.
    """
    prof = Path(profile or profile_dir())
    prof.mkdir(parents=True, exist_ok=True)
    kind = prefer or "edge"
    port = running_port(prof)
    if port:
        if url:
            try:
                req = urllib.request.Request("http://127.0.0.1:%d/json/new?%s" % (port, urllib.parse.quote(url, safe=":/?&=#%")), method="PUT")
                urllib.request.urlopen(req, timeout=5).close()
            except Exception:  # noqa: BLE001
                pass
        v = version_info(port) or {}
        return {"port": port, "kind": "edge" if "Edg" in v.get("Browser", "") else "chrome", "reused": True,
                "browser": v.get("Browser", "")}
    found = (kind, exe) if exe else find_browser(prefer)
    if not found:
        raise BrowserError("Edge 또는 Chrome을 찾지 못했습니다. 설치돼 있는지 확인하세요.")
    kind, path = found
    try:
        (prof / "DevToolsActivePort").unlink()
    except OSError:
        pass
    args = [path, "--remote-debugging-port=0", "--user-data-dir=" + str(prof), "--no-first-run", "--no-default-browser-check",
            "--disable-session-crashed-bubble", "--disable-sync", "--disable-features=msEdgeSyncConfirmation,msEdgeSyncPromo"]
    if headless:
        args.append("--headless=new")
    args += list(extra_args or [])
    args.append(url or "about:blank")
    subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     creationflags=getattr(subprocess, "DETACHED_PROCESS", 0))
    end = time.time() + wait
    while time.time() < end:
        time.sleep(0.3)
        p = running_port(prof)
        if p:
            v = version_info(p) or {}
            return {"port": p, "kind": kind, "reused": False, "browser": v.get("Browser", "")}
    raise BrowserError("브라우저를 띄웠지만 원격 제어 통로가 열리지 않았습니다(사내 정책이 막았을 수 있음).")


def close(port: int) -> bool:
    """전용 브라우저 종료(Browser.close). 사용자가 직접 닫아도 된다."""
    from .cdp import browser_command

    try:
        browser_command(port, "Browser.close")
        return True
    except Exception:  # noqa: BLE001
        return False
