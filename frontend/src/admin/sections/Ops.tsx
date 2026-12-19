import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { dateTime } from "../../auth/format";
import { useLoad, useSave, type SettingsValues } from "../api";
import { Empty, Field, LoadError, Loading, Panel, SaveBar, SectionHead, Seg, Switch, n } from "../ui";

type AI = SettingsValues["ai"];
interface OpsData {
  days: string[];
  ai: Record<string, { ok: number; error: number; tokens_in: number; tokens_out: number; estimated_cost: number; avg_ms: number | null }>;
  ai_config: AI & { env_primary: string };
  http: Record<string, { "2xx": number; "3xx": number; "4xx": number; "5xx": number; avg_ms: number | null }>;
  counters: Record<string, Record<string, number>>;
  latency_since_restart: Record<string, { n: number; p50_ms: number; p95_ms: number; max_ms: number }>;
  live: {
    optimizations: { running: number; done: number; failed: number; max_running: number } | null;
    parse_slots_free: number | null;
    company_index: { started: boolean | null; complete: boolean | null; boards: number; jobs: number; last_full_refresh: string | null } | null;
  };
  process: { uptime_s: number; rss_mb: number | null; db_mb: number | null };
  referrals?: {
    generated_by_current_plan: Record<string, number>;
    tracked_accounts: number;
    retention: {
      retention_days: number;
      last_success_at: number | null;
      last_success_deleted: number | null;
      deleted_30d: number;
      failures_30d: number;
      last_failure_at: number | null;
      last_failure_reason: string | null;
      next_run_at: number | null;
      referral_records: number;
      expiring_30d: number;
    };
  };
}

const ts = (s: number | null | undefined) => (s ? dateTime(new Date(s * 1000).toISOString()) : "Never");

const RANGES = [1, 7, 30];
const COUNTER_TITLE: Record<string, string> = {
  quota_denied: "Allowance refusals",
  security: "Security events",
  auth: "Sign-in events",
  billing: "Billing events",
  ai_error: "AI provider failures",
  server_error: "Server errors",
  usage_failed: "Failed uses (not charged)",
};

function uptime(s: number): string {
  const d = Math.floor(s / 86400);
  const h = Math.floor((s % 86400) / 3600);
  const m = Math.floor((s % 3600) / 60);
  return d ? `${d} d ${h} h` : h ? `${h} h ${m} min` : `${m} min`;
}

function cost(v: number, cur: string): string {
  try {
    return new Intl.NumberFormat(undefined, { style: "currency", currency: cur, maximumFractionDigits: v < 1 ? 4 : 2 }).format(v);
  } catch {
    return `${v.toFixed(4)} ${cur}`;
  }
}

/** The ops answer adds env_primary (read-only); the settings endpoint refuses unknown keys. */
function clean(a: AI & { env_primary?: string }): AI {
  const { enabled, primary, groq_model, gemini_model, prices, price_currency } = a;
  return { enabled, primary, groq_model, gemini_model, prices, price_currency };
}

