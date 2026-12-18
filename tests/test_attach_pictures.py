"""첨부 속 그림 보기 시험: 그림 파일 형식(tif·ico·svg·bmp), 문서(docx·pptx·xlsx·hwpx·html·mht) 속 그림 목록·위치·도표 표시,
작업 폴더 `pictures/att<N>/`, 상한·경로 조작·압축 폭탄 방어, EMF 변환(Windows GDI+). 시험 문서는 모두 이 파일 안에서 zipfile로 만든다(가상 데이터).
명세: doc/specs/attachments.md '문서 속 그림 보기'."""
from __future__ import annotations

import base64
import ctypes
import json
import struct
import sys
import zipfile
import zlib
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

from easywinwork.agent import attach_store as S  # noqa: E402
from easywinwork.agent import attachments as A  # noqa: E402
from easywinwork.agent import docpics  # noqa: E402


# ------------------------------------------------------------------ 견본 만들기
def png(color=(200, 30, 30), w=4, h=3) -> bytes:
    def chunk(t, d):
        c = struct.pack(">I", len(d)) + t + d
        return c + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    raw = b"".join(b"\x00" + bytes(color) * w for _ in range(h))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


RED, GREEN, BLUE = png((255, 0, 0), 4, 3), png((0, 255, 0), 5, 2), png((0, 0, 255), 6, 6)
HEAD = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
NS_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
NS_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
NS_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
NS_P = "http://schemas.openxmlformats.org/presentationml/2006/main"
NS_C = "http://schemas.openxmlformats.org/drawingml/2006/chart"
NS_PIC = "http://schemas.openxmlformats.org/drawingml/2006/picture"
NS_XDR = "http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing"
NS_S = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
RELS_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
T_IMG = NS_R + "/image"


def rels(*items) -> str:
    """items: (id, type 끝, target[, 'External'])"""
    body = ""
    for it in items:
        mode = ' TargetMode="External"' if len(it) > 3 else ""
        body += '<Relationship Id="%s" Type="%s/%s" Target="%s"%s/>' % (it[0], NS_R, it[1], it[2], mode)
    return HEAD + '<Relationships xmlns="%s">%s</Relationships>' % (RELS_NS, body)


def write_zip(path: Path, files: dict) -> Path:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for k, v in files.items():
            z.writestr(k, v)
    return path


def docx_pic(rid: str, descr: str = "") -> str:
    return ('<w:r><w:drawing><a:graphic xmlns:a="%s"><a:graphicData><pic:pic xmlns:pic="%s"><pic:nvPicPr><pic:cNvPr id="1" name="x" descr="%s"/></pic:nvPicPr>'
            '<pic:blipFill><a:blip xmlns:r="%s" r:embed="%s"/></pic:blipFill></pic:pic></a:graphicData></a:graphic></w:drawing></w:r>'
            % (NS_A, NS_PIC, descr, NS_R, rid))


def docx_chart(rid: str) -> str:
    return ('<w:r><w:drawing><a:graphic xmlns:a="%s"><a:graphicData><c:chart xmlns:c="%s" xmlns:r="%s" r:id="%s"/></a:graphicData></a:graphic></w:drawing></w:r>'
            % (NS_A, NS_C, NS_R, rid))


def make_docx(path: Path) -> Path:
    body = ('<w:p><w:r><w:t>1장 개요 문단입니다</w:t></w:r></w:p>'
            '<w:p>%s</w:p>'
            '<w:p><w:r><w:t>2장 결과 표를 그림으로 붙임 그리고 아주 긴 문단 제목이 이어집니다 끝</w:t></w:r></w:p>'
            '<w:p>%s</w:p><w:p>%s</w:p>' % (docx_pic("rId5", "공정 사진"), docx_pic("rId6"), docx_chart("rId7")))
    doc = HEAD + '<w:document xmlns:w="%s"><w:body>%s</w:body></w:document>' % (NS_W, body)
    hdr = HEAD + '<w:hdr xmlns:w="%s"><w:p>%s</w:p></w:hdr>' % (NS_W, docx_pic("rId1"))
    return write_zip(path, {
        "word/document.xml": doc, "word/header1.xml": hdr,
        "word/_rels/document.xml.rels": rels(("rId5", "image", "media/image1.png"), ("rId6", "image", "media/image2.png"), ("rId7", "chart", "charts/chart1.xml")),
        "word/_rels/header1.xml.rels": rels(("rId1", "image", "media/logo.png")),
        "word/media/image1.png": RED, "word/media/image2.png": GREEN, "word/media/logo.png": BLUE,
        "word/media/orphan.png": png((1, 2, 3)),
        "word/charts/chart1.xml": HEAD + '<c:chartSpace xmlns:c="%s"/>' % NS_C,
    })


