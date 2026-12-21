"""동적 카드 약관 규칙 기반 할인 계산, 업종 분류, 승인 문자 파싱 및 월간 진단."""

import math
import re
from datetime import datetime
from typing import Dict, List, Optional, Tuple

from backend.config import DEMO_DAY, DEMO_MONTH, REPORT_YEAR


def won(n: int) -> str:
    return f"{int(round(n)):,}원"


def floor10(n: float) -> int:
    return int(math.floor(n / 10.0) * 10)


def has_batchim(word: str) -> bool:
    s = str(word).strip()
    if not s:
        return False
    ch = s[-1]
    code = ord(ch)
    if 0xAC00 <= code <= 0xD7A3:
        return (code - 0xAC00) % 28 != 0
    if ch in "0136789":
        return True
    return ch.lower() in "lmnr"


def eun_neun(word: str) -> str:
    return f"{word}{'은' if has_batchim(word) else '는'}"


def euro_ro(word: str) -> str:
    s = str(word).strip()
    if not s:
        return word
    ch = s[-1]
    code = ord(ch)
    jong = (code - 0xAC00) % 28 if 0xAC00 <= code <= 0xD7A3 else -1
    suffix = "으로" if (has_batchim(s) and jong != 8) else "로"
    return f"{word}{suffix}"


ISSUER_COLORS: Dict[str, str] = {
    "신한": "#1E40AF",
    "현대": "#111827",
    "삼성": "#0E7490",
    "KB": "#B45309",
    "국민": "#B45309",
    "롯데": "#BE123C",
    "우리": "#0284C7",
    "하나": "#047857",
    "농협": "#15803D",
    "NH": "#15803D",
    "BC": "#B91C1C",
    "카카오": "#CA8A04",
    "토스": "#1D4ED8",
    "기업": "#1E3A8A",
    "IBK": "#1E3A8A",
}

FALLBACK_PALETTE = ["#1E40AF", "#111827", "#0E7490", "#4338CA", "#0F766E", "#9F1239"]


def pick_card_color(issuer: str, card_name: str, index: int = 0) -> str:
    text = f"{issuer} {card_name}".upper()
    for key, hex_color in ISSUER_COLORS.items():
        if key.upper() in text:
            return hex_color
    return FALLBACK_PALETTE[index % len(FALLBACK_PALETTE)]


CATEGORY_KEYWORDS: List[Tuple[str, List[str]]] = [
    ("카페", ["스타벅스", "투썸", "이디야", "메가커피", "빽다방", "폴바셋", "할리스", "블루보틀", "컴포즈", "커피", "카페"]),
    ("배달", ["배달의민족", "배민", "요기요", "쿠팡이츠", "땡겨요"]),
    ("편의점", ["GS25", "CU", "세븐일레븐", "이마트24", "미니스톱", "편의점"]),
    ("세금", ["국세청", "지방세", "위택스", "홈택스", "세금"]),
    ("통신", ["SKT", "SK텔레콤", "KT", "LGU+", "LG유플러스", "통신요금", "이동통신", "휴대폰요금"]),
    ("공과금", ["한국전력", "한전", "도시가스", "수도", "관리비", "전기요금", "전기료"]),
    ("교통", ["지하철", "버스", "택시", "티머니", "코레일", "KTX", "SRT", "카카오T"]),
    ("마트", ["이마트", "홈플러스", "롯데마트", "코스트코", "트레이더스", "하나로마트"]),
    ("쇼핑", ["쿠팡", "네이버쇼핑", "11번가", "G마켓", "옥션", "SSG", "무신사", "올리브영", "백화점"]),
    ("주유", ["GS칼텍스", "SK에너지", "S-OIL", "현대오일뱅크", "주유소"]),
    ("구독", ["넷플릭스", "유튜브", "멜론", "디즈니", "웨이브", "티빙", "스포티파이", "쿠팡와우"]),
    ("영화", ["CGV", "롯데시네마", "메가박스", "영화관", "영화"]),
]


