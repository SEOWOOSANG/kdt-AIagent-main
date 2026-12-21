# 백엔드 구현 명세서 (FastAPI + LangChain + Chroma + SQLite + Pydantic)

> **목적:** 이미 완성된 프론트엔드(`static/`)에 실제 백엔드를 연결합니다.
> **프론트 상태:** 화면과 인터랙션은 모두 끝났고, 지금은 `static/mock_api.js`의 더미 데이터로 동작합니다.
> **백엔드가 할 일:** 이 문서의 엔드포인트를 **아래 JSON 구조 그대로** 구현합니다. 그러면 프론트 코드는 고치지 않아도 됩니다.
> 함께 볼 문서: [FRONTEND_SPEC.md](./FRONTEND_SPEC.md) (화면 명세), [PROJECT_PLAN.md](./PROJECT_PLAN.md) (기획)

---

## 0. 꼭 지켜야 할 규칙

1. **`static/` 폴더의 파일은 수정하지 마세요.** 유일한 예외는 `static/mock_api.js` 맨 위의 한 줄입니다.
   ```js
   const USE_REAL_BACKEND = true;   // false → true 로만 변경
   ```
   이 값을 바꾸면 프론트의 모든 함수가 `fetch('/api/...')`로 실제 백엔드를 호출합니다.
2. **응답 JSON의 필드 이름·타입·중첩 구조를 이 문서와 똑같이 맞추세요.** 프론트가 필드 이름으로 값을 읽습니다.
3. **금액은 모두 원 단위 정수(int)** 입니다. 비율(`discount_rate`, `picking_rate`)만 소수(float)이고, 소수 첫째~둘째 자리까지 씁니다.
4. **에러 응답**은 FastAPI 기본 형식 `{"detail": "사람이 읽을 수 있는 한국어 메시지"}` + 4xx/5xx 상태 코드로 보내세요. 프론트가 `detail`을 그대로 화면에 띄웁니다.
   - 예: 승인 문자 파싱 실패 → `422 {"detail": "알림에서 보유 카드사를 찾지 못했어요. (신한 / 현대 / 삼성)"}`
5. **같은 출처(same-origin)로 서빙하세요.** FastAPI가 `static/`을 정적 파일로 서빙하고 `/api/*`도 같은 서버에서 처리하면 CORS 설정이 필요 없습니다.

---

## 0-1. 서비스 구조: 카드 상품 DB + 내 지갑 (v2, 2026-12-18 변경)

**사용자는 PDF를 올리지 않습니다.** 약관 PDF는 서비스(운영자)가 미리 학습해 두고, 사용자는 목록에서 자기 카드를 골라 등록만 합니다.

```text
[운영자] 약관 PDF ──(POST /api/upload-pdf, Swagger나 스크립트로 호출)──▶ LLM 규칙 추출
                                                     ├─▶ SQLite `pdfs` 테이블 = 카드 상품 DB (할인율·한도·실적 조건 rules_json)
                                                     └─▶ Chroma = 약관 원문 청크 (탭 2 '검색 근거'용)

[사용자] 폰 [내 카드] 탭 ──GET /api/pdfs──▶ 등록 가능한 카드 목록
                       ──POST /api/cards {pdf_id}──▶ SQLite `cards` 테이블 = 내 지갑 (rules_json 복사·연결)
                       ──DELETE /api/cards/{id}──▶ 지갑에서 해제 (상품 DB는 그대로)
```

- **화면 변경:** 대시보드의 탭 4(약관 PDF 관리)와 탭 1의 "+ 내 카드 추가" 패널을 없앴습니다. 카드 등록·해제는 왼쪽 폰의 **[내 카드]** 탭에서만 합니다.
- **화면은 `POST /api/upload-pdf`, `DELETE /api/pdfs/{id}`를 호출하지 않습니다.** 운영자용으로 엔드포인트는 그대로 두세요.
- 추천·승인 알림·리포트는 **지갑(`cards`)에 등록된 카드만** 대상으로 합니다. 지갑이 비어 있으면 `400 {"detail": "등록된 카드가 없어요. [내 카드] 탭에서 먼저 카드를 등록해 주세요."}`.

### 반드시 지켜야 할 데이터 보존 규칙
1. **카드 상품 DB(`pdfs` 테이블, `data/pdfs/` 파일, Chroma)는 서버를 재시작해도, "시연 초기화"를 눌러도 지워지면 안 됩니다.** 운영자가 한 번 학습시킨 결과이기 때문입니다.
   - ⚠️ **현재 백엔드의 `reset_db()` / `POST /api/demo/reset`은 `pdfs` 테이블과 Chroma까지 모두 지웁니다. 고쳐야 합니다.** (3-8 참고)
2. Chroma는 반드시 `persist_directory="data/chroma"`로 만드세요. 지정하지 않으면 메모리에만 저장되어 재시작 시 사라집니다.
3. SQLite는 파일(`data/app.db`)로 연결하세요. `:memory:`를 쓰면 안 됩니다.
4. 시드 데이터는 **테이블이 비어 있을 때만** 넣으세요. 서버가 시작될 때마다 시드를 다시 넣으면 사용자가 등록한 카드가 초기화됩니다.

---

## 1. 권장 폴더 구조

