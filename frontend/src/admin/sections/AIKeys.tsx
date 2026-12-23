// AI management (backend/app/saas/ai_pool.py): several keys per AI provider, how one is chosen, the limits that
// stop spending, and what each key has been used for. Keys are write-only: only a label and the last four
// characters ever come back from the server.
import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import Dialog from "../../components/Dialog";
import { ago, dateTime } from "../../auth/format";
import { useAdminCall, useLoad, useSave, type AIKeyRow, type AIOverview, type AIPoolConfig, type AIUsageRow } from "../api";
import { Empty, Field, LoadError, Loading, n, Panel, SaveBar, SectionHead, Seg, Status, Switch } from "../ui";

type Prov = "groq" | "gemini" | "openai";
const PROVS: Prov[] = ["groq", "gemini", "openai"];
const NAME: Record<Prov, string> = { groq: "Groq", gemini: "Google Gemini", openai: "OpenAI (paid)" };

const iso = (t: number) => new Date(t * 1000).toISOString();

function int(raw: string): number | null {
  if (raw.trim() === "") return null;
  const v = Math.floor(Number(raw));
  return Number.isFinite(v) && v >= 0 ? v : null;
}

function NumField({ id, label, hint, value, onChange }: { id: string; label: string; hint?: string; value: number | null; onChange: (v: number | null) => void }) {
  return (
    <Field label={label} htmlFor={id} hint={hint}>
      <input id={id} type="text" inputMode="numeric" placeholder="No limit" value={value ?? ""} onChange={(e) => onChange(int(e.target.value))} />
    </Field>
  );
}

function AddKey({ onDone }: { onDone: () => void }) {
  const save = useSave();
  const [f, setF] = useState({ provider: "groq" as Prov, label: "", secret: "", model: "", priority: 100, daily: null as number | null, monthly: null as number | null });
  const ok = f.label.trim() && f.secret.trim().length >= 16 && !save.saving;
  async function submit() {
    if (!ok) return;
          const r = await save.run("/admin/ai/keys", "POST", {
            provider: f.provider,
            label: f.label.trim(),
            secret: f.secret.trim(),
            model: f.model.trim(),
            priority: f.priority,
            daily_requests: f.daily,
            monthly_requests: f.monthly,
          }, "Key added.");
    if (r) {
      setF({ ...f, label: "", secret: "", model: "" });
      onDone();
    }
  }
  return (
    <Panel title="Add an API key" sub="The key is encrypted before it is stored and is never shown again. Only add keys you are allowed to use together.">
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
        <Field label="Label" htmlFor="aik-label" hint="Your own name for it, e.g. “Groq main”.">
          <input id="aik-label" type="text" maxLength={80} value={f.label} onChange={(e) => setF({ ...f, label: e.target.value })} />
        </Field>
        <Field label="API key" htmlFor="aik-secret">
          <input id="aik-secret" type="password" autoComplete="off" spellCheck={false} maxLength={400} value={f.secret} onChange={(e) => setF({ ...f, secret: e.target.value })} placeholder="Paste the key" />
        </Field>
        <Field label="Model" htmlFor="aik-model" hint="Leave empty to use the provider's model below.">
          <input id="aik-model" type="text" maxLength={120} value={f.model} onChange={(e) => setF({ ...f, model: e.target.value })} />
        </Field>
        <Field label="Priority" htmlFor="aik-prio" hint="Lower is tried first (with the Priority policy).">
          <input id="aik-prio" type="text" inputMode="numeric" value={f.priority} onChange={(e) => setF({ ...f, priority: int(e.target.value) ?? 0 })} />
        </Field>
        <NumField id="aik-day" label="Requests per day" value={f.daily} onChange={(v) => setF({ ...f, daily: v })} />
        <NumField id="aik-month" label="Requests per month" value={f.monthly} onChange={(v) => setF({ ...f, monthly: v })} />
        <SaveBar saving={save.saving} error={save.error} saved={save.saved} dirty={!!ok} label="Add key" onSave={() => void submit()} />
      </form>
    </Panel>
  );
}

