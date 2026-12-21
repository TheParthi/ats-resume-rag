// Career Analytics (Phase 8): applications and referrals, built only from mail Landed already stored.
// Read-only: the page never syncs Gmail and never changes a record. Rates show "x of n" and say "Not enough data"
// below the backend's minimum sample. Entries that need review are counted in totals but left out of rates.
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { PageHeader } from "../components/common";
import { call } from "../auth/http";
import { API_BASE } from "../config";
import { IntelSection } from "./CareerIntel";
import "./responses.css";
import "./referral-tracker.css";
import "./analytics.css";

type Rate = { num: number; den: number; pct: number | null; enough: boolean };
type Period = { period: string; count: number };
type Company = { company: string; applications: number; acknowledged: number; interview: number; offer: number; rejected: number; review: number };
type Title = { job_title: string; applications: number; interview: number; offer: number };
type Apps = {
  total: number;
  review: number;
  acknowledged: number;
  no_response: number;
  assessment: number;
  interview: number;
  rejected: number;
  offer: number;
  stages: Record<string, number>;
  conversion: { response: Rate; interview: Rate; offer: Rate };
  response_time: { n: number; enough: boolean; median_days: number | null; measurable_of: number };
  weekly: Period[];
  monthly: Period[];
  companies: Company[];
  titles: Title[];
};
type Refs = {
  conversations: number;
  contacts: number;
  requests_sent: number;
  awaiting: number;
  responses: number;
  resume_requested: number;
  promised: number;
  submitted: number;
  declined: number;
  followup_needed: number;
  review: number;
  linked: number;
  to_interview: Rate;
  response_rate: Rate;
  monthly: Period[];
};
type Pending = {
  applications_review: { key: string; company: string | null; job_title: string | null; reason: string | null }[];
  referrals_review: { id: number; company: string | null; status_label: string; reason: string | null }[];
  followups: { id: number; company: string | null; contact_name: string | null }[];
  awaiting_long: number;
};
type Data = {
  applications: Apps;
  referrals: Refs;
  pending: Pending;
  min_sample: number;
  stage_labels: Record<string, string>;
  referral_labels: Record<string, string>;
};
type Filters = { start: string; end: string; company: string; title: string; status: string; ref_status: string };

const EMPTY: Filters = { start: "", end: "", company: "", title: "", status: "", ref_status: "" };
const qs = (f: Filters) => {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(f)) if (v.trim()) p.set(k, v.trim());
  const s = p.toString();
  return s ? `?${s}` : "";
};
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const label = (p: string) => (/^\d{4}-\d{2}$/.test(p) ? `${MONTHS[Number(p.slice(5)) - 1]} ${p.slice(2, 4)}` : p.replace(/^\d{4}-W/, "Wk "));

function RateCard({ title, r, min, note }: { title: string; r: Rate; min: number; note?: string }) {
  return (
    <div className="an-rate">
      <span className="an-rate-title">{title}</span>
      {r.pct !== null ? <strong>{r.pct}%</strong> : <strong className="an-thin">Not enough data</strong>}
      <span className="an-n">
        {r.num} of {r.den}
        {!r.enough && ` · needs at least ${min}`}
      </span>
      {note && <span className="an-note">{note}</span>}
    </div>
  );
}

function Funnel({ steps, max }: { steps: { label: string; n: number; tone?: string }[]; max: number }) {
  return (
    <ol className="an-funnel">
      {steps.map((s) => (
        <li key={s.label}>
          <span className="an-f-label">{s.label}</span>
          <span className="an-f-bar" aria-hidden="true">
            <span className={"an-f-fill" + (s.tone ? ` ${s.tone}` : "")} style={{ width: `${max ? Math.max((s.n / max) * 100, s.n ? 2 : 0) : 0}%` }} />
          </span>
          <span className="an-f-n">
            {s.n}
            {max > 0 && <small>{Math.round((s.n / max) * 100)}%</small>}
          </span>
        </li>
      ))}
    </ol>
  );
}

function Trend({ data, caption }: { data: Period[]; caption: string }) {
  const max = Math.max(1, ...data.map((d) => d.count));
  if (!data.length) return <p className="an-thin">No applications in this range.</p>;
  return (
    <figure className="an-trend">
      <div className="an-cols" role="img" aria-label={`${caption}: ${data.map((d) => `${label(d.period)} ${d.count}`).join(", ")}`}>
        {data.map((d) => (
          <div className="an-col" key={d.period} title={`${label(d.period)}: ${d.count}`}>
            <span className="an-col-n">{d.count}</span>
            <span className="an-col-bar" style={{ height: `${(d.count / max) * 100}%` }} />
            <span className="an-col-x">{label(d.period)}</span>
          </div>
        ))}
      </div>
      <figcaption>{caption}</figcaption>
    </figure>
  );
}

