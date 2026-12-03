// Job search API client (POST /jobs/search). Kept separate from api.ts so the
// job-board feature can evolve on its own. The backend fans the query out to
// several free job boards and returns one merged, de-duplicated list.
// API_BASE is not exported from api.ts, so the same value is defined here.
import { API_BASE } from "./config";

// ---- Shapes the backend returns (mirror of the Python response) ------------
export interface ParsedQuery {
  keywords: string;
  location: string | null;
  remote: boolean | null;
  level: string | null;
}

export type WorkMode = "Remote" | "Hybrid" | "On-site";
export type JobLevel = "Internship" | "Trainee" | "Fresher" | "Junior" | "Mid" | "Senior" | "Lead";
export type JobType = "Full-time" | "Part-time" | "Contract" | "Internship" | "Freelance";
/** Deterministic resume-vs-job label (only when resume_text was sent). */
export type FitLabel = "Strong fit" | "Good fit" | "Partial fit" | "Low fit";
export const FIT_LABELS: readonly FitLabel[] = ["Strong fit", "Good fit", "Partial fit", "Low fit"];
/** Can someone in India apply? Decided by the backend from the posting's text. */
export type IndiaEligibility = "Open to India" | "Region-restricted" | "Unclear";
export const INDIA_ELIGIBILITY: readonly IndiaEligibility[] = ["Open to India", "Unclear", "Region-restricted"];

export interface JobItem {
  id: string;
  title: string;
  company: string;
  location: string;
  remote: boolean;
  salary: string | null;
  /** YYYY-MM-DD */
  posted: string | null;
  url: string;
  source: string;
  source_url: string;
  tags: string[];
  snippet: string;
  /** 0–100 resume match, or null when no resume was sent */
  match: number | null;
  score: number;
  /** false when the source only gave a title/short blurb, not a full JD */
  has_description: boolean;
  // ---- Newer fields. Optional: an older backend may not send them yet. ----
  // Use normalizeJob() (src/jobs/filters.ts) to get concrete values.
  city?: string | null;
  country?: string | null;
  work_mode?: WorkMode | null;
  /** null = the posting doesn't say */
  level?: JobLevel | null;
  job_type?: JobType | null;
  /** One of FIELDS in src/jobs/filters.ts ("Other" by default) */
  field?: string;
  technologies?: string[];
  /** true when it comes straight from a company's own careers board */
  company_direct?: boolean;
  /** ISO datetime when the source gives a time of day; else null (use `posted`) */
  posted_at?: string | null;
  /** ISO — when the backend last saw this posting live */
  last_seen?: string | null;
  /** Only when resume_text was sent */
  fit_label?: FitLabel | null;
  /** Resume skills the job asks for (only when resume_text was sent, else []) */
  matched_skills?: string[];
  /** Skills the job asks for that the resume lacks (only when resume_text was sent, else []) */
  missing_skills?: string[];
  /** "Unclear" when missing */
  india_eligibility?: IndiaEligibility;
  /** The phrase from the posting that decided india_eligibility */
  eligibility_note?: string | null;
  /** The site that really lists the job when `source` is an aggregator
   *  (Google Jobs → "LinkedIn", "Naukri.com"; Jooble → its source). null otherwise. */
  publisher?: string | null;
  /** Other places to apply for the same posting (Google Jobs / merged duplicates). */
  apply_options?: ApplyOption[];
}

export interface ApplyOption {
  publisher: string | null;
  url: string;
}

/** Monthly usage of a quota-limited source (only when that source is configured). */
export interface SourceQuota {
  used: number;
  budget: number;
  /** YYYY-MM-DD — first day of next month */
  resets: string;
}

export interface JobSource {
  name: string;
  url: string;
  ok: boolean;
  count: number;
  error: string | null;
}

export interface JobSearchResult {
  query: string;
  parsed: ParsedQuery;
  jobs: JobItem[];
  sources: JobSource[];
  total: number;
  cached: boolean;
  note: string | null;
  /** Quick searches only: slower job sites are still arriving — search again to add them */
  partial?: boolean;
  /** Present only when a quota-limited source (JSearch / Google Jobs) is configured */
  quota?: { jsearch?: SourceQuota };
  /** ISO — when the data was fetched live / the cache was built (newer backends only) */
  fetched_at?: string;
}

/** A non-2xx response. `status` lets callers treat 404 ("endpoint not there yet") specially. */
export class ApiError extends Error {
  readonly status: number;
  constructor(status: number, message: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

/** true for a 404 — the backend doesn't have this endpoint yet. */
export function isNotFound(e: unknown): boolean {
  return e instanceof ApiError && e.status === 404;
}

// Pull a readable message out of a failed response (the backend sends {detail}).
async function readError(res: Response): Promise<string> {
  try {
    const data = await res.json();
    if (typeof data.detail === "string") return data.detail;
    return data.detail ? JSON.stringify(data.detail) : JSON.stringify(data);
  } catch {
    return `${res.status} ${res.statusText}`;
  }
}

// Search live job boards for a plain-English query. Sending the resume text
// lets the backend add a 0–100 `match` to each job. `quick` answers in ~3 s.
export async function searchJobs(
  query: string,
  resumeText: string | null,
  remoteOnly: boolean,
  limit = 200,
  quick = false,
): Promise<JobSearchResult> {
  const res = await fetch(`${API_BASE}/jobs/search`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      query,
      resume_text: resumeText,
      remote_only: remoteOnly,
      limit,
      quick,
    }),
  });
  if (!res.ok) throw new Error(await readError(res));
  return res.json();
}

