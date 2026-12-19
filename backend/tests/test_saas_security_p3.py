"""Phase 3 security review: regression tests for the confirmed findings. Each test is the reviewer's proof
turned around, so it fails if the weakness comes back. Synthetic data only; fake Razorpay; no AI calls.

F1  /v2/exports/verify walked every page of an uploaded PDF in the web process (no page or time cap).
F3  The whole-site daily AI cap counted refused/invalid requests, so junk could lock paying users out.
F4  IPv6: every address in one /64 got its own guest allowance and its own rate-limit bucket.
F5  Two refunds at the same moment could add up to more than the payment.
--  models.build() crashed (500) on a resume with tech words but no skills list.
"""
import threading
import time

import fitz
from fastapi.testclient import TestClient

from app import export_docx
from app.limits import UsageLimiter, UsageLimitMiddleware, network_of
from app.main import app
from app.saas import billing, db
from tests.saas_helpers import (client_for, make_plan, new_user, reset_settings, set_allowance, signature,
                                use_fake_razorpay)

import pytest


@pytest.fixture(autouse=True)
def fresh():
    reset_settings()
    yield
    reset_settings()


def _pdf(text: str, extra_blank_pages: int) -> bytes:
    doc = fitz.open()
    page = doc.new_page()
    y = 72
    for line in text.splitlines():
        page.insert_text((72, y), line, fontsize=10)
        y += 12
    for _ in range(extra_blank_pages):
        doc.new_page()
    return doc.tobytes(garbage=0, deflate=True)


# ---------------------------------------------------------------- F1
def test_verify_never_walks_pdf_pages_in_the_web_process(monkeypatch):
    called = []
    monkeypatch.setattr(export_docx, "blank_pdf_pages", lambda data: called.append(1) or (0, 0))
    set_allowance("guest", "live_scoring", None, "day")
    c = TestClient(app, client=("198.51.100.21", 1))
    r = c.post("/v2/exports/verify", files={"file": ("resume.pdf", _pdf("Jane Doe\nEngineer", 3000), "application/pdf")},
               data={"resume": '{"name": "Jane Doe", "title": "Engineer"}'})
    assert r.status_code == 200, r.text[:300]
    assert called == []                                   # the walk happened in the isolated child, not here
    body = r.json()
    assert body["pages"] == 3001
    assert body["extra_pages_blank"] <= export_docx.BLANK_CHECK_PAGES   # only the first pages are walked


def test_blank_page_walk_is_capped():
    pages, blank = export_docx.blank_pdf_pages(_pdf("Jane Doe", 500))
    assert pages == 501 and blank == export_docx.BLANK_CHECK_PAGES - 1


# ---------------------------------------------------------------- F3
def test_invalid_requests_do_not_use_up_the_site_ai_cap():
    limited = UsageLimitMiddleware(app, UsageLimiter({"ai": (20, 60), "search": (60, 2000), "other": (90, None)}))
    junk = []
    for ip in ("198.51.100.1", "198.51.100.2", "198.51.100.3"):
        c = TestClient(limited, client=(ip, 1))
        junk += [c.post("/score", json={}).status_code for _ in range(20)]
    assert set(junk) == {422}
    payer = client_for(new_user())
    paying = TestClient(limited, client=("203.0.113.200", 1), cookies=payer.cookies, headers=payer.headers)
    r = paying.post("/score", json={"resume_text": "Jane Doe, Python developer", "use_llm": False})
    assert r.status_code != 429, r.text[:200]


def test_successful_requests_still_count_towards_the_site_cap():
    lim = UsageLimiter({"ai": (100, 3), "search": (100, None), "other": (100, None)})
    for _ in range(3):
        assert lim.check("ai", "198.51.100.9", count_daily=False) is None
        lim.count("ai")
    assert lim.check("ai", "198.51.100.10", count_daily=False) is not None


# ---------------------------------------------------------------- F4
def test_network_of_groups_ipv6_by_64_and_leaves_ipv4_alone():
    assert network_of("2001:db8:1:2::1") == network_of("2001:db8:1:2:ffff::9") != network_of("2001:db8:1:3::1")
    assert network_of("203.0.113.5") == "203.0.113.5"
    assert network_of("::ffff:203.0.113.5") == "203.0.113.5"
    assert network_of("not-an-ip") == "not-an-ip"


def test_one_ipv6_64_shares_one_guest_allowance():
    set_allowance("guest", "export_pdf", 1, "day")
    codes = [TestClient(app, client=(f"2001:db8:1:2::{i:x}", 1)).post("/v2/exports/pdf").status_code for i in range(1, 9)]
    assert codes.count(200) <= 3, codes                    # the per-network ceiling, not one per address