```text
project/
├── static/                 # ✅ 완성됨 (수정 금지, mock_api.js 플래그만 변경)
│   ├── index.html
│   ├── styles.css
│   ├── app.js
│   └── mock_api.js
├── backend/
│   ├── main.py             # FastAPI 앱, 라우터 등록, static 마운트
│   ├── schemas.py          # Pydantic 모델 (이 문서 3장의 JSON과 1:1)
│   ├── db.py               # SQLite 연결 및 테이블 생성, 시드 데이터
│   ├── rules.py            # 업종 분류, 할인 계산 (5장)
│   ├── rag.py              # PDF 로딩 → 청크 분할 → 임베딩 → Chroma 저장/검색
│   ├── agent.py            # LangChain @tool 정의 + 에이전트 / Structured Output
│   └── seed.py             # 시연용 초기 데이터 (6장), /api/demo/reset 에서 재사용
├── data/
│   ├── pdfs/               # 업로드된 약관 PDF 보관
│   ├── chroma/             # Chroma persist 디렉터리
│   └── app.db              # SQLite 파일
└── requirements.txt
```

`main.py` 서빙 예시:
```python
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

app = FastAPI()
app.include_router(api_router, prefix="/api")   # /api/* 라우터를 먼저 등록
app.mount("/", StaticFiles(directory="static", html=True), name="static")  # 마지막에 마운트
```
실행: `uvicorn backend.main:app --host 0.0.0.0 --port 8000` → 브라우저에서 `http://<서버주소>:8000/` 접속

---

## 2. 엔드포인트 한눈에 보기

| # | 프론트 함수 (mock_api.js) | Method & Path | 용도 | 비고 |
|---|---|---|---|---|
| 1 | `getDashboardStatus()` | `GET /api/cards` | 탭 1: KPI, 카드별 실적·한도, 최근 결제 내역 | 명세 |
| 1-2 | `getCardTransactions(cardId)` | `GET /api/cards/{id}/transactions` | 탭 1: 카드 클릭 시 그 카드의 이번 달 결제 내역 | **추가** |
| 2 | `recommendPayment({merchant, amount})` | `POST /api/recommend` | 결제 추천 + 탭 2 근거(Trace/RAG) | 명세 |
| 3 | `recordPaymentAlert({raw_alert_text})` | `POST /api/notify` | 승인 문자 파싱 → DB 반영 | 명세 |
| 4 | `generateMonthlyReport()` | `GET /api/report/monthly` | 탭 3: 월간 리포트 | 명세 |
| 5 | `uploadCardPdf(file)` | `POST /api/upload-pdf` | **운영자용**: 약관 PDF 학습 → 카드 상품 DB 등록 (화면에서 호출 안 함) | 명세 |
| 6 | `listCardPdfs()` | `GET /api/pdfs` | 폰 [내 카드]: 등록 가능한 카드 상품 목록 | **추가** |
| 7 | `deleteCardPdf(id)` | `DELETE /api/pdfs/{id}` | **운영자용**: 카드 상품 삭제 (화면에서 호출 안 함) | **추가** |
| 8 | `resetDemo()` | `POST /api/demo/reset` | 헤더의 "시연 초기화" 버튼 | **추가** |
| 9 | `addUserCard({pdf_id})` | `POST /api/cards` | 폰 [내 카드]: 상품 DB의 카드를 내 지갑에 등록 | **추가 (v2)** |
| 10 | `deleteUserCard(id)` | `DELETE /api/cards/{id}` | 폰 [내 카드]: 내 지갑에서 해제 | **추가 (v2)** |

> 1-2번, 6번, 8~10번은 FRONTEND_SPEC.md에 없지만 프론트 화면이 호출하므로 반드시 구현해야 합니다. 5·7번은 운영자용이라 화면에서 호출하지 않습니다.

---

## 3. 엔드포인트 상세 (요청/응답 JSON)

### 3-1. `GET /api/cards`
요청 본문 없음.

```json
{
  "summary": {
    "month": "2026-12",
    "total_spent": 886100,
    "total_benefit": 28400,
    "picking_rate": 3.21
  },
  "cards": [
    {
      "id": "card_1",
      "name": "신한 Mr.Life",
      "card_type": "주로 쓰는 카드",
      "color": "#1E40AF",
      "annual_fee": 15000,
      "current_spending": 252000,
      "target_spending": 300000,
      "used_discount": 14000,
      "max_discount": 20000,
      "main_benefits": ["편의점 10%", "공과금 10%", "카페 10%"]
    }
  ],
  "recent_transactions": [
    {
      "id": "tx_22",
      "timestamp": "2026-12-18 09:15",
      "card_id": "card_1",
      "card_name": "신한 Mr.Life",
      "merchant": "GS25",
      "category": "편의점",
      "amount": 6500,
      "discount": 650,
      "is_performance_counted": true
    }
  ]
}
```

