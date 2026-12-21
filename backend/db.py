"""SQLite DB 연결 및 CRUD — 약관 지식 DB(pdfs)와 사용자 보유 카드(cards) 분리 구조."""

import json
import sqlite3
from contextlib import contextmanager
from typing import Dict, List, Optional, Tuple

from backend.config import DB_PATH, REPORT_MONTH


@contextmanager
def get_conn():
    conn = sqlite3.connect(DB_PATH)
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


def seed_virtual_user_demo() -> None:
    """
    실제 학습된 공식 PDF 3장(BC바로카드 페이북카드, LOCA 365, SC제일은행-현대카드 M BOOST)을 기반으로
    '이미 몇 달째 사용 중인 가상 사용자'의 12월 지갑·결제 내역·놓친 혜택을 채웁니다.
    모든 할인액은 각 카드 실제 약관의 항목별·월 통합 한도 이내로 정확히 일치합니다.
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

        # 실제 약관 항목별 월 한도(LOCA 365 항목별 5,000원, BC 페이북 40만 구간 종합몰 5,000원/패션몰 5,000원) 100% 준수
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

        n1 = pdfs["pdf_1"]["card_name"]
        n2 = pdfs["pdf_2"]["card_name"]
        n3 = pdfs["pdf_5"]["card_name"]
        demo_missed = [
            ("2026-12-11", "쿠팡", 100000, n3, n1, 3500),
            ("2026-12-04", "배달의민족", 30000, n3, n2, 2850),
            ("2026-12-01", "코스트코", 190000, n3, n1, 950),
        ]
        for m in demo_missed:
            conn.execute(
                """
                INSERT INTO missed_benefits (date, merchant, amount, used_card, better_card, missed_amount)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                m,
            )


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
            "extracted_tags": json.loads(r["extracted_tags"]),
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

    return {
        "id": card_id,
        "pdf_id": linked_pdf_id,
        "name": name,
        "has_pdf": linked_pdf_id is not None,
    }


def delete_user_card(card_id: str) -> bool:
    """내 지갑(탭 1)에서 카드만 제거합니다 (탭 4 약관 DB는 그대로 유지)."""
    with get_conn() as conn:
        conn.execute("DELETE FROM transactions WHERE card_id = ?", (card_id,))
        cur = conn.execute("DELETE FROM cards WHERE id = ?", (card_id,))
        return cur.rowcount > 0


# =====================================================================
# 집계 / 거래 / 놓친 혜택 조회
# =====================================================================


def get_cards_with_aggregates(month: str = REPORT_MONTH) -> List[dict]:
    month_prefix = f"{month}%"
    with get_conn() as conn:
        cards_rows = conn.execute("SELECT * FROM cards ORDER BY rowid ASC").fetchall()
        tx_rows = conn.execute(
            """
            SELECT card_id,
                   COALESCE(SUM(CASE WHEN is_performance_counted = 1 THEN amount ELSE 0 END), 0) AS counted_spent,
                   COALESCE(SUM(discount), 0) AS used_discount,
                   COALESCE(SUM(amount), 0) AS total_spent
            FROM transactions
            WHERE timestamp LIKE ?
            GROUP BY card_id
            """,
            (month_prefix,),
        ).fetchall()

    agg_map = {r["card_id"]: dict(r) for r in tx_rows}
    result: List[dict] = []
    for r in cards_rows:
        agg = agg_map.get(r["id"], {"counted_spent": 0, "used_discount": 0, "total_spent": 0})
        try:
            rules_obj = json.loads(r["rules_json"] or "{}")
        except Exception:
            rules_obj = {}
        result.append(
            {
                "id": r["id"],
                "pdf_id": r["pdf_id"],
                "name": r["name"],
                "issuer": r["issuer"],
                "card_type": r["card_type"],
                "color": r["color"],
                "image_url": r["image_url"] or None,
                "annual_fee": int(r["annual_fee"]),
                "target_spending": int(r["target_spending"]),
                "max_discount": int(r["max_discount"]),
                "main_benefits": json.loads(r["main_benefits"]),
                "rules": rules_obj,
                "current_spending": int(agg["counted_spent"]),
                "used_discount": int(agg["used_discount"]),
                "total_spent": int(agg["total_spent"]),
            }
        )
    return result


