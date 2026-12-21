from typing import List, Literal, Optional, Tuple
from pydantic import BaseModel, Field
from backend.config import MAX_AMOUNT


# --- 3-1. GET /api/cards ---
class DashboardSummary(BaseModel):
    month: str
    total_spent: int
    total_benefit: int
    picking_rate: float


class CardStatus(BaseModel):
    kind: str
    limit_used: int
    bonus_points: int
    id: str
    name: str
    card_type: Optional[str] = None
    color: str
    image_url: Optional[str] = None
    annual_fee: int
    current_spending: int
    target_spending: int
    used_discount: int
    max_discount: int
    main_benefits: List[str]


class Reward(BaseModel):
    reward: int
    reward_unit: str


class TransactionItem(Reward):
    id: str
    timestamp: str
    card_id: Optional[str] = None
    card_name: str
    merchant: str
    category: str
    amount: int
    discount: int
    is_performance_counted: bool


class DashboardResponse(BaseModel):
    summary: DashboardSummary
    cards: List[CardStatus]
    recent_transactions: List[TransactionItem]


# --- 3-1-2. GET /api/cards/{id}/transactions ---
class CardTransactionsResponse(BaseModel):
    bonus_points: int = 0
    card_id: str
    card_name: str
    month: str
    counted_total: int
    excluded_total: int
    discount_total: int
    transaction_count: int
    transactions: List[TransactionItem]


# --- 3-2. POST /api/recommend ---
class RecommendRequest(BaseModel):
    merchant: str = Field(..., min_length=1)
    amount: int = Field(..., gt=0, le=MAX_AMOUNT, strict=True)


class AlternativeCard(Reward):
    card_name: str
    expected_discount: int
    note: str


class AgentTraceItem(BaseModel):
    step: str
    detail: str


class RagSourceItem(BaseModel):
    application: str = ""
    card_name: str
    page: int
    snippet: str
    similarity: float = Field(ge=0, le=1)
    similarity_method: Literal["ko-sbert", "character"]
    highlight_ranges: List[Tuple[int, int]] = Field(default_factory=list)


class RecommendResponse(Reward):
    payment_timestamp: str
    merchant: str
    spending_before: int
    period: str
    best_card_id: str
    best_card_name: str
    best_card_color: str
    best_card_image_url: Optional[str] = None
    expected_discount: int
    discount_rate: float
    reason: str
    warnings: List[str]
    remaining_target_after_payment: int
    is_performance_counted: bool = True
    alternatives: List[AlternativeCard]
    agent_trace: List[AgentTraceItem]
    rag_sources: List[RagSourceItem]


# --- 3-3. POST /api/notify ---
class NotifyRequest(BaseModel):
    raw_alert_text: str = Field(..., min_length=1)


class ParsedAlert(Reward):
    benefit_change: int
    card_id: str
    card_name: str
    merchant: str
    category: str
    amount: int
    applied_discount: int
    is_performance_counted: bool
    note: str


class NotifyResponse(BaseModel):
    transaction_id: str
    parsed: ParsedAlert
    updated_dashboard: DashboardResponse


# --- 3-4. GET /api/report/monthly ---
class CardDiagnostic(BaseModel):
    card_name: str
    spent: int
    benefit: int
    annual_fee: int
    picking_rate: float
    status: Literal["본전 달성", "실적 주의", "해지·교체 검토"]
    comment: str


class MissedCase(BaseModel):
    date: str
    merchant: str
    amount: int
    used_card: str
    better_card: str
    missed_amount: int


class BmRecommendedCard(BaseModel):
    card_name: str
    expected_extra_yearly_benefit: int
    reason: str


class MonthlyReportResponse(BaseModel):
    month: str
    total_spent: int
    total_benefit_received: int
    missed_benefit_amount: int
    card_diagnostics: List[CardDiagnostic]
    missed_cases: List[MissedCase]
    ai_strategy_summary: str
    bm_recommended_card: BmRecommendedCard


