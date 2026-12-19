"""
/admin: the owner's control panel API. Every endpoint depends on owner() (router-level dependency, so a
new endpoint can't forget it), and the gate middleware has already refused anything without a live
owner admin session. Every change is written to the append-only audit log.

Privacy: the server never stores resume text. The panel shows account details, usage counts and payments,
never resume content; IP addresses only exist as keyed hashes.
"""
from __future__ import annotations

import json
import os
import re
import time

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from . import audit, billing, db, entitlements, events, google, integrations, invoices, metrics, observability, sessions, settings

UTC_DAY = 86400


def owner(request: Request) -> dict:
    admin = getattr(request.state, "admin", None)
    if not admin or not sessions.is_owner(admin):
        raise HTTPException(status_code=403, detail="Owner sign-in required.")
    return admin


router = APIRouter(prefix="/admin", dependencies=[Depends(owner)])


def _iso(ts):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ts)) if ts else None


def _page(page: int, per: int) -> tuple[int, int]:
    per = max(1, min(100, per))
    return per, (max(1, page) - 1) * per


def _days(n: int) -> list[str]:
    now = time.time()
    return [metrics.day(now - i * UTC_DAY) for i in range(n - 1, -1, -1)]


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


# --------------------------------------------------------------------------- #
# Session
# --------------------------------------------------------------------------- #
@router.get("/session")
def session(request: Request):
    return {"owner": sessions.public_user(request.state.admin)}


@router.post("/logout")
def admin_logout(request: Request):
    sessions.revoke(request.state.admin_token)
    audit.record("admin_signout", actor=request.state.admin["id"], ip=request.state.ip)
    r = JSONResponse({"ok": True})
    r.headers.append("set-cookie", sessions.clear(sessions.ADMIN_COOKIE))
    return r


# --------------------------------------------------------------------------- #
# Overview
# --------------------------------------------------------------------------- #
@router.get("/overview")
def overview():
    metrics.flush()
    now = time.time()
    d = lambda n: now - n * UTC_DAY  # noqa: E731
    users = db.one("SELECT COUNT(*) total, SUM(status='active') active, SUM(status='suspended') suspended, "
                   "SUM(status='deleted') deleted, SUM(created_at >= ?) new_1d, SUM(created_at >= ?) new_7d, "
                   "SUM(created_at >= ?) new_30d FROM users", (d(1), d(7), d(30)))
    active = {k: db.scalar("SELECT COUNT(DISTINCT user_id) FROM activity WHERE day >= ?", (metrics.day(d(n - 1)),))
              for k, n in (("dau", 1), ("wau", 7), ("mau", 30))}
    subs = db.scalar("SELECT COUNT(DISTINCT user_id) FROM subscriptions WHERE status='active' AND starts_at <= ? AND ends_at > ?",
                     (now, now))
    revenue = db.all_("SELECT currency, SUM(amount_minor) gross, SUM(refunded_minor) refunded, COUNT(*) n FROM payments "
                      "WHERE status IN ('paid','refunded','partially_refunded') AND paid_at >= ? GROUP BY currency", (d(30),))
    usage = db.all_("SELECT feature, COUNT(*) n FROM usage_events WHERE status='committed' AND created_at >= ? GROUP BY feature",
                    (d(1),))
    ai = db.all_("SELECT dim, SUM(count) n FROM metrics WHERE name='ai_call' AND day >= ? GROUP BY dim", (metrics.day(d(1)),))
    errors = db.scalar("SELECT SUM(count) FROM metrics WHERE name='http' AND dim LIKE '%:5xx' AND day >= ?", (metrics.day(d(1)),))
    return {"users": {k: int(v or 0) for k, v in users.items()}, "active": active, "paying_users": subs,
            "revenue_30d": revenue, "usage_24h": usage,
            "ai_24h": {"calls": sum(r["n"] for r in ai if r["dim"].endswith(":ok")),
                       "failures": sum(r["n"] for r in ai if r["dim"].endswith(":error"))},
            "server_errors_24h": int(errors or 0), "maintenance": settings.get("maintenance")["enabled"],
            "billing": {"configured": billing.configured(), "enabled": settings.get("billing")["enabled"]},
            "google_sign_in": google.configured()}


