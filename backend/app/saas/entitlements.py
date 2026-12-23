"""
Who may use which feature, how many times, and the usage ledger that enforces it.

Entitlement rules (these are what the admin panel's settings mean):

1. Who is counted
   - Signed in: by account. The ledger keys on a hash of the Google identity, so deleting the account and
     signing in again does NOT give a fresh free allowance.
   - Not signed in ("guest"): by a hash of the IP address. Weaker (shared IPs, VPNs), so guest allowances
     default to small numbers and the paid/expensive features need sign-in.
2. Which allowance applies, per feature
   - An active paid plan that lists the feature -> the plan's allowance, counted only against that
     subscription ("sub:<id>"); a new subscription starts at zero.
   - Otherwise a signed-in account uses the Free allowance ("free"); a guest uses the Guest allowance.
3. Reset periods (all UTC): day = midnight; week = Monday midnight; month = the 1st; lifetime = never;
   custom N days = every N days counted from the day the account was created (or the plan started);
   term = the length of the paid plan.
4. Owner changes apply to the next request:
   - Raising a limit gives the extra uses at once; lowering it below what was already used blocks further use
     until the next reset (nothing already used is taken back).
   - Changing the reset period re-counts the uses inside the new period's window.
   - Switching a feature off blocks it for everyone at once, paid plans included.
   - Changing a plan's price only affects new purchases; changing its allowances affects current
     subscribers at once.
5. What counts as one use: one successful request (HTTP status below 400). Failed requests (AI down,
   invalid input, server error) are released and not charged.
6. Double-charge protection: the request is reserved inside a write-locked transaction before it runs,
   so parallel requests cannot all slip under the limit. A retry carrying the same Idempotency-Key is never
   charged twice and never runs the work again: once the first copy succeeded, a repeat gets 409
   "already_processed" (re-running it would hand out free AI work: found in the Phase 3 security review).
   The same key with a different body is refused (422); a copy that arrives while the first is still
   running is refused with 409 "in_progress". A key whose first attempt failed can be retried normally.
"""
from __future__ import annotations

import calendar
import contextvars
import json
import time
from dataclasses import dataclass

from . import db, events, keys, settings

STALE = 600            # a reservation older than this (crashed request) no longer counts


@dataclass
class Identity:
    subject: str
    user_id: int | None = None
    created_at: float = 0.0
    ip_hash: str | None = None      # guests only: the network the request came from

    @property
    def guest(self) -> bool:
        return self.user_id is None


def guest(ip: str, browser_id: str | None = None) -> Identity:
    """A guest is counted by their browser's signed guest cookie when they have one (so people sharing a
    network don't share one allowance), otherwise by IP. Either way the whole network also has a ceiling
    (guest limit x "per_network_multiplier"), so clearing cookies can't reset the allowance for free."""
    from ..limits import network_of
    ip_hash = keys.keyed("ip", network_of(ip or "unknown"))      # IPv6 counted per /64 (security review F4)
    if browser_id and settings.get("guests")["cookie_identity"]:
        return Identity(subject="gc:" + keys.keyed("guest", browser_id), ip_hash=ip_hash)
    return Identity(subject="g:" + ip_hash, ip_hash=ip_hash)


def for_user(user: dict) -> Identity:
    return Identity(subject=user["subject"], user_id=user["id"], created_at=user["created_at"])


class Denied(Exception):
    def __init__(self, status: int, code: str, message: str, **extra):
        super().__init__(message)
        self.status, self.code, self.message, self.extra = status, code, message, extra

    def body(self) -> dict:
        return {"detail": self.message, "code": self.code, **self.extra}


@dataclass
class Reservation:
    id: int | None
    replay: bool = False


# The reservation of the request being handled (set by the gate), for work that finishes later.
CURRENT: contextvars.ContextVar[Reservation | None] = contextvars.ContextVar("landed_reservation", default=None)


