"""Local PDF-backed wallet tools and structured reports."""
import re
from datetime import datetime
from typing import List, Optional

from langchain_core.tools import tool
from langchain_openai import ChatOpenAI

from backend import benefits, db, rag, rules
from backend.config import OPENAI_API_KEY, OPENAI_CHAT_MODEL, REPORT_MONTH
from backend.schemas import (
    AgentTraceItem, AlternativeCard, BmRecommendedCard, CardDiagnostic, DashboardResponse,
    LLMExtractedCardProfile, StrategyChoice, MissedCase, MonthlyReportResponse,
    NotifyResponse, ParsedAlert, RagSourceItem, RecommendResponse,
)

_llm: Optional[ChatOpenAI] = None


def _get_llm(timeout: float = 12.0) -> Optional[ChatOpenAI]:
    global _llm
    if not OPENAI_API_KEY:
        return None
    if _llm is None:
        _llm = ChatOpenAI(model=OPENAI_CHAT_MODEL, temperature=0.1, timeout=timeout, max_retries=1)
    return _llm


@tool
def search_card_terms(clauses: List[dict], merchant: str, category: str) -> List[dict]:
    """적용한 규칙의 문서·쪽·조항과 일치하는 원문만 Chroma와 로컬 PDF에서 가져옵니다."""
    return rag.policy_sources(clauses, merchant, category)


@tool
def get_card_status(month: str = REPORT_MONTH) -> dict:
    """SQLite의 월간 승인 내역과 해당 약관으로 실적 및 한도를 계산합니다."""
    return {"cards": db.get_cards_with_aggregates(month)}


@tool
def record_transaction(raw_alert_text: str) -> dict:
    """승인 검증, 중복 확인, 저장 및 월간 한도 재계산을 한 트랜잭션으로 처리합니다."""
    tx, missed, updated = db.record_alert(raw_alert_text)
    return {"tx": tx, "missed": missed, "updated": updated}


# 0. 실제 PDF 약관 → 카드 프로필 + 할인 규칙 자동 추출
# =====================================================================


def extract_card_profile_from_pdf(filename: str, full_text: str, existing_count: int = 0) -> dict:
    """
    Use gpt-4o-mini Structured Output to extract card metadata and benefit rules from real PDF text.
    """
    clean_name = re.sub(r"\.pdf$", "", filename, flags=re.IGNORECASE)
    clean_name = re.sub(r"[_-]+", " ", clean_name).strip() or "신규 카드"

    if not full_text or len(full_text.strip()) < 30:
        raise ValueError(
            "PDF에서 텍스트를 읽을 수 없습니다. 텍스트가 포함된 실제 카드 상품설명서 PDF를 업로드해 주세요."
        )

    llm = _get_llm(timeout=20.0)
    if llm is None:
        raise ValueError("OPENAI_API_KEY가 설정되어 있지 않아 PDF 약관을 분석할 수 없습니다.")

    # Use up to 12,000 chars of PDF text (most Korean card manuals put key benefits & exclusions in first 6~10 pages)
    excerpt = full_text[:12000]
    structured_llm = llm.with_structured_output(LLMExtractedCardProfile)
    prompt = (
        "당신은 한국 신용카드 상품설명서(약관) 분석 전문가입니다.\n"
        "아래 카드 상품설명서 본문을 꼼꼼히 읽고 카드 정보와 업종별 할인/적립 규칙을 구조화해서 추출하세요.\n\n"
        "주의사항:\n"
        "1. target_spending: 혜택을 받기 위한 최소 전월 실적 기준(예: 30만원이면 300000). 실적 조건이 없으면 0.\n"
        "2. max_discount: 월 통합 할인 한도(원 단위). 구간별 한도가 있으면 최소 실적 구간 기준 통합 한도(또는 주요 업종 한도 합계).\n"
        "3. category_rules: 약관에 나오는 주요 혜택 업종을 '카페', '배달', '편의점', '세금', '공과금', '교통', '쇼핑', '마트', '주유', '구독', '기타' 중에서 매핑하세요.\n"
        "   - rate는 반드시 백분율(%) 단위입니다 (예: 10% 할인이면 10.0, 1.5% 적립이면 1.5). 정액·리터당·구간별 혜택을 임의의 비율로 환산하지 마세요. 단일 비율이 없으면 0을 사용하세요.\n"
        "   - min_amount는 '1회 결제 건당 최소 결제 금액'(예: 건당 1만원 이상이면 10000, 조건 없으면 0)입니다. 절대 전월 실적(30만원/40만원/50만원)을 min_amount에 넣지 마세요!\n"
        "   - monthly_cap은 해당 업종별 월 최대 할인 한도(원)이며, 별도 제한이 없으면 null로 두세요 (0을 넣지 마세요).\n"
        "   - 특정 가맹점 한정(예: 스타벅스만)이면 only_merchants에 명시.\n"
        "   - 할인 적용 건이 전월 실적에서 제외된다고 적혀 있으면 is_performance_counted=false로 설정.\n"
        "4. main_benefits: 대시보드 칩으로 보여줄 핵심 혜택 3~5개 (각 10자 내외, 예: '스타벅스 50%', '전월실적 30만').\n\n"
        f"파일명: {filename}\n"
        f"상품설명서 본문:\n{excerpt}"
    )

    profile: LLMExtractedCardProfile = structured_llm.invoke(prompt)

    rules_dict = {}
    for cr in profile.category_rules:
        if cr.rate <= 0:
            continue
        # Defensive guards against LLM confusing 전월실적 with 건당 최소금액 or 0 cap
        safe_min = 0 if cr.min_amount >= 100000 else int(cr.min_amount)
        safe_cap = None if (cr.monthly_cap is not None and cr.monthly_cap <= 0) else cr.monthly_cap
        rules_dict[cr.category] = {
            "rate": min(float(cr.rate), 50.0),
            "min": safe_min,
            "only": cr.only_merchants,
            "cap": safe_cap,
            "counted": cr.is_performance_counted,
        }

    card_name = (profile.card_name or "").strip() or clean_name
    issuer = (profile.issuer or "").strip() or card_name.split(" ")[0].replace("카드", "")
    color = rules.pick_card_color(issuer, card_name, existing_count)
    tags = [t.strip() for t in (profile.main_benefits or []) if t.strip()][:5]
    if not tags:
        tags = ["약관 학습 완료"]

    return {
        "card_name": card_name,
        "issuer": issuer,
        "card_type": (profile.card_type or "보유 카드").strip(),
        "color": color,
        "annual_fee": int(profile.annual_fee),
        "target_spending": int(profile.target_spending),
        "max_discount": int(profile.max_discount),
        "main_benefits": tags,
        "rules_obj": {
            "perf_excluded": list(profile.perf_excluded_categories or ["세금"]),
            "rules": rules_dict,
        },
    }


