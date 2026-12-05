// Calls for the guided journey (/start). Shapes follow landed-2.0/phase5/00_PLAN_AND_CONTRACT.md.
// Endpoints that the server doesn't have yet answer 404; every call turns that into
// `NotAvailable` so the screen can say so plainly instead of showing invented data.
import { API_BASE } from "./config";
import type { Category, Check, ScoreResult } from "./api";
import type { ResumeDocument } from "./resumeModel";
import type { ResumeData } from "./builder/model";
import type { JobItem } from "./jobsApi";

export class NotAvailable extends Error {
  constructor(what: string) {
    super(`${what} isn't available on the server yet.`);
  }
}

/** The network layer. The dev-only harness swaps this for fixtures; the app never does. */
export const transport = {
  fetch: (input: string, init?: RequestInit): Promise<Response> => fetch(input, init),
};

async function readError(res: Response): Promise<string> {
  try {
    const data = await res.json();
    if (typeof data.detail === "string") return data.detail;
    if (Array.isArray(data.detail)) return data.detail.map((d: { msg?: string }) => d.msg).join("; ");
    return JSON.stringify(data);
  } catch {
    return `${res.status} ${res.statusText}`;
  }
}

async function call<T>(what: string, path: string, body?: unknown, signal?: AbortSignal): Promise<T> {
  const res = await transport.fetch(`${API_BASE}${path}`, {
    method: body === undefined ? "GET" : "POST",
    headers: body === undefined ? undefined : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
    signal,
  });
  if (res.status === 404) throw new NotAvailable(what);
  if (!res.ok) throw new Error(await readError(res));
  return res.json();
}

/** A friendly message for any failure. */
export function failMessage(e: unknown): string {
  if (e instanceof TypeError) return "Couldn't reach the server. Check your connection and try again.";
  return e instanceof Error ? e.message : String(e);
}

// ---- Shared ----------------------------------------------------------------
export type StructuredResume = ResumeData & { sources?: Record<string, number[]> };
export interface JobInput {
  text: string;
  title: string;
  company: string;
  location: string;
  source?: "pasted" | "landed-job";
}
const jobBody = (j: JobInput) => ({
  text: j.text,
  title: j.title.slice(0, 200),
  company: j.company.slice(0, 200),
  location: j.location.slice(0, 200),
  source: j.source ?? "pasted",
});

export type EvidenceContext = "employment" | "internship" | "project" | "skills_list" | "education" | "summary" | "other";

// ---- 1. Scores -------------------------------------------------------------
export interface ScorePart {
  name: string;
  weight: number;
  score: number | null;
}
export interface ScoreSplit {
  score: number | null;
  parts: ScorePart[];
  explanation: string;
}
export interface Parsing {
  confidence: number;
  level: "high" | "medium" | "low";
  reasons: string[];
}
export interface ScoreSummary {
  weights_version: string;
  ats_compatibility: ScoreSplit;
  resume_quality: ScoreSplit;
  parsing: Parsing;
}
export type JCheck = Omit<Check, "evidence"> & {
  severity?: "critical" | "improvement";
  evidence: (string | { text: string; line: number | null })[];
  /** line numbers parallel to `evidence` (current server shape) */
  evidence_lines?: (number | null)[];
};
export type JCategory = Omit<Category, "checks"> & { checks?: JCheck[] };
export type JScores = Omit<ScoreResult, "categories"> & { categories: JCategory[]; summary?: ScoreSummary | null };

export const getScores = (doc: ResumeDocument) => call<JScores>("Scoring", "/v2/scores", { resume: doc, use_ai: false });

// ---- 2. Profile ------------------------------------------------------------
export type Stage =
  | "first_year"
  | "second_year"
  | "pre_final_year"
  | "final_year"
  | "fresher"
  | "experienced"
  | "senior"
  | "career_switcher"
  | "unknown";
