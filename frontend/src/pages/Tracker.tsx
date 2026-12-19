import {
  useCallback,
  useEffect,
  useEffectEvent,
  useMemo,
  useRef,
  useState,
  type CSSProperties,
  type DragEvent,
  type FormEvent,
  type ReactNode,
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
import {
  apply,
  dateIn,
  deviceZone,
  nextFollowUp,
  normalize,
  stats as referralStats,
  type Outreach,
  type OutreachAction,
} from "../referral/outreach";
import { OutreachPanel, ReferralActivity } from "../referral/OutreachPanel";
import { useAuth } from "../auth/AuthContext";
import {
  deleteMessage,
  deleteReferral,
  listEvents,
  saveMessage,
  eventText,
  type ServerEvent,
  importLocal,
  listReferrals,
  patchReferral,
  referralAction,
  toOutreach,
  type ImportResult,
  type ServerAction,
  type ServerReferral,
} from "../referral/serverApi";
import { BACKUP_KEY, exportJson, pendingLocal, toLegacy, type Migrated } from "../referral/migrate";
import type { Result } from "../auth/http";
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
  /** referral outreach from the Referral Request page; everything after "prepared" is what the user confirmed */
  outreach?: Outreach;
  /** set once this browser-only referral record is safely in an account (kept here, hidden from the board) */
  migrated?: Migrated;
  /** present on referral jobs loaded from the signed-in account */
  server?: ServerReferral;
}

const SRV = "srv:";
const serverJob = (r: ServerReferral): Job => ({
  id: SRV + r.id,
  company: r.company,
  role: r.title,
  status: r.job_status,
  date: r.job_date,
  link: r.job_url,
  notes: "",
  updatedAt: r.updated_at,
  outreach: toOutreach(r),
  server: r,
});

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
    if (!Array.isArray(parsed)) return [];
    return (parsed as (Job & { referral?: { askedAt?: unknown; channel?: unknown } })[]).map((j) => {
      if (!j || (!j.outreach && !j.referral)) return j;
      // The first Step A build stored {referral: {askedAt}}: read it as "message prepared", never as sent.
      const { referral, ...rest } = j;
      const outreach = normalize(j.outreach, referral);
      return outreach ? { ...rest, outreach } : rest;
    });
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

/** A referral follow-up that is due: counted from the day the user marked the message as sent. */
function referralDue(j: Job) {
  if (!j.outreach) return null;
  const f = nextFollowUp(j.outreach);
  return f?.due ? f : null;
}

/** The badge text: a referral follow-up, or the usual one. */
function followLabel(j: Job): string {
  const f = referralDue(j);
  return f ? `Referral follow-up ${f.overdue ? "overdue" : "due"} (day ${f.day})` : "Follow up";
}

