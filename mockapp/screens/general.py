"""화면 ① 접수_일반검사. 실제 로그의 Win32 컨트롤 배치(general_layout.ROWS)를 그대로 재현한다.

부모 관계는 좌표 포함 관계로, 탭 소속은 좌표 오프셋(-5000)으로 복원한다.
의미(내부 값 이름, 라벨)는 캡처 1번과 화면 ②를 참고해 붙인 것이다.
"""
from __future__ import annotations

import datetime as dt

from .. import data
from ..form import Form
from ..widgets import SSTab
from .general_layout import ROWS
from .il_general import num

ORIGIN = (2242, 274)  # 로그 좌표계에서 폼 클라이언트 원점
CONTAINERS = {"ThunderRT6Frame", "SSTabCtlWndClass", "SPR32X60_SpreadSheet"}
PERIODS = ["보통(5일)", "급행(3일)", "특급(1일)"]
INNER_TAB1 = {72, 73, 74, 75, 76, 77, 78, 79, 80, 81, 82, 130, 131}  # 바이어A (행 번호 130·131 포함)
INNER_TAB2 = {71, 83, 86, 87, 88, 89, 90, 91, 92, 93, 132, 133}  # 바이어B

L = lambda key, label, **kw: dict(key=key, label=label, **kw)  # noqa: E731

TEXT = {
    1: L("first_receiver", "최초 접수자"), 4: L("ref_no", "참조", draw=True), 5: L("hidden_5", ""),
    6: L("etc_fee_total", "기타수수료 합계", value="0.00", right=True, draw=True),
    7: L("pay_fee", "지급수수료", value="0.00", right=True, draw=True),
    8: L("test_fee", "시험항목수수료", value="0.00", right=True, draw=True),
    9: L("discount_fee", "할인수수료", value="0.00", right=True, draw=True),
    10: L("discount_rate", "할인율", value="0", number=True, draw=True),
    11: L("pay_rate", "지급율", value="0", number=True, draw=True),
    12: L("commission", "커미션", draw=True),
    13: L("total_fee", "수수료합계", value="0.00", right=True, draw=True),
    15: L("bill_company_small1", "계산업체 보조1", enabled=False), 16: L("bill_company_fax", "계산업체 팩스"),
    17: L("bill_company_tel", "계산업체 전화"), 18: L("bill_company_addr", "계산업체 주소"),
    21: L("bill_company_ceo", "계산업체 대표자"), 22: L("bill_company_id", "계산업체 코드(숨김)"),
    23: L("bill_company_small2", "계산업체 보조2"), 24: L("bill_company_name", "계산업체명"),
    25: L("bill_company_code", "계산업체 코드", lookup="bill_company"),
    27: L("bill_buyer_code_view", "계산바이어코드(표시)"), 28: L("bill_buyer_code", "계산바이어 코드(숨김)"),
    29: L("bill_buyer_name", "계산바이어", lookup="bill_buyer"),
    31: L("test_code", "시험항목 코드"), 37: L("agent", "Agent", lookup="agent", draw=True),
    39: L("applicant_small1", "신청업체 보조1", enabled=False), 40: L("applicant_fax", "신청업체 팩스"),
    41: L("applicant_tel", "신청업체 전화"), 42: L("applicant_addr", "신청업체 주소"),
    43: L("applicant_ceo", "신청업체 대표자"), 44: L("applicant_id", "신청업체 코드(숨김)"),
    46: L("applicant_name", "신청업체명"), 47: L("applicant_code", "신청업체 코드", lookup="applicant"),
    49: L("applicant_small2", "신청업체 보조2"),
    50: L("memo", "메모", multiline=True, vscroll=True,
          value="STYLE NO.           :  COLOR NAME          :  특기사항            :"),
    52: L("delivery_small1", "납품업체 보조1", enabled=False), 53: L("delivery_fax", "납품업체 팩스"),
    54: L("delivery_tel", "납품업체 전화"), 55: L("delivery_addr", "납품업체 주소"),
    56: L("delivery_ceo", "납품업체 대표자"), 57: L("delivery_small2", "납품업체 보조2"),
    60: L("delivery_name", "납품업체명"), 61: L("delivery_id", "납품업체 코드(숨김)"),
    62: L("delivery_code", "납품업체 코드", lookup="delivery"),
    64: L("buyer_name", "접수바이어", lookup="buyer"), 65: L("buyer_code", "접수바이어 코드(숨김)"),
    66: L("buyer_code_view", "바이어코드(표시)"), 69: L("protocol_code", "Protocol 코드(숨김)"),
    70: L("note", "비고", multiline=True, vscroll=True), 71: L("bb_upload_path", "업로드 경로"),
    72: L("ba_lot_no", "LOT NO", draw=True), 73: L("ba_serial_no", "일련번호", draw=True),
    76: L("ba_org", "기관명", draw=True), 77: L("ba_contract_no", "계약번호", draw=True),
    78: L("ba_delivery_no", "납품번호", draw=True), 79: L("ba_inspect_no", "검사번호", draw=True),
    80: L("ba_standard", "규격", draw=True), 81: L("ba_contract_qty", "계약수량", draw=True),
    82: L("ba_inspect_place", "검사장소", draw=True), 83: L("bb_order_no", "오더번호", draw=True),
    84: L("weight", "WEIGHT", multiline=True), 85: L("fiber", "FIBER", multiline=True),
    86: L("bb_report_type", "리포트유형", draw=True), 87: L("bb_color", "색상", draw=True),
    88: L("bb_weight", "중량", draw=True), 89: L("bb_item_code", "품목코드", draw=True),
    90: L("bb_req_sample", "요청샘플", draw=True), 91: L("bb_mix_ratio", "혼용률", draw=True),
    92: L("bb_manager_code", "담당코드", draw=True), 93: L("bb_brand", "브랜드", draw=True),
    94: L("style_no", "STYLE NO", multiline=True, vscroll=True),
    95: L("color", "COLOR", multiline=True, vscroll=True),
    96: L("special", "특기사항", multiline=True, vscroll=True),
    97: L("item_no", "ITEM NO", multiline=True, vscroll=True),
    98: L("brand", "BRAND", multiline=True, vscroll=True),
    99: L("order_no", "ORDER NO", multiline=True, vscroll=True),
    100: L("sample_desc", "Sample Description", draw=True),
    101: L("protocol", "Protocol", lookup="protocol", draw=True),
    107: L("care", "Care Instruction", multiline=True, vscroll=True),
    110: L("test_type", "Test Type", draw=True), 114: L("internal_no", "내부번호"),
    119: L("receipt_no_serial", "접수번호(일련번호)"), 120: L("receipt_no_year", "접수번호(연도)", value="26"),
    121: L("receipt_no_branch", "접수번호(지점)"), 122: L("receipt_no_prefix", "접수번호", value="H", draw=True),
}

