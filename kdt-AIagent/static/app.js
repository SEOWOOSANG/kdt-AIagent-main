/**
 * app.js — UI 렌더링 & 인터랙션
 * 데이터는 오직 window.MockAPI(mock_api.js)의 함수로만 가져옵니다.
 */
(() => {
  'use strict';

  const API = window.MockAPI;

  // ------------------------------------------------------------------ helpers
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => [...r.querySelectorAll(s)];
  const num = (n) => Math.round(n).toLocaleString('ko-KR');
  const won = (n) => `${num(n)}원`;
  const rewardText = (item) => item.reward ? num(item.reward) + item.reward_unit : '0원';
  const manwon = (n) => (n >= 10000 && n % 10000 === 0 ? `${n / 10000}만 원` : won(n));
  const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const pad = (n) => String(n).padStart(2, '0');

  function shade(hex, pct) {
    const h = hex.replace('#', '');
    const v = parseInt(h.length === 3 ? h.split('').map((c) => c + c).join('') : h, 16);
    const f = (c) => Math.round(Math.min(255, Math.max(0, c + (pct < 0 ? c : 255 - c) * (pct / 100))));
    return `rgb(${f(v >> 16)}, ${f((v >> 8) & 255)}, ${f(v & 255)})`;
  }
  const cardVars = (color) => `--c1:${color};--c2:${shade(color, color === '#111827' ? 30 : 38)}`;
  const issuerOf = (name) => String(name).split(' ')[0].replace(/카드$/, '');

  const CATEGORY_ICON = { 카페: '☕', 배달: '🛵', 편의점: '🏪', 세금: '🏛️', 공과금: '💡', 통신: '📱', 교통: '🚇', 쇼핑: '🛍️', 마트: '🛒', 주유: '⛽', 구독: '📺', 영화: '🎬', 기타: '💳' };

  const PRESETS = [
    { merchant: '스타벅스', amount: 12000, icon: '☕' },
    { merchant: '배달의민족', amount: 28000, icon: '🛵' },
    { merchant: 'GS25', amount: 4500, icon: '🏪' },
    { merchant: '국세청', amount: 50000, icon: '🏛️', tag: '제외 테스트' },
  ];
  // 카드별 승인 문자 예시. 지갑에 등록된 카드의 것만 화면에 나온다 (match: 카드 이름)
  const ALERT_SAMPLES = [
    { match: /BC바로|페이북/, issuer: 'BC카드', merchant: '무신사', amount: 50000, time: '14:20', tag: '패션몰 한도 확인' },
    { match: /^LOCA 365$/, issuer: '롯데카드', merchant: '배달의민족', amount: 22000, time: '19:05', tag: '배달앱 10%' },
    { match: /현대카드 M/, issuer: '현대카드', merchant: '스타벅스', amount: 12000, time: '14:20', tag: '실적 구간 확인' },
    { match: /현대카드 M/, issuer: '현대카드', merchant: '요기요', amount: 22000, time: '18:30', tag: '놓친 혜택 발생' },
    { match: /taptap O/, issuer: '삼성카드', merchant: '배달의민족', amount: 28000, time: '19:05', tag: '최적 결제' },
    { match: /Mr\.Life/, issuer: '신한카드', merchant: '요기요', amount: 25000, time: '18:30', tag: '놓친 혜택 발생' },
  ];

  const S = { dashboard: null, pdfs: [], rec: null, busy: false, reportShown: false, selectedCard: null };

  // ------------------------------------------------------------------ API 호출 래퍼 (헤더에 엔드포인트 로그 표시)
  async function call(fnName, ...args) {
    const log = $('#apiLog');
    const txt = $('#apiLogText');
    const ep = API.ENDPOINTS[fnName] || fnName;
    log.classList.add('busy');
    txt.textContent = `${ep} …`;
    const t0 = performance.now();
    try {
      const res = await API[fnName](...args);
      txt.textContent = `${ep} · 200 · ${num(performance.now() - t0)}ms`;
      return res;
    } catch (e) {
      txt.textContent = `${ep} · 오류`;
      throw e;
    } finally {
      log.classList.remove('busy');
    }
  }

  // ------------------------------------------------------------------ 폰 스케일 (어떤 해상도에서도 폰 전체가 보이도록)
  function fitPhone() {
    const slot = $('#phoneSlot');
    const avail = window.innerHeight - 70;
    const scale = Math.min(1, avail / 844);
    $('#phone').style.transform = `scale(${scale})`;
    slot.style.width = `${390 * scale}px`;
    slot.style.height = `${844 * scale}px`;
  }

  function tickClock() {
    const d = new Date();
    $('#clock').textContent = `${d.getHours()}:${pad(d.getMinutes())}`;
  }

  // ------------------------------------------------------------------ 탭 전환
  function setMobileTab(name) {
    $('#mTabs').dataset.active = name;
    $$('.seg-btn').forEach((b) => b.classList.toggle('active', b.dataset.mtab === name));
    $$('.m-view').forEach((v) => v.classList.toggle('active', v.id === `mv-${name}`));
    $('#mBody').scrollTop = 0;
  }

  function setDashTab(name, { ping = false } = {}) {
    $$('.d-tab').forEach((t) => {
      const on = t.dataset.tab === name;
      t.classList.toggle('active', on);
      if (on) {
        t.querySelector('.new-dot')?.remove();
        if (ping) { t.classList.remove('ping'); void t.offsetWidth; t.classList.add('ping'); }
      }
    });
    $$('.pane').forEach((p) => p.classList.toggle('active', p.id === `pane-${name}`));
    $('#dContent').scrollTop = 0;
  }

  function markTabNew(name) {
    const t = $(`.d-tab[data-tab="${name}"]`);
    if (t && !t.classList.contains('active') && !t.querySelector('.new-dot')) {
      t.insertAdjacentHTML('beforeend', '<span class="new-dot"></span>');
    }
  }

  // ------------------------------------------------------------------ 숫자 카운트업
  function animateNumber(el, to, fmt = num, dur = 900) {
    const from = parseFloat(el.dataset.v || '0');
    el.dataset.v = to;
    if (from === to) { el.textContent = fmt(to); return; }
    const t0 = performance.now();
    const step = (t) => {
      const p = Math.min(1, (t - t0) / dur);
      const e = 1 - Math.pow(1 - p, 3);
      el.textContent = fmt(from + (to - from) * e);
      if (p < 1) requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
  }

  // ================================================================== 탭 1. 실적·한도 현황
  function renderDashboard(d, opts = {}) {
    S.dashboard = d;
    const [y, m] = d.summary.month.split('-');
    $('#kpiMonth').textContent = `${y}년 ${+m}월`;
    animateNumber($('#kpiSpent'), d.summary.total_spent);
    animateNumber($('#kpiBenefit'), d.summary.total_benefit);
    animateNumber($('#kpiRate'), d.summary.picking_rate, (v) => v.toFixed(2));
    if (opts.parsed) {
      $$('.kpi').forEach((k) => { k.classList.remove('bump'); void k.offsetWidth; k.classList.add('bump'); });
    }
    renderCards(d.cards, opts);
    renderWallet();
    renderCatalog();
    renderAlertSamples();
    const newId = opts.transactionId || null;
    if (S.selectedCard) selectCard(S.selectedCard, { newId });
    else selectCard(null, { newId });
  }

  // ------------------------------------------------------------------ 카드 클릭 → 해당 카드 결제 내역
  async function selectCard(id, { newId = null, scroll = false } = {}) {
    S.selectedCard = id;
    $$('.scard').forEach((el) => {
      const on = el.dataset.id === id;
      el.classList.toggle('selected', on);
      el.querySelector('.sc-foot-text').textContent = on ? '선택됨 · 아래에 결제 내역 표시 중' : '이 카드 결제 내역 보기';
    });
    const table = $('table.tx');
    if (!id) {
      $('#txTitle').innerHTML = '최근 결제 내역 <small>전체 카드</small>';
      $('#txSummary').innerHTML = '';
      $('#txAll').hidden = true;
      $('#txSrc').textContent = 'GET /api/cards';
      table.classList.remove('filtered');
      renderTx(S.dashboard.recent_transactions, newId);
      return;
    }
    let r;
    try {
      r = await call('getCardTransactions', id);
    } catch (e) {
      $('#txSummary').innerHTML = `<span class="ex">내역 조회 실패<b>${esc(e.message)}</b></span>`;
      return;
    }
    if (S.selectedCard !== id) return; // 그 사이 다른 카드를 누른 경우
    const color = (S.dashboard.cards.find((c) => c.id === id) || {}).color || '#3182F6';
    $('#txTitle').innerHTML = `<span class="tx-dot" style="${cardVars(color)}"></span>${esc(r.card_name)} 결제 내역 <small>${+r.month.split('-')[1]}월 · ${r.transaction_count}건</small>`;
    $('#txSummary').innerHTML = `
      <span class="ok">실적 인정<b>${won(r.counted_total)}</b></span>
      <span class="ex">실적 제외<b>${won(r.excluded_total)}</b></span>
      <span class="dc">혜택 환산액<b>${won(r.discount_total)}</b></span>`;
    $('#txAll').hidden = false;
    $('#txSrc').textContent = 'GET /api/cards/{id}/transactions';
    table.classList.remove('filtered'); void table.offsetWidth; table.classList.add('filtered');
    renderTx(r.transactions, newId);
    if (scroll) $('#txSection').scrollIntoView({ behavior: 'smooth', block: 'start' });
  }

  function cardTemplate(c) {
    const imgHtml = c.image_url ? `<img class="card-plate-img" src="${esc(c.image_url)}" alt="${esc(c.name)}">` : '';
    return `
      <div class="delta"></div>
      <div class="sc-visual ${c.image_url ? 'has-img' : ''}" style="${cardVars(c.color)}">
        ${imgHtml}
        <div class="sv-top"><span class="sv-issuer">${esc(issuerOf(c.name))} CARD</span><span class="sv-type">${esc(c.card_type || '보유 카드')}</span></div>
        <div class="sv-mid"><span class="sv-chip"></span>
          <svg class="sv-nfc" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M8.5 8.5a5 5 0 0 1 0 7"/><path d="M12 6a8.5 8.5 0 0 1 0 12"/><path d="M15.5 3.5a12 12 0 0 1 0 17"/></svg>
        </div>
        <div class="sv-bottom">
          <div><p class="sv-name">${esc(c.name)}</p><p class="sv-num">•••• •••• •••• ${c.id.replace(/\D/g, '').padStart(4, '0')}</p></div>
          <span class="sv-fee">연회비 ${won(c.annual_fee)}</span>
        </div>
      </div>
      <div class="sc-tags">${(c.main_benefits || []).map((b) => `<span>${esc(b)}</span>`).join('')}</div>
      <div class="meter perf">
        <div class="meter-head"><span>${c.kind === 'weekly' ? '이번 주 평일 실적' : '이번 달 실적'}</span><span class="m-pct"></span></div>
        <p class="meter-val"></p>
        <div class="bar"><div class="bar-fill"></div></div>
        <p class="meter-note"></p>
      </div>
      <div class="meter disc">
        <div class="meter-head"><span>${{ m: '5% 적립 잔여 한도', bc: '특별 적립 잔여 한도', weekly: '잔여 캐시백 한도' }[c.kind] || '잔여 할인 한도'}</span><span class="m-pct"></span></div>
        <p class="meter-val"></p>
        <div class="bar"><div class="bar-fill"></div></div>
        <p class="meter-note"></p>
      </div>
      <div class="sc-foot">
        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><path d="M8 6h13"/><path d="M8 12h13"/><path d="M8 18h13"/><path d="M3 6h.01"/><path d="M3 12h.01"/><path d="M3 18h.01"/></svg>
        <span class="sc-foot-text">이 카드 결제 내역 보기</span>
      </div>`;
  }

  function renderCards(cards, { highlightId, parsed } = {}) {
    const grid = $('#cardGrid');
    const validIds = new Set(cards.map((c) => c.id));
    [...grid.querySelectorAll('.scard')].forEach((el) => {
      if (!validIds.has(el.dataset.id)) el.remove();
    });
    const oldEmpty = grid.querySelector('.cards-empty');
    if (oldEmpty) oldEmpty.remove();
    if (!cards.length) {
      grid.innerHTML = '<div class="empty cards-empty" style="grid-column:1/-1;padding:38px 16px"><p>내 지갑에 등록된 카드가 없습니다.<br>왼쪽 폰의 <b>[내 카드]</b> 탭에서 사용 중인 카드를 등록해 주세요.</p></div>';
      return;
    }
    cards.forEach((c) => {
      let el = grid.querySelector(`[data-id="${c.id}"]`);
      if (!el) {
        el = document.createElement('article');
        el.className = 'scard';
        el.dataset.id = c.id;
        el.innerHTML = cardTemplate(c);
        el.addEventListener('click', () => selectCard(S.selectedCard === c.id ? null : c.id, { scroll: S.selectedCard !== c.id }));
        grid.appendChild(el);
      }
      const perfPct = c.target_spending > 0 ? Math.min(100, (c.current_spending / c.target_spending) * 100) : 100;
      const gap = Math.max(0, c.target_spending - c.current_spending);
      const remain = Math.max(0, c.max_discount - c.limit_used);
      const remainPct = c.max_discount > 0 ? (remain / c.max_discount) * 100 : 0;

      const perf = el.querySelector('.perf');
      perf.classList.toggle('done', gap === 0);
      perf.querySelector('.m-pct').textContent = `${perfPct.toFixed(0)}%`;
      perf.querySelector('.meter-val').innerHTML = `<b>${num(c.current_spending)}</b> / ${num(c.target_spending)}원`;
      perf.querySelector('.meter-note').textContent = gap > 0 ? `${manwon(gap)} 더 쓰면 실적 달성` : (c.kind === 'weekly' ? '주중 최소 실적 달성' : '이번 달 실적 달성 완료 🎉');

      const disc = el.querySelector('.disc');
      disc.classList.toggle('empty', remain === 0);
      disc.classList.toggle('low', remain > 0 && remainPct < 30);
      disc.querySelector('.m-pct').textContent = `${remainPct.toFixed(0)}%`;
      disc.querySelector('.meter-val').innerHTML = `남은 한도 <b>${num(remain)}</b> / ${num(c.max_discount)}${c.kind === "m" ? "M" : "원"}`;
      disc.querySelector('.meter-note').textContent = !c.max_discount ? '적용 한도 없음'
        : c.kind === 'm' ? (c.bonus_points ? '보너스 1만M 포함 · ' : '기본 적립 별도 · ') + won(c.used_discount) + ' 환산'
        : remain === 0 ? '이번 달 한도 소진' : remainPct < 30 ? '한도가 얼마 남지 않았어요' : won(c.used_discount) + ' 혜택 예상';

      requestAnimationFrame(() => {
        perf.querySelector('.bar-fill').style.width = `${perfPct}%`;
        disc.querySelector('.bar-fill').style.width = `${remainPct}%`;
      });

      if (c.id === highlightId) {
        el.classList.remove('flash'); void el.offsetWidth; el.classList.add('flash');
        setTimeout(() => el.classList.remove('flash'), 2600);
        if (parsed) {
          const deltas = [];
          deltas.push(parsed.is_performance_counted
            ? `<span class="plus">실적 +${num(parsed.amount)}원</span>`
            : '<span class="gray">실적 제외</span>');
          if (parsed.benefit_change !== parsed.applied_discount) deltas.push('<span class="minus">월 혜택 ' + (parsed.benefit_change >= 0 ? '+' : '') + won(parsed.benefit_change) + '</span>');
          else if (parsed.reward > 0) deltas.push(`<span class="minus">${rewardText(parsed)}</span>`);
          el.querySelector('.delta').innerHTML = deltas.join('');
        }
        el.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
      }
    });
  }

  function renderTx(list, newId) {
    if (!list.length) {
      $('#txBody').innerHTML = '<tr><td colspan="6" class="muted" style="text-align:center;padding:24px">아직 기록된 결제 내역이 없습니다.</td></tr>';
      return;
    }
    const colorOf = (name) => (S.dashboard?.cards.find((c) => c.name === name) || {}).color || '#64748B';
    $('#txBody').innerHTML = list.map((t) => `
      <tr class="${t.id === newId ? 'new' : ''}">
        <td class="muted">${esc(t.timestamp.slice(5))}</td>
        <td><span class="card-cell"><span class="card-dot" style="background:${shade(colorOf(t.card_name), 25)}"></span>${esc(t.card_name)}</span></td>
        <td>${esc(t.merchant)}<span class="cat">${CATEGORY_ICON[t.category] || ''} ${esc(t.category || '')}</span></td>
        <td class="r">${won(t.amount)}</td>
        <td class="r">${t.reward > 0 ? `<span class="disc-amt">${rewardText(t)}</span>` : '<span class="disc-zero">—</span>'}</td>
        <td class="c">${t.is_performance_counted ? '<span class="badge yes">인정</span>' : '<span class="badge no">제외</span>'}</td>
      </tr>`).join('');
  }

  // ================================================================== 모바일: 결제 추천
  function renderPresets() {
    $('#presetChips').innerHTML = PRESETS.map((p, i) => `
      <button class="chip" data-i="${i}">${p.icon} ${esc(p.merchant)} ${num(p.amount)}원${p.tag ? `<span class="chip-tag">${p.tag}</span>` : ''}</button>`).join('');
    $$('#presetChips .chip').forEach((b) => b.addEventListener('click', () => {
      if (S.busy) return;
      const p = PRESETS[+b.dataset.i];
      $('#inMerchant').value = p.merchant;
      $('#inAmount').value = num(p.amount);
      $$('#presetChips .chip').forEach((x) => x.classList.toggle('on', x === b));
      onRecommend();
    }));
  }

  function shakeEl(el) { el.classList.remove('shake'); void el.offsetWidth; el.classList.add('shake'); }

  function clearRecommendation() {
    S.rec = null;
    $('#recResult').innerHTML = '';
    $('#traceBody').hidden = true;
    $('#traceEmpty').hidden = false;
  }

  function inputsChanged() {
    clearRecommendation();
    $$('#presetChips .chip').forEach((x) => x.classList.remove('on'));
  }

  async function onRecommend() {
    if (S.busy) return;
    const merchant = $('#inMerchant').value.trim();
    const value = $('#inAmount').value.replace(/,/g, '');
    const amount = /^\d+$/.test(value) ? Number(value) : 0;
    if (!merchant) { shakeEl($('#inMerchant')); $('#inMerchant').focus(); return; }
    if (!amount || !Number.isSafeInteger(amount)) { shakeEl($('#inAmount')); $('#inAmount').focus(); return; }

    S.busy = true;
    const btn = $('#btnRecommend');
    S.rec = null;
    $('#inMerchant').readOnly = $('#inAmount').readOnly = true;
    btn.disabled = true;
    btn.innerHTML = '<span class="spinner"></span> AI가 약관 분석 중';
    $('#recResult').innerHTML = `
      <div class="loading-card">
        <div class="lc-orb"></div>
        <p class="lc-title">${esc(merchant)} · ${won(amount)}</p>
        <p class="lc-step" id="lcStep">보유 카드 약관 검색 중…</p>
      </div>`;

    setDashTab('trace', { ping: true });
    const traceAnim = runTraceAnimation(merchant, amount);
    try {
      const [r] = await Promise.all([call('recommendPayment', { merchant, amount }), traceAnim]);
      S.rec = { ...r, amount };
      renderRecResult(S.rec);
      renderTraceResult(S.rec);
    } catch (e) {
      $('#recResult').innerHTML = `<div class="m-error">추천 실패: ${esc(e.message)}</div>`;
      $('#traceBody').hidden = true; $('#traceEmpty').hidden = false;
    } finally {
      S.busy = false;
      btn.disabled = false;
      btn.textContent = '최적 카드 찾기';
      $('#inMerchant').readOnly = $('#inAmount').readOnly = false;
    }
  }

  function renderRecResult(r) {
    const card = S.dashboard?.cards.find((c) => c.id === r.best_card_id);
    const counted = r.is_performance_counted !== false;
    const hasDisc = r.reward > 0;

    let perfHtml = '';
    if (card && card.target_spending > 0) {
      const target = card.target_spending;
      const nowPct = Math.min(100, (r.spending_before / target) * 100);
      const afterPct = Math.min(100, ((target - r.remaining_target_after_payment) / target) * 100);
      const msg = r.remaining_target_after_payment > 0
        ? `${esc(r.period)} 실적 ${manwon(target)}까지 <b>${won(r.remaining_target_after_payment)}</b> 남음`
        : `${r.spending_before >= target ? '이미' : '이 결제로'} ${esc(r.period)} 실적 ${manwon(target)} <b>달성!</b>`;
      perfHtml = `
        <div class="perf-change">
          <p class="pc-text">${!counted ? '실적 제외 · ' : r.remaining_target_after_payment > 0 ? '결제 후 ' : ''}${msg}</p>
          <div class="pc-bar"><div class="now" style="width:${nowPct}%"></div><div class="add" data-w="${Math.max(0, afterPct - nowPct)}" style="left:${nowPct}%"></div></div>
          <div class="pc-legend"><span>현재 ${num(r.spending_before)}원</span><span>${counted ? `+${num(r.amount)}원` : '변동 없음'}</span></div>
        </div>`;
    }

    $('#recResult').innerHTML = `
      <div class="rec">
        <p class="rec-kicker"><span class="crown">👑</span> AI 추천 1순위 카드</p>
        <div class="wallet-card ${r.best_card_image_url ? 'has-img' : ''}" style="${cardVars(r.best_card_color)}">
          ${r.best_card_image_url ? `<img class="card-plate-img" src="${esc(r.best_card_image_url)}" alt="${esc(r.best_card_name)}">` : ''}
          <div class="wc-top"><span class="wc-issuer">${esc(issuerOf(r.best_card_name))} CARD</span><span class="wc-chip"></span></div>
          <div class="wc-name">${esc(r.best_card_name)}</div>
          <div class="wc-num">•••• •••• •••• ${r.best_card_id.replace(/\D/g, '').padStart(4, '0')}</div>
        </div>
        <div class="rec-benefit">
          ${hasDisc
            ? `<span class="rb-amount"><span id="recAmt">0</span><span class="unit">${esc(r.reward_unit)}</span></span><span class="rb-rate">${r.discount_rate}%</span>`
            : `<span class="rb-amount none">예상 혜택 없음</span>${counted ? '<span class="rb-rate perf">실적 인정</span>' : ''}`}
        </div>
        <p class="rec-reason">${esc(r.reason)}</p>
        ${r.warnings?.length ? `<div class="warns">${r.warnings.map((w) => `<div class="warn"><i>!</i><span>${esc(w)}</span></div>`).join('')}</div>` : ''}
        ${perfHtml}
        ${r.alternatives?.length ? `
          <details class="alts">
            <summary>다른 카드와 비교</summary>
            ${r.alternatives.map((a, i) => `
              <div class="alt">
                <span class="alt-rank">${i + 2}</span>
                <div class="alt-body"><p class="alt-name">${esc(a.card_name)}</p><p class="alt-note">${esc(a.note)}</p></div>
                <span class="alt-amt ${a.reward ? '' : 'zero'}">${a.reward ? `${rewardText(a)}` : '0원'}</span>
              </div>`).join('')}
          </details>` : ''}
        <button class="m-btn dark" id="btnPay">이 카드로 결제하기 <small>(알림 시뮬레이션)</small></button>
      </div>`;

    if (hasDisc) animateNumber($('#recAmt'), r.reward, num, 800);
    const add = $('#recResult .pc-bar .add');
    if (add) requestAnimationFrame(() => requestAnimationFrame(() => { add.style.width = `${add.dataset.w}%`; }));
    $('#btnPay').addEventListener('click', onPay);
    setTimeout(() => $('.rec')?.scrollIntoView({ behavior: 'smooth', block: 'start' }), 200);
  }

  async function onPay() {
    if (S.busy || !S.rec) return;
    const r = S.rec;
    const dateTime = r.payment_timestamp.slice(5).replace('-', '/');
    const text = `[${r.best_card_name}] ${dateTime} ${r.merchant} ${num(r.amount)}원 승인`;
    setMobileTab('alert');
    $('#alertResult').innerHTML = '';
    await onAlert(text);
  }

  async function typeInto(el, text) {
    el.value = '';
    el.focus();
    for (let i = 0; i < text.length; i += 2) {
      el.value = text.slice(0, i + 2);
      await sleep(14);
    }
    el.value = text;
  }

  // ================================================================== 탭 2. Trace
  const TRACE_STEPS = [
    { key: 'Chroma RAG', title: '약관 조항 검색', icon: '📚', running: '보유 카드 약관에서 관련 조항 검색 중' },
    { key: 'SQLite Tool', title: '실적·한도 조회', icon: '🗄️', running: '카드별 누적 실적과 잔여 한도 조회 중' },
    { key: 'Pydantic Output', title: '추천 리포트 생성', icon: '🧩', running: '혜택과 적용 조건을 비교해 추천 생성 중' },
  ];

  async function runTraceAnimation(merchant, amount) {
    $('#traceEmpty').hidden = true;
    $('#traceBody').hidden = false;
    $('#traceQuery').innerHTML = `
      <span class="tq-label">USER QUERY</span>
      <span class="tq-text">"<em>${esc(merchant)}</em>에서 <em>${won(amount)}</em> 결제할 건데, 뭐로 결제할까?"</span>
      <span class="badge blue">POST /api/recommend</span>`;
    $('#traceTimeline').innerHTML = TRACE_STEPS.map((s, i) => `
      <li class="tl-step" data-i="${i}">
        <div class="tl-icon">${s.icon}</div>
        <div class="tl-body">
          <p class="tl-title">${s.title}<span class="tl-tool">${s.key}</span><span class="tl-status">대기</span></p>
          <p class="tl-detail">${s.running}</p>
        </div>
      </li>`).join('');
    $('#traceDecision').innerHTML = '';
    $('#ragCount').textContent = 'RAG Sources';
    $('#ragList').innerHTML = '<div class="skeleton"></div><div class="skeleton"></div><div class="skeleton"></div>';

    const lc = () => $('#lcStep');
    for (let i = 0; i < TRACE_STEPS.length; i++) {
      const li = $(`.tl-step[data-i="${i}"]`);
      li.classList.add('running');
      li.querySelector('.tl-status').innerHTML = '<span class="mini-spin"></span>';
      if (lc()) lc().textContent = `${TRACE_STEPS[i].running}…`;
      await sleep(i === 0 ? 650 : 480);
      li.classList.remove('running');
      li.classList.add('done');
      li.querySelector('.tl-status').textContent = '완료';
    }
  }

  function similarityLabel(source) {
    if (!Number.isFinite(source.similarity)) return '<span class="rag-score">유사도 —</span>';
    const lexical = source.similarity_method === 'character';
    const label = lexical ? '문자 유사도' : '유사도';
    const method = lexical ? '겹치는 글자 조합' : '한국어 문장 모델의 의미 벡터';
    const help = `결제 검색 내용과 약관 발췌문의 ${method}로 계산한 코사인 유사도입니다. 카드 추천 순위와는 별개입니다.`;
    return `<span class="rag-score" title="${help}">${label} ${(source.similarity * 100).toFixed(1)}%</span>`;
  }

  function highlightSnippet(source) {
    // Python offsets count Unicode characters, so use code points here too.
    const chars = Array.from(source.snippet);
    let cursor = 0;
    let html = '';
    for (const [start, end] of source.highlight_ranges || []) {
      if (start < cursor || end <= start || end > chars.length) continue;
      html += esc(chars.slice(cursor, start).join(''));
      html += `<mark>${esc(chars.slice(start, end).join(''))}</mark>`;
      cursor = end;
    }
    return html + esc(chars.slice(cursor).join(''));
  }

  function renderTraceResult(r) {
    r.agent_trace.forEach((t, i) => {
      const li = $(`.tl-step[data-i="${i}"]`);
      if (li) li.querySelector('.tl-detail').textContent = t.detail;
    });

    const pretty = JSON.stringify({
      best_card_name: r.best_card_name, reward: r.reward, reward_unit: r.reward_unit, expected_discount: r.expected_discount, discount_rate: r.discount_rate,
      warnings: r.warnings, remaining_target_after_payment: r.remaining_target_after_payment,
      alternatives: r.alternatives,
    }, null, 2);

    $('#traceDecision').innerHTML = `
      <div class="decision">
        <p class="dc-label">FINAL OUTPUT · RecommendationReport</p>
        <div class="dc-main">
          <span class="dc-card"><span class="sc-art" style="${cardVars(r.best_card_color)};width:34px;height:22px"></span>${esc(r.best_card_name)}</span>
          <span class="dc-amt">${rewardText(r)}</span>
        </div>
        <p class="dc-reason">${esc(r.reason)}</p>
        <details class="json-peek"><summary>{ } Pydantic 구조화 출력 보기</summary><pre>${esc(pretty)}</pre></details>
      </div>`;

    const colorOf = (name) => (S.dashboard?.cards.find((c) => c.name === name) || {}).color || '#3B82F6';
    $('#ragCount').textContent = `RAG Sources · ${r.rag_sources.length}건`;
    $('#ragList').innerHTML = r.rag_sources.length
      ? r.rag_sources.map((s, i) => `
        <div class="rag" style="--c1:${shade(colorOf(s.card_name), 35)};animation-delay:${i * 90}ms">
          <div class="rag-head">
            <span class="rag-card">${esc(s.card_name)}</span>
            <span class="rag-page">p.${esc(s.page)}</span>
            ${s.card_name === r.best_card_name && i === r.rag_sources.findIndex((x) => x.card_name === r.best_card_name) ? '<span class="rag-best">추천 근거</span>' : ''}
            ${similarityLabel(s)}
          </div>
          <p class="rag-text">${highlightSnippet(s)}</p>
          ${s.application ? `<p class="rag-text"><b>적용 결과</b> · ${esc(s.application)}</p>` : ''}
        </div>`).join('')
      : '<div class="empty" style="padding:30px 10px"><p>관련 약관 원문을 찾지 못해 저장된 카드 규칙으로 계산했습니다.</p></div>';
  }

  // ================================================================== 모바일: 승인 알림
  function alertSamplesFor(cards) {
    return cards.map((c) => {
      // 준비된 예시가 없는 카드는 카드 이름을 그대로 쓴 기본 예시로 대신한다
      const k = ALERT_SAMPLES.find((x) => x.match.test(c.name))
        || { issuer: c.name, merchant: '스타벅스', amount: 12000, time: '14:20', tag: '실적 반영' };
      return {
        label: `${k.issuer} · ${k.merchant}`,
        tag: k.tag,
        text: `[${c.name}] 12/18 ${k.time} ${k.merchant} ${num(k.amount)}원 일시불 승인`,
      };
    });
  }

  function renderAlertSamples() {
    const samples = alertSamplesFor(S.dashboard?.cards || []);
    $('#alertSamples').innerHTML = samples.length
      ? samples.map((s, i) => `
      <button class="sample" data-i="${i}">
        <span class="s-top">${esc(s.label)}<em>${esc(s.tag)}</em></span>
        <span class="s-text">${esc(s.text)}</span>
      </button>`).join('')
      : '<p class="w-empty">[내 카드] 탭에서 카드를 등록하면 예시 문자가 나와요</p>';
    $$('#alertSamples .sample').forEach((b) => b.addEventListener('click', () => {
      if (S.busy) return;
      $('#inAlert').value = samples[+b.dataset.i].text;
      onAlert();
    }));
  }

  async function onAlert(simulation = null) {
    if (S.busy) return;
    const text = simulation || $('#inAlert').value.trim();
    if (!text) { shakeEl($('#inAlert')); $('#inAlert').focus(); return; }

    S.busy = true;
    const btn = $('#btnAlert');
    $('#inAlert').readOnly = true;
    btn.disabled = true;
    btn.innerHTML = '<span class="spinner"></span> AI가 알림 파싱 중';
    try {
      if (simulation) {
        await typeInto($('#inAlert'), text);
        await sleep(300);
      }
      const r = await call('recordPaymentAlert', { raw_alert_text: text });
      clearRecommendation();
      showPush(r.parsed);
      renderParsed(r.parsed);
      setDashTab('status', { ping: true });
      S.selectedCard = r.parsed.card_id;
      renderDashboard(r.updated_dashboard, { highlightId: r.parsed.card_id, parsed: r.parsed, transactionId: r.transaction_id });
      markReportStale();
    } catch (e) {
      $('#alertResult').innerHTML = `<div class="m-error">파싱 실패: ${esc(e.message)}</div>`;
    } finally {
      S.busy = false;
      btn.disabled = false;
      btn.textContent = '알림 수신 및 DB 반영';
      $('#inAlert').readOnly = false;
    }
  }

  let pushTimer;
  function showPush(p) {
    const color = (S.dashboard?.cards.find((c) => c.id === p.card_id) || {}).color || '#3182F6';
    const push = $('#push');
    push.innerHTML = `
      <div class="push-icon" style="background:linear-gradient(135deg, ${color}, ${shade(color, 35)})">${esc(issuerOf(p.card_name).slice(0, 2))}</div>
      <div class="push-body">
        <div class="push-top"><span>${esc(issuerOf(p.card_name))}카드</span><span>지금</span></div>
        <p class="push-title">${esc(p.merchant)} ${won(p.amount)} 승인</p>
        <p class="push-text">${p.reward > 0 ? `${rewardText(p)}` : '혜택 미적용'} · 실적 ${p.is_performance_counted ? '인정' : '제외'}</p>
        <span class="push-ai">✦ AI 에이전트가 실적·한도를 업데이트했어요</span>
      </div>`;
    push.classList.remove('show'); void push.offsetWidth; push.classList.add('show');
    clearTimeout(pushTimer);
    pushTimer = setTimeout(() => push.classList.remove('show'), 4200);
  }

  function renderParsed(p) {
    $('#alertResult').innerHTML = `
      <div class="parsed">
        <p class="parsed-head"><span class="ok">✓</span> AI 파싱 완료 · DB 저장됨</p>
        <div class="p-row"><span>카드</span><b>${esc(p.card_name)}</b></div>
        <div class="p-row"><span>가맹점</span><b>${CATEGORY_ICON[p.category] || ''} ${esc(p.merchant)} <small style="color:#8B95A1;font-weight:500">· ${esc(p.category)}</small></b></div>
        <div class="p-row"><span>결제 금액</span><b>${won(p.amount)}</b></div>
        <div class="p-row"><span>예상 혜택</span><b class="${p.reward ? 'green' : ''}">${p.reward ? `${rewardText(p)}` : '0원'}</b></div>
        <div class="p-row"><span>실적 인정</span><span class="p-pill ${p.is_performance_counted ? 'yes' : 'no'}">${p.is_performance_counted ? '실적 인정' : '실적 제외'}</span></div>
        <p class="p-note">${esc(p.note)}</p>
      </div>`;
  }

  // ================================================================== 탭 3. 월간 리포트
  let reportVersion = 0;
  function markReportStale() {
    reportVersion++;
    if (!S.reportShown && !$('#btnReport').disabled) return;
    $('#reportBody').innerHTML = '';
    $('#reportCta p').innerHTML = '<span class="stale">● 카드 또는 결제 내역이 변경되었습니다. 리포트를 다시 생성해 보세요.</span>';
    markTabNew('report');
  }

  async function onReport() {
    const version = reportVersion;
    const btn = $('#btnReport');
    btn.disabled = true;
    const old = btn.innerHTML;
    btn.innerHTML = '<span class="spinner"></span> AI가 리포트 작성 중';
    $('#reportBody').innerHTML = `
      <div style="display:grid;grid-template-columns:1fr 1fr 1.3fr;gap:14px;margin-top:16px">
        <div class="skeleton" style="height:110px"></div><div class="skeleton" style="height:110px"></div><div class="skeleton" style="height:110px"></div>
      </div>
      <div class="skeleton" style="height:220px;margin-top:22px"></div>`;
    try {
      const r = await call('generateMonthlyReport');
      if (reportVersion !== version) return;
      renderReport(r);
      S.reportShown = true;
      $('#reportCta p').textContent = 'SQLite 결제 내역 + 카드 약관을 종합해 생성된 리포트입니다.';
    } catch (e) {
      if (version === reportVersion) $('#reportBody').innerHTML = `<div class="m-error">리포트 생성 실패: ${esc(e.message)}</div>`;
    } finally {
      btn.disabled = false;
      btn.innerHTML = old.replace('이번 달 AI 리포트 생성', '리포트 다시 생성');
    }
  }

  const STATUS_STYLE = { '본전 달성': ['yes', '#22C55E'], '실적 주의': ['warn', '#F5B03D'], '해지·교체 검토': ['no', '#F25A6A'] };

  function renderReport(r) {
    const colorOf = (name) => (S.dashboard?.cards.find((c) => c.name === name) || {}).color || '#3B82F6';
    const total = r.total_benefit_received + r.missed_benefit_amount;
    const gotPct = total ? (r.total_benefit_received / total) * 100 : 0;
    const missedPct = total ? 100 - gotPct : 0;

    $('#reportBody').innerHTML = `
      <div class="report-banner">
        <div class="rb-box got"><p class="lbl">예상 혜택 환산액</p><p class="val"><span id="rpGot">0</span><small>원</small></p></div>
        <div class="rb-box missed"><p class="lbl">놓친 혜택 (아쉬운 금액)</p><p class="val"><span id="rpMiss">0</span><small>원</small></p></div>
        <div class="rb-box compare">
          <p class="cmp-total">한도와 실적을 반영한 결제 변경 시 예상 혜택 <b>${won(total)}</b></p>
          <div class="cmp-bar"><div class="got" data-w="${gotPct}"></div><div class="miss" data-w="${missedPct}"></div></div>
          <div class="cmp-legend"><span>받은 혜택 ${gotPct.toFixed(0)}%</span><span>놓친 혜택 ${missedPct.toFixed(0)}%</span></div>
        </div>
      </div>

      <div class="section-head"><h3>카드별 연회비 본전(혜택률) 진단</h3><span class="src-tag">card_diagnostics</span></div>
      <div class="diag-grid">
        ${r.card_diagnostics.map((d, i) => {
          const [cls] = STATUS_STYLE[d.status] || ['blue', '#3B82F6'];
          const recovery = d.annual_fee ? Math.round(((d.benefit * 12) / d.annual_fee) * 100) : 0;
          const rc = (!d.annual_fee || recovery >= 100) ? '#22C55E' : (recovery >= 50 ? '#F5B03D' : '#F25A6A');
          return `
          <div class="diag" style="animation-delay:${i * 90}ms">
            <div class="diag-head">
              <span class="diag-name"><span class="sc-art" style="${cardVars(colorOf(d.card_name))}"></span>${esc(d.card_name)}</span>
              <span class="badge ${cls}">${esc(d.status)}</span>
            </div>
            <div class="diag-stats">
              <div><p class="ds-lbl">사용액</p><p class="ds-val">${won(d.spent)}</p></div>
              <div><p class="ds-lbl">받은 혜택</p><p class="ds-val" style="color:var(--green-2)">${won(d.benefit)}</p></div>
              <div><p class="ds-lbl">연회비</p><p class="ds-val">${won(d.annual_fee)}</p></div>
              <div><p class="ds-lbl">혜택률</p><p class="ds-val">${d.picking_rate}%</p></div>
            </div>
            <div class="ring-row">
              <div class="ring" style="--p:${Math.min(100, recovery)};--rc:${rc}"><span>${d.annual_fee ? recovery + '%' : '면제'}</span></div>
              <p class="ring-txt">연회비 대비 회수율<br><b>월 혜택 × 12 ÷ 연회비</b></p>
            </div>
            <p class="diag-comment">${esc(d.comment)}</p>
          </div>`;
        }).join('')}
      </div>

      <div class="section-head"><h3>놓친 혜택 Top 3</h3><span class="src-tag">missed_cases</span></div>
      <div class="missed-list">
        ${r.missed_cases.map((m, i) => `
          <div class="miss-item" style="animation-delay:${i * 90}ms">
            <span class="ms-rank">${i + 1}</span>
            <div class="ms-body">
              <p class="ms-title">${esc(m.date.slice(5).replace('-', '/'))} ${esc(m.merchant)} ${won(m.amount)}<span>${esc(m.used_card)}로 결제</span></p>
              <p class="ms-sub"><b>${esc(m.better_card)}</b>로 결제했다면 ${won(m.missed_amount)} 추가 혜택 예상</p>
            </div>
            <span class="ms-amt">-${won(m.missed_amount)}</span>
          </div>`).join('')}
      </div>

      <div class="report-bottom">
        <div class="strategy">
          <h3>다음 달 소비 전략 <span class="ai-badge">AI 요약</span></h3>
          <p id="rpStrategy"></p>
        </div>
        <div class="bm">
          <div class="bm-art"></div>
          <span class="bm-ad">제휴 · 맞춤 카드 추천</span>
          <p class="bm-title">내 소비 패턴 맞춤 추천 카드</p>
          <p class="bm-card">${esc(r.bm_recommended_card.card_name)}</p>
          <p class="bm-amt">연 +${num(r.bm_recommended_card.expected_extra_yearly_benefit)}<small>원 예상 추가 혜택</small></p>
          <p class="bm-reason">${esc(r.bm_recommended_card.reason)}</p>
          <button class="bm-btn">카드 혜택 자세히 보기 →</button>
        </div>
      </div>`;

    animateNumber($('#rpGot'), r.total_benefit_received, num, 1000);
    animateNumber($('#rpMiss'), r.missed_benefit_amount, num, 1000);
    requestAnimationFrame(() => requestAnimationFrame(() => {
      $$('#reportBody .cmp-bar > div').forEach((b) => { b.style.width = `${b.dataset.w}%`; });
    }));
    typewriter($('#rpStrategy'), r.ai_strategy_summary);
    $('#reportBody .bm-btn').addEventListener('click', () => {
      const example = r.bm_recommended_card;
      window.alert(`${example.card_name}\n${example.reason}\n연간 예상 추가 혜택 ${won(example.expected_extra_yearly_benefit)} (월평균 ${won(example.expected_extra_yearly_benefit / 12)})\n시연용 예시 금액입니다.`);
    });
  }

  let twToken = 0;
  async function typewriter(el, text) {
    const my = ++twToken;
    el.innerHTML = '<span class="caret"></span>';
    for (let i = 1; i <= text.length; i++) {
      if (my !== twToken || !el.isConnected) return;
      el.innerHTML = `${esc(text.slice(0, i))}<span class="caret"></span>`;
      await sleep(18);
    }
    await sleep(1200);
    if (my === twToken && el.isConnected) el.textContent = text;
  }

  // ================================================================== 모바일: 내 카드 (지갑 + 카드 상품 DB)
  const CAT_FALLBACK = ['#1E40AF', '#0E7490', '#7C3AED', '#B45309', '#BE123C', '#047857', '#334155'];
  const catColor = (p, i) => p.color || CAT_FALLBACK[i % CAT_FALLBACK.length];
  const isOwned = (p) => (S.dashboard?.cards || []).some((c) => c.name === p.card_name);

  function miniCard(color, name, imageUrl) {
    if (imageUrl) {
      return `<div class="mini-card has-img" style="${cardVars(color)}"><img class="mini-plate-img" src="${esc(imageUrl)}" alt="${esc(name)}"></div>`;
    }
    return `<div class="mini-card" style="${cardVars(color)}"><span class="mc-chip"></span><span class="mc-name">${esc(issuerOf(name))}</span></div>`;
  }

  function renderWallet() {
    const cards = S.dashboard?.cards || [];
    $('#walletCount').textContent = cards.length ? `${cards.length}장` : '';
    $('#walletList').innerHTML = cards.length
      ? cards.map((c) => `
        <div class="w-item" data-id="${esc(c.id)}">
          ${miniCard(c.color, c.name, c.image_url)}
          <div class="w-body">
            <p class="w-name">${esc(c.name)}</p>
            <p class="w-sub">${esc((c.main_benefits || []).slice(0, 2).join(' · '))}</p>
          </div>
          <button class="w-unreg" data-unreg="${esc(c.id)}">해제</button>
        </div>`).join('')
      : '<div class="w-empty">아직 등록한 카드가 없어요.<br>아래 목록에서 사용 중인 카드를 골라 주세요.</div>';
    $$('#walletList [data-unreg]').forEach((b) => b.addEventListener('click', () => onUnregister(b.dataset.unreg)));
  }

  function renderCatalog() {
    const q = ($('#inCatalog')?.value || '').replace(/\s/g, '').toLowerCase();
    if (!S.pdfs.length) {
      $('#catalogList').innerHTML = '<div class="w-empty">카드 상품 DB가 비어 있어요.<br>운영자가 약관 PDF를 먼저 학습시켜야 합니다.</div>';
      return;
    }
    const list = S.pdfs.filter((p) => !q || `${p.card_name}${p.issuer || ''}${(p.extracted_tags || []).join('')}`.replace(/\s/g, '').toLowerCase().includes(q));
    $('#catalogList').innerHTML = list.length
      ? list.map((p) => {
        const owned = isOwned(p);
        return `
        <div class="cat-item ${owned ? 'owned' : ''}">
          ${miniCard(catColor(p, S.pdfs.indexOf(p)), p.card_name, p.image_url)}
          <div class="w-body">
            <p class="w-name">${esc(p.card_name)}</p>
            <div class="cat-tags">${(p.extracted_tags || []).slice(0, 3).map((t) => `<span>${esc(t)}</span>`).join('')}</div>
          </div>
          ${owned ? '<span class="cat-owned">등록됨</span>' : `<button class="cat-add" data-add="${esc(p.id)}">추가</button>`}
        </div>`;
      }).join('')
      : '<div class="w-empty">검색 결과가 없어요.</div>';
    $$('#catalogList [data-add]').forEach((b) => b.addEventListener('click', () => onRegister(b.dataset.add, b)));
  }

  async function loadCatalog() {
    try {
      S.pdfs = (await call('listCardPdfs')) || [];
    } catch (e) {
      S.pdfs = [];
    }
    renderCatalog();
  }

  let noticeTimer;
  function showNotice(color, title, text, sub) {
    const push = $('#push');
    push.innerHTML = `
      <div class="push-icon" style="background:linear-gradient(135deg, ${color}, ${shade(color, 35)})">AI</div>
      <div class="push-body">
        <div class="push-top"><span>내 카드</span><span>지금</span></div>
        <p class="push-title">${esc(title)}</p>
        <p class="push-text">${esc(text)}</p>
        ${sub ? `<span class="push-ai">✦ ${esc(sub)}</span>` : ''}
      </div>`;
    push.classList.remove('show'); void push.offsetWidth; push.classList.add('show');
    clearTimeout(noticeTimer);
    noticeTimer = setTimeout(() => push.classList.remove('show'), 3600);
  }

  async function onRegister(pdfId, btn) {
    if (S.busy) return;
    S.busy = true;
    btn.disabled = true;
    btn.innerHTML = '<span class="spinner dark"></span>';
    try {
      const res = await call('addUserCard', { pdf_id: pdfId });
      clearRecommendation();
      markReportStale();
      const dash = await call('getDashboardStatus');
      renderDashboard(dash, { highlightId: res.id });
      const card = dash.cards.find((c) => c.id === res.id);
      showNotice(card?.color || '#3182F6', `${res.name} 등록 완료`, '이제 결제 추천과 실적 관리에 포함돼요', '약관 DB의 할인 규칙이 자동 연결됐어요');
      setDashTab('status', { ping: true });
    } catch (e) {
      btn.disabled = false;
      btn.textContent = '추가';
      showNotice('#E42939', '카드 등록 실패', e.message);
    } finally {
      S.busy = false;
    }
  }

  async function onUnregister(cardId) {
    if (S.busy) return;
    const card = (S.dashboard?.cards || []).find((c) => c.id === cardId);
    if (!card) return;
    if (!window.confirm(`'${card.name}' 카드를 내 지갑에서 해제할까요?\n이 카드의 이번 달 결제 내역도 함께 삭제됩니다.`)) return;
    S.busy = true;
    try {
      await call('deleteUserCard', cardId);
      clearRecommendation();
      markReportStale();
      if (S.selectedCard === cardId) S.selectedCard = null;
      renderDashboard(await call('getDashboardStatus'));
      showNotice('#64748B', `${card.name} 해제됨`, '추천·실적 관리 대상에서 빠졌어요');
    } catch (e) {
      showNotice('#E42939', '카드 해제 실패', e.message);
    } finally {
      S.busy = false;
    }
  }

  // ================================================================== 초기화
  async function resetAll() {
    if (S.busy) return;
    if (!window.confirm('시연 데이터를 초기화할까요?\n등록한 카드와 결제 내역이 처음 상태로 돌아갑니다.')) return;
    S.busy = true;
    const reportBtn = $('#btnReport');
    if (reportBtn.disabled) {
      S.busy = false;
      showNotice('#64748B', '리포트 생성 중', '완료 후 다시 초기화해 주세요.');
      return;
    }
    reportBtn.disabled = true;
    try {
      await call('resetDemo');
      await restoreDemo();
    } catch (e) {
      showNotice('#E42939', '초기화 실패', e.message);
    } finally {
      S.busy = false;
      reportBtn.disabled = false;
    }
  }

  async function restoreDemo() {
    $('#cardGrid').replaceChildren();
    $('#push').classList.remove('show');
    S.rec = null; S.reportShown = false; S.selectedCard = null;
    $('#recResult').innerHTML = '';
    $('#alertResult').innerHTML = '';
    $('#inMerchant').value = ''; $('#inAmount').value = ''; $('#inAlert').value = '';
    $$('#presetChips .chip').forEach((x) => x.classList.remove('on'));
    $('#traceBody').hidden = true; $('#traceEmpty').hidden = false;
    $('#reportBody').innerHTML = '';
    $('#reportCta p').textContent = 'SQLite에 쌓인 결제 내역과 약관을 종합해 AI가 월간 리포트를 작성합니다.';
    $('#btnReport').lastChild.textContent = ' 이번 달 AI 리포트 생성';
    $('#inCatalog').value = '';
    $$('.new-dot').forEach((d) => d.remove());
    setMobileTab('recommend');
    setDashTab('status');
    renderDashboard(await call('getDashboardStatus'));
    await loadCatalog();
  }

  function bind() {
    $$('.seg-btn').forEach((b) => b.addEventListener('click', () => setMobileTab(b.dataset.mtab)));
    $$('.d-tab').forEach((t) => t.addEventListener('click', () => setDashTab(t.dataset.tab)));
    $('#btnRecommend').addEventListener('click', onRecommend);
    $('#btnAlert').addEventListener('click', () => onAlert());
    $('#btnReport').addEventListener('click', onReport);
    $('#btnReset').addEventListener('click', resetAll);
    $('#inCatalog').addEventListener('input', renderCatalog);
    $('#txAll').addEventListener('click', () => selectCard(null));
    $('#gpsChip').addEventListener('click', () => {
      if (S.busy) return;
      inputsChanged();
      $('#inMerchant').value = '스타벅스';
      $('#inAmount').focus();
    });
    $('#inMerchant').addEventListener('input', inputsChanged);
    $('#inAmount').addEventListener('input', (e) => {
      inputsChanged();
      const v = e.target.value.replace(/[,\s원]/g, '');
      if (/^\d+$/.test(v) && Number.isSafeInteger(+v)) e.target.value = num(+v);
    });
    [$('#inMerchant'), $('#inAmount')].forEach((el) => el.addEventListener('keydown', (e) => { if (e.key === 'Enter') onRecommend(); }));
    $('#inAlert').addEventListener('keydown', (e) => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); onAlert(); } });
    window.addEventListener('resize', fitPhone);
  }

  async function init() {
    fitPhone();
    tickClock();
    setInterval(tickClock, 15000);
    renderPresets();
    bind();
    $('#mTabs').dataset.active = 'recommend';
    const [dash, pdfs] = await Promise.all([call('getDashboardStatus'), API.listCardPdfs().catch(() => [])]);
    S.pdfs = pdfs || [];
    renderDashboard(dash);
  }

  init();
})();
