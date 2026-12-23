// /account: who you are, which plan you're on, what's left of each allowance, what you've paid,
// and the two account-wide actions (sign out everywhere, delete the account).
// Guests see the sign-in offer and the allowances they have without an account.
import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { PageHeader } from "../components/common";
import Dialog from "../components/Dialog";
import { useAuth } from "../auth/AuthContext";
import AllowanceLedger from "../auth/AllowanceLedger";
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

function SigninError() {
  const [params, setParams] = useSearchParams();
  const msg = signinErrorMessage(params.get("signin_error"));
  if (!msg) return null;
  return (
    <div className="banner error ac-banner" role="alert">
      <span>{msg}</span>
      <button
        type="button"
        className="ac-banner-x"
        onClick={() => {
          params.delete("signin_error");
          setParams(params, { replace: true });
        }}
      >
        Dismiss
      </button>
    </div>
  );
}

function BillingHistory() {
  const { config } = useAuth();
  const [state, setState] = useState<{ loading: boolean; error: string | null; data: Billing | null }>({
    loading: true,
    error: null,
    data: null,
  });
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    const ctl = new AbortController();
    call<Billing>("/me/billing", { signal: ctl.signal }).then((r) => {
      if (r.ok) setState({ loading: false, error: null, data: r.data });
      else if (r.status !== -1) setState({ loading: false, error: r.detail, data: null });
    });
    return () => ctl.abort();
  }, [attempt]);

  if (state.loading) {
    return (
      <div className="ac-skel" role="status" aria-label="Loading billing history">
        <span />
        <span />
      </div>
    );
  }
  if (state.error) {
    return (
      <div className="ac-inline-error" role="alert">
        <span>Billing history didn't load. {state.error}</span>
        <button type="button" className="btn" onClick={() => { setState({ loading: true, error: null, data: null }); setAttempt((a) => a + 1); }}>
          Try again
        </button>
      </div>
    );
  }
  const d = state.data!;
  if (d.payments.length === 0 && d.subscriptions.length === 0) {
    return (
      <p className="ac-empty">
        No payments yet. You're on the Free allowance.{config?.billing && <> <Link to="/pricing">Compare plans</Link></>}
      </p>
    );
  }
  return (
    <>
      {d.payments.length > 0 && (
        <div className="ac-table-wrap">
          <table className="ac-table">
            <caption className="ac-sr">Payments</caption>
            <thead>
              <tr>
                <th scope="col">Date</th>
                <th scope="col">Plan</th>
                <th scope="col" className="num">Amount</th>
                <th scope="col">Status</th>
              </tr>
            </thead>
            <tbody>
              {d.payments.map((p) => (
                <tr key={p.id}>
                  <td>{date(p.paid_at ?? p.created_at)}</td>
                  <td>{p.plan}</td>
                  <td className="num">{money(p.amount_minor, p.currency)}</td>
                  <td>
                    {PAY_STATUS[p.status] ?? p.status}
                    {p.refunded_minor > 0 && p.status !== "refunded" && (
                      <span className="ac-sub"> {money(p.refunded_minor, p.currency)} back</span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {d.subscriptions.length > 0 && (
        <>
          <h3 className="ac-h3">Plan history</h3>
          <ul className="ac-subs">
            {d.subscriptions.map((s) => (
              <li key={s.id}>
                <strong>{s.plan_name}</strong>
                <span>
                  {date(s.starts_at)} to {date(s.ends_at)}
                </span>
                <span className="ac-sub">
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

function Receipts() {
  const [state, setState] = useState<{ loading: boolean; error: string | null; list: Invoice[] }>({ loading: true, error: null, list: [] });
  const [attempt, setAttempt] = useState(0);
  const [busy, setBusy] = useState<number | null>(null);
  const [failed, setFailed] = useState<string | null>(null);
  useEffect(() => {
    const ctl = new AbortController();
    call<{ invoices: Invoice[] }>("/me/invoices", { signal: ctl.signal }).then((r) => {
      if (r.ok) setState({ loading: false, error: null, list: r.data.invoices });
      else if (r.status !== -1) setState({ loading: false, error: r.detail, list: [] });
    });
    return () => ctl.abort();
  }, [attempt]);

  async function get(inv: Invoice) {
    setBusy(inv.id);
    setFailed(null);
    const err = await downloadPdf(`/me/invoices/${inv.id}/pdf`, inv.number);
    setBusy(null);
    if (err) setFailed(`${inv.number} didn't download. ${err}`);
  }

  if (state.loading) {
    return (
      <div className="ac-skel" role="status" aria-label="Loading receipts and invoices">
        <span />
      </div>
    );
  }
  if (state.error) {
    return (
      <div className="ac-inline-error" role="alert">
        <span>Receipts didn't load. {state.error}</span>
        <button type="button" className="btn" onClick={() => { setState({ loading: true, error: null, list: [] }); setAttempt((a) => a + 1); }}>
          Try again
        </button>
      </div>
    );
  }
  if (state.list.length === 0) {
    return <p className="ac-empty">No receipts yet. When you buy a plan, its receipt appears here as soon as the payment is confirmed.</p>;
  }
  return (
    <>
      <div aria-live="polite">
        {failed && (
          <p className="ac-field-error ac-dl-error" role="alert">
            {failed}
          </p>
        )}
      </div>
      <ul className="ac-receipts">
        {state.list.map((inv) => (
          <li key={inv.id}>
            <div className="ac-receipt-main">
              <strong>{INVOICE_KIND[inv.kind] ?? "Receipt"}</strong>
              <span className="ac-sub">
                {inv.number}, {date(inv.issued_at)}
              </span>
            </div>
            <span className="ac-receipt-amt">{money(inv.total_minor, inv.currency)}</span>
            <button type="button" className="btn ac-dl" onClick={() => get(inv)} disabled={busy === inv.id} aria-label={`Download ${inv.number} as PDF`}>
              <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth={1.8} strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                <path d="M12 4v11M7 10l5 5 5-5M5 20h14" />
              </svg>
              {busy === inv.id ? "Preparing…" : "Download PDF"}
            </button>
          </li>
        ))}
      </ul>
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
            : "Removes your name, email, picture and Google link, and signs you out everywhere."}
        </p>
      </div>
      <button type="button" className="btn ac-danger-btn" disabled={isOwner} onClick={() => setOpen(true)}>
        Delete account…
      </button>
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
        <ul className="ac-list">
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
  const [params, setParams] = useSearchParams();
  const [st, setSt] = useState<GmailStatus | null>(null);
  const [loadError, setLoadError] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [confirm, setConfirm] = useState(false);
  const result = params.get("gmail");
  const failure = params.get("gmail_error");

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

  function clearResult() {
    params.delete("gmail");
    params.delete("gmail_error");
    setParams(params, { replace: true });
  }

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

  const banner = result === "connected"
    ? { cls: "banner info ac-banner", text: "Gmail connected. Landed can now send emails you approve, one at a time." }
    : failure
      ? { cls: "banner error ac-banner", text: GMAIL_ERRORS[failure] ?? "Gmail wasn't connected. Please try again." }
      : null;

  let body: React.ReactNode;
  if (loadError) {
    body = <p className="ac-inline-error" role="alert">Your Gmail connection status didn't load. Refresh the page to try again.</p>;
  } else if (!st) {
    body = <div className="ac-skel" role="status" aria-label="Loading Gmail connection" />;
  } else {
    const reconnect = st.status === "reconnect_needed";
    body = (
      <div className="ac-action">
        <div>
          <h3>Gmail</h3>
          <p>
            {st.connected
              ? `Connected${st.connected_at ? ` since ${date(new Date(st.connected_at * 1000).toISOString())}` : ""}. Landed may send an email only after you approve that exact email. It can't read your inbox.`
              : reconnect
                ? "Gmail access expired or was withdrawn. Connect again to send approved emails."
                : st.available
                  ? "Lets Landed send referral emails from your Gmail, only after you approve each one. Landed can't read your inbox."
                  : "Gmail connection isn't available on this server yet."}
          </p>
          {error && <p className="ac-field-error" role="alert">{error}</p>}
          {note && <p className="ac-muted" role="status">{note}</p>}
        </div>
        {st.connected ? (
          <button type="button" className="btn" onClick={() => setConfirm(true)} disabled={busy}>
            Disconnect Gmail
          </button>
        ) : st.available ? (
          <button type="button" className="btn btn-primary" onClick={connect} disabled={busy}>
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
  return (
    <>
      {banner && (
        <div className={banner.cls} role={failure ? "alert" : "status"}>
          <span>{banner.text}</span>
          <button type="button" className="ac-banner-x" onClick={clearResult}>
            Dismiss
          </button>
        </div>
      )}
      {body}
    </>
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
        <p>
          One JSON file with everything Landed's server keeps for your account: tracker records, saved contacts, drafted emails,
          emails read from Gmail and how they were sorted, payments and sign-in history. Never passwords, tokens or keys. Resumes
          and the resume builder live in this browser, so export them from the builder.
        </p>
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
          {done && <p className="ac-sub">Downloaded. Keep the file somewhere private: it contains your emails and contacts.</p>}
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

export default function Account() {
  const { loading, user, usage, config, signIn } = useAuth();

  if (loading) {
    return (
      <div className="ac-page">
        <PageHeader title="Account" />
        <div className="ac-skel" role="status" aria-label="Loading your account">
          <span />
          <span />
          <span />
        </div>
      </div>
    );
  }

  if (!user) {
    return (
      <div className="ac-page">
        <PageHeader title="Account" subtitle="Landed works without an account. Signing in keeps your allowance with you on any device." />
        <SigninError />
        <div className="ac-guest">
          <section className="ac-signin" aria-labelledby="ac-signin-h">
            <h2 id="ac-signin-h">Sign in with your Google account</h2>
            <p>
              Free, and it takes one tap. Your allowance is counted on your account instead of this network, so it follows you
              between phone and laptop, and paid plans become available.
            </p>
            {config?.google_sign_in ? (
              <GoogleButton size="lg" onClick={() => signIn("/account")} />
            ) : (
              <p className="ac-muted">Sign-in isn't available on this site right now.</p>
            )}
            <p className="ac-fine">Landed receives only your name, email address and profile picture from Google.</p>
          </section>
          <section className="ac-section" aria-labelledby="ac-guest-h">
            <div className="ac-section-head">
              <h2 id="ac-guest-h">What you can use now</h2>
              <p>Without signing in, these are counted for this browser, with a shared ceiling for your network.</p>
            </div>
            {usage ? (
              <AllowanceLedger features={usage.features} />
            ) : (
              <p className="ac-inline-error" role="alert">
                Your allowances didn't load. Refresh the page to try again.
              </p>
            )}
          </section>
        </div>
      </div>
    );
  }

  const plan = usage?.plan ?? null;
  return (
    <div className="ac-page">
      <PageHeader title="Account" />
      <SigninError />

      <section className="ac-profile" aria-label="Profile">
        <Avatar name={user.name} email={user.email} picture={user.picture} size={64} />
        <div className="ac-who">
          <strong>{user.name || "Your account"}</strong>
          {user.email && <span>{user.email}</span>}
        </div>
        <div className="ac-plan">
          <span className="ac-plan-label">Plan</span>
          <strong>{plan ? plan.name : "Free"}</strong>
          <span className="ac-plan-meta">
            {plan ? <>Ends {date(plan.ends_at)}</> : "No paid plan"}
          </span>
          {config?.billing && (
            <Link className="ac-plan-link" to="/pricing">
              {plan ? "Extend or change plan" : "See plans"}
            </Link>
          )}
        </div>
      </section>

      <section className="ac-section" aria-labelledby="ac-allow-h">
        <div className="ac-section-head">
          <h2 id="ac-allow-h">Allowances</h2>
          <p>
            {plan
              ? `Features in ${plan.name} use the plan's allowance; everything else uses the Free allowance.`
              : "What's left on the Free allowance. Times are shown in your local time."}
          </p>
        </div>
        {usage ? (
          <AllowanceLedger features={usage.features} />
        ) : (
          <p className="ac-inline-error" role="alert">
            Your allowances didn't load. Refresh the page to try again.
          </p>
        )}
      </section>

      <section className="ac-section" aria-labelledby="ac-bill-h">
        <div className="ac-section-head">
          <h2 id="ac-bill-h">Billing history</h2>
        </div>
        <BillingHistory />
      </section>

      <section className="ac-section" aria-labelledby="ac-rcpt-h">
        <div className="ac-section-head">
          <h2 id="ac-rcpt-h">Receipts &amp; invoices</h2>
          <p>One for every confirmed payment, as a PDF.</p>
        </div>
        <Receipts />
      </section>

      <section className="ac-section" aria-labelledby="ac-conn-h">
        <div className="ac-section-head">
          <h2 id="ac-conn-h">Connected services</h2>
          <p>Optional. Each one can be disconnected at any time.</p>
        </div>
        <GmailConnection />
      </section>

      <section className="ac-section" aria-labelledby="ac-sec-h">
        <div className="ac-section-head">
          <h2 id="ac-sec-h">Security and data</h2>
        </div>
        <SignOutEverywhere />
        <DataExport />
        <DeleteAccount isOwner={user.is_owner} />
      </section>
    </div>
  );
}