| 필드 | 설명 |
|---|---|
| `summary.total_spent` | 이번 달 **모든** 결제 금액 합 (실적 제외 건 포함) |
| `summary.total_benefit` | 이번 달 받은 할인 합 |
| `summary.picking_rate` | `total_benefit / total_spent * 100`, 소수 둘째 자리 반올림 |
| `cards[].current_spending` | 이번 달 **실적으로 인정된** 금액 합 (실적 제외 건은 빠짐) |
| `cards[].target_spending` | 실적 목표 (전월 실적 구간 기준) |
| `cards[].used_discount` / `max_discount` | 이번 달 받은 할인 / 월 통합 할인 한도 |
| `cards[].color` | 카드 그래픽 색상 (`#RRGGBB` 형식 필수, 프론트가 그라데이션 계산에 사용) |
| `cards[].card_type` | **선택 필드.** 없으면 "보유 카드"로 표시 |
| `recent_transactions` | 최신순 정렬, **최대 10건** |
| `timestamp` | `"YYYY-MM-DD HH:MM"` 문자열 (프론트가 앞 5글자를 잘라 `MM-DD HH:MM`으로 표시) |
| `category` | 5-1의 업종 이름 중 하나 (`카페`, `배달`, `편의점`, `세금`, `공과금`, `교통`, `기타`) |
| `recent_transactions[].card_id` | **선택 필드(권장).** 화면은 쓰지 않지만 데이터 추적에 유용 |

### 3-1-2. `GET /api/cards/{id}/transactions` (추가)
탭 1에서 카드를 클릭하면 호출됩니다. 그 카드의 **이번 달 전체** 결제 내역을 최신순으로 돌려줍니다. 10건 제한은 없습니다.

```json
{
  "card_id": "card_2",
  "card_name": "현대카드 M BOOST",
  "month": "2026-12",
  "counted_total": 318000,
  "excluded_total": 101100,
  "discount_total": 12000,
  "transaction_count": 9,
  "transactions": [
    { "id": "tx_21", "timestamp": "2026-12-17 12:30", "card_id": "card_2", "card_name": "현대카드 M BOOST", "merchant": "스타벅스", "category": "카페", "amount": 13500, "discount": 2020, "is_performance_counted": false }
  ]
}
```

| 필드 | 설명 |
|---|---|
| `counted_total` | 실적으로 인정된 금액 합 = `/api/cards`의 해당 카드 `current_spending`과 **같아야 함** |
| `excluded_total` | 실적에서 제외된 금액 합 (할인 적용 건, 세금 등) |
| `discount_total` | 받은 할인 합 = 해당 카드 `used_discount`와 **같아야 함** |
| `transactions[]` | 3-1의 `recent_transactions`와 같은 구조 |

- 없는 카드 id면 `404 {"detail": "해당 카드를 찾을 수 없어요."}`

### 3-2. `POST /api/recommend`
요청:
```json
{ "merchant": "스타벅스", "amount": 12000 }
```

응답:
```json
{
  "best_card_id": "card_2",
  "best_card_name": "현대카드 M BOOST",
  "best_card_color": "#111827",
  "expected_discount": 1800,
  "discount_rate": 15.0,
  "reason": "스타벅스는 약관상 '카페' 업종으로 15% 할인 대상이며, 이번 달 잔여 할인 한도(3,000원) 안에서 전액 할인됩니다.",
  "warnings": [
    "할인 적용 건은 전월 실적 산정에서 제외됩니다.",
    "건당 10,000원 이상 결제 시 적용됩니다.",
    "결제 후 이번 달 잔여 할인 한도가 1,200원으로 줄어듭니다."
  ],
  "remaining_target_after_payment": 182000,
  "is_performance_counted": false,
  "alternatives": [
    { "card_name": "신한 Mr.Life", "expected_discount": 1200, "note": "10% 할인 가능 (잔여 한도 6,000원)" },
    { "card_name": "삼성 taptap O", "expected_discount": 0, "note": "이번 달 카페 할인 한도 소진" }
  ],
  "agent_trace": [
    { "step": "Chroma RAG", "detail": "보유 카드 3종 약관에서 '스타벅스/카페' 관련 조항 4건 검색" },
    { "step": "SQLite Tool", "detail": "카드별 이번 달 누적 실적 및 잔여 할인 한도 조회 (3건)" },
    { "step": "Pydantic Output", "detail": "최적 결제 추천 리포트 생성 완료 — 1순위 현대카드 M BOOST" }
  ],
  "rag_sources": [
    { "card_name": "현대카드 M BOOST", "page": 4, "snippet": "스타벅스·투썸플레이스 등 커피전문점 15% 청구할인 (건당 1만원 이상, 월 통합 한도 15,000원)" }
  ]
}
```

| 필드 | 설명 |
|---|---|
| `best_card_id` | 반드시 `/api/cards`의 `cards[].id` 중 하나 (프론트가 이 id로 실적 목표를 찾음) |
| `discount_rate` | `expected_discount / amount * 100`, 소수 첫째 자리 |
| `remaining_target_after_payment` | 이 카드로 결제한 뒤 실적 목표까지 남은 금액. 실적 제외 건이면 결제 금액을 더하지 않음. 0 미만이면 0 |
| `is_performance_counted` | **선택 필드(권장).** 1순위 카드로 결제 시 실적 인정 여부. 없으면 `true`로 간주 |
| `alternatives` | 1순위를 뺀 나머지 보유 카드 전부, 혜택 큰 순서 |
| `agent_trace` | **정확히 3개, 이 순서와 `step` 값 그대로.** 프론트 타임라인이 인덱스 0·1·2에 `detail`을 채웁니다 |
| `rag_sources` | Chroma 검색 결과. **1순위 카드의 조항이 맨 앞**에 오도록 정렬. 0건이어도 빈 배열로 응답 |
| `rag_sources[].page` | PDF 페이지 번호 (int). 메타데이터에 페이지를 저장해 두어야 합니다 |

