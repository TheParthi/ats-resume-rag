import { useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import { useSearchParams } from "react-router-dom";
import { useResume } from "../context/ResumeContext";
import Pager from "../components/Pager";
import { IconSearch } from "../components/icons";
import {
  IconClose,
  IconComment,
  IconExternal,
  IconFilter,
  IconPin,
  IconRefresh,
  IconUp,
} from "../components/jobs/extraIcons";
import { usePaged } from "../components/usePaged";
import "./pulse.css";

/**
 * Pulse — a live, location-aware feed of job-market + tech NEWS and community
 * DISCUSSIONS (GET /news). Every item is a headline + short publisher snippet that
 * links out to the original; nothing is copied from article pages. The backend
 * caches each location for 45 minutes; "Refresh" bypasses that cache.
 */

// Same value as api.ts / jobsApi.ts (API_BASE is not exported there).
import { API_BASE } from "../config";
const STORAGE_KEY = "resume-ai:pulse-location";
const DEFAULT_LOCATION = "India";

// ---- Shapes GET /news returns ---------------------------------------------
type Category =
  | "Layoffs & cuts"
  | "Hiring & jobs"
  | "Salaries & pay"
  | "AI & tech"
  | "Startups & funding"
  | "Careers & advice";

interface NewsItem {
  id: string;
  kind: "news" | "discussion";
  title: string;
  url: string;
  discussion_url: string | null;
  source: string;
  source_url: string;
  author: string | null;
  published_at: string;
  snippet: string;
  image: string | null;
  category: Category;
  local: boolean;
  comments: number | null;
  points: number | null;
  /** Source-filter name + group (from the backend; optional for older cached payloads). */
  feed?: string;
  feed_group?: string;
}

interface NewsSource {
  name: string;
  ok: boolean;
  count: number;
  error: string | null;
}

interface NewsResult {
  ok: boolean;
  error: string | null;
  location: string | null;
  generated_at: string;
  items: NewsItem[];
  brief: { bullets: { text: string; item_ids: string[] }[] } | null;
  categories: Record<string, number>;
  sources: NewsSource[];
  cached?: boolean;
}

async function fetchNews(location: string, refresh: boolean, signal: AbortSignal): Promise<NewsResult> {
  const params = new URLSearchParams({ location });
  if (refresh) params.set("refresh", "true");
  const res = await fetch(`${API_BASE}/news?${params.toString()}`, { signal });
  if (!res.ok) throw new Error(`News request failed (${res.status})`);
  return (await res.json()) as NewsResult;
}

// ---- Locations ------------------------------------------------------------
const INDIAN_CITIES = [
  "Chennai", "Bengaluru", "Hyderabad", "Mumbai", "Pune", "Delhi", "Noida", "Gurugram",
  "Kolkata", "Ahmedabad", "Kochi", "Coimbatore", "Thiruvananthapuram", "Jaipur",
  "Chandigarh", "Indore", "Bhubaneswar", "Mysuru", "Madurai", "Visakhapatnam", "Nagpur", "Lucknow",
];
const WORLD_CITIES = [
  "San Francisco", "New York", "Seattle", "Austin", "Boston", "London", "Toronto",
  "Vancouver", "Sydney", "Melbourne", "Singapore", "Dubai", "Berlin", "Munich",
];
const REGIONS = ["All India", "Worldwide", "United States", "United Kingdom", "Canada", "Australia", "UAE", "Germany"];
const SUGGESTIONS = [...REGIONS.slice(0, 2), ...INDIAN_CITIES, ...WORLD_CITIES, ...REGIONS.slice(2)];

// Alternate spellings a resume might use -> the name we show.
const CITY_ALIASES: [string, string][] = [
  ["bangalore", "Bengaluru"], ["madras", "Chennai"], ["bombay", "Mumbai"], ["gurgaon", "Gurugram"],
  ["new delhi", "Delhi"], ["trivandrum", "Thiruvananthapuram"], ["mysore", "Mysuru"],
  ["vizag", "Visakhapatnam"], ["calcutta", "Kolkata"], ["cochin", "Kochi"],
];

function escapeRe(s: string): string {
  return s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

/** First city (by position in the text) found in the resume, or null. */
function detectCity(text: string | undefined): string | null {
  if (!text) return null;
  const head = text.slice(0, 4000); // contact details live near the top
  let best: { at: number; name: string } | null = null;
  const candidates: [string, string][] = [
    ...[...INDIAN_CITIES, ...WORLD_CITIES].map((c): [string, string] => [c.toLowerCase(), c]),
    ...CITY_ALIASES,
  ];
  for (const [needle, name] of candidates) {
    const m = new RegExp(`\\b${escapeRe(needle)}\\b`, "i").exec(head);
    if (m && (best === null || m.index < best.at)) best = { at: m.index, name };
  }
  return best?.name ?? null;
}

function readStored(): string | null {
  try {
    const v = localStorage.getItem(STORAGE_KEY);
    return v && v.trim() ? v.trim() : null;
  } catch {
    return null;
  }
}

// ---- Filters (client-side, instant, persisted in the URL) -------------------
const CATEGORY_KEYS: { key: string; label: Category }[] = [
  { key: "hiring", label: "Hiring & jobs" },
  { key: "layoffs", label: "Layoffs & cuts" },
  { key: "ai", label: "AI & tech" },
  { key: "startups", label: "Startups & funding" },
  { key: "salaries", label: "Salaries & pay" },
  { key: "careers", label: "Careers & advice" },
];
const FEED_GROUPS = ["Indian news", "Global tech", "Google News", "Communities"] as const;

type TypeFilter = "all" | "news" | "discussion";
type TimeFilter = "any" | "24h" | "3d" | "7d";
const TIME_OPTIONS: { key: TimeFilter; label: string; hours: number }[] = [
  { key: "any", label: "Any time", hours: Infinity },
  { key: "24h", label: "Last 24 hours", hours: 24 },
  { key: "3d", label: "Last 3 days", hours: 72 },
  { key: "7d", label: "Last 7 days", hours: 168 },
];
const TYPE_OPTIONS: { key: TypeFilter; label: string }[] = [
  { key: "all", label: "All" },
  { key: "news", label: "News" },
  { key: "discussion", label: "Discussions" },
];

interface Filters {
  type: TypeFilter;
  time: TimeFilter;
  local: boolean;
  cats: string[]; // CATEGORY_KEYS keys
  feeds: string[]; // item.feed names
  q: string;
}
type Facet = "type" | "time" | "local" | "cats" | "feeds" | "q";

function readList(v: string | null): string[] {
  return (v ?? "").split(",").map((s) => s.trim()).filter(Boolean);
}

function filtersFromParams(p: URLSearchParams): Filters {
  const type = p.get("type");
  const time = p.get("t");
  return {
    type: type === "news" || type === "discussion" ? type : "all",
    time: TIME_OPTIONS.some((o) => o.key === time) ? (time as TimeFilter) : "any",
    local: p.get("local") === "1",
    cats: readList(p.get("cat")).filter((c) => CATEGORY_KEYS.some((k) => k.key === c)),
    feeds: readList(p.get("src")),
    q: (p.get("q") ?? "").slice(0, 80),
  };
}

function filtersToParams(f: Filters, prev: URLSearchParams): URLSearchParams {
  const p = new URLSearchParams(prev);
  for (const k of ["type", "t", "local", "cat", "src", "q", "tab"]) p.delete(k);
  if (f.type !== "all") p.set("type", f.type);
  if (f.time !== "any") p.set("t", f.time);
  if (f.local) p.set("local", "1");
  if (f.cats.length) p.set("cat", f.cats.join(","));
  if (f.feeds.length) p.set("src", f.feeds.join(","));
  if (f.q.trim()) p.set("q", f.q);
  return p;
}

const EMPTY_FILTERS: Filters = { type: "all", time: "any", local: false, cats: [], feeds: [], q: "" };

function itemFeed(i: NewsItem): string {
  return i.feed ?? i.source;
}

/** Does the item pass every filter except `skip` (used for facet counts)? */
function matches(i: NewsItem, f: Filters, now: number, skip?: Facet): boolean {
  if (skip !== "type" && f.type !== "all" && i.kind !== f.type) return false;
  if (skip !== "local" && f.local && !i.local) return false;
  if (skip !== "time" && f.time !== "any") {
    const hours = TIME_OPTIONS.find((o) => o.key === f.time)?.hours ?? Infinity;
    const t = Date.parse(i.published_at);
    if (Number.isNaN(t) || now - t > hours * 3_600_000) return false;
  }
  if (skip !== "cats" && f.cats.length) {
    const key = CATEGORY_KEYS.find((c) => c.label === i.category)?.key;
    if (!key || !f.cats.includes(key)) return false;
  }
  if (skip !== "feeds" && f.feeds.length && !f.feeds.includes(itemFeed(i))) return false;
  if (skip !== "q" && f.q.trim()) {
    const hay = `${i.title} ${i.snippet} ${i.source}`.toLowerCase();
    if (!f.q.toLowerCase().split(/\s+/).filter(Boolean).every((w) => hay.includes(w))) return false;
  }
  return true;
}

// ---- "Continue the conversation" outbound searches ----------------------------
const TOPIC_WORDS: Record<string, string> = {
  hiring: "hiring",
  layoffs: "layoffs",
  ai: "AI jobs",
  startups: "startup funding",
  salaries: "salary",
  careers: "career advice",
};

function conversationLinks(q: string): { label: string; href: string }[] {
  const e = encodeURIComponent(q);
  return [
    { label: "Reddit", href: `https://www.reddit.com/search/?q=${e}&sort=new&t=week` },
    {
      label: "r/developersIndia",
      href: `https://www.reddit.com/r/developersIndia/search/?q=${e}&restrict_sr=1&sort=new`,
    },
    { label: "Quora", href: `https://www.quora.com/search?q=${e}` },
    { label: "LinkedIn posts", href: `https://www.linkedin.com/search/results/content/?keywords=${e}` },
    { label: "X", href: `https://x.com/search?q=${e}&f=live` },
    { label: "Hacker News", href: `https://hn.algolia.com/?q=${e}` },
  ];
}

/** "Chennai tech jobs", "Chennai layoffs", "Bengaluru react developer" … */
function conversationQuery(location: string, f: Filters): string {
  const low = location.toLowerCase();
  const place = low === "worldwide" ? "" : low === "all india" ? "India" : location;
  const topic = f.q.trim() || (f.cats.length ? TOPIC_WORDS[f.cats[0]] : "") || "tech jobs";
  return `${place} ${topic}`.trim();
}

// ---- Time -------------------------------------------------------------------
function relTime(iso: string, now: number): string {
  const t = Date.parse(iso);
  if (Number.isNaN(t)) return "";
  const s = Math.max(0, Math.round((now - t) / 1000));
  if (s < 60) return "just now";
  const m = Math.round(s / 60);
  if (m < 60) return `${m}m ago`;
  const h = Math.round(m / 60);
  if (h < 24) return `${h}h ago`;
  return `${Math.round(h / 24)}d ago`;
}

// ---- Page -------------------------------------------------------------------
export default function Pulse() {
  const { resume } = useResume();
  const [searchParams, setSearchParams] = useSearchParams();

  const [stored, setStored] = useState<string | null>(readStored);
  const detected = useMemo(() => detectCity(resume?.text), [resume]);
  const location = stored ?? detected ?? DEFAULT_LOCATION;
  const locationSource = stored ? "saved" : detected ? "resume" : "default";

  // Bumped by Retry / Refresh; `refresh` says whether to bypass the server cache.
  const [reload, setReload] = useState<{ n: number; refresh: boolean }>({ n: 0, refresh: false });
  // The last finished request. `loading` = the current request hasn't finished yet.
  const reqKey = `${location}#${reload.n}`;
  const [result, setResult] = useState<{ key: string; data: NewsResult | null; error: string | null }>(
    { key: "", data: null, error: null },
  );
  const loading = result.key !== reqKey;
  const data = result.data;
  const error = loading ? null : result.error;
  const [now, setNow] = useState(() => Date.now());

  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState("");
  const inputRef = useRef<HTMLInputElement>(null);

  const [drawerOpen, setDrawerOpen] = useState(false);
  const drawerRef = useRef<HTMLElement>(null);

  const filters = useMemo(() => filtersFromParams(searchParams), [searchParams]);

  useEffect(() => {
    const ctrl = new AbortController();
    const key = `${location}#${reload.n}`;
    fetchNews(location, reload.refresh, ctrl.signal)
      .then((res) => {
        setResult({ key, data: res, error: null });
        setNow(Date.now());
      })
      .catch((err: unknown) => {
        if (ctrl.signal.aborted) return;
        const msg = err instanceof Error ? err.message : "Failed to load news";
        setResult((prev) => ({ key, data: prev.data, error: msg }));
      });
    return () => ctrl.abort();
  }, [location, reload]);

  // Keep "2h ago" labels fresh without refetching.
  useEffect(() => {
    const id = window.setInterval(() => setNow(Date.now()), 60_000);
    return () => window.clearInterval(id);
  }, []);

  useEffect(() => {
    if (editing) inputRef.current?.focus();
  }, [editing]);

  // Filters drawer (sources + every filter, at any width): focus it, close on
  // Escape, and hand focus back to the button that opened it.
  const drawerBtn = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (!drawerOpen) return;
    drawerRef.current?.focus();
    const opener = drawerBtn.current;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setDrawerOpen(false);
    };
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("keydown", onKey);
      opener?.focus();
    };
  }, [drawerOpen]);

  function chooseLocation(e: FormEvent) {
    e.preventDefault();
    const next = draft.trim().slice(0, 60);
    if (next) {
      try {
        localStorage.setItem(STORAGE_KEY, next);
      } catch {
        /* private mode: still works for this visit */
      }
      setStored(next);
      setReload((r) => ({ n: r.n + 1, refresh: false }));
    }
    setEditing(false);
  }

  function update(patch: Partial<Filters>) {
    setSearchParams((prev) => filtersToParams({ ...filtersFromParams(prev), ...patch }, prev), {
      replace: true,
    });
  }

  function toggle(list: string[], value: string): string[] {
    return list.includes(value) ? list.filter((v) => v !== value) : [...list, value];
  }

  const items = useMemo(() => data?.items ?? [], [data]);
  const byId = useMemo(() => new Map(items.map((i) => [i.id, i])), [items]);
  const visible = useMemo(() => items.filter((i) => matches(i, filters, now)), [items, filters, now]);

  const paged = usePaged(visible, 12, `${location}|${searchParams}`);
  const listTop = useRef<HTMLDivElement>(null);

  // Facet counts: each option counts the items that pass every OTHER filter.
  const facet = useMemo(() => {
    const pool = (skip: Facet) => items.filter((i) => matches(i, filters, now, skip));
    const typePool = pool("type");
    const timePool = pool("time");
    const catPool = pool("cats");
    const feedPool = pool("feeds");
    const feedCounts = new Map<string, number>();
    const feedGroup = new Map<string, string>();
    for (const i of items) {
      feedGroup.set(itemFeed(i), i.feed_group ?? "Communities");
      if (!feedCounts.has(itemFeed(i))) feedCounts.set(itemFeed(i), 0);
    }
    for (const i of feedPool) feedCounts.set(itemFeed(i), (feedCounts.get(itemFeed(i)) ?? 0) + 1);
    return {
      type: {
        all: typePool.length,
        news: typePool.filter((i) => i.kind === "news").length,
        discussion: typePool.filter((i) => i.kind === "discussion").length,
      } as Record<TypeFilter, number>,
      time: Object.fromEntries(
        TIME_OPTIONS.map((o) => [
          o.key,
          timePool.filter((i) => now - Date.parse(i.published_at) <= o.hours * 3_600_000).length,
        ]),
      ) as Record<TimeFilter, number>,
      local: pool("local").filter((i) => i.local).length,
      cats: Object.fromEntries(
        CATEGORY_KEYS.map((c) => [c.key, catPool.filter((i) => i.category === c.label).length]),
      ) as Record<string, number>,
      feeds: FEED_GROUPS.map((g) => ({
        group: g,
        feeds: [...feedCounts.entries()]
          .filter(([name]) => feedGroup.get(name) === g)
          .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0])),
      })).filter((g) => g.feeds.length > 0),
    };
  }, [items, filters, now]);

  // Active-filter chips (each removes one filter).
  const chips: { label: string; clear: () => void }[] = [];
  if (filters.q.trim()) chips.push({ label: `“${filters.q.trim()}”`, clear: () => update({ q: "" }) });
  if (filters.type !== "all")
    chips.push({
      label: filters.type === "news" ? "News" : "Discussions",
      clear: () => update({ type: "all" }),
    });
  if (filters.time !== "any")
    chips.push({
      label: TIME_OPTIONS.find((o) => o.key === filters.time)?.label ?? filters.time,
      clear: () => update({ time: "any" }),
    });
  if (filters.local) chips.push({ label: "Local only", clear: () => update({ local: false }) });
  for (const c of filters.cats)
    chips.push({
      label: CATEGORY_KEYS.find((k) => k.key === c)?.label ?? c,
      clear: () => update({ cats: filters.cats.filter((x) => x !== c) }),
    });
  for (const s of filters.feeds)
    chips.push({ label: s, clear: () => update({ feeds: filters.feeds.filter((x) => x !== s) }) });
  const clearAll = () => update(EMPTY_FILTERS);

  // Number each referenced item once across the whole brief: [1], [2], ...
  const briefRefs = useMemo(() => {
    const order: string[] = [];
    for (const b of data?.brief?.bullets ?? []) {
      for (const id of b.item_ids) if (byId.has(id) && !order.includes(id)) order.push(id);
    }
    return order;
  }, [data, byId]);

  const failed = !loading && (error !== null || (data !== null && !data.ok));
  const showFeed = !loading && !failed && data !== null;
  const convoQuery = conversationQuery(location, filters);

  // The full filter panel lives in the drawer (any width). Search, type, time and
  // "local" are also in the toolbar on wide screens; categories are the section nav.
  const filterPanel = (
    <div className="pl-filters">
      <div className="pl-f-section">
        <label htmlFor="pl-search-drawer" className="pl-f-label">
          Search stories
        </label>
        <input
          id="pl-search-drawer"
          type="search"
          className="pl-input"
          placeholder="Title or snippet…"
          value={filters.q}
          maxLength={80}
          onChange={(e) => update({ q: e.target.value })}
        />
      </div>

      <fieldset className="pl-f-section">
        <legend className="pl-f-label">Type</legend>
        {TYPE_OPTIONS.map((o) => (
          <label key={o.key} className="pl-f-opt">
            <input
              type="radio"
              name="pl-type-drawer"
              checked={filters.type === o.key}
              onChange={() => update({ type: o.key })}
            />
            <span>{o.label}</span>
            <span className="pl-f-count">{facet.type[o.key]}</span>
          </label>
        ))}
      </fieldset>

      <fieldset className="pl-f-section">
        <legend className="pl-f-label">Time</legend>
        {TIME_OPTIONS.map((o) => (
          <label key={o.key} className="pl-f-opt">
            <input
              type="radio"
              name="pl-time-drawer"
              checked={filters.time === o.key}
              onChange={() => update({ time: o.key })}
            />
            <span>{o.label}</span>
            <span className="pl-f-count">{facet.time[o.key]}</span>
          </label>
        ))}
      </fieldset>

      <div className="pl-f-section">
        <label className="pl-f-opt">
          <input
            type="checkbox"
            checked={filters.local}
            onChange={(e) => update({ local: e.target.checked })}
          />
          <span>Local only ({location})</span>
          <span className="pl-f-count">{facet.local}</span>
        </label>
      </div>

      <fieldset className="pl-f-section">
        <legend className="pl-f-label">Source</legend>
        {facet.feeds.map((g) => (
          <div key={g.group} className="pl-f-group">
            <span className="pl-f-group-name">{g.group}</span>
            {g.feeds.map(([name, count]) => (
              <label key={name} className="pl-f-opt">
                <input
                  type="checkbox"
                  checked={filters.feeds.includes(name)}
                  onChange={() => update({ feeds: toggle(filters.feeds, name) })}
                />
                <span>{name}</span>
                <span className="pl-f-count">{count}</span>
              </label>
            ))}
          </div>
        ))}
        {facet.feeds.length === 0 && <p className="pl-f-none">Sources appear once stories load.</p>}
      </fieldset>
    </div>
  );

  const dateline = new Date(now).toLocaleDateString("en-IN", {
    weekday: "long",
    day: "numeric",
    month: "long",
    year: "numeric",
  });
  // Page 1 is the front page: a lead story, three seconds, then the river.
  const front = paged.page === 1 && paged.shown.length > 0;
  const lead = front ? paged.shown[0] : null;
  const seconds = front ? paged.shown.slice(1, 4) : [];
  const river = front ? paged.shown.slice(4) : paged.shown;
  const hasBrief = !!data?.brief && data.brief.bullets.length > 0;

  return (
    <div className="pl-page">
      {/* ---- Masthead --------------------------------------------------- */}
      <header className="page-head pl-mast">
        <div className="pl-mast-top">
          <h1>
            <span className="ph-ln"><span>Pulse</span></span>
          </h1>
          <div className="pl-live">
            <span className={"pl-live-dot" + (loading ? " busy" : "")} aria-hidden="true" />
            <span className="pl-live-text">
              {loading ? "Updating…" : "Live"}
              {!loading && data?.generated_at && <> · updated {relTime(data.generated_at, now)}</>}
            </span>
            <button
              type="button"
              className="pl-btn pl-refresh"
              onClick={() => setReload((r) => ({ n: r.n + 1, refresh: true }))}
              disabled={loading}
            >
              <IconRefresh width={16} height={16} className={loading ? "pl-spin" : undefined} />
              <span className="pl-refresh-text">Refresh</span>
            </button>
          </div>
        </div>

        <section className="pl-edition" aria-label="Location">
          {editing ? (
            <form className="pl-loc-form" onSubmit={chooseLocation}>
              <label htmlFor="pl-loc-input" className="pl-loc-label">
                City or country
              </label>
              <input
                id="pl-loc-input"
                ref={inputRef}
                className="pl-input pl-loc-input"
                list="pl-loc-suggestions"
                value={draft}
                maxLength={60}
                autoComplete="off"
                placeholder="e.g. Chennai, Bengaluru, London, Worldwide"
                onChange={(e) => setDraft(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Escape") setEditing(false);
                }}
              />
              <datalist id="pl-loc-suggestions">
                {SUGGESTIONS.map((s) => (
                  <option key={s} value={s} />
                ))}
              </datalist>
              <button type="submit" className="pl-btn pl-btn-ink">
                Show news
              </button>
              <button type="button" className="pl-btn pl-btn-quiet" onClick={() => setEditing(false)}>
                Cancel
              </button>
            </form>
          ) : (
            <p className="pl-dateline">
              <span className="pl-edition-name">The {location} edition</span>
              <span className="pl-dateline-date">{dateline}</span>
              {locationSource === "resume" && <span className="pl-loc-hint">Location from your resume</span>}
              <button
                type="button"
                className="pl-textbtn"
                onClick={() => {
                  setDraft(location);
                  setEditing(true);
                }}
              >
                <IconPin width={15} height={15} /> Change location
              </button>
            </p>
          )}
        </section>
        <p className="pl-standfirst">
          Job-market and tech news, plus what developers are discussing. Every story opens at its source.
        </p>
      </header>

      {/* ---- Sections (categories) -------------------------------------- */}
      <nav className="pl-sections" aria-label="Sections">
        <button
          type="button"
          className={"pl-section" + (filters.cats.length === 0 ? " on" : "")}
          aria-pressed={filters.cats.length === 0}
          onClick={() => update({ cats: [] })}
        >
          All sections
        </button>
        {CATEGORY_KEYS.map((c) => {
          const on = filters.cats.includes(c.key);
          const n = facet.cats[c.key] ?? 0;
          return (
            <button
              key={c.key}
              type="button"
              className={"pl-section" + (on ? " on" : "")}
              aria-pressed={on}
              onClick={() => update({ cats: toggle(filters.cats, c.key) })}
              disabled={!on && n === 0 && !loading}
            >
              {c.label}
              {!loading && <span className="pl-section-n">{n}</span>}
            </button>
          );
        })}
      </nav>

      {/* ---- Toolbar ---------------------------------------------------- */}
      <div className="pl-toolbar">
        <div className="pl-search">
          <IconSearch width={17} height={17} />
          <label htmlFor="pl-search-bar" className="pl-sr">
            Search stories
          </label>
          <input
            id="pl-search-bar"
            type="search"
            className="pl-search-input"
            placeholder="Search"
            value={filters.q}
            maxLength={80}
            onChange={(e) => update({ q: e.target.value })}
          />
        </div>
        <button
          type="button"
          ref={drawerBtn}
          className="pl-btn pl-open-filters"
          aria-haspopup="dialog"
          aria-expanded={drawerOpen}
          onClick={() => setDrawerOpen(true)}
        >
          <IconFilter width={16} height={16} />
          Filters
          {chips.length > 0 && <span className="pl-badge">{chips.length}</span>}
        </button>
        <p className="pl-status" aria-live="polite">
          {loading
            ? "Loading stories…"
            : showFeed && chips.length > 0
              ? `${visible.length} of ${items.length} ${items.length === 1 ? "story" : "stories"}`
              : ""}
        </p>
      </div>

      {chips.length > 0 && (
        <div className="pl-chips-row" aria-label="Active filters">
          {chips.map((c) => (
            <button
              key={c.label}
              type="button"
              className="pl-active-chip"
              onClick={c.clear}
              aria-label={`Remove filter ${c.label}`}
            >
              {c.label} <IconClose width={14} height={14} />
            </button>
          ))}
          <button type="button" className="pl-textbtn" onClick={clearAll}>
            Clear all
          </button>
        </div>
      )}

      {drawerOpen && (
        <div className="pl-drawer-backdrop" onClick={() => setDrawerOpen(false)} aria-hidden="true" />
      )}
      {drawerOpen && (
        <aside
          className="pl-drawer"
          aria-labelledby="pl-drawer-title"
          role="dialog"
          aria-modal="true"
          tabIndex={-1}
          ref={drawerRef}
        >
          <div className="pl-drawer-head">
            <h2 id="pl-drawer-title">Filters</h2>
            {chips.length > 0 && (
              <button type="button" className="pl-textbtn" onClick={clearAll}>
                Clear all
              </button>
            )}
            <button type="button" className="pl-icon-btn" onClick={() => setDrawerOpen(false)} aria-label="Close filters">
              <IconClose width={20} height={20} />
            </button>
          </div>
          <div className="pl-drawer-body">{filterPanel}</div>
          <div className="pl-drawer-foot">
            <button type="button" className="pl-btn pl-btn-ink pl-drawer-done" onClick={() => setDrawerOpen(false)}>
              Show {visible.length} {visible.length === 1 ? "story" : "stories"}
            </button>
          </div>
        </aside>
      )}

      {failed && (
        <div className="pl-error" role="alert">
          <p>
            <strong>Stories didn&apos;t load.</strong> {error ?? data?.error ?? "Could not load news right now."}
          </p>
          <button
            type="button"
            className="pl-btn pl-btn-ink"
            onClick={() => setReload((r) => ({ n: r.n + 1, refresh: false }))}
          >
            Try again
          </button>
        </div>
      )}

      <div className="pl-main" ref={listTop}>
        {/* ---- Loading: the front page set in grey ---------------------- */}
        {loading && (
          <div className="pl-skel" aria-hidden="true">
            <div className="pl-front">
              <div className="pl-lead">
                <div className="pl-sk pl-sk-kicker" />
                <div className="pl-sk pl-sk-h1" />
                <div className="pl-sk pl-sk-h1 short" />
                <div className="pl-sk pl-sk-line" />
                <div className="pl-sk pl-sk-line short" />
              </div>
              <div className="pl-brief">
                <div className="pl-sk pl-sk-kicker" />
                <div className="pl-sk pl-sk-line" />
                <div className="pl-sk pl-sk-line" />
                <div className="pl-sk pl-sk-line short" />
                <div className="pl-sk pl-sk-line" />
              </div>
            </div>
            <div className="pl-river">
              {[0, 1, 2, 3, 4, 5].map((i) => (
                <div key={i} className="pl-story">
                  <div className="pl-sk pl-sk-kicker" />
                  <div className="pl-sk pl-sk-h3" />
                  <div className="pl-sk pl-sk-line short" />
                </div>
              ))}
            </div>
          </div>
        )}

        {/* ---- The front page ------------------------------------------- */}
        {showFeed && (lead || (front && hasBrief)) && (
          <section className={"pl-front" + (hasBrief ? "" : " no-brief")} aria-label="Top stories">
            {lead && <LeadStory item={lead} now={now} />}

            {hasBrief && data.brief && (
              <aside className="pl-brief" aria-labelledby="pl-brief-title">
                <h2 id="pl-brief-title" className="pl-brief-title">
                  Today&apos;s brief
                </h2>
                <p className="pl-brief-note">AI summary of today&apos;s headlines. Numbers open the source.</p>
                <ul className="pl-brief-list">
                  {data.brief.bullets.map((b, bi) => (
                    <li key={bi}>
                      <span>{b.text}</span>{" "}
                      <span className="pl-refs">
                        {b.item_ids.map((id) => {
                          const it = byId.get(id);
                          if (!it) return null;
                          const n = briefRefs.indexOf(id) + 1;
                          return (
                            <a
                              key={id}
                              className="pl-ref"
                              href={it.url}
                              target="_blank"
                              rel="noopener noreferrer"
                              title={`${it.title} — ${it.source}`}
                              aria-label={`Source ${n}: ${it.title} (${it.source})`}
                            >
                              {n}
                            </a>
                          );
                        })}
                      </span>
                    </li>
                  ))}
                </ul>
              </aside>
            )}

            {seconds.length > 0 && (
              <div className="pl-seconds">
                {seconds.map((it) => (
                  <Story key={it.id} item={it} now={now} level="second" />
                ))}
              </div>
            )}
          </section>
        )}

        {showFeed && river.length > 0 && (
          <section className="pl-river" aria-label={front ? "More stories" : "Stories"}>
            {river.map((it) => (
              <Story key={it.id} item={it} now={now} level="river" />
            ))}
          </section>
        )}

        {showFeed && (
          <Pager page={paged.page} pages={paged.pages} onChange={paged.setPage} top={listTop} label="News pages" />
        )}

        {showFeed && visible.length === 0 && (
          <div className="pl-empty">
            {filters.local && facet.local === 0 ? (
              <>
                <p className="pl-empty-title">
                  No local stories for {location} right now.
                </p>
                <p className="pl-empty-hint">
                  Pick a city (for example Chennai or Bengaluru) to see local hiring news.
                </p>
              </>
            ) : (
              <>
                <p className="pl-empty-title">No stories match these filters.</p>
                <p className="pl-empty-hint">Remove a filter or try a shorter search.</p>
              </>
            )}
            {chips.length > 0 && (
              <button type="button" className="pl-btn pl-btn-ink" onClick={clearAll}>
                Clear all filters
              </button>
            )}
          </div>
        )}
      </div>

      {/* ---- Continue the conversation ---------------------------------- */}
      <section className="pl-convo" aria-labelledby="pl-convo-title">
        <h2 id="pl-convo-title" className="pl-convo-title">
          {filters.type === "discussion" ? "More live threads on" : "Continue the conversation"}
          <span className="pl-convo-q">{convoQuery}</span>
        </h2>
        <div className="pl-convo-links">
          {conversationLinks(convoQuery).map((l) => (
            <a key={l.label} href={l.href} target="_blank" rel="noopener noreferrer" className="pl-convo-link">
              {l.label} <IconExternal width={14} height={14} />
            </a>
          ))}
        </div>
      </section>

      {data && data.sources.length > 0 && (
        <details className="pl-srcbox">
          <summary>News from {data.sources.filter((s) => s.ok).length} sources</summary>
          <p className="pl-sources">
            {data.sources.map((s) =>
              s.name === "Reddit" && !s.ok && (s.error ?? "").startsWith("Connect Reddit") ? (
                <a
                  key={s.name}
                  className="pl-src pl-src-connect"
                  href="https://www.reddit.com/prefs/apps"
                  target="_blank"
                  rel="noopener noreferrer"
                  title="Create a free Reddit 'script' app, then put REDDIT_CLIENT_ID and REDDIT_CLIENT_SECRET in backend/.env"
                >
                  {s.error}
                </a>
              ) : (
                <span
                  key={s.name}
                  className={"pl-src" + (s.ok ? "" : " failed")}
                  title={s.ok ? `${s.count} stories shown` : `Unavailable: ${s.error ?? "failed"}`}
                >
                  {s.name} {s.ok && <strong>{s.count}</strong>}
                </span>
              ),
            )}
          </p>
        </details>
      )}

      <p className="pl-credit">
        Headlines and short snippets come from each publisher&apos;s public RSS feed, Google News,
        Hacker News, dev.to, Lobsters and (when connected) Reddit. Every story links to its original
        source; we don&apos;t copy articles. The brief is AI-generated from headlines only and can be
        wrong — read the source. &ldquo;Continue the conversation&rdquo; links open each site&apos;s own search.
      </p>
    </div>
  );
}