def job_hooks():
    """(on_success, on_failure) for background work started by this request (the optimisation). On failure the
    use is given back; both record the analytics event. (None, None) when nothing was reserved."""
    res = CURRENT.get()
    if res is None or res.id is None or res.replay:
        return None, None
    row = db.one("SELECT subject, user_id, feature FROM usage_events WHERE id = ?", (res.id,))
    prefix = events.TRACKED.get(row["feature"]) if row else None

    def done() -> None:
        if prefix:
            events.record(f"{prefix}_completed", user_id=row["user_id"], subject=row["subject"], feature=row["feature"],
                          ref=f"use:{res.id}", dedupe=f"{prefix}_done:{res.id}")

    def failed() -> None:
        with db.tx() as c:
            c.execute("UPDATE usage_events SET status = 'released', updated_at = ? WHERE id = ? "
                      "AND status IN ('reserved','committed')", (time.time(), res.id))
        if prefix:
            events.record(f"{prefix}_failed", user_id=row["user_id"], subject=row["subject"], feature=row["feature"],
                          ref=f"use:{res.id}", dedupe=f"{prefix}_done:{res.id}")
    return done, failed


# --------------------------------------------------------------------------- #
# Windows
# --------------------------------------------------------------------------- #
def window(period: str, custom_days: int | None, now: float, anchor: float,
           term: tuple[float, float] | None = None) -> tuple[float, float | None]:
    """(start of the current period, when it resets or None)."""
    t = time.gmtime(now)
    if period == "day":
        start = calendar.timegm((t.tm_year, t.tm_mon, t.tm_mday, 0, 0, 0))
        return start, start + 86400
    if period == "week":
        start = calendar.timegm((t.tm_year, t.tm_mon, t.tm_mday, 0, 0, 0)) - t.tm_wday * 86400
        return start, start + 7 * 86400
    if period == "month":
        start = calendar.timegm((t.tm_year, t.tm_mon, 1, 0, 0, 0))
        y, m = (t.tm_year + 1, 1) if t.tm_mon == 12 else (t.tm_year, t.tm_mon + 1)
        return start, calendar.timegm((y, m, 1, 0, 0, 0))
    if period == "custom":
        n = int(custom_days or 1) * 86400
        k = int(max(0.0, now - anchor) // n)
        start = anchor + k * n
        return start, start + n
    if period == "term" and term:
        return term
    return 0.0, None   # lifetime


def active_subscription(user_id: int, now: float | None = None, c=None) -> dict | None:
    now = time.time() if now is None else now
    q = ("SELECT s.*, p.code AS plan_code, p.name AS plan_name, p.entitlements AS plan_entitlements "
         "FROM subscriptions s JOIN plans p ON p.id = s.plan_id "
         "WHERE s.user_id = ? AND s.status = 'active' AND s.starts_at <= ? AND s.ends_at > ? "
         "ORDER BY s.starts_at DESC, s.id DESC LIMIT 1")
    row = (c or db.conn()).execute(q, (user_id, now, now)).fetchone()
    return dict(row) if row else None


def allowance(ident: Identity, feature: str, now: float, sub: dict | None) -> dict:
    """The allowance that applies to this identity and feature, with its ledger bucket and window."""
    if ident.guest:
        a, bucket, source, anchor, term = settings.get("tiers")["guest"][feature], "guest", "Guest", 0.0, None
    else:
        plan = json.loads(sub["plan_entitlements"]) if sub else {}
        if sub and feature in plan:
            a, bucket, source = plan[feature], f"sub:{sub['id']}", sub["plan_name"]
            anchor, term = sub["starts_at"], (sub["starts_at"], sub["ends_at"])
        else:
            a, bucket, source, anchor, term = settings.get("tiers")["free"][feature], "free", "Free", ident.created_at, None
    if not ident.guest:
        o = _override(ident.user_id, feature, now)
        if o:                     # the owner's per-person setting wins over the plan / free tier (same usage bucket)
            a = {**a, "enabled": not o["disabled"], "limit": o["limit_value"], "period": o["period"] or a["period"]}
            source = "Personal allowance"
    start, resets = window(a["period"], a.get("custom_days"), now, anchor, term)
    return {**a, "bucket": bucket, "source": source, "start": start, "resets_at": resets}


def _is_owner(user_id: int) -> bool:
    from . import sessions
    u = db.one("SELECT * FROM users WHERE id = ?", (user_id,))
    return bool(u and sessions.is_owner(dict(u)))


def _override(user_id: int, feature: str, now: float) -> dict | None:
    row = db.one("SELECT * FROM user_quota_overrides WHERE user_id = ? AND feature = ? AND "
                 "(expires_at IS NULL OR expires_at > ?)", (user_id, feature, now))
    return dict(row) if row else None


def set_override(user_id: int, feature: str, *, limit: int | None, disabled: bool, period: str | None,
                 note: str | None, expires_at: float | None, actor: int | None) -> None:
    if feature not in settings.FEATURES:
        raise ValueError("Unknown feature.")
    if period not in (None, "day", "week", "month", "lifetime"):
        raise ValueError("Unknown period.")
    now = time.time()
    with db.tx() as c:
        c.execute("INSERT INTO user_quota_overrides (user_id, feature, limit_value, period, disabled, note, expires_at, "
                  "created_by, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?) ON CONFLICT(user_id, feature) DO UPDATE "
                  "SET limit_value = excluded.limit_value, period = excluded.period, disabled = excluded.disabled, "
                  "note = excluded.note, expires_at = excluded.expires_at, created_by = excluded.created_by, "
                  "updated_at = excluded.updated_at",
                  (user_id, feature, limit, period, int(disabled), (note or "")[:200] or None, expires_at, actor, now, now))


def clear_override(user_id: int, feature: str) -> bool:
    with db.tx() as c:
        return bool(c.execute("DELETE FROM user_quota_overrides WHERE user_id = ? AND feature = ?",
                              (user_id, feature)).rowcount)


def overrides(user_id: int) -> list[dict]:
    return db.all_("SELECT feature, limit_value, period, disabled, note, expires_at, updated_at FROM user_quota_overrides "
                   "WHERE user_id = ? ORDER BY feature", (user_id,))


def _used(c, subject: str, feature: str, bucket: str, start: float, now: float) -> int:
    return c.execute(
        "SELECT COUNT(*) FROM usage_events WHERE subject = ? AND feature = ? AND bucket = ? AND created_at >= ? "
        "AND (status = 'committed' OR (status = 'reserved' AND updated_at > ?))",
        (subject, feature, bucket, start, now - STALE)).fetchone()[0]


def _used_network(c, ip_hash: str, feature: str, start: float, now: float) -> int:
    return c.execute(
        "SELECT COUNT(*) FROM usage_events WHERE ip_hash = ? AND feature = ? AND bucket = 'guest' AND created_at >= ? "
        "AND (status = 'committed' OR (status = 'reserved' AND updated_at > ?))",
        (ip_hash, feature, start, now - STALE)).fetchone()[0]


def _iso(ts: float | None) -> str | None:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ts)) if ts else None


