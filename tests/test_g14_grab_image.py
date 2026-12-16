"""5차 G14 그림 옮기기: 원본을 먼저 가져오고, 안 되면 그 요소만 찍되 위를 덮은 것은 잠깐 숨겼다 되돌린다.

모의 페이지(tests/web/pics/)에는 그림 위를 덮는 고정 광고 띠(빨강)와 떠 있는 단추(노랑)가 있다. 옮긴 그림에 그 색이 없어야 한다.
"""
from __future__ import annotations

import http.server
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path

import pytest

from easywinwork.agent.attachments import _png
from easywinwork.automation.safety import Approvals, StopSwitch
from easywinwork.web import browser as B
from easywinwork.web import png as P
from easywinwork.web.cdp import CdpBridge
from easywinwork.web.tools import READ_ONLY, WebToolbox

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "tests" / "web" / "pics"
BROWSERS = [(k, p) for k, p in B.CANDIDATES if Path(p).is_file()]
GREEN, BLUE = bytes((0, 160, 0)), bytes((0, 0, 200))
CHART = _png(300, 200, 3, b"".join(GREEN * 150 + BLUE * 150 for _ in range(200)))
PHOTO = _png(240, 160, 3, b"".join((GREEN * 120 + BLUE * 120) if y < 80 else BLUE * 240 for y in range(160)))


def serve(cors: bool = False):
    class H(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *a, **kw):
            super().__init__(*a, directory=str(SITE), **kw)

        def log_message(self, *a):
            pass

        def do_GET(self):
            body = CHART if self.path.startswith("/chart.png") else PHOTO if self.path.startswith("/photo.png") else None
            if body is None:
                return super().do_GET()
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def kill_profile(prof: Path):
    ps = ("Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like '*%s*' } | ForEach-Object { $_.ProcessId }" % prof.name)
    for pid in subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True).stdout.split():
        subprocess.run(["taskkill", "/PID", pid, "/F"], capture_output=True)


@pytest.fixture(params=BROWSERS[:1] or [("none", "")], ids=lambda p: p[0])
def tb(request):
    kind, exe = request.param
    if not exe:
        pytest.skip("Edge/Chrome 없음")
    main, other = serve(), serve()  # 포트가 다르면 다른 사이트다
    url = "http://127.0.0.1:%d/index.html?other=http://127.0.0.1:%d/" % (main.server_address[1], other.server_address[1])
    prof = Path(tempfile.mkdtemp(prefix="eww-pics-"))
    info = B.launch(url, profile=prof, headless=True, exe=exe, prefer=kind)
    bridge = CdpBridge(info["port"])
    t = WebToolbox(bridge, approvals=Approvals(), stop=StopSwitch())
    t.out = prof / "work" / "pictures"
    try:
        for _ in range(60):
            st = t.call("web_state")
            if st.get("ok") and "그림 옮기기" in st["tabs"][0]["title"]:
                break
            time.sleep(0.25)
        time.sleep(0.8)  # 그림 불러오기
        yield t
    finally:
        bridge.close()
        main.shutdown()
        other.shutdown()
        kill_profile(prof)
        shutil.rmtree(prof, ignore_errors=True)


def pics(t) -> dict:
    o = t.call("web_outline")
    assert o["ok"], o
    return {b.get("alt", ""): b["n"] for b in o["blocks"] if b["kind"] == "img"}


def js(t, code: str):
    return t.bridge.evaluate_main(code)["value"]


OVERLAYS = "JSON.stringify(['ad','up','top'].map(i=>[document.getElementById(i).getAttribute('style'),getComputedStyle(document.getElementById(i)).opacity]))"


def colours(data: bytes) -> tuple[int, int, set]:
    w, h, ch, rows = P.pixels(data)
    return w, h, {bytes(r[x:x + 3]) for r in rows for x in range(0, len(r), ch)}


def reddish_or_yellow(cs: set) -> list:
    return [c for c in cs if c[0] > 150 and c[2] < 100]


