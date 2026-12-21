// Career Intelligence (Phase 9): next actions, suggested status changes, insights and the weekly summary.
// Nothing here sends email or changes a status by itself: "Draft follow-up" puts a draft in the referral-email outbox
// (approval + typed recipient still needed there), and a suggestion changes a status only when you press Accept.
import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { call } from "../auth/http";
import Pager from "../components/Pager";
import { usePaged } from "../components/usePaged";
import "./responses.css";
import "./referral-tracker.css";
import "./analytics.css";
import "./career-intel.css";

type Kind = "interview_prep" | "assessment" | "ref_followup" | "app_followup" | "review_conversation" | "review_application" | "stale";
type Action = {
  id: number;
  kind: Kind;
  target_type: "application" | "conversation";
  target_key: string;
  title: string;
  reason: string;
  evidence: string;
  state: string;
  draft_id: number | null;
  can_draft: boolean;
  can_close: boolean;
};
type Suggestion = { id: number; target_type: string; name: string; from_label: string; to_label: string; evidence: string; evidence_at: number | null };
type Week = { applications: number; replies: number; interviews: number; assessments: number; rejections: number; offers: number };
type Digest = { week: string; from: number; this_week: Week; last_week: Week; open_actions: number };
type Overview = { actions: Action[]; open_actions: number; suggestions: Suggestion[]; digest: Digest | null };
type Group = { group: string; applications: number; measured: number; response: { num: number; den: number; pct: number | null }; interview: { num: number; den: number; pct: number | null }; enough: boolean };
type Insights = { min_sample: number; channels: Group[]; roles: Group[]; weekdays: Group[]; weekdays_enough: boolean; referral_vs_cold: Group[]; response_time: { n: number; enough: boolean } };
type Label = { app_key: string; company: string | null; job_title: string | null; created_at: number };

const KIND: Record<Kind, string> = {
  interview_prep: "Interview",
  assessment: "Assessment",
  ref_followup: "Referral follow-up",
  app_followup: "Application follow-up",
  review_conversation: "Check referral",
  review_application: "Check application",
  stale: "No response",
};
const TONE: Partial<Record<Kind, string>> = { interview_prep: "good", assessment: "good", review_application: "warn", review_conversation: "warn" };

const ACTIONS_PER_PAGE = 10;

function where(a: Action) {
  if (a.kind === "interview_prep") return { to: "/interview", text: "Open interview prep" };
  if (a.kind.startsWith("review") || a.kind === "ref_followup") return { to: a.target_type === "conversation" ? "/referrals" : "/responses", text: a.target_type === "conversation" ? "Open Referral tracker" : "Open Job replies" };
  if (a.kind === "assessment") return { to: "/responses", text: "Open Job replies" };
  return null;
}

/* ------------------------------------------------------------------ dashboard card */
export function UpNextCard() {
  const [data, setData] = useState<Overview | null>(null);
  useEffect(() => {
    let live = true;
    call<Overview>("/me/intel?limit=3").then((r) => {
      if (live && r.ok) setData(r.data);
    });
    return () => {
      live = false;
    };
  }, []);
  if (!data) return null; // signed out, Gmail not connected, or still loading: the dashboard stays as it was
  const d = data.digest;
  return (
    <section className="section ci-dash" aria-labelledby="ci-dash-title">
      <div className="section-head">
        <span className="eyebrow">Your search</span>
        <h2 className="section-title" id="ci-dash-title">
          Up next
        </h2>
      </div>
      <div className="ci-dash-grid">
        <div className="an-card ci-card">
          <h3>
            {data.open_actions} open action{data.open_actions === 1 ? "" : "s"}
          </h3>
          {data.actions.length === 0 ? (
            <p className="an-quiet">Nothing to do right now.</p>
          ) : (
            <ul className="ci-mini">
              {data.actions.map((a) => (
                <li key={a.id}>
                  <span className={"rs-tag" + (TONE[a.kind] ? ` rs-tag-${TONE[a.kind]}` : "")}>{KIND[a.kind]}</span>
                  <strong>{a.title}</strong>
                  <span className="an-quiet">{a.reason}</span>
                </li>
              ))}
            </ul>
          )}
          {data.suggestions.length > 0 && (
            <p className="an-quiet">
              {data.suggestions.length} suggested status change{data.suggestions.length === 1 ? "" : "s"} waiting for you.
            </p>
          )}
          <Link className="rt-btn ci-link" to="/analytics#ci-title">
            See all actions
          </Link>
        </div>
        {d && (
          <div className="an-card ci-card">
            <h3>This week</h3>
            <WeekTable d={d} />
          </div>
        )}
      </div>
    </section>
  );
}

