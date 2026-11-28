from pathlib import Path

from peakfuel.crawler import claim_job, ensure_jobs
from peakfuel.db import connect


def test_claim_skips_done_and_resets_in_progress(tmp_path: Path):
    storage = connect(tmp_path / "c.db")
    stores = [{"store_id": "S01", "name": "A", "city": "Bengaluru", "lat": 0, "lng": 0}]
    keywords = [{"keyword": "oats", "monthly_searches": 1}]
    from peakfuel.crawler import DAYS

    ensure_jobs(storage, stores, keywords, days=DAYS[:1])
    # Pretend page 1 finished in a previous run.
    storage.execute(
        "UPDATE jobs SET status='done' WHERE store_id='S01' AND keyword='oats' AND day=? AND page=1",
        (DAYS[0],),
    )
    # Crash leftover
    storage.execute(
        "UPDATE jobs SET status='in_progress' WHERE page=2"
    )
    n = ensure_jobs(storage, stores, keywords, days=DAYS[:1])
    assert n > 0
    row = storage.query_one("SELECT status FROM jobs WHERE page=2")
    assert row["status"] == "pending"
    job = claim_job(storage)
    assert job["page"] != 1  # page 1 already done
    storage.close()
