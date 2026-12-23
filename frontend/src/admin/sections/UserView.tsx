import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import Dialog from "../../components/Dialog";
import AllowanceLedger from "../../auth/AllowanceLedger";
import { Avatar } from "../../auth/AccountMenu";
import { ago, date, dateTime, money } from "../../auth/format";
import { useLoad, useSave, type AdminPlan, type Payment, type SettingsResponse, type Subscription, type UserDetail } from "../api";
import { CancelSubscription, ConfirmAction, RefundPayment } from "../dialogs";
import { IconBack } from "../icons";
import { AuditDetails, auditWhen, actionLabel } from "./auditText";
import PersonalAllowances from "./PersonalAllowances";
import { Empty, LoadError, Loading, Panel, SectionHead, Status, n } from "../ui";

function deviceOf(ua: string | null): string {
  if (!ua) return "Unknown device";
  const os = /Android/i.test(ua) ? "Android" : /iPhone|iPad/i.test(ua) ? "iOS" : /Windows/i.test(ua) ? "Windows" : /Mac OS/i.test(ua) ? "macOS" : /Linux/i.test(ua) ? "Linux" : "";
  const br = /Edg\//.test(ua) ? "Edge" : /Chrome\//.test(ua) ? "Chrome" : /Firefox\//.test(ua) ? "Firefox" : /Safari\//.test(ua) ? "Safari" : "Browser";
  return os ? `${br} on ${os}` : br;
}

function GrantPlan({ open, uid, onClose, onDone }: { open: boolean; uid: number; onClose: () => void; onDone: () => void }) {
  const plans = useLoad<{ plans: AdminPlan[] }>(open ? "/admin/plans" : null);
  const save = useSave();
  const [plan, setPlan] = useState("");
  const [days, setDays] = useState("30");
  const [note, setNote] = useState("");
  const d = Number(days);
  const valid = !!plan && Number.isInteger(d) && d >= 1 && d <= 3650;
  const close = () => {
    if (save.saving) return;
    save.reset();
    onClose();
  };
  return (
    <Dialog
      open={open}
      onClose={close}
      dismissable={!save.saving}
      title="Give a plan"
      actions={
        <>
          <button type="button" className="btn" onClick={close} disabled={save.saving}>
            Cancel
          </button>
          <button
            type="button"
            className="btn ad-btn-ink"
            disabled={!valid || save.saving}
            onClick={async () => {
              if (await save.run(`/admin/users/${uid}/grant`, "POST", { plan, days: d, note: note.trim() })) {
                setNote("");
                onDone();
              }
            }}
          >
            {save.saving ? "Giving…" : "Give plan"}
          </button>
        </>
      }
    >
      <div className="ad-dlg-form">
        <p>Starts now, without a payment. Useful for support, testers or goodwill. Any current plan is not ended.</p>
        <div>
          <label htmlFor="ad-g-plan">Plan</label>
          {plans.error ? (
            <p className="ad-dlg-error">Plans didn't load. {plans.error}</p>
          ) : (
            <select id="ad-g-plan" value={plan} onChange={(e) => setPlan(e.target.value)} disabled={!plans.data} data-autofocus>
              <option value="">{plans.data ? "Choose a plan" : "Loading plans…"}</option>
              {plans.data?.plans.map((p) => (
                <option key={p.code} value={p.code}>
                  {p.name} ({p.code}){p.active ? "" : ", not on sale"}
                </option>
              ))}
            </select>
          )}
        </div>
        <div>
          <label htmlFor="ad-g-days">Days</label>
          <input id="ad-g-days" type="number" min={1} max={3650} value={days} onChange={(e) => setDays(e.target.value)} />
          <p className="ad-hint">1 to 3650. The plan ends {Number.isFinite(d) && d > 0 ? date(new Date(Date.now() + d * 86400000).toISOString()) : "—"}.</p>
        </div>
        <div>
          <label htmlFor="ad-g-note">Note (optional)</label>
          <input id="ad-g-note" type="text" maxLength={300} value={note} onChange={(e) => setNote(e.target.value)} placeholder="Why this was given" />
        </div>
        {save.error && (
          <p className="ad-dlg-error" role="alert">
            {save.error}
          </p>
        )}
      </div>
    </Dialog>
  );
}

