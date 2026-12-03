// All calls to the FastAPI backend live here, so the UI components stay clean.
// The backend runs on port 8000 (see backend/app/main.py); it allows this
// dev server (http://localhost:5173) via CORS.
import { API_BASE } from "./config";

// ---- Shapes the backend returns (mirror of the Python responses) -----------
export interface ParseResult {
  filename: string;
  format: string;
  pages: number;
  char_count: number;
  word_count: number;
  needs_ocr: boolean;
  text: string;
}

export type Status = "MATCHED" | "PARTIAL" | "MISSING";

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
}

export interface MatchResult {
  fit_percent: number;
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
): Promise<ParseResult> {
  const form = new FormData();
  form.append("file", file, name);
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", `${API_BASE}/parse`);
    xhr.timeout = 120_000;
    xhr.upload.onprogress = (e) => {
      if (e.lengthComputable) onProgress(Math.round((e.loaded / e.total) * 100));
    };
    xhr.onload = async () => {
      const res = new Response(xhr.responseText, { status: xhr.status });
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
export interface Category {
  name: string;
  score: number;
  detail: string;
}

export interface ScoreResult {
  ats_score: number;
  word_count: number;
  categories: Category[];
  suggestions: string[];
  llm_error?: string;
}

// POST the resume text to /score and get the standalone ATS score back.
export async function scoreResume(resumeText: string): Promise<ScoreResult> {
  const res = await fetch(`${API_BASE}/score`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ resume_text: resumeText }),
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
