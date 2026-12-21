"""SQLite DB 연결 및 CRUD — 약관 지식 DB(pdfs)와 사용자 보유 카드(cards) 분리 구조."""

import json
import sqlite3
from contextlib import contextmanager
from typing import List, Optional, Tuple
from datetime import date, timedelta

from backend import benefits, rules

from backend.config import DB_PATH, REPORT_MONTH


@contextmanager
def get_conn():
    conn = sqlite3.connect(DB_PATH, timeout=20)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    with get_conn() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS pdfs (
                id TEXT PRIMARY KEY,
                card_id TEXT,
                card_name TEXT NOT NULL,
                issuer TEXT NOT NULL DEFAULT '',
                card_type TEXT NOT NULL DEFAULT '보유 카드',
                color TEXT NOT NULL DEFAULT '#1E40AF',
                annual_fee INTEGER NOT NULL DEFAULT 15000,
                target_spending INTEGER NOT NULL DEFAULT 300000,
                max_discount INTEGER NOT NULL DEFAULT 20000,
                filename TEXT NOT NULL,
                uploaded_at TEXT NOT NULL,
                extracted_tags TEXT NOT NULL,
                rules_json TEXT NOT NULL DEFAULT '{}',
                chunks INTEGER DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS cards (
                id TEXT PRIMARY KEY,
                pdf_id TEXT,
                name TEXT NOT NULL,
                issuer TEXT NOT NULL,
                card_type TEXT,
                color TEXT NOT NULL,
                annual_fee INTEGER NOT NULL,
                target_spending INTEGER NOT NULL,
                max_discount INTEGER NOT NULL,
                main_benefits TEXT NOT NULL,
                rules_json TEXT NOT NULL DEFAULT '{}'
            );

            CREATE TABLE IF NOT EXISTS transactions (
                id TEXT PRIMARY KEY,
                timestamp TEXT NOT NULL,
                card_id TEXT NOT NULL REFERENCES cards(id) ON DELETE CASCADE,
                merchant TEXT NOT NULL,
                category TEXT NOT NULL,
                amount INTEGER NOT NULL,
                discount INTEGER NOT NULL,
                is_performance_counted INTEGER NOT NULL
            );

            CREATE TABLE IF NOT EXISTS missed_benefits (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                date TEXT NOT NULL,
                merchant TEXT NOT NULL,
                amount INTEGER NOT NULL,
                used_card TEXT NOT NULL,
                better_card TEXT NOT NULL,
                missed_amount INTEGER NOT NULL
            );
            """
        )

        migrate_estimates = "approval_no" not in {r["name"] for r in conn.execute("PRAGMA table_info(transactions)")}
        if migrate_estimates:
            conn.execute("ALTER TABLE transactions ADD COLUMN approval_no TEXT NOT NULL DEFAULT ''")

        # Safe migrations for existing DB files
        pdf_cols = {r["name"] for r in conn.execute("PRAGMA table_info(pdfs)").fetchall()}
        pdf_migrations = [
            ("issuer", "TEXT NOT NULL DEFAULT ''"),
            ("card_type", "TEXT NOT NULL DEFAULT '보유 카드'"),
            ("color", "TEXT NOT NULL DEFAULT '#1E40AF'"),
            ("image_url", "TEXT NOT NULL DEFAULT ''"),
            ("annual_fee", "INTEGER NOT NULL DEFAULT 15000"),
            ("target_spending", "INTEGER NOT NULL DEFAULT 300000"),
            ("max_discount", "INTEGER NOT NULL DEFAULT 20000"),
            ("rules_json", "TEXT NOT NULL DEFAULT '{}'"),
        ]
        for col, col_def in pdf_migrations:
            if col not in pdf_cols:
                conn.execute(f"ALTER TABLE pdfs ADD COLUMN {col} {col_def}")

        card_cols = {r["name"] for r in conn.execute("PRAGMA table_info(cards)").fetchall()}
        if "rules_json" not in card_cols:
            conn.execute("ALTER TABLE cards ADD COLUMN rules_json TEXT NOT NULL DEFAULT '{}'")
        if "pdf_id" not in card_cols:
            conn.execute("ALTER TABLE cards ADD COLUMN pdf_id TEXT")
        if "image_url" not in card_cols:
            conn.execute("ALTER TABLE cards ADD COLUMN image_url TEXT NOT NULL DEFAULT ''")

        if migrate_estimates:
            refresh_estimates(conn, snapshot(conn))


def seed_virtual_user_demo() -> None:
    """
    실제 학습된 공식 PDF 3장(BC바로카드 페이북카드, LOCA 365, SC제일은행-현대카드 M BOOST)을 기반으로
    '이미 몇 달째 사용 중인 가상 사용자'의 12월 지갑·결제 내역·놓친 혜택을 채웁니다.
    거래별 예상 혜택과 실적은 PDF 정책에 따라 다시 계산합니다.
    (학습된 pdfs 테이블과 Chroma 벡터는 절대 건드리지 않습니다.)
    """
    with get_conn() as conn:
        pdfs = {
            r["id"]: dict(r)
            for r in conn.execute("SELECT * FROM pdfs ORDER BY rowid ASC").fetchall()
        }
        if not pdfs:
            return

        # 시연용 기본 지갑 카드 3장: pdf_1(BC 페이북), pdf_2(LOCA 365), pdf_5(현대카드 M BOOST)
        # (pdf_4 롯데 Weekly 체크카드는 [내 카드] 탭에서 시연 중 추가 가능하도록 카탈로그에 대기)
        wallet_pdf_ids = [pid for pid in ("pdf_1", "pdf_2", "pdf_5") if pid in pdfs]
        if not wallet_pdf_ids:
            wallet_pdf_ids = list(pdfs.keys())[:3]

        pdf_to_card_id: Dict[str, str] = {}
        card_types = {
            "pdf_1": "온라인쇼핑 주력",
            "pdf_2": "공과금·배달 특화",
            "pdf_5": "카페·편의점 서브",
        }
        for idx, pid in enumerate(wallet_pdf_ids, start=1):
            p = pdfs[pid]
            cid = f"card_{idx}"
            pdf_to_card_id[pid] = cid
            conn.execute(
                """
                INSERT INTO cards (
                    id, pdf_id, name, issuer, card_type, color, image_url,
                    annual_fee, target_spending, max_discount, main_benefits, rules_json
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    cid,
                    pid,
                    p["card_name"],
                    p["issuer"] or p["card_name"].split(" ")[0],
                    card_types.get(pid, "보유 카드"),
                    p["color"],
                    p.get("image_url") or "",
                    int(p["annual_fee"]),
                    int(p["target_spending"]),
                    int(p["max_discount"]),
                    p["extracted_tags"],
                    p["rules_json"],
                ),
            )

        c1 = pdf_to_card_id.get("pdf_1")
        c2 = pdf_to_card_id.get("pdf_2")
        c3 = pdf_to_card_id.get("pdf_5")
        if not (c1 and c2 and c3):
            return

        demo_txs = [
            ("tx_14", "2026-12-18 08:50", c3, "스타벅스", "카페", 12000, 360, 1),
            ("tx_13", "2026-12-17 21:10", c1, "쿠팡", "쇼핑", 75000, 3000, 1),
            ("tx_12", "2026-12-16 09:00", c2, "한국전력", "공과금", 50000, 5000, 1),
            ("tx_11", "2026-12-15 12:40", c3, "GS25", "편의점", 8000, 80, 1),
            ("tx_10", "2026-12-14 19:30", c1, "무신사", "쇼핑", 100000, 4000, 1),
            ("tx_9",  "2026-12-12 20:10", c2, "배달의민족", "배달", 28000, 2800, 1),
            ("tx_8",  "2026-12-11 19:40", c3, "쿠팡", "쇼핑", 100000, 500, 1),
            ("tx_7",  "2026-12-10 13:20", c1, "네이버쇼핑", "쇼핑", 50000, 2000, 1),
            ("tx_6",  "2026-12-08 08:30", c2, "지하철", "교통", 42000, 4200, 1),
            ("tx_5",  "2026-12-06 18:00", c1, "올리브영", "기타", 140000, 1400, 1),
            ("tx_4",  "2026-12-05 14:20", c2, "넷플릭스", "구독", 15000, 1500, 1),
            ("tx_3",  "2026-12-04 20:15", c3, "배달의민족", "배달", 30000, 150, 1),
            ("tx_2",  "2026-12-02 15:00", c2, "이마트", "마트", 225000, 0, 1),
            ("tx_1",  "2026-12-01 18:30", c3, "코스트코", "기타", 190000, 950, 1),
        ]
        for row in demo_txs:
            conn.execute(
                """
                INSERT INTO transactions (id, timestamp, card_id, merchant, category, amount, discount, is_performance_counted)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                row,
            )

        refresh_estimates(conn, snapshot(conn))


def reset_db() -> None:
    """사용자 데이터(지갑·결제내역·놓친혜택)를 가상 사용자 시연 초기 상태로 복구합니다. 학습된 약관 상품 DB(pdfs)는 보존합니다."""
    with get_conn() as conn:
        conn.execute("DELETE FROM transactions")
        conn.execute("DELETE FROM missed_benefits")
        conn.execute("DELETE FROM cards")
        conn.execute("DELETE FROM sqlite_sequence WHERE name='missed_benefits'")
    seed_virtual_user_demo()


def _next_seq(conn: sqlite3.Connection, table: str, prefix: str) -> str:
    rows = conn.execute(f"SELECT id FROM {table}").fetchall()
    max_num = 0
    for r in rows:
        val = str(r["id"])
        if val.startswith(prefix):
            tail = val[len(prefix):]
            if tail.isdigit():
                max_num = max(max_num, int(tail))
    return f"{prefix}{max_num + 1}"


# =====================================================================
# 약관 PDF 카탈로그 (탭 4)
# =====================================================================


def insert_pdf_catalog(
    card_name: str,
    issuer: str,
    card_type: str,
    color: str,
    annual_fee: int,
    target_spending: int,
    max_discount: int,
    main_benefits: List[str],
    rules_obj: dict,
    filename: str,
    uploaded_at: str,
    chunks: int = 0,
) -> dict:
    """탭 4 약관 DB에만 저장합니다 (탭 1 사용자 지갑에는 자동 추가하지 않음)."""
    with get_conn() as conn:
        pdf_id = _next_seq(conn, "pdfs", "pdf_")
        conn.execute(
            """
            INSERT INTO pdfs (
                id, card_id, card_name, issuer, card_type, color,
                annual_fee, target_spending, max_discount,
                filename, uploaded_at, extracted_tags, rules_json, chunks
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                pdf_id,
                pdf_id,
                card_name,
                issuer,
                card_type,
                color,
                annual_fee,
                target_spending,
                max_discount,
                filename,
                uploaded_at,
                json.dumps(main_benefits, ensure_ascii=False),
                json.dumps(rules_obj, ensure_ascii=False),
                chunks,
            ),
        )

        # 만약 사용자가 먼저 약관 없이 같은 이름의 카드를 탭 1에 추가해 두었다면, 새 PDF 정보로 자동 연동!
        existing_cards = conn.execute(
            "SELECT id, name FROM cards WHERE pdf_id IS NULL OR pdf_id = ''"
        ).fetchall()
        norm_new = card_name.replace(" ", "").upper()
        for c in existing_cards:
            norm_c = c["name"].replace(" ", "").upper()
            if norm_c and (norm_c in norm_new or norm_new in norm_c):
                conn.execute(
                    """
                    UPDATE cards
                    SET pdf_id = ?, issuer = ?, card_type = ?, color = ?,
                        annual_fee = ?, target_spending = ?, max_discount = ?,
                        main_benefits = ?, rules_json = ?
                    WHERE id = ?
                    """,
                    (
                        pdf_id,
                        issuer,
                        card_type,
                        color,
                        annual_fee,
                        target_spending,
                        max_discount,
                        json.dumps(main_benefits, ensure_ascii=False),
                        json.dumps(rules_obj, ensure_ascii=False),
                        c["id"],
                    ),
                )

    return {
        "id": pdf_id,
        "card_id": pdf_id,
        "card_name": card_name,
        "filename": filename,
        "uploaded_at": uploaded_at,
        "extracted_tags": main_benefits,
        "chunks": chunks,
    }


