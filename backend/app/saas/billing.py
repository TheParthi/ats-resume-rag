"""
Paid plans through Razorpay (orders + Checkout), prepaid for a fixed number of days. No card or bank
details ever reach this server: Razorpay's own checkout collects them.

Flow:
  POST /billing/checkout {plan}  signed in; the price comes from the database, never from the browser.
                                 Creates a Razorpay order and a 'created' payment row.
  (browser)                      Razorpay Checkout takes the payment.
  POST /billing/verify           checks Razorpay's signature HMAC_SHA256(order_id|payment_id, key secret),
                                 then asks Razorpay's API that the payment is captured, for this order and
                                 this amount, before the plan starts.
  POST /billing/webhook          Razorpay calls this too (signed with the webhook secret), so a payment
                                 still activates if the visitor closed the tab. Each event id is handled once.
Activation is idempotent: the payment row moves to 'paid' once, and a subscription is linked to exactly
one payment (UNIQUE), so verify + webhook + retries can never create two plans for one payment.

Needs in .env: RAZORPAY_KEY_ID, RAZORPAY_KEY_SECRET, RAZORPAY_WEBHOOK_SECRET; the owner also has to
switch billing on in the admin panel.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import secrets
import time

import requests
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from . import audit, cashfree, db, events, invoices, metrics, observability, settings

router = APIRouter(prefix="/billing")
log = logging.getLogger("uvicorn.error")
API = "https://api.razorpay.com/v1"


def key_id() -> str:
    return os.environ.get("RAZORPAY_KEY_ID", "").strip()


def _secret() -> str:
    return os.environ.get("RAZORPAY_KEY_SECRET", "").strip()


def _webhook_secret() -> str:
    return os.environ.get("RAZORPAY_WEBHOOK_SECRET", "").strip()


def configured() -> bool:
    return bool(key_id() and _secret())


def gateway_state(gateway: str | None = None) -> dict:
    """10J: is this gateway ready for NEW checkouts in the chosen mode? Test and live are never mixed: a Razorpay
    key id must start with rzp_test_ in test mode and rzp_live_ in live mode; live also needs the owner's
    explicit confirmation."""
    b = settings.get("billing")
    gateway = gateway or b["gateway"]
    mode = b["mode"]
    if gateway == "razorpay":
        ok = configured()
        prefix = "rzp_test_" if mode == "test" else "rzp_live_"
        if ok and not key_id().startswith(prefix):
            return {"gateway": gateway, "mode": mode, "ready": False,
                    "reason": f"The Razorpay key id isn't a {mode} key (it must start with {prefix})."}
    else:
        ok = cashfree.configured(mode)
    if not ok:
        return {"gateway": gateway, "mode": mode, "ready": False, "reason": f"{gateway.capitalize()} {mode} credentials are missing."}
    if mode == "live" and not b["live_confirmed"]:
        return {"gateway": gateway, "mode": mode, "ready": False, "reason": "Live mode needs the owner's confirmation."}
    return {"gateway": gateway, "mode": mode, "ready": True, "reason": None}


def available() -> bool:
    return settings.get("billing")["enabled"] and gateway_state()["ready"]


def cf_client():
    """The Cashfree client for the current mode (tests replace this)."""
    return cashfree.Cashfree(settings.get("billing")["mode"])


class Razorpay:
    """The few Razorpay API calls used. Replaced by a fake in tests."""

    def _req(self, method: str, path: str, body: dict | None = None) -> dict:
        resp = requests.request(method, f"{API}{path}", auth=(key_id(), _secret()), json=body, timeout=20)
        if resp.status_code >= 400:
            try:
                msg = resp.json().get("error", {}).get("description", "")
            except ValueError:
                msg = ""
            raise RuntimeError(f"Razorpay {resp.status_code}: {msg[:200]}")
        return resp.json()

    def create_order(self, amount: int, currency: str, receipt: str, notes: dict) -> dict:
        return self._req("POST", "/orders", {"amount": amount, "currency": currency, "receipt": receipt, "notes": notes})

    def fetch_payment(self, payment_id: str) -> dict:
        return self._req("GET", f"/payments/{payment_id}")

    def refund(self, payment_id: str, amount: int, notes: dict) -> dict:
        return self._req("POST", f"/payments/{payment_id}/refund", {"amount": amount, "notes": notes})


client = Razorpay()


def checkout_signature_ok(order_id: str, payment_id: str, signature: str) -> bool:
    if not _secret():          # 10H: no key configured means nothing can be verified (as webhook_signature_ok)
        return False
    expected = hmac.new(_secret().encode(), f"{order_id}|{payment_id}".encode(), hashlib.sha256).hexdigest()
    return bool(signature) and hmac.compare_digest(expected, signature)


def webhook_signature_ok(raw: bytes, signature: str) -> bool:
    secret = _webhook_secret()
    if not secret or not signature:
        return False
    expected = hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature)


def _iso(ts):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ts)) if ts else None


def plan_public(p: dict) -> dict:
    # charge_minor = what checkout will really charge (differs from price_minor only when the owner adds GST on
    # top of the plan price), so the pricing page never shows one amount and charges another.
    charge, gst = charge_for(p)
    return {"code": p["code"], "name": p["name"], "description": p["description"], "price_minor": p["price_minor"],
            "charge_minor": charge, "gst_added_percent": gst["rate"] if charge != p["price_minor"] else None,
            "currency": p["currency"], "period_days": p["period_days"], "allowances": json.loads(p["entitlements"])}


@router.get("/plans")
def plans():
    rows = db.all_("SELECT * FROM plans WHERE active = 1 ORDER BY sort, price_minor")
    b = settings.get("billing")
    return {"enabled": available(), "gateway": b["gateway"], "mode": b["mode"],
            "plans": [plan_public(p) for p in rows], "free": settings.get("tiers")["free"],
            "features": {k: v["label"] for k, v in settings.FEATURES.items()}}


def _user(request: Request) -> dict:
    user = request.state.user
    if not user:
        raise HTTPException(status_code=401, detail="Please sign in with Google first.")
    return user


class CheckoutIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    plan: str = Field(min_length=1, max_length=40)
    billing_state: str | None = Field(default=None, pattern=r"^\d{2}$")   # GST place of supply (optional)
    phone: str | None = Field(default=None, pattern=r"^[6-9]\d{9}$")     # Cashfree asks for the buyer's mobile


def charge_for(plan: dict) -> tuple[int, dict]:
    """(amount to charge, GST snapshot). The plan price is what the owner typed; GST is added on top only when
    the owner set prices to exclude GST. The rate comes from the owner's business settings, never assumed."""
    biz = settings.get("business")
    if not biz["gst_enabled"]:
        return plan["price_minor"], {"enabled": False}
    rate = float(biz["gst_rate_percent"])
    amount = plan["price_minor"] if biz["prices_include_gst"] else plan["price_minor"] + round(plan["price_minor"] * rate / 100)
    return amount, {"enabled": True, "rate": rate, "prices_include_gst": biz["prices_include_gst"]}