/** Applied (or interviewing) with no status change for FOLLOW_UP_DAYS+ days, or a referral follow-up due. */
function needsFollowUp(j: Job): boolean {
  if (referralDue(j) !== null) return true;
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
  const { user } = useAuth();

  // ---- Referral jobs saved in the signed-in account (Phase 3.5) ----
  const [remote, setRemote] = useState<ServerReferral[] | null>(null);
  const [sync, setSync] = useState<{ state: "idle" | "loading" | "error"; detail?: string }>({ state: "idle" });
  const [busyIds, setBusyIds] = useState<Set<number>>(() => new Set());
  const [rowErr, setRowErr] = useState<Record<number, string>>({});
  const [online, setOnline] = useState(() => (typeof navigator === "undefined" ? true : navigator.onLine));
  const userId = user?.id ?? null;
  // Older history pages fetched on request, per record (newest 50 come with the record itself).
  const [older, setOlder] = useState<Record<number, { items: ServerEvent[]; next: number | null }>>({});
  const remoteLoaded = useRef(false);

  const refreshRemote = useCallback(async () => {
    if (userId === null) return;
    setSync((s) => ({ state: s.state === "idle" && remoteLoaded.current ? "idle" : "loading" }));
    const r = await listReferrals();
    if (r.ok) {
      remoteLoaded.current = true;
      setRemote(r.data.items);
      setOlder({});
      setSync({ state: "idle" });
    } else {
      setSync({ state: "error", detail: r.status === 401 ? "Your session ended. Sign in again to see your referral jobs." : r.detail });
    }
  }, [userId]);

  // Load after sign-in / account switch; clear the moment nobody (or someone else) is signed in.
  useEffect(() => {
    remoteLoaded.current = false;
    setRemote(null);
    setRowErr({});
    if (userId !== null) void refreshRemote();
  }, [userId, refreshRemote]);

  // Another tab or device may have changed something: re-read when this tab comes back, or the network does.
  useEffect(() => {
    const onFocus = () => document.visibilityState === "visible" && void refreshRemote();
    const on = () => { setOnline(true); void refreshRemote(); };
    const off = () => setOnline(false);
    document.addEventListener("visibilitychange", onFocus);
    window.addEventListener("focus", onFocus);
    window.addEventListener("online", on);
    window.addEventListener("offline", off);
    return () => {
      document.removeEventListener("visibilitychange", onFocus);
      window.removeEventListener("focus", onFocus);
      window.removeEventListener("online", on);
      window.removeEventListener("offline", off);
    };
  }, [refreshRemote]);

  /** One server change for one record: buttons wait meanwhile; the screen changes only after the server says so. */
  async function serverDo(rec: ServerReferral, run: () => Promise<Result<ServerReferral>>): Promise<boolean> {
    if (busyIds.has(rec.id)) return false;
    if (!online) {
      setRowErr((e) => ({ ...e, [rec.id]: "You're offline. Nothing was saved. Try again when you're connected." }));
      return false;
    }
    setBusyIds((b) => new Set(b).add(rec.id));
    setRowErr((e) => ({ ...e, [rec.id]: "" }));
    const r = await run();
    setBusyIds((b) => { const n = new Set(b); n.delete(rec.id); return n; });
    if (r.ok) {
      setRemote((list) => (list ?? []).map((x) => (x.id === rec.id ? r.data : x)));
      setOlder((o) => { const n = { ...o }; delete n[rec.id]; return n; });   // re-page from the new window
      return true;
    }
    const msg =
      r.status === 409 ? r.detail
      : r.status === 401 ? "Your session ended. Sign in again; nothing was saved."
      : r.status === 404 ? "This record was deleted in another tab or device."
      : r.status === 0 ? "Couldn't reach the server. Nothing was saved. Try again."
      : r.detail;
    setRowErr((e) => ({ ...e, [rec.id]: msg }));
    if (r.status === 409 || r.status === 404) void refreshRemote();
    return false;
  }

  async function loadOlder(rec: ServerReferral) {
    const have = older[rec.id];
    const before = have ? have.next : rec.events[0]?.id;
    if (!before) return;
    const r = await listEvents(rec.id, before);
    if (!r.ok) {
      setRowErr((e) => ({ ...e, [rec.id]: r.status === 0 ? "Couldn't reach the server to load older history." : r.detail }));
      return;
    }
    setOlder((o) => ({ ...o, [rec.id]: { items: [...r.data.items, ...(have?.items ?? [])], next: r.data.next_before_id } }));
  }

  function serverAction(rec: ServerReferral, a: OutreachAction) {
    let call: ServerAction | null = null;
    switch (a.kind) {
      case "sent": {
        const tz = deviceZone();
        call = { action: "sent", local_date: dateIn(tz), tz };
        break;
      }
      case "followup_done": call = { action: "followup_done", step: a.day }; break;
      case "reply": call = { action: "reply" }; break;
      case "outcome": call = { action: "outcome", status: a.status }; break;
      case "set_status": call = { action: "set_status", status: a.status, version: rec.version }; break;
      case "event": if (a.type === "copied") call = { action: "copied" }; break;
      case "contact":
        if (a.role.trim() !== rec.contact_role) void serverDo(rec, () => patchReferral(rec.id, { version: rec.version, contact_role: a.role }));
        return;
      default: return;
    }
    if (call) { const c = call; void serverDo(rec, () => referralAction(rec.id, c)); }
  }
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

  // Once per page load: note each referral follow-up that has come due (recorded once per step, never twice).
  const remindedOnLoad = useRef(false);
  useEffect(() => {
    if (remindedOnLoad.current) return;
    remindedOnLoad.current = true;
    setJobs((prev) => {
      let changed = false;
      const next = prev.map((j) => {
        if (!j.outreach) return j;
        const o = apply(j.outreach, { kind: "reminders" });
        if (o === j.outreach) return j;
        changed = true;
        return { ...j, outreach: o };
      });
      return changed ? next : prev;
    });
  }, []);

  // Persist on every change; swallow write errors (e.g. private mode).
  useEffect(() => {
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(jobs));
    } catch {
      // Storage unavailable — keep working in memory for this session.
    }
  }, [jobs]);

  // What the board shows: account referral jobs + everything still kept only in this browser.
  // Browser referral records already moved to an account are hidden (kept in storage for recovery).
  const all = useMemo(() => [...(remote ?? []).map(serverJob), ...jobs.filter((j) => !j.migrated)], [remote, jobs]);
  const counts = useMemo(() => {
    const c = Object.fromEntries(STAGES.map((s) => [s, 0])) as Record<JobStatus, number>;
    for (const j of all) c[j.status] = (c[j.status] ?? 0) + 1;
    return c;
  }, [all]);
  const followUps = all.filter(needsFollowUp).length;
  const outreach = all.filter((j) => j.outreach);
  const rstats = referralStats(outreach.map((j) => j.outreach as Outreach));
  const isClosed = (j: Job) => !!j.link && statusMap[j.link]?.status === "closed";
  const closedCount = all.filter(isClosed).length;
  // Closed postings are only hidden, never deleted.
  const shown = hideClosed ? all.filter((j) => !isClosed(j)) : all;
  const statusProps = (j: Job): OpenProps => ({
    entry: j.link ? statusMap[j.link] : undefined,
    checking: !!j.link && checking.has(j.link),
    onRecheck: () => runCheck([j.link]),
  });
  const active = counts.Applied + counts.Interview;
  // Of everything you've actually applied to, how many reached an interview or offer.
  const applied = all.length - counts.Saved;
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
    const cur = all.find((j) => j.id === id);
    if (cur?.server) {
      if (cur.status === s) return;
      const rec = cur.server;
      void serverDo(rec, () => patchReferral(rec.id, { version: rec.version, job_status: s }));
      return;
    }
    if (cur && cur.status === s) return;
    setJobs((prev) =>
      prev.map((j) =>
        j.id === id
          ? {
              ...j,
              status: s,
              updatedAt: new Date().toISOString(),
              outreach: j.outreach && apply(j.outreach, { kind: "job_status", from: j.status, to: s }),
            }
          : j,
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

  /** One outreach action from the tracker. "Application submitted" also moves a Saved job to Applied. */
  function updateOutreach(id: string, a: OutreachAction) {
    const srv = all.find((j) => j.id === id)?.server;
    if (srv) return serverAction(srv, a);
    setJobs((prev) =>
      prev.map((j) => {
        if (j.id !== id || !j.outreach) return j;
        let o = apply(j.outreach, a);
        if (o === j.outreach) return j;
        const now = new Date().toISOString();
        let status = j.status;
        if (a.kind === "outcome" && a.status === "applied" && j.status === "Saved") {
          o = apply(o, { kind: "job_status", from: "Saved", to: "Applied" });
          status = "Applied";
        }
        o = apply(o, { kind: "reminders" });
        return { ...j, status, updatedAt: now, outreach: o };
      }),
    );
  }

  function deleteJob(id: string) {
    const srv = all.find((j) => j.id === id)?.server;
    if (srv) {
      if (busyIds.has(srv.id)) return;
      setBusyIds((b) => new Set(b).add(srv.id));
      void deleteReferral(srv.id).then((r) => {
        setBusyIds((b) => { const n = new Set(b); n.delete(srv.id); return n; });
        if (r.ok || r.status === 404) setRemote((list) => (list ?? []).filter((x) => x.id !== srv.id));
        else setRowErr((e) => ({ ...e, [srv.id]: r.status === 0 ? "Couldn't reach the server. Nothing was deleted." : r.detail }));
      });
      return;
    }
    setJobs((prev) => prev.filter((j) => j.id !== id));
  }

  const total = all.length;

  /** The referral panel for one job: account records go through the server, browser records stay local. */
  function panelFor(j: Job): ReactNode {
    if (!j.outreach) return null;
    const label = `${j.company} ${j.role}`.trim();
    const rec = j.server;
    if (!rec) return <OutreachPanel outreach={j.outreach} label={label} onAction={(a) => updateOutreach(j.id, a)} />;
    const extra = older[rec.id];
    const outreach = extra
      ? { ...j.outreach, history: [...extra.items.map((e) => ({ at: e.at, type: e.type as never, text: eventText(e) })), ...j.outreach.history] }
      : j.outreach;
    const shownCount = outreach.history.length;
    return (
      <OutreachPanel
        key={rec.id}
        outreach={outreach}
        label={label}
        where="account"
        busy={busyIds.has(rec.id) || !online}
        error={rowErr[rec.id] || (!online ? "You're offline. Changes are paused until you reconnect." : null)}
        onAction={(a) => updateOutreach(j.id, a)}
        server={{
          notes: rec.notes,
          onNotes: (notes) => void serverDo(rec, () => patchReferral(rec.id, { version: rec.version, notes })),
          message: rec.message,
          onDeleteMessage: () => void serverDo(rec, () => deleteMessage(rec.id)),
          historyTotal: rec.events_total,
          job: { company: rec.company, title: rec.title, url: rec.job_url },
          onSaveJob: (v) => serverDo(rec, () => patchReferral(rec.id, { version: rec.version, company: v.company, title: v.title, job_url: v.url })),
          onSaveMessage: (subject, body) => serverDo(rec, () => saveMessage(rec.id, { subject, body, version: rec.version })),
          onCorrectSent: (date) => serverDo(rec, () => referralAction(rec.id, { action: "correct_sent", sent_on: date, version: rec.version })),
          onLoadOlder: () => loadOlder(rec),
          canLoadOlder: shownCount < rec.events_total,
          sentDate: rec.sent_date ?? undefined,
          tz: rec.sent_tz ?? undefined,
          deleteAfter: rec.delete_after,
        }}
      />
    );
  }

  // ---- Moving browser-only referral records into the account ----
  const pending = userId === null ? [] : pendingLocal(jobs);
  const [movedNote, setMovedNote] = useState<number>(0);
  function markMigrated(done: Record<string, Migrated>) {
    setJobs((prev) => prev.map((j) => (done[j.id] ? { ...j, migrated: done[j.id] } : j)));
  }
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
              {followUps} {followUps > 1 ? "applications need" : "application needs"} a follow-up: no update for {FOLLOW_UP_DAYS}+
              days, or a referral follow-up that is due.
            </strong>{" "}
            A short, polite follow-up email often gets a reply.
          </span>
        </p>
      )}
      {userId !== null && sync.state === "error" && (
        <p className="ro-sync is-error" role="alert">
          Couldn’t load the referral jobs saved in your account. {sync.detail}{" "}
          <button type="button" className="tr-textbtn" onClick={() => void refreshRemote()}>Try again</button>
        </p>
      )}
      {userId !== null && sync.state === "loading" && all.length > 0 && (
        <p className="ro-sync" role="status">Loading your referral jobs…</p>
      )}
      {userId !== null && pending.length > 0 && remote !== null && (
        <MigrationPanel
          jobs={pending}
          email={user?.email ?? "your account"}
          userId={userId}
          online={online}
          otherAccountUsedBrowser={jobs.some((j) => j.migrated && j.migrated.userId !== userId)}
          onDone={(done) => { markMigrated(done); setMovedNote((n) => n + Object.keys(done).length); void refreshRemote(); }}
          verify={async (ids) => {
            const r = await listReferrals();
            if (!r.ok) return null;
            setRemote(r.data.items);
            const have = new Set(r.data.items.map((x) => x.id));
            return ids.filter((id) => have.has(id));
          }}
        />
      )}
      {userId !== null && pending.length === 0 && movedNote > 0 && (
        <p className="ro-sync" role="status">
          {movedNote} referral {movedNote === 1 ? "job was" : "jobs were"} moved to your account and checked. A copy is still kept in this browser.
        </p>
      )}
      {outreach.length > 0 && <ReferralActivity stats={rstats} />}

      {/* ---- Board / list ---------------------------------------------- */}
      <div className="tr-bar-head">
        <h2 className="tr-title">
          Your applications <span className="tr-count">{all.length}</span>
        </h2>
        <div className="tr-tools">
          {all.length > 0 && (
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
      {(composeOpen || all.length === 0) && (
      <form id="tr-compose" className="tr-compose" onSubmit={addJob} noValidate>
        <div className="tr-compose-head">
          <h3 className="tr-compose-title">Add an application</h3>
          {all.length > 0 && (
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

      {all.length === 0 && sync.state === "loading" ? (
        <p className="ro-sync" role="status">Loading your referral jobs…</p>
      ) : all.length === 0 ? (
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
                          panel={panelFor(j)}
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
                  <td className="tr-td-role">
                    {j.role || "—"}
                    {panelFor(j)}
                  </td>
                  <td>
                    <StatusSelect job={j} onStatus={changeStatus} />
                    {needsFollowUp(j) && <span className="tr-follow">{followLabel(j)}</span>}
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
  panel,
  onDelete,
  open,
  dragging,
  landed,
  onDragStart,
  onDragEnd,
}: {
  job: Job;
  onStatus: (id: string, s: JobStatus) => void;
  panel: ReactNode;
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
      {job.role && <p className="tr-role">{job.role}</p>}
      <p className="tr-when">
        {job.status === "Saved" ? "Saved" : "Applied"} {ago(since)}
        {follow && (
          <span className="tr-follow">
            <IconClock width={13} height={13} /> {followLabel(job)}
          </span>
        )}
      </p>
      {job.notes && <p className="tr-notes">{job.notes}</p>}
      {panel}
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

/**
 * Old referral records kept only in this browser: offer to move them into the signed-in account.
 * Nothing moves without a click, a copy can be downloaded first, and every record gets its own result.
 * A local record is marked as moved only after the account's list shows it (verified), never before.
 */
function MigrationPanel({
  jobs,
  email,
  userId,
  online,
  otherAccountUsedBrowser,
  onDone,
  verify,
}: {
  jobs: Job[];
  email: string;
  userId: number;
  online: boolean;
  /** this browser already moved records into a DIFFERENT account: these may not be this person's */
  otherAccountUsedBrowser: boolean;
  onDone: (done: Record<string, Migrated>) => void;
  verify: (ids: number[]) => Promise<number[] | null>;
}) {
  const [step, setStep] = useState<"ask" | "confirm" | "moving" | "result">("ask");
  const [progress, setProgress] = useState(0);
  const [results, setResults] = useState<Record<string, ImportResult>>({});
  const [failure, setFailure] = useState<string | null>(null);
  const [moved, setMoved] = useState(0);
  const [mine, setMine] = useState(false);
  const byId = Object.fromEntries(jobs.map((j) => [j.id, j]));

  function download() {
    const text = exportJson(jobs);
    try {
      localStorage.setItem(BACKUP_KEY, text);
    } catch {
      /* the download below is still offered */
    }
    const url = URL.createObjectURL(new Blob([text], { type: "application/json" }));
    const a = document.createElement("a");
    a.href = url;
    a.download = `landed-referral-jobs-${new Date().toISOString().slice(0, 10)}.json`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  async function move(list: Job[]) {
    // Always keep a recovery copy in this browser before uploading anything.
    try {
      localStorage.setItem(BACKUP_KEY, exportJson(jobs));
    } catch {
      /* storage full: the records themselves are still untouched */
    }
    setStep("moving");
    setFailure(null);
    setProgress(0);
    const got: Record<string, ImportResult> = {};
    for (let i = 0; i < list.length; i += 10) {
      const chunk = list.slice(i, i + 10);
      const r = await importLocal(chunk.map(toLegacy));
      if (!r.ok) {
        setFailure(
          r.status === 0
            ? "The connection dropped. Nothing is lost: what wasn't moved is still here. Try again."
            : r.status === 401
              ? "Your session ended. Sign in again, then try again. Nothing is lost."
              : r.detail,
        );
        break;
      }
      for (const x of r.data.results) got[x.client_key] = x;
      setProgress(Math.min(list.length, i + chunk.length));
    }
    // Verify against the account before marking anything as moved.
    const ids = Object.values(got).filter((x) => (x.result === "imported" || x.result === "already_imported") && x.id).map((x) => x.id as number);
    const seen = ids.length ? await verify(ids) : [];
    const done: Record<string, Migrated> = {};
    const at = new Date().toISOString();
    for (const [key, x] of Object.entries(got)) {
      if ((x.result === "imported" || x.result === "already_imported") && x.id && seen?.includes(x.id)) {
        done[key] = { userId, serverId: x.id, at, how: "imported" };
      } else if (x.result === "already_imported" && !x.id) {
        done[key] = { userId, serverId: null, at, how: "deleted_on_server" };
      } else if ((x.result === "imported" || x.result === "already_imported") && seen === null) {
        got[key] = { ...x, result: "error", reason: "Moved, but couldn't be checked yet. Try again to confirm." };
      }
    }
    setResults((prev) => ({ ...prev, ...got }));
    setMoved((m) => m + Object.keys(done).length);
    if (Object.keys(done).length) onDone(done);
    setStep("result");
  }

  const keep = (key: string, serverId: number) =>
    onDone({ [key]: { userId, serverId, at: new Date().toISOString(), how: "kept_account_version" } });

  const open = jobs.filter((j) => !results[j.id] || !["imported", "already_imported"].includes(results[j.id].result));
  const failed = open.filter((j) => results[j.id] && results[j.id].result !== "conflict");
  const conflicts = open.filter((j) => results[j.id]?.result === "conflict");
  const untried = open.filter((j) => !results[j.id]);
  const n = jobs.length;

  return (
    <section className="rm" aria-labelledby="rm-title" aria-live="polite">
      <h2 id="rm-title">
        {n} referral {n === 1 ? "job is" : "jobs are"} saved only in this browser
      </h2>
      {step === "ask" && (
        <>
          <p>
            Move {n === 1 ? "it" : "them"} to the account you’re signed in with (<strong>{email}</strong>) so {n === 1 ? "it shows" : "they show"} on
            any device you sign in to. Nothing is deleted from this browser.
          </p>
          <div className="ro-actions">
            <button type="button" className="ro-btn" onClick={download}>Download a copy first</button>
            <button type="button" className="ro-btn ro-primary" disabled={!online} onClick={() => setStep("confirm")}>
              Move to my account
            </button>
          </div>
          {!online && <p className="rm-note">You’re offline. Moving needs a connection.</p>}
        </>
      )}
      {step === "confirm" && (
        <>
          <p>
            Move <strong>{n}</strong> {n === 1 ? "record" : "records"} to <strong>{email}</strong>? They will belong to this account
            and only this account will see them.
          </p>
          {otherAccountUsedBrowser && (
            <p className="ro-error" role="alert">
              Another account has already moved referral jobs from this browser. These records were saved before accounts
              were used, so Landed can’t tell whose they are. Move them only if they are yours.
            </p>
          )}
          <ul>
            {jobs.slice(0, 20).map((j) => (
              <li key={j.id}>{j.company || "(no company)"}{j.role ? ` – ${j.role}` : ""}</li>
            ))}
            {jobs.length > 20 && <li>…and {jobs.length - 20} more (all are in the download)</li>}
          </ul>
          <label className="rf-savemsg">
            <input type="checkbox" checked={mine} onChange={(e) => setMine(e.target.checked)} />
            These are my records and should go to {email}
          </label>
          <div className="ro-actions">
            <button type="button" className="ro-btn ro-primary" disabled={!online || !mine} onClick={() => void move(jobs)}>
              Yes, move {n} to {email}
            </button>
            <button type="button" className="ro-btn" onClick={() => setStep("ask")}>Cancel</button>
          </div>
        </>
      )}
      {step === "moving" && (
        <p role="status">Moving… {progress} of {n} sent. Keep this page open.</p>
      )}
      {step === "result" && (
        <>
          <p role="status">
            {`Moved and checked: ${moved}. Still in this browser only: ${open.length} (listed below).`}
          </p>
          {failure && <p className="ro-error" role="alert">{failure}</p>}
          {conflicts.length > 0 && (
            <>
              <p>Your account already has a job with the same company and role:</p>
              <ul>
                {conflicts.map((j) => (
                  <li key={j.id}>
                    {j.company} {j.role && `– ${j.role}`}{" "}
                    <button type="button" className="tr-textbtn" onClick={() => keep(j.id, results[j.id].id as number)}>
                      Keep the account’s version
                    </button>{" "}
                    <span className="rm-note">(this browser’s copy stays in the download and in this browser’s storage)</span>
                  </li>
                ))}
              </ul>
            </>
          )}
          {failed.length > 0 && (
            <ul>
              {failed.map((j) => (
                <li key={j.id}>
                  {byId[j.id]?.company || "(no company)"} {j.role && `– ${j.role}`}: {results[j.id]?.reason ?? "Not moved."}
                </li>
              ))}
            </ul>
          )}
          {(failed.length > 0 || untried.length > 0) && (
            <div className="ro-actions">
              <button type="button" className="ro-btn ro-primary" disabled={!online || !mine} onClick={() => void move([...failed, ...untried])}>
                Try again
              </button>
              <button type="button" className="ro-btn" onClick={download}>Download a copy</button>
            </div>
          )}
          <p className="rm-note">Records that can’t be moved stay in this browser and keep working here.</p>
        </>
      )}
    </section>
  );
}
