// /pricing: the Free allowance next to each paid plan, and buying one through Razorpay Checkout.
// Prices and allowances come from GET /billing/plans; the browser never sends or works out a price.
import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { PageHeader } from "../components/common";
import { useAuth } from "../auth/AuthContext";
import GoogleButton from "../auth/GoogleButton";
import { call } from "../auth/http";
import { allowanceText, date, money, type Period } from "../auth/format";
import { loadRazorpay, type RazorpaySuccess } from "../auth/razorpay";
import { openCashfree } from "../auth/cashfree";
import { IconCheck } from "../components/icons";
import "./pricing.css";

interface Allowance {
  enabled: boolean;
  limit: number | null;
  period: Period;
  custom_days: number | null;
}
interface Plan {
  code: string;
  name: string;
  description: string;
  price_minor: number;
  /** What checkout charges; higher than price_minor only when GST is added on top. */
  charge_minor?: number;
  gst_added_percent?: number | null;
  currency: string;
  period_days: number;
  allowances: Record<string, Allowance>;
}
interface PlansResponse {
  enabled: boolean;
  gateway?: "razorpay" | "cashfree";
  mode?: "test" | "live";
  plans: Plan[];
  free: Record<string, Allowance>;
  features: Record<string, string>;
}
interface CashfreeCheckout {
  gateway: "cashfree";
  mode: "test" | "live";
  order_id: string;
  payment_session_id: string;
}

interface Checkout {
  key_id: string;
  order_id: string;
  amount: number;
  currency: string;
  name: string;
  description: string;
  prefill: { email: string; name: string };
}

type Status =
  | { kind: "idle" }
  | { kind: "starting"; plan: string }
  | { kind: "open"; plan: string }
  | { kind: "verifying"; plan: string }
  | { kind: "paid"; plan: string }
  | { kind: "pending"; plan: string; detail: string }
  | { kind: "dismissed"; plan: string }
  | { kind: "failed"; plan: string; detail: string };

/** The allowance a plan gives for a feature: the plan's own, or the Free one it leaves in place. */
function effective(plan: Plan | null, free: Record<string, Allowance>, feature: string): { a: Allowance | undefined; fromPlan: boolean } {
  const own = plan?.allowances[feature];
  return own ? { a: own, fromPlan: true } : { a: free[feature], fromPlan: false };
}

function cellText(a: Allowance | undefined): string {
  if (!a) return "Unlimited";
  return allowanceText(a);
}