# --- 3-5 ~ 3-8. PDF & Reset ---
class PdfUploadResponse(BaseModel):
    card_id: str
    card_name: str
    filename: str
    uploaded_at: str
    extracted_tags: List[str]


class UrlUploadRequest(BaseModel):
    url: str = Field(..., min_length=8)


class PdfListItem(BaseModel):
    id: str
    card_id: Optional[str] = None
    card_name: str
    issuer: Optional[str] = None
    color: Optional[str] = None
    image_url: Optional[str] = None
    annual_fee: Optional[int] = None
    filename: str
    uploaded_at: str
    extracted_tags: List[str]
    chunks: Optional[int] = None


class DeletePdfResponse(BaseModel):
    ok: bool = True
    id: str


class ResetDemoResponse(BaseModel):
    ok: bool = True


class AddUserCardRequest(BaseModel):
    card_name: Optional[str] = None
    pdf_id: Optional[str] = None


class AddUserCardResponse(BaseModel):
    id: str
    pdf_id: Optional[str] = None
    name: str
    has_pdf: bool


class DeleteCardResponse(BaseModel):
    ok: bool = True
    id: str


# --- Internal LLM Structured Output schemas ---
class ExtractedCategoryRule(BaseModel):
    category: Literal[
        "카페", "배달", "편의점", "세금", "공과금", "통신", "교통", "쇼핑", "마트", "주유", "구독", "영화", "기타"
    ] = Field(description="혜택이 적용되는 업종")
    rate: float = Field(ge=0, le=100, description="할인율 또는 적립률 (%). 예: 10%면 10.0")
    min_amount: int = Field(default=0, ge=0, description="건당 최소 결제 금액 (원). 없으면 0")
    only_merchants: List[str] = Field(
        default_factory=list,
        description="특정 가맹점에만 한정된 경우 가맹점명 리스트 (예: ['스타벅스']). 업종 전체면 빈 리스트",
    )
    monthly_cap: Optional[int] = Field(
        default=None, description="해당 업종별 월 최대 할인 한도 (원). 별도 한도 없으면 null"
    )
    is_performance_counted: bool = Field(
        default=True, description="이 혜택을 받은 결제 건이 전월 실적에 포함되면 true, 제외되면 false"
    )


class LLMExtractedCardProfile(BaseModel):
    card_name: str = Field(description="카드 상품명 (예: 신한카드 Mr.Life)")
    issuer: str = Field(
        description="카드사 짧은 이름 (예: 신한, 현대, 삼성, KB국민, 롯데, 우리, 하나, NH농협, BC, 카카오, 토스)"
    )
    card_type: str = Field(default="보유 카드", description="카드 특징 한 줄 라벨 (8자 내외, 예: 생활비 할인)")
    annual_fee: int = Field(default=15000, ge=0, description="국내전용 기준 연회비 (원 단위 정수)")
    target_spending: int = Field(
        default=300000, ge=0, description="혜택 적용을 위한 최소 전월 실적 기준 (원 단위 정수, 예: 300000)"
    )
    max_discount: int = Field(
        default=20000, ge=0, description="월 통합 할인 한도 (원 단위 정수, 예: 20000)"
    )
    main_benefits: List[str] = Field(
        description="핵심 혜택 태그 3~5개, 각 10자 내외 (예: '카페 10%', '편의점 10%', '전월실적 30만')"
    )
    perf_excluded_categories: List[str] = Field(
        default_factory=lambda: ["세금"],
        description="전월 실적 산정에서 제외되는 업종 리스트 (예: ['세금', '공과금'])",
    )
    category_rules: List[ExtractedCategoryRule] = Field(
        default_factory=list,
        description="약관에 명시된 업종별 할인/적립 규칙 목록",
    )


class StrategyChoice(BaseModel):
    card_index: int = Field(ge=0, description="가장 유용한 시연 안내 문구의 번호")
