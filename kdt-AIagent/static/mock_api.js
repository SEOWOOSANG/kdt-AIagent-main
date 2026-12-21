/**
 * mock_api.js — 더미 데이터 & 비동기 API 계층
 * ------------------------------------------------------------------
 * - app.js는 이 파일의 window.MockAPI 함수만 호출합니다.
 * - 백엔드(FastAPI)가 준비되면 USE_REAL_BACKEND = true 로 바꾸면
 *   같은 함수가 실제 /api/* 엔드포인트를 fetch 합니다. (반환 JSON 구조 동일)
 *
 *   getDashboardStatus()            → GET    /api/cards
 *   recommendPayment({merchant,amount}) → POST /api/recommend
 *   recordPaymentAlert({raw_alert_text}) → POST /api/notify
 *   generateMonthlyReport()         → GET    /api/report/monthly
 *   ── 명세 외 보조 함수 ──
 *   getCardTransactions(cardId)     → GET    /api/cards/{id}/transactions
 *   listCardPdfs()                  → GET    /api/pdfs          (카드 상품 DB = 약관 학습이 끝난 카드 목록)
 *   addUserCard({pdf_id})           → POST   /api/cards         (폰 [내 카드] 탭에서 등록)
 *   deleteUserCard(id)              → DELETE /api/cards/{id}    (폰 [내 카드] 탭에서 해제)
 *   resetDemo()                     → POST   /api/demo/reset
 *   ── 운영자용 (화면에서는 호출하지 않음: 약관 PDF는 서비스가 미리 학습) ──
 *   uploadCardPdf(file)             → POST   /api/upload-pdf   (multipart, field: file)
 *   deleteCardPdf(id)               → DELETE /api/pdfs/{id}
 *
 * 명세 대비 추가 필드(선택, 없어도 UI 동작):
 *   cards[].card_type           "주로 쓰는 카드" 등 라벨
 *   recommend.is_performance_counted  1순위 카드 결제 시 실적 인정 여부
 *   pdfs[].issuer/color/annual_fee  카드 상품 목록에서 카드 그래픽 표시용
 *   transactions[].card_id      카드별 내역 필터용
 */