### 3-3. `POST /api/notify`
요청:
```json
{ "raw_alert_text": "[현대카드] 12/18 14:20 스타벅스 12,000원 일시불 승인" }
```

응답:
```json
{
  "parsed": {
    "card_id": "card_2",
    "card_name": "현대카드 M BOOST",
    "merchant": "스타벅스",
    "category": "카페",
    "amount": 12000,
    "applied_discount": 1800,
    "is_performance_counted": false,
    "note": "약관 기준 할인 적용 건으로 실적 산정 제외, 할인 한도 1,800원 차감"
  },
  "updated_dashboard": { "summary": {}, "cards": [], "recent_transactions": [] }
}
```

- `updated_dashboard`는 **DB 반영 후** `GET /api/cards`와 똑같은 구조입니다. 프론트는 이 값으로 탭 1을 바로 다시 그립니다.
- `parsed.card_id`로 해당 카드를 강조하므로 반드시 실제 카드 id를 넣어 주세요.
- 다른 카드로 결제했다면 더 큰 할인을 받을 수 있었던 경우, `note` 끝에 ` · 삼성 taptap O로 결제했다면 2,500원 추가 할인 가능`처럼 붙이고 **놓친 혜택 기록**(5-5)도 저장합니다.
- 파싱 규칙은 5-4를 참고하세요. 실패하면 `422` + `detail`로 응답합니다.

### 3-4. `GET /api/report/monthly`
```json
{
  "month": "2026-12",
  "total_spent": 886100,
  "total_benefit_received": 28400,
  "missed_benefit_amount": 9200,
  "card_diagnostics": [
    {
      "card_name": "신한 Mr.Life",
      "spent": 252000,
      "benefit": 14000,
      "annual_fee": 15000,
      "picking_rate": 5.6,
      "status": "본전 달성",
      "comment": "실적 30만원까지 48,000원만 더 쓰면 다음 달 혜택이 유지됩니다."
    }
  ],
  "missed_cases": [
    {
      "date": "2026-12-14",
      "merchant": "배달의민족",
      "amount": 32000,
      "used_card": "신한 Mr.Life",
      "better_card": "삼성 taptap O",
      "missed_amount": 3200
    }
  ],
  "ai_strategy_summary": "카페·편의점·배달 지출 비중이 높습니다. ...",
  "bm_recommended_card": {
    "card_name": "KB국민 청춘대로 톡톡카드",
    "expected_extra_yearly_benefit": 168000,
    "reason": "최근 3개월 카페·간편결제 소비 패턴 기준 연 최대 16.8만원 추가 혜택 예상"
  }
}
```

| 필드 | 설명 |
|---|---|
| `card_diagnostics[].status` | **세 값 중 하나만** 쓰세요: `"본전 달성"`, `"실적 주의"`, `"해지·교체 검토"` (프론트가 이 글자로 배지 색을 정함). 판정 규칙은 5-6 |
| `card_diagnostics[].spent` | 해당 카드의 이번 달 전체 결제액 (실적 제외 건 포함) |
| `missed_cases` | `missed_amount` 큰 순서로 **최대 3건** |
| `missed_benefit_amount` | 이번 달 놓친 혜택 **전체 합계** (Top 3 밖의 건도 포함) |
| `date` | `"YYYY-MM-DD"` |
| `ai_strategy_summary` | LLM이 작성하는 2~3문장 요약. 프론트가 타이핑 효과로 보여줌 |
| `bm_recommended_card` | 사업 모델 시연용 제휴 카드 추천. 고정값이어도 됩니다 |

### 3-5. `POST /api/upload-pdf` (운영자용)
> v2부터 화면에는 업로드 기능이 없습니다. 운영자가 `http://<서버>:8000/docs`(Swagger)나 스크립트로 호출해 카드 상품 DB를 채웁니다.

요청: `multipart/form-data`, 필드 이름 **`file`** (PDF 1개)

```json
{
  "card_id": "card_4",
  "card_name": "KB국민 청춘대로 톡톡카드",
  "filename": "kb_youth_talktalk_terms.pdf",
  "uploaded_at": "2026-12-18",
  "extracted_tags": ["카페 20%", "간편결제 10%", "통신비 5천원", "전월실적 30만"]
}
```

- 처리 순서: PDF 저장 → 텍스트 추출(페이지 번호 유지) → 청크 분할 → 임베딩 → Chroma 저장 → LLM으로 카드명·주요 혜택 태그 추출 → `pdfs` 테이블에 기록.
- `extracted_tags`는 화면에 칩으로 보이므로 **짧게(10자 내외), 3~5개**로 만들어 주세요.
- PDF가 아니면 `400 {"detail": "PDF 파일만 업로드할 수 있어요."}`.
- 텍스트 추출 결과가 비어 있어도 500 에러가 나지 않도록, 파일명으로 카드를 추정하거나 기본 태그를 돌려주는 대체 처리를 넣어 주세요.
- 업로드된 카드는 **카드 상품 DB에만** 추가됩니다. 사용자 지갑(`cards`)에 자동으로 넣지 않습니다.

