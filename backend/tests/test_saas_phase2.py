"""Phase 2: owner-managed API keys, guest identity, analytics events, receipts/GST invoices, the full customer
journey, and reliability checks. Google and Razorpay are faked (no network, no real money); AI is not called."""
import json
import logging
import os
import time
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient

from app import optimize
from app.main import app
from app.saas import db, entitlements, events, google, integrations, invoices, keys, sessions, settings
from tests import resume_files as rf
from tests.saas_helpers import (client_for, make_plan, new_user, reset_settings, set_allowance, signature,
                                use_fake_razorpay, webhook_sig)


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    reset_settings()
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "cid.apps.googleusercontent.com")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "csecret")
    monkeypatch.setenv("OAUTH_REDIRECT_URI", "http://testserver/auth/google/callback")
    monkeypatch.setenv("APP_BASE_URL", "http://localhost:5174")
    yield


@pytest.fixture
def owner(monkeypatch):
    o = new_user()
    monkeypatch.setenv("OWNER_GOOGLE_SUB", o["google_sub"])
    return o


def ev(name, **where):
    q = "SELECT COUNT(*) FROM analytics_events WHERE name = ?"
    args = [name]
    for k, v in where.items():
        q += f" AND {k} = ?"
        args.append(v)
    return db.scalar(q, tuple(args))


def pay_through(c, fake, plan_code, state=None):
    body = {"plan": plan_code, **({"billing_state": state} if state else {})}
    order = c.post("/billing/checkout", json=body)
    assert order.status_code == 200, order.text
    order = order.json()
    pid = fake.pay(order["order_id"])
    r = c.post("/billing/verify", json={"razorpay_order_id": order["order_id"], "razorpay_payment_id": pid,
                                        "razorpay_signature": signature(order["order_id"], pid)})
    assert r.json()["status"] == "paid"
    return order, pid


# --------------------------------------------------------------------------- #
# Owner-managed API keys
# --------------------------------------------------------------------------- #
def test_api_keys_are_write_only_encrypted_and_audited(owner, monkeypatch):
    monkeypatch.setenv("JOOBLE_API_KEY", "from-env-1111")
    integrations._env_original.clear()
    a = client_for(owner, admin=True)
    secret = "jooble-secret-value-9876"
    r = a.put("/admin/integrations/JOOBLE_API_KEY", json={"value": secret})
    assert r.status_code == 200
    assert os.environ["JOOBLE_API_KEY"] == secret                        # applies to the next call
    listing = a.get("/admin/integrations").text
    assert secret not in listing and "9876" in listing                   # only the last 4 characters
    row = db.one("SELECT ciphertext FROM integration_keys WHERE name='JOOBLE_API_KEY'")
    assert secret not in row["ciphertext"]
    assert secret not in json.dumps(db.all_("SELECT * FROM audit_log"))
    assert a.delete("/admin/integrations/JOOBLE_API_KEY").status_code == 200
    assert os.environ["JOOBLE_API_KEY"] == "from-env-1111"               # back to the .env value
    assert a.put("/admin/integrations/NOT_A_KEY", json={"value": "x"}).status_code == 404
    assert a.put("/admin/integrations/GROQ_API_KEY", json={"value": "has space"}).status_code == 422


def test_non_owners_cannot_read_or_change_keys(owner):
    u = new_user()
    for c in (TestClient(app), client_for(u), client_for(u, admin=True)):
        assert c.get("/admin/integrations").status_code in (401, 403)
        assert c.put("/admin/integrations/GROQ_API_KEY", json={"value": "stolen-key-123"}).status_code in (401, 403)


def test_keys_saved_under_another_secret_are_reported_unreadable(owner):
    integrations.save("ADZUNA_APP_KEY", "adzuna-key-abcdef", owner["id"])
    real = keys._secret
    keys._secret = b"a-different-app-secret"
    try:
        integrations.load_all()
        st = {k["name"]: k for k in integrations.status()}
        assert st["ADZUNA_APP_KEY"]["source"] == "unreadable"
    finally:
        keys._secret = real
        integrations.load_all()
        integrations.remove("ADZUNA_APP_KEY")