// ---- POST /jobs/summarize: AI summary of one posting's description ---------
export interface JobSummary {
  overview: string;
  seniority: string | null;
  experience: string | null;
  employment_type: string | null;
  location: string | null;
  salary: string | null;
  responsibilities: string[];
  must_have: string[];
  nice_to_have: string[];
  tech_stack: string[];
  benefits: string[];
  tips: string[];
}

export interface JobFit {
  matched: string[];
  missing: string[];
  /** 0–100 */
  score: number;
  verdict: string;
}

export interface JobSummaryResult {
  id: string;
  /** false when the summary failed; `error` says why (the response is still 200) */
  ok: boolean;
  error: string | null;
  title: string;
  company: string;
  url: string;
  source: string;
  description: string;
  summary: JobSummary | null;
  /** null when no resume text was sent */
  fit: JobFit | null;
  cached: boolean;
}

// Summarise one job from the last search (looked up by its id). Sending the
// resume text adds a `fit` block (matched / missing skills + score).
export async function summarizeJob(
  id: string,
  resumeText: string | null,
): Promise<JobSummaryResult> {
  const res = await fetch(`${API_BASE}/jobs/summarize`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ id, resume_text: resumeText }),
  });
  if (!res.ok) throw new Error(await readError(res));
  return res.json();
}

// ---- Small guards for responses whose fields may be missing -----------------
const isObj = (v: unknown): v is Record<string, unknown> => typeof v === "object" && v !== null;
const str = (v: unknown): string | null => (typeof v === "string" && v.trim() ? v : null);
const strList = (v: unknown): string[] =>
  Array.isArray(v) ? v.filter((x): x is string => typeof x === "string" && x.trim() !== "") : [];
const jobList = (v: unknown): JobItem[] =>
  Array.isArray(v)
    ? v.filter((j): j is JobItem => isObj(j) && typeof j.id === "string" && typeof j.url === "string")
    : [];

// ---- POST /jobs/recommend: jobs that fit the resume, in three buckets -------
export type RecommendBucket = "strong" | "good" | "stretch";
export const RECOMMEND_BUCKETS: readonly RecommendBucket[] = ["strong", "good", "stretch"];

export interface RecommendProfile {
  titles: string[];
  skills: string[];
  level: string | null;
  location: string | null;
}

/** Normalised /jobs/recommend response (missing fields filled with safe defaults). */
export interface RecommendResult {
  /** false when the backend couldn't build recommendations; `error` says why (still 200) */
  ok: boolean;
  error: string | null;
  profile: RecommendProfile | null;
  buckets: Record<RecommendBucket, JobItem[]>;
  counts: Record<RecommendBucket, number>;
  /** ISO, or null if the backend didn't say */
  generated_at: string | null;
  /** ISO, or null if the backend didn't say */
  next_refresh_at: string | null;
  cached: boolean;
  /** Search phrases the backend ran for this resume ([] when not sent) */
  searched: string[];
  /** A short message from the backend to show above the results */
  note: string | null;
}

function normalizeRecommend(raw: unknown): RecommendResult {
  const r = isObj(raw) ? raw : {};
  const b = isObj(r.buckets) ? r.buckets : {};
  const c = isObj(r.counts) ? r.counts : {};
  const buckets = { strong: jobList(b.strong), good: jobList(b.good), stretch: jobList(b.stretch) };
  const count = (k: RecommendBucket) => {
    const n = c[k];
    return typeof n === "number" && Number.isFinite(n) && n >= 0 ? n : buckets[k].length;
  };
  const p = isObj(r.profile) ? r.profile : null;
  return {
    ok: r.ok !== false,
    error: str(r.error),
    profile: p
      ? { titles: strList(p.titles), skills: strList(p.skills), level: str(p.level), location: str(p.location) }
      : null,
    buckets,
    counts: { strong: count("strong"), good: count("good"), stretch: count("stretch") },
    generated_at: str(r.generated_at),
    next_refresh_at: str(r.next_refresh_at),
    cached: r.cached === true,
    searched: strList(r.searched),
    note: str(r.note),
  };
}

// Recommendations are rebuilt by the backend once per day per resume, or now
// when refresh=true. `location` (a city) narrows them; null = from the resume.
export async function recommend(
  resumeText: string,
  location: string | null,
  refresh: boolean,
): Promise<RecommendResult> {
  const res = await fetch(`${API_BASE}/jobs/recommend`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ resume_text: resumeText, location, refresh }),
  });
  if (!res.ok) throw new ApiError(res.status, await readError(res));
  return normalizeRecommend(await res.json());
}

// ---- POST /jobs/status: is a saved posting still open? ----------------------
export type PostingStatus = "open" | "closed" | "unknown";

export interface JobStatusItem {
  url: string;
  status: PostingStatus;
  reason: string;
}

export interface JobStatusResult {
  /** ISO, or null if the backend didn't say */
  checked_at: string | null;
  results: JobStatusItem[];
}

export async function checkJobStatus(jobs: { id: string | null; url: string }[]): Promise<JobStatusResult> {
  const res = await fetch(`${API_BASE}/jobs/status`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ jobs }),
  });
  if (!res.ok) throw new ApiError(res.status, await readError(res));
  const raw: unknown = await res.json();
  const r = isObj(raw) ? raw : {};
  const results: JobStatusItem[] = [];
  if (Array.isArray(r.results)) {
    for (const item of r.results) {
      if (!isObj(item) || typeof item.url !== "string") continue;
      const status: PostingStatus =
        item.status === "open" || item.status === "closed" ? item.status : "unknown";
      results.push({ url: item.url, status, reason: typeof item.reason === "string" ? item.reason : "" });
    }
  }
  return { checked_at: str(r.checked_at), results };
}
