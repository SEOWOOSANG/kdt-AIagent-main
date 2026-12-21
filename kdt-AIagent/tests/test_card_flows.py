"""Run with python -m unittest discover -s tests. No live DB writes or API calls."""
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend import agent, db, rag, rules
from backend.main import app


class CardFlows(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "copy.db"
        src = sqlite3.connect(db.DB_PATH.as_uri() + "?mode=ro", uri=True)
        dst = sqlite3.connect(path)
        try:
            src.backup(dst)
        finally:
            src.close()
            dst.close()
        self.enterContext(patch.object(db, "DB_PATH", path))
        self.enterContext(patch.object(agent, "_get_llm", return_value=None))
        self.store = self.enterContext(patch.object(rag, "_get_vectorstore")).return_value
        self.store.embeddings.embed_query.side_effect = ConnectionError()
        self.store.get.return_value = {"metadatas": [], "documents": []}
        self.api = self.enterContext(TestClient(app))
        self.api.post("/api/demo/reset").raise_for_status()

    def notify(self, text):
        return self.api.post("/api/notify", json={"raw_alert_text": text})

    def test_offline_sources_and_caps(self):
        def stored(where, include):
            if where["pdf_id"] != "pdf_2":
                return {"metadatas": [], "documents": []}
            return {"metadatas": [{"page": 3, "card_name": "LOCA 365"}],
                    "documents": ["배달의민족 배달앱 10% 할인"]}
        self.store.get.side_effect = stored
        data = {"merchant": "배달의민족", "amount": 28000}
        rec = self.api.post("/api/recommend", json=data).json()
        self.assertEqual(rec["expected_discount"], 2200)
        self.assertEqual(rec["rag_sources"][0]["page"], 3)
        source = rec["rag_sources"][0]
        marked = [source["snippet"][start:end] for start, end in source["highlight_ranges"]]
        self.assertEqual(marked, ["배달앱", "배달의민족", "10%", "각 5,000원", "건당 2만원 이상"])
        self.assertIn("공식 앱", rec["rag_sources"][1]["snippet"])
        result = self.notify("[LOCA 365] 12/01 09:10 배달의민족 28,000원 승인").json()
        # Backdated approval now receives the earlier slot. The later one is capped.
        self.assertEqual(result["parsed"]["applied_discount"], 2800)
        tx = self.api.get("/api/cards/card_2/transactions").json()
        self.assertEqual(tx["transactions"][-1]["id"], result["transaction_id"])
        self.assertEqual(sum(t["discount"] for t in tx["transactions"] if t["category"] == "배달"), 5000)
        capped = self.api.post("/api/recommend", json=data).json()
        self.assertEqual(capped["expected_discount"], 0)
        self.assertTrue(any(s["page"] == 6 and "남은 할인한도" in s["snippet"]
                            for s in capped["rag_sources"]))

    def test_merchant_and_classification(self):
        self.assertEqual(rules.categorize_keyword("KTX"), "교통")
        self.assertEqual(rules.categorize_keyword("쿠팡와우"), "구독")
        result = self.notify("[현대카드] 12/18 14:20 롯데시네마 20,000원 일시불 승인").json()
        self.assertEqual(result["parsed"]["merchant"], "롯데시네마")
        # M BOOST is below 500,000 won in the seed wallet.
        self.assertEqual(result["parsed"]["applied_discount"], 0)
        self.assertIn("50만원 미달", result["parsed"]["note"])
        report = self.api.get("/api/report/monthly").json()
        self.assertEqual(report["total_benefit_received"], result["updated_dashboard"]["summary"]["total_benefit"])

    def test_rejected_alerts_do_not_change_totals(self):
        before = self.api.get("/api/cards").json()
        for body in ("12/32 10:00 CU 500원 승인", "12/18 25:09 CU 500원 승인",
                     "CU 0원 승인", "CU -50원 승인", "CU 1,200원 승인취소"):
            with self.subTest(body=body):
                self.assertEqual(self.notify("[현대카드] " + body).status_code, 422)
        self.assertEqual(before, self.api.get("/api/cards").json())

    def test_same_issuer_and_removal(self):
        initial = self.api.get("/api/report/monthly").json()
        card = self.api.post("/api/cards", json={"pdf_id": "pdf_4"}).json()
        self.assertEqual(self.api.post("/api/cards", json={"pdf_id": "pdf_4"}).status_code, 400)
        self.assertEqual(self.notify("[롯데카드] 스타벅스 12,000원 승인").status_code, 422)
        result = self.notify(f"[{card['name']}] 스타벅스 12,000원 승인").json()
        self.assertEqual(result["parsed"]["card_id"], card["id"])
        self.api.delete("/api/cards/" + card["id"]).raise_for_status()
        self.assertEqual(self.api.get("/api/report/monthly").json(), initial)
        self.assertIn("pdf_4", {p["id"] for p in self.api.get("/api/pdfs").json()})



    def empty(self):
        with db.get_conn() as conn:
            conn.execute("DELETE FROM transactions")
            conn.execute("DELETE FROM missed_benefits")

    def recommend(self, merchant, amount=30000):
        res = self.api.post("/api/recommend", json={"merchant": merchant, "amount": amount})
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()

    def approved(self, label, body):
        res = self.notify(f"[{label}] {body} 승인")
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()["parsed"]

    def test_loca_exclusions_and_evidence(self):
        self.api.post("/api/cards", json={"pdf_id": "pdf_4"}).raise_for_status()
        for m in ("택시", "고속버스", "시외버스", "KTX", "수도요금", "땡겨요", "티빙", "쿠팡와우",
                  "SKT 알뜰폰", "한국전력 일반납부", "배달의민족 현장결제"):
            with self.subTest(m=m):
                self.assertEqual(self.recommend(m)["expected_discount"], 0)
        taxi = self.recommend("택시")
        self.assertNotEqual(taxi["best_card_name"], "LOCA 365")
        self.assertTrue(any(s["page"] == 4 and "택시" in s["snippet"] and "제공되지" in s["snippet"]
                            for s in taxi["rag_sources"] if s["card_name"] == "LOCA 365"))
        self.assertTrue(all("연말정산" not in s["snippet"] for s in self.recommend("국세청")["rag_sources"]))
        self.assertEqual(self.recommend("지하철", 19999)["expected_discount"], 0)
        self.assertEqual(self.recommend("지하철", 20000)["expected_discount"], 800)
        self.assertEqual(self.recommend("아파트관리비 자동납부", 50000)["expected_discount"], 5000)
        self.assertEqual(self.recommend("도시가스 자동납부", 50000)["expected_discount"], 0)
        for m in ("택시", "고속버스", "배달의민족 무이자 3개월"):
            row = self.approved("LOCA 365", f"12/18 12:00 {m} 50,000원")
            self.assertFalse(row["is_performance_counted"])
            self.assertEqual(row["reward"], 0)

    def test_loca_once_and_fixed_amount(self):
        self.empty()
        for m, expected in (("넷플릭스 정기결제", 1500), ("멜론", 0),
                            ("KT 자동납부", 2000), ("SKT 자동납부", 0)):
            n = 9900 if m in ("넷플릭스 정기결제", "멜론") else 20000
            self.assertEqual(self.approved("LOCA 365", f"{m} {n}원")["reward"], expected)

    def test_bc_buckets_and_methods(self):
        self.empty()
        for merchant, amount, value in (("쿠팡", 250000, 5000), ("쿠팡이츠", 30000, 0),
                                        ("무신사", 125000, 5000), ("컬리", 125000, 3000),
                                        ("식당", 50000, 0), ("식당 페이북 QR", 50000, 500),
                                        ("해외 직구", 50000, 1000)):
            tx = self.approved("BC카드", f"{merchant} {amount}원")
            self.assertEqual(tx["reward"], value, merchant)
        self.assertEqual(self.api.get("/api/cards").json()["cards"][0]["limit_used"], 13000)

    def test_prior_month_and_new_member(self):
        from datetime import date
        from backend import benefits
        self.empty()
        with db.get_conn() as c:
            for i in (1, 2):
                c.execute("""INSERT INTO transactions(id,timestamp,card_id,merchant,category,amount,discount,is_performance_counted)
                             VALUES (?, '2026-11-03 11:00', ?, '테스트','기타',300000,0,1)""", (f"old{i}",f"card_{i}"))
        for m in ("무신사", "요기요"):
            self.assertEqual(self.recommend(m)["reward"], 0)
        with patch.dict(benefits.DEMO_ISSUED, {"loca": date(2026,11,15), "bc": date(2026,12,1)}):
            self.assertEqual(self.recommend("무신사")["reward"], 1200)
            self.assertEqual(self.recommend("요기요")["reward"], 3000)
        with db.get_conn() as c:
            c.execute("UPDATE transactions SET amount=800000 WHERE id='old1'")
        self.assertEqual(self.recommend("무신사", 250000)["reward"], 10000)

    def test_m_boost_tiers_and_conversion(self):
        self.empty()
        self.assertEqual(self.recommend("스타벅스", 5500)["reward"], 0)
        self.approved("현대카드", "12/14 10:00 이마트 500,000원")
        rec = self.recommend("스타벅스", 5500)
        self.assertEqual((rec["reward"],rec["expected_discount"]), (165,110))
        self.approved("현대카드", "12/15 10:00 이마트 500,000원")
        self.assertEqual(self.recommend("스타벅스", 10000)["reward"], 450)
        self.assertEqual(self.approved("현대카드", "12/16 10:00 쿠팡 온라인 네이버페이 200,000원")["reward"], 10000)
        self.assertEqual(self.approved("현대카드", "12/16 11:00 쿠팡 온라인 네이버페이 200,000원")["reward"], 1500)
        card = self.api.get("/api/cards").json()["cards"][2]
        self.assertEqual((card["limit_used"], card["bonus_points"]), (10000, 10000))
        self.assertEqual(self.recommend("스타벅스", 10000)["reward"], 450)

    def test_fuel(self):
        self.assertEqual(self.recommend("GS칼텍스", 50000)["reward"], 0)
        for i, expected in enumerate([1800,1800,0]):
            tx = self.approved("현대카드", f"12/18 1{i}:00 GS칼텍스 30L 50,000원")
            self.assertEqual(tx["reward"], expected)
        self.assertEqual(self.approved("현대카드", "12/19 10:00 GS칼텍스 LPG 30L 50,000원")["reward"], 0)
        self.assertEqual(self.approved("현대카드", "12/19 11:00 GS칼텍스 80L 160,000원")["reward"], 3000)

    def test_weekly(self):
        self.empty()
        self.api.post("/api/cards", json={"pdf_id":"pdf_4"}).raise_for_status()
        def pay(day, amount):
            return self.approved("롯데 Weekly 체크카드", f"12/{day} 11:00 동네식당 {amount}원")
        self.assertEqual(pay(18,50000)["reward"], 0)
        self.assertEqual(pay(19,20000)["reward"], 100)
        self.assertEqual(self.recommend("12/20 스타벅스",20000)["reward"], 100)
        self.assertEqual(pay(20,20000)["reward"], 100)
        self.assertEqual(pay(26,20000)["reward"], 0)
        self.assertEqual(pay(21,200000)["reward"], 0)
        self.assertEqual(pay(27,20000)["reward"], 400)

    def test_approval_parsing_and_retries(self):
        before = self.api.get("/api/cards").json()["summary"]
        for body in ("승인 불가", "미승인", "결제 예정", "승인 예정", "승인 거절", "승인 요청", "승인 실패", "승인 취소"):
            self.assertEqual(self.notify("[현대카드] CU 5,000원 "+body).status_code,422)
        for body in ("2026-11-20 CU 5,000원", "CU 5,000.50원", "CU 5,000원 10,000원", "CU 누적 5,000원"):
            self.assertEqual(self.notify("[현대카드] "+body+" 승인").status_code,422)
        self.assertEqual(before,self.api.get("/api/cards").json()["summary"])
        msg = "2026-12-18 10:02 누적 500,000원 스타벅스 5,000원 일시불 잔액 100,000원"
        result = self.approved("현대카드", msg)
        self.assertEqual((result["amount"],result["merchant"]), (5000, "스타벅스"))
        self.assertEqual(self.notify("[현대카드] 12/18 10:02 스타벅스 5000원 승인").status_code,422)
        self.assertEqual(self.api.get("/api/cards").json()["summary"]["total_spent"],before["total_spent"]+5000)
        for ref in ("1234", "1235"):
            self.approved("현대카드",f"12/18 11:00 CU 5000원 승인번호 {ref}")

    def test_concurrent_writes_and_duplicates(self):
        from concurrent.futures import ThreadPoolExecutor
        texts = [f"[LOCA 365] 12/18 12:{i:02d} 요기요 30,000원 승인" for i in range(6)]
        with ThreadPoolExecutor(6) as pool:
            replies = list(pool.map(self.notify, texts + texts))
        ok = [r.json() for r in replies if r.status_code == 200]
        self.assertEqual(len({r["transaction_id"] for r in ok}),6)
        self.assertEqual(sum(r.status_code == 422 for r in replies),6)
        self.assertEqual(sum(r["parsed"]["benefit_change"] for r in ok), 2200)
        final = self.api.get("/api/cards/card_2/transactions").json()["transactions"]
        deliveries = [t for t in final if t["category"] == "배달"]
        self.assertEqual(sum(t["discount"] for t in deliveries), 5000)
        self.assertEqual([t["reward"] for t in deliveries], [0, 0, 0, 0, 0, 2200, 2800])
        with db.get_conn() as conn:
            totals = conn.execute("SELECT COUNT(*), SUM(discount) FROM transactions WHERE card_id='card_2' AND category='배달'").fetchone()
            self.assertEqual(tuple(totals), (7, 5000))

    def test_simultaneous_different_merchants_at_same_time(self):
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(self.notify, [f"[LOCA 365] 12/18 11:30 {m} 30,000원 승인"
                                                 for m in ("요기요", "배달의민족")]))
        self.assertEqual(sorted(r.json()["parsed"]["reward"] for r in results), [0, 2200])

    def test_recommendation_matches_simulated_approval(self):
        for merchant,n in (("GS칼텍스 30L",50000), ("무신사",50000), ("12/19 아파트관리비 자동납부",50000)):
            rec = self.recommend(merchant,n)
            stamp = rec["payment_timestamp"][5:].replace("-", "/")
            row = self.approved(rec["best_card_name"], f"{stamp} {rec['merchant']} {n:,}원")
            self.assertEqual(row["reward"],rec["reward"])
            self.assertEqual(row["applied_discount"],rec["expected_discount"])
            self.assertEqual(row["is_performance_counted"], rec["is_performance_counted"])

    def test_fixed_rate_clause_is_visible(self):
        self.empty()
        result = self.recommend("넷플릭스",9900)
        self.assertEqual(result["reward"],1500)
        source = result["rag_sources"][0]
        marks = [source["snippet"][a:b] for a,b in source["highlight_ranges"]]
        self.assertIn("넷플릭스",marks)
        self.assertTrue(any("1,500원" in mark for mark in marks))

    def test_missed_benefits_do_not_reuse_limit(self):
        self.empty()
        for i in (1,2):
            self.approved("현대카드", f"12/18 10:0{i} 배달의민족 50,000원")
        r = self.api.get("/api/report/monthly").json()
        self.assertEqual(r["missed_benefit_amount"],5000)
        self.assertEqual(len(r["missed_cases"]),1)
        self.approved("LOCA 365", "12/18 11:00 요기요 50,000원")
        self.assertEqual(self.api.get("/api/report/monthly").json()["missed_benefit_amount"],0)

    def test_first_source_and_no_reward_explanation(self):
        self.empty()
        self.approved("현대카드", "12/14 10:00 식당 50,000원")
        r = self.recommend("일반서점", 10000)
        self.assertEqual(r["best_card_name"], "LOCA 365")
        self.assertEqual(r["rag_sources"][0]["card_name"], r["best_card_name"])
        self.assertIn("실적 인정", r["rag_sources"][0]["application"])
        self.assertIn("목표", r["reason"])
        self.empty()
        self.approved("LOCA 365", "12/14 10:00 넷플릭스 9,900원")
        self.approved("현대카드", "12/14 10:00 식당 50,000원")
        r = self.recommend("넷플릭스", 9900)
        self.assertIn("월 1회 사용 완료", r["reason"])
        self.assertIn("월 1회", r["rag_sources"][0]["snippet"])

    def test_pages_for_selected_rate_and_cap(self):
        self.empty()
        for name, label in (("컬리", "생활몰"), ("무신사", "패션몰")):
            r = self.recommend(name)
            pages = {s["page"]: s["snippet"] for s in r["rag_sources"]
                     if s["card_name"] == r["best_card_name"]}
            self.assertIn("4%", pages[2])
            self.assertIn(label, " ".join(pages.values()))
            self.assertIn("5,000원", pages[3])
            self.assertIn("13,000원", pages[3])
            self.assertNotIn("26,000원", pages[3])
        for name, target, unrelated in (("한국전력", "전기료", "아파트관리비"),
                                        ("아파트관리비", "아파트관리비", "도시가스"),
                                        ("학습지 오프라인", "학습지", "배달앱")):
            r = self.recommend(name)
            first, second = r["rag_sources"][:2]
            self.assertEqual((first["page"], second["page"]), (3, 4))
            self.assertNotIn(unrelated, first["snippet"])
            marked = [first["snippet"][a:b] for a,b in first["highlight_ranges"]]
            for expected in (target, "10%", "각 5,000원", "건당 2만원 이상"):
                self.assertIn(expected, marked)

    def test_only_applied_m_rate_is_marked(self):
        self.empty()
        for day, expected, other in ((14, "3%", "4.5%"), (15, "4.5%", "3%")):
            self.approved("현대카드", f"12/{day} 09:20 마트 500,000원")
            r = self.recommend("스타벅스", 12000)
            source = r["rag_sources"][0]
            marks = [source["snippet"][a:b] for a,b in source["highlight_ranges"]]
            self.assertIn(expected, marks)
            self.assertNotIn(other, source["snippet"])
            self.assertNotIn("영화", source["snippet"])
            self.assertIn("200 H-Coin", r["rag_sources"][1]["snippet"])
        self.approved("현대카드", "12/16 12:30 해외 직구 200,000원")
        r = self.recommend("온라인 네이버페이")
        self.assertIn("한도 소진", r["reason"])
        self.assertIn("초과 시 기본 적립률", r["rag_sources"][0]["snippet"])
        self.assertIn("0.75%", r["rag_sources"][0]["snippet"])

    def test_channel_and_merchant_evidence(self):
        self.empty()
        for m in ("아이스크림 가게", "교보문고 매장", "배달의민족 매장결제", "넷플릭스 일반구매",
                  "SKT 휴대폰 구매", "롯데마트 페이북카드 IC결제"):
            with self.subTest(m=m):
                r = self.recommend(m)
                self.assertEqual(r["reward"], 0)
                self.assertEqual(r["best_card_name"], r["rag_sources"][0]["card_name"])
                self.assertNotIn("패션몰", str(r["rag_sources"]))
        self.approved("현대카드", "12/14 14:15 이마트 500,000원")
        r = self.recommend("백화점 현장결제 삼성페이", 100000)
        self.assertEqual(r["reward"], 500)
        self.assertIn("0.5%", r["rag_sources"][0]["snippet"])
        self.assertNotIn("온라인 간편결제", r["rag_sources"][0]["snippet"])

    def test_weekly_and_partial_m_cap(self):
        self.empty()
        self.api.post("/api/cards", json={"pdf_id":"pdf_4"}).raise_for_status()
        self.approved("롯데 Weekly 체크카드", "12/14 10:30 서점 100,000원")
        weekly = self.recommend("12/19 서점")
        self.assertIn("1.0%", weekly["rag_sources"][0]["snippet"])
        self.assertNotIn("2.0%", weekly["rag_sources"][0]["snippet"])
        self.approved("현대카드", "12/16 12:30 이마트 500,000원")
        self.approved("현대카드", "12/17 12:30 해외 직구 190,000원")
        r = self.recommend("온라인 네이버페이", 30000)
        self.assertEqual(r["reward"], 600)
        for value in ("5%", "0.5%", "월 1만 M포인트"):
            self.assertIn(value, r["rag_sources"][0]["snippet"])

