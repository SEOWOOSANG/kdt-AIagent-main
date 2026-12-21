"""실제 카드 약관 PDF 로딩, 청크 분할, Chroma 벡터 DB 저장 및 검색 모듈 (더미 없음)."""

from pathlib import Path
import re
import shutil
import subprocess
from typing import Dict, List, Optional, Tuple

import bs4
import httpx
from langchain_chroma import Chroma
from langchain_community.document_loaders import PyPDFLoader
from langchain_core.documents import Document
from langchain_openai import OpenAIEmbeddings
from langchain_text_splitters import RecursiveCharacterTextSplitter

from backend.config import CHROMA_DIR, OPENAI_API_KEY, OPENAI_EMBED_MODEL

COLLECTION_NAME = "card_terms"

_vectorstore: Optional[Chroma] = None


def _get_vectorstore() -> Optional[Chroma]:
    global _vectorstore
    if _vectorstore is not None:
        return _vectorstore
    if not OPENAI_API_KEY:
        return None
    embeddings = OpenAIEmbeddings(model=OPENAI_EMBED_MODEL)
    _vectorstore = Chroma(
        collection_name=COLLECTION_NAME,
        embedding_function=embeddings,
        persist_directory=str(CHROMA_DIR),
    )
    return _vectorstore


def init_rag() -> None:
    """Ensure Chroma collection is initialized (no dummy seeding)."""
    _get_vectorstore()


def _korean_ratio(text: str) -> float:
    if not text:
        return 0.0
    non_space = re.sub(r"\s+", "", text)
    if not non_space:
        return 0.0
    ko_chars = len(re.findall(r"[가-힣]", non_space))
    return ko_chars / len(non_space)


def _load_with_pdftotext(file_path: Path) -> List[Document]:
    """Fallback PDF extractor using poppler's pdftotext when PyPDFLoader produces garbled Korean."""
    if not shutil.which("pdftotext"):
        return []
    try:
        proc = subprocess.run(
            ["pdftotext", str(file_path), "-"],
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
        if proc.returncode != 0 or not proc.stdout:
            return []
        pages = proc.stdout.split("\x0c")
        docs: List[Document] = []
        for idx, pg in enumerate(pages):
            txt = pg.strip()
            if txt:
                docs.append(Document(page_content=txt, metadata={"page": idx, "source": str(file_path)}))
        return docs
    except Exception:
        return []


def load_pdf_documents(file_path: Path) -> Tuple[List[Document], str]:
    """
    Load PDF pages with PyPDFLoader.
    If Korean character ratio is abnormally low (< 5%, e.g. broken ToUnicode CMap font),
    automatically fall back to poppler's pdftotext to recover clean Korean text.
    """
    try:
        loader = PyPDFLoader(str(file_path))
        raw_docs = loader.load()
    except Exception:
        raw_docs = []

    pypdf_text = "\n".join((d.page_content or "").strip() for d in raw_docs).strip()
    if not pypdf_text or _korean_ratio(pypdf_text) < 0.05:
        fallback_docs = _load_with_pdftotext(file_path)
        fallback_text = "\n".join(d.page_content for d in fallback_docs).strip()
        if fallback_docs and _korean_ratio(fallback_text) > _korean_ratio(pypdf_text):
            raw_docs = fallback_docs

    combined_parts: List[str] = []
    for d in raw_docs:
        txt = (d.page_content or "").strip()
        if txt:
            page_num = int(d.metadata.get("page", 0)) + 1
            combined_parts.append(f"[Page {page_num}]\n{txt}")

    return raw_docs, "\n\n".join(combined_parts)


def load_url_documents(url: str) -> Tuple[List[Document], str]:
    """Fetch a card product webpage URL and extract clean text as LangChain Documents."""
    try:
        resp = httpx.get(
            url,
            headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36"
            },
            follow_redirects=True,
            timeout=15.0,
        )
        resp.raise_for_status()
    except Exception as e:
        raise ValueError(f"URL을 불러오지 못했습니다: {e}")

    soup = bs4.BeautifulSoup(resp.text, "html.parser")
    for tag in soup(["script", "style", "svg"]):
        tag.decompose()

    lines: List[str] = []
    for raw_line in soup.get_text("\n").splitlines():
        line = re.sub(r"\{\{.*?\}\}", "", raw_line).strip()
        if line and len(line) >= 2:
            lines.append(line)

    full_text = "\n".join(lines).strip()
    if len(full_text) < 50:
        raise ValueError(
            "웹페이지에서 충분한 텍스트를 추출하지 못했습니다. (자바스크립트 전용 페이지일 수 있습니다)"
        )

    doc = Document(page_content=full_text, metadata={"page": 0, "source": url})
    return [doc], full_text


