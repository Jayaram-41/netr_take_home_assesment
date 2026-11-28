from __future__ import annotations

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from peakfuel.askbox import ask
from peakfuel.checks import coverage_table, findings
from peakfuel.config import BRAND, DAYS, LATEST_DAY, WEB_DIR
from peakfuel.db import connect
from peakfuel.insights import build_brief
from peakfuel.metrics import (
    cities,
    competitor_table,
    daily_visibility,
    keyword_table,
    stock_issues,
)

storage = connect()
app = FastAPI(title=f"{BRAND} morning page")


class AskBody(BaseModel):
    question: str


@app.get("/")
def index():
    return FileResponse(WEB_DIR / "index.html")


@app.get("/api/meta")
def meta():
    n_pages = storage.query_one("SELECT COUNT(*) AS n FROM pages")
    n_jobs = storage.query_one("SELECT COUNT(*) AS n FROM jobs")
    n_done = storage.query_one("SELECT COUNT(*) AS n FROM jobs WHERE status='done'")
    return {
        "brand": BRAND,
        "days": DAYS,
        "latest_day": LATEST_DAY,
        "cities": cities(storage),
        "pages_stored": n_pages["n"] if n_pages else 0,
        "jobs_done": n_done["n"] if n_done else 0,
        "jobs_total": n_jobs["n"] if n_jobs else 0,
        "ready": bool(n_pages and n_pages["n"] > 0),
    }


@app.get("/api/brief")
def brief(city: str | None = None):
    _require_data()
    return build_brief(storage, city=city or None)


@app.get("/api/visibility")
def visibility(city: str | None = None, keyword: str | None = None):
    _require_data()
    return daily_visibility(storage, city=city or None, keyword=keyword or None)


@app.get("/api/keywords")
def keywords(city: str | None = None):
    _require_data()
    return {"rows": keyword_table(storage, city=city or None)}


@app.get("/api/competitors")
def competitors(city: str | None = None, keyword: str | None = None):
    _require_data()
    return {"days": DAYS, "brands": competitor_table(storage, city=city or None, keyword=keyword or None)}


@app.get("/api/stock")
def stock(city: str | None = None):
    _require_data()
    rows = stock_issues(storage, city=city or None)
    return {"rows": rows}


@app.get("/api/coverage")
def coverage():
    _require_data()
    return {"by_day_city": coverage_table(storage), "findings": findings(storage)}


@app.post("/api/ask")
def ask_api(body: AskBody):
    _require_data()
    return ask(storage, body.question)


def _require_data():
    row = storage.query_one("SELECT COUNT(*) AS n FROM pages")
    if not row or row["n"] == 0:
        raise HTTPException(
            status_code=409,
            detail="No crawl data yet. Run: python -m peakfuel crawl",
        )


if WEB_DIR.exists():
    app.mount("/static", StaticFiles(directory=WEB_DIR / "static"), name="static")