# --------------------------------------------------------------------------- #
# Users
# --------------------------------------------------------------------------- #
@router.get("/users")
def users(q: str = Query("", max_length=200), status: str = Query("", pattern="^(|active|suspended|deleted)$"),
          page: int = 1, per: int = 25):
    per, off = _page(page, per)
    where, args = ["1=1"], []
    if q.strip():
        if q.strip().isdigit():
            where.append("u.id = ?")
            args.append(int(q.strip()))
        else:
            where.append("(u.email LIKE ? ESCAPE '\\' OR u.name LIKE ? ESCAPE '\\')")
            like = "%" + re.sub(r"([%_\\])", r"\\\1", q.strip()) + "%"
            args += [like, like]
    if status:
        where.append("u.status = ?")
        args.append(status)
    now = time.time()
    sql = (f"SELECT u.id, u.email, u.name, u.status, u.created_at, u.last_seen_at, "
           f"(SELECT p.name FROM subscriptions s JOIN plans p ON p.id = s.plan_id WHERE s.user_id = u.id AND s.status='active' "
           f"AND s.starts_at <= {now} AND s.ends_at > {now} ORDER BY s.starts_at DESC LIMIT 1) AS plan, "
           f"(SELECT COUNT(*) FROM usage_events e WHERE e.user_id = u.id AND e.status='committed' AND e.created_at >= {now - 30 * UTC_DAY}) AS uses_30d "
           f"FROM users u WHERE {' AND '.join(where)} ORDER BY u.created_at DESC LIMIT ? OFFSET ?")
    rows = db.all_(sql, tuple(args) + (per, off))
    total = db.scalar(f"SELECT COUNT(*) FROM users u WHERE {' AND '.join(where)}", tuple(args))
    return {"total": total, "page": page, "per": per,
            "users": [{**r, "created_at": _iso(r["created_at"]), "last_seen_at": _iso(r["last_seen_at"])} for r in rows]}


def _user_or_404(uid: int) -> dict:
    u = db.one("SELECT * FROM users WHERE id = ?", (uid,))
    if not u:
        raise HTTPException(status_code=404, detail="No such user.")
    return u


@router.get("/users/{uid}")
def user_detail(uid: int):
    u = _user_or_404(uid)
    now = time.time()
    sess = db.all_("SELECT kind, created_at, last_seen_at, expires_at, user_agent FROM sessions WHERE user_id = ? "
                   "AND revoked_at IS NULL AND expires_at > ? ORDER BY last_seen_at DESC LIMIT 20", (uid, now))
    subs = db.all_("SELECT s.*, p.name AS plan_name FROM subscriptions s JOIN plans p ON p.id = s.plan_id WHERE s.user_id = ? "
                   "ORDER BY s.created_at DESC", (uid,))
    pays = db.all_("SELECT id, order_id, payment_id, amount_minor, currency, status, refunded_minor, created_at, paid_at, plan_snapshot "
                   "FROM payments WHERE user_id = ? ORDER BY created_at DESC", (uid,))
    days = db.all_("SELECT day FROM activity WHERE user_id = ? AND day >= ? ORDER BY day", (uid, metrics.day(now - 29 * UTC_DAY)))
    by_feature = db.all_("SELECT feature, COUNT(*) n, MAX(created_at) last FROM usage_events WHERE user_id = ? AND status='committed' "
                         "GROUP BY feature", (uid,))
    log = db.all_("SELECT at, action, actor_user_id, details FROM audit_log WHERE target = ? ORDER BY at DESC LIMIT 50", (f"user:{uid}",))
    usage = entitlements.summary(entitlements.for_user(u)) if u["status"] != "deleted" else None
    return {
        "user": {"id": u["id"], "email": u["email"], "name": u["name"], "picture": u["picture"], "status": u["status"],
                 "status_reason": u["status_reason"], "created_at": _iso(u["created_at"]),
                 "last_login_at": _iso(u["last_login_at"]), "last_seen_at": _iso(u["last_seen_at"]),
                 "deleted_at": _iso(u["deleted_at"]), "is_owner": sessions.is_owner(u)},
        "sessions": [{**s, "created_at": _iso(s["created_at"]), "last_seen_at": _iso(s["last_seen_at"]),
                      "expires_at": _iso(s["expires_at"])} for s in sess],
        "subscriptions": [{k: (_iso(v) if k in ("starts_at", "ends_at", "created_at") else v) for k, v in s.items()} for s in subs],
        "payments": [{**p, "plan": json.loads(p.pop("plan_snapshot"))["name"], "created_at": _iso(p["created_at"]),
                      "paid_at": _iso(p["paid_at"])} for p in pays],
        "active_days_30": [d["day"] for d in days],
        "usage_all_time": [{**f, "last": _iso(f["last"])} for f in by_feature],
        "allowances": usage,
        "audit": [{**a, "at": _iso(a["at"]), "details": json.loads(a["details"] or "{}")} for a in log],
    }


class ReasonIn(_In):
    reason: str = Field(default="", max_length=300)


