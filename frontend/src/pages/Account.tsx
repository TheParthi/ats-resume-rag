// /account: who you are, which plan you're on and what's left of it (one ink panel), then payments, Gmail and
// the account-wide actions (sign out everywhere, download the data, delete the account).
// Signed out: one sign-in control beside what a free account holds. The tools need an account, so nothing here
// may suggest they work without one.
import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import Dialog from "../components/Dialog";
import { useAuth, type FeatureUsage } from "../auth/AuthContext";
import AllowanceBoard, { allowanceSummary } from "../auth/AllowanceBoard";
import { Avatar } from "../auth/AccountMenu";
import GoogleButton from "../auth/GoogleButton";
import { call } from "../auth/http";
import { date, money } from "../auth/format";
import { signinErrorMessage } from "../auth/signinErrors";
import { downloadPdf, INVOICE_KIND, type Invoice } from "../auth/invoices";
import "./account.css";

interface Billing {
  subscriptions: { id: number; status: string; starts_at: string; ends_at: string; payment_id: number | null; plan_name: string; plan_code: string }[];
  payments: {
    id: number;
    plan: string;
    amount_minor: number;
    currency: string;
    status: string;
    refunded_minor: number;
    created_at: string;
    paid_at: string | null;
  }[];
}

const PAY_STATUS: Record<string, string> = {
  paid: "Paid",
  failed: "Failed",
  refunded: "Refunded",
  partially_refunded: "Partly refunded",
  created: "Not finished",
};
const SUB_STATUS: Record<string, string> = {
  active: "Active",
  replaced: "Replaced by a newer plan",
  refunded: "Ended (refunded)",
  cancelled: "Cancelled",
};

const CONFIRM = "DELETE MY ACCOUNT";

const IconDownload = () => (
  <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth={1.7} strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d="M12 4v11M7 10l5 5 5-5M5 20h14" />
  </svg>
);

function LoadError({ text, onRetry }: { text: string; onRetry: () => void }) {
  return (
    <div className="ac-load-error" role="alert">
      <span>{text}</span>
      <button type="button" className="btn" onClick={onRetry}>
        Try again
      </button>
    </div>
  );
}

function Skeleton({ label, rows }: { label: string; rows: number }) {
  return (
    <div className="ac-skel" role="status" aria-label={label}>
      {Array.from({ length: rows }, (_, i) => (
        <span key={i} />
      ))}
    </div>
  );
}

/** What just happened: a sign-in or a Gmail connection that came back from Google. Shown at the top, where the
    page opens. Only real failures use the error colour; a closed beta or a cancelled sign-in is information. */
const CALM = new Set(["signups_closed", "cancelled", "access_denied"]);

function Notice() {
  const [params, setParams] = useSearchParams();
  const signin = params.get("signin_error");
  const gmailError = params.get("gmail_error");
  let text = signinErrorMessage(signin);
  let bad = !!text && !CALM.has(signin!);
  if (signin === "signups_closed") text = "That Google account doesn't have a Landed account yet.";
  if (!text && params.get("gmail") === "connected") text = "Gmail connected. Landed can now send emails you approve, one at a time.";
  if (!text && gmailError) {
    text = GMAIL_ERRORS[gmailError] ?? "Gmail wasn't connected. Please try again.";
    bad = gmailError !== "cancelled";
  }
  if (!text) return null;
  return (
    <div className={"ac-notice" + (bad ? " is-bad" : "")} role={bad ? "alert" : "status"}>
      <p>{text}</p>
      <button
        type="button"
        className="btn"
        onClick={() => {
          for (const k of ["signin_error", "gmail", "gmail_error"]) params.delete(k);
          setParams(params, { replace: true });
        }}
      >
        Dismiss
      </button>
    </div>
  );
}

/** Payments, their receipts and the plan history: one section, one empty state. A receipt belongs to a payment,
    so its download sits in that payment's row. */
