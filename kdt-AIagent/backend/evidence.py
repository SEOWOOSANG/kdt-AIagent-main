"""Page selectors for the four reviewed PDF editions.

Each pattern extracts a verbatim passage. Captures mark only the applicable
terms, never other columns in a rate table. No generated text is quoted.
"""
import re

from backend.benefits import compact


def term(merchant, names, fallback):
    """Return a PDF spelling, allowing a query to use a merchant alias."""
    for name in names.split("|"):
        if compact(name) in merchant:
            return name
    return fallback


def mark(text):
    return "(" + re.escape(text) + ")"


def exclusions(page, prefix, merchant, names):
    name = term(merchant, names, "")
    return [(page, [prefix] + ([mark(name).replace(r"\ ", r"\s*")] if name else []))]


EXCLUDED = ("무이자|국세|관세|지방세|건강보험|국민연금|고용보험|산재보험|장애인 고용 부담금|"
            "고속도로 통행 요금|고속버스|상품권|선불카드|연회비|이자|수수료|현금서비스|카드론|과태료|인지세|송달료")


def loca(c, m, cat):
    a = c["anchor"]
    if a == "택시":
        excluded = "고속버스" if "고속버스" in m else "택시"
        traffic = r"택시, 고속버스, 시외버스 이용금액은 (혜택이 제공되지 않습니다)\."
        return [(4, [traffic.replace(excluded, mark(excluded))]),
                (5, [r"(이용실적 산정 시 제외 대상)", mark(excluded)])]
    if c["page"] == 5:
        return exclusions(5, r"(이용실적 산정 시 제외 대상)", m, EXCLUDED + "|임대료|포인트충전")
    prior = r"지난달 1일 ~ 말일까지 (50만원 이상)\(본인, 가족카드 합산\) 이용 시 혜택이 제공됩니다\."
    minimum = r"(건당 2만원 이상) 결제 건에 대해서 혜택이 제공됩니다\."
    if c.get("unmatched"):
        if cat == "교통":
            return [(4, [r"(지하철, 시내버스 이용 건만) 혜택이 제공되며 택시, 고속버스, 시외버스 이용금액은 혜택이 제공되지 않습니다\."])]
        if cat in ("구독", "배달", "통신", "공과금"):
            return [(3, [{"구독": r"(스트리밍) 넷플릭스.*?디즈니플러스", "배달": r"(배달앱) 배달의민족.*?쿠팡이츠",
                          "통신": r"(이동통신) SKT , KT , LG U\+", "공과금": r"(공과금) 도시가스비, 전기료"}[cat]])]
        return [(3, [r"(생활업종) 월 최대 36,500원 결제일 할인", prior])]
    if a == "지난달":
        return [(3, [prior])]
    if a == "건당2만원":
        return [(3, [minimum])]
    a = {"결합상품": "이동통신", "보험료자동납부": "보험료",
         "오프라인이용": "학습지", "정기결제": "스트리밍"}.get(a, a)
    channels = {
        "아파트관리비": r"(아파트 관리비 자동납부) 건만 혜택이 제공됩니다\.",
        "도시가스비": r"도시가스비, 전기료 (자동납부 건만) 혜택이 제공됩니다\.",
        "이동통신": r"(이동통신요금 자동납부) 건만 혜택이 제공되며.*?제공되지 않습니다\. ㆍ(월 1회) 제공됩니다\.",
        "보험료": r"(보험료 자동납부) 건만 혜택이 제공되며, 모든 (간편결제).*?제공되지 않습니다\.",
        "학습지": r"(오프라인 이용 건만) 혜택이 제공되며.*?제공되지 않습니다\.",
        "배달앱": r"(공식 앱)을 통한 결제 시 혜택이 제공되며, (가맹점 직접 결제) 건은 혜택이 제공 되지 않습니다\.",
        "스트리밍": r"서비스 대상 가맹점 공식 홈페이지 또는 앱을 통해 직접 신청한 (정기결제) \(자동이체\) 이용 건만",
        "대중교통": r"(지하철, 시내버스 이용 건만)",
    }
    if c["page"] == 4:
        parts = [channels[a]]
        if a == "스트리밍":
            parts.append(r"(1회성 일반구매) 결제 및 통신요금 내 합산 청구, 앱마켓.*?제공되지 않습니다\.")
        return [(4, parts)]
    label, names, default = {
        "아파트관리비": ("아파트관리비", "", ""),
        "도시가스비": ("공과금", "도시가스비", "도시가스비" if "도시가스" in m else "전기료"),
        "이동통신": ("이동통신", "SKT|KT|LG U+", "SKT" if "SK텔레콤" in m else "LG U+"),
        "보험료": ("보험료", "생명보험|손해보험", ""),
        "학습지": ("학습지", "", ""),
        "배달앱": ("배달앱", "배달의민족|요기요|쿠팡이츠", "배달의민족"),
        "스트리밍": ("스트리밍", "넷플릭스|유튜브|왓챠|멜론|지니뮤직", "디즈니플러스"),
        "대중교통": ("대중교통", "지하철|버스", ""),
    }[a]
    name = term(m, names, default) if names else ""
    pieces = [mark(label)]
    if name:
        pieces.append(r"(?<![A-Z])" + mark(name))
    if a == "스트리밍":
        pieces.append(r"(1,500원 월 1회)" if c["reward"] else r"1,500원 (월 1회)")
    elif c["reward"]:
        pieces.extend([r"(10%) 월 35,000원\((각 5,000원)\)", minimum])
    else:
        pieces.append(r"월 35,000원\((각 5,000원)\)")
        return [(3, pieces), (6, [r"승인시점 기준으로 (남은 할인한도 내에서) 할인 혜택이 제공됩니다\."])]
    return [(3, pieces), (4, [channels[a]])]


