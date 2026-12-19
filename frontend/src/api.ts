// All calls to the FastAPI backend live here, so the UI components stay clean.
// The backend runs on port 8000 (see backend/app/main.py); it allows this
// dev server (http://localhost:5173) via CORS.
import { API_BASE } from "./config";
import { announceGate, apiHeaders } from "./auth/apiFetch";
import type { ResumeDocument } from "./resumeModel";

// ---- Shapes the backend returns (mirror of the Python responses) -----------
export interface ParseResult {
  filename: string;
  format: string;
  pages: number;
  char_count: number;
  word_count: number;
  needs_ocr: boolean;
  text: string;
  /** Anything that couldn't be read reliably (hidden text, header contact details, two columns…) */
  warnings?: { code: string; message: string }[];
  /** What was found in the resume, for the visitor to check */
  details?: ResumeDetails;
}

export interface ResumeDetails {
  name: string;
  email: string;
  phone: string;
  location: string;
  links: string[];
  sections: string[];
  jobs: { role: string; company: string; start: string; end: string | null; points: number }[];
  experience_months: number;
}

export type Status = "MATCHED" | "PARTIAL" | "UNVERIFIED" | "MISSING";

export interface Evidence {
  text: string;
  score: number;
}

export interface Requirement {
  requirement: string;
  status: Status;
  score: number;
  evidence: Evidence[];
  reason?: string;
  fix?: string;
  priority?: "must" | "nice";
}

export interface MatchResult {
  /** null when the job description has no recognisable requirements */
  fit_percent: number | null;
  must?: { total: number; met: number; percent: number | null } | null;
  nice?: { total: number; met: number; percent: number | null } | null;
  categories?: Category[];
  note?: string;
  counts: Record<Status, number>;
  requirements: Requirement[];
  judge?: string;
  llm_error?: string;
}

// Pull a readable message out of a failed response (the backend sends {detail}).
async function readError(res: Response): Promise<string> {
  try {
    const data = await res.json();
    return data.detail || JSON.stringify(data);
  } catch {
    return `${res.status} ${res.statusText}`;
  }
}

// POST a resume file to /parse and get its extracted text + metadata back.
// `onProgress` gets the real upload percentage (fetch can't report it, so this uses XHR).
export function parseResume(
  file: Blob,
  name: string,
  onProgress: (percent: number) => void,
  path = "/parse",
): Promise<ParseResult> {
  const form = new FormData();
  form.append("file", file, name);
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", `${API_BASE}${path}`);
    xhr.withCredentials = true; // the sign-in cookie (see auth/apiFetch.ts)
    for (const [k, v] of Object.entries(apiHeaders("POST"))) xhr.setRequestHeader(k, v);
    xhr.timeout = 120_000;
    xhr.upload.onprogress = (e) => {
      if (e.lengthComputable) onProgress(Math.round((e.loaded / e.total) * 100));
    };
    xhr.onload = async () => {
      const res = new Response(xhr.responseText, { status: xhr.status });
      if (!res.ok) void announceGate(res);
      if (!res.ok) reject(new UploadError(await readError(res), xhr.status));
      else resolve(await res.json());
    };
    xhr.onerror = () => reject(new UploadError("no connection", 0));
    xhr.ontimeout = () => reject(new UploadError("took too long", 0));
    xhr.send(form);
  });
}

/** status 0 = the server was never reached. */
export class UploadError extends Error {
  readonly status: number;
  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

// ---- Resume-only ATS score (no JD needed) ----------------------------------
export interface Check {
  kind?: "points" | "penalty";
  points: number;
  earned: number;
  ok: boolean;
  reason: string;
  fix: string;
  evidence: string[];
}

export interface Category {
  name: string;
  /** null = not scored; `state` says why */
  score: number | null;
  state?: "scored" | "not_applicable" | "insufficient";
  detail: string;
  checks?: Check[];
}

export interface ScoreResult {
  version?: string;
  /** the ATS compatibility score; null when the resume can't be judged */
  ats_score: number | null;
  word_count: number;
  categories: Category[];
  suggestions: string[];
  llm_error?: string;
}

// POST the resume text to /score and get the standalone ATS score back.
export async function scoreResume(
  resumeText: string,
  file?: { warnings: string[]; pages: number | null },
): Promise<ScoreResult> {
  const res = await fetch(`${API_BASE}/score`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ resume_text: resumeText, warnings: file?.warnings ?? null, pages: file?.pages ?? null }),
  });
  if (!res.ok) throw new Error(await readError(res));
  return res.json();
}

// POST the resume text + job description to /match and get the graded result.
export async function matchResume(
  resumeText: string,
  jdText: string
): Promise<MatchResult> {
  const res = await fetch(`${API_BASE}/match`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ resume_text: resumeText, jd_text: jdText }),
  });
  if (!res.ok) throw new Error(await readError(res));
  return res.json();
}

// ---- Keyword gap (resume vs JD keywords) ------------------------------------
export interface KeywordGap {
  coverage_percent: number;
  total: number;
  present: string[];
  missing: string[];
  /** keyword → the resume line that proves it */
  evidence?: Record<string, string>;
}

export async function keywordGap(
  resumeText: string,
  jdText: string
): Promise<KeywordGap> {
  const res = await fetch(`${API_BASE}/keywords`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ resume_text: resumeText, jd_text: jdText }),
  });
  if (!res.ok) throw new Error(await readError(res));
  return res.json();
}

