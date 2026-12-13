"""화면 ② 접수_IL_GENERAL. 배치는 2번 캡처의 좌표 × 1.16(캡처 축소 보정)."""
from __future__ import annotations

import datetime as dt

from .. import data
from ..form import Form

S = 1.16
OX, OY = 276, 258  # 캡처 속 폼 클라이언트 원점


def P(x, y):
    return round((x - OX) * S), round((y - OY) * S)


def W(v):
    return round(v * S)


def num(s, default=0.0):
    try:
        return float(str(s).replace(",", ""))
    except ValueError:
        return default


class ILGeneralForm(Form):
    screen = "il_general"
    title = "접수_IL_GENERAL"
    size = (1012, 612)
    required = [("buyer_code", "접수바이어"), ("applicant_id", "신청업체"), ("protocol_code", "Protocol / Standard"),
                ("sample_type", "Sample Type"), ("receipt_date", "접수일자")]

    # ------------------------------------------------------------ 배치 도우미 (캡처 좌표로 지정)
    def T(self, parent, x, y, width, key, label, draw_label=True, tab=None, cy=20, **kw):
        ax, ay = P(x, y)
        c = self.text(parent, ax, ay, W(width), cy, key=key, label=label, tab=tab, **kw)
        if draw_label and label:
            self.label_for((ax, ay), label, parent, tab, cy=cy)
        return c

    def C(self, parent, x, y, width, key, label, options, default="", draw_label=True, tab=None, **kw):
        ax, ay = P(x, y)
        c = self.combo(parent, ax, ay, W(width), key=key, label=label, options=options, default=default, tab=tab, **kw)
        if draw_label and label:
            self.label_for((ax, ay), label, parent, tab)
        return c

    def D(self, parent, x, y, width, key, label, value=None, tab=None, draw_label=True):
        ax, ay = P(x, y)
        c = self.date(parent, ax, ay, W(width), 20, key=key, label=label, value=value, tab=tab)
        if draw_label and label:
            self.label_for((ax, ay), label, parent, tab)
        return c

    def B(self, parent, x, y, width, label, on_click=None, tab=None, search=False, cls="Button", cy=20, **kw):
        ax, ay = P(x, y)
        return self.button(parent, ax, ay, 22 if search else W(width), cy, label, tab=tab, on_click=on_click,
                           search=search, cls=cls, **kw)

    def K(self, parent, x, y, width, label, key, tab=None, text=None):
        ax, ay = P(x, y)
        c = self.check(parent, ax, ay, W(width), 13, text if text is not None else label, key=key, tab=tab)
        c.label = label
        return c

    def hidden(self, parent, x, y, key, label, tab=None):
        ax, ay = P(x, y)
        return self.text(parent, ax, ay, 9, 15, key=key, label=label, tab=tab, visible=False)

    def search_field(self, parent, x, y, width, key, label, source, btn_x, tab=None, code_key=None, code_xy=None,
                     show=1, also=None, fill=None, draw_label=True):
        lk = {"source": source, "show": show}
        if code_key:
            lk["code_key"] = code_key
        if also:
            lk["also"] = also
        if fill:
            lk["fill"] = fill
        c = self.T(parent, x, y, width, key, label, draw_label, tab, lookup=lk)
        if code_key:
            cx, cy = code_xy or (x + width - 12, y + 2)
            self.hidden(parent, cx, cy, code_key, label.replace(" 코드", "") + " 코드(숨김)", tab)
        self.B(parent, btn_x, y - 1, 0, "", self.lookup_button(key), tab, search=True)
        return c

    # ------------------------------------------------------------ 화면 구성
    def build(self):
        today = dt.date.today()
        # 상단 프레임
        top = self.frame(self, *P(279, 261), W(867), 24, cid=112)
        self.T(top, 331, 264, 44, "exchange_rate", "환율", number=True, decimals=2, value="1320.00", right=True)
        self.D(top, 432, 264, 75, "receipt_date", "접수일자", today)
        self.T(top, 567, 264, 13, "receipt_no_prefix", "접수번호", value="H")
        self.T(top, 581, 264, 24, "receipt_no_branch", "접수번호(지점)", draw_label=False)
        self.T(top, 606, 264, 18, "receipt_no_year", "접수번호(연도)", draw_label=False, value=today.strftime("%y"))
        self.T(top, 624, 264, 34, "receipt_no_serial", "접수번호(일련번호)", draw_label=False)
        self.B(top, 660, 263, 0, "", self.query, search=True)
        self.C(top, 680, 264, 178, "receipt_kind", "접수구분", ["", "일반", "긴급", "재시험"], draw_label=False)
        self.B(top, 870, 263, 72, "복사등록", self.not_supported("복사등록"), cls="ThunderRT6CommandButton", danger=True)

        # 바깥 탭
        tab = self.sstab(self, *P(280, 287), W(866), 572, ["기본내역", "시험항목"], 0)
        tab.label = "outer"
        self.build_basic(tab)
        self.build_tests(tab)

    def build_basic(self, tab):
        t0 = 0
        # 왼쪽: 바이어
        left = self.frame(tab, *P(283, 303), W(303), 240, tab=t0)
        self.search_field(left, 362, 316, 190, "buyer_name", "접수바이어", "buyer", 556, code_key="buyer_code",
                          also={"buyer_code_view": 0, "buyer_contact": 2})
        self.T(left, 555, 337, 18, "buyer_min", "Min")
        self.T(left, 555, 354, 18, "buyer_discount", "Buyer할인율", number=True)
        self.label(left, *P(576, 357), "%")
        self.T(left, 555, 371, 18, "company_discount", "업체할인율", number=True)
        self.label(left, *P(576, 374), "%")
        self.K(left, 555, 391, 13, "협력업체할인", "partner_discount", text="")
        self.label_for(P(555, 388), "협력업체할인", left)
        self.T(left, 362, 372, 95, "buyer_code_view", "바이어코드(표시)", draw_label=False)
        self.T(left, 362, 389, 95, "buyer_contact", "바이어 담당자", draw_label=False)
        self.search_field(left, 362, 425, 190, "bill_buyer_name", "계산바이어", "buyer", 556, code_key="bill_buyer_code")
        self.T(left, 362, 445, 190, "bill_buyer_note", "계산바이어 비고", draw_label=False)
        self.T(left, 362, 472, 210, "buyer_mail1", "Buyer Mail Contents", draw_label=False)
        self.T(left, 362, 490, 210, "buyer_mail2", "Buyer Mail Contents(2)", draw_label=False)
        self.label(left, *P(298, 474), "Buyer Mail", 62, 14, "right")
        self.label(left, *P(298, 488), "Contents", 62, 14, "right")

        # 신청업체 / 계산업체
        for prefix, title, fx, has_same in (("applicant", "신청업체", 590, True), ("bill_company", "계산업체", 778, False)):
            fr = self.frame(tab, *P(fx, 305), W(184), 139, title, tab=t0)
            x0 = fx + 5
            self.search_field(fr, x0, 319, 70, prefix + "_code", title + " 코드", "company", x0 + 71,
                              code_key=prefix + "_id", code_xy=(x0 + 55, 322), show=0,
                              fill=self.company_filler(prefix), draw_label=False)
            if has_same:
                self.B(fr, x0 + 92, 318, 77, "계산업체동일", self.copy_applicant_to_bill)
            self.T(fr, x0, 338, 170 if has_same else 145, prefix + "_name", title + "명", draw_label=False)
            self.C(fr, x0, 356, 140, prefix + "_biz", title + " 업종", data.BIZ_TYPES, draw_label=False)
            self.T(fr, x0 + 146, 356, 28, prefix + "_biz_note", title + " 업종 보조", draw_label=False)
            self.C(fr, x0, 374, 140, prefix + "_region", title + " 지역", data.REGIONS, draw_label=False)
            self.T(fr, x0 + 146, 374, 28, prefix + "_region_note", title + " 지역 보조", draw_label=False)
            self.T(fr, x0, 391, 140, prefix + "_ceo", title + " 대표자", draw_label=False)
            self.T(fr, x0, 408, 140, prefix + "_addr", title + " 주소", draw_label=False)

        # 담당
        ag = self.frame(tab, *P(590, 427), W(372), 48, tab=t0)
        self.search_field(ag, 652, 431, 100, "agent", "Agent", "agent", 752, code_key="agent_code")
        self.T(ag, 826, 431, 85, "manager", "담당자명")
        self.T(ag, 913, 431, 28, "manager_ext", "담당자 내선", draw_label=False)
        self.T(ag, 652, 449, 300, "email", "E-MAIL")
        al = self.frame(tab, *P(590, 468), W(372), 46, tab=t0)
        self.T(al, 826, 473, 125, "alias", "별도명칭")
        self.T(al, 650, 490, 300, "email2", "E-MAIL(2)", draw_label=False)
        self.label_for(P(650, 490), "E-MAIL", al)

        # 오른쪽
        rf = self.frame(tab, *P(966, 305), W(174), 217, tab=t0)
        self.T(rf, 1057, 320, 55, "pre_receipt_no", "가접수번호")
        self.B(rf, 1118, 319, 0, "", lambda: self.msg("가접수 내역이 없습니다."), search=True)
        self.D(rf, 1062, 358, 72, "re_receipt_date", "재접수일")
        self.C(rf, 1062, 377, 72, "calc_type", "계산구분", ["업체", "바이어", "개인"], "업체")
        self.C(rf, 1062, 396, 72, "issue_type", "발급구분", ["", "국문", "영문", "국영문"])
        self.C(rf, 1062, 415, 72, "confirm_issue", "확정발급구분", ["", "미확정", "확정"])
        self.C(rf, 1062, 433, 72, "issue_company", "발급업체", ["신청업체", "계산업체", "바이어"], "신청업체")
        self.D(rf, 1062, 452, 72, "issue_date", "발급예정일")
        self.C(rf, 1062, 471, 72, "overseas", "해외접수구분", ["", "국내", "해외"])

        # 안쪽 탭
        inner = self.sstab(tab, *P(286, 511), W(852), 283, ["입력항목1", "입력항목2", "시료내역"], 0, tab=t0)
        inner.label = "inner"
        self.build_input1(inner)
        self.build_input2(inner)
        self.build_samples(inner)

        # 하단
        self.T(tab, 840, 759, 195, "mail_remark", "Mail Remark", tab=t0)
        self.B(tab, 1042, 757, 88, "접수증출력", self.not_supported("접수증출력"), tab=t0, cls="ThunderRT6CommandButton",
               cy=22)

    def build_input1(self, it):
        t = 0
        self.search_field(it, 418, 544, 247, "protocol", "Protocol / Standard", "protocol", 670, t,
                          code_key="protocol_code")
        self.search_field(it, 432, 562, 50, "test_protocol_code", "Test Protocol Code / Name", "test_protocol", 670, t,
                          code_key="test_protocol_id", code_xy=(470, 565), show=0, also={"test_protocol_name": 1})
        self.T(it, 486, 562, 180, "test_protocol_name", "Test Protocol Name", draw_label=False, tab=t)
        self.C(it, 418, 581, 265, "sample_type", "Sample Type", [""] + data.SAMPLE_TYPES, tab=t)
        self.T(it, 418, 600, 103, "mill", "Mill", tab=t)
        self.T(it, 580, 600, 103, "supplier", "Supplier", tab=t)
        self.search_field(it, 418, 621, 247, "country", "Country of Origin", "country", 670, t)
        self.search_field(it, 418, 640, 247, "test_type", "Test Type", "test_type", 670, t)
        self.T(it, 449, 660, 235, "item_no", "Item No/Article No/Fabric Code", tab=t)
        self.T(it, 418, 680, 100, "age", "Age", tab=t)
        self.search_field(it, 590, 680, 80, "merch_org", "Merch Org", "merch_org", 670, t)
        self.search_field(it, 418, 699, 592, "care", "Care Instruction", "care", 1015, t)
        self.B(it, 1040, 698, 84, "제시Care등록", None, t, cls="Button", cy=30, enabled=False)
        self.T(it, 418, 717, 610, "remark", "Remark", tab=t)
        self.K(it, 343, 742, 60, "시편반납", "return_specimen", t)
        self.K(it, 419, 742, 60, "시료반납", "return_sample", t)
        self.K(it, 497, 742, 60, "샘플사진", "sample_photo", t)
        self.C(it, 636, 736, 80, "product_type", "Product Type", data.PRODUCT_TYPES, tab=t)
        self.T(it, 828, 541, 90, "inhouse_date", "In-House Date", tab=t, cy=19)
        self.T(it, 1010, 541, 90, "exco_date", "ex C.O. Date", tab=t, cy=19)
        for y, key, label in ((559, "fabric_report_no", "Fabric Report No"), (577, "contact_person", "Contact Person"),
                              (613, "style_no", "Style No"), (630, "po_no", "Po No"),
                              (647, "related_po", "Related Po No/Order No"), (664, "prev_report", "Previous Report No"),
                              (735, "sample_desc", "Sample Description")):
            self.T(it, 828, y, 295, key, label, tab=t, cy=19)
        self.search_field(it, 828, 595, 275, "brand", "Brand Name", "brand", 1105, t)
        self.search_field(it, 828, 682, 275, "end_use", "End Use", "end_use", 1103, t)

    def build_input2(self, it):
        t = 1
        for i, (key, label) in enumerate((("color", "Color"), ("fiber", "Fiber Composition"), ("weight", "Weight"),
                                          ("width", "Width"), ("finish", "Finish"))):
            self.T(it, 420, 544 + 22 * i, 230, key, label, tab=t)
        self.C(it, 420, 544 + 22 * 5, 120, "season", "Season", ["", "SS", "FW", "ALL"], tab=t)
        self.C(it, 420, 544 + 22 * 6, 120, "gender", "Gender", ["", "MEN", "WOMEN", "UNISEX", "KIDS"], tab=t)
        self.T(it, 828, 544, 230, "retailer", "Retailer", tab=t)
        self.T(it, 828, 566, 230, "department", "Department", tab=t)
        self.T(it, 828, 588, 100, "order_qty", "Order Qty", tab=t, number=True)
        self.D(it, 828, 610, 85, "ship_date", "선적예정일", tab=t)
        self.K(it, 828, 634, 60, "긴급", "urgent", t)

    def build_samples(self, it):
        t = 2
        self.T(it, 340, 544, 200, "sample_input", "시료명", tab=t)
        self.T(it, 600, 544, 50, "sample_qty_input", "수량", tab=t, number=True)
        self.B(it, 660, 543, 70, "시료추가", self.add_sample, t, cls="ThunderRT6CommandButton", cy=22)
        self.grid(it, *P(292, 570), W(838), 200, key="samples", tab=t,
                  columns=[("번호", 50, False), ("시료명", 320, True), ("수량", 80, True), ("비고", 400, True)])

    def build_tests(self, tab):
        t = 1
        self.T(tab, 330, 320, 70, "test_code", "시험항목 코드", tab=t)
        self.B(tab, 395, 319, 45, "확인", self.add_test_from_code, t)
        self.B(tab, 440, 319, 0, "", self.search_test, t, search=True)
        self.grid(tab, *P(290, 345), W(840), 330, key="tests", tab=t,
                  columns=[("코드", 70, False), ("시험항목", 300, False), ("수수료", 100, False), ("수량", 60, True),
                           ("비고", 300, True)], on_change=lambda g, r, c: self.recalc())
        self.B(tab, 290, 730, 60, "행삭제", self.delete_test_row, t)
        self.T(tab, 1010, 730, 110, "total_fee", "수수료합계", tab=t, value="0", right=True)

    # ------------------------------------------------------------ 동작
    def not_supported(self, name):
        return lambda: self.msg("'%s' 기능은 모의 프로그램에서 지원하지 않습니다." % name)

    def company_filler(self, prefix):
        def fill(rec):
            c = data.company(rec[0])
            if not c:
                return
            self.set_value(prefix + "_name", c[1])
            self.set_value(prefix + "_biz", c[2])
            self.set_value(prefix + "_region", c[3])
            self.set_value(prefix + "_ceo", c[4])
            self.set_value(prefix + "_addr", c[5])

        fill.keys = [prefix + "_" + k for k in ("name", "biz", "region", "ceo", "addr")]  # 화면 지도의 lookup.fills
        return fill

    def copy_applicant_to_bill(self):
        for suffix in ("code", "id", "name", "biz", "biz_note", "region", "region_note", "ceo", "addr"):
            self.set_value("bill_company_" + suffix, self.model.get("applicant_" + suffix, ""))

    def add_test(self, code):
        for c, name, fee in data.TEST_ITEMS:
            if c == code.strip().upper():
                rows = [list(r) for r in self.model.get("tests", [])]
                rows.append([c, name, str(fee), "1", ""])
                self.set_value("tests", rows)
                self.recalc()
                return True
        return False

    def add_test_from_code(self):
        code = self.model.get("test_code", "")
        if not self.add_test(code):
            self.msg("시험항목 코드가 없습니다: %s" % code, 0x30)
            return
        self.set_value("test_code", "")

    def search_test(self):
        from ..form import SearchPopup

        rec = SearchPopup(self.app, "test_item", self.model.get("test_code", "")).run()
        if rec:
            self.add_test(rec[0])

    def delete_test_row(self):
        g = self.fields["tests"]
        rows = [list(r) for r in self.model.get("tests", [])]
        if rows:
            rows.pop(min(g.cur[0], len(rows) - 1))
            self.set_value("tests", rows)
            self.recalc()

    def recalc(self):
        g = self.fields["tests"]
        self.model["tests"] = [list(r) for r in g.rows]
        total = sum(num(r[2]) * num(r[3], 1) for r in g.rows)
        self.set_value("total_fee", "%d" % total)

    def add_sample(self):
        name = self.model.get("sample_input", "").strip()
        if not name:
            self.msg("시료명을 입력하세요.", 0x30)
            return
        rows = [list(r) for r in self.model.get("samples", [])]
        rows.append([str(len(rows) + 1), name, self.model.get("sample_qty_input", "") or "1", ""])
        self.set_value("samples", rows)
        self.set_value("sample_input", "")
        self.set_value("sample_qty_input", "")

    def extra_validate(self):
        errs = []
        if num(self.model.get("exchange_rate"), -1) <= 0:
            errs.append(("exchange_rate", "환율 형식이 올바르지 않습니다."))
        for key, name in (("buyer_discount", "Buyer할인율"), ("company_discount", "업체할인율")):
            v = (self.model.get(key) or "").strip()
            if v and not (0 <= num(v, -1) <= 100):
                errs.append((key, "%s은(는) 0~100 사이 숫자여야 합니다." % name))
        q = (self.model.get("order_qty") or "").strip()
        if q and not q.isdigit():
            errs.append(("order_qty", "Order Qty는 숫자여야 합니다."))
        return errs