# --------------------------------------------------------------------------- #
# Guest identity
# --------------------------------------------------------------------------- #
def pdf(c):
    return c.post("/v2/exports/pdf")


def test_two_browsers_on_one_network_each_get_their_allowance():
    set_allowance("guest", "export_pdf", 1, "day")
    ip = ("198.51.100.7", 1)
    a, b = TestClient(app, client=ip), TestClient(app, client=ip)
    assert pdf(a).status_code == 200 and pdf(a).status_code == 401
    assert pdf(b).status_code == 200                                     # not blocked by the neighbour


def test_clearing_cookies_hits_the_network_ceiling():
    set_allowance("guest", "export_pdf", 1, "day")
    settings.put("guests", {"cookie_identity": True, "per_network_multiplier": 3}, None)
    codes = [pdf(TestClient(app, client=("198.51.100.8", 1))).status_code for _ in range(6)]   # fresh browser each time
    assert codes == [200, 200, 200, 401, 401, 401]


def test_a_forged_guest_cookie_is_ignored():
    set_allowance("guest", "export_pdf", 1, "day")
    c = TestClient(app, client=("198.51.100.9", 1))
    assert pdf(c).status_code == 200
    real = c.cookies.get("landed_guest")
    assert real and pdf(c).status_code == 401
    c.cookies.clear()
    c.cookies.set("landed_guest", real.split(".")[0] + ".0000000000000000")
    r = pdf(c)
    assert r.status_code == 200 and "landed_guest=" in r.headers.get("set-cookie", "")   # treated as a new browser


def test_cookie_identity_can_be_switched_off_by_the_owner():
    set_allowance("guest", "export_pdf", 1, "day")
    settings.put("guests", {"cookie_identity": False, "per_network_multiplier": 3}, None)
    a, b = TestClient(app, client=("198.51.100.10", 1)), TestClient(app, client=("198.51.100.10", 1))
    assert pdf(a).status_code == 200 and pdf(b).status_code == 401      # back to one allowance per IP


# --------------------------------------------------------------------------- #
# Analytics events
# --------------------------------------------------------------------------- #
def test_ats_events_and_limit_event_are_recorded_once():
    set_allowance("free", "ats_analysis", 1, "month")
    u = new_user()
    c = client_for(u)
    good = {"resume_text": "Python developer " * 20, "use_llm": False}
    assert c.post("/score", json=good).status_code == 200
    assert ev("ats_started", user_id=u["id"]) == 1 and ev("ats_completed", user_id=u["id"]) == 1
    for _ in range(3):
        assert c.post("/score", json=good).status_code == 402
    assert ev("limit_reached", user_id=u["id"]) == 1                       # deduplicated per day
    set_allowance("free", "ats_analysis", 5, "month")
    assert c.post("/score", json={"resume_text": ""}).status_code == 400
    assert ev("ats_failed", user_id=u["id"]) == 1


def test_analytics_events_hold_no_resume_text():
    set_allowance("free", "jd_analysis", None)
    c = client_for(new_user())
    c.post("/match", json={"resume_text": "Quokka-Marmalade expert " * 10, "jd_text": "Required: Quokka-Marmalade", "use_llm": False})
    assert "Quokka" not in json.dumps(db.all_("SELECT * FROM analytics_events"))


def test_payment_lifecycle_events(owner, monkeypatch):
    fake = use_fake_razorpay(monkeypatch)
    plan = make_plan(days=1)
    u = new_user()
    order, pid = pay_through(client_for(u), fake, plan["code"])
    raw = json.dumps({"event": "payment.captured", "payload": {"payment": {"entity": {
        "id": pid, "order_id": order["order_id"], "amount": order["amount"], "currency": "INR"}}}}).encode()
    TestClient(app).post("/billing/webhook", content=raw, headers={"x-razorpay-signature": webhook_sig(raw)})
    assert ev("checkout_started", user_id=u["id"]) == 1
    assert ev("payment_succeeded", user_id=u["id"]) == 1                   # verify + webhook = one event
    assert ev("subscription_activated", user_id=u["id"]) == 1
    assert events.sweep_expired(now=time.time() + 2 * 86400) >= 1
    assert events.sweep_expired(now=time.time() + 2 * 86400) == 0          # once only
    assert ev("subscription_expired", user_id=u["id"]) == 1
    payrow = db.one("SELECT id FROM payments WHERE order_id=?", (order["order_id"],))
    client_for(owner, admin=True).post(f"/admin/payments/{payrow['id']}/refund", json={"reason": "test refund"})
    assert ev("refund_requested", user_id=u["id"]) == 1 and ev("refund_completed", user_id=u["id"]) == 1


