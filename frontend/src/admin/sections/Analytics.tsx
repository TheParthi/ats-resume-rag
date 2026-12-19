import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import { money } from "../../auth/format";
import { BarChart, shortDay } from "../charts";
import { useLoad, type SettingsResponse } from "../api";
import { Empty, LoadError, Loading, Panel, SectionHead, Seg, n } from "../ui";

interface AnalyticsData {
  days: string[];
  registrations: number[];
  daily_active: number[];
  usage: Record<string, number[]>;
  funnel: { signed_up: number; used_a_feature: number; hit_a_limit: number | null; started_checkout: number; paid: number };
  limit_refusals: { dim: string; n: number }[];
  revenue: { d: string; currency: string; gross: number }[];
  refunds: { d: string; currency: string; amount: number }[];
  retention: { week: string; users: number; active: number[] }[];
  /** Product events per day (same order as `days`), their totals, and run completion for the three tracked tools. */
  events: Record<string, number[]>;
  event_totals: Record<string, number>;
  completion: Record<"ats" | "jd" | "optimization", { started: number; completed: number; failed: number; completion_percent: number | null }>;
  guest_limit_hits: number;
}

/** Event names (backend/app/saas/events.py NAMES) in plain words, in the order a visitor meets them. */
const EVENTS: [string, string][] = [
  ["signed_up", "Signed up"],
  ["limit_reached", "Reached a limit"],
  ["ats_started", "ATS analysis started"],
  ["ats_completed", "ATS analysis finished"],
  ["ats_failed", "ATS analysis failed"],
  ["jd_started", "Job match started"],
  ["jd_completed", "Job match finished"],
  ["jd_failed", "Job match failed"],
  ["optimization_started", "Optimisation started"],
  ["optimization_completed", "Optimisation finished"],
  ["optimization_failed", "Optimisation failed"],
  ["checkout_started", "Checkout started"],
  ["payment_succeeded", "Payment succeeded"],
  ["payment_failed", "Payment failed"],
  ["subscription_activated", "Plan started"],
  ["subscription_expired", "Plan ran out"],
  ["refund_requested", "Refund requested"],
  ["refund_completed", "Refund completed"],
  ["refund_failed", "Refund failed"],
];
const EVENT_LABEL = Object.fromEntries(EVENTS);
const TOOLS: { key: "ats" | "jd" | "optimization"; label: string }[] = [
  { key: "ats", label: "ATS analysis" },
  { key: "jd", label: "Job description match" },
  { key: "optimization", label: "Resume optimisation" },
];

const RANGES = [7, 30, 90, 180];

/** Money per day for one currency, as chart points over the whole range. */
function series(days: string[], rows: { d: string; currency: string; v: number }[], currency: string) {
  const by = new Map(rows.filter((r) => r.currency === currency).map((r) => [r.d, r.v]));
  return days.map((d) => ({ x: d, y: by.get(d) ?? 0 }));
}

function cohortStyle(pct: number) {
  // One hue (ink) by strength; text flips to white once the fill is dark enough to need it.
  const a = Math.min(1, pct / 100);
  return { background: `rgba(22, 21, 15, ${0.06 + a * 0.84})`, color: a > 0.45 ? "#fff" : "var(--text)" };
}

