"""FastAPI 애플리케이션 엔트리포인트 — 약관 PDF DB(탭 4)와 내 보유 카드(탭 1) 분리 구조."""

from contextlib import asynccontextmanager
from pathlib import Path
from typing import List

from urllib.parse import urlparse

from fastapi import APIRouter, FastAPI, File, HTTPException, UploadFile
from fastapi.staticfiles import StaticFiles

from backend import agent, db, rag, rules
from backend.config import DEMO_DAY, DEMO_MONTH, PDF_DIR, REPORT_MONTH, REPORT_YEAR, STATIC_DIR
from backend.schemas import (
    AddUserCardRequest,
    AddUserCardResponse,
    CardTransactionsResponse,
    DashboardResponse,
    DeleteCardResponse,
    DeletePdfResponse,
    MonthlyReportResponse,
    NotifyRequest,
    NotifyResponse,
    PdfListItem,
    PdfUploadResponse,
    RecommendRequest,
    RecommendResponse,
    ResetDemoResponse,
    UrlUploadRequest,
)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    db.init_db()
    rag.init_rag()
    yield


app = FastAPI(
    title="내 카드 약관 기반 혜택 최적화 AI 에이전트",
    version="2.1.0",
    lifespan=lifespan,
)

api_router = APIRouter()


# 1) GET /api/cards — 내 보유 카드(탭 1) 현황
@api_router.get("/cards", response_model=DashboardResponse)
def get_cards():
    return db.get_dashboard_status(REPORT_MONTH)


# 1-1) POST /api/cards — 내 보유 카드(탭 1) 직접 추가 (약관 DB 자동 매칭)
@api_router.post("/cards", response_model=AddUserCardResponse)
def add_user_card(req: AddUserCardRequest):
    existing_count = len(db.get_cards_with_aggregates(REPORT_MONTH))
    fallback_color = rules.pick_card_color("", req.card_name or "", existing_count)
    try:
        created = db.add_user_card(
            card_name=req.card_name,
            pdf_id=req.pdf_id,
            fallback_color=fallback_color,
        )
        return AddUserCardResponse(**created)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


# 1-1b) DELETE /api/cards/{card_id} — 내 보유 카드(탭 1)에서만 제거 (약관 DB 유지)
@api_router.delete("/cards/{card_id}", response_model=DeleteCardResponse)
def delete_user_card(card_id: str):
    if not db.delete_user_card(card_id):
        raise HTTPException(status_code=404, detail="해당 보유 카드를 찾을 수 없어요.")
    return DeleteCardResponse(ok=True, id=card_id)


# 1-2) GET /api/cards/{card_id}/transactions
@api_router.get("/cards/{card_id}/transactions", response_model=CardTransactionsResponse)
def get_card_transactions(card_id: str):
    detail = db.get_card_transactions_detail(card_id, REPORT_MONTH)
    if detail is None:
        raise HTTPException(status_code=404, detail="해당 카드를 찾을 수 없어요.")
    return detail


# 2) POST /api/recommend
@api_router.post("/recommend", response_model=RecommendResponse)
def recommend_payment(req: RecommendRequest):
    if not req.merchant.strip():
        raise HTTPException(status_code=422, detail="가맹점명을 입력해 주세요.")
    try:
        return agent.recommend_payment_agent(req.merchant, req.amount)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


# 3) POST /api/notify
@api_router.post("/notify", response_model=NotifyResponse)
def record_payment_alert(req: NotifyRequest):
    try:
        return agent.notify_payment_agent(req.raw_alert_text)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))


# 4) GET /api/report/monthly
@api_router.get("/report/monthly", response_model=MonthlyReportResponse)
def get_monthly_report():
    try:
        return agent.monthly_report_agent()
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


# 5) POST /api/upload-pdf — 약관 PDF DB(탭 4) + Chroma에만 저장 (탭 1 자동 추가 X)
@api_router.post("/upload-pdf", response_model=PdfUploadResponse)
async def upload_card_pdf(file: UploadFile = File(...)):
    filename = Path(file.filename or "card_terms.pdf").name
    is_pdf_ext = filename.lower().endswith(".pdf")
    is_pdf_mime = (file.content_type or "").lower() in ("application/pdf", "application/x-pdf")
    if not is_pdf_ext and not is_pdf_mime:
        raise HTTPException(status_code=400, detail="PDF 파일만 업로드할 수 있어요.")

    content = await file.read()
    save_path = PDF_DIR / filename
    save_path.write_bytes(content)

    raw_docs, full_text = rag.load_pdf_documents(save_path)
    existing_pdfs = db.list_pdfs()

    try:
        profile = agent.extract_card_profile_from_pdf(
            filename=filename,
            full_text=full_text,
            existing_count=len(existing_pdfs),
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"PDF 약관 분석 중 오류가 발생했습니다: {e}")

    uploaded_at = f"{REPORT_YEAR:04d}-{DEMO_MONTH:02d}-{DEMO_DAY:02d}"

    rec = db.insert_pdf_catalog(
        card_name=profile["card_name"],
        issuer=profile["issuer"],
        card_type=profile["card_type"],
        color=profile["color"],
        annual_fee=profile["annual_fee"],
        target_spending=profile["target_spending"],
        max_discount=profile["max_discount"],
        main_benefits=profile["main_benefits"],
        rules_obj=profile["rules_obj"],
        filename=filename,
        uploaded_at=uploaded_at,
        chunks=0,
    )

    chunk_count = rag.ingest_documents_to_chroma(
        raw_docs=raw_docs,
        pdf_id=rec["id"],
        card_id=rec["card_id"],
        card_name=rec["card_name"],
    )
    if chunk_count > 0:
        db.update_pdf_chunks(rec["id"], chunk_count)

    return PdfUploadResponse(
        card_id=rec["card_id"],
        card_name=rec["card_name"],
        filename=rec["filename"],
        uploaded_at=rec["uploaded_at"],
        extracted_tags=rec["extracted_tags"],
    )