def test_funnel_counts_limit_hits(owner):
    set_allowance("free", "export_pdf", 1)
    u = new_user()
    c = client_for(u)
    c.post("/v2/exports/pdf")
    c.post("/v2/exports/pdf")
    data = client_for(owner, admin=True).get("/admin/analytics").json()
    assert data["funnel"]["hit_a_limit"] >= 1 and "limit_reached" in data["event_totals"]


# --------------------------------------------------------------------------- #
# Receipts and GST invoices
# --------------------------------------------------------------------------- #
GST_BIZ = {"legal_name": "Example Owner", "address": "1 Test Street\nChennai", "state_code": "27",
           "gstin": "27AAPFU0939F1ZV", "gst_enabled": True, "gst_rate_percent": 18, "prices_include_gst": True,
           "sac_code": "998314", "invoice_prefix": "LND"}


def test_receipt_issued_once_with_gapless_numbers(monkeypatch):
    fake = use_fake_razorpay(monkeypatch)
    plan = make_plan()
    with db.tx() as c:
        c.execute("DELETE FROM invoice_counters")              # a lost counter must not repeat a number
    u = new_user()
    uc = client_for(u)
    order, pid = pay_through(uc, fake, plan["code"])
    uc.post("/billing/verify", json={"razorpay_order_id": order["order_id"], "razorpay_payment_id": pid,
                                     "razorpay_signature": signature(order["order_id"], pid)})
    pay_through(uc, fake, plan["code"])
    invs = uc.get("/me/invoices").json()["invoices"]
    assert len(invs) == 2 and all(i["kind"] == "receipt" for i in invs)
    nums = sorted(i["number"] for i in invs)
    fy = invoices.fy_code(time.time())
    first = int(nums[0].rsplit("-", 1)[1])
    assert nums[0].startswith(f"RLND{fy}-") and nums[1] == f"RLND{fy}-{first + 1:05d}"   # consecutive, no gap
    r = uc.get(f"/me/invoices/{invs[0]['id']}/pdf")
    assert r.status_code == 200 and r.content.startswith(b"%PDF")
    assert client_for(new_user()).get(f"/me/invoices/{invs[0]['id']}/pdf").status_code == 404   # someone else's


def test_gst_settings_need_verified_details():
    with pytest.raises(ValueError):
        settings.put("business", {**GST_BIZ, "gstin": "27AAPFU0939F1ZX"}, None)        # bad check character
    with pytest.raises(ValueError):
        settings.put("business", {**GST_BIZ, "state_code": "33"}, None)               # GSTIN from another state
    with pytest.raises(ValueError):
        settings.put("business", {**GST_BIZ, "gst_rate_percent": None}, None)         # no assumed rate
    settings.put("business", GST_BIZ, None)


def test_gst_invoice_intra_and_inter_state(monkeypatch):
    fake = use_fake_razorpay(monkeypatch)
    settings.put("business", GST_BIZ, None)
    plan = make_plan(price=11800)
    c = client_for(new_user())
    pay_through(c, fake, plan["code"])                 # state unknown -> treated as the seller's state
    pay_through(c, fake, plan["code"], state="33")     # Tamil Nadu customer, Maharashtra seller -> IGST
    invs = sorted(c.get("/me/invoices").json()["invoices"], key=lambda i: i["id"])
    assert invs[0]["kind"] == "tax_invoice" and len(invs[0]["number"]) <= 16
    assert invs[0]["tax"] == {"cgst": {"rate": 9.0, "amount_minor": 900}, "sgst": {"rate": 9.0, "amount_minor": 900}}
    assert invs[1]["tax"] == {"igst": {"rate": 18.0, "amount_minor": 1800}}
    assert invs[0]["total_minor"] == 11800