def get_sub_category_used_map(month: str = REPORT_MONTH) -> Dict[Tuple[str, str], int]:
    month_prefix = f"{month}%"
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT card_id, category, COALESCE(SUM(discount), 0) AS used
            FROM transactions
            WHERE timestamp LIKE ?
            GROUP BY card_id, category
            """,
            (month_prefix,),
        ).fetchall()
    return {(r["card_id"], r["category"]): int(r["used"]) for r in rows}


def get_transactions(
    month: str = REPORT_MONTH,
    card_id: Optional[str] = None,
    limit: Optional[int] = None,
) -> List[dict]:
    month_prefix = f"{month}%"
    params: list = [month_prefix]
    where = "t.timestamp LIKE ?"
    if card_id:
        where += " AND t.card_id = ?"
        params.append(card_id)

    sql = f"""
        SELECT t.id, t.timestamp, t.card_id, c.name AS card_name,
               t.merchant, t.category, t.amount, t.discount, t.is_performance_counted
        FROM transactions t
        JOIN cards c ON t.card_id = c.id
        WHERE {where}
        ORDER BY t.timestamp DESC, t.rowid DESC
    """
    if limit is not None:
        sql += " LIMIT ?"
        params.append(limit)

    with get_conn() as conn:
        rows = conn.execute(sql, params).fetchall()

    return [
        {
            "id": r["id"],
            "timestamp": r["timestamp"],
            "card_id": r["card_id"],
            "card_name": r["card_name"],
            "merchant": r["merchant"],
            "category": r["category"],
            "amount": int(r["amount"]),
            "discount": int(r["discount"]),
            "is_performance_counted": bool(r["is_performance_counted"]),
        }
        for r in rows
    ]


def get_dashboard_status(month: str = REPORT_MONTH) -> dict:
    cards = get_cards_with_aggregates(month)
    total_spent = sum(c["total_spent"] for c in cards)
    total_benefit = sum(c["used_discount"] for c in cards)
    picking_rate = round((total_benefit / total_spent) * 100, 2) if total_spent > 0 else 0.0
    recent = get_transactions(month=month, limit=10)

    public_cards = [
        {
            "id": c["id"],
            "name": c["name"],
            "card_type": c["card_type"],
            "color": c["color"],
            "image_url": c.get("image_url") or None,
            "annual_fee": c["annual_fee"],
            "current_spending": c["current_spending"],
            "target_spending": c["target_spending"],
            "used_discount": c["used_discount"],
            "max_discount": c["max_discount"],
            "main_benefits": c["main_benefits"],
        }
        for c in cards
    ]

    return {
        "summary": {
            "month": month,
            "total_spent": total_spent,
            "total_benefit": total_benefit,
            "picking_rate": picking_rate,
        },
        "cards": public_cards,
        "recent_transactions": recent,
    }


def get_card_transactions_detail(card_id: str, month: str = REPORT_MONTH) -> Optional[dict]:
    cards = get_cards_with_aggregates(month)
    card = next((c for c in cards if c["id"] == card_id), None)
    if not card:
        return None
    txs = get_transactions(month=month, card_id=card_id, limit=None)
    return {
        "card_id": card["id"],
        "card_name": card["name"],
        "month": month,
        "counted_total": card["current_spending"],
        "excluded_total": card["total_spent"] - card["current_spending"],
        "discount_total": card["used_discount"],
        "transaction_count": len(txs),
        "transactions": txs,
    }


def insert_transaction_and_missed(
    timestamp: str,
    card_id: str,
    merchant: str,
    category: str,
    amount: int,
    discount: int,
    is_performance_counted: bool,
    missed: Optional[dict] = None,
) -> str:
    with get_conn() as conn:
        tx_id = _next_seq(conn, "transactions", "tx_")
        conn.execute(
            """
            INSERT INTO transactions (id, timestamp, card_id, merchant, category, amount, discount, is_performance_counted)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                tx_id,
                timestamp,
                card_id,
                merchant,
                category,
                amount,
                discount,
                1 if is_performance_counted else 0,
            ),
        )
        if missed:
            conn.execute(
                """
                INSERT INTO missed_benefits (date, merchant, amount, used_card, better_card, missed_amount)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    missed["date"],
                    missed["merchant"],
                    missed["amount"],
                    missed["used_card"],
                    missed["better_card"],
                    missed["missed_amount"],
                ),
            )
    return tx_id


def get_missed_benefits_summary(month: str = REPORT_MONTH) -> Tuple[int, List[dict]]:
    month_prefix = f"{month}%"
    with get_conn() as conn:
        total_row = conn.execute(
            "SELECT COALESCE(SUM(missed_amount), 0) AS total FROM missed_benefits WHERE date LIKE ?",
            (month_prefix,),
        ).fetchone()
        top_rows = conn.execute(
            """
            SELECT date, merchant, amount, used_card, better_card, missed_amount
            FROM missed_benefits
            WHERE date LIKE ?
            ORDER BY missed_amount DESC, id DESC
            LIMIT 3
            """,
            (month_prefix,),
        ).fetchall()
    return int(total_row["total"]), [dict(r) for r in top_rows]
