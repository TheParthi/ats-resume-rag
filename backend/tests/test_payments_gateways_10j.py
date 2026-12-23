"""10J: gateway choice (Razorpay / Cashfree), test/live separation, Cashfree checkout, confirm, webhook, refund.
Cashfree's API is faked; nothing leaves this machine and no money moves."""
import base64
import hashlib
import hmac
import json
import time
import uuid

import pytest

from app.saas import billing, cashfree, db, settings
from tests.saas_helpers import client_for, make_plan, new_user, reset_settings, use_fake_razorpay

CF_SECRET = "cfsk_TEST_secret_value_0001"


class FakeCashfree:
    def __init__(self):
        self.orders, self.payments, self.refunds = {}, {}, []

    def create_order(self, order_id, amount_minor, currency, customer, return_url, notify_url, idem):
        assert customer["customer_phone"] and return_url.endswith(order_id) and idem == order_id
        self.orders[order_id] = {"order_id": order_id, "order_amount": amount_minor / 100, "order_currency": currency,
                                 "order_status": "ACTIVE", "payment_session_id": "session_" + uuid.uuid4().hex}
        return dict(self.orders[order_id])

    def pay(self, order_id, ok=True):
        self.orders[order_id]["order_status"] = "PAID" if ok else "ACTIVE"
        self.payments[order_id] = [{"cf_payment_id": uuid.uuid4().int % 10**12, "payment_status": "SUCCESS" if ok else "FAILED"}]

    def get_order(self, order_id):
        return dict(self.orders[order_id])

    def get_payments(self, order_id):
        return list(self.payments.get(order_id, []))

    def refund(self, order_id, refund_id, amount_minor, note):
        self.refunds.append((order_id, refund_id, amount_minor))
        return {"cf_refund_id": "cfr_" + refund_id, "refund_status": "SUCCESS"}


@pytest.fixture
def cf(monkeypatch):
    reset_settings()
    fake = FakeCashfree()
    monkeypatch.setattr(billing, "cf_client", lambda: fake)
    monkeypatch.setenv("CASHFREE_TEST_APP_ID", "TEST_app_id_0001")
    monkeypatch.setenv("CASHFREE_TEST_SECRET_KEY", CF_SECRET)
    for k in ("CASHFREE_LIVE_APP_ID", "CASHFREE_LIVE_SECRET_KEY"):
        monkeypatch.delenv(k, raising=False)
    settings.put("billing", {**settings.get("billing"), "enabled": True, "gateway": "cashfree", "mode": "test"}, None)
    return fake


def _sig(raw: bytes, ts: str, secret: str = CF_SECRET) -> str:
    return base64.b64encode(hmac.new(secret.encode(), ts.encode() + raw, hashlib.sha256).digest()).decode()


def _checkout(c, plan):
    r = c.post("/billing/checkout", json={"plan": plan["code"], "phone": "9876543210"})
    assert r.status_code == 200, r.text
    return r.json()


def _subs(uid):
    return db.all_("SELECT * FROM subscriptions WHERE user_id = ? AND status = 'active'", (uid,))


def test_without_any_gateway_credentials_checkout_is_unavailable(monkeypatch):
    reset_settings()
    for k in ("RAZORPAY_KEY_ID", "RAZORPAY_KEY_SECRET", "CASHFREE_TEST_APP_ID", "CASHFREE_TEST_SECRET_KEY"):
        monkeypatch.delenv(k, raising=False)
    settings.put("billing", {**settings.get("billing"), "enabled": True}, None)
    plan = make_plan()
    c = client_for(new_user())
    assert c.get("/billing/plans").json()["enabled"] is False
    assert c.post("/billing/checkout", json={"plan": plan["code"]}).status_code == 503
    assert billing.gateway_state()["ready"] is False


def test_cashfree_checkout_needs_a_phone_and_returns_a_session(cf):
    plan = make_plan()
    c = client_for(new_user())
    r = c.post("/billing/checkout", json={"plan": plan["code"]})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "phone_needed"
    o = _checkout(c, plan)
    assert o["gateway"] == "cashfree" and o["mode"] == "test" and o["payment_session_id"].startswith("session_")
    row = db.one("SELECT * FROM payments WHERE order_id = ?", (o["order_id"],))
    assert row["provider"] == "cashfree" and row["status"] == "created" and row["amount_minor"] == plan["price_minor"]


def test_the_browser_cannot_activate_a_plan_by_itself(cf):
    plan = make_plan()
    u = new_user()
    c = client_for(u)
    o = _checkout(c, plan)
    r = c.post("/billing/cashfree/confirm", json={"order_id": o["order_id"]})     # not paid at Cashfree yet
    assert r.json()["status"] == "pending" and _subs(u["id"]) == []
    cf.pay(o["order_id"])
    assert c.post("/billing/cashfree/confirm", json={"order_id": o["order_id"]}).json()["status"] == "paid"
    assert len(_subs(u["id"])) == 1
    assert c.post("/billing/cashfree/confirm", json={"order_id": o["order_id"]}).json()["status"] == "paid"
    assert len(_subs(u["id"])) == 1                                              # idempotent


def test_another_user_cannot_confirm_my_order(cf):
    plan = make_plan()
    c = client_for(new_user())
    o = _checkout(c, plan)
    cf.pay(o["order_id"])
    assert client_for(new_user()).post("/billing/cashfree/confirm", json={"order_id": o["order_id"]}).status_code == 404


def test_amount_mismatch_never_activates(cf):
    plan = make_plan()
    u = new_user()
    c = client_for(u)
    o = _checkout(c, plan)
    cf.pay(o["order_id"])
    cf.orders[o["order_id"]]["order_amount"] = 1.0                                # underpaid
    assert c.post("/billing/cashfree/confirm", json={"order_id": o["order_id"]}).json()["status"] == "failed"
    assert _subs(u["id"]) == []