def test_prices_excluding_gst_charge_the_tax_on_top(monkeypatch):
    fake = use_fake_razorpay(monkeypatch)
    settings.put("business", {**GST_BIZ, "prices_include_gst": False}, None)
    plan = make_plan(price=10000)
    order = client_for(new_user()).post("/billing/checkout", json={"plan": plan["code"]}).json()
    assert order["amount"] == 11800 and fake.orders[order["order_id"]]["amount"] == 11800


def test_a_second_payment_for_the_same_order_is_flagged_not_activated(monkeypatch):
    fake = use_fake_razorpay(monkeypatch)
    u = new_user()
    order, pid = pay_through(client_for(u), fake, make_plan()["code"])
    pid2 = fake.pay(order["order_id"])
    raw = json.dumps({"event": "payment.captured", "payload": {"payment": {"entity": {
        "id": pid2, "order_id": order["order_id"], "amount": order["amount"], "currency": "INR"}}}}).encode()
    TestClient(app).post("/billing/webhook", content=raw, headers={"x-razorpay-signature": webhook_sig(raw)})
    assert db.scalar("SELECT COUNT(*) FROM subscriptions WHERE user_id=?", (u["id"],)) == 1
    assert db.one("SELECT 1 FROM audit_log WHERE action='duplicate_payment'")


def test_pending_payment_activates_later_by_webhook(monkeypatch):
    fake = use_fake_razorpay(monkeypatch)
    u = new_user()
    c = client_for(u)
    order = c.post("/billing/checkout", json={"plan": make_plan()["code"]}).json()
    pid = fake.pay(order["order_id"], status="authorized")
    r = c.post("/billing/verify", json={"razorpay_order_id": order["order_id"], "razorpay_payment_id": pid,
                                        "razorpay_signature": signature(order["order_id"], pid)})
    assert r.json()["status"] == "pending" and c.get("/me/usage").json()["plan"] is None
    raw = json.dumps({"event": "payment.captured", "payload": {"payment": {"entity": {
        "id": pid, "order_id": order["order_id"], "amount": order["amount"], "currency": "INR"}}}}).encode()
    TestClient(app).post("/billing/webhook", content=raw, headers={"x-razorpay-signature": webhook_sig(raw)})
    assert c.get("/me/usage").json()["plan"] is not None