def ingest_documents_to_chroma(
    raw_docs: List[Document],
    pdf_id: str,
    card_id: str,
    card_name: str,
) -> int:
    """Split loaded PDF documents into chunks and store them in Chroma with metadata."""
    if not raw_docs:
        return 0

    splitter = RecursiveCharacterTextSplitter(
        chunk_size=600,
        chunk_overlap=100,
        separators=["\n\n", "\n", "。", ".", " ", ""],
    )
    chunks = splitter.split_documents(raw_docs)
    if not chunks:
        return 0

    docs_to_store: List[Document] = []
    ids: List[str] = []
    for i, ch in enumerate(chunks):
        text = (ch.page_content or "").strip()
        if not text:
            continue
        page_num = int(ch.metadata.get("page", 0)) + 1
        docs_to_store.append(
            Document(
                page_content=f"[{card_name} p.{page_num}] {text}",
                metadata={
                    "pdf_id": pdf_id,
                    "card_id": card_id,
                    "card_name": card_name,
                    "page": page_num,
                    "raw_text": text,
                },
            )
        )
        ids.append(f"{pdf_id}_chunk_{i}")

    vs = _get_vectorstore()
    if vs is not None and docs_to_store:
        vs.add_documents(docs_to_store, ids=ids)

    return len(docs_to_store)


CATEGORY_RERANK_TERMS: Dict[str, List[str]] = {
    "카페": ["커피", "카페", "스타벅스", "이디야", "폴바셋", "업종별", "기본 적립"],
    "배달": ["배달", "배달앱", "배달의민족", "요기요", "쿠팡이츠"],
    "편의점": ["편의점", "GS25", "CU", "세븐일레븐"],
    "세금": ["국세", "지방세", "세금", "제외", "합산 제외"],
    "통신": ["이동통신", "통신", "SKT", "KT", "LG U+", "LGU+"],
    "공과금": ["공과금", "아파트", "관리비", "전기", "도시가스"],
    "교통": ["대중교통", "지하철", "버스", "택시", "교통"],
    "쇼핑": ["온라인", "쇼핑", "쿠팡", "무신사", "네이버", "특별 적립"],
    "마트": ["마트", "이마트", "홈플러스", "롯데마트", "대형마트"],
    "주유": ["주유", "GS칼텍스", "리터당"],
    "구독": ["스트리밍", "넷플릭스", "유튜브", "디즈니", "멜론"],
    "영화": ["영화", "CGV", "롯데시네마", "메가박스"],
}

BOILERPLATE_PENALTY_TERMS = [
    "휴업·파산",
    "해외 결제",
    "해외 이용 안내",
    "연체가산금리",
    "고객센터 1577",
    "문자메시지 전송서비스",
    "무이자 할부",
    "금융소비자",
    "여신금융협회",
]


def _rerank_score(text: str, merchant: str, category: str) -> int:
    score = 0
    t_upper = text.upper()
    m_clean = merchant.strip().upper()
    if m_clean and m_clean in t_upper:
        score += 8
    for kw in CATEGORY_RERANK_TERMS.get(category, []):
        if kw.upper() in t_upper:
            score += 4
    if "%" in text or "할인" in text or "적립" in text:
        score += 2
    for bp in BOILERPLATE_PENALTY_TERMS:
        if bp in text and bp not in merchant:
            score -= 6
    return score