def categorize_keyword(merchant: str) -> str:
    normalized = re.sub(r"\s+", "", merchant).upper()
    for cat, keys in CATEGORY_KEYWORDS:
        if any(k.upper() in normalized for k in keys):
            return cat
    return "기타"


def evaluate_card(
    card: dict,
    merchant: str,
    category: str,
    amount: int,
    sub_used_map: Dict[Tuple[str, str], int],
) -> dict:
    """Evaluate a single card using its DB-stored rules (extracted from its real PDF)."""
    rules_obj = card.get("rules") or {}
    cat_rules: Dict[str, dict] = rules_obj.get("rules") or {}
    perf_excluded: List[str] = rules_obj.get("perf_excluded") or ["세금"]

    rule = cat_rules.get(category)
    # Also check if any rule has only_merchants matching this merchant explicitly
    if rule is None:
        m_norm = re.sub(r"\s+", "", merchant).upper()
        for r_cat, r_val in cat_rules.items():
            only_list = r_val.get("only") or []
            if only_list and any(re.sub(r"\s+", "", k).upper() in m_norm for k in only_list):
                rule = r_val
                break

    max_disc = int(card.get("max_discount", 0))
    used_disc = int(card.get("used_discount", 0))
    remaining = max(0, max_disc - used_disc) if max_disc > 0 else 10**9
    discount = 0
    counted = category not in perf_excluded
    cap = remaining
    note = ""

    if rule and rule.get("rate", 0) > 0:
        only_list = rule.get("only") or []
        min_amt = int(rule.get("min") or 0)
        sub_cap = rule.get("cap")
        rate = float(rule["rate"])

        if only_list and not any(k.upper() in merchant.upper() for k in only_list):
            note = f"{'·'.join(only_list)} 한정 혜택 — 대상 가맹점 아님"
        elif min_amt > 0 and amount < min_amt:
            note = f"건당 {won(min_amt)} 이상 결제 시 적용 (조건 미달)"
        else:
            if sub_cap is not None:
                used_sub = sub_used_map.get((card["id"], category), 0)
                cap = min(cap, int(sub_cap) - used_sub)
            raw = floor10((amount * rate) / 100.0)
            if cap <= 0:
                note = (
                    f"이번 달 {category} 할인 한도 소진"
                    if sub_cap is not None
                    else "이번 달 통합 할인 한도 소진"
                )
            else:
                discount = min(raw, cap)
                cap_str = won(cap) if cap < 10**8 else "한도 충분"
                if raw > cap:
                    note = f"한도 부족으로 {won(discount)}만 할인 (잔여 한도 {cap_str})"
                else:
                    rate_lbl = int(rate) if rate == int(rate) else rate
                    note = f"{rate_lbl}% 할인 가능 (잔여 한도 {cap_str})"
                if rule.get("counted") is False:
                    counted = False
    else:
        if category == "세금":
            note = f"국세·지방세 할인 제외{' · 실적은 인정' if counted else ' · 실적도 제외'}"
        else:
            note = f"해당 가맹점 할인 혜택 없음{' · 실적 인정' if counted else ''}"

    eff_rate = (discount / amount) * 100.0 if amount > 0 else 0.0
    return {
        "card": card,
        "rule": rule,
        "discount": int(discount),
        "counted": bool(counted),
        "cap": int(cap if cap < 10**8 else remaining),
        "note": note,
        "rate": round(eff_rate, 1),
    }