# --------------------------------------------------------------------------- #
# The whole journey: visitor -> paying customer (Google + Razorpay faked, no AI)
# --------------------------------------------------------------------------- #
def test_visitor_to_paying_customer(monkeypatch):
    fake = use_fake_razorpay(monkeypatch)
    set_allowance("guest", "ats_analysis", 1, "day")
    set_allowance("free", "optimization", 1, "month")
    plan = make_plan(allowances={"optimization": {"enabled": True, "limit": 10, "period": "term", "custom_days": None}})
    v = TestClient(app, client=("192.0.2.50", 1))
    # 1-3: home config, plans, free use as a guest
    assert v.get("/config/public").json()["billing"] is True
    assert any(p["code"] == plan["code"] for p in v.get("/billing/plans").json()["plans"])
    text = {"resume_text": "Data analyst with SQL and Python " * 10, "use_llm": False}
    assert v.post("/score", json=text).status_code == 200
    # 4: limit reached -> asked to sign in
    r = v.post("/score", json=text)
    assert r.status_code == 401 and r.json()["code"] == "sign_in_required"
    # 5: Google sign-in (Google's answer faked; state, browser binding and nonce are real)
    start = v.get("/auth/google/start", params={"next": "/start"}, follow_redirects=False)
    q = {k: x[0] for k, x in parse_qs(urlparse(start.headers["location"]).query).items()}
    monkeypatch.setattr(google, "_exchange", lambda code, verifier: {"id_token": "t"})
    monkeypatch.setattr(google, "verify_id_token", lambda t: {"sub": f"journey-{time.time_ns()}", "email": "j@example.com",
                                                               "email_verified": True, "name": "J", "nonce": q["nonce"]})
    cb = v.get("/auth/google/callback", params={"code": "c", "state": q["state"]}, follow_redirects=False)
    assert cb.headers["location"].endswith("/start")
    v.headers["X-CSRF-Token"] = v.cookies.get(sessions.CSRF_COOKIE)
    assert v.get("/auth/me").json()["user"]["email"] == "j@example.com"
    # 6: upload
    up = v.post("/v2/resumes/parse", files={"file": ("cv.docx", rf.docx(rf.docx_header_contact))})
    assert up.status_code == 200
    doc = up.json()["document"] if "document" in up.json() else up.json()
    # 7-8: ATS and JD analysis (rules only)
    assert v.post("/v2/scores", json={"resume": doc, "use_ai": False}).status_code == 200
    assert v.post("/v2/matches", json={"resume": doc, "use_ai": False, "job": {"text": "Required: SQL, Python"}}).status_code == 200
    # 9: optimisation (the AI run itself is replaced; the allowance and events are real)
    monkeypatch.setattr(optimize, "run", lambda job, *a, **k: job.update(result={"ok": True}))
    jid = v.post("/v2/optimizations", json={"resume": doc, "use_ai": False}).json()["id"]
    for _ in range(100):
        if v.get(f"/v2/optimizations/{jid}").json()["state"] != "running":
            break
        time.sleep(0.02)
    time.sleep(0.05)
    # 10: remaining usage
    usage = {f["feature"]: f for f in v.get("/me/usage").json()["features"]}
    assert usage["optimization"]["remaining"] == 0
    assert v.post("/v2/optimizations", json={"resume": doc, "use_ai": False}).status_code == 402
    # 11-15: pricing -> checkout -> payment -> verified -> plan active
    order, pid = pay_through(v, fake, plan["code"])
    me = v.get("/me/usage").json()
    assert me["plan"]["code"] == plan["code"]
    assert {f["feature"]: f for f in me["features"]}["optimization"]["remaining"] == 10
    # 16: paid functionality works
    assert v.post("/v2/optimizations", json={"resume": doc, "use_ai": False}).status_code == 200
    # 17: billing and receipt
    assert len(v.get("/me/billing").json()["payments"]) == 1
    assert len(v.get("/me/invoices").json()["invoices"]) == 1
    uid = v.get("/auth/me").json()["user"]["id"]
    for name in ("signed_up", "ats_completed", "jd_started", "optimization_started", "optimization_completed",
                 "limit_reached", "checkout_started", "payment_succeeded", "subscription_activated"):
        assert ev(name, user_id=uid) >= 1, name


# --------------------------------------------------------------------------- #
# Reliability
# --------------------------------------------------------------------------- #
def test_a_crashed_request_stops_counting_after_ten_minutes():
    set_allowance("free", "optimization", 1)
    ident = entitlements.for_user(new_user())
    now = time.time()
    entitlements.reserve(ident, "optimization", "crash-key-0001", "h", now=now)       # never finished
    with pytest.raises(entitlements.Denied):
        entitlements.reserve(ident, "optimization", "crash-key-0002", "h", now=now + 5)
    assert entitlements.reserve(ident, "optimization", "crash-key-0003", "h", now=now + entitlements.STALE + 1).id


def test_a_failed_transaction_leaves_nothing_behind():
    before = db.scalar("SELECT COUNT(*) FROM users")
    with pytest.raises(RuntimeError):
        with db.tx() as c:
            c.execute("INSERT INTO users (google_sub, subject, created_at) VALUES ('half', 'u:half', 0)")
            raise RuntimeError("crash mid-way")
    assert db.scalar("SELECT COUNT(*) FROM users") == before


