"""
10J: Cashfree Payment Gateway (PG) client. Used only when the owner picks Cashfree in Admin > Payments and has
entered credentials. Nothing here runs while payments are off.

Facts taken from Cashfree's official docs (checked 22 Dec 2026, see the 10J report for the pages):
- Base URLs: sandbox https://sandbox.cashfree.com/pg, production https://api.cashfree.com/pg
- Headers: x-client-id, x-client-secret, x-api-version (YYYY-MM-DD; current 2026-01-01)
- POST /orders -> payment_session_id (the browser opens Cashfree's own checkout with it)
- GET /orders/{order_id} -> order_status ACTIVE | PAID | EXPIRED | TERMINATED | TERMINATION_REQUESTED
- GET /orders/{order_id}/payments -> payment_status SUCCESS | FAILED | USER_DROPPED | ... and cf_payment_id
- POST /orders/{order_id}/refunds {refund_id, refund_amount}
- Webhooks: header x-webhook-signature = base64(HMAC-SHA256(x-webhook-timestamp + raw body, client secret))
Card / UPI / bank details go straight to Cashfree; this server never sees them. A payment counts only after this
server asks Cashfree's API itself (never from what the browser reports).
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import os

import requests

API_VERSION = "2026-01-01"
BASES = {"test": "https://sandbox.cashfree.com/pg", "live": "https://api.cashfree.com/pg"}
NAMES = {"test": ("CASHFREE_TEST_APP_ID", "CASHFREE_TEST_SECRET_KEY"),
         "live": ("CASHFREE_LIVE_APP_ID", "CASHFREE_LIVE_SECRET_KEY")}
WEBHOOK_MAX_AGE = 15 * 60          # seconds; an older signed delivery is refused (replay guard)


def creds(mode: str) -> tuple[str, str]:
    a, b = NAMES[mode]
    return os.environ.get(a, "").strip(), os.environ.get(b, "").strip()


def configured(mode: str) -> bool:
    app_id, secret = creds(mode)
    return bool(app_id and secret)


def rupees(amount_minor: int) -> float:
    return round(amount_minor / 100, 2)


class Cashfree:
    """The few Cashfree calls used. Replaced by a fake in tests."""

    def __init__(self, mode: str):
        self.mode = mode

    def _req(self, method: str, path: str, body: dict | None = None, idem: str | None = None) -> dict | list:
        app_id, secret = creds(self.mode)
        headers = {"x-client-id": app_id, "x-client-secret": secret, "x-api-version": API_VERSION,
                   "Content-Type": "application/json", "Accept": "application/json"}
        if idem:
            headers["x-idempotency-key"] = idem
        resp = requests.request(method, f"{BASES[self.mode]}{path}", json=body, headers=headers, timeout=20)
        if resp.status_code >= 400:
            try:
                msg = str(resp.json().get("message", ""))
            except ValueError:
                msg = ""
            raise RuntimeError(f"Cashfree {resp.status_code}: {msg[:200]}")
        return resp.json()

    def create_order(self, order_id: str, amount_minor: int, currency: str, customer: dict, return_url: str,
                     notify_url: str, idem: str) -> dict:
        return self._req("POST", "/orders", {
            "order_id": order_id, "order_amount": rupees(amount_minor), "order_currency": currency,
            "customer_details": customer, "order_meta": {"return_url": return_url, "notify_url": notify_url}}, idem)

    def get_order(self, order_id: str) -> dict:
        return self._req("GET", f"/orders/{order_id}")

    def get_payments(self, order_id: str) -> list:
        return self._req("GET", f"/orders/{order_id}/payments")

    def refund(self, order_id: str, refund_id: str, amount_minor: int, note: str) -> dict:
        return self._req("POST", f"/orders/{order_id}/refunds",
                         {"refund_id": refund_id, "refund_amount": rupees(amount_minor), "refund_note": note[:100] or "Refund"})


def signature_ok(raw: bytes, timestamp: str, signature: str, secret: str, now: float | None = None) -> bool:
    """Cashfree webhook check. Timestamp is milliseconds since the epoch."""
    import time
    if not (secret and signature and timestamp):
        return False
    try:
        ts = float(timestamp)
    except ValueError:
        return False
    ts_s = ts / 1000 if ts > 1e11 else ts
    if abs((now or time.time()) - ts_s) > WEBHOOK_MAX_AGE:
        return False
    expected = base64.b64encode(hmac.new(secret.encode(), timestamp.encode() + raw, hashlib.sha256).digest()).decode()
    return hmac.compare_digest(expected, signature)
