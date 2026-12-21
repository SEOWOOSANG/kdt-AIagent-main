"""Reviewed policies for the exact local product guides. Money is in won, rates in basis points."""
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from functools import lru_cache
import hashlib
import re

from backend.config import PDF_DIR, DEMO_DAY, REPORT_MONTH

DEMO_DATE = date.fromisoformat(f"{REPORT_MONTH}-{DEMO_DAY:02d}")
# The demo wallet represents established cards. Use real prior-month rows when present.
DEMO_PRIOR = {"bc": 400_000, "loca": 500_000}
DEMO_ISSUED = {}  # Optional date per product for first-issue scenarios.
EDITIONS = {
    "eda424568297267d5eaebfa92f9e244e4a669a50f069f641e65e4ede13b5032f": "bc",
    "74bd10ca8f7522409377b4a486c09cf4f926910e279fb0322b743b25e3159435": "loca",
    "e0fa7eb74080d7b2b70b90b68bebc4473665460549b615139f141edac3d97b90": "weekly",
    "ca189d2a79c21ac12bb5885b39aa1bc3032cf0fcd64ee33d919f6507f7403ac4": "m",
}
TAGS = {
    "m": ["커피·영화 3~4.5%", "GS 리터당 60M", "온라인 간편결제 5%", "보너스 1만M"],
    "weekly": ["주말 캐시백 0.5~2%", "주중 실적 5만원", "월 한도 2만원"],
    "loca": ["생활업종 36,500원", "전월실적 50만", "항목별 5천원", "스트리밍 월 1,500원"],
    "bc": ["페이북 결제 1%", "온라인 4%", "해외 2%", "전월 40만·80만"],
}
UNITS = {"m": "M포인트", "bc": "페이북 머니", "loca": "원 할인", "weekly": "원 캐시백"}


@lru_cache(maxsize=16)
def _edition(path, modified, size):
    return EDITIONS.get(hashlib.sha256(path.read_bytes()).hexdigest(), "")


def edition(filename):
    if not filename:
        return ""
    path = PDF_DIR / filename
    try:
        stat = path.stat()
        return _edition(path, stat.st_mtime_ns, stat.st_size)
    except OSError:
        return ""


def compact(text):
    return "".join(text.upper().split())


def rounded(amount, bp):
    return (amount * bp + 5000) // 10000


def week_start(day):
    return day - timedelta(days=day.weekday())


def first_issue(kind, day):
    issued = DEMO_ISSUED.get(kind)
    if not issued or issued > day:
        return False
    if kind == "weekly":
        return week_start(issued) == week_start(day)
    return (day.year - issued.year) * 12 + day.month - issued.month <= 1


def context(card, day):
    kind = card["kind"]
    prior = card.get("prior")
    fresh = first_issue(kind, day)
    if prior is None:
        prior = DEMO_PRIOR.get(kind, 0)
    if fresh and kind in ("bc", "loca"):
        prior = max(prior, card["target_spending"])
    return prior, fresh


def monthly_limit(card, day):
    if card["kind"] == "bc":
        prior, _ = context(card, day)
        return 26000 if prior >= 800000 else 13000 if prior >= 400000 else 0
    if card["kind"] == "loca" and context(card, day)[0] < 500000:
        return 0
    return card["max_discount"]


# The outcome carries the PDF page and a clause anchor used by the source viewer.
def result(value, counted, note, page=0, anchor="", bucket="", used=None, **evidence):
    return dict(reward=value, counted=counted, note=note, page=page, anchor=anchor,
                bucket=bucket, used=value if used is None else used, **evidence)


PUBLIC = r"국세|관세|지방세|세금|위택스|홈택스|건강보험|국민연금|고용보험|산재보험|대학등록금|등록금|과태료|벌금|통행료|통행요금|고속버스|학교납입금|교납입금|장애인고용부담금|벌과금|인지세|송달료"
FEES = r"카드론|현금서비스|연회비|연체료|수수료|대출이자|할부이자|카드이자|연체이자|^이자$"
PREPAID = r"상품권|기프트|선불카드|포인트충전"
IN_STORE = r"오프라인|매장|현장|방문결제|만나서결제|대면결제"
DIRECT = IN_STORE + r"|직접결제|가맹점결제|일반구매|자동이체아님|자동납부제외|자동납부X|^비자동납부|비정기결제|일반결제|일회성|1회성|단건결제|수동납부|일반납부|직접납부|자동납부아님"
PAY = r"카카오페이|네이버페이|삼성페이|스마일페이|SSG페이|쿠페이|11PAY|애플페이|APPLEPAY"
TRANSIT = r"지하철|시내버스|^버스(?:요금|이용)?$"


