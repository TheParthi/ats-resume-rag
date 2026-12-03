import { useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import { useSearchParams } from "react-router-dom";
import { useResume } from "../context/ResumeContext";
import Pager from "../components/Pager";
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

  // Drawer (narrow screens): focus it, close on Escape or when the window widens.
  useEffect(() => {
    if (!drawerOpen) return;
    drawerRef.current?.focus();
    const mq = window.matchMedia("(min-width: 1100px)");
    const onWide = () => {
      if (mq.matches) setDrawerOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setDrawerOpen(false);
    };
    mq.addEventListener("change", onWide);
    window.addEventListener("keydown", onKey);
    return () => {
      mq.removeEventListener("change", onWide);
      window.removeEventListener("keydown", onKey);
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

  // Rendered twice (sidebar on wide screens, drawer on narrow) — ids get a suffix.
  const filterPanel = (where: "side" | "drawer") => (
    <div className="pl-filters">
      <div className="pl-f-head">
        <span className="pl-f-title">Filters</span>
        {chips.length > 0 && (
          <button type="button" className="pl-link-btn" onClick={clearAll}>
            Clear all
          </button>
        )}
      </div>

      <div className="pl-f-section">
        <label htmlFor={`pl-search-${where}`} className="pl-f-label">
          Search
        </label>
        <input
          id={`pl-search-${where}`}
          type="search"
          className="pl-f-search"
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
              name={`pl-type-${where}`}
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
              name={`pl-time-${where}`}
              checked={filters.time === o.key}
              onChange={() => update({ time: o.key })}
            />
            <span>{o.label}</span>
            <span className="pl-f-count">{facet.time[o.key]}</span>
          </label>
        ))}
      </fieldset>

      <div className="pl-f-section">
        <label className="pl-f-opt pl-f-toggle">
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
        <legend className="pl-f-label">Category</legend>
        {CATEGORY_KEYS.map((c) => (
          <label key={c.key} className="pl-f-opt">
            <input
              type="checkbox"
              checked={filters.cats.includes(c.key)}
              onChange={() => update({ cats: toggle(filters.cats, c.key) })}
            />
            <span>{c.label}</span>
            <span className="pl-f-count">{facet.cats[c.key]}</span>
          </label>
        ))}
      </fieldset>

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
      </fieldset>
    </div>
  );

  return (
    <div className="pl-page">
      <header className="page-head pl-head">
        <div>
          <h1>Pulse</h1>
          <p>Live job-market and tech news, plus what developers are discussing — tap any story to read it at the source.</p>
        </div>
        <div className="pl-live">
          <span className="pl-live-dot" aria-hidden="true" />
          <span>
            Live
            {data?.generated_at && <> · updated {relTime(data.generated_at, now)}</>}
          </span>
          <button
            type="button"
            className="btn pl-refresh"
            onClick={() => setReload((r) => ({ n: r.n + 1, refresh: true }))}
            disabled={loading}
          >
            {loading ? "Loading…" : "Refresh"}
          </button>
        </div>
      </header>

      <section className="pl-loc" aria-label="Location">
        {editing ? (
          <form className="pl-loc-form" onSubmit={chooseLocation}>
            <label htmlFor="pl-loc-input" className="pl-loc-label">
              City or country
            </label>
            <input
              id="pl-loc-input"
              ref={inputRef}
              className="pl-loc-input"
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
            <button type="submit" className="btn pl-loc-go">
              Show news
            </button>
            <button type="button" className="btn btn-ghost" onClick={() => setEditing(false)}>
              Cancel
            </button>
          </form>
        ) : (
          <p className="pl-loc-line">
            Showing news for <strong>{location}</strong>
            {locationSource === "resume" && <span className="pl-loc-hint"> (from your resume)</span>}
            {" · "}
            <button
              type="button"
              className="pl-link-btn"
              onClick={() => {
                setDraft(location);
                setEditing(true);
              }}
            >
              change
            </button>
          </p>
        )}
      </section>

      {failed && (
        <div className="banner error pl-error" role="alert">
          <span>{error ?? data?.error ?? "Could not load news right now."}</span>
          <button
            type="button"
            className="btn pl-retry"
            onClick={() => setReload((r) => ({ n: r.n + 1, refresh: false }))}
          >
            Retry
          </button>
        </div>
      )}

      {showFeed && data.brief && data.brief.bullets.length > 0 && (
        <section className="card pl-brief" aria-labelledby="pl-brief-title">
          <h2 id="pl-brief-title">Today&apos;s brief</h2>
          <p className="pl-brief-note">AI summary of today&apos;s headlines — tap a source to read the original.</p>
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
        </section>
      )}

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

      <section className="pl-convo" aria-label="Continue the conversation">
        <span className="pl-convo-label">
          {filters.type === "discussion" ? "More live threads on" : "Continue the conversation"}:{" "}
          <strong>{convoQuery}</strong>
        </span>
        <span className="pl-convo-links">
          {conversationLinks(convoQuery).map((l) => (
            <a key={l.label} href={l.href} target="_blank" rel="noopener noreferrer" className="pl-convo-link">
              {l.label} ↗
            </a>
          ))}
        </span>
      </section>

      <div className="pl-layout">
        <aside className="pl-side" aria-label="Filters">
          {filterPanel("side")}
        </aside>

        {drawerOpen && (
          <div className="pl-drawer-backdrop" onClick={() => setDrawerOpen(false)} aria-hidden="true" />
        )}
        {drawerOpen && (
          <aside
            className="pl-drawer"
            aria-label="Filters"
            role="dialog"
            aria-modal="true"
            tabIndex={-1}
            ref={drawerRef}
          >
            {filterPanel("drawer")}
            <button type="button" className="btn btn-primary pl-drawer-done" onClick={() => setDrawerOpen(false)}>
              Show {visible.length} {visible.length === 1 ? "story" : "stories"}
            </button>
          </aside>
        )}

        <div className="pl-main" ref={listTop}>
          <div className="pl-bar">
            <button
              type="button"
              className="btn pl-open-filters"
              aria-expanded={drawerOpen}
              onClick={() => setDrawerOpen(true)}
            >
              Filters{chips.length > 0 ? ` (${chips.length})` : ""}
            </button>
            <p className="pl-status" aria-live="polite">
              {loading
                ? "Loading stories…"
                : showFeed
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
                  {c.label} <span aria-hidden="true">×</span>
                </button>
              ))}
              <button type="button" className="pl-link-btn" onClick={clearAll}>
                Clear all
              </button>
            </div>
          )}

          {loading && (
            <div className="pl-grid" aria-hidden="true">
              {[0, 1, 2, 3, 4, 5].map((i) => (
                <article key={i} className="pl-card pl-skeleton">
                  <div className="pl-sk pl-sk-chip" />
                  <div className="pl-sk" />
                  <div className="pl-sk pl-sk-short" />
                  <div className="pl-sk pl-sk-meta" />
                </article>
              ))}
            </div>
          )}

          {showFeed && visible.length > 0 && (
            <div className="pl-grid">
              {paged.shown.map((it) => (
                <PulseCard key={it.id} item={it} now={now} />
              ))}
            </div>
          )}

          {showFeed && (
            <Pager page={paged.page} pages={paged.pages} onChange={paged.setPage} top={listTop} label="News pages" />
          )}

          {showFeed && visible.length === 0 && (
            <div className="pl-empty">
              {filters.local && facet.local === 0 ? (
                <>
                  <p>
                    No local stories for <strong>{location}</strong> right now.
                  </p>
                  <p className="pl-empty-hint">
                    Pick a city (for example Chennai or Bengaluru) to see local hiring news.
                  </p>
                </>
              ) : (
                <p>No stories match these filters.</p>
              )}
              {chips.length > 0 && (
                <button type="button" className="btn pl-empty-clear" onClick={clearAll}>
                  Clear all filters
                </button>
              )}
            </div>
          )}
        </div>
      </div>

      <p className="pl-credit">
        Headlines and short snippets come from each publisher&apos;s public RSS feed, Google News,
        Hacker News, dev.to, Lobsters and (when connected) Reddit. Every story links to its original
        source; we don&apos;t copy articles. The brief is AI-generated from headlines only and can be
        wrong — read the source. &ldquo;Continue the conversation&rdquo; links open each site&apos;s own search.
      </p>
    </div>
  );
}