@router.post("/users/{uid}/suspend")
def suspend(uid: int, body: ReasonIn, request: Request):
    u = _user_or_404(uid)
    if sessions.is_owner(u):
        raise HTTPException(status_code=409, detail="The owner account can't be suspended.")
    if u["status"] != "active":
        raise HTTPException(status_code=409, detail=f"This account is {u['status']}.")
    with db.tx() as c:
        c.execute("UPDATE users SET status='suspended', status_reason=? WHERE id=?", (body.reason, uid))
        c.execute("UPDATE sessions SET revoked_at=? WHERE user_id=? AND revoked_at IS NULL", (time.time(), uid))
        audit.record("user_suspended", actor=request.state.admin["id"], target=f"user:{uid}",
                     details={"reason": body.reason}, ip=request.state.ip, c=c)
    return {"ok": True}


@router.post("/users/{uid}/reactivate")
def reactivate(uid: int, request: Request):
    u = _user_or_404(uid)
    if u["status"] != "suspended":
        raise HTTPException(status_code=409, detail=f"This account is {u['status']}, not suspended.")
    with db.tx() as c:
        c.execute("UPDATE users SET status='active', status_reason=NULL WHERE id=?", (uid,))
        audit.record("user_reactivated", actor=request.state.admin["id"], target=f"user:{uid}", ip=request.state.ip, c=c)
    return {"ok": True}


@router.post("/users/{uid}/sessions/revoke")
def revoke_sessions(uid: int, request: Request):
    _user_or_404(uid)
    n = sessions.revoke_all(uid)
    audit.record("user_sessions_revoked", actor=request.state.admin["id"], target=f"user:{uid}", details={"ended": n},
                 ip=request.state.ip)
    return {"ok": True, "ended": n}


class GrantIn(_In):
    plan: str = Field(min_length=1, max_length=40)
    days: int = Field(ge=1, le=3650)
    note: str = Field(default="", max_length=300)


@router.post("/users/{uid}/grant")
def grant(uid: int, body: GrantIn, request: Request):
    """Give a plan without payment (support, testers, goodwill). Starts now."""
    u = _user_or_404(uid)
    if u["status"] != "active":
        raise HTTPException(status_code=409, detail=f"This account is {u['status']}.")
    plan = db.one("SELECT * FROM plans WHERE code = ?", (body.plan,))
    if not plan:
        raise HTTPException(status_code=404, detail="No such plan.")
    now = time.time()
    with db.tx() as c:
        cur = c.execute("INSERT INTO subscriptions (user_id, plan_id, payment_id, status, starts_at, ends_at, created_at, granted_by, note) "
                        "VALUES (?,?,NULL,'active',?,?,?,?,?)", (uid, plan["id"], now, now + body.days * UTC_DAY, now,
                                                                 request.state.admin["id"], body.note))
        audit.record("plan_granted", actor=request.state.admin["id"], target=f"user:{uid}",
                     details={"plan": body.plan, "days": body.days, "note": body.note, "subscription": cur.lastrowid},
                     ip=request.state.ip, c=c)
    return {"ok": True}


class WaiveIn(_In):
    feature: str | None = None


@router.post("/users/{uid}/usage/waive")
def waive(uid: int, body: WaiveIn, request: Request):
    u = _user_or_404(uid)
    if body.feature and body.feature not in settings.FEATURES:
        raise HTTPException(status_code=422, detail="Unknown feature.")
    n = entitlements.waive(entitlements.for_user(u), body.feature)
    audit.record("usage_waived", actor=request.state.admin["id"], target=f"user:{uid}",
                 details={"feature": body.feature or "all", "uses": n}, ip=request.state.ip)
    return {"ok": True, "waived": n}


# --------------------------------------------------------------------------- #
# Subscriptions, payments, refunds
# --------------------------------------------------------------------------- #
@router.get("/subscriptions")
def subscriptions(status: str = Query("", pattern="^(|active|replaced|refunded|cancelled|current)$"), page: int = 1, per: int = 25):
    per, off = _page(page, per)
    now = time.time()
    where, args = "1=1", []
    if status == "current":
        where, args = "s.status='active' AND s.starts_at <= ? AND s.ends_at > ?", [now, now]
    elif status:
        where, args = "s.status = ?", [status]
    rows = db.all_(f"SELECT s.*, p.name AS plan_name, u.email FROM subscriptions s JOIN plans p ON p.id = s.plan_id "
                   f"JOIN users u ON u.id = s.user_id WHERE {where} ORDER BY s.created_at DESC LIMIT ? OFFSET ?",
                   tuple(args) + (per, off))
    total = db.scalar(f"SELECT COUNT(*) FROM subscriptions s WHERE {where}", tuple(args))
    return {"total": total, "subscriptions": [
        {**r, "starts_at": _iso(r["starts_at"]), "ends_at": _iso(r["ends_at"]), "created_at": _iso(r["created_at"]),
         "current": r["status"] == "active" and r["starts_at"] <= now < r["ends_at"]} for r in rows]}


