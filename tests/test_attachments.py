"""첨부 처리 시험: 검사(종류·크기·개수), 칩 미리보기, 스캔 PDF 그림 꺼내기. (AI에게 가는 목록·저장소는 test_attach_store.py)"""
import base64

import pytest

from easywinwork.agent import attachments as A


def _pdf(text: str) -> bytes:
    """글자 한 줄이 든 가장 작은 PDF를 직접 만든다."""
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 100] /Contents 4 0 R "
            b"/Resources << /Font << /F1 5 0 R >> >> >>"]
    stream = ("BT /F1 18 Tf 20 50 Td (%s) Tj ET" % text).encode("latin-1")
    objs.append(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
    objs.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    out, offs = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offs.append(len(out))
        out += b"%d 0 obj\n" % i + o + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    for o in offs:
        out += b"%010d 00000 n \n" % o
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF" % (len(objs) + 1, xref)
    return out


def test_check_rejects_bad_files(tmp_path):
    bad = tmp_path / "a.exe"
    bad.write_bytes(b"x")
    with pytest.raises(A.AttachmentError, match="지원하지 않는"):
        A.check(bad)
    with pytest.raises(A.AttachmentError, match="찾을 수 없습니다"):
        A.check(tmp_path / "없음.txt")
    ok = tmp_path / "a.txt"
    ok.write_text("x")
    with pytest.raises(A.AttachmentError, match="개까지"):
        A.check(ok, already=A.MAX_COUNT)


def test_check_size_limit(tmp_path, monkeypatch):
    p = tmp_path / "big.txt"
    p.write_bytes(b"x" * 100)
    monkeypatch.setattr(A, "MAX_BYTES", 50)
    with pytest.raises(A.AttachmentError, match="너무 큽니다"):
        A.check(p)


def test_csv_cp949_preview_and_utf8(tmp_path):
    p = tmp_path / "b.csv"
    p.write_bytes("바이어,수량\n가상바이어A,10\n".encode("cp949"))
    pr = A.prepare(A.check(p))
    assert pr.preview_rows[1] == ["가상바이어A", "10"]
    q = tmp_path / "c.csv"
    q.write_text("a,b\n1,2\n", encoding="utf-8-sig")
    assert A.prepare(A.check(q)).preview_rows[0] == ["a", "b"]
    u = tmp_path / "u.csv"
    u.write_bytes("가,나\n1,2\n".encode("utf-16"))  # 엑셀 '유니코드 텍스트'
    assert A.prepare(A.check(u)).preview_rows[0] == ["가", "나"]


def test_xlsx_preview_only_first_rows(tmp_path):
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.title = "접수"
    ws.append(["Style No", "수량"])
    for i in range(200):
        ws.append(["TEST-%03d" % i, i])
    wb.save(tmp_path / "r.xlsx")
    pr = A.prepare(A.check(tmp_path / "r.xlsx"))
    assert pr.preview_rows[1] == ["TEST-000", "0"] and len(pr.preview_rows) == A.PREVIEW_ROWS
    assert not hasattr(pr, "text")  # AI에게 보낼 글은 만들지 않는다(내용은 AI가 필요할 때 run_python으로 읽는다)


def test_text_preview_and_no_ai_text(tmp_path):
    (tmp_path / "l.txt").write_text("가" * 5000, encoding="utf-8")
    pr = A.prepare(A.check(tmp_path / "l.txt"))
    assert len(pr.preview_text) == 2000 and pr.notes == []


def test_pdf_preview_text_and_empty_note(tmp_path):
    (tmp_path / "t.pdf").write_bytes(_pdf("Hello Fiti"))
    assert "Hello Fiti" in A.prepare(A.check(tmp_path / "t.pdf")).preview_text
    (tmp_path / "e.pdf").write_bytes(_pdf(""))
    pr = A.prepare(A.check(tmp_path / "e.pdf"))
    assert pr.preview_image is None and any("글자가 없는 PDF" in n for n in pr.notes)


def test_broken_xlsx_gives_korean_error(tmp_path):
    (tmp_path / "x.xlsx").write_bytes(b"not a zip")
    with pytest.raises(A.AttachmentError, match="읽지 못했습니다"):
        A.prepare(A.check(tmp_path / "x.xlsx"))


def test_docx_pptx_accepted(tmp_path):
    for n in ("a.docx", "b.pptx"):
        (tmp_path / n).write_bytes(b"PK")
        assert A.check(tmp_path / n).kind == "doc"
        assert A.prepare(A.check(tmp_path / n)).preview_text


# ---------------------------------------------------------------- 스캔 PDF 그림 꺼내기
def _jpeg_bytes(w=300, h=400):
    from PySide6.QtCore import QBuffer, QIODevice
    from PySide6.QtGui import QColor, QImage

    img = QImage(w, h, QImage.Format.Format_RGB888)
    img.fill(QColor(200, 220, 255))
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "JPEG")
    return bytes(buf.data())


