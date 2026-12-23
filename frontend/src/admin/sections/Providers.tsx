// API & providers (backend/app/saas/data_accounts.py + admin.py /admin/providers*): several accounts per data
// provider, the order sources and accounts are tried, and one usage table for every external API. AI keys keep their
// own screen (AI management); their routing and usage are shown here too so everything can be read in one place.
// Keys are write-only: only a label and the last four characters ever come back from the server.
import { useEffect, useMemo, useState } from "react";
import Dialog from "../../components/Dialog";
import { ago, dateTime } from "../../auth/format";
import { useAdminCall, useLoad, useSave } from "../api";
import { Empty, Field, LoadError, Loading, n, Panel, SaveBar, SectionHead, Seg, Status, Switch } from "../ui";

type Prov = "hunter" | "apollo" | "headcount";
const PROVS: Prov[] = ["hunter", "apollo", "headcount"];
const NAME: Record<string, string> = {
  hunter: "Hunter",
  apollo: "Apollo.io",
  headcount: "Headcount Labs",
  groq: "Groq",
  gemini: "Google Gemini",
  openai: "OpenAI (paid)",
};
const CAP: Record<string, string> = {
  contact_discovery: "Contact discovery",
  company_job_data: "Company & job data",
  ai_inference: "AI",
};
const STATE_WORD: Record<string, string> = {
  ready: "Ready",
  exhausted: "Used up this month",
  budget_used: "Budget used",
  daily_limit: "Daily limit reached",
  cooling_down: "Resting (rate limit)",
  invalid: "Key refused",
  disabled: "Disabled",
  not_confirmed: "Not used (terms not confirmed)",
};
const STATE_TONE: Record<string, string> = {
  ready: "active",
  exhausted: "pending",
  budget_used: "pending",
  daily_limit: "pending",
  cooling_down: "pending",
  invalid: "failed",
  disabled: "cancelled",
  not_confirmed: "cancelled",
};
const word = (s: string) => STATE_WORD[s] ?? s.replace(/_/g, " ");

type Account = {
  id: number;
  main: boolean;
  provider: Prov;
  provider_label: string;
  label: string;
  masked: string;
  status: string;
  state: string;
  priority: number;
  unit: string;
  monthly_budget: number | null;
  used_this_month: number;
  budget_left: number | null;
  provider_reported: { used: number; available: number | null; left: number | null; reset: string | null; checked_at: number | null } | null;
  daily_requests: number | null;
  requests_this_month: number;
  failed_this_month: number;
  cached_this_month: number;
  fallback_this_month: number;
  cooldown_until: number | null;
  exhausted_until: number | null;
  last_ok_at: number | null;
  last_error_at: number | null;
  last_error: string | null;
  next_reset: number;
};
type Step = { provider: string; provider_label: string; account: string; account_id: number; state: string };
type Route = { capability: string; steps: Step[]; primary: Step | null; next: Step | null; note?: string | null };
type Config = {
  multi_account_confirmed: Record<Prov, boolean>;
  contact_order: ("hunter" | "apollo")[];
  max_accounts_per_request: number;
  cooldown_seconds: number;
  breaker_failures: number;
  breaker_seconds: number;
  backoff_seconds: number;
};
type Overview = {
  accounts: Account[];
  config: Config;
  contact_intel: Record<string, unknown> & { apollo_min_results: number };
  routing: Route[];
  notes: string[];
};
type UsageRow = {
  kind: "data" | "ai";
  provider: string;
  account: string;
  account_id: number;
  feature: string;
  requests: number;
  ok: number;
  failed: number;
  cached: number;
  fallback: number;
  credits?: number;
  records?: number;
  tokens?: number;
  est_cost?: number;
};
type Usage = { rows: UsageRow[]; total: { requests: number; ok: number; failed: number; cached: number; fallback: number; est_cost: number }; notes: string[] };

const iso = (t: number) => new Date(t * 1000).toISOString();

function num(raw: string): number | null {
  if (raw.trim() === "") return null;
  const v = Number(raw);
  return Number.isFinite(v) && v >= 0 ? v : null;
}

