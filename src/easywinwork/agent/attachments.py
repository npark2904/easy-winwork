"""채팅 첨부: 검사(종류·크기·개수) → 칩·미리보기용으로 훑기. 내용은 AI에게 글로 넣지 않는다.

명세: doc/specs/attachments.md(2026-12-13 개편), doc/specs/chat-ui.md 7장. 이전에는 첨부 내용을 글로 바꿔 요청에 통째로 넣었으나
(300행 잘림 등이 조용히 누락되고 요청이 없어도 토큰을 썼다), 이제는 파일을 대화 작업 폴더에 복사하고 **목록**만 알린다
(`attach_store.py`). AI는 필요할 때 `run_python`(제한 실행기, `pyrun.py`)으로 읽는다. 첨부 내용은 **데이터**다.
이 모듈의 `prepare`는 화면의 칩·미리보기용으로만 쓴다.
`view_attachment`의 PDF 쪽 보기는 평소 `pdfpages.py`가 격리된 별도 프로세스에서 PDFium(pypdfium2)으로 쪽을 그대로 그린다(도표·벡터·팩스형 스캔 포함).
스캔 PDF 쪽 그림 꺼내기(`scan_image_of_page`)는 칩 미리보기와, 그리기를 못 할 때(격리 실패·깨진 쪽)의 물러나는 길에 쓴다: pypdf만으로
JPEG(DCT)는 그대로, 8비트 RGB/회색 Flate는 PNG로 감싼다. 그 밖의 방식(CCITT·JBIG2·JPX 등)은 못 바꾸고 안내만 한다.
"""
from __future__ import annotations

import csv
import io
import struct
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

MAX_BYTES = 20 * 1024 * 1024  # 파일 하나 20MB(임시값, chat-ui.md 11장)
MAX_COUNT = 5  # 한 요청에 5개
MAX_SCAN_BYTES = 4_500_000  # 미리보기용 스캔 그림 하나 상한(넘으면 건너뜀)
MIN_PAGE_CHARS = 10  # 이보다 글자가 적은 쪽은 스캔 쪽으로 본다
PREVIEW_ROWS, PREVIEW_COLS = 50, 12
MAX_VIEW_PAGES_NOTE = 5  # attach_store.MAX_VIEW_PAGES와 같게(순환 import 피하려고 따로 둠)
PREVIEW_READ_BYTES = 256 * 1024  # 미리보기를 위해 읽는 앞부분 크기(큰 파일을 통째로 읽지 않는다)

IMAGE_EXT = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif",
             ".webp": "image/webp", ".bmp": "image/bmp", ".tif": "image/tiff", ".tiff": "image/tiff",
             ".ico": "image/x-icon", ".svg": "image/svg+xml"}  # 앞 다섯(png·jpeg·gif·webp)만 AI가 바로 받는다. 나머지는 view가 PNG로 바꿔 보여 준다
TEXT_EXT = {".txt", ".md", ".log", ".json", ".csv", ".tsv"}
DOC_EXT = {".docx", ".pptx", ".hwpx", ".html", ".htm", ".mht", ".mhtml"}  # html·mht(웹 문서)도 문서로 받는다: 글·표는 run_python, 그림은 view_attachment
LEGACY_EXT = {".xls": "sheet", ".doc": "doc", ".ppt": "doc", ".hwp": "doc"}  # 그 PC의 오피스·한글로 바꿔 읽는다(agent/legacy.py)
KIND_LABEL = {"image": "이미지", "sheet": "표", "text": "글", "pdf": "PDF", "doc": "문서"}


class AttachmentError(ValueError):
    """사용자에게 그대로 보여 줄 수 있는 한국어 메시지."""


@dataclass
class Attachment:
    path: str
    name: str
    size: int
    kind: str  # image | sheet | text | pdf
    legacy: bool = False  # 옛 형식(xls·doc·ppt·hwp): 읽기 전에 convert_legacy로 새 형식으로 바꾼다


@dataclass
class Prepared:
    att: Attachment
    preview_rows: list[list[str]] = field(default_factory=list)  # 표 미리보기
    preview_text: str = ""
    notes: list[str] = field(default_factory=list)  # 사용자에게 알릴 점
    preview_image: tuple[str, bytes] | None = None  # (mime, bytes) 미리보기 그림(스캔 PDF 첫 쪽)
    meta: str = ""  # AI에게 알릴 목록 정보(시트 이름·쪽 수 등, attach_store.describe)