def update_pdf_chunks(pdf_id: str, chunks: int) -> None:
    with get_conn() as conn:
        conn.execute("UPDATE pdfs SET chunks = ? WHERE id = ?", (chunks, pdf_id))


def update_pdf_image(pdf_id: str, image_url: str) -> bool:
    """Update image_url on both pdfs catalog and any linked user wallet cards."""
    with get_conn() as conn:
        cur = conn.execute("UPDATE pdfs SET image_url = ? WHERE id = ?", (image_url, pdf_id))
        if cur.rowcount == 0:
            return False
        conn.execute("UPDATE cards SET image_url = ? WHERE pdf_id = ?", (image_url, pdf_id))
        return True


def list_pdfs() -> List[dict]:
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT id, card_id, card_name, issuer, color, image_url, annual_fee, filename, uploaded_at, extracted_tags, chunks
            FROM pdfs
            ORDER BY rowid DESC
            """
        ).fetchall()
    return [
        {
            "id": r["id"],
            "card_id": r["card_id"],
            "card_name": r["card_name"],
            "issuer": r["issuer"],
            "color": r["color"],
            "image_url": r["image_url"] or None,
            "annual_fee": int(r["annual_fee"]),
            "filename": r["filename"],
            "uploaded_at": r["uploaded_at"],
            "extracted_tags": benefits.TAGS.get(benefits.edition(r["filename"]), json.loads(r["extracted_tags"])),
            "chunks": r["chunks"],
        }
        for r in rows
    ]


def get_pdf_by_id(pdf_id: str) -> Optional[dict]:
    with get_conn() as conn:
        r = conn.execute("SELECT * FROM pdfs WHERE id = ?", (pdf_id,)).fetchone()
    if not r:
        return None
    d = dict(r)
    d["extracted_tags"] = json.loads(d["extracted_tags"])
    d["rules_obj"] = json.loads(d.get("rules_json") or "{}")
    return d


def find_matching_pdf_by_name(card_name: str) -> Optional[dict]:
    norm_q = card_name.replace(" ", "").upper()
    if not norm_q:
        return None
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM pdfs ORDER BY rowid DESC").fetchall()
    for r in rows:
        norm_p = r["card_name"].replace(" ", "").upper()
        if norm_q == norm_p or norm_q in norm_p or norm_p in norm_q:
            d = dict(r)
            d["extracted_tags"] = json.loads(d["extracted_tags"])
            d["rules_obj"] = json.loads(d.get("rules_json") or "{}")
            return d
    return None


def delete_pdf_only(pdf_id: str) -> bool:
    """탭 4 약관 DB에서 PDF만 삭제합니다 (이미 지갑에 등록된 카드의 pdf_id 연결은 해제)."""
    with get_conn() as conn:
        cur = conn.execute("DELETE FROM pdfs WHERE id = ?", (pdf_id,))
        if cur.rowcount == 0:
            return False
        conn.execute("UPDATE cards SET pdf_id = NULL WHERE pdf_id = ?", (pdf_id,))
        return True


# =====================================================================
# 사용자 보유 카드 지갑 (탭 1)
# =====================================================================


def add_user_card(
    card_name: Optional[str] = None,
    pdf_id: Optional[str] = None,
    fallback_color: str = "#334155",
) -> dict:
    """
    사용자가 탭 1에서 직접 내 카드를 추가합니다.
    - pdf_id가 주어지거나, 입력한 card_name과 일치하는 약관 PDF가 있으면 해당 PDF 정보를 자동 연동합니다.
    - 일치하는 PDF가 없으면 '약관 미등록' 상태로 추가합니다.
    """
    pdf_rec = None
    if pdf_id:
        pdf_rec = get_pdf_by_id(pdf_id)
        if not pdf_rec:
            raise ValueError("선택한 약관 PDF를 찾을 수 없어요.")
    elif card_name and card_name.strip():
        pdf_rec = find_matching_pdf_by_name(card_name.strip())
    else:
        raise ValueError("추가할 카드명을 입력하거나 약관 PDF를 선택해 주세요.")

    with get_conn() as conn:
        card_id = _next_seq(conn, "cards", "card_")
        if pdf_rec:
            # Prevent exact duplicate of same pdf_id in user's wallet
            dup = conn.execute(
                "SELECT id FROM cards WHERE pdf_id = ?", (pdf_rec["id"],)
            ).fetchone()
            if dup:
                raise ValueError(f"'{pdf_rec['card_name']}' 카드는 이미 내 보유 카드에 추가되어 있어요.")

            name = pdf_rec["card_name"]
            issuer = pdf_rec["issuer"] or name.split(" ")[0].replace("카드", "")
            card_type = pdf_rec["card_type"] or "약관 연동됨"
            color = pdf_rec["color"] or fallback_color
            image_url = pdf_rec.get("image_url") or ""
            annual_fee = int(pdf_rec["annual_fee"])
            target_spending = int(pdf_rec["target_spending"])
            max_discount = int(pdf_rec["max_discount"])
            main_benefits = pdf_rec["extracted_tags"]
            rules_obj = pdf_rec["rules_obj"]
            linked_pdf_id = pdf_rec["id"]
        else:
            name = card_name.strip()
            dup = conn.execute(
                "SELECT id FROM cards WHERE LOWER(name) = LOWER(?)", (name,)
            ).fetchone()
            if dup:
                raise ValueError(f"'{name}' 카드는 이미 내 보유 카드에 추가되어 있어요.")

            issuer = name.split(" ")[0].replace("카드", "")
            card_type = "약관 미등록"
            color = fallback_color
            image_url = ""
            annual_fee = 0
            target_spending = 300000
            max_discount = 0
            main_benefits = ["약관 PDF 미등록"]
            rules_obj = {"perf_excluded": ["세금"], "rules": {}}
            linked_pdf_id = None

        conn.execute(
            """
            INSERT INTO cards (
                id, pdf_id, name, issuer, card_type, color, image_url,
                annual_fee, target_spending, max_discount, main_benefits, rules_json
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                card_id,
                linked_pdf_id,
                name,
                issuer,
                card_type,
                color,
                image_url,
                annual_fee,
                target_spending,
                max_discount,
                json.dumps(main_benefits, ensure_ascii=False),
                json.dumps(rules_obj, ensure_ascii=False),
            ),
        )

        refresh_estimates(conn, snapshot(conn))

    return {
        "id": card_id,
        "pdf_id": linked_pdf_id,
        "name": name,
        "has_pdf": linked_pdf_id is not None,
    }


