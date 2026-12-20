// /responses — job replies found in the user's own Gmail (Phase 4F). Read-only: Landed never sends, replies,
// labels or deletes mail from here. Email text is shown as plain text only (never rendered as HTML).
import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { PageHeader } from "../components/common";
import Dialog from "../components/Dialog";
import { call } from "../auth/http";
import { date } from "../auth/format";
import "./responses.css";

type GmailStatus = { available: boolean; connected: boolean; status: string; can_read: boolean };
type Counts = { total: number; interviews: number; assessments: number; rejections: number; offers: number; needs_review: number };
type InboxStatus = {
  gmail: GmailStatus;
  counts: Counts;
  sync: { status: string; last_ok_at: number | null; started_at: number | null; error: string | null };
  ai_available: boolean;
  categories: Record<string, string>;
};
type App = { id: number; company: string; title: string; job_status: string } | null;
type Item = {
  id: number;
  thread_id: string;
  received_at: number;
  from_addr: string;
  from_name: string;
  subject: string;
  category: string;
  category_label: string;
  confidence: number;
  category_source: string;
  needs_review: boolean;
  reviewed: boolean;
  response_status: string;
  suggested_job_status: string | null;
  application: App;
  match_source: string;
  ai_status: string;
  company: string | null;
  job_title: string | null;
};
type Ai = {
  summary: string;
  intent: string;
  category: string;
  company: string | null;
  job_title: string | null;
  interview_date: string | null;
  deadline: string | null;
  requested: string[];
  instructions: string[];
  next_action: string;
  confidence: number;
  excerpts: string[];
};
type Detail = Item & {
  to_addr: string;
  body_text: string | null;
  body_truncated: boolean;
  body_expired: boolean;
  attachments: { name: string; type: string; size: number }[];
  evidence: string[];
  auto_category: string;
  match_candidates: { referral_id: number; company: string; title: string; score: number }[];
  ai: Ai | null;
  ai_error: string | null;
};
type Ref = { id: number; company: string; title: string };

const CONNECT_ERRORS: Record<string, string> = {
  read_scope_missing: "Reading wasn't allowed: the “Read your email” box was not ticked on Google's screen. Sending still works.",
  cancelled: "Gmail wasn't connected: the permission was not given.",
  browser_mismatch: "The process was finished in a different browser. Please start again here.",
  account_mismatch: "You signed in to a different Landed account during the process. Please try again.",
  invalid_state: "The request expired or was already used. Please start again.",
  google_error: "Google couldn't be reached or refused the request. Please try again.",
};

function when(ts: number | null): string {
  if (!ts) return "never";
  const d = new Date(ts * 1000);
  return `${date(d.toISOString())}, ${d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}`;
}

function Pct({ v }: { v: number }) {
  return <span className="rs-conf">{Math.round(v * 100)}% sure</span>;
}

function Tag({ item }: { item: Item }) {
  const tone =
    item.category === "offer" ? "good" : item.category === "rejection" ? "bad" : item.needs_review ? "warn" : "plain";
  return <span className={`rs-tag rs-tag-${tone}`}>{item.needs_review ? `${item.category_label} · needs review` : item.category_label}</span>;
}

