"""LangChain @tool + Chroma RAG + SQLite + Pydantic Structured Output 에이전트 모듈 (실제 PDF 기반)."""

import re
from datetime import datetime
from typing import List, Optional

from langchain_core.tools import tool
from langchain_openai import ChatOpenAI

from backend import db, rag, rules
from backend.config import (
    DEMO_DAY,
    DEMO_MONTH,
    OPENAI_API_KEY,
    OPENAI_CHAT_MODEL,
    REPORT_MONTH,
    REPORT_YEAR,
)
from backend.schemas import (
    AgentTraceItem,
    AlternativeCard,
    BmRecommendedCard,
    CardDiagnostic,
    DashboardResponse,
    LLMCategory,
    LLMExtractedCardProfile,
    LLMParsedAlert,
    LLMRecommendationReason,
    LLMStrategySummary,
    MissedCase,
    MonthlyReportResponse,
    NotifyResponse,
    ParsedAlert,
    RagSourceItem,
    RecommendResponse,
)

_llm: Optional[ChatOpenAI] = None


def _get_llm(timeout: float = 12.0) -> Optional[ChatOpenAI]:
    global _llm
    if not OPENAI_API_KEY:
        return None
    if _llm is None:
        _llm = ChatOpenAI(
            model=OPENAI_CHAT_MODEL,
            temperature=0.1,
            timeout=timeout,
            max_retries=1,
        )
    return _llm


# =====================================================================
# LangChain @tool 정의
# =====================================================================


@tool
def search_card_terms(
    query: str,
    ordered_pdf_ids: Optional[List[str]] = None,
    merchant: str = "",
    category: str = "",
) -> List[dict]:
    """Chroma 벡터 DB에서 보유 카드와 연동된 실제 약관 PDF 조항을 하이브리드 검색합니다."""
    return rag.search_terms(
        query=query,
        ordered_pdf_ids=ordered_pdf_ids,
        merchant=merchant,
        category=category,
        k=3,
    )


@tool
def get_card_status(month: str = REPORT_MONTH) -> dict:
    """SQLite DB에서 이번 달 보유 카드별 누적 실적, 잔여 할인 한도, 업종별 소진 한도를 조회합니다."""
    cards = db.get_cards_with_aggregates(month)
    sub_used = db.get_sub_category_used_map(month)
    return {
        "cards": cards,
        "sub_used": {f"{cid}::{cat}": val for (cid, cat), val in sub_used.items()},
    }


@tool
def record_transaction(
    timestamp: str,
    card_id: str,
    merchant: str,
    category: str,
    amount: int,
    discount: int,
    is_performance_counted: bool,
    missed_date: str = "",
    missed_used_card: str = "",
    missed_better_card: str = "",
    missed_amount: int = 0,
) -> dict:
    """파싱된 카드 결제 내역을 SQLite DB에 저장하고, 놓친 혜택이 있으면 함께 기록합니다."""
    missed = None
    if missed_amount > 0 and missed_better_card:
        missed = {
            "date": missed_date,
            "merchant": merchant,
            "amount": amount,
            "used_card": missed_used_card,
            "better_card": missed_better_card,
            "missed_amount": missed_amount,
        }
    tx_id = db.insert_transaction_and_missed(
        timestamp=timestamp,
        card_id=card_id,
        merchant=merchant,
        category=category,
        amount=amount,
        discount=discount,
        is_performance_counted=is_performance_counted,
        missed=missed,
    )
    return {"tx_id": tx_id}


# =====================================================================
# 유틸: 가맹점 LLM 자동 업종 분류
# =====================================================================


def categorize_merchant(merchant: str) -> str:
    cat = rules.categorize_keyword(merchant)
    if cat != "기타":
        return cat
    llm = _get_llm()
    if llm is None:
        return "기타"
    try:
        structured = llm.with_structured_output(LLMCategory)
        res: LLMCategory = structured.invoke(
            f"한국 가맹점 '{merchant}'의 업종을 선택하세요. 확실하지 않으면 '기타'를 선택하세요."
        )
        return res.category if res and res.category else "기타"
    except Exception:
        return "기타"


