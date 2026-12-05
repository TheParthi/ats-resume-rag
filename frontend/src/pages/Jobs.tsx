import {
  useEffect,
  useEffectEvent,
  useId,
  useMemo,
  useRef,
  useState,
  type FormEvent,
  type KeyboardEvent,
} from "react";
import { useSearchParams } from "react-router-dom";
import Pager from "../components/Pager";
import { usePaged } from "../components/usePaged";
import { useResume } from "../context/ResumeContext";
import { IconSearch, IconBriefcase, IconCheck, IconArrow, IconSparkle } from "../components/icons";
import {
  IconBookmark,
  IconClock,
  IconClose,
  IconFilter,
  IconPin,
} from "../components/jobs/extraIcons";
import JobListing from "../components/jobs/JobListing";
import { searchJobs, type JobItem, type JobSearchResult } from "../jobsApi";
import {
  getSuggestions,
  highlightParts,
  pushRecent,
  readRecent,
  type Suggestion,
  type SuggestionKind,
} from "../jobs/suggest";
import JobDetail from "../jobs/JobDetail";
import Recommended from "../jobs/Recommended";
import { LiveUpdated } from "../jobs/JobBits";
import { fitRank } from "../jobs/fit";
import { postedMs } from "../jobs/freshness";
import {
  DEFAULT_ELIGIBLE,
  EMPTY_FILTERS,
  FACET_LABEL,
  LEVELS,
  MULTI_FACETS,
  NOT_SPECIFIED,
  POSTED_OPTIONS,
  TECH_FIELDS,
  TOGGLES,
  activeCount,
  applyFilters,
  filtersFromParams,
  filtersKey,
  filtersToParams,
  isDefaultEligible,
  isSelected,
  normalizeJob,
  regionHiddenCount,
  toggleValue,
  type Filters,
  type Job,
} from "../jobs/filters";
import { FilterDrawer, FilterPanel } from "../jobs/FilterPanel";
import Insights from "../jobs/Insights";
import PlatformLinks from "../jobs/PlatformLinks";
import type { PlatformContext } from "../jobs/platforms";
import {
  MAX_SAVED,
  mergeSeen,
  newId,
  readSaved,
  sameQuery,
  writeSaved,
  type SavedSearch,
} from "../jobs/savedSearches";
import "./jobs.css";

const KIND_LABEL: Record<SuggestionKind, string> = {
  recent: "Recent",
  title: "Role",
  skill: "Skill",
  location: "Location",
  live: "From results",
};

const EXAMPLES = [
  "Remote React developer",
  "Data analyst SQL fresher",
  "Python backend developer Chennai",
  "UI/UX designer remote",
  "DevOps AWS engineer",
];

const SOURCES_LABEL =
  "Remotive, Arbeitnow, Jobicy, RemoteOK, Himalayas, The Muse and HN Who's Hiring";

/** How many jobs we ask the backend for (filters then work on these). */
const SEARCH_LIMIT = 200;
/** Jobs drawn at a time. */
const PAGE_SIZE = 20;

// Same key + shape as the Tracker page, so saved jobs show up there.
const TRACKER_KEY = "resume-ai:jobs";
interface TrackerJob {
  id: string;
  company: string;
  role: string;
  status: "Saved";
  date: string;
  link: string;
  notes: string;
  updatedAt: string;
}

type SortKey = "fit" | "match" | "newest" | "relevance";
const SORT_KEYS: readonly SortKey[] = ["fit", "match", "newest", "relevance"];

type Tab = "search" | "recommended";

/** Keyword hint for "is this a tech search?" when the backend sends no field. */
const TECH_RE =
  /\b(developer|engineer|software|programmer|devops|sre|data|analyst|python|java|javascript|typescript|react|node|frontend|backend|full ?stack|cloud|aws|azure|ml|ai|security|qa|tester|android|ios|flutter|golang|rust|sql)\b/i;

const todayStr = () => new Date().toISOString().slice(0, 10);

function readTracker(): unknown[] {
  try {
    const raw = localStorage.getItem(TRACKER_KEY);
    if (!raw) return [];
    const parsed: unknown = JSON.parse(raw);
    return Array.isArray(parsed) ? parsed : [];
  } catch {
    return [];
  }
}

function trackerLinks(): Set<string> {
  const links = new Set<string>();
  for (const j of readTracker()) {
    if (j && typeof j === "object" && "link" in j && typeof j.link === "string") {
      links.add(j.link);
    }
  }
  return links;
}

function friendlyError(e: unknown): string {
  // fetch() throws a TypeError when the server can't be reached at all.
  if (e instanceof TypeError) {
    return "Couldn't reach the job search server. Make sure the backend is running, then try again.";
  }
  return e instanceof Error ? e.message : String(e);
}

/** Case-insensitive "is this technology in the resume?" (word-bounded for short names like Go or R). */
function resumeMatcher(text: string | null | undefined): ((tech: string) => boolean) | null {
  if (!text) return null;
  const hay = text.toLowerCase();
  return (tech: string) => {
    const k = tech.trim().toLowerCase();
    if (!k) return false;
    if (k.length <= 3) {
      const esc = k.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
      return new RegExp(`(^|[^a-z0-9])${esc}($|[^a-z0-9])`).test(hay);
    }
    return hay.includes(k);
  };
}