export const STAGE_LABEL: Record<Stage, string> = {
  first_year: "First-year student",
  second_year: "Second-year student",
  pre_final_year: "Pre-final-year student",
  final_year: "Final-year student",
  fresher: "Fresher",
  experienced: "Experienced",
  senior: "Senior",
  career_switcher: "Changing careers",
  unknown: "Not sure yet",
};
export interface Profile {
  stage: Stage;
  label: string;
  confident: boolean;
  evidence: { line: number; text: string }[];
  graduation: { year: number; month: number | null; expected: boolean } | null;
  experience_months: number;
  internship_months: number;
  question: { text: string; options: Stage[] } | null;
}
export const getProfile = (doc: ResumeDocument, confirmed?: Stage) =>
  call<Profile>("Profile detection", "/v2/profile", confirmed ? { resume: doc, confirmed_stage: confirmed } : { resume: doc });

// ---- 3. Matches (old and extended shape, normalised) -----------------------
export type ReqStatus = "MATCHED" | "PARTIAL" | "UNVERIFIED" | "MISSING";
export type ReqCategory = "skill" | "tool" | "experience" | "education" | "certification" | "soft" | "domain" | "responsibility" | "other";
export type Strength = "demonstrated" | "mentioned" | "partial" | "transferable" | "missing" | "unverifiable";

export interface JEvidence {
  line: number | null;
  text: string;
  section: string | null;
  context: EvidenceContext | null;
  start: number | null;
  end: number | null;
  /** "server": the server named the line. "text": the server gave only text and it equals one resume line. */
  located: "server" | "text" | "none";
}
export interface JRequirement {
  id: string | null;
  key: string;
  requirement: string;
  priority: "must" | "nice" | null;
  category: ReqCategory;
  status: ReqStatus;
  strength: Strength | null;
  confidence: number | null;
  reason: string;
  fix: string;
  evidence: JEvidence[];
}
export interface JMatch {
  extended: boolean;
  version: string | null;
  fit: number | null;
  method: string | null;
  must: { met: number; total: number } | null;
  nice: { met: number; total: number } | null;
  counts: Record<ReqStatus, number>;
  requirements: JRequirement[];
  keywords: { name: string; found: boolean; lines: number[] }[] | null;
  experience_required: { min_years: number | null; max_years: number | null } | null;
  candidate_experience_months: number | null;
  note: string | null;
}

type RawEvidence = { text?: string; score?: number; line?: number; section?: string; context?: EvidenceContext; start?: number | null; end?: number | null };
type RawReq = {
  id?: string;
  requirement: string;
  priority?: "must" | "nice";
  kind?: string;
  category?: ReqCategory;
  status: ReqStatus;
  strength?: Strength;
  confidence?: number;
  reason?: string;
  fix?: string;
  evidence?: RawEvidence[];
};
type RawMatch = {
  fit_percent: number | null;
  must?: { total: number; met: number } | null;
  nice?: { total: number; met: number } | null;
  counts?: Partial<Record<ReqStatus, number>>;
  requirements: RawReq[];
  keywords?: { name: string; found: boolean; lines: number[] }[];
  experience_required?: { min_years: number | null; max_years: number | null } | null;
  candidate_experience_months?: number;
  score?: { fit: number | null; must_percent: number | null; nice_percent: number | null; method: string };
  note?: string;
  version?: string;
  judge?: string;
};

const norm = (s: string) => s.replace(/\s+/g, " ").trim().toLowerCase();
const KIND_TO_CATEGORY: Record<string, ReqCategory> = {
  skill: "skill",
  tool: "tool",
  experience: "experience",
  education: "education",
  certification: "certification",
  soft: "soft",
  domain: "domain",
  responsibility: "responsibility",
};