function Payments() {
  const [bill, setBill] = useState<{ data: Billing | null; error: string | null }>({ data: null, error: null });
  const [inv, setInv] = useState<{ list: Invoice[] | null; error: string | null }>({ list: null, error: null });
  const [attempt, setAttempt] = useState(0);
  const [busy, setBusy] = useState<number | null>(null);
  const [failed, setFailed] = useState<string | null>(null);
  useEffect(() => {
    const ctl = new AbortController();
    call<Billing>("/me/billing", { signal: ctl.signal }).then((r) => {
      if (r.ok) setBill({ data: r.data, error: null });
      else if (r.status !== -1) setBill({ data: null, error: r.detail });
    });
    call<{ invoices: Invoice[] }>("/me/invoices", { signal: ctl.signal }).then((r) => {
      if (r.ok) setInv({ list: r.data.invoices, error: null });
      else if (r.status !== -1) setInv({ list: null, error: r.detail });
    });
    return () => ctl.abort();
  }, [attempt]);

  function retry() {
    setBill({ data: null, error: null });
    setInv({ list: null, error: null });
    setAttempt((a) => a + 1);
  }
  async function get(i: Invoice) {
    setBusy(i.id);
    setFailed(null);
    const err = await downloadPdf(`/me/invoices/${i.id}/pdf`, i.number);
    setBusy(null);
    if (err) setFailed(`${i.number} didn't download. ${err}`);
  }

  if (bill.error) return <LoadError text={`Your payments didn't load. ${bill.error}`} onRetry={retry} />;
  if (!bill.data || (!inv.list && !inv.error)) return <Skeleton label="Loading your payments" rows={1} />;

  const { payments, subscriptions } = bill.data;
  const receipts = inv.list ?? [];
  const receiptRow = (i: Invoice) => (
    <div className="ac-receipt" key={i.id}>
      <span>
        {INVOICE_KIND[i.kind] ?? "Receipt"} {i.number}, {date(i.issued_at)}
      </span>
      <button type="button" className="btn" onClick={() => get(i)} disabled={busy === i.id} aria-label={`Download ${i.number} as PDF`}>
        <IconDownload />
        {busy === i.id ? "Preparing…" : "Download PDF"}
      </button>
    </div>
  );
  // Receipts outlive the payment row they came from; anything unmatched is still listed.
  const loose = receipts.filter((i) => !payments.some((p) => p.id === i.payment_id));

  if (payments.length === 0 && subscriptions.length === 0 && receipts.length === 0 && !inv.error) {
    return <p className="ac-quiet">You haven't paid for anything. If you buy a plan, the payment and its receipt appear here.</p>;
  }
  return (
    <>
      {inv.error && <LoadError text={`Your receipts didn't load. ${inv.error}`} onRetry={retry} />}
      <div aria-live="polite">{failed && <p className="ac-field-error">{failed}</p>}</div>
      {(payments.length > 0 || loose.length > 0) && (
        <ul className="ac-list-rows">
          {payments.map((p) => (
            <li key={p.id}>
              <div className="ac-pay">
                <strong>{p.plan}</strong>
                <span className="ac-amount">{money(p.amount_minor, p.currency)}</span>
                <span className="ac-quiet">{date(p.paid_at ?? p.created_at)}</span>
                <span className={"ac-quiet ac-pay-status" + (p.status === "failed" ? " is-bad" : "")}>
                  {PAY_STATUS[p.status] ?? p.status}
                  {p.refunded_minor > 0 && p.status !== "refunded" && `, ${money(p.refunded_minor, p.currency)} back`}
                </span>
              </div>
              {receipts.filter((i) => i.payment_id === p.id).map(receiptRow)}
            </li>
          ))}
          {loose.map((i) => (
            <li key={"r" + i.id}>
              <div className="ac-pay">
                <strong>{INVOICE_KIND[i.kind] ?? "Receipt"}</strong>
                <span className="ac-amount">{money(i.total_minor, i.currency)}</span>
              </div>
              {receiptRow(i)}
            </li>
          ))}
        </ul>
      )}
      {subscriptions.length > 0 && (
        <>
          <h3 className="ac-h3">Plan history</h3>
          <ul className="ac-list-rows">
            {subscriptions.map((s) => (
              <li key={s.id} className="ac-sub">
                <strong>{s.plan_name}</strong>
                <span className="ac-quiet">
                  {date(s.starts_at)} to {date(s.ends_at)}
                </span>
                <span>
                  {SUB_STATUS[s.status] ?? s.status}
                  {s.payment_id === null && ", given by Landed"}
                </span>
              </li>
            ))}
          </ul>
        </>
      )}
    </>
  );
}

