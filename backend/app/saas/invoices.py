"""
A receipt or GST tax invoice for every confirmed payment, issued once, numbered without gaps, never edited.

- GST off (the default): a "Payment receipt" (series R<prefix><FY>-00001). Not a tax invoice.
- GST on (the owner entered verified seller details in /admin -> System -> Business): a "Tax invoice"
  (series <prefix><FY>-00001, at most 16 characters as GST rules require), with the GST rate charged at
  checkout split into CGST + SGST (customer in the seller's state, or state unknown) or IGST (other state).
- FY = Indian financial year (April-March, IST). Numbers come from a counter updated in the same database
  transaction that marks the payment paid, so two payments can never get the same number.
- The seller details and amounts are copied into the invoice when it is issued; later settings changes
  don't rewrite old invoices. The PDF is drawn from the stored row each time it's downloaded.
- Not built: credit notes for refunds, B2B invoices with the buyer's GSTIN, e-invoicing (IRN). The
  owner's accountant should confirm the tax treatment before GST is switched on.
"""
from __future__ import annotations

import html
import json
import time

from . import settings

IST = 5.5 * 3600


def fy_code(ts: float) -> str:
    t = time.gmtime(ts + IST)
    start = t.tm_year if t.tm_mon >= 4 else t.tm_year - 1
    return f"{start % 100:02d}{(start + 1) % 100:02d}"


def split_tax(total_minor: int, gst: dict, customer_state: str | None, seller_state: str) -> tuple[int, dict]:
    """(taxable value, tax lines). `total_minor` is what the customer paid, GST included."""
    if not gst.get("enabled"):
        return total_minor, {}
    rate = float(gst["rate"])
    taxable = round(total_minor * 100 / (100 + rate))
    tax = total_minor - taxable
    if not customer_state or customer_state == seller_state:
        cgst = tax // 2
        return taxable, {"cgst": {"rate": rate / 2, "amount_minor": cgst}, "sgst": {"rate": rate / 2, "amount_minor": tax - cgst}}
    return taxable, {"igst": {"rate": rate, "amount_minor": tax}}


def issue(c, pay: dict, user: dict, now: float) -> dict:
    """Called inside the transaction that marks the payment paid."""
    existing = c.execute("SELECT * FROM invoices WHERE payment_id = ?", (pay["id"],)).fetchone()
    if existing:
        return dict(existing)
    biz = settings.get("business")
    snap = json.loads(pay["plan_snapshot"])
    gst = snap.get("gst") or {"enabled": False}
    kind = "tax_invoice" if gst.get("enabled") else "receipt"
    fy = fy_code(now)
    series = f"{biz['invoice_prefix']}{fy}" if kind == "tax_invoice" else f"R{biz['invoice_prefix']}{fy}"
    # The counter never goes below the highest number already issued, so a lost or reset counter can't
    # produce a duplicate number.
    issued = c.execute("SELECT COALESCE(MAX(seq), 0) FROM invoices WHERE substr(number, 1, ?) = ?",
                       (len(series) + 1, series + "-")).fetchone()[0]
    c.execute("INSERT INTO invoice_counters (series, last) VALUES (?, ? + 1) "
              "ON CONFLICT(series) DO UPDATE SET last = MAX(last, ?) + 1", (series, issued, issued))
    seq = c.execute("SELECT last FROM invoice_counters WHERE series = ?", (series,)).fetchone()[0]
    number = f"{series}-{seq:05d}"
    taxable, tax = split_tax(pay["amount_minor"], gst, pay["billing_state"], biz["state_code"])
    seller = {k: biz[k] for k in ("legal_name", "trade_name", "address", "state_code", "gstin", "sac_code",
                                  "support_email", "support_phone")}
    seller["state"] = settings.STATES.get(biz["state_code"], "")
    lines = [{"description": f"{snap['name']} - access for {snap['period_days']} days", "sac": biz["sac_code"] if kind == "tax_invoice" else "",
              "taxable_minor": taxable}]
    cur = c.execute(
        "INSERT INTO invoices (payment_id, number, kind, fy, seq, issued_at, customer_name, customer_email, customer_state, "
        "seller, lines, subtotal_minor, tax, total_minor, currency) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (pay["id"], number, kind, fy, seq, now, user.get("name"), user.get("email"), pay["billing_state"],
         json.dumps(seller), json.dumps(lines), taxable, json.dumps(tax), pay["amount_minor"], pay["currency"]))
    return dict(c.execute("SELECT * FROM invoices WHERE id = ?", (cur.lastrowid,)).fetchone())