export function normaliseMatch(raw: RawMatch, doc: ResumeDocument): JMatch {
  const byText = new Map<string, number>();
  for (const l of doc.lines) if (!byText.has(norm(l.text))) byText.set(norm(l.text), l.n);
  const extended = raw.requirements.some((r) => typeof r.id === "string" || r.category !== undefined);
  return {
    extended,
    version: raw.version ?? null,
    fit: raw.score?.fit ?? raw.fit_percent ?? null,
    method: raw.score?.method ?? (raw.judge ? `Judged by ${raw.judge}` : null),
    must: raw.must && raw.must.total > 0 ? { met: raw.must.met, total: raw.must.total } : null,
    nice: raw.nice && raw.nice.total > 0 ? { met: raw.nice.met, total: raw.nice.total } : null,
    counts: { MATCHED: 0, PARTIAL: 0, UNVERIFIED: 0, MISSING: 0, ...raw.counts },
    keywords: Array.isArray(raw.keywords) ? raw.keywords : null,
    experience_required: raw.experience_required ?? null,
    candidate_experience_months: raw.candidate_experience_months ?? null,
    note: raw.note ?? null,
    requirements: raw.requirements.map((r, i) => ({
      id: r.id ?? null,
      key: r.id ?? `q${i}`,
      requirement: r.requirement,
      priority: r.priority ?? null,
      category: r.category ?? KIND_TO_CATEGORY[r.kind ?? ""] ?? "other",
      status: r.status,
      strength: r.strength ?? null,
      confidence: typeof r.confidence === "number" ? r.confidence : null,
      reason: r.reason ?? "",
      fix: r.fix ?? "",
      evidence: (r.evidence ?? [])
        .filter((e) => typeof e.text === "string" && e.text.trim())
        .map((e): JEvidence => {
          if (typeof e.line === "number") {
            return {
              line: e.line,
              text: e.text!,
              section: e.section ?? null,
              context: e.context ?? null,
              start: typeof e.start === "number" ? e.start : null,
              end: typeof e.end === "number" ? e.end : null,
              located: "server",
            };
          }
          const n = byText.get(norm(e.text!));
          return { line: n ?? null, text: e.text!, section: null, context: null, start: null, end: null, located: n === undefined ? "none" : "text" };
        }),
    })),
  };
}

export async function getMatch(doc: ResumeDocument, job: JobInput): Promise<JMatch> {
  const raw = await call<RawMatch>("Job matching", "/v2/matches", { resume: doc, job: jobBody(job), use_ai: false });
  return normaliseMatch(raw, doc);
}

// ---- 4/5. Structured resume and its scores ---------------------------------
export const toStructured = (doc: ResumeDocument) =>
  call<{ resume: StructuredResume }>("Resume structuring", "/v2/resumes/structured", { resume: doc }).then((r) => r.resume);

export interface StructuredScores {
  ats_compatibility: ScoreSplit;
  resume_quality: ScoreSplit;
  parsing: Parsing;
  match: { fit: number | null; must: number | null; nice: number | null } | null;
  text_lines: number;
}
export const structuredScores = (resume: StructuredResume, job: JobInput | null) =>
  call<StructuredScores>("Re-checking", "/v2/structured/scores", job ? { resume, job: jobBody(job) } : { resume });

// ---- 6. Optimisation ------------------------------------------------------
export type StageState = "pending" | "running" | "done" | "skipped" | "failed";
export interface OptStage {
  key: string;
  label: string;
  state: StageState;
  note: string | null;
}
export interface Scores {
  ats: number | null;
  quality: number | null;
  fit: number | null;
  must_met: number;
  must_total: number;
  nice_met: number;
  nice_total: number;
}
export interface Change {
  id: string;
  kind: "rewrite" | "summary" | "skills_order" | "section_order" | "remove" | string;
  /** how to apply it: set the value, reorder the list, or append to it (server applies order → set → append) */
  op?: "set" | "order" | "append";
  path: string;
  /** readable before/after text */
  before: unknown;
  after: unknown;
  /** the value to write at `path` */
  value?: unknown;
  /** for "order": the new order as indexes into the current list */
  order?: number[] | null;
  reason: string;
  source_lines: number[];
  status: "proposed" | "rejected";
  validator_note: string | null;
}
export interface OptResult {
  base: StructuredResume;
  changes: Change[];
  original: Scores;
  optimized: Scores;
  questions: { requirement_id: string; requirement?: string; question?: string; text?: string; status?: string }[];
  remaining_gaps: { requirement: string; priority: string; why: string }[];
  iterations: number;
  stop_reason: string;
}
export interface Optimization {
  state: "running" | "done" | "failed";
  stages: OptStage[];
  error: string | null;
  result: OptResult | null;
}
export interface Answer {
  requirement_id: string;
  confirmed: boolean;
  detail: string;
}
export const startOptimization = (doc: ResumeDocument, job: JobInput | null, answers: Answer[]) =>
  call<{ id: string }>("Resume optimisation", "/v2/optimizations", {
    resume: doc,
    ...(job ? { job: jobBody(job) } : {}),
    ...(answers.length ? { answers } : {}),
  });