### 3-6. `GET /api/pdfs` — 카드 상품 목록 (추가)
폰 [내 카드] 탭의 "카드 추가하기" 목록입니다. 최신 등록순 배열을 돌려줍니다.
```json
[
  {
    "id": "pdf_3",
    "card_id": "card_3",
    "card_name": "삼성 taptap O",
    "issuer": "삼성",
    "color": "#0E7490",
    "annual_fee": 10000,
    "filename": "samsung_taptap_o_terms.pdf",
    "uploaded_at": "2026-12-03",
    "extracted_tags": ["스타벅스 50%", "대중교통 10%", "전월실적 30만"],
    "chunks": 29
  }
]
```
- **이미 등록됐는지 판단:** 프론트는 `GET /api/cards`의 `cards[].name`과 이 목록의 `card_name`이 같으면 "등록됨"으로 표시합니다. `POST /api/cards`로 만든 카드의 `name`은 반드시 상품의 `card_name`을 그대로 쓰세요.
- **`issuer`, `color`, `annual_fee`는 v2에서 추가 권장하는 선택 필드입니다.** 지금 백엔드의 `PdfListItem`에는 없어서, 목록의 미니 카드 그림이 기본 색으로 나옵니다. `pdfs` 테이블에 이미 있는 컬럼이니 응답 모델에 추가만 하면 됩니다.
- 검색창은 `card_name`, `issuer`, `extracted_tags`를 대상으로 프론트에서 필터링합니다.

### 3-6-2. `POST /api/cards` — 내 지갑에 카드 등록 (추가, v2)
```json
요청: { "pdf_id": "pdf_4" }
응답: { "id": "card_4", "pdf_id": "pdf_4", "name": "KB국민 청춘대로 톡톡카드", "has_pdf": true }
```
- 상품 DB(`pdfs`)의 카드 정보와 `rules_json`을 `cards`에 복사(또는 연결)합니다. 등록 직후부터 추천·알림 파싱·리포트에 포함되어야 합니다.
- 이미 등록된 상품이면 `400 {"detail": "'KB국민 청춘대로 톡톡카드' 카드는 이미 내 보유 카드에 추가되어 있어요."}`
- 없는 `pdf_id`면 `400` 또는 `404` + `detail`
- 프론트는 등록 후 `GET /api/cards`를 다시 불러 탭 1에 새 카드를 표시하고 강조합니다.
- 현재 백엔드는 `card_name`만으로 등록하는 방식(약관 미등록 카드)도 지원하지만, v2 화면은 `pdf_id` 방식만 씁니다.

### 3-6-3. `DELETE /api/cards/{id}` — 내 지갑에서 해제 (추가, v2)
```json
{ "ok": true, "id": "card_4" }
```
- 해당 카드의 이번 달 결제 내역도 함께 삭제됩니다(프론트가 해제 전에 사용자에게 확인을 받습니다).
- **카드 상품 DB(`pdfs`)와 Chroma는 건드리지 않습니다.** 해제한 카드는 목록에서 다시 등록할 수 있어야 합니다.

### 3-7. `DELETE /api/pdfs/{id}` (운영자용)
`pdfs` 테이블에서 삭제하고, Chroma에서도 해당 문서의 청크를 지웁니다(메타데이터 `pdf_id`로 필터 삭제).
```json
{ "ok": true, "id": "pdf_3" }
```

### 3-8. `POST /api/demo/reset` (추가)
리허설 후 발표 직전에 누르는 버튼입니다. **사용자 데이터만** 시드 상태로 되돌립니다.
```json
{ "ok": true }
```
| 대상 | 초기화 동작 |
|---|---|
| `cards` (내 지갑) | 비우고 시드 지갑으로 다시 채움 (6장의 카드 3장) |
| `transactions`, `missed_benefits` | 비우고 시드로 다시 채움 |
| `pdfs` (카드 상품 DB), `data/pdfs/`, Chroma | **절대 지우지 않음** |

> ⚠️ 현재 백엔드 `db.reset_db()`는 `DELETE FROM pdfs`까지 하고, `rag.clear_all_chroma_docs()`로 Chroma도 비웁니다. 그래서 시연 초기화를 누르면 학습한 약관이 모두 사라집니다. 위 표대로 고쳐 주세요.

---

## 4. SQLite 테이블 (권장안)

```sql
CREATE TABLE cards (
  id TEXT PRIMARY KEY,            -- 'card_1'
  name TEXT NOT NULL,
  issuer TEXT NOT NULL,           -- '신한' / '현대' / '삼성'  (승인 문자 파싱에 사용)
  card_type TEXT,
  color TEXT NOT NULL,            -- '#1E40AF'
  annual_fee INTEGER NOT NULL,
  target_spending INTEGER NOT NULL,
  max_discount INTEGER NOT NULL,
  main_benefits TEXT NOT NULL     -- JSON 배열 문자열
);

CREATE TABLE transactions (
  id TEXT PRIMARY KEY,
  timestamp TEXT NOT NULL,        -- 'YYYY-MM-DD HH:MM'
  card_id TEXT NOT NULL REFERENCES cards(id),
  merchant TEXT NOT NULL,
  category TEXT NOT NULL,
  amount INTEGER NOT NULL,
  discount INTEGER NOT NULL,
  is_performance_counted INTEGER NOT NULL  -- 0/1
);

CREATE TABLE missed_benefits (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  date TEXT NOT NULL,
  merchant TEXT NOT NULL,
  amount INTEGER NOT NULL,
  used_card TEXT NOT NULL,
  better_card TEXT NOT NULL,
  missed_amount INTEGER NOT NULL
);

CREATE TABLE pdfs (
  id TEXT PRIMARY KEY,
  card_id TEXT,
  card_name TEXT NOT NULL,
  filename TEXT NOT NULL,
  uploaded_at TEXT NOT NULL,
  extracted_tags TEXT NOT NULL,   -- JSON 배열 문자열
  chunks INTEGER
);
```