def public(inv: dict) -> dict:
    return {"id": inv["id"], "number": inv["number"], "kind": inv["kind"], "payment_id": inv["payment_id"],
            "issued_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(inv["issued_at"])),
            "total_minor": inv["total_minor"], "currency": inv["currency"], "tax": json.loads(inv["tax"])}


def _money(minor: int, currency: str) -> str:
    return f"{currency} {minor / 100:,.2f}"


def pdf(inv: dict, payment: dict) -> bytes:
    """The invoice/receipt as a one-page A4 PDF (PyMuPDF, already used for reading resumes)."""
    import fitz
    seller = json.loads(inv["seller"])
    lines = json.loads(inv["lines"])
    tax = json.loads(inv["tax"])
    e = lambda v: html.escape(str(v or ""))  # noqa: E731
    cur = inv["currency"]
    title = "Tax invoice" if inv["kind"] == "tax_invoice" else "Payment receipt"
    issued = time.strftime("%d %b %Y", time.gmtime(inv["issued_at"] + IST))
    seller_name = seller.get("legal_name") or seller.get("trade_name") or "Landed"
    # Three real cells per row: MuPDF's HTML engine doesn't honour colspan, which put amounts under "SAC".
    rows = "".join(f"<tr><td class='d'>{e(li['description'])}</td><td class='s'>{e(li.get('sac'))}</td>"
                   f"<td class='r'>{_money(li['taxable_minor'], cur)}</td></tr>" for li in lines)
    tax_rows = "".join(f"<tr><td class='d'>{k.upper()} @ {v['rate']:g}%</td><td class='s'></td>"
                       f"<td class='r'>{_money(v['amount_minor'], cur)}</td></tr>" for k, v in tax.items())
    amount_head = "Taxable value" if inv["kind"] == "tax_invoice" else "Amount"
    place = ""
    if inv["kind"] == "tax_invoice":
        st = settings.STATES.get(inv["customer_state"] or seller.get("state_code", ""), "")
        place = f"<p>Place of supply: {e(st)}</p>"
    note = ("" if inv["kind"] == "tax_invoice" else
            "<p class='m'>This is a payment receipt, not a GST tax invoice.</p>")
    body = f"""
    <style>
      body {{ font-family: sans-serif; font-size: 10pt; color: #111; }}
      h1 {{ font-size: 18pt; margin: 0 0 4pt 0; }}
      table {{ width: 499pt; border-collapse: collapse; margin-top: 10pt; }}
      td, th {{ border-bottom: 1px solid #ccc; padding: 4pt; text-align: left; }}
      .d {{ width: 300pt; }} .s {{ width: 70pt; }} .r {{ width: 129pt; text-align: right; }} .m {{ color: #555; }}
    </style>
    <h1>{title}</h1>
    <p><b>{e(inv['number'])}</b> &middot; {issued}</p>
    <p><b>{e(seller_name)}</b><br>{e(seller.get('address')).replace(chr(10), '<br>')}
       {('<br>GSTIN: ' + e(seller['gstin'])) if inv['kind'] == 'tax_invoice' else ''}
       {('<br>' + e(seller['support_email'])) if seller.get('support_email') else ''}</p>
    <p>Billed to: {e(inv['customer_name'])}<br>{e(inv['customer_email'])}</p>
    {place}
    <table><tr><th class='d'>Description</th><th class='s'>{'SAC' if inv['kind'] == 'tax_invoice' else ''}</th>
      <th class='r'>{amount_head}</th></tr>{rows}{tax_rows}
      <tr><td class='d'><b>Total paid</b></td><td class='s'></td><td class='r'><b>{_money(inv['total_minor'], cur)}</b></td></tr></table>
    <p class='m'>Payment reference: {e(payment.get('payment_id'))} (Razorpay) &middot; order {e(payment.get('order_id'))}</p>
    {note}
    """
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    page.insert_htmlbox(fitz.Rect(48, 48, 547, 794), body)
    data = doc.tobytes()
    doc.close()
    return data