function GiveUsesBack({ open, uid, features, onClose, onDone }: { open: boolean; uid: number; features: { feature: string; label: string; used: number | null }[]; onClose: () => void; onDone: (msg: string) => void }) {
  const save = useSave();
  const [feature, setFeature] = useState("");
  const close = () => {
    if (save.saving) return;
    save.reset();
    onClose();
  };
  return (
    <Dialog
      open={open}
      onClose={close}
      dismissable={!save.saving}
      title="Give uses back"
      actions={
        <>
          <button type="button" className="btn" onClick={close} disabled={save.saving}>
            Cancel
          </button>
          <button
            type="button"
            className="btn ad-btn-ink"
            disabled={save.saving}
            onClick={async () => {
              const r = await save.run<{ waived: number }>(`/admin/users/${uid}/usage/waive`, "POST", { feature: feature || null });
              if (r) onDone(`${r.waived} use${r.waived === 1 ? "" : "s"} given back.`);
            }}
          >
            {save.saving ? "Working…" : "Give uses back"}
          </button>
        </>
      }
    >
      <div className="ad-dlg-form">
        <p>
          Uses counted in the <strong>current period</strong> stop counting, so the allowance is full again. They stay in the
          history, marked as given back.
        </p>
        <div>
          <label htmlFor="ad-w-f">Which allowance</label>
          <select id="ad-w-f" value={feature} onChange={(e) => setFeature(e.target.value)} data-autofocus>
            <option value="">All of them</option>
            {features.map((f) => (
              <option key={f.feature} value={f.feature}>
                {f.label}
                {f.used != null ? ` (${f.used} used now)` : ""}
              </option>
            ))}
          </select>
        </div>
        {save.error && (
          <p className="ad-dlg-error" role="alert">
            {save.error}
          </p>
        )}
      </div>
    </Dialog>
  );
}

type Open = null | "suspend" | "reactivate" | "sessions" | "grant" | "waive";