// ---- Cover letter -----------------------------------------------------------
export interface CoverLetterResult {
  cover_letter: string;
  /** tools or numbers in the letter that the resume doesn't show */
  check?: string[];
}

export async function coverLetter(
  resumeText: string,
  jdText = "",
  tone = "professional"
): Promise<CoverLetterResult> {
  const res = await fetch(`${API_BASE}/cover-letter`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ resume_text: resumeText, jd_text: jdText, tone }),
  });
  if (!res.ok) throw new Error(await readError(res));
  return res.json();
}

// ---- Interview prep ---------------------------------------------------------
export interface InterviewQuestion {
  question: string;
  type: string;
  tip: string;
}
export interface InterviewResult {
  questions: InterviewQuestion[];
}

export async function interviewPrep(
  resumeText: string,
  jdText = ""
): Promise<InterviewResult> {
  const res = await fetch(`${API_BASE}/interview`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ resume_text: resumeText, jd_text: jdText }),
  });
  if (!res.ok) throw new Error(await readError(res));
  return res.json();
}

// ---- Career stories (daily community feed: Reddit, HN, dev.to + a resume tip)
export interface Story {
  title: string;
  url: string;
  author: string;
  author_url: string;
  /** e.g. "Reddit · r/jobs", "Hacker News", "dev.to" */
  source: string;
  source_url: string;
  cover_image: string | null;
  description: string;
  published: string;
  /** e.g. "120 upvotes · 45 comments" or "5 min read" */
  meta?: string | null;
  reading_minutes?: number | null;
}

export interface StoriesResult {
  tip_of_the_day: string;
  stories: Story[];
  source: string;
  source_url: string;
  sources?: { name: string; url: string; ok: boolean }[];
  updated_for: string;
  error?: string;
}

// GET /stories — the backend caches this per day, so calling on mount is cheap.
export async function getStories(): Promise<StoriesResult> {
  const res = await fetch(`${API_BASE}/stories`);
  if (!res.ok) throw new Error(await readError(res));
  return res.json();
}

// ---- /v2: the same features, taking the shared ResumeDocument ----------------
export class V2Unavailable extends Error {}

async function v2<T>(path: string, body: unknown): Promise<T> {
  const res = await fetch(`${API_BASE}/v2${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (res.status === 404) throw new V2Unavailable();
  if (!res.ok) throw new Error(await readError(res));
  return res.json();
}

/** Uses /v2 when the resume has a document; falls back to the old endpoint otherwise. */
async function either<T>(doc: ResumeDocument | null | undefined, path: string, body: object, old: () => Promise<T>): Promise<T> {
  if (doc) {
    try {
      return await v2<T>(path, { resume: doc, ...body });
    } catch (e) {
      if (!(e instanceof V2Unavailable)) throw e;
    }
  }
  return old();
}

export const scoreDoc = (doc: ResumeDocument | null | undefined, text: string, file?: { warnings: string[]; pages: number | null }) =>
  either<ScoreResult>(doc, "/scores", {}, () => scoreResume(text, file));
export const matchDoc = (doc: ResumeDocument | null | undefined, text: string, jd: string) =>
  either<MatchResult>(doc, "/matches", { job: { text: jd } }, () => matchResume(text, jd));
export const keywordsDoc = (doc: ResumeDocument | null | undefined, text: string, jd: string) =>
  either<KeywordGap>(doc, "/keywords", { job: { text: jd } }, () => keywordGap(text, jd));
export const letterDoc = (doc: ResumeDocument | null | undefined, text: string, jd: string, tone: string) =>
  either<CoverLetterResult>(doc, "/cover-letters", { job: jd.trim() ? { text: jd } : null, tone }, () => coverLetter(text, jd, tone));
export const interviewDoc = (doc: ResumeDocument | null | undefined, text: string, jd: string) =>
  either<InterviewResult>(doc, "/interviews", { job: jd.trim() ? { text: jd } : null }, () => interviewPrep(text, jd));

// POST /v2/referrals: Referral Assist. Nothing is sent or looked up; the visitor sends the message themselves.
export type ReferralChannel = "email" | "linkedin";
export interface ReferralContact {
  role: string;
  why: string;
  search: { linkedin: string; google: string };
}
export interface ReferralResult {
  channel: ReferralChannel;
  subject: string;
  message: string;
  /** tools or numbers in the message that the resume doesn't show */
  check: string[];
  /** LinkedIn note over 300 characters */
  too_long: boolean;
  contacts: ReferralContact[];
  follow_ups: { day: number; message: string }[];
}
export async function referralDoc(
  doc: ResumeDocument | null | undefined,
  jd: string,
  company: string,
  role: string,
  channel: ReferralChannel,
): Promise<ReferralResult> {
  if (!doc) throw new Error("Upload your resume again to write a referral request.");
  try {
    return await v2<ReferralResult>("/referrals", { resume: doc, job: jd.trim() ? { text: jd } : null, company, role, channel });
  } catch (e) {
    if (e instanceof V2Unavailable) throw new Error("Referral requests aren't available right now.");
    throw e;
  }
}

// GET /v2/scores/method — the published scoring formula (points, penalties, what isn't scored).
export interface ScoreMethod {
  version: string;
  how: string;
  dimensions: Record<string, { points: [number, string][]; penalties?: [number, string][]; cap?: string; needs?: string }>;
  not_scored: string[];
}
export async function getScoreMethod(): Promise<ScoreMethod> {
  const res = await fetch(`${API_BASE}/v2/scores/method`);
  if (!res.ok) throw new Error(await readError(res));
  return res.json();
}