@router.post("/checkout")
def checkout(req: CheckoutIn, request: Request):
    user = _user(request)
    if not available():
        raise HTTPException(status_code=503, detail="Paid plans aren't available yet.")
    plan = db.one("SELECT * FROM plans WHERE code = ? AND active = 1", (req.plan,))
    if not plan:
        raise HTTPException(status_code=404, detail="This plan isn't available.")
    if req.billing_state and req.billing_state not in settings.STATES:
        raise HTTPException(status_code=422, detail="Unknown state.")
    amount, gst = charge_for(plan)
    if settings.get("billing")["gateway"] == "cashfree":
        return _cashfree_checkout(req, user, plan, amount, gst)
    receipt = "rcpt_" + secrets.token_hex(8)
    try:
        order = client.create_order(amount, plan["currency"], receipt,
                                    {"user_id": str(user["id"]), "plan": plan["code"]})
    except Exception as exc:  # noqa: BLE001
        observability.event("payment_problem", logging.WARNING, kind="order_failed", error=type(exc).__name__)
        metrics.incr("billing", "order_failed")
        raise HTTPException(status_code=502, detail="Payments aren't working right now. Please try again in a minute.")
    if int(order.get("amount", -1)) != amount or order.get("currency") != plan["currency"]:
        raise HTTPException(status_code=502, detail="The payment provider returned an unexpected order.")
    snapshot = {"code": plan["code"], "name": plan["name"], "price_minor": plan["price_minor"],
                "currency": plan["currency"], "period_days": plan["period_days"], "charged_minor": amount, "gst": gst}
    now = time.time()
    with db.tx() as c:
        pid = c.execute("INSERT INTO payments (user_id, plan_id, plan_snapshot, provider, order_id, amount_minor, currency, "
                        "status, created_at, updated_at, billing_state) VALUES (?,?,?,?,?,?,?,'created',?,?,?)",
                        (user["id"], plan["id"], json.dumps(snapshot), "razorpay", order["id"], amount,
                         plan["currency"], now, now, req.billing_state)).lastrowid
        events.record("checkout_started", user_id=user["id"], ref=f"payment:{pid}",
                      props={"plan": plan["code"], "amount_minor": amount, "currency": plan["currency"]},
                      dedupe=f"checkout:{pid}", c=c)
    metrics.incr("billing", "checkout_started")
    return {"gateway": "razorpay", "key_id": key_id(), "order_id": order["id"], "amount": amount, "currency": plan["currency"],
            "name": settings.get("billing")["statement_name"], "description": plan["name"],
            "prefill": {"email": user["email"] or "", "name": user["name"] or ""}}