function DeleteAccount({ isOwner }: { isOwner: boolean }) {
  const { refresh } = useAuth();
  const [open, setOpen] = useState(false);
  const [typed, setTyped] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const close = () => {
    if (busy) return;
    setOpen(false);
    setTyped("");
    setError(null);
  };
  async function submit() {
    setBusy(true);
    setError(null);
    const r = await call<{ ok: boolean }>("/me/delete", { method: "POST", body: { confirm: typed } });
    if (r.ok) {
      setOpen(false);
      await refresh();
      window.location.assign("/");
      return;
    }
    setBusy(false);
    setError(r.detail);
  }
  return (
    <div className="ac-action ac-danger">
      <div>
        <h3>Delete account</h3>
        <p>
          {isOwner
            ? "The owner account can't be deleted from the website."
            : "Removes your name, email, picture and Google link, and signs you out everywhere. This can't be undone."}
        </p>
      </div>
      {!isOwner && (
        <button type="button" className="btn ac-danger-btn" onClick={() => setOpen(true)}>
          Delete account…
        </button>
      )}
      <Dialog
        open={open}
        onClose={close}
        tone="danger"
        dismissable={!busy}
        title="Delete your account?"
        actions={
          <>
            <button type="button" className="btn" onClick={close} disabled={busy}>
              Keep my account
            </button>
            <button type="button" className="btn btn-danger" disabled={typed !== CONFIRM || busy} onClick={submit}>
              {busy ? "Deleting…" : "Delete account"}
            </button>
          </>
        }
      >
        <p>This can't be undone. Deleting your account:</p>
        <ul className="ac-bullets">
          <li>removes your name, email address, profile picture and the link to your Google account,</li>
          <li>signs you out on every device, and ends any plan you have now, without a refund.</li>
        </ul>
        <p className="ac-muted">
          Payment records are kept for accounting and are no longer linked to your account. Receipts already issued keep the
          name and email printed on them, because they are tax records. Usage counts are kept
          under an anonymous code, so signing up again with the same Google account starts from the same counts, not a fresh
          free allowance.
        </p>
        <label htmlFor="ac-confirm">
          Type <strong>{CONFIRM}</strong> to confirm
        </label>
        <input
          id="ac-confirm"
          type="text"
          autoComplete="off"
          spellCheck={false}
          value={typed}
          onChange={(e) => setTyped(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && typed === CONFIRM && !busy) void submit();
          }}
          data-autofocus
          aria-describedby={error ? "ac-del-err" : undefined}
        />
        {error && (
          <p className="ac-field-error" id="ac-del-err" role="alert">
            {error}
          </p>
        )}
      </Dialog>
    </div>
  );
}

interface GmailStatus {
  available: boolean;
  connected: boolean;
  status: "connected" | "reconnect_needed" | "not_connected";
  connected_at: number | null;
}