def test_same_site_picture_comes_as_the_original_file_without_a_capture(tb):
    assert "web_grab_image" in READ_ONLY
    n = pics(tb)["매출 그림"]
    before = js(tb, OVERLAYS)
    r = tb.call("web_grab_image", block=n, save_to=str(tb.out))
    assert r["ok"] and r["how"] == "original" and (r["w"], r["h"]) == (300, 200) and r["alt"] == "매출 그림", r
    assert r["file"] == "pictures/매출 그림.png" and "hidden" not in r and "covered" not in r
    assert (tb.out / "매출 그림.png").read_bytes() == CHART  # 서버가 준 그대로
    assert js(tb, OVERLAYS) == before
    again = tb.call("web_grab_image", {"block": n, "save_to": str(tb.out), "name": "차트"})
    assert again["file"] == "pictures/차트.png"


def test_other_site_picture_is_captured_without_the_things_floating_over_it(tb):
    n = pics(tb)["다른 사이트 그림"]
    before = js(tb, OVERLAYS)
    r = tb.call("web_grab_image", block=n, save_to=str(tb.out))
    assert r["ok"] and r["how"] == "capture", r
    assert any("광고 띠" in x for x in r["hidden"]) and "covered" not in r and "restore_failed" not in r, r
    w, h, cs = colours((tb.out / r["file"].split("/", 1)[1]).read_bytes())
    assert (w, h) == (240, 160) == (r["w"], r["h"])
    assert not reddish_or_yellow(cs), sorted(cs)[:10]  # 광고 띠(빨강)·떠 있는 단추(노랑)가 찍히지 않았다
    assert GREEN in cs and BLUE in cs
    assert js(tb, OVERLAYS) == before  # 숨긴 것을 그대로 되돌렸다


def test_canvas_comes_as_its_own_picture_and_svg_is_captured_clean(tb):
    p = pics(tb)
    r = tb.call("web_grab_image", block=p["캔버스 그림"], save_to=str(tb.out))
    assert r["ok"] and r["how"] == "original" and (r["w"], r["h"]) == (200, 120), r
    w, h, cs = colours((tb.out / r["file"].split("/", 1)[1]).read_bytes())
    assert (w, h) == (200, 120) and cs == {GREEN, BLUE}
    before = js(tb, OVERLAYS)
    r = tb.call("web_grab_image", block=p["도형 그림"], save_to=str(tb.out))
    assert r["ok"] and r["how"] == "capture" and (r["w"], r["h"]) == (200, 100), r
    w, h, cs = colours((tb.out / r["file"].split("/", 1)[1]).read_bytes())
    assert not reddish_or_yellow(cs) and GREEN in cs
    assert js(tb, OVERLAYS) == before


def test_blank_picture_is_refused_and_numbers_are_checked_against_the_outline(tb):
    assert tb.call("web_grab_image", block=3, save_to=str(tb.out))["error"]["code"] == "need_outline"
    p = pics(tb)
    assert tb.call("web_grab_image", block=p["매출 그림"])["error"]["code"] == "unsupported"  # 작업 폴더가 없는 대화
    if "빈 캔버스" in p:
        r = tb.call("web_grab_image", block=p["빈 캔버스"], save_to=str(tb.out))
        assert r["ok"] is False and r["error"]["code"] == "blank_image", r
    assert tb.call("web_grab_image", block=9999, save_to=str(tb.out))["error"]["code"] == "need_outline"
    js(tb, "document.querySelector('h1').remove(), 1")  # 본 뒤에 페이지가 바뀌었다: 번호가 밀린다
    r = tb.call("web_grab_image", block=p["다른 사이트 그림"], save_to=str(tb.out))
    assert r["error"]["code"] == "page_changed", r
    assert not tb.out.exists() or not list(tb.out.glob("다른*"))


def test_png_reader_reads_what_the_writer_wrote_and_tells_blank_pictures():
    w, h, ch, rows = P.pixels(CHART)
    assert (w, h, ch) == (300, 200, 3) and rows[0][:3] == GREEN and rows[199][-3:] == BLUE
    assert P.blank(_png(20, 20, 3, bytes((250, 250, 250)) * 400)) is True
    assert P.blank(_png(20, 20, 3, GREEN * 200 + BLUE * 200)) is False
    assert P.blank(b"not a png") is None
    with pytest.raises(ValueError):
        P.pixels(CHART[:40])


# ---------------------------------------------------------------- 검토에서 고친 것(2026-12-16)
MAGENTA = bytes((255, 0, 255))


