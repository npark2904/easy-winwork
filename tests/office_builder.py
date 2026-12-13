"""시험용 docx·pptx 견본 만들기 — zip+XML을 직접 써서(가상 데이터만) 읽는 쪽 라이브러리와 독립적으로 만든다.
docx: 변경 추적(날짜 수정), 병합 표(가로 4칸·세로 2칸), 메모(주석), 각주, 머리글.
pptx: 슬라이드 3장(3번째는 숨김), 발표자 노트(2번째), 3번째 슬라이드에 표.
"""
import zipfile
from xml.sax.saxutils import escape

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
P = "http://schemas.openxmlformats.org/presentationml/2006/main"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"
HEAD = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'

DOCX_TRUTH = {
    "final_date": "2026-03-24", "old_date": "2026-03-10", "comment": "단가 재확인 필요", "comment_by": "검토자",
    "footnote": "견적서 2026-02 기준", "header": "대외비(가상)",
    "table": [["시험 일정"], ["구분", "시험항목", "시작", "종료"], ["1차", "절연시험", "03-02", "03-05"],
              ["", "내전압시험", "03-06", "03-08"], ["2차", "내열시험", "03-10", "03-14"]],
}


def _p(text, extra=""):
    return '<w:p>%s<w:r><w:t xml:space="preserve">%s</w:t></w:r></w:p>' % (extra, escape(text))


def _tc(text, span=1, vm=None):
    pr = ""
    if span > 1:
        pr += '<w:gridSpan w:val="%d"/>' % span
    if vm == "restart":
        pr += '<w:vMerge w:val="restart"/>'
    elif vm == "cont":
        pr += "<w:vMerge/>"
    return '<w:tc><w:tcPr>%s</w:tcPr>%s</w:tc>' % (pr, _p(text) if text or vm != "cont" else "<w:p/>")


def build_docx(path):
    tbl = ('<w:tbl><w:tr>%s</w:tr><w:tr>%s</w:tr><w:tr>%s</w:tr><w:tr>%s</w:tr><w:tr>%s</w:tr></w:tbl>' % (
        _tc("시험 일정", 4),
        "".join(_tc(t) for t in ("구분", "시험항목", "시작", "종료")),
        _tc("1차", vm="restart") + "".join(_tc(t) for t in ("절연시험", "03-02", "03-05")),
        _tc("", vm="cont") + "".join(_tc(t) for t in ("내전압시험", "03-06", "03-08")),
        _tc("2차") + "".join(_tc(t) for t in ("내열시험", "03-10", "03-14"))))
    date_p = ('<w:p><w:r><w:t xml:space="preserve">납기일은 </w:t></w:r>'
              '<w:del w:id="1" w:author="검토자" w:date="2026-02-20T09:00:00Z"><w:r><w:delText>2026-03-10</w:delText></w:r></w:del>'
              '<w:ins w:id="2" w:author="검토자" w:date="2026-02-20T09:00:00Z"><w:r><w:t>2026-03-24</w:t></w:r></w:ins>'
              '<w:r><w:t xml:space="preserve"> 로 한다.</w:t></w:r></w:p>')
    note_p = ('<w:p><w:commentRangeStart w:id="0"/><w:r><w:t>단가는 별도 협의한다.</w:t></w:r><w:commentRangeEnd w:id="0"/>'
              '<w:r><w:commentReference w:id="0"/></w:r><w:r><w:footnoteReference w:id="1"/></w:r></w:p>')
    body = _p("시험 의뢰 계약 검토서") + date_p + note_p + tbl + _p("이상.")
    doc = '%s<w:document xmlns:w="%s" xmlns:r="%s"><w:body>%s<w:sectPr><w:headerReference w:type="default" r:id="rId9"/></w:sectPr></w:body></w:document>' % (HEAD, W, R, body)
    comments = '%s<w:comments xmlns:w="%s"><w:comment w:id="0" w:author="검토자" w:date="2026-02-21T10:00:00Z">%s</w:comment></w:comments>' % (HEAD, W, _p("단가 재확인 필요"))
    foot = ('%s<w:footnotes xmlns:w="%s"><w:footnote w:type="separator" w:id="-1"><w:p><w:r><w:separator/></w:r></w:p></w:footnote>'
            '<w:footnote w:id="1">%s</w:footnote></w:footnotes>' % (HEAD, W, _p("견적서 2026-02 기준")))
    header = '%s<w:hdr xmlns:w="%s">%s</w:hdr>' % (HEAD, W, _p("대외비(가상)"))
    rels = ('%s<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId9" Type="%s/header" Target="header1.xml"/></Relationships>' % (HEAD, R))
    with zipfile.ZipFile(str(path), "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", HEAD + '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="xml" ContentType="application/xml"/></Types>')
        z.writestr("word/document.xml", doc)
        z.writestr("word/comments.xml", comments)
        z.writestr("word/footnotes.xml", foot)
        z.writestr("word/header1.xml", header)
        z.writestr("word/_rels/document.xml.rels", rels)
    return DOCX_TRUTH