def pptx_pic(rid: str, descr: str = "") -> str:
    return ('<p:pic><p:nvPicPr><p:cNvPr id="2" name="그림 1" descr="%s"/></p:nvPicPr><p:blipFill><a:blip r:embed="%s"/></p:blipFill></p:pic>' % (descr, rid))


def make_pptx(path: Path) -> Path:
    def slide(inner):
        return HEAD + '<p:sld xmlns:p="%s" xmlns:a="%s" xmlns:r="%s"><p:cSld><p:spTree>%s</p:spTree></p:cSld></p:sld>' % (NS_P, NS_A, NS_R, inner)
    pres = (HEAD + '<p:presentation xmlns:p="%s" xmlns:r="%s"><p:sldIdLst><p:sldId id="256" r:id="rId2"/><p:sldId id="257" r:id="rId1"/></p:sldIdLst></p:presentation>' % (NS_P, NS_R))
    chart = ('<p:graphicFrame><a:graphic><a:graphicData><c:chart xmlns:c="%s" r:id="rId9"/></a:graphicData></a:graphic></p:graphicFrame>' % NS_C)
    layout = HEAD + '<p:sldLayout xmlns:p="%s" xmlns:a="%s" xmlns:r="%s"><p:cSld><p:spTree>%s</p:spTree></p:cSld></p:sldLayout>' % (NS_P, NS_A, NS_R, pptx_pic("rId1"))
    return write_zip(path, {
        "ppt/presentation.xml": pres,
        "ppt/_rels/presentation.xml.rels": rels(("rId1", "slide", "slides/slide1.xml"), ("rId2", "slide", "slides/slide2.xml")),
        "ppt/slides/slide1.xml": slide(pptx_pic("rId1", "첫 파일")),                 # 발표 순서로는 2번째 슬라이드
        "ppt/slides/_rels/slide1.xml.rels": rels(("rId1", "image", "../media/image1.png")),
        "ppt/slides/slide2.xml": slide(pptx_pic("rId1") + chart),                  # 발표 순서로는 1번째 슬라이드
        "ppt/slides/_rels/slide2.xml.rels": rels(("rId1", "image", "../media/image2.png"), ("rId9", "chart", "../charts/chart3.xml")),
        "ppt/slideLayouts/slideLayout1.xml": layout, "ppt/slideLayouts/slideLayout2.xml": layout,
        "ppt/slideLayouts/_rels/slideLayout1.xml.rels": rels(("rId1", "image", "../media/logo.png")),
        "ppt/slideLayouts/_rels/slideLayout2.xml.rels": rels(("rId1", "image", "../media/logo.png")),
        "ppt/media/image1.png": RED, "ppt/media/image2.png": GREEN, "ppt/media/logo.png": BLUE,
        "ppt/charts/chart3.xml": HEAD + '<c:chartSpace xmlns:c="%s"/>' % NS_C,
    })


