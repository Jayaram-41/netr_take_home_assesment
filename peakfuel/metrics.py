from __future__ import annotations

from collections import defaultdict

from peakfuel.config import BRAND, DAYS, FIRST_PAGE_SIZE, LATEST_DAY
from peakfuel.db import Storage

# First week vs last stretch used for "is it going up or down?" without baking in
# the mock's plot. The dashboard also ships a daily series so the drop day is visible.
BASELINE_DAYS = DAYS[:7]
RECENT_DAYS = DAYS[-4:]


def _page1_rows(storage: Storage, city: str | None = None, keyword: str | None = None) -> list[dict]:
    sql = """
        SELECT r.day, r.store_id, r.keyword, r.position, r.product_id, r.title, r.brand,
               r.price, r.in_stock, r.sponsored, k.monthly_searches, s.city, s.name AS store_name,
               p.total
        FROM results r
        JOIN pages p ON p.store_id=r.store_id AND p.keyword=r.keyword AND p.day=r.day AND p.page=r.page
        JOIN keywords k ON k.keyword=r.keyword
        JOIN stores s ON s.store_id=r.store_id
        WHERE r.page=1 AND r.position BETWEEN 1 AND ?
    """
    params: list = [FIRST_PAGE_SIZE]
    if city:
        sql += " AND s.city=?"
        params.append(city)
    if keyword:
        sql += " AND r.keyword=?"
        params.append(keyword)
    return [dict(r) for r in storage.query(sql, params)]


def _measured_cells(storage: Storage, city: str | None = None, keyword: str | None = None) -> set[tuple]:
    sql = """
        SELECT j.day, j.store_id, j.keyword, s.city, p.total
        FROM jobs j
        JOIN stores s ON s.store_id=j.store_id
        LEFT JOIN pages p ON p.store_id=j.store_id AND p.keyword=j.keyword AND p.day=j.day AND p.page=1
        WHERE j.page=1 AND j.status='done'
    """
    params: list = []
    if city:
        sql += " AND s.city=?"
        params.append(city)
    if keyword:
        sql += " AND j.keyword=?"
        params.append(keyword)
    return {(r["day"], r["store_id"], r["keyword"], r["city"], r["total"]) for r in storage.query(sql, params)}


def weighted_share(rows: list[dict], cells: set[tuple], channel: str) -> dict[str, dict]:
    """Volume-weighted share of first-page slots.

    channel: 'organic' | 'sponsored'
    Empty SERPs (total=0) are excluded from the denominator.
    Unmeasured cells are excluded, never treated as 0.
    """
    want_sponsored = channel == "sponsored"
    slots: dict[str, float] = defaultdict(float)
    ours: dict[str, float] = defaultdict(float)
    measured: dict[str, int] = defaultdict(int)
    empty: dict[str, int] = defaultdict(int)

    occupied = defaultdict(lambda: {"ours": 0, "slots": 0})
    for r in rows:
        if bool(r["sponsored"]) != want_sponsored:
            continue
        key = (r["day"], r["store_id"], r["keyword"])
        occupied[key]["slots"] += 1
        if r["brand"] == BRAND:
            occupied[key]["ours"] += 1

    vol = {}
    for r in rows:
        vol[r["keyword"]] = r["monthly_searches"]

    for day, store_id, keyword, _city, total in cells:
        if total == 0:
            empty[day] += 1
            continue
        measured[day] += 1
        v = vol.get(keyword)
        if v is None:
            # No first-page rows (possible if page stored but results empty and total>0 — already a quality flag)
            continue
        cell = occupied.get((day, store_id, keyword), {"ours": 0, "slots": 0})
        # If this channel had no slots on the page (e.g. no ads), skip — not a 0% for the brand.
        if cell["slots"] == 0:
            continue
        slots[day] += cell["slots"] * v
        ours[day] += cell["ours"] * v

    out = {}
    for day in DAYS:
        den = slots[day]
        out[day] = {
            "day": day,
            "share": (ours[day] / den) if den else None,
            "peakfuel_weighted_slots": ours[day],
            "available_weighted_slots": den,
            "measured_cells": measured[day],
            "empty_cells": empty[day],
        }
    return out


