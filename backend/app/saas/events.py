"""
Product analytics events, written to the database at the moment they happen.

Privacy: an event holds its name, time, the account id (or the hashed guest/account subject), a feature
name, a reference id (usage row, payment, subscription) and a few numbers. Never resume text, file names,
job descriptions, emails or names.

Deduplication: every event that could be written twice (retries, webhook + browser confirmation, sweeps)
carries a dedupe_key; the database keeps only the first.
"""
from __future__ import annotations

import json
import logging
import time

from . import db

log = logging.getLogger("uvicorn.error")

NAMES = {
    "signed_up", "limit_reached",
    "ats_started", "ats_completed", "ats_failed",
    "jd_started", "jd_completed", "jd_failed",
    "optimization_started", "optimization_completed", "optimization_failed",
    "checkout_started", "payment_succeeded", "payment_failed",
    "subscription_activated", "subscription_expired",
    "refund_requested", "refund_completed", "refund_failed",
}
# metered feature -> event prefix (only these have started/completed events)
TRACKED = {"ats_analysis": "ats", "jd_analysis": "jd", "optimization": "optimization"}
_ALLOWED_PROPS = {"amount_minor", "currency", "plan", "code", "status", "period", "limit", "source", "days", "ms"}


def record(name: str, *, user_id: int | None = None, subject: str | None = None, feature: str | None = None,
           ref: str | None = None, props: dict | None = None, dedupe: str | None = None, c=None,
           at: float | None = None) -> None:
    if name not in NAMES:
        raise ValueError(f"unknown event {name}")
    clean = {k: v for k, v in (props or {}).items() if k in _ALLOWED_PROPS and isinstance(v, (int, float, str, bool, type(None)))}
    at = time.time() if at is None else at
    row = (name, at, time.strftime("%Y-%m-%d", time.gmtime(at)), user_id, subject, feature, ref,
           json.dumps(clean) if clean else None, dedupe)
    sql = ("INSERT OR IGNORE INTO analytics_events (name, at, day, user_id, subject, feature, ref, props, dedupe_key) "
           "VALUES (?,?,?,?,?,?,?,?,?)")
    try:
        if c is not None:
            c.execute(sql, row)
        else:
            with db.tx() as cx:
                cx.execute(sql, row)
    except Exception as exc:  # noqa: BLE001 - analytics must never break a request
        if c is not None:
            raise
        log.warning("analytics event %s not saved: %s", name, type(exc).__name__)


def sweep_expired(now: float | None = None) -> int:
    """Record subscription_expired once for every plan whose time ran out."""
    now = time.time() if now is None else now
    n = 0
    with db.tx() as c:
        rows = c.execute("SELECT id, user_id, ends_at FROM subscriptions WHERE status = 'active' AND ends_at <= ? "
                         "AND expiry_recorded = 0 LIMIT 500", (now,)).fetchall()
        for r in rows:
            record("subscription_expired", user_id=r["user_id"], ref=f"sub:{r['id']}", dedupe=f"sub_expired:{r['id']}",
                   c=c, at=r["ends_at"])
            c.execute("UPDATE subscriptions SET expiry_recorded = 1 WHERE id = ?", (r["id"],))
            n += 1
    return n