function WeekTable({ d }: { d: Digest }) {
  const rows: [keyof Week, string][] = [
    ["applications", "Applications"],
    ["replies", "Employer emails"],
    ["assessments", "Assessments"],
    ["interviews", "Interviews"],
    ["rejections", "Rejections"],
    ["offers", "Offers"],
  ];
  return (
    <table className="an-table ci-week">
      <thead>
        <tr>
          <th scope="col">Since Monday</th>
          <th scope="col">This week</th>
          <th scope="col">Last week</th>
        </tr>
      </thead>
      <tbody>
        {rows.map(([k, t]) => (
          <tr key={k}>
            <th scope="row">{t}</th>
            <td>{d.this_week[k]}</td>
            <td>{d.last_week[k]}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function Rate({ r, min }: { r: { num: number; den: number; pct: number | null }; min: number }) {
  return r.pct !== null ? (
    <span>
      <strong>{r.pct}%</strong> <span className="an-n">({r.num} of {r.den})</span>
    </span>
  ) : (
    <span className="an-n">
      Not enough data ({r.num} of {r.den}, needs {min})
    </span>
  );
}

function GroupTable({ title, rows, min, note }: { title: string; rows: Group[]; min: number; note?: string }) {
  return (
    <div className="an-card">
      <h3>{title}</h3>
      {note && <p className="an-quiet">{note}</p>}
      <div className="an-table-wrap">
        <table className="an-table ci-groups">
          <thead>
            <tr>
              <th scope="col">Group</th>
              <th scope="col">Applications</th>
              <th scope="col">Got a response</th>
              <th scope="col">Reached interview</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((g) => (
              <tr key={g.group}>
                <th scope="row">{g.group}</th>
                <td>{g.applications}</td>
                <td>
                  <Rate r={g.response} min={min} />
                </td>
                <td>
                  <Rate r={g.interview} min={min} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ analytics section */
export function IntelSection() {
  const [data, setData] = useState<Overview | null>(null);
  const [ins, setIns] = useState<Insights | null>(null);
  const [closed, setClosed] = useState<Label[]>([]);
  const [err, setErr] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [kind, setKind] = useState<Kind | "">("");
  const [busy, setBusy] = useState<number | null>(null);
  const [confirm, setConfirm] = useState<number | null>(null);
  const [version, setVersion] = useState(0);
  const [drafted, setDrafted] = useState<Record<number, boolean>>({});

  useEffect(() => {
    let live = true;
    Promise.all([call<Overview>("/me/intel?limit=500"), call<Insights>("/me/intel/insights"), call<{ items: Label[] }>("/me/intel/labels")]).then(([o, i, l]) => {
      if (!live) return;
      if (o.ok) {
        setData(o.data);
        setErr(null);
      } else setErr(o.status === 401 ? "Please sign in to see your next actions." : o.detail);
      if (i.ok) setIns(i.data);
      if (l.ok) setClosed(l.data.items);
    });
    return () => {
      live = false;
    };
  }, [version]);

  async function run(id: number, path: string, method: "POST" | "PUT" | "DELETE", done: string, body?: unknown) {
    setBusy(id);
    const r = await call<{ draft?: { id: number } }>(path, { method, body });
    setBusy(null);
    setNote(r.ok ? done : r.detail);
    if (r.ok) setVersion((v) => v + 1);
    return r;
  }

  const listTop = useRef<HTMLDivElement>(null);
  const allActions = data?.actions ?? [];
  const filtered = kind ? allActions.filter((a) => a.kind === kind) : allActions;
  const paged = usePaged(filtered, ACTIONS_PER_PAGE, kind);

  if (err) return <p className="an-error" role="alert">{err}</p>;
  if (!data) return <div className="an-loading" role="status" aria-label="Loading next actions" />;

  const counts = data.actions.reduce<Record<string, number>>((m, a) => ({ ...m, [a.kind]: (m[a.kind] || 0) + 1 }), {});
  const shown = paged.shown;
  const min = ins?.min_sample ?? 10;

  return (
    <section className="ci" aria-labelledby="ci-title">
      <h2 id="ci-title" className="an-h2">
        Next actions
      </h2>
      <p className="an-quiet">
        Landed prepares; you decide. Follow-ups become drafts you review in the referral email outbox, and nothing is sent or changed
        without you.
      </p>
      {note && (
        <p className="an-quiet" role="status">
          {note}
        </p>
      )}

      {data.suggestions.length > 0 && (
        <div className="an-card ci-sug">
          <h3>Suggested status changes</h3>
          <p className="an-quiet">Newer emails disagree with a status you set. Nothing changes unless you accept.</p>
          <ul className="ci-list">
            {data.suggestions.map((s) => (
              <li key={s.id} className="ci-item">
                <div>
                  <strong>{s.name}</strong>
                  <span className="ci-change">
                    {s.from_label} → {s.to_label}
                  </span>
                  <span className="an-quiet ci-evidence">Evidence: {s.evidence}</span>
                </div>
                <div className="ci-btns">
                  {confirm === s.id ? (
                    <>
                      <button type="button" className="rt-btn an-primary" disabled={busy === s.id} onClick={() => run(s.id, `/me/intel/suggestions/${s.id}/accept`, "POST", `Changed to ${s.to_label}.`).then(() => setConfirm(null))}>
                        Yes, change to {s.to_label}
                      </button>
                      <button type="button" className="rt-btn" onClick={() => setConfirm(null)}>
                        Cancel
                      </button>
                    </>
                  ) : (
                    <>
                      <button type="button" className="rt-btn" onClick={() => setConfirm(s.id)}>
                        Accept…
                      </button>
                      <button type="button" className="rt-btn" disabled={busy === s.id} onClick={() => run(s.id, `/me/intel/suggestions/${s.id}/dismiss`, "POST", "Suggestion dismissed.")}>
                        Dismiss
                      </button>
                    </>
                  )}
                </div>
              </li>
            ))}
          </ul>
        </div>
      )}

      <div className="an-card" ref={listTop}>
        <div className="ci-chips" role="group" aria-label="Show actions">
          <button type="button" className={"rs-chip" + (kind === "" ? " on" : "")} aria-pressed={kind === ""} onClick={() => setKind("")}>
            All <span>{data.open_actions}</span>
          </button>
          {(Object.keys(KIND) as Kind[])
            .filter((k) => counts[k])
            .map((k) => (
              <button key={k} type="button" className={"rs-chip" + (kind === k ? " on" : "")} aria-pressed={kind === k} onClick={() => setKind(k)}>
                {KIND[k]} <span>{counts[k]}</span>
              </button>
            ))}
        </div>
        {shown.length === 0 ? (
          <p className="an-quiet">Nothing to do here right now.</p>
        ) : (
          <ul className="ci-list">
            {shown.map((a) => {
              const go = where(a);
              return (
                <li key={a.id} className="ci-item">
                  <div>
                    <span className={"rs-tag" + (TONE[a.kind] ? ` rs-tag-${TONE[a.kind]}` : "")}>{KIND[a.kind]}</span>
                    <strong>{a.title}</strong>
                    <span>{a.reason}</span>
                    <span className="an-quiet ci-evidence">{a.evidence}</span>
                  </div>
                  <div className="ci-btns">
                    {a.can_draft &&
                      (a.draft_id || drafted[a.id] ? (
                        <Link className="rt-btn an-primary" to="/referrals#ob-title">
                          Review the draft
                        </Link>
                      ) : (
                        <button
                          type="button"
                          className="rt-btn an-primary"
                          disabled={busy === a.id}
                          onClick={async () => {
                            const r = await run(a.id, `/me/intel/actions/${a.id}/draft`, "POST", "Draft created. Review it under Referral emails in the Referral tracker; nothing has been sent.");
                            if (r.ok) setDrafted((m) => ({ ...m, [a.id]: true }));
                          }}
                        >
                          {busy === a.id ? "Drafting…" : "Draft follow-up"}
                        </button>
                      ))}
                    {a.can_close && (
                      <button type="button" className="rt-btn" disabled={busy === a.id} onClick={() => run(a.id, `/me/intel/labels/${encodeURIComponent(a.target_key)}`, "PUT", "Closed as no reply. You can reopen it below.")}>
                        Close — no reply
                      </button>
                    )}
                    {go && (
                      <Link className="rt-btn" to={go.to}>
                        {go.text}
                      </Link>
                    )}
                    <button type="button" className="rt-btn" disabled={busy === a.id} onClick={() => run(a.id, `/me/intel/actions/${a.id}/snooze`, "POST", "Hidden for 7 days.", { days: 7 })}>
                      Not now
                    </button>
                    <button type="button" className="rt-btn" disabled={busy === a.id} onClick={() => run(a.id, `/me/intel/actions/${a.id}/dismiss`, "POST", "Dismissed.")}>
                      Dismiss
                    </button>
                  </div>
                </li>
              );
            })}
          </ul>
        )}
        <Pager page={paged.page} pages={paged.pages} onChange={paged.setPage} top={listTop} label="Action pages" />
      </div>

      {closed.length > 0 && (
        <div className="an-card">
          <h3>Closed as no reply ({closed.length})</h3>
          <ul className="ci-list">
            {closed.map((l) => (
              <li key={l.app_key} className="ci-item">
                <div>
                  <strong>{[l.company || "Company unknown", l.job_title].filter(Boolean).join(" · ")}</strong>
                </div>
                <div className="ci-btns">
                  <button type="button" className="rt-btn" onClick={() => run(-1, `/me/intel/labels/${encodeURIComponent(l.app_key)}`, "DELETE", "Reopened.")}>
                    Reopen
                  </button>
                </div>
              </li>
            ))}
          </ul>
        </div>
      )}

      {data.digest && (
        <div className="an-card">
          <h3>This week</h3>
          <WeekTable d={data.digest} />
        </div>
      )}

      {ins && (
        <>
          <h2 className="an-h2">What's working</h2>
          <p className="an-quiet">
            Observations from your own emails, not advice. Response rates count only applications where Landed has proof you applied;
            groups under {min} say “Not enough data”.
          </p>
          <div className="an-grid">
            <GroupTable title="By how you applied" rows={ins.channels} min={min} note="“Not recorded” = Landed only knows of it because the employer emailed, so it has no response rate." />
            <GroupTable title="By type of role" rows={ins.roles} min={min} />
          </div>
          <div className="an-grid">
            <GroupTable
              title="By weekday you applied"
              rows={ins.weekdays}
              min={min}
              note={ins.weekdays_enough ? undefined : "Some weekdays have too few applications to compare."}
            />
            <GroupTable title="Referral vs no referral" rows={ins.referral_vs_cold} min={min} note="Only referrals linked to an application and not waiting for review count as referred." />
          </div>
          <p className="an-quiet">
            Response time: {ins.response_time.enough ? "see the Conversion card above." : `not enough data (${ins.response_time.n} reliable observations, needs ${min}).`}
          </p>
        </>
      )}
    </section>
  );
}