- 카드별 `current_spending`(실적 인정 합), `used_discount`(할인 합), 전체 결제액, 업종별 소진 한도는 **이번 달 `transactions`에서 집계**하세요. 별도 컬럼에 따로 저장하면 카드 클릭 내역(3-1-2)과 숫자가 어긋날 수 있습니다.
- `mock_api.js`도 같은 방식(`computeCards()`, `subUsed()`)으로 집계합니다. 시드 결제 내역 22건의 합계가 6장의 카드 숫자와 정확히 맞습니다.

---

## 5. 비즈니스 로직 (mock_api.js와 같은 결과가 나와야 함)

프론트 더미 로직의 원본은 `static/mock_api.js`의 `categorize`, `evaluate`, `recommendPayment`, `parseAlert`, `generateMonthlyReport` 함수입니다. 아래는 그 규칙을 정리한 것입니다. 실제 서비스에서는 할인 조건을 Chroma 약관 검색 + LLM으로 판단하겠지만, **시연 시나리오(7장)의 결과는 아래 규칙과 같아야** 발표 흐름이 맞습니다.

### 5-1. 가맹점 → 업종 분류
공백을 빼고 대소문자를 무시한 뒤, 키워드가 포함되면 해당 업종으로 분류합니다 (위에서부터 먼저 맞는 것).

| 업종 | 키워드 |
|---|---|
| 카페 | 스타벅스, 투썸, 이디야, 메가커피, 빽다방, 폴바셋, 커피, 카페 |
| 배달 | 배달의민족, 배민, 요기요, 쿠팡이츠 |
| 편의점 | GS25, CU, 세븐일레븐, 이마트24, 편의점 |
| 세금 | 국세청, 지방세, 위택스, 홈택스, 세금 |
| 공과금 | 한국전력, 한전, 도시가스, 수도, 통신요금, 관리비 |
| 교통 | 지하철, 버스, 택시, 티머니, 코레일 |
| 기타 | 위에 해당 없음 |

> 목록에 없는 가맹점은 LLM 분류로 보완해도 됩니다.

### 5-2. 카드별 약관 규칙 (시드 카드 3장)

| 카드 | 업종 | 할인율 | 조건 | 할인 건 실적 인정 |
|---|---|---|---|---|
| **신한 Mr.Life** (card_1) | 편의점 / 공과금 / 카페 | 10% | 없음 | 인정 |
| | 세금 | 할인 없음 | — | **인정** |
| **현대카드 M BOOST** (card_2) | 카페 | 15% | 건당 10,000원 이상 | **제외** |
| | 배달 | 5% | 없음 | **제외** |
| | 세금 | 할인 없음 | — | 제외 |
| **삼성 taptap O** (card_3) | 카페 | 50% | **스타벅스만**, 업종별 월 한도 2,000원 | 인정 |
| | 배달 | 10% | 건당 15,000원 이상 | 인정 |
| | 교통 | 10% | 없음 | 인정 |
| | 세금 | 할인 없음 | — | 제외 |

- 규칙이 없는 업종: 할인 0원, 실적은 인정 (세금처럼 실적 제외 업종은 예외).
- 모든 할인은 카드의 **월 통합 한도**(`max_discount - used_discount`) 안에서만 적용됩니다.

### 5-3. 할인 계산 & 1순위 선택
카드마다 다음 순서로 계산합니다.
1. 해당 업종 규칙이 없으면 → 할인 0
2. 특정 가맹점 한정(`스타벅스만`)인데 아니면 → 할인 0, note `"스타벅스 한정 혜택 — 대상 가맹점 아님"`
3. 건당 최소 금액 미달 → 할인 0, note `"건당 10,000원 이상 결제 시 적용 (조건 미달)"`
4. 쓸 수 있는 한도 = min(월 통합 잔여 한도, 업종별 잔여 한도)
   - 한도가 0이면 → 할인 0, note `"이번 달 카페 할인 한도 소진"` 또는 `"이번 달 통합 할인 한도 소진"`
5. 할인액 = `floor(금액 × 할인율 / 10) × 10` (10원 단위 버림)을 한도까지만 적용
   - 한도 때문에 줄었으면 note `"한도 부족으로 1,200원만 할인 (잔여 한도 1,200원)"`
   - 아니면 note `"15% 할인 가능 (잔여 한도 3,000원)"`

**1순위 정렬 기준:** ① 할인액 큰 순 → ② 실적 인정되는 카드 우선 → ③ 실적 목표까지 남은 금액이 큰 카드 우선

**`warnings` 생성 규칙:**
- 세금 업종이면 → `"국세·지방세 납부는 보유 카드 전체에서 할인 제외 대상입니다."`
- 할인이 있는데 실적 제외면 → `"할인 적용 건은 전월 실적 산정에서 제외됩니다."`
- 최소 금액 조건이 있으면 → `"건당 10,000원 이상 결제 시 적용됩니다."`
- 가맹점 한정이면 → `"스타벅스 매장에서만 적용됩니다."`
- 결제 후 남는 월 한도가 3,000원 미만이면 → `"결제 후 이번 달 잔여 할인 한도가 1,200원으로 줄어듭니다."`

