"""Phase 3: the invoice PDF puts every amount in the amount column (MuPDF ignores colspan, which once printed
tax amounts and the total under "SAC"). Synthetic seller details only: the GSTIN uses the placeholder PAN
AAAAA0000A and is not a real registration."""
import fitz
import pytest

from app.saas import invoices, settings
from tests.saas_helpers import client_for, make_plan, new_user, pay_through_fake, reset_settings, use_fake_razorpay

_B36 = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"


def synthetic_gstin(state: str) -> str:
    body = f"{state}AAAAA0000A1Z"
    total = 0
    for i, ch in enumerate(body):
        p = _B36.index(ch) * (2 if i % 2 else 1)
        total += p // 36 + p % 36
    return body + _B36[(36 - total % 36) % 36]


@pytest.fixture(autouse=True)
def fresh():
    reset_settings()
    yield
    reset_settings()


def _amount_right_edges(pdf: bytes) -> dict[str, float]:
    page = fitz.open(stream=pdf, filetype="pdf")[0]
    out = {}
    for line in page.get_text("dict")["blocks"]:
        for ln in line.get("lines", []):
            text = "".join(s["text"] for s in ln["spans"]).strip()
            if text.startswith("INR "):
                out[text] = round(ln["bbox"][2])
    return out


@pytest.mark.parametrize("state", [None, "29"])
def test_tax_amounts_and_total_line_up_in_the_amount_column(monkeypatch, state):
    fake = use_fake_razorpay(monkeypatch)
    settings.put("business", {"legal_name": "SYNTHETIC TEST SELLER", "address": "Test address", "state_code": "27",
                              "gstin": synthetic_gstin("27"), "gst_enabled": True, "gst_rate_percent": 18,
                              "prices_include_gst": True, "sac_code": "000000", "invoice_prefix": "TST"}, None)
    assert settings.gstin_valid(synthetic_gstin("27"))
    c = client_for(new_user())
    pay_through_fake(c, fake, make_plan(price=29900)["code"], state=state)
    inv = c.get("/me/invoices").json()["invoices"][0]
    edges = _amount_right_edges(c.get(f"/me/invoices/{inv['id']}/pdf").content)
    assert "INR 299.00" in edges and len(edges) >= 3                    # taxable value, tax line(s), total
    assert max(edges.values()) - min(edges.values()) <= 2, edges        # all right-aligned in one column


def test_receipt_layout_is_unchanged_in_meaning(monkeypatch):
    fake = use_fake_razorpay(monkeypatch)
    c = client_for(new_user())
    pay_through_fake(c, fake, make_plan(price=29900)["code"])
    inv = c.get("/me/invoices").json()["invoices"][0]
    pdf = c.get(f"/me/invoices/{inv['id']}/pdf").content
    text = fitz.open(stream=pdf, filetype="pdf")[0].get_text()
    assert "Payment receipt" in text and "not a GST tax invoice" in text and "GSTIN" not in text and "SAC" not in text
    edges = _amount_right_edges(pdf)
    assert max(edges.values()) - min(edges.values()) <= 2, edges
    assert invoices.fy_code(0)                                          # module import sanity
