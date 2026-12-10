"""MockApp 기준 데이터. 회사·바이어·사람·규격은 모두 가상이다."""

BUYERS = [  # (코드, 이름, 담당자)
    ("B0001", "ACME APPAREL", "Jane Roe"),
    ("B0002", "BLUEWAVE TEXTILE", "Alex Kim"),
    ("B0003", "NORTHSTAR OUTDOOR", "Chris Lee"),
    ("B0004", "ACME KIDS", "Pat Park"),
    ("B0005", "한빛어패럴", "가상인"),
    ("B0006", "가람패션", "나가상"),
    ("B0007", "SUNRISE SPORTS", "Sam Choi"),
    ("B0008", "MAPLE HOME", "Robin Jung"),
]

COMPANIES = [  # (코드, 업체명, 업종, 지역, 대표자, 주소)
    ("C1001", "(주)가나섬유", "제조", "서울", "김가상", "서울시 가상구 테스트로 1"),
    ("C1002", "다라텍스(주)", "제조", "경기", "이모의", "경기도 모의시 샘플길 22"),
    ("C1003", "마바상사", "무역", "부산", "박예시", "부산시 예시구 견본로 333"),
    ("C1004", "사아니트", "제조", "대구", "최시험", "대구시 시험구 니트로 4"),
    ("C1005", "자차염색", "가공", "경기", "정테스", "경기도 가상군 염색로 55"),
    ("C1006", "하늘텍스타일", "유통", "서울", "한모의", "서울시 모의구 하늘길 6"),
]

AGENTS = [("A01", "가상에이전트"), ("A02", "MOCK AGENCY"), ("A03", "샘플무역")]

PROTOCOLS = [  # (코드, 이름)
    ("MS0850", "MS 0850 섬유 기본 물성(가상)"),
    ("MS1010", "MS 1010 염색 견뢰도(가상)"),
    ("MS2020", "MS 2020 의류 치수 안정성(가상)"),
    ("MS3030", "MS 3030 유해물질 기본(가상)"),
    ("MS4040", "MS 4040 기능성 원단(가상)"),
]

TEST_PROTOCOLS = [("TP01", "기본 물성 패키지"), ("TP02", "견뢰도 패키지"), ("TP03", "유해물질 패키지")]

COUNTRIES = [("KR", "KOREA"), ("VN", "VIETNAM"), ("CN", "CHINA"), ("ID", "INDONESIA"), ("BD", "BANGLADESH")]
TEST_TYPES = [("Q", "품질검사"), ("E", "수출검사"), ("R", "의뢰시험")]
MERCH_ORGS = [("M1", "M-ORG1"), ("M2", "M-ORG2")]
BRANDS = [("BR1", "MOCKBRAND"), ("BR2", "TESTLINE"), ("BR3", "SAMPLE CO")]
END_USES = [("U1", "의류용"), ("U2", "침구용"), ("U3", "산업용")]

TEST_ITEMS = [  # (코드, 시험항목, 수수료)
    ("T001", "치수변화율", 15000),
    ("T002", "인장강도", 20000),
    ("T003", "마찰견뢰도", 12000),
    ("T004", "세탁견뢰도", 18000),
    ("T005", "pH", 10000),
    ("T006", "폼알데하이드", 25000),
    ("T007", "섬유혼용률", 30000),
]

SAMPLE_TYPES = ["원단", "원사", "의류", "부자재", "기타"]
PRODUCT_TYPES = ["", "일반", "아동", "유아"]
BIZ_TYPES = ["", "제조", "무역", "가공", "유통"]
REGIONS = ["", "서울", "경기", "부산", "대구", "기타"]

CATEGORY = {  # 품목분류 → 중분류 → 소분류 (연쇄 콤보)
    "섬유분야": {"원료": ["원료", "면", "폴리에스터"], "원단": ["직물", "편물", "부직포"], "제품": ["의류", "침구", "잡화"]},
    "화학분야": {"화장품": ["기초", "색조"], "세제": ["가정용", "산업용"]},
    "환경분야": {"대기": ["실내공기", "배출가스"], "수질": ["먹는물", "폐수"]},
}

LOOKUPS = {
    # 이름: (제목, 데이터, 열 제목)
    "buyer": ("바이어 검색", [(c, n, p) for c, n, p in BUYERS], ("코드", "바이어명", "담당자")),
    "company": ("업체 검색", [(c[0], c[1], c[4]) for c in COMPANIES], ("코드", "업체명", "대표자")),
    "agent": ("Agent 검색", AGENTS, ("코드", "Agent명")),
    "protocol": ("Protocol 검색", PROTOCOLS, ("코드", "Protocol / Standard")),
    "test_protocol": ("Test Protocol 검색", TEST_PROTOCOLS, ("코드", "이름")),
    "country": ("국가 검색", COUNTRIES, ("코드", "국가")),
    "test_type": ("Test Type 검색", TEST_TYPES, ("코드", "Test Type")),
    "merch_org": ("Merch Org 검색", MERCH_ORGS, ("코드", "Merch Org")),
    "brand": ("Brand 검색", BRANDS, ("코드", "Brand")),
    "end_use": ("End Use 검색", END_USES, ("코드", "End Use")),
    "care": ("Care 검색", [("C01", "손세탁"), ("C02", "드라이클리닝"), ("C03", "40도 세탁")], ("코드", "Care Instruction")),
    "test_item": ("시험항목 검색", [(c, n, str(f)) for c, n, f in TEST_ITEMS], ("코드", "시험항목", "수수료")),
}


def company(code):
    for c in COMPANIES:
        if c[0] == code:
            return c
    return None


def search(source, keyword):
    """키워드가 코드나 이름에 들어 있는 항목(대소문자 무시)."""
    rows = LOOKUPS[source][1]
    k = (keyword or "").strip().lower()
    if not k:
        return list(rows)
    return [r for r in rows if k in r[0].lower() or k in r[1].lower()]


def exact(source, text):
    """코드나 이름이 정확히 같은 항목들."""
    t = (text or "").strip().lower()
    return [r for r in LOOKUPS[source][1] if t and (t == r[0].lower() or t == r[1].lower())]