def loca(m, cat, n, history, prior):
    # LOCA 365 pp.3–5. Exclusions from spend and exclusions from discounts differ.
    if re.search("택시|카카오T|고속버스", m):
        return result(0, False, "대중교통 할인·실적 제외", 4, "택시")
    if (cat == "세금" or re.search(f"{PUBLIC}|{FEES}|{PREPAID}|무이자|택시|카카오T|임대료|캐시백신청|민원발급", m)):
        return result(0, False, "할인·실적 제외", 5, "이용실적산정시제외대상")
    if prior < 500000:
        return result(0, True, "전월 실적 50만원 미달", 3, "지난달")
    if re.search("아파트관리비|^관리비|아파트.*관리비", m):
        group, anchor = "관리비", "아파트관리비"
    elif re.search("도시가스|전기료|전기요금|한국전력|한전", m):
        group, anchor = "공과금", "도시가스비"
    elif re.search(r"SKT|SK텔레콤|(?<![A-Z])KT(?![A-Z])|LGU\+|LG유플러스", m) and cat == "통신":
        group, anchor = "통신", "이동통신"
        if re.search("휴대폰구매|단말기|기기구매|기기변경|휴대폰구입", m):
            return result(0, True, "이동통신요금 자동납부만 할인", 4, "이동통신")
        if re.search("결합|알뜰|인터넷|TV", m):
            return result(0, True, "결합상품·알뜰폰 제외", 4, "결합상품")
    elif re.search(TRANSIT, m) and not re.search("시외|공항|고속", m):
        group, anchor = "교통", "대중교통"
    elif re.search("생명보험|손해보험", m):
        group, anchor = "보험", "보험료"
        if re.search(PAY + "|간편결제|페이코", m):
            return result(0, True, "보험료 간편결제 제외", 4, "보험료자동납부")
    elif "학습지" in m:
        group, anchor = "학습지", "학습지"
        if re.search("온라인|PG결제", m):
            return result(0, True, "학습지 오프라인 결제만 가능", 4, "오프라인이용")
    elif re.search("배달의민족|배민|요기요|쿠팡이츠", m):
        group, anchor = "배달", "배달앱"
    elif re.search(r"넷플릭스|유튜브|왓챠|멜론|지니뮤직|디즈니플러스|디즈니\+", m):
        group, anchor = "구독", "스트리밍"
        if re.search("앱스토어|구글플레이|앱마켓|합산청구|통신사결제|개별구매", m):
            return result(0, True, "공식 서비스 정기결제만 가능", 4, "정기결제")
    else:
        anchor = {"교통": "시내버스", "구독": "스트리밍", "배달": "배달앱",
                  "공과금": "도시가스비", "통신": "이동통신"}.get(cat)
        return result(0, True, "생활업종 할인 대상 아님", 4 if cat == "교통" else 3, anchor or "지난달", unmatched=True)

    channel = {"관리비": "자동납부", "공과금": "자동납부", "통신": "자동납부",
               "보험": "자동납부", "학습지": "오프라인", "구독": "공식 정기결제", "배달": "공식 앱"}.get(group)
    if channel and group != "학습지" and re.search(DIRECT, m):
        return result(0, True, f"{channel} 이용 시에만 할인", 4, anchor)
    if group != "구독" and n < 20000:
        return result(0, True, "건당 2만원 미만", 3, "건당2만원")
    if group in ("통신", "구독") and history[group]:
        return result(0, True, f"{group} 월 1회 사용 완료", 4 if group == "통신" else 3, anchor)
    left = (1500 if group == "구독" else 5000) - history[group]
    raw = min(1500, n) if group == "구독" else n // 10
    amount = min(raw, left)
    note = "월 1회 1,500원 정액" if group == "구독" else "10% 할인"
    if not amount:
        note = f"{group} 월 한도 소진"
    elif amount < raw:
        note += f" 중 잔여 한도 {left:,}원 적용"
    if channel:
        note += f" · {channel} 기준"
    return result(amount, True, note, 3, anchor, group)


