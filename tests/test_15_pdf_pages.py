"""15번: 첨부 PDF 쪽을 그림으로 보기(pypdfium2를 격리 실행기에서 돌린다, agent/pdfpages.py).

시험 PDF는 코드로 만든다. 글자는 글꼴 문제가 있어 확인 대상으로 삼지 않고, 벡터 도형(색 사각형)의 자리 색으로 확인한다.
진짜 격리(AppContainer)로 그리는 시험은 몇 개만 두고, 나머지 실패 경로는 가짜 실행기로 만든다.
"""
from __future__ import annotations

import base64
import io
import sys
import threading
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from test_attachments import _decode_png, _jpeg_bytes  # noqa: E402

from easywinwork.agent import attach_store as S  # noqa: E402
from easywinwork.agent import attachments as A  # noqa: E402
from easywinwork.agent import pdfpages, pyrun  # noqa: E402
from easywinwork.agent.pyrun import PyResult, PythonRunner  # noqa: E402

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows 전용(AppContainer 격리)")


def vec_pdf(pages: list[tuple[int, int, list[tuple]]]) -> bytes:
    """pages: [(가로pt, 세로pt, [(r, g, b, x, y, w, h), ...])] — 색 사각형만 있는 PDF."""
    objs: list[bytes] = []
    kids = []
    n = len(pages)
    for i, (w, h, rects) in enumerate(pages):
        body = "".join("%g %g %g rg %g %g %g %g re f\n" % (r / 255, g / 255, b / 255, x, y, rw, rh) for r, g, b, x, y, rw, rh in rects).encode()
        c = 3 + i * 2
        objs.append(b"<< /Length %d >>\nstream\n" % len(body) + body + b"endstream")  # 3 + 2i
        objs.append(b"<< /Type /Page /Parent %d 0 R /MediaBox [0 0 %d %d] /Contents %d 0 R /Resources << >> >>" % (2, w, h, c))
        kids.append(b"%d 0 R" % (c + 1))
    allobjs = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [%s] /Count %d >>" % (b" ".join(kids), n)] + objs
    out, offs = b"%PDF-1.4\n", []
    for i, o in enumerate(allobjs, 1):
        offs.append(len(out))
        out += b"%d 0 obj\n" % i + o + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(allobjs) + 1)
    for o in offs:
        out += b"%010d 00000 n \n" % o
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF" % (len(allobjs) + 1, xref)
    return out


def px(png: bytes, fx: float, fy: float) -> tuple[int, int, int]:
    """PNG의 (가로 fx, 세로 fy 비율) 자리 색. 우리가 쓴 PNG는 필터 0, RGB 8비트."""
    hdr, raw = _decode_png(png)
    w, h = hdr[0], hdr[1]
    x, y = int(w * fx), int(h * fy)
    o = y * (1 + w * 3) + 1 + x * 3
    return raw[o], raw[o + 1], raw[o + 2]


RED, BLUE = (255, 0, 0), (0, 0, 255)


@pytest.fixture
def store(tmp_path):
    return S.AttachmentStore(tmp_path / "work")


def _add(store, tmp_path, data: bytes, name="a.pdf"):
    p = tmp_path / name
    p.write_bytes(data)
    return store.add(A.check(p))


class FakeRunner:
    """run_internal만 흉내 낸다(실패 경로 시험용)."""

    def __init__(self, res: PyResult):
        self.res, self.calls = res, []

    def run_internal(self, script, job, extra, timeout):
        self.calls.append((job, extra, timeout))
        return self.res