def _snapshot(plan: dict, amount: int, gst: dict) -> dict:
    return {"code": plan["code"], "name": plan["name"], "price_minor": plan["price_minor"], "currency": plan["currency"],
            "period_days": plan["period_days"], "charged_minor": amount, "gst": gst}


def _cashfree_checkout(req: CheckoutIn, user: dict, plan: dict, amount: int, gst: dict) -> dict:
    if not req.phone:
        raise HTTPException(status_code=422, detail={"code": "phone_needed",
                                                     "message": "Cashfree needs a 10-digit mobile number for the payment."})
    from . import sessions
    order_id = "lnd_" + secrets.token_hex(12)
    base = sessions.app_base()
    try:
        order = cf_client().create_order(
            order_id, amount, plan["currency"],
            {"customer_id": f"u{user['id']}", "customer_email": user["email"] or "", "customer_phone": req.phone,
             "customer_name": (user["name"] or "")[:100]},
            return_url=f"{base}/pricing?cf_order={order_id}", notify_url=f"{base}/api/billing/cashfree/webhook",
            idem=order_id)
    except Exception as exc:  # noqa: BLE001
        observability.event("payment_problem", logging.WARNING, kind="order_failed", error=type(exc).__name__)
        metrics.incr("billing", "order_failed")
        raise HTTPException(status_code=502, detail="Payments aren't working right now. Please try again in a minute.")
    if order.get("order_id") != order_id or round(float(order.get("order_amount", -1)) * 100) != amount \
            or order.get("order_currency") != plan["currency"] or not order.get("payment_session_id"):
        raise HTTPException(status_code=502, detail="The payment provider returned an unexpected order.")
    now = time.time()
    with db.tx() as c:
        pid = c.execute("INSERT INTO payments (user_id, plan_id, plan_snapshot, provider, order_id, amount_minor, currency, "
                        "status, created_at, updated_at, billing_state) VALUES (?,?,?,?,?,?,?,'created',?,?,?)",
                        (user["id"], plan["id"], json.dumps(_snapshot(plan, amount, gst)), "cashfree", order_id, amount,
                         plan["currency"], now, now, req.billing_state)).lastrowid
        events.record("checkout_started", user_id=user["id"], ref=f"payment:{pid}",
                      props={"plan": plan["code"], "amount_minor": amount, "currency": plan["currency"]},
                      dedupe=f"checkout:{pid}", c=c)
    metrics.incr("billing", "checkout_started")
    return {"gateway": "cashfree", "mode": settings.get("billing")["mode"], "order_id": order_id,
            "payment_session_id": order["payment_session_id"], "amount": amount, "currency": plan["currency"]}