def check(path: str | Path, already: int = 0) -> Attachment:
    p = Path(path)
    if already >= MAX_COUNT:
        raise AttachmentError("한 번에 첨부할 수 있는 파일은 %d개까지입니다." % MAX_COUNT)
    if not p.is_file():
        raise AttachmentError("파일을 찾을 수 없습니다: %s" % p.name)
    ext = p.suffix.lower()
    size = p.stat().st_size
    if ext in IMAGE_EXT:
        kind = "image"
    elif ext == ".xlsx":
        kind = "sheet"
    elif ext in TEXT_EXT:
        kind = "sheet" if ext in (".csv", ".tsv") else "text"
    elif ext == ".pdf":
        kind = "pdf"
    elif ext in DOC_EXT:
        kind = "doc"
    elif ext in LEGACY_EXT:
        kind = LEGACY_EXT[ext]
    else:
        raise AttachmentError("지원하지 않는 파일 형식입니다(%s). xlsx, xls, csv, pdf, docx, doc, pptx, ppt, hwpx, hwp, html, mht, 이미지(png·jpg·gif·webp·bmp·tif·ico·svg), txt를 "
                              "첨부할 수 있습니다." % (ext or "확장자 없음"))
    if size > MAX_BYTES:
        raise AttachmentError("파일이 너무 큽니다(%.1fMB). 한 파일은 %dMB까지입니다." % (size / 1048576, MAX_BYTES // 1048576))
    return Attachment(str(p), p.name, size, kind, legacy=ext in LEGACY_EXT)


def convert_legacy(att: Attachment, runner=None) -> tuple[Attachment, str]:
    """옛 형식 첨부를 새 형식 임시 파일로 바꾼 Attachment와 알림 글. 실패하면 AttachmentError(사용자용 글)."""
    from .legacy import ConvertError, convert

    try:
        path, note = convert(att.path, runner)
    except ConvertError as e:
        raise AttachmentError(str(e)) from e
    p = Path(path)
    return Attachment(str(p), Path(att.name).stem + p.suffix, p.stat().st_size, att.kind), note


def _decode(raw: bytes) -> str:
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16", errors="replace")
    for enc in ("utf-8-sig", "cp949"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _png(w: int, h: int, channels: int, raw: bytes) -> bytes:
    """8비트 회색(1)/RGB(3) 원시 픽셀 → PNG. (Pillow 없이)"""
    if len(raw) < w * h * channels:
        raise ValueError("픽셀 자료가 모자랍니다")
    stride = w * channels
    body = b"".join(b"\x00" + raw[y * stride:(y + 1) * stride] for y in range(h))

    def chunk(tag: bytes, data: bytes) -> bytes:
        c = struct.pack(">I", len(data)) + tag + data
        return c + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 0 if channels == 1 else 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(body, 6)) + chunk(b"IEND", b""))


def _channels(obj) -> int | None:
    cs = obj.get("/ColorSpace")
    if hasattr(cs, "get_object"):
        cs = cs.get_object()
    if isinstance(cs, list) and cs:  # [/ICCBased stream] 등
        head = str(cs[0])
        if head == "/ICCBased":
            n = cs[1].get_object().get("/N")
            return int(n) if n in (1, 3) else None
        cs = head
    return {"/DeviceRGB": 3, "/CalRGB": 3, "/DeviceGray": 1, "/CalGray": 1}.get(str(cs))


def scan_image_of_page(page) -> tuple[tuple[str, bytes] | None, str]:
    """PDF 한 쪽에서 가장 큰 그림(스캔본)을 (mime, bytes)로 꺼낸다. 못 하면 (None, 이유)."""
    try:
        xo = (page.get("/Resources") or {}).get("/XObject")
        xo = xo.get_object() if xo is not None else {}
    except Exception:  # noqa: BLE001
        return None, "쪽 자원을 읽지 못함"
    best = None
    for _, ref in xo.items():
        o = ref.get_object()
        if o.get("/Subtype") != "/Image":
            continue
        area = int(o.get("/Width", 0)) * int(o.get("/Height", 0))
        if best is None or area > best[0]:
            best = (area, o)
    if best is None:
        return None, "쪽에 그림이 없음(글자도 그림도 없는 쪽이거나 벡터 그림)"
    o = best[1]
    flt = o.get("/Filter")
    flt = flt[-1] if isinstance(flt, list) and flt else flt
    w, h = int(o["/Width"]), int(o["/Height"])
    try:
        if flt == "/DCTDecode":
            return ("image/jpeg", o.get_data()), ""
        if flt in ("/FlateDecode", None) and int(o.get("/BitsPerComponent", 8)) == 8:
            ch = _channels(o)
            if ch:
                return ("image/png", _png(w, h, ch, o.get_data())), ""
    except Exception as e:  # noqa: BLE001
        return None, "그림을 풀지 못함(%s)" % type(e).__name__
    return None, "지원하지 않는 그림 방식(%s)" % (str(flt).lstrip("/") or "알 수 없음")


def prepare(att: Attachment, image_loader: Callable[[str], tuple[str, bytes]] | None = None,
            image_shrinker: Callable[[str, bytes], tuple[str, bytes]] | None = None) -> Prepared:
    """칩·미리보기용으로 앞부분만 훑는다(AI에게 보낼 글은 만들지 않는다). image_loader는 호환용(쓰지 않음).
    image_shrinker(mime, bytes)->(mime, bytes)는 스캔 PDF 첫 쪽 그림을 줄일 때 쓴다(없으면 크기 상한만 확인)."""
    pr = Prepared(att)
    p = Path(att.path)
    ext = p.suffix.lower()
    try:
        if att.kind == "image":
            pr.preview_text = "이미지"
        elif ext == ".xlsx":
            from openpyxl import load_workbook

            wb = load_workbook(str(p), read_only=True, data_only=True)
            try:
                ws = wb.worksheets[0] if wb.worksheets else None
                rows = []
                if ws is not None:
                    for row in ws.iter_rows(values_only=True, max_row=PREVIEW_ROWS * 2):
                        cells = ["" if v is None else str(v) for v in row]
                        while cells and not cells[-1]:
                            cells.pop()
                        if cells:
                            rows.append(cells)
                pr.preview_rows = [r[:PREVIEW_COLS] for r in rows[:PREVIEW_ROWS]]
            finally:
                wb.close()
        elif att.kind == "sheet":  # csv / tsv
            with open(p, "rb") as f:
                text = _decode(f.read(PREVIEW_READ_BYTES))
            delim = "\t" if ext == ".tsv" else ","
            rows = [r for r in csv.reader(io.StringIO(text), delimiter=delim) if any(c.strip() for c in r)]
            pr.preview_rows = [r[:PREVIEW_COLS] for r in rows[:PREVIEW_ROWS]]
        elif att.kind == "text":
            with open(p, "rb") as f:
                pr.preview_text = _decode(f.read(PREVIEW_READ_BYTES))[:2000]
        elif att.kind == "pdf":
            from pypdf import PdfReader

            reader = PdfReader(str(p), strict=False)
            pages = list(reader.pages)[:3]
            texts = [(pg.extract_text() or "").strip() for pg in pages]
            pr.preview_text = "\n".join(t for t in texts if t)[:2000]
            if pages and len(texts[0]) < MIN_PAGE_CHARS:  # 첫 쪽에 글자가 없으면 스캔본일 수 있다: 그림을 미리보기로
                img, _ = scan_image_of_page(pages[0])
                if img is not None:
                    if image_shrinker:
                        img = image_shrinker(*img)
                    if len(img[1]) <= MAX_SCAN_BYTES:
                        pr.preview_image = img
                        pr.notes.append("스캔본으로 보입니다. AI가 필요할 때 쪽 그림으로 읽습니다(한 번에 최대 %d쪽)." % MAX_VIEW_PAGES_NOTE)
                if pr.preview_image is None and not pr.preview_text:
                    pr.notes.append("글자가 없는 PDF입니다(스캔본이거나 그림 쪽). AI는 필요할 때 쪽을 그림으로 봅니다.")
        elif att.kind == "doc":
            low = att.name.lower()
            pr.preview_text = ("한글 문서" if low.endswith(".hwpx") else
                               "웹 문서" if low.endswith((".html", ".htm", ".mht", ".mhtml")) else "워드·파워포인트 문서")
    except AttachmentError:
        raise
    except Exception as e:  # noqa: BLE001 - 깨진 파일 등은 사용자에게 알리고 첨부에서 뺀다
        raise AttachmentError("%s을(를) 읽지 못했습니다: %s" % (att.name, type(e).__name__)) from e
    return pr