(function (global) {
  'use strict';

  const USE_REAL_BACKEND = true;
  const API_BASE = '/api';

  const LATENCY = { cards: 300, recommend: 1700, notify: 1000, report: 1500, upload: 2200, pdfs: 200 };

  // ---------------------------------------------------------------- utils
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms + Math.random() * 150));
  const clone = (o) => JSON.parse(JSON.stringify(o));
  const won = (n) => `${Math.round(n).toLocaleString('ko-KR')}원`;
  const pad = (n) => String(n).padStart(2, '0');
  const floor10 = (n) => Math.floor(n / 10) * 10;
  // 한국어 조사: 받침 유무에 따라 은/는, 으로/로 선택
  function hasBatchim(word) {
    const ch = String(word).trim().slice(-1);
    const code = ch.charCodeAt(0);
    if (code >= 0xac00 && code <= 0xd7a3) return (code - 0xac00) % 28 !== 0;
    if (/[0136789]/.test(ch)) return true;
    return /[lmnr]/i.test(ch);
  }
  const eunNeun = (w) => `${w}${hasBatchim(w) ? '은' : '는'}`;
  const euroRo = (w) => {
    const ch = String(w).trim().slice(-1);
    const code = ch.charCodeAt(0);
    const jong = code >= 0xac00 && code <= 0xd7a3 ? (code - 0xac00) % 28 : -1;
    return `${w}${hasBatchim(w) && jong !== 8 ? '으로' : '로'}`;
  };

  async function http(method, path, body, isForm) {
    const res = await fetch(API_BASE + path, {
      method,
      headers: isForm || !body ? undefined : { 'Content-Type': 'application/json' },
      body: isForm ? body : body ? JSON.stringify(body) : undefined,
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.detail || `HTTP ${res.status}`);
    }
    return res.json();
  }

  // ---------------------------------------------------------------- 약관 규칙 (Chroma에서 검색될 내용의 더미)
  const MONTH = '2026-12';
  const DEMO_DATE = { m: 12, d: 18 };

  const CATEGORY_KEYWORDS = [
    ['카페', ['스타벅스', '투썸', '이디야', '메가커피', '빽다방', '폴바셋', '커피', '카페']],
    ['배달', ['배달의민족', '배민', '요기요', '쿠팡이츠']],
    ['편의점', ['GS25', 'CU', '세븐일레븐', '이마트24', '편의점']],
    ['세금', ['국세청', '지방세', '위택스', '홈택스', '세금']],
    ['공과금', ['한국전력', '한전', '도시가스', '수도', '통신요금', '관리비']],
    ['교통', ['지하철', '버스', '택시', '티머니', '코레일']],
  ];

  function categorize(merchant) {
    const m = merchant.replace(/\s/g, '').toUpperCase();
    for (const [cat, keys] of CATEGORY_KEYWORDS) {
      if (keys.some((k) => m.includes(k.toUpperCase()))) return cat;
    }
    return '기타';
  }

  // 카드 상품 DB의 할인 규칙 (key = pdf_id). 백엔드에서는 pdfs.rules_json 에 해당
  const RULES = {
    pdf_1: {
      issuer_keys: ['신한'],
      perf_excluded: [],
      rules: { 편의점: { rate: 10 }, 공과금: { rate: 10 }, 카페: { rate: 10 } },
      terms: {
        편의점: { page: 3, text: 'GS25·CU·세븐일레븐 등 편의점 업종 10% 결제일 할인 (전월 이용실적 30만원 이상 시, 월 통합 할인한도 20,000원)' },
        공과금: { page: 3, text: '전기요금·도시가스·통신요금 자동납부 10% 결제일 할인 (월 통합 할인한도 내 적용)' },
        카페: { page: 4, text: '커피전문점(스타벅스·투썸플레이스·이디야 등) 10% 결제일 할인, 할인 적용 금액도 전월 이용실적에 포함' },
        세금: { page: 6, text: '국세·지방세 납부 금액은 할인 대상에서 제외되나, 전월 이용실적 산정에는 포함됩니다.' },
      },
    },
    pdf_2: {
      issuer_keys: ['현대'],
      perf_excluded: ['세금'],
      rules: { 카페: { rate: 15, min: 10000, counted: false }, 배달: { rate: 5, counted: false } },
      terms: {
        카페: { page: 4, text: '스타벅스·투썸플레이스 등 커피전문점 15% 청구할인 (건당 1만원 이상, 월 통합 한도 15,000원)' },
        배달: { page: 4, text: '배달의민족·요기요·쿠팡이츠 5% 청구할인 (월 통합 한도 15,000원 내)' },
        _exclusion: { page: 7, text: '할인 혜택을 받은 이용금액은 전월 이용실적 산정에서 제외됩니다. 국세·지방세, 상품권 구매액은 할인 및 실적 제외.' },
      },
    },
    pdf_3: {
      issuer_keys: ['삼성'],
      perf_excluded: ['세금'],
      rules: { 카페: { rate: 50, only: ['스타벅스'], cap: 2000 }, 배달: { rate: 10, min: 15000 }, 교통: { rate: 10 } },
      terms: {
        카페: { page: 2, text: '스타벅스 50% 결제일 할인 (월 최대 2,000원, 사이렌오더 포함)' },
        배달: { page: 3, text: '배달앱(배달의민족·요기요·쿠팡이츠) 10% 결제일 할인 (건당 15,000원 이상, 월 통합 한도 10,000원)' },
        교통: { page: 3, text: '버스·지하철 대중교통 10% 결제일 할인 (월 통합 한도 내)' },
        _exclusion: { page: 6, text: '국세·지방세, 아파트관리비, 대학등록금 납부는 할인 및 전월 이용실적 산정에서 제외됩니다.' },
      },
    },
    pdf_4: {
      issuer_keys: ['KB', '국민'],
      perf_excluded: ['세금'],
      rules: { 카페: { rate: 20, cap: 5000 }, 편의점: { rate: 5 } },
      terms: {
        카페: { page: 2, text: '커피전문점(스타벅스·투썸플레이스·이디야 등) 20% 결제일 할인 (월 최대 5,000원)' },
        편의점: { page: 3, text: 'GS25·CU·세븐일레븐 5% 결제일 할인 (월 통합 할인한도 15,000원 내)' },
        _exclusion: { page: 5, text: '국세·지방세, 상품권 구매액은 할인 및 전월 이용실적 산정에서 제외됩니다.' },
      },
    },
    pdf_5: {
      issuer_keys: ['롯데'],
      perf_excluded: ['세금'],
      rules: { 공과금: { rate: 10 }, 배달: { rate: 7 }, 편의점: { rate: 5 } },
      terms: {
        공과금: { page: 3, text: '전기·가스·통신요금 등 생활요금 자동납부 10% 결제일 할인 (월 통합 할인한도 30,000원)' },
        배달: { page: 3, text: '배달의민족·요기요·쿠팡이츠 7% 결제일 할인 (월 통합 할인한도 내)' },
        편의점: { page: 4, text: '편의점 업종 5% 결제일 할인 (월 통합 할인한도 내)' },
        _exclusion: { page: 6, text: '국세·지방세, 상품권, 선불카드 충전 금액은 할인 및 전월 이용실적에서 제외됩니다.' },
      },
    },
    pdf_6: {
      issuer_keys: ['우리'],
      perf_excluded: ['세금'],
      rules: { 교통: { rate: 10 }, 편의점: { rate: 10 }, 배달: { rate: 10, min: 10000 } },
      terms: {
        교통: { page: 2, text: '버스·지하철·택시 대중교통 10% 청구할인 (월 통합 할인한도 12,000원)' },
        편의점: { page: 2, text: '편의점 업종 10% 청구할인 (월 통합 할인한도 내)' },
        배달: { page: 3, text: '배달앱 10% 청구할인 (건당 10,000원 이상, 월 통합 할인한도 내)' },
        _exclusion: { page: 5, text: '국세·지방세, 아파트관리비 납부는 할인 및 전월 이용실적에서 제외됩니다.' },
      },
    },
  };

  // 카드 상품 DB (pdfs 테이블). 사용자는 여기서 골라 [내 카드]에 등록합니다.
  const PRODUCTS = {
    pdf_1: { card_name: '신한 Mr.Life', issuer: '신한', color: '#1E40AF', annual_fee: 15000, target_spending: 300000, max_discount: 20000,
      main_benefits: ['편의점 10%', '공과금 10%', '카페 10%'], extracted_tags: ['편의점 10%', '공과금 10%', '카페 10%', '전월실적 30만'],
      filename: 'shinhan_mr_life_terms.pdf', uploaded_at: '2026-12-01', chunks: 42 },
    pdf_2: { card_name: '현대카드 M BOOST', issuer: '현대', color: '#111827', annual_fee: 20000, target_spending: 500000, max_discount: 15000,
      main_benefits: ['커피전문점 15%', '배달앱 5%', '전월실적 50만'], extracted_tags: ['커피전문점 15%', '배달앱 5%', '할인 건 실적 제외', '전월실적 50만'],
      filename: 'hyundai_m_boost_terms.pdf', uploaded_at: '2026-12-01', chunks: 37 },
    pdf_3: { card_name: '삼성 taptap O', issuer: '삼성', color: '#0E7490', annual_fee: 10000, target_spending: 300000, max_discount: 10000,
      main_benefits: ['스타벅스 50%', '배달앱 10%', '대중교통 10%'], extracted_tags: ['스타벅스 50%', '배달앱 10%', '대중교통 10%', '전월실적 30만'],
      filename: 'samsung_taptap_o_terms.pdf', uploaded_at: '2026-12-03', chunks: 29 },
    pdf_4: { card_name: 'KB국민 청춘대로 톡톡카드', issuer: 'KB국민', color: '#A47A0F', annual_fee: 10000, target_spending: 300000, max_discount: 15000,
      main_benefits: ['카페 20%', '편의점 5%', '전월실적 30만'], extracted_tags: ['카페 20%', '편의점 5%', '전월실적 30만'],
      filename: 'kb_youth_talktalk_terms.pdf', uploaded_at: '2026-12-05', chunks: 31 },
    pdf_5: { card_name: '롯데 LOCA 365', issuer: '롯데', color: '#C8102E', annual_fee: 20000, target_spending: 400000, max_discount: 30000,
      main_benefits: ['생활요금 10%', '배달앱 7%', '편의점 5%'], extracted_tags: ['생활요금 10%', '배달앱 7%', '편의점 5%', '전월실적 40만'],
      filename: 'lotte_loca365_terms.pdf', uploaded_at: '2026-12-05', chunks: 35 },
    pdf_6: { card_name: '우리 카드의정석 EVERY', issuer: '우리', color: '#0067AC', annual_fee: 12000, target_spending: 300000, max_discount: 12000,
      main_benefits: ['대중교통 10%', '편의점 10%', '배달앱 10%'], extracted_tags: ['대중교통 10%', '편의점 10%', '배달앱 10%', '전월실적 30만'],
      filename: 'woori_every_terms.pdf', uploaded_at: '2026-12-06', chunks: 26 },
  };

  // ---------------------------------------------------------------- 상태 (SQLite의 더미)
  // 카드별 실적·할인·지출은 저장하지 않고 transactions 에서 매번 집계합니다. (DB와 같은 방식)
  const CARD_NAMES = { card_1: '신한 Mr.Life', card_2: '현대카드 M BOOST', card_3: '삼성 taptap O' };

  // [timestamp, card_id, merchant, category, amount, discount, 실적인정]
  const SEED_TX = [
    ['2026-12-18 09:15', 'card_1', 'GS25', '편의점', 6500, 650, true],
    ['2026-12-17 12:30', 'card_2', '스타벅스', '카페', 13500, 2020, false],
    ['2026-12-17 08:40', 'card_3', '지하철', '교통', 4000, 400, true],
    ['2026-12-16 08:05', 'card_1', '한국전력', '공과금', 54000, 5400, true],
    ['2026-12-15 19:20', 'card_2', '쿠팡', '기타', 89000, 0, true],
    ['2026-12-15 17:30', 'card_3', '코스트코', '기타', 90000, 0, true],
    ['2026-12-14 20:10', 'card_1', '배달의민족', '배달', 32000, 0, true],
    ['2026-12-13 13:00', 'card_2', '이디야커피', '카페', 11000, 1650, false],
    ['2026-12-12 18:45', 'card_3', '이마트', '기타', 67000, 0, true],
    ['2026-12-11 18:20', 'card_1', 'SKT 통신요금', '공과금', 45000, 4500, true],
    ['2026-12-10 14:00', 'card_2', 'SSG닷컴', '기타', 120000, 0, true],
    ['2026-12-09 22:10', 'card_1', 'CU', '편의점', 8000, 800, true],
    ['2026-12-09 12:10', 'card_3', '쿠팡', '기타', 50000, 0, true],
    ['2026-12-08 16:10', 'card_2', '투썸플레이스', '카페', 22000, 3300, false],
    ['2026-12-07 10:30', 'card_1', '메가커피', '카페', 6500, 650, true],
    ['2026-12-06 13:20', 'card_2', 'CU', '편의점', 18000, 0, true],
    ['2026-12-05 09:00', 'card_1', '도시가스', '공과금', 20000, 2000, true],
    ['2026-12-04 20:30', 'card_2', '요기요', '배달', 31600, 1580, false],
    ['2026-12-03 15:40', 'card_1', '올리브영', '기타', 80000, 0, true],
    ['2026-12-03 08:30', 'card_3', '스타벅스', '카페', 4000, 2000, true],
    ['2026-12-02 11:00', 'card_2', '스타벅스', '카페', 23000, 3450, false],
    ['2026-12-01 19:00', 'card_2', '무신사', '기타', 91000, 0, true],
  ];

  function seed() {
    return {
      cards: [
        { id: 'card_1', pdf_id: 'pdf_1', name: '신한 Mr.Life', card_type: '주로 쓰는 카드', color: '#1E40AF', annual_fee: 15000,
          target_spending: 300000, max_discount: 20000, main_benefits: ['편의점 10%', '공과금 10%', '카페 10%'] },
        { id: 'card_2', pdf_id: 'pdf_2', name: '현대카드 M BOOST', card_type: '혜택용 카드', color: '#111827', annual_fee: 20000,
          target_spending: 500000, max_discount: 15000, main_benefits: ['커피전문점 15%', '배달앱 5%', '전월실적 50만'] },
        { id: 'card_3', pdf_id: 'pdf_3', name: '삼성 taptap O', card_type: '서브 카드', color: '#0E7490', annual_fee: 10000,
          target_spending: 300000, max_discount: 10000, main_benefits: ['스타벅스 50%', '배달앱 10%', '대중교통 10%'] },
      ],
      transactions: SEED_TX.map(([timestamp, card_id, merchant, category, amount, discount, counted], i) => ({
        id: `tx_${SEED_TX.length - i}`, timestamp, card_id, card_name: CARD_NAMES[card_id], merchant, category,
        amount, discount, is_performance_counted: counted,
      })),
      // 놓친 혜택: Top 3 + 그 밖의 소액 건 합계(2,620원) = 9,200원
      missed_total: 9200,
      missed_cases: [
        { date: '2026-12-14', merchant: '배달의민족', amount: 32000, used_card: '신한 Mr.Life', better_card: '삼성 taptap O', missed_amount: 3200 },
        { date: '2026-12-06', merchant: 'CU', amount: 18000, used_card: '현대카드 M BOOST', better_card: '신한 Mr.Life', missed_amount: 1800 },
        { date: '2026-12-04', merchant: '요기요', amount: 31600, used_card: '현대카드 M BOOST', better_card: '삼성 taptap O', missed_amount: 1580 },
      ],
      pdfs: Object.entries(PRODUCTS).map(([id, p]) => ({
        id, card_name: p.card_name, issuer: p.issuer, color: p.color, annual_fee: p.annual_fee,
        filename: p.filename, uploaded_at: p.uploaded_at, extracted_tags: p.extracted_tags, chunks: p.chunks,
      })),
      seq: { tx: 100, card: 4, pdf: 7 },
    };
  }

  let state = seed();

  const sumOf = (list, key) => list.reduce((acc, t) => acc + t[key], 0);

  // 카드 + 이번 달 집계값 (current_spending: 실적 인정분, used_discount: 받은 할인, total_spent: 전체 결제액)
  function computeCards() {
    return state.cards.map((c) => {
      const txs = state.transactions.filter((t) => t.card_id === c.id);
      return {
        ...c,
        current_spending: sumOf(txs.filter((t) => t.is_performance_counted), 'amount'),
        used_discount: sumOf(txs, 'discount'),
        total_spent: sumOf(txs, 'amount'),
      };
    });
  }

  // 업종별 한도(예: 삼성 taptap O 스타벅스 월 2,000원) 사용액
  const subUsed = (cardId, category) =>
    sumOf(state.transactions.filter((t) => t.card_id === cardId && t.category === category), 'discount');

  function dashboardView() {
    const cards = computeCards();
    const total_spent = sumOf(state.transactions, 'amount');
    const total_benefit = sumOf(state.transactions, 'discount');
    return clone({
      summary: {
        month: MONTH,
        total_spent,
        total_benefit,
        picking_rate: total_spent ? Math.round((total_benefit / total_spent) * 10000) / 100 : 0,
      },
      cards: cards.map(({ total_spent: _t, pdf_id: _p, ...c }) => c),
      recent_transactions: state.transactions.slice(0, 10),
    });
  }

  // 한 카드로 결제했을 때 약관상 할인/실적 결과 계산
  function evaluate(card, merchant, category, amount) {
    const meta = RULES[card.pdf_id] || { rules: {}, perf_excluded: [], terms: {} };
    const rule = meta.rules[category];
    const remaining = Math.max(0, card.max_discount - card.used_discount);
    let discount = 0;
    let counted = !meta.perf_excluded.includes(category);
    let cap = remaining;
    let note;

    if (rule) {
      if (rule.only && !rule.only.some((k) => merchant.includes(k))) {
        note = `${rule.only.join('·')} 한정 혜택 — 대상 가맹점 아님`;
      } else if (rule.min && amount < rule.min) {
        note = `건당 ${won(rule.min)} 이상 결제 시 적용 (조건 미달)`;
      } else {
        if (rule.cap != null) cap = Math.min(cap, rule.cap - subUsed(card.id, category));
        const raw = floor10((amount * rule.rate) / 100);
        if (cap <= 0) {
          note = rule.cap != null ? `이번 달 ${category} 할인 한도 소진` : '이번 달 통합 할인 한도 소진';
        } else {
          discount = Math.min(raw, cap);
          note = raw > cap
            ? `한도 부족으로 ${won(discount)}만 할인 (잔여 한도 ${won(cap)})`
            : `${rule.rate}% 할인 가능 (잔여 한도 ${won(cap)})`;
          if (rule.counted === false) counted = false;
        }
      }
    } else {
      note = category === '세금'
        ? `국세·지방세 할인 제외${counted ? ' · 실적은 인정' : ' · 실적도 제외'}`
        : `해당 가맹점 할인 혜택 없음${counted ? ' · 실적 인정' : ''}`;
    }
    return { card, rule, discount, counted, cap, note, rate: amount ? (discount / amount) * 100 : 0 };
  }

  function ragSourcesFor(category, evals) {
    const out = [];
    evals.forEach((e) => {
      const terms = RULES[e.card.pdf_id]?.terms || {};
      if (terms[category]) out.push({ card_name: e.card.name, page: terms[category].page, snippet: terms[category].text });
      if (terms._exclusion && (!e.counted || category === '세금')) {
        out.push({ card_name: e.card.name, page: terms._exclusion.page, snippet: terms._exclusion.text });
      }
    });
    return out;
  }

  // ---------------------------------------------------------------- 1) GET /api/cards
  async function getDashboardStatus() {
    if (USE_REAL_BACKEND) return http('GET', '/cards');
    await sleep(LATENCY.cards);
    return dashboardView();
  }

  // ---------------------------------------------------------------- 1-2) GET /api/cards/{id}/transactions  (명세 외 추가)
  async function getCardTransactions(cardId) {
    if (USE_REAL_BACKEND) return http('GET', `/cards/${encodeURIComponent(cardId)}/transactions`);
    await sleep(LATENCY.pdfs);
    const card = computeCards().find((c) => c.id === cardId);
    if (!card) throw new Error('해당 카드를 찾을 수 없어요.');
    const txs = state.transactions.filter((t) => t.card_id === cardId);
    return clone({
      card_id: card.id,
      card_name: card.name,
      month: MONTH,
      counted_total: card.current_spending,
      excluded_total: card.total_spent - card.current_spending,
      discount_total: card.used_discount,
      transaction_count: txs.length,
      transactions: txs,
    });
  }

  // ---------------------------------------------------------------- 2) POST /api/recommend
  async function recommendPayment({ merchant, amount }) {
    if (USE_REAL_BACKEND) return http('POST', '/recommend', { merchant, amount });
    await sleep(LATENCY.recommend);

    merchant = String(merchant).trim();
    amount = Number(amount);
    const category = categorize(merchant);
    if (!state.cards.length) throw new Error('등록된 카드가 없어요. [내 카드] 탭에서 먼저 카드를 등록해 주세요.');
    const evals = computeCards().map((c) => evaluate(c, merchant, category, amount));

    const sorted = [...evals].sort((a, b) =>
      b.discount - a.discount ||
      Number(b.counted) - Number(a.counted) ||
      (b.card.target_spending - b.card.current_spending) - (a.card.target_spending - a.card.current_spending));
    const best = sorted[0];
    const c = best.card;
    const gapBefore = Math.max(0, c.target_spending - c.current_spending);
    const remainingAfter = Math.max(0, gapBefore - (best.counted ? amount : 0));

    let reason;
    if (best.discount > 0) {
      reason = `${eunNeun(merchant)} 약관상 '${category}' 업종으로 ${best.rule.rate}% 할인 대상이며, 이번 달 잔여 할인 한도(${won(best.cap)}) 안에서 전액 할인됩니다.`;
      if (best.discount < floor10((amount * best.rule.rate) / 100)) {
        reason = `${eunNeun(merchant)} ${best.rule.rate}% 할인 대상이지만 잔여 한도가 ${won(best.cap)}뿐이라 일부만 할인됩니다. 그래도 보유 카드 중 가장 큰 혜택입니다.`;
      }
    } else if (best.counted) {
      reason = `보유 카드 모두 '${category}' 할인 대상이 아닙니다. 대신 ${eunNeun(c.name)} 실적으로 인정되어 이번 달 실적 달성(${won(gapBefore)} 남음)에 도움이 됩니다.`;
    } else {
      reason = `보유 카드 모두 할인·실적 인정 대상이 아닙니다. 어떤 카드로 결제해도 혜택 차이가 없습니다.`;
    }

    const warnings = [];
    if (category === '세금') warnings.push('국세·지방세 납부는 보유 카드 전체에서 할인 제외 대상입니다.');
    if (best.discount > 0 && !best.counted) warnings.push('할인 적용 건은 전월 실적 산정에서 제외됩니다.');
    if (best.rule?.min) warnings.push(`건당 ${won(best.rule.min)} 이상 결제 시 적용됩니다.`);
    if (best.rule?.only) warnings.push(`${best.rule.only.join('·')} 매장에서만 적용됩니다.`);
    if (best.discount > 0) {
      const left = c.max_discount - c.used_discount - best.discount;
      if (left < 3000) warnings.push(`결제 후 이번 달 잔여 할인 한도가 ${euroRo(won(Math.max(0, left)))} 줄어듭니다.`);
    }

    const rag = ragSourcesFor(category, sorted); // 1순위 카드 근거가 먼저 오도록

    return clone({
      best_card_id: c.id,
      best_card_name: c.name,
      best_card_color: c.color,
      expected_discount: best.discount,
      discount_rate: Math.round(best.rate * 10) / 10,
      reason,
      warnings,
      remaining_target_after_payment: remainingAfter,
      is_performance_counted: best.counted,
      alternatives: sorted.slice(1).map((e) => ({ card_name: e.card.name, expected_discount: e.discount, note: e.note })),
      agent_trace: [
        { step: 'Chroma RAG', detail: `보유 카드 ${state.cards.length}종 약관에서 '${merchant}/${category}' 관련 조항 ${rag.length}건 검색` },
        { step: 'SQLite Tool', detail: `카드별 이번 달 누적 실적 및 잔여 할인 한도 조회 (${state.cards.length}건)` },
        { step: 'Pydantic Output', detail: `최적 결제 추천 리포트 생성 완료 — 1순위 ${c.name}` },
      ],
      rag_sources: rag,
    });
  }

  // ---------------------------------------------------------------- 3) POST /api/notify
  function parseAlert(raw) {
    const text = String(raw).replace(/\s+/g, ' ').trim();
    if (!state.cards.length) throw new Error('등록된 카드가 없어요. [내 카드] 탭에서 먼저 카드를 등록해 주세요.');
    const card = state.cards.find((c) => (RULES[c.pdf_id]?.issuer_keys || []).some((k) => text.includes(k)));
    if (!card) throw new Error(`알림에서 내 카드의 카드사를 찾지 못했어요. (${state.cards.map((c) => PRODUCTS[c.pdf_id]?.issuer || c.name).join(' / ')})`);
    const amtM = text.match(/([\d,]{3,})\s*원/);
    if (!amtM) throw new Error('승인 금액을 찾지 못했어요.');
    const amount = parseInt(amtM[1].replace(/,/g, ''), 10);

    const dateM = text.match(/(\d{1,2})\/(\d{1,2})/);
    const timeM = text.match(/(\d{1,2}):(\d{2})/);
    const now = new Date();
    const mm = dateM ? +dateM[1] : DEMO_DATE.m;
    const dd = dateM ? +dateM[2] : DEMO_DATE.d;
    const hh = timeM ? +timeM[1] : now.getHours();
    const mi = timeM ? timeM[2] : pad(now.getMinutes());

    const merchant = text
      .replace(/\[[^\]]*\]/g, ' ')
      .replace(/\d{1,2}\/\d{1,2}/g, ' ')
      .replace(/\d{1,2}:\d{2}/g, ' ')
      .replace(/[\d,]+\s*원/g, ' ')
      .replace(/(신한|현대|삼성)(카드)?/g, ' ')
      .replace(/(일시불|\d+\s*개월|할부|승인|체크|신용|누적\S*)/g, ' ')
      .replace(/\s+/g, ' ')
      .trim();
    if (!merchant) throw new Error('가맹점명을 찾지 못했어요.');

    return { card, amount, merchant, timestamp: `${MONTH.slice(0, 4)}-${pad(mm)}-${pad(dd)} ${pad(hh)}:${mi}`, date: `${MONTH.slice(0, 4)}-${pad(mm)}-${pad(dd)}` };
  }

  async function recordPaymentAlert({ raw_alert_text }) {
    if (USE_REAL_BACKEND) return http('POST', '/notify', { raw_alert_text });
    await sleep(LATENCY.notify);

    const p = parseAlert(raw_alert_text);
    const category = categorize(p.merchant);
    const cards = computeCards();
    const card = cards.find((c) => c.id === p.card.id);
    const e = evaluate(card, p.merchant, category, p.amount);

    // 최적 카드 대비 놓친 혜택 계산 (DB 반영 전 상태로 평가)
    const bestAlt = cards
      .map((c) => evaluate(c, p.merchant, category, p.amount))
      .sort((a, b) => b.discount - a.discount)[0];

    // --- DB 반영 (실적·한도는 transactions 집계로 자동 갱신)
    state.transactions.unshift({
      id: `tx_${state.seq.tx++}`, timestamp: p.timestamp, card_id: card.id, card_name: card.name, merchant: p.merchant,
      category, amount: p.amount, discount: e.discount, is_performance_counted: e.counted,
    });

    let note;
    if (e.discount > 0 && !e.counted) note = `약관 기준 할인 적용 건으로 실적 산정 제외, 할인 한도 ${won(e.discount)} 차감`;
    else if (e.discount > 0) note = `실적 ${won(p.amount)} 인정 · 할인 한도 ${won(e.discount)} 차감`;
    else if (e.counted) note = `할인 대상 아님 (${e.note.split(' · ')[0]}) · 실적 ${won(p.amount)} 인정`;
    else note = '할인 및 실적 산정 제외 대상';

    if (bestAlt.card.id !== card.id && bestAlt.discount > e.discount) {
      const diff = bestAlt.discount - e.discount;
      state.missed_total += diff;
      state.missed_cases.unshift({ date: p.date, merchant: p.merchant, amount: p.amount, used_card: card.name, better_card: bestAlt.card.name, missed_amount: diff });
      note += ` · ${euroRo(bestAlt.card.name)} 결제했다면 ${won(diff)} 추가 할인 가능`;
    }

    return clone({
      parsed: {
        card_id: card.id, card_name: card.name, merchant: p.merchant, category, amount: p.amount,
        applied_discount: e.discount, is_performance_counted: e.counted, note,
      },
      updated_dashboard: dashboardView(),
    });
  }

  // ---------------------------------------------------------------- 4) GET /api/report/monthly
  async function generateMonthlyReport() {
    if (USE_REAL_BACKEND) return http('GET', '/report/monthly');
    await sleep(LATENCY.report);

    const cards = computeCards();
    const diagnostics = cards.map((c) => {
      const picking = c.total_spent ? (c.used_discount / c.total_spent) * 100 : 0;
      const gap = Math.max(0, c.target_spending - c.current_spending);
      const achieved = c.current_spending / c.target_spending;
      let status, comment;
      if (c.total_spent === 0) {
        status = '실적 주의';
        comment = `이번 달 아직 결제가 없어요. 실적 ${Math.round(c.target_spending / 10000)}만원을 채워야 다음 달 혜택을 받을 수 있습니다.`;
      } else if (picking < 1.5) {
        status = '해지·교체 검토';
        comment = `피킹률 ${picking.toFixed(1)}%로 낮습니다. 주력 혜택(${c.main_benefits[0]}) 한도가 작아 연회비 대비 효용이 떨어집니다.`;
      } else if (achieved >= 0.8 && c.used_discount * 12 >= c.annual_fee) {
        status = '본전 달성';
        comment = gap > 0
          ? `실적 ${Math.round(c.target_spending / 10000)}만원까지 ${won(gap)}만 더 쓰면 다음 달 혜택이 유지됩니다.`
          : '이번 달 실적을 달성했습니다. 남은 결제는 다른 카드로 분산하세요.';
      } else {
        status = '실적 주의';
        comment = `전월 실적 ${Math.round(c.target_spending / 10000)}만원까지 ${won(gap)} 부족합니다. 할인 적용 건은 실적에서 빠지니 주의하세요.`;
      }
      return { card_name: c.name, spent: c.total_spent, benefit: c.used_discount, annual_fee: c.annual_fee, picking_rate: Math.round(picking * 10) / 10, status, comment };
    });

    const shinhan = cards.find((c) => c.pdf_id === 'pdf_1');
    const gap = shinhan ? Math.max(0, shinhan.target_spending - shinhan.current_spending) : 0;
    // 제휴 추천 카드는 아직 등록하지 않은 상품 중에서 고릅니다.
    const owned = new Set(cards.map((c) => c.pdf_id));
    const bmId = ['pdf_4', 'pdf_5', 'pdf_6'].find((id) => !owned.has(id));
    const BM = {
      pdf_4: { expected_extra_yearly_benefit: 168000, reason: '최근 3개월 카페·간편결제 소비 패턴 기준 연 최대 16.8만원 추가 혜택 예상' },
      pdf_5: { expected_extra_yearly_benefit: 132000, reason: '공과금·배달 자동결제 비중 기준 연 최대 13.2만원 추가 혜택 예상' },
      pdf_6: { expected_extra_yearly_benefit: 96000, reason: '대중교통·편의점 소비 패턴 기준 연 최대 9.6만원 추가 혜택 예상' },
    };

    return clone({
      month: MONTH,
      total_spent: sumOf(state.transactions, 'amount'),
      total_benefit_received: sumOf(state.transactions, 'discount'),
      missed_benefit_amount: state.missed_total,
      card_diagnostics: diagnostics,
      missed_cases: [...state.missed_cases].sort((a, b) => b.missed_amount - a.missed_amount).slice(0, 3),
      ai_strategy_summary: !cards.length
        ? '등록된 카드가 없습니다. [내 카드] 탭에서 사용 중인 카드를 등록하면 맞춤 전략을 알려드릴게요.'
        : gap > 0
        ? `카페·편의점·배달 지출 비중이 높습니다. 연말까지 신한 Mr.Life 실적 ${(gap / 10000).toFixed(1)}만원을 먼저 채우고, 커피는 현대카드 M BOOST(15%), 배달은 삼성 taptap O(10%)로 나눠 결제하면 월 약 9천원을 더 아낄 수 있습니다.`
        : '신한 Mr.Life 실적을 달성했습니다. 남은 결제는 커피는 현대카드 M BOOST, 배달은 삼성 taptap O로 분산해 한도를 끝까지 활용하세요.',
      bm_recommended_card: { card_name: PRODUCTS[bmId || 'pdf_4'].card_name, ...BM[bmId || 'pdf_4'] },
    });
  }

  // ---------------------------------------------------------------- 5) POST /api/upload-pdf
  const PDF_GUESS = [
    { keys: ['kb', '국민', 'talk', '톡톡'], card_name: 'KB국민 청춘대로 톡톡카드', tags: ['카페 20%', '간편결제 10%', '통신비 5천원', '전월실적 30만'] },
    { keys: ['lotte', '롯데', 'loca'], card_name: '롯데 LOCA 365', tags: ['생활요금 10%', '쇼핑 5%', '전월실적 40만'] },
    { keys: ['woori', '우리'], card_name: '우리 카드의정석 EVERY', tags: ['온라인쇼핑 7%', '배달앱 10%', '전월실적 30만'] },
    { keys: ['samsung', '삼성', 'taptap'], card_name: '삼성 taptap O', tags: ['스타벅스 50%', '대중교통 10%', '전월실적 30만'] },
  ];

  async function uploadCardPdf(file) {
    if (USE_REAL_BACKEND) {
      const fd = new FormData();
      fd.append('file', file);
      return http('POST', '/upload-pdf', fd, true);
    }
    await sleep(LATENCY.upload);
    const name = (file && file.name) || 'card_terms.pdf';
    const lower = name.toLowerCase();
    const guess = PDF_GUESS.find((g) => g.keys.some((k) => lower.includes(k)));
    const res = {
      card_id: `card_${state.seq.card++}`,
      card_name: guess ? guess.card_name : name.replace(/\.pdf$/i, '').replace(/[_-]+/g, ' '),
      filename: name,
      uploaded_at: `${MONTH}-${pad(DEMO_DATE.d)}`,
      extracted_tags: guess ? guess.tags : ['할인 조건 추출됨', '전월실적 확인 필요'],
    };
    state.pdfs.unshift({ id: `pdf_${state.seq.pdf++}`, chunks: 20 + Math.floor(Math.random() * 25), ...res });
    return clone(res);
  }

  // ---------------------------------------------------------------- 보조
  async function listCardPdfs() {
    if (USE_REAL_BACKEND) return http('GET', '/pdfs');
    await sleep(LATENCY.pdfs);
    return clone(state.pdfs);
  }

  async function deleteCardPdf(id) {
    if (USE_REAL_BACKEND) return http('DELETE', `/pdfs/${encodeURIComponent(id)}`);
    await sleep(LATENCY.pdfs);
    state.pdfs = state.pdfs.filter((p) => p.id !== id);
    return { ok: true, id };
  }

  async function resetDemo() {
    if (USE_REAL_BACKEND) return http('POST', '/demo/reset');
    await sleep(200);
    state = seed();
    return { ok: true };
  }

  async function addUserCard(payload) {
    if (USE_REAL_BACKEND) return http('POST', '/cards', payload);
    await sleep(LATENCY.pdfs + 300);
    const pdf = state.pdfs.find((p) => p.id === payload.pdf_id);
    if (!pdf) throw new Error('선택한 카드를 카드 상품 DB에서 찾을 수 없어요.');
    if (state.cards.some((c) => c.pdf_id === pdf.id)) throw new Error(`'${pdf.card_name}' 카드는 이미 내 보유 카드에 추가되어 있어요.`);
    const prod = PRODUCTS[pdf.id] || {};
    const card = {
      id: `card_${state.seq.card++}`, pdf_id: pdf.id, name: pdf.card_name, card_type: '새로 등록한 카드',
      color: pdf.color || '#334155', annual_fee: pdf.annual_fee || 0,
      target_spending: prod.target_spending || 300000, max_discount: prod.max_discount || 0,
      main_benefits: prod.main_benefits || pdf.extracted_tags,
    };
    state.cards.push(card);
    return { id: card.id, pdf_id: pdf.id, name: card.name, has_pdf: true };
  }

  async function deleteUserCard(id) {
    if (USE_REAL_BACKEND) return http('DELETE', `/cards/${encodeURIComponent(id)}`);
    await sleep(LATENCY.pdfs);
    if (!state.cards.some((c) => c.id === id)) throw new Error('해당 보유 카드를 찾을 수 없어요.');
    state.cards = state.cards.filter((c) => c.id !== id);
    state.transactions = state.transactions.filter((t) => t.card_id !== id);
    return { ok: true, id };
  }

  global.MockAPI = {
    getDashboardStatus, getCardTransactions, addUserCard, deleteUserCard, recommendPayment, recordPaymentAlert, generateMonthlyReport, uploadCardPdf,
    listCardPdfs, deleteCardPdf, resetDemo,
    ENDPOINTS: {
      getDashboardStatus: 'GET /api/cards', addUserCard: 'POST /api/cards', deleteUserCard: 'DELETE /api/cards/{id}',
      getCardTransactions: 'GET /api/cards/{id}/transactions', recommendPayment: 'POST /api/recommend', recordPaymentAlert: 'POST /api/notify',
      generateMonthlyReport: 'GET /api/report/monthly', uploadCardPdf: 'POST /api/upload-pdf', listCardPdfs: 'GET /api/pdfs',
      deleteCardPdf: 'DELETE /api/pdfs/{id}', resetDemo: 'POST /api/demo/reset',
    },
  };
})(window);