# =====================================================================
# 1. 결제 추천 에이전트 (POST /api/recommend)
# =====================================================================


def reward_label(tx):
    if tx["reward_unit"] == "M포인트":
        return f"{tx['reward']:,} M포인트 (H-Coin 기준 약 {rules.won(tx['discount'])})"
    return f"{tx['reward']:,}{tx['reward_unit']}"


def payment_input(merchant):
    # An optional date in the existing field lets the demo exercise weekend rates.
    merchant = merchant.strip()
    now = datetime.now()
    day = benefits.DEMO_DATE
    prefix = re.match(r"^(\d+)/(\d+)\s+", merchant)
    if prefix:
        stamp = rules.alert_timestamp(int(prefix[1]), int(prefix[2]), now.hour, now.minute)
        day = datetime.fromisoformat(stamp).date()
        merchant = merchant[prefix.end():].strip()
    if not merchant or re.search(r"[\d,]+\s*원|승인|취소|환불", merchant):
        raise ValueError("가맹점과 결제 방식만 입력하고 금액은 아래 칸에 입력해 주세요.")
    return merchant, f"{day} {now:%H:%M:%S}"


def recommend_payment_agent(merchant: str, amount: int) -> RecommendResponse:
    merchant, stamp = payment_input(merchant)
    cards = get_card_status.invoke({"month": REPORT_MONTH})["cards"]
    if not cards:
        raise ValueError("등록된 카드가 없어요. [내 카드] 탭에서 먼저 카드를 등록해 주세요.")
    category = rules.categorize_keyword(merchant)
    options = benefits.rank(cards, merchant, category, amount, stamp)
    best = options[0]
    card = best["card"]
    # The retrieval tool receives the actual pricing decision, including tier
    # and cap state. Never infer the applied rate from nearby numbers in a PDF.
    clauses = []
    # Show specific exclusions before generic minimum-spend conditions.
    generic = {"50만원미만시적립제외", "전월실적40만원", "지난달", "평일이용실적", "페이북결제"}
    comparisons = sorted(options[1:], key=lambda e: (not e["reward"], e["anchor"] in generic))
    for e in [best, *comparisons]:
        product = e["card"]
        if not product["kind"] or not e["anchor"]:
            continue
        if e is not best and not e["reward"]:
            if best["reward"] or e.get("unmatched") or e["anchor"] in ("페이북결제", "평일이용실적"):
                continue
            if e["anchor"] == "쿠팡이츠" and "쿠팡" not in merchant:
                continue
        fields = ("anchor", "page", "reward", "amount", "bucket", "tier", "bp", "bonus",
                  "base_anchor", "cap_left", "unmatched")
        clauses.append({k: e[k] for k in fields if k in e} | dict(
            pdf_id=product["pdf_id"], filename=product["filename"],
            card_name=product["name"], kind=product["kind"], winner=e is best))
    hits = search_card_terms.invoke(dict(clauses=clauses, merchant=merchant, category=category))
    # Distinguish a quoted rule from the decision based on wallet history.
    decisions = {e["card"]["name"]: e for e in options}
    for hit in hits:
        option = decisions.pop(hit["card_name"], None)
        if option and not option["reward"]:
            status = "실적 인정" if option["counted"] else "실적 제외"
            hit["application"] = f"{option['note']} · 혜택 0원"
            if "실적 제외" not in option["note"]:
                hit["application"] += f" · {status}"
        elif option and option is best:
            hit["application"] = f"{amount:,}원 결제 시 {reward_label(option)}"
            if "한도" in option["note"]:
                hit["application"] += f" · {option['note']}"
    warnings = []
    if best["reward"]:
        reason = f"{merchant} · {best['note']}. 예상 혜택은 {reward_label(best)}입니다."
    elif best["counted"]:
        reason = f"{merchant} · {best['note']} · 이번 혜택은 0원입니다."
        peers = [e for e in options if e["counted"] and e["discount"] == best["discount"]]
        if len(peers) == 1:
            why = "실적이 인정되는 유일한 카드입니다."
        elif sum(e["gap"] == best["gap"] for e in peers) > 1:
            why = "목표까지 남은 실적도 같아 먼저 등록한 카드를 선택했습니다."
        else:
            why = f"실적 인정 카드 중 결제 전 목표까지 남은 금액이 {best['gap']:,}원으로 가장 큽니다."
        reason += f" {card['name']} 실적에 반영됩니다. {why}"
    else:
        reason = f"{best['note']} · 보유 카드 모두 이번 결제의 혜택과 인정 실적이 없습니다."
    if best["bonus"]:
        warnings.append("이번 달 이용액 100만원 달성으로 별도 보너스 1만 M포인트가 예상됩니다.")
    if not hits or hits[0]["card_name"] != card["name"]:
        warnings.append("추천 카드의 약관 원문을 확인하지 못했습니다.")
    if not best["reward"]:
        for e in options[1:]:
            if e["anchor"] == "택시":
                warnings.append("LOCA 365 · 택시와 고속버스는 할인과 실적에서 제외됩니다.")
            elif e["anchor"] and (e["card"]["kind"] == "m" or any(
                    word in e["note"] for word in ("소진", "미달", "미만", "사용 완료"))):
                warnings.append(f"{e['card']['name']} · {e['note']}")
    assumed = [f"{'BC' if c['kind']=='bc' else 'LOCA'} {benefits.DEMO_PRIOR[c['kind']]//10000}만원"
               for c in cards if c["kind"] in benefits.DEMO_PRIOR and c.get("prior") is None]
    if assumed:
        warnings.append("시연 전월 실적 가정 · " + " / ".join(assumed))
    if any(e["card"]["kind"] == "m" and e["bonus"] for e in options[1:]):
        warnings.append("M BOOST 이용 시 월 100만원 보너스 1만M 예상 · 건별 순위와 별도")
    if any(not c["kind"] for c in cards):
        warnings.append("약관 원본을 확인할 수 없는 카드는 혜택 계산에서 제외됩니다.")
    return RecommendResponse(
        best_card_id=card["id"], best_card_name=card["name"], best_card_color=card["color"],
        best_card_image_url=card.get("image_url") or None,
        reward=best["reward"], reward_unit=best["reward_unit"], expected_discount=best["discount"],
        discount_rate=round(100 * best["reward"] / amount, 2), reason=reason,
        warnings=warnings, is_performance_counted=best["counted"],
        remaining_target_after_payment=best["remaining"], spending_before=card["current_spending"],
        period="이번 주 평일" if card["kind"] == "weekly" else "이번 달",
        merchant=merchant, payment_timestamp=stamp,
        alternatives=[AlternativeCard(card_name=e["card"]["name"], expected_discount=e["discount"],
                                      reward=e["reward"], reward_unit=e["reward_unit"], note=e["note"])
                      for e in options[1:]],
        agent_trace=[
            AgentTraceItem(step="Chroma RAG", detail=f"'{merchant}/{category}' 적용 조건과 일치하는 약관 {len(hits)}건 확인"),
            AgentTraceItem(step="SQLite Tool", detail=f"보유 카드 {len(cards)}종 실적·한도·이용 횟수 비교"),
            AgentTraceItem(step="Pydantic Output", detail=f"추천 결과 생성 완료 · {card['name']}"),
        ], rag_sources=[RagSourceItem(**h) for h in hits],
    )