# ------------------------------------------------------------------------------ 진짜 격리로 그리기
def test_real_isolated_render_vector_colors_and_saved_path(store, tmp_path):
    # 1쪽: 왼쪽 반이 빨강(200x100), 2쪽: 위쪽 반이 파랑(세로로 긴 쪽)
    _add(store, tmp_path, vec_pdf([(200, 100, [(255, 0, 0, 0, 0, 100, 100)]), (100, 200, [(0, 0, 255, 0, 100, 100, 100)])]))
    seen = []
    store.shrinker = lambda m, d: (seen.append((m, len(d))) or (m, d))
    r = store.view_info(1, [1, 2])
    assert r.ok and len(r.images) == 2, r.message
    assert [m for m, _ in r.images] == ["image/png", "image/png"]
    p1, p2 = (base64.b64decode(b) for _, b in r.images)
    hdr, _ = _decode_png(p1)
    assert hdr[:2] == (pdfpages.LONG_SIDE, pdfpages.LONG_SIDE // 2)  # 긴 변 1568, 비율 유지
    assert px(p1, 0.25, 0.5) == RED and px(p1, 0.75, 0.5) == (255, 255, 255)
    hdr, _ = _decode_png(p2)
    assert hdr[:2] == (pdfpages.LONG_SIDE // 2, pdfpages.LONG_SIDE)
    assert px(p2, 0.5, 0.25) == BLUE and px(p2, 0.5, 0.75) == (255, 255, 255)  # PDF는 아래가 원점: 위쪽 반(y 100~200)이 파랑
    # 저장 경로: 작업 폴더 pages/att1/p<쪽>.png, 결과 글에 그 경로가 있다(붙이기 도구에 그림 이름으로 줄 수 있음)
    assert (store.root / "pages" / "att1" / "p1.png").read_bytes() == p1 and (store.root / "pages" / "att1" / "p2.png").is_file()
    assert "1쪽: 그림 보냄" in r.message and "pages/att1/p1.png" in r.message and "pages/att1/p2.png" in r.message
    assert "전체 2쪽" in r.message
    assert len(seen) == 2  # 줄이기 함수를 거친다
    # 첨부 작업 파일이 아닌 임시 job 파일은 남지 않는다
    assert not list(store.root.glob("_run_job*"))


def test_real_out_of_range_pages(store, tmp_path):
    _add(store, tmp_path, vec_pdf([(200, 100, [(255, 0, 0, 0, 0, 100, 100)])] * 2))
    r = store.view_info(1, [2, 7, 0, -1])
    assert r.ok and len(r.images) == 1
    assert "범위 밖입니다(전체 2쪽)" in r.message and "7" in r.message and "2쪽: 그림 보냄" in r.message
    r = store.view_info(1, [9])
    assert not r.ok and r.images == [] and r.message == "쪽 번호가 범위 밖입니다(전체 2쪽)."


def test_real_more_than_max_pages_is_trimmed(store, tmp_path):
    _add(store, tmp_path, vec_pdf([(100, 100, [(255, 0, 0, 0, 0, 50, 50)])] * 7))
    r = store.view_info(1, [1, 2, 3, 4, 5, 6, 7])
    assert len(r.images) == S.MAX_VIEW_PAGES and "앞 %d쪽만" % S.MAX_VIEW_PAGES in r.message


def test_real_password_pdf_says_so_and_does_not_fall_back(store, tmp_path):
    from pypdf import PdfReader, PdfWriter
    from test_attachments import _pdf

    w = PdfWriter()
    w.append(PdfReader(io.BytesIO(_pdf("hi"))))
    w.encrypt("secret", algorithm="RC4-128")
    buf = io.BytesIO()
    w.write(buf)
    _add(store, tmp_path, buf.getvalue())
    r = store.view_info(1)
    assert not r.ok and r.images == [] and "암호가 걸려 있어 볼 수 없습니다" in r.message


def test_real_broken_pdf_explains_briefly_and_falls_back(store, tmp_path):
    _add(store, tmp_path, b"%PDF-1.4\n this is not a pdf at all \x00\x01\x02")
    r = store.view_info(1)
    assert not r.ok and r.images == []
    assert "쪽을 그대로 그리지 못해(PDF가 깨졌거나 열 수 없음)" in r.message and "열 수 없습니다" in r.message
    assert "\x00" not in r.message


def test_real_pixel_cap_shrinks_a_huge_page(tmp_path, monkeypatch):
    wd = tmp_path / "w"
    wd.mkdir()
    (wd / "att1.pdf").write_bytes(vec_pdf([(14400, 14400, [(255, 0, 0, 0, 0, 7200, 14400)])]))  # 가장 큰 도면 크기
    monkeypatch.setattr(pdfpages, "MAX_PIXELS", 250_000)
    res = pdfpages.render_pages(PythonRunner(wd), "att1.pdf", wd, 1, [1])
    assert not res.fatal and 1 in res.pages, res
    w, h = res.pages[1]["w"], res.pages[1]["h"]
    assert w * h <= 250_000 * 1.02 and w >= 400, (w, h)  # 상한에 맞춰 줄었고 쓸 만한 크기는 남는다
    assert px((wd / res.pages[1]["file"]).read_bytes(), 0.25, 0.5) == RED
    # 기본 설정에서는 어떤 쪽도 긴 변 1568·픽셀 상한 안
    assert pdfpages.LONG_SIDE ** 2 <= 4_000_000


def test_real_form_and_annotation_options_are_requested():
    """양식 칸·주석을 그리는 옵션이 스크립트에 있다(draw_annots·may_draw_forms·init_forms)."""
    s = pdfpages._SCRIPT
    assert "init_forms()" in s and "draw_annots=True" in s and "may_draw_forms=True" in s


# ------------------------------------------------------------------------------ 물러나기(가짜 실행기)
def _scan_pdf():
    from pdf_builder import build_pdf

    return build_pdf([{"image": ("jpeg", 300, 400, _jpeg_bytes())}])


@pytest.mark.parametrize("res,why", [
    (PyResult(False, None, error="실행기 격리를 적용하지 못해 실행하지 않았습니다: 가짜"), "격리를 적용하지 못해"),
    (PyResult(False, None, timed_out=True), "30초를 넘겨 중단함"),
    (PyResult(False, 1, stdout="", stderr="Traceback"), "비정상 종료"),
    (PyResult(True, 0, stdout='{"fatal": "no_engine", "detail": "ImportError"}\n'), "엔진을 쓸 수 없음"),
])
def test_isolation_failure_falls_back_to_scan_jpeg(store, tmp_path, res, why):
    _add(store, tmp_path, _scan_pdf())
    store.runner = FakeRunner(res)
    r = store.view_info(1)
    assert r.ok and len(r.images) == 1 and r.images[0][0] == "image/jpeg"
    assert "쪽을 그대로 그리지 못해" in r.message and why in r.message and "쪽에 든 스캔 그림 첨부됨" in r.message
    assert len(store.runner.calls) == 1


def test_cancelled_render_falls_back_without_crashing(store, tmp_path):
    _add(store, tmp_path, _scan_pdf())
    store.runner = FakeRunner(PyResult(False, None, cancelled=True))
    r = store.view_info(1)
    assert "사용자가 중지함" in r.message


def test_one_page_fails_to_render_uses_its_scan_image(store, tmp_path):
    _add(store, tmp_path, _scan_pdf())
    out = ('{"total": 1}\n{"page": 1, "error": "render", "detail": "X"}\n')
    store.runner = FakeRunner(PyResult(True, 0, stdout=out, full_stdout=out))
    r = store.view_info(1)
    assert r.ok and len(r.images) == 1 and "이 쪽은 그리지 못함" in r.message and "스캔 그림 첨부됨" in r.message


def test_render_off_switch_uses_scan_path_only(store, tmp_path):
    _add(store, tmp_path, _scan_pdf())
    store.render_pdf = False
    store.runner = FakeRunner(PyResult(True, 0))
    r = store.view_info(1)
    assert r.ok and store.runner.calls == []


def test_no_runner_object_is_created_in_the_app_path_but_store_makes_one_when_missing(store, tmp_path):
    assert store.runner is None
    runner = store._pdf_runner()
    assert isinstance(runner, PythonRunner) and runner.workdir == store.root and store._pdf_runner() is runner


def test_session_shares_its_runner_with_the_store():
    src = (Path(pyrun.__file__).with_name("session.py")).read_text(encoding="utf-8")
    assert "self.attach_store.runner = self.code_runner" in src


# ------------------------------------------------------------------------------ 내부 실행 길은 AI가 쓸 수 없다
def test_internal_path_is_not_reachable_from_ai_code_path(tmp_path):
    assert "pypdfium2" not in pyrun.ALLOWED_PACKAGES and "pypdfium2_raw" not in pyrun.ALLOWED_PACKAGES
    agent_dir = Path(pyrun.__file__).parent
    for name in ("toolexec.py", "prompt.py"):  # 도구 실행층·안내 글은 내부 실행 길을 알지 못한다
        assert "run_internal" not in (agent_dir / name).read_text(encoding="utf-8"), name
    r = PythonRunner(tmp_path / "w")
    # 등록되지 않은 글은 내부 길로 돌릴 수 없다
    res = r.run_internal("print('hi')", {}, ("pypdfium2",), 10)
    assert res.error and "등록되지 않은" in res.error and not res.stdout
    # AI의 run_python 길(run)에서는 pypdfium2도 ctypes도 가져올 수 없다
    res = r.run("import pypdfium2")
    assert not res.ok and "쓸 수 없습니다" in res.stderr
    res = r.run("import ctypes")
    assert not res.ok and "쓸 수 없습니다" in res.stderr
    res = r.run("import sys\nprint(sys.argv)")  # 내부 길의 job 인자는 run에 새지 않는다
    assert res.ok and res.stdout.strip().endswith("_run%d.py']" % r._n)


def test_internal_path_keeps_the_same_sandbox(tmp_path):
    """내부 길에서 가져오기 차단(ctypes·socket)을 풀어도 AppContainer가 네트워크·창 메시지·작업 폴더 밖 쓰기를 막는다."""
    import socket
    import time

    outside = tmp_path / ("_probe_%d.txt" % time.time_ns())
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    srv.settimeout(8)
    got = []

    def accept():
        try:
            c, _ = srv.accept()
            got.append(c.recv(10))
        except OSError:
            pass

    t = threading.Thread(target=accept, daemon=True)
    t.start()
    script = pyrun.register_internal_script(
        'import sys, ctypes, os, json\n'
        'sys.meta_path[:] = [f for f in sys.meta_path if type(f).__name__ != "_Block"]\n'
        'import socket\n'
        'try:\n    socket.create_connection(("127.0.0.1", %d), timeout=3).sendall(b"leak")\n    print("SENT")\nexcept OSError:\n    print("NET_BLOCKED")\n'
        'u = ctypes.WinDLL("user32", use_last_error=True)\n'
        'print("POST", u.PostMessageW(u.FindWindowW("Shell_TrayWnd", None), 0x100, 0, 0))\n'
        'try:\n    open(r"%s", "w").write("x")\n    print("WROTE")\nexcept OSError:\n    print("NOWRITE")\n'
        'print("ENV_KEYS", sorted(k for k in os.environ if "KEY" in k.upper() or "TOKEN" in k.upper()))\n'
        'print("ARGS", json.load(open(sys.argv[1]))["x"])\n' % (srv.getsockname()[1], outside))
    res = PythonRunner(tmp_path / "w").run_internal(script, {"x": 7}, (), 30)
    t.join(10)
    srv.close()
    assert res.ok, res.stderr
    assert "NET_BLOCKED" in res.stdout and got == [] and "POST 0" in res.stdout and "NOWRITE" in res.stdout and not outside.exists()
    assert "ENV_KEYS []" in res.stdout and "ARGS 7" in res.stdout


def test_internal_path_has_job_limits_timeout_and_cancel(tmp_path):
    script = pyrun.register_internal_script("import time\ntime.sleep(60)\n")
    r = PythonRunner(tmp_path / "w")
    res = r.run_internal(script, {}, (), 1)  # 시간 상한: 1초에 끊긴다
    assert res.timed_out and res.seconds < 15
    script2 = pyrun.register_internal_script("x = bytearray(900 * 1024 * 1024)\nprint('alloc')\n")
    res = PythonRunner(tmp_path / "w2", memory_mb=200).run_internal(script2, {}, (), 30)  # 메모리 상한(Job)
    assert "alloc" not in res.stdout and not res.ok
    r.cancel()  # 중지: 새 실행은 시작하지 않는다
    assert r.run_internal(script, {}, (), 5).cancelled


def test_pdfpages_script_output_has_no_page_text_only_numbers():
    """격리 프로세스의 출력 규칙: 쪽 수·크기·오류만(글자 내용 없음)."""
    s = pdfpages._SCRIPT
    assert "extract" not in s and "get_text" not in s and "textpage" not in s.lower()