async function download(path: string, name: string, setNote: (s: string) => void) {
  try {
    const r = await fetch(`${API_BASE}${path}`);
    if (!r.ok) return setNote(r.status === 401 ? "Please sign in again to export." : "The export failed. Please try again.");
    const url = URL.createObjectURL(await r.blob());
    const a = document.createElement("a");
    a.href = url;
    a.download = name;
    a.click();
    URL.revokeObjectURL(url);
    setNote(`Downloaded ${name}.`);
  } catch {
    setNote("Couldn't reach the server. Check your connection and try again.");
  }
}

export default function Analytics() {
  const [draft, setDraft] = useState<Filters>(EMPTY);
  const [filters, setFilters] = useState<Filters>(EMPTY);
  const [data, setData] = useState<Data | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [period, setPeriod] = useState<"weekly" | "monthly">("monthly");
  const [allCompanies, setAllCompanies] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const [lastQ, setLastQ] = useState<string | null>(null);

  const q = qs(filters);
  if (q !== lastQ) {
    setLastQ(q);
    setLoading(true);
  }

  useEffect(() => {
    let live = true;
    call<Data>(`/me/analytics${q}`).then((r) => {
      if (!live) return;
      setLoading(false);
      if (r.ok) {
        setData(r.data);
        setErr(null);
      } else setErr(r.status === 401 ? "Please sign in to see your career analytics." : r.detail);
    });
    return () => {
      live = false;
    };
  }, [q]);

  const set = (k: keyof Filters) => (e: { target: { value: string } }) => setDraft((d) => ({ ...d, [k]: e.target.value }));
  const a = data?.applications;
  const rf = data?.referrals;
  const min = data?.min_sample ?? 10;
  const filtered = q !== "";

  return (
    <div className="page an">
      <PageHeader
        title="Career analytics"
        subtitle="Your applications and referrals in numbers, from the emails Landed already stored. Nothing here syncs Gmail or changes your records."
      />

      <form
        className="an-filters"
        aria-label="Filters"
        onSubmit={(e) => {
          e.preventDefault();
          setFilters(draft);
        }}
      >
        <label>
          From
          <input type="date" value={draft.start} onChange={set("start")} max={draft.end || undefined} />
        </label>
        <label>
          To
          <input type="date" value={draft.end} onChange={set("end")} min={draft.start || undefined} />
        </label>
        <label>
          Company
          <input type="search" value={draft.company} onChange={set("company")} maxLength={80} placeholder="Any company" />
        </label>
        <label>
          Job title
          <input type="search" value={draft.title} onChange={set("title")} maxLength={80} placeholder="Any role" />
        </label>
        <label>
          Application status
          <select value={draft.status} onChange={set("status")}>
            <option value="">Any status</option>
            {Object.entries(data?.stage_labels ?? {}).map(([k, v]) => (
              <option key={k} value={k}>
                {v}
              </option>
            ))}
          </select>
        </label>
        <label>
          Referral status
          <select value={draft.ref_status} onChange={set("ref_status")}>
            <option value="">Any status</option>
            {Object.entries(data?.referral_labels ?? {}).map(([k, v]) => (
              <option key={k} value={k}>
                {v}
              </option>
            ))}
          </select>
        </label>
        <div className="an-filter-actions">
          <button type="submit" className="rt-btn an-primary">
            Apply filters
          </button>
          {filtered && (
            <button
              type="button"
              className="rt-btn"
              onClick={() => {
                setDraft(EMPTY);
                setFilters(EMPTY);
              }}
            >
              Clear
            </button>
          )}
        </div>
      </form>

      <div className="an-exports">
        <button type="button" className="rt-btn" onClick={() => download(`/me/analytics/applications.csv${q}`, "landed-applications.csv", setNote)}>
          Export applications (CSV)
        </button>
        <button type="button" className="rt-btn" onClick={() => download(`/me/analytics/referrals.csv${q}`, "landed-referrals.csv", setNote)}>
          Export referrals (CSV)
        </button>
        <span className="an-quiet">Exports hold companies, roles, dates and stages only: no email text or addresses.</span>
      </div>
      {note && (
        <p className="an-quiet" role="status">
          {note}
        </p>
      )}

      <IntelSection />

      {err && (
        <p className="an-error" role="alert">
          {err}
        </p>
      )}
      {!data && !err && <div className="an-loading" role="status" aria-label="Loading analytics" />}

      {a && rf && data && (
        <div className={"an-body" + (loading ? " is-loading" : "")} aria-busy={loading}>
          <p className="an-method">
            Rates count only entries that don't need review ({a.total - a.review} of {a.total} applications) and say
            “Not enough data” below {min}. <strong>{a.review}</strong> application{a.review === 1 ? "" : "s"} waiting for your review{" "}
            {a.review === 1 ? "is" : "are"} still counted in the totals.
          </p>

          <section aria-labelledby="an-apps">
            <h2 id="an-apps" className="an-h2">
              Applications
            </h2>
            <div className="rt-stats an-stats">
              {(
                [
                  ["Applications", a.total],
                  ["Acknowledged", a.acknowledged],
                  ["No response yet", a.no_response],
                  ["Assessments", a.assessment],
                  ["Interviews", a.interview],
                  ["Rejections", a.rejected],
                  ["Offers", a.offer],
                  ["Need your review", a.review],
                ] as [string, number][]
              ).map(([t, n]) => (
                <div className="rt-stat" key={t}>
                  <strong>{n}</strong>
                  <span>{t}</span>
                </div>
              ))}
            </div>

            <div className="an-grid">
              <div className="an-card">
                <h3>Application funnel</h3>
                <p className="an-quiet">Furthest step each application reached. An interview later followed by a rejection still counts as an interview.</p>
                <Funnel
                  max={a.total}
                  steps={[
                    { label: "Applied", n: a.total },
                    { label: "Acknowledged", n: a.acknowledged },
                    { label: "Assessment", n: a.assessment },
                    { label: "Interview", n: a.interview },
                    { label: "Offer", n: a.offer, tone: "good" },
                    { label: "Rejected", n: a.rejected, tone: "bad" },
                  ]}
                />
              </div>
              <div className="an-card">
                <h3>Conversion</h3>
                <div className="an-rates">
                  <RateCard
                    title="Got a response"
                    r={a.conversion.response}
                    min={min}
                    note="Only applications with proof you applied (your own email or a job-board confirmation). Ones Landed knows of only from an employer email are left out."
                  />
                  <RateCard title="Application to interview" r={a.conversion.interview} min={min} />
                  <RateCard title="Application to offer" r={a.conversion.offer} min={min} />
                  <div className="an-rate">
                    <span className="an-rate-title">Typical time to first real update</span>
                    {a.response_time.median_days !== null ? (
                      <strong>{a.response_time.median_days} days</strong>
                    ) : (
                      <strong className="an-thin">Not enough data</strong>
                    )}
                    <span className="an-n">
                      measured on {a.response_time.n} of {a.response_time.measurable_of}
                      {!a.response_time.enough && ` · needs at least ${min}`}
                    </span>
                    <span className="an-note">Only where the date you applied is known. Automatic “we received it” emails are not a response.</span>
                  </div>
                </div>
              </div>
            </div>

            <div className="an-card">
              <div className="an-card-head">
                <h3>Applications over time</h3>
                <div className="an-seg" role="group" aria-label="Group by">
                  {(["weekly", "monthly"] as const).map((p) => (
                    <button key={p} type="button" className={"rs-chip" + (period === p ? " on" : "")} aria-pressed={period === p} onClick={() => setPeriod(p)}>
                      {p === "weekly" ? "By week" : "By month"}
                    </button>
                  ))}
                </div>
              </div>
              <Trend data={a[period]} caption={`Applications per ${period === "weekly" ? "week" : "month"}, by the date you applied`} />
            </div>

            <div className="an-grid">
              <div className="an-card">
                <h3>By company</h3>
                <div className="an-table-wrap">
                  <table className="an-table">
                    <thead>
                      <tr>
                        <th scope="col">Company</th>
                        <th scope="col">Applied</th>
                        <th scope="col">Replied</th>
                        <th scope="col">Interview</th>
                        <th scope="col">Offer</th>
                        <th scope="col">Rejected</th>
                      </tr>
                    </thead>
                    <tbody>
                      {(allCompanies ? a.companies : a.companies.slice(0, 10)).map((c) => (
                        <tr key={c.company}>
                          <th scope="row">
                            {c.company}
                            {c.review > 0 && <span className="rs-tag rs-tag-warn an-tag">{c.review} to review</span>}
                          </th>
                          <td>{c.applications}</td>
                          <td>{c.acknowledged}</td>
                          <td>{c.interview}</td>
                          <td>{c.offer}</td>
                          <td>{c.rejected}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                {a.companies.length > 10 && (
                  <button type="button" className="rt-btn an-more" onClick={() => setAllCompanies((v) => !v)}>
                    {allCompanies ? "Show top 10" : `Show all ${a.companies.length} companies`}
                  </button>
                )}
              </div>
              <div className="an-card">
                <h3>By job title</h3>
                <div className="an-table-wrap">
                  <table className="an-table">
                    <thead>
                      <tr>
                        <th scope="col">Job title</th>
                        <th scope="col">Applied</th>
                        <th scope="col">Interview</th>
                        <th scope="col">Offer</th>
                      </tr>
                    </thead>
                    <tbody>
                      {a.titles.slice(0, 12).map((t) => (
                        <tr key={t.job_title}>
                          <th scope="row">{t.job_title}</th>
                          <td>{t.applications}</td>
                          <td>{t.interview}</td>
                          <td>{t.offer}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                {a.titles.length > 12 && <p className="an-quiet">Top 12 of {a.titles.length} titles. The CSV export has all of them.</p>}
              </div>
            </div>
          </section>

          <section aria-labelledby="an-refs">
            <h2 id="an-refs" className="an-h2">
              Referrals
            </h2>
            <div className="rt-stats an-stats">
              {(
                [
                  ["Conversations", rf.conversations],
                  ["Contacts", rf.contacts],
                  ["Requests sent", rf.requests_sent],
                  ["Awaiting reply", rf.awaiting],
                  ["Responses", rf.responses],
                  ["Follow-up needed", rf.followup_needed],
                ] as [string, number][]
              ).map(([t, n]) => (
                <div className="rt-stat" key={t}>
                  <strong>{n}</strong>
                  <span>{t}</span>
                </div>
              ))}
            </div>
            <div className="an-grid">
              <div className="an-card">
                <h3>Referral funnel</h3>
                <Funnel
                  max={rf.requests_sent}
                  steps={[
                    { label: "Requests sent", n: rf.requests_sent },
                    { label: "Responded", n: rf.responses },
                    { label: "Resume requested", n: rf.resume_requested },
                    { label: "Promised", n: rf.promised },
                    { label: "Submitted", n: rf.submitted, tone: "good" },
                    { label: "Declined", n: rf.declined, tone: "bad" },
                  ]}
                />
              </div>
              <div className="an-card">
                <h3>Referral conversion</h3>
                <div className="an-rates">
                  <RateCard title="Got a reply" r={rf.response_rate} min={min} />
                  <RateCard
                    title="Referral to interview"
                    r={rf.to_interview}
                    min={min}
                    note={`Only referrals linked to an application and not waiting for review (${rf.linked}).`}
                  />
                </div>
              </div>
            </div>
          </section>

          <section aria-labelledby="an-pending" className="an-card">
            <h2 id="an-pending" className="an-h2 an-h2-in">
              Pending actions
            </h2>
            <ul className="an-pending">
              <li>
                <strong>{data.pending.followups.length}</strong> referral follow-up{data.pending.followups.length === 1 ? "" : "s"} due
                {data.pending.followups.length > 0 && <Link to="/referrals">Open Referral tracker</Link>}
              </li>
              <li>
                <strong>{data.pending.referrals_review.length}</strong> referral conversation{data.pending.referrals_review.length === 1 ? "" : "s"} to review
                {data.pending.referrals_review.map((r) => (
                  <span className="an-quiet an-why" key={r.id}>
                    {r.company || "Company unknown"} · {r.status_label}
                    {r.reason ? ` · ${r.reason}` : ""}
                  </span>
                ))}
              </li>
              <li>
                <strong>{a.review}</strong> application{a.review === 1 ? "" : "s"} to review
                {a.review > 0 && <Link to="/responses">Open Job replies</Link>}
              </li>
              <li>
                <strong>{data.pending.awaiting_long}</strong> application{data.pending.awaiting_long === 1 ? "" : "s"} with no reply after 30 days
              </li>
            </ul>
          </section>
        </div>
      )}
    </div>
  );
}