def make_xlsx(path: Path) -> Path:
    wb = (HEAD + '<workbook xmlns="%s" xmlns:r="%s"><sheets><sheet name="접수대장" sheetId="1" r:id="rId1"/><sheet name="요약" sheetId="2" r:id="rId2"/></sheets></workbook>' % (NS_S, NS_R))
    sheet = HEAD + '<worksheet xmlns="%s" xmlns:r="%s"><drawing r:id="rId1"/></worksheet>' % (NS_S, NS_R)
    drawing = (HEAD + '<xdr:wsDr xmlns:xdr="%s" xmlns:a="%s" xmlns:r="%s" xmlns:c="%s">'
               '<xdr:twoCellAnchor><xdr:from><xdr:col>2</xdr:col><xdr:row>4</xdr:row></xdr:from><xdr:pic><xdr:nvPicPr><xdr:cNvPr id="2" name="x" descr="도장"/></xdr:nvPicPr>'
               '<xdr:blipFill><a:blip r:embed="rId1"/></xdr:blipFill></xdr:pic></xdr:twoCellAnchor>'
               '<xdr:twoCellAnchor><xdr:from><xdr:col>27</xdr:col><xdr:row>0</xdr:row></xdr:from><xdr:graphicFrame><a:graphic><a:graphicData><c:chart r:id="rId2"/></a:graphicData></a:graphic></xdr:graphicFrame></xdr:twoCellAnchor>'
               '</xdr:wsDr>' % (NS_XDR, NS_A, NS_R, NS_C))
    return write_zip(path, {
        "xl/workbook.xml": wb, "xl/_rels/workbook.xml.rels": rels(("rId1", "worksheet", "worksheets/sheet1.xml"), ("rId2", "worksheet", "worksheets/sheet2.xml")),
        "xl/worksheets/sheet1.xml": sheet, "xl/worksheets/sheet2.xml": HEAD + '<worksheet xmlns="%s"/>' % NS_S,
        "xl/worksheets/_rels/sheet1.xml.rels": rels(("rId1", "drawing", "../drawings/drawing1.xml")),
        "xl/drawings/drawing1.xml": drawing,
        "xl/drawings/_rels/drawing1.xml.rels": rels(("rId1", "image", "../media/image1.png"), ("rId2", "chart", "../charts/chart1.xml")),
        "xl/media/image1.png": RED, "xl/media/cellpic.png": GREEN,
        "xl/charts/chart1.xml": HEAD + '<c:chartSpace xmlns:c="%s"/>' % NS_C,
    })


def make_hwpx(path: Path) -> Path:
    sec = (HEAD + '<hs:sec xmlns:hs="urn:hs" xmlns:hp="urn:hp" xmlns:hc="urn:hc"><hp:p><hp:run><hp:pic><hc:img binaryItemIDRef="image2"/></hp:pic></hp:run></hp:p>'
           '<hp:p><hp:run><hp:pic><hc:img binaryItemIDRef="image1"/></hp:pic></hp:run></hp:p></hs:sec>')
    hpf = (HEAD + '<opf:package xmlns:opf="urn:opf"><opf:manifest><opf:item id="image1" href="BinData/image1.png"/><opf:item id="image2" href="BinData/image2.png"/>'
           '</opf:manifest></opf:package>')
    return write_zip(path, {"Contents/section0.xml": sec, "Contents/content.hpf": hpf, "BinData/image1.png": RED, "BinData/image2.png": GREEN})


def make_html(path: Path, with_siblings: bool = True) -> Path:
    data = "data:image/png;base64," + base64.b64encode(GREEN).decode()
    html = ('<html><body><h1>보고</h1><img src="%s" alt="내장 그림">'
            '<p>글</p><img src="images/a.png" alt="옆 폴더">'
            '<img src="https://example.invalid/x.png">'
            '<img src="../secret.png"><img src="missing.png">'
            '<svg width="10" height="10"><rect width="10" height="10"/></svg></body></html>' % data)
    path.write_text(html, encoding="utf-8")
    if with_siblings:
        (path.parent / "images").mkdir(exist_ok=True)
        (path.parent / "images" / "a.png").write_bytes(RED)
    (path.parent.parent / "secret.png").write_bytes(BLUE)  # 폴더 밖: 가져오면 안 된다
    return path


def make_mht(path: Path) -> Path:
    def b64(b):
        return "\r\n".join(base64.encodebytes(b).decode().splitlines())
    text = ('MIME-Version: 1.0\r\nContent-Type: multipart/related; boundary="BB"; type="text/html"\r\n\r\n'
            '--BB\r\nContent-Type: text/html; charset="utf-8"\r\nContent-Transfer-Encoding: 8bit\r\nContent-Location: file:///x/index.html\r\n\r\n'
            '<html><body><img src="cid:img1@x" alt="로고"><img src="pics/b.png"><img src="https://example.invalid/r.png"></body></html>\r\n'
            '--BB\r\nContent-Type: image/png\r\nContent-Transfer-Encoding: base64\r\nContent-ID: <img1@x>\r\n\r\n' + b64(RED) + '\r\n'
            '--BB\r\nContent-Type: image/png\r\nContent-Transfer-Encoding: base64\r\nContent-Location: http://host/pics/b.png\r\n\r\n' + b64(GREEN) + '\r\n'
            '--BB\r\nContent-Type: image/png\r\nContent-Transfer-Encoding: base64\r\nContent-Location: http://host/other.png\r\n\r\n' + b64(BLUE) + '\r\n'
            '--BB--\r\n')
    path.write_bytes(text.encode("utf-8"))
    return path