def delete_user_card(card_id: str) -> bool:
    """내 지갑(탭 1)에서 카드만 제거합니다 (탭 4 약관 DB는 그대로 유지)."""
    with get_conn() as conn:
        conn.execute("DELETE FROM missed_benefits WHERE used_card = (SELECT name FROM cards WHERE id = ?)", (card_id,))
        conn.execute("DELETE FROM transactions WHERE card_id = ?", (card_id,))
        cur = conn.execute("DELETE FROM cards WHERE id = ?", (card_id,))
        if cur.rowcount:
            refresh_estimates(conn, snapshot(conn))
        return cur.rowcount > 0


# =====================================================================
# 집계 / 거래 / 놓친 혜택 조회
# =====================================================================


def snapshot(conn, month=REPORT_MONTH):
    """Read one consistent view. Stored estimates are a cache, never the input for pricing."""
    if not conn.in_transaction:
        conn.execute("BEGIN")
    previous = (date.fromisoformat(month + "-01") - timedelta(days=1)).isoformat()[:7]
    prior = {r["card_id"]: r["spent"] for r in conn.execute(
        """SELECT card_id, SUM(CASE WHEN is_performance_counted THEN amount ELSE 0 END) spent
           FROM transactions WHERE timestamp LIKE ? GROUP BY card_id""", (previous + "%",))}
    grouped = {}
    for r in conn.execute("SELECT * FROM transactions WHERE timestamp LIKE ? ORDER BY timestamp, rowid", (month + "%",)):
        tx = dict(r)
        tx["category"] = rules.categorize_keyword(tx["merchant"])
        grouped.setdefault(tx["card_id"], []).append(tx)
    cards = []
    for row in conn.execute("""SELECT c.*, p.filename FROM cards c LEFT JOIN pdfs p ON c.pdf_id=p.id
                               ORDER BY c.rowid"""):
        c = dict(row)
        c.pop("rules_json")
        c["kind"] = benefits.edition(c["filename"])
        c["prior"] = prior.get(c["id"])
        c["main_benefits"] = json.loads(c["main_benefits"])
        rows = grouped.get(c["id"], [])
        for tx in rows:
            tx["card_name"] = c["name"]
        cards.append(benefits.settle(c, rows))
    return cards


