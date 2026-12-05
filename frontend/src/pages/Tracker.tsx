import {
  useEffect,
  useEffectEvent,
  useMemo,
  useRef,
  useState,
  type CSSProperties,
  type DragEvent,
  type FormEvent,
} from "react";
import { Link } from "react-router-dom";
import { PageHeader } from "../components/common";
import { IconList, IconDashboard, IconArrow } from "../components/icons";
import {
  IconClock,
  IconClose,
  IconExternal,
  IconGrip,
  IconPlus,
  IconRefresh,
  IconTrash,
} from "../components/jobs/extraIcons";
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
/** The one-tap "move forward" step from each stage (none after Offer / Rejected). */
const NEXT: Partial<Record<JobStatus, JobStatus>> = {
  Saved: "Applied",
  Applied: "Interview",
  Interview: "Offer",
};
/** What each column means, in the user's words. */
const STAGE_HINT: Record<JobStatus, string> = {
  Saved: "Not sent yet",
  Applied: "Waiting to hear",
  Interview: "In conversation",
  Offer: "You got it",
  Rejected: "Closed for now",
};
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
  // The add form stays open while the pipeline is empty; afterwards it folds
  // into one button so the board sits right under the numbers.
  const [composeOpen, setComposeOpen] = useState(() => jobs.length === 0);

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
    const cur = jobs.find((j) => j.id === id);
    if (cur && cur.status === s) return;
    setJobs((prev) =>
      prev.map((j) =>
        j.id === id ? { ...j, status: s, updatedAt: new Date().toISOString() } : j,
      ),
    );
    // The moved card settles into its new column (see .tr-landed).
    setLanded(id);
    window.clearTimeout(landedTimer.current);
    landedTimer.current = window.setTimeout(() => setLanded(null), 900);
  }

  // ---- Drag a card to another stage (mouse / pen; touch uses the buttons) ----
  const [dragId, setDragId] = useState<string | null>(null);
  const [overStage, setOverStage] = useState<JobStatus | null>(null);
  const [landed, setLanded] = useState<string | null>(null);
  const landedTimer = useRef(0);
  useEffect(() => () => window.clearTimeout(landedTimer.current), []);

  function onDragStart(e: DragEvent<HTMLElement>, id: string) {
    e.dataTransfer.effectAllowed = "move";
    e.dataTransfer.setData("text/plain", id);
    setDragId(id);
  }
  function onDragEnd() {
    setDragId(null);
    setOverStage(null);
  }
  function onColDragOver(e: DragEvent<HTMLElement>, s: JobStatus) {
    if (!dragId) return;
    e.preventDefault();
    e.dataTransfer.dropEffect = "move";
    if (overStage !== s) setOverStage(s);
  }
  function onColDrop(e: DragEvent<HTMLElement>, s: JobStatus) {
    e.preventDefault();
    const id = dragId ?? e.dataTransfer.getData("text/plain");
    if (id) changeStatus(id, s);
    onDragEnd();
  }

  function deleteJob(id: string) {
    setJobs((prev) => prev.filter((j) => j.id !== id));
  }

  const total = jobs.length;
  // Pipeline bar: each stage's share of all entries, placed edge to edge.
  const segments = useMemo(
    () =>
      STAGES.map((s, i) => ({
        stage: s,
        share: total ? counts[s] / total : 0,
        left: total ? STAGES.slice(0, i).reduce((sum, p) => sum + counts[p], 0) / total : 0,
      })),
    [counts, total],
  );

  return (
    <div className="tr-page">
      <PageHeader
        title="Job Tracker"
        subtitle="Every application in one pipeline. Saved privately in this browser — update a status and it saves instantly."
      />

      {/* ---- Pipeline: where every application stands ------------------- */}
      <section className="tr-pipe" aria-labelledby="tr-pipe-title">
        <h2 id="tr-pipe-title" className="tr-sr">Pipeline summary</h2>
        <dl className="tr-nums">
          {STAGES.map((s) => (
            <div key={s} className={`tr-num tr-s-${s.toLowerCase()}` + (counts[s] > 0 ? " has" : "")}>
              <dt>
                <span className="tr-dot" aria-hidden="true" />
                {s}
              </dt>
              <dd>{counts[s]}</dd>
            </div>
          ))}
          <div className="tr-num tr-rate">
            <dt title="Interviews and offers, out of everything you applied to">Response rate</dt>
            <dd>{responseRate === null ? "—" : `${responseRate}%`}</dd>
          </div>
        </dl>
        <div className={"tr-bar" + (total ? "" : " tr-bar-empty")} aria-hidden="true">
          {segments.map((g) => (
            <span
              key={g.stage}
              className={`tr-seg tr-s-${g.stage.toLowerCase()}`}
              style={{ "--l": g.left * 100, "--w": g.share } as CSSProperties}
            />
          ))}
        </div>
        <p className="tr-bar-cap">
          {total === 0
            ? "Your pipeline fills in as you add applications."
            : `${total} ${total === 1 ? "application" : "applications"}${active > 0 ? ` · ${active} active` : ""}${
                responseRate === null ? "" : ` · interviews and offers from ${responseRate}% of what you applied to`
              }`}
        </p>
      </section>

      {followUps > 0 && (
        <p className="tr-follow-note" role="status">
          <IconClock width={18} height={18} />
          <span>
            <strong>
              {followUps} application{followUps > 1 ? "s have" : " has"} had no update for {FOLLOW_UP_DAYS}+ days.
            </strong>{" "}
            A short, polite follow-up email often gets a reply.
          </span>
        </p>
      )}


      {/* ---- Board / list ---------------------------------------------- */}
      <div className="tr-bar-head">
        <h2 className="tr-title">
          Your applications <span className="tr-count">{jobs.length}</span>
        </h2>
        <div className="tr-tools">
          {jobs.length > 0 && (
            <button type="button" className={"tr-add-toggle" + (composeOpen ? " on" : "")}
              aria-expanded={composeOpen} aria-controls="tr-compose"
              onClick={() => setComposeOpen((v) => !v)}>
              <IconPlus width={16} height={16} /> Add application
            </button>
          )}
          {closedCount > 0 && (
            <label className="tr-hide">
              <input type="checkbox" checked={hideClosed} onChange={(e) => setHideClosed(e.target.checked)} />
              Hide closed postings
            </label>
          )}
          <div className="tr-views" role="group" aria-label="View">
            <button type="button" className={view === "board" ? "on" : ""}
              aria-pressed={view === "board"} onClick={() => setView("board")}>
              <IconDashboard width={15} height={15} /> Board
            </button>
            <button type="button" className={view === "list" ? "on" : ""}
              aria-pressed={view === "list"} onClick={() => setView("list")}>
              <IconList width={15} height={15} /> List
            </button>
          </div>
        </div>
      </div>

      {/* ---- Add an application ---------------------------------------- */}
      {(composeOpen || jobs.length === 0) && (
      <form id="tr-compose" className="tr-compose" onSubmit={addJob} noValidate>
        <div className="tr-compose-head">
          <h3 className="tr-compose-title">Add an application</h3>
          {jobs.length > 0 && (
            <button type="button" className="tr-icon-btn" onClick={() => setComposeOpen(false)}
              aria-label="Close the add form" title="Close">
              <IconClose width={18} height={18} />
            </button>
          )}
        </div>
        {error && (
          <p className="tr-error" role="alert">
            {error}
          </p>
        )}
        <div className="tr-compose-grid">
          <div className="tr-field tr-f-company">
            <label htmlFor="jt-company">Company</label>
            <input id="jt-company" type="text" placeholder="e.g. Zoho" autoComplete="organization"
              aria-invalid={!!error && !company.trim()}
              value={company} onChange={(e) => setCompany(e.target.value)} />
          </div>
          <div className="tr-field tr-f-role">
            <label htmlFor="jt-role">Role</label>
            <input id="jt-role" type="text" placeholder="e.g. Frontend Engineer"
              aria-invalid={!!error && !role.trim()}
              value={role} onChange={(e) => setRole(e.target.value)} />
          </div>
          <div className="tr-field">
            <label htmlFor="jt-status">Status</label>
            <select id="jt-status" value={status}
              onChange={(e) => setStatus(e.target.value as JobStatus)}>
              {STAGES.map((s) => (
                <option key={s} value={s}>{s}</option>
              ))}
            </select>
          </div>
          <div className="tr-field">
            <label htmlFor="jt-date">Date</label>
            <input id="jt-date" type="date" value={date} max={today()}
              onChange={(e) => setDate(e.target.value)} />
          </div>
          <div className="tr-field tr-f-link">
            <label htmlFor="jt-link">Job link</label>
            <input id="jt-link" type="url" placeholder="https://…" inputMode="url"
              value={link} onChange={(e) => setLink(e.target.value)} />
          </div>
          <div className="tr-field tr-f-notes">
            <label htmlFor="jt-notes">Notes</label>
            <input id="jt-notes" type="text" placeholder="Referral, salary…"
              value={notes} onChange={(e) => setNotes(e.target.value)} />
          </div>
          <button type="submit" className="tr-add">
            Add application
          </button>
        </div>
      </form>
      )}

      {hideClosed && closedCount > 0 && (
        <p className="tr-hidden-note" role="status">
          {closedCount} closed {closedCount === 1 ? "posting" : "postings"} hidden.{" "}
          <button type="button" className="tr-textbtn" onClick={() => setHideClosed(false)}>
            Show them
          </button>
        </p>
      )}

      {jobs.length === 0 ? (
        <div className="tr-empty">
          <div className="tr-empty-cols" aria-hidden="true">
            {STAGES.map((s) => (
              <span key={s} className={`tr-s-${s.toLowerCase()}`}>
                <i className="tr-dot" /> {s}
              </span>
            ))}
          </div>
          <p className="tr-empty-title">No applications yet.</p>
          <p className="tr-empty-sub">
            Add your first one above, or save a job from{" "}
            <Link to="/jobs" className="tr-inline-link">Job Search</Link> — it lands in the pipeline instantly.
          </p>
        </div>
      ) : view === "board" ? (
        <>
          <p className="tr-board-hint">Drag a card to another stage, or use the button on the card to move it forward.</p>
          <nav className="tr-jump" aria-label="Jump to stage">
            {STAGES.map((s) => (
              <button key={s} type="button" className={`tr-s-${s.toLowerCase()}`}
                onClick={() =>
                  document.getElementById(`tr-col-${s}`)?.closest("section")?.scrollIntoView({
                    behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth",
                    block: "nearest",
                    inline: "start",
                  })
                }>
                <span className="tr-dot" aria-hidden="true" /> {s} <b>{shown.filter((j) => j.status === s).length}</b>
              </button>
            ))}
          </nav>
          <div className={"tr-board" + (dragId ? " dragging" : "")}>
            {STAGES.map((s) => {
              const col = shown.filter((j) => j.status === s);
              return (
                <section
                  className={`tr-col tr-s-${s.toLowerCase()}` + (overStage === s ? " over" : "")}
                  key={s}
                  aria-labelledby={`tr-col-${s}`}
                  onDragOver={(e) => onColDragOver(e, s)}
                  onDragLeave={(e) => {
                    if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setOverStage(null);
                  }}
                  onDrop={(e) => onColDrop(e, s)}
                >
                  <header className="tr-col-head">
                    <h3 id={`tr-col-${s}`}>
                      <span className="tr-dot" aria-hidden="true" />
                      {s}
                    </h3>
                    <span className="tr-col-n" aria-label={`${col.length} in ${s}`}>{col.length}</span>
                    <p className="tr-col-hint">{STAGE_HINT[s]}</p>
                  </header>
                  <div className="tr-col-body">
                    {col.length === 0 ? (
                      <p className="tr-col-empty">{dragId ? `Drop here to mark as ${s}` : "Nothing here yet"}</p>
                    ) : (
                      col.map((j) => (
                        <TrackerCard
                          key={j.id}
                          job={j}
                          onStatus={changeStatus}
                          onDelete={deleteJob}
                          open={statusProps(j)}
                          dragging={dragId === j.id}
                          landed={landed === j.id}
                          onDragStart={(e) => onDragStart(e, j.id)}
                          onDragEnd={onDragEnd}
                        />
                      ))
                    )}
                  </div>
                </section>
              );
            })}
          </div>
        </>
      ) : (
        <div className="tr-table-wrap">
          <table className="tr-table">
            <thead>
              <tr>
                <th scope="col">Company</th>
                <th scope="col">Role</th>
                <th scope="col">Status</th>
                <th scope="col">Date</th>
                <th scope="col">Link</th>
                <th scope="col"><span className="tr-sr">Actions</span></th>
              </tr>
            </thead>
            <tbody>
              {shown.map((j) => (
                <tr key={j.id} className={(isClosed(j) ? "tr-row-closed" : "") + (landed === j.id ? " tr-landed" : "")}>
                  <td className="tr-td-company">{j.company}</td>
                  <td>{j.role}</td>
                  <td>
                    <StatusSelect job={j} onStatus={changeStatus} />
                    {needsFollowUp(j) && <span className="tr-follow">Follow up</span>}
                  </td>
                  <td className="tr-td-date">
                    {j.date || "—"} <span className="tr-ago">{ago(daysSince(j.date))}</span>
                  </td>
                  <td>
                    {j.link ? (
                      <div className="tr-td-link">
                        <a href={j.link} target="_blank" rel="noopener noreferrer" className="tr-link">
                          Open <IconExternal width={14} height={14} />
                        </a>
                        {isWebLink(j.link) && <OpenStatus {...statusProps(j)} label={`${j.company} ${j.role}`} />}
                      </div>
                    ) : "—"}
                  </td>
                  <td className="tr-td-actions">
                    <button type="button" className="tr-icon-btn" onClick={() => deleteJob(j.id)}
                      aria-label={`Delete ${j.company} ${j.role}`} title="Delete">
                      <IconTrash width={17} height={17} />
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <p className="tr-note">
        Job sites like LinkedIn, Naukri and Indeed don't offer a public way to read your application
        status, so statuses here are updated by you.
      </p>
    </div>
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
      className={`tr-status tr-s-${job.status.toLowerCase()}`}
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

/** "Open · checked 2 hr ago" / "Closed — no longer listed" / "Couldn't verify", plus a Re-check button. */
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
    text = `Still open${ago ? ` · checked ${ago}` : ""}`;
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
    <span className="tr-open">
      <span className={`tr-open-label ${tone}`} title={tip || undefined}>
        <span className="tr-open-dot" aria-hidden="true" />
        {text}
        {tip && <span className="tr-sr"> ({tip})</span>}
      </span>
      <button
        type="button"
        className="tr-recheck"
        onClick={onRecheck}
        disabled={checking}
        aria-label={`Re-check if ${label} is still open`}
        title="Re-check now"
      >
        <IconRefresh width={15} height={15} />
      </button>
    </span>
  );
}

function TrackerCard({
  job,
  onStatus,
  onDelete,
  open,
  dragging,
  landed,
  onDragStart,
  onDragEnd,
}: {
  job: Job;
  onStatus: (id: string, s: JobStatus) => void;
  onDelete: (id: string) => void;
  open: OpenProps;
  dragging: boolean;
  landed: boolean;
  onDragStart: (e: DragEvent<HTMLElement>) => void;
  onDragEnd: () => void;
}) {
  const since = daysSince(job.date);
  const closed = open.entry?.status === "closed";
  const next = NEXT[job.status];
  const follow = needsFollowUp(job);
  return (
    <article
      className={
        "tr-card" +
        (closed ? " tr-card-closed" : "") +
        (dragging ? " is-dragging" : "") +
        (landed ? " tr-landed" : "") +
        (follow ? " tr-card-follow" : "")
      }
      draggable
      onDragStart={onDragStart}
      onDragEnd={onDragEnd}
    >
      <div className="tr-card-top">
        <IconGrip className="tr-grip" width={16} height={16} />
        <h4 className="tr-company">{job.company}</h4>
        <button type="button" className="tr-icon-btn tr-del" onClick={() => onDelete(job.id)}
          aria-label={`Delete ${job.company} ${job.role}`} title="Delete">
          <IconTrash width={16} height={16} />
        </button>
      </div>
      <p className="tr-role">{job.role}</p>
      <p className="tr-when">
        {job.status === "Saved" ? "Saved" : "Applied"} {ago(since)}
        {follow && (
          <span className="tr-follow">
            <IconClock width={13} height={13} /> Follow up
          </span>
        )}
      </p>
      {job.notes && <p className="tr-notes">{job.notes}</p>}
      {job.link && isWebLink(job.link) && (
        <div className="tr-open-row">
          <OpenStatus {...open} label={`${job.company} ${job.role}`} />
        </div>
      )}
      <div className="tr-card-foot">
        {next ? (
          <button type="button" className="tr-advance" onClick={() => onStatus(job.id, next)}
            aria-label={`Move ${job.company} ${job.role} to ${next}`}>
            Move to {next} <IconArrow width={15} height={15} />
          </button>
        ) : null}
        <StatusSelect job={job} onStatus={onStatus} />
        {job.link && (
          <a href={job.link} target="_blank" rel="noopener noreferrer" className="tr-icon-btn tr-ext"
            aria-label={`Open the ${job.company} posting (new tab)`} title="Open posting">
            <IconExternal width={16} height={16} />
          </a>
        )}
      </div>
    </article>
  );
}