def make_emf() -> bytes:
    g = ctypes.WinDLL("gdi32")
    g.CreateEnhMetaFileW.restype = ctypes.c_void_p
    g.CreateEnhMetaFileW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_void_p, ctypes.c_wchar_p]
    g.Rectangle.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int]
    g.CloseEnhMetaFile.restype = ctypes.c_void_p
    g.CloseEnhMetaFile.argtypes = [ctypes.c_void_p]
    g.GetEnhMetaFileBits.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p]
    g.DeleteEnhMetaFile.argtypes = [ctypes.c_void_p]
    rect = (ctypes.c_int * 4)(0, 0, 4000, 3000)  # 0.01mm 단위 틀(40×30mm)
    g.CreateEnhMetaFileW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_void_p, ctypes.c_wchar_p]
    hdc = g.CreateEnhMetaFileW(None, None, ctypes.cast(rect, ctypes.c_void_p), None)
    g.Rectangle(hdc, 10, 10, 200, 100)
    hemf = g.CloseEnhMetaFile(hdc)
    n = g.GetEnhMetaFileBits(hemf, 0, None)
    buf = ctypes.create_string_buffer(n)
    g.GetEnhMetaFileBits(hemf, n, buf)
    g.DeleteEnhMetaFile(hemf)
    return buf.raw


@pytest.fixture
def store(tmp_path):
    return S.AttachmentStore(tmp_path / "work")


def png_of(msg_images):
    return base64.b64decode(msg_images[1])


# ------------------------------------------------------------------ 받는 형식
def test_check_accepts_new_picture_and_web_formats_but_not_standalone_emf(tmp_path):
    for name, kind in (("a.tif", "image"), ("a.TIFF", "image"), ("a.ico", "image"), ("a.svg", "image"), ("a.bmp", "image"),
                       ("a.html", "doc"), ("a.htm", "doc"), ("a.mht", "doc"), ("a.mhtml", "doc")):
        p = tmp_path / name
        p.write_bytes(b"x")
        assert A.check(p).kind == kind, name
    for name in ("a.emf", "a.wmf", "a.heic"):
        p = tmp_path / name
        p.write_bytes(b"x")
        with pytest.raises(A.AttachmentError, match="지원하지 않는"):
            A.check(p)


def test_sniff_and_sizes():
    assert docpics.sniff(RED) == "png" and docpics.image_size(RED) == (4, 3)
    assert docpics.sniff(b"BM" + b"\0" * 30) == "bmp"
    assert docpics.sniff(b'<?xml version="1.0"?><svg xmlns=""/>') == "svg"
    assert docpics.sniff(b"hello") is None
    ico = b"\x00\x00\x01\x00\x01\x00" + bytes([16, 0]) + b"\0" * 8
    assert docpics.sniff(ico) == "ico" and docpics.image_size(ico) == (16, 256)
    tif = b"II*\x00\x08\x00\x00\x00" + struct.pack("<H", 2) + struct.pack("<HHII", 256, 3, 1, 7) + struct.pack("<HHII", 257, 3, 1, 5) + b"\0" * 4
    assert docpics.sniff(tif) == "tiff" and docpics.image_size(tif) == (7, 5)


# ------------------------------------------------------------------ 그림 파일(첨부 자체)
def test_bmp_without_converter_says_cannot_and_with_converter_gives_png(store, tmp_path):
    p = tmp_path / "a.bmp"
    p.write_bytes(b"BM" + struct.pack("<I", 100) + b"\0" * 4 + struct.pack("<I", 54) + struct.pack("<I", 40) + struct.pack("<ii", 3, -2) + b"\0" * 40)
    it = store.add(A.check(p))
    assert "3×2" in it.meta and "PNG로 바꿔" in it.meta
    r = store.view_info(1)
    assert not r.ok and r.images == [] and "앱 밖" in r.message
    store.to_png = lambda data: RED
    r = store.view_info(1)
    assert r.ok and r.images[0][0] == "image/png" and png_of(r.images[0]) == RED


