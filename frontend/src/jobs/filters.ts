// Client-side faceted filtering for the Job Search page.
//
// - normalizeJob(): the ONE place that turns a backend job (whose newer fields
//   may be missing) into a Job with concrete values.
// - Filters: the active selections. Within one facet, selections are OR;
//   across facets they are AND.
// - facetCounts(): classic faceted-search counts — for each option, how many
//   jobs have that value AND pass every OTHER active filter.
// - filtersFromParams / filtersToParams: URL query-string round trip.
import {
  FIT_LABELS,
  INDIA_ELIGIBILITY,
  type ApplyOption,
  type FitLabel,
  type IndiaEligibility,
  type JobItem, type JobLevel, type JobType, type WorkMode } from "../jobsApi";
import { calendarDaysBetween, parseDay, parseInstant } from "./freshness";

export const FIELDS = [
  "Software Engineering",
  "Data & Analytics",
  "AI / ML",
  "DevOps & Cloud",
  "Cybersecurity",
  "QA & Testing",
  "Design (UI/UX)",
  "Product",
  "Marketing",
  "Sales & Business Dev",
  "Customer Support",
  "HR & Recruiting",
  "Finance & Accounting",
  "Operations",
  "Writing & Content",
  "Healthcare",
  "Education",
  "Legal",
  "Engineering (Core)",
  "Other",
] as const;

/** Fields that count as "tech" (used to decide whether to offer Hirist). */
export const TECH_FIELDS = new Set<string>([
  "Software Engineering",
  "Data & Analytics",
  "AI / ML",
  "DevOps & Cloud",
  "Cybersecurity",
  "QA & Testing",
]);

export const LEVELS: readonly JobLevel[] = [
  "Internship",
  "Trainee",
  "Fresher",
  "Junior",
  "Mid",
  "Senior",
  "Lead",
];
export const JOB_TYPES: readonly JobType[] = ["Full-time", "Part-time", "Contract", "Internship", "Freelance"];
export const WORK_MODES: readonly WorkMode[] = ["Remote", "Hybrid", "On-site"];
export const NOT_SPECIFIED = "Not specified";

export type PostedKey = "any" | "1" | "3" | "7" | "30";
export const POSTED_OPTIONS: { key: PostedKey; label: string; days: number | null }[] = [
  { key: "any", label: "Any time", days: null },
  { key: "1", label: "Last 24 hours", days: 1 },
  { key: "3", label: "Last 3 days", days: 3 },
  { key: "7", label: "Last 7 days", days: 7 },
  { key: "30", label: "Last 30 days", days: 30 },
];

/** A job with every optional field resolved to a concrete value. */
export interface Job extends JobItem {
  city: string | null;
  country: string | null;
  work_mode: WorkMode | null;
  level: JobLevel | null;
  job_type: JobType | null;
  field: string;
  technologies: string[];
  company_direct: boolean;
  posted_at: string | null;
  last_seen: string | null;
  fit_label: FitLabel | null;
  matched_skills: string[];
  missing_skills: string[];
  india_eligibility: IndiaEligibility;
  eligibility_note: string | null;
  publisher: string | null;
  apply_options: ApplyOption[];
  /** Whole days since `posted` / `posted_at` (0 = today), null when the date is unknown. */
  ageDays: number | null;
}

// ---- Normalisation ---------------------------------------------------------
function cleanStr(v: unknown): string | null {
  return typeof v === "string" && v.trim() ? v.trim() : null;
}

function oneOf<T extends string>(v: unknown, allowed: readonly T[]): T | null {
  if (typeof v !== "string") return null;
  const low = v.trim().toLowerCase();
  return allowed.find((a) => a.toLowerCase() === low) ?? null;
}

/** Days between a YYYY-MM-DD date and today (local time). */
export function ageInDays(posted: string | null | undefined, now = new Date()): number | null {
  if (!posted) return null;
  const [y, m, d] = posted.split("-").map(Number);
  if (!y || !m || !d) return null;
  const then = new Date(y, m - 1, d).getTime();
  const midnight = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
  return Math.max(0, Math.round((midnight - then) / 86_400_000));
}

/** Trimmed, case-insensitively de-duplicated strings ([] for anything that isn't an array). */
function cleanList(v: unknown): string[] {
  const seen = new Set<string>();
  const out: string[] = [];
  if (!Array.isArray(v)) return out;
  for (const t of v) {
    const s = cleanStr(t);
    if (s && !seen.has(s.toLowerCase())) {
      seen.add(s.toLowerCase());
      out.push(s);
    }
  }
  return out;
}