# =====================================================================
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
        "   - rate는 반드시 백분율(%) 단위입니다 (예: 10% 할인이면 10.0, 1.5% 적립이면 1.5). '리터당 60원'처럼 정액 할인은 약 3.5% 등으로 환산하거나 0으로 두지 말고 합리적 %로 변환하세요.\n"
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


def recommend_payment_agent(merchant: str, amount: int) -> RecommendResponse:
    merchant = merchant.strip()

    # Step 1 (Tool): SQLite에서 현재 보유 카드 및 실적·잔여 한도 조회
    status_res = get_card_status.invoke({"month": REPORT_MONTH})
    cards = status_res["cards"]
    if not cards:
        raise ValueError("등록된 카드가 없어요. [내 카드] 탭에서 먼저 카드를 등록해 주세요.")

    category = categorize_merchant(merchant)
    sub_used_map = {
        tuple(k.split("::", 1)): int(v) for k, v in status_res["sub_used"].items()
    }

    ranked = rules.rank_cards(cards, merchant, category, amount, sub_used_map)
    sorted_evals = ranked["sorted_evals"]
    best = ranked["best"]
    best_card = best["card"]
    ordered_pdf_ids = [e["card"]["pdf_id"] for e in sorted_evals if e["card"].get("pdf_id")]

    # Step 2 (Tool): Chroma RAG 실제 PDF 약관 하이브리드 검색 (보유 카드에 연결된 PDF만 검색)
    rag_query = (
        f"{merchant} {category} 전월실적 제외"
        if category == "세금"
        else f"{merchant} {category} 업종별 할인 적립 혜택"
    )
    rag_hits = (
        search_card_terms.invoke(
            {
                "query": rag_query,
                "ordered_pdf_ids": ordered_pdf_ids,
                "merchant": merchant,
                "category": category,
            }
        )
        if ordered_pdf_ids
        else []
    )

    # Step 3 (Structured Output): LLM으로 추천 이유 생성
    reason = ranked["default_reason"]
    llm = _get_llm()
    if llm is not None:
        try:
            structured_llm = llm.with_structured_output(LLMRecommendationReason)
            rag_context = "\n".join(
                f"- [{s['card_name']} p.{s['page']}] {s['snippet']}" for s in rag_hits[:4]
            )
            prompt = (
                "당신은 신용카드 혜택 최적화 AI 에이전트입니다. "
                "아래 확정된 계산 결과와 실제 약관 PDF 검색 근거를 바탕으로 사용자에게 추천 이유(reason)를 "
                "한국어 1~2문장으로 간결하고 명확하게 작성하세요. 숫자를 절대 바꾸지 마세요.\n\n"
                f"- 가맹점: {merchant} (업종: {category}), 결제 금액: {rules.won(amount)}\n"
                f"- 1순위 카드: {best_card['name']}\n"
                f"- 예상 할인액: {rules.won(best['discount'])} ({best['rate']}%)\n"
                f"- 잔여 적용 가능 한도: {rules.won(best['cap'])}\n"
                f"- 실적 인정 여부: {'인정' if best['counted'] else '제외'}\n"
                f"- 결제 전 실적 목표까지 남은 금액: {rules.won(ranked['gap_before'])}\n"
                f"- 기본 요약 참고: {ranked['default_reason']}\n"
                f"- 검색된 약관 PDF 근거:\n{rag_context}"
            )
            out: LLMRecommendationReason = structured_llm.invoke(prompt)
            if out and out.reason and len(out.reason.strip()) >= 10:
                reason = out.reason.strip()
        except Exception:
            reason = ranked["default_reason"]

    alternatives = [
        AlternativeCard(
            card_name=e["card"]["name"],
            expected_discount=e["discount"],
            note=e["note"],
        )
        for e in sorted_evals[1:]
    ]

    agent_trace = [
        AgentTraceItem(
            step="Chroma RAG",
            detail=f"보유 카드 {len(cards)}종 실제 약관 PDF에서 '{merchant}/{category}' 관련 조항 {len(rag_hits)}건 검색",
        ),
        AgentTraceItem(
            step="SQLite Tool",
            detail=f"카드별 이번 달 누적 실적 및 잔여 할인 한도 조회 ({len(cards)}건)",
        ),
        AgentTraceItem(
            step="Pydantic Output",
            detail=f"최적 결제 추천 리포트 생성 완료 — 1순위 {best_card['name']}",
        ),
    ]

    return RecommendResponse(
        best_card_id=best_card["id"],
        best_card_name=best_card["name"],
        best_card_color=best_card["color"],
        best_card_image_url=best_card.get("image_url") or None,
        expected_discount=best["discount"],
        discount_rate=best["rate"],
        reason=reason,
        warnings=ranked["warnings"],
        remaining_target_after_payment=ranked["remaining_after"],
        is_performance_counted=best["counted"],
        alternatives=alternatives,
        agent_trace=agent_trace,
        rag_sources=[RagSourceItem(**s) for s in rag_hits],
    )