const GMAIL_ERRORS: Record<string, string> = {
  cancelled: "Gmail wasn't connected: the permission was not given.",
  scope_missing: "Gmail wasn't connected: the “Send email on your behalf” box was not ticked on Google's screen.",
  no_refresh_token: "Gmail wasn't connected: Google didn't give lasting access. Please try again.",
  account_mismatch: "Gmail wasn't connected: you signed in to a different Landed account during the process. Please try again.",
  browser_mismatch: "Gmail wasn't connected: the process was finished in a different browser. Please start again here.",
  invalid_state: "Gmail wasn't connected: the request expired or was already used. Please start again.",
  missing_state: "Gmail wasn't connected: the request expired or was already used. Please start again.",
  missing_code: "Gmail wasn't connected: Google didn't finish the request. Please try again.",
  google_error: "Gmail wasn't connected: Google couldn't be reached or refused the request. Please try again.",
  not_configured: "Gmail connection isn't set up on this server yet.",
};

function GmailConnection() {
  const [st, setSt] = useState<GmailStatus | null>(null);
  const [loadError, setLoadError] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [confirm, setConfirm] = useState(false);

  async function load() {
    const r = await call<GmailStatus>("/me/gmail");
    if (r.ok) {
      setSt(r.data);
      setLoadError(false);
    } else setLoadError(true);
  }
  useEffect(() => {
    const ctl = new AbortController();
    call<GmailStatus>("/me/gmail", { signal: ctl.signal }).then((r) => {
      if (ctl.signal.aborted) return;
      if (r.ok) setSt(r.data);
      else setLoadError(true);
    });
    return () => ctl.abort();
  }, []);

  async function connect() {
    setBusy(true);
    setError(null);
    const r = await call<{ url: string }>("/auth/gmail/start", { method: "POST" });
    if (r.ok) {
      window.location.assign(r.data.url);
      return;
    }
    setBusy(false);
    setError(r.detail);
  }

  async function disconnect() {
    setBusy(true);
    setError(null);
    const r = await call<{ ok: boolean; revoked_at_google: boolean; detail: string | null }>("/me/gmail/disconnect", { method: "POST" });
    setBusy(false);
    if (r.ok) {
      setConfirm(false);
      setNote(r.data.detail ?? "Gmail disconnected. Landed no longer has permission to send from it.");
      await load();
    } else setError(r.detail);
  }

  if (loadError) return <LoadError text="Your Gmail connection status didn't load." onRetry={() => { setLoadError(false); void load(); }} />;
  if (!st) return <Skeleton label="Loading Gmail connection" rows={1} />;
  const reconnect = st.status === "reconnect_needed";
  return (
      <div className="ac-action">
        <div>
          <h3>{st.connected ? "Connected" : reconnect ? "Needs connecting again" : "Not connected"}</h3>
          <p>
            {st.connected
              ? `${st.connected_at ? `Since ${date(new Date(st.connected_at * 1000).toISOString())}. ` : ""}Landed may send an email only after you approve that exact email. It can't read your inbox.`
              : reconnect
                ? "Gmail access expired or was withdrawn. Connect again to send approved emails."
                : st.available
                  ? "Lets Landed send referral emails from your Gmail, only after you approve each one. Landed can't read your inbox."
                  : "Gmail connection isn't available on this server yet."}
          </p>
          {error && <p className="ac-field-error" role="alert">{error}</p>}
          {note && <p role="status">{note}</p>}
        </div>
        {st.connected ? (
          <button type="button" className="btn" onClick={() => setConfirm(true)} disabled={busy}>
            Disconnect Gmail
          </button>
        ) : st.available ? (
          <button type="button" className="btn" onClick={connect} disabled={busy}>
            {busy ? "Opening Google…" : reconnect ? "Connect Gmail again" : "Connect Gmail"}
          </button>
        ) : null}
        <Dialog
          open={confirm}
          onClose={() => !busy && setConfirm(false)}
          dismissable={!busy}
          title="Disconnect Gmail?"
          actions={
            <>
              <button type="button" className="btn" onClick={() => setConfirm(false)} disabled={busy}>
                Cancel
              </button>
              <button type="button" className="btn btn-primary" onClick={disconnect} disabled={busy}>
                {busy ? "Disconnecting…" : "Disconnect"}
              </button>
            </>
          }
        >
          <p>Landed will ask Google to withdraw its permission and delete the access it stored. You can connect again later.</p>
        </Dialog>
      </div>
  );
}

