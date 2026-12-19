"""LIVE Razorpay TEST-MODE checks (opt-in). Refuses anything but rzp_test_ keys. Creates small test orders
(no money moves in test mode). Completing a payment needs a person in Razorpay Checkout with a published
test card / UPI id; after that, set LANDED_LIVE_PAYMENT_ID to check fetch + verify + refund against it."""
import hashlib
import hmac
import json
import os

import pytest

pytestmark = pytest.mark.skipif(os.environ.get("LANDED_LIVE_TESTS") != "1", reason="live checks are opt-in")


@pytest.fixture(scope="module")
def rzp():
    from app.saas import billing
    kid = os.environ.get("RAZORPAY_KEY_ID", "")
    if not (kid and os.environ.get("RAZORPAY_KEY_SECRET")):
        pytest.skip("Razorpay test keys not set")
    if not kid.startswith("rzp_test_"):
        pytest.exit("REFUSING: the Razorpay key is not a test-mode key. Live keys must never be used here.", returncode=3)
    return billing


def test_keys_work_and_are_test_mode(rzp):
    from app.saas import integrations
    r = integrations.test("razorpay")
    assert r["ok"] and "test mode" in r["detail"], r


def test_order_is_created_with_the_server_amount_and_currency(rzp):
    o = rzp.Razorpay().create_order(100, "INR", "rcpt_livecheck", {"purpose": "landed live test"})
    assert o["amount"] == 100 and o["currency"] == "INR" and o["status"] == "created" and o["id"].startswith("order_")
    got = rzp.Razorpay()._req("GET", f"/orders/{o['id']}")
    assert got["amount"] == 100 and got["amount_paid"] == 0


def test_webhook_signature_matches_razorpays_scheme(rzp):
    secret = os.environ.get("RAZORPAY_WEBHOOK_SECRET", "")
    if not secret:
        pytest.skip("RAZORPAY_WEBHOOK_SECRET not set")
    raw = json.dumps({"event": "payment.captured"}).encode()
    good = hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
    assert rzp.webhook_signature_ok(raw, good) and not rzp.webhook_signature_ok(raw, "0" * 64)


def test_a_real_test_payment_can_be_fetched_and_refunded(rzp):
    pid = os.environ.get("LANDED_LIVE_PAYMENT_ID", "")
    if not pid:
        pytest.skip("pay once in Razorpay Checkout (test mode) through the local site, then set LANDED_LIVE_PAYMENT_ID")
    p = rzp.Razorpay().fetch_payment(pid)
    assert p["status"] in ("captured", "authorized", "refunded"), p["status"]
    print(f"\npayment status {p['status']}, amount {p['amount']} {p['currency']}, order {p.get('order_id')}")
    if p["status"] == "captured" and os.environ.get("LANDED_LIVE_REFUND") == "1":
        r = rzp.Razorpay().refund(pid, 100, {"reason": "landed live test"})
        assert r["status"] in ("pending", "processed")
        print(f"test refund {r['id']} {r['status']}")