# =====================================================================
# 2. 승인 문자 파싱 및 DB 반영 에이전트 (POST /api/notify)
# =====================================================================


def _parse_alert_with_llm_fallback(raw_alert_text: str, cards: List[dict]) -> dict:
    try:
        return rules.parse_alert_regex(raw_alert_text, cards)
    except ValueError as regex_err:
        if not cards:
            raise regex_err
        llm = _get_llm()
        if llm is None:
            raise regex_err

        try:
            structured_llm = llm.with_structured_output(LLMParsedAlert)
            card_list_str = ", ".join(f"{c['name']}({c['issuer']})" for c in cards)
            prompt = (
                f"보유 카드 목록: [{card_list_str}]\n"
                "다음 카드 승인 알림 텍스트에서 해당하는 카드사명(issuer), 가맹점명, 승인 금액(정수, 원), 날짜/시간을 추출하세요.\n"
                f"텍스트: {raw_alert_text}"
            )
            parsed: LLMParsedAlert = structured_llm.invoke(prompt)
            card = next(
                (
                    c
                    for c in cards
                    if parsed.issuer
                    and (
                        parsed.issuer.upper() in c["issuer"].upper()
                        or c["issuer"].upper() in parsed.issuer.upper()
                        or parsed.issuer.upper() in c["name"].upper()
                    )
                ),
                None,
            )
            if not card:
                issuers_str = " / ".join(dict.fromkeys(c["issuer"] for c in cards))
                raise ValueError(f"알림에서 보유 카드사를 찾지 못했어요. ({issuers_str})")
            if not parsed.amount or parsed.amount <= 0:
                raise ValueError("승인 금액을 찾지 못했어요.")
            merchant = (parsed.merchant or "").strip()
            if not merchant:
                raise ValueError("가맹점명을 찾지 못했어요.")

            now = datetime.now()
            mm = parsed.month or DEMO_MONTH
            dd = parsed.day or DEMO_DAY
            hh = parsed.hour if parsed.hour is not None else now.hour
            mi = parsed.minute if parsed.minute is not None else now.minute
            date_str = f"{REPORT_YEAR:04d}-{mm:02d}-{dd:02d}"
            ts_str = f"{date_str} {hh:02d}:{mi:02d}"
            return {
                "card": card,
                "amount": int(parsed.amount),
                "merchant": merchant,
                "timestamp": ts_str,
                "date": date_str,
            }
        except ValueError:
            raise
        except Exception:
            raise regex_err