def daily_visibility(storage: Storage, city: str | None = None, keyword: str | None = None) -> dict:
    rows = _page1_rows(storage, city, keyword)
    cells = _measured_cells(storage, city, keyword)
    organic = weighted_share(rows, cells, "organic")
    sponsored = weighted_share(rows, cells, "sponsored")
    presence = _presence(rows, cells)
    return {
        "city": city,
        "keyword": keyword,
        "organic": [organic[d] for d in DAYS],
        "sponsored": [sponsored[d] for d in DAYS],
        "presence": [presence[d] for d in DAYS],
    }


def _presence(rows: list[dict], cells: set[tuple]) -> dict[str, dict]:
    vol = {r["keyword"]: r["monthly_searches"] for r in rows}
    seen = {(r["day"], r["store_id"], r["keyword"]) for r in rows if r["brand"] == BRAND}
    num: dict[str, float] = defaultdict(float)
    den: dict[str, float] = defaultdict(float)
    n: dict[str, int] = defaultdict(int)
    for day, store_id, keyword, _city, total in cells:
        if total == 0:
            continue
        v = vol.get(keyword, 0) or 0
        den[day] += v
        n[day] += 1
        if (day, store_id, keyword) in seen:
            num[day] += v
    out = {}
    for day in DAYS:
        out[day] = {
            "day": day,
            "share": (num[day] / den[day]) if den[day] else None,
            "measured_cells": n[day],
        }
    return out


def keyword_table(storage: Storage, city: str | None = None) -> list[dict]:
    rows = _page1_rows(storage, city)
    cells = _measured_cells(storage, city)
    kws = storage.query("SELECT keyword, monthly_searches FROM keywords ORDER BY monthly_searches DESC")

    def share_for(keyword: str, days: list[str], channel: str) -> float | None:
        sub_rows = [r for r in rows if r["keyword"] == keyword and r["day"] in days]
        sub_cells = {c for c in cells if c[2] == keyword and c[0] in days}
        series = weighted_share(sub_rows, sub_cells, channel)
        nums = dens = 0.0
        for d in days:
            s = series[d]
            if s["available_weighted_slots"]:
                nums += s["peakfuel_weighted_slots"]
                dens += s["available_weighted_slots"]
        if not dens:
            return None
        return nums / dens

    out = []
    for k in kws:
        kw = k["keyword"]
        org_base = share_for(kw, BASELINE_DAYS, "organic")
        org_recent = share_for(kw, RECENT_DAYS, "organic")
        sp_base = share_for(kw, BASELINE_DAYS, "sponsored")
        sp_recent = share_for(kw, RECENT_DAYS, "sponsored")
        delta = None
        if org_base is not None and org_recent is not None:
            delta = org_recent - org_base
        out.append(
            {
                "keyword": kw,
                "monthly_searches": k["monthly_searches"],
                "organic_baseline": org_base,
                "organic_recent": org_recent,
                "organic_delta": delta,
                "sponsored_baseline": sp_base,
                "sponsored_recent": sp_recent,
            }
        )
    return out


def competitor_table(storage: Storage, city: str | None = None, keyword: str | None = None) -> list[dict]:
    rows = _page1_rows(storage, city, keyword)
    by_brand_day: dict[tuple, dict] = defaultdict(lambda: {"organic": 0.0, "sponsored": 0.0})
    for r in rows:
        v = r["monthly_searches"]
        channel = "sponsored" if r["sponsored"] else "organic"
        by_brand_day[(r["brand"], r["day"])][channel] += v

    brands = sorted({r["brand"] for r in rows})
    series = []
    for brand in brands:
        organic = []
        sponsored = []
        for day in DAYS:
            cell = by_brand_day[(brand, day)]
            organic.append(cell["organic"])
            sponsored.append(cell["sponsored"])
        series.append(
            {
                "brand": brand,
                "is_us": brand == BRAND,
                "organic": organic,
                "sponsored": sponsored,
                "organic_baseline": _avg(organic[:7]),
                "organic_recent": _avg(organic[-4:]),
                "sponsored_baseline": _avg(sponsored[:7]),
                "sponsored_recent": _avg(sponsored[-4:]),
            }
        )
    series.sort(key=lambda b: (-(b["organic_recent"] or 0), brand_key(b["brand"])))
    return series


def brand_key(name: str) -> str:
    return name


def _avg(xs: list[float]) -> float:
    return sum(xs) / len(xs) if xs else 0.0


