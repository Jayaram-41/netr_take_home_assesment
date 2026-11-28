# Peakfuel on QuickShelf

Netr founding-engineer take-home. **Part 1** is the live Zepto crawl. **Part 2** is Peakfuel on the QuickShelf mock.

Part 1 brand: **Peakfuel**, same client as Part 2. I collected full first-page SERPs for the brief’s 10 keywords (not a single-seller slice) so I could see who actually occupies those searches on Zepto. Peakfuel itself does not appear in this crawl. [CONFIRM]

Brand: **Peakfuel**. Platform: the QuickShelf mock in `docs/quickshelf_mock.py`. The brand manager gets one morning page: first-page visibility (positions 1–8), organic vs sponsored kept apart, search-volume weighting, stock, competitors, and an ask-box grounded in the same numbers.

## How to run

Python 3.10+. From the repo root:

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
```

### Part 1 — Zepto table

CSV is already in `part1/zepto_search.csv`. Serve the table:

```bash
python part1/view.py
```

Open **http://127.0.0.1:8766/view.html**

### Part 2 — Peakfuel dashboard

Three terminals:

```bash
python docs/quickshelf_mock.py
python -m peakfuel crawl
python -m peakfuel serve
```

Open http://127.0.0.1:8000

The crawler is **resumable**. Kill it halfway and run `python -m peakfuel crawl` again — it continues from unfinished jobs. `python -m peakfuel crawl --reset` wipes the DB tables and starts over.

Optional:

```bash
python -m peakfuel check          # data-quality report
python -m peakfuel eval           # ask-box tool tests (needs a finished crawl)
pytest                            # unit tests, no mock server required
python chat-logs/export_cursor_logs.py
```

## What each piece does

1. **Crawler** — walks stores × keywords × days × pages against QuickShelf. Page 1 first (that is the morning page), then deeper pages. Honours `Retry-After`, retries 5xx and timeouts, and **does not treat a 200 with missing `total` as an empty search** (the mock does this). Every successful page is committed before the next claim, so a kill cannot lose completed cells.
2. **Storage** — SQLite (`data/quickshelf.db`): raw JSON pages, parsed rows, job state. The dashboard, checks, and ask-box all read this file.
3. **Checks** — coverage, failed deeper pages, valid empty SERPs vs failures, store-id mismatches, near-duplicate stores, position gaps. Findings are stored and shown; they never rewrite a miss as 0%.
4. **The page** — one takeaway, organic vs sponsored trend, keyword losses, who took slots, stock flips, trust notes.
5. **Ask-box** — the model may only call typed tools (`get_visibility`, `get_stock_issues`, …). `python -m peakfuel eval` asserts on those tools, which is how we know the answers are right even when the prose is an LLM.

## Metric definitions

- **First page** = positions 1–8, sponsored and organic together on the screen, then split by the `sponsored` flag.
- **Organic share** = Peakfuel organic slots / organic slots on that page, then weighted by `monthly_searches` across measured store×keyword cells.
- **Sponsored share** is the same formula on ad slots only. There is no combined “visibility” KPI on the page — a brand that only buys ads looks healthy until the budget stops.
- **Empty SERPs** (`total: 0`) are excluded from the denominator. They are not “Peakfuel at 0%”.
- **Unmeasured cells** (failed fetches) are omitted. Charts leave a gap rather than plotting 0.

Baseline = 1–7 Nov 2026. Recent = 11–14 Nov 2026. The drop-day callout is the largest break vs the trailing three days, not a hardcoded date.

## Main choices

- **SQLite, not Postgres.** One file, zero ops, reviewers can kill/restart the crawler against it. WAL + a write lock so threads do not corrupt job claims.
- **Page-1 priority.** The brand manager’s question is the first screen. Deeper pages still crawl, but a 502 on page 2 does not blank out first-page metrics.
- **Tools, not “RAG over CSV”.** The ask-box cannot invent a share. If the LLM is missing, the fallback uses the same functions.
- **Discover mock misbehaviour from the contract, not from decoding the server.** Soft-fail = 200 without `total`. 429 = wait. 502 = retry then mark unmeasured. Duplicate stores = identical first pages on most cells in the same city.

## Left out on purpose

- Position-decay inside 1–8 (slot 1 vs slot 8). Equal weight on the first screen; easy to add.
- Auth, scheduling, email alerts.
- A warehouse model (dbt, partitions). Too much for 12 stores × 12 keywords × 14 days.
- Hard-coding the mock’s plot (which competitor, which SKU, which day). The page has to *find* it.

## If this ran every night for 40 stores × 150 keywords × 4 times a day

~72k page fetches/day if you keep 3 pages. SQLite and a laptop thread pool stop being the right shape.

- Job queue (Redis/SQS) partitioned by store, workers that never share a process with the dashboard.
- Crawl **today + yesterday** incrementally; backfills are a separate job.
- Budget rate limits per platform, not a global 8 rps.
- Store Parquet/DuckDB for the metrics layer; SQLite stays for job state at most.
- Data tests in CI (row counts, `total` present, no 0-filled holes) before the page is allowed to open.
- The ask-box still only sees pre-aggregated tools — do not let the model scan 72k raw SERPs.

## Where I disagreed with the AI’s first instincts

- Do **not** ship a single SOV number that mixes ads and organic.
- Do **not** save HTTP 200 empty bodies as “no products” when `total` is missing.
- Do **not** plot missing days as 0%.
- Do **not** hardcode “Brawn from 11 Nov” even though the mock source makes that tempting — detect the break from the series.
- Prefer a small FastAPI page over Streamlit so the ask-box, coverage banner, and metrics share one process and one DB.

## Tests

`pytest` covers the weighting formula, soft-fail handling, and crawler resume. After a full crawl, `python -m peakfuel eval` checks the live DB: Bengaluru × protein bar organic down vs week one, a real empty SERP, a Peakfuel SKU that flipped to OOS, competitor organic occupancy up.

## Chat logs

See **`chatLogs.md`** at the repo root. Raw JSONL is under `chat-logs/cursor/`.

## Part 1

Live Zepto first-page search for 3 Bengaluru localities (Koramangala, Whitefield, Yelahanka) × 10 keywords, via Zepto’s own BFF (`POST /user-search-service/api/v3/search`), not a headed browser. Results: `part1/zepto_search.csv`. Half-page notes: `part1/WRITEUP.md`. Redacted raw responses: `part1/raw_samples/`.

```bash
python part1/view.py
```

Table: **http://127.0.0.1:8766/view.html**

To recrawl: `python part1/search_one.py` (needs a gitignored `part1/_session.json` from a fresh browser session). `request-signature` is recomputed per request from the website recipe.