def test_image_format_is_decided_by_content_not_extension(store, tmp_path):
    p = tmp_path / "real.png"  # 이름은 png지만 내용은 gif
    p.write_bytes(b"GIF89a" + b"\x03\x00\x02\x00" + b"\0" * 20)
    store.add(A.check(p))
    r = store.view_info(1)
    assert r.ok and r.images[0][0] == "image/gif"


def test_svg_and_tif_attachments_use_converter(store, tmp_path):
    seen = []
    store.to_png = lambda data: seen.append(data[:8]) or RED
    p = tmp_path / "d.svg"
    p.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="5" height="5"/>', encoding="utf-8")
    store.add(A.check(p))
    q = tmp_path / "e.tif"
    q.write_bytes(b"II*\x00\x08\x00\x00\x00\x00\x00" + b"\0" * 10)
    store.add(A.check(q))
    assert store.view_info(1).ok and store.view_info(2).ok and len(seen) == 2


# ------------------------------------------------------------------ docx
def test_docx_list_positions_chart_and_view(store, tmp_path):
    it = store.add(A.check(make_docx(tmp_path / "보고.docx")))
    assert "그림 파일 4개" in it.meta and "view_attachment" in it.meta
    r = store.view_info(1)
    assert r.ok
    msg = r.message
    assert "속 그림 4개" in msg
    assert "image1.png PNG 4×3" in msg and "본문 1번째 그림, 앞 문단 «1장 개요 문단입니다»" in msg and "설명 «공정 사진»" in msg
    assert "본문 2번째 그림, 앞 문단 «2장 결과 표를 그림으로 붙임 그리고 아주 긴 문단 제…»" in msg  # 앞 30자
    assert "logo.png" in msg and "머리글·바닥글(header1.xml)" in msg
    assert "orphan.png" in msg and "위치 모름" in msg
    assert "도표(그림 아님)" in msg and "word/charts/chart1.xml" in msg and "run_python" in msg
    assert len(r.images) == 4  # 앞 5장 이내이므로 모두
    saved = store.root / "pictures" / "att1"
    assert sorted(f.name for f in saved.iterdir()) == ["pic1.png", "pic2.png", "pic3.png", "pic4.png"]
    assert (saved / "pic1.png").read_bytes() == RED and "pictures/att1/pic1.png" in msg


def test_docx_view_selected_pictures_and_limits(store, tmp_path):
    store.add(A.check(make_docx(tmp_path / "a.docx")))
    r = store.view_info(1, None, [2, 2, 99])
    assert r.ok and len(r.images) == 1 and png_of(r.images[0]) == GREEN
    assert "범위 밖" in r.message and "속 그림" not in r.message  # 번호를 주면 목록은 다시 주지 않는다
    r = store.view_info(1, None, [99])
    assert not r.ok and r.images == []


def test_view_returns_at_most_five_pictures(store, tmp_path):
    files = {"word/document.xml": HEAD + '<w:document xmlns:w="%s"><w:body>%s</w:body></w:document>' % (NS_W, "".join("<w:p>%s</w:p>" % docx_pic("r%d" % i) for i in range(8))),
             "word/_rels/document.xml.rels": rels(*[("r%d" % i, "image", "media/p%d.png" % i) for i in range(8)])}
    for i in range(8):
        files["word/media/p%d.png" % i] = png((i * 30, 0, 0))
    store.add(A.check(write_zip(tmp_path / "many.docx", files)))
    r = store.view_info(1)
    assert len(r.images) == 5 and "그림8" in r.message and "pictures=[번호" in r.message
    r = store.view_info(1, None, [1, 2, 3, 4, 5, 6, 7])
    assert len(r.images) == 5 and "앞 5장만" in r.message


