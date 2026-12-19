"""Helpers for the SaaS tests: users and sessions without going through Google, a fake Razorpay."""
import hashlib
import hmac
import itertools
import json
import secrets
import time
import uuid

from fastapi.testclient import TestClient

from app.main import app
from app.saas import billing, db, google, sessions, settings

_n = itertools.count(1)


def reset_settings() -> None:
    with db.tx() as c:
        c.execute("DELETE FROM settings WHERE key != 'owner_sub'")
    settings.clear_cache()
    for key in ("ai", "rate_limits"):
        for fn in settings._listeners:
            fn(key, settings.get(key))


def new_user(email: str | None = None, sub: str | None = None) -> dict:
    sub = sub or f"sub-{uuid.uuid4().hex}"
    claims = {"sub": sub, "email": email or f"user{next(_n)}-{sub[-6:]}@example.com", "email_verified": True,
              "name": "Test Person", "picture": None}
    user, err = google.upsert_user(claims, "127.0.0.1")
    assert err is None, err
    return user


def client_for(user: dict | None = None, admin: bool = False) -> TestClient:
    c = TestClient(app)
    if user:
        token, _ = sessions.create(user["id"], "user", "127.0.0.1", "pytest")
        csrf = secrets.token_urlsafe(16)
        c.cookies.set(sessions.USER_COOKIE, token)
        c.cookies.set(sessions.CSRF_COOKIE, csrf)
        c.headers["X-CSRF-Token"] = csrf
        if admin:
            atoken, _ = sessions.create(user["id"], "admin", "127.0.0.1", "pytest")
            c.cookies.set(sessions.ADMIN_COOKIE, atoken)
    return c


def set_allowance(tier: str, feature: str, limit, period: str = "month", enabled: bool = True, custom_days=None) -> None:
    tiers = settings.get("tiers")
    tiers = json.loads(json.dumps(tiers))
    tiers[tier][feature] = {"enabled": enabled, "limit": limit, "period": period, "custom_days": custom_days}
    settings.put("tiers", tiers, None)


def make_plan(code: str | None = None, price: int = 19900, days: int = 30, allowances: dict | None = None) -> dict:
    code = code or f"pro-{uuid.uuid4().hex[:6]}"
    now = time.time()
    with db.tx() as c:
        c.execute("INSERT INTO plans (code, name, description, price_minor, currency, period_days, active, sort, entitlements, "
                  "created_at, updated_at) VALUES (?,?,?,?,?,?,1,0,?,?,?)",
                  (code, f"Plan {code}", "", price, "INR", days,
                   json.dumps(allowances or {"optimization": {"enabled": True, "limit": 50, "period": "term", "custom_days": None}}),
                   now, now))
    return db.one("SELECT * FROM plans WHERE code = ?", (code,))


class FakeRazorpay:
    """Stands in for Razorpay's API. `payments` holds what fetch_payment returns."""

    def __init__(self):
        self.orders, self.payments, self.refunds = {}, {}, []

    def create_order(self, amount, currency, receipt, notes):
        oid = f"order_{uuid.uuid4().hex[:14]}"
        self.orders[oid] = {"id": oid, "amount": amount, "currency": currency}
        return self.orders[oid]

    def pay(self, order_id, status="captured", amount=None):
        pid = f"pay_{uuid.uuid4().hex[:14]}"
        o = self.orders[order_id]
        self.payments[pid] = {"id": pid, "order_id": order_id, "amount": amount or o["amount"], "currency": o["currency"],
                              "status": status}
        return pid

    def fetch_payment(self, payment_id):
        return self.payments[payment_id]

    def refund(self, payment_id, amount, notes):
        r = {"id": f"rfnd_{uuid.uuid4().hex[:10]}", "amount": amount, "status": "processed"}
        self.refunds.append(r)
        return r


KEY_SECRET, WEBHOOK_SECRET = "test_key_secret", "test_webhook_secret"


def signature(order_id: str, payment_id: str, secret: str = KEY_SECRET) -> str:
    return hmac.new(secret.encode(), f"{order_id}|{payment_id}".encode(), hashlib.sha256).hexdigest()


def webhook_sig(raw: bytes, secret: str = WEBHOOK_SECRET) -> str:
    return hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()


def use_fake_razorpay(monkeypatch) -> FakeRazorpay:
    fake = FakeRazorpay()
    monkeypatch.setattr(billing, "client", fake)
    monkeypatch.setenv("RAZORPAY_KEY_ID", "rzp_test_123")
    monkeypatch.setenv("RAZORPAY_KEY_SECRET", KEY_SECRET)
    monkeypatch.setenv("RAZORPAY_WEBHOOK_SECRET", WEBHOOK_SECRET)
    billing_cfg = settings.get("billing")
    settings.put("billing", {**billing_cfg, "enabled": True}, None)
    return fake


def pay_through_fake(c: TestClient, fake: FakeRazorpay, plan_code: str, state: str | None = None) -> tuple[dict, str]:
    """Checkout -> fake Razorpay payment -> verify, as the browser would. Returns (order, payment_id)."""
    body = {"plan": plan_code, **({"billing_state": state} if state else {})}
    r = c.post("/billing/checkout", json=body)
    assert r.status_code == 200, r.text
    order = r.json()
    pid = fake.pay(order["order_id"])
    v = c.post("/billing/verify", json={"razorpay_order_id": order["order_id"], "razorpay_payment_id": pid,
                                        "razorpay_signature": signature(order["order_id"], pid)})
    assert v.json()["status"] == "paid", v.text
    return order, pid