/** Kicker above a headline: the section, plus Local / Discussion markers. */
function Kicker({ item }: { item: NewsItem }) {
  return (
    <p className="pl-kicker">
      <span>{item.category}</span>
      {item.local && (
        <span className="pl-k-local">
          <IconPin width={13} height={13} /> Local
        </span>
      )}
      {item.kind === "discussion" && (
        <span className="pl-k-disc">
          <IconComment width={13} height={13} /> Discussion
        </span>
      )}
    </p>
  );
}

function Byline({ item, now }: { item: NewsItem; now: number }) {
  const when = relTime(item.published_at, now);
  return (
    <p className="pl-meta">
      <a className="pl-source" href={item.source_url} target="_blank" rel="noopener noreferrer">
        {item.source}
      </a>
      {item.author && <span className="pl-author">by {item.author}</span>}
      {when && (
        <time dateTime={item.published_at} className="pl-time">
          {when}
        </time>
      )}
    </p>
  );
}

function Discussion({ item }: { item: NewsItem }) {
  if (item.kind !== "discussion") return null;
  return (
    <p className="pl-disc">
      <span className="pl-disc-stat">
        <IconUp width={15} height={15} /> {item.points ?? 0} <span className="pl-sr">points</span>
      </span>
      <span className="pl-disc-stat">
        <IconComment width={15} height={15} /> {item.comments ?? 0} <span className="pl-sr">comments</span>
      </span>
      {item.discussion_url && (
        <a className="pl-join" href={item.discussion_url} target="_blank" rel="noopener noreferrer">
          Join discussion <IconExternal width={13} height={13} />
        </a>
      )}
    </p>
  );
}

