"""AI 연결 설치기(N7): 가짜 로컬 HTTP 서버로 내려받기·검증·실패 처리와 CLI 찾는 순서를 시험한다(실제 인터넷 안 씀)."""
from __future__ import annotations

import hashlib
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import claude_agent_sdk
import pytest

from easywinwork.agent.backends import claude_cli as C
from easywinwork.agent.backends import install as I
from easywinwork.agent.backends.antigravity_install import AntigravityInstaller
from easywinwork.agent.backends.claude_install import ClaudeInstaller
from easywinwork.agent.backends.claude_install import tested_version as pinned_version

PAYLOAD = b"MZ" + bytes(range(256)) * 9000  # 약 2.3MB(여러 덩어리로 받게)
LOCAL = ("127.0.0.1",)


class Server:
    """경로 → (본문, 옵션). 옵션 cut=True면 Content-Length는 전체로 알리고 절반만 보낸 뒤 끊는다."""

    def __init__(self):
        self.routes: dict[str, tuple[bytes, dict]] = {}
        self.hits: list[str] = []
        routes, hits = self.routes, self.hits

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                hits.append(self.path)
                if self.path not in routes:
                    self.send_error(404)
                    return
                body, opt = routes[self.path]
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                if opt.get("cut"):
                    self.wfile.write(body[: len(body) // 2])
                    self.wfile.flush()
                    self.close_connection = True
                    return
                self.wfile.write(body)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.base = "http://127.0.0.1:%d" % self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def add(self, path: str, body: bytes | dict, **opt):
        self.routes[path] = (json.dumps(body).encode() if isinstance(body, dict) else body, opt)


@pytest.fixture
def srv():
    s = Server()
    yield s
    s.httpd.shutdown()


def _claude(srv, payload=PAYLOAD, digest=None, size=None, **opt):
    v = "2.1.345"
    srv.add(f"/{v}/manifest.json", {"version": v, "platforms": {"win32-x64": {
        "checksum": digest or hashlib.sha256(payload).hexdigest(), "size": len(payload) if size is None else size}}})
    srv.add(f"/{v}/win32-x64/claude.exe", payload, **opt)
    return ClaudeInstaller(base=srv.base, version=v, hosts=LOCAL)


@pytest.fixture(autouse=True)
def x64(monkeypatch):
    monkeypatch.setenv("PROCESSOR_ARCHITECTURE", "AMD64")
    monkeypatch.delenv("PROCESSOR_ARCHITEW6432", raising=False)


def ok(_p):
    return "2.1.345 (Claude Code)"


def test_claude_install_ok_with_progress(srv, tmp_path):
    seen = []
    r = I.install(_claude(srv), progress=lambda d, t: seen.append((d, t)), root=tmp_path, verify=ok)
    assert r.path == tmp_path / "cli" / "claude_cli" / "claude.exe"
    assert r.path.read_bytes() == PAYLOAD and r.version == "2.1.345" and r.reported.startswith("2.1.345")
    assert seen[-1] == (len(PAYLOAD), len(PAYLOAD)) and len(seen) >= 2
    assert not list(r.path.parent.glob("*.part"))


def test_checksum_mismatch_leaves_nothing(srv, tmp_path):
    with pytest.raises(I.InstallError) as e:
        I.install(_claude(srv, digest="0" * 64), root=tmp_path, verify=ok)
    assert e.value.kind == I.CHECKSUM
    assert not any((tmp_path / "cli" / "claude_cli").iterdir())


def test_size_larger_than_manifest_is_rejected(srv, tmp_path):
    with pytest.raises(I.InstallError) as e:
        I.install(_claude(srv, size=100), root=tmp_path, verify=ok)
    assert e.value.kind == I.CHECKSUM


def test_connection_cut_midway(srv, tmp_path):
    with pytest.raises(I.InstallError) as e:
        I.install(_claude(srv, cut=True), root=tmp_path, verify=ok)
    assert e.value.kind == I.NETWORK
    assert not any((tmp_path / "cli" / "claude_cli").iterdir())


def test_cancel_during_download(srv, tmp_path):
    cancel = threading.Event()
    with pytest.raises(I.InstallError) as e:
        I.install(_claude(srv), progress=lambda d, t: cancel.set(), cancel=cancel, root=tmp_path, verify=ok)
    assert e.value.kind == I.CANCELLED
    assert not any((tmp_path / "cli" / "claude_cli").iterdir())


def test_not_enough_disk(srv, tmp_path, monkeypatch):
    class U:
        free = 10 << 20
    monkeypatch.setattr(I.shutil, "disk_usage", lambda p: U)
    with pytest.raises(I.InstallError) as e:
        I.install(_claude(srv), root=tmp_path, verify=ok)
    assert e.value.kind == I.DISK


def test_unreachable_server_is_network_error(tmp_path):
    inst = ClaudeInstaller(base="http://127.0.0.1:1", version="2.1.345", hosts=LOCAL)
    with pytest.raises(I.InstallError) as e:
        I.install(inst, root=tmp_path, verify=ok)
    assert e.value.kind == I.NETWORK


def test_missing_platform_is_manifest_error(srv, tmp_path):
    srv.add("/2.1.345/manifest.json", {"version": "2.1.345", "platforms": {"linux-x64": {}}})
    with pytest.raises(I.InstallError) as e:
        I.install(ClaudeInstaller(base=srv.base, version="2.1.345", hosts=LOCAL), root=tmp_path, verify=ok)
    assert e.value.kind == I.MANIFEST


def test_blocked_execution_removes_file(srv, tmp_path):
    def blocked(p):
        raise I.InstallError(I.BLOCKED, "PermissionError")
    with pytest.raises(I.InstallError) as e:
        I.install(_claude(srv), root=tmp_path, verify=blocked)
    assert e.value.kind == I.BLOCKED
    assert not (tmp_path / "cli" / "claude_cli" / "claude.exe").exists()


def test_failed_reinstall_keeps_previous(srv, tmp_path):
    old = tmp_path / "cli" / "claude_cli" / "claude.exe"
    old.parent.mkdir(parents=True)
    old.write_bytes(b"old")
    with pytest.raises(I.InstallError):
        I.install(_claude(srv, digest="0" * 64), root=tmp_path, verify=ok)
    assert old.read_bytes() == b"old"


def test_claude_pins_tested_version_by_default():
    from claude_agent_sdk._cli_version import __cli_version__
    assert pinned_version() == __cli_version__


def test_antigravity_install_and_host_check(srv, tmp_path):
    payload = b"MZagy" * 1000
    srv.add("/manifests/windows_amd64.json", {"version": "1.5.30", "url": srv.base + "/bin/agy.exe",
                                              "sha512": hashlib.sha512(payload).hexdigest()})
    srv.add("/bin/agy.exe", payload)
    r = I.install(AntigravityInstaller(base=srv.base, hosts=LOCAL), root=tmp_path, verify=lambda p: "1.5.30")
    assert r.path == tmp_path / "cli" / "antigravity_cli" / "agy.exe" and r.path.read_bytes() == payload
    # 매니페스트가 예상 밖 호스트를 가리키면 받지 않는다(실제 설정: storage.googleapis.com만)
    srv.hits.clear()
    with pytest.raises(I.InstallError) as e:
        I.install(AntigravityInstaller(base=srv.base), root=tmp_path / "x", verify=lambda p: "")
    assert e.value.kind == I.MANIFEST and "/bin/agy.exe" not in srv.hits


def test_https_required_except_localhost():
    with pytest.raises(I.InstallError):
        I.check_url("http://storage.googleapis.com/a.exe", ("storage.googleapis.com",))
    assert I.check_url("https://storage.googleapis.com/a.exe", ("storage.googleapis.com",))


def test_cli_exe_prefers_app_install_over_path(monkeypatch, tmp_path):
    fake_sdk = tmp_path / "sdk" / "claude_agent_sdk"
    fake_sdk.mkdir(parents=True)
    monkeypatch.setattr(claude_agent_sdk, "__file__", str(fake_sdk / "__init__.py"))
    monkeypatch.setattr(I, "DATA_ROOT", tmp_path / "data")
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path / "home"))
    bindir = tmp_path / "bin"
    bindir.mkdir()
    (bindir / "claude.exe").write_bytes(b"x")
    monkeypatch.setenv("PATH", str(bindir))
    assert C.cli_exe() == str(bindir / "claude.exe")
    app = tmp_path / "data" / "cli" / "claude_cli" / "claude.exe"
    app.parent.mkdir(parents=True)
    app.write_bytes(b"x")
    assert C.cli_exe() == str(app)
