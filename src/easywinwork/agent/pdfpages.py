"""첨부 PDF의 쪽을 그림으로 그린다(pypdfium2 = PDFium 엔진). doc/specs/attachments.md.

첨부 PDF는 믿을 수 없는 파일이고 PDFium은 C 코드라 **앱 프로세스 안에서 그리지 않는다.** 우리가 쓴 고정 스크립트(`_SCRIPT`)를
제한 실행기(`pyrun.PythonRunner.run_internal`)의 격리(AppContainer + Job Object: 네트워크·작업 폴더 밖 파일·자식 프로세스·클립보드
차단, 시간·메모리 상한)에서 돌린다. 이 길은 AI의 `run_python`이 쓰는 길이 아니다(pypdfium2는 AI용 허용 패키지에 없다).

- 입력: 대화 작업 폴더의 첨부 사본(`att<N>.pdf`). 출력: 작업 폴더 `pages/att<N>/p<쪽>.png`.
- 격리 프로세스는 쪽 수·크기·오류 같은 짧은 값만 출력한다(쪽 글자 내용은 싣지 않는다).
- 격리를 못 걸거나 그리기에 실패하면 `PdfRender.fallback`이 True여서 부르는 쪽이 기존 스캔 JPEG 꺼내기로 물러난다.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from . import pyrun

LONG_SIDE = 1568  # 쪽을 그릴 때 긴 변(px). AI에 보내는 그림 상한(앱의 MAX_IMG_SIDE)과 같게 두어 다시 줄이지 않게 한다
MAX_PIXELS = 4_000_000  # 한 쪽 가로×세로 상한(아주 큰 도면 쪽을 줄여 그린다)
RENDER_TIMEOUT = 30.0  # 한 번 부름의 시간 상한(초)
EXTRA_PACKAGES = ("pypdfium2", "pypdfium2_raw", "pypdfium2_cfg")  # 내부 실행 길에서만 허용(AI용 ALLOWED_PACKAGES에는 없다)

_SCRIPT = r'''
import sys, os, json, math, zlib, struct
job = json.load(open(sys.argv[1], encoding="utf-8"))

def emit(d):
    sys.stdout.write(json.dumps(d, ensure_ascii=False) + "\n")
    sys.stdout.flush()

def png(w, h, rgb, stride):
    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    row = w * 3
    raw = bytearray()
    mv = memoryview(rgb)
    for y in range(h):
        raw += b"\x00"
        raw += mv[y * stride:y * stride + row]
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(bytes(raw), 6)) + chunk(b"IEND", b""))

try:
    import pypdfium2 as pdfium
except Exception as e:
    emit({"fatal": "no_engine", "detail": type(e).__name__})
    sys.exit(0)
try:
    pdf = pdfium.PdfDocument(job["pdf"])
except Exception as e:
    msg = str(e).lower()
    emit({"fatal": "password" if "password" in msg else "broken", "detail": type(e).__name__})
    sys.exit(0)
try:
    pdf.init_forms()  # 양식 칸(입력란)도 그리려면 쪽을 얻기 전에 부른다
except Exception:
    pass
total = len(pdf)
emit({"total": total})
os.makedirs(job["out_dir"], exist_ok=True)
for no in job["pages"]:
    if not (1 <= no <= total):
        emit({"page": no, "error": "range"})
        continue
    try:
        page = pdf[no - 1]
        pw, ph = page.get_size()
        if pw <= 0 or ph <= 0:
            emit({"page": no, "error": "empty"})
            continue
        scale = job["long_side"] / max(pw, ph)
        if pw * scale * ph * scale > job["max_pixels"]:
            scale = math.sqrt(job["max_pixels"] / (pw * ph))
        if min(pw, ph) * scale < 1:
            scale = 1.0 / min(pw, ph)
            if pw * scale * ph * scale > job["max_pixels"]:
                emit({"page": no, "error": "extreme"})
                continue
        bmp = page.render(scale=scale, rev_byteorder=True, fill_color=(255, 255, 255, 255), draw_annots=True, may_draw_forms=True)
        if bmp.n_channels != 3:
            emit({"page": no, "error": "format"})
            continue
        data = png(bmp.width, bmp.height, bmp.buffer, bmp.stride)
        dest = os.path.join(job["out_dir"], "p%d.png" % no)
        with open(dest, "wb") as f:
            f.write(data)
        emit({"page": no, "w": bmp.width, "h": bmp.height, "file": dest.replace("\\", "/"), "bytes": len(data)})
    except Exception as e:
        emit({"page": no, "error": "render", "detail": type(e).__name__})
'''
pyrun.register_internal_script(_SCRIPT)


@dataclass
class PdfRender:
    total: int | None = None  # PDF 전체 쪽 수(알아낸 경우)
    pages: dict[int, dict] = field(default_factory=dict)  # 쪽 → {"w","h","file","bytes"} (그려진 것)
    page_errors: dict[int, str] = field(default_factory=dict)  # 쪽 → 오류 코드(range·empty·extreme·format·render)
    fatal: str = ""  # password | broken | no_engine | isolation | timeout | cancelled | runner (문서 전체를 못 그림)
    detail: str = ""  # 사용자에게 보일 짧은 이유(내용 없음)

    @property
    def fallback(self) -> bool:
        """기존 스캔 JPEG 꺼내기로 물러날 수 있는 실패인가(암호는 물러나도 소용없다)."""
        return bool(self.fatal) and self.fatal != "password"


def render_pages(runner, pdf_name: str, workdir: Path, att_no: int, pages: list[int], timeout: float = RENDER_TIMEOUT) -> PdfRender:
    """작업 폴더의 `pdf_name`에서 `pages`(1부터)를 그려 `pages/att<att_no>/p<쪽>.png`로 저장한다. 실패는 예외 없이 PdfRender.fatal로."""
    out = PdfRender()
    if runner is None:
        out.fatal, out.detail = "runner", "격리 실행기가 없음"
        return out
    out_rel = "pages/att%d" % att_no
    try:
        (Path(workdir) / out_rel).mkdir(parents=True, exist_ok=True)  # 격리 실행 전에 만들어 둔다(작업 폴더 권한이 상속·부여된다)
        res = runner.run_internal(_SCRIPT, {"pdf": pdf_name, "pages": list(pages), "out_dir": out_rel, "long_side": LONG_SIDE,
                                            "max_pixels": MAX_PIXELS}, EXTRA_PACKAGES, timeout)
    except Exception as e:  # noqa: BLE001
        out.fatal, out.detail = "runner", "격리 실행을 시작하지 못함(%s)" % type(e).__name__
        return out
    if res.cancelled:
        out.fatal, out.detail = "cancelled", "사용자가 중지함"
        return out
    if res.timed_out:
        out.fatal, out.detail = "timeout", "그리는 데 %d초를 넘겨 중단함" % int(timeout)
        return out
    if res.error:
        out.fatal, out.detail = "isolation", res.error[:120]
        return out
    for line in (res.full_stdout or res.stdout).splitlines():
        try:
            d = json.loads(line)
        except ValueError:
            continue
        if not isinstance(d, dict):
            continue
        if d.get("fatal"):
            out.fatal = str(d["fatal"])
            out.detail = {"password": "암호가 걸려 있어 볼 수 없음", "broken": "PDF가 깨졌거나 열 수 없음",
                          "no_engine": "PDF 그리기 엔진을 쓸 수 없음"}.get(out.fatal, "그리지 못함")
        elif "total" in d:
            out.total = int(d["total"])
        elif "page" in d:
            n = int(d["page"])
            if d.get("error"):
                out.page_errors[n] = str(d["error"])
            elif d.get("file"):
                out.pages[n] = d
    if not res.ok and not out.fatal and not out.pages and not out.page_errors:
        out.fatal = "isolation"
        out.detail = "그리기 프로세스가 비정상 종료함(코드 %s)" % res.exit_code
    return out