# ------------------------------------------------------------------ pptx
def test_pptx_slide_numbers_follow_presentation_order_and_layout_logo_once(store, tmp_path):
    store.add(A.check(make_pptx(tmp_path / "발표.pptx")))
    lst = docpics.open_list(store.get(1).path)
    try:
        by = {p.name: p.where for p in lst.pics}
        assert by["image2.png"] == "슬라이드 1" and by["image1.png"].startswith("슬라이드 2") and "설명 «첫 파일»" in by["image1.png"]
        logos = [p for p in lst.pics if p.name == "logo.png"]
        assert len(logos) == 1 and "슬라이드 서식" in logos[0].where  # 서식 두 곳에 있어도 한 번만
        assert [c.where for c in lst.charts] == ["슬라이드 1"] and lst.charts[0].part == "ppt/charts/chart3.xml"
    finally:
        lst.close()
    assert "슬라이드 1" in store.view_info(1).message


# ------------------------------------------------------------------ xlsx
def test_xlsx_cell_anchor_chart_and_unplaced_picture(store, tmp_path):
    store.add(A.check(make_xlsx(tmp_path / "표.xlsx")))
    msg = store.view_info(1).message
    assert "시트 '접수대장' C5칸" in msg and "설명 «도장»" in msg
    assert "cellpic.png" in msg and "위치 모름(셀 안 그림일 수 있음)" in msg
    assert "도표(그림 아님): 시트 '접수대장' AB1칸" in msg and "xl/charts/chart1.xml" in msg


# ------------------------------------------------------------------ hwpx
def test_hwpx_order_of_appearance(store, tmp_path):
    store.add(A.check(make_hwpx(tmp_path / "a.hwpx")))
    r = store.view_info(1)
    assert r.ok and len(r.images) == 2
    assert "image2.png" in r.message.split("그림1")[1].split("그림2")[0] and "본문 1번째 그림" in r.message  # 본문에 먼저 나온 것이 그림1
    assert png_of(r.images[0]) == GREEN


# ------------------------------------------------------------------ html
def test_html_data_sibling_remote_missing_and_path_traversal(store, tmp_path):
    src = tmp_path / "site" / "page.html"
    src.parent.mkdir()
    make_html(src)
    it = store.add(A.check(src))
    assert "그림 자리 5개" in it.meta and "html.parser" in it.meta
    assert (store.root / "att1_files" / "images" / "a.png").read_bytes() == RED  # 옆 폴더 그림은 복사
    assert not list(store.root.rglob("secret.png"))  # '..' 경로의 폴더 밖 파일은 옮기지 않는다
    store.to_png = lambda d: GREEN  # 인라인 svg 변환용
    r = store.view_info(1)
    msg = r.message
    assert "본문 1번째 그림, alt «내장 그림»" in msg and "문서에 담긴 그림" in msg
    assert "본문 2번째 그림, alt «옆 폴더»" in msg
    assert "인터넷 주소(가져오지 않음)" in msg
    assert msg.count("파일 없음(문서에 담기지 않음)") == 2  # '../secret.png'와 missing.png
    assert "인라인 svg" in msg
    assert len(r.images) == 2 and png_of(r.images[0]) == GREEN and png_of(r.images[1]) == RED  # 앞 5장 가운데 볼 수 있는 것: 내장·옆 폴더
    svg = store.view_info(1, None, [6])  # 인라인 svg는 변환 함수가 PNG로
    assert svg.ok and png_of(svg.images[0]) == GREEN
    bad = store.view_info(1, None, [3])  # 인터넷 주소
    assert not bad.ok and "가져오지 않습니다" in bad.message


def test_html_without_sibling_files_marks_missing(store, tmp_path):
    src = tmp_path / "x" / "p.html"
    src.parent.mkdir()
    make_html(src, with_siblings=False)
    store.add(A.check(src))
    assert "파일 없음" in store.view_info(1).message


# ------------------------------------------------------------------ mht
def test_mht_cid_location_and_unreferenced(store, tmp_path):
    it = store.add(A.check(make_mht(tmp_path / "메일.mht")))
    assert "mht" in it.meta and "email" in it.meta
    r = store.view_info(1)
    msg = r.message
    assert "본문 1번째 그림, alt «로고»" in msg and "본문 2번째 그림" in msg and "인터넷 주소(가져오지 않음)" in msg
    assert "위치 모름(본문이 가리키지 않는 첨부 그림)" in msg and "other.png" in msg
    assert [png_of(i) for i in r.images] == [RED, GREEN, BLUE]  # 인터넷 주소 그림은 빠지고 본문 순서 그대로, 마지막이 본문 밖 그림