**`reason` 예시:**
- 할인 있음: `"스타벅스는 약관상 '카페' 업종으로 15% 할인 대상이며, 이번 달 잔여 할인 한도(3,000원) 안에서 전액 할인됩니다."`
- 할인 없고 실적 인정: `"보유 카드 모두 '세금' 할인 대상이 아닙니다. 대신 신한 Mr.Life는 실적으로 인정되어 이번 달 실적 달성(48,000원 남음)에 도움이 됩니다."`
- 한국어 조사(은/는, 으로/로)는 앞 글자의 받침에 맞춰 주세요. (`mock_api.js`의 `eunNeun`, `euroRo` 참고)

### 5-4. 승인 문자 파싱
입력 예: `[현대카드] 12/18 14:20 스타벅스 12,000원 일시불 승인`

| 항목 | 규칙 | 실패 시 (422 `detail`) |
|---|---|---|
| 카드 | 문자에 `신한` / `현대` / `삼성`이 포함되면 해당 `issuer`의 카드 | `알림에서 보유 카드사를 찾지 못했어요. (신한 / 현대 / 삼성)` |
| 금액 | `([\d,]{3,})\s*원` | `승인 금액을 찾지 못했어요.` |
| 날짜·시간 | `MM/DD`, `HH:MM`. 없으면 오늘 날짜·현재 시각. 연도는 리포트 월(`2026`) 기준 | — |
| 가맹점 | `[...]`, 날짜, 시간, 금액, 카드사명, `일시불/할부/N개월/승인/체크/신용/누적…`을 지우고 남은 글자 | `가맹점명을 찾지 못했어요.` |

> 정규식으로 먼저 시도하고, 실패하면 LLM(Structured Output)으로 파싱하는 2단계 방식을 권장합니다. 발표 때 "AI가 파싱한다"는 설명과도 잘 맞습니다.

**DB 반영:**
- `transactions`에 1건 추가
- 실적 인정이면 카드 실적에 금액 추가, 할인액만큼 한도 차감 (업종별 한도가 있으면 그것도 차감)
- **놓친 혜택:** 반영 **전** 상태로 모든 카드의 할인을 계산합니다. 다른 카드의 할인이 더 크면 차액을 `missed_benefits`에 기록하고 `note`에 덧붙입니다.

**`note` 문구:**
- 할인 있음 + 실적 제외: `"약관 기준 할인 적용 건으로 실적 산정 제외, 할인 한도 1,800원 차감"`
- 할인 있음 + 실적 인정: `"실적 16,000원 인정 · 할인 한도 1,600원 차감"`
- 할인 없음 + 실적 인정: `"할인 대상 아님 (해당 가맹점 할인 혜택 없음) · 실적 25,000원 인정"`
- 할인 없음 + 실적 제외: `"할인 및 실적 산정 제외 대상"`

### 5-5. 놓친 혜택
- `missed_benefit_amount` = 이번 달 `missed_benefits.missed_amount` 합계
- 시드에는 Top 3 밖의 놓친 금액 **2,620원**이 더 있습니다(시드 합계 9,200원). 1건짜리 시드 행으로 넣어서 맞춰 주세요.

### 5-6. 카드 진단 상태 판정
```text
피킹률 = used_discount / 이번 달 전체 결제액 * 100

if 피킹률 < 1.5:                                         → "해지·교체 검토"
elif (실적 / 목표) >= 0.8 and used_discount * 12 >= 연회비: → "본전 달성"
else:                                                     → "실적 주의"
```
- 시드 기준 결과: 신한 = 본전 달성, 현대 = 실적 주의, 삼성 = 해지·교체 검토
- `comment`는 LLM이 써도 되고, 위 상태와 남은 실적 금액을 넣은 템플릿 문장이어도 됩니다.

---

## 6. 시연용 시드 데이터

기준 월: **2026-12**, 기준 날짜: **12/18**

**카드 3장**

| id | name | issuer | card_type | color | 연회비 | 실적 / 목표 | 받은 할인 / 월 한도 | main_benefits |
|---|---|---|---|---|---|---|---|---|
| card_1 | 신한 Mr.Life | 신한 | 주로 쓰는 카드 | #1E40AF | 15,000 | 252,000 / 300,000 | 14,000 / 20,000 | 편의점 10%, 공과금 10%, 카페 10% |
| card_2 | 현대카드 M BOOST | 현대 | 혜택용 카드 | #111827 | 20,000 | 318,000 / 500,000 | 12,000 / 15,000 | 커피전문점 15%, 배달앱 5%, 전월실적 50만 |
| card_3 | 삼성 taptap O | 삼성 | 서브 카드 | #0E7490 | 10,000 | 215,000 / 300,000 | 2,400 / 10,000 | 스타벅스 50%, 배달앱 10%, 대중교통 10% |

- 삼성 taptap O의 카페(스타벅스) 업종 한도 2,000원은 12/03 스타벅스 결제로 **이미 소진**된 상태로 시작합니다.
- 현대카드 M BOOST는 할인 받은 카페·배달 결제 101,100원이 실적에서 제외되어, 전체 결제액은 419,100원입니다.
- summary 시작값: `total_spent` 886,100 / `total_benefit` 28,400 / `picking_rate` 3.21 (모두 결제 내역 집계값)