def _cashfree_settle(pay: dict, source: str) -> str:
    """Ask Cashfree (never the browser) what happened to this order, and act on it. Returns paid|pending|failed."""
    try:
        order = cf_client().get_order(pay["order_id"])
        payments = cf_client().get_payments(pay["order_id"]) if order.get("order_status") == "PAID" else []
    except Exception as exc:  # noqa: BLE001
        observability.event("payment_problem", logging.WARNING, kind="fetch_failed", payment=pay["id"], error=type(exc).__name__)
        return "pending"
    if order.get("order_id") != pay["order_id"] or round(float(order.get("order_amount", -1)) * 100) != pay["amount_minor"] \
            or order.get("order_currency") != pay["currency"]:
        audit.record("payment_mismatch", target=f"payment:{pay['id']}", details={"source": source})
        return "failed"
    status = order.get("order_status")
    if status == "PAID":
        ok = [p for p in (payments or []) if isinstance(p, dict) and p.get("payment_status") == "SUCCESS"]
        if not ok:
            return "pending"
        activate(pay["order_id"], "cf_" + str(ok[0].get("cf_payment_id", "")), source)
        return "paid"
    if status in ("EXPIRED", "TERMINATED"):
        _mark_failed(pay["order_id"], f"order {status.lower()}")
        return "failed"
    return "pending"


def _mark_failed(order_id: str, reason: str) -> None:
    with db.tx() as c:
        n = c.execute("UPDATE payments SET status = 'failed', failure_reason = ?, updated_at = ? WHERE order_id = ? "
                      "AND status = 'created'", (reason[:200], time.time(), order_id)).rowcount
        if n:
            row = c.execute("SELECT id, user_id FROM payments WHERE order_id = ?", (order_id,)).fetchone()
            events.record("payment_failed", user_id=row["user_id"], ref=f"payment:{row['id']}", dedupe=f"payfail:{row['id']}", c=c)
    if n:
        metrics.incr("billing", "failed")


class CashfreeConfirmIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    order_id: str = Field(pattern=r"^lnd_[0-9a-f]{24}$")


@router.post("/cashfree/confirm")
def cashfree_confirm(req: CashfreeConfirmIn, request: Request):
    """The browser came back from Cashfree's checkout. Its word is not trusted: the server asks Cashfree."""
    user = _user(request)
    pay = db.one("SELECT * FROM payments WHERE order_id = ? AND user_id = ? AND provider = 'cashfree'", (req.order_id, user["id"]))
    if not pay:
        raise HTTPException(status_code=404, detail="This payment wasn't found.")
    if pay["status"] in ("paid", "refunded", "partially_refunded"):
        return {"status": "paid"}
    result = _cashfree_settle(dict(pay), "verify")
    detail = {"pending": "Payment received; we're confirming it with the bank.",
              "failed": "This payment didn't go through. No plan was started."}.get(result)
    return {"status": result, **({"detail": detail} if detail else {})}


