"""Payments (Razorpay faked, signatures real) and the owner's admin actions."""
import json
import time
import uuid

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.saas import db, entitlements, settings
from tests.saas_helpers import (client_for, make_plan, new_user, reset_settings, set_allowance, signature,
                                use_fake_razorpay, webhook_sig)


@pytest.fixture(autouse=True)
def fresh():
    reset_settings()
    yield


@pytest.fixture
def owner(monkeypatch):
    o = new_user()
    monkeypatch.setenv("OWNER_GOOGLE_SUB", o["google_sub"])
    return o


def buy(c, fake, plan):
    r = c.post("/billing/checkout", json={"plan": plan["code"]})
    assert r.status_code == 200, r.text
    order = r.json()
    return order, fake.pay(order["order_id"])


def subs_of(uid):
    return db.all_("SELECT * FROM subscriptions WHERE user_id=?", (uid,))


# --------------------------------------------------------------------------- #
# Payments
# --------------------------------------------------------------------------- #
def test_checkout_needs_sign_in_and_takes_the_price_from_the_server(monkeypatch):
    fake = use_fake_razorpay(monkeypatch)
    plan = make_plan(price=49900)
    assert TestClient(app).post("/billing/checkout", json={"plan": plan["code"]}).status_code in (401, 403)
    c = client_for(new_user())
    assert c.post("/billing/checkout", json={"plan": plan["code"], "amount": 1}).status_code == 422   # no client price
    order = c.post("/billing/checkout", json={"plan": plan["code"]}).json()
    assert order["amount"] == 49900 and fake.orders[order["order_id"]]["amount"] == 49900


def test_checkout_refused_while_billing_is_off(monkeypatch):
    use_fake_razorpay(monkeypatch)
    settings.put("billing", {**settings.get("billing"), "enabled": False}, None)
    assert client_for(new_user()).post("/billing/checkout", json={"plan": make_plan()["code"]}).status_code == 503


def test_valid_payment_starts_the_plan_once(monkeypatch):
    fake = use_fake_razorpay(monkeypatch)
    plan = make_plan(days=30)
    u = new_user()
    c = client_for(u)
    order, pid = buy(c, fake, plan)
    body = {"razorpay_order_id": order["order_id"], "razorpay_payment_id": pid,
            "razorpay_signature": signature(order["order_id"], pid)}
    assert c.post("/billing/verify", json=body).json()["status"] == "paid"
    assert c.post("/billing/verify", json=body).json()["status"] == "paid"      # repeated: no second plan
    s = subs_of(u["id"])
    assert len(s) == 1 and abs((s[0]["ends_at"] - s[0]["starts_at"]) - 30 * 86400) < 1
    assert c.get("/me/usage").json()["plan"]["code"] == plan["code"]


def test_forged_signature_does_not_activate(monkeypatch):
    fake = use_fake_razorpay(monkeypatch)
    u = new_user()
    c = client_for(u)
    order, pid = buy(c, fake, make_plan())
    r = c.post("/billing/verify", json={"razorpay_order_id": order["order_id"], "razorpay_payment_id": pid,
                                        "razorpay_signature": signature(order["order_id"], pid, secret="guessed")})
    assert r.status_code == 400 and subs_of(u["id"]) == []


def test_payment_for_a_different_amount_does_not_activate(monkeypatch):
    fake = use_fake_razorpay(monkeypatch)
    u = new_user()
    c = client_for(u)
    order = c.post("/billing/checkout", json={"plan": make_plan(price=99900)["code"]}).json()
    pid = fake.pay(order["order_id"], amount=100)
    r = c.post("/billing/verify", json={"razorpay_order_id": order["order_id"], "razorpay_payment_id": pid,
                                        "razorpay_signature": signature(order["order_id"], pid)})
    assert r.status_code == 400 and subs_of(u["id"]) == []


def test_authorized_but_not_captured_stays_pending(monkeypatch):
    fake = use_fake_razorpay(monkeypatch)
    u = new_user()
    c = client_for(u)
    order = c.post("/billing/checkout", json={"plan": make_plan()["code"]}).json()
    pid = fake.pay(order["order_id"], status="authorized")
    r = c.post("/billing/verify", json={"razorpay_order_id": order["order_id"], "razorpay_payment_id": pid,
                                        "razorpay_signature": signature(order["order_id"], pid)})
    assert r.json()["status"] == "pending" and subs_of(u["id"]) == []


