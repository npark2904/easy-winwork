"""시험용 엑셀 견본 만들기 — openpyxl 없이 zip+XML을 직접 써서 읽는 쪽 라이브러리와 독립적으로 만든다(가상 데이터만).
시트: 접수대장(제목·그룹 머리글 병합, 데이터 n행, 계산 값이 저장되지 않은 수식 3칸), 메모(숨김, 표식 HIDDEN-9917), 요약(병합·캐시 없는 합계).
"""
import json
import random
import zipfile
from xml.sax.saxutils import escape


def build(path, n=3000, seed=11):
    """path에 xlsx를 쓰고 정답 자료(dict: rows, nocache, hdr)를 돌려준다."""
    N = n
    random.seed(seed)
    COMP = ["가나다전자", "라마바화학", "사아자기계", "차카타소재", "파하거정밀", "너더러식품", "머버서건설", "어저처물산"]
    ITEMS = ["절연체", "접착제", "필터", "베어링", "코팅액", "방열판", "센서", "케이블"]
    PERS = ["김가상", "이나상", "박다상", "최라상", "정마상"]
    rows = []
    for i in range(N):
        q = random.randint(1, 500); p = random.randint(10, 990) * 100
        rows.append(dict(no="%05d" % (i + 1), date=45000 + random.randint(0, 600), comp=random.choice(COMP), item=random.choice(ITEMS),
                         qty=q, price=p, amt=q * p, judge=random.choice(["합격", "합격", "합격", "불합격"]),
                         rate=round(random.random() * 0.12, 3), who=random.choice(PERS), note=(random.choice(["재시험", "긴급", "", "", ""])), insp=i + 1))
    NOCACHE = {i for i in (10, 500, 1999) if i < N}   # 계산 값(캐시)이 없는 수식 행 인덱스

    sst, sidx = [], {}
    def S(s):
        if s not in sidx: sidx[s] = len(sst); sst.append(s)
        return sidx[s]
    def col(n):
        s = ""
        while n: n, r = divmod(n - 1, 26); s = chr(65 + r) + s
        return s
    def cs(r, c, v, st=0): return '<c r="%s%d" t="s" s="%d"><v>%d</v></c>' % (col(c), r, st, S(v))
    def cn(r, c, v, st=0): return '<c r="%s%d" s="%d"><v>%s</v></c>' % (col(c), r, st, v)

    # 스타일: 0기본 1날짜 2천단위 3퍼센트 4굵게 5 00000형식
    styles = '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?><styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
    <numFmts count="3"><numFmt numFmtId="164" formatCode="yyyy\\-mm\\-dd"/><numFmt numFmtId="165" formatCode="0.0%"/><numFmt numFmtId="166" formatCode="00000"/></numFmts>
    <fonts count="2"><font><sz val="11"/><name val="Malgun Gothic"/></font><font><b/><sz val="11"/><name val="Malgun Gothic"/></font></fonts>
    <fills count="2"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill></fills>
    <borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>
    <cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>
    <cellXfs count="6"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/><xf numFmtId="164" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>
    <xf numFmtId="3" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/><xf numFmtId="165" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>
    <xf numFmtId="0" fontId="1" fillId="0" borderId="0" xfId="0"/><xf numFmtId="166" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/></cellXfs></styleSheet>'''

    # 시트1: 접수대장 (제목 병합, 그룹 머리글 병합, 머리글, 데이터 3000행)
    r1 = [cs(1, 1, "시험 접수 대장(가상 데이터)", 4)]
    r2 = [cs(2, 1, "의뢰 정보", 4), cs(2, 4, "시험 정보", 4), cs(2, 8, "결과", 4)]
    hdr = ["접수번호", "접수일자", "의뢰업체", "품목", "수량", "단가", "금액", "판정", "불량률", "담당자", "비고", "검사번호"]
    r3 = [cs(3, i + 1, h, 4) for i, h in enumerate(hdr)]
    body = ['<row r="1">%s</row>' % "".join(r1), '<row r="2">%s</row>' % "".join(r2), '<row r="3">%s</row>' % "".join(r3)]
    for i, d in enumerate(rows):
        r = i + 4
        cells = [cs(r, 1, d["no"]), cn(r, 2, d["date"], 1), cs(r, 3, d["comp"]), cs(r, 4, d["item"]), cn(r, 5, d["qty"]), cn(r, 6, d["price"], 2)]
        cells.append('<c r="G%d" s="2"><f>E%d*F%d</f>%s</c>' % (r, r, r, "" if i in NOCACHE else "<v>%d</v>" % d["amt"]))
        cells += [cs(r, 8, d["judge"]), cn(r, 9, d["rate"], 3), cs(r, 10, d["who"])]
        if d["note"]: cells.append(cs(r, 11, d["note"]))
        cells.append(cn(r, 12, d["insp"], 5))
        body.append('<row r="%d">%s</row>' % (r, "".join(cells)))
    sheet1 = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
              '<dimension ref="A1:L%d"/><sheetData>%s</sheetData><mergeCells count="4"><mergeCell ref="A1:L1"/><mergeCell ref="A2:C2"/><mergeCell ref="D2:G2"/><mergeCell ref="H2:L2"/></mergeCells></worksheet>' % (N + 3, "".join(body)))
    # 시트2: 숨김 시트
    sheet2 = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>'
              '<row r="1">%s</row></sheetData></worksheet>' % cs(1, 1, "HIDDEN-9917 내부 메모"))
    # 시트3: 요약(세로·가로 병합 블록, 합계 수식 캐시 없음)
    r = ['<row r="1">%s</row>' % (cs(1, 1, "업체별 요약", 4)),
         '<row r="2">%s%s%s</row>' % (cs(2, 1, "구분", 4), cs(2, 2, "상반기", 4), cs(2, 4, "하반기", 4)),
         '<row r="3">%s%s%s%s%s</row>' % (cs(3, 1, ""), cs(3, 2, "건수", 4), cs(3, 3, "금액", 4), cs(3, 4, "건수", 4), cs(3, 5, "금액", 4)),
         '<row r="4">%s%s%s%s%s</row>' % (cs(4, 1, "가나다전자"), cn(4, 2, 10), cn(4, 3, 1000, 2), cn(4, 4, 20), cn(4, 5, 2000, 2)),
         '<row r="5">%s%s</row>' % (cs(5, 1, "합계"), '<c r="C5" s="2"><f>SUM(C4:C4)</f></c>')]
    sheet3 = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>%s</sheetData>'
              '<mergeCells count="3"><mergeCell ref="A1:E1"/><mergeCell ref="B2:C2"/><mergeCell ref="D2:E2"/></mergeCells></worksheet>' % "".join(r))
    ss = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" count="%d" uniqueCount="%d">%s</sst>' % (
        len(sst), len(sst), "".join('<si><t xml:space="preserve">%s</t></si>' % escape(s) for s in sst))
    wb = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>'
          '<sheet name="접수대장" sheetId="1" r:id="rId1"/><sheet name="메모" sheetId="2" state="hidden" r:id="rId2"/><sheet name="요약" sheetId="3" r:id="rId3"/></sheets></workbook>')
    rel = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
           + "".join('<Relationship Id="rId%d" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet%d.xml"/>' % (i, i) for i in (1, 2, 3))
           + '<Relationship Id="rId4" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
           '<Relationship Id="rId5" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/sharedStrings" Target="sharedStrings.xml"/></Relationships>')
    ct = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
          '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
          + "".join('<Override PartName="/xl/worksheets/sheet%d.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>' % i for i in (1, 2, 3))
          + '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/><Override PartName="/xl/sharedStrings.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"/></Types>')
    rr = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>'
    with zipfile.ZipFile(str(path), "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", ct); z.writestr("_rels/.rels", rr); z.writestr("xl/workbook.xml", wb)
        z.writestr("xl/_rels/workbook.xml.rels", rel); z.writestr("xl/styles.xml", styles); z.writestr("xl/sharedStrings.xml", ss)
        for i, s in enumerate((sheet1, sheet2, sheet3), 1): z.writestr("xl/worksheets/sheet%d.xml" % i, s)
    return dict(rows=rows, nocache=sorted(NOCACHE), hdr=hdr)