# 5-2) POST /api/upload-url — 카드 상품 URL 크롤링 → 약관 DB(pdfs) + Chroma 저장
@api_router.post("/upload-url", response_model=PdfUploadResponse)
def upload_card_url(req: UrlUploadRequest):
    url = req.url.strip()
    if not (url.startswith("http://") or url.startswith("https://")):
        raise HTTPException(status_code=400, detail="http:// 또는 https://로 시작하는 올바른 URL을 입력해 주세요.")

    try:
        raw_docs, full_text = rag.load_url_documents(url)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    parsed_url = urlparse(url)
    source_label = f"{parsed_url.netloc}{parsed_url.path}"[:80]
    existing_pdfs = db.list_pdfs()

    try:
        profile = agent.extract_card_profile_from_pdf(
            filename=source_label,
            full_text=full_text,
            existing_count=len(existing_pdfs),
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"URL 약관 분석 중 오류가 발생했습니다: {e}")

    uploaded_at = f"{REPORT_YEAR:04d}-{DEMO_MONTH:02d}-{DEMO_DAY:02d}"

    rec = db.insert_pdf_catalog(
        card_name=profile["card_name"],
        issuer=profile["issuer"],
        card_type=profile["card_type"],
        color=profile["color"],
        annual_fee=profile["annual_fee"],
        target_spending=profile["target_spending"],
        max_discount=profile["max_discount"],
        main_benefits=profile["main_benefits"],
        rules_obj=profile["rules_obj"],
        filename=source_label,
        uploaded_at=uploaded_at,
        chunks=0,
    )

    chunk_count = rag.ingest_documents_to_chroma(
        raw_docs=raw_docs,
        pdf_id=rec["id"],
        card_id=rec["card_id"],
        card_name=rec["card_name"],
    )
    if chunk_count > 0:
        db.update_pdf_chunks(rec["id"], chunk_count)

    return PdfUploadResponse(
        card_id=rec["card_id"],
        card_name=rec["card_name"],
        filename=rec["filename"],
        uploaded_at=rec["uploaded_at"],
        extracted_tags=rec["extracted_tags"],
    )


# 6) GET /api/pdfs
@api_router.get("/pdfs", response_model=List[PdfListItem])
def list_card_pdfs():
    return db.list_pdfs()


# 7) DELETE /api/pdfs/{pdf_id} — 약관 DB + Chroma에서만 삭제
@api_router.delete("/pdfs/{pdf_id}", response_model=DeletePdfResponse)
def delete_card_pdf(pdf_id: str):
    if not db.delete_pdf_only(pdf_id):
        raise HTTPException(status_code=404, detail="해당 약관 문서를 찾을 수 없어요.")
    rag.delete_pdf_from_chroma(pdf_id)
    return DeletePdfResponse(ok=True, id=pdf_id)


# 7-2) POST /api/pdfs/{pdf_id}/image — 카드 플레이트 이미지 업로드/연결
@api_router.post("/pdfs/{pdf_id}/image")
async def upload_card_image(pdf_id: str, file: UploadFile = File(...)):
    ext = Path(file.filename or "card.png").suffix.lower()
    if ext not in (".png", ".jpg", ".jpeg", ".webp"):
        raise HTTPException(status_code=400, detail="PNG, JPG, WEBP 이미지만 업로드할 수 있어요.")
    cards_dir = STATIC_DIR / "cards"
    cards_dir.mkdir(parents=True, exist_ok=True)
    save_path = cards_dir / f"{pdf_id}{ext}"
    save_path.write_bytes(await file.read())
    image_url = f"/cards/{pdf_id}{ext}"
    if not db.update_pdf_image(pdf_id, image_url):
        raise HTTPException(status_code=404, detail="해당 카드 상품을 찾을 수 없어요.")
    return {"ok": True, "pdf_id": pdf_id, "image_url": image_url}


# 8) POST /api/demo/reset — 사용자 지갑/결제내역만 초기화 (학습된 pdfs 및 Chroma 보존)
@api_router.post("/demo/reset", response_model=ResetDemoResponse)
def reset_demo():
    db.reset_db()
    return ResetDemoResponse(ok=True)


# Register /api routes first, then mount static files at root
app.include_router(api_router, prefix="/api")
app.mount("/", StaticFiles(directory=str(STATIC_DIR), html=True), name="static")