function DataExport() {
  const [bodies, setBodies] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState(false);
  async function go() {
    setBusy(true);
    setError(null);
    setDone(false);
    const day = new Date().toISOString().slice(0, 10);
    const err = await downloadPdf(`/me/export?gmail_bodies=${bodies ? 1 : 0}`, `landed-export-${day}`, ".json");
    setBusy(false);
    if (err) setError(`Your data didn't download. ${err}`);
    else setDone(true);
  }
  return (
    <div className="ac-action">
      <div>
        <h3>Download your data</h3>
        <p>Everything Landed's server keeps for your account, in one JSON file.</p>
        <details className="ac-more">
          <summary>What's in the file</summary>
          <p>
            Tracker records, saved contacts, drafted emails, emails read from Gmail and how they were sorted, payments and
            sign-in history. Never passwords, tokens or keys. Resumes and the resume builder live in this browser, so export
            them from the builder.
          </p>
        </details>
        <label className="ac-check">
          <input type="checkbox" checked={bodies} onChange={(e) => setBodies(e.target.checked)} disabled={busy} />
          Include the text of emails read from Gmail
        </label>
        <div aria-live="polite">
          {error && (
            <p className="ac-field-error" role="alert">
              {error}
            </p>
          )}
          {done && <p>Downloaded. Keep the file somewhere private: it contains your emails and contacts.</p>}
        </div>
      </div>
      <button type="button" className="btn" onClick={go} disabled={busy}>
        {busy ? "Preparing…" : "Download my data"}
      </button>
    </div>
  );
}

function SignOutEverywhere() {
  const { refresh } = useAuth();
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  async function go() {
    setBusy(true);
    setError(null);
    const r = await call<{ ok: boolean; ended: number }>("/auth/logout-all", { method: "POST" });
    setBusy(false);
    if (r.ok) {
      setOpen(false);
      await refresh();
    } else setError(r.detail);
  }
  return (
    <div className="ac-action">
      <div>
        <h3>Sign out on all devices</h3>
        <p>Ends every session, including this one. Use it if you signed in on a shared or lost device.</p>
      </div>
      <button type="button" className="btn" onClick={() => setOpen(true)}>
        Sign out everywhere
      </button>
      <Dialog
        open={open}
        onClose={() => !busy && setOpen(false)}
        dismissable={!busy}
        title="Sign out on all devices?"
        actions={
          <>
            <button type="button" className="btn" onClick={() => setOpen(false)} disabled={busy}>
              Cancel
            </button>
            <button type="button" className="btn btn-primary" onClick={go} disabled={busy}>
              {busy ? "Signing out…" : "Sign out everywhere"}
            </button>
          </>
        }
      >
        <p>You'll be signed out here and on every other phone or computer. Your allowances and plan stay as they are.</p>
        {error && (
          <p className="ac-field-error" role="alert">
            {error}
          </p>
        )}
      </Dialog>
    </div>
  );
}

interface FreeTier {
  free: Record<string, { enabled: boolean; limit: number | null; period: FeatureUsage["period"]; custom_days: number | null }>;
  features: Record<string, string>;
}

/** What a free account holds, read from the same public endpoint as the pricing page. Contact search is left out:
    only some accounts can open it (contacts/access.ts). */
function useFreeTier(): FeatureUsage[] | null {
  const [list, setList] = useState<FeatureUsage[] | null>(null);
  useEffect(() => {
    const ctl = new AbortController();
    call<FreeTier>("/billing/plans", { signal: ctl.signal }).then((r) => {
      if (!r.ok) return;
      setList(
        Object.entries(r.data.features).flatMap(([feature, label]) => {
          const a = r.data.free[feature];
          return a?.enabled && feature !== "contact_search"
            ? [{ feature, label, metered: a.limit !== null, enabled: true, limit: a.limit, used: null, remaining: a.limit, period: a.period, custom_days: a.custom_days, resets_at: null, source: "Free" }]
            : [];
        }),
      );
    });
    return () => ctl.abort();
  }, []);
  return list;
}

