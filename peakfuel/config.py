from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
WEB_DIR = ROOT / "web"

BRAND = "Peakfuel"
FIRST_PAGE_SIZE = 8
MAX_PAGES = 3
DAYS = [f"2026-11-{d:02d}" for d in range(1, 15)]
LATEST_DAY = DAYS[-1]

QUICKSHELF_URL = os.getenv("QUICKSHELF_URL", "http://127.0.0.1:8765").rstrip("/")
DB_PATH = Path(os.getenv("PEAKFUEL_DB", DATA_DIR / "quickshelf.db"))

# Stay under the mock's ~12 req/s bucket with room for retries.
REQUESTS_PER_SEC = float(os.getenv("QUICKSHELF_RPS", "6"))
WORKERS = int(os.getenv("CRAWL_WORKERS", "10"))
REQUEST_TIMEOUT = float(os.getenv("QUICKSHELF_TIMEOUT", "20"))
MAX_ATTEMPTS = int(os.getenv("CRAWL_MAX_ATTEMPTS", "8"))

LLM_API_KEY = os.getenv("LLM_API_KEY") or os.getenv("OPENAI_API_KEY") or ""
LLM_MODEL = os.getenv("LLM_MODEL", "gpt-4o-mini")
LLM_BASE_URL = os.getenv("LLM_BASE_URL", "https://api.openai.com/v1").rstrip("/")