def _in_sentence(label: str) -> str:
    """A feature label inside a sentence: "Resume optimisation" -> "resume optimisation", but acronyms stay
    ("ATS analysis", "PDF export", "AI job insights")."""
    return label if label[:2].isupper() else label[:1].lower() + label[1:]


def records(feature: str, a: dict) -> bool:
    """Metered features always go in the ledger; others only when the owner gave them a limit."""
    return settings.FEATURES[feature]["metered"] or a["limit"] is not None


# --------------------------------------------------------------------------- #
# Reserve -> run the request -> commit (success) or release (failure)
# --------------------------------------------------------------------------- #
def reserve(ident: Identity, feature: str, idem_key: str, request_hash: str, now: float | None = None) -> Reservation:
    now = time.time() if now is None else now
    try:
        return _reserve(ident, feature, idem_key, request_hash, now)
    except Denied as d:
        if d.extra.get("limit") is not None:    # an allowance ran out (not "switched off"): one event per day
            events.record("limit_reached", user_id=ident.user_id, subject=ident.subject, feature=feature,
                          props={"limit": d.extra["limit"], "period": d.extra.get("period"), "source": d.extra.get("plan")},
                          dedupe=f"limit:{ident.subject}:{feature}:{time.strftime('%Y-%m-%d', time.gmtime(now))}")
        raise