COMBO = {
    2: L("hidden_c2", "", options=[""]), 3: L("hidden_c3", "", options=[""]), 34: L("hidden_c34", "", options=[""]),
    19: L("bill_company_biz", "계산업체 업종", options=data.BIZ_TYPES),
    20: L("bill_company_region", "계산업체 지역", options=data.REGIONS),
    35: L("vat", "부가세", options=["없음", "포함", "별도"], default="없음", draw=True),
    36: L("currency", "통화", options=["KRW", "USD", "EUR"], default="KRW", draw=True),
    45: L("applicant_region", "신청업체 지역", options=data.REGIONS),
    48: L("applicant_biz", "신청업체 업종", options=data.BIZ_TYPES),
    58: L("delivery_region", "납품업체 지역", options=data.REGIONS),
    59: L("delivery_biz", "납품업체 업종", options=data.BIZ_TYPES),
    68: L("issue_form", "발급형태", options=["", "일반", "전자"], enabled=False, draw=True),
    74: L("ba_inspect_kind", "검사구분", options=["", "정기", "수시"], draw=True),
    75: L("ba_grade", "등급", options=["", "A", "B", "C"], draw=True),
    102: L("report_period", "성적서기간", options=PERIODS, default="보통(5일)", draw=True),
    103: L("purpose", "용도", options=["품질관리용", "수출용", "납품용"], default="품질관리용", draw=True),
    104: L("receive_method", "수령방법", options=["직접", "우편", "이메일"], default="직접", draw=True),
    105: L("invoice_receiver", "청구서수령", options=["신청자", "바이어", "기타"], default="신청자", draw=True),
    106: L("report_lang", "성적서언어", options=["한글", "영문", "국영문"], default="한글", draw=True),
    108: L("test_period", "시험기간", options=PERIODS, default="보통(5일)", draw=True),
    109: L("report_receiver", "성적서수령", options=["신청자", "바이어", "기타"], default="신청자", draw=True),
    115: L("category3", "소분류", options=["원료", "면", "폴리에스터"], default="원료"),
    116: L("category2", "중분류", options=list(data.CATEGORY["섬유분야"]), default="원료"),
    117: L("category1", "품목분류", options=list(data.CATEGORY), default="섬유분야", draw=True),
    118: L("receipt_kind", "접수구분", options=["", "일반", "긴급", "재시험"]),
}

