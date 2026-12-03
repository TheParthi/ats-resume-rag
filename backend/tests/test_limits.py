from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.limits import UsageLimiter, UsageLimitMiddleware, group_for

SMALL = {"ai": (2, 3), "search": (2, None), "other": (2, None)}


def test_groups():
    assert group_for("/health") is None
    assert group_for("/cover-letter/") == "ai"
    assert group_for("/jobs/search") == "search"
    assert group_for("/parse") == "other"


def test_per_visitor_limit_then_recovers():
    lim = UsageLimiter(SMALL)
    assert lim.check("ai", "a", 1000) is None
    assert lim.check("ai", "a", 1001) is None
    assert lim.check("ai", "a", 1002) is not None       # third request blocked
    assert lim.check("ai", "b", 1002) is None           # another visitor is fine
    assert lim.check("search", "a", 1002) is None       # other groups are separate


def test_whole_site_daily_limit_resets_next_day():
    lim = UsageLimiter(SMALL)
    assert all(lim.check("ai", ip, 1000) is None for ip in "abc")
    assert "tomorrow" in lim.check("ai", "d", 1000)[0]
    assert lim.check("ai", "d", 1000 + 86400) is None


def test_middleware_returns_429():
    app = FastAPI()
    app.add_middleware(UsageLimitMiddleware, limiter=UsageLimiter(SMALL))

    @app.get("/news")
    def news():
        return {}

    client = TestClient(app)
    assert [client.get("/news").status_code for _ in range(3)] == [200, 200, 429]