def paybook(c, m, cat):
    a = c["anchor"]
    if a == "전월실적제외항목":
        if "한국전력" in m or "한전" in m:
            m = "전기"
        return exclusions(9, r"(전월실적 제외 항목)", m, EXCLUDED + "|우편요금|지하철|시내버스|아파트관리비|임대료|도시가스|전기|하이패스")
    if a == "전월실적40만원":
        return [(8, [r"(전월실적 40만원 이상)인 경우에 한해 당월 1일부터 말일까지 기본 적립 및 특별 적립 서비스가 제공되며"])]
    if a == "해외가맹점":
        return [(4, [r"해외 가맹점 및 해외 직접 구매 이용 시 전월실적 · 적립 한도 없이 (2%) 적립",
                     r"해외 적립은 (해외겸용 카드)\(Mastercard\) 이용 시 제공", r"해외 적립은 최종 원화 청구금액을 기준으로 제공"])]
    if a == "해외적립":
        return [(4, [r"해외 (가상화폐) 또는 해외 (사행성) 가맹점 이용 건 적립 제외"])]
    if a == "페이북결제":
        return [(1, [r"국내 가맹점에서 (페이북 결제) 시 적립 한도 없이 (1%) 적립"]),
                (2, [r"(전월실적 40만원 이상) 이용 시 기본 적립 서비스 적용"])]
    if a == "일반결제":
        return [(2, [r"오프라인 가맹점 현장에서 페이북카드로 (페이북 QR 결제)", r"매장에서 페이북 카드로 (일반 결제).*?적립 제외"])]
    if a == "쿠팡이츠":
        return [(3, [r"(음식 배달)\(쿠팡이츠 등\) 결제 건은 (혜택 제외)"])]
    if a == "오프라인매장":
        return [(3, [r"특별 적립은 (온라인 가맹점 결제)에 한하며 (오프라인 매장 결제 건은 적립 제외)"])]
    if a == "간편결제":
        return [(10, [r"키오스크, (간편결제).*?간편결제명 \(네이버페이, 카카오페이 등\)인 경우"])]
    malls = {"종합몰": "네이버쇼핑|쿠팡|G마켓|옥션|11번가|이마 트몰|SSG.com|신세계몰|롯데온",
             "패션몰": "무신사|지그재그|W컨셉|크림|오늘의집",
             "생활몰": "컬리|오아시스|교보문고|영풍문고|예스24"}
    name = term(m, malls[a], "SSG.com")
    rate = r"3대 온라인 카테고리 결제 시 (4%) 적립"
    tier = c["tier"]
    limit = (r"(40만원 이상) (5,000원)" if tier == 1 else r"(80만원 이상) (10,000원)")
    row = [mark(a), mark(name)]
    caps = [r"(카테고리별 적립 한도)", limit, r"통합", mark("13,000원" if tier == 1 else "26,000원")]
    if not c["reward"]:
        caps.append(r"한도 초과 시 특별 적립대상 가맹점 이용 금액은 (머니 적립 제외)")
        if a == "생활몰":
            return [(3, row + caps)]
        return [(3, caps), (2, row)]
    if a == "생활몰":
        return [(2, [rate]), (3, row + caps)]
    return [(2, [rate] + row), (3, caps)]