function StateTag({ state }: { state: string }) {
  return <Status value={STATE_TONE[state] ?? "quiet"} label={word(state)} />;
}

// ---- routing --------------------------------------------------------------------------------------------------------
function RoutingView({ routing }: { routing: Route[] }) {
  return (
    <Panel title="Routing" sub="Built from the accounts and settings below: the order a request goes through, and where each one stands right now.">
      <div className="pv-routes">
        {routing.map((r) => (
          <section key={r.capability} className="pv-route" aria-label={`${CAP[r.capability] ?? r.capability} routing`}>
            <h3 className="ad-h3">{CAP[r.capability] ?? r.capability}</h3>
            <p className="ad-hint">
              {!r.steps.length ? (
                r.note ?? "No accounts set up."
              ) : r.primary ? (
                <>
                  Now: <strong>{NAME[r.primary.provider]} · {r.primary.account}</strong>
                  {r.next ? (
                    <>
                      {" "}· next: {NAME[r.next.provider]} · {r.next.account}
                    </>
                  ) : (
                    " · no further fallback is ready"
                  )}
                </>
              ) : (
                <strong>Nothing can answer right now.</strong>
              )}
            </p>
            {r.steps.length ? (
              <ol className="pv-steps">
                {r.steps.map((s, i) => (
                  <li key={`${s.provider}-${s.account_id}-${i}`} className={s.state === "ready" ? "is-ready" : "is-out"}>
                    <span className="pv-step-name">
                      {NAME[s.provider] ?? s.provider_label} · {s.account}
                    </span>
                    <StateTag state={s.state} />
                  </li>
                ))}
                <li className="pv-end">All unavailable: the person sees a plain “try again later” message (no provider named).</li>
              </ol>
            ) : null}
          </section>
        ))}
      </div>
    </Panel>
  );
}

function RulesView({ data, onSaved }: { data: Overview; onSaved: () => void }) {
  const save = useSave();
  const [v, setV] = useState<Config>(data.config);
  const [min, setMin] = useState<number>(data.contact_intel.apollo_min_results);
  useEffect(() => {
    setV(data.config);
    setMin(data.contact_intel.apollo_min_results);
  }, [data.config, data.contact_intel.apollo_min_results]);
  const dirty = JSON.stringify(v) !== JSON.stringify(data.config) || min !== data.contact_intel.apollo_min_results;
  async function submit() {
    const a = await save.run("/admin/settings/data_providers", "PUT", v);
    if (!a) return;
    if (min !== data.contact_intel.apollo_min_results) {
      const b = await save.run("/admin/settings/contact_intel", "PUT", { ...data.contact_intel, apollo_min_results: min });
      if (!b) return;
    }
    onSaved();
  }
  return (
    <Panel title="Rules" sub="Which contact source goes first, when the second one is asked, and whether further accounts may be used.">
      <div className="ad-form">
        <div className="ad-field">
          <span className="ad-field-label">Contact discovery order</span>
          <Seg
            label="Contact discovery order"
            value={v.contact_order[0]}
            onChange={(first) => setV({ ...v, contact_order: first === "hunter" ? ["hunter", "apollo"] : ["apollo", "hunter"] })}
            options={[
              { value: "hunter", label: "Hunter, then Apollo" },
              { value: "apollo", label: "Apollo, then Hunter" },
            ]}
          />
          <p className="ad-hint">Headcount Labs isn't a contact source, so it can't be put here.</p>
        </div>
        <Field
          label="Ask the next source when fewer than"
          htmlFor="pv-min"
          hint="relevant people are saved for that company and group (right role, a real person, and the chosen country). 0 = never ask the next source unless the first fails. Higher = more Apollo credits used."
        >
          <input id="pv-min" type="text" inputMode="numeric" value={min} onChange={(e) => setMin(Math.min(10, Math.max(0, Math.floor(num(e.target.value) ?? 0))))} />
        </Field>
        <Field label="Accounts tried per request" htmlFor="pv-max" hint="1 to 10. A request never loops through more than this.">
          <input id="pv-max" type="text" inputMode="numeric" value={v.max_accounts_per_request} onChange={(e) => setV({ ...v, max_accounts_per_request: Math.min(10, Math.max(1, Math.floor(num(e.target.value) ?? 1))) })} />
        </Field>
        <Field label="Rest after a rate limit (seconds)" htmlFor="pv-cool">
          <input id="pv-cool" type="text" inputMode="numeric" value={v.cooldown_seconds} onChange={(e) => setV({ ...v, cooldown_seconds: Math.max(5, Math.floor(num(e.target.value) ?? 60)) })} />
        </Field>
      </div>
      <h3 className="ad-h3">Using more than one account</h3>
      <p className="ad-hint pv-warn">
        Switch this on for a provider only if each of its accounts is separately entitled under that provider's terms (for example, separately paid plans you
        are allowed to use together). Several free accounts must not be used to get a bigger free allowance. While it's off, only the first working account is
        used.
      </p>
      <div className="pv-switches">
        {PROVS.map((p) => (
          <Switch
            key={p}
            checked={v.multi_account_confirmed[p]}
            onChange={(x) => setV({ ...v, multi_account_confirmed: { ...v.multi_account_confirmed, [p]: x } })}
            label={`${NAME[p]}: ${v.multi_account_confirmed[p] ? "further accounts may be used" : "first working account only"}`}
          />
        ))}
      </div>
      <SaveBar saving={save.saving} error={save.error} saved={save.saved} dirty={dirty} onSave={() => void submit()} />
    </Panel>
  );
}