@router.post("/subscriptions/{sid}/cancel")
def cancel_subscription(sid: int, body: ReasonIn, request: Request):
    """Ends a plan now, without a refund (refund the payment separately if needed)."""
    s = db.one("SELECT * FROM subscriptions WHERE id = ?", (sid,))
    if not s or s["status"] != "active":
        raise HTTPException(status_code=409, detail="Only an active subscription can be cancelled.")
    now = time.time()
    with db.tx() as c:
        c.execute("UPDATE subscriptions SET status='cancelled', ends_at=MIN(ends_at, ?), note=? WHERE id=?", (now, body.reason, sid))
        audit.record("subscription_cancelled", actor=request.state.admin["id"], target=f"user:{s['user_id']}",
                     details={"subscription": sid, "reason": body.reason}, ip=request.state.ip, c=c)
    return {"ok": True}


@router.get("/payments")
def payments(status: str = Query("", pattern="^(|created|paid|failed|refunded|partially_refunded)$"),
             q: str = Query("", max_length=120), page: int = 1, per: int = 25):
    per, off = _page(page, per)
    where, args = ["1=1"], []
    if status:
        where.append("p.status = ?")
        args.append(status)
    if q.strip():
        where.append("(p.order_id = ? OR p.payment_id = ? OR u.email LIKE ?)")
        args += [q.strip(), q.strip(), "%" + re.sub(r"([%_\\])", r"\\\1", q.strip()) + "%"]
    w = " AND ".join(where)
    rows = db.all_(f"SELECT p.*, u.email FROM payments p JOIN users u ON u.id = p.user_id WHERE {w} "
                   f"ORDER BY p.created_at DESC LIMIT ? OFFSET ?", tuple(args) + (per, off))
    total = db.scalar(f"SELECT COUNT(*) FROM payments p JOIN users u ON u.id = p.user_id WHERE {w}", tuple(args))
    return {"total": total, "payments": [
        {**r, "plan": json.loads(r.pop("plan_snapshot")), "created_at": _iso(r["created_at"]), "paid_at": _iso(r["paid_at"]),
         "updated_at": _iso(r["updated_at"])} for r in rows]}


class RefundIn(_In):
    amount_minor: int | None = Field(default=None, ge=1)
    reason: str = Field(min_length=3, max_length=300)
    end_plan: bool = True


@router.post("/payments/{pid}/refund")
def refund(pid: int, body: RefundIn, request: Request):
    return {"ok": True, "payment": billing.refund(pid, body.amount_minor, body.reason, body.end_plan,
                                                  request.state.admin["id"], request.state.ip)}


@router.get("/refunds")
def refunds(page: int = 1, per: int = 25):
    per, off = _page(page, per)
    rows = db.all_("SELECT r.*, p.order_id, p.currency, u.email FROM refunds r JOIN payments p ON p.id = r.payment_id "
                   "JOIN users u ON u.id = p.user_id ORDER BY r.created_at DESC LIMIT ? OFFSET ?", (per, off))
    return {"total": db.scalar("SELECT COUNT(*) FROM refunds"), "refunds": [{**r, "created_at": _iso(r["created_at"]), "updated_at": _iso(r["updated_at"])} for r in rows]}


# --------------------------------------------------------------------------- #
# Plans
# --------------------------------------------------------------------------- #
class PlanIn(_In):
    code: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{1,39}$")
    name: str = Field(min_length=1, max_length=60)
    description: str = Field(default="", max_length=500)
    price_minor: int = Field(ge=100, le=100_000_000)     # Razorpay's minimum is 100 (₹1.00)
    currency: str = Field(default="INR", pattern=r"^[A-Z]{3}$")
    period_days: int = Field(ge=1, le=3650)
    active: bool = False
    sort: int = Field(default=0, ge=0, le=1000)
    allowances: dict = Field(default_factory=dict)

    @field_validator("allowances")
    @classmethod
    def _allow(cls, v):
        return settings.validate_plan_allowances(v)


def _plan_out(p: dict) -> dict:
    subs = db.scalar("SELECT COUNT(*) FROM subscriptions WHERE plan_id = ? AND status='active' AND ends_at > ?", (p["id"], time.time()))
    return {**billing.plan_public(p), "id": p["id"], "active": bool(p["active"]), "sort": p["sort"],
            "active_subscriptions": subs, "updated_at": _iso(p["updated_at"])}


@router.get("/plans")
def plans_list():
    return {"plans": [_plan_out(p) for p in db.all_("SELECT * FROM plans ORDER BY sort, id")]}