MALLS = {
    "종합몰": "네이버쇼핑|쿠팡(?!이츠|와우|플레이)|G마켓|옥션|11번가|이마트몰|SSG|신세계몰|롯데온",
    "패션몰": "무신사|지그재그|W컨셉|(?<![가-힣A-Z])크림(?=$|온라인|앱|결제|카드|네이버|카카오|페이북|매장|오프라인)|오늘의집",
    "생활몰": "컬리|오아시스|교보문고|영풍문고|예스24",
}


def paybook(m, cat, n, history, prior):
    # BC pp.1–4, 8–11. Only special rewards consume mall and combined caps.
    if cat in ("세금", "공과금") or re.search(f"{PUBLIC}|{FEES}|{PREPAID}|{TRANSIT}|무이자|임대료|월세|하이패스|TV수신료|우편요금|여권발급", m):
        return result(0, False, "적립·실적 제외", 9, "전월실적제외항목")
    if "해외" in m and "국내" not in m:
        if re.search("가상화폐|사행성|국내전용", m):
            return result(0, True, "해외 적립 제외", 4, "해외적립")
        return result(rounded(n, 200), True, "해외겸용 원화 청구액 2% 적립", 4, "해외가맹점")
    if prior < 400000:
        return result(0, True, "전월 실적 40만원 미달", 8, "전월실적40만원")
    if "쿠팡이츠" in m or cat == "배달":
        return result(0, True, "음식 배달 특별 적립 제외", 3, "쿠팡이츠")
    for group, pattern in MALLS.items():
        if re.search(pattern, m):
            if re.search(IN_STORE + "|PG결제|간편결제|" + PAY, m):
                if re.search(IN_STORE, m):
                    return result(0, True, "오프라인 매장 특별 적립 제외", 3, "오프라인매장")
                return result(0, True, "온라인 대상 가맹점 직접 결제 기준", 10, "간편결제")
            tier = 2 if prior >= 800000 else 1
            cap = min(5000*tier - history[group], 13000*tier - history["통합"])
            value = min(rounded(n, 400), cap)
            if cap:
                note = f"{group} 온라인 4% 적립 · 결제 전 잔여 한도 {cap:,}원"
            else:
                note = "온라인 통합 한도 소진" if history["통합"] >= 13000*tier else f"{group} 월 한도 소진"
            return result(value, True, note, 3 if group == "생활몰" or not cap else 2, group, group, tier=tier)
    if "페이북" in m and re.search("IC결제|마그네틱|스와이프|일반결제", m):
        return result(0, True, "매장 일반 결제 제외 · 페이북 QR 결제 필요", 2, "일반결제")
    if "페이북" in m and not re.search(PAY + "|일반결제|페이북미사용|페이북아님", m):
        return result(rounded(n, 100), True, "페이북 직접 결제 1% 적립", 1, "페이북결제")
    return result(0, True, "기본 적립은 페이북 결제 필요", 1, "페이북결제")