// ---- accounts -------------------------------------------------------------------------------------------------------
function AccountRow({ a, onChange }: { a: Account; onChange: () => void }) {
  const api = useAdminCall();
  const act = useSave();
  const [edit, setEdit] = useState(false);
  const [del, setDel] = useState(false);
  const [off, setOff] = useState(false);
  const [test, setTest] = useState<{ ok: boolean | null; message: string } | null>(null);
  const [testing, setTesting] = useState(false);
  const [e, setE] = useState({ label: a.label, priority: a.priority, budget: a.monthly_budget, daily: a.daily_requests, secret: "" });
  const base = `/admin/providers/accounts/${a.id}`;
  const q = a.main ? `?provider=${a.provider}` : "";
  return (
    <tr>
      <td>
        <strong>{a.label}</strong>
        <span className="ad-cellsub">
          {a.provider_label} · <span className="ad-mono">{a.masked}</span>
        </span>
      </td>
      <td>
        <StateTag state={a.state} />
        {a.exhausted_until && <span className="ad-cellsub">until {dateTime(iso(a.exhausted_until))}</span>}
        {a.cooldown_until && <span className="ad-cellsub">until {dateTime(iso(a.cooldown_until))}</span>}
      </td>
      <td className="num">{a.main ? "First" : a.priority}</td>
      <td className="num">
        {n(a.used_this_month)} / {a.monthly_budget == null ? "No budget" : n(a.monthly_budget)}
        <span className="ad-cellsub">
          {a.unit}
          {a.budget_left != null ? ` · ${n(a.budget_left)} left` : ""}
        </span>
      </td>
      <td className="num">
        {a.provider_reported ? (
          <>
            {n(a.provider_reported.left)} left
            <span className="ad-cellsub">
              {n(a.provider_reported.used)} of {n(a.provider_reported.available)}
              {a.provider_reported.checked_at ? ` · ${ago(iso(a.provider_reported.checked_at))}` : ""}
            </span>
          </>
        ) : (
          <span className="ad-cellsub">Not reported</span>
        )}
      </td>
      <td className="num">
        {n(a.requests_this_month)}
        <span className="ad-cellsub">
          {a.failed_this_month} failed · {a.fallback_this_month} fallback
        </span>
      </td>
      <td>
        {a.last_ok_at ? <span title={dateTime(iso(a.last_ok_at))}>OK {ago(iso(a.last_ok_at))}</span> : "Never used"}
        {a.last_error_at && (
          <span className="ad-cellsub" title={a.last_error ?? ""}>
            {word(a.last_error ?? "failed")} {ago(iso(a.last_error_at))}
          </span>
        )}
      </td>
      <td className="ad-actions-cell">
        {!a.main && (
          <button type="button" className="ad-linkbtn" onClick={() => setEdit(true)}>
            Edit
          </button>
        )}
        {a.main ? (
          (a.status !== "active" || a.state === "exhausted" || a.state === "cooling_down") && (
            <button
              type="button"
              className="ad-linkbtn"
              disabled={act.saving}
              title="Clears the refused / resting / used-up mark so the main key is tried again."
              onClick={async () => {
                if (await act.run(base, "PATCH", { provider: a.provider, status: "active" }, "Reset.")) onChange();
              }}
            >
              Reset
            </button>
          )
        ) : (
          <button
            type="button"
            className="ad-linkbtn"
            disabled={act.saving}
            onClick={async () => {
              if (a.status === "active") setOff(true);
              else if (await act.run(base, "PATCH", { status: "active" })) onChange();
            }}
          >
            {a.status === "active" ? "Disable" : "Enable"}
          </button>
        )}
        {a.provider === "hunter" && (
          <button
            type="button"
            className="ad-linkbtn"
            disabled={testing}
            title="Free check: asks the provider for this account's balance. No search credit is used."
            onClick={async () => {
              setTesting(true);
              const r = await api<{ ok: boolean | null; message: string }>(`${base}/test${q}`, { method: "POST" });
              setTesting(false);
              setTest(r.ok ? r.data : { ok: false, message: r.detail });
              onChange();
            }}
          >
            {testing ? "Testing…" : "Test"}
          </button>
        )}
        {!a.main && (
          <button type="button" className="ad-linkbtn" onClick={() => setDel(true)}>
            Delete
          </button>
        )}
        {test && (
          <span className={"ad-cellsub " + (test.ok ? "ad-save-ok" : "ad-save-err")} role="status">
            {test.message}
          </span>
        )}
        {act.error && (
          <span className="ad-cellsub ad-save-err" role="alert">
            {act.error}
          </span>
        )}
        <Dialog
          open={edit}
          onClose={() => !act.saving && setEdit(false)}
          dismissable={!act.saving}
          title={`Edit ${a.label}`}
          actions={
            <>
              <button type="button" className="btn" onClick={() => setEdit(false)} disabled={act.saving}>
                Cancel
              </button>
              <button
                type="button"
                className="btn ad-btn-ink"
                disabled={act.saving || !e.label.trim()}
                onClick={async () => {
                  const clear = (["monthly_budget", "daily_requests"] as const).filter((x) => (x === "monthly_budget" ? e.budget : e.daily) == null);
                  const body: Record<string, unknown> = { label: e.label.trim(), priority: Math.max(1, e.priority), clear_limits: clear };
                  if (e.budget != null) body.monthly_budget = e.budget;
                  if (e.daily != null) body.daily_requests = e.daily;
                  if (e.secret.trim()) body.secret = e.secret.trim();
                  if (await act.run(base, "PATCH", body)) {
                    setEdit(false);
                    onChange();
                  }
                }}
              >
                {act.saving ? "Saving…" : "Save"}
              </button>
            </>
          }
        >
          <div className="ad-form">
            <Field label="Label" htmlFor={`pve-l-${a.id}`}>
              <input id={`pve-l-${a.id}`} type="text" maxLength={80} value={e.label} onChange={(x) => setE({ ...e, label: x.target.value })} />
            </Field>
            <Field label="Priority" htmlFor={`pve-p-${a.id}`} hint="Lower is tried first. The main key is always first.">
              <input id={`pve-p-${a.id}`} type="text" inputMode="numeric" value={e.priority} onChange={(x) => setE({ ...e, priority: Math.floor(num(x.target.value) ?? 1) })} />
            </Field>
            <Field label={`Monthly budget (${a.unit})`} htmlFor={`pve-b-${a.id}`} hint="Empty = no budget of your own (the provider's limit still applies).">
              <input id={`pve-b-${a.id}`} type="text" inputMode="decimal" placeholder="No budget" value={e.budget ?? ""} onChange={(x) => setE({ ...e, budget: num(x.target.value) })} />
            </Field>
            <Field label="Requests per day" htmlFor={`pve-d-${a.id}`}>
              <input id={`pve-d-${a.id}`} type="text" inputMode="numeric" placeholder="No limit" value={e.daily ?? ""} onChange={(x) => setE({ ...e, daily: num(x.target.value) })} />
            </Field>
            <Field label="Replace the key" htmlFor={`pve-s-${a.id}`} hint="Leave empty to keep the saved key.">
              <input id={`pve-s-${a.id}`} type="password" autoComplete="off" maxLength={400} value={e.secret} onChange={(x) => setE({ ...e, secret: x.target.value })} />
            </Field>
          </div>
          {act.error && (
            <p className="ad-dlg-error" role="alert">
              {act.error}
            </p>
          )}
        </Dialog>
        <Dialog
          open={off}
          onClose={() => !act.saving && setOff(false)}
          dismissable={!act.saving}
          title={`Disable ${a.label}?`}
          actions={
            <>
              <button type="button" className="btn" onClick={() => setOff(false)} disabled={act.saving}>
                Cancel
              </button>
              <button
                type="button"
                className="btn ad-btn-ink"
                disabled={act.saving}
                onClick={async () => {
                  if (await act.run(base, "PATCH", { status: "disabled" })) {
                    setOff(false);
                    onChange();
                  }
                }}
              >
                {act.saving ? "Disabling…" : "Disable"}
              </button>
            </>
          }
        >
          <p>Requests skip this account until you enable it again. If it is the only working account for {a.provider_label}, searches that need it will stop.</p>
        </Dialog>
        <Dialog
          open={del}
          onClose={() => !act.saving && setDel(false)}
          dismissable={!act.saving}
          tone="danger"
          title={`Delete ${a.label}?`}
          actions={
            <>
              <button type="button" className="btn" onClick={() => setDel(false)} disabled={act.saving}>
                Cancel
              </button>
              <button
                type="button"
                className="btn btn-danger"
                disabled={act.saving}
                onClick={async () => {
                  if (await act.run(base, "DELETE")) {
                    setDel(false);
                    onChange();
                  }
                }}
              >
                {act.saving ? "Deleting…" : "Delete account"}
              </button>
            </>
          }
        >
          <p>The encrypted key is wiped and can't be recovered. Its usage history stays for the reports.</p>
        </Dialog>
      </td>
    </tr>
  );
}