def get_cards_with_aggregates(month: str = REPORT_MONTH) -> List[dict]:
    with get_conn() as conn:
        return snapshot(conn, month)


def dashboard(cards, month=REPORT_MONTH):
    total = sum(c["total_spent"] for c in cards)
    benefit = sum(c["used_discount"] for c in cards)
    rows = [t for c in cards for t in c["transactions"]]
    rows.sort(key=lambda t: (t["timestamp"], int(t["id"][3:]) if t["id"][3:].isdigit() else 0), reverse=True)
    return {
        "summary": {"month": month, "total_spent": total, "total_benefit": benefit,
                    "picking_rate": round(100 * benefit / total, 2) if total else 0},
        "cards": cards, "recent_transactions": rows[:10],
    }


def get_dashboard_status(month: str = REPORT_MONTH) -> dict:
    return dashboard(get_cards_with_aggregates(month), month)


def get_card_transactions_detail(card_id: str, month: str = REPORT_MONTH) -> Optional[dict]:
    card = next((c for c in get_cards_with_aggregates(month) if c["id"] == card_id), None)
    if not card:
        return None
    txs = card["transactions"][::-1]
    return {
        "card_id": card_id, "card_name": card["name"], "month": month,
        "counted_total": card["counted_total"], "excluded_total": card["total_spent"] - card["counted_total"],
        "discount_total": card["used_discount"], "transaction_count": len(txs), "transactions": txs,
        "bonus_points": card["bonus_points"],
    }


