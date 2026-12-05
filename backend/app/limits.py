"""
Usage limits for the PUBLIC site, so strangers can't use up the free AI / job-search
allowances. Off on your own computer; the server turns it on with RATE_LIMITS=1.

Two limits per group of endpoints:
- per visitor: at most N requests in 10 minutes (by IP address)
- whole site:  at most N requests per UTC day
Counters live in memory, so a restart resets them.
"""
import json
import os
import threading
import time
from collections import deque

WINDOW = 600  # seconds (10 minutes)
# group -> (per visitor per 10 min, whole site per day or None)
LIMITS = {"ai": (20, 600), "search": (60, 2000), "other": (90, None)}
AI_PATHS = {"/jobs/summarize", "/jobs/recommend", "/match", "/score", "/keywords",
            "/cover-letter", "/interview", "/llm/ping", "/v2/scores", "/v2/matches",
            "/v2/keywords", "/v2/cover-letters", "/v2/interviews", "/v2/optimizations"}
SEARCH_PATHS = {"/jobs/search", "/news"}
FREE_PATHS = {"/", "/health"}


def group_for(path: str) -> str | None:
    path = path.rstrip("/") or "/"
    if path in FREE_PATHS or path.startswith("/v2/optimizations/"):   # progress polling of a job already counted
        return None
    if path in AI_PATHS:
        return "ai"
    return "search" if path in SEARCH_PATHS else "other"


class UsageLimiter:
    def __init__(self, limits: dict | None = None):
        self.limits = limits or LIMITS
        self._lock = threading.Lock()
        self._hits: dict[tuple[str, str], deque] = {}
        self._day, self._daily = "", {}

    def check(self, group: str, ip: str, now: float | None = None) -> tuple[str, int] | None:
        """None = allowed (and counted); otherwise (message, seconds to wait)."""
        now = time.time() if now is None else now
        per_ip, per_day = self.limits[group]
        with self._lock:
            day = time.strftime("%Y-%m-%d", time.gmtime(now))
            if day != self._day:
                self._day, self._daily = day, {}
            if len(self._hits) > 5000:  # forget visitors who have gone quiet
                self._hits = {k: q for k, q in self._hits.items() if q and now - q[-1] < WINDOW}
            q = self._hits.setdefault((group, ip), deque())
            while q and now - q[0] >= WINDOW:
                q.popleft()
            if len(q) >= per_ip:
                wait = int(WINDOW - (now - q[0])) + 1
                return f"Too many requests. Please try again in {wait // 60 + 1} minutes.", wait
            if per_day is not None and self._daily.get(group, 0) >= per_day:
                return ("The site has reached today's free limit. Please try again tomorrow.",
                        86400 - int(now % 86400))
            q.append(now)
            self._daily[group] = self._daily.get(group, 0) + 1
        return None


class UsageLimitMiddleware:
    def __init__(self, app, limiter: UsageLimiter | None = None):
        self.app, self.limiter = app, limiter or UsageLimiter()

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope["method"] != "OPTIONS":
            group = group_for(scope["path"])
            ip = (scope.get("client") or ("unknown",))[0]
            blocked = self.limiter.check(group, ip) if group else None
            if blocked:
                body = json.dumps({"detail": blocked[0]}).encode()
                await send({"type": "http.response.start", "status": 429, "headers": [
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(body)).encode()),
                    (b"retry-after", str(blocked[1]).encode())]})
                await send({"type": "http.response.body", "body": body})
                return
        await self.app(scope, receive, send)


def enabled() -> bool:
    return os.environ.get("RATE_LIMITS", "") == "1"
