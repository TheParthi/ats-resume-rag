// "Recommended for you" tab on the Jobs page. Reads the loaded resume, asks the
// backend (POST /jobs/recommend, cached per day) for jobs in three buckets —
// Strong fit / Good fit / Stretch — and shows them with the same card + detail
// drawer as Search. No resume → a friendly prompt and no API call.
import { useEffect, useId, useMemo, useRef, useState, type FormEvent } from "react";
import { useResume } from "../context/ResumeContext";
import { IconBriefcase, IconUpload } from "../components/icons";
import { isNotFound, type JobItem, type RecommendBucket, type RecommendResult } from "../jobsApi";
import { normalizeJob, type Job } from "./filters";
import { BUCKET_FALLBACK } from "./fit";
import { formatExact, formatWhen, shortAgo } from "./freshness";
import JobCard from "./JobCard";
import { LEVELS } from "./filters";
import PlatformLinks from "./PlatformLinks";
import type { PlatformContext } from "./platforms";
import { getRecommendations, peekRecommendations, textKey } from "./recommendStore";
import { useNow } from "./useNow";
import "./recommend.css";

const SECTIONS: { key: RecommendBucket; title: string; meaning: string }[] = [
  { key: "strong", title: "Strong fit", meaning: "You already have most of the required skills." },
  { key: "good", title: "Good fit", meaning: "Close a few gaps." },
  { key: "stretch", title: "Stretch", meaning: "Worth it if you're upskilling." },
];

/** Cards shown per section before "Show all N". */
const COLLAPSED = 6;
const MAX_SKILL_CHIPS = 8;

/** Cities offered in the "Refine location" box (free text is allowed too). */
const CITY_HINTS = [
  "Remote",
  "Bengaluru",
  "Chennai",
  "Hyderabad",
  "Pune",
  "Mumbai",
  "Delhi NCR",
  "Noida",
  "Gurugram",
  "Kolkata",
  "Ahmedabad",
  "Coimbatore",
  "Kochi",
];

type LoadState =
  | { status: "loading" }
  | { status: "done"; data: RecommendResult }
  | { status: "error"; message: string }
  | { status: "unavailable" };

function friendlyError(e: unknown): string {
  if (e instanceof TypeError) {
    return "Couldn't reach the job server. Make sure the backend is running, then try again.";
  }
  return e instanceof Error ? e.message : String(e);
}

function toState(e: unknown): LoadState {
  return isNotFound(e) ? { status: "unavailable" } : { status: "error", message: friendlyError(e) };
}

export interface RecommendedProps {
  /** Tracker links already saved (Apply/Save state on the cards) */
  saved: Set<string>;
  onSave: (job: JobItem) => void;
  onOpen: (job: JobItem) => void;
  /** Switch the page to the Search tab */
  onGoSearch: () => void;
  inResume: ((tech: string) => boolean) | null;
}

export default function Recommended(props: RecommendedProps) {
  const { resume } = useResume();
  const [location, setLocation] = useState<string | null>(null);
  const text = resume?.text?.trim() ? resume.text : null;

  if (!text) return <NoResume />;
  // Keyed by resume + location: a new resume or city starts a fresh load
  // (state resets) and the effect inside runs exactly once for it.
  return (
    <RecommendedFor
      key={`${textKey(text)}|${location ?? ""}`}
      text={text}
      location={location}
      onLocation={setLocation}
      {...props}
    />
  );
}