def rank_cards(
    cards: List[dict],
    merchant: str,
    category: str,
    amount: int,
    sub_used_map: Dict[Tuple[str, str], int],
) -> dict:
    evals = [evaluate_card(c, merchant, category, amount, sub_used_map) for c in cards]
    sorted_evals = sorted(
        evals,
        key=lambda e: (
            e["discount"],
            1 if e["counted"] else 0,
            e["card"]["target_spending"] - e["card"]["current_spending"],
        ),
        reverse=True,
    )
    best = sorted_evals[0]
    c = best["card"]
    gap_before = max(0, c["target_spending"] - c["current_spending"])
    remaining_after = max(0, gap_before - (amount if best["counted"] else 0))

    if best["discount"] > 0:
        rate_val = best["rule"]["rate"]
        rate_lbl = int(rate_val) if rate_val == int(rate_val) else rate_val
        raw_full = floor10((amount * rate_val) / 100.0)
        if best["discount"] < raw_full:
            reason = (
                f"{eun_neun(merchant)} {rate_lbl}% 할인 대상이지만 "
                f"잔여 한도가 {won(best['cap'])}뿐이라 일부만 할인됩니다. 그래도 보유 카드 중 가장 큰 혜택입니다."
            )
        else:
            reason = (
                f"{eun_neun(merchant)} 약관상 '{category}' 업종으로 {rate_lbl}% 할인 대상이며, "
                f"이번 달 잔여 할인 한도({won(best['cap'])}) 안에서 전액 할인됩니다."
            )
    elif best["counted"]:
        reason = (
            f"보유 카드 모두 '{category}' 할인 대상이 아닙니다. "
            f"대신 {eun_neun(c['name'])} 실적으로 인정되어 이번 달 실적 달성({won(gap_before)} 남음)에 도움이 됩니다."
        )
    else:
        reason = "보유 카드 모두 할인·실적 인정 대상이 아닙니다. 어떤 카드로 결제해도 혜택 차이가 없습니다."

    warnings: List[str] = []
    if category == "세금":
        warnings.append("국세·지방세 납부는 일반적으로 할인 제외 대상입니다.")
    if best["discount"] > 0 and not best["counted"]:
        warnings.append("할인 적용 건은 전월 실적 산정에서 제외됩니다.")
    if best["rule"] and best["rule"].get("min"):
        warnings.append(f"건당 {won(best['rule']['min'])} 이상 결제 시 적용됩니다.")
    if best["rule"] and best["rule"].get("only"):
        warnings.append(f"{'·'.join(best['rule']['only'])} 매장에서만 적용됩니다.")
    if best["discount"] > 0 and c["max_discount"] > 0:
        left = c["max_discount"] - c["used_discount"] - best["discount"]
        if left < 3000:
            warnings.append(
                f"결제 후 이번 달 잔여 할인 한도가 {euro_ro(won(max(0, left)))} 줄어듭니다."
            )

    return {
        "sorted_evals": sorted_evals,
        "best": best,
        "gap_before": gap_before,
        "remaining_after": remaining_after,
        "default_reason": reason,
        "warnings": warnings,
    }


def parse_alert_regex(raw_alert_text: str, cards: List[dict]) -> dict:
    """Dynamically match any registered card by issuer or card name."""
    if not cards:
        raise ValueError("등록된 카드가 없습니다. 먼저 탭 4에서 카드 약관 PDF를 업로드해 주세요.")

    text = re.sub(r"\s+", " ", str(raw_alert_text)).strip()

    card = None
    for c in cards:
        issuer = (c.get("issuer") or "").strip()
        name = (c.get("name") or "").strip()
        # Match full card name, first token of card name, or issuer
        tokens = [t for t in [name, issuer, name.split(" ")[0].replace("카드", "")] if len(t) >= 2]
        if any(tok.upper() in text.upper() for tok in tokens):
            card = c
            break

    if not card:
        issuers_str = " / ".join(dict.fromkeys(c["issuer"] for c in cards))
        raise ValueError(f"알림에서 보유 카드사를 찾지 못했어요. ({issuers_str})")

    amt_m = re.search(r"([\d,]{3,})\s*원", text)
    if not amt_m:
        raise ValueError("승인 금액을 찾지 못했어요.")
    amount = int(amt_m.group(1).replace(",", ""))

    date_m = re.search(r"(\d{1,2})/(\d{1,2})", text)
    time_m = re.search(r"(\d{1,2}):(\d{2})", text)
    now = datetime.now()
    mm = int(date_m.group(1)) if date_m else DEMO_MONTH
    dd = int(date_m.group(2)) if date_m else DEMO_DAY
    hh = int(time_m.group(1)) if time_m else now.hour
    mi = int(time_m.group(2)) if time_m else now.minute

    merchant = text
    merchant = re.sub(r"\[[^\]]*\]", " ", merchant)
    merchant = re.sub(r"\d{1,2}/\d{1,2}", " ", merchant)
    merchant = re.sub(r"\d{1,2}:\d{2}", " ", merchant)
    merchant = re.sub(r"[\d,]+\s*원", " ", merchant)
    merchant = re.sub(r"(신한|현대|삼성|KB국민|국민|롯데|우리|하나|NH농협|농협|BC|카카오뱅크|카카오|토스)(카드)?", " ", merchant, flags=re.IGNORECASE)
    merchant = re.sub(r"(일시불|\d+\s*개월|할부|승인|체크|신용|누적\S*)", " ", merchant)
    merchant = re.sub(r"\s+", " ", merchant).strip()
    if not merchant:
        raise ValueError("가맹점명을 찾지 못했어요.")

    date_str = f"{REPORT_YEAR:04d}-{mm:02d}-{dd:02d}"
    timestamp_str = f"{date_str} {hh:02d}:{mi:02d}"
    return {
        "card": card,
        "amount": amount,
        "merchant": merchant,
        "timestamp": timestamp_str,
        "date": date_str,
    }