export default function UserView() {
  const { id } = useParams();
  const uid = Number(id);
  const { data, error, loading, reload } = useLoad<UserDetail>(Number.isInteger(uid) ? `/admin/users/${uid}` : null);
  const settings = useLoad<SettingsResponse>("/admin/settings");
  const [open, setOpen] = useState<Open>(null);
  const [cancelSub, setCancelSub] = useState<Subscription | null>(null);
  const [refund, setRefund] = useState<Payment | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const back = (
    <Link to="/admin/users" className="ad-back">
      <IconBack width={16} height={16} /> All users
    </Link>
  );
  if (!Number.isInteger(uid)) return (<>{back}<Empty>That isn't an account number.</Empty></>);
  if (error && !data) return (<>{back}<SectionHead title={`Account ${uid}`} /><LoadError error={error} onRetry={reload} /></>);
  if (!data) return (<>{back}<Loading /></>);

  const u = data.user;
  const done = (msg: string) => {
    setOpen(null);
    setCancelSub(null);
    setRefund(null);
    setNotice(msg);
    reload();
  };
  const label = (f: string) => settings.data?.features[f]?.label ?? f;
  const active = new Set(data.active_days_30);
  const days = Array.from({ length: 30 }, (_, i) => new Date(Date.now() - (29 - i) * 86400000).toISOString().slice(0, 10));
  const deleted = u.status === "deleted";

  return (
    <>
      {back}
      <header className="ad-head">
        <div className="ad-user-head">
          <Avatar name={u.name} email={u.email} picture={u.picture} size={56} />
          <div>
            <h1>{u.name || u.email || (deleted ? "Deleted account" : `Account ${u.id}`)}</h1>
            <p>
              {u.email ?? "Email removed"}, #{u.id}. <Status value={u.status} />
              {u.is_owner && <span className="ad-tag">Owner: can't be suspended or deleted</span>}
            </p>
          </div>
        </div>
        {!deleted && (
          <div className="ad-head-actions">
            {u.status === "active" ? (
              <button
                type="button"
                className="btn ad-btn-danger"
                onClick={() => setOpen("suspend")}
                disabled={u.is_owner}
                title={u.is_owner ? "The owner account can't be suspended" : undefined}
              >
                Suspend
              </button>
            ) : (
              <button type="button" className="btn" onClick={() => setOpen("reactivate")}>
                Reactivate
              </button>
            )}
            <button type="button" className="btn" onClick={() => setOpen("sessions")} disabled={data.sessions.length === 0}>
              End sessions
            </button>
            <button type="button" className="btn" onClick={() => setOpen("grant")} disabled={u.status !== "active"}>
              Give a plan
            </button>
            <button type="button" className="btn" onClick={() => setOpen("waive")}>
              Give uses back
            </button>
          </div>
        )}
      </header>

      <div aria-live="polite">
        {notice && (
          <p className="ad-notice">
            {notice}{" "}
            <button type="button" className="ad-linkbtn" onClick={() => setNotice(null)}>
              Dismiss
            </button>
          </p>
        )}
      </div>
      {loading && <p className="ad-count">Updating…</p>}

      <div className="ad-cols">
        <Panel title="Profile">
          <dl className="ad-kv">
            <dt>Joined</dt>
            <dd>{dateTime(u.created_at)}</dd>
            <dt>Last sign-in</dt>
            <dd>{dateTime(u.last_login_at)}</dd>
            <dt>Last seen</dt>
            <dd>{ago(u.last_seen_at)}</dd>
            {u.status_reason && (
              <>
                <dt>Suspended because</dt>
                <dd>{u.status_reason}</dd>
              </>
            )}
            {u.deleted_at && (
              <>
                <dt>Deleted</dt>
                <dd>{dateTime(u.deleted_at)}</dd>
              </>
            )}
          </dl>
        </Panel>
        <Panel title="Active days" sub={`${active.size} of the last 30 days (UTC).`}>
          <div className="ad-days" role="img" aria-label={`Active on ${active.size} of the last 30 days`}>
            {days.map((d) => (
              <span key={d} className={active.has(d) ? "on" : ""} title={`${d}${active.has(d) ? ": active" : ""}`} />
            ))}
          </div>
          <div className="ad-days-cap">
            <span>30 days ago</span>
            <span>Today</span>
          </div>
        </Panel>
      </div>

      <Panel title="Current allowances" sub="Exactly what this person sees on their account page.">
        {data.allowances ? <AllowanceLedger features={data.allowances.features} compact /> : <Empty>Not available for a deleted account.</Empty>}
      </Panel>

      {data.user.status !== "deleted" && <PersonalAllowances uid={uid} onChange={reload} />}

      <div className="ad-cols">
        <Panel title="Usage, all time">
          {data.usage_all_time.length === 0 ? (
            <Empty>Hasn't used a counted feature yet.</Empty>
          ) : (
            <div className="ad-table-wrap">
              <table className="ad-table">
                <thead>
                  <tr>
                    <th scope="col">Feature</th>
                    <th scope="col" className="num">Uses</th>
                    <th scope="col">Last used</th>
                  </tr>
                </thead>
                <tbody>
                  {data.usage_all_time.map((f) => (
                    <tr key={f.feature}>
                      <td>{label(f.feature)}</td>
                      <td className="num">{n(f.n)}</td>
                      <td className="nowrap">{ago(f.last)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Panel>
        <Panel title="Signed in on" sub="Sessions that are still open.">
          {data.sessions.length === 0 ? (
            <Empty>No open sessions.</Empty>
          ) : (
            <div className="ad-table-wrap">
              <table className="ad-table">
                <thead>
                  <tr>
                    <th scope="col">Device</th>
                    <th scope="col">Kind</th>
                    <th scope="col">Last active</th>
                    <th scope="col">Expires</th>
                  </tr>
                </thead>
                <tbody>
                  {data.sessions.map((s, i) => (
                    <tr key={i}>
                      <td>{deviceOf(s.user_agent)}</td>
                      <td>{s.kind === "admin" ? "Admin" : "Site"}</td>
                      <td className="nowrap">{ago(s.last_seen_at)}</td>
                      <td className="nowrap">{date(s.expires_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Panel>
      </div>

      <Panel title="Plans">
        {data.subscriptions.length === 0 ? (
          <Empty>Never had a paid or given plan.</Empty>
        ) : (
          <div className="ad-table-wrap">
            <table className="ad-table">
              <thead>
                <tr>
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
                    <td className="nowrap">{s.plan_name}</td>
                    <td>
                      <Status value={s.status} />
                    </td>
                    <td className="nowrap">{date(s.starts_at)}</td>
                    <td className="nowrap">{date(s.ends_at)}</td>
                    <td>
                      {s.payment_id ? "Paid" : "Given by the owner"}
                      {s.note && <span className="ad-cellsub">{s.note}</span>}
                    </td>
                    <td className="ad-actions-cell">
                      {s.status === "active" && (
                        <button type="button" className="ad-linkbtn" onClick={() => setCancelSub({ ...s, email: u.email })}>
                          Cancel
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Panel>

      <Panel title="Payments">
        {data.payments.length === 0 ? (
          <Empty>No payments.</Empty>
        ) : (
          <div className="ad-table-wrap">
            <table className="ad-table">
              <thead>
                <tr>
                  <th scope="col">Date</th>
                  <th scope="col">Plan</th>
                  <th scope="col" className="num">Amount</th>
                  <th scope="col">Status</th>
                  <th scope="col">Order</th>
                  <th scope="col">
                    <span className="ad-sr">Actions</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {data.payments.map((p) => (
                  <tr key={p.id}>
                    <td className="nowrap">{date(p.paid_at ?? p.created_at)}</td>
                    <td className="nowrap">{typeof p.plan === "string" ? p.plan : p.plan.name}</td>
                    <td className="num">
                      {money(p.amount_minor, p.currency)}
                      {p.refunded_minor > 0 && <span className="ad-cellsub">{money(p.refunded_minor, p.currency)} refunded</span>}
                    </td>
                    <td>
                      <Status value={p.status} />
                    </td>
                    <td className="ad-mono">{p.order_id}</td>
                    <td className="ad-actions-cell">
                      {(p.status === "paid" || p.status === "partially_refunded") && (
                        <button type="button" className="ad-linkbtn" onClick={() => setRefund({ ...p, email: u.email })}>
                          Refund
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Panel>

      <Panel title="History" sub="Admin and account events for this person, newest first.">
        {data.audit.length === 0 ? (
          <Empty>Nothing recorded yet.</Empty>
        ) : (
          <div className="ad-table-wrap">
            <table className="ad-table">
              <thead>
                <tr>
                  <th scope="col">When</th>
                  <th scope="col">What</th>
                  <th scope="col">Details</th>
                </tr>
              </thead>
              <tbody>
                {data.audit.map((a, i) => (
                  <tr key={i}>
                    <td className="nowrap">{auditWhen(a.at)}</td>
                    <td>{actionLabel(a.action)}</td>
                    <td>
                      <AuditDetails details={a.details} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Panel>

      <ConfirmAction
        open={open === "suspend"}
        onClose={() => setOpen(null)}
        onDone={() => done("Account suspended and signed out everywhere.")}
        danger
        title="Suspend this account?"
        path={`/admin/users/${uid}/suspend`}
        confirmLabel="Suspend account"
        reason={{ label: "Reason", placeholder: "For example: repeated abuse of AI features" }}
      >
        <p>
          {u.name || u.email} is signed out on every device and can't sign in again until you reactivate the account. Their
          data and any plan are kept.
        </p>
      </ConfirmAction>
      <ConfirmAction
        open={open === "reactivate"}
        onClose={() => setOpen(null)}
        onDone={() => done("Account reactivated. They can sign in again.")}
        title="Reactivate this account?"
        path={`/admin/users/${uid}/reactivate`}
        confirmLabel="Reactivate"
      >
        <p>They can sign in again straight away.</p>
      </ConfirmAction>
      <ConfirmAction
        open={open === "sessions"}
        onClose={() => setOpen(null)}
        onDone={() => done("Every session for this account has ended.")}
        title="End all sessions?"
        path={`/admin/users/${uid}/sessions/revoke`}
        confirmLabel="End sessions"
      >
        <p>Signs this account out on every device ({data.sessions.length} open now). They can sign in again.</p>
      </ConfirmAction>
      <GrantPlan open={open === "grant"} uid={uid} onClose={() => setOpen(null)} onDone={() => done("Plan given. It has started.")} />
      <GiveUsesBack
        open={open === "waive"}
        uid={uid}
        features={(data.allowances?.features ?? []).filter((f) => f.metered).map((f) => ({ feature: f.feature, label: f.label, used: f.used }))}
        onClose={() => setOpen(null)}
        onDone={done}
      />
      <CancelSubscription sub={cancelSub} onClose={() => setCancelSub(null)} onDone={() => done("Plan cancelled.")} />
      <RefundPayment pay={refund} onClose={() => setRefund(null)} onDone={() => done("Refund sent to Razorpay.")} />
    </>
  );
}
