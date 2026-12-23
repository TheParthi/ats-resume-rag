// Receipts and GST tax invoices: the shape the backend sends (backend/app/saas/invoices.py public()) and a
// download helper shared by /account and /admin. The PDF is fetched with the sign-in cookie (the API is on
// another origin locally, so a plain link wouldn't carry it) and handed to the browser as a file.
import { API_BASE } from "../config";
import { readableDetail } from "./http";

export interface Invoice {
  id: number;
  number: string;
  kind: "receipt" | "tax_invoice";
  payment_id: number;
  issued_at: string;
  total_minor: number;
  currency: string;
  tax: Record<string, { rate: number; amount_minor: number }>;
  /** Admin list only. */
  email?: string | null;
  customer_name?: string | null;
}

export const INVOICE_KIND: Record<Invoice["kind"], string> = {
  receipt: "Payment receipt",
  tax_invoice: "Tax invoice",
};

/** Download a PDF from our API. Resolves to null on success, or a sentence explaining what went wrong. */
export async function downloadPdf(path: string, filename: string, ext = ".pdf"): Promise<string | null> {
  let res: Response;
  try {
    res = await fetch(`${API_BASE}${path}`);
  } catch {
    return readableDetail(null, 0);
  }
  if (!res.ok) {
    let detail: unknown = null;
    try {
      detail = (await res.json())?.detail;
    } catch {
      /* not JSON */
    }
    return readableDetail(detail, res.status);
  }
  const url = URL.createObjectURL(await res.blob());
  const a = document.createElement("a");
  a.href = url;
  a.download = filename.endsWith(ext) ? filename : `${filename}${ext}`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 10_000);
  return null;
}