@router.post("/plans")
def plan_create(body: PlanIn, request: Request):
    if db.one("SELECT 1 FROM plans WHERE code = ?", (body.code,)):
        raise HTTPException(status_code=409, detail="A plan with this code already exists.")
    now = time.time()
    with db.tx() as c:
        cur = c.execute("INSERT INTO plans (code, name, description, price_minor, currency, period_days, active, sort, entitlements, "
                        "created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                        (body.code, body.name, body.description, body.price_minor, body.currency, body.period_days,
                         int(body.active), body.sort, json.dumps(body.allowances), now, now))
        audit.record("plan_created", actor=request.state.admin["id"], target=f"plan:{cur.lastrowid}",
                     details=body.model_dump(), ip=request.state.ip, c=c)
    return _plan_out(db.one("SELECT * FROM plans WHERE code = ?", (body.code,)))


@router.put("/plans/{plan_id}")
def plan_update(plan_id: int, body: PlanIn, request: Request):
    old = db.one("SELECT * FROM plans WHERE id = ?", (plan_id,))
    if not old:
        raise HTTPException(status_code=404, detail="No such plan.")
    if body.code != old["code"]:
        raise HTTPException(status_code=422, detail="A plan's code can't change (payments refer to it).")
    before = {**billing.plan_public(old), "active": bool(old["active"]), "sort": old["sort"]}
    with db.tx() as c:
        c.execute("UPDATE plans SET name=?, description=?, price_minor=?, currency=?, period_days=?, active=?, sort=?, "
                  "entitlements=?, updated_at=? WHERE id=?",
                  (body.name, body.description, body.price_minor, body.currency, body.period_days, int(body.active), body.sort,
                   json.dumps(body.allowances), time.time(), plan_id))
        after = {**billing.plan_public(dict(c.execute("SELECT * FROM plans WHERE id=?", (plan_id,)).fetchone())),
                 "active": body.active, "sort": body.sort}
        audit.record("plan_updated", actor=request.state.admin["id"], target=f"plan:{plan_id}",
                     details=audit.diff(before, after), ip=request.state.ip, c=c)
    return _plan_out(db.one("SELECT * FROM plans WHERE id = ?", (plan_id,)))


# --------------------------------------------------------------------------- #
# Settings: features, free/guest allowances, rate limits, maintenance, AI, sign-in, billing
# --------------------------------------------------------------------------- #
@router.get("/settings")
def settings_all():
    return {"values": {k: settings.get(k) for k in settings.DEFAULTS},
            "features": settings.FEATURES,
            "states": [{"code": k, "name": v} for k, v in settings.STATES.items()],
            "owner_configured": bool(sessions.owner_sub()),
            "integrations": {"google_sign_in": google.configured(), "razorpay": billing.configured(),
                             "razorpay_webhook": bool(os.environ.get("RAZORPAY_WEBHOOK_SECRET", "").strip()),
                             "groq_key": bool(os.environ.get("GROQ_API_KEY", "").strip()),
                             "gemini_key": bool((os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or "").strip()),
                             "rate_limits_on": os.environ.get("RATE_LIMITS", "") == "1"}}


def _readable(exc: Exception) -> str:
    if isinstance(exc, ValidationError):
        e = exc.errors()[0]
        where = ".".join(str(x) for x in e.get("loc", ()))
        return f"{where}: {e.get('msg')}" if where else str(e.get("msg"))
    return str(exc)


@router.put("/settings/{key}")
def settings_put(key: str, value: dict, request: Request):
    if key not in settings.DEFAULTS:
        raise HTTPException(status_code=404, detail="No such setting.")
    try:
        before, after = settings.put(key, value, request.state.admin["id"])
    except (ValidationError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=_readable(exc))
    audit.record(f"settings_{key}_changed", actor=request.state.admin["id"], target=f"settings:{key}",
                 details=audit.diff(before, after), ip=request.state.ip)
    return {"ok": True, "value": after}