function AISettings({ initial, onSaved }: { initial: AI & { env_primary?: string }; onSaved: () => void }) {
  const save = useSave();
  const [v, setV] = useState<AI>(() => clean(initial));
  const [base, setBase] = useState(() => JSON.stringify(clean(initial)));
  useEffect(() => {
    setV(clean(initial));
    setBase(JSON.stringify(clean(initial)));
  }, [initial]);
  const dirty = JSON.stringify(v) !== base;
  const price = (p: "groq" | "gemini", k: "input_per_million" | "output_per_million", raw: string) => {
    const num = raw === "" ? 0 : Number(raw);
    if (!Number.isFinite(num) || num < 0) return;
    setV({ ...v, prices: { ...v.prices, [p]: { ...v.prices[p], [k]: num } } });
  };
  return (
    <>
      <div className="ad-form">
        <div className="ad-field">
          <span className="ad-field-label">AI features</span>
          <Switch checked={v.enabled} onChange={(x) => setV({ ...v, enabled: x })} label={v.enabled ? "On" : "Off for everyone"} />
          <p className="ad-hint">Off stops every AI call; the AI tools answer that they're unavailable.</p>
        </div>
        <Field label="Try first" htmlFor="ai-primary" hint="The other provider is used when this one fails.">
          <select id="ai-primary" value={v.primary} onChange={(e) => setV({ ...v, primary: e.target.value as AI["primary"] })}>
            <option value="groq">Groq</option>
            <option value="gemini">Gemini</option>
          </select>
        </Field>
        <Field label="Groq model" htmlFor="ai-groq" hint="Leave empty for the server default.">
          <input id="ai-groq" type="text" className="ad-mono" value={v.groq_model} maxLength={120} placeholder="Server default" onChange={(e) => setV({ ...v, groq_model: e.target.value.trim() })} />
        </Field>
        <Field label="Gemini model" htmlFor="ai-gemini" hint="Leave empty for the server default.">
          <input id="ai-gemini" type="text" className="ad-mono" value={v.gemini_model} maxLength={120} placeholder="Server default" onChange={(e) => setV({ ...v, gemini_model: e.target.value.trim() })} />
        </Field>
        {(["groq", "gemini"] as const).map((p) => (
          <div key={p} className="ad-field" style={{ gridColumn: "span 1" }}>
            <span className="ad-field-label">{p === "groq" ? "Groq" : "Gemini"} price per million tokens</span>
            <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8 }}>
              <div className="ad-unit has-post">
                <input
                  type="number"
                  min={0}
                  max={1000}
                  step="0.01"
                  aria-label={`${p} input price per million tokens`}
                  value={v.prices[p].input_per_million || ""}
                  placeholder="Not set"
                  onChange={(e) => price(p, "input_per_million", e.target.value)}
                />
                <span className="post">in</span>
              </div>
              <div className="ad-unit has-post">
                <input
                  type="number"
                  min={0}
                  max={1000}
                  step="0.01"
                  aria-label={`${p} output price per million tokens`}
                  value={v.prices[p].output_per_million || ""}
                  placeholder="Not set"
                  onChange={(e) => price(p, "output_per_million", e.target.value)}
                />
                <span className="post">out</span>
              </div>
            </div>
            <p className="ad-hint">Only for the cost estimate above. Empty counts as free.</p>
          </div>
        ))}
        <Field label="Price currency" htmlFor="ai-cur" hint="3 letters, e.g. USD.">
          <input id="ai-cur" type="text" maxLength={3} value={v.price_currency} onChange={(e) => setV({ ...v, price_currency: e.target.value.toUpperCase() })} />
        </Field>
      </div>
      <SaveBar
        saving={save.saving}
        error={save.error}
        saved={save.saved}
        dirty={dirty}
        onSave={async () => {
          const r = await save.run<{ value: AI }>("/admin/settings/ai", "PUT", v, "Saved. Applies from the next AI call.");
          if (r) {
            setV(clean(r.value));
            setBase(JSON.stringify(clean(r.value)));
            onSaved();
          }
        }}
      />
    </>
  );
}