# ------------------------------------------------------------------ 안전
def test_path_traversal_and_external_targets_are_ignored(store, tmp_path):
    outside = tmp_path / "evil.png"
    outside.write_bytes(RED)
    files = {"word/document.xml": HEAD + '<w:document xmlns:w="%s"><w:body><w:p>%s</w:p><w:p>%s</w:p><w:p>%s</w:p></w:body></w:document>'
             % (NS_W, docx_pic("r1"), docx_pic("r2"), docx_pic("r3")),
             "word/_rels/document.xml.rels": rels(("r1", "image", "../../../evil.png"), ("r2", "image", "C:/Windows/x.png"), ("r3", "image", "http://x/y.png", "External")),
             "../evil2.png": RED, "word/media/ok.png": GREEN}
    store.add(A.check(write_zip(tmp_path / "t.docx", files)))
    r = store.view_info(1)
    assert "바깥 파일·잘못된 경로에 연결된 그림 3개" in r.message
    assert len(r.images) == 1 and "ok.png" in r.message  # 안전한 것(연결 없는 media)만
    assert not (store.root.parent / "evil2.png").exists() and not (tmp_path / "evil2.png").exists()


def test_big_picture_and_list_caps(store, tmp_path, monkeypatch):
    monkeypatch.setattr(docpics, "MAX_PIC_BYTES", 50)
    store.add(A.check(make_docx(tmp_path / "a.docx")))
    r = store.view_info(1)
    assert "20MB가 넘어 볼 수 없음" in r.message
    r2 = store.view_info(1, None, [1])
    assert not r2.ok and "그림1: 보지 못함" in r2.message


def test_list_is_capped(store, tmp_path, monkeypatch):
    monkeypatch.setattr(docpics, "MAX_LIST", 3)
    store.add(A.check(make_docx(tmp_path / "a.docx")))
    lst = docpics.open_list(store.get(1).path)
    try:
        assert len(lst.pics) == 3 and lst.truncated and "최대 3개까지만" in lst.render(1, "a")
    finally:
        lst.close()


def test_bomb_like_member_is_read_only_up_to_the_limit(tmp_path, monkeypatch):
    big = b"\x89PNG\r\n\x1a\n" + b"\0" * (3 * 1024 * 1024)
    p = write_zip(tmp_path / "b.pptx", {"ppt/media/x.png": big})
    monkeypatch.setattr(docpics, "MAX_PIC_BYTES", 1024 * 1024)
    lst = docpics.open_list(p)
    try:
        assert lst.pics and lst.pics[0].note.startswith("20MB가 넘어")
        with pytest.raises(docpics.PicError, match="상한"):
            lst.pics[0].loader()
    finally:
        lst.close()


def test_xml_size_and_dtd_limits(store, tmp_path, monkeypatch):
    evil = HEAD + '<!DOCTYPE x [<!ENTITY a "aaaa">]><w:document xmlns:w="%s"><w:body/></w:document>' % NS_W
    store.add(A.check(write_zip(tmp_path / "d.docx", {"word/document.xml": evil})))
    assert "DTD" in store.view_info(1).message
    monkeypatch.setattr(docpics, "MAX_XML", 100)
    store.add(A.check(make_docx(tmp_path / "e.docx")))
    assert "너무 커서" in store.view_info(2).message


def test_broken_document_gives_message_not_exception(store, tmp_path):
    p = tmp_path / "broken.pptx"
    p.write_bytes(b"not a zip")
    store.add(A.check(p))
    r = store.view_info(1)
    assert not r.ok and "목록을 만들지 못했습니다" in r.message


def test_document_without_pictures(store, tmp_path):
    store.add(A.check(write_zip(tmp_path / "n.docx", {"word/document.xml": HEAD + '<w:document xmlns:w="%s"><w:body/></w:document>' % NS_W})))
    r = store.view_info(1)
    assert r.ok and "그림이 없습니다" in r.message and r.images == []