def notify_payment_agent(raw_alert_text: str) -> NotifyResponse:
    stored = record_transaction.invoke({"raw_alert_text": raw_alert_text})
    tx, missed = stored["tx"], stored["missed"]
    note = tx["note"]
    if tx["reward"]:
        note += " · " + reward_label(tx)
    if tx["benefit_change"] != tx["discount"]:
        note += f" · 다른 거래의 실적·한도까지 다시 계산한 월간 혜택 변동 {tx['benefit_change']:+,}원"
    if missed:
        note += f" · {missed['better_card']} 이용 시 월간 혜택 약 {rules.won(missed['missed_amount'])} 증가 가능"
    return NotifyResponse(
        transaction_id=tx["id"],
        parsed=ParsedAlert(**{**tx, "applied_discount": tx["discount"], "note": note}),
        updated_dashboard=DashboardResponse(**stored["updated"]),
    )


def strategy_tip(cards, cases):
    """Let the model select a verified tip without generating new terms or figures."""
    tips = {
        "loca": "LOCA 365는 배달앱 공식 결제와 통신요금 자동납부 등 항목별 조건과 한도를 따로 확인하세요.",
        "bc": "페이북카드의 종합몰·패션몰·생활몰은 각각의 한도와 통합 한도를 함께 확인하세요.",
        "m": "M BOOST는 당월 이용액에 따라 기본 적립률이 바뀌고, 5% 적립 한도는 기본 적립과 별도로 관리됩니다.",
        "weekly": "Weekly는 같은 주 월요일부터 금요일까지의 실적으로 토·일요일 캐시백 비율을 정합니다.",
    }
    available = [c for c in cards if c["kind"] in tips]
    if not available:
        return ""
    # Offline default is the card with the largest feasible missed opportunity.
    choice = next((c for c in available if cases and c["name"] == cases[0]["better_card"]), available[0])
    llm = _get_llm()
    if llm is not None and len(available) > 1:
        prompt = "다음 약관 안내 중 시연 월간 리포트에서 가장 유용한 문구 번호를 고르세요.\n"
        prompt += "\n".join(f"{i}. {tips[c['kind']]} 사용액 {c['total_spent']}원, 추가 혜택 추정 "
                            f"{sum(v['missed_amount'] for v in cases if v['better_card']==c['name'])}원"
                            for i, c in enumerate(available))
        try:
            index = llm.with_structured_output(StrategyChoice).invoke(prompt).card_index
            if 0 <= index < len(available):
                choice = available[index]
        except Exception:
            pass
    return tips[choice["kind"]]


