from __future__ import annotations

import json
from collections import defaultdict

from peakfuel.config import MAX_PAGES
from peakfuel.db import Storage


def run_checks(storage: Storage) -> list[dict]:
    """Decide what can be trusted. Findings are stored and returned."""
    findings: list[dict] = []

    def add(severity: str, code: str, message: str, **context):
        findings.append(
            {"severity": severity, "code": code, "message": message, "context": context}
        )

    jobs = storage.query("SELECT status, page, COUNT(*) AS n FROM jobs GROUP BY status, page")
    by = defaultdict(lambda: defaultdict(int))
    for r in jobs:
        by[r["status"]][r["page"]] += r["n"]
        by[r["status"]]["all"] += r["n"]

    failed = storage.query(
        "SELECT store_id, keyword, day, page, last_error, attempts FROM jobs WHERE status='failed'"
    )
    if failed:
        add(
            "warning",
            "jobs_failed",
            f"{len(failed)} fetches gave up after retries. Those store×keyword×day×page cells are unmeasured, not zero.",
            n=len(failed),
            sample=[dict(r) for r in failed[:12]],
        )
        # Cluster 502-style page>1 failures so the dashboard can say "page 1 is fine".
        p2 = [dict(r) for r in failed if r["page"] > 1]
        if p2:
            days = sorted({r["day"] for r in p2})
            stores = sorted({r["store_id"] for r in p2})
            add(
                "info",
                "deeper_pages_unmeasured",
                (
                    f"Pages 2–{MAX_PAGES} failed for {len(p2)} searches "
                    f"(days {', '.join(days)}; stores {', '.join(stores)}). "
                    "First-page (positions 1–8) metrics still use page 1 where it landed."
                ),
                days=days,
                stores=stores,
                n=len(p2),
            )

    awaiting = by.get("awaiting_prev", {}).get("all", 0)
    if awaiting:
        add(
            "warning",
            "deeper_pages_blocked",
            f"{awaiting} deeper-page jobs never unlocked because page 1 did not succeed.",
            n=awaiting,
        )

    pending = by.get("pending", {}).get("all", 0) + by.get("in_progress", {}).get("all", 0)
    if pending:
        add(
            "blocker",
            "crawl_incomplete",
            f"{pending} jobs are still pending. Resume the crawler before treating numbers as final.",
            n=pending,
        )

    # Page 1 coverage by day — this is what the morning page depends on.
    expected_p1 = storage.query_one(
        "SELECT COUNT(*) AS n FROM jobs WHERE page=1"
    )["n"]
    done_p1 = storage.query_one(
        "SELECT COUNT(*) AS n FROM jobs WHERE page=1 AND status='done'"
    )["n"]
    add(
        "info" if done_p1 == expected_p1 else "warning",
        "page1_coverage",
        f"First-page coverage: {done_p1}/{expected_p1} store×keyword×day cells.",
        done=done_p1,
        expected=expected_p1,
    )

    by_day = storage.query(
        """
        SELECT day,
               SUM(CASE WHEN status='done' THEN 1 ELSE 0 END) AS done,
               COUNT(*) AS expected
        FROM jobs WHERE page=1
        GROUP BY day
        ORDER BY day
        """
    )
    thin = [dict(r) for r in by_day if r["done"] < r["expected"]]
    if thin:
        add(
            "warning",
            "thin_days",
            "Some days are missing first-page cells. Charts skip those cells rather than plotting them as 0%.",
            days=thin,
        )

    # Valid empty vs failed empty: total=0 is a real empty SERP.
    empty = storage.query(
        "SELECT store_id, keyword, day, total FROM pages WHERE page=1 AND total=0"
    )
    if empty:
        add(
            "info",
            "empty_serps",
            (
                f"{len(empty)} searches returned a valid empty result (total=0). "
                "Excluded from share-of-voice denominators; they are not 'Peakfuel at 0%'."
            ),
            n=len(empty),
            sample=[dict(r) for r in empty[:20]],
        )

    # Redirect / store-id mismatch.
    moved = storage.query(
        "SELECT DISTINCT requested_store_id, store_id, day FROM pages WHERE requested_store_id != store_id"
    )
    if moved:
        add(
            "warning",
            "store_id_mismatch",
            "Some responses came back with a different store_id than requested.",
            pairs=[dict(r) for r in moved],
        )

    # Duplicate SERPs across stores (same city, same day, same keyword, identical product sequence).
    dupes = _duplicate_serps(storage)
    if dupes:
        add(
            "info",
            "duplicate_stores",
            (
                f"{len(dupes)} store pairs returned identical first pages. "
                "Likely one dark store serving two listed locations. Metrics still count both "
                "because that is what the API listed; the brief flags it so you do not treat them as independent demand."
            ),
            pairs=dupes[:15],
            n=len(dupes),
        )

    # Position sanity on stored pages.
    bad_pos = storage.query(
        """
        SELECT store_id, keyword, day, page, COUNT(*) AS n, MIN(position) AS lo, MAX(position) AS hi
        FROM results
        GROUP BY store_id, keyword, day, page
        HAVING n != (hi - lo + 1)
        """
    )
    if bad_pos:
        add(
            "warning",
            "position_gaps",
            "Some pages have gaps or duplicates in position numbers.",
            sample=[dict(r) for r in bad_pos[:10]],
        )

    # Pages whose result count does not match min(8, remaining).
    mismatch = storage.query(
        """
        SELECT store_id, keyword, day, page, total, n_results
        FROM pages
        WHERE total IS NOT NULL
          AND n_results != MIN(8, MAX(0, total - (page-1)*8))
        """
    )
    if mismatch:
        add(
            "warning",
            "result_count_mismatch",
            f"{len(mismatch)} pages have a result count that does not match total/page size.",
            n=len(mismatch),
            sample=[dict(r) for r in mismatch[:8]],
        )

    storage.execute("DELETE FROM quality_findings")
    storage.executemany(
        "INSERT INTO quality_findings(severity, code, message, context_json) VALUES (?,?,?,?)",
        [
            (f["severity"], f["code"], f["message"], json.dumps(f["context"], default=str))
            for f in findings
        ],
    )
    return findings