def test_logs_hold_no_emails_tokens_or_secrets(monkeypatch, caplog, owner):
    caplog.set_level(logging.DEBUG)
    fake = use_fake_razorpay(monkeypatch)
    u = new_user(email="private.person@example.com")
    c = client_for(u)
    pay_through(c, fake, make_plan()["code"])
    monkeypatch.setattr(fake, "refund", lambda *a: (_ for _ in ()).throw(RuntimeError("razorpay down")))
    payrow = db.one("SELECT id FROM payments WHERE user_id=?", (u["id"],))
    client_for(owner, admin=True).post(f"/admin/payments/{payrow['id']}/refund", json={"reason": "test refund"})
    text = caplog.text
    for secret in ("private.person@example.com", c.cookies.get(sessions.USER_COOKIE), "test_key_secret", "test_webhook_secret"):
        assert secret not in text


def test_a_receipt_failure_never_undoes_a_paid_activation(monkeypatch):
    fake = use_fake_razorpay(monkeypatch)
    monkeypatch.setattr(invoices, "issue", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("pdf broke")))
    u = new_user()
    c = client_for(u)
    pay_through(c, fake, make_plan()["code"])
    assert c.get("/me/usage").json()["plan"] is not None
    assert c.get("/me/invoices").json()["invoices"] == []
    assert db.one("SELECT 1 FROM audit_log WHERE action='invoice_failed'")


def test_a_refund_that_fails_later_no_longer_counts_as_refunded(owner, monkeypatch):
    fake = use_fake_razorpay(monkeypatch)
    monkeypatch.setattr(fake, "refund", lambda pid, amount, notes: {"id": "rfnd_late_fail", "amount": amount, "status": "pending"})
    u = new_user()
    pay_through(client_for(u), fake, make_plan(price=10000)["code"])
    pid = db.one("SELECT id FROM payments WHERE user_id=?", (u["id"],))["id"]
    a = client_for(owner, admin=True)
    assert a.post(f"/admin/payments/{pid}/refund", json={"reason": "test", "amount_minor": 4000}).status_code == 200
    assert db.one("SELECT refunded_minor, status FROM payments WHERE id=?", (pid,)) == {"refunded_minor": 4000, "status": "partially_refunded"}
    raw = json.dumps({"event": "refund.failed", "payload": {"refund": {"entity": {"id": "rfnd_late_fail", "status": "failed"}}}}).encode()
    for _ in range(2):                                                    # a replayed webhook changes nothing more
        TestClient(app).post("/billing/webhook", content=raw, headers={"x-razorpay-signature": webhook_sig(raw)})
    assert db.one("SELECT refunded_minor, status FROM payments WHERE id=?", (pid,)) == {"refunded_minor": 0, "status": "paid"}
    assert db.one("SELECT 1 FROM audit_log WHERE action='refund_failed'")


def test_parallel_partial_refunds_add_up(owner, monkeypatch):
    import threading
    fake = use_fake_razorpay(monkeypatch)
    u = new_user()
    pay_through(client_for(u), fake, make_plan(price=10000)["code"])
    pid = db.one("SELECT id FROM payments WHERE user_id=?", (u["id"],))["id"]
    from app.saas import billing
    gate_ = threading.Barrier(4)
    real = fake.refund

    def slow(*a):
        gate_.wait()
        return real(*a)
    monkeypatch.setattr(fake, "refund", slow)
    ts = [threading.Thread(target=billing.refund, args=(pid, 1000, "t", False, owner["id"], "127.0.0.1")) for _ in range(4)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert db.one("SELECT refunded_minor FROM payments WHERE id=?", (pid,))["refunded_minor"] == 4000


def test_connection_test_refuses_missing_keys_without_calling_out(monkeypatch):
    import requests
    for k in ("RAZORPAY_KEY_ID", "RAZORPAY_KEY_SECRET", "GROQ_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(requests, "get", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no network call expected")))
    assert integrations.test("razorpay") == {"ok": False, "detail": "Not set: RAZORPAY_KEY_ID, RAZORPAY_KEY_SECRET."}
    assert integrations.test("groq")["ok"] is False


def test_public_config_shows_only_the_business_details_meant_for_customers():
    settings.put("business", {**GST_BIZ, "support_email": "help@example.com"}, None)
    biz = TestClient(app).get("/config/public").json()["business"]
    assert biz["legal_name"] == "Example Owner" and biz["support_email"] == "help@example.com"
    assert "gstin" not in biz and "gst_rate_percent" not in biz