**12월 결제 내역 22건(`SEED_TX`), 놓친 혜택 3건, 약관 PDF 3건, 카드별 약관 원문(페이지 번호 포함)** 은 `static/mock_api.js`의 `SEED_TX`, `seed()`, `RULES.*.terms`에 그대로 있습니다. 복사해서 `seed.py`로 옮겨 주세요.

> 실제 약관 PDF를 구하기 어렵다면, `RULES.*.terms`의 문장들로 카드별 약관 PDF(또는 텍스트)를 만들어 Chroma에 넣으세요. 그래도 RAG 시연은 충분합니다.

---

## 7. LangChain 구성 가이드

| 화면/엔드포인트 | 구성 요소 | 내용 |
|---|---|---|
| `/api/recommend` | `@tool search_card_terms(query)` | Chroma에서 가맹점·업종 관련 약관 조항 검색 (메타데이터: `card_id`, `card_name`, `page`, `pdf_id`) |
| | `@tool get_card_status()` | SQLite에서 카드별 이번 달 실적·잔여 한도 조회 |
| | Structured Output | Pydantic `RecommendationReport` (3-2의 JSON) 생성 |
| `/api/notify` | `@tool record_transaction(...)` | 파싱 결과를 SQLite에 저장, 실적·한도 갱신 |
| `/api/report/monthly` | SQLite 집계 + LLM | 진단·놓친 혜택은 코드로 계산하고, `ai_strategy_summary`만 LLM으로 작성 |
| `/api/upload-pdf` | PyPDFLoader → TextSplitter → Embeddings → Chroma | 페이지 번호를 메타데이터로 보존 |

**`agent_trace` 채우는 법:** 에이전트 실행 중 실제로 호출된 도구와 결과를 모아 3단계 형식으로 만드세요. (예: RAG 검색 결과 건수 → `"... 관련 조항 4건 검색"`)
**안정성 팁:** 발표 중 LLM 응답이 엇나가면 곤란합니다. **할인액 계산과 1순위 선택은 5장 규칙대로 코드로 확정**하고, LLM은 약관 검색·문장 생성·파싱 보조에만 쓰는 구성을 권장합니다.

---

## 8. 완료 체크리스트 (시연 시나리오)

`/api/demo/reset` 직후, 아래 순서대로 실행했을 때 같은 결과가 나오면 연동 완료입니다.

| # | 동작 | 기대 결과 |
|---|---|---|
| 1 | `GET /api/cards` | 카드 3장, 최근 결제 내역 10건, 총 지출 886,100 / 혜택 28,400 / 피킹률 3.21 |
| 1-2 | `GET /api/cards/card_2/transactions` | 9건, 실적 인정 318,000 / 실적 제외 101,100 / 받은 할인 12,000 |
| 2 | 추천: 스타벅스 12,000 | 1순위 **현대카드 M BOOST, 1,800원 (15%)**, 실적 제외, 2순위 신한 1,200원, 3순위 삼성 0원(카페 한도 소진) |
| 3 | 추천: 배달의민족 28,000 | 1순위 **삼성 taptap O, 2,800원 (10%)**, 2순위 현대 1,400원 |
| 4 | 추천: GS25 4,500 | 1순위 **신한 Mr.Life, 450원 (10%)** |
| 5 | 추천: 국세청 50,000 | 할인 0원, 1순위 **신한 Mr.Life**(실적 인정), 세금 경고 문구 포함 |
| 6 | 알림: `[현대카드] 12/18 14:20 스타벅스 12,000원 일시불 승인` | 할인 1,800원, 실적 제외, 현대 잔여 한도 3,000 → 1,200 |
| 7 | 알림: `[신한카드] 12/18 18:30 요기요 25,000원 일시불 승인` | 할인 0원, 실적 인정, note에 "삼성 taptap O로 결제했다면 2,500원 추가 할인 가능", 놓친 혜택 +2,500 |
| 8 | `GET /api/report/monthly` | 상태: 신한 본전 달성 / 현대 실적 주의 / 삼성 해지·교체 검토, 놓친 혜택 Top 3 표시 |
| 9 | `POST /api/cards {"pdf_id": <KB 상품 id>}` | 지갑 4장. 다시 추천: 스타벅스 12,000 → 1순위 **KB국민 청춘대로 톡톡카드 2,400원 (20%)** |
| 10 | `DELETE /api/cards/<KB 카드 id>` | 지갑 3장, `GET /api/pdfs`에는 KB 상품이 그대로 남아 있음 |
| 11 | `POST /api/demo/reset` | 1번 상태로 복귀. **`GET /api/pdfs` 결과는 초기화 전과 같아야 함** |
| 12 | 서버 재시작 | 카드 상품 DB, 지갑, 결제 내역이 모두 그대로 |

> 9번의 KB 카드 규칙(카페 20%, 월 5,000원 한도 / 편의점 5%)과 롯데·우리 카드 등 추가 상품 3종의 예시 규칙은 `static/mock_api.js`의 `RULES.pdf_4~6`, `PRODUCTS`에 있습니다. 실제 PDF가 없으면 이 내용으로 시드 상품을 만들어도 됩니다.

> 응답 속도 참고: 프론트에는 단계별 애니메이션(약 1.5초)이 있어서, 추천 API가 **2~5초** 안에 응답하면 자연스럽게 보입니다. 10초를 넘기면 발표 흐름이 끊기니 모델·검색 건수(top_k)를 조절해 주세요.
