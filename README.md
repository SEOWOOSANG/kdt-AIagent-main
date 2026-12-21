# 오늘 뭐로 결제할까? — 내 카드 약관 기반 혜택 최적화 AI 에이전트

복잡한 신용·체크카드 약관 PDF와 매달 변하는 실적·할인 한도를 AI 에이전트가 대신 관리해, **결제 직전 가장 혜택이 큰 카드를 추천하고 승인 알림을 자동 반영**하는 프로젝트입니다.

## 핵심 구조
- **약관 검색 (Chroma RAG + 하이브리드 리랭킹):** 실제 카드 상품설명서 PDF를 청크로 저장·검색 (`PyPDFLoader` + 한글 깨짐 방지 `pdftotext` 폴백)
- **실적·한도 관리 (SQLite + LangChain `@tool`):** 결제 내역 누적, 실적 인정/제외 판정, 잔여 할인 한도 실시간 차감
- **정확한 계산 + 설명 분리 (규칙 엔진 + Pydantic Structured Output):** 할인액·순위 계산은 결정적 Python 규칙 엔진이, 추천 이유·월간 소비 전략·자유 형식 알림 파싱은 `gpt-4o-mini`가 담당

## 사전 학습된 실제 카드 PDF (`data/` 포함)
1. **BC바로카드 페이북카드** (`BC바로카드페이북카드.pdf`) — 온라인쇼핑 4% · 기본 1%
2. **LOCA 365** (`LOCA365_상품설명서.pdf`) — 공과금·이동통신·배달앱·대중교통 10% · 스트리밍 1,500원
3. **SC제일은행-현대카드 M BOOST** (`현대카드_M_BOOST_가이드북.pdf`) — 커피·영화 3% · 대중교통 2% · 편의점 1% · 기본 0.5%
4. **롯데 Weekly 체크카드** (`롯데_Weekly_체크카드_상품설명서.pdf`) — 체크카드 연회비 0원 · 주말 캐시백 2%

## 빠른 실행 방법

### 1. 환경 준비
- 상위 폴더(`../`)에 `.venv`와 `.env`(`OPENAI_API_KEY`)가 이미 있으면 **추가 설정 없이 바로 실행**됩니다.
- 단독으로 실행할 경우 `.env.example`을 `.env`로 복사해 API 키를 입력하고 `pip install -r requirements.txt`를 실행하세요.

### 2. 서버 실행 & 종료
* **Windows:**
  * `start_server.bat` 더블클릭 → 서버 시작 + 브라우저(`http://localhost:8000`) 자동 실행
  * `stop_server.bat` 더블클릭 → 포트 8000 서버 종료
* **Linux / Mac:**
  * `./start_server.sh` (실행) / `./stop_server.sh` (종료)

### 3. 접속 주소
* **시연 대시보드:** http://localhost:8000
* **API 문서 (Swagger):** http://localhost:8000/docs