def _reserve(ident: Identity, feature: str, idem_key: str, request_hash: str, now: float) -> Reservation:
    label = settings.FEATURES[feature]["label"]
    switch = settings.get("features")[feature]
    if not switch["enabled"]:
        raise Denied(403, "feature_disabled", switch["message"] or f"{label} is turned off right now.", feature=feature)

    with db.tx() as c:
        sub = None if ident.guest else active_subscription(ident.user_id, now, c)
        a = allowance(ident, feature, now, sub)
        free = settings.get("tiers")["free"][feature]
        if not a["enabled"] or a["limit"] == 0:
            if ident.guest and free["enabled"] and free["limit"] != 0:
                raise Denied(401, "sign_in_required", f"Please sign in with Google to use {label}.", feature=feature)
            raise Denied(403, "feature_not_in_plan", f"{label} isn't included in your plan.", feature=feature,
                         plan=a["source"])
        if not records(feature, a):
            return Reservation(None)

        row = c.execute("SELECT * FROM usage_events WHERE subject = ? AND feature = ? AND idem_key = ?",
                        (ident.subject, feature, idem_key)).fetchone()
        if row:
            if not keys.same(row["request_hash"], request_hash):
                raise Denied(422, "idempotency_conflict",
                             "This request ID was already used for a different request.", feature=feature)
            if row["status"] == "committed":
                c.execute("UPDATE usage_events SET replays = replays + 1, updated_at = ? WHERE id = ?", (now, row["id"]))
                raise Denied(409, "already_processed", "This request was already completed.", feature=feature)
            if row["status"] == "reserved" and now - row["updated_at"] < STALE:
                raise Denied(409, "in_progress", "This request is already being processed.", feature=feature)

        if a["limit"] is not None:
            used = _used(c, ident.subject, feature, a["bucket"], a["start"], now)
            if ident.guest and ident.ip_hash and used < a["limit"]:
                ceiling = a["limit"] * settings.get("guests")["per_network_multiplier"]
                if _used_network(c, ident.ip_hash, feature, a["start"], now) >= ceiling:
                    used = a["limit"]       # this network has used its share: treat as used up
            if used >= a["limit"]:
                extra = {"feature": feature, "limit": a["limit"], "used": used, "period": a["period"],
                         "resets_at": _iso(a["resets_at"]), "plan": a["source"]}
                if ident.guest and free["enabled"] and free["limit"] != 0:
                    raise Denied(401, "sign_in_required",
                                 f"You've used the {_in_sentence(label)} available without an account. "
                                 "Sign in with Google to keep going.", **extra)
                when = f" It resets on {time.strftime('%d %b %Y', time.gmtime(a['resets_at']))} (UTC)." if a["resets_at"] else ""
                raise Denied(402, "quota_exceeded",
                             f"You've used all {a['limit']} of your {_in_sentence(label)} for this period.{when}", **extra)

        ip_hash = ident.ip_hash if ident.guest else None
        if row:
            c.execute("UPDATE usage_events SET status = 'reserved', bucket = ?, user_id = ?, ip_hash = ?, created_at = ?, "
                      "updated_at = ?, replays = 0 WHERE id = ?", (a["bucket"], ident.user_id, ip_hash, now, now, row["id"]))
            rid = row["id"]
        else:
            rid = c.execute(
                "INSERT INTO usage_events (subject, user_id, feature, bucket, idem_key, request_hash, status, created_at, "
                "updated_at, ip_hash) VALUES (?,?,?,?,?,?,'reserved',?,?,?)",
                (ident.subject, ident.user_id, feature, a["bucket"], idem_key, request_hash, now, now, ip_hash)).lastrowid
        prefix = events.TRACKED.get(feature)
        if prefix:
            events.record(f"{prefix}_started", user_id=ident.user_id, subject=ident.subject, feature=feature,
                          ref=f"use:{rid}", dedupe=f"{prefix}_started:{rid}:{now}", c=c)
        return Reservation(rid)