def refresh_estimates(conn, cards):
    # Backdated approvals and changes of tier can affect earlier estimates.
    conn.executemany("""UPDATE transactions SET discount=?, is_performance_counted=?, category=?
                        WHERE id=? AND (discount<>? OR is_performance_counted<>? OR category<>?)""",
                     [(t["discount"], t["counted"], t["category"], t["id"],
                       t["discount"], t["counted"], t["category"]) for c in cards for t in c["transactions"]])
    cases = benefits.missed_cases(cards)
    conn.execute("DELETE FROM missed_benefits WHERE date LIKE ?", (REPORT_MONTH + "%",))
    conn.executemany("""INSERT INTO missed_benefits (date, merchant, amount, used_card, better_card, missed_amount)
                        VALUES (:date,:merchant,:amount,:used_card,:better_card,:missed_amount)""", cases)
    return cases


def record_alert(text):
    # Reserve the write lock BEFORE duplicate checks, ID allocation and cap evaluation.
    with get_conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        cards = snapshot(conn)
        parsed = rules.parse_alert_regex(text, cards)
        card = parsed["card"]
        ref = parsed["approval_no"]
        for tx in card["transactions"]:
            if ref and tx["approval_no"]:
                duplicate = ref == tx["approval_no"]
            else:
                duplicate = (tx["timestamp"] == parsed["timestamp"] and tx["amount"] == parsed["amount"]
                             and benefits.compact(tx["merchant"]) == benefits.compact(parsed["merchant"]))
            if duplicate:
                raise ValueError("이미 반영한 승인입니다. 별도 결제라면 승인번호 또는 초 단위 시간을 확인해 주세요.")
        tx_id = _next_seq(conn, "transactions", "tx_")
        conn.execute("""INSERT INTO transactions
                     (id, timestamp, card_id, merchant, category, amount, discount, is_performance_counted, approval_no)
                     VALUES (?,?,?,?,?,?,0,0,?)""",
                     (tx_id, parsed["timestamp"], card["id"], parsed["merchant"],
                      rules.categorize_keyword(parsed["merchant"]), parsed["amount"], ref))
        updated = snapshot(conn)
        cases = refresh_estimates(conn, updated)
        row = next(t for c in updated for t in c["transactions"] if t["id"] == tx_id)
        current = next(c for c in updated if c["id"] == card["id"])
        row["benefit_change"] = current["used_discount"] - card["used_discount"]
        missed = next((m for m in cases if m["tx_id"] == tx_id), None)
        return row, missed, dashboard(updated)


def get_missed_benefits_summary(month: str = REPORT_MONTH, cards=None) -> Tuple[int, List[dict]]:
    cases = benefits.missed_cases(get_cards_with_aggregates(month) if cards is None else cards)
    return sum(c["missed_amount"] for c in cases), cases[:3]