export default function Analytics() {
  const [params, setParams] = useSearchParams();
  const days = RANGES.includes(Number(params.get("days"))) ? Number(params.get("days")) : 30;
  const { data, error, loading, reload } = useLoad<AnalyticsData>(`/admin/analytics?days=${days}`);
  const settings = useLoad<SettingsResponse>("/admin/settings");
  const label = (f: string) => settings.data?.features[f]?.label ?? f;
  const [picked, setPicked] = useState("signed_up");

  const head = (
    <SectionHead
      title="Analytics"
      sub="Growth, use and money over time. Days are UTC. Counts include only successful, counted uses."
      actions={
        <Seg
          label="Time range"
          value={days}
          onChange={(v) => setParams(v === 30 ? {} : { days: String(v) })}
          options={RANGES.map((r) => ({ value: r, label: `${r} days` }))}
        />
      }
    />
  );
  if (error && !data) return (<>{head}<LoadError error={error} onRetry={reload} /></>);
  if (!data) return (<>{head}<Loading /></>);

  const pts = (arr: number[]) => data.days.map((d, i) => ({ x: d, y: arr[i] ?? 0 }));
  const usage = Object.entries(data.usage).sort((a, b) => b[1].reduce((s, v) => s + v, 0) - a[1].reduce((s, v) => s + v, 0));
  const currencies = [...new Set([...data.revenue.map((r) => r.currency), ...data.refunds.map((r) => r.currency)])];
  const f = data.funnel;
  const steps = [
    { label: "Signed up", v: f.signed_up },
    { label: "Used a feature", v: f.used_a_feature },
    ...(f.hit_a_limit == null ? [] : [{ label: "Hit a limit", v: f.hit_a_limit }]),
    { label: "Started checkout", v: f.started_checkout },
    { label: "Paid", v: f.paid },
  ];
  const refusals = [...data.limit_refusals].sort((a, b) => b.n - a.n);
  const maxWeeks = Math.max(0, ...data.retention.map((r) => r.active.length));

  return (
    <>
      {head}
      {loading && <p className="ad-count">Updating…</p>}
      <div className="ad-cols">
        <Panel title="New accounts per day">
          <BarChart points={pts(data.registrations)} label="New accounts" />
        </Panel>
        <Panel title="Active people per day" sub="Signed-in accounts that used the site that day.">
          <BarChart points={pts(data.daily_active)} label="Active people" showTotal={false} />
        </Panel>
      </div>

      <Panel title="Funnel" sub={`People who signed up in the last ${days} days, and how far they got.`}>
        {f.signed_up === 0 ? (
          <Empty>Nobody signed up in this period.</Empty>
        ) : (
          <ol className="ad-funnel">
            {steps.map((s) => {
              const pct = Math.round((100 * s.v) / f.signed_up);
              return (
                <li key={s.label}>
                  <span>{s.label}</span>
                  <div className="ad-funnel-bar" aria-hidden="true">
                    <span style={{ width: `${pct}%` }} />
                  </div>
                  <span className="num">
                    {n(s.v)}
                    <small>{pct}% of sign-ups</small>
                  </span>
                </li>
              );
            })}
          </ol>
        )}
      </Panel>

      <Panel title="Tool runs" sub="Runs of the three main tools, counted when they start and when they end. Runs that neither finished nor failed were left or are still running.">
        {TOOLS.every((t) => !data.completion?.[t.key]?.started) ? (
          <Empty>No tool runs recorded in this period.</Empty>
        ) : (
          <div className="ad-table-wrap">
            <table className="ad-table">
              <thead>
                <tr>
                  <th scope="col">Tool</th>
                  <th scope="col" className="num">Started</th>
                  <th scope="col" className="num">Finished</th>
                  <th scope="col" className="num">Failed</th>
                  <th scope="col" className="ad-rate-col">Finished of started</th>
                </tr>
              </thead>
              <tbody>
                {TOOLS.map((t) => {
                  const c = data.completion?.[t.key];
                  if (!c) return null;
                  const pct = c.completion_percent;
                  return (
                    <tr key={t.key}>
                      <th scope="row" style={{ fontWeight: 600, fontSize: 14, color: "var(--text)" }}>
                        {t.label}
                      </th>
                      <td className="num">{n(c.started)}</td>
                      <td className="num">{n(c.completed)}</td>
                      <td className="num">{n(c.failed)}</td>
                      <td className="ad-rate-col">
                        {pct == null ? (
                          <span className="muted">No runs</span>
                        ) : (
                          <span className="ad-rate">
                            <span className="ad-funnel-bar" aria-hidden="true">
                              <span style={{ width: `${Math.min(100, pct)}%` }} />
                            </span>
                            <strong>{pct}%</strong>
                          </span>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </Panel>

      <Panel
        title="Product events"
        sub="Everything the product records as it happens, deduplicated. Pick one to see it per day."
        actions={
          <div className="ad-field ad-ev-pick">
            <label htmlFor="ad-ev" className="ad-sr">
              Event to chart
            </label>
            <select id="ad-ev" value={picked} onChange={(e) => setPicked(e.target.value)}>
              {EVENTS.map(([k, l]) => (
                <option key={k} value={k}>
                  {l}
                </option>
              ))}
            </select>
          </div>
        }
      >
        <div className="ad-split-ev">
          <div className="ad-multiple">
            <h3>{EVENT_LABEL[picked] ?? picked}, per day</h3>
            <BarChart points={pts(data.events?.[picked] ?? [])} label={EVENT_LABEL[picked] ?? picked} height={140} />
          </div>
          <dl className="ad-facts ad-ev-facts">
            <div className="ad-fact">
              <dt>Guests who reached a limit</dt>
              <dd>
                {n(data.guest_limit_hits ?? 0)}
                <small>times a visitor who wasn't signed in ran out of a guest allowance</small>
              </dd>
            </div>
            <div className="ad-fact">
              <dt>Limits reached, everyone</dt>
              <dd>
                {n(data.event_totals?.limit_reached ?? 0)}
                <small>guests and signed-in accounts together</small>
              </dd>
            </div>
          </dl>
        </div>
        <details className="ad-table-toggle">
          <summary>All event totals</summary>
          <div className="ad-table-wrap">
            <table className="ad-table">
              <thead>
                <tr>
                  <th scope="col">Event</th>
                  <th scope="col" className="num">In {days} days</th>
                </tr>
              </thead>
              <tbody>
                {EVENTS.map(([k, l]) => (
                  <tr key={k}>
                    <td>{l}</td>
                    <td className="num">{n(data.event_totals?.[k] ?? 0)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </details>
      </Panel>

      <Panel title="Use by feature" sub="Successful uses per day. Each chart has its own scale.">
        {usage.length === 0 ? (
          <Empty>No counted uses in this period.</Empty>
        ) : (
          <div className="ad-multiples">
            {usage.map(([feature, arr]) => (
              <div key={feature} className="ad-multiple">
                <h3>{label(feature)}</h3>
                <BarChart points={pts(arr)} label={`${label(feature)} uses`} height={110} />
              </div>
            ))}
          </div>
        )}
      </Panel>

      <Panel title="Weekly retention" sub="Each row is the people who signed up that week (Monday, UTC); each cell is the share of them active in that week and the ones after.">
        {data.retention.every((r) => r.users === 0) ? (
          <Empty>No sign-ups in the last 8 weeks.</Empty>
        ) : (
          <div className="ad-table-wrap">
            <table className="ad-table ad-cohort">
              <thead>
                <tr>
                  <th scope="col">Signed up in week of</th>
                  <th scope="col" className="num">People</th>
                  {Array.from({ length: maxWeeks }, (_, i) => (
                    <th key={i} scope="col" className="num">
                      {i === 0 ? "Week 0" : `+${i}`}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {data.retention.map((r) => (
                  <tr key={r.week}>
                    <th scope="row" className="nowrap" style={{ fontWeight: 600, color: "var(--text)" }}>
                      {shortDay(r.week)}
                    </th>
                    <td className="num">{n(r.users)}</td>
                    {Array.from({ length: maxWeeks }, (_, i) =>
                      i < r.active.length && r.users > 0 ? (
                        <td key={i} className="cell" style={cohortStyle(r.active[i])}>
                          {r.active[i]}%
                        </td>
                      ) : (
                        <td key={i} className="cell muted">
                          {" "}
                        </td>
                      ),
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Panel>

      <Panel title="Money per day" sub="Gross payments and refunds, per currency. Never added across currencies.">
        {currencies.length === 0 ? (
          <Empty>No payments or refunds in this period.</Empty>
        ) : (
          <div className="ad-multiples">
            {currencies.map((c) => (
              <div key={c} style={{ display: "contents" }}>
                <div className="ad-multiple">
                  <h3>Payments, {c}</h3>
                  <BarChart
                    points={series(data.days, data.revenue.map((r) => ({ d: r.d, currency: r.currency, v: r.gross })), c)}
                    label={`Payments in ${c}`}
                    format={(v) => money(v, c)}
                    height={120}
                  />
                </div>
                <div className="ad-multiple">
                  <h3>Refunds, {c}</h3>
                  <BarChart
                    points={series(data.days, data.refunds.map((r) => ({ d: r.d, currency: r.currency, v: r.amount })), c)}
                    label={`Refunds in ${c}`}
                    format={(v) => money(v, c)}
                    height={120}
                  />
                </div>
              </div>
            ))}
          </div>
        )}
      </Panel>

      <Panel title="Limit refusals" sub="Requests refused because an allowance was used up, a feature was off, or sign-in was needed.">
        {refusals.length === 0 ? (
          <Empty>No refusals in this period.</Empty>
        ) : (
          <div className="ad-table-wrap">
            <table className="ad-table">
              <thead>
                <tr>
                  <th scope="col">Feature</th>
                  <th scope="col">Reason</th>
                  <th scope="col" className="num">Refusals</th>
                </tr>
              </thead>
              <tbody>
                {refusals.map((r) => {
                  const [feat, code] = r.dim.split(":");
                  return (
                    <tr key={r.dim}>
                      <td>{label(feat)}</td>
                      <td>{REFUSAL[code] ?? code ?? "—"}</td>
                      <td className="num">{n(r.n)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </Panel>
    </>
  );
}

const REFUSAL: Record<string, string> = {
  quota_exceeded: "Allowance used up",
  sign_in_required: "Needed sign-in",
  feature_disabled: "Feature switched off",
  feature_not_in_plan: "Not in plan",
  already_processed: "Duplicate request",
  in_progress: "Duplicate while running",
};