def build_notify_note(eval_res: dict, amount: int, best_alt: dict, card_id: str) -> Tuple[str, Optional[int]]:
    discount = eval_res["discount"]
    counted = eval_res["counted"]
    if discount > 0 and not counted:
        note = f"약관 기준 할인 적용 건으로 실적 산정 제외, 할인 한도 {won(discount)} 차감"
    elif discount > 0:
        note = f"실적 {won(amount)} 인정 · 할인 한도 {won(discount)} 차감"
    elif counted:
        base_reason = eval_res["note"].split(" · ")[0]
        note = f"할인 대상 아님 ({base_reason}) · 실적 {won(amount)} 인정"
    else:
        note = "할인 및 실적 산정 제외 대상"

    missed_diff: Optional[int] = None
    if best_alt["card"]["id"] != card_id and best_alt["discount"] > discount:
        missed_diff = best_alt["discount"] - discount
        note += f" · {euro_ro(best_alt['card']['name'])} 결제했다면 {won(missed_diff)} 추가 할인 가능"
    return note, missed_diff


def diagnose_cards(cards: List[dict]) -> List[dict]:
    diagnostics: List[dict] = []
    for c in cards:
        total_spent = c["total_spent"]
        picking = (c["used_discount"] / total_spent) * 100.0 if total_spent > 0 else 0.0
        target = max(1, c["target_spending"])
        gap = max(0, c["target_spending"] - c["current_spending"])
        achieved = c["current_spending"] / target

        if total_spent == 0:
            status = "실적 주의"
            comment = f"이번 달 아직 결제 내역이 없습니다. 전월 실적 기준({won(c['target_spending'])})을 확인해 보세요."
        elif picking < 1.5:
            status = "해지·교체 검토"
            main_b = c["main_benefits"][0] if c["main_benefits"] else "주력 혜택"
            comment = f"혜택률 {picking:.1f}%로 낮습니다. 주력 혜택({main_b}) 활용도를 점검해 보세요."
        elif achieved >= 0.8 and c["used_discount"] * 12 >= c["annual_fee"]:
            status = "본전 달성"
            if gap > 0:
                comment = f"실적 {round(c['target_spending'] / 10000)}만원까지 {won(gap)}만 더 쓰면 다음 달 혜택이 유지됩니다."
            else:
                comment = "이번 달 실적을 달성했습니다. 남은 결제는 다른 카드로 분산하세요."
        else:
            status = "실적 주의"
            comment = f"전월 실적 {round(c['target_spending'] / 10000)}만원까지 {won(gap)} 부족합니다."

        diagnostics.append(
            {
                "card_name": c["name"],
                "spent": int(total_spent),
                "benefit": int(c["used_discount"]),
                "annual_fee": int(c["annual_fee"]),
                "picking_rate": round(picking, 1),
                "status": status,
                "comment": comment,
            }
        )
    return diagnostics
