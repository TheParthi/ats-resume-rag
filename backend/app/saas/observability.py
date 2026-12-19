"""
Operational visibility without personal data:

- Every request gets a request id (X-Request-ID response header; a safe incoming one is kept, so a proxy or
  the browser can correlate). The id is attached to every log line written while handling the request.
- Structured JSON log lines (`landed` logger) for server errors, unhandled exceptions, payment and provider
  failures. Only whitelisted fields are written: never request bodies, resume text, job descriptions, emails,
  tokens, cookies, keys or query strings.
- An in-memory ring of the most recent server errors for /admin (since the last restart), plus daily counts
  in the metrics table (survive restarts).
- Readiness checks for /health/ready and /admin/ops.
- An optional hook for an external error tracker: `error_hooks` receives the same sanitised dict. Nothing is
  registered by default; no data leaves the server unless the owner wires one up.
"""
from __future__ import annotations

import collections
import contextvars
import json
import logging
import re
import shutil
import threading
import time
import uuid

log = logging.getLogger("landed")
REQUEST_ID: contextvars.ContextVar[str] = contextvars.ContextVar("request_id", default="-")
_RID_RE = re.compile(r"^[A-Za-z0-9._-]{8,64}$")
_lock = threading.Lock()
_recent: collections.deque = collections.deque(maxlen=200)
error_hooks: list = []          # callables(dict) -> None; e.g. a Sentry/other client the owner opts into

# Fields allowed in structured log lines. Anything else is dropped.
_FIELDS = {"rid", "method", "route", "status", "ms", "error", "group", "provider", "kind", "payment", "event",
           "feature", "detail_code", "user", "count", "check"}


class _RidFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.rid = REQUEST_ID.get()
        return True


class _AccessFilter(logging.Filter):
    """uvicorn's access log line without query strings (sign-in codes, states) or ids in the path (an
    optimisation job id is enough to read its result). Phase 3 security review F6."""

    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        if isinstance(args, tuple) and len(args) >= 3 and isinstance(args[2], str):
            path = args[2].split("?", 1)[0]
            record.args = (args[0], args[1], route_of(path), *args[3:])
        record.rid = REQUEST_ID.get()
        return True


def setup() -> None:
    """Idempotent. Gives the `landed` logger a JSON-per-line handler and request ids on uvicorn's error log."""
    if getattr(log, "_landed_ready", False):
        return
    h = logging.StreamHandler()
    h.setFormatter(logging.Formatter("%(message)s"))
    log.addHandler(h)
    log.setLevel(logging.INFO)
    log.propagate = False
    for name in ("uvicorn.error", "landed"):
        logging.getLogger(name).addFilter(_RidFilter())
    logging.getLogger("uvicorn.access").addFilter(_AccessFilter())
    log._landed_ready = True  # type: ignore[attr-defined]


def request_id(incoming: str | None) -> str:
    return incoming if incoming and _RID_RE.match(incoming) else uuid.uuid4().hex[:16]


_ID_SEG = re.compile(r"/(?:[0-9a-fA-F-]{12,}|[A-Za-z0-9_-]{20,}|\d+)(?=/|$)")


def route_of(path: str) -> str:
    """The path with ids replaced, so error lists group by endpoint and carry no identifiers."""
    return _ID_SEG.sub("/:id", path)[:120]


def event(name: str, level: int = logging.INFO, **fields) -> None:
    line = {"ts": round(time.time(), 3), "event": name, "rid": REQUEST_ID.get()}
    line.update({k: v for k, v in fields.items() if k in _FIELDS and isinstance(v, (str, int, float, bool, type(None)))})
    log.log(level, json.dumps(line, separators=(",", ":")))


def server_error(method: str, path: str, status: int, error: str | None, ms: float) -> None:
    """A 5xx or an unhandled exception. `error` is an exception TYPE name, never its message."""
    from . import metrics
    rec = {"at": time.time(), "rid": REQUEST_ID.get(), "method": method, "route": route_of(path), "status": status,
           "error": error, "ms": round(ms)}
    with _lock:
        _recent.append(rec)
    metrics.incr("server_error", f"{rec['route']}:{error or status}")
    event("server_error", logging.ERROR, method=method, route=rec["route"], status=status, error=error, ms=rec["ms"])
    for hook in list(error_hooks):
        try:
            hook(dict(rec))
        except Exception:  # noqa: BLE001 - a broken tracker must never break the site
            pass


def recent_errors(limit: int = 50) -> list[dict]:
    with _lock:
        items = list(_recent)[-limit:]
    return [{**r, "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(r["at"]))} for r in reversed(items)]


def classify_ai_error(message: str) -> str:
    """Coarse failure kind from an LLMError message (which never contains the key)."""
    m = message.lower()
    code = re.search(r"api error (\d{3})", m)
    if code:
        c = int(code.group(1))
        return ("rate_limited" if c == 429 else "auth" if c in (401, 403) else "model_missing" if c == 404
                else "server" if c >= 500 else "bad_request")
    if "could not be reached" in m or "timeout" in m:
        return "unreachable"
    if "no answer" in m or "empty response" in m or "not valid" in m:
        return "bad_response"
    if "switched off" in m:
        return "disabled"
    if "no " in m and "key" in m:
        return "no_key"
    return "other"


def readiness() -> tuple[bool, dict]:
    """Checks that must pass before the app should receive traffic. Names and booleans only."""
    from . import db, metrics, settings
    checks: dict[str, dict] = {}
    try:
        c = db.conn()
        c.execute("SELECT 1").fetchone()
        version = c.execute("PRAGMA user_version").fetchone()[0]
        checks["database"] = {"ok": True}
        checks["schema"] = {"ok": version == len(db.MIGRATIONS), "version": version, "expected": len(db.MIGRATIONS)}
        checks["journal"] = {"ok": c.execute("PRAGMA journal_mode").fetchone()[0] == "wal"}
    except Exception as exc:  # noqa: BLE001
        checks["database"] = {"ok": False, "error": type(exc).__name__}
    try:
        settings.get("features")
        checks["settings"] = {"ok": True}
    except Exception as exc:  # noqa: BLE001
        checks["settings"] = {"ok": False, "error": type(exc).__name__}
    try:
        p = db.path()
        free = shutil.disk_usage(p.rsplit("/", 1)[0] if "/" in p else ".").free if p != ":memory:" else None
        checks["disk"] = {"ok": free is None or free > 200 * 1024 * 1024,
                          "free_mb": round(free / 1048576) if free is not None else None}
    except Exception as exc:  # noqa: BLE001
        checks["disk"] = {"ok": False, "error": type(exc).__name__}
    t = metrics._thread
    checks["background"] = {"ok": t is None or t.is_alive()}   # None = not started (tests, CLI)
    return all(v.get("ok") for v in checks.values()), checks


def dependencies() -> dict:
    """Which outside services are configured (booleans only, owner-only view)."""
    import os
    from . import billing, google
    from .. import llm
    return {"google_sign_in": google.configured(), "razorpay": billing.configured(),
            "razorpay_mode": ("test" if os.environ.get("RAZORPAY_KEY_ID", "").startswith("rzp_test_")
                              else "live" if os.environ.get("RAZORPAY_KEY_ID", "").startswith("rzp_live_") else None),
            "groq": llm._configured("groq"), "gemini": llm._configured("gemini"),
            "app_secret_from_env": bool(os.environ.get("APP_SECRET", "").strip())}