def test_one_user_cannot_verify_another_users_order(monkeypatch):
    fake = use_fake_razorpay(monkeypatch)
    a, b = new_user(), new_user()
    order, pid = buy(client_for(a), fake, make_plan())
    r = client_for(b).post("/billing/verify", json={"razorpay_order_id": order["order_id"], "razorpay_payment_id": pid,
                                                    "razorpay_signature": signature(order["order_id"], pid)})
    assert r.status_code == 404 and subs_of(b["id"]) == [] and subs_of(a["id"]) == []


def test_billing_history_is_private(monkeypatch):
    fake = use_fake_razorpay(monkeypatch)
    a, b = new_user(), new_user()
    ca = client_for(a)
    order, pid = buy(ca, fake, make_plan())
    ca.post("/billing/verify", json={"razorpay_order_id": order["order_id"], "razorpay_payment_id": pid,
                                     "razorpay_signature": signature(order["order_id"], pid)})
    assert len(ca.get("/me/billing").json()["payments"]) == 1
    assert client_for(b).get("/me/billing").json() == {"subscriptions": [], "payments": []}
    assert TestClient(app).get("/me/billing").status_code == 401


def _event(order_id, pid, amount, etype="payment.captured"):
    return json.dumps({"event": etype, "payload": {"payment": {"entity": {
        "id": pid, "order_id": order_id, "amount": amount, "currency": "INR"}}}}).encode()


def test_webhook_needs_a_valid_signature_and_is_idempotent(monkeypatch):
    fake = use_fake_razorpay(monkeypatch)
    u = new_user()
    order, pid = buy(client_for(u), fake, make_plan(price=19900))
    raw = _event(order["order_id"], pid, 19900)
    g = TestClient(app)
    assert g.post("/billing/webhook", content=raw, headers={"x-razorpay-signature": "bad"}).status_code == 400
    assert subs_of(u["id"]) == []
    h = {"x-razorpay-signature": webhook_sig(raw), "x-razorpay-event-id": f"evt_{uuid.uuid4().hex}"}
    assert g.post("/billing/webhook", content=raw, headers=h).status_code == 200
    assert g.post("/billing/webhook", content=raw, headers=h).json().get("duplicate") is True
    h2 = {**h, "x-razorpay-event-id": f"evt_{uuid.uuid4().hex}"}         # Razorpay resends as a new event
    assert g.post("/billing/webhook", content=raw, headers=h2).status_code == 200
    assert len(subs_of(u["id"])) == 1


def test_webhook_and_checkout_verify_together_make_one_plan(monkeypatch):
    fake = use_fake_razorpay(monkeypatch)
    u = new_user()
    c = client_for(u)
    order, pid = buy(c, fake, make_plan(price=19900))
    raw = _event(order["order_id"], pid, 19900)
    TestClient(app).post("/billing/webhook", content=raw, headers={"x-razorpay-signature": webhook_sig(raw)})
    c.post("/billing/verify", json={"razorpay_order_id": order["order_id"], "razorpay_payment_id": pid,
                                    "razorpay_signature": signature(order["order_id"], pid)})
    assert len(subs_of(u["id"])) == 1
    assert db.one("SELECT status FROM payments WHERE order_id=?", (order["order_id"],))["status"] == "paid"


def test_buying_the_same_plan_again_extends_it(monkeypatch):
    fake = use_fake_razorpay(monkeypatch)
    plan = make_plan(days=30)
    u = new_user()
    c = client_for(u)
    for _ in range(2):
        order, pid = buy(c, fake, plan)
        c.post("/billing/verify", json={"razorpay_order_id": order["order_id"], "razorpay_payment_id": pid,
                                        "razorpay_signature": signature(order["order_id"], pid)})
    s = sorted(subs_of(u["id"]), key=lambda x: x["starts_at"])
    assert len(s) == 2 and abs(s[1]["starts_at"] - s[0]["ends_at"]) < 1


