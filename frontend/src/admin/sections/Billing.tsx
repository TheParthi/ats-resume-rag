import { useEffect, useRef, useState } from "react";
import { Link, NavLink, Navigate, useParams, useSearchParams } from "react-router-dom";
import { IconSearch } from "../../components/icons";
import { date, dateTime, money } from "../../auth/format";
import { useLoad, type Invoice, type Payment, type Subscription } from "../api";
import { downloadPdf, INVOICE_KIND } from "../../auth/invoices";
import { IconDownload } from "../icons";
import { CancelSubscription, RefundPayment } from "../dialogs";
import { Empty, LoadError, Loading, PageNav, SectionHead, Seg, Status } from "../ui";

const PER = 25;

function useListParams() {
  const [params, setParams] = useSearchParams();
  const page = Math.max(1, Number(params.get("page") ?? 1) || 1);
  const set = (k: string, v: string) => {
    const next = new URLSearchParams(params);
    if (v) next.set(k, v);
    else next.delete(k);
    if (k !== "page") next.delete("page");
    setParams(next);
  };
  return { params, page, set };
}

function Notice({ text, onClose }: { text: string | null; onClose: () => void }) {
  return (
    <div aria-live="polite">
      {text && (
        <p className="ad-notice">
          {text}{" "}
          <button type="button" className="ad-linkbtn" onClick={onClose}>
            Dismiss
          </button>
        </p>
      )}
    </div>
  );
}

