"""
Usage limits for the PUBLIC site, so strangers can't use up the free AI / job-search
allowances. Off on your own computer; the server turns it on with RATE_LIMITS=1.

Two limits per group of endpoints:
- per visitor: at most N requests in 10 minutes (by IP address)
- whole site:  at most N requests per UTC day
Counters live in memory, so a restart resets them.
"""
import ipaddress
import json
import os
import threading
import time
from collections import deque


def network_of(ip: str) -> str:
    """The unit a visitor is counted by: the IPv4 address, or the IPv6 /64 (one home or phone usually
    gets a whole /64, so counting single IPv6 addresses would let one person rotate through millions)."""
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return ip
    if a.version == 4:
        return str(a)
    if a.ipv4_mapped is not None:
        return str(a.ipv4_mapped)
    return str(ipaddress.ip_network(f"{a}/64", strict=False))

WINDOW = 600  # seconds (10 minutes)
# group -> (per visitor per 10 min, whole site per day or None)
LIMITS = {"ai": (20, 600), "search": (60, 2000), "other": (90, None)}
AI_PATHS = {"/jobs/summarize", "/jobs/recommend", "/match", "/score", "/keywords",
            "/cover-letter", "/interview", "/llm/ping", "/v2/scores", "/v2/matches",
            "/v2/keywords", "/v2/cover-letters", "/v2/interviews", "/v2/optimizations", "/v2/referrals"}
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
        self.limits = limits or dict(LIMITS)
        self._lock = threading.Lock()
        self._hits: dict[tuple[str, str], deque] = {}
        self._day, self._daily = "", {}

    def set_limits(self, rate_limits: dict) -> None:
        """From the admin panel: {"ai": {"per_visitor_10min": 20, "site_per_day": 600}, ...}. Applies at once."""
        with self._lock:
            self.limits = {g: (v["per_visitor_10min"], v["site_per_day"]) for g, v in rate_limits.items()}

    def check(self, group: str, ip: str, now: float | None = None, count_daily: bool = True) -> tuple[str, int] | None:
        """None = allowed (and counted per visitor); otherwise (message, seconds to wait).
        count_daily=False: only CHECK the whole-site daily cap here; the caller adds to it with count() once
        the request has succeeded, so refused or invalid requests can't use up the site's day (Phase 3
        security review F3)."""
        now = time.time() if now is None else now
        with self._lock:
            per_ip, per_day = self.limits[group]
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
            if count_daily:
                self._daily[group] = self._daily.get(group, 0) + 1
        return None

    def count(self, group: str, now: float | None = None) -> None:
        """Add one successful request to the whole-site daily total."""
        now = time.time() if now is None else now
        with self._lock:
            day = time.strftime("%Y-%m-%d", time.gmtime(now))
            if day != self._day:
                self._day, self._daily = day, {}
            self._daily[group] = self._daily.get(group, 0) + 1


shared = UsageLimiter()     # the site's limiter; the admin panel changes its numbers


class UsageLimitMiddleware:
    def __init__(self, app, limiter: UsageLimiter | None = None):
        self.app, self.limiter = app, limiter or shared

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope["method"] != "OPTIONS":
            group = group_for(scope["path"])
            ip = network_of((scope.get("client") or ("unknown",))[0])
            blocked = self.limiter.check(group, ip, count_daily=False) if group else None
            if blocked:
                body = json.dumps({"detail": blocked[0]}).encode()
                await send({"type": "http.response.start", "status": 429, "headers": [
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(body)).encode()),
                    (b"retry-after", str(blocked[1]).encode())]})
                await send({"type": "http.response.body", "body": body})
                return
            if group:
                status = 500

                async def watch(msg):
                    nonlocal status
                    if msg["type"] == "http.response.start":
                        status = msg["status"]
                    await send(msg)
                try:
                    await self.app(scope, receive, watch)
                finally:
                    if status < 400:
                        self.limiter.count(group)
                return
        await self.app(scope, receive, send)


def enabled() -> bool:
    return os.environ.get("RATE_LIMITS", "") == "1"