export const getOptimization = (id: string, signal?: AbortSignal) =>
  call<Optimization>("Resume optimisation", `/v2/optimizations/${encodeURIComponent(id)}`, undefined, signal);

// ---- Cover letter ---------------------------------------------------------
export const getLetter = (doc: ResumeDocument, job: JobInput | null, tone: string) =>
  call<{ cover_letter: string; check?: string[] }>("Cover letters", "/v2/cover-letters", {
    resume: doc,
    job: job ? jobBody(job) : null,
    tone,
    use_ai: true,
  });

// ---- 8. Recommendations ---------------------------------------------------
export type MatchLabel = "strong" | "good" | "potential" | "low";
export type RecJob = JobItem & { match_label?: MatchLabel; why?: string | string[]; missing?: string | string[] };
export interface RecSection {
  key: string;
  title: string;
  note: string | null;
  jobs: RecJob[];
}
export interface Recs {
  ok: boolean;
  error: string | null;
  note: string | null;
  /** true when the server chose the sections for the stage; false = its older strong/good/stretch buckets */
  staged: boolean;
  sections: RecSection[];
  generated_at: string | null;
  /** the server's reading of the career stage (and a question when it isn't sure) */
  stage: { stage: string | null; label: string | null; confident: boolean; question: { text: string; options: Stage[] } | null } | null;
}
const OLD_BUCKETS: { key: string; title: string }[] = [
  { key: "strong", title: "Strong fit" },
  { key: "good", title: "Good fit" },
  { key: "stretch", title: "Stretch" },
];
type RawRecs = {
  ok?: boolean;
  error?: string | null;
  note?: string | null;
  generated_at?: string | null;
  buckets?: Record<string, RecJob[]>;
  jobs?: RecJob[];
  sections?: { id?: string; key?: string; title: string; note?: string | null; jobs?: RecJob[]; job_ids?: string[] }[];
  profile?: { stage?: string; stage_label?: string; stage_confident?: boolean; stage_question?: { text: string; options: Stage[] } | null } | null;
};
export async function getRecommendations(text: string, stage: Stage | null, refresh = false): Promise<Recs> {
  const raw = await call<RawRecs>("Job recommendations", "/jobs/recommend", {
    resume_text: text,
    location: null,
    refresh,
    ...(stage && stage !== "unknown" ? { stage } : {}),
  });
  const all = new Map<string, RecJob>();
  for (const list of Object.values(raw.buckets ?? {})) for (const j of list ?? []) if (j && typeof j.id === "string") all.set(j.id, j);
  for (const j of raw.jobs ?? []) if (j && typeof j.id === "string") all.set(j.id, j);
  const staged = Array.isArray(raw.sections) && raw.sections.length > 0;
  const sections: RecSection[] = staged
    ? raw.sections!.map((s, i) => ({
        key: s.id ?? s.key ?? `s${i}`,
        title: s.title,
        note: s.note ?? null,
        jobs: (Array.isArray(s.jobs) ? s.jobs : (s.job_ids ?? []).map((id) => all.get(id))).filter((j): j is RecJob => !!j && typeof j.id === "string"),
      }))
    : OLD_BUCKETS.map((b) => ({ ...b, note: null, jobs: (raw.buckets?.[b.key] ?? []).filter((j) => j && typeof j.id === "string") }));
  const p = raw.profile;
  return {
    ok: raw.ok !== false,
    error: raw.error ?? null,
    note: raw.note ?? null,
    staged,
    sections: sections.filter((s) => s.jobs.length > 0),
    generated_at: raw.generated_at ?? null,
    stage:
      p && (p.stage || p.stage_question)
        ? { stage: p.stage ?? null, label: p.stage_label ?? null, confident: p.stage_confident !== false, question: p.stage_question ?? null }
        : null,
  };
}

/** The full posting text for one recommended job (the existing summary endpoint returns it). */
export async function getJobDescription(id: string): Promise<string> {
  const r = await call<{ ok: boolean; description?: string; error?: string | null }>("Job details", "/jobs/summarize", { id, resume_text: null });
  return (r.description ?? "").trim();
}