# --------------------------------------------------------------------------- #
# Analytics
# --------------------------------------------------------------------------- #
@router.get("/analytics")
def analytics(days: int = Query(30, ge=7, le=180)):
    metrics.flush()
    now = time.time()
    since = now - days * UTC_DAY
    span = _days(days)
    reg = {r["d"]: r["n"] for r in db.all_("SELECT strftime('%Y-%m-%d', created_at, 'unixepoch') d, COUNT(*) n FROM users "
                                           "WHERE created_at >= ? GROUP BY d", (since,))}
    dau = {r["day"]: r["n"] for r in db.all_("SELECT day, COUNT(*) n FROM activity WHERE day >= ? GROUP BY day", (span[0],))}
    usage_rows = db.all_("SELECT strftime('%Y-%m-%d', created_at, 'unixepoch') d, feature, COUNT(*) n FROM usage_events "
                         "WHERE status='committed' AND created_at >= ? GROUP BY d, feature", (since,))
    usage: dict[str, dict] = {}
    for r in usage_rows:
        usage.setdefault(r["feature"], {})[r["d"]] = r["n"]
    signups = db.all_("SELECT id FROM users WHERE created_at >= ?", (since,))
    ids = [u["id"] for u in signups]
    funnel = {"signed_up": len(ids), "used_a_feature": 0, "hit_a_limit": 0, "started_checkout": 0, "paid": 0}
    if ids:
        marks = ",".join("?" * len(ids))
        funnel["used_a_feature"] = db.scalar(f"SELECT COUNT(DISTINCT user_id) FROM usage_events WHERE status='committed' AND user_id IN ({marks})", tuple(ids))
        funnel["hit_a_limit"] = db.scalar(f"SELECT COUNT(DISTINCT user_id) FROM analytics_events WHERE name='limit_reached' AND user_id IN ({marks})", tuple(ids))
        funnel["started_checkout"] = db.scalar(f"SELECT COUNT(DISTINCT user_id) FROM payments WHERE user_id IN ({marks})", tuple(ids))
        funnel["paid"] = db.scalar(f"SELECT COUNT(DISTINCT user_id) FROM payments WHERE status IN ('paid','refunded','partially_refunded') AND user_id IN ({marks})", tuple(ids))
    denied = db.all_("SELECT dim, SUM(count) n FROM metrics WHERE name='quota_denied' AND day >= ? GROUP BY dim", (span[0],))
    rev = db.all_("SELECT strftime('%Y-%m-%d', paid_at, 'unixepoch') d, currency, SUM(amount_minor) gross FROM payments "
                  "WHERE paid_at >= ? GROUP BY d, currency", (since,))
    refunded = db.all_("SELECT strftime('%Y-%m-%d', r.created_at, 'unixepoch') d, p.currency, SUM(r.amount_minor) amount "
                       "FROM refunds r JOIN payments p ON p.id = r.payment_id WHERE r.created_at >= ? GROUP BY d, p.currency", (since,))
    ev_rows = db.all_("SELECT name, day, COUNT(*) n FROM analytics_events WHERE day >= ? GROUP BY name, day", (span[0],))
    ev: dict[str, list[int]] = {}
    for r in ev_rows:
        ev.setdefault(r["name"], [0] * len(span))
        if r["day"] in span:
            ev[r["name"]][span.index(r["day"])] = r["n"]
    totals = {k: sum(v) for k, v in ev.items()}
    rates = {}
    for p in ("ats", "jd", "optimization"):
        started = totals.get(f"{p}_started", 0)
        rates[p] = {"started": started, "completed": totals.get(f"{p}_completed", 0), "failed": totals.get(f"{p}_failed", 0),
                    "completion_percent": round(100 * totals.get(f"{p}_completed", 0) / started) if started else None}
    guest_limits = db.scalar("SELECT COUNT(*) FROM analytics_events WHERE name='limit_reached' AND user_id IS NULL AND day >= ?",
                             (span[0],))
    return {"days": span, "events": ev, "event_totals": totals, "completion": rates, "guest_limit_hits": guest_limits,
            "registrations": [reg.get(d, 0) for d in span], "daily_active": [dau.get(d, 0) for d in span],
            "usage": {f: [v.get(d, 0) for d in span] for f, v in usage.items()}, "funnel": funnel,
            "limit_refusals": denied, "revenue": rev, "refunds": refunded, "retention": _retention(now)}


def _retention(now: float, weeks: int = 8) -> list[dict]:
    """Weekly cohorts by sign-up week (Monday, UTC): share of each cohort active in each later week."""
    week0 = entitlements.window("week", None, now, 0)[0]
    out = []
    for i in range(weeks - 1, -1, -1):
        start = week0 - i * 7 * UTC_DAY
        ids = [r["id"] for r in db.all_("SELECT id FROM users WHERE created_at >= ? AND created_at < ?", (start, start + 7 * UTC_DAY))]
        row = {"week": metrics.day(start), "users": len(ids), "active": []}
        if ids:
            marks = ",".join("?" * len(ids))
            for k in range(0, i + 1):
                a, b = metrics.day(start + k * 7 * UTC_DAY), metrics.day(start + (k + 1) * 7 * UTC_DAY)
                n = db.scalar(f"SELECT COUNT(DISTINCT user_id) FROM activity WHERE day >= ? AND day < ? AND user_id IN ({marks})",
                              (a, b, *ids))
                row["active"].append(round(100 * n / len(ids)))
        out.append(row)
    return out


# --------------------------------------------------------------------------- #
# Operations: AI providers, processing, exports, health, background jobs
# --------------------------------------------------------------------------- #
def _rss_mb() -> float | None:
    try:
        with open("/proc/self/status") as f:
            for line in f:
                if line.startswith("VmRSS:"):
                    return round(int(line.split()[1]) / 1024, 1)
    except OSError:
        return None
    return None