def monthly_report_agent() -> MonthlyReportResponse:
    cards = db.get_cards_with_aggregates(REPORT_MONTH)
    if not cards:
        raise ValueError("등록된 카드가 없어요. [내 카드] 탭에서 먼저 카드를 등록해 주세요.")

    total_spent = sum(c["total_spent"] for c in cards)
    total_benefit = sum(c["used_discount"] for c in cards)
    missed_total, top_missed = db.get_missed_benefits_summary(REPORT_MONTH, cards)
    diagnostics = rules.diagnose_cards(cards)

    if total_spent == 0:
        default_strategy = "아직 이번 달 결제 내역이 없습니다. 모바일 화면에서 결제 추천을 받거나 승인 알림을 입력해 데이터를 쌓아보세요."
    else:
        default_strategy = (
            f"이번 달 총 {rules.won(total_spent)} 결제하여 {rules.won(total_benefit)}의 혜택이 예상됩니다. "
            f"실적과 한도를 다시 계산한 결제 변경 시나리오에서 추가 혜택은 {rules.won(missed_total)}입니다."
        )

    strategy_summary = default_strategy
    if total_spent:
        strategy_summary += " " + strategy_tip(cards, top_missed)
        if any(c["kind"] == "m" for c in cards):
            strategy_summary += " M포인트는 H-Coin 교환 기준으로 환산합니다."

    return MonthlyReportResponse(
        month=REPORT_MONTH,
        total_spent=total_spent,
        total_benefit_received=total_benefit,
        missed_benefit_amount=missed_total,
        card_diagnostics=[CardDiagnostic(**d) for d in diagnostics],
        missed_cases=[MissedCase(**m) for m in top_missed],
        ai_strategy_summary=strategy_summary,
        bm_recommended_card=BmRecommendedCard(
            card_name="KB국민 청춘대로 톡톡카드",
            expected_extra_yearly_benefit=168000,
            reason="소비 패턴 기반 제휴 카드 추천 예시 (BM 확장 영역)",
        ),
    )