/** Identity of a search: query text + filters (sort is not part of it). */
function searchKey(q: string, f: Filters): string {
  return `${q.trim().toLowerCase()}\n${filtersKey(f)}`;
}
const savedFilters = (s: SavedSearch) => filtersFromParams(new URLSearchParams(s.filters));
const savedKey = (s: SavedSearch) => searchKey(s.q, savedFilters(s));

/** Short human summary of a filter set, e.g. "Chennai · Fresher +2". */
function filterSummary(f: Filters): string {
  const parts: string[] = [];
  if (!isDefaultEligible(f)) parts.push(eligibleLabel(f));
  for (const facet of MULTI_FACETS) if (facet !== "eligible") parts.push(...f[facet]);
  const posted = POSTED_OPTIONS.find((o) => o.key === f.posted);
  if (posted && posted.key !== "any") parts.push(posted.label);
  for (const t of TOGGLES) if (f[t]) parts.push(FACET_LABEL[t]);
  if (parts.length === 0) return "";
  return parts.slice(0, 2).join(" · ") + (parts.length > 2 ? ` +${parts.length - 2}` : "");
}

/** "Who can apply" as one chip label, e.g. "All" or "Open to India". */
function eligibleLabel(f: Filters): string {
  return f.eligible.length === 0 || f.eligible.length === 3 ? "Anyone (incl. region-restricted)" : f.eligible.join(" + ");
}

interface ActiveChip {
  key: string;
  facet: string;
  label: string;
  remove: (f: Filters) => Filters;
}

function activeChips(f: Filters): ActiveChip[] {
  const out: ActiveChip[] = [];
  // "Who can apply" has a non-empty default: one chip, only when changed; removing it restores the default.
  if (!isDefaultEligible(f)) {
    out.push({
      key: "eligible",
      facet: FACET_LABEL.eligible,
      label: eligibleLabel(f),
      remove: (cur) => ({ ...cur, eligible: [...DEFAULT_ELIGIBLE] }),
    });
  }
  for (const facet of MULTI_FACETS) {
    if (facet === "eligible") continue;
    for (const v of f[facet]) {
      out.push({
        key: `${facet}:${v}`,
        facet: FACET_LABEL[facet],
        label: v,
        remove: (cur) => toggleValue(cur, facet, v),
      });
    }
  }
  if (f.posted !== "any") {
    out.push({
      key: "posted",
      facet: FACET_LABEL.posted,
      label: POSTED_OPTIONS.find((o) => o.key === f.posted)?.label ?? f.posted,
      remove: (cur) => ({ ...cur, posted: "any" }),
    });
  }
  for (const t of TOGGLES) {
    if (f[t]) {
      out.push({ key: t, facet: "", label: FACET_LABEL[t], remove: (cur) => ({ ...cur, [t]: false }) });
    }
  }
  return out;
}

