"""Structured tools the ask-box is allowed to call. Tested without an LLM."""

from __future__ import annotations

from peakfuel.checks import coverage_table, findings
from peakfuel.config import DAYS, LATEST_DAY
from peakfuel.db import Storage
from peakfuel.insights import build_brief
from peakfuel.metrics import (
    BASELINE_DAYS,
    RECENT_DAYS,
    competitor_table,
    daily_visibility,
    keyword_table,
    mean_share,
    stock_issues,
    store_keyword_grid,
)

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "get_morning_brief",
            "description": "The one-paragraph morning takeaway plus headline numbers for Peakfuel.",
            "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_visibility",
            "description": (
                "Volume-weighted first-page share for Peakfuel, organic and sponsored kept separate. "
                "share is null when that day was not measured — never interpret null as 0."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "city": {"type": "string", "description": "Bengaluru or Pune. Omit for all cities."},
                    "keyword": {"type": "string"},
                },
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_keyword_table",
            "description": "Per-keyword organic/sponsored share for week one vs the last four days.",
            "parameters": {
                "type": "object",
                "properties": {"city": {"type": "string"}},
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_competitors",
            "description": "Weighted first-page occupancy by brand, organic vs sponsored.",
            "parameters": {
                "type": "object",
                "properties": {
                    "city": {"type": "string"},
                    "keyword": {"type": "string"},
                },
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_stock_issues",
            "description": "Peakfuel products seen on the first page while out of stock.",
            "parameters": {
                "type": "object",
                "properties": {"city": {"type": "string"}},
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_coverage",
            "description": "What was measured vs expected, plus data-quality findings.",
            "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_store_grid",
            "description": "Per-store daily organic (or sponsored) first-page share for one keyword.",
            "parameters": {
                "type": "object",
                "properties": {
                    "keyword": {"type": "string"},
                    "channel": {"type": "string", "enum": ["organic", "sponsored"]},
                },
                "required": ["keyword"],
                "additionalProperties": False,
            },
        },
    },
]


def _round_share(x):
    if x is None:
        return None
    return round(float(x), 4)


def _clean_series(points: list[dict]) -> list[dict]:
    return [
        {
            "day": p["day"],
            "share": _round_share(p.get("share")),
            "measured_cells": p.get("measured_cells"),
            "empty_cells": p.get("empty_cells"),
        }
        for p in points
    ]


def dispatch(storage: Storage, name: str, args: dict | None = None) -> dict:
    args = args or {}
    city = args.get("city") or None
    keyword = args.get("keyword") or None
    if city == "":
        city = None
    if keyword == "":
        keyword = None

    if name == "get_morning_brief":
        brief = build_brief(storage)
        return {
            "as_of": brief["as_of"],
            "headline": brief["headline"],
            "organic_recent": _round_share(brief["organic_recent"]),
            "organic_baseline": _round_share(brief["organic_baseline"]),
            "organic_delta_pp": _round_share(brief["organic_delta"]),
            "sponsored_recent": _round_share(brief["sponsored_recent"]),
            "sponsored_baseline": _round_share(brief["sponsored_baseline"]),
            "drop_day": brief["drop_day"],
            "top_losers": [
                {
                    "keyword": k["keyword"],
                    "monthly_searches": k["monthly_searches"],
                    "organic_recent": _round_share(k["organic_recent"]),
                    "organic_baseline": _round_share(k["organic_baseline"]),
                    "organic_delta": _round_share(k["organic_delta"]),
                }
                for k in brief["top_losers"]
            ],
            "stock_flips": brief["stock_flips"],
            "competitor_gainer": brief["competitor_gainer"],
            "windows": {
                "baseline_days": BASELINE_DAYS,
                "recent_days": RECENT_DAYS,
                "definition": (
                    "Share = Peakfuel first-page slots / all first-page slots of that channel, "
                    "weighted by monthly search volume. Organic and sponsored are never mixed. "
                    "Unmeasured cells are omitted, not zero."
                ),
            },
        }

    if name == "get_visibility":
        vis = daily_visibility(storage, city=city, keyword=keyword)
        return {
            "city": city,
            "keyword": keyword,
            "as_of": LATEST_DAY,
            "organic_baseline": _round_share(mean_share(vis["organic"], BASELINE_DAYS)),
            "organic_recent": _round_share(mean_share(vis["organic"], RECENT_DAYS)),
            "sponsored_baseline": _round_share(mean_share(vis["sponsored"], BASELINE_DAYS)),
            "sponsored_recent": _round_share(mean_share(vis["sponsored"], RECENT_DAYS)),
            "organic_daily": _clean_series(vis["organic"]),
            "sponsored_daily": _clean_series(vis["sponsored"]),
            "presence_daily": _clean_series(vis["presence"]),
        }

    if name == "get_keyword_table":
        rows = keyword_table(storage, city=city)
        return {
            "city": city,
            "rows": [
                {
                    "keyword": r["keyword"],
                    "monthly_searches": r["monthly_searches"],
                    "organic_baseline": _round_share(r["organic_baseline"]),
                    "organic_recent": _round_share(r["organic_recent"]),
                    "organic_delta": _round_share(r["organic_delta"]),
                    "sponsored_baseline": _round_share(r["sponsored_baseline"]),
                    "sponsored_recent": _round_share(r["sponsored_recent"]),
                }
                for r in rows
            ],
        }

    if name == "get_competitors":
        rows = competitor_table(storage, city=city, keyword=keyword)
        return {
            "city": city,
            "keyword": keyword,
            "days": DAYS,
            "brands": [
                {
                    "brand": r["brand"],
                    "is_us": r["is_us"],
                    "organic_baseline": round(r["organic_baseline"], 1),
                    "organic_recent": round(r["organic_recent"], 1),
                    "sponsored_baseline": round(r["sponsored_baseline"], 1),
                    "sponsored_recent": round(r["sponsored_recent"], 1),
                    "organic_daily": [round(x, 1) for x in r["organic"]],
                    "sponsored_daily": [round(x, 1) for x in r["sponsored"]],
                    "note": "Values are search-volume-weighted slot occupancies, not percentages.",
                }
                for r in rows
            ],
        }

    if name == "get_stock_issues":
        rows = stock_issues(storage, city=city)
        recent = [r for r in rows if r["day"] in RECENT_DAYS]
        return {
            "city": city,
            "n_page1_oos_rows": len(rows),
            "n_recent": len(recent),
            "recent": recent[:80],
            "flipped_to_oos": [r for r in recent if r["flipped_to_oos"]][:80],
        }

    if name == "get_coverage":
        return {
            "by_day_city": coverage_table(storage),
            "findings": findings(storage),
            "rule": "If a cell was not measured, say so. Never report it as 0% visibility.",
        }

    if name == "get_store_grid":
        kw = args.get("keyword")
        if not kw:
            return {"error": "keyword is required"}
        channel = args.get("channel") or "organic"
        return {
            "keyword": kw,
            "channel": channel,
            "days": DAYS,
            "stores": store_keyword_grid(storage, kw, channel),
        }

    return {"error": f"unknown tool {name}"}
