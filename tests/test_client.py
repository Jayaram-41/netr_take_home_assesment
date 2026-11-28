import pytest

from peakfuel.client import QuickShelfClient, SoftFailure, SearchPage


class DummyResp:
    def __init__(self, status_code, body, headers=None):
        self.status_code = status_code
        self._body = body
        self.headers = headers or {}
        self.text = str(body)

    def json(self):
        return self._body


def test_missing_total_is_soft_failure(monkeypatch):
    c = QuickShelfClient.__new__(QuickShelfClient)
    c.base_url = "http://x"
    c.limiter = type("L", (), {"wait": lambda self: None})()

    def fake_get(path, params=None):
        return DummyResp(200, {"store_id": "S01", "keyword": "oats", "day": "2026-11-01", "page": 1, "has_next": False, "results": []})

    c.http = type("H", (), {"get": staticmethod(fake_get)})()
    c.limiter = type("L", (), {"wait": lambda self: None})()

    # Bypass _get and unit-test search() validation via monkeypatched _get
    def _get(path, params=None):
        return 200, {"store_id": "S01", "results": [], "has_next": False, "page": 1}, {}

    c._get = _get
    with pytest.raises(SoftFailure):
        c.search("S01", "oats", "2026-11-01", 1)


def test_valid_empty_serp():
    c = QuickShelfClient.__new__(QuickShelfClient)

    def _get(path, params=None):
        return 200, {
            "store_id": "S08",
            "keyword": "matcha powder",
            "day": "2026-11-01",
            "page": 1,
            "total": 0,
            "has_next": False,
            "results": [],
        }, {}

    c._get = _get
    page = c.search("S08", "matcha powder", "2026-11-01", 1)
    assert isinstance(page, SearchPage)
    assert page.total == 0
    assert page.results == []