def test_failed_payment_webhook(monkeypatch):
    fake = use_fake_razorpay(monkeypatch)
    u = new_user()
    order, pid = buy(client_for(u), fake, make_plan())
    raw = _event(order["order_id"], pid, 19900, "payment.failed")
    TestClient(app).post("/billing/webhook", content=raw, headers={"x-razorpay-signature": webhook_sig(raw)})
    assert db.one("SELECT status FROM payments WHERE order_id=?", (order["order_id"],))["status"] == "failed"
    assert subs_of(u["id"]) == []


# --------------------------------------------------------------------------- #
# Admin actions
# --------------------------------------------------------------------------- #
def _paid(monkeypatch, user, price=19900):
    fake = use_fake_razorpay(monkeypatch)
    c = client_for(user)
    order, pid = buy(c, fake, make_plan(price=price))
    c.post("/billing/verify", json={"razorpay_order_id": order["order_id"], "razorpay_payment_id": pid,
                                    "razorpay_signature": signature(order["order_id"], pid)})
    return fake, db.one("SELECT * FROM payments WHERE order_id=?", (order["order_id"],))


def test_full_refund_ends_the_plan(monkeypatch, owner):
    u = new_user()
    fake, pay = _paid(monkeypatch, u)
    a = client_for(owner, admin=True)
    assert a.post(f"/admin/payments/{pay['id']}/refund", json={"reason": "x"}).status_code == 422   # reason too short
    assert a.post(f"/admin/payments/{pay['id']}/refund", json={"amount_minor": 99999999, "reason": "too much"}).status_code == 422
    r = a.post(f"/admin/payments/{pay['id']}/refund", json={"reason": "customer asked", "end_plan": True})
    assert r.status_code == 200 and r.json()["payment"]["status"] == "refunded"
    assert fake.refunds[0]["amount"] == 19900
    assert entitlements.active_subscription(u["id"]) is None
    assert a.post(f"/admin/payments/{pay['id']}/refund", json={"reason": "again please"}).status_code == 409
    assert db.one("SELECT 1 FROM audit_log WHERE action='payment_refunded' AND target=?", (f"payment:{pay['id']}",))


def test_partial_refund_can_keep_the_plan(monkeypatch, owner):
    u = new_user()
    _, pay = _paid(monkeypatch, u, price=20000)
    a = client_for(owner, admin=True)
    r = a.post(f"/admin/payments/{pay['id']}/refund", json={"amount_minor": 5000, "reason": "goodwill", "end_plan": False})
    assert r.json()["payment"]["status"] == "partially_refunded" and r.json()["payment"]["refunded_minor"] == 5000
    assert entitlements.active_subscription(u["id"]) is not None


def test_suspend_and_reactivate(owner):
    u = new_user()
    uc = client_for(u)
    a = client_for(owner, admin=True)
    assert a.post(f"/admin/users/{u['id']}/suspend", json={"reason": "abuse"}).status_code == 200
    assert uc.get("/auth/me").json()["user"] is None                         # sessions ended at once
    assert a.post(f"/admin/users/{owner['id']}/suspend", json={}).status_code == 409   # never the owner
    assert a.post(f"/admin/users/{u['id']}/reactivate").status_code == 200
    actions = [r["action"] for r in db.all_("SELECT action FROM audit_log WHERE target=?", (f"user:{u['id']}",))]
    assert "user_suspended" in actions and "user_reactivated" in actions


def test_settings_are_validated_and_audited(owner):
    a = client_for(owner, admin=True)
    tiers = settings.get("tiers")
    bad = json.loads(json.dumps(tiers))
    bad["free"]["optimization"]["limit"] = -3
    assert a.put("/admin/settings/tiers", json=bad).status_code == 422
    bad = json.loads(json.dumps(tiers))
    bad["free"]["made_up"] = {"enabled": True, "limit": 1, "period": "day"}
    assert a.put("/admin/settings/tiers", json=bad).status_code == 422
    good = json.loads(json.dumps(tiers))
    good["free"]["optimization"] = {"enabled": True, "limit": 10, "period": "custom", "custom_days": 14}
    r = a.put("/admin/settings/tiers", json=good)
    assert r.status_code == 200 and settings.get("tiers")["free"]["optimization"]["limit"] == 10
    entry = db.one("SELECT details FROM audit_log WHERE action='settings_tiers_changed' ORDER BY id DESC LIMIT 1")
    assert json.loads(entry["details"])["free.optimization.limit"] == [3, 10]
    assert a.put("/admin/settings/nope", json={}).status_code == 404