def notify_payment_agent(raw_alert_text: str) -> NotifyResponse:
    status_res = get_card_status.invoke({"month": REPORT_MONTH})
    cards = status_res["cards"]
    sub_used_map = {
        tuple(k.split("::", 1)): int(v) for k, v in status_res["sub_used"].items()
    }

    parsed_info = _parse_alert_with_llm_fallback(raw_alert_text, cards)
    card = parsed_info["card"]
    merchant = parsed_info["merchant"]
    amount = parsed_info["amount"]
    category = categorize_merchant(merchant)

    eval_res = rules.evaluate_card(card, merchant, category, amount, sub_used_map)

    all_evals = [rules.evaluate_card(c, merchant, category, amount, sub_used_map) for c in cards]
    best_alt = sorted(all_evals, key=lambda e: e["discount"], reverse=True)[0]
    note, missed_diff = rules.build_notify_note(eval_res, amount, best_alt, card["id"])

    record_transaction.invoke(
        {
            "timestamp": parsed_info["timestamp"],
            "card_id": card["id"],
            "merchant": merchant,
            "category": category,
            "amount": amount,
            "discount": eval_res["discount"],
            "is_performance_counted": eval_res["counted"],
            "missed_date": parsed_info["date"] if missed_diff else "",
            "missed_used_card": card["name"] if missed_diff else "",
            "missed_better_card": best_alt["card"]["name"] if missed_diff else "",
            "missed_amount": missed_diff or 0,
        }
    )

    updated = db.get_dashboard_status(REPORT_MONTH)
    return NotifyResponse(
        parsed=ParsedAlert(
            card_id=card["id"],
            card_name=card["name"],
            merchant=merchant,
            category=category,
            amount=amount,
            applied_discount=eval_res["discount"],
            is_performance_counted=eval_res["counted"],
            note=note,
        ),
        updated_dashboard=DashboardResponse(**updated),
    )


# =====================================================================
# 3. 월간 소비·혜택 분석 리포트 에이전트 (GET /api/report/monthly)
# =====================================================================


def monthly_report_agent() -> MonthlyReportResponse:
    cards = db.get_cards_with_aggregates(REPORT_MONTH)
    if not cards:
        raise ValueError("등록된 카드가 없어요. [내 카드] 탭에서 먼저 카드를 등록해 주세요.")

    total_spent = sum(c["total_spent"] for c in cards)
    total_benefit = sum(c["used_discount"] for c in cards)
    missed_total, top_missed = db.get_missed_benefits_summary(REPORT_MONTH)
    diagnostics = rules.diagnose_cards(cards)

    if total_spent == 0:
        default_strategy = "아직 이번 달 결제 내역이 없습니다. 모바일 화면에서 결제 추천을 받거나 승인 알림을 입력해 데이터를 쌓아보세요."
    else:
        default_strategy = (
            f"이번 달 총 {rules.won(total_spent)} 결제하여 {rules.won(total_benefit)}의 혜택을 받았습니다. "
            f"놓친 혜택({rules.won(missed_total)})을 줄이기 위해 업종별 혜택이 큰 카드를 우선 사용해 보세요."
        )

    strategy_summary = default_strategy
    llm = _get_llm()
    if llm is not None and total_spent > 0:
        try:
            structured_llm = llm.with_structured_output(LLMStrategySummary)
            diag_text = "\n".join(
                f"- {d['card_name']}: 지출 {rules.won(d['spent'])}, 혜택 {rules.won(d['benefit'])}, "
                f"혜택률 {d['picking_rate']}%, 상태={d['status']} ({d['comment']})"
                for d in diagnostics
            )
            prompt = (
                "당신은 개인 신용카드 소비·혜택 분석가입니다. 아래 이번 달 집계 데이터를 바탕으로 "
                "사용자가 다음 달 혜택을 극대화할 수 있는 전략을 한국어 2~3문장으로 간결하게 작성하세요.\n\n"
                f"- 이번 달 총 지출: {rules.won(total_spent)}, 받은 혜택: {rules.won(total_benefit)}, "
                f"놓친 혜택 합계: {rules.won(missed_total)}\n"
                f"- 카드별 진단:\n{diag_text}"
            )
            res: LLMStrategySummary = structured_llm.invoke(prompt)
            if res and res.ai_strategy_summary and len(res.ai_strategy_summary.strip()) >= 15:
                strategy_summary = res.ai_strategy_summary.strip()
        except Exception:
            strategy_summary = default_strategy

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
