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


# --------------------------------------------------------------------------- #
# 10J: AI management (several keys per provider, write-only, usage per key)
# --------------------------------------------------------------------------- #
class AIKeyIn(_In):
    provider: str = Field(pattern="^(groq|gemini|openai)$")
    label: str = Field(min_length=1, max_length=80)
    secret: str = Field(min_length=16, max_length=400)
    model: str = Field(default="", max_length=120, pattern=r"^[A-Za-z0-9._/:-]*$")
    priority: int = Field(default=100, ge=0, le=10000)
    daily_requests: int | None = Field(default=None, ge=0, le=10_000_000)
    monthly_requests: int | None = Field(default=None, ge=0, le=100_000_000)
    monthly_tokens: int | None = Field(default=None, ge=0, le=10_000_000_000)


class AIKeyPatch(_In):
    label: str | None = Field(default=None, min_length=1, max_length=80)
    secret: str | None = Field(default=None, min_length=16, max_length=400)     # replace; never read back
    model: str | None = Field(default=None, max_length=120, pattern=r"^[A-Za-z0-9._/:-]*$")
    status: str | None = Field(default=None, pattern="^(active|disabled)$")
    priority: int | None = Field(default=None, ge=0, le=10000)
    daily_requests: int | None = Field(default=None, ge=0, le=10_000_000)
    monthly_requests: int | None = Field(default=None, ge=0, le=100_000_000)
    monthly_tokens: int | None = Field(default=None, ge=0, le=10_000_000_000)
    clear_limits: list[str] = Field(default_factory=list, max_length=3)


@router.get("/ai")
def ai_overview():
    from . import ai_pool
    return {"keys": ai_pool.key_rows(), "providers": ai_pool.providers_view(), "config": settings.get("ai_pool"),
            "features": {k: v["label"] for k, v in settings.FEATURES.items()},
            "pool_active": ai_pool.pool.active(),
            "notes": ["Keys are write-only: after saving, only the label and the last 4 characters are shown.",
                      "OpenAI is a paid API, billed separately from any ChatGPT subscription. It is used only when "
                      "paid AI is allowed, OpenAI is switched on, and prices and a monthly budget are set.",
                      "Only add keys you're allowed to use together. Several free accounts do not add up to a "
                      "bigger free allowance, and Landed never rotates keys to get around a provider's limits.",
                      "While no key is added here, AI uses the single keys in API keys / the server's .env."]}


@router.post("/ai/keys")
def ai_key_add(body: AIKeyIn, request: Request):
    from . import ai_pool
    try:
        kid = ai_pool.add_key(body.provider, body.label, body.secret, model=body.model, priority=body.priority,
                              daily_requests=body.daily_requests, monthly_requests=body.monthly_requests,
                              monthly_tokens=body.monthly_tokens, actor=request.state.admin["id"], ip=request.state.ip)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return {"ok": True, "key": next(k for k in ai_pool.key_rows() if k["id"] == kid)}


@router.patch("/ai/keys/{kid}")
def ai_key_edit(kid: int, body: AIKeyPatch, request: Request):
    from . import ai_pool
    changes = {k: v for k, v in body.model_dump(exclude={"secret", "clear_limits"}).items() if v is not None}
    for k in body.clear_limits:
        if k not in ("daily_requests", "monthly_requests", "monthly_tokens"):
            raise HTTPException(status_code=422, detail="Unknown limit.")
        changes[k] = None
    try:
        ai_pool.update_key(kid, changes, secret=body.secret, actor=request.state.admin["id"], ip=request.state.ip)
    except LookupError:
        raise HTTPException(status_code=404, detail="No such key.")
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return {"ok": True, "key": next(k for k in ai_pool.key_rows() if k["id"] == kid)}


@router.delete("/ai/keys/{kid}")
def ai_key_delete(kid: int, request: Request):
    from . import ai_pool
    try:
        ai_pool.delete_key(kid, actor=request.state.admin["id"], ip=request.state.ip)
    except LookupError:
        raise HTTPException(status_code=404, detail="No such key.")
    return {"ok": True}