function AddAccount({ onDone }: { onDone: () => void }) {
  const save = useSave();
  const [f, setF] = useState({ provider: "hunter" as Prov, label: "", secret: "", priority: 100, budget: null as number | null, daily: null as number | null });
  const ok = !!f.label.trim() && f.secret.trim().length >= 16 && !save.saving;
  async function submit() {
    if (!ok) return;
    const r = await save.run(
      "/admin/providers/accounts",
      "POST",
      { provider: f.provider, label: f.label.trim(), secret: f.secret.trim(), priority: Math.max(1, f.priority), monthly_budget: f.budget, daily_requests: f.daily },
      "Account added.",
    );
    if (r) {
      setF({ ...f, label: "", secret: "" });
      onDone();
    }
  }
  return (
    <Panel title="Add an account" sub="The key is encrypted before it is stored and never shown again. Add only accounts you're allowed to use together.">
      <form
        className="ad-form"
        onSubmit={(e) => {
          e.preventDefault();
          void submit();
        }}
      >
        <div className="ad-field">
          <span className="ad-field-label">Provider</span>
          <Seg label="Provider" value={f.provider} onChange={(p) => setF({ ...f, provider: p })} options={PROVS.map((p) => ({ value: p, label: NAME[p] }))} />
        </div>
        <Field label="Label" htmlFor="pva-label" hint="Your own name for it, e.g. “Hunter team plan”.">
          <input id="pva-label" type="text" maxLength={80} value={f.label} onChange={(e) => setF({ ...f, label: e.target.value })} />
        </Field>
        <Field label="API key" htmlFor="pva-secret">
          <input id="pva-secret" type="password" autoComplete="off" spellCheck={false} maxLength={400} value={f.secret} onChange={(e) => setF({ ...f, secret: e.target.value })} placeholder="Paste the key" />
        </Field>
        <Field label="Priority" htmlFor="pva-prio" hint="Lower is tried first, after the main key.">
          <input id="pva-prio" type="text" inputMode="numeric" value={f.priority} onChange={(e) => setF({ ...f, priority: Math.floor(num(e.target.value) ?? 1) })} />
        </Field>
        <Field label="Monthly budget" htmlFor="pva-bud" hint={f.provider === "headcount" ? "In records." : "In credits."}>
          <input id="pva-bud" type="text" inputMode="decimal" placeholder="No budget" value={f.budget ?? ""} onChange={(e) => setF({ ...f, budget: num(e.target.value) })} />
        </Field>
        <Field label="Requests per day" htmlFor="pva-day">
          <input id="pva-day" type="text" inputMode="numeric" placeholder="No limit" value={f.daily ?? ""} onChange={(e) => setF({ ...f, daily: num(e.target.value) })} />
        </Field>
        <SaveBar saving={save.saving} error={save.error} saved={save.saved} dirty={ok} label="Add account" onSave={() => void submit()} />
      </form>
    </Panel>
  );
}