function SignedOut() {
  const { config, signIn } = useAuth();
  const free = useFreeTier();
  const [params] = useSearchParams();
  const closed = config?.signups_open === false || params.get("signin_error") === "signups_closed";
  return (
    <div className="ac-page">
      <Notice />
      <section className="ac-door" aria-labelledby="ac-signin-h">
        <h1 id="ac-signin-h">Sign in to&nbsp;Landed</h1>
        <div>
          <p className="ac-lead">
            Your job tracker, saved contacts and allowance stay with your account, so they are the same on your phone and your
            laptop. Resumes stay in the browser you uploaded them in.
          </p>
          {config?.google_sign_in ? (
            <GoogleButton size="lg" onClick={() => signIn("/account")} />
          ) : (
            <p className="ac-lead">Sign-in isn't available right now. Please try again later.</p>
          )}
          {closed && (
            <p className="ac-beta">
              <strong>Landed is in private beta.</strong> If you already have an account, sign in as usual. New accounts aren't
              open yet. <Link to="/contact">Contact us</Link>
            </p>
          )}
          <p className="ac-fine">
            Landed receives only your name, email address and profile picture from Google. <Link to="/privacy">Privacy</Link>
          </p>
        </div>
      </section>
      {free && free.length > 0 && (
        <section className="ac-panel" aria-labelledby="ac-free-h">
          <div className="ac-panel-head">
            <div>
              <h2 id="ac-free-h">What a free account holds</h2>
              <p>Every tick is one use. No card needed.</p>
            </div>
          </div>
          <AllowanceBoard features={free} preview />
        </section>
      )}
    </div>
  );
}

export default function Account() {
  const { loading, user, usage, config, refreshUsage } = useAuth();

  if (loading) {
    return (
      <div className="ac-page ac-loading" role="status" aria-label="Loading your account">
        <span className="ac-bone-name" />
        <span className="ac-bone-panel" />
      </div>
    );
  }
  if (!user) return <SignedOut />;

  const plan = usage?.plan ?? null;
  return (
    <div className="ac-page">
      <Notice />
      <header className="ac-head">
        <Avatar name={user.name} email={user.email} picture={user.picture} size={72} />
        <div>
          <h1>{user.name || "Your account"}</h1>
          {user.email && <p>{user.email}</p>}
        </div>
      </header>

      <section className="ac-panel" aria-labelledby="ac-plan-h">
        <div className="ac-panel-head">
          <div>
            <h2 id="ac-plan-h">{plan ? plan.name : "Free plan"}</h2>
            {plan && <p className="ac-until">Until {date(plan.ends_at)}</p>}
            {usage && <p>{allowanceSummary(usage.features)}</p>}
          </div>
          {config?.billing && (
            <Link className="ac-cta" to="/pricing">
              {plan ? "Extend or change plan" : "See paid plans"}
            </Link>
          )}
        </div>
        {usage ? (
          <AllowanceBoard features={usage.features} />
        ) : (
          <LoadError text="Your allowances didn't load." onRetry={() => void refreshUsage()} />
        )}
      </section>

      <section className="ac-section" aria-labelledby="ac-bill-h">
        <h2 id="ac-bill-h">Payments</h2>
        <div>
          <Payments />
        </div>
      </section>

      <section className="ac-section" aria-labelledby="ac-conn-h">
        <h2 id="ac-conn-h">Gmail</h2>
        <div>
          <GmailConnection />
        </div>
      </section>

      <section className="ac-section" aria-labelledby="ac-sec-h">
        <h2 id="ac-sec-h">Security and data</h2>
        <div>
          <SignOutEverywhere />
          <DataExport />
          <DeleteAccount isOwner={user.is_owner} />
        </div>
      </section>
    </div>
  );
}