def test_expired_order_is_marked_failed(cf):
    plan = make_plan()
    c = client_for(new_user())
    o = _checkout(c, plan)
    cf.orders[o["order_id"]]["order_status"] = "EXPIRED"
    assert c.post("/billing/cashfree/confirm", json={"order_id": o["order_id"]}).json()["status"] == "failed"
    assert db.scalar("SELECT status FROM payments WHERE order_id = ?", (o["order_id"],)) == "failed"


def test_webhook_signature_is_required_and_outcome_comes_from_the_api(cf):
    plan = make_plan()
    u = new_user()
    o = _checkout(client_for(u), plan)
    raw = json.dumps({"type": "PAYMENT_SUCCESS_WEBHOOK", "data": {"order": {"order_id": o["order_id"]},
                                                                  "payment": {"payment_status": "SUCCESS"}}}).encode()
    ts = str(int(time.time() * 1000))
    anon = client_for(None)
    assert anon.post("/billing/cashfree/webhook", content=raw, headers={"x-webhook-timestamp": ts,
                                                                       "x-webhook-signature": "forged"}).status_code == 400
    assert anon.post("/billing/cashfree/webhook", content=raw, headers={"x-webhook-timestamp": ts,
                     "x-webhook-signature": _sig(raw, ts, "wrong")}).status_code == 400
    # correctly signed, but Cashfree's API says the order isn't paid: no plan
    r = anon.post("/billing/cashfree/webhook", content=raw, headers={"x-webhook-timestamp": ts, "x-webhook-signature": _sig(raw, ts)})
    assert r.status_code == 200 and _subs(u["id"]) == []
    cf.pay(o["order_id"])
    raw2 = raw + b" "
    r = anon.post("/billing/cashfree/webhook", content=raw2, headers={"x-webhook-timestamp": ts, "x-webhook-signature": _sig(raw2, ts)})
    assert r.status_code == 200 and len(_subs(u["id"])) == 1
    again = anon.post("/billing/cashfree/webhook", content=raw2, headers={"x-webhook-timestamp": ts, "x-webhook-signature": _sig(raw2, ts)})
    assert again.json().get("duplicate") is True and len(_subs(u["id"])) == 1


def test_old_webhook_timestamps_are_refused():
    raw, old = b"{}", str(int((time.time() - 3600) * 1000))
    assert cashfree.signature_ok(raw, old, _sig(raw, old), CF_SECRET) is False
    now = str(int(time.time() * 1000))
    assert cashfree.signature_ok(raw, now, _sig(raw, now), CF_SECRET) is True
    assert cashfree.signature_ok(raw, now, _sig(raw, now), "") is False


def test_failed_payment_webhook_marks_the_payment_failed(cf):
    plan = make_plan()
    o = _checkout(client_for(new_user()), plan)
    raw = json.dumps({"type": "PAYMENT_FAILED_WEBHOOK", "data": {"order": {"order_id": o["order_id"]}}}).encode()
    ts = str(int(time.time() * 1000))
    client_for(None).post("/billing/cashfree/webhook", content=raw, headers={"x-webhook-timestamp": ts, "x-webhook-signature": _sig(raw, ts)})
    assert db.scalar("SELECT status FROM payments WHERE order_id = ?", (o["order_id"],)) == "failed"


def test_refund_goes_through_cashfree(cf, monkeypatch):
    plan = make_plan()
    u = new_user()
    c = client_for(u)
    o = _checkout(c, plan)
    cf.pay(o["order_id"])
    c.post("/billing/cashfree/confirm", json={"order_id": o["order_id"]})
    pid = db.scalar("SELECT id FROM payments WHERE order_id = ?", (o["order_id"],))
    billing.refund(pid, None, "test refund", True, actor=1, ip="127.0.0.1")
    assert cf.refunds[0][0] == o["order_id"] and cf.refunds[0][2] == plan["price_minor"]
    assert db.scalar("SELECT status FROM payments WHERE id = ?", (pid,)) == "refunded"


def test_test_and_live_are_never_mixed(monkeypatch):
    reset_settings()
    use_fake_razorpay(monkeypatch)                         # sets rzp_test_ key
    assert billing.gateway_state()["ready"] is True
    settings.put("billing", {**settings.get("billing"), "mode": "live"}, None)
    st = billing.gateway_state()
    assert st["ready"] is False and "rzp_live_" in st["reason"]
    monkeypatch.setenv("RAZORPAY_KEY_ID", "rzp_live_123")
    assert billing.gateway_state()["reason"] == "Live mode needs the owner's confirmation."
    settings.put("billing", {**settings.get("billing"), "mode": "test"}, None)
    assert billing.gateway_state()["ready"] is False        # a live key in test mode is refused too
    monkeypatch.setenv("CASHFREE_LIVE_APP_ID", "live_app")
    monkeypatch.setenv("CASHFREE_LIVE_SECRET_KEY", "live_secret_value")
    monkeypatch.delenv("CASHFREE_TEST_APP_ID", raising=False)
    settings.put("billing", {**settings.get("billing"), "gateway": "cashfree", "mode": "test"}, None)
    assert billing.gateway_state()["ready"] is False         # live Cashfree keys don't count in test mode


def test_admin_gateway_view_has_no_secrets():
    from app.saas import admin, billing  # noqa: F401
    out = admin.billing_gateways()
    assert set(out["gateways"]) == {"razorpay", "cashfree"}
    assert all(set(v) == {"gateway", "mode", "ready", "reason"} for v in out["gateways"].values())
    assert out["mode"] in ("test", "live")