function AccountsView({ accounts, onChange }: { accounts: Account[]; onChange: () => void }) {
  const [prov, setProv] = useState<"" | Prov>("");
  const [sort, setSort] = useState<"priority" | "usage" | "status">("priority");
  const rows = useMemo(() => {
    const r = accounts.filter((a) => !prov || a.provider === prov);
    if (sort === "usage") r.sort((x, y) => y.used_this_month - x.used_this_month);
    else if (sort === "status") r.sort((x, y) => (x.state === "ready" ? 0 : 1) - (y.state === "ready" ? 0 : 1) || x.state.localeCompare(y.state));
    return r;
  }, [accounts, prov, sort]);
  return (
    <Panel title="Accounts" sub="The main key comes from API keys and is always tried first. 'Used' is Landed's own count; 'Provider says' is the provider's own number where it reports one.">
      <div className="pv-filters">
        <Seg label="Provider" value={prov} onChange={setProv} options={[{ value: "" as const, label: "All" }, ...PROVS.map((p) => ({ value: p, label: NAME[p] }))]} />
        <div className="ad-field pv-sort">
          <label className="ad-field-label" htmlFor="pv-sort">
            Sort
          </label>
          <select id="pv-sort" value={sort} onChange={(e) => setSort(e.target.value as typeof sort)}>
            <option value="priority">Routing order</option>
            <option value="usage">Most used</option>
            <option value="status">Ready first</option>
          </select>
        </div>
      </div>
      {rows.length ? (
        <div className="ad-table-wrap">
          <table className="ad-table">
            <thead>
              <tr>
                <th scope="col">Account</th>
                <th scope="col">State</th>
                <th scope="col" className="num">Priority</th>
                <th scope="col" className="num">Used / budget</th>
                <th scope="col" className="num">Provider says</th>
                <th scope="col" className="num">Requests</th>
                <th scope="col">Last result</th>
                <th scope="col">
                  <span className="ad-sr">Actions</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {rows.map((a) => (
                <AccountRow key={`${a.provider}-${a.id}`} a={a} onChange={onChange} />
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <Empty>No accounts for this provider. Add its key in API keys, or add an account below.</Empty>
      )}
    </Panel>
  );
}

// ---- usage ----------------------------------------------------------------------------------------------------------
function UsageView() {
  const [days, setDays] = useState(30);
  const [prov, setProv] = useState("");
  const [status, setStatus] = useState("");
  const qs = new URLSearchParams({ days: String(days), ...(prov ? { provider: prov } : {}), ...(status ? { status } : {}) }).toString();
  const { data, error, loading, reload } = useLoad<Usage>(`/admin/providers/usage?${qs}`);
  return (
    <Panel title="Usage" sub="Every external API in one table: contact and company data, and AI.">
      <div className="pv-filters">
        <Seg
          label="Period"
          value={days}
          onChange={setDays}
          options={[
            { value: 1, label: "Today" },
            { value: 7, label: "7 days" },
            { value: 30, label: "30 days" },
          ]}
        />
        <div className="ad-field pv-sort">
          <label className="ad-field-label" htmlFor="pvu-p">
            Provider
          </label>
          <select id="pvu-p" value={prov} onChange={(e) => setProv(e.target.value)}>
            <option value="">All</option>
            {Object.keys(NAME).map((p) => (
              <option key={p} value={p}>
                {NAME[p]}
              </option>
            ))}
          </select>
        </div>
        <div className="ad-field pv-sort">
          <label className="ad-field-label" htmlFor="pvu-s">
            Result
          </label>
          <select id="pvu-s" value={status} onChange={(e) => setStatus(e.target.value)}>
            <option value="">All</option>
            <option value="ok">Succeeded</option>
            <option value="failed">Failed</option>
            <option value="cached">From saved copy</option>
          </select>
        </div>
      </div>
      {loading && !data ? (
        <Loading label="Loading usage" />
      ) : error ? (
        <LoadError error={error} onRetry={reload} />
      ) : data && data.rows.length ? (
        <>
          <dl className="pv-totals">
            <div>
              <dt>Requests</dt>
              <dd>{n(data.total.requests)}</dd>
            </div>
            <div>
              <dt>Succeeded</dt>
              <dd>{n(data.total.ok)}</dd>
            </div>
            <div>
              <dt>Failed</dt>
              <dd>{n(data.total.failed)}</dd>
            </div>
            <div>
              <dt>From saved copy</dt>
              <dd>{n(data.total.cached)}</dd>
            </div>
            <div>
              <dt>Used a fallback</dt>
              <dd>{n(data.total.fallback)}</dd>
            </div>
            <div>
              <dt>Est. paid AI cost</dt>
              <dd>{data.total.est_cost}</dd>
            </div>
          </dl>
          <div className="ad-table-wrap">
            <table className="ad-table">
              <thead>
                <tr>
                  <th scope="col">Provider · account</th>
                  <th scope="col">Feature</th>
                  <th scope="col" className="num">Requests</th>
                  <th scope="col" className="num">OK / failed</th>
                  <th scope="col" className="num">Saved copy</th>
                  <th scope="col" className="num">Fallback</th>
                  <th scope="col" className="num">Consumed</th>
                </tr>
              </thead>
              <tbody>
                {data.rows.map((r, i) => (
                  <tr key={i}>
                    <td>
                      {NAME[r.provider] ?? r.provider}
                      <span className="ad-cellsub">{r.account}</span>
                    </td>
                    <td>{r.feature || "—"}</td>
                    <td className="num">{n(r.requests)}</td>
                    <td className="num">
                      {n(r.ok)} / {n(r.failed)}
                    </td>
                    <td className="num">{n(r.cached)}</td>
                    <td className="num">{n(r.fallback)}</td>
                    <td className="num">
                      {r.kind === "ai" ? `${n(r.tokens)} tokens` : r.provider === "headcount" ? `${n(r.records)} records` : `${n(r.credits)} credits`}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {data.notes.map((x) => (
            <p key={x} className="ad-hint">
              {x}
            </p>
          ))}
        </>
      ) : (
        <Empty>No external API calls in this period.</Empty>
      )}
    </Panel>
  );
}

export default function Providers() {
  const { data, error, loading, reload } = useLoad<Overview>("/admin/providers");
  return (
    <>
      <SectionHead title="API & providers" sub="Accounts, routing and usage for every external API. Users never see provider names." />
      {loading && !data ? (
        <Loading label="Loading providers" />
      ) : error ? (
        <LoadError error={error} onRetry={reload} />
      ) : data ? (
        <>
          <RoutingView routing={data.routing} />
          <AccountsView accounts={data.accounts} onChange={reload} />
          <AddAccount onDone={reload} />
          <RulesView data={data} onSaved={reload} />
          <UsageView />
          <Panel title="Notes">
            <ul className="pv-notes">
              {data.notes.map((x) => (
                <li key={x}>{x}</li>
              ))}
            </ul>
          </Panel>
        </>
      ) : null}
    </>
  );
}
