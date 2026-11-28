from __future__ import annotations

import json
import re
from typing import Any

import httpx

from peakfuel.config import LLM_API_KEY, LLM_BASE_URL, LLM_MODEL
from peakfuel.db import Storage
from peakfuel.tools import TOOLS, dispatch

SYSTEM = """You are the morning assistant for Peakfuel's brand manager on QuickShelf.

You answer only from tool results. If a tool returns share: null, that day was not measured — say "not measured". Never convert missing data into 0.

Definitions you must keep:
- First page = positions 1–8.
- Organic and sponsored are separate. Do not quote a combined visibility number unless asked, and then still show both parts.
- Numbers that summarise across keywords are weighted by monthly search volume.
- Stock: a ranked OOS product cannot sell. Check stock before blaming rank.

Be brief. Lead with the answer, then 2–4 supporting numbers with days/cities/keywords. If you used tools, your claims must match them.
"""

FALLBACK_INTENTS = [
    (re.compile(r"\b(brief|headline|how did we do|overview|yesterday|this week)\b", re.I), "get_morning_brief", {}),
    (re.compile(r"\bstock|oos|out of stock\b", re.I), "get_stock_issues", {}),
    (re.compile(r"\bcompetitor|who took|brawn|nutrova|grainly|cocobloom|fitfolk\b", re.I), "get_competitors", {}),
    (re.compile(r"\bcoverage|measured|missing|quality|trust\b", re.I), "get_coverage", {}),
]


def _extract_keyword(question: str, storage: Storage) -> str | None:
    kws = [r["keyword"] for r in storage.query("SELECT keyword FROM keywords")]
    q = question.lower()
    for kw in sorted(kws, key=len, reverse=True):
        if kw.lower() in q:
            return kw
    return None


def _extract_city(question: str) -> str | None:
    q = question.lower()
    if "bengaluru" in q or "bangalore" in q:
        return "Bengaluru"
    if "pune" in q:
        return "Pune"
    return None


def fallback_answer(storage: Storage, question: str) -> dict:
    """Deterministic path when no LLM key is set. Still uses the same tools."""
    kw = _extract_keyword(question, storage)
    city = _extract_city(question)
    evidence = []

    if kw:
        vis = dispatch(storage, "get_visibility", {"keyword": kw, "city": city})
        evidence.append({"tool": "get_visibility", "args": {"keyword": kw, "city": city}, "result": vis})
        org_r, org_b = vis["organic_recent"], vis["organic_baseline"]
        where = city or "all cities"
        text = (
            f"On '{kw}' ({where}), Peakfuel organic first-page share is "
            f"{_pct(org_r)} over the last four days vs {_pct(org_b)} in week one. "
            f"Sponsored: {_pct(vis['sponsored_recent'])} vs {_pct(vis['sponsored_baseline'])}."
        )
        if org_r is None or org_b is None:
            text += " Some of that window was not measured."
        return {"answer": text, "mode": "fallback", "evidence": evidence}

    for rx, name, args in FALLBACK_INTENTS:
        if rx.search(question):
            result = dispatch(storage, name, args)
            evidence.append({"tool": name, "args": args, "result": result})
            if name == "get_morning_brief":
                return {"answer": result["headline"], "mode": "fallback", "evidence": evidence}
            if name == "get_stock_issues":
                flips = result.get("flipped_to_oos") or []
                if not flips:
                    return {
                        "answer": "No Peakfuel first-page SKUs flipped to out of stock in the last four days.",
                        "mode": "fallback",
                        "evidence": evidence,
                    }
                uniq = {}
                for row in flips:
                    uniq[(row["product_id"], row["store_name"])] = row
                bits = [
                    f"{r['title']} at {r['store_name']} ({r['city']}) from {r['first_oos_day']}"
                    for r in uniq.values()
                ]
                return {
                    "answer": "Peakfuel first-page stock problems: " + "; ".join(bits[:6]) + ".",
                    "mode": "fallback",
                    "evidence": evidence,
                }
            if name == "get_competitors":
                brands = [b for b in result["brands"] if not b["is_us"]]
                brands.sort(key=lambda b: b["organic_recent"] - b["organic_baseline"], reverse=True)
                g = brands[0] if brands else None
                text = (
                    f"{g['brand']} gained the most organic first-page occupancy vs week one."
                    if g
                    else "No competitor comparison available."
                )
                return {"answer": text, "mode": "fallback", "evidence": evidence}
            if name == "get_coverage":
                warns = [f["message"] for f in result["findings"] if f["severity"] in ("warning", "blocker")]
                text = warns[0] if warns else "First-page crawl coverage looks complete. See findings for caveats."
                return {"answer": text, "mode": "fallback", "evidence": evidence}

    brief = dispatch(storage, "get_morning_brief", {})
    evidence.append({"tool": "get_morning_brief", "args": {}, "result": brief})
    return {
        "answer": brief["headline"] + " Ask about a keyword, stock, competitors, or coverage for more.",
        "mode": "fallback",
        "evidence": evidence,
    }


def _pct(x: float | None) -> str:
    if x is None:
        return "not measured"
    return f"{x*100:.0f}%"


def llm_answer(storage: Storage, question: str) -> dict:
    evidence = []
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": SYSTEM},
        {"role": "user", "content": question},
    ]
    with httpx.Client(timeout=45.0) as http:
        for _ in range(6):
            r = http.post(
                f"{LLM_BASE_URL}/chat/completions",
                headers={"Authorization": f"Bearer {LLM_API_KEY}", "Content-Type": "application/json"},
                json={
                    "model": LLM_MODEL,
                    "messages": messages,
                    "tools": TOOLS,
                    "tool_choice": "auto",
                    "temperature": 0.1,
                },
            )
            r.raise_for_status()
            choice = r.json()["choices"][0]
            msg = choice["message"]
            messages.append(msg)
            calls = msg.get("tool_calls") or []
            if not calls:
                answer = (msg.get("content") or "").strip()
                return {
                    "answer": answer,
                    "mode": "llm",
                    "model": LLM_MODEL,
                    "evidence": evidence,
                }
            for call in calls:
                fn = call["function"]["name"]
                raw_args = call["function"].get("arguments") or "{}"
                try:
                    args = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
                except json.JSONDecodeError:
                    args = {}
                result = dispatch(storage, fn, args)
                evidence.append({"tool": fn, "args": args, "result": result})
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": call["id"],
                        "content": json.dumps(result, default=str),
                    }
                )
    return {
        "answer": "The model kept calling tools without finishing. Use the evidence below.",
        "mode": "llm",
        "model": LLM_MODEL,
        "evidence": evidence,
    }


def ask(storage: Storage, question: str) -> dict:
    question = (question or "").strip()
    if not question:
        return {"answer": "Ask a question about Peakfuel on QuickShelf.", "mode": "empty", "evidence": []}
    if not LLM_API_KEY:
        return fallback_answer(storage, question)
    try:
        return llm_answer(storage, question)
    except Exception as e:
        fb = fallback_answer(storage, question)
        fb["answer"] = fb["answer"] + f" (LLM call failed: {type(e).__name__}; used the data tools directly.)"
        fb["llm_error"] = str(e)
        return fb