def _extract_relevant_snippet(text: str, merchant: str, category: str, max_len: int = 280) -> str:
    """Slice a chunk centered around the matched merchant/category keyword instead of always taking the first 260 chars."""
    clean = text.strip()
    if len(clean) <= max_len:
        return clean

    t_upper = clean.upper()
    hit_pos = -1
    candidates = [merchant.strip()] + CATEGORY_RERANK_TERMS.get(category, [])
    for kw in candidates:
        if not kw:
            continue
        pos = t_upper.find(kw.upper())
        if pos != -1:
            hit_pos = pos
            break

    if hit_pos == -1 or hit_pos < 60:
        return clean[: max_len - 1].rstrip() + "…"

    start = max(0, hit_pos - 60)
    # Snap start to nearest whitespace/newline for clean reading
    ws = clean.rfind("\n", max(0, start - 30), start + 1)
    if ws != -1:
        start = ws + 1
    end = min(len(clean), start + max_len)
    prefix = "…" if start > 0 else ""
    suffix = "…" if end < len(clean) else ""
    return f"{prefix}{clean[start:end].strip()}{suffix}"


def search_terms(
    query: str,
    ordered_pdf_ids: Optional[List[str]] = None,
    merchant: str = "",
    category: str = "",
    k: int = 3,
) -> List[dict]:
    """
    Hybrid vector search + keyword reranking over real uploaded card PDFs in Chroma.
    Prioritizes the 1st-ranked card's actual benefit clauses and demotes legal boilerplate.
    """
    vs = _get_vectorstore()
    if vs is None:
        return []

    try:
        existing = vs.get(limit=1)
        if not existing.get("ids"):
            return []
    except Exception:
        return []

    def _to_item(d: Document) -> dict:
        meta = d.metadata or {}
        full_text = str(meta.get("raw_text") or d.page_content).strip()
        snippet = _extract_relevant_snippet(full_text, merchant, category, max_len=280)
        return {
            "pdf_id": str(meta.get("pdf_id", "")),
            "card_name": str(meta.get("card_name", "카드 약관")),
            "page": int(meta.get("page", 1)),
            "snippet": snippet,
            "full_text": full_text,
        }

    raw_hits: List[dict] = []

    if ordered_pdf_ids:
        for idx, pid in enumerate(ordered_pdf_ids):
            fetch_k = 10 if idx == 0 else 6
            keep_k = 2 if (idx == 0 and len(ordered_pdf_ids) < 3) else 1
            try:
                docs = vs.similarity_search(query, k=fetch_k, filter={"pdf_id": pid})
                items = [_to_item(d) for d in docs]
                # Hybrid rerank: preserve vector order as tie-breaker
                scored = [
                    (_rerank_score(it["full_text"], merchant, category), -rank, it)
                    for rank, it in enumerate(items)
                ]
                scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
                for _sc, _rk, it in scored[:keep_k]:
                    raw_hits.append(it)
            except Exception:
                continue
    else:
        try:
            docs = vs.similarity_search(query, k=max(k * 2, 10))
            items = [_to_item(d) for d in docs]
            scored = [
                (_rerank_score(it["full_text"], merchant, category), -rank, it)
                for rank, it in enumerate(items)
            ]
            scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
            raw_hits = [it for _sc, _rk, it in scored[:k]]
        except Exception:
            return []

    final: List[dict] = []
    seen = set()
    for r in raw_hits:
        key = (r["card_name"], r["page"], r["snippet"][:80])
        if key in seen:
            continue
        seen.add(key)
        final.append(
            {
                "card_name": r["card_name"],
                "page": r["page"],
                "snippet": r["snippet"],
            }
        )
    return final[:k]


def delete_pdf_from_chroma(pdf_id: str) -> None:
    vs = _get_vectorstore()
    if vs is None:
        return
    try:
        vs.delete(where={"pdf_id": pdf_id})
    except Exception:
        pass


def clear_all_chroma_docs() -> None:
    """Remove all documents from Chroma collection (used on /api/demo/reset)."""
    vs = _get_vectorstore()
    if vs is None:
        return
    try:
        existing = vs.get()
        ids = existing.get("ids", [])
        if ids:
            vs.delete(ids=ids)
    except Exception:
        pass