export default function Pricing() {
  const { user, usage, config, signIn, refreshUsage } = useAuth();
  const [data, setData] = useState<PlansResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);
  const [status, setStatus] = useState<Status>({ kind: "idle" });
  // GST place of supply: only asked for when the seller issues GST invoices (GET /config/states says so).
  const [gst, setGst] = useState<{ on: boolean; states: { code: string; name: string }[] }>({ on: false, states: [] });
  const [billingState, setBillingState] = useState("");
  const [phone, setPhone] = useState("");
  const [params, setParams] = useSearchParams();
  const cfOrder = params.get("cf_order");

  // Back from Cashfree's page: ask our server (which asks Cashfree) how the payment ended.
  useEffect(() => {
    if (!cfOrder || !user) return;
    let live = true;
    setStatus({ kind: "verifying", plan: "" });
    call<{ status: "paid" | "pending" | "failed"; detail?: string }>("/billing/cashfree/confirm", { method: "POST", body: { order_id: cfOrder } }).then(
      async (v) => {
        if (!live) return;
        setParams({}, { replace: true });
        if (v.ok && v.data.status === "paid") {
          setStatus({ kind: "paid", plan: "" });
          await refreshUsage();
        } else if (v.ok && v.data.status === "pending") {
          setStatus({ kind: "pending", plan: "", detail: v.data.detail || "We're still waiting for Cashfree to confirm this payment." });
        } else {
          setStatus({ kind: "failed", plan: "", detail: v.ok ? v.data.detail || "The payment didn't go through. Nothing was charged." : v.detail });
        }
      },
    );
    return () => {
      live = false;
    };
  }, [cfOrder, user, refreshUsage, setParams]);

  useEffect(() => {
    const ctl = new AbortController();
    call<{ gst: boolean; states: { code: string; name: string }[] }>("/config/states", { signal: ctl.signal }).then((r) => {
      if (r.ok) setGst({ on: !!r.data.gst, states: r.data.states ?? [] });
    });
    return () => ctl.abort();
  }, []);

  useEffect(() => {
    const ctl = new AbortController();
    call<PlansResponse>("/billing/plans", { signal: ctl.signal }).then((r) => {
      if (r.ok) {
        setData(r.data);
        setError(null);
      } else if (r.status !== -1) setError(r.detail);
    });
    return () => ctl.abort();
  }, [attempt]);

  const current = usage?.plan ?? null;
  const cashfree = data?.gateway === "cashfree";
  const busy = status.kind === "starting" || status.kind === "open" || status.kind === "verifying";

  async function buy(plan: Plan) {
    if (!user) {
      signIn("/pricing");
      return;
    }
    setStatus({ kind: "starting", plan: plan.code });
    const body: { plan: string; billing_state?: string; phone?: string } = { plan: plan.code };
    if (gst.on && billingState) body.billing_state = billingState;
    if (cashfree) body.phone = phone;
    const r = await call<Checkout | CashfreeCheckout>("/billing/checkout", { method: "POST", body });
    if (!r.ok) {
      setStatus({ kind: "failed", plan: plan.code, detail: r.detail });
      return;
    }
    if ("payment_session_id" in r.data) {
      try {
        setStatus({ kind: "open", plan: plan.code });
        await openCashfree(r.data.payment_session_id, r.data.mode);
      } catch {
        setStatus({ kind: "failed", plan: plan.code, detail: "The payment page couldn't load. Check your connection (or an ad blocker) and try again." });
      }
      return;
    }
    try {
      await loadRazorpay();
    } catch {
      setStatus({
        kind: "failed",
        plan: plan.code,
        detail: "The payment window couldn't load. Check your connection (or an ad blocker) and try again.",
      });
      return;
    }
    const o = r.data as Checkout;
    let settled = false;
    const rzp = new window.Razorpay!({
      key: o.key_id,
      order_id: o.order_id,
      amount: o.amount,
      currency: o.currency,
      name: o.name,
      description: o.description,
      prefill: o.prefill,
      theme: { color: "#16150f" },
      handler: async (resp: RazorpaySuccess) => {
        settled = true;
        setStatus({ kind: "verifying", plan: plan.code });
        const v = await call<{ status: "paid" | "pending"; detail?: string }>("/billing/verify", {
          method: "POST",
          body: {
            razorpay_order_id: resp.razorpay_order_id,
            razorpay_payment_id: resp.razorpay_payment_id,
            razorpay_signature: resp.razorpay_signature,
          },
        });
        if (v.ok && v.data.status === "paid") {
          setStatus({ kind: "paid", plan: plan.code });
          await refreshUsage();
        } else if (v.ok) {
          setStatus({
            kind: "pending",
            plan: plan.code,
            detail: v.data.detail || "Payment received; we're confirming it with the bank.",
          });
        } else {
          setStatus({ kind: "failed", plan: plan.code, detail: v.detail });
        }
      },
      modal: {
        ondismiss: () => {
          if (!settled) setStatus({ kind: "dismissed", plan: plan.code });
        },
      },
    });
    rzp.on("payment.failed", (f) => {
      settled = true;
      setStatus({
        kind: "failed",
        plan: plan.code,
        detail: f.error?.description || "The payment didn't go through. Nothing was charged.",
      });
    });
    setStatus({ kind: "open", plan: plan.code });
    rzp.open();
  }

  if (error && !data) {
    return (
      <div className="pr-page">
        <PageHeader title="Plans" />
        <div className="pr-error" role="alert">
          <p>Plans didn't load. {error}</p>
          <button type="button" className="btn" onClick={() => { setError(null); setAttempt((a) => a + 1); }}>
            Try again
          </button>
        </div>
      </div>
    );
  }

  if (!data) {
    return (
      <div className="pr-page">
        <PageHeader title="Plans" />
        <div className="pr-skel" role="status" aria-label="Loading plans">
          <span />
          <span />
          <span />
        </div>
      </div>
    );
  }

  const plans = data.enabled ? data.plans : [];
  const features = Object.entries(data.features);
  const planName = (code: string) => data.plans.find((p) => p.code === code)?.name ?? "your plan";

  const buyLabel = (p: Plan) => {
    if (status.kind !== "idle" && "plan" in status && status.plan === p.code) {
      if (status.kind === "starting") return "Starting checkout…";
      if (status.kind === "open") return "Payment window open…";
      if (status.kind === "verifying") return "Confirming payment…";
    }
    if (!user) return `Sign in to buy`;
    if (current?.code === p.code) return `Add ${p.period_days} more days`;
    return `Buy ${p.name}`;
  };

  const buyArea = (p: Plan) => (
    <div className="pr-buy">
      <button type="button" className="btn btn-primary" onClick={() => buy(p)} disabled={busy}>
        {buyLabel(p)}
      </button>
      {user && current && current.code !== p.code && (
        <p className="pr-buy-note">Starts now and replaces {current.name}.</p>
      )}
      {user && current?.code === p.code && <p className="pr-buy-note">Added after your current plan ends on {date(current.ends_at)}.</p>}
    </div>
  );

  const freeHead = () => (
    <>
      <span className="pr-name">Free</span>
      <span className="pr-price">{money(0, plans[0]?.currency ?? "INR")}</span>
      <span className="pr-term">Always, with a Google account</span>
      <div className="pr-buy">
        {!user ? (
          config?.google_sign_in ? (
            <GoogleButton onClick={() => signIn("/pricing")} />
          ) : null
        ) : !current ? (
          <p className="pr-current">
            <IconCheck width={16} height={16} /> Your current plan
          </p>
        ) : null}
      </div>
    </>
  );

  const planHead = (p: Plan) => (
    <>
      <span className="pr-name">{p.name}</span>
      <span className="pr-price">{money(p.price_minor, p.currency)}</span>
      {p.gst_added_percent != null && p.charge_minor != null && p.charge_minor !== p.price_minor && (
        <span className="pr-term">
          + {p.gst_added_percent}% GST: {money(p.charge_minor, p.currency)} in total
        </span>
      )}
      <span className="pr-term">
        One payment for {p.period_days} days. Doesn't renew by itself.
      </span>
      {p.description && <span className="pr-desc">{p.description}</span>}
      {current?.code === p.code && (
        <p className="pr-current">
          <IconCheck width={16} height={16} /> Your plan, until {date(current.ends_at)}
        </p>
      )}
      {buyArea(p)}
    </>
  );

  return (
    <div className="pr-page">
      <PageHeader
        title="Plans"
        subtitle="Start free. When you need more, pay once for a set number of days. No subscription, nothing renews by itself."
      />

      <div className="pr-status" role="status" aria-live="polite">
        {status.kind === "paid" && (
          <div className="pr-msg pr-msg-ok">
            <IconCheck width={18} height={18} />
            <p>
              <strong>{planName(status.plan)} is active.</strong> Your new allowances apply now.{" "}
              <Link to="/account">See your allowances</Link>
            </p>
          </div>
        )}
        {status.kind === "pending" && (
          <div className="pr-msg">
            <p>
              <strong>Payment received.</strong> {status.detail} Your plan starts as soon as the bank confirms it, usually within a
              few minutes. <Link to="/account">Check your account</Link>
            </p>
          </div>
        )}
        {status.kind === "dismissed" && (
          <div className="pr-msg">
            <p>
              Checkout was closed before the payment finished. If money did leave your account, the plan starts by itself once the
              bank confirms it. Otherwise nothing was charged.
            </p>
            <button type="button" className="pr-msg-x" onClick={() => setStatus({ kind: "idle" })}>
              Dismiss
            </button>
          </div>
        )}
        {status.kind === "failed" && (
          <div className="pr-msg pr-msg-err" role="alert">
            <p>
              <strong>Payment not completed.</strong> {status.detail}
            </p>
            <button type="button" className="pr-msg-x" onClick={() => setStatus({ kind: "idle" })}>
              Dismiss
            </button>
          </div>
        )}
      </div>

      {!data.enabled && (
        <div className="pr-closed">
          <h2>Paid plans aren't available yet.</h2>
          <p>Everything Landed offers today is on the Free allowance below. Paid plans will appear here when they open.</p>
        </div>
      )}
      {data.enabled && plans.length === 0 && (
        <div className="pr-closed">
          <h2>No paid plans right now.</h2>
          <p>The Free allowance below is what's available today.</p>
        </div>
      )}

      {plans.length > 0 && (
        <div className="pr-checkout">
          {cashfree && user && (
            <div className="pr-state">
              <label htmlFor="pr-phone">Mobile number</label>
              <input
                id="pr-phone"
                type="tel"
                inputMode="numeric"
                autoComplete="tel-national"
                maxLength={10}
                value={phone}
                onChange={(e) => setPhone(e.target.value.replace(/\D/g, ""))}
                disabled={busy}
                aria-describedby="pr-phone-help"
              />
              <p id="pr-phone-help">The payment provider needs a 10-digit Indian mobile number for the receipt. It isn't used for anything else.</p>
            </div>
          )}
          {gst.on && user && (
            <div className="pr-state">
              <label htmlFor="pr-state">
                Your billing state <span className="pr-opt">(optional)</span>
              </label>
              <select id="pr-state" value={billingState} onChange={(e) => setBillingState(e.target.value)} disabled={busy} aria-describedby="pr-state-help">
                <option value="">Not specified</option>
                {gst.states.map((st) => (
                  <option key={st.code} value={st.code}>
                    {st.name}
                  </option>
                ))}
              </select>
              <p id="pr-state-help">
                It only decides how GST is split on your invoice: CGST and SGST if you're in the seller's state (or leave this
                blank), IGST if you're in another state. The price is the same either way.
              </p>
            </div>
          )}
          <p className="pr-agree">
            By paying you agree to the <Link to="/terms">Terms of service</Link>, the <Link to="/refunds">Refund &amp; cancellation policy</Link>{" "}
            and the <Link to="/pricing-terms">Pricing &amp; subscription terms</Link>.
          </p>
        </div>
      )}

      {/* Wide screens: one comparison table. */}
      <div className="pr-table-wrap">
        <table className={"pr-table" + (plans.length === 0 ? " pr-free-only" : "")}>
          <caption className="pr-sr">Free allowance compared with paid plans</caption>
          <thead>
            <tr>
              <td className="pr-corner">
                <p>
                  A plan sets new limits for the features it lists. Everything else stays on the Free allowance.
                </p>
              </td>
              <th scope="col" className="pr-col pr-col-free">
                {freeHead()}
              </th>
              {plans.map((p) => (
                <th key={p.code} scope="col" className={"pr-col" + (current?.code === p.code ? " is-current" : "")}>
                  {planHead(p)}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {features.map(([key, label]) => (
              <tr key={key}>
                <th scope="row">{label}</th>
                <td className="pr-cell">{cellText(data.free[key])}</td>
                {plans.map((p) => {
                  const { a, fromPlan } = effective(p, data.free, key);
                  return (
                    <td key={p.code} className={"pr-cell" + (fromPlan ? " is-plan" : " is-same")}>
                      {cellText(a)}
                      {!fromPlan && <span className="pr-sr"> (same as Free)</span>}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {/* Phones: each plan as its own block with the features it changes first. */}
      <div className="pr-stack">
        <section className="pr-block" aria-label="Free">
          <div className="pr-block-head">
            {freeHead()}
          </div>
          <ul>
            {features.map(([key, label]) => (
              <li key={key}>
                <span>{label}</span>
                <strong>{cellText(data.free[key])}</strong>
              </li>
            ))}
          </ul>
        </section>
        {plans.map((p) => {
          const changed = features.filter(([k]) => p.allowances[k]);
          return (
            <section key={p.code} className={"pr-block" + (current?.code === p.code ? " is-current" : "")} aria-label={p.name}>
              <div className="pr-block-head">
                {planHead(p)}
              </div>
              <ul>
                {changed.map(([key, label]) => (
                  <li key={key}>
                    <span>{label}</span>
                    <strong>{cellText(p.allowances[key])}</strong>
                  </li>
                ))}
              </ul>
              {changed.length < features.length && <p className="pr-rest">Everything else: same as Free.</p>}
            </section>
          );
        })}
      </div>

      <p className="pr-fine">
        Payments are handled by Razorpay; Landed never sees your card, UPI or bank
        details. Buying the plan you already have adds its days after your current plan ends.
      </p>
    </div>
  );
}
