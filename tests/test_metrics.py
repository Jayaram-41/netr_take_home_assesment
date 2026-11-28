from pathlib import Path

from peakfuel.db import connect
from peakfuel.metrics import weighted_share


def _seed(storage):
    storage.executemany(
        "INSERT INTO stores(store_id, name, city, lat, lng) VALUES (?,?,?,?,?)",
        [("S01", "A", "Bengaluru", 0, 0), ("S02", "B", "Bengaluru", 0, 0)],
    )
    storage.executemany(
        "INSERT INTO keywords(keyword, monthly_searches) VALUES (?,?)",
        [("protein bar", 90), ("matcha powder", 10)],
    )
    # Two days. Protein bar: 6 organic slots, Peakfuel has 3 then 1.
    # Matcha: 6 organic, Peakfuel has 0 both days. High-volume drop should dominate.
    rows = []
    pages = []
    jobs = []
    for day, pf in [("2026-11-01", 3), ("2026-11-02", 1)]:
        for store in ("S01", "S02"):
            for kw, vol_ignore in (("protein bar", 90), ("matcha powder", 10)):
                jobs.append((store, kw, day, 1, "done", 1, None, day))
                pages.append((store, kw, day, 1, store, 8, 0, 8, "{}", day))
                brands = (["Peakfuel"] * pf + ["Brawn"] * (6 - pf)) if kw == "protein bar" else ["Cocobloom"] * 6
                pos = 1
                # pos 1 sponsored other brand, 2-7 organic, 8 sponsored
                rows.append((store, kw, day, 1, 1, "PX", "ad", "Brawn", 10, 10, 1, 1))
                pos = 2
                for b in brands:
                    rows.append((store, kw, day, 1, pos, f"P{pos}", "t", b, 10, 10, 1, 0))
                    pos += 1
                rows.append((store, kw, day, 1, 8, "PY", "ad2", "Nutrova", 10, 10, 1, 1))
    storage.executemany("INSERT INTO jobs(store_id,keyword,day,page,status,attempts,last_error,updated_at) VALUES (?,?,?,?,?,?,?,?)", jobs)
    storage.executemany(
        "INSERT INTO pages(store_id,keyword,day,page,requested_store_id,total,has_next,n_results,raw_json,fetched_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
        pages,
    )
    storage.executemany(
        "INSERT INTO results(store_id,keyword,day,page,position,product_id,title,brand,price,mrp,in_stock,sponsored) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        rows,
    )


def test_volume_weighting_makes_protein_bar_dominate(tmp_path: Path):
    storage = connect(tmp_path / "m.db")
    _seed(storage)
    from peakfuel.metrics import daily_visibility

    vis = daily_visibility(storage)
    d1 = next(p for p in vis["organic"] if p["day"] == "2026-11-01")
    d2 = next(p for p in vis["organic"] if p["day"] == "2026-11-02")
    # protein bar 3/6 then 1/6; matcha 0/6 both days; equal stores.
    # weighted d1 = (3/6*90 + 0/6*10) / (90+10) = 0.45 per store, same both stores → 0.45
    # d2 = (1/6*90)/100 = 0.15
    assert d1["share"] is not None and abs(d1["share"] - 0.45) < 0.001
    assert d2["share"] is not None and abs(d2["share"] - 0.15) < 0.001
    # sponsored is other brands only
    s1 = next(p for p in vis["sponsored"] if p["day"] == "2026-11-01")
    assert s1["share"] == 0.0
    storage.close()


def test_unmeasured_is_none_not_zero(tmp_path: Path):
    storage = connect(tmp_path / "m.db")
    _seed(storage)
    # No jobs/pages for 2026-11-03 → share None
    cells = {("2026-11-03", "S01", "protein bar", "Bengaluru", 8)}
    series = weighted_share([], cells, "organic")
    # slots==0 so the cell is skipped; share stays None (not 0)
    assert series["2026-11-03"]["share"] is None
    storage.close()