def mboost(m, cat, n, history, day, total, fresh):
    # M BOOST pp.3–5. The demo billing period is the calendar month.
    if re.search(FEES, m):
        return result(0, False, "이용금액 합산 제외", 4, "이용금액합산제외")
    if cat == "세금":
        return result(0, True, "세금은 M포인트 적립 제외 · 이용액 합산", 4, "공과금납부액")
    if cat == "공과금" or re.search(f"{PUBLIC}|{PREPAID}|무이자|할인서비스", m):
        return result(0, True, "M포인트 적립 제외", 4, "적립제외장기")
    if "GS칼텍스" in m:
        key = f"주유{day}"
        if "LPG" in m or history[key] >= 2:
            return result(0, True, "LPG 제외 · 주유 일 2회 제한", 3, "GS칼텍스")
        volume = re.search(r"(\d{1,5}(?:\.\d{1,3})?)\s*(?:L(?![A-Z])|리터)", m)
        if not volume or not Decimal(volume[1]):
            return result(0, True, "주유량 필요 · 예) GS칼텍스 30L", 3, "GS칼텍스", key, 1)
        liters = Decimal(volume[1]) * min(n, 100000) / n
        points = int((liters * 60).quantize(Decimal(1), rounding=ROUND_HALF_UP))
        return result(points, True, "휘발유 환산량 기준 1L당 60M · 건당 10만원까지", 3, "GS칼텍스", key, 1)
    if re.search("현대자동차|기아", m) and "신차" in m:
        return result(rounded(n, 150), True, "신차 1.5% 특별 적립", 3, "신차구매")
    if total < 500000 and not fresh:
        return result(0, True, "이번 달 이용금액 50만원 미달", 3, "50만원미만시적립제외")
    if re.search("스타벅스|폴바셋|이디야|CGV|롯데시네마|메가박스", m):
        bp, anchor = 300, "스타벅스" if cat == "카페" else "메가박스"
    elif re.search(f"{TRANSIT}|택시|카카오T|파리바게뜨|뚜레쥬르|파리크라상", m) and "시외" not in m:
        bp, anchor = 200, "대중교통" if cat == "교통" else "베이커리"
    elif cat == "편의점" or "학원" in m:
        bp, anchor = 100, "편의점"
    elif cat == "통신" or re.search("외식|식당|음식점", m):
        bp, anchor = 70, "외식"
    else:
        bp, anchor = 50, "온라인쇼핑몰" if cat == "쇼핑" else "상기가맹점외"
    tier = 2 if total >= 1000000 else 1
    if tier == 2:
        bp = bp * 3 // 2
    foreign = "해외" in m and "국내" not in m
    online = ("온라인" in m or cat in ("배달", "쇼핑", "구독")) and not re.search(IN_STORE, m)
    if total >= 500000 and (foreign or (online and re.search(PAY, m))):
        if not (foreign and re.search("APPLEPAY|애플페이", m)):
            left = 10000 - history["5%"]
            special = min(rounded(n, 500), left)
            base = rounded(max(0, n - left * 20), bp)
            if left == 0:
                note = f"5% 통합 한도 소진 · 기본 {bp/100:g}% 적용"
            elif n > left * 20:
                note = f"{left * 20:,}원까지 5% · 초과분 기본 {bp/100:g}% 적용"
            else:
                note = f"5% 적립 · 결제 전 잔여 한도 {left:,}M"
            return result(special + base, True, note, 3,
                          "해외가맹점이용" if foreign else "온라인간편결제", "5%", special,
                          bp=bp, tier=tier, base_anchor=anchor, cap_left=left)
    return result(rounded(n, bp), True, f"기본 {bp/100:g}% 적립", 3, anchor, bp=bp, tier=tier)