@router.post("/ai/keys/{kid}/test")
def ai_key_test(kid: int, request: Request):
    """One tiny real request with this key, only when the owner presses Test. Records usage like any call."""
    from .. import llm
    from . import ai_pool
    row = db.one("SELECT * FROM ai_keys WHERE id = ? AND status != 'deleted'", (kid,))
    if not row:
        raise HTTPException(status_code=404, detail="No such key.")
    secret = ai_pool._dec(row["secret_enc"])
    if not secret:
        raise HTTPException(status_code=409, detail="This key can't be read any more (the server secret changed). Enter it again.")
    model = ai_pool._model_for(row["provider"], row, None)
    if not model:
        raise HTTPException(status_code=409, detail="Choose a model for this key first.")
    if row["provider"] in ai_pool.PAID and not settings.get("ai_pool")["paid_allowed"]:
        raise HTTPException(status_code=409, detail="Paid AI is switched off. Allow it first to test an OpenAI key.")
    t0 = time.time()
    with db.tx() as c:
        uid = c.execute("INSERT INTO ai_usage (key_id, provider, model, feature, user_id, state, created_at) "
                        "VALUES (?,?,?,?,?,'pending',?)", (kid, row["provider"], model, "admin_test",
                                                           request.state.admin["id"], t0)).lastrowid
    cand = {"key_id": kid, "provider": row["provider"], "model": model, "usage_id": uid}
    try:
        _, tin, tout = llm._ask_direct(row["provider"], secret, model, "Reply with the single word OK.", None, 0.0)
        ai_pool.pool.finish(cand, ok=True, category="ok", ms=(time.time() - t0) * 1000, fallback=False,
                            tokens_in=tin, tokens_out=tout)
        result = {"ok": True, "message": f"{row['provider']} answered with model {model}."}
    except llm.LLMHTTPError as exc:
        ai_pool.pool.finish(cand, ok=False, category=exc.category, ms=(time.time() - t0) * 1000, fallback=False,
                            retry_after=exc.retry_after)
        result = {"ok": False, "category": exc.category, "message": str(exc)[:300]}
    audit.record("ai_key_tested", actor=request.state.admin["id"], target=f"ai_key:{kid}",
                 details={"ok": result["ok"]}, ip=request.state.ip)
    return result


@router.get("/ai/usage")
def ai_usage(provider: str | None = None, key_id: int | None = None, model: str | None = None,
             feature: str | None = None, state: str | None = None, days: int = 30):
    from . import ai_pool
    days = max(1, min(366, days))
    return ai_pool.usage_report(provider, key_id, model, feature, state, since=time.time() - days * UTC_DAY)


@router.get("/billing/gateways")
def billing_gateways():
    """10J: readiness of each gateway in the current mode. Never returns a secret: only whether one is set."""
    from . import billing
    b = settings.get("billing")
    return {"active": b["gateway"], "mode": b["mode"], "live_confirmed": b["live_confirmed"], "enabled": b["enabled"],
            "gateways": {g: billing.gateway_state(g) for g in ("razorpay", "cashfree")}}


# ---- 22 Dec 2026: API & provider management (data accounts, routing preview, unified usage, user quotas) ------------
class ProviderAccountIn(_In):
    provider: str = Field(pattern="^(hunter|apollo|headcount)$")
    label: str = Field(min_length=1, max_length=80)
    secret: str = Field(min_length=16, max_length=400)          # write-only; never returned
    priority: int = Field(default=100, ge=1, le=10000)
    monthly_budget: float | None = Field(default=None, ge=0, le=10_000_000)
    daily_requests: int | None = Field(default=None, ge=0, le=10_000_000)


class ProviderAccountPatch(_In):
    provider: str | None = Field(default=None, pattern="^(hunter|apollo|headcount)$")   # needed for the main key (id 0)
    label: str | None = Field(default=None, min_length=1, max_length=80)
    secret: str | None = Field(default=None, min_length=16, max_length=400)
    status: str | None = Field(default=None, pattern="^(active|disabled)$")
    priority: int | None = Field(default=None, ge=1, le=10000)
    monthly_budget: float | None = Field(default=None, ge=0, le=10_000_000)
    daily_requests: int | None = Field(default=None, ge=0, le=10_000_000)
    clear_limits: list[str] = Field(default_factory=list, max_length=2)


