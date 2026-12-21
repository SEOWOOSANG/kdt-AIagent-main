from pathlib import Path
import os
from dotenv import load_dotenv

PROJECT_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_DIR / "data"
PDF_DIR = DATA_DIR / "pdfs"
CHROMA_DIR = DATA_DIR / "chroma"
DB_PATH = DATA_DIR / "app.db"
STATIC_DIR = PROJECT_DIR / "static"

# Load .env from project dir first, then parent dir (without overriding existing vars)
load_dotenv(PROJECT_DIR / ".env", override=False)
load_dotenv(PROJECT_DIR.parent / ".env", override=False)
load_dotenv(PROJECT_DIR.parent.parent / ".env", override=False)

DATA_DIR.mkdir(parents=True, exist_ok=True)
PDF_DIR.mkdir(parents=True, exist_ok=True)
CHROMA_DIR.mkdir(parents=True, exist_ok=True)

REPORT_MONTH = "2026-12"
REPORT_YEAR = 2026
DEMO_MONTH = 12
DEMO_DAY = 18
MAX_AMOUNT = 2**53 - 1  # Largest exact integer in the browser's Number type.

OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")
OPENAI_CHAT_MODEL = os.getenv("OPENAI_CHAT_MODEL", "gpt-4o-mini")
OPENAI_EMBED_MODEL = os.getenv("OPENAI_EMBED_MODEL", "text-embedding-3-small")