function KeyRowView({ k, onChange }: { k: AIKeyRow; onChange: () => void }) {
  const api = useAdminCall();
  const act = useSave();
  const [edit, setEdit] = useState(false);
  const [del, setDel] = useState(false);
  const [test, setTest] = useState<{ ok: boolean; message: string } | null>(null);
  const [testing, setTesting] = useState(false);
  const [e, setE] = useState({ label: k.label, model: k.model, priority: k.priority, daily: k.limits.daily_requests, monthly: k.limits.monthly_requests, secret: "" });
  const tone = k.status !== "active" ? k.status : k.eligible ? "active" : "pending";
  return (
    <tr>
      <td>
        <strong>{k.label}</strong>
        <span className="ad-cellsub ad-mono">{k.masked}</span>
      </td>
      <td className="ad-mono">{k.model || "—"}</td>
      <td>
        <Status value={tone === "invalid" ? "failed" : tone === "disabled" ? "cancelled" : tone} label={k.status === "active" ? (k.eligible ? "Active" : "Paused") : k.status === "invalid" ? "Invalid" : "Disabled"} />
        {k.blocked_reason && <span className="ad-cellsub">{k.blocked_reason}</span>}
      </td>
      <td className="num">
        {n(k.usage.today)} / {n(k.limits.daily_requests)}
        <span className="ad-cellsub">today</span>
      </td>
      <td className="num">
        {n(k.usage.month)} / {n(k.limits.monthly_requests)}
        <span className="ad-cellsub">{k.monthly_requests_left == null ? "this month" : `${n(k.monthly_requests_left)} left`}</span>
      </td>
      <td className="num">
        {n(k.usage.month_tokens)}
        <span className="ad-cellsub">measured tokens</span>
        {k.usage.month_est_cost != null && <span className="ad-cellsub">est. {k.usage.month_est_cost}</span>}
      </td>
      <td>
        {k.last_ok_at ? <span title={dateTime(iso(k.last_ok_at))}>OK {ago(iso(k.last_ok_at))}</span> : "Never used"}
        {k.last_error_at && (
          <span className="ad-cellsub" title={k.last_error ?? ""}>
            Failed {ago(iso(k.last_error_at))}
          </span>
        )}
        {k.usage.month_rate_limited > 0 && <span className="ad-cellsub">{k.usage.month_rate_limited} rate-limited this month</span>}
      </td>
      <td className="ad-actions-cell">
        <button type="button" className="ad-linkbtn" onClick={() => setEdit(true)}>Edit</button>
        <button
          type="button"
          className="ad-linkbtn"
          disabled={act.saving}
          onClick={async () => {
            if (await act.run(`/admin/ai/keys/${k.id}`, "PATCH", { status: k.status === "active" ? "disabled" : "active" })) onChange();
          }}
        >
          {k.status === "active" ? "Disable" : "Enable"}
        </button>
        <button
          type="button"
          className="ad-linkbtn"
          disabled={testing}
          title="Sends one tiny real request with this key. Free-tier keys use one request of their quota."
          onClick={async () => {
            setTesting(true);
            const r = await api<{ ok: boolean; message: string }>(`/admin/ai/keys/${k.id}/test`, { method: "POST" });
            setTesting(false);
            setTest(r.ok ? r.data : { ok: false, message: r.detail });
            onChange();
          }}
        >
          {testing ? "Testing…" : "Test"}
        </button>
        <button type="button" className="ad-linkbtn" onClick={() => setDel(true)}>Delete</button>
        {test && (
          <span className={"ad-cellsub " + (test.ok ? "ad-save-ok" : "ad-save-err")} role="status">
            {test.message}
          </span>
        )}
        {act.error && <span className="ad-cellsub ad-save-err" role="alert">{act.error}</span>}
        <Dialog
          open={edit}
          onClose={() => !act.saving && setEdit(false)}
          dismissable={!act.saving}
          title={`Edit ${k.label}`}
          actions={
            <>
              <button type="button" className="btn" onClick={() => setEdit(false)} disabled={act.saving}>Cancel</button>
              <button
                type="button"
                className="btn ad-btn-ink"
                disabled={act.saving || !e.label.trim()}
                onClick={async () => {
                  const clear = (["daily_requests", "monthly_requests"] as const).filter((x) => (x === "daily_requests" ? e.daily : e.monthly) == null);
                  const body: Record<string, unknown> = { label: e.label.trim(), model: e.model.trim(), priority: e.priority, clear_limits: clear };
                  if (e.daily != null) body.daily_requests = e.daily;
                  if (e.monthly != null) body.monthly_requests = e.monthly;
                  if (e.secret.trim()) body.secret = e.secret.trim();
                  if (await act.run(`/admin/ai/keys/${k.id}`, "PATCH", body)) {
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
            <Field label="Label" htmlFor={`aie-l-${k.id}`}>
              <input id={`aie-l-${k.id}`} type="text" maxLength={80} value={e.label} onChange={(x) => setE({ ...e, label: x.target.value })} />
            </Field>
            <Field label="Model" htmlFor={`aie-m-${k.id}`}>
              <input id={`aie-m-${k.id}`} type="text" maxLength={120} value={e.model} onChange={(x) => setE({ ...e, model: x.target.value })} />
            </Field>
            <Field label="Priority" htmlFor={`aie-p-${k.id}`}>
              <input id={`aie-p-${k.id}`} type="text" inputMode="numeric" value={e.priority} onChange={(x) => setE({ ...e, priority: int(x.target.value) ?? 0 })} />
            </Field>
            <NumField id={`aie-d-${k.id}`} label="Requests per day" value={e.daily} onChange={(v) => setE({ ...e, daily: v })} />
            <NumField id={`aie-mo-${k.id}`} label="Requests per month" value={e.monthly} onChange={(v) => setE({ ...e, monthly: v })} />
            <Field label="Replace the key" htmlFor={`aie-s-${k.id}`} hint="Leave empty to keep the saved key.">
              <input id={`aie-s-${k.id}`} type="password" autoComplete="off" maxLength={400} value={e.secret} onChange={(x) => setE({ ...e, secret: x.target.value })} />
            </Field>
          </div>
          {act.error && <p className="ad-dlg-error" role="alert">{act.error}</p>}
        </Dialog>
        <Dialog
          open={del}
          onClose={() => !act.saving && setDel(false)}
          dismissable={!act.saving}
          tone="danger"
          title={`Delete ${k.label}?`}
          actions={
            <>
              <button type="button" className="btn" onClick={() => setDel(false)} disabled={act.saving}>Cancel</button>
              <button
                type="button"
                className="btn btn-danger"
                disabled={act.saving}
                onClick={async () => {
                  if (await act.run(`/admin/ai/keys/${k.id}`, "DELETE")) {
                    setDel(false);
                    onChange();
                  }
                }}
              >
                {act.saving ? "Deleting…" : "Delete key"}
              </button>
            </>
          }
        >
          <p>The encrypted key is wiped. Its usage history stays for the reports. To use it again you would paste it again.</p>
        </Dialog>
      </td>
    </tr>
  );
}

function Settings({ data, onSaved }: { data: AIOverview; onSaved: () => void }) {
  const save = useSave();
  const [v, setV] = useState<AIPoolConfig>(data.config);
  const [base, setBase] = useState(JSON.stringify(data.config));
  useEffect(() => {
    setV(data.config);
    setBase(JSON.stringify(data.config));
  }, [data.config]);
  const dirty = JSON.stringify(v) !== base;
  const setP = (p: Prov, patch: Partial<AIPoolConfig["providers"][Prov]>) => setV({ ...v, providers: { ...v.providers, [p]: { ...v.providers[p], ...patch } } });
  const routes = Object.entries(data.features);
  return (
    <Panel title="Rules" sub="Which key is chosen, and the limits that stop AI use before a provider's own limit or your budget is reached.">
      <div className="ad-form">
        <div className="ad-field">
          <span className="ad-field-label">How a key is chosen</span>
          <Seg
            label="Selection policy"
            value={v.selection}
            onChange={(s) => setV({ ...v, selection: s })}
            options={[
              { value: "priority", label: "Priority" },
              { value: "least_used", label: "Least used" },
              { value: "round_robin", label: "Take turns" },
            ]}
          />
          <p className="ad-hint">Only keys that are within their limits and not cooling down are ever chosen.</p>
        </div>
        <div className="ad-field">
          <span className="ad-field-label">Paid AI (OpenAI)</span>
          <Switch checked={v.paid_allowed} onChange={(x) => setV({ ...v, paid_allowed: x })} label={v.paid_allowed ? "Allowed, within the budget below" : "Off: no paid calls"} />
        </div>
        <NumField id="aip-gd" label="All AI requests per day" value={v.global_daily_requests} onChange={(x) => setV({ ...v, global_daily_requests: x })} />
        <NumField id="aip-gm" label="All AI requests per month" value={v.global_monthly_requests} onChange={(x) => setV({ ...v, global_monthly_requests: x })} />
        <NumField id="aip-ud" label="Per person per day" hint="Signed-in people. You are exempt." value={v.user_daily_requests} onChange={(x) => setV({ ...v, user_daily_requests: x })} />
        <Field label="Attempts per request" htmlFor="aip-att" hint="Keys and providers tried before giving up, 1 to 10.">
          <input id="aip-att" type="text" inputMode="numeric" value={v.max_attempts} onChange={(e) => setV({ ...v, max_attempts: Math.min(10, Math.max(1, int(e.target.value) ?? 1)) })} />
        </Field>
      </div>

      <h3 className="ad-h3">Providers</h3>
      <div className="ad-table-wrap">
        <table className="ad-table">
          <thead>
            <tr>
              <th scope="col">Provider</th>
              <th scope="col">On</th>
              <th scope="col">Model</th>
              <th scope="col">Fallback model</th>
              <th scope="col" className="num">Per day</th>
              <th scope="col" className="num">Per month</th>
              {v.paid_allowed && <th scope="col" className="num">Monthly budget</th>}
            </tr>
          </thead>
          <tbody>
            {PROVS.map((p) => (
              <tr key={p}>
                <th scope="row">
                  {NAME[p]}
                  <span className="ad-cellsub">{data.providers[p].active_keys} active keys</span>
                </th>
                <td>
                  <Switch hideLabel checked={v.providers[p].enabled} onChange={(x) => setP(p, { enabled: x })} label={`${NAME[p]} on`} />
                </td>
                <td>
                  <label className="ad-sr" htmlFor={`aip-m-${p}`}>{NAME[p]} model</label>
                  <input id={`aip-m-${p}`} type="text" maxLength={120} placeholder={data.providers[p].default_model ?? "Required"} value={v.providers[p].model} onChange={(e) => setP(p, { model: e.target.value.trim() })} />
                </td>
                <td>
                  <label className="ad-sr" htmlFor={`aip-f-${p}`}>{NAME[p]} fallback model</label>
                  <input id={`aip-f-${p}`} type="text" maxLength={120} value={v.providers[p].fallback_model} onChange={(e) => setP(p, { fallback_model: e.target.value.trim() })} />
                </td>
                <td className="num">
                  <label className="ad-sr" htmlFor={`aip-d-${p}`}>{NAME[p]} requests per day</label>
                  <input id={`aip-d-${p}`} type="text" inputMode="numeric" placeholder="No limit" value={v.providers[p].daily_requests ?? ""} onChange={(e) => setP(p, { daily_requests: int(e.target.value) })} />
                </td>
                <td className="num">
                  <label className="ad-sr" htmlFor={`aip-mo-${p}`}>{NAME[p]} requests per month</label>
                  <input id={`aip-mo-${p}`} type="text" inputMode="numeric" placeholder="No limit" value={v.providers[p].monthly_requests ?? ""} onChange={(e) => setP(p, { monthly_requests: int(e.target.value) })} />
                </td>
                {v.paid_allowed && (
                  <td className="num">
                    {p === "openai" ? (
                      <>
                        <label className="ad-sr" htmlFor="aip-bud">OpenAI monthly budget</label>
                        <input id="aip-bud" type="text" inputMode="decimal" value={v.providers.openai.monthly_budget} onChange={(e) => setP("openai", { monthly_budget: Math.max(0, Number(e.target.value) || 0) })} />
                      </>
                    ) : (
                      "Free tier"
                    )}
                  </td>
                )}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {v.paid_allowed && (
        <div className="ad-form">
          <Field label="OpenAI price per million input tokens" htmlFor="aip-pi" hint="From OpenAI's pricing page. Used only to estimate cost.">
            <input id="aip-pi" type="text" inputMode="decimal" value={v.providers.openai.price_input_per_million} onChange={(e) => setP("openai", { price_input_per_million: Math.max(0, Number(e.target.value) || 0) })} />
          </Field>
          <Field label="OpenAI price per million output tokens" htmlFor="aip-po">
            <input id="aip-po" type="text" inputMode="decimal" value={v.providers.openai.price_output_per_million} onChange={(e) => setP("openai", { price_output_per_million: Math.max(0, Number(e.target.value) || 0) })} />
          </Field>
        </div>
      )}

      <h3 className="ad-h3">Per feature</h3>
      <div className="ad-table-wrap">
        <table className="ad-table">
          <thead>
            <tr>
              <th scope="col">Feature</th>
              <th scope="col">Try first</th>
              <th scope="col">Model</th>
              <th scope="col" className="num">Requests per day</th>
            </tr>
          </thead>
          <tbody>
            {routes.map(([f, label]) => {
              const r = v.feature_routes[f] ?? { provider: "", model: "" };
              const setR = (patch: Partial<typeof r>) => setV({ ...v, feature_routes: { ...v.feature_routes, [f]: { ...r, ...patch } } });
              const cap = v.feature_daily_requests[f];
              return (
                <tr key={f}>
                  <th scope="row">{label}</th>
                  <td>
                    <label className="ad-sr" htmlFor={`air-p-${f}`}>{label}: provider tried first</label>
                    <select id={`air-p-${f}`} value={r.provider} onChange={(e) => setR({ provider: e.target.value as typeof r.provider })}>
                      <option value="">Default order</option>
                      {PROVS.map((p) => (
                        <option key={p} value={p}>{NAME[p]}</option>
                      ))}
                    </select>
                  </td>
                  <td>
                    <label className="ad-sr" htmlFor={`air-m-${f}`}>{label}: model</label>
                    <input id={`air-m-${f}`} type="text" maxLength={120} placeholder="Provider's model" value={r.model} onChange={(e) => setR({ model: e.target.value.trim() })} />
                  </td>
                  <td className="num">
                    <label className="ad-sr" htmlFor={`air-c-${f}`}>{label}: requests per day</label>
                    <input
                      id={`air-c-${f}`}
                      type="text"
                      inputMode="numeric"
                      placeholder="No limit"
                      value={cap ?? ""}
                      onChange={(e) => {
                        const x = int(e.target.value);
                        const next = { ...v.feature_daily_requests };
                        if (x == null) delete next[f];
                        else next[f] = x;
                        setV({ ...v, feature_daily_requests: next });
                      }}
                    />
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <SaveBar
        saving={save.saving}
        error={save.error}
        saved={save.saved}
        dirty={dirty}
        onSave={async () => {
          const r = await save.run<{ value: AIPoolConfig }>("/admin/settings/ai_pool", "PUT", v, "Saved. Applies from the next AI call.");
          if (r) {
            setV(r.value);
            setBase(JSON.stringify(r.value));
            onSaved();
          }
        }}
      />
    </Panel>
  );
}

function Usage() {
  const [params, setParams] = useSearchParams();
  const provider = params.get("provider") ?? "";
  const days = [1, 7, 30].includes(Number(params.get("days"))) ? Number(params.get("days")) : 7;
  const q = new URLSearchParams({ days: String(days) });
  if (provider) q.set("provider", provider);
  const { data, error, loading, reload } = useLoad<{ rows: AIUsageRow[]; notes: string[] }>(`/admin/ai/usage?${q}`);
  const set = (k: string, v: string) => {
    const next = new URLSearchParams(params);
    if (v) next.set(k, v);
    else next.delete(k);
    setParams(next, { replace: true });
  };
  return (
    <Panel
      title="Usage"
      sub={data?.notes.join(" ")}
      actions={
        <>
          <Seg label="Provider" value={provider} onChange={(p) => set("provider", p)} options={[{ value: "", label: "All" }, ...PROVS.map((p) => ({ value: p, label: NAME[p].split(" ")[0] }))]} />
          <Seg label="Time range" value={days} onChange={(d) => set("days", d === 7 ? "" : String(d))} options={[{ value: 1, label: "Today" }, { value: 7, label: "7 days" }, { value: 30, label: "30 days" }]} />
        </>
      }
    >
      {error && !data ? (
        <LoadError error={error} onRetry={reload} />
      ) : !data || loading ? (
        <Loading />
      ) : data.rows.length === 0 ? (
        <Empty>No AI requests went through these keys in this period.</Empty>
      ) : (
        <div className="ad-table-wrap">
          <table className="ad-table">
            <thead>
              <tr>
                <th scope="col">Day (UTC)</th>
                <th scope="col">Key</th>
                <th scope="col">Model</th>
                <th scope="col">Feature</th>
                <th scope="col" className="num">Requests</th>
                <th scope="col" className="num">Failed</th>
                <th scope="col" className="num">Rate-limited</th>
                <th scope="col" className="num">Fallback</th>
                <th scope="col" className="num">Tokens in / out</th>
                <th scope="col" className="num">Est. cost</th>
              </tr>
            </thead>
            <tbody>
              {data.rows.map((r, i) => (
                <tr key={i}>
                  <td className="nowrap">{r.day}</td>
                  <td>
                    {r.label || "—"}
                    <span className="ad-cellsub">{r.provider}</span>
                  </td>
                  <td className="ad-mono">{r.model}</td>
                  <td>{r.feature || "—"}</td>
                  <td className="num">{n(r.requests)}</td>
                  <td className="num">{n(r.failed)}</td>
                  <td className="num">{n(r.limited)}</td>
                  <td className="num">{n(r.fallback)}</td>
                  <td className="num">
                    {n(r.tokens_in)} / {n(r.tokens_out)}
                    {r.unmeasured > 0 && <span className="ad-cellsub">{r.unmeasured} not reported</span>}
                  </td>
                  <td className="num">{r.est_cost ? r.est_cost : "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Panel>
  );
}

export default function AIKeys() {
  const { data, error, loading, reload } = useLoad<AIOverview>("/admin/ai");
  const head = (
    <SectionHead
      title="AI management"
      sub="API keys for Groq, Gemini and OpenAI, how they are chosen, and what they are used for."
      actions={
        <button type="button" className="btn" onClick={reload} disabled={loading}>
          {loading ? "Refreshing…" : "Refresh"}
        </button>
      }
    />
  );
  if (error && !data) return (<>{head}<LoadError error={error} onRetry={reload} /></>);
  if (!data) return (<>{head}<Loading /></>);
  return (
    <>
      {head}
      <Panel title="Keys" sub={data.pool_active ? "AI requests use these keys." : "No key is added here yet, so AI uses the single keys in API keys."}>
        <ul className="ad-alerts">
          {data.notes.map((t) => (
            <li key={t} className="is-ok">{t}</li>
          ))}
        </ul>
        {PROVS.map((p) => {
          const rows = data.keys.filter((k) => k.provider === p);
          return (
            <section key={p} aria-labelledby={`aik-h-${p}`}>
              <h3 className="ad-h3" id={`aik-h-${p}`}>
                {NAME[p]} <span className="ad-cellsub">{data.providers[p].enabled ? "switched on" : "switched off"}</span>
              </h3>
              {rows.length === 0 ? (
                <Empty>No {NAME[p]} keys.</Empty>
              ) : (
                <div className="ad-table-wrap">
                  <table className="ad-table">
                    <thead>
                      <tr>
                        <th scope="col">Key</th>
                        <th scope="col">Model</th>
                        <th scope="col">Status</th>
                        <th scope="col" className="num">Today</th>
                        <th scope="col" className="num">Month</th>
                        <th scope="col" className="num">Tokens</th>
                        <th scope="col">Last result</th>
                        <th scope="col"><span className="ad-sr">Actions</span></th>
                      </tr>
                    </thead>
                    <tbody>
                      {rows.map((k) => (
                        <KeyRowView key={k.id} k={k} onChange={reload} />
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </section>
          );
        })}
      </Panel>
      <AddKey onDone={reload} />
      <Settings data={data} onSaved={reload} />
      <Usage />
    </>
  );
}
