"""웹 확장 설치 부품 시험: 확장 ID 계산, 호스트 매니페스트, 레지스트리 등록(가짜 winreg — 실제 레지스트리는 건드리지 않는다)."""
from __future__ import annotations

import json
from pathlib import Path

from easywinwork.web import install as I
from easywinwork.web.protocol import COMMANDS, HOST_NAME

ROOT = Path(__file__).resolve().parents[1]


class FakeReg:
    HKEY_CURRENT_USER = "HKCU"
    KEY_SET_VALUE = 2
    REG_SZ = 1

    def __init__(self):
        self.store: dict[str, str] = {}

    def CreateKeyEx(self, root, path, res, acc):
        assert root == "HKCU"  # 전체 사용자(HKLM)에는 쓰지 않는다
        return path

    def SetValueEx(self, key, name, res, typ, val):
        self.store[key] = val

    def CloseKey(self, key):
        pass

    def DeleteKey(self, root, path):
        if path not in self.store:
            raise FileNotFoundError(path)
        del self.store[path]

    def OpenKey(self, root, path):
        if path not in self.store:
            raise FileNotFoundError(path)
        return path

    def QueryValueEx(self, key, name):
        return (self.store[key], 1)


def test_extension_id_matches_manifest_key_and_is_stable():
    m = json.loads((ROOT / "webext" / "manifest.json").read_text(encoding="utf-8"))
    eid = I.extension_id(m["key"])
    assert eid == I.current_extension_id() and len(eid) == 32 and set(eid) <= set("abcdefghijklmnop")
    assert eid == "canldndijpbdfceejmlifdcaflcmcmdp"  # 키를 바꾸면 ID가 바뀌므로 일부러 고정해 둔 값


def test_manifest_content_is_minimal_and_safe():
    m = json.loads((ROOT / "webext" / "manifest.json").read_text(encoding="utf-8"))
    assert m["manifest_version"] == 3
    assert set(m["permissions"]) == {"nativeMessaging", "scripting", "tabs", "alarms"}
    assert "debugger" not in m["permissions"] and "cookies" not in m["permissions"] and "history" not in m["permissions"]
    assert m["host_permissions"] == ["http://*/*", "https://*/*"]
    assert (ROOT / "webext" / m["background"]["service_worker"]).is_file()


def test_background_handles_every_protocol_command():
    js = (ROOT / "webext" / "background.js").read_text(encoding="utf-8")
    for cmd in COMMANDS:
        assert ('"%s"' % cmd) in js or ("async %s(" % cmd) in js, cmd
    assert HOST_NAME in js


def test_host_manifest_allows_only_our_extension(tmp_path):
    mf = I.write_host_files(tmp_path, python_exe=Path(r"C:\x\python.exe"))
    d = json.loads(mf.read_text(encoding="utf-8"))
    assert d["name"] == HOST_NAME and d["type"] == "stdio"
    assert d["allowed_origins"] == ["chrome-extension://%s/" % I.current_extension_id()]
    bat = Path(d["path"])
    assert bat.is_file() and bat.suffix == ".bat"
    txt = bat.read_bytes().decode("utf-8")
    assert "-m easywinwork.web.host" in txt and r"C:\x\python.exe" in txt and "\r\n" in txt


def test_register_status_unregister_with_fake_registry(tmp_path):
    reg = FakeReg()
    mf = I.write_host_files(tmp_path, python_exe=Path("python.exe"))
    assert I.status(reg) == {"chrome": None, "edge": None}
    assert I.register(mf, ("chrome",), reg) == ["chrome"]
    assert I.status(reg)["chrome"] == str(mf) and I.status(reg)["edge"] is None
    assert I.register(mf, winreg=reg) == ["chrome", "edge"]
    assert I.unregister(winreg=reg) == ["chrome", "edge"]
    assert I.unregister(winreg=reg) == []
