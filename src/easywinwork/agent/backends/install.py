"""AI 연결 설치기(N7) 공통 부품: CLI 실행 파일을 앱이 직접 내려받아 검증하고 앱 데이터 폴더에 둔다.

- PowerShell·배치 파일·curl·certutil을 쓰지 않는다(사내 PC에서 막힌 적이 있음). 표준 라이브러리(urllib·hashlib)만 쓴다.
- 설치 위치는 `data/cli/<제공사>/`(앱 폴더 안). PATH나 사용자 폴더를 바꾸지 않는다.
- 받는 동안은 `<이름>.part`에 쓰고, 크기·체크섬이 맞을 때만 제자리로 옮긴다. 실패·취소면 받던 파일을 지운다.
- 제공사별 주소·매니페스트 형식은 `<제공사>_install.py`에만 둔다(이 파일은 제공사를 모른다).
- 보안 장치(프록시 차단·백신·실행 통제)는 우회하지 않는다. 막히면 원인 종류를 돌려주고 화면이 안내한다.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import threading
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Protocol

DATA_ROOT = Path(__file__).resolve().parents[4] / "data"
CHUNK = 1 << 20
DISK_MARGIN = 50 << 20  # 받을 크기 + 50MB 여유가 있어야 시작
DEFAULT_NEED = 500 << 20  # 크기를 모를 때 요구하는 빈 공간
TIMEOUT = 30.0
VERSION_RE = re.compile(r"^\d+\.\d+\.\d+$")

# 실패 원인 종류(화면 안내 문구를 고르는 데 쓴다)
NETWORK = "network"        # 연결 불가·프록시 차단·HTTP 오류
MANIFEST = "manifest"      # 매니페스트 형식이 예상과 다름(제공사가 바꿨을 수 있음)
CHECKSUM = "checksum"      # 크기·체크섬 불일치
DISK = "disk"              # 빈 공간 부족·쓰기 실패
CANCELLED = "cancelled"    # 사용자가 취소
BLOCKED = "blocked"        # 받은 파일을 실행할 수 없음(실행 통제·백신 격리 등)

MESSAGES = {
    NETWORK: "내려받기 서버에 연결하지 못했습니다. 인터넷 연결이나 회사 프록시·방화벽에서 주소가 허용되었는지 확인하세요.",
    MANIFEST: "설치 정보 형식이 예상과 다릅니다. 프로그램을 최신판으로 바꾸거나 수동 설치를 하세요.",
    CHECKSUM: "받은 파일이 공식 파일과 다릅니다(체크섬 불일치). 받은 파일은 지웠습니다. 다시 시도하세요.",
    DISK: "디스크 공간이 부족하거나 설치 폴더에 쓸 수 없습니다.",
    CANCELLED: "설치를 취소했습니다.",
    BLOCKED: "받은 프로그램을 실행할 수 없습니다. 회사 보안 프로그램(실행 통제·백신)이 막았을 수 있습니다. 보안 담당자에게 허용을 요청하세요.",
}


class InstallError(Exception):
    def __init__(self, kind: str, detail: str = ""):
        super().__init__(f"{kind}: {detail}" if detail else kind)
        self.kind = kind
        self.detail = detail

    @property
    def message(self) -> str:
        return MESSAGES.get(self.kind, self.kind)


@dataclass(frozen=True)
class Release:
    version: str
    url: str
    algo: str           # "sha256" | "sha512"
    digest: str         # 16진 문자열
    size: int | None = None


class ProviderInstaller(Protocol):
    provider: str       # 설정 ai_provider 값과 같다(예: "claude_cli")
    exe_name: str       # 설치될 파일 이름(예: "claude.exe")
    hosts: tuple[str, ...]  # 받는 주소의 호스트(보안팀 허용 목록·화면 표시용)

    def release(self) -> Release: ...

    def official_paths(self) -> list[Path]: ...


def install_dir(provider: str, root: Path | None = None) -> Path:
    return (root or DATA_ROOT) / "cli" / provider


def installed_exe(inst: ProviderInstaller, root: Path | None = None) -> Path | None:
    p = install_dir(inst.provider, root) / inst.exe_name
    return p if p.is_file() else None


def find_on_path(exe_name: str) -> Path | None:
    for d in os.environ.get("PATH", "").split(os.pathsep):
        if d and Path(d).is_absolute() and (Path(d) / exe_name).is_file():
            return Path(d) / exe_name
    return None


# ---- 내려받기 ----

def _open(url: str, timeout: float):
    # 시스템 프록시 설정(Windows 레지스트리·환경변수)은 urllib 기본 처리기가 따른다
    req = urllib.request.Request(url, headers={"User-Agent": "EasyWinWork-installer"})
    return urllib.request.urlopen(req, timeout=timeout)  # noqa: S310 (https 주소만 넘어온다)


def get_text(url: str, limit: int = 1 << 20, timeout: float = TIMEOUT) -> str:
    try:
        with _open(url, timeout) as r:
            data = r.read(limit + 1)
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise InstallError(NETWORK, f"{url}: {type(e).__name__}") from e
    if len(data) > limit:
        raise InstallError(MANIFEST, f"{url}: 너무 큼")
    return data.decode("utf-8", errors="replace")


def get_json(url: str, timeout: float = TIMEOUT) -> dict:
    try:
        d = json.loads(get_text(url, timeout=timeout))
    except json.JSONDecodeError as e:
        raise InstallError(MANIFEST, f"{url}: JSON 아님") from e
    if not isinstance(d, dict):
        raise InstallError(MANIFEST, f"{url}: 객체 아님")
    return d


def check_url(url: str, hosts: tuple[str, ...]) -> str:
    """매니페스트가 알려 준 주소가 예상한 호스트의 https인지 확인한다(엉뚱한 곳에서 실행 파일을 받지 않도록).
    시험용 로컬 서버(127.0.0.1)만 http를 허용한다."""
    u = urllib.parse.urlsplit(url)
    host = (u.hostname or "").lower()
    if host not in hosts or (u.scheme != "https" and not (u.scheme == "http" and host == "127.0.0.1")):
        raise InstallError(MANIFEST, f"예상하지 않은 내려받기 주소: {u.scheme}://{host}")
    return url


def download(rel: Release, dest: Path, progress: Callable[[int, int | None], None] | None = None,
             cancel: threading.Event | None = None, timeout: float = TIMEOUT) -> Path:
    """rel.url을 dest로 받는다. 받는 중에 해시를 계산하고, 맞을 때만 dest로 옮긴다. 실패하면 InstallError."""
    if rel.algo not in ("sha256", "sha512") or not re.fullmatch(r"[0-9a-fA-F]+", rel.digest or ""):
        raise InstallError(MANIFEST, "체크섬 없음")
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    h = hashlib.new(rel.algo)
    done = 0
    try:
        try:
            resp = _open(rel.url, timeout)
        except (urllib.error.URLError, OSError, ValueError) as e:
            raise InstallError(NETWORK, f"{type(e).__name__}") from e
        with resp:
            total = rel.size
            if total is None:
                cl = resp.headers.get("Content-Length")
                total = int(cl) if cl and cl.isdigit() else None
            need = (total + DISK_MARGIN) if total else DEFAULT_NEED
            if shutil.disk_usage(dest.parent).free < need:
                raise InstallError(DISK, f"필요 {need >> 20}MB")
            try:
                f = open(part, "wb")
            except OSError as e:
                raise InstallError(DISK, type(e).__name__) from e
            with f:
                while True:
                    if cancel is not None and cancel.is_set():
                        raise InstallError(CANCELLED)
                    try:
                        chunk = resp.read(CHUNK)
                    except (OSError, ValueError) as e:  # 중간 끊김·시간 초과
                        raise InstallError(NETWORK, f"받는 중 끊김: {type(e).__name__}") from e
                    if not chunk:
                        break
                    try:
                        f.write(chunk)
                    except OSError as e:
                        raise InstallError(DISK, type(e).__name__) from e
                    h.update(chunk)
                    done += len(chunk)
                    if total is not None and done > total:
                        raise InstallError(CHECKSUM, "예상보다 큼")
                    if progress:
                        progress(done, total)
        if total is not None and done != total:
            raise InstallError(NETWORK if done < total else CHECKSUM, f"크기 {done}/{total}")
        if h.hexdigest().lower() != rel.digest.lower():
            raise InstallError(CHECKSUM)
        try:
            os.replace(part, dest)
        except OSError as e:  # 실행 중인 같은 파일이 잠겨 있는 경우 등
            raise InstallError(DISK, f"제자리로 옮기지 못함: {type(e).__name__}") from e
    except BaseException:
        try:
            part.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    return dest


def run_version(exe: Path, timeout: float = 60.0) -> str:
    """`<exe> --version`의 첫 줄. 실행이 막히면 BLOCKED."""
    try:
        r = subprocess.run([str(exe), "--version"], capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=timeout, stdin=subprocess.DEVNULL,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.TimeoutExpired) as e:
        raise InstallError(BLOCKED, type(e).__name__) from e
    out = (r.stdout or r.stderr or "").strip().splitlines()
    if r.returncode != 0 or not out:
        raise InstallError(BLOCKED, f"종료 코드 {r.returncode}")
    return out[0][:200]


@dataclass
class InstallResult:
    path: Path
    version: str        # 매니페스트 버전
    reported: str       # 실행 파일이 --version으로 알린 글자


def install(inst: ProviderInstaller, progress: Callable[[int, int | None], None] | None = None,
            cancel: threading.Event | None = None, root: Path | None = None,
            verify: Callable[[Path], str] = run_version) -> InstallResult:
    """제공사 CLI를 내려받아 검증하고 실행되는지까지 확인한다. 실패하면 InstallError(받은 파일은 남기지 않음)."""
    rel = inst.release()
    check_url(rel.url, inst.hosts)
    dest = install_dir(inst.provider, root) / inst.exe_name
    if cancel is not None and cancel.is_set():
        raise InstallError(CANCELLED)
    # 기존 설치본은 새 파일이 검증된 뒤에 덮어쓴다(download가 .part → dest로 옮김)
    download(rel, dest, progress, cancel)
    try:
        os.remove(str(dest) + ":Zone.Identifier")  # Python으로 받으면 보통 없지만 있으면 지운다
    except OSError:
        pass
    try:
        reported = verify(dest)
    except InstallError:
        try:
            dest.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    return InstallResult(dest, rel.version, reported)