CAPABILITIES = [
    {"capability": "contact_discovery", "label": "Contact discovery (work emails of people at a company)",
     "providers": ["hunter", "apollo"], "fallback": "Between Hunter and Apollo, in the order set below."},
    {"capability": "company_job_data", "label": "Company, headcount and job counts",
     "providers": ["headcount"], "fallback": "Between Headcount Labs accounts only. No other connected API gives "
                                             "the same data, so there is no provider-level fallback."},
    {"capability": "ai_inference", "label": "AI (analysis, rewriting, letters)",
     "providers": ["groq", "gemini", "openai"], "fallback": "Managed in AI management: keys, models, order, budgets."},
]


def _routing_preview() -> list[dict]:
    from . import ai_pool, data_accounts
    out = []
    plans = {"contact_discovery": settings.get("data_providers")["contact_order"], "company_job_data": ["headcount"]}
    for cap, order in plans.items():
        steps = []
        for p in order:
            for a in data_accounts.route(p):
                steps.append({"provider": p, "provider_label": data_accounts.LABELS[p], "account": a["label"],
                              "account_id": a["id"], "state": a["blocked"] or "ready"})
        ready = [s for s in steps if s["state"] == "ready"]
        out.append({"capability": cap, "steps": steps, "primary": ready[0] if ready else None,
                    "next": ready[1] if len(ready) > 1 else None})
    ai = settings.get("ai_pool")
    steps = [{"provider": k["provider"], "provider_label": ai_pool.LABELS[k["provider"]], "account": k["label"],
              "account_id": k["id"], "state": k["blocked_reason"] or "ready"}
             for p in ai["order"] for k in ai_pool.key_rows() if k["provider"] == p]
    ready = [s for s in steps if s["state"] == "ready"]
    out.append({"capability": "ai_inference", "steps": steps, "primary": ready[0] if ready else None,
                "next": ready[1] if len(ready) > 1 else None,
                "note": None if steps else "No pooled AI keys: AI uses the single keys from API keys."})
    return out


@router.get("/providers")
def providers_overview():
    from . import data_accounts
    return {"accounts": data_accounts.account_rows(), "config": settings.get("data_providers"),
            "contact_intel": settings.get("contact_intel"), "capabilities": CAPABILITIES,
            "routing": _routing_preview(),
            "notes": [
                "Keys are write-only. After saving, only the label and the last 4 characters are shown.",
                "The main key is the one in Admin › API keys. It is always tried first; extra accounts follow by priority.",
                "A second or later account is used only after you confirm, per provider, that each account is "
                "separately entitled under that provider's terms. Landed never rotates accounts to stretch a free tier "
                "or get around a provider's limits.",
                "'Provider reported' numbers come from the provider itself (Hunter's account endpoint, Headcount "
                "Labs' response headers). Apollo doesn't report a balance to Landed, so only your budget and Landed's "
                "own count are shown for it.",
                "Used this month counts credits (Hunter, Apollo) or records (Headcount Labs) recorded by Landed. "
                "Answers from the saved copy cost nothing.",
            ]}


@router.post("/providers/accounts")
def provider_account_add(body: ProviderAccountIn, request: Request):
    from . import data_accounts
    try:
        aid = data_accounts.add_account(body.provider, body.label, body.secret, priority=body.priority,
                                        monthly_budget=body.monthly_budget, daily_requests=body.daily_requests,
                                        actor=request.state.admin["id"], ip=request.state.ip)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return {"ok": True, "account": next(a for a in data_accounts.account_rows() if a["id"] == aid)}


@router.patch("/providers/accounts/{aid}")
def provider_account_edit(aid: int, body: ProviderAccountPatch, request: Request):
    from . import data_accounts
    changes = {k: v for k, v in body.model_dump(exclude={"secret", "clear_limits", "provider"}).items() if v is not None}
    for k in body.clear_limits:
        if k not in ("monthly_budget", "daily_requests"):
            raise HTTPException(status_code=422, detail="Unknown limit.")
        changes[k] = None
    try:
        data_accounts.update_account(aid, changes, secret=body.secret, actor=request.state.admin["id"],
                                     ip=request.state.ip, provider=body.provider)
    except LookupError:
        raise HTTPException(status_code=404, detail="No such account.")
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return {"ok": True}


@router.delete("/providers/accounts/{aid}")
def provider_account_delete(aid: int, request: Request):
    from . import data_accounts
    if aid == data_accounts.MAIN:
        raise HTTPException(status_code=422, detail="The main key is removed in Admin › API keys.")
    try:
        data_accounts.delete_account(aid, actor=request.state.admin["id"], ip=request.state.ip)
    except LookupError:
        raise HTTPException(status_code=404, detail="No such account.")
    return {"ok": True}