@router.get("/ops")
def ops(days: int = Query(7, ge=1, le=60)):
    metrics.flush()
    span = _days(days)
    rows = db.all_("SELECT day, name, dim, count, total FROM metrics WHERE day >= ? AND name IN "
                   "('ai_call','ai_tokens_in','ai_tokens_out','http','quota_denied','security','auth','billing','ai_error','server_error','usage_failed') ORDER BY day",
                   (span[0],))
    ai_cfg = settings.get("ai")
    ai: dict[str, dict] = {}
    for r in rows:
        if r["name"] == "ai_call":
            model, _, outcome = r["dim"].rpartition(":")
            a = ai.setdefault(model, {"ok": 0, "error": 0, "ms_total": 0.0, "tokens_in": 0, "tokens_out": 0})
            a[outcome if outcome in ("ok", "error") else "error"] += r["count"]
            a["ms_total"] += r["total"]
        elif r["name"] in ("ai_tokens_in", "ai_tokens_out"):
            a = ai.setdefault(r["dim"], {"ok": 0, "error": 0, "ms_total": 0.0, "tokens_in": 0, "tokens_out": 0})
            a["tokens_in" if r["name"] == "ai_tokens_in" else "tokens_out"] += int(r["total"])
    for model, a in ai.items():
        provider = model.split("/")[0]
        price = ai_cfg["prices"].get(provider, {"input_per_million": 0, "output_per_million": 0})
        a["estimated_cost"] = round(a["tokens_in"] / 1e6 * price["input_per_million"] + a["tokens_out"] / 1e6 * price["output_per_million"], 4)
        calls = a["ok"] + a["error"]
        a["avg_ms"] = round(a["ms_total"] / calls) if calls else None
        a.pop("ms_total")
    http: dict[str, dict] = {}
    for r in rows:
        if r["name"] == "http":
            group, _, cls = r["dim"].rpartition(":")
            h = http.setdefault(group, {"2xx": 0, "3xx": 0, "4xx": 0, "5xx": 0, "ms_total": 0.0})
            h[cls] = h.get(cls, 0) + r["count"]
            h["ms_total"] += r["total"]
    for h in http.values():
        n = sum(h[k] for k in ("2xx", "3xx", "4xx", "5xx"))
        h["avg_ms"] = round(h.pop("ms_total") / n) if n else None
    counters = {}
    for r in rows:
        if r["name"] in ("quota_denied", "security", "auth", "billing", "ai_error", "server_error", "usage_failed"):
            counters.setdefault(r["name"], {}).setdefault(r["dim"], 0)
            counters[r["name"]][r["dim"]] += r["count"]
    live = {}
    try:
        from .. import optimize
        with optimize._lock:
            states = [j["state"] for j in optimize._jobs.values()]
        live["optimizations"] = {"running": states.count("running"), "done": states.count("done"),
                                 "failed": states.count("failed"), "max_running": optimize.MAX_RUNNING}
    except Exception:  # noqa: BLE001
        live["optimizations"] = None
    try:
        from .. import parsing
        live["parse_slots_free"] = parsing._workers._value
    except Exception:  # noqa: BLE001
        live["parse_slots_free"] = None
    try:
        from .. import company_boards as cb
        st = cb._state
        live["company_index"] = {"started": st.get("started"), "complete": st.get("complete"),
                                 "boards": len(st.get("boards", {})), "jobs": len(st.get("by_id", {})),
                                 "last_full_refresh": _iso(st.get("last_full"))}
    except Exception:  # noqa: BLE001
        live["company_index"] = None
    from .. import llm
    db_size = os.path.getsize(db.path()) if db.path() != ":memory:" and os.path.exists(db.path()) else None
    ready_ok, checks = observability.readiness()
    return {"days": span, "ai": ai, "ai_config": {**ai_cfg, "env_primary": llm.PROVIDER}, "http": http, "counters": counters,
            "ready": ready_ok, "checks": checks, "dependencies": observability.dependencies(),
            "recent_errors": observability.recent_errors(20),
            "latency_since_restart": metrics.latency_summary(), "live": live,
            "process": {"uptime_s": round(time.time() - metrics.STARTED), "rss_mb": _rss_mb(),
                        "db_mb": round(db_size / 1048576, 2) if db_size else None},
            "referrals": _referral_ops(span[0])}