@router.post("/cashfree/webhook")
async def cashfree_webhook(request: Request):
    raw = await request.body()
    mode = settings.get("billing")["mode"]
    _, secret = cashfree.creds(mode)
    if not cashfree.signature_ok(raw, request.headers.get("x-webhook-timestamp", ""),
                                 request.headers.get("x-webhook-signature", ""), secret):
        metrics.incr("security", "bad_webhook_signature")
        raise HTTPException(status_code=400, detail="bad signature")
    try:
        event = json.loads(raw)
    except ValueError:
        raise HTTPException(status_code=400, detail="bad body")
    event_id = "cf:" + hashlib.sha256(raw).hexdigest()
    if db.one("SELECT 1 FROM webhook_events WHERE event_id = ?", (event_id,)):
        return {"ok": True, "duplicate": True}
    etype = str(event.get("type", ""))[:60]
    order_id = str(((event.get("data") or {}).get("order") or {}).get("order_id") or "")
    pay = db.one("SELECT * FROM payments WHERE order_id = ? AND provider = 'cashfree'", (order_id,)) if order_id else None
    if pay and pay["status"] == "created":
        if "PAYMENT_SUCCESS" in etype or "PAYMENT_FAILED" in etype or "USER_DROPPED" in etype:
            # The event only says "look again": the outcome always comes from Cashfree's own order API.
            result = _cashfree_settle(dict(pay), "webhook")
            if result == "pending" and ("PAYMENT_FAILED" in etype or "USER_DROPPED" in etype):
                _mark_failed(order_id, "payment failed" if "FAILED" in etype else "payment cancelled")
    with db.tx() as c:
        c.execute("INSERT OR IGNORE INTO webhook_events (event_id, provider, type, received_at) VALUES (?,?,?,?)",
                  (event_id, "cashfree", etype or "unknown", time.time()))
    return {"ok": True}


def activate(order_id: str, payment_id: str, source: str) -> dict | None:
    """Mark the payment paid and start (or queue) the plan. Safe to call any number of times."""
    now = time.time()
    with db.tx() as c:
        pay = c.execute("SELECT * FROM payments WHERE order_id = ?", (order_id,)).fetchone()
        if not pay:
            return None
        if pay["status"] in ("paid", "refunded", "partially_refunded"):
            if payment_id and pay["payment_id"] and payment_id != pay["payment_id"]:
                # a SECOND successful payment for the same order: never a second plan; flag it for a refund
                audit.record("duplicate_payment", target=f"payment:{pay['id']}",
                             details={"source": source, "extra_payment_id": payment_id}, c=c)
                metrics.incr("billing", "duplicate_payment")
                observability.event("payment_problem", logging.WARNING, kind="duplicate_payment", payment=pay["id"])
            return dict(pay)                                    # already done: nothing twice
        snap = json.loads(pay["plan_snapshot"])
        c.execute("UPDATE payments SET status = 'paid', payment_id = ?, paid_at = ?, updated_at = ? WHERE id = ?",
                  (payment_id, now, now, pay["id"]))
        cur = c.execute("SELECT * FROM subscriptions WHERE user_id = ? AND status = 'active' AND ends_at > ? "
                        "ORDER BY ends_at DESC LIMIT 1", (pay["user_id"], now)).fetchone()
        starts = now
        if cur and cur["plan_id"] == pay["plan_id"]:
            starts = cur["ends_at"]                             # same plan again: added after the current one
        elif cur:
            c.execute("UPDATE subscriptions SET status = 'replaced', ends_at = ? WHERE user_id = ? AND status = 'active' "
                      "AND ends_at > ?", (now, pay["user_id"], now))
        sid = c.execute("INSERT INTO subscriptions (user_id, plan_id, payment_id, status, starts_at, ends_at, created_at) "
                        "VALUES (?,?,?,'active',?,?,?)", (pay["user_id"], pay["plan_id"], pay["id"], starts,
                                                          starts + snap["period_days"] * 86400, now)).lastrowid
        user = dict(c.execute("SELECT * FROM users WHERE id = ?", (pay["user_id"],)).fetchone())
        paid = dict(c.execute("SELECT * FROM payments WHERE id = ?", (pay["id"],)).fetchone())
        try:                                                    # a receipt problem must never undo a paid activation
            c.execute("SAVEPOINT invoice")
            invoices.issue(c, paid, user, now)
            c.execute("RELEASE SAVEPOINT invoice")
        except Exception as exc:  # noqa: BLE001
            c.execute("ROLLBACK TO SAVEPOINT invoice")
            c.execute("RELEASE SAVEPOINT invoice")
            observability.event("payment_problem", logging.ERROR, kind="invoice_failed", payment=pay["id"], error=type(exc).__name__)
            metrics.incr("invoice_failed")
            audit.record("invoice_failed", target=f"payment:{pay['id']}", details={"error": type(exc).__name__}, c=c)
        events.record("payment_succeeded", user_id=pay["user_id"], ref=f"payment:{pay['id']}",
                      props={"plan": snap["code"], "amount_minor": pay["amount_minor"], "currency": pay["currency"], "source": source},
                      dedupe=f"paid:{pay['id']}", c=c)
        events.record("subscription_activated", user_id=pay["user_id"], ref=f"sub:{sid}",
                      props={"plan": snap["code"], "days": snap["period_days"]}, dedupe=f"sub_active:{sid}", c=c)
        audit.record("payment_paid", target=f"payment:{pay['id']}",
                     details={"source": source, "amount_minor": pay["amount_minor"], "currency": pay["currency"]}, c=c)
    metrics.incr("billing", "paid")
    metrics.incr("revenue", pay["currency"], 1, pay["amount_minor"])
    return dict(db.one("SELECT * FROM payments WHERE id = ?", (pay["id"],)))


class VerifyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    razorpay_order_id: str = Field(min_length=1, max_length=64)
    razorpay_payment_id: str = Field(min_length=1, max_length=64)
    razorpay_signature: str = Field(min_length=1, max_length=200)


@router.post("/verify")
def verify(req: VerifyIn, request: Request):
    user = _user(request)
    pay = db.one("SELECT * FROM payments WHERE order_id = ? AND user_id = ?", (req.razorpay_order_id, user["id"]))
    if not pay:
        raise HTTPException(status_code=404, detail="This payment wasn't found.")
    if not checkout_signature_ok(req.razorpay_order_id, req.razorpay_payment_id, req.razorpay_signature):
        metrics.incr("security", "bad_payment_signature")
        audit.record("payment_signature_invalid", actor=user["id"], target=f"payment:{pay['id']}", ip=request.state.ip)
        raise HTTPException(status_code=400, detail="This payment couldn't be verified.")
    try:
        p = client.fetch_payment(req.razorpay_payment_id)
    except Exception as exc:  # noqa: BLE001
        observability.event("payment_problem", logging.WARNING, kind="fetch_failed", payment=pay["id"], error=type(exc).__name__)
        return {"status": "pending", "detail": "Payment received; we're confirming it with the bank."}
    if p.get("order_id") != pay["order_id"] or int(p.get("amount", -1)) != pay["amount_minor"] or p.get("currency") != pay["currency"]:
        audit.record("payment_mismatch", actor=user["id"], target=f"payment:{pay['id']}", ip=request.state.ip)
        observability.event("payment_problem", logging.WARNING, kind="mismatch", payment=pay["id"])
        raise HTTPException(status_code=400, detail="This payment doesn't match the order.")
    if p.get("status") != "captured":
        return {"status": "pending", "detail": "Payment received; we're confirming it with the bank."}
    activate(pay["order_id"], req.razorpay_payment_id, "verify")
    return {"status": "paid"}