@router.post("/providers/accounts/{aid}/test")
def provider_account_test(aid: int, request: Request, provider: str | None = None):
    """Hunter only: its account endpoint is free and reports the real balance. Apollo and Headcount Labs have no
    free check that Landed has confirmed, so their keys are proven on the first real search instead."""
    from . import contacts, data_accounts
    if aid == data_accounts.MAIN:
        acct = next((a for a in data_accounts.accounts(provider or "") if a["id"] == aid), None) if provider in data_accounts.PROVIDERS else None
    else:
        acct = db.one("SELECT * FROM provider_accounts WHERE id = ? AND status != 'deleted'", (aid,))
        acct = dict(acct) if acct else None
    if not acct:
        raise HTTPException(status_code=404, detail="No such account.")
    if acct["provider"] != "hunter":
        return {"ok": None, "message": "No free connection check is available for this provider. The key is checked "
                                       "on the first real search (and marked invalid if refused)."}
    key = data_accounts._env("HUNTER_API_KEY") if aid == data_accounts.MAIN else data_accounts._dec(acct["secret_enc"])
    if not key:
        raise HTTPException(status_code=409, detail="This key can't be read any more. Enter it again.")
    token = data_accounts._current.set({"id": aid, "provider": "hunter", "key": key, "attempt": 1, "fallback_reason": None})
    try:
        a = contacts.hunter_account()
        result = {"ok": True, "message": f"Connected. The provider reports {a['used']:g} of {a['available']:g} "
                                         f"credits used this period.", "used": a["used"], "available": a["available"]}
    except contacts.ProviderError as exc:
        if exc.code == "auth":
            data_accounts._mark("hunter", aid, status="invalid", last_error="auth", last_error_at=time.time())
        result = {"ok": False, "message": exc.message, "code": exc.code}
    finally:
        data_accounts._current.reset(token)
    audit.record("provider_account_tested", actor=request.state.admin["id"], target=f"provider_account:{aid}",
                 details={"ok": result["ok"]}, ip=request.state.ip)
    return result


@router.get("/providers/usage")
def provider_usage_report(provider: str | None = None, account_id: int | None = None, feature: str | None = None,
                          user_id: int | None = None, status: str | None = Query(default=None, pattern="^(ok|failed|cached)$"),
                          days: int = 30):
    """One table for every external API: data providers (provider_usage) and AI (ai_usage)."""
    days = max(1, min(366, days))
    since = time.time() - days * UTC_DAY
    w, a = ["created_at >= ?"], [since]
    if provider:
        w.append("provider = ?"); a.append(provider)                       # noqa: E702
    if account_id is not None:
        w.append("COALESCE(account_id, 0) = ?"); a.append(account_id)      # noqa: E702
    if feature:
        w.append("feature = ?"); a.append(feature)                         # noqa: E702
    if user_id is not None:
        w.append("user_id = ?"); a.append(user_id)                         # noqa: E702
    if status == "ok":
        w.append("ok = 1 AND cached = 0")
    elif status == "failed":
        w.append("ok = 0")
    elif status == "cached":
        w.append("cached = 1")
    data = db.all_("SELECT provider, COALESCE(account_id, 0) AS account_id, COALESCE(feature, '') AS feature, "  # noqa: S608
                   "COUNT(*) AS requests, SUM(ok = 1 AND cached = 0) AS ok, SUM(ok = 0) AS failed, SUM(cached) AS cached, "
                   "SUM(fallback_reason IS NOT NULL) AS fallback, ROUND(SUM(credits), 2) AS credits, SUM(records) AS records "
                   f"FROM provider_usage WHERE {' AND '.join(w)} GROUP BY 1, 2, 3 ORDER BY 1, 2, 3", tuple(a))
    labels = {r["id"]: r["label"] for r in db.all_("SELECT id, label FROM provider_accounts")}
    for r in data:
        r["account"] = "Main key" if r["account_id"] == 0 else labels.get(r["account_id"], f"Account {r['account_id']}")
        r["kind"] = "data"
    aw, aa = ["u.created_at >= ?"], [since]
    if provider:
        aw.append("u.provider = ?"); aa.append(provider)                   # noqa: E702
    if account_id is not None:
        aw.append("u.key_id = ?"); aa.append(account_id)                   # noqa: E702
    if feature:
        aw.append("u.feature = ?"); aa.append(feature)                     # noqa: E702
    if user_id is not None:
        aw.append("u.user_id = ?"); aa.append(user_id)                     # noqa: E702
    if status == "ok":
        aw.append("u.state = 'ok'")
    elif status == "failed":
        aw.append("u.state = 'failed'")
    elif status == "cached":
        aw.append("0")
    ai = db.all_("SELECT u.provider, COALESCE(u.key_id, 0) AS account_id, COALESCE(k.label, 'Single key') AS account, "  # noqa: S608
                 "COALESCE(u.feature, '') AS feature, COUNT(*) AS requests, SUM(u.state = 'ok') AS ok, "
                 "SUM(u.state = 'failed') AS failed, 0 AS cached, SUM(u.fallback) AS fallback, "
                 "SUM(COALESCE(u.tokens_in,0) + COALESCE(u.tokens_out,0)) AS tokens, ROUND(SUM(COALESCE(u.est_cost,0)), 4) AS est_cost "
                 f"FROM ai_usage u LEFT JOIN ai_keys k ON k.id = u.key_id WHERE {' AND '.join(aw)} GROUP BY 1, 2, 3, 4 ORDER BY 1, 2", tuple(aa))
    for r in ai:
        r["kind"] = "ai"
    rows = data + ai
    total = {"requests": sum(r["requests"] or 0 for r in rows), "ok": sum(r["ok"] or 0 for r in rows),
             "failed": sum(r["failed"] or 0 for r in rows), "cached": sum(r["cached"] or 0 for r in rows),
             "fallback": sum(r["fallback"] or 0 for r in rows),
             "est_cost": round(sum(r.get("est_cost") or 0 for r in ai), 4)}
    return {"rows": rows, "total": total, "days": days,
            "notes": ["Credits and records are Landed's own count of what each provider charged. Cost is an estimate "
                      "for paid AI only (from the prices you entered); the provider's bill is the real figure.",
                      "Before 22 Dec 2026 data-provider rows weren't tagged with an account or feature; they show as "
                      "'Main key' with no feature."]}