# ------------------------------------------------------------------ EMF·WMF (Windows GDI+)
@pytest.mark.skipif(sys.platform != "win32", reason="GDI+는 Windows 전용")
def test_emf_inside_document_is_converted_to_png(store, tmp_path):
    emf = make_emf()
    assert docpics.sniff(emf) == "emf"
    out = docpics.metafile_to_png(emf)
    assert out[:8] == b"\x89PNG\r\n\x1a\n" and docpics.image_size(out)[0] > 0
    files = {"word/document.xml": HEAD + '<w:document xmlns:w="%s"><w:body><w:p>%s</w:p><w:p>%s</w:p></w:body></w:document>' % (NS_W, docx_pic("r1"), docx_pic("r2")),
             "word/_rels/document.xml.rels": rels(("r1", "image", "media/image1.emf"), ("r2", "image", "media/image2.emf")),
             "word/media/image1.emf": emf, "word/media/image2.emf": emf[:60] + b"\0" * 40}  # 둘째는 깨진 EMF
    store.add(A.check(write_zip(tmp_path / "e.docx", files)))
    r = store.view_info(1)
    assert "EMF" in r.message and len(r.images) == 1 and png_of(r.images[0])[:4] == b"\x89PNG"
    assert "그림2: 보지 못함 — 변환 실패" in r.message
    assert (store.root / "pictures" / "att1" / "pic1.png").read_bytes()[:4] == b"\x89PNG"  # EMF는 PNG 파일로 남는다


def test_metafile_rejects_garbage():
    with pytest.raises(docpics.PicError):
        docpics.metafile_to_png(b"\x01\x00\x00\x00" + b"\0" * 100)


# ------------------------------------------------------------------ 도구 연결
def test_toolexec_view_attachment_pictures_and_paste_name(tmp_path):
    from test_agent import make
    from easywinwork.agent.pyrun import PythonRunner

    ex, io, workers = make()
    store = S.AttachmentStore(tmp_path / "work")
    store.add(A.check(make_docx(tmp_path / "a.docx")))
    ex.store, ex.runner = store, PythonRunner(store.root)
    out = ex.run("view_attachment", {"att": 1})
    assert not out.is_error and len(out.images) == 4 and "속 그림 4개" in json.loads(out.text)["message"]
    out = ex.run("view_attachment", {"att": 1, "pictures": [3]})
    assert not out.is_error and len(out.images) == 1
    out = ex.run("view_attachment", {"att": 1, "pictures": [77]})
    assert out.is_error
    # 꺼낸 그림 파일을 붙이기·넣기 도구가 작업 폴더 파일로 받는다
    assert ex._work_files(["pictures/att1/pic1.png"]) == [str((store.root / "pictures" / "att1" / "pic1.png").resolve())]


def test_view_attachment_tool_description_mentions_documents_and_pictures_arg():
    from easywinwork.agent.toolexec import ATTACH_SPECS

    spec = next(s for s in ATTACH_SPECS if s.name == "view_attachment")
    assert "pictures" in spec.description and "docx" in spec.description and "svg" in spec.description
    assert "pictures" in str(spec.input_schema)


@pytest.mark.skipif(sys.platform != "win32", reason="제한 실행기는 Windows 전용")
def test_run_python_sandbox_can_read_html_and_mht(store, tmp_path):
    """안내문이 알려 주는 방법(html은 html.parser, mht는 email 모듈)이 제한 실행기의 가져오기 차단에 걸리지 않는다."""
    from easywinwork.agent.pyrun import PythonRunner

    src = tmp_path / "s" / "p.html"
    src.parent.mkdir()
    make_html(src)
    store.add(A.check(src))
    store.add(A.check(make_mht(tmp_path / "m.mht")))
    code = ('from html.parser import HTMLParser\n'
            'import email, email.policy\n'
            'class P(HTMLParser):\n'
            '    n = 0\n'
            '    def handle_starttag(self, tag, attrs):\n'
            '        if tag == "img": P.n += 1\n'
            'p = P(); p.feed(open("att1.html", encoding="utf-8").read()); print("img", P.n)\n'
            'm = email.message_from_binary_file(open("att2.mht", "rb"), policy=email.policy.default)\n'
            'print("parts", [x.get_content_type() for x in m.walk() if not x.is_multipart()])\n')
    r = PythonRunner(store.root).run(code, 60)
    assert r.ok, r.stderr
    assert "img 5" in r.stdout and "text/html" in r.stdout and "image/png" in r.stdout