# id=0 컨트롤: 로그 행 번호 → 의미
BUTTONS = {
    4: ("SMS발송", "info"), 8: ("접수증출력", "info"), 167: ("계산서 요청내역", "info"),
    30: ("계산업체 검색", "lookup:bill_company_code"), 35: ("계산바이어 검색", "lookup:bill_buyer_name"),
    44: ("확인", "add_test"), 46: ("기본항목", "basic_tests"), 47: ("세부항목", "info"), 48: ("달러항목", "disabled"),
    49: ("바이어항목", "info"), 55: ("Agent 검색", "lookup:agent"), 69: ("신청업체 검색", "lookup:applicant_code"),
    70: ("계산업체동일", "copy:applicant"), 84: ("납품업체 검색", "lookup:delivery_code"),
    85: ("계산업체동일", "copy:delivery"), 90: ("접수바이어 검색", "lookup:buyer_name"),
    131: ("번호관리", "info"), 132: ("엑셀 업로드", "disabled"), 133: ("엑셀 다운", "disabled"),
    134: ("BRAND 검색", "lookup_brand"), 145: ("제시Care등록", "disabled"), 160: ("PACKAGE", "info"),
    168: ("수수료 수정", "info"), 169: ("세부내역서", "info"), 170: ("QUOTATION", "info"), 171: ("ESTIMATE", "info"),
    184: ("접수번호 검색", "query"),
}
DATES = {56: ("request_date", "요청일", 0), 130: ("ba_inspect_date", "검사일", 0), 146: ("due_date", "완료예정일", 6),
         183: ("receipt_date", "접수일자", 0)}
CHECKS = {91: "return_composite", 92: "return_sample", 128: "sealed", 129: "signed", 147: "sample_photo",
          148: "report_address", 159: "package_discount"}
GRIDS = {
    36: ("grid_hidden1", []), 39: ("grid_hidden2", []), 149: ("grid_hidden3", []),
    152: ("sample_names", [("시료명", 100, False)]),
    155: ("tests", [("", 30, False), ("시 험 항 목", 330, False), ("연도", 40, False), ("시료", 40, False),
                    ("수수료", 70, False), ("청구", 40, False), ("할인", 30, False), ("지원구분", 65, False),
                    ("시험실", 140, False), ("결과", 40, False)]),
    161: ("packages", [("", 30, False), ("상태", 30, False), ("패키지명", 320, False), ("프로토콜명", 100, False),
                       ("시료수", 45, False), ("수수료", 70, False), ("작성부서", 80, False), ("비 고", 70, False),
                       ("*패키지코드", 60, False)]),
    164: ("fee_grid", [("기본료", 72, True), ("부본Q", 35, True), ("부본Amt", 70, True), ("국외Q", 35, True),
                       ("국외Amt", 70, True), ("분리Q", 35, True), ("분리Amt", 70, True), ("시편Q", 35, True),
                       ("시편Amt", 70, True), ("우송료", 73, True), ("기타수수료", 73, True)]),
}


class Node:
    def __init__(self, idx, row):
        self.idx = idx
        self.cls, self.text, self.cid, self.visible, self.x, self.y, self.w, self.h = row
        self.parent = None
        self.children = []
        self.obj = None
        self.tab = None
        self.ax = self.ay = 0


def contains(p: Node, n: Node) -> bool:
    if p.cls == "SPR32X60_SpreadSheet" and n.cls != "ScrollBar":
        return False
    offs = (0, 5000) if p.cls == "SSTabCtlWndClass" else (0,)
    return any(p.x <= n.x + o < p.x + p.w + (1 if n.w == 0 else 0) and p.y <= n.y < p.y + p.h + (1 if n.h == 0 else 0)
               for o in offs)