@router.post("/webhook")
async def webhook(request: Request):
    raw = await request.body()
    if not webhook_signature_ok(raw, request.headers.get("x-razorpay-signature", "")):
        metrics.incr("security", "bad_webhook_signature")
        raise HTTPException(status_code=400, detail="bad signature")
    event = json.loads(raw)
    event_id = request.headers.get("x-razorpay-event-id") or hashlib.sha256(raw).hexdigest()
    etype = str(event.get("event", ""))
    if db.one("SELECT 1 FROM webhook_events WHERE event_id = ?", (event_id,)):
        return {"ok": True, "duplicate": True}
    # Handled first, remembered after: if handling fails Razorpay retries it. Every step is idempotent.
    payload = event.get("payload", {})
    entity = (payload.get("payment") or {}).get("entity") or {}
    if etype in ("payment.captured", "order.paid") and entity.get("order_id"):
        pay = db.one("SELECT * FROM payments WHERE order_id = ?", (entity["order_id"],))
        if pay and int(entity.get("amount", -1)) == pay["amount_minor"] and entity.get("currency") == pay["currency"]:
            activate(entity["order_id"], entity.get("id", ""), "webhook")
    elif etype == "payment.failed" and entity.get("order_id"):
        with db.tx() as c:
            n = c.execute("UPDATE payments SET status = 'failed', failure_reason = ?, updated_at = ? WHERE order_id = ? "
                          "AND status = 'created'", (str(entity.get("error_description") or "")[:200], time.time(),
                                                     entity["order_id"])).rowcount
            if n:
                row = c.execute("SELECT id, user_id FROM payments WHERE order_id = ?", (entity["order_id"],)).fetchone()
                events.record("payment_failed", user_id=row["user_id"], ref=f"payment:{row['id']}",
                              dedupe=f"payfail:{row['id']}", c=c)
        metrics.incr("billing", "failed")
        observability.event("payment_problem", logging.INFO, kind="payment_failed")
    elif etype.startswith("refund."):
        ref = (payload.get("refund") or {}).get("entity") or {}
        if ref.get("id"):
            with db.tx() as c:
                before = c.execute("SELECT r.status, r.amount_minor, r.payment_id FROM refunds r WHERE r.provider_refund_id = ?",
                                   (ref["id"],)).fetchone()
                c.execute("UPDATE refunds SET status = ?, updated_at = ? WHERE provider_refund_id = ?",
                          (str(ref.get("status", "")), time.time(), ref["id"]))
                if before and etype == "refund.failed" and before["status"] != "failed":
                    # The money did not go back: the payment no longer counts it as refunded. The plan is NOT
                    # switched back on automatically; the owner decides (the audit entry tells them).
                    c.execute("UPDATE payments SET refunded_minor = MAX(0, refunded_minor - ?), "
                              "status = CASE WHEN refunded_minor - ? <= 0 THEN 'paid' ELSE 'partially_refunded' END, "
                              "updated_at = ? WHERE id = ?", (before["amount_minor"], before["amount_minor"], time.time(),
                                                              before["payment_id"]))
                    audit.record("refund_failed", target=f"payment:{before['payment_id']}",
                                 details={"amount_minor": before["amount_minor"]}, c=c)
                row = c.execute("SELECT r.id, p.user_id FROM refunds r JOIN payments p ON p.id = r.payment_id "
                                "WHERE r.provider_refund_id = ?", (ref["id"],)).fetchone()
                if row and etype in ("refund.processed", "refund.failed"):
                    name = "refund_completed" if etype == "refund.processed" else "refund_failed"
                    events.record(name, user_id=row["user_id"], ref=f"refund:{row['id']}", dedupe=f"refund_end:{row['id']}", c=c)
    with db.tx() as c:
        c.execute("INSERT OR IGNORE INTO webhook_events (event_id, provider, type, received_at) VALUES (?,?,?,?)",
                  (event_id, "razorpay", etype, time.time()))
    return {"ok": True}