export default function Responses() {
  const [params, setParams] = useSearchParams();
  const [st, setSt] = useState<InboxStatus | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [list, setList] = useState<Item[] | null>(null);
  const [filter, setFilter] = useState("all");
  const [sel, setSel] = useState<number | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [note, setNote] = useState<{ tone: "info" | "error"; text: string } | null>(null);
  const [confirmOff, setConfirmOff] = useState(false);

  const banner = params.get("gmail") === "connected"
    ? { tone: "info" as const, text: "Gmail reading is on. Press “Sync now” to look for job replies." }
    : params.get("gmail_error")
      ? { tone: "error" as const, text: CONNECT_ERRORS[params.get("gmail_error") || ""] ?? "Gmail wasn't connected. Please try again." }
      : null;

  const reload = useCallback(async (f: string) => {
    const s = await call<InboxStatus>("/me/inbox/status");
    if (!s.ok) {
      setLoadError(s.detail);
      return;
    }
    setSt(s.data);
    setLoadError(null);
    if (!s.data.gmail.can_read) return;
    const q = f === "review" ? "?review=true&limit=100" : f === "all" ? "?limit=100" : `?category=${f}&limit=100`;
    const r = await call<{ items: Item[] }>(`/me/inbox/messages${q}`);
    if (r.ok) setList(r.data.items);
    else setLoadError(r.detail);
  }, []);

  useEffect(() => {
    let live = true;
    call<InboxStatus>("/me/inbox/status").then(async (s) => {
      if (!live) return;
      if (!s.ok) return setLoadError(s.detail);
      setSt(s.data);
      if (!s.data.gmail.can_read) return;
      const r = await call<{ items: Item[] }>("/me/inbox/messages?limit=100");
      if (!live) return;
      if (r.ok) setList(r.data.items);
      else setLoadError(r.detail);
    });
    return () => {
      live = false;
    };
  }, []);

  async function allowRead() {
    setBusy("connect");
    const r = await call<{ url: string }>("/auth/gmail/start?access=read", { method: "POST" });
    if (r.ok) {
      window.location.assign(r.data.url);
      return;
    }
    setBusy(null);
    setNote({ tone: "error", text: r.detail });
  }

  async function syncNow() {
    setBusy("sync");
    setNote(null);
    const r = await call<{ new: number; remaining: number; complete: boolean }>("/me/inbox/sync", { method: "POST" });
    setBusy(null);
    if (r.ok) {
      setNote({
        tone: "info",
        text: r.data.new
          ? `Found ${r.data.new} new message${r.data.new === 1 ? "" : "s"}.${r.data.remaining ? ` ${r.data.remaining} more are waiting: sync again to continue.` : ""}`
          : r.data.remaining
            ? `${r.data.remaining} messages are waiting: sync again to continue.`
            : "You're up to date. No new job replies.",
      });
    } else setNote({ tone: "error", text: r.detail });
    await reload(filter);
  }

  async function disconnect() {
    setBusy("off");
    const r = await call<{ ok: boolean }>("/me/gmail/disconnect", { method: "POST" });
    setBusy(null);
    setConfirmOff(false);
    if (r.ok) {
      setList(null);
      setSel(null);
      setNote({ tone: "info", text: "Gmail disconnected. Everything Landed had read from it has been deleted." });
    } else setNote({ tone: "error", text: r.detail });
    await reload(filter);
  }

  function pick(f: string) {
    setFilter(f);
    setSel(null);
    reload(f);
  }

  const g = st?.gmail;
  return (
    <div className="rs-page">
      <PageHeader
        title="Job replies"
        subtitle="Replies to your applications from your own Gmail, sorted and explained. Landed only reads; it never sends, replies or deletes anything."
      />

      {banner && (
        <div className={`banner ${banner.tone} rs-banner`} role={banner.tone === "error" ? "alert" : "status"}>
          <span>{banner.text}</span>
          <button type="button" className="rs-x" onClick={() => setParams({}, { replace: true })}>
            Dismiss
          </button>
        </div>
      )}
      {note && (
        <div className={`banner ${note.tone}`} role={note.tone === "error" ? "alert" : "status"}>
          {note.text}
        </div>
      )}

      {loadError && !st ? (
        <p className="rs-error" role="alert">
          {loadError}{" "}
          <button type="button" className="rs-link" onClick={() => reload(filter)}>
            Try again
          </button>
        </p>
      ) : !st || !g ? (
        <div className="rs-skel" role="status" aria-label="Loading job replies" />
      ) : !g.available ? (
        <section className="rs-gate">
          <h2>Gmail isn't set up on this server yet</h2>
          <p>The site owner needs to add the Gmail connection settings first.</p>
        </section>
      ) : !g.can_read ? (
        <section className="rs-gate">
          <h2>{g.status === "reconnect_needed" ? "Gmail access expired" : "Let Landed find your job replies"}</h2>
          <p>
            Landed will look at the last 30 days of your inbox for replies from recruiters and companies: interview
            invites, assessments, rejections and offers. Unrelated mail is ignored and its content isn't kept.
          </p>
          <ul className="rs-points">
            <li>Read-only permission. Landed can't send, change, label or delete your email from here.</li>
            <li>Only job-related emails are kept, for up to 90 days. Disconnecting deletes all of it.</li>
            <li>The AI explanation runs only when you ask for it, one email at a time.</li>
          </ul>
          <div className="rs-actions">
            <button type="button" className="btn btn-primary rs-cta" onClick={allowRead} disabled={busy === "connect"}>
              {busy === "connect" ? "Opening Google…" : g.connected ? "Allow reading job replies" : "Connect Gmail and allow reading"}
            </button>
          </div>
          <p className="rs-small">Google will show a screen asking to “Read your email”. You can turn it off any time.</p>
        </section>
      ) : (
        <>
          <section className="rs-overview" aria-label="Overview">
            <dl className="rs-stats">
              {(
                [
                  ["Job replies", st.counts.total, "all"],
                  ["Interviews", st.counts.interviews, "interview_invitation"],
                  ["Assessments", st.counts.assessments, "online_assessment"],
                  ["Rejections", st.counts.rejections, "rejection"],
                  ["Offers", st.counts.offers, "offer"],
                  ["Needs review", st.counts.needs_review, "review"],
                ] as const
              ).map(([label, n, f]) => (
                <div key={label}>
                  <dt>{label}</dt>
                  <dd>
                    <button type="button" className={"rs-stat" + (filter === f ? " on" : "")} onClick={() => pick(f)} aria-pressed={filter === f}>
                      {n}
                    </button>
                  </dd>
                </div>
              ))}
            </dl>
            <div className="rs-sync">
              <p>
                {st.sync.status === "never"
                  ? "Not synced yet."
                  : st.sync.status === "error"
                    ? `Last sync failed: ${st.sync.error ?? "unknown error"}`
                    : `Last synced ${when(st.sync.last_ok_at)}.`}
                {st.sync.status === "partial" && " More messages are waiting."}
              </p>
              <button type="button" className="btn rs-btn" onClick={syncNow} disabled={busy === "sync"}>
                {busy === "sync" ? "Syncing…" : "Sync now"}
              </button>
              <button type="button" className="btn btn-ghost rs-btn" onClick={() => setConfirmOff(true)}>
                Disconnect Gmail
              </button>
            </div>
          </section>

          <div className="rs-filter">
            <label htmlFor="rs-cat">Show</label>
            <select id="rs-cat" value={filter} onChange={(e) => pick(e.target.value)}>
              <option value="all">All job replies</option>
              <option value="review">Needs review</option>
              {Object.entries(st.categories)
                .filter(([k]) => k !== "unrelated")
                .map(([k, v]) => (
                  <option key={k} value={k}>
                    {v}
                  </option>
                ))}
            </select>
          </div>

          <div className={"rs-split" + (sel ? " has-sel" : "")}>
            <section className="rs-list" aria-label="Job replies">
              {list === null ? (
                <div className="rs-skel" role="status" aria-label="Loading messages" />
              ) : list.length === 0 ? (
                <p className="rs-empty">
                  {st.sync.status === "never"
                    ? "Press “Sync now” to look for job replies in your inbox."
                    : filter === "all"
                      ? "No job replies found yet. Landed looks at mail from the last 30 days, then only new mail."
                      : "Nothing here for this filter."}
                </p>
              ) : (
                <ul>
                  {list.map((m) => (
                    <li key={m.id}>
                      <button type="button" className={"rs-row" + (sel === m.id ? " on" : "")} onClick={() => setSel(m.id)} aria-current={sel === m.id}>
                        <span className="rs-row-top">
                          <strong>{m.company ?? m.from_name ?? m.from_addr}</strong>
                          <time>{date(new Date(m.received_at * 1000).toISOString())}</time>
                        </span>
                        <span className="rs-row-sub">{m.subject || "(no subject)"}</span>
                        <span className="rs-row-meta">
                          <Tag item={m} />
                          {m.job_title && <span>{m.job_title}</span>}
                          <span className="rs-from">{m.from_addr}</span>
                          {m.application && <span>Job status: {m.application.job_status}</span>}
                        </span>
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </section>
            {sel && (
              <MessageView
                key={sel}
                id={sel}
                aiAvailable={st.ai_available}
                categories={st.categories}
                onBack={() => setSel(null)}
                onChanged={() => reload(filter)}
              />
            )}
          </div>
        </>
      )}

      <Dialog
        open={confirmOff}
        onClose={() => busy !== "off" && setConfirmOff(false)}
        dismissable={busy !== "off"}
        title="Disconnect Gmail?"
        actions={
          <>
            <button type="button" className="btn" onClick={() => setConfirmOff(false)} disabled={busy === "off"}>
              Cancel
            </button>
            <button type="button" className="btn btn-primary" onClick={disconnect} disabled={busy === "off"}>
              {busy === "off" ? "Disconnecting…" : "Disconnect"}
            </button>
          </>
        }
      >
        <p>
          Landed will ask Google to withdraw its permissions (reading and sending) and delete every job reply it stored. You can
          connect again later.
        </p>
      </Dialog>
    </div>
  );
}

function MessageView({
  id,
  aiAvailable,
  categories,
  onBack,
  onChanged,
}: {
  id: number;
  aiAvailable: boolean;
  categories: Record<string, string>;
  onBack: () => void;
  onChanged: () => void;
}) {
  const [m, setM] = useState<Detail | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [refs, setRefs] = useState<Ref[]>([]);
  const [busy, setBusy] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [cat, setCat] = useState("");
  const [ref, setRef] = useState("");
  const box = useRef<HTMLElement>(null);

  useEffect(() => {
    // On narrow screens the list is hidden while an email is open: bring the email into view.
    if (window.innerWidth < 960) box.current?.scrollIntoView({ block: "start" });
  }, []);

  useEffect(() => {
    let live = true;
    call<Detail>(`/me/inbox/messages/${id}`).then((r) => {
      if (!live) return;
      if (r.ok) {
        setM(r.data);
        setCat(r.data.category);
        setRef(r.data.application ? String(r.data.application.id) : "0");
      } else setErr(r.detail);
    });
    call<{ items: Ref[] }>("/me/referrals?limit=200").then((r) => {
      if (live && r.ok) setRefs(r.data.items);
    });
    return () => {
      live = false;
    };
  }, [id]);

  async function save(body: Record<string, unknown>, label: string) {
    setBusy(label);
    setMsg(null);
    const r = await call<Detail>(`/me/inbox/messages/${id}`, { method: "PATCH", body });
    setBusy(null);
    if (r.ok) {
      setM(r.data);
      setMsg("Saved.");
      onChanged();
    } else setMsg(r.detail);
  }

  async function analyze() {
    setBusy("ai");
    setMsg(null);
    const r = await call<Detail>("/me/inbox/analyze", { method: "POST", body: { message_id: id } });
    setBusy(null);
    if (r.ok) {
      setM(r.data);
      onChanged();
    } else {
      setMsg(r.detail);
      const again = await call<Detail>(`/me/inbox/messages/${id}`);
      if (again.ok) setM(again.data);
    }
  }

  async function applyStatus(s: string) {
    setBusy("status");
    setMsg(null);
    const r = await call<Detail>(`/me/inbox/messages/${id}/apply-status`, { method: "POST", body: { job_status: s } });
    setBusy(null);
    if (r.ok) {
      setM(r.data);
      setMsg(`Job status set to ${s}.`);
      onChanged();
    } else setMsg(r.detail);
  }

  return (
    <article className="rs-detail" aria-label="Email" ref={box}>
      <button type="button" className="rs-back" onClick={onBack}>
        ← Back to the list
      </button>
      {err ? (
        <p className="rs-error" role="alert">
          {err}
        </p>
      ) : !m ? (
        <div className="rs-skel" role="status" aria-label="Loading email" />
      ) : (
        <>
          <header className="rs-d-head">
            <Tag item={m} />
            <h2>{m.subject || "(no subject)"}</h2>
            <p>
              {m.from_name ? `${m.from_name} · ` : ""}
              {m.from_addr} · {when(m.received_at)}
            </p>
          </header>

          {msg && (
            <p className="rs-msg" role="status">
              {msg}
            </p>
          )}

          <section className="rs-block">
            <h3>What Landed found</h3>
            <p>
              <strong>{m.response_status || m.category_label}</strong> <Pct v={m.confidence} />
              {m.category_source === "user" ? " · set by you" : m.category_source === "ai" ? " · refined by AI" : " · from rules"}
            </p>
            {m.evidence.length > 0 && <p className="rs-small">Why: {m.evidence.join(", ")}</p>}
            {m.application ? (
              <p>
                Linked job: <strong>{m.application.company}</strong>
                {m.application.title && ` — ${m.application.title}`} (status {m.application.job_status})
                {m.match_source === "thread" ? " · same conversation" : m.match_source === "user" ? " · linked by you" : ""}
              </p>
            ) : m.match_candidates.length > 0 ? (
              <p className="rs-warn">This could be one of several jobs. Pick the right one below.</p>
            ) : (
              <p className="rs-small">Not linked to a job in your referral list.</p>
            )}
            {m.application && m.suggested_job_status && m.application.job_status !== m.suggested_job_status && (
              <div className="rs-suggest">
                <span>Suggested: mark this job as “{m.suggested_job_status}”.</span>
                <button type="button" className="btn rs-btn" onClick={() => applyStatus(m.suggested_job_status!)} disabled={busy === "status"}>
                  {busy === "status" ? "Saving…" : `Mark as ${m.suggested_job_status}`}
                </button>
              </div>
            )}
          </section>

          <section className="rs-block">
            <div className="rs-block-head">
              <h3>AI explanation</h3>
              {aiAvailable && !m.body_expired && (
                <button type="button" className="btn rs-btn" onClick={analyze} disabled={busy === "ai"}>
                  {busy === "ai" ? "Reading…" : m.ai_status === "done" ? "Explain again" : m.ai_status === "failed" ? "Retry" : "Explain this email"}
                </button>
              )}
            </div>
            {!aiAvailable ? (
              <p className="rs-small">AI isn't set up on this server. The rule-based result above still works.</p>
            ) : m.ai ? (
              <dl className="rs-ai">
                <dt>Summary</dt>
                <dd>{m.ai.summary || "—"}</dd>
                <dt>What they want</dt>
                <dd>{m.ai.intent || "—"}</dd>
                {m.ai.interview_date && (
                  <>
                    <dt>Interview date</dt>
                    <dd>{m.ai.interview_date}</dd>
                  </>
                )}
                {m.ai.deadline && (
                  <>
                    <dt>Deadline</dt>
                    <dd>{m.ai.deadline}</dd>
                  </>
                )}
                {m.ai.requested.length > 0 && (
                  <>
                    <dt>They asked for</dt>
                    <dd>{m.ai.requested.join("; ")}</dd>
                  </>
                )}
                {m.ai.instructions.length > 0 && (
                  <>
                    <dt>Instructions</dt>
                    <dd>{m.ai.instructions.join("; ")}</dd>
                  </>
                )}
                <dt>Suggested next step</dt>
                <dd>{m.ai.next_action || "—"}</dd>
                {m.ai.excerpts.length > 0 && (
                  <>
                    <dt>From the email</dt>
                    <dd>
                      {m.ai.excerpts.map((x) => (
                        <q key={x}>{x}</q>
                      ))}
                    </dd>
                  </>
                )}
                <dt>Confidence</dt>
                <dd>
                  <Pct v={m.ai.confidence} /> · AI can be wrong; check the email below.
                </dd>
              </dl>
            ) : m.ai_status === "failed" ? (
              <p className="rs-warn">{m.ai_error ?? "The AI couldn't read this email."} The email itself is kept; try again.</p>
            ) : (
              <p className="rs-small">Ask the AI for a short summary, dates and a suggested next step. It only uses what the email says.</p>
            )}
          </section>

          <section className="rs-block">
            <h3>Correct it</h3>
            <div className="rs-correct">
              <label>
                Type
                <select value={cat} onChange={(e) => setCat(e.target.value)}>
                  {Object.entries(categories).map(([k, v]) => (
                    <option key={k} value={k}>
                      {v}
                    </option>
                  ))}
                </select>
              </label>
              <button type="button" className="btn rs-btn" disabled={busy === "cat" || cat === m.category} onClick={() => save({ category: cat }, "cat")}>
                Save type
              </button>
              <label>
                Job
                <select value={ref} onChange={(e) => setRef(e.target.value)}>
                  <option value="0">Not linked to a job</option>
                  {refs.map((r) => (
                    <option key={r.id} value={r.id}>
                      {r.company}
                      {r.title ? ` — ${r.title}` : ""}
                    </option>
                  ))}
                </select>
              </label>
              <button
                type="button"
                className="btn rs-btn"
                disabled={busy === "ref" || ref === String(m.application?.id ?? 0)}
                onClick={() => save({ referral_id: Number(ref) }, "ref")}
              >
                Save job
              </button>
            </div>
            <button type="button" className="btn rs-btn" disabled={busy === "rev"} onClick={() => save({ reviewed: !m.reviewed }, "rev")}>
              {m.reviewed ? "Mark as not reviewed" : "Mark as reviewed"}
            </button>
            {refs.length === 0 && (
              <p className="rs-small">
                Jobs come from your <Link to="/referral">referral list</Link>.
              </p>
            )}
          </section>

          <section className="rs-block">
            <h3>The email</h3>
            {m.body_expired ? (
              <p className="rs-small">The text of this email was removed after 90 days. Open it in Gmail to read it.</p>
            ) : (
              <pre className="rs-body">{m.body_text}</pre>
            )}
            {m.body_truncated && <p className="rs-small">This email is long; only the first part is shown. Open Gmail for the rest.</p>}
            {m.attachments.length > 0 && (
              <p className="rs-small">
                Attachments (not opened by Landed): {m.attachments.map((a) => a.name || a.type).join(", ")}
              </p>
            )}
          </section>
        </>
      )}
    </article>
  );
}