def _referral_ops(since_day: str) -> dict:
    """Aggregate Referral Assist numbers only: no company, message, note or person-level row."""
    from . import retention
    import calendar
    since = calendar.timegm(time.strptime(since_day, "%Y-%m-%d"))
    now = time.time()
    # Successful generations by the plan the account holds NOW (the ledger doesn't store the plan at use time).
    rows = db.all_(
        "SELECT CASE WHEN u.user_id IS NULL THEN 'guest' ELSE COALESCE("
        " (SELECT p.code FROM subscriptions s JOIN plans p ON p.id = s.plan_id WHERE s.user_id = u.user_id"
        "  AND s.status = 'active' AND s.ends_at > ? ORDER BY s.ends_at DESC LIMIT 1), 'free') END AS plan,"
        " COUNT(*) AS n FROM usage_events u WHERE u.feature = 'referral_assist' AND u.status = 'committed'"
        " AND u.created_at >= ? GROUP BY plan ORDER BY n DESC", (now, since))
    return {"generated_by_current_plan": {r["plan"]: r["n"] for r in rows},
            "tracked_accounts": db.scalar("SELECT COUNT(DISTINCT user_id) FROM referrals"),
            "retention": retention.health(now)}


# --------------------------------------------------------------------------- #
# Audit log
# --------------------------------------------------------------------------- #
@router.get("/audit")
def audit_log(action: str = Query("", max_length=60), page: int = 1, per: int = 50):
    per, off = _page(page, per)
    where, args = "1=1", []
    if action:
        where, args = "action = ?", [action]
    rows = db.all_(f"SELECT a.*, u.email AS actor_email FROM audit_log a LEFT JOIN users u ON u.id = a.actor_user_id "
                   f"WHERE {where} ORDER BY a.at DESC LIMIT ? OFFSET ?", tuple(args) + (per, off))
    total = db.scalar(f"SELECT COUNT(*) FROM audit_log WHERE {where}", tuple(args))
    actions = [r["action"] for r in db.all_("SELECT DISTINCT action FROM audit_log ORDER BY action")]
    return {"total": total, "actions": actions,
            "entries": [{**r, "at": _iso(r["at"]), "details": json.loads(r["details"] or "{}")} for r in rows]}


# --------------------------------------------------------------------------- #
# API keys (owner-managed, write-only)
# --------------------------------------------------------------------------- #
@router.get("/integrations")
def integrations_list():
    return {"keys": integrations.status(), "groups": integrations.GROUPS,
            "note": "Google sign-in keys are set in the server's .env (they're needed to reach this page)."}


class KeyIn(_In):
    value: str = Field(min_length=1, max_length=500)


@router.put("/integrations/{name}")
def integrations_save(name: str, body: KeyIn, request: Request):
    if name not in integrations.KEYS:
        raise HTTPException(status_code=404, detail="Unknown key.")
    try:
        integrations.save(name, body.value, request.state.admin["id"])
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    audit.record("integration_key_saved", actor=request.state.admin["id"], target=f"key:{name}", ip=request.state.ip)
    return {"ok": True, "key": next(k for k in integrations.status() if k["name"] == name)}


@router.delete("/integrations/{name}")
def integrations_remove(name: str, request: Request):
    if name not in integrations.KEYS:
        raise HTTPException(status_code=404, detail="Unknown key.")
    removed = integrations.remove(name)
    audit.record("integration_key_removed", actor=request.state.admin["id"], target=f"key:{name}",
                 details={"had_value": removed}, ip=request.state.ip)
    return {"ok": True, "key": next(k for k in integrations.status() if k["name"] == name)}


@router.post("/integrations/test/{group}")
def integrations_test(group: str, request: Request):
    if group not in integrations.GROUPS:
        raise HTTPException(status_code=404, detail="Unknown service.")
    result = integrations.test(group)
    audit.record("integration_tested", actor=request.state.admin["id"], target=f"service:{group}",
                 details={"ok": result["ok"]}, ip=request.state.ip)
    return result


# --------------------------------------------------------------------------- #
# Receipts and invoices
# --------------------------------------------------------------------------- #
@router.get("/invoices")
def invoices_list(page: int = 1, per: int = 25):
    per, off = _page(page, per)
    rows = db.all_("SELECT i.*, u.email FROM invoices i JOIN payments p ON p.id = i.payment_id JOIN users u ON u.id = p.user_id "
                   "ORDER BY i.issued_at DESC LIMIT ? OFFSET ?", (per, off))
    return {"total": db.scalar("SELECT COUNT(*) FROM invoices"),
            "invoices": [{**invoices.public(r), "email": r["email"], "customer_name": r["customer_name"]} for r in rows]}


@router.get("/invoices/{invoice_id}/pdf")
def invoice_pdf(invoice_id: int):
    from .account import invoice_response
    inv = db.one("SELECT * FROM invoices WHERE id = ?", (invoice_id,))
    if not inv:
        raise HTTPException(status_code=404, detail="No such invoice.")
    return invoice_response(inv)