function StoryImage({ src, className }: { src: string | null; className: string }) {
  const [ok, setOk] = useState(true);
  if (!src || !ok) return null;
  return (
    <img
      className={className}
      src={src}
      alt=""
      loading="lazy"
      referrerPolicy="no-referrer"
      onError={() => setOk(false)}
    />
  );
}

function LeadStory({ item, now }: { item: NewsItem; now: number }) {
  return (
    <article className={"pl-lead" + (item.image ? " has-img" : "")}>
      <StoryImage src={item.image} className="pl-lead-img" />
      <Kicker item={item} />
      <h2 className="pl-lead-title">
        <a href={item.url} target="_blank" rel="noopener noreferrer">
          {item.title}
        </a>
      </h2>
      {item.snippet && <p className="pl-lead-dek">{item.snippet}</p>}
      <Byline item={item} now={now} />
      <Discussion item={item} />
    </article>
  );
}

function Story({ item, now, level }: { item: NewsItem; now: number; level: "second" | "river" }) {
  return (
    <article className={`pl-story pl-${level}`}>
      <div className="pl-story-text">
        <Kicker item={item} />
        <h3 className="pl-title">
          <a href={item.url} target="_blank" rel="noopener noreferrer">
            {item.title}
          </a>
        </h3>
        {item.snippet && <p className="pl-snippet">{item.snippet}</p>}
        <Byline item={item} now={now} />
        <Discussion item={item} />
      </div>
      <StoryImage src={item.image} className="pl-thumb" />
    </article>
  );
}
