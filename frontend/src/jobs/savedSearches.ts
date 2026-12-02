// Saved job searches (query + filters) with "new since last visit".
// Stored in this browser only (localStorage). Every access is wrapped in
// try/catch: storage can be unavailable (private mode, blocked site data).

const KEY = "resume-ai:saved-searches";
export const MAX_SAVED = 12;
/** Cap on remembered job ids per search, so storage stays small. */
const MAX_SEEN = 1500;

export interface SavedSearch {
  id: string;
  /** The search text. */
  q: string;
  /** Filter query string (no q / sort), e.g. "city=Chennai&level=Fresher". */
  filters: string;
  /** Sort at save time ("" = default). */
  sort: string;
  /** Job ids the user has already seen for this search. */
  seen: string[];
  /** New jobs found at the last check (not yet viewed), or 0. */
  newCount: number;
  createdAt: string;
  /** ISO time the user last viewed this search's results. */
  lastViewedAt: string;
}

function isSaved(x: unknown): x is SavedSearch {
  if (!x || typeof x !== "object") return false;
  const o = x as Record<string, unknown>;
  return (
    typeof o.id === "string" &&
    typeof o.q === "string" &&
    typeof o.filters === "string" &&
    Array.isArray(o.seen)
  );
}

export function readSaved(): SavedSearch[] {
  try {
    const raw = localStorage.getItem(KEY);
    if (!raw) return [];
    const parsed: unknown = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    return parsed.filter(isSaved).map((s) => ({
      ...s,
      sort: typeof s.sort === "string" ? s.sort : "",
      seen: s.seen.filter((v): v is string => typeof v === "string"),
      newCount: typeof s.newCount === "number" ? s.newCount : 0,
      createdAt: typeof s.createdAt === "string" ? s.createdAt : "",
      lastViewedAt: typeof s.lastViewedAt === "string" ? s.lastViewedAt : "",
    }));
  } catch {
    return [];
  }
}

/** Returns false when the browser refused to store it. */
export function writeSaved(list: SavedSearch[]): boolean {
  try {
    localStorage.setItem(KEY, JSON.stringify(list.slice(0, MAX_SAVED)));
    return true;
  } catch {
    return false;
  }
}

export function sameQuery(a: string, b: string): boolean {
  return a.trim().toLowerCase() === b.trim().toLowerCase();
}

export function newId(): string {
  return typeof crypto !== "undefined" && typeof crypto.randomUUID === "function"
    ? crypto.randomUUID()
    : `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
}

/** Add ids to a seen list (most recent kept when over the cap). */
export function mergeSeen(seen: string[], ids: Iterable<string>): string[] {
  const set = new Set(seen);
  for (const id of ids) set.add(id);
  const all = [...set];
  return all.length > MAX_SEEN ? all.slice(all.length - MAX_SEEN) : all;
}
