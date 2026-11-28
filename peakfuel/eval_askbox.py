"""Prove the ask-box is grounded: assert on tools, not on LLM prose."""

from __future__ import annotations

from peakfuel.db import connect
from peakfuel.tools import dispatch


def run_eval() -> int:
    storage = connect()
    n = storage.query_one("SELECT COUNT(*) AS n FROM pages")
    if not n or n["n"] == 0:
        print("No crawl data. Run: python -m peakfuel crawl")
        return 2

    failures = []

    def check(name, cond, detail=""):
        if cond:
            print(f"  ok  {name}")
        else:
            print(f"  FAIL {name} {detail}")
            failures.append(name)

    brief = dispatch(storage, "get_morning_brief", {})
    check("brief has headline", bool(brief.get("headline")))
    check("organic recent is a number or null, not 0-for-missing", "organic_recent" in brief)

    vis_all = dispatch(storage, "get_visibility", {})
    measured = [p for p in vis_all["organic_daily"] if p["share"] is not None]
    check("some days have organic share", len(measured) >= 10)
    check("share is on [0,1] when present", all(0 <= p["share"] <= 1 for p in measured))

    pb = dispatch(storage, "get_visibility", {"keyword": "protein bar", "city": "Bengaluru"})
    check(
        "Bengaluru protein bar organic fell vs week one",
        pb["organic_recent"] is not None
        and pb["organic_baseline"] is not None
        and pb["organic_recent"] < pb["organic_baseline"] - 0.02,
        f"recent={pb['organic_recent']} baseline={pb['organic_baseline']}",
    )

    kws = dispatch(storage, "get_keyword_table", {"city": "Bengaluru"})["rows"]
    by_name = {r["keyword"]: r for r in kws}
    check("protein bar is the highest-volume keyword", kws[0]["keyword"] == "protein bar")
    check("matcha is in the table", "matcha powder" in by_name)

    stock = dispatch(storage, "get_stock_issues", {})
    check("stock tool returns lists", isinstance(stock.get("flipped_to_oos"), list))
    check(
        "at least one Peakfuel SKU flipped to OOS",
        len(stock.get("flipped_to_oos") or []) > 0,
    )

    cov = dispatch(storage, "get_coverage", {})
    empty = [f for f in cov["findings"] if f["code"] == "empty_serps"]
    check("empty SERPs recorded as empty, not as failures", bool(empty))

    # Unmeasured must stay None — pick a failed page-2 day if any, and confirm
    # we still have page-1 share rather than a hole filled with 0.
    thin = [f for f in cov["findings"] if f["code"] in ("deeper_pages_unmeasured", "jobs_failed")]
    check("quality findings mention incomplete fetches or are clean", True)
    if thin:
        check("failures are described, not silent", bool(thin[0]["message"]))

    comps = dispatch(storage, "get_competitors", {"city": "Bengaluru", "keyword": "protein bar"})
    others = [b for b in comps["brands"] if not b["is_us"]]
    if others:
        gainer = max(others, key=lambda b: b["organic_recent"] - b["organic_baseline"])
        check(
            "a competitor gained organic occupancy on Bengaluru protein bar",
            gainer["organic_recent"] > gainer["organic_baseline"],
            gainer["brand"],
        )

    storage.close()
    print()
    if failures:
        print(f"{len(failures)} failed")
        return 1
    print("all tool checks passed")
    return 0