PPTX_TRUTH = {
    "titles": ["분기 시험 현황", "불합격 원인", "제품별 불량률"], "hidden": [3],
    "bullets": ["코팅 두께 편차", "건조 시간 부족", "원료 로트 변경"], "notes": {2: "불량 원인 중 코팅 두께 편차를 강조할 것"},
    "table": [["제품", "건수", "불량률"], ["필터", "120", "2.5%"], ["센서", "80", "4.0%"]],
}


def _sp(text, y):
    return ('<p:sp><p:nvSpPr><p:cNvPr id="%d" name="t"/><p:cNvSpPr/><p:nvPr/></p:nvSpPr><p:spPr/><p:txBody><a:bodyPr/>'
            '<a:p><a:r><a:t>%s</a:t></a:r></a:p></p:txBody></p:sp>' % (y, escape(text)))


def _slide(shapes, hidden=False):
    return '%s<p:sld xmlns:a="%s" xmlns:p="%s" xmlns:r="%s"%s><p:cSld><p:spTree>%s</p:spTree></p:cSld></p:sld>' % (
        HEAD, A, P, R, ' show="0"' if hidden else "", shapes)


def build_pptx(path):
    s1 = _slide(_sp("분기 시험 현황", 2))
    bullets = "".join('<a:p><a:r><a:t>%s</a:t></a:r></a:p>' % b for b in PPTX_TRUTH["bullets"])
    s2 = _slide(_sp("불합격 원인", 2) + '<p:sp><p:nvSpPr><p:cNvPr id="3" name="b"/><p:cNvSpPr/><p:nvPr/></p:nvSpPr><p:spPr/><p:txBody><a:bodyPr/>%s</p:txBody></p:sp>' % bullets)
    rows = "".join("<a:tr>%s</a:tr>" % "".join("<a:tc><a:txBody><a:p><a:r><a:t>%s</a:t></a:r></a:p></a:txBody></a:tc>" % c for c in r) for r in PPTX_TRUTH["table"])
    tbl = '<p:graphicFrame><p:nvGraphicFramePr><p:cNvPr id="4" name="tbl"/></p:nvGraphicFramePr><a:graphic><a:graphicData><a:tbl>%s</a:tbl></a:graphicData></a:graphic></p:graphicFrame>' % rows
    s3 = _slide(_sp("제품별 불량률", 2) + tbl, hidden=True)
    notes2 = '%s<p:notes xmlns:a="%s" xmlns:p="%s"><p:cSld><p:spTree>%s</p:spTree></p:cSld></p:notes>' % (HEAD, A, P, _sp(PPTX_TRUTH["notes"][2], 2))
    with zipfile.ZipFile(str(path), "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", HEAD + '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="xml" ContentType="application/xml"/></Types>')
        for i, s in enumerate((s1, s2, s3), 1):
            z.writestr("ppt/slides/slide%d.xml" % i, s)
        z.writestr("ppt/notesSlides/notesSlide2.xml", notes2)
        z.writestr("ppt/slides/_rels/slide2.xml.rels", HEAD + '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="%s/notesSlide" Target="../notesSlides/notesSlide2.xml"/></Relationships>' % R)
    return PPTX_TRUTH