def _decode_png(png: bytes):
    import struct
    import zlib

    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    pos, idat, hdr = 8, b"", None
    while pos < len(png):
        n, tag = struct.unpack(">I4s", png[pos:pos + 8])
        data = png[pos + 8:pos + 8 + n]
        assert struct.unpack(">I", png[pos + 8 + n:pos + 12 + n])[0] == (zlib.crc32(tag + data) & 0xFFFFFFFF)
        if tag == b"IHDR":
            hdr = struct.unpack(">IIBBBBB", data)
        elif tag == b"IDAT":
            idat += data
        pos += 12 + n
    return hdr, zlib.decompress(idat)


def test_scanned_pdf_preview_and_view_attachment_images(tmp_path):
    from pdf_builder import build_pdf

    from easywinwork.agent.attach_store import AttachmentStore

    raw = bytes([10, 20, 30]) * (40 * 30)
    pdf = build_pdf([{"image": ("jpeg", 300, 400, _jpeg_bytes())}, {"text": "Receipt request form"},
                     {"image": ("rgb", 40, 30, raw)}, {"image": ("gray", 40, 30, bytes([128]) * (40 * 30))}])
    p = tmp_path / "scan.pdf"
    p.write_bytes(pdf)
    pr = A.prepare(A.check(p))
    assert pr.preview_image and pr.preview_image[0] == "image/jpeg"  # 첫 쪽이 스캔이면 칩 미리보기 그림
    store = AttachmentStore(tmp_path / "w")
    store.render_pdf = False  # 쪽 그리기(15번)를 끄고 물러나는 길(쪽에 든 스캔 그림 꺼내기)을 시험한다
    it = store.add(A.check(p))
    assert "4쪽" in it.meta and "Receipt" not in it.meta  # 목록에는 내용이 없다
    text, imgs = store.view(1, [1, 2, 3, 4])
    mimes = [m for m, _ in imgs]
    assert mimes == ["image/jpeg", "image/png", "image/png"]  # 2쪽은 글자 쪽이라 그림 없음
    assert "2쪽: 그림으로 꺼낼 수 없음" in text
    assert base64.b64decode(imgs[0][1])[:2] == b"\xff\xd8"
    hdr, px = _decode_png(base64.b64decode(imgs[1][1]))
    assert hdr[:2] == (40, 30) and hdr[3] == 2 and len(px) == 30 * (1 + 40 * 3) and px[1:4] == bytes([10, 20, 30])
    hdr, px = _decode_png(base64.b64decode(imgs[2][1]))
    assert hdr[3] == 0 and px[1] == 128


def test_view_limits_and_unsupported_filter(tmp_path):
    from pdf_builder import build_pdf

    from easywinwork.agent import attach_store as S

    j = _jpeg_bytes(50, 50)
    (tmp_path / "many.pdf").write_bytes(build_pdf([{"image": ("jpeg", 50, 50, j)} for _ in range(S.MAX_VIEW_PAGES + 3)]))
    store = S.AttachmentStore(tmp_path / "w")
    store.render_pdf = False  # 물러나는 길 시험(쪽 그리기는 test_15_pdf_pages)
    store.add(A.check(tmp_path / "many.pdf"))
    _, imgs = store.view(1, list(range(1, 9)))
    assert len(imgs) == S.MAX_VIEW_PAGES  # 한 번에 볼 수 있는 쪽 수 상한
    bad = build_pdf([{"image": ("jpeg", 50, 50, j)}]).replace(b"/DCTDecode", b"/CCITTFaxDecode")
    (tmp_path / "ccitt.pdf").write_bytes(bad)
    store2 = S.AttachmentStore(tmp_path / "w2")
    store2.render_pdf = False
    store2.add(A.check(tmp_path / "ccitt.pdf"))
    text, imgs = store2.view(1)
    assert imgs == [] and "지원하지 않는 그림 방식" in text