class RagHighlights(unittest.TestCase):
    def test_similarity_uses_each_excerpt_and_preserves_order(self):
        import numpy as np
        sources = [{"snippet": "한도"}, {"snippet": "결제 혜택"}]
        with patch.object(rag, "_similarity_model") as get_model:
            encode = get_model.return_value.encode
            encode.return_value = np.array([[1, 0], [0, 1], [0.8, 0.6]])
            result = rag._score_sources(sources, "컬리", "쇼핑", 30000)
            self.assertEqual(encode.call_args.args[0][1:], ["한도", "결제 혜택"])
            self.assertEqual([(s["snippet"], s["similarity"]) for s in result],
                             [("한도", 0), ("결제 혜택", 0.8)])

    def test_offline_character_similarity_is_labelled(self):
        with patch.object(rag, "_similarity_model", return_value=None):
            r = rag._score_sources([{"snippet": "배달의민족"}, {"snippet": "영화관"}],
                                   "배달의민족", "배달", 28000)
        self.assertEqual(r[0]["similarity_method"], "character")
        self.assertGreater(r[0]["similarity"], r[1]["similarity"])

    def test_only_relevant_row_and_whole_decimal_rates(self):
        excerpt = "커피전문점 3% 4.5%\n편의점, 학원 1% 1.5%\n외식, 통신 0.7% 1.05%"
        ranges = rag._highlight_ranges(excerpt, "GS25 역삼점", "편의점")
        self.assertEqual([excerpt[a:b] for a, b in ranges], ["편의점", "1%", "1.5%"])

    def test_shared_row_continues_on_next_line(self):
        excerpt = "커피(스타벅스/폴바셋/이디야), \n베이커리(파리바게뜨) 3% 4.5%\n대중교통 2% 3%"
        ranges = rag._highlight_ranges(excerpt, "스타벅스", "카페")
        self.assertEqual([excerpt[a:b] for a, b in ranges], ["커피", "스타벅스", "3%", "4.5%"])

    def test_rate_in_unrelated_clause_is_not_marked(self):
        excerpt = "배달앱 혜택 제외, 편의점 10% 할인"
        ranges = rag._highlight_ranges(excerpt, "배달의민족", "배달")
        self.assertEqual([excerpt[a:b] for a, b in ranges], ["배달앱"])
