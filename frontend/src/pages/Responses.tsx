// /responses — job replies found in the user's own Gmail (Phase 4F). Read-only: Landed never sends, replies,
// labels or deletes mail from here. Email text is shown as plain text only (never rendered as HTML).
import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { PageHeader } from "../components/common";
import Dialog from "../components/Dialog";
import Pager from "../components/Pager";
import { call } from "../auth/http";
import { date } from "../auth/format";
import { useContactsAccess } from "../contacts/access";
import "./responses.css";

type GmailStatus = { available: boolean; connected: boolean; status: string; can_read: boolean };
type Counts = { total: number; interviews: number; assessments: number; rejections: number; offers: number; needs_review: number };
type InboxStatus = {
  gmail: GmailStatus;
  counts: Counts;
  sync: { status: string; last_ok_at: number | null; started_at: number | null; error: string | null };
  ai_available: boolean;
  categories: Record<string, string>;
  covered_days: number;
  oldest_at: number | null;
  read_back_days: number;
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

type SyncStep = {
  new: number;
  failed: number;
  complete: boolean;
  more: boolean;
  period_days: number;
  scanned: number;
  estimate: number;
  remaining: number;
};
type AppRow = {
  key: string;
  company: string | null;
  req_id: string | null;
  applied_via: string[];
  review_reason: string | null;
  job_title: string | null;
  stage: string;
  stage_label: string;
  bucket: string;
  applied_at: number;
  last_at: number;
  replies: number;
  sent: number;
  needs_review: boolean;
  timeline: { id: number; at: number; label: string; subject: string; from_you: boolean; from: string }[];
};
type AppsPage = { items: AppRow[]; total: number; counts: Record<string, number>; buckets: Record<string, string> };

const day = (ts: number) => date(new Date(ts * 1000).toISOString());

function Applications({ version, sel, onOpen, days }: { version: number; sel: number | null; onOpen: (id: number) => void; days: number }) {
  const [bucket, setBucket] = useState("");
  const [review, setReview] = useState(false);
  const [text, setText] = useState("");
  const [query, setQuery] = useState("");
  const [page, setPage] = useState(1);
  const [data, setData] = useState<AppsPage | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  const top = useRef<HTMLElement | null>(null);
  const contacts = useContactsAccess();

  useEffect(() => {
    // Search runs a moment after typing stops, so each key press doesn't hit the server.
    const t = window.setTimeout(() => {
      setQuery(text.trim());
      setPage(1);
    }, 300);
    return () => window.clearTimeout(t);
  }, [text]);

  useEffect(() => {
    let live = true;
    const q =
      `?limit=${PER_PAGE}&offset=${(page - 1) * PER_PAGE}&days=${days}${bucket ? `&bucket=${bucket}` : ""}` +
      `${review ? "&review=true" : ""}${query ? `&q=${encodeURIComponent(query)}` : ""}`;
    call<AppsPage>(`/me/inbox/applications${q}`).then((r) => {
      if (!live) return;
      if (r.ok) {
        setData(r.data);
        setErr(null);
      } else setErr(r.detail);
    });
    return () => {
      live = false;
    };
  }, [bucket, review, query, page, version, days]);

  if (err) return <p className="rs-error" role="alert">{err}</p>;
  if (!data) return <div className="rs-skel" role="status" aria-label="Loading applications" />;
  const chips: [string, string][] = [["", "All"], ...Object.entries(data.buckets)];
  const period = days === 30 ? "1 month" : days === 365 ? "1 year" : `${Math.round(days / 30)} months`;
  return (
    <section className="rs-list" aria-label="Applications" ref={top}>
      <p className="rs-small rs-showing" role="status">
        Showing {data.total} application{data.total === 1 ? "" : "s"}
        {bucket ? ` · ${data.buckets[bucket]}` : ""}
        {review ? " · needing your check" : ""}
        {query ? ` matching “${query}”` : ""} from the last {period}. Filters apply as soon as you tap them.
      </p>
      <div className="rs-search">
        <label htmlFor="rs-app-search">Search company, role or job ID</label>
        <input
          id="rs-app-search"
          type="search"
          value={text}
          onChange={(e) => setText(e.target.value)}
          placeholder="e.g. Amazon, intern, R0347867"
          autoComplete="off"
          maxLength={80}
        />
      </div>
      <div className="rs-chips" role="group" aria-label="Filter applications">
        {chips.map(([k, label]) => (
          <button
            key={k || "all"}
            type="button"
            className={"rs-chip" + (bucket === k ? " on" : "")}
            aria-pressed={bucket === k}
            onClick={() => {
              setBucket(k);
              setPage(1);
              setOpen(null);
            }}
          >
            {label} <span>{data.counts[k || "all"] ?? 0}</span>
          </button>
        ))}
        <button
          type="button"
          className={"rs-chip rs-chip-review" + (review ? " on" : "")}
          aria-pressed={review}
          onClick={() => {
            setReview(!review);
            setPage(1);
            setOpen(null);
          }}
        >
          Needs your check <span>{data.counts.review ?? 0}</span>
        </button>
      </div>
      {data.items.length === 0 ? (
        <p className="rs-empty">
          {query
            ? `No application matches “${query}”.`
            : bucket || review
              ? "Nothing in this group."
              : "No applications found yet. Press “Sync now” to read the last three months."}
        </p>
      ) : (
        <ul>
          {data.items.map((a) => {
            const isOpen = open === a.key;
            return (
              <li key={a.key}>
                <button type="button" className={"rs-row" + (isOpen ? " on" : "")} aria-expanded={isOpen} onClick={() => setOpen(isOpen ? null : a.key)}>
                  <span className="rs-row-top">
                    <strong className={a.company ? undefined : "rs-unknown"}>{a.company ?? "Company not identified"}</strong>
                    <time>{day(a.last_at)}</time>
                  </span>
                  {a.job_title && <span className="rs-row-sub">{a.job_title}</span>}
                  <span className="rs-row-meta">
                    <span className={`rs-tag rs-tag-${a.bucket === "progress" ? "good" : a.bucket === "rejected" ? "bad" : a.bucket === "no_reply" ? "warn" : "plain"}`}>
                      {a.stage_label}
                    </span>
                    <span>
                      {a.sent || a.applied_via.length ? `You applied ${day(a.applied_at)}` : `First email ${day(a.applied_at)}`}
                      {a.applied_via.length ? ` via ${a.applied_via.join(", ")}` : ""}
                    </span>
                    <span>
                      {a.replies ? `${a.replies} repl${a.replies === 1 ? "y" : "ies"} from the employer` : "No reply from the employer yet"}
                    </span>
                    {a.needs_review && <span className="rs-tag rs-tag-warn">Needs your check</span>}
                  </span>
                </button>
                {isOpen && (
                  <>
                  {a.review_reason && <p className="rs-review-note">{a.review_reason}</p>}
                  {contacts && a.company && (
                    <p className="rs-find">
                      <Link
                        className="rs-x"
                        to={`/contacts?${new URLSearchParams({ app: a.key, company: a.company, ...(a.job_title ? { title: a.job_title } : {}) })}`}
                      >
                        Find contacts at {a.company}
                      </Link>
                      <span className="rs-small">Shows contacts you've saved; a new Hunter search only runs if you ask.</span>
                    </p>
                  )}
                  <ol className="rs-timeline" aria-label={`Emails with ${a.company ?? "this employer"}`}>
                    {a.timeline.map((t) => (
                      <li key={t.id}>
                        <button type="button" className={"rs-tl" + (sel === t.id ? " on" : "")} aria-current={sel === t.id} onClick={() => onOpen(t.id)}>
                          <time>{day(t.at)}</time>
                          <span className="rs-tl-what">{t.from_you ? "You wrote" : t.label}</span>
                          <span className="rs-tl-sub">{t.subject || "(no subject)"}</span>
                        </button>
                      </li>
                    ))}
                  </ol>
                  </>
                )}
              </li>
            );
          })}
        </ul>
      )}
      <Pager
        page={page}
        pages={Math.max(1, Math.ceil(data.total / PER_PAGE))}
        onChange={(p) => {
          setPage(p);
          setOpen(null);
        }}
        top={top}
        label="Applications pages"
      />
    </section>
  );
}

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

const PER_PAGE = 20;
function query(f: string, p: number) {
  const base = f === "review" ? "review=true" : f === "all" ? "" : `category=${f}`;
  return `?${base ? base + "&" : ""}limit=${PER_PAGE}&offset=${(p - 1) * PER_PAGE}`;
}

function Tag({ item }: { item: Item }) {
  const tone =
    item.category === "offer" ? "good" : item.category === "rejection" ? "bad" : item.needs_review ? "warn" : "plain";
  const label = item.category === "uncertain" ? "Needs review" : item.needs_review ? `${item.category_label} · check` : item.category_label;
  return <span className={`rs-tag rs-tag-${tone}`}>{label}</span>;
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
  const [page, setPage] = useState(1);
  const [total, setTotal] = useState(0);
  const [view, setView] = useState<"apps" | "emails">("apps");
  const [range, setRange] = useState(90);
  const [version, setVersion] = useState(0);
  const [progress, setProgress] = useState<{ found: number; checked: number; total: number | null } | null>(null);
  const listTop = useRef<HTMLElement | null>(null);

  const banner = params.get("gmail") === "connected"
    ? { tone: "info" as const, text: "Gmail reading is on. Press “Sync now” to look for job replies." }
    : params.get("gmail_error")
      ? { tone: "error" as const, text: CONNECT_ERRORS[params.get("gmail_error") || ""] ?? "Gmail wasn't connected. Please try again." }
      : null;

  const reload = useCallback(async (f: string, p = 1) => {
    const s = await call<InboxStatus>("/me/inbox/status");
    if (!s.ok) {
      setLoadError(s.detail);
      return;
    }
    setSt(s.data);
    setLoadError(null);
    if (!s.data.gmail.can_read) return;
    const r = await call<{ items: Item[]; total: number }>(`/me/inbox/messages${query(f, p)}`);
    if (r.ok) {
      setList(r.data.items);
      setTotal(r.data.total);
      setPage(p);
    } else setLoadError(r.detail);
  }, []);

  useEffect(() => {
    let live = true;
    call<InboxStatus>("/me/inbox/status").then(async (s) => {
      if (!live) return;
      if (!s.ok) return setLoadError(s.detail);
      setSt(s.data);
      if (!s.data.gmail.can_read) return;
      const r = await call<{ items: Item[]; total: number }>(`/me/inbox/messages${query("all", 1)}`);
      if (!live) return;
      if (r.ok) {
        setList(r.data.items);
        setTotal(r.data.total);
      } else setLoadError(r.detail);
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
    // Each call is one bounded batch. Keep going until the server says the chosen period is fully read, refreshing
    // the list after every batch. The last known total stays on screen between batches.
    let found = 0;
    let checked = 0;
    let total: number | null = null;
    let finished = false;
    let stopped = false;
    setProgress({ found, checked, total });
    for (let round = 1; round <= 5000; round++) {
      const r = await call<SyncStep>(`/me/inbox/sync?days=${range}`, { method: "POST" });
      if (!r.ok) {
        const why = r.status === 429 ? "Landed is already reading your Gmail. Wait a moment, then press Sync now again." : r.detail;
        setNote({ tone: "error", text: checked ? `Checked ${checked} emails, then stopped. ${why} Your progress is saved.` : why });
        stopped = true;
        break;
      }
      found += r.data.new;
      if (r.data.estimate) {
        checked = r.data.scanned;
        // Gmail's estimate often trails the scan; while it has more pages the total is never shown as reached.
        total = r.data.more && r.data.estimate <= checked ? null : Math.max(r.data.estimate, checked);
      }
      setProgress({ found, checked, total });
      await reload(filter, page);
      setVersion((v) => v + 1);
      if (r.data.complete) {
        finished = true;
        const months = r.data.period_days === 30 ? "month" : r.data.period_days === 365 ? "year" : `${Math.round(r.data.period_days / 30)} months`;
        setNote({ tone: "info", text: `Done. The last ${months} of your Gmail is fully read${found ? `; ${found} new email${found === 1 ? "" : "s"} saved` : ""}.` });
        break;
      }
      if (r.data.failed && !r.data.new) {
        setNote({ tone: "error", text: `Gmail didn't return ${r.data.failed} email${r.data.failed === 1 ? "" : "s"}. Your progress is saved; try Sync now again later.` });
        stopped = true;
        break;
      }
    }
    if (!finished && !stopped) setNote({ tone: "info", text: "Paused. Your progress is saved; press Sync now to continue." });
    setProgress(null);
    setBusy(null);
  }

  // Re-reads, by id, only emails Landed had set aside as unrelated in the chosen period. No full sync.
  async function recheckNow() {
    setBusy("recheck");
    setNote(null);
    let checked = 0;
    let recovered = 0;
    let stopped = false;
    setProgress({ found: 0, checked: 0, total: null });
    for (let round = 1; round <= 5000; round++) {
      const r = await call<{ inspected: number; recovered: number; remaining: number; complete: boolean; failed: number; needs_review: number }>(
        `/me/inbox/recheck?days=${range}`,
        { method: "POST" },
      );
      if (!r.ok) {
        setNote({ tone: "error", text: `${r.status === 429 ? "Landed is busy reading your Gmail. Try again in a moment." : r.detail} Progress is saved.` });
        stopped = true;
        break;
      }
      checked += r.data.inspected;
      recovered += r.data.recovered;
      setProgress({ found: recovered, checked, total: checked + r.data.remaining });
      await reload(filter, page);
      setVersion((v) => v + 1);
      if (r.data.complete) {
        setNote({
          tone: "info",
          text: `Re-check done: ${checked} skipped email${checked === 1 ? "" : "s"} looked at again, ${recovered} recovered${r.data.needs_review ? `, ${r.data.needs_review} need your review` : ""}.`,
        });
        stopped = true;
        break;
      }
      if (r.data.failed && !r.data.inspected) {
        setNote({ tone: "error", text: "Gmail didn't answer. Progress is saved; try again later." });
        stopped = true;
        break;
      }
    }
    if (!stopped) setNote({ tone: "info", text: "Paused. Progress is saved; press re-check again to continue." });
    setProgress(null);
    setBusy(null);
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
                {st.sync.status === "partial" && " More messages are waiting; your progress is saved."}
                {st.sync.status === "interrupted" && " The last sync stopped before finishing; press Sync now to continue where it left off."}
                {st.sync.status === "running" && busy !== "sync" && " A sync is running."}
              </p>
              <button type="button" className="btn rs-btn" onClick={syncNow} disabled={busy === "sync"}>
                {busy === "sync" ? "Syncing…" : "Sync now"}
              </button>
              <button type="button" className="btn btn-ghost rs-btn" onClick={() => setConfirmOff(true)}>
                Disconnect Gmail
              </button>
            </div>
          </section>

          {progress && (
            <div className="rs-progress" role="status" aria-live="polite">
              {(() => {
                const all = progress.total;
                const pct = all ? Math.min(99, Math.round((progress.checked / all) * 100)) : null;
                return (
                  <>
                    <span className="rs-progress-top">
                      <span className="rs-spin" aria-hidden="true" />
                      <strong>{busy === "recheck" ? "Re-checking skipped emails…" : "Reading your Gmail…"}</strong>
                      <span className="rs-progress-num">
                        {all
                          ? `${progress.checked} of about ${all} emails checked · ${pct}%`
                          : progress.checked
                            ? `${progress.checked} emails checked · more pages still to read`
                            : "Counting emails…"}
                      </span>
                    </span>
                    <span
                      className={"rs-bar" + (pct === null ? " busy" : "")}
                      role="progressbar"
                      aria-label="Gmail sync progress"
                      aria-valuemin={0}
                      aria-valuemax={100}
                      aria-valuenow={pct ?? undefined}
                    >
                      <span style={pct === null ? undefined : { width: `${pct}%` }} />
                    </span>
                    <span className="rs-small">The list updates after every batch; you can keep using the page.</span>
                  </>
                );
              })()}
            </div>
          )}

          <div className="rs-tabs" role="tablist" aria-label="View">
            {(
              [
                ["apps", "Applications"],
                ["emails", "All emails"],
              ] as const
            ).map(([k, label]) => (
              <button
                key={k}
                type="button"
                role="tab"
                aria-selected={view === k}
                className={"rs-tab" + (view === k ? " on" : "")}
                onClick={() => {
                  setView(k);
                  setSel(null);
                }}
              >
                {label}
              </button>
            ))}
          </div>

          {view === "apps" && (
            <div className="rs-filter">
              <span className="rs-seg-label" id="rs-range-label">Period</span>
              <div className="rs-seg" role="group" aria-labelledby="rs-range-label">
                {(
                  [
                    [30, "1 month"],
                    [90, "3 months"],
                    [180, "6 months"],
                    [365, "1 year"],
                  ] as const
                ).map(([d, label]) => (
                  <button
                    key={d}
                    type="button"
                    className={"rs-seg-btn" + (range === d ? " on" : "")}
                    aria-pressed={range === d}
                    onClick={() => {
                      setRange(d);
                      setSel(null);
                    }}
                  >
                    {label}
                  </button>
                ))}
              </div>
              {range > st.covered_days && st.read_back_days < range - 2 && (
                <span className="rs-small">
                  {st.oldest_at ? `Landed has read your mail back to ${day(st.oldest_at)} so far.` : "Landed hasn't read any mail yet."}{" "}
                  <button type="button" className="rs-link" onClick={syncNow} disabled={busy === "sync"}>
                    {busy === "sync" ? "Reading…" : "Read the rest of this period"}
                  </button>
                </span>
              )}
              <button type="button" className="rs-link rs-recheck" onClick={recheckNow} disabled={!!busy}>
                {busy === "recheck" ? "Re-checking…" : "Re-check emails Landed skipped"}
              </button>
            </div>
          )}
          {view === "emails" && <div className="rs-filter">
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
          </div>}

          <div className={"rs-split" + (sel ? " has-sel" : "")}>
            {view === "apps" ? (
              <Applications version={version} sel={sel} onOpen={setSel} days={range} />
            ) : (
            <section className="rs-list" aria-label="Job replies" ref={listTop}>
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
              <Pager
                page={page}
                pages={Math.max(1, Math.ceil(total / PER_PAGE))}
                onChange={(p) => {
                  setSel(null);
                  reload(filter, p);
                }}
                top={listTop}
                label="Job replies pages"
              />
            </section>
            )}
            {sel && (
              <MessageView
                key={sel}
                id={sel}
                aiAvailable={st.ai_available}
                categories={st.categories}
                onBack={() => setSel(null)}
                onChanged={() => reload(filter, page)}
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
    else box.current?.scrollTo({ top: 0 });
  }, []);

  useEffect(() => {
    // Desktop: near the end of the list the sticky pane can sit above the screen; nudge the page so its top shows.
    const el = box.current;
    if (!m || !el || window.innerWidth < 960) return;
    const nav = parseFloat(getComputedStyle(document.documentElement).getPropertyValue("--nav-h")) || 64;
    const y = el.getBoundingClientRect().top;
    if (y < nav) window.scrollBy({ top: y - nav - 16 });
  }, [m]);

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