def weekly(m, cat, n, history, day, fresh):
    # Weekly p.1. The rate is determined by the same week's Mon–Fri purchases.
    if cat == "세금" or re.search(f"{FEES}|고용보험|산재보험|국세|지방세", m):
        return result(0, False, "실적·캐시백 제외", 1, "지방세")
    key = week_start(day)
    if day.weekday() < 5:
        return result(0, True, "평일 실적 적립 · 주말에만 캐시백", 1, "평일이용실적", key, n)
    spend = history[key]
    bp = 200 if spend >= 200000 else 100 if spend >= 100000 else 50 if spend >= 50000 or fresh else 0
    if not bp:
        return result(0, False, "이번 주 평일 실적 5만원 미달", 1, "평일이용실적")
    # Settle cumulative weekend spend once, distributing the change across transactions.
    weekend = f"주말{key}"
    raw = ((history[weekend] + n) * bp // 10000) - (history[weekend] * bp // 10000)
    history[weekend] += n
    left = 20000 - history["주말"]
    note = f"이번 주 평일 {spend:,}원 · 주말 {bp/100:g}% 캐시백" if left else "월 2만원 소진"
    return result(min(raw, left), False, note, 1, "평일이용실적", "주말", bp=bp)


def settle(card, transactions, as_of=DEMO_DATE):
    """Replay one billing month in approval order. Never mutate inputs."""
    kind = card["kind"]
    rows = sorted(transactions, key=lambda t: t["timestamp"])
    total = sum(t["amount"] for t in rows)
    billed = sum(t["amount"] for t in rows if not re.search(FEES, compact(t["merchant"]))) if kind == "m" else total
    history = defaultdict(int)
    ledger = []
    for tx in rows:
        day = date.fromisoformat(tx["timestamp"][:10])
        m, cat, n = compact(tx["merchant"]), tx["category"], tx["amount"]
        prior, fresh = context(card, day)
        if kind == "loca":
            out = loca(m, cat, n, history, prior)
        elif kind == "bc":
            out = paybook(m, cat, n, history, prior)
        elif kind == "weekly":
            out = weekly(m, cat, n, history, day, fresh)
        elif kind == "m":
            out = mboost(m, cat, n, history, day, billed, fresh)
        else:
            out = result(0, False, "검증된 약관 없음 · 산정 보류")
        if out["bucket"]:
            history[out["bucket"]] += out["used"]
        if kind == "bc" and out["bucket"] in MALLS:
            history["통합"] += out["used"]
        reward = out["reward"]
        value = reward * 2 // 3 if kind == "m" else reward
        ledger.append({**tx, **out, "discount": value, "is_performance_counted": out["counted"],
                       "reward_unit": UNITS.get(kind, "원")})
    counted = sum(t["amount"] for t in ledger if t["counted"])
    bonus = 10000 if kind == "m" and billed >= 1000000 else 0
    benefit = sum(t["discount"] for t in ledger) + bonus * 2 // 3
    cap_used = {"m": history["5%"], "bc": history["통합"]}.get(kind, benefit)
    return {**card, "transactions": ledger, "total_spent": total, "counted_total": counted,
            "current_spending": history[week_start(as_of)] if kind == "weekly" else counted,
            "used_discount": benefit, "limit_used": cap_used, "max_discount": monthly_limit(card, as_of),
            "bonus_points": bonus, "reward_unit": UNITS.get(kind, "원"),
            "main_benefits": TAGS.get(kind, card["main_benefits"])}


def rank(cards, merchant, category, amount, timestamp):
    day = date.fromisoformat(timestamp[:10])
    options = []
    for card in cards:
        probe = dict(id=None, card_id=card["id"], timestamp=timestamp,
                     merchant=merchant, category=category, amount=amount)
        after = settle(card, [*card["transactions"], probe], day)
        tx = next(t for t in after["transactions"] if t["id"] is None)
        before = settle(card, card["transactions"], day) if card["kind"] == "weekly" else card
        gap = max(0, before["target_spending"] - before["current_spending"])
        options.append({**tx, "card": before, "gap": gap,
                        "remaining": max(0, after["target_spending"] - after["current_spending"]),
                        "bonus": after["bonus_points"] - before["bonus_points"]})
    return sorted(options, key=lambda e: (e["discount"], e["counted"], e["gap"]), reverse=True)


def missed_cases(cards):
    """Estimate feasible gains. Keep each accepted switch in the simulated wallet.
    Reprice both cards, including later capped purchases and lost spending tiers.
    """
    wallet = {c["id"]: c for c in cards}
    cases = []
    original = sorted((t for c in cards for t in c["transactions"]), key=lambda t: t["timestamp"])
    for tx in original:
        src = wallet[tx["card_id"]]
        remaining = [t for t in src["transactions"] if t["id"] != tx["id"]]
        without = settle(src, remaining)
        lost = src["used_discount"] - without["used_discount"]
        best_gain = 0
        for other in wallet.values():
            if other["id"] == src["id"]:
                continue
            moved = {**tx, "card_id": other["id"]}
            updated = settle(other, [*other["transactions"], moved])
            gain = updated["used_discount"] - other["used_discount"] - lost
            if gain > best_gain:
                best_gain, best = gain, updated
        if best_gain:
            wallet[src["id"]] = without
            wallet[best["id"]] = best
            cases.append(dict(tx_id=tx["id"], date=tx["timestamp"][:10], merchant=tx["merchant"],
                              amount=tx["amount"], used_card=src["name"], better_card=best["name"],
                              missed_amount=best_gain))
    return sorted(cases, key=lambda c: -c["missed_amount"])
