import { useEffect, useEffectEvent, useMemo, useRef, useState, type FormEvent } from "react";
import { PageHeader } from "../components/common";
import { IconList, IconDashboard, IconCheck } from "../components/icons";
import { checkJobStatus, type PostingStatus } from "../jobsApi";
import { DAY, formatExact, isOlderThan, shortAgo } from "../jobs/freshness";
import "./tracker.css";

type JobStatus = "Saved" | "Applied" | "Interview" | "Offer" | "Rejected";

interface Job {
  id: string;
  company: string;
  role: string;
  status: JobStatus;
  /** date applied / saved, YYYY-MM-DD */
  date: string;
  link: string;
  notes: string;
  /** last time the status changed (ISO) — used for "follow up" */
  updatedAt?: string;
}

const STAGES: JobStatus[] = ["Saved", "Applied", "Interview", "Offer", "Rejected"];
const STORAGE_KEY = "resume-ai:jobs"; // unchanged, so existing entries carry over
const FOLLOW_UP_DAYS = 10;

const today = () => new Date().toISOString().slice(0, 10);

// ---- "Is it still open?" ------------------------------------------------------
// Results of POST /jobs/status, keyed by job link, so we re-check at most daily.
const STATUS_KEY = "resume-ai:job-status";
const STATUS_BATCH = 30;
interface StatusEntry {
  status: PostingStatus;
  reason: string;
  /** ISO */
  checked_at: string;
}
type StatusMap = Record<string, StatusEntry>;

const isWebLink = (l: string) => /^https?:\/\//i.test(l.trim());

function loadStatus(): StatusMap {
  try {
    const raw = localStorage.getItem(STATUS_KEY);
    const parsed: unknown = raw ? JSON.parse(raw) : null;
    if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) return {};
    const out: StatusMap = {};
    for (const [link, v] of Object.entries(parsed as Record<string, unknown>)) {
      if (!v || typeof v !== "object") continue;
      const e = v as Partial<StatusEntry>;
      if ((e.status === "open" || e.status === "closed" || e.status === "unknown") && typeof e.checked_at === "string") {
        out[link] = { status: e.status, reason: typeof e.reason === "string" ? e.reason : "", checked_at: e.checked_at };
      }
    }
    return out;
  } catch {
    return {};
  }
}

function saveStatus(map: StatusMap) {
  try {
    localStorage.setItem(STATUS_KEY, JSON.stringify(map));
  } catch {
    // Storage unavailable — results just won't survive a reload.
  }
}

// Read the saved list once; never throw (localStorage can be blocked/empty).
function loadJobs(): Job[] {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed) ? (parsed as Job[]) : [];
  } catch {
    return [];
  }
}

/** Whole days since a YYYY-MM-DD or ISO date, or null if unknown. */
function daysSince(d?: string): number | null {
  if (!d) return null;
  const t = new Date(d.length === 10 ? d + "T00:00:00" : d).getTime();
  if (Number.isNaN(t)) return null;
  return Math.max(0, Math.floor((Date.now() - t) / 86_400_000));
}

function ago(n: number | null): string {
  if (n === null) return "";
  if (n === 0) return "today";
  if (n === 1) return "yesterday";
  return `${n} days ago`;
}

/** Applied (or interviewing) with no status change for FOLLOW_UP_DAYS+ days. */
function needsFollowUp(j: Job): boolean {
  if (j.status !== "Applied" && j.status !== "Interview") return false;
  const n = daysSince(j.updatedAt ?? j.date);
  return n !== null && n >= FOLLOW_UP_DAYS;
}

const newId = () =>
  typeof crypto !== "undefined" && crypto.randomUUID
    ? crypto.randomUUID()
    : String(Date.now());