def mboost(c, m, cat):
    a = c["anchor"]
    if a == "50만원미만시적립제외":
        return [(3, [r"당월 이용 금액 (50만원 미만 시 적립 제외)"])]
    if a == "이용금액합산제외":
        return [(4, [r"(당월 이용 금액 합산 제외 기준) · 장기카드대출.*?이자 이용 금액 제외"])]
    if c["page"] == 4:
        if cat == "세금" and not any(s in m for s in ("국세", "지방세", "관세")):
            m = "공과금"
        if "한국전력" in m or "한전" in m or "전기료" in m:
            m = "전기요금"
        return exclusions(4, r"(적립 제외)(?= 장기카드대출)", m, EXCLUDED + "|아파트 관리비|전기 요금|도시가스 요금|등록금|공과금")
    bonus = [r"당월 이용 금액 (100만원 이상) 시 (1만 M포인트 보너스 리워드) 적립"] if c.get("bonus") else []
    if a == "GS칼텍스":
        return [(3, [r"(GS칼텍스) 주유 시 (리터당 60 M포인트) 적립", r"(일 2회, 1회 10만원 한도), LPG 제외"] + bonus)]
    if a == "신차구매":
        return [(3, [r"현대자동차·기아 (신차 구매) 시 (1\.5%) M포인트 적립"] + bonus)]
    parts = []
    if c.get("bucket") == "5%":
        title = "해외 가맹점" if a == "해외가맹점이용" else "온라인 간편결제서비스"
        if c["cap_left"] > 0:
            parts.append(mark(title) + r" 이용 시 (5%) M포인트 적립")
        parts.append(r"적립 한도 : (월 1만 M포인트)\(간편결제서비스·해외 가맹점 통합\)")
        if c["amount"] > c["cap_left"] * 20:
            parts.append(r"(적립 한도 초과 시 기본 적립률 적용)")
        else:
            return [(3, parts + bonus)]
        a = c["base_anchor"]
    tier = c["tier"]
    parts.append(r"기본 \((50만원 이상 100만원 미만)\)" if tier == 1 else r"X 1\.5배 \((100만원 이상)\)")
    if a in ("스타벅스", "메가박스"):
        label = term(m, "스타벅스|폴바셋|이디야|CGV|롯데시네마|메가박스", a)
    elif a in ("대중교통", "베이커리"):
        label = term(m, "지하철|택시|시내버스|파리바게뜨|뚜레쥬르|파리크라상", "택시" if "카카오T" in m else "시내버스")
    elif a == "편의점":
        label = "학원" if "학원" in m else "편의점"
    elif a == "외식":
        label = "통신" if cat == "통신" else "외식"
    else:
        label = term(m, "백화점|면세점|병원|약국|항공|서점|차량정비|학원|보험|화장품|의류|하이패스",
                     {"마트": "대형마트", "쇼핑": "온라인쇼핑몰", "카페": "커피", "영화": "영화",
                      "보험": "보험"}.get(cat, "해외 이용" if "해외" in m else "상기 가맹점 외"))
    parts.append(mark(label))
    rate = f"{c['bp']/100:g}%"
    parts.append(r"(?<![\d.])" + mark(rate))
    return [(3, parts + bonus)]


def weekly(c, m, cat):
    if c["anchor"] == "지방세":
        return [(1, [r"(지방세, 국세 세금납부 및 고용보험, 산재보험 이자, 각종 수수료).*?포함되지 않습니다\."])]
    parts = [r"매주 (평일 이용실적)\(월~금\) 주말\(토,일\) 캐시백"]
    rows = {50: r"(5만원~10만원 미만) 주말이용실적의 (0\.5%) 캐시백",
            100: r"(10만원~20만원 미만) 주말이용실적의 (1\.0%) 캐시백",
            200: r"(20만원 이상) 주말이용실적의 (2\.0%) 캐시백"}
    parts += [rows[c["bp"]] if c.get("bp") else r"(5만원)~10만원 미만",
              r"월 캐시백 한도", r"(2만원)"]
    return [(1, parts)]


def passages(clause, merchant, category):
    select = {"bc": paybook, "loca": loca, "weekly": weekly, "m": mboost}
    pages = select[clause["kind"]](clause, compact(merchant), category)
    if clause["kind"] == "m" and clause["reward"] and clause["winner"]:
        pages.append((5, [r"H-Coin 전환 (300 M포인트 = 200 H-Coin)"]))
    return pages
