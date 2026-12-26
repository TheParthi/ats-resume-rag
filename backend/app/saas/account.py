"""
The visitor's own account: allowances left, plan and payments, deleting the account, and the public
site configuration the frontend needs (maintenance banner, which sign-in and billing are available).
Everything here is scoped to request.state.user: there is no way to ask for another person's data.
"""
from __future__ import annotations

import json
import time

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict

from fastapi.responses import Response

from . import audit, billing, contacts, gmail, tracking, db, entitlements, google, invoices, observability, sessions, settings

router = APIRouter()
CONFIRM = "DELETE MY ACCOUNT"


def _iso(ts):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ts)) if ts else None


def _identity(request: Request):
    user = request.state.user
    if user:
        return entitlements.for_user(user)
    # the same subject the gate charges: the signed guest cookie when present, otherwise the network
    return entitlements.guest(request.state.ip, getattr(request.state, "guest_id", None))


@router.get("/config/public")
def public_config():
    m = settings.get("maintenance")
    feats = settings.get("features")
    biz = settings.get("business")
    return {"maintenance": m if m["enabled"] else {"enabled": False, "message": ""},
            # what the owner chose to print on receipts; shown on the policy and contact pages (empty = not set)
            "business": {k: biz.get(k) or "" for k in ("legal_name", "trade_name", "address", "support_email", "support_phone")},
            "google_sign_in": google.configured(), "signups_open": settings.get("auth")["allow_signups"],
            "billing": billing.available(),
            "features": {k: {"enabled": v["enabled"], "message": v["message"]} for k, v in feats.items()}}


@router.get("/health/ready")
def ready():
    """Readiness: database open at the expected schema, settings readable, disk not full, background thread
    alive. 503 when not ready, so a load balancer or uptime monitor can tell. Names and booleans only."""
    ok, checks = observability.readiness()
    public = {name: bool(c.get("ok")) for name, c in checks.items()}    # details (disk, schema) only in /admin/ops
    return JSONResponse({"status": "ready" if ok else "not_ready", "checks": public}, status_code=200 if ok else 503)


@router.get("/me/usage")
def my_usage(request: Request):
    return entitlements.summary(_identity(request))


@router.get("/me/billing")
def my_billing(request: Request):
    user = request.state.user
    if not user:
        raise HTTPException(status_code=401, detail="Please sign in with Google first.")
    subs = db.all_("SELECT s.id, s.status, s.starts_at, s.ends_at, s.payment_id, p.name AS plan_name, p.code AS plan_code "
                   "FROM subscriptions s JOIN plans p ON p.id = s.plan_id WHERE s.user_id = ? ORDER BY s.starts_at DESC",
                   (user["id"],))
    pays = db.all_("SELECT id, plan_snapshot, amount_minor, currency, status, refunded_minor, created_at, paid_at "
                   "FROM payments WHERE user_id = ? AND status != 'created' ORDER BY created_at DESC", (user["id"],))
    return {"subscriptions": [{**s, "starts_at": _iso(s["starts_at"]), "ends_at": _iso(s["ends_at"])} for s in subs],
            "payments": [{"id": p["id"], "plan": json.loads(p["plan_snapshot"])["name"], "amount_minor": p["amount_minor"],
                          "currency": p["currency"], "status": p["status"], "refunded_minor": p["refunded_minor"],
                          "created_at": _iso(p["created_at"]), "paid_at": _iso(p["paid_at"])} for p in pays]}


class DeleteIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirm: str


@router.post("/me/delete")
def delete_account(req: DeleteIn, request: Request):
    """Removes name, email, picture, the Google link and the referral tracker, and ends every session. Payment records stay
    (tax and accounting law) but no longer point to a person. Usage counters stay under a one-way hash, so
    signing up again doesn't restart the free allowance."""
    user = request.state.user
    if not user:
        raise HTTPException(status_code=401, detail="Please sign in with Google first.")
    if req.confirm != CONFIRM:
        raise HTTPException(status_code=422, detail=f'Type "{CONFIRM}" to confirm.')
    if sessions.is_owner(user):
        raise HTTPException(status_code=409, detail="The owner account can't be deleted from the website.")
    now = time.time()
    with db.tx() as c:
        c.execute("UPDATE users SET google_sub = NULL, email = NULL, name = NULL, picture = NULL, status = 'deleted', "
                  "deleted_at = ? WHERE id = ?", (now, user["id"]))
        c.execute("UPDATE sessions SET revoked_at = ? WHERE user_id = ? AND revoked_at IS NULL", (now, user["id"]))
        c.execute("UPDATE subscriptions SET status = 'cancelled', ends_at = MIN(ends_at, ?) WHERE user_id = ? "
                  "AND status = 'active'", (now, user["id"]))
        # Referral tracking is the user's own content with no legal reason to keep it: removed with the account.
        tracking.delete_for_user(c, user["id"])
        contacts.delete_for_user(c, user["id"])         # saved recruiter contacts are the user's own lookups
        # Gmail permission: stored tokens go with the account; the grant is revoked at Google after commit.
        gmail_token = gmail.delete_for_user(c, user["id"])
        audit.record("account_deleted", actor=user["id"], target=f"user:{user['id']}", ip=request.state.ip, c=c)
    gmail.revoke_quietly(gmail_token)
    r = JSONResponse({"ok": True})
    for name in (sessions.USER_COOKIE, sessions.ADMIN_COOKIE, sessions.CSRF_COOKIE):
        r.headers.append("set-cookie", sessions.clear(name))
    return r


@router.get("/me/invoices")
def my_invoices(request: Request):
    user = request.state.user
    if not user:
        raise HTTPException(status_code=401, detail="Please sign in with Google first.")
    rows = db.all_("SELECT i.* FROM invoices i JOIN payments p ON p.id = i.payment_id WHERE p.user_id = ? "
                   "ORDER BY i.issued_at DESC", (user["id"],))
    return {"invoices": [invoices.public(r) for r in rows]}


@router.get("/me/invoices/{invoice_id}/pdf")
def my_invoice_pdf(invoice_id: int, request: Request):
    user = request.state.user
    if not user:
        raise HTTPException(status_code=401, detail="Please sign in with Google first.")
    inv = db.one("SELECT i.* FROM invoices i JOIN payments p ON p.id = i.payment_id WHERE i.id = ? AND p.user_id = ?",
                 (invoice_id, user["id"]))
    if not inv:
        raise HTTPException(status_code=404, detail="This invoice wasn't found.")
    return invoice_response(inv)


def invoice_response(inv: dict) -> Response:
    pay = db.one("SELECT * FROM payments WHERE id = ?", (inv["payment_id"],))
    return Response(invoices.pdf(inv, pay), media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{inv["number"]}.pdf"',
                             "Cache-Control": "no-store"})


@router.get("/config/states")
def states():
    """GST state list (for the optional billing state at checkout)."""
    return {"states": [{"code": k, "name": v} for k, v in settings.STATES.items()],
            "gst": settings.get("business")["gst_enabled"]}


@router.post("/v2/exports/pdf")
def pdf_export_allowance():
    """The PDF is printed by the browser. The gate has already checked and charged the allowance for this
    request; the page prints only after this succeeds."""
    return {"ok": True}