export default function Jobs() {
  const { resume } = useResume();
  const [searchParams, setSearchParams] = useSearchParams();
  const urlQ = (searchParams.get("q") ?? "").trim();
  const filters = useMemo(() => filtersFromParams(searchParams), [searchParams]);
  const rawSort = searchParams.get("sort");
  const urlSort = SORT_KEYS.find((k) => k === rawSort) ?? null;
  const tab: Tab = searchParams.get("tab") === "recommended" ? "recommended" : "search";

  const [query, setQuery] = useState(urlQ);
  const [remoteOnly, setRemoteOnly] = useState(false);
  const [rankByResume, setRankByResume] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  /** "Save to tracker" failure — shown on both tabs. */
  const [saveError, setSaveError] = useState<string | null>(null);
  const [result, setResult] = useState<JobSearchResult | null>(null);
  /** `result.jobs`, normalised once when the search returns. */
  const [jobs, setJobs] = useState<Job[]>([]);
  /** The query text `result` belongs to. */
  const [resultQ, setResultQ] = useState("");
  const [lastQuery, setLastQuery] = useState("");
  const [saved, setSaved] = useState<Set<string>>(() => trackerLinks());
  /** Slower job sites: still loading, or ready to be added to the list. */
  const [extra, setExtra] = useState<"loading" | { res: JobSearchResult; added: number } | null>(null);
  const requestId = useRef(0);
  const listTop = useRef<HTMLDivElement>(null);
  /** Query of the search in flight / last run (guards the URL → search effect). */
  const searchedRef = useRef("");
  const boxRef = useRef<HTMLTextAreaElement>(null);
  // Suggestions dropdown (combobox) state
  const [recent, setRecent] = useState<string[]>(() => readRecent());
  const [typed, setTyped] = useState(""); // `query`, debounced by 80ms
  const [suggestOpen, setSuggestOpen] = useState(false);
  const [active, setActive] = useState(-1); // highlighted option, -1 = none
  const listId = useId();
  // Job whose detail drawer is open
  const [openJob, setOpenJob] = useState<JobItem | null>(null);
  // Filters drawer (narrow screens)
  const [drawerOpen, setDrawerOpen] = useState(false);
  // Saved searches
  const [savedSearches, setSavedSearches] = useState<SavedSearch[]>(() => readSaved());

  // Auto-grow the prompt box (2 rows minimum, capped by CSS max-height).
  useEffect(() => {
    const el = boxRef.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${el.scrollHeight}px`;
  }, [query]);

  // Debounce what the suggestions are computed from.
  useEffect(() => {
    const t = setTimeout(() => setTyped(query), 80);
    return () => clearTimeout(t);
  }, [query]);

  // The drawer is only for narrow screens — close it if the window widens.
  useEffect(() => {
    if (!drawerOpen) return;
    const mq = window.matchMedia("(min-width: 1100px)");
    const onChange = () => {
      if (mq.matches) setDrawerOpen(false);
    };
    onChange();
    mq.addEventListener("change", onChange);
    return () => mq.removeEventListener("change", onChange);
  }, [drawerOpen]);

  const liveTitles = useMemo(() => {
    if (!result) return [];
    const seen = new Set<string>();
    const out: string[] = [];
    for (const j of result.jobs) {
      const key = j.title.trim().toLowerCase();
      if (key && !seen.has(key)) {
        seen.add(key);
        out.push(j.title.trim());
      }
    }
    return out.slice(0, 40);
  }, [result]);

  const suggestions = useMemo(
    () => getSuggestions(typed, recent, liveTitles),
    [typed, recent, liveTitles],
  );
  const showSuggest = suggestOpen && suggestions.length > 0;
  const activeIdx = active < suggestions.length ? active : -1;
  const optionId = (i: number) => `${listId}-opt-${i}`;

  function showResult(res: JobSearchResult) {
    const now = new Date();
    setResult(res);
    setJobs(res.jobs.map((j) => normalizeJob(j, now)));
    setExtra(null);
  }

  // The first answer comes in seconds; slower sites (Google Jobs…) follow. New jobs wait
  // behind a button so the list never jumps while someone is reading it.
  async function addSlowSources(
    id: number, text: string, resumeText: string | null, remote: boolean, first: JobSearchResult,
  ) {
    setExtra("loading");
    try {
      const res = await searchJobs(text, resumeText, remote, SEARCH_LIMIT);
      if (id !== requestId.current) return;
      const known = new Set(first.jobs.map((j) => j.id));
      const added = res.jobs.filter((j) => !known.has(j.id)).length;
      if (first.jobs.length < PAGE_SIZE) showResult(res); // too few to be reading yet
      else setExtra(added > 0 ? { res, added } : null);
    } catch {
      if (id === requestId.current) setExtra(null); // the first results are still fine
    }
  }

  async function run(q: string, opts: { remote?: boolean; rank?: boolean; fromUrl?: boolean } = {}) {
    const text = q.trim();
    if (!text) return;
    const remote = opts.remote ?? remoteOnly;
    const rank = opts.rank ?? rankByResume;
    const id = ++requestId.current;
    searchedRef.current = text;
    // A new search adds a history entry (filters + sort are kept).
    if (!opts.fromUrl && (searchParams.get("q") ?? "").trim() !== text) {
      setSearchParams((prev) => {
        const sp = new URLSearchParams(prev);
        sp.set("q", text);
        return sp;
      });
    }
    setSuggestOpen(false);
    setActive(-1);
    setDrawerOpen(false);
    setError(null);
    setExtra(null);
    setBusy(true);
    setLastQuery(text);
    try {
      const resumeText = rank && resume ? resume.text : null;
      const res = await searchJobs(text, resumeText, remote, SEARCH_LIMIT, true);
      if (id !== requestId.current) return; // a newer search replaced this one
      showResult(res);
      setResultQ(text);
      setSaved(trackerLinks());
      setRecent(pushRecent(text));
      if (res.partial) addSlowSources(id, text, resumeText, remote, res);
    } catch (e) {
      if (id !== requestId.current) return;
      setResult(null);
      setJobs([]);
      setResultQ("");
      setError(friendlyError(e));
    } finally {
      if (id === requestId.current) setBusy(false);
    }
  }

  // URL → search: on first load with ?q=, and on back/forward to another q.
  // An Effect Event so it always sees the latest state but only fires on q.
  const syncFromUrl = useEffectEvent((q: string) => {
    if (q) {
      if (q !== searchedRef.current) {
        setQuery(q);
        run(q, { fromUrl: true });
      }
    } else if (searchedRef.current) {
      // Navigated back to a bare /jobs — show the start screen again.
      searchedRef.current = "";
      requestId.current++;
      setBusy(false);
      setResult(null);
      setExtra(null);
      setJobs([]);
      setResultQ("");
      setError(null);
      setQuery("");
    }
  });
  useEffect(() => {
    syncFromUrl(urlQ);
  }, [urlQ]);

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    run(query);
  }

  function pickSuggestion(s: Suggestion) {
    setQuery(s.text);
    run(s.text);
  }

  function onKeyDown(e: KeyboardEvent<HTMLTextAreaElement>) {
    if (e.nativeEvent.isComposing) return;
    const n = suggestions.length;
    if (e.key === "ArrowDown" && n > 0) {
      e.preventDefault();
      if (!showSuggest) {
        setSuggestOpen(true);
        setActive(0);
      } else {
        setActive(activeIdx + 1 >= n ? -1 : activeIdx + 1);
      }
    } else if (e.key === "ArrowUp" && showSuggest) {
      e.preventDefault();
      setActive(activeIdx - 1 < -1 ? n - 1 : activeIdx - 1);
    } else if (e.key === "Escape" && showSuggest) {
      e.preventDefault();
      setSuggestOpen(false);
      setActive(-1);
    } else if (e.key === "Tab") {
      setSuggestOpen(false);
      setActive(-1);
    } else if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      if (showSuggest && activeIdx >= 0) pickSuggestion(suggestions[activeIdx]);
      else run(query);
    }
  }

  function pickExample(text: string) {
    setQuery(text);
    run(text);
  }

  function toggleRemote(v: boolean) {
    setRemoteOnly(v);
    if (lastQuery) run(lastQuery, { remote: v });
  }

  function toggleRank(v: boolean) {
    setRankByResume(v);
    if (lastQuery) run(lastQuery, { rank: v });
  }

  // Filter / sort changes replace the URL entry (no history spam).
  function updateFilters(next: Filters) {
    setSearchParams((prev) => filtersToParams(next, prev), { replace: true });
  }
  function clearAll() {
    updateFilters(EMPTY_FILTERS);
  }
  // Search / Recommended switch: a navigation (back button returns), other params kept.
  function setTab(t: Tab) {
    if (t === tab) return;
    setSearchParams((prev) => {
      const sp = new URLSearchParams(prev);
      if (t === "recommended") sp.set("tab", "recommended");
      else sp.delete("tab");
      return sp;
    });
  }

  function setSort(k: SortKey) {
    setSearchParams(
      (prev) => {
        const sp = new URLSearchParams(prev);
        sp.set("sort", k);
        return sp;
      },
      { replace: true },
    );
  }

  function saveToTracker(job: JobItem) {
    try {
      const list = readTracker();
      const exists = list.some(
        (j) => !!j && typeof j === "object" && "link" in j && j.link === job.url,
      );
      if (!exists) {
        const entry: TrackerJob = {
          id: typeof crypto.randomUUID === "function" ? crypto.randomUUID() : String(Date.now()),
          company: job.company,
          role: job.title,
          status: "Saved",
          date: todayStr(),
          link: job.url,
          notes: `via ${job.source}`,
          updatedAt: new Date().toISOString(),
        };
        localStorage.setItem(TRACKER_KEY, JSON.stringify([...list, entry]));
      }
      setSaved((prev) => new Set(prev).add(job.url));
    } catch {
      setSaveError("Couldn't save to the tracker — browser storage is unavailable.");
    }
  }

  // ---- Derived data -------------------------------------------------------------
  const filtered = useMemo(() => applyFilters(jobs, filters), [jobs, filters]);
  const nActive = activeCount(filters);
  const regionHidden = useMemo(() => regionHiddenCount(jobs, filters), [jobs, filters]);
  const regionShown = isSelected(filters, "eligible", "Region-restricted")
    ? filtered.filter((j) => j.india_eligibility === "Region-restricted").length
    : 0;
  const hasMatch = jobs.some((j) => j.match != null);
  // Fit labels only come back when the resume was sent with the search.
  const hasFit = !!resume && jobs.some((j) => j.fit_label != null);
  const defaultSort: SortKey = hasFit ? "fit" : hasMatch ? "match" : "relevance";
  const sort: SortKey =
    (urlSort === "match" && !hasMatch) || (urlSort === "fit" && !hasFit) ? defaultSort : (urlSort ?? defaultSort);

  const visible = useMemo(() => {
    const list = [...filtered];
    if (sort === "fit") {
      list.sort(
        (a, b) =>
          fitRank(b.fit_label) - fitRank(a.fit_label) || (b.match ?? -1) - (a.match ?? -1),
      );
    } else if (sort === "match") {
      list.sort((a, b) => (b.match ?? -1) - (a.match ?? -1));
    } else if (sort === "newest") {
      list.sort(
        (a, b) => (postedMs(b.posted_at, b.posted) ?? -1) - (postedMs(a.posted_at, a.posted) ?? -1),
      );
    } // "relevance" = the server's order (jobs in the searched city first)
    return list;
  }, [filtered, sort]);
  const paged = usePaged(visible, PAGE_SIZE, `${resultQ}|${sort}|${searchParams}`);

  const hasResumeText = resume?.text;
  const inResume = useMemo(() => resumeMatcher(hasResumeText), [hasResumeText]);

  // ---- Saved searches -----------------------------------------------------------
  const currentKey = searchKey(urlQ, filters);
  const resultIsCurrent = !!result && !busy && sameQuery(resultQ, urlQ);
  const activeSaved = savedSearches.find((s) => savedKey(s) === currentKey) ?? null;

  // "N new" per saved search. `savedSearches` is the snapshot read when the page
  // opened, so "new" means "not seen before this visit". For searches whose
  // query matches the loaded results we count live; others show the count
  // stored at their last check.
  const newBySaved = useMemo(() => {
    const out = new Map<string, Set<string> | null>();
    const live = !!result && !busy && !!resultQ;
    for (const s of savedSearches) {
      if (!live || !sameQuery(s.q, resultQ)) {
        out.set(s.id, null);
        continue;
      }
      const seen = new Set(s.seen);
      out.set(s.id, new Set(applyFilters(jobs, savedFilters(s)).map((j) => j.id).filter((id) => !seen.has(id))));
    }
    return out;
  }, [savedSearches, jobs, result, busy, resultQ]);
  const freshIds = activeSaved && resultIsCurrent ? (newBySaved.get(activeSaved.id) ?? null) : null;

  // Storage sync only (no React state): after results arrive, store the new
  // count of every saved search with this query, and mark the one being viewed
  // as seen — it then counts as "seen" from the next visit on.
  useEffect(() => {
    if (!result || busy || !resultQ) return;
    const list = readSaved();
    if (!list.some((s) => sameQuery(s.q, resultQ))) return;
    const now = new Date().toISOString();
    const viewing = sameQuery(resultQ, urlQ);
    const next = list.map((s) => {
      if (!sameQuery(s.q, resultQ)) return s;
      const ids = applyFilters(jobs, savedFilters(s)).map((j) => j.id);
      if (viewing && savedKey(s) === currentKey) {
        return { ...s, seen: mergeSeen(s.seen, ids), newCount: 0, lastViewedAt: now };
      }
      const seen = new Set(s.seen);
      return { ...s, newCount: ids.filter((id) => !seen.has(id)).length };
    });
    writeSaved(next);
  }, [result, jobs, resultQ, busy, urlQ, currentKey]);

  function saveCurrentSearch() {
    if (!resultIsCurrent || !urlQ) return;
    const list = readSaved();
    if (list.some((s) => savedKey(s) === currentKey)) return;
    if (list.length >= MAX_SAVED) return;
    const now = new Date().toISOString();
    const entry: SavedSearch = {
      id: newId(),
      q: urlQ,
      filters: filtersToParams(filters).toString(),
      sort: urlSort ?? "",
      seen: mergeSeen([], filtered.map((j) => j.id)),
      newCount: 0,
      createdAt: now,
      lastViewedAt: now,
    };
    if (!writeSaved([entry, ...list])) {
      setError("Couldn't save this search — browser storage is unavailable.");
      return;
    }
    setSavedSearches((prev) => [entry, ...prev]);
  }

  function openSaved(s: SavedSearch) {
    const sp = new URLSearchParams({ q: s.q });
    new URLSearchParams(s.filters).forEach((v, k) => sp.set(k, v));
    if (s.sort) sp.set("sort", s.sort);
    setQuery(s.q);
    setSearchParams(sp); // push: opening a saved search is a navigation
  }

  function deleteSaved(id: string) {
    writeSaved(readSaved().filter((s) => s.id !== id));
    setSavedSearches((prev) => prev.filter((s) => s.id !== id));
  }

  // ---- "Open this search on" context ----------------------------------------------
  const platformCtx = useMemo<PlatformContext | null>(() => {
    if (!result) return null;
    const keywords = result.parsed.keywords || result.query;
    const parsedLevel = result.parsed.level
      ? LEVELS.find((l) => l.toLowerCase() === String(result.parsed.level).toLowerCase())
      : undefined;
    const levels = filters.level.filter((l) => l !== NOT_SPECIFIED);
    let tech: boolean;
    if (filters.field.length) tech = filters.field.some((f) => TECH_FIELDS.has(f));
    else {
      const known = filtered.filter((j) => j.field !== "Other");
      tech =
        known.length > 0
          ? known.filter((j) => TECH_FIELDS.has(j.field)).length / known.length >= 0.5
          : TECH_RE.test(keywords);
    }
    return {
      keywords,
      city: filters.city[0] ?? result.parsed.location ?? null,
      country: filters.country[0] ?? null,
      levels: levels.length ? levels : parsedLevel ? [parsedLevel] : [],
      modes: filters.mode.length ? filters.mode : result.parsed.remote ? ["Remote"] : [],
      jobTypes: filters.type.filter((t) => t !== NOT_SPECIFIED),
      tech,
    };
  }, [result, filters, filtered]);

  const chips = activeChips(filters);
  const alreadySaved = !!activeSaved;
  const savedFull = savedSearches.length >= MAX_SAVED;

  return (
    <div className={"jb-page" + (tab === "recommended" ? " is-rec" : "")}>
      <header className="page-head jb-head">
        <div className="jb-head-text">
          <h1>
            <span className="ph-ln"><span>Job Search</span></span>
          </h1>
          <p>Describe the job you want. We search live job boards and link you straight to the original posting.</p>
        </div>
        <div className="jb-tabs" role="group" aria-label="Job view">
          <button type="button" className={tab === "search" ? "on" : ""}
            aria-pressed={tab === "search"} onClick={() => setTab("search")}>
            <IconSearch width={16} height={16} /> Search jobs
          </button>
          <button type="button" className={tab === "recommended" ? "on" : ""}
            aria-pressed={tab === "recommended"} onClick={() => setTab("recommended")}>
            <IconSparkle width={16} height={16} /> Recommended for you
          </button>
        </div>
      </header>

      {saveError && (
        <p className="jb-alert" role="alert">{saveError}</p>
      )}

      {tab === "recommended" ? (
        <Recommended
          saved={saved}
          onSave={saveToTracker}
          onOpen={setOpenJob}
          onGoSearch={() => setTab("search")}
          inResume={inResume}
        />
      ) : (
      <>
      {/* ---- Prompt box + suggestions ---------------------------------- */}
      <div className="jb-searchwrap">
        <form className={"jb-q" + (busy ? " busy" : "")} onSubmit={onSubmit} role="search">
          <label htmlFor="jb-input" className="jb-q-label">
            What job are you looking for?
          </label>
          <div className="jb-q-row">
          <textarea
            ref={boxRef}
            id="jb-input"
            className="jb-input"
            rows={1}
            value={query}
            onChange={(e) => {
              setQuery(e.target.value);
              setSuggestOpen(true);
              setActive(-1);
            }}
            onFocus={() => setSuggestOpen(true)}
            onBlur={() => {
              setSuggestOpen(false);
              setActive(-1);
            }}
            onKeyDown={onKeyDown}
            placeholder="e.g. React developer in Bangalore, fresher"
            role="combobox"
            aria-autocomplete="list"
            aria-expanded={showSuggest}
            aria-controls={listId}
            aria-activedescendant={showSuggest && activeIdx >= 0 ? optionId(activeIdx) : undefined}
          />
          <button type="submit" className="jb-go" disabled={busy || !query.trim()}>
            {busy ? "Searching…" : "Search"}
            {!busy && <IconArrow width={18} height={18} />}
          </button>
          </div>
          <span className="jb-q-line" aria-hidden="true" />
        </form>
        <ul id={listId} role="listbox" aria-label="Search suggestions" className="jb-sugg" hidden={!showSuggest}>
          {showSuggest &&
            suggestions.map((s, i) => (
              <li
                key={`${s.kind}:${s.text}`}
                id={optionId(i)}
                role="option"
                aria-selected={i === activeIdx}
                className={"jb-sugg-item" + (i === activeIdx ? " on" : "")}
                onMouseDown={(e) => e.preventDefault()} // keep focus in the box so blur doesn't close first
                onMouseMove={() => {
                  if (i !== activeIdx) setActive(i);
                }}
                onClick={() => pickSuggestion(s)}
              >
                <span className="jb-sugg-icon" aria-hidden="true">
                  {s.kind === "recent" ? <IconClock width={15} height={15} /> : <IconSearch width={15} height={15} />}
                </span>
                <span className="jb-sugg-text">
                  {highlightParts(s.text, typed).map((p, j) =>
                    p.hit ? <strong key={j}>{p.text}</strong> : <span key={j}>{p.text}</span>,
                  )}
                </span>
                <span className={`jb-sugg-kind ${s.kind}`}>{KIND_LABEL[s.kind]}</span>
              </li>
            ))}
        </ul>
      </div>

      <div className="jb-under">
        <div className="jb-examples" aria-label="Example searches">
          <span className="jb-try">Try:</span>
          {EXAMPLES.map((ex) => (
            <button
              key={ex}
              type="button"
              className="jb-example"
              onClick={() => pickExample(ex)}
              disabled={busy}
            >
              {ex}
            </button>
          ))}
        </div>
        <div className="jb-options">
          <Toggle label="Remote only" checked={remoteOnly} onChange={toggleRemote} disabled={busy} />
          {resume ? (
            <Toggle
              label="Rank by my resume"
              checked={rankByResume}
              onChange={toggleRank}
              disabled={busy}
            />
          ) : (
            <span className="jb-hint">Upload a resume in the header to see match scores</span>
          )}
        </div>
      </div>

      {savedSearches.length > 0 && (
        <SavedStrip
          list={savedSearches}
          activeId={activeSaved?.id ?? null}
          newCount={(s) => newBySaved.get(s.id)?.size ?? s.newCount}
          onOpen={openSaved}
          onDelete={deleteSaved}
        />
      )}

      {error && (
        <p className="jb-alert" role="alert">{error}</p>
      )}

      {/* ---- Content --------------------------------------------------- */}
      {busy ? (
        <Loading />
      ) : result ? (
        <section className="jb-results">
          <div className="jb-summary">
            <div className="jb-summary-row">
              <div className="jb-understood">
                <span className="jb-understood-label">Understood as:</span>
                {result.parsed.keywords && <span className="jb-chip">{result.parsed.keywords}</span>}
                {result.parsed.location && (
                  <span className="jb-chip"><IconPin width={13} height={13} /> {result.parsed.location}</span>
                )}
                {result.parsed.remote && <span className="jb-chip">Remote</span>}
                {result.parsed.level && <span className="jb-chip">{result.parsed.level}</span>}
              </div>
              {result.sources.length > 0 && (
                <details className="jb-srcbox">
                  <summary>
                    Searched {result.sources.filter((s) => s.ok).length} job sources
                  </summary>
                <p className="jb-sources">
                  {result.sources.filter((s) => s.error !== "not configured").map((s) => (
                    <span
                      key={s.name}
                      className={"jb-src" + (s.ok ? "" : " failed")}
                      title={s.ok ? `${s.count} jobs from ${s.name}` : `${s.name} failed: ${s.error ?? "unavailable"}`}
                    >
                      {s.name} <strong>{s.error === "still loading" ? "…" : s.ok ? s.count : "—"}</strong>
                    </span>
                  ))}
                  {result.cached && <span className="jb-cached">cached</span>}
                </p>
                </details>
              )}
              <LiveUpdated iso={result.fetched_at} />
            </div>
          </div>

          {result.note && <div className="callout jb-note">{result.note}</div>}

          {result.jobs.length === 0 ? (
            <div className="jb-none">
              <IconBriefcase width={22} height={22} />
              <div>
                <strong>No jobs found for “{lastQuery}”.</strong>
                <p>
                  Try broader words (e.g. “frontend developer” instead of a full sentence)
                  {remoteOnly ? ", or turn off Remote only" : ""}.
                </p>
              </div>
            </div>
          ) : null}
          {result.jobs.length === 0 ? (
            platformCtx && <PlatformLinks ctx={platformCtx} />
          ) : (
            <div className="jf-layout">
              <aside className="jf-side" aria-label="Filters">
                <div className="jf-side-head">
                  <span className="jf-side-title">Filters</span>
                  {nActive > 0 && (
                    <button type="button" className="jf-clear" onClick={clearAll}>
                      Clear all ({nActive})
                    </button>
                  )}
                </div>
                <FilterPanel jobs={jobs} filters={filters} onChange={updateFilters} />
              </aside>

              <div className="jf-main" ref={listTop}>
                {extra && (
                  <div className="jb-extra" role="status">
                    {extra === "loading" ? (
                      <>
                        <span className="jb-spinner" aria-hidden="true" /> Checking Google Jobs and slower sites…
                      </>
                    ) : (
                      <button type="button" onClick={() => showResult(extra.res)}>
                        Show {extra.added} more {extra.added === 1 ? "job" : "jobs"}
                      </button>
                    )}
                  </div>
                )}
                <div className="jb-controls">
                  <div className="jf-count-row">
                    <button
                      type="button"
                      className="jf-open"
                      aria-haspopup="dialog"
                      aria-expanded={drawerOpen}
                      onClick={() => setDrawerOpen(true)}
                    >
                      <IconFilter width={16} height={16} /> Filters
                      {nActive > 0 && <span className="jb-badge">{nActive}</span>}
                    </button>
                    <h2 className="jb-total" role="status">
                      {nActive > 0 ? (
                        <>
                          <span className="jb-total-n">{filtered.length}</span>{" "}
                          <span className="jb-showing">of {jobs.length} jobs match your filters</span>
                        </>
                      ) : (
                        <>
                          <span className="jb-total-n">{jobs.length}</span>{" "}
                          <span className="jb-total-w">{jobs.length === 1 ? "job" : "jobs"}</span>
                          {result.total > jobs.length && (
                            <span className="jb-showing"> best {jobs.length} of {result.total} found</span>
                          )}
                        </>
                      )}
                      {regionHidden > 0 && (
                        <span className="jf-newline jf-region">
                          {regionHidden} region-restricted {regionHidden === 1 ? "job" : "jobs"} hidden.{" "}
                          <button type="button" className="jf-region-btn"
                            onClick={() => updateFilters(toggleValue(filters, "eligible", "Region-restricted"))}>
                            Show
                          </button>
                        </span>
                      )}
                      {regionShown > 0 && (
                        <span className="jf-newline jf-region">
                          {regionShown} region-restricted shown.{" "}
                          <button type="button" className="jf-region-btn"
                            onClick={() => updateFilters(toggleValue(filters, "eligible", "Region-restricted"))}>
                            Hide
                          </button>
                        </span>
                      )}
                      {freshIds && freshIds.size > 0 && (
                        <span className="jf-newline">{freshIds.size} new since your last visit</span>
                      )}
                    </h2>
                  </div>
                  <div className="jf-actions">
                    <button
                      type="button"
                      className="jf-savesearch"
                      onClick={saveCurrentSearch}
                      disabled={alreadySaved || savedFull || !resultIsCurrent}
                      title={
                        alreadySaved
                          ? "This search is saved"
                          : savedFull
                            ? `You have ${MAX_SAVED} saved searches — delete one first`
                            : "Save the query and filters; we'll show what's new next time"
                      }
                    >
                      {alreadySaved ? <IconCheck width={15} height={15} strokeWidth={2.2} /> : <IconBookmark width={15} height={15} />}
                      {alreadySaved ? "Search saved" : "Save this search"}
                    </button>
                    <div className="seg jb-sort" role="group" aria-label="Sort jobs">
                      {hasFit && (
                        <button type="button" className={sort === "fit" ? "on" : ""}
                          aria-pressed={sort === "fit"} onClick={() => setSort("fit")}>
                          Best fit
                        </button>
                      )}
                      {hasMatch && (
                        <button type="button" className={sort === "match" ? "on" : ""}
                          aria-pressed={sort === "match"} onClick={() => setSort("match")}>
                          Best match
                        </button>
                      )}
                      <button type="button" className={sort === "newest" ? "on" : ""}
                        aria-pressed={sort === "newest"} onClick={() => setSort("newest")}>
                        Newest
                      </button>
                      <button type="button" className={sort === "relevance" ? "on" : ""}
                        aria-pressed={sort === "relevance"} onClick={() => setSort("relevance")}>
                        Relevance
                      </button>
                    </div>
                  </div>
                </div>

                {chips.length > 0 && (
                  <div className="jf-chips" role="group" aria-label="Active filters">
                    {chips.map((c) => (
                      <button
                        key={c.key}
                        type="button"
                        className="jf-chip"
                        onClick={() => updateFilters(c.remove(filters))}
                        aria-label={`Remove filter ${c.facet ? c.facet + ": " : ""}${c.label}`}
                      >
                        {c.facet && <span className="jf-chip-k">{c.facet}</span>}
                        {c.label}
                        <span aria-hidden="true" className="jf-chip-x"><IconClose width={12} height={12} strokeWidth={2.2} /></span>
                      </button>
                    ))}
                    <button type="button" className="jf-clear" onClick={clearAll}>
                      Clear all
                    </button>
                  </div>
                )}

                {visible.length === 0 ? (
                  <div className="jb-none">
                    <IconBriefcase width={22} height={22} />
                    <div>
                      <strong>No jobs match these filters — clear some filters.</strong>
                      <p>
                        {jobs.length} {jobs.length === 1 ? "job was" : "jobs were"} found for “{lastQuery}”, but
                        none pass every filter you picked.
                      </p>
                      <button type="button" className="jf-show jf-show-inline" onClick={clearAll}>
                        Clear all filters
                      </button>
                    </div>
                  </div>
                ) : (
                  <>
                  <div className="jb-list">
                    {paged.shown.map((job) => (
                      <JobListing
                        key={job.id}
                        job={job}
                        isNew={!!freshIds?.has(job.id)}
                        inResume={inResume}
                        saved={saved.has(job.url)}
                        onSave={() => saveToTracker(job)}
                        onOpen={() => setOpenJob(job)}
                        showFit={!!resume}
                      />
                    ))}
                  </div>
                  <Pager page={paged.page} pages={paged.pages} onChange={paged.setPage} top={listTop} label="Job pages" />
                  </>
                )}

                {/* Context after the jobs themselves: the market, then other boards. */}
                <Insights jobs={filtered} />
                {platformCtx && <PlatformLinks ctx={platformCtx} />}
              </div>
            </div>
          )}
        </section>
      ) : (
        <InfoPanel />
      )}
      </>
      )}

      {tab === "search" && drawerOpen && result && (
        <FilterDrawer
          onClose={() => setDrawerOpen(false)}
          resultCount={filtered.length}
          activeCount={nActive}
          onClearAll={clearAll}
        >
          <FilterPanel jobs={jobs} filters={filters} onChange={updateFilters} />
        </FilterDrawer>
      )}

      {openJob && (
        <JobDetail
          key={openJob.id}
          job={openJob}
          saved={saved.has(openJob.url)}
          onSave={() => saveToTracker(openJob)}
          onClose={() => setOpenJob(null)}
        />
      )}
    </div>
  );
}

function SavedStrip({
  list,
  activeId,
  newCount,
  onOpen,
  onDelete,
}: {
  list: SavedSearch[];
  activeId: string | null;
  newCount: (s: SavedSearch) => number;
  onOpen: (s: SavedSearch) => void;
  onDelete: (id: string) => void;
}) {
  return (
    <div className="jf-saved" role="region" aria-label="Saved searches">
      <span className="jf-saved-label">Saved searches</span>
      <ul className="jf-saved-list">
        {list.map((s) => {
          const isActive = s.id === activeId;
          const n = newCount(s);
          const summary = filterSummary(savedFilters(s));
          return (
            <li key={s.id} className={"jf-saved-item" + (isActive ? " on" : "")}>
              <button
                type="button"
                className="jf-saved-open"
                onClick={() => onOpen(s)}
                aria-current={isActive ? "true" : undefined}
                title={summary ? `${s.q} — ${summary}` : s.q}
              >
                <span className="jf-saved-q">{s.q}</span>
                {summary && <span className="jf-saved-f">{summary}</span>}
                {n > 0 && <span className="jf-saved-new">{n} new</span>}
              </button>
              <button
                type="button"
                className="jf-saved-del"
                onClick={() => onDelete(s.id)}
                aria-label={`Delete saved search ${s.q}`}
              >
                <IconClose width={14} height={14} />
              </button>
            </li>
          );
        })}
      </ul>
    </div>
  );
}

function Toggle({
  label,
  checked,
  onChange,
  disabled,
}: {
  label: string;
  checked: boolean;
  onChange: (v: boolean) => void;
  disabled?: boolean;
}) {
  return (
    <label className={"jb-toggle" + (disabled ? " disabled" : "")}>
      <input
        type="checkbox"
        role="switch"
        checked={checked}
        disabled={disabled}
        onChange={(e) => onChange(e.target.checked)}
      />
      <span className="jb-switch" aria-hidden="true" />
      {label}
    </label>
  );
}

function Loading() {
  return (
    <section className="jb-results jb-loading" aria-busy="true">
      <p className="jb-status" role="status">
        <span className="jb-spinner" aria-hidden="true" />
        Reading {SOURCES_LABEL}…
      </p>
      <div className="jb-list jb-skel-list" aria-hidden="true">
        <span className="jb-scan" />
        {Array.from({ length: 5 }, (_, i) => (
          <div className="jl jl-skel" key={i}>
            <div className="jl-signals">
              <div className="jb-bone w80" />
              <div className="jb-bone w60" />
              <div className="jb-bone w50" />
            </div>
            <div className="jl-body">
              <div className="jb-bone w60 h16" />
              <div className="jb-bone w35" />
              <div className="jb-bone w95" />
              <div className="jb-bone w80" />
            </div>
          </div>
        ))}
      </div>
    </section>
  );
}

function InfoPanel() {
  return (
    <div className="jb-start">
      <section className="jb-how" aria-labelledby="jb-how-title">
        <h2 id="jb-how-title" className="jb-start-title">How it works</h2>
        <ol className="jb-steps">
          <li>
            <strong>Describe the job in plain words</strong>
            Role, skills, city or “remote”, experience — like you'd tell a friend.
          </li>
          <li>
            <strong>Narrow it down with filters</strong>
            Who can apply from India, experience level, job type, field, technology and date. Counts update instantly.
          </li>
          <li>
            <strong>Apply on the original posting</strong>
            Every result links to the real listing. Save jobs to your tracker, or save the whole search to see what's new next time.
          </li>
        </ol>
      </section>
      <section className="jb-where" aria-labelledby="jb-where-title">
        <h2 id="jb-where-title" className="jb-start-title">Where jobs come from</h2>
        <dl className="jb-sources-list">
          <div><dt>Remote and global boards</dt><dd>Remotive, RemoteOK, Himalayas, Jobicy</dd></div>
          <div><dt>Europe and US</dt><dd>Arbeitnow, The Muse</dd></div>
          <div><dt>Startups</dt><dd>Hacker News “Who is hiring”</dd></div>
          <div>
            <dt>Naukri, LinkedIn, Indeed, Google Jobs, Internshala and 10 more</dt>
            <dd>One-click links open the same search there, with your location and experience filters where the site supports them.</dd>
          </div>
        </dl>
        <p className="jb-where-note">
          LinkedIn, Naukri and Indeed don't offer a free public API, so after each search you get one-click
          links that open the same search on those sites. Every result here links straight to the original posting.
        </p>
      </section>
    </div>
  );
}
