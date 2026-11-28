from __future__ import annotations

from peakfuel.config import BRAND, DAYS, LATEST_DAY
from peakfuel.db import Storage
from peakfuel.metrics import (
    BASELINE_DAYS,
    RECENT_DAYS,
    cities,
    competitor_table,
    daily_visibility,
    keyword_table,
    mean_share,
    page1_oos_rate,
    stock_now,
)


def _pct(x: float | None) -> str:
    if x is None:
        return "n/a"
    return f"{x * 100:.0f}%"


def _pp(x: float | None) -> str:
    if x is None:
        return "n/a"
    sign = "+" if x >= 0 else ""
    return f"{sign}{x * 100:.0f} pp"


def _biggest_drop(organic: list[dict]) -> tuple[str, float] | None:
    shares = [(p["day"], p["share"]) for p in organic if p["share"] is not None]
    best = None
    for i in range(3, len(shares)):
        prev = [s for _, s in shares[i - 3 : i]]
        if not prev or shares[i][1] is None:
            continue
        mean_prev = sum(prev) / len(prev)
        drop = mean_prev - shares[i][1]
        if best is None or drop > best[1]:
            best = (shares[i][0], drop)
    if best and best[1] >= 0.02:
        return best
    return None


def _gainer(comps: list[dict], channel: str) -> dict | None:
    others = [c for c in comps if not c["is_us"]]
    if not others:
        return None
    key_r = f"{channel}_recent"
    key_b = f"{channel}_baseline"
    others.sort(key=lambda c: c[key_r] - c[key_b], reverse=True)
    top = others[0]
    if top[key_r] - top[key_b] <= 0:
        return None
    return {"brand": top["brand"], "delta": top[key_r] - top[key_b]}


def build_brief(storage: Storage, city: str | None = None) -> dict:
    vis = daily_visibility(storage, city=city)
    org_base = mean_share(vis["organic"], BASELINE_DAYS)
    org_recent = mean_share(vis["organic"], RECENT_DAYS)
    sp_base = mean_share(vis["sponsored"], BASELINE_DAYS)
    sp_recent = mean_share(vis["sponsored"], RECENT_DAYS)
    org_delta = (org_recent - org_base) if org_base is not None and org_recent is not None else None
    sp_delta = (sp_recent - sp_base) if sp_base is not None and sp_recent is not None else None

    city_notes = []
    for c in cities(storage):
        if city and c != city:
            continue
        cv = daily_visibility(storage, city=c)
        b = mean_share(cv["organic"], BASELINE_DAYS)
        r = mean_share(cv["organic"], RECENT_DAYS)
        if b is None or r is None:
            continue
        city_notes.append({"city": c, "baseline": b, "recent": r, "delta": r - b})
    city_notes.sort(key=lambda x: x["delta"])

    kws = keyword_table(storage, city=city)
    losers = [k for k in kws if k["organic_delta"] is not None]
    losers.sort(key=lambda k: (k["organic_delta"], -k["monthly_searches"]))
    top_losers = losers[:3]
    focus_city = city or (city_notes[0]["city"] if city_notes else None)
    focus_kw = top_losers[0]["keyword"] if top_losers else None

    scoped = competitor_table(storage, city=focus_city, keyword=focus_kw) if focus_kw else competitor_table(storage, city=city)
    org_gainer = _gainer(scoped, "organic")
    sp_gainer = _gainer(scoped, "sponsored")
    us = next((c for c in scoped if c["is_us"]), None)

    oos = stock_now(storage, city=city)
    oos_base = page1_oos_rate(storage, BASELINE_DAYS, city=city)
    oos_recent = page1_oos_rate(storage, RECENT_DAYS, city=city)
    drop = _biggest_drop(vis["organic"])

    parts = []
    if org_delta is not None and org_delta <= -0.03:
        where = focus_city or "the network"
        kw_names = ", ".join(k["keyword"] for k in top_losers[:2] if k["organic_delta"] is not None and k["organic_delta"] < -0.05)
        extra = f" Concentrated on {kw_names}." if kw_names else ""
        parts.append(
            f"{BRAND} organic first-page share is {_pct(org_recent)}, "
            f"{_pp(org_delta)} vs week one, worst in {where}.{extra}"
        )
    elif org_delta is not None and org_delta >= 0.03:
        parts.append(
            f"{BRAND} organic first-page share is up {_pp(org_delta)} vs week one, now {_pct(org_recent)}."
        )
    else:
        parts.append(
            f"{BRAND} organic first-page share is roughly flat at {_pct(org_recent)} (last four days vs week one)."
        )

    if drop:
        parts.append(f"It breaks on {drop[0]}.")

    if focus_kw and org_gainer:
        ad_bit = ""
        if us and us["sponsored_recent"] < us["sponsored_baseline"] and sp_gainer:
            ad_bit = (
                f" On ads for '{focus_kw}', {sp_gainer['brand']} took the sponsored slots "
                f"({BRAND} sponsored occupancy fell)."
            )
        parts.append(
            f"On '{focus_kw}' in {focus_city}, {org_gainer['brand']} picked up the organic slots.{ad_bit}"
        )

    if oos_base is not None and oos_recent is not None and oos_recent > oos_base + 0.03:
        parts.append(
            f"First-page out-of-stock among Peakfuel SKUs rose to {_pct(oos_recent)} from {_pct(oos_base)} — check stock before blaming rank."
        )
    elif org_delta is not None and org_delta < -0.03:
        parts.append(
            f"First-page OOS rate is unchanged ({_pct(oos_recent)} vs {_pct(oos_base)} in week one), so this is rank, not stock."
        )

    bullets = []
    for k in top_losers[:3]:
        if k["organic_delta"] is None:
            continue
        bullets.append(
            {
                "label": k["keyword"],
                "detail": (
                    f"organic {_pct(k['organic_recent'])} vs {_pct(k['organic_baseline'])} "
                    f"({_pp(k['organic_delta'])}), {k['monthly_searches']:,} monthly searches"
                ),
            }
        )
    for c in city_notes:
        bullets.append(
            {
                "label": c["city"],
                "detail": f"organic {_pct(c['recent'])} vs {_pct(c['baseline'])} ({_pp(c['delta'])})",
            }
        )

    return {
        "as_of": LATEST_DAY,
        "headline": " ".join(parts),
        "organic_recent": org_recent,
        "organic_baseline": org_base,
        "organic_delta": org_delta,
        "sponsored_recent": sp_recent,
        "sponsored_baseline": sp_base,
        "sponsored_delta": sp_delta,
        "drop_day": drop[0] if drop else None,
        "top_losers": top_losers,
        "cities": city_notes,
        "competitor_gainer": org_gainer["brand"] if org_gainer else None,
        "sponsored_gainer": sp_gainer["brand"] if sp_gainer else None,
        "focus_keyword": focus_kw,
        "focus_city": focus_city,
        "oos_rate_baseline": oos_base,
        "oos_rate_recent": oos_recent,
        "stock_flips": [
            {"title": r["title"], "store": r["store_name"], "city": r["city"], "product_id": r["product_id"]}
            for r in oos
        ],
        "bullets": bullets,
        "window": {"baseline": BASELINE_DAYS, "recent": RECENT_DAYS, "all": DAYS},
    }