def finish(res: Reservation, ok: bool) -> None:
    if res.id is None or res.replay:
        return
    with db.tx() as c:
        changed = c.execute("UPDATE usage_events SET status = ?, updated_at = ? WHERE id = ? AND status = 'reserved'",
                            ("committed" if ok else "released", time.time(), res.id)).rowcount
        row = c.execute("SELECT subject, user_id, feature FROM usage_events WHERE id = ?", (res.id,)).fetchone()
        prefix = events.TRACKED.get(row["feature"]) if row else None
        # ATS / JD finish with the request; an optimisation only *starts* here (its job reports completion)
        if changed and prefix and (prefix != "optimization" or not ok):
            events.record(f"{prefix}_{'completed' if ok else 'failed'}", user_id=row["user_id"], subject=row["subject"],
                          feature=row["feature"], ref=f"use:{res.id}", dedupe=f"{prefix}_done:{res.id}", c=c)


# --------------------------------------------------------------------------- #
# What the visitor (and the owner) sees
# --------------------------------------------------------------------------- #
def summary(ident: Identity, now: float | None = None) -> dict:
    now = time.time() if now is None else now
    c = db.conn()
    sub = None if ident.guest else active_subscription(ident.user_id, now)
    switches = settings.get("features")
    out = []
    ci = settings.get("contact_intel")
    hide = set()
    if not ci["enabled"] or (ci["owner_only"] and not (ident.user_id and _is_owner(ident.user_id))):
        hide.add("contact_search")              # people who can't use contact search aren't shown its allowance
    for feature, meta in settings.FEATURES.items():
        if feature in hide:
            continue
        a = allowance(ident, feature, now, sub)
        enabled = switches[feature]["enabled"] and a["enabled"]
        used = _used(c, ident.subject, feature, a["bucket"], a["start"], now) if records(feature, a) else None
        out.append({"feature": feature, "label": meta["label"], "metered": meta["metered"], "enabled": enabled,
                    "limit": a["limit"], "used": used,
                    "remaining": None if a["limit"] is None else max(0, a["limit"] - (used or 0)),
                    "period": a["period"], "custom_days": a.get("custom_days"),
                    "resets_at": _iso(a["resets_at"]), "source": a["source"]})
    plan = None
    if sub:
        plan = {"code": sub["plan_code"], "name": sub["plan_name"], "subscription_id": sub["id"],
                "starts_at": _iso(sub["starts_at"]), "ends_at": _iso(sub["ends_at"])}
    return {"signed_in": not ident.guest, "plan": plan, "features": out}


def waive(ident: Identity, feature: str | None, now: float | None = None) -> int:
    """Owner action: give back the uses counted in the current period (they stay in history as 'waived')."""
    now = time.time() if now is None else now
    sub = active_subscription(ident.user_id, now) if ident.user_id else None
    n = 0
    with db.tx() as c:
        for f in ([feature] if feature else list(settings.FEATURES)):
            a = allowance(ident, f, now, sub)
            n += c.execute("UPDATE usage_events SET status = 'waived', updated_at = ? WHERE subject = ? AND feature = ? "
                           "AND bucket = ? AND created_at >= ? AND status = 'committed'",
                           (now, ident.subject, f, a["bucket"], a["start"])).rowcount
    return n


def prune(now: float | None = None) -> None:
    """Housekeeping: forget request fingerprints after a day; drop old failed rows."""
    now = time.time() if now is None else now
    with db.tx() as c:
        c.execute("UPDATE usage_events SET request_hash = NULL WHERE request_hash IS NOT NULL AND created_at < ?", (now - 86400,))
        c.execute("DELETE FROM usage_events WHERE status = 'released' AND created_at < ?", (now - 30 * 86400,))
        c.execute("DELETE FROM oauth_states WHERE created_at < ?", (now - 3600,))
        c.execute("DELETE FROM sessions WHERE (expires_at < ? OR revoked_at IS NOT NULL) AND last_seen_at < ?",
                  (now, now - 30 * 86400))