/** Valid http(s) apply links only, de-duplicated by URL, at most 5 ([] for anything else). */
export function cleanApplyOptions(v: unknown): ApplyOption[] {
  const out: ApplyOption[] = [];
  if (!Array.isArray(v)) return out;
  const seen = new Set<string>();
  for (const o of v) {
    if (!o || typeof o !== "object") continue;
    const url = cleanStr((o as { url?: unknown }).url);
    if (!url || !/^https?:\/\//i.test(url) || seen.has(url)) continue;
    seen.add(url);
    out.push({ publisher: cleanStr((o as { publisher?: unknown }).publisher), url });
    if (out.length >= 5) break;
  }
  return out;
}

/** The platform a job is really listed on: its publisher (LinkedIn, Naukri.com…) or its source. */
export function platformOf(j: Pick<JobItem, "publisher" | "source">): string {
  return cleanStr(j.publisher) ?? j.source;
}

export function normalizeJob(j: JobItem, now = new Date()): Job {
  const technologies = cleanList(j.technologies);
  const postedAt = cleanStr(j.posted_at);
  // Day-precision age from `posted`; fall back to the day of `posted_at`.
  let ageDays = ageInDays(j.posted, now);
  if (ageDays == null) {
    const d = parseInstant(postedAt) ?? parseDay(postedAt);
    if (d) ageDays = Math.max(0, calendarDaysBetween(d, now));
  }
  // Older backends only send `remote: boolean` — that's real data, so use it
  // when work_mode is missing. Nothing else is guessed.
  const mode = oneOf(j.work_mode, WORK_MODES) ?? (j.remote ? "Remote" : null);
  return {
    ...j,
    tags: Array.isArray(j.tags) ? j.tags : [],
    city: cleanStr(j.city),
    country: cleanStr(j.country),
    work_mode: mode,
    level: oneOf(j.level, LEVELS),
    job_type: oneOf(j.job_type, JOB_TYPES),
    field: oneOf(j.field, FIELDS) ?? "Other",
    technologies,
    company_direct: j.company_direct === true,
    posted_at: postedAt,
    last_seen: cleanStr(j.last_seen),
    fit_label: oneOf(j.fit_label, FIT_LABELS),
    matched_skills: cleanList(j.matched_skills),
    missing_skills: cleanList(j.missing_skills),
    india_eligibility: oneOf(j.india_eligibility, INDIA_ELIGIBILITY) ?? "Unclear",
    eligibility_note: cleanStr(j.eligibility_note),
    publisher: cleanStr(j.publisher),
    apply_options: cleanApplyOptions(j.apply_options),
    ageDays,
  };
}

export function hasSalary(j: Job): boolean {
  return typeof j.salary === "string" && j.salary.trim() !== "";
}

// ---- Filter state ------------------------------------------------------------
export type MultiFacet = "eligible" | "country" | "city" | "mode" | "level" | "type" | "field" | "tech" | "source";
export type ToggleKey = "direct" | "salary" | "ai";
export type FacetKey = MultiFacet | ToggleKey | "posted";

export const MULTI_FACETS: readonly MultiFacet[] = [
  "eligible",
  "country",
  "city",
  "mode",
  "level",
  "type",
  "field",
  "tech",
  "source",
];
export const TOGGLES: readonly ToggleKey[] = ["direct", "salary", "ai"];

export const FACET_LABEL: Record<FacetKey, string> = {
  eligible: "Who can apply",
  country: "Country",
  city: "City",
  mode: "Work mode",
  level: "Experience",
  type: "Job type",
  field: "Field",
  tech: "Technology",
  source: "Platform",
  posted: "Posted",
  direct: "Company direct only",
  salary: "Salary shown only",
  ai: "Has AI summary",
};

export interface Filters {
  /** India eligibility. Unlike other facets its default is NOT empty (see DEFAULT_ELIGIBLE). */
  eligible: string[];
  country: string[];
  city: string[];
  mode: string[];
  level: string[];
  type: string[];
  field: string[];
  tech: string[];
  source: string[];
  posted: PostedKey;
  direct: boolean;
  salary: boolean;
  ai: boolean;
}

/** Default "Who can apply": region-restricted jobs are hidden until the user opts in. */
export const DEFAULT_ELIGIBLE: readonly IndiaEligibility[] = ["Open to India", "Unclear"];

/** The filter state with nothing chosen by the user (= the defaults). */
export const EMPTY_FILTERS: Filters = {
  eligible: [...DEFAULT_ELIGIBLE],
  country: [],
  city: [],
  mode: [],
  level: [],
  type: [],
  field: [],
  tech: [],
  source: [],
  posted: "any",
  direct: false,
  salary: false,
  ai: false,
};

/** The values a job contributes to one multi-select facet. */
export function facetValues(j: Job, facet: MultiFacet): string[] {
  switch (facet) {
    case "eligible":
      return [j.india_eligibility];
    case "country":
      return j.country ? [j.country] : [];
    case "city":
      return j.city ? [j.city] : [];
    case "mode":
      return j.work_mode ? [j.work_mode] : [];
    case "level":
      return [j.level ?? NOT_SPECIFIED];
    case "type":
      return [j.job_type ?? NOT_SPECIFIED];
    case "field":
      return [j.field];
    case "tech":
      return j.technologies;
    case "source": {
      const p = platformOf(j); // "LinkedIn" / "Naukri.com" for Google Jobs postings
      return p ? [p] : [];
    }
  }
}

function toggleHolds(j: Job, key: ToggleKey): boolean {
  if (key === "direct") return j.company_direct;
  if (key === "salary") return hasSalary(j);
  return j.has_description === true;
}

function postedHolds(j: Job, key: PostedKey): boolean {
  if (key === "any") return true;
  // Dates are day-precision, so "24 hours" means today or yesterday.
  return j.ageDays != null && j.ageDays <= Number(key);
}

const low = (s: string) => s.toLowerCase();

/** Does the job pass every active filter, ignoring the `except` facet? */
export function matches(j: Job, f: Filters, except: FacetKey | null = null): boolean {
  for (const facet of MULTI_FACETS) {
    if (facet === except) continue;
    const sel = f[facet];
    if (sel.length === 0) continue;
    const want = new Set(sel.map(low));
    if (!facetValues(j, facet).some((v) => want.has(low(v)))) return false;
  }
  if (except !== "posted" && !postedHolds(j, f.posted)) return false;
  for (const t of TOGGLES) {
    if (t !== except && f[t] && !toggleHolds(j, t)) return false;
  }
  return true;
}

export function applyFilters(jobs: Job[], f: Filters): Job[] {
  return jobs.filter((j) => matches(j, f));
}

export interface FacetOption {
  value: string;
  count: number;
}

/**
 * For each value of `facet`: how many jobs have it AND pass every other active
 * filter. Values are grouped case-insensitively (first-seen spelling wins).
 * Sorted by count desc, then name.
 */
export function facetCounts(jobs: Job[], f: Filters, facet: MultiFacet): FacetOption[] {
  const map = new Map<string, FacetOption>();
  for (const j of jobs) {
    if (!matches(j, f, facet)) continue;
    const seen = new Set<string>();
    for (const v of facetValues(j, facet)) {
      const k = low(v);
      if (seen.has(k)) continue;
      seen.add(k);
      const cur = map.get(k);
      if (cur) cur.count++;
      else map.set(k, { value: v, count: 1 });
    }
  }
  return [...map.values()].sort((a, b) => b.count - a.count || a.value.localeCompare(b.value));
}

export function postedCounts(jobs: Job[], f: Filters): Record<PostedKey, number> {
  const out: Record<PostedKey, number> = { any: 0, "1": 0, "3": 0, "7": 0, "30": 0 };
  for (const j of jobs) {
    if (!matches(j, f, "posted")) continue;
    for (const o of POSTED_OPTIONS) if (postedHolds(j, o.key)) out[o.key]++;
  }
  return out;
}

export function toggleCounts(jobs: Job[], f: Filters): Record<ToggleKey, number> {
  const out: Record<ToggleKey, number> = { direct: 0, salary: 0, ai: 0 };
  for (const j of jobs) {
    for (const t of TOGGLES) if (matches(j, f, t) && toggleHolds(j, t)) out[t]++;
  }
  return out;
}

/** true when "Who can apply" is exactly the default (order/case-insensitive). */
export function isDefaultEligible(f: Filters): boolean {
  const cur = new Set(f.eligible.map(low));
  return cur.size === DEFAULT_ELIGIBLE.length && DEFAULT_ELIGIBLE.every((v) => cur.has(low(v)));
}

/**
 * Region-restricted jobs that pass every other filter but are hidden by
 * "Who can apply" (an empty selection shows everything, like other facets).
 */
export function regionHiddenCount(jobs: Job[], f: Filters): number {
  if (f.eligible.length === 0 || isSelected(f, "eligible", "Region-restricted")) return 0;
  return jobs.filter((j) => j.india_eligibility === "Region-restricted" && matches(j, f, "eligible")).length;
}

/** Number of active selections (each value, plus posted and each toggle). "Who can apply" counts once, and only when changed. */
export function activeCount(f: Filters): number {
  let n = isDefaultEligible(f) ? 0 : 1;
  for (const facet of MULTI_FACETS) if (facet !== "eligible") n += f[facet].length;
  if (f.posted !== "any") n++;
  for (const t of TOGGLES) if (f[t]) n++;
  return n;
}

export function toggleValue(f: Filters, facet: MultiFacet, value: string): Filters {
  const cur = f[facet];
  const has = cur.some((v) => low(v) === low(value));
  return { ...f, [facet]: has ? cur.filter((v) => low(v) !== low(value)) : [...cur, value] };
}

export function isSelected(f: Filters, facet: MultiFacet, value: string): boolean {
  return f[facet].some((v) => low(v) === low(value));
}

// ---- URL round trip ------------------------------------------------------------
// Multi values are comma-joined (?level=Fresher,Internship). A literal comma or
// percent inside a value is escaped so it survives the split.
const escVal = (v: string) => v.replace(/%/g, "%25").replace(/,/g, "%2C");
function unescVal(v: string): string {
  try {
    return decodeURIComponent(v);
  } catch {
    return v;
  }
}

const POSTED_KEYS = new Set<string>(POSTED_OPTIONS.map((o) => o.key));

/** Every query-string key the filters own (q and sort are not among them). */
export const FILTER_PARAM_KEYS: readonly string[] = [...MULTI_FACETS, "posted", ...TOGGLES];

export function filtersFromParams(sp: URLSearchParams): Filters {
  const f: Filters = { ...EMPTY_FILTERS };
  for (const facet of MULTI_FACETS) {
    const raw = sp.get(facet);
    if (facet === "eligible") {
      // Missing → default; "any" → no restriction; else only the known values.
      if (raw === "any") f.eligible = [];
      else if (raw) {
        const vals = INDIA_ELIGIBILITY.filter((v) => raw.split(",").some((p) => low(unescVal(p).trim()) === low(v)));
        f.eligible = vals.length ? [...vals] : [...DEFAULT_ELIGIBLE];
      }
      continue;
    }
    if (!raw) continue;
    const seen = new Set<string>();
    const vals: string[] = [];
    for (const part of raw.split(",")) {
      const v = unescVal(part).trim();
      if (v && !seen.has(low(v))) {
        seen.add(low(v));
        vals.push(v);
      }
    }
    f[facet] = vals;
  }
  const posted = sp.get("posted");
  if (posted && POSTED_KEYS.has(posted)) f.posted = posted as PostedKey;
  for (const t of TOGGLES) f[t] = sp.get(t) === "1";
  return f;
}

/** Copy of `base` with every filter key replaced by `f` (other keys kept). */
export function filtersToParams(f: Filters, base?: URLSearchParams): URLSearchParams {
  const sp = new URLSearchParams(base);
  for (const k of FILTER_PARAM_KEYS) sp.delete(k);
  for (const facet of MULTI_FACETS) {
    if (facet === "eligible") {
      // Only written when it differs from the default; empty = "any".
      if (!isDefaultEligible(f)) sp.set("eligible", f.eligible.length ? f.eligible.map(escVal).join(",") : "any");
      continue;
    }
    if (f[facet].length) sp.set(facet, f[facet].map(escVal).join(","));
  }
  if (f.posted !== "any") sp.set("posted", f.posted);
  for (const t of TOGGLES) if (f[t]) sp.set(t, "1");
  return sp;
}

/** Order-insensitive identity of a filter set (for saved searches). */
export function filtersKey(f: Filters): string {
  const sorted: Filters = { ...f };
  for (const facet of MULTI_FACETS) sorted[facet] = [...f[facet]].map(low).sort();
  return filtersToParams(sorted).toString();
}