function PulseCard({ item, now }: { item: NewsItem; now: number }) {
  const [imgOk, setImgOk] = useState(true);
  const showImg = !!item.image && imgOk;
  const when = relTime(item.published_at, now);
  const isDiscussion = item.kind === "discussion";

  return (
    <article className={"pl-card" + (showImg ? " has-img" : "")}>
      {showImg && (
        <img
          className="pl-thumb"
          src={item.image ?? undefined}
          alt=""
          loading="lazy"
          referrerPolicy="no-referrer"
          onError={() => setImgOk(false)}
        />
      )}
      <div className="pl-body">
        <div className="pl-chips">
          <span className="pl-chip">{item.category}</span>
          {item.local && <span className="pl-chip pl-chip-local">Local</span>}
          {isDiscussion && <span className="pl-chip pl-chip-disc">Discussion</span>}
        </div>

        <h3 className="pl-title">
          <a href={item.url} target="_blank" rel="noopener noreferrer">
            {item.title}
          </a>
        </h3>
        {item.snippet && <p className="pl-snippet">{item.snippet}</p>}

        <div className="pl-meta">
          <a className="pl-source" href={item.source_url} target="_blank" rel="noopener noreferrer">
            {item.source}
          </a>
          {item.author && <span className="pl-author">by {item.author}</span>}
          {when && (
            <time dateTime={item.published_at} className="pl-time">
              {when}
            </time>
          )}
        </div>

        {isDiscussion && (
          <div className="pl-disc">
            <span className="pl-disc-stats">
              {item.points ?? 0} points · {item.comments ?? 0} comments
            </span>
            {item.discussion_url && (
              <a
                className="pl-join"
                href={item.discussion_url}
                target="_blank"
                rel="noopener noreferrer"
              >
                Join discussion ↗
              </a>
            )}
          </div>
        )}
      </div>
    </article>
  );
}