export default function Ops() {
  const [params, setParams] = useSearchParams();
  const days = RANGES.includes(Number(params.get("days"))) ? Number(params.get("days")) : 7;
  const { data, error, loading, reload } = useLoad<OpsData>(`/admin/ops?days=${days}`);
  const head = (
    <SectionHead
      title="AI & operations"
      sub="How the AI providers and the server are doing. Counters are per UTC day; live numbers are for this server process."
      actions={
        <>
          <Seg label="Time range" value={days} onChange={(v) => setParams(v === 7 ? {} : { days: String(v) })} options={RANGES.map((r) => ({ value: r, label: r === 1 ? "Today" : `${r} days` }))} />
          <button type="button" className="btn" onClick={reload} disabled={loading}>
            {loading ? "Refreshing…" : "Refresh"}
          </button>
        </>
      }
    />
  );
  if (error && !data) return (<>{head}<LoadError error={error} onRetry={reload} /></>);
  if (!data) return (<>{head}<Loading /></>);

  const cur = data.ai_config.price_currency;
  const models = Object.entries(data.ai).sort((a, b) => b[1].ok + b[1].error - (a[1].ok + a[1].error));
  const groups = Object.entries(data.http).sort((a, b) => a[0].localeCompare(b[0]));
  const lat = Object.entries(data.latency_since_restart);
  const totalCost = models.reduce((s, [, a]) => s + a.estimated_cost, 0);
  const noPrices = Object.values(data.ai_config.prices).every((p) => !p.input_per_million && !p.output_per_million);
  const counters = Object.entries(data.counters);

  return (
    <>
      {head}
      <Panel
        title="AI models"
        sub={
          <>
            Cost is an <strong>estimate</strong> from token counts and the prices set below, not a bill.{" "}
            {noPrices ? "No prices are set yet, so it shows nothing." : <>Estimated total: {cost(totalCost, cur)}.</>}
          </>
        }
      >
        {models.length === 0 ? (
          <Empty>No AI calls in this period.</Empty>
        ) : (
          <div className="ad-table-wrap">
            <table className="ad-table">
              <thead>
                <tr>
                  <th scope="col">Model</th>
                  <th scope="col" className="num">Succeeded</th>
                  <th scope="col" className="num">Failed</th>
                  <th scope="col" className="num">Failure rate</th>
                  <th scope="col" className="num">Average time</th>
                  <th scope="col" className="num">Tokens in</th>
                  <th scope="col" className="num">Tokens out</th>
                  <th scope="col" className="num">Cost (estimate)</th>
                </tr>
              </thead>
              <tbody>
                {models.map(([m, a]) => {
                  const calls = a.ok + a.error;
                  const rate = calls ? Math.round((1000 * a.error) / calls) / 10 : 0;
                  return (
                    <tr key={m}>
                      <td className="ad-mono">{m}</td>
                      <td className="num">{n(a.ok)}</td>
                      <td className="num">{n(a.error)}</td>
                      <td className="num">{calls ? `${rate}%` : "—"}</td>
                      <td className="num">{a.avg_ms != null ? `${(a.avg_ms / 1000).toFixed(1)} s` : "—"}</td>
                      <td className="num">{n(a.tokens_in)}</td>
                      <td className="num">{n(a.tokens_out)}</td>
                      <td className="num">{noPrices ? "—" : cost(a.estimated_cost, cur)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </Panel>

      <Panel title="AI settings" sub={`The server's own default provider is ${data.ai_config.env_primary}.`}>
        <AISettings initial={data.ai_config} onSaved={reload} />
      </Panel>

      <Panel title="Requests by feature group" sub="Answers the server sent, by status class.">
        {groups.length === 0 ? (
          <Empty>No requests counted in this period.</Empty>
        ) : (
          <div className="ad-table-wrap">
            <table className="ad-table">
              <thead>
                <tr>
                  <th scope="col">Group</th>
                  <th scope="col" className="num">OK (2xx)</th>
                  <th scope="col" className="num">Refused (4xx)</th>
                  <th scope="col" className="num">Server errors (5xx)</th>
                  <th scope="col" className="num">Average time</th>
                </tr>
              </thead>
              <tbody>
                {groups.map(([g, h]) => (
                  <tr key={g}>
                    <td>{g}</td>
                    <td className="num">{n(h["2xx"] + (h["3xx"] ?? 0))}</td>
                    <td className="num">{n(h["4xx"])}</td>
                    <td className="num">{h["5xx"] > 0 ? <strong style={{ color: "#9e2f2f" }}>{n(h["5xx"])}</strong> : n(h["5xx"])}</td>
                    <td className="num">{h.avg_ms != null ? `${n(h.avg_ms)} ms` : "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Panel>

      <Panel title="Events">
        {counters.length === 0 ? (
          <Empty>No refusals, security, sign-in or billing events in this period.</Empty>
        ) : (
          <div className="ad-multiples">
            {counters.map(([name, dims]) => (
              <div key={name}>
                <h3 className="ad-h3">{COUNTER_TITLE[name] ?? name}</h3>
                <div className="ad-table-wrap">
                  <table className="ad-table">
                    <tbody>
                      {Object.entries(dims)
                        .sort((a, b) => b[1] - a[1])
                        .map(([d, c]) => (
                          <tr key={d}>
                            <td>{d.replace(/_/g, " ").replace(/:/g, ": ")}</td>
                            <td className="num">{n(c)}</td>
                          </tr>
                        ))}
                    </tbody>
                  </table>
                </div>
              </div>
            ))}
          </div>
        )}
      </Panel>

      <div className="ad-cols">
        <Panel title="Running now">
          <dl className="ad-kv">
            <dt>Resume optimisations</dt>
            <dd>
              {data.live.optimizations
                ? `${data.live.optimizations.running} running of ${data.live.optimizations.max_running} allowed, ${data.live.optimizations.done} done, ${data.live.optimizations.failed} failed`
                : "Not available"}
            </dd>
            <dt>Resume reading slots free</dt>
            <dd>{data.live.parse_slots_free ?? "Not available"}</dd>
            <dt>Company job index</dt>
            <dd>
              {data.live.company_index
                ? data.live.company_index.started
                  ? `${n(data.live.company_index.jobs)} jobs from ${n(data.live.company_index.boards)} boards${data.live.company_index.complete ? "" : ", still loading"}. Last full refresh ${dateTime(data.live.company_index.last_full_refresh)}`
                  : "Not started on this server"
                : "Not available"}
            </dd>
          </dl>
        </Panel>
        <Panel title="Server process">
          <dl className="ad-kv">
            <dt>Up for</dt>
            <dd>{uptime(data.process.uptime_s)}</dd>
            <dt>Memory</dt>
            <dd>{data.process.rss_mb != null ? `${data.process.rss_mb} MB` : "Not available on this system"}</dd>
            <dt>Database size</dt>
            <dd>{data.process.db_mb != null ? `${data.process.db_mb} MB` : "Not available"}</dd>
          </dl>
        </Panel>
      </div>

      {data.referrals && (
        <div className="ad-cols">
          <Panel title="Referral Assist" sub="Counts only. Messages, notes and companies are never shown here.">
            <dl className="ad-kv">
              <dt>Messages written, by plan held now</dt>
              <dd>
                {Object.keys(data.referrals.generated_by_current_plan).length
                  ? Object.entries(data.referrals.generated_by_current_plan).map(([k, v]) => `${k}: ${n(v)}`).join(" · ")
                  : "None in this period"}
              </dd>
              <dt>Accounts using the tracker</dt>
              <dd>{n(data.referrals.tracked_accounts)}</dd>
              <dt>Referral records stored</dt>
              <dd>{n(data.referrals.retention.referral_records)}</dd>
            </dl>
          </Panel>
          <Panel title="Referral retention cleanup" sub={`Records are deleted ${data.referrals.retention.retention_days} days after they were created.`}>
            <dl className="ad-kv">
              <dt>Last successful run</dt>
              <dd>{ts(data.referrals.retention.last_success_at)}{data.referrals.retention.last_success_deleted != null ? ` (${n(data.referrals.retention.last_success_deleted)} deleted)` : ""}</dd>
              <dt>Deleted in the last 30 days</dt>
              <dd>{n(data.referrals.retention.deleted_30d)}</dd>
              <dt>Failed runs in the last 30 days</dt>
              <dd>{n(data.referrals.retention.failures_30d)}{data.referrals.retention.last_failure_reason ? ` (last: ${data.referrals.retention.last_failure_reason}, ${ts(data.referrals.retention.last_failure_at)})` : ""}</dd>
              <dt>Next run</dt>
              <dd>{data.referrals.retention.next_run_at ? ts(data.referrals.retention.next_run_at) : "Within a minute of the server starting"}</dd>
              <dt>Expiring in the next 30 days</dt>
              <dd>{n(data.referrals.retention.expiring_30d)}</dd>
            </dl>
          </Panel>
        </div>
      )}

      <Panel title="Response times since the last restart" sub="Half of requests are faster than the median; 95 in 100 are faster than p95.">
        {lat.length === 0 ? (
          <Empty>No requests timed since the server started.</Empty>
        ) : (
          <div className="ad-table-wrap">
            <table className="ad-table">
              <thead>
                <tr>
                  <th scope="col">Group</th>
                  <th scope="col" className="num">Requests</th>
                  <th scope="col" className="num">Median</th>
                  <th scope="col" className="num">p95</th>
                  <th scope="col" className="num">Slowest</th>
                </tr>
              </thead>
              <tbody>
                {lat.map(([g, l]) => (
                  <tr key={g}>
                    <td>{g}</td>
                    <td className="num">{n(l.n)}</td>
                    <td className="num">{n(l.p50_ms)} ms</td>
                    <td className="num">{n(l.p95_ms)} ms</td>
                    <td className="num">{n(l.max_ms)} ms</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Panel>
    </>
  );
}