class QuotaOverrideIn(_In):
    feature: str = Field(min_length=1, max_length=40)
    limit: int | None = Field(default=None, ge=0, le=1_000_000)          # None = no limit
    disabled: bool = False
    period: str | None = Field(default=None, pattern="^(day|week|month|lifetime)$")
    note: str = Field(default="", max_length=200)
    expires_days: int | None = Field(default=None, ge=1, le=3660)


@router.get("/users/{uid}/quotas")
def user_quotas(uid: int):
    u = _user_or_404(uid)
    return {"overrides": entitlements.overrides(uid),
            "allowances": entitlements.summary(entitlements.for_user(u)) if u["status"] != "deleted" else None,
            "features": {k: v["label"] for k, v in settings.FEATURES.items() if v["metered"]}}


@router.put("/users/{uid}/quotas")
def user_quota_set(uid: int, body: QuotaOverrideIn, request: Request):
    _user_or_404(uid)
    if body.feature not in settings.FEATURES or not settings.FEATURES[body.feature]["metered"]:
        raise HTTPException(status_code=422, detail="Unknown or unmetered feature.")
    exp = time.time() + body.expires_days * UTC_DAY if body.expires_days else None
    entitlements.set_override(uid, body.feature, limit=body.limit, disabled=body.disabled, period=body.period,
                              note=body.note, expires_at=exp, actor=request.state.admin["id"])
    audit.record("quota_override_set", actor=request.state.admin["id"], target=f"user:{uid}",
                 details={"feature": body.feature, "limit": body.limit, "disabled": body.disabled, "period": body.period,
                          "expires_days": body.expires_days, "note": body.note}, ip=request.state.ip)
    return {"ok": True, "overrides": entitlements.overrides(uid)}


@router.delete("/users/{uid}/quotas/{feature}")
def user_quota_clear(uid: int, feature: str, request: Request):
    _user_or_404(uid)
    if not entitlements.clear_override(uid, feature):
        raise HTTPException(status_code=404, detail="No personal allowance for that feature.")
    audit.record("quota_override_cleared", actor=request.state.admin["id"], target=f"user:{uid}",
                 details={"feature": feature}, ip=request.state.ip)
    return {"ok": True, "overrides": entitlements.overrides(uid)}
