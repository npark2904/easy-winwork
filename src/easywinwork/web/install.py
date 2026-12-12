"""웹 확장용 Native Messaging 호스트 등록(사용자 단위, 관리자 권한 불필요).

    python -m easywinwork.web.install --install [--browser chrome|edge|both]
    python -m easywinwork.web.install --status
    python -m easywinwork.web.install --uninstall

하는 일: ① `data/web/native_host/` 에 호스트 실행 파일(bat)과 호스트 매니페스트(JSON)를 만든다.
② 현재 사용자 레지스트리(HKCU\\Software\\<브라우저>\\NativeMessagingHosts\\com.easywinwork.host)에 매니페스트 경로를 적는다.
HKLM(전체 사용자)에는 쓰지 않는다. 확장은 **이 매니페스트에 적힌 확장 ID만** 호스트를 부를 수 있다(allowed_origins).
확장 자체의 설치(압축 해제된 확장 로드 또는 사내 배포)는 사용자·관리자가 브라우저에서 한다(doc/WEB_EXTENSION.md).
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import sys
from pathlib import Path

from .protocol import HOST_NAME

ROOT = Path(__file__).resolve().parents[3]
EXT_DIR = ROOT / "webext"
REG_PATHS = {"chrome": r"Software\Google\Chrome\NativeMessagingHosts\\" + HOST_NAME,
             "edge": r"Software\Microsoft\Edge\NativeMessagingHosts\\" + HOST_NAME}


def extension_id(manifest_key_b64: str) -> str:
    """manifest.json의 key(공개 키)에서 Chrome이 정하는 확장 ID를 계산한다."""
    h = hashlib.sha256(base64.b64decode(manifest_key_b64)).hexdigest()[:32]
    return "".join(chr(ord("a") + int(c, 16)) for c in h)


def current_extension_id(ext_dir: Path = EXT_DIR) -> str:
    m = json.loads((ext_dir / "manifest.json").read_text(encoding="utf-8"))
    return extension_id(m["key"])


def host_manifest(host_path: Path, ext_id: str) -> dict:
    return {"name": HOST_NAME, "description": "EasyWinWork 웹 어댑터 호스트", "path": str(host_path), "type": "stdio",
            "allowed_origins": ["chrome-extension://%s/" % ext_id]}


def host_bat(python_exe: Path, root: Path = ROOT) -> str:
    # 호스트가 쓰는 폴더(data/web)는 코드 위치 기준으로 정해지므로 작업 폴더만 맞춰 준다
    return '@echo off\r\ncd /d "%s"\r\n"%s" -m easywinwork.web.host\r\n' % (root, python_exe)


def write_host_files(directory: Path | None = None, python_exe: Path | None = None, ext_id: str | None = None) -> Path:
    d = Path(directory or ROOT / "data" / "web" / "native_host")
    d.mkdir(parents=True, exist_ok=True)
    py = Path(python_exe or sys.executable)
    bat = d / "eww_host.bat"
    bat.write_bytes(host_bat(py).encode("utf-8"))
    mf = d / (HOST_NAME + ".json")
    mf.write_text(json.dumps(host_manifest(bat, ext_id or current_extension_id()), ensure_ascii=False, indent=2), encoding="utf-8")
    return mf


def _winreg(winreg=None):
    if winreg is not None:
        return winreg
    import winreg as w  # Windows 전용
    return w


def register(manifest: Path, browsers=("chrome", "edge"), winreg=None) -> list[str]:
    w = _winreg(winreg)
    done = []
    for b in browsers:
        key = w.CreateKeyEx(w.HKEY_CURRENT_USER, REG_PATHS[b], 0, w.KEY_SET_VALUE)
        try:
            w.SetValueEx(key, "", 0, w.REG_SZ, str(manifest))
        finally:
            w.CloseKey(key)
        done.append(b)
    return done


def unregister(browsers=("chrome", "edge"), winreg=None) -> list[str]:
    w = _winreg(winreg)
    done = []
    for b in browsers:
        try:
            w.DeleteKey(w.HKEY_CURRENT_USER, REG_PATHS[b])
            done.append(b)
        except OSError:
            pass
    return done


def status(winreg=None) -> dict:
    w = _winreg(winreg)
    out = {}
    for b, path in REG_PATHS.items():
        try:
            key = w.OpenKey(w.HKEY_CURRENT_USER, path)
            try:
                out[b] = w.QueryValueEx(key, "")[0]
            finally:
                w.CloseKey(key)
        except OSError:
            out[b] = None
    return out


def main(argv=None) -> int:
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8")
        except Exception:  # noqa: BLE001
            pass
    ap = argparse.ArgumentParser(prog="easywinwork.web.install")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--install", action="store_true")
    g.add_argument("--uninstall", action="store_true")
    g.add_argument("--status", action="store_true")
    ap.add_argument("--browser", choices=["chrome", "edge", "both"], default="both")
    a = ap.parse_args(argv)
    browsers = ("chrome", "edge") if a.browser == "both" else (a.browser,)
    if a.status:
        for b, v in status().items():
            print("%s: %s" % (b, v or "등록 안 됨"))
        print("확장 ID:", current_extension_id())
        return 0
    if a.uninstall:
        print("등록 해제:", ", ".join(unregister(browsers)) or "(없음)")
        return 0
    mf = write_host_files()
    print("호스트 파일:", mf)
    print("등록(현재 사용자):", ", ".join(register(mf, browsers)))
    print("확장 ID:", current_extension_id())
    print("다음: 브라우저에서 확장을 설치하세요(doc/WEB_EXTENSION.md).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
