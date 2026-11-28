from __future__ import annotations

import random
import threading
import time
from dataclasses import dataclass
from typing import Any

import httpx

from peakfuel.config import QUICKSHELF_URL, REQUEST_TIMEOUT, REQUESTS_PER_SEC


class SoftFailure(Exception):
    """HTTP 200 that is not a valid search payload (e.g. missing `total`)."""


class RateLimited(Exception):
    def __init__(self, retry_after: float):
        super().__init__(f"rate limited, retry after {retry_after}s")
        self.retry_after = retry_after


class UpstreamError(Exception):
    def __init__(self, status: int, body: Any):
        super().__init__(f"upstream {status}: {body}")
        self.status = status
        self.body = body


class RateLimiter:
    """Simple token bucket shared across crawler threads."""

    def __init__(self, rate: float = REQUESTS_PER_SEC, burst: float | None = None):
        self.rate = rate
        self.burst = burst if burst is not None else max(rate, 1.0)
        self.tokens = self.burst
        self.t = time.monotonic()
        self.lock = threading.Lock()

    def wait(self) -> None:
        while True:
            with self.lock:
                now = time.monotonic()
                self.tokens = min(self.burst, self.tokens + (now - self.t) * self.rate)
                self.t = now
                if self.tokens >= 1:
                    self.tokens -= 1
                    return
                need = (1 - self.tokens) / self.rate
            time.sleep(need)


@dataclass
class SearchPage:
    store_id: str
    keyword: str
    day: str
    page: int
    total: int
    has_next: bool
    results: list[dict]
    raw: dict
    requested_store_id: str


class QuickShelfClient:
    def __init__(self, base_url: str = QUICKSHELF_URL, limiter: RateLimiter | None = None):
        self.base_url = base_url.rstrip("/")
        self.limiter = limiter or RateLimiter()
        self.http = httpx.Client(base_url=self.base_url, timeout=REQUEST_TIMEOUT)

    def close(self) -> None:
        self.http.close()

    def _get(self, path: str, params: dict | None = None) -> tuple[int, dict, httpx.Headers]:
        self.limiter.wait()
        try:
            r = self.http.get(path, params=params)
        except httpx.TimeoutException as e:
            raise UpstreamError(598, {"error": "timeout"}) from e
        except httpx.HTTPError as e:
            raise UpstreamError(599, {"error": str(e)}) from e
        try:
            body = r.json()
        except Exception:
            body = {"error": "non_json", "text": r.text[:500]}
        if r.status_code == 429:
            retry = r.headers.get("Retry-After", "1")
            try:
                retry_after = float(retry)
            except ValueError:
                retry_after = 1.0
            raise RateLimited(retry_after)
        return r.status_code, body, r.headers

    def _get_ok(self, path: str, params: dict | None = None, tries: int = 8) -> dict:
        last: Exception | None = None
        for attempt in range(tries):
            try:
                code, body, _ = self._get(path, params)
            except RateLimited as e:
                last = e
                backoff_sleep(attempt, e.retry_after)
                continue
            if code == 200:
                return body
            last = UpstreamError(code, body)
            backoff_sleep(attempt)
        raise last or UpstreamError(599, {"error": "exhausted"})

    def health(self) -> dict:
        # /health is not rate-limited on the mock, but still go through _get_ok
        # without the limiter? Keep it simple — a couple of retries is enough.
        last: Exception | None = None
        for attempt in range(6):
            try:
                r = self.http.get("/health")
                if r.status_code == 200:
                    return r.json()
                last = UpstreamError(r.status_code, r.text)
            except Exception as e:
                last = e
            backoff_sleep(attempt)
        raise last or UpstreamError(599, {"error": "health failed"})

    def stores(self) -> list[dict]:
        return self._get_ok("/v1/stores")["stores"]

    def keywords(self) -> list[dict]:
        return self._get_ok("/v1/keywords")["keywords"]

    def search(self, store: str, keyword: str, day: str, page: int = 1) -> SearchPage:
        code, body, _ = self._get(
            "/v1/search",
            params={"store": store, "keyword": keyword, "day": day, "page": page},
        )
        if code != 200:
            raise UpstreamError(code, body)
        # Docs: total is always present on a valid response. The mock sometimes
        # returns 200 with empty results and no total — treat as a failed fetch,
        # never as "this search has no products".
        if "total" not in body or "results" not in body:
            raise SoftFailure(f"search payload missing required fields: {sorted(body.keys())}")
        if body.get("total", 0) > 0 and not body.get("results"):
            raise SoftFailure("total > 0 but results empty")
        return SearchPage(
            store_id=str(body.get("store_id") or store),
            keyword=keyword,
            day=day,
            page=int(body.get("page") or page),
            total=int(body["total"]),
            has_next=bool(body.get("has_next")),
            results=list(body.get("results") or []),
            raw=body,
            requested_store_id=store,
        )


def backoff_sleep(attempt: int, retry_after: float | None = None) -> None:
    if retry_after is not None:
        time.sleep(retry_after + random.random() * 0.2)
        return
    time.sleep(min(8.0, 0.4 * (2 ** attempt)) + random.random() * 0.3)
