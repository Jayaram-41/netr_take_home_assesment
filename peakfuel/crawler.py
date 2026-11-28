from __future__ import annotations

import json
import math
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone

from peakfuel.client import (
    QuickShelfClient,
    RateLimited,
    SoftFailure,
    UpstreamError,
    backoff_sleep,
)
from peakfuel.config import DAYS, MAX_ATTEMPTS, MAX_PAGES, WORKERS
from peakfuel.db import Storage

TERMINAL = {"done", "skipped"}


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def seed_catalog(storage: Storage, client: QuickShelfClient) -> tuple[list[dict], list[dict]]:
    stores = client.stores()
    keywords = client.keywords()
    storage.executemany(
        "INSERT OR REPLACE INTO stores(store_id, name, city, lat, lng) VALUES (?,?,?,?,?)",
        [(s["store_id"], s["name"], s["city"], s.get("lat"), s.get("lng")) for s in stores],
    )
    storage.executemany(
        "INSERT OR REPLACE INTO keywords(keyword, monthly_searches) VALUES (?,?)",
        [(k["keyword"], int(k["monthly_searches"])) for k in keywords],
    )
    return stores, keywords


def unlock_from_completed_page1(storage: Storage) -> None:
    """If page 1 already landed, pending deeper pages must not stay awaiting_prev forever."""
    now = utcnow()
    rows = storage.query(
        """
        SELECT requested_store_id, keyword, day, total, has_next
        FROM pages WHERE page=1
        """
    )
    with storage.tx() as conn:
        for r in rows:
            total = r["total"]
            if total == 0 or not r["has_next"]:
                max_needed = 1
            else:
                max_needed = min(MAX_PAGES, max(1, math.ceil((total or 0) / 8)))
            for p in range(2, MAX_PAGES + 1):
                if p <= max_needed:
                    conn.execute(
                        """
                        UPDATE jobs SET status='pending', updated_at=?
                        WHERE store_id=? AND keyword=? AND day=? AND page=?
                          AND status IN ('awaiting_prev','skipped')
                        """,
                        (now, r["requested_store_id"], r["keyword"], r["day"], p),
                    )
                else:
                    conn.execute(
                        """
                        UPDATE jobs SET status='skipped', last_error='beyond total', updated_at=?
                        WHERE store_id=? AND keyword=? AND day=? AND page=? AND status!='done'
                        """,
                        (now, r["requested_store_id"], r["keyword"], r["day"], p),
                    )


def ensure_jobs(storage: Storage, stores: list[dict], keywords: list[dict], days: list[str] = DAYS) -> int:
    """Page 1 is always queued. Deeper pages are queued as awaiting_prev until page 1 lands."""
    now = utcnow()
    rows = []
    for s in stores:
        for k in keywords:
            for day in days:
                rows.append((s["store_id"], k["keyword"], day, 1, "pending", 0, None, now))
                for page in range(2, MAX_PAGES + 1):
                    rows.append((s["store_id"], k["keyword"], day, page, "awaiting_prev", 0, None, now))
    with storage.tx() as conn:
        conn.executemany(
            """
            INSERT OR IGNORE INTO jobs(store_id, keyword, day, page, status, attempts, last_error, updated_at)
            VALUES (?,?,?,?,?,?,?,?)
            """,
            rows,
        )
        conn.execute("UPDATE jobs SET status='pending', last_error=NULL, updated_at=? WHERE status='in_progress'", (now,))
    unlock_from_completed_page1(storage)
    return len(rows)


def _stats(storage: Storage) -> dict[str, int]:
    rows = storage.query("SELECT status, COUNT(*) AS n FROM jobs GROUP BY status")
    out = {r["status"]: r["n"] for r in rows}
    out["total"] = sum(out.values())
    return out


def claim_job(storage: Storage) -> dict | None:
    now = utcnow()
    with storage.tx() as conn:
        row = conn.execute(
            """
            SELECT store_id, keyword, day, page, attempts
            FROM jobs
            WHERE status='pending'
            ORDER BY page ASC, day ASC, store_id ASC, keyword ASC
            LIMIT 1
            """
        ).fetchone()
        if not row:
            return None
        conn.execute(
            """
            UPDATE jobs SET status='in_progress', updated_at=?
            WHERE store_id=? AND keyword=? AND day=? AND page=? AND status='pending'
            """,
            (now, row["store_id"], row["keyword"], row["day"], row["page"]),
        )
        return dict(row)