def test_plans_crud_and_price_changes_only_affect_new_purchases(monkeypatch, owner):
    fake = use_fake_razorpay(monkeypatch)
    a = client_for(owner, admin=True)
    body = {"code": f"pro-{uuid.uuid4().hex[:5]}", "name": "Pro", "price_minor": 19900, "currency": "INR", "period_days": 30,
            "active": True, "allowances": {"optimization": {"enabled": True, "limit": 40, "period": "term"}}}
    r = a.post("/admin/plans", json=body)
    assert r.status_code == 200, r.text
    pid = r.json()["id"]
    assert a.post("/admin/plans", json=body).status_code == 409
    u = new_user()
    c = client_for(u)
    order, pay = buy(c, fake, {"code": body["code"]})
    c.post("/billing/verify", json={"razorpay_order_id": order["order_id"], "razorpay_payment_id": pay,
                                    "razorpay_signature": signature(order["order_id"], pay)})
    assert a.put(f"/admin/plans/{pid}", json={**body, "price_minor": 29900}).status_code == 200
    old = db.one("SELECT amount_minor, plan_snapshot FROM payments WHERE order_id=?", (order["order_id"],))
    assert old["amount_minor"] == 19900 and json.loads(old["plan_snapshot"])["price_minor"] == 19900
    assert c.post("/billing/checkout", json={"plan": body["code"]}).json()["amount"] == 29900
    assert a.put(f"/admin/plans/{pid}", json={**body, "code": "renamed"}).status_code == 422
    assert a.post("/admin/plans", json={**body, "code": "x-bad", "price_minor": 0}).status_code == 422


def test_grant_cancel_and_waive(owner):
    plan = make_plan(allowances={"export_pdf": {"enabled": True, "limit": 9, "period": "term", "custom_days": None}})
    u = new_user()
    a = client_for(owner, admin=True)
    assert a.post(f"/admin/users/{u['id']}/grant", json={"plan": plan["code"], "days": 7, "note": "tester"}).status_code == 200
    sub = entitlements.active_subscription(u["id"])
    assert sub and sub["granted_by"] == owner["id"]
    assert a.post(f"/admin/subscriptions/{sub['id']}/cancel", json={"reason": "done"}).status_code == 200
    assert entitlements.active_subscription(u["id"]) is None
    set_allowance("free", "export_pdf", 1)
    uc = client_for(u)
    uc.post("/v2/exports/pdf")
    assert uc.post("/v2/exports/pdf").status_code == 402
    assert a.post(f"/admin/users/{u['id']}/usage/waive", json={"feature": "export_pdf"}).json()["waived"] == 1
    assert uc.post("/v2/exports/pdf").status_code == 200


def test_dashboards_answer_and_hold_no_resume_text(owner):
    u = new_user()
    set_allowance("free", "ats_analysis", None)
    secret_line = "Kavya Raman built the Zebra-Unicorn ledger"
    client_for(u).post("/score", json={"resume_text": secret_line + " Python SQL " * 20, "use_llm": False})
    a = client_for(owner, admin=True)
    for path in ("/admin/overview", "/admin/users", f"/admin/users/{u['id']}", "/admin/analytics", "/admin/ops",
                 "/admin/audit", "/admin/settings", "/admin/plans", "/admin/payments", "/admin/subscriptions", "/admin/refunds"):
        r = a.get(path)
        assert r.status_code == 200, (path, r.text)
        assert "Zebra-Unicorn" not in r.text
    assert a.get("/admin/users", params={"q": u["email"]}).json()["total"] == 1
    assert a.get("/admin/users", params={"q": "%"}).status_code == 200            # LIKE wildcards escaped
    ops = a.get("/admin/ops").json()
    assert "ats_analysis" in ops["http"]
    import os
    for path in (db.path(), db.path() + "-wal"):                               # nothing in the database files either
        if os.path.exists(path):
            with open(path, "rb") as f:
                assert b"Zebra-Unicorn" not in f.read()


def test_admin_writes_need_csrf(owner):
    a = client_for(owner, admin=True)
    del a.headers["X-CSRF-Token"]
    assert a.put("/admin/settings/maintenance", json={"enabled": True, "message": "x"}).status_code == 403
    assert settings.get("maintenance")["enabled"] is False
