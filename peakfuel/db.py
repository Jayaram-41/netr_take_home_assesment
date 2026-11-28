from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path

from peakfuel.config import DATA_DIR, DB_PATH

SCHEMA = """
PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;
PRAGMA busy_timeout = 8000;

CREATE TABLE IF NOT EXISTS stores (
    store_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    city TEXT NOT NULL,
    lat REAL,
    lng REAL
);

CREATE TABLE IF NOT EXISTS keywords (
    keyword TEXT PRIMARY KEY,
    monthly_searches INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS jobs (
    store_id TEXT NOT NULL,
    keyword TEXT NOT NULL,
    day TEXT NOT NULL,
    page INTEGER NOT NULL,
    status TEXT NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    last_error TEXT,
    updated_at TEXT,
    PRIMARY KEY (store_id, keyword, day, page)
);

CREATE TABLE IF NOT EXISTS pages (
    store_id TEXT NOT NULL,
    keyword TEXT NOT NULL,
    day TEXT NOT NULL,
    page INTEGER NOT NULL,
    requested_store_id TEXT NOT NULL,
    total INTEGER,
    has_next INTEGER NOT NULL,
    n_results INTEGER NOT NULL,
    raw_json TEXT NOT NULL,
    fetched_at TEXT NOT NULL,
    PRIMARY KEY (store_id, keyword, day, page)
);

CREATE TABLE IF NOT EXISTS results (
    store_id TEXT NOT NULL,
    keyword TEXT NOT NULL,
    day TEXT NOT NULL,
    page INTEGER NOT NULL,
    position INTEGER NOT NULL,
    product_id TEXT NOT NULL,
    title TEXT NOT NULL,
    brand TEXT NOT NULL,
    price REAL,
    mrp REAL,
    in_stock INTEGER NOT NULL,
    sponsored INTEGER NOT NULL,
    PRIMARY KEY (store_id, keyword, day, page, position)
);

CREATE TABLE IF NOT EXISTS quality_findings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    severity TEXT NOT NULL,
    code TEXT NOT NULL,
    message TEXT NOT NULL,
    context_json TEXT
);

CREATE INDEX IF NOT EXISTS idx_results_day ON results(day, brand);
CREATE INDEX IF NOT EXISTS idx_results_kw ON results(keyword, day);
CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(status, page);
"""


class Storage:
    """Thread-safe SQLite access. Every successful page is its own commit."""

    def __init__(self, path: Path | None = None):
        self.path = Path(path or DB_PATH)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(self.path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.executescript(SCHEMA)

    def close(self) -> None:
        self._conn.close()

    @contextmanager
    def tx(self):
        with self._lock:
            try:
                yield self._conn
                self._conn.commit()
            except Exception:
                self._conn.rollback()
                raise

    def execute(self, sql: str, params=()):
        with self.tx() as conn:
            return conn.execute(sql, params)

    def executemany(self, sql: str, seq):
        with self.tx() as conn:
            return conn.executemany(sql, seq)

    def query(self, sql: str, params=()) -> list[sqlite3.Row]:
        with self._lock:
            return self._conn.execute(sql, params).fetchall()

    def query_one(self, sql: str, params=()) -> sqlite3.Row | None:
        with self._lock:
            return self._conn.execute(sql, params).fetchone()


def connect(path: Path | None = None) -> Storage:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    return Storage(path)