function Subscriptions() {
  const { params, page, set } = useListParams();
  const status = params.get("status") ?? "current";
  const { data, error, reload } = useLoad<{ total: number; subscriptions: Subscription[] }>(
    `/admin/subscriptions?${new URLSearchParams({ status: status === "all" ? "" : status, page: String(page), per: String(PER) })}`,
  );
  const [cancel, setCancel] = useState<Subscription | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  return (
    <>
      <div className="ad-toolbar">
        <Seg
          label="Which plans"
          value={status}
          onChange={(v) => set("status", v)}
          options={[
            { value: "current", label: "Running now" },
            { value: "active", label: "Active" },
            { value: "replaced", label: "Replaced" },
            { value: "refunded", label: "Refunded" },
            { value: "cancelled", label: "Cancelled" },
            { value: "all", label: "All" },
          ]}
        />
      </div>
      <p className="ad-note" style={{ margin: "-4px 0 14px" }}>
        "Active" includes plans bought to start after the current one ends; "Running now" is only those in effect today.
      </p>
      <Notice text={notice} onClose={() => setNotice(null)} />
      {error && !data ? (
        <LoadError error={error} onRetry={reload} />
      ) : !data ? (
        <Loading />
      ) : data.subscriptions.length === 0 ? (
        <Empty>No plans in this list.</Empty>
      ) : (
        <>
          <div className="ad-table-wrap">
            <table className="ad-table">
              <thead>
                <tr>
                  <th scope="col">Account</th>
                  <th scope="col">Plan</th>
                  <th scope="col">Status</th>
                  <th scope="col">From</th>
                  <th scope="col">To</th>
                  <th scope="col">How</th>
                  <th scope="col">
                    <span className="ad-sr">Actions</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {data.subscriptions.map((s) => (
                  <tr key={s.id}>
                    <td>
                      <Link className="ad-rowlink" to={`/admin/users/${s.user_id}`}>
                        {s.email ?? `Account ${s.user_id}`}
                      </Link>
                    </td>
                    <td className="nowrap">{s.plan_name}</td>
                    <td>
                      <Status value={s.current ? "current" : s.status} label={s.current ? "Running" : s.status === "active" ? "Starts later" : undefined} />
                    </td>
                    <td className="nowrap">{date(s.starts_at)}</td>
                    <td className="nowrap">{date(s.ends_at)}</td>
                    <td>
                      {s.payment_id ? "Paid" : "Given"}
                      {s.note && <span className="ad-cellsub">{s.note}</span>}
                    </td>
                    <td className="ad-actions-cell">
                      {s.status === "active" && (
                        <button type="button" className="ad-linkbtn" onClick={() => setCancel(s)}>
                          Cancel
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <PageNav page={page} per={PER} total={data.total} onPage={(p) => set("page", String(p))} label="Plan pages" />
        </>
      )}
      <CancelSubscription
        sub={cancel}
        onClose={() => setCancel(null)}
        onDone={() => {
          setCancel(null);
          setNotice("Plan cancelled. The account is back on the Free allowance.");
          reload();
        }}
      />
    </>
  );
}

function Payments() {
  const { params, page, set } = useListParams();
  const status = params.get("status") ?? "";
  const q = params.get("q") ?? "";
  const [typed, setTyped] = useState(q);
  useEffect(() => {
    if (typed === q) return;
    const t = window.setTimeout(() => set("q", typed.trim()), 350);
    return () => window.clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [typed]);
  const { data, error, reload } = useLoad<{ total: number; payments: Payment[] }>(
    `/admin/payments?${new URLSearchParams({ status, q, page: String(page), per: String(PER) })}`,
  );
  const [refund, setRefund] = useState<Payment | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  return (
    <>
      <div className="ad-toolbar">
        <div className="ad-search">
          <IconSearch />
          <label htmlFor="ad-pay-q" className="ad-sr">
            Search payments
          </label>
          <input id="ad-pay-q" type="search" placeholder="Order id, payment id or email" value={typed} onChange={(e) => setTyped(e.target.value)} />
        </div>
        <Seg
          label="Payment status"
          value={status}
          onChange={(v) => set("status", v)}
          options={[
            { value: "", label: "All" },
            { value: "paid", label: "Paid" },
            { value: "partially_refunded", label: "Part refunded" },
            { value: "refunded", label: "Refunded" },
            { value: "failed", label: "Failed" },
            { value: "created", label: "Not finished" },
          ]}
        />
      </div>
      <Notice text={notice} onClose={() => setNotice(null)} />
      {error && !data ? (
        <LoadError error={error} onRetry={reload} />
      ) : !data ? (
        <Loading />
      ) : data.payments.length === 0 ? (
        <Empty>{q || status ? "No payments match." : "No payments yet."}</Empty>
      ) : (
        <>
          <div className="ad-table-wrap">
            <table className="ad-table">
              <thead>
                <tr>
                  <th scope="col">Date</th>
                  <th scope="col">Account</th>
                  <th scope="col">Plan</th>
                  <th scope="col" className="num">Amount</th>
                  <th scope="col">Status</th>
                  <th scope="col">Order / payment</th>
                  <th scope="col">
                    <span className="ad-sr">Actions</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {data.payments.map((p) => (
                  <tr key={p.id}>
                    <td className="nowrap">{dateTime(p.paid_at ?? p.created_at)}</td>
                    <td>
                      <Link className="ad-rowlink" to={`/admin/users/${p.user_id}`}>
                        {p.email ?? `Account ${p.user_id}`}
                      </Link>
                    </td>
                    <td className="nowrap">{typeof p.plan === "string" ? p.plan : p.plan.name}</td>
                    <td className="num">
                      {money(p.amount_minor, p.currency)}
                      {p.refunded_minor > 0 && <span className="ad-cellsub">{money(p.refunded_minor, p.currency)} refunded</span>}
                    </td>
                    <td>
                      <Status value={p.status} />
                      {p.failure_reason && <span className="ad-cellsub">{p.failure_reason}</span>}
                    </td>
                    <td className="ad-mono">
                      {p.order_id}
                      {p.payment_id && <span className="ad-cellsub ad-mono">{p.payment_id}</span>}
                    </td>
                    <td className="ad-actions-cell">
                      {(p.status === "paid" || p.status === "partially_refunded") && (
                        <button type="button" className="ad-linkbtn" onClick={() => setRefund(p)}>
                          Refund
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <PageNav page={page} per={PER} total={data.total} onPage={(pg) => set("page", String(pg))} label="Payment pages" />
        </>
      )}
      <RefundPayment
        pay={refund}
        onClose={() => setRefund(null)}
        onDone={() => {
          setRefund(null);
          setNotice("Refund sent to Razorpay. It shows in Refunds; the bank usually takes 5 to 7 days.");
          reload();
        }}
      />
    </>
  );
}

interface Refund {
  id: number;
  payment_id: number;
  provider_refund_id: string | null;
  amount_minor: number;
  status: string;
  reason: string;
  created_at: string;
  order_id: string;
  currency: string;
  email: string | null;
}

function Refunds() {
  const { page, set } = useListParams();
  const { data, error, reload } = useLoad<{ refunds: Refund[] }>(`/admin/refunds?page=${page}&per=${PER}`);
  if (error && !data) return <LoadError error={error} onRetry={reload} />;
  if (!data) return <Loading />;
  if (data.refunds.length === 0 && page === 1) return <Empty>No refunds yet.</Empty>;
  return (
    <>
      <div className="ad-table-wrap">
        <table className="ad-table">
          <thead>
            <tr>
              <th scope="col">Date</th>
              <th scope="col">Account</th>
              <th scope="col" className="num">Amount</th>
              <th scope="col">Status</th>
              <th scope="col">Reason</th>
              <th scope="col">Order / refund</th>
            </tr>
          </thead>
          <tbody>
            {data.refunds.map((r) => (
              <tr key={r.id}>
                <td className="nowrap">{dateTime(r.created_at)}</td>
                <td>{r.email ?? "Deleted account"}</td>
                <td className="num">{money(r.amount_minor, r.currency)}</td>
                <td>
                  <Status value={r.status} />
                </td>
                <td>{r.reason}</td>
                <td className="ad-mono">
                  {r.order_id}
                  {r.provider_refund_id && <span className="ad-cellsub ad-mono">{r.provider_refund_id}</span>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {/* The refunds endpoint doesn't return a total, so paging is previous/next only. */}
      <nav className="ad-pagenav" aria-label="Refund pages">
        <span className="ad-count">Page {page}</span>
        <button type="button" className="btn" onClick={() => set("page", String(page - 1))} disabled={page <= 1}>
          Previous
        </button>
        <button type="button" className="btn" onClick={() => set("page", String(page + 1))} disabled={data.refunds.length < PER}>
          Next
        </button>
      </nav>
    </>
  );
}

function Invoices() {
  const { page, set } = useListParams();
  const { data, error, reload } = useLoad<{ total: number; invoices: Invoice[] }>(`/admin/invoices?page=${page}&per=${PER}`);
  const [busy, setBusy] = useState<number | null>(null);
  const [failed, setFailed] = useState<string | null>(null);
  async function get(inv: Invoice) {
    setBusy(inv.id);
    setFailed(null);
    const err = await downloadPdf(`/admin/invoices/${inv.id}/pdf`, inv.number);
    setBusy(null);
    if (err) setFailed(`${inv.number} didn't download. ${err}`);
  }
  if (error && !data) return <LoadError error={error} onRetry={reload} />;
  if (!data) return <Loading label="Loading receipts and invoices" />;
  if (data.total === 0) return <Empty>No receipts or invoices yet. One is issued automatically for every confirmed payment.</Empty>;
  return (
    <>
      <p className="ad-note" style={{ margin: "-4px 0 14px" }}>
        One is issued for every confirmed payment, numbered in order and never changed. Refunds don't change the original document.
      </p>
      <div aria-live="polite">
        {failed && (
          <p className="ad-save-err ad-dl-err" role="alert">
            {failed}
          </p>
        )}
      </div>
      <div className="ad-table-wrap">
        <table className="ad-table">
          <thead>
            <tr>
              <th scope="col">Number</th>
              <th scope="col">Issued</th>
              <th scope="col">Billed to</th>
              <th scope="col">Type</th>
              <th scope="col" className="num">Total</th>
              <th scope="col">
                <span className="ad-sr">Download</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {data.invoices.map((inv) => {
              const tax = Object.entries(inv.tax);
              return (
                <tr key={inv.id}>
                  <td className="ad-mono nowrap">{inv.number}</td>
                  <td className="nowrap">{dateTime(inv.issued_at)}</td>
                  <td>
                    {inv.customer_name || inv.email || "Deleted account"}
                    {inv.customer_name && inv.email && <span className="ad-cellsub">{inv.email}</span>}
                  </td>
                  <td className="nowrap">{INVOICE_KIND[inv.kind] ?? inv.kind}</td>
                  <td className="num">
                    {money(inv.total_minor, inv.currency)}
                    {tax.length > 0 && (
                      <span className="ad-cellsub">
                        incl. {tax.map(([k, t]) => `${k.toUpperCase()} ${money(t.amount_minor, inv.currency)}`).join(", ")}
                      </span>
                    )}
                  </td>
                  <td className="ad-actions-cell">
                    <button
                      type="button"
                      className="ad-linkbtn ad-dl"
                      onClick={() => get(inv)}
                      disabled={busy === inv.id}
                      aria-label={`Download ${inv.number} as PDF`}
                    >
                      <IconDownload width={15} height={15} />
                      {busy === inv.id ? "Preparing…" : "PDF"}
                    </button>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <PageNav page={page} per={PER} total={data.total} onPage={(p) => set("page", String(p))} label="Invoice pages" />
    </>
  );
}

const TABS = [
  { to: "subscriptions", label: "Plans bought" },
  { to: "payments", label: "Payments" },
  { to: "refunds", label: "Refunds" },
  { to: "invoices", label: "Receipts & invoices" },
];

export default function Billing() {
  const { tab } = useParams();
  const tabsRef = useRef<HTMLElement>(null);
  // On phones the tab row scrolls sideways: keep the open tab in view.
  useEffect(() => {
    const el = tabsRef.current?.querySelector<HTMLElement>("a.active");
    const nav = tabsRef.current;
    if (el && nav) nav.scrollLeft = Math.max(0, el.offsetLeft - nav.offsetLeft - 16);
  }, [tab]);
  if (!TABS.some((t) => t.to === tab)) return <Navigate to="/admin/billing/payments" replace />;
  return (
    <>
      <SectionHead title="Billing" sub="Payments through Razorpay, the plans they started, refunds, and the receipts issued for them. Amounts are in each payment's own currency." />
      <nav className="ad-tabs" aria-label="Billing lists" ref={tabsRef}>
        {TABS.map((t) => (
          <NavLink key={t.to} to={`/admin/billing/${t.to}`} className={({ isActive }) => (isActive ? "active" : "")}>
            {t.label}
          </NavLink>
        ))}
      </nav>
      {tab === "subscriptions" ? (
        <Subscriptions key="s" />
      ) : tab === "payments" ? (
        <Payments key="p" />
      ) : tab === "invoices" ? (
        <Invoices key="i" />
      ) : (
        <Refunds key="r" />
      )}
    </>
  );
}