def build_tree():
    root = Node(-1, ("ThunderRT6FormDC", "", 0, True, ORIGIN[0], ORIGIN[1], 1009, 651))
    nodes = []
    stack = [root]
    for i, row in enumerate(ROWS):
        if i < 2:
            continue  # MDIClient, 폼 자신
        if row[0] == "ABSDynaBarCls":
            break  # 이후는 프레임 소속(App이 만든다)
        n = Node(i, row)
        while len(stack) > 1 and not contains(stack[-1], n):
            stack.pop()
        n.parent = stack[-1]
        n.parent.children.append(n)
        if n.cls in CONTAINERS:
            stack.append(n)
        nodes.append(n)
    # 활성 상태 좌표와 탭 소속
    for n in nodes:
        p = n.parent
        rx, ry = n.x - p.x, n.y - p.y
        if p.cls == "SSTabCtlWndClass":
            inactive = rx < -1000
            if inactive:
                rx += 5000
            outer = p.parent is root
            if outer:
                n.tab = 0 if inactive else 2
            else:
                key = n.cid if n.cid else n.idx
                n.tab = 0 if not inactive else (1 if key in INNER_TAB1 else 2)
        n.ax, n.ay = (p.ax + rx, p.ay + ry) if p is not root else (rx, ry)
    return root, nodes