def _save_success(storage: Storage, page) -> None:
    now = utcnow()
    results = []
    for item in page.results:
        results.append(
            (
                page.store_id,
                page.keyword,
                page.day,
                page.page,
                int(item["position"]),
                item["product_id"],
                item["title"],
                item["brand"],
                item.get("price"),
                item.get("mrp"),
                1 if item.get("in_stock") else 0,
                1 if item.get("sponsored") else 0,
            )
        )
    with storage.tx() as conn:
        conn.execute("DELETE FROM results WHERE store_id=? AND keyword=? AND day=? AND page=?",
                     (page.store_id, page.keyword, page.day, page.page))
        conn.execute("DELETE FROM pages WHERE store_id=? AND keyword=? AND day=? AND page=?",
                     (page.store_id, page.keyword, page.day, page.page))
        conn.execute(
            """
            INSERT INTO pages(store_id, keyword, day, page, requested_store_id, total, has_next,
                              n_results, raw_json, fetched_at)
            VALUES (?,?,?,?,?,?,?,?,?,?)
            """,
            (
                page.store_id,
                page.keyword,
                page.day,
                page.page,
                page.requested_store_id,
                page.total,
                1 if page.has_next else 0,
                len(page.results),
                json.dumps(page.raw, ensure_ascii=False),
                now,
            ),
        )
        if results:
            conn.executemany(
                """
                INSERT INTO results(store_id, keyword, day, page, position, product_id, title,
                                    brand, price, mrp, in_stock, sponsored)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                results,
            )
        conn.execute(
            """
            UPDATE jobs SET status='done', last_error=NULL, updated_at=?
            WHERE store_id=? AND keyword=? AND day=? AND page=?
            """,
            (now, page.requested_store_id, page.keyword, page.day, page.page),
        )
        if page.page == 1:
            if page.total == 0 or not page.has_next:
                max_needed = 1
            else:
                max_needed = min(MAX_PAGES, max(1, math.ceil(page.total / 8)))
            for p in range(2, MAX_PAGES + 1):
                if p <= max_needed:
                    conn.execute(
                        """
                        UPDATE jobs SET status='pending', updated_at=?
                        WHERE store_id=? AND keyword=? AND day=? AND page=? AND status IN ('awaiting_prev','skipped')
                        """,
                        (now, page.requested_store_id, page.keyword, page.day, p),
                    )
                else:
                    conn.execute(
                        """
                        UPDATE jobs SET status='skipped', last_error='beyond total', updated_at=?
                        WHERE store_id=? AND keyword=? AND day=? AND page=? AND status!='done'
                        """,
                        (now, page.requested_store_id, page.keyword, page.day, p),
                    )


def _mark_retry(storage: Storage, job: dict, err: str, give_up: bool) -> None:
    now = utcnow()
    attempts = int(job["attempts"]) + 1
    status = "failed" if give_up else "pending"
    storage.execute(
        """
        UPDATE jobs SET status=?, attempts=?, last_error=?, updated_at=?
        WHERE store_id=? AND keyword=? AND day=? AND page=?
        """,
        (status, attempts, err[:500], now, job["store_id"], job["keyword"], job["day"], job["page"]),
    )


def _fetch_one(storage: Storage, client: QuickShelfClient, job: dict) -> str:
    try:
        page = client.search(job["store_id"], job["keyword"], job["day"], job["page"])
        _save_success(storage, page)
        return "ok"
    except RateLimited as e:
        backoff_sleep(job["attempts"], retry_after=e.retry_after)
        _mark_retry(storage, job, str(e), give_up=False)
        return "429"
    except SoftFailure as e:
        backoff_sleep(job["attempts"])
        give_up = int(job["attempts"]) + 1 >= MAX_ATTEMPTS
        _mark_retry(storage, job, f"soft:{e}", give_up=give_up)
        return "soft"
    except UpstreamError as e:
        backoff_sleep(job["attempts"])
        attempts_after = int(job["attempts"]) + 1
        # 502s on this mock are sticky for a given cell; don't burn the pool.
        give_up = attempts_after >= (3 if e.status == 502 else MAX_ATTEMPTS)
        _mark_retry(storage, job, str(e), give_up=give_up)
        return f"up:{e.status}"
    except Exception as e:
        backoff_sleep(job["attempts"])
        give_up = int(job["attempts"]) + 1 >= MAX_ATTEMPTS
        _mark_retry(storage, job, f"{type(e).__name__}:{e}", give_up=give_up)
        return "err"


def crawl(storage: Storage, client: QuickShelfClient | None = None, workers: int = WORKERS) -> dict:
    own_client = client is None
    client = client or QuickShelfClient()
    t0 = time.monotonic()
    try:
        try:
            health = client.health()
        except Exception as e:
            raise SystemExit(
                f"Cannot reach QuickShelf at {client.base_url} ({e}). "
                "Start it with: python docs/quickshelf_mock.py"
            )
        print("QuickShelf health:", health, flush=True)
        stores, keywords = seed_catalog(storage, client)
        ensure_jobs(storage, stores, keywords)
        print(f"catalog: {len(stores)} stores, {len(keywords)} keywords, {len(DAYS)} days", flush=True)
        print("jobs:", _stats(storage), flush=True)
        limiter = client.limiter
        base_url = client.base_url

        def worker(_n: int) -> dict[str, int]:
            counts: dict[str, int] = {}
            local = QuickShelfClient(base_url=base_url, limiter=limiter)
            try:
                while True:
                    job = claim_job(storage)
                    if job is None:
                        # Page 2+ stays awaiting_prev until page 1 commits. Do not
                        # exit while another worker may still unlock those jobs.
                        inflight = storage.query_one(
                            "SELECT COUNT(*) AS n FROM jobs WHERE status IN ('pending','in_progress')"
                        )
                        if inflight and inflight["n"] > 0:
                            time.sleep(0.15)
                            continue
                        return counts
                    result = _fetch_one(storage, local, job)
                    counts[result] = counts.get(result, 0) + 1
            finally:
                local.close()

        totals: dict[str, int] = {}
        start_stats = _stats(storage)
        start_finished = start_stats.get("done", 0) + start_stats.get("skipped", 0) + start_stats.get("failed", 0)
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futs = [pool.submit(worker, i) for i in range(workers)]
            last_print = 0.0
            while True:
                done_n = sum(1 for f in futs if f.done())
                stats = _stats(storage)
                now = time.monotonic()
                if now - last_print > 2:
                    pending = stats.get("pending", 0) + stats.get("in_progress", 0)
                    finished = stats.get("done", 0) + stats.get("skipped", 0) + stats.get("failed", 0)
                    elapsed = now - t0
                    rate = (finished - start_finished) / elapsed if elapsed > 0.5 else 0
                    print(
                        f"  done={stats.get('done', 0)} skipped={stats.get('skipped', 0)} "
                        f"failed={stats.get('failed', 0)} pending={pending} "
                        f"{rate:.1f}/s elapsed={elapsed:.0f}s",
                        flush=True,
                    )
                    last_print = now
                if done_n == len(futs):
                    break
                time.sleep(0.4)
            for f in as_completed(futs):
                for k, v in f.result().items():
                    totals[k] = totals.get(k, 0) + v

        # If page-1 failures left deeper pages awaiting, leave them. If page 1
        # later succeeds on resume they will be unlocked.
        stats = _stats(storage)
        print("finished:", stats, "outcomes:", totals, f"in {time.monotonic()-t0:.0f}s", flush=True)
        return {"jobs": stats, "outcomes": totals, "seconds": round(time.monotonic() - t0, 1)}
    finally:
        if own_client:
            client.close()


def reset_crawl(storage: Storage) -> None:
    with storage.tx() as conn:
        conn.execute("DELETE FROM results")
        conn.execute("DELETE FROM pages")
        conn.execute("DELETE FROM jobs")
        conn.execute("DELETE FROM quality_findings")