def test_picture_cut_by_a_scroll_box_is_captured_only_where_it_shows(tb):
    n = pics(tb)["잘린 그림"]
    before = js(tb, OVERLAYS)
    r = tb.call("web_grab_image", block=n, save_to=str(tb.out))
    assert r["ok"] and r["how"] == "capture" and r.get("clipped") is True and "clipped" in r["note"], r
    w, h, cs = colours((tb.out / r["file"].split("/", 1)[1]).read_bytes())
    assert (w, h) == (150, 90), (w, h)  # 상자 안쪽(보이는 부분)만
    assert MAGENTA not in cs and not reddish_or_yellow(cs), sorted(cs)[:10]  # 상자 밖(테두리·바탕)이 찍히지 않았다
    assert js(tb, OVERLAYS) == before


def test_thin_line_drawing_is_not_refused_as_blank(tb):
    r = tb.call("web_grab_image", block=pics(tb)["가는 선 그림"], save_to=str(tb.out))
    assert r["ok"] and r["how"] == "capture" and (r["w"], r["h"]) == (600, 300), r
    assert P.one_color((tb.out / r["file"].split("/", 1)[1]).read_bytes()) is False


def test_capture_is_not_trusted_when_the_page_may_have_put_the_overlays_back(tb, monkeypatch):
    from easywinwork.web import tools as T

    n = pics(tb)["다른 사이트 그림"]
    real = tb._ext

    def late(cmd, *a, **kw):  # 페이지 부품이 먼저 스스로 되돌려 버린 것처럼(되돌린 수가 숨긴 수보다 적다)
        res = real(cmd, *a, **kw)
        return {**res, "restored": 0} if cmd == "pic_restore" else res

    monkeypatch.setattr(tb, "_ext", late)
    r = tb.call("web_grab_image", block=n, save_to=str(tb.out))
    assert r["error"]["code"] == "capture_failed", r
    monkeypatch.setattr(tb, "_ext", real)
    monkeypatch.setattr(T, "PIC_AUTO_RESTORE", 0.5)  # 찍는 데 걸린 시간이 스스로 되돌리는 시간에 가깝다
    r = tb.call("web_grab_image", block=n, save_to=str(tb.out))
    assert r["error"]["code"] == "capture_failed", r
    assert not tb.out.exists() or not list(tb.out.glob("다른*"))


def test_restore_failure_is_told_even_when_the_capture_fails(tb, monkeypatch):
    from easywinwork.web.bridge import BridgeError

    n = pics(tb)["다른 사이트 그림"]
    real_ext, real_req = tb._ext, tb.bridge.request

    def no_restore(cmd, *a, **kw):
        if cmd == "pic_restore":
            real_ext(cmd, *a, **kw)  # 시험 페이지는 실제로 되돌려 둔다
            raise BridgeError("timeout", "답 없음")
        return real_ext(cmd, *a, **kw)

    def no_shot(cmd, args=None, **kw):
        if cmd == "screenshot":
            raise BridgeError("timeout", "찍기 답 없음")
        return real_req(cmd, args, **kw)

    monkeypatch.setattr(tb, "_ext", no_restore)
    monkeypatch.setattr(tb.bridge, "request", no_shot)
    r = tb.call("web_grab_image", block=n, save_to=str(tb.out))
    assert r["ok"] is False and r["error"]["code"] == "timeout" and "restore_failed" in r, r


def test_png_reader_has_a_size_cap_and_tells_one_colour_pictures_at_full_size():
    import struct
    import zlib

    def chunk(t, b):
        return struct.pack(">I", len(b)) + t + b + struct.pack(">I", zlib.crc32(t + b))

    bomb = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 4, 4, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(b"\x00" * 50_000_000)) + chunk(b"IEND", b""))
    w, h, ch, rows = P.pixels(bomb)  # 그림 크기만큼만 푼다(뒤의 큰 자료는 풀지 않는다)
    assert (w, h, len(rows)) == (4, 4, 4)
    white = bytes((255, 255, 255))
    flat = _png(400, 200, 3, white * 80000)
    line = _png(400, 200, 3, b"".join(white * 400 if y != 100 else bytes((200, 200, 200)) * 400 for y in range(200)))
    assert P.one_color(flat) is True and P.one_color(line) is False and P.one_color(b"x") is None