def _duplicate_serps(storage: Storage) -> list[dict]:
    """Stores in the same city whose first page matches on most searches.

    One identical cell is coincidence. A high match rate is a listed-location
    alias for the same dark store.
    """
    rows = storage.query(
        """
        SELECT r.day, r.keyword, r.store_id, s.city, s.name,
               GROUP_CONCAT(r.product_id, ',') AS sig
        FROM results r
        JOIN stores s ON s.store_id = r.store_id
        WHERE r.page=1
        GROUP BY r.day, r.keyword, r.store_id
        """
    )
    by_store: dict[str, dict] = {}
    sigs: dict[str, dict[tuple, str]] = defaultdict(dict)
    for r in rows:
        by_store[r["store_id"]] = {"store_id": r["store_id"], "name": r["name"], "city": r["city"]}
        sigs[r["store_id"]][(r["day"], r["keyword"])] = r["sig"]

    ids = sorted(by_store)
    out = []
    for i, a in enumerate(ids):
        for b in ids[i + 1 :]:
            if by_store[a]["city"] != by_store[b]["city"]:
                continue
            keys = set(sigs[a]) & set(sigs[b])
            if len(keys) < 20:
                continue
            matches = sum(1 for k in keys if sigs[a][k] == sigs[b][k])
            rate = matches / len(keys)
            if rate < 0.8:
                continue
            example = next(k for k in keys if sigs[a][k] == sigs[b][k])
            out.append(
                {
                    "stores": [by_store[a], by_store[b]],
                    "city": by_store[a]["city"],
                    "match_rate": round(rate, 3),
                    "compared_cells": len(keys),
                    "example_day": example[0],
                    "example_keyword": example[1],
                }
            )
    return out


def coverage_table(storage: Storage) -> list[dict]:
    rows = storage.query(
        """
        SELECT j.day, s.city,
               SUM(CASE WHEN j.status='done' THEN 1 ELSE 0 END) AS done,
               COUNT(*) AS expected
        FROM jobs j
        JOIN stores s ON s.store_id = j.store_id
        WHERE j.page=1
        GROUP BY j.day, s.city
        ORDER BY j.day, s.city
        """
    )
    return [dict(r) for r in rows]


def findings(storage: Storage) -> list[dict]:
    rows = storage.query(
        "SELECT severity, code, message, context_json FROM quality_findings ORDER BY id"
    )
    out = []
    for r in rows:
        ctx = json.loads(r["context_json"]) if r["context_json"] else {}
        out.append(
            {"severity": r["severity"], "code": r["code"], "message": r["message"], "context": ctx}
        )
    return out
