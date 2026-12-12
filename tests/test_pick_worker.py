"""대상 지정용 워커 기능 시험(MockApp 대상): pick_candidates / identify_at / register_temp / clear_temp.

가상 데이터만 쓴다. 화면 지도에서 일부러 칸을 지워 "지도에 없는 칸"을 만들어 쓴다.
"""
from __future__ import annotations

import base64
import ctypes
import json
import shutil
import struct
import zlib
from pathlib import Path
from unittest import mock as umock

import pytest
import yaml

from conftest import MockApp
from easywinwork.automation import picking
from easywinwork.automation import win32 as w
from easywinwork.automation.client import launch_worker
from easywinwork.automation.picking import Picker
from easywinwork.automation.screenmap import MAPS_DIR, load_app
from easywinwork.automation.tools import Toolbox
from easywinwork.automation.worker import Worker

pytestmark = pytest.mark.mockapp


def trimmed_map(tmp_path: Path, drop: tuple[str, ...]) -> Path:
    """MockApp 화면 지도를 복사해 일부 칸을 지운다(= 지도에 없는 칸)."""
    d = tmp_path / "map"
    shutil.copytree(MAPS_DIR / "mockapp", d)
    f = d / "il_general.yaml"
    doc = yaml.safe_load(f.read_text(encoding="utf-8"))
    doc["fields"] = [x for x in doc["fields"] if x["name"] not in drop]
    f.write_text(yaml.safe_dump(doc, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return d


def picker(mock: MockApp, appmap=None) -> tuple[Picker, Toolbox]:
    tb = Toolbox(appmap or load_app("mockapp"))
    tb.s.attach(mock.frame)
    return Picker(tb), tb


def center(rect):
    return (rect[0] + rect[2]) // 2, (rect[1] + rect[3]) // 2


def by_id(res, cid):
    return next(c for c in res["candidates"] if c["id"] == cid)


def phys(h):
    with w.dpi_aware():
        return list(w.screen_rect(h))


# ------------------------------------------------------------------ 후보 제시
def test_candidates_rank_mapped_exact_and_alias(mock: MockApp):
    p, _ = picker(mock)
    r = p.candidates("접수일자")
    assert json.dumps(r)  # JSON으로 보낼 수 있다
    top = r["candidates"][0]
    assert top["id"] == "m:접수일자" and top["mapped"] and top["score"] == 1.0 and top["kind"] == "date"
    assert r["candidates"][1]["score"] < 1.0
    assert len(r["candidates"]) <= 12
    assert p.candidates("접수일")["candidates"][0]["id"] == "m:접수일자"  # 별칭
    assert r["window_rect"] == phys(mock.frame)


def test_candidates_unmapped_control_found_even_without_label(mock: MockApp, tmp_path):
    """VB6 라벨은 창이 아니라서 이름표를 알 수 없다. 그래도 지도에 없는 칸은 후보에 남고 주변 칸 이름이 힌트로 붙는다."""
    amap = load_app(trimmed_map(tmp_path, ("Style No",)))
    p, tb = picker(mock, amap)
    h = mock.ctrl(_style_no_id(), cls="ThunderRT6TextBox")
    r = p.candidates("Style No")
    top = by_id(r, "w:%d" % h)  # 이름이 달라도(이름표 없음) 지도에 없는 칸 자리가 따로 있어 목록에 들어온다
    assert top["mapped"] is False and top["kind"] == "edit" and top["class"] == "ThunderRT6TextBox"
    assert top["rect"] == phys(h) and top["secret"] is False and top["value"] == ""
    assert top["ctrl_id"] == _style_no_id() and set(top["near"]) == {"left", "above"}
    assert len(r["candidates"]) <= 12 and sum(1 for c in r["candidates"] if not c["mapped"]) <= 6
    # 지도에 있는 칸 'Po No'(바로 아래 줄)가 힌트로 잡히는지 확인
    assert top["near"]["above"] or top["near"]["left"]


def _style_no_id() -> int:
    return load_app("mockapp").loaded["il_general"].field("Style No").locate.id


def test_candidates_kind_filter_and_limits(mock: MockApp):
    p, _ = picker(mock)
    btn = p.candidates(None, "button")["candidates"]
    assert btn and all(c["kind"] == "button" for c in btn) and len(btn) <= 30
    assert any(c["id"].startswith("m:toolbar:") and c.get("approx_rect") for c in btn)
    fld = p.candidates(None, "field")["candidates"]
    assert fld and all(c["kind"] not in ("button", "label", "other", "window") for c in fld)
    win = p.candidates(None, "window")["candidates"]
    assert [c["kind"] for c in win] == ["window"]
    assert len(p.candidates(None)["candidates"]) == 30  # 이름 없이는 최대 30
    # 읽는 순서: 위→아래, 같은 줄은 왼→오
    ys = [c["rect"][1] for c in fld]
    assert ys[0] <= ys[-1]


def test_dialog_scope_shows_password_as_secret(mock: MockApp):
    p, tb = picker(mock)
    assert tb.call("click", {"button": "QR"})["ok"]
    r = p.candidates()
    assert r["scope"] == "dialog"
    secrets = [c for c in r["candidates"] if c["secret"]]
    assert len(secrets) == 1 and secrets[0]["value"] == "" and secrets[0]["kind"] == "edit"
    # 같은 칸을 화면 좌표로 찍어도 비밀번호로 식별되고 값은 비어 있다
    got = p.identify_at(*center(secrets[0]["rect"]))["control"]
    assert got["secret"] is True and got["value"] == "" and got["id"] == secrets[0]["id"]
    # 대화상자 칸은 임시 칸으로 등록하지 않는다
    assert p.register_temp(secrets[0]["id"], "관리암호")["error"] == "dialog"


# ------------------------------------------------------------------ 좌표로 식별
def test_identify_mapped_field_button_toolbar_outside_blank(mock: MockApp):
    p, _ = picker(mock)
    r = p.candidates("Style No")
    c = by_id(r, "m:Style No")
    got = p.identify_at(*center(c["rect"]))
    assert got["found"] and got["control"]["id"] == "m:Style No" and got["control"]["mapped"]
    assert got["control"]["rect"] == c["rect"] and got["control"]["class"] == "ThunderRT6TextBox"
    # 위험 표시가 있는 지도 버튼
    allb = p.candidates(None, "button")
    cb = by_id(allb, "m:복사등록")
    g = p.identify_at(*center(cb["rect"]))["control"]
    assert g["id"] == "m:복사등록" and g["danger"] is True and g["kind"] == "button"
    # 창 핸들이 없는 도구 모음 버튼
    tbc = by_id(allb, "m:toolbar:등록")
    g = p.identify_at(*center(tbc["rect"]))["control"]
    assert g["id"] == "m:toolbar:등록" and g["danger"] is True and g["mapped"]
    # 창 밖
    fr = r["window_rect"]
    out = p.identify_at(fr[0] - 5, fr[1] - 5)
    assert out == {"found": False, "reason": "outside", "control": None}
    # 빈 곳: 지도 칸이 아니라 바깥 컨테이너
    blank = p.identify_at(fr[0] + 700, fr[1] + 120)["control"]
    assert blank["mapped"] is False and blank["kind"] == "other"


def test_identify_unmapped_and_thread_dpi_restored(mock: MockApp, tmp_path):
    p, _ = picker(mock, load_app(trimmed_map(tmp_path, ("Style No",))))
    h = mock.ctrl(_style_no_id(), cls="ThunderRT6TextBox")
    before = ctypes.windll.user32.GetThreadDpiAwarenessContext()
    got = p.identify_at(*center(phys(h)))
    assert ctypes.windll.user32.GetThreadDpiAwarenessContext() == before  # 스레드 배율 모드를 되돌림
    c = got["control"]
    assert c["id"] == "w:%d" % h and c["mapped"] is False and c["kind"] == "edit"
    assert c["class"] == "ThunderRT6TextBox" and c["ctrl_id"] == _style_no_id()


# ------------------------------------------------------------------ 임시 칸
def test_register_temp_then_use_existing_tools(mock: MockApp, tmp_path):
    p, tb = picker(mock, load_app(trimmed_map(tmp_path, ("Style No",))))
    h = mock.ctrl(_style_no_id(), cls="ThunderRT6TextBox")
    r = p.register_temp("w:%d" % h, "스타일번호")
    assert r["ok"] and r["error"] is None and r["kind"] == "text" and r["danger"] is False
    f = tb.field("스타일번호")
    assert f.temp and f.locate.id == _style_no_id() and f.locate.cls == "ThunderRT6TextBox"  # 창 핸들을 저장하지 않음
    assert tb.call("set_field", {"field": "스타일번호", "value": "TMP-001"})["ok"]
    assert tb.call("read_field", {"field": "스타일번호"})["value"] == "TMP-001"
    assert mock.dump()["model"]["style_no"] == "TMP-001"
    assert "스타일번호(임시)" in tb.call("get_state")["text"]
    # 다시 지정하면 같은 이름을 바꿔 넣는다. 지도에 있는 이름은 쓸 수 없다.
    assert p.register_temp("w:%d" % h, "스타일번호")["ok"]
    assert p.register_temp("w:%d" % h, "접수일자")["error"] == "name_taken"
    assert p.register_temp("w:%d" % h, "")["error"] == "bad_name"
    assert p.register_temp("w:%d" % h, "x", kind="엉뚱")["error"] == "bad_kind"
    assert p.register_temp("w:999999999", "없는칸")["error"] == "gone"
    assert p.register_temp("q:1", "x")["error"] == "bad_id"
    # 지우면 이름이 사라진다
    assert p.clear_temp() == {"cleared": 1}
    assert tb.call("read_field", {"field": "스타일번호"})["error"]["code"] == "not_found"


def test_register_temp_without_id_uses_ordinal(mock: MockApp, tmp_path):
    """컨트롤 ID가 0인 칸(날짜 선택기)은 같은 클래스 중 n번째로 기억한다."""
    p, tb = picker(mock, load_app(trimmed_map(tmp_path, ("접수일자",))))
    r = p.candidates("접수일자")
    c = next(x for x in r["candidates"] if x["kind"] == "date" and x["rect"][1] < 300 and not x["mapped"])
    assert c["ctrl_id"] == 0
    assert p.register_temp(c["id"], "접수일")["ok"]
    f = tb.field("접수일")
    assert f.locate.id is None and f.locate.nth is not None and f.kind == "date"
    assert tb.call("set_field", {"field": "접수일", "value": "2026-12-21"})["ok"]
    assert tb.call("read_field", {"field": "접수일"})["value"] == "2026-12-21"
    # 창 핸들이 바뀌어도(다시 찾기) 같은 컨트롤이 찾아진다
    tb.s.refresh()
    assert str(tb.s.locate(f)) == c["id"][2:]


def test_register_temp_button_is_danger_by_default(mock: MockApp, tmp_path):
    p, tb = picker(mock, load_app(trimmed_map(tmp_path, ("복사등록",))))
    h = mock.ctrl(119, cls="ThunderRT6CommandButton")
    r = p.register_temp("w:%d" % h, "복사")
    assert r["ok"] and r["kind"] == "button" and r["danger"] is True
    res = tb.call("click", {"button": "복사"})
    assert res["error"]["code"] == "needs_approval"  # 임시 버튼도 승인 없이는 눌리지 않는다
    # 안전해 보이는 글자만 위험 표시를 끈다
    assert picking.button_is_danger("등록") and picking.button_is_danger("") and picking.button_is_danger("확인")
    assert not picking.button_is_danger("조회") and not picking.button_is_danger("닫기(&C)")


def test_register_temp_alias_mapped_and_toolbar(mock: MockApp):
    p, tb = picker(mock)
    assert p.register_temp("m:Style No", "스타일")["ok"]
    assert tb.call("set_field", {"field": "스타일", "value": "AL-1"})["ok"]
    assert mock.dump()["model"]["style_no"] == "AL-1"
    r = p.register_temp("m:toolbar:등록", "저장하기")
    assert r["ok"] and r["danger"] is True
    assert tb.call("click", {"button": "저장하기"})["error"]["code"] == "needs_approval"
    assert "저장하기(임시)" in tb.call("get_state")["text"]
    assert p.register_temp("m:toolbar:없는버튼", "x")["error"] == "not_found"
    assert p.register_temp("m:toolbar:등록", "조회")["error"] == "name_taken"
    assert p.clear_temp()["cleared"] == 2


def test_register_temp_refuses_secret_control(mock: MockApp, tmp_path):
    p, _ = picker(mock, load_app(trimmed_map(tmp_path, ("Style No",))))
    h = mock.ctrl(_style_no_id(), cls="ThunderRT6TextBox")
    with umock.patch.object(picking, "is_secret", lambda x: x == h):
        r = p.register_temp("w:%d" % h, "암호칸")
    assert r["ok"] is False and r["error"] == "secret"


def test_secret_style_detection_on_real_password_edit():
    """진짜 ES_PASSWORD 컨트롤로 판별 함수 확인(MockApp 불필요)."""
    u = ctypes.windll.user32
    u.CreateWindowExW.restype = ctypes.c_void_p
    u.CreateWindowExW.argtypes = [ctypes.c_uint32, ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_int,
                                  ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p,
                                  ctypes.c_void_p, ctypes.c_void_p]
    WS_POPUP, ES_PASSWORD = 0x80000000, 0x20
    h_pw = u.CreateWindowExW(0, "EDIT", "sekret", WS_POPUP | ES_PASSWORD, 0, 0, 100, 20, None, None, None, None)
    h_plain = u.CreateWindowExW(0, "EDIT", "plain", WS_POPUP, 0, 0, 100, 20, None, None, None, None)
    try:
        assert h_pw and h_plain
        assert picking.is_secret(h_pw) is True and picking.is_secret(h_plain) is False
        assert Picker._read_value(h_pw, "edit", True) == ""  # 비밀번호 값은 읽지 않는다
        assert Picker._read_value(h_plain, "edit", False) == "plain"
    finally:
        u.DestroyWindow(ctypes.c_void_p(h_pw))
        u.DestroyWindow(ctypes.c_void_p(h_plain))


def test_attach_clears_temp(mock: MockApp):
    wk = Worker("mockapp", log_dir=None, hotkey=False)
    try:
        assert "result" in wk.handle({"id": 1, "method": "attach", "params": {"hwnd": mock.frame}})
        r = wk.handle({"id": 2, "method": "register_temp", "params": {"id": "m:Style No", "name": "스타일"}})
        assert r["result"]["ok"]
        wk.handle({"id": 3, "method": "attach", "params": {"hwnd": mock.frame}})
        assert wk.tools.call("read_field", {"field": "스타일"})["error"]["code"] == "not_found"
    finally:
        wk.stop.close()


# ------------------------------------------------------------------ 그림(with_image)
def png_size(b: bytes) -> tuple[int, int]:
    assert b[:8] == b"\x89PNG\r\n\x1a\n"
    return struct.unpack(">II", b[16:24])


def test_image_mapping_roundtrip(mock: MockApp):
    p, _ = picker(mock)
    r = p.candidates("Style No", with_image=True, max_side=600)
    img = r["image"]
    png = base64.b64decode(img["png_base64"])
    assert png_size(png) == tuple(img["shown_size"]) and max(img["shown_size"]) == 600
    l, t, rr, b = r["window_rect"]
    assert img["origin"] == [l, t] and img["src_size"] == [rr - l, b - t]
    assert "png_base64" not in json.dumps({k: v for k, v in img.items() if k != "png_base64"})
    ox, oy = img["origin"]
    sw, sh = img["src_size"]
    iw, ih = img["shown_size"]
    # 후보 사각형 → 그림 좌표 → 다시 화면 좌표: 가운데가 같은 후보 안에 떨어진다
    for cid in ("m:Style No", "m:접수일자"):
        c = by_id(p.candidates(cid[2:]), cid)
        cx, cy = center(c["rect"])
        ix, iy = (cx - ox) * iw / sw, (cy - oy) * ih / sh  # 화면 → 그림
        assert 0 <= ix < iw and 0 <= iy < ih
        bx, by = ox + ix * sw / iw, oy + iy * sh / ih  # 그림 → 화면(GUI가 클릭을 환산하는 식)
        assert c["rect"][0] <= bx < c["rect"][2] and c["rect"][1] <= by < c["rect"][3]
        assert abs(bx - cx) < 1e-6 and abs(by - cy) < 1e-6
        got = p.identify_at(round(bx), round(by))["control"]  # 환산한 점으로 식별해도 같은 칸
        assert got["id"] == cid
    # 그림이 비어 있지 않다(전부 같은 색이 아님)
    raw = zlib.decompress(b"".join(_idat(png)))
    assert len(set(raw[:200000])) > 3


def _idat(png: bytes):
    i = 8
    while i < len(png):
        n, typ = struct.unpack(">I4s", png[i:i + 8])
        if typ == b"IDAT":
            yield png[i + 8:i + 8 + n]
        i += 12 + n


def test_image_not_downscaled_when_small(mock: MockApp):
    p, _ = picker(mock)
    r = p.candidates("Style No", with_image=True, max_side=4000)
    img = r["image"]
    assert img["shown_size"] == img["src_size"]


# ------------------------------------------------------------------ 연결(IPC) 끝에서 끝까지
def test_ipc_end_to_end_and_hidden_from_ai(mock: MockApp):
    c = launch_worker("normal", hotkey=False)
    try:
        c.request("attach", hwnd=mock.frame)
        names = {t["name"] for t in c.request("list_tools")}
        assert not names & {"pick_candidates", "identify_at", "register_temp", "clear_temp"}  # AI에게 안 보임
        r = c.request("pick_candidates", query="Style No", with_image=True)
        top = r["candidates"][0]
        assert top["id"] == "m:Style No" and r["image"]["png_base64"]
        cx, cy = center(top["rect"])
        assert c.request("identify_at", x=cx, y=cy)["control"]["id"] == "m:Style No"
        assert c.request("register_temp", id="m:Style No", name="스타일")["ok"]
        assert c.call_tool("set_field", field="스타일", value="IPC-9")["verified"]
        assert c.request("clear_temp") == {"cleared": 1}
    finally:
        c.close()
    assert mock.dump()["model"]["style_no"] == "IPC-9"