function RecommendedFor({
  text,
  location,
  onLocation,
  saved,
  onSave,
  onOpen,
  onGoSearch,
  inResume,
}: RecommendedProps & {
  text: string;
  location: string | null;
  onLocation: (loc: string | null) => void;
}) {
  const [state, setState] = useState<LoadState>(() => {
    const cached = peekRecommendations(text, location);
    return cached ? { status: "done", data: cached } : { status: "loading" };
  });
  const [refreshing, setRefreshing] = useState(false);
  const [expanded, setExpanded] = useState<Record<RecommendBucket, boolean>>({
    strong: false,
    good: false,
    stretch: false,
  });
  const reqId = useRef(0);
  const now = useNow(60_000);

  // Load once per (resume, location) — this component is keyed by both. The
  // store de-duplicates, so StrictMode's double effect still sends one request.
  useEffect(() => {
    let alive = true;
    const id = ++reqId.current;
    getRecommendations(text, location, false)
      .then((data) => {
        if (alive && id === reqId.current) setState({ status: "done", data });
      })
      .catch((e: unknown) => {
        if (alive && id === reqId.current) setState(toState(e));
      });
    return () => {
      alive = false;
    };
  }, [text, location]);

  /** Retry after an error, or "Refresh now" (refresh=true rebuilds on the server). */
  function reload(refresh: boolean) {
    const id = ++reqId.current;
    setRefreshing(true);
    if (state.status !== "done") setState({ status: "loading" });
    getRecommendations(text, location, refresh)
      .then((data) => {
        if (id === reqId.current) setState({ status: "done", data });
      })
      .catch((e: unknown) => {
        if (id === reqId.current) setState(toState(e));
      })
      .finally(() => {
        if (id === reqId.current) setRefreshing(false);
      });
  }

  const data = state.status === "done" ? state.data : null;
  const buckets = useMemo(() => {
    const out: Record<RecommendBucket, Job[]> = { strong: [], good: [], stretch: [] };
    if (data) for (const s of SECTIONS) out[s.key] = data.buckets[s.key].map((j) => normalizeJob(j));
    return out;
  }, [data]);

  if (state.status === "loading") return <Loading />;

  if (state.status === "unavailable") {
    return (
      <div className="jb-none">
        <IconBriefcase width={22} height={22} />
        <div>
          <strong>Recommendations aren't available on this server yet.</strong>
          <p>You can still search live job boards yourself.</p>
          <button type="button" className="jf-show jf-show-inline" onClick={onGoSearch}>
            Go to Search jobs
          </button>
        </div>
      </div>
    );
  }

  if (state.status === "error") {
    return (
      <div className="banner error jr-error" role="alert">
        <span>⚠ {state.message}</span>
        <button type="button" className="btn jr-retry" onClick={() => reload(false)}>
          Retry
        </button>
      </div>
    );
  }

  const res = state.data;
  const total = SECTIONS.reduce((n, s) => n + buckets[s.key].length, 0);
  const updated = shortAgo(res.generated_at, now);
  const next = formatWhen(res.next_refresh_at);

  return (
    <section className="jr-wrap" aria-busy={refreshing}>
      {!res.ok && (
        <div className="banner error jr-error" role="alert">
          <span>⚠ {res.error || "Couldn't build recommendations right now."}</span>
          <button type="button" className="btn jr-retry" onClick={() => reload(false)} disabled={refreshing}>
            Retry
          </button>
        </div>
      )}

      <ProfileStrip
        res={res}
        location={location}
        onLocation={onLocation}
        disabled={refreshing}
      />

      <div className="jr-freshline">
        <p className="jr-fresh-text">
          {updated && (
            <span title={formatExact(res.generated_at) ?? undefined}>Updated {updated}</span>
          )}
          {updated && " · "}
          refreshes daily
          {next && <> (next: {next})</>}
          {res.cached && <span className="jb-cached jr-cached">cached</span>}
        </p>
        <button
          type="button"
          className="btn jr-refresh"
          onClick={() => reload(true)}
          disabled={refreshing}
        >
          {refreshing ? (
            <>
              <span className="jb-spinner" aria-hidden="true" /> Refreshing…
            </>
          ) : (
            "↻ Refresh now"
          )}
        </button>
      </div>

      <p className="jb-sr" role="status">
        {refreshing
          ? "Refreshing recommendations…"
          : `${total} recommended ${total === 1 ? "job" : "jobs"} loaded.`}
      </p>

      {res.note && <div className="callout jr-note">{res.note}</div>}

      {total === 0 ? (
        <div className="jb-none">
          <IconBriefcase width={22} height={22} />
          <div>
            <strong>No recommendations yet{location ? ` for ${location}` : ""}.</strong>
            <p>
              We couldn't find open postings that fit your resume right now
              {location ? " — try another city or clear the location" : ""}. Search live job boards
              yourself, or check back after the next daily refresh.
            </p>
            <button type="button" className="jf-show jf-show-inline" onClick={onGoSearch}>
              Go to Search jobs
            </button>
          </div>
        </div>
      ) : (
        SECTIONS.map((s) => {
          const list = buckets[s.key];
          if (list.length === 0) return null;
          const open = expanded[s.key];
          const shown = open ? list : list.slice(0, COLLAPSED);
          const count = Math.max(res.counts[s.key], list.length);
          return (
            <section key={s.key} className={`jr-bucket ${s.key}`} aria-labelledby={`jr-h-${s.key}`}>
              <header className="jr-bucket-head">
                <h2 id={`jr-h-${s.key}`} className="jr-bucket-title">
                  <span className={`jr-bucket-dot ${s.key}`} aria-hidden="true" />
                  {s.title}
                  <span className="jr-bucket-count">{count}</span>
                </h2>
                <p className="jr-bucket-meaning">{s.meaning}</p>
              </header>
              <div className="jb-grid">
                {shown.map((job) => (
                  <JobCard
                    key={job.id}
                    job={job}
                    inResume={inResume}
                    saved={saved.has(job.url)}
                    onSave={() => onSave(job)}
                    onOpen={() => onOpen(job)}
                    showFit
                    fitFallback={BUCKET_FALLBACK[s.key]}
                    showSkills
                  />
                ))}
              </div>
              {list.length > COLLAPSED && (
                <button
                  type="button"
                  className="jr-showall"
                  aria-expanded={open}
                  onClick={() => setExpanded((prev) => ({ ...prev, [s.key]: !prev[s.key] }))}
                >
                  {open ? "Show fewer" : `Show all ${list.length}`}
                </button>
              )}
            </section>
          );
        })
      )}

      {res.profile && <MoreOnPlatforms profile={res.profile} location={location} />}

      {res.searched.length > 0 && (
        <p className="jr-searched">
          <span className="jr-searched-label">Searched:</span> {res.searched.join(" · ")}
        </p>
      )}
    </section>
  );
}