def refund(payment_row_id: int, amount_minor: int | None, reason: str, end_plan: bool, actor: int, ip: str) -> dict:
    pay = db.one("SELECT * FROM payments WHERE id = ?", (payment_row_id,))
    if not pay or pay["status"] not in ("paid", "partially_refunded") or not pay["payment_id"]:
        raise HTTPException(status_code=409, detail="Only a paid payment can be refunded.")
    left = pay["amount_minor"] - pay["refunded_minor"]
    amount = left if amount_minor is None else amount_minor
    if amount <= 0 or amount > left:
        raise HTTPException(status_code=422, detail=f"The refund must be between 1 and {left} (smallest currency unit).")
    # Hold the amount first, under the write lock, so two refunds at the same moment (a double click) can
    # never add up to more than was paid (Phase 3 security review F5). Given back if Razorpay refuses.
    with db.tx() as c:
        held = c.execute("UPDATE payments SET refunded_minor = refunded_minor + ?, updated_at = ? WHERE id = ? "
                         "AND status IN ('paid', 'partially_refunded') AND refunded_minor + ? <= amount_minor",
                         (amount, time.time(), pay["id"], amount)).rowcount
    if not held:
        raise HTTPException(status_code=409, detail="Another refund for this payment was just made. Reload and check what's left.")
    events.record("refund_requested", user_id=pay["user_id"], ref=f"payment:{pay['id']}",
                  props={"amount_minor": amount, "currency": pay["currency"]})
    try:
        if pay["provider"] == "cashfree":
            cr = cf_client().refund(pay["order_id"], "rf_" + secrets.token_hex(10), amount, reason)
            st = str(cr.get("refund_status", "PENDING")).upper()
            r = {"id": cr.get("cf_refund_id") or cr.get("refund_id"), "status": "processed" if st == "SUCCESS" else st.lower()}
        else:
            r = client.refund(pay["payment_id"], amount, {"reason": reason[:200]})
    except Exception as exc:  # noqa: BLE001
        with db.tx() as c:
            c.execute("UPDATE payments SET refunded_minor = MAX(0, refunded_minor - ?), updated_at = ? WHERE id = ?",
                      (amount, time.time(), pay["id"]))
        events.record("refund_failed", user_id=pay["user_id"], ref=f"payment:{pay['id']}")
        observability.event("payment_problem", logging.WARNING, kind="refund_failed", payment=pay["id"], error=type(exc).__name__)
        raise HTTPException(status_code=502, detail=f"The refund failed at {pay['provider'].capitalize()}: {exc}")
    now = time.time()
    with db.tx() as c:
        rid = c.execute("INSERT INTO refunds (payment_id, provider_refund_id, amount_minor, status, reason, created_at, updated_at) "
                        "VALUES (?,?,?,?,?,?,?)", (pay["id"], r.get("id"), amount, str(r.get("status", "pending")), reason, now, now)).lastrowid
        if r.get("status") == "processed":
            events.record("refund_completed", user_id=pay["user_id"], ref=f"refund:{rid}", dedupe=f"refund_end:{rid}",
                          props={"amount_minor": amount, "currency": pay["currency"]}, c=c)
        total = c.execute("SELECT refunded_minor FROM payments WHERE id = ?", (pay["id"],)).fetchone()[0]   # already held
        status = "refunded" if total >= pay["amount_minor"] else "partially_refunded"
        c.execute("UPDATE payments SET status = ?, updated_at = ? WHERE id = ?", (status, now, pay["id"]))
        if status == "refunded" or end_plan:
            c.execute("UPDATE subscriptions SET status = 'refunded', ends_at = MIN(ends_at, ?) WHERE payment_id = ?",
                      (now, pay["id"]))
        audit.record("payment_refunded", actor=actor, target=f"payment:{pay['id']}",
                     details={"amount_minor": amount, "currency": pay["currency"], "reason": reason, "end_plan": end_plan},
                     ip=ip, c=c)
    metrics.incr("revenue_refunded", pay["currency"], 1, amount)
    return db.one("SELECT * FROM payments WHERE id = ?", (pay["id"],))