class GeneralForm(Form):
    screen = "general"
    title = "접수_일반검사"
    size = (1006, 626)
    required = [("buyer_code", "접수바이어"), ("applicant_id", "신청업체")]

    def build(self):
        root, nodes = build_tree()
        root.obj = self
        today = dt.date.today()
        for n in nodes:
            if n.cls == "ScrollBar":
                continue  # Spread가 만든다
            parent = n.parent.obj
            tab = n.tab
            vis = n.visible
            if n.cls == "ThunderRT6TextBox":
                spec = dict(TEXT.get(n.cid, L("text_%d" % n.cid, "")))
                lk = spec.pop("lookup", None)
                draw = spec.pop("draw", False)
                c = self.text(parent, n.ax, n.ay, n.w, n.h, cid=n.cid, tab=tab, visible=vis,
                              lookup=self.lookup_spec(lk) if lk else None, **spec)
                if draw:
                    self.label_for((n.ax, n.ay), c.label, parent, tab, cy=n.h)
            elif n.cls == "ThunderRT6ComboBox":
                spec = dict(COMBO.get(n.cid, L("combo_%d" % n.cid, "", options=[""])))
                draw = spec.pop("draw", False)
                c = self.combo(parent, n.ax, n.ay, n.w, cid=n.cid, tab=tab, visible=vis, **spec)
                if draw:
                    self.label_for((n.ax, n.ay), c.label, parent, tab)
            elif n.cls in ("Button", "ThunderRT6CommandButton"):
                label, action = BUTTONS.get(n.idx, (n.text or "버튼", "info"))
                if n.cls == "ThunderRT6CommandButton":
                    label, action = n.text, "copy_register"
                c = self.button(parent, n.ax, n.ay, n.w, n.h, n.text or label, cid=n.cid, tab=tab,
                                on_click=self.action(action, label), search=not n.text, cls=n.cls, visible=vis,
                                enabled=action != "disabled", danger=action == "copy_register")
                c.label = label
            elif n.cls == "ThunderRT6Frame":
                c = self.frame(parent, n.ax, n.ay, n.w, n.h, n.text, cid=n.cid, tab=tab, visible=vis)
            elif n.cls == "SSTabCtlWndClass":
                outer = n.parent is root
                c = self.sstab(parent, n.ax, n.ay, n.w, n.h,
                               ["기본내역<최초 접수자", "시료내역", "시험항목"] if outer else ["공통", "바이어A", "바이어B"],
                               2 if outer else 0, tab=tab, visible=vis)
                c.label = "outer" if outer else "inner"
            elif n.cls == "SPR32X60_SpreadSheet":
                key, cols = GRIDS[n.idx]
                sb = [(s.cid, s.visible, s.x - n.x, s.y - n.y, s.w, s.h) for s in n.children]
                hdr = 24 if n.idx in (155, 161) else 0
                c = self.grid(parent, n.ax, n.ay, n.w, n.h, key=key, columns=cols, tab=tab, visible=vis, sb_rows=sb,
                              rowhdr=hdr)
            elif n.cls == "DTPicker20WndClass":
                key, label, plus = DATES[n.idx]
                c = self.date(parent, n.ax, n.ay, n.w, n.h, key=key, label=label,
                              value=today + dt.timedelta(days=plus), tab=tab, visible=vis)
                self.label_for((n.ax, n.ay), label, parent, tab)
            elif n.cls == "AfxWnd40":
                c = self.check(parent, n.ax, n.ay, n.w, n.h, n.text, key=CHECKS[n.idx], tab=tab, visible=vis)
            else:
                continue
            n.obj = c
        self.fields["fee_grid"].rows = [["5,000"] + [""] * 10]
        self.fields["category3"].fill(["원료", "면", "폴리에스터"], "원료")

    # ------------------------------------------------------------ 검색 연동
    def lookup_spec(self, name):
        cf = self.company_filler
        return {
            "buyer": {"source": "buyer", "code_key": "buyer_code", "also": {"buyer_code_view": 0}},
            "bill_buyer": {"source": "buyer", "code_key": "bill_buyer_code", "also": {"bill_buyer_code_view": 0}},
            "applicant": {"source": "company", "code_key": "applicant_id", "show": 0, "fill": cf("applicant")},
            "bill_company": {"source": "company", "code_key": "bill_company_id", "show": 0, "fill": cf("bill_company")},
            "delivery": {"source": "company", "code_key": "delivery_id", "show": 0, "fill": cf("delivery")},
            "agent": {"source": "agent"},
            "protocol": {"source": "protocol", "code_key": "protocol_code"},
        }[name]

    def company_filler(self, prefix):
        def fill(rec):
            c = data.company(rec[0])
            if c:
                self.set_value(prefix + "_name", c[1])
                self.set_value(prefix + "_biz", c[2])
                self.set_value(prefix + "_region", c[3])
                self.set_value(prefix + "_ceo", c[4])
                self.set_value(prefix + "_addr", c[5])

        fill.keys = [prefix + "_" + k for k in ("name", "biz", "region", "ceo", "addr")]  # 화면 지도의 lookup.fills
        return fill

    def action(self, action, label):
        if action.startswith("lookup:"):
            return self.lookup_button(action[7:])
        if action == "lookup_brand":
            def brand():
                from ..form import SearchPopup

                rec = SearchPopup(self.app, "brand", self.model.get("brand", "")).run()
                if rec:
                    self.set_value("brand", rec[1])

            return brand
        if action.startswith("copy:"):
            src = action[5:]
            return lambda: [self.set_value("bill_company_" + s, self.model.get(src + "_" + s, ""))
                            for s in ("code", "id", "name", "biz", "region", "ceo", "addr", "tel", "fax")]
        if action == "add_test":
            return self.add_test_from_code
        if action == "basic_tests":
            return lambda: (self.add_test("T001"), self.add_test("T002"))
        if action == "query":
            return self.query
        return lambda: self.msg("'%s' 기능은 모의 프로그램에서 지원하지 않습니다." % label)

    # ------------------------------------------------------------ 동작
    def after_change(self, key):
        if key == "category1":
            subs = list(data.CATEGORY.get(self.model["category1"], {}))
            with self.quiet():
                self.fields["category2"].fill(subs, subs[0] if subs else "")
            self.model["category2"] = self.fields["category2"].current()
            self.after_change("category2")
        elif key == "category2":
            subs = data.CATEGORY.get(self.model["category1"], {}).get(self.model["category2"], [])
            with self.quiet():
                self.fields["category3"].fill(subs, subs[0] if subs else "")
            self.model["category3"] = self.fields["category3"].current()
        elif key in ("discount_rate", "pay_rate"):
            self.recalc()

    def add_test(self, code):
        for c, name, fee in data.TEST_ITEMS:
            if c == code.strip().upper():
                rows = [list(r) for r in self.model.get("tests", [])]
                rows.append([c, name, dt.date.today().strftime("%y"), "1", "%d" % fee, "Y", "", "일반", "섬유시험실", ""])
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

    def recalc(self):
        fee = sum(num(r[4]) for r in self.model.get("tests", []))
        disc = fee * num(self.model.get("discount_rate"), 0) / 100
        pay = fee * num(self.model.get("pay_rate"), 0) / 100
        self.set_value("test_fee", "%.2f" % fee)
        self.set_value("discount_fee", "%.2f" % disc)
        self.set_value("pay_fee", "%.2f" % pay)
        self.set_value("total_fee", "%.2f" % (fee - disc + num(self.model.get("etc_fee_total"), 0)))

    def extra_validate(self):
        if not self.model.get("tests"):
            return [("test_code", "시험항목을 1개 이상 입력하세요.")]
        return []

    def on_tab_change(self, tab, index):
        pass


def outer_tab(form) -> SSTab:
    return next(c for c in form.ctrls if isinstance(c, SSTab) and c.label == "outer")