const TECH_TITLE_RE =
  /\b(developer|engineer|software|programmer|devops|sre|data|analyst|python|java|javascript|typescript|react|node|frontend|backend|full ?stack|cloud|aws|azure|ml|ai|security|qa|tester|android|ios|flutter|golang|rust|sql)\b/i;

/** Map the backend's free-text level ("fresher", "Entry level", "Senior"…) to one of LEVELS. */
function levelFor(level: string | null): string[] {
  if (!level) return [];
  const l = level.trim().toLowerCase();
  const exact = LEVELS.find((x) => x.toLowerCase() === l);
  if (exact) return [exact];
  if (/intern/.test(l)) return ["Internship"];
  if (/fresh|entry|graduate|0\s*(-|to)?\s*1|beginner/.test(l)) return ["Fresher"];
  if (/junior/.test(l)) return ["Junior"];
  if (/senior|sr\b/.test(l)) return ["Senior"];
  if (/lead|principal|manager/.test(l)) return ["Lead"];
  if (/mid|intermediate/.test(l)) return ["Mid"];
  return [];
}

/** "More jobs for you on" — Naukri, LinkedIn, Internshala… pre-filled from the resume profile. */
function MoreOnPlatforms({
  profile,
  location,
}: {
  profile: NonNullable<RecommendResult["profile"]>;
  location: string | null;
}) {
  const titles = profile.titles.slice(0, 3);
  const [pick, setPick] = useState(0);
  const title = titles[Math.min(pick, titles.length - 1)] ?? profile.skills[0] ?? "";
  if (!title) return null;
  const city = (location ?? profile.location ?? "").split(",")[0].trim();
  const remote = /^remote$/i.test(city);
  const ctx: PlatformContext = {
    keywords: title,
    city: city && !remote ? city : null,
    country: null,
    levels: levelFor(profile.level),
    modes: remote ? ["Remote"] : [],
    jobTypes: [],
    tech: TECH_TITLE_RE.test(title),
  };
  return (
    <section className="jr-more" aria-labelledby="jr-more-h">
      <h2 id="jr-more-h" className="jr-more-title">More jobs for you on</h2>
      {titles.length > 1 && (
        <div className="seg jr-more-titles" role="group" aria-label="Role to search for">
          {titles.map((t, i) => (
            <button key={t} type="button" className={i === pick ? "on" : ""} aria-pressed={i === pick}
              onClick={() => setPick(i)}>
              {t}
            </button>
          ))}
        </div>
      )}
      <PlatformLinks ctx={ctx} label={`“${title}”`} />
    </section>
  );
}