def page1_oos_rate(storage: Storage, days: list[str], city: str | None = None) -> float | None:
    placeholders = ",".join("?" * len(days))
    sql = f"""
        SELECT SUM(CASE WHEN r.in_stock=0 THEN 1 ELSE 0 END) AS oos, COUNT(*) AS n
        FROM results r
        JOIN stores s ON s.store_id = r.store_id
        WHERE r.brand=? AND r.page=1 AND r.position BETWEEN 1 AND ?
          AND r.day IN ({placeholders})
    """
    params: list = [BRAND, FIRST_PAGE_SIZE, *days]
    if city:
        sql += " AND s.city=?"
        params.append(city)
    row = storage.query_one(sql, params)
    if not row or not row["n"]:
        return None
    return row["oos"] / row["n"]


def stock_now(storage: Storage, city: str | None = None) -> list[dict]:
    """Peakfuel products on the first page of the latest day that are out of stock.

    Random one-day OOS elsewhere is noise; this is 'cannot sell today'.
    """
    rows = [
        r
        for r in stock_issues(storage, city)
        if r["day"] == LATEST_DAY
    ]
    uniq = {}
    for r in rows:
        uniq[(r["product_id"], r["store_id"])] = r
    return sorted(uniq.values(), key=lambda r: (r["city"], r["store_name"], r["title"]))


def stock_issues(storage: Storage, city: str | None = None) -> list[dict]:
    """Peakfuel products that appeared on page 1 while out of stock, plus SKUs that flipped to OOS."""
    rows = _page1_rows(storage, city)
    ours = [r for r in rows if r["brand"] == BRAND]
    # First in-stock day vs later OOS for the same product×store (any keyword).
    timeline: dict[tuple, dict[str, set]] = defaultdict(lambda: {"in": set(), "out": set(), "meta": None})
    appearances = []
    for r in ours:
        key = (r["product_id"], r["store_id"])
        if r["in_stock"]:
            timeline[key]["in"].add(r["day"])
        else:
            timeline[key]["out"].add(r["day"])
            appearances.append(r)
        timeline[key]["meta"] = r

    issues = []
    seen = set()
    for r in appearances:
        key = (r["product_id"], r["store_id"], r["day"], r["keyword"])
        if key in seen:
            continue
        seen.add(key)
        hist = timeline[(r["product_id"], r["store_id"])]
        first_in = min(hist["in"]) if hist["in"] else None
        first_out = min(hist["out"]) if hist["out"] else None
        flipped = bool(first_in and first_out and first_out > first_in)
        issues.append(
            {
                "day": r["day"],
                "store_id": r["store_id"],
                "store_name": r["store_name"],
                "city": r["city"],
                "product_id": r["product_id"],
                "title": r["title"],
                "keyword": r["keyword"],
                "position": r["position"],
                "sponsored": bool(r["sponsored"]),
                "flipped_to_oos": flipped,
                "first_in_stock_day": first_in,
                "first_oos_day": first_out,
            }
        )
    issues.sort(key=lambda x: (x["day"], x["city"], x["store_id"], x["keyword"]))
    return issues


def store_keyword_grid(storage: Storage, keyword: str, channel: str = "organic") -> list[dict]:
    rows = _page1_rows(storage, keyword=keyword)
    cells = _measured_cells(storage, keyword=keyword)
    want_sponsored = channel == "sponsored"
    stores = storage.query("SELECT store_id, name, city FROM stores ORDER BY city, store_id")
    out = []
    for s in stores:
        by_day = {}
        for day in DAYS:
            cell_rows = [
                r
                for r in rows
                if r["store_id"] == s["store_id"] and r["day"] == day and bool(r["sponsored"]) == want_sponsored
            ]
            measured = any(c[0] == day and c[1] == s["store_id"] for c in cells)
            empty = any(c[0] == day and c[1] == s["store_id"] and c[4] == 0 for c in cells)
            if not measured:
                by_day[day] = None
            elif empty:
                by_day[day] = None
            else:
                slots = len(cell_rows)
                ours = sum(1 for r in cell_rows if r["brand"] == BRAND)
                by_day[day] = (ours / slots) if slots else None
        out.append({**dict(s), "days": [by_day[d] for d in DAYS]})
    return out


def cities(storage: Storage) -> list[str]:
    return [r["city"] for r in storage.query("SELECT DISTINCT city FROM stores ORDER BY city")]


def mean_share(points: list[dict], days: list[str]) -> float | None:
    nums = dens = 0.0
    for p in points:
        if p["day"] not in days:
            continue
        if p["available_weighted_slots"]:
            nums += p["peakfuel_weighted_slots"]
            dens += p["available_weighted_slots"]
    if not dens:
        return None
    return nums / dens