export default function Tracker() {
  const [jobs, setJobs] = useState<Job[]>(loadJobs);
  const [view, setView] = useState<"board" | "list">("board");

  // form
  const [company, setCompany] = useState("");
  const [role, setRole] = useState("");
  const [status, setStatus] = useState<JobStatus>("Applied");
  const [date, setDate] = useState(today);
  const [link, setLink] = useState("");
  const [notes, setNotes] = useState("");
  const [error, setError] = useState<string | null>(null);

  // open / closed status of saved postings
  const [statusMap, setStatusMap] = useState<StatusMap>(loadStatus);
  const [checking, setChecking] = useState<Set<string>>(() => new Set());
  const [hideClosed, setHideClosed] = useState(true);
  const checkedOnLoad = useRef(false);

  /** Ask the backend about up to STATUS_BATCH links. Any failure (incl. 404 — older backend) is silent. */
  async function runCheck(links: string[]) {
    const batch = [...new Set(links.filter(isWebLink))].slice(0, STATUS_BATCH);
    if (batch.length === 0) return;
    setChecking((prev) => new Set([...prev, ...batch]));
    try {
      const res = await checkJobStatus(batch.map((url) => ({ id: null, url })));
      const at = res.checked_at ?? new Date().toISOString();
      const byUrl = new Map(res.results.map((r) => [r.url, r]));
      setStatusMap((prev) => {
        const next: StatusMap = { ...prev };
        batch.forEach((link, i) => {
          // Match by URL; fall back to position when the backend normalised the URL.
          const r = byUrl.get(link) ?? (res.results.length === batch.length ? res.results[i] : undefined);
          if (r) next[link] = { status: r.status, reason: r.reason, checked_at: at };
        });
        saveStatus(next);
        return next;
      });
    } catch {
      // Endpoint missing (404) or server unreachable — skip quietly; nothing is changed.
    } finally {
      setChecking((prev) => {
        const next = new Set(prev);
        for (const l of batch) next.delete(l);
        return next;
      });
    }
  }

  // Once per page load: check saved links not checked in the last 24 hours.
  const checkStale = useEffectEvent(() => {
    const now = new Date();
    const stale = jobs
      .map((j) => j.link)
      .filter((l) => !!l && isWebLink(l) && isOlderThan(statusMap[l]?.checked_at, DAY, now));
    runCheck(stale);
  });
  useEffect(() => {
    if (checkedOnLoad.current) return; // StrictMode runs effects twice in dev
    checkedOnLoad.current = true;
    checkStale();
  }, []);

  // Persist on every change; swallow write errors (e.g. private mode).
  useEffect(() => {
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(jobs));
    } catch {
      // Storage unavailable — keep working in memory for this session.
    }
  }, [jobs]);

  const counts = useMemo(() => {
    const c = Object.fromEntries(STAGES.map((s) => [s, 0])) as Record<JobStatus, number>;
    for (const j of jobs) c[j.status] = (c[j.status] ?? 0) + 1;
    return c;
  }, [jobs]);
  const followUps = jobs.filter(needsFollowUp).length;
  const isClosed = (j: Job) => !!j.link && statusMap[j.link]?.status === "closed";
  const closedCount = jobs.filter(isClosed).length;
  // Closed postings are only hidden, never deleted.
  const shown = hideClosed ? jobs.filter((j) => !isClosed(j)) : jobs;
  const statusProps = (j: Job): OpenProps => ({
    entry: j.link ? statusMap[j.link] : undefined,
    checking: !!j.link && checking.has(j.link),
    onRecheck: () => runCheck([j.link]),
  });
  const active = counts.Applied + counts.Interview;
  // Of everything you've actually applied to, how many reached an interview or offer.
  const applied = jobs.length - counts.Saved;
  const responseRate =
    applied > 0 ? Math.round(((counts.Interview + counts.Offer) / applied) * 100) : null;

  function addJob(e: FormEvent) {
    e.preventDefault();
    if (!company.trim() || !role.trim()) {
      setError("Company and role are both required.");
      return;
    }
    const job: Job = {
      id: newId(),
      company: company.trim(),
      role: role.trim(),
      status,
      date: date || today(),
      link: link.trim(),
      notes: notes.trim(),
      updatedAt: new Date().toISOString(),
    };
    setJobs((prev) => [job, ...prev]);
    setCompany("");
    setRole("");
    setStatus("Applied");
    setDate(today());
    setLink("");
    setNotes("");
    setError(null);
  }

  function changeStatus(id: string, s: JobStatus) {
    setJobs((prev) =>
      prev.map((j) =>
        j.id === id ? { ...j, status: s, updatedAt: new Date().toISOString() } : j,
      ),
    );
  }

  function deleteJob(id: string) {
    setJobs((prev) => prev.filter((j) => j.id !== id));
  }

  return (
    <>
      <PageHeader
        title="Job Tracker"
        subtitle="Every application in one pipeline. Saved privately in this browser — update a status and it saves instantly."
      />

      {/* ---- Pipeline summary (real counts from your entries) ---------- */}
      <div className="trk-stats">
        {STAGES.map((s) => (
          <div className={`trk-stat trk-${s.toLowerCase()}`} key={s}>
            <span className="trk-stat-num">{counts[s]}</span>
            <span className="trk-stat-label">{s}</span>
          </div>
        ))}
        <div className="trk-stat trk-meta">
          <span className="trk-stat-num">{responseRate === null ? "—" : `${responseRate}%`}</span>
          <span className="trk-stat-label">Response rate</span>
        </div>
      </div>
      {followUps > 0 && (
        <div className="banner info" style={{ marginTop: 12 }}>
          <strong>{followUps}</strong> application{followUps > 1 ? "s have" : " has"} had no
          update for {FOLLOW_UP_DAYS}+ days — a short, polite follow-up email often gets a reply.
        </div>
      )}

      {/* ---- Compact add form ------------------------------------------ */}
      <form className="card trk-form" onSubmit={addJob}>
        <h2>Add an application</h2>
        {error && <div className="banner error">⚠ {error}</div>}
        <div className="trk-form-grid">
          <div className="field">
            <label htmlFor="jt-company">Company</label>
            <input id="jt-company" type="text" placeholder="e.g. Zoho"
              value={company} onChange={(e) => setCompany(e.target.value)} />
          </div>
          <div className="field">
            <label htmlFor="jt-role">Role</label>
            <input id="jt-role" type="text" placeholder="e.g. Frontend Engineer"
              value={role} onChange={(e) => setRole(e.target.value)} />
          </div>
          <div className="field">
            <label htmlFor="jt-status">Status</label>
            <select id="jt-status" value={status}
              onChange={(e) => setStatus(e.target.value as JobStatus)}>
              {STAGES.map((s) => (
                <option key={s} value={s}>{s}</option>
              ))}
            </select>
          </div>
          <div className="field">
            <label htmlFor="jt-date">Date</label>
            <input id="jt-date" type="date" value={date} max={today()}
              onChange={(e) => setDate(e.target.value)} />
          </div>
          <div className="field trk-span2">
            <label htmlFor="jt-link">Job link</label>
            <input id="jt-link" type="url" placeholder="https://…"
              value={link} onChange={(e) => setLink(e.target.value)} />
          </div>
          <div className="field trk-span2">
            <label htmlFor="jt-notes">Notes</label>
            <input id="jt-notes" type="text" placeholder="Referral, recruiter name, salary range…"
              value={notes} onChange={(e) => setNotes(e.target.value)} />
          </div>
        </div>
        <button type="submit" className="btn btn-primary trk-add">Add application</button>
      </form>

      {/* ---- Board / list ---------------------------------------------- */}
      <div className="trk-bar">
        <h2 className="trk-title">
          Your applications <span className="trk-count">{jobs.length}</span>
          {active > 0 && <span className="trk-active">{active} active</span>}
        </h2>
        <div className="trk-tools">
        {closedCount > 0 && (
          <label className="trk-hide">
            <input type="checkbox" checked={hideClosed} onChange={(e) => setHideClosed(e.target.checked)} />
            Hide closed postings
          </label>
        )}
        <div className="seg" role="group" aria-label="View">
          <button type="button" className={view === "board" ? "on" : ""}
            aria-pressed={view === "board"} onClick={() => setView("board")}>
            <IconDashboard width={14} height={14} /> Board
          </button>
          <button type="button" className={view === "list" ? "on" : ""}
            aria-pressed={view === "list"} onClick={() => setView("list")}>
            <IconList width={14} height={14} /> List
          </button>
        </div>
        </div>
      </div>

      {hideClosed && closedCount > 0 && (
        <p className="trk-hidden-note" role="status">
          {closedCount} closed {closedCount === 1 ? "posting" : "postings"} hidden ·{" "}
          <button type="button" className="trk-showclosed" onClick={() => setHideClosed(false)}>
            Show them
          </button>
        </p>
      )}

      {jobs.length === 0 ? (
        <div className="card empty">
          No applications yet. Add your first one above — it appears in the pipeline instantly.
        </div>
      ) : view === "board" ? (
        <div className="trk-board">
          {STAGES.map((s) => {
            const col = shown.filter((j) => j.status === s);
            return (
              <section className={`trk-col trk-${s.toLowerCase()}`} key={s}>
                <header className="trk-col-head">
                  <span className="trk-dot" /> {s}
                  <span className="trk-col-count">{col.length}</span>
                </header>
                {col.length === 0 ? (
                  <p className="trk-col-empty">Nothing here</p>
                ) : (
                  col.map((j) => (
                    <JobCard key={j.id} job={j} onStatus={changeStatus} onDelete={deleteJob}
                      open={statusProps(j)} />
                  ))
                )}
              </section>
            );
          })}
        </div>
      ) : (
        <div className="card trk-table-wrap">
          <table>
            <thead>
              <tr>
                <th>Company</th>
                <th>Role</th>
                <th>Status</th>
                <th>Date</th>
                <th>Link</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              {shown.map((j) => (
                <tr key={j.id} className={isClosed(j) ? "trk-row-closed" : undefined}>
                  <td><strong>{j.company}</strong></td>
                  <td>{j.role}</td>
                  <td>
                    <StatusSelect job={j} onStatus={changeStatus} />
                    {needsFollowUp(j) && <span className="trk-follow">Follow up</span>}
                  </td>
                  <td>{j.date || "—"} <span className="trk-ago">{ago(daysSince(j.date))}</span></td>
                  <td>
                    {j.link ? (
                      <>
                        <a href={j.link} target="_blank" rel="noopener noreferrer" className="trk-link">Open ↗</a>
                        {isWebLink(j.link) && <OpenStatus {...statusProps(j)} label={`${j.company} ${j.role}`} />}
                      </>
                    ) : "—"}
                  </td>
                  <td style={{ textAlign: "right" }}>
                    <button className="btn btn-ghost" onClick={() => deleteJob(j.id)}
                      aria-label={`Delete ${j.company} ${j.role}`}>Delete</button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <p className="trk-note">
        <IconCheck width={14} height={14} /> Job sites like LinkedIn, Naukri and Indeed don't offer a
        public way to read your application status, so statuses here are updated by you.
      </p>
    </>
  );
}

function StatusSelect({
  job,
  onStatus,
}: {
  job: Job;
  onStatus: (id: string, s: JobStatus) => void;
}) {
  return (
    <select
      className={`trk-status trk-${job.status.toLowerCase()}`}
      value={job.status}
      onChange={(e) => onStatus(job.id, e.target.value as JobStatus)}
      aria-label={`Status for ${job.company}`}
    >
      {STAGES.map((s) => (
        <option key={s} value={s}>{s}</option>
      ))}
    </select>
  );
}

type OpenProps = { entry: StatusEntry | undefined; checking: boolean; onRecheck: () => void };

/** "Open ✓ · checked 2 hr ago" / "Closed — no longer listed" / "Couldn't verify", plus a Re-check button. */
function OpenStatus({ entry, checking, onRecheck, label }: OpenProps & { label: string }) {
  let text: string;
  let tone: string;
  if (checking) {
    text = "Checking…";
    tone = "checking";
  } else if (!entry) {
    text = "Not checked yet";
    tone = "unknown";
  } else if (entry.status === "open") {
    const ago = shortAgo(entry.checked_at);
    text = `Open ✓${ago ? ` · checked ${ago}` : ""}`;
    tone = "open";
  } else if (entry.status === "closed") {
    text = "Closed — no longer listed";
    tone = "closed";
  } else {
    text = "Couldn't verify";
    tone = "unknown";
  }
  const when = entry ? formatExact(entry.checked_at) : null;
  const tip =
    entry && !checking ? [entry.reason, when ? `Checked ${when}` : ""].filter(Boolean).join(" · ") : "";
  return (
    <span className="trk-open">
      <span className={`trk-open-label ${tone}`} title={tip || undefined}>
        {text}
        {tip && <span className="trk-sr"> ({tip})</span>}
      </span>
      <button
        type="button"
        className="trk-recheck"
        onClick={onRecheck}
        disabled={checking}
        aria-label={`Re-check if ${label} is still open`}
        title="Re-check now"
      >
        <span aria-hidden="true">↻</span>
      </button>
    </span>
  );
}

function JobCard({
  job,
  onStatus,
  onDelete,
  open,
}: {
  job: Job;
  onStatus: (id: string, s: JobStatus) => void;
  onDelete: (id: string) => void;
  open: OpenProps;
}) {
  const since = daysSince(job.date);
  const closed = open.entry?.status === "closed";
  return (
    <article className={"trk-card" + (closed ? " trk-card-closed" : "")}>
      <div className="trk-card-top">
        <strong className="trk-company">{job.company}</strong>
        <button className="trk-x" onClick={() => onDelete(job.id)}
          aria-label={`Delete ${job.company} ${job.role}`}>×</button>
      </div>
      <div className="trk-role">{job.role}</div>
      <div className="trk-when">
        {job.status === "Saved" ? "Saved" : "Applied"} {ago(since)}
        {needsFollowUp(job) && <span className="trk-follow">Follow up</span>}
      </div>
      {job.notes && <p className="trk-notes">{job.notes}</p>}
      {job.link && isWebLink(job.link) && (
        <div className="trk-open-row">
          <OpenStatus {...open} label={`${job.company} ${job.role}`} />
        </div>
      )}
      <div className="trk-card-foot">
        <StatusSelect job={job} onStatus={onStatus} />
        {job.link && (
          <a href={job.link} target="_blank" rel="noopener noreferrer" className="trk-link">
            Open ↗
          </a>
        )}
      </div>
    </article>
  );
}