function ProfileStrip({
  res,
  location,
  onLocation,
  disabled,
}: {
  res: RecommendResult;
  location: string | null;
  onLocation: (loc: string | null) => void;
  disabled: boolean;
}) {
  const p = res.profile;
  const [draft, setDraft] = useState(location ?? p?.location ?? "");
  const inputId = useId();
  const listId = useId();

  function submit(e: FormEvent) {
    e.preventDefault();
    const next = draft.trim() || null;
    if ((next ?? "").toLowerCase() !== (location ?? "").toLowerCase()) onLocation(next);
  }

  const skills = p ? p.skills.slice(0, MAX_SKILL_CHIPS) : [];
  const hasProfile = !!p && (p.titles.length > 0 || skills.length > 0 || !!p.level || !!p.location);

  return (
    <div className="jr-profile">
      {hasProfile && p && (
        <div className="jr-profile-chips">
          <span className="jr-profile-label">Based on your resume:</span>
          {p.titles.map((t) => (
            <span key={`t-${t}`} className="jb-chip jr-chip-title">{t}</span>
          ))}
          {skills.map((s) => (
            <span key={`s-${s}`} className="jb-chip">{s}</span>
          ))}
          {p.level && <span className="jb-chip jr-chip-meta">{p.level}</span>}
          {p.location && <span className="jb-chip jr-chip-meta">📍 {p.location}</span>}
        </div>
      )}
      <form className="jr-loc" onSubmit={submit}>
        <label htmlFor={inputId} className="jr-loc-label">Refine location</label>
        <input
          id={inputId}
          className="jr-loc-input"
          type="text"
          list={listId}
          placeholder="City, e.g. Chennai"
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          disabled={disabled}
          autoComplete="off"
        />
        <datalist id={listId}>
          {CITY_HINTS.map((c) => (
            <option key={c} value={c} />
          ))}
        </datalist>
        <button type="submit" className="btn jr-loc-go" disabled={disabled}>
          Apply
        </button>
        {location && (
          <button type="button" className="jr-loc-clear" onClick={() => onLocation(null)} disabled={disabled}>
            Use resume location
          </button>
        )}
      </form>
    </div>
  );
}

function NoResume() {
  return (
    <div className="jr-noresume">
      <span className="jr-noresume-ico" aria-hidden="true">
        <IconUpload width={22} height={22} />
      </span>
      <div>
        <h2 className="jr-noresume-title">Jobs picked for you, every day</h2>
        <p>
          Upload your resume (header button) and we'll recommend jobs that fit you — refreshed daily.
        </p>
        <p className="jr-noresume-hint">
          Use <strong>Upload resume</strong> at the top right — PDF, DOCX or TXT. We don't keep
          the file; an AI service (Groq) reads its text to match jobs.
        </p>
      </div>
    </div>
  );
}

function Loading() {
  return (
    <section className="jb-results" aria-busy="true">
      <p className="jb-status" role="status">
        <span className="jb-spinner" aria-hidden="true" />
        Reading your resume and searching live job boards…
      </p>
      <p className="jb-status-note">The first search of the day can take up to a minute. It's much faster after that.</p>
      <div className="jr-profile jr-profile-skel" aria-hidden="true">
        <div className="jb-bone w60" />
      </div>
      <div className="jb-grid">
        {Array.from({ length: 4 }, (_, i) => (
          <div className="jb-card jb-skel" key={i} aria-hidden="true">
            <div className="jb-bone w60 h16" />
            <div className="jb-bone w35" />
            <div className="jb-bone w80" />
            <div className="jb-bone w95" />
            <div className="jb-bone w50" />
          </div>
        ))}
      </div>
    </section>
  );
}