def test_rate_limiter_buckets_by_ipv6_64():
    limited = UsageLimitMiddleware(app, UsageLimiter({"ai": (100, None), "search": (100, None), "other": (2, None)}))
    codes = [TestClient(limited, client=(f"2001:db8:9:9::{i:x}", 1)).get("/config/public").status_code
             for i in range(1, 6)]
    assert codes[:2] == [200, 200] and 429 in codes, codes


# ---------------------------------------------------------------- F5
def _paid_payment(monkeypatch):
    fake = use_fake_razorpay(monkeypatch)
    u = new_user()
    c = client_for(u)
    o = c.post("/billing/checkout", json={"plan": make_plan(price=10000)["code"]}).json()
    pid = fake.pay(o["order_id"])
    c.post("/billing/verify", json={"razorpay_order_id": o["order_id"], "razorpay_payment_id": pid,
                                    "razorpay_signature": signature(o["order_id"], pid)})
    return fake, u, db.one("SELECT * FROM payments WHERE order_id = ?", (o["order_id"],))


def test_two_refunds_at_once_never_exceed_the_payment(monkeypatch):
    fake, u, row = _paid_payment(monkeypatch)
    real = fake.refund

    def slow(*a, **k):
        time.sleep(0.3)
        return real(*a, **k)
    fake.refund = slow
    errors = []

    def go():
        try:
            billing.refund(row["id"], None, "double click", True, u["id"], "192.0.2.1")
        except Exception as e:  # noqa: BLE001
            errors.append(getattr(e, "status_code", type(e).__name__))
    ts = [threading.Thread(target=go) for _ in range(2)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    after = db.one("SELECT amount_minor, refunded_minor, status FROM payments WHERE id = ?", (row["id"],))
    assert len(fake.refunds) == 1 and len(errors) == 1 and errors[0] in (409, 422)   # refused either way
    assert after["refunded_minor"] == after["amount_minor"] and after["status"] == "refunded"


def test_a_refund_razorpay_refuses_gives_the_amount_back(monkeypatch):
    fake, u, row = _paid_payment(monkeypatch)

    def refuse(*a, **k):
        raise RuntimeError("provider said no")
    fake.refund = refuse
    with pytest.raises(Exception) as e:
        billing.refund(row["id"], 4000, "test", False, u["id"], "192.0.2.1")
    assert getattr(e.value, "status_code", None) == 502
    after = db.one("SELECT refunded_minor, status FROM payments WHERE id = ?", (row["id"],))
    assert after["refunded_minor"] == 0 and after["status"] == "paid"


# ---------------------------------------------------------------- incidental
def test_from_text_with_tech_words_and_no_skills_list_works():
    set_allowance("guest", "resume_upload", None, "day")
    c = TestClient(app, client=("192.0.2.99", 1), raise_server_exceptions=False)
    r = c.post("/v2/resumes/from-text", json={"text": "Jane Doe\njane@example.com\nSoftware engineer with Python and SQL experience."})
    assert r.status_code == 200, r.text[:200]


# ---------------------------------------------------------------- journey regression (Phase 3 browser run)
def test_guest_usage_page_counts_the_same_subject_the_gate_charges():
    """D1: /me/usage showed '2 left of 2' after two committed guest uses (it counted by IP, the gate by cookie)."""
    set_allowance("guest", "export_pdf", 2, "day")
    c = TestClient(app, client=("198.51.100.44", 1))
    assert c.post("/v2/exports/pdf").status_code == 200           # sets the guest cookie and counts one use
    feats = {f["feature"]: f for f in c.get("/me/usage").json()["features"]}
    assert feats["export_pdf"]["used"] == 1, feats["export_pdf"]


def test_pricing_shows_the_amount_checkout_will_charge_when_gst_is_added_on_top(monkeypatch):
    """D3: the page said 199.00 while checkout charged 234.82."""
    from app.saas import settings
    from tests.test_saas_invoice_pdf import synthetic_gstin
    use_fake_razorpay(monkeypatch)
    plan = make_plan(price=19900)
    settings.put("business", {"legal_name": "SYNTHETIC TEST SELLER", "address": "Test address", "state_code": "27",
                              "gstin": synthetic_gstin("27"), "gst_enabled": True, "gst_rate_percent": 18,
                              "prices_include_gst": False, "sac_code": "000000", "invoice_prefix": "TST"}, None)
    shown = next(p for p in TestClient(app).get("/billing/plans").json()["plans"] if p["code"] == plan["code"])
    charged = client_for(new_user()).post("/billing/checkout", json={"plan": plan["code"]}).json()["amount"]
    assert shown["charge_minor"] == charged == 23482 and shown["gst_added_percent"] == 18


def test_limit_messages_keep_acronyms():
    """D7: 'the ats analysis'."""
    from app.saas.entitlements import _in_sentence
    assert _in_sentence("ATS analysis") == "ATS analysis" and _in_sentence("Resume optimisation") == "resume optimisation"
