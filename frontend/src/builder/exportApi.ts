// Client calls for the builder's server checks (contract: landed-2.0/phase5/00_PLAN_AND_CONTRACT.md §5, §7).
// Every call returns a tagged result instead of throwing, so the UI can show each state:
//   ok            the server answered
//   unavailable   the endpoint is not there (404): show "not available yet", never fake a result
//   error         network failure, validation error or server error, with a short message
import { API_BASE } from "../config";
import type { ResumeData } from "./model";

export type ApiResult<T> =
  | { kind: "ok"; data: T }
  | { kind: "unavailable" }
  | { kind: "error"; message: string };

export interface ScorePart {
  name: string;
  weight: number;
  score: number | null;
}
export interface ScoreBlock {
  score: number | null;
  parts?: ScorePart[];
  explanation?: string;
}
export interface StructuredScores {
  ats_compatibility: ScoreBlock;
  resume_quality: ScoreBlock;
  parsing: { confidence: number; level: "high" | "medium" | "low"; reasons: string[] };
  match: { fit: number; must: number; nice: number } | null;
  text_lines: number;
}

export interface DocxStyle {
  font: "sans" | "serif";
  size_pt: number;
  accent: string;
  margin_mm: number;
  line: number;
}
export interface DocxResult {
  filename: string;
  file_b64: string;
  validation: { ok: boolean; missing: string[]; pages_estimate: number };
}

export interface VerifyResult {
  ok: boolean;
  format: string;
  pages: number;
  missing: string[];
  altered: string[];
  extra_pages_blank: number;
  scores: StructuredScores | null;
}

async function detail(res: Response): Promise<string> {
  try {
    const body = (await res.json()) as { detail?: unknown };
    if (typeof body.detail === "string") return body.detail;
    if (Array.isArray(body.detail)) return "The server could not read this resume (validation error).";
  } catch {
    /* not JSON */
  }
  return `The server answered ${res.status}.`;
}

async function call<T>(path: string, init: RequestInit, signal?: AbortSignal): Promise<ApiResult<T>> {
  let res: Response;
  try {
    res = await fetch(`${API_BASE}${path}`, { ...init, signal });
  } catch (e) {
    if ((e as Error).name === "AbortError") throw e;
    return { kind: "error", message: "Could not reach the server. Check your connection and try again." };
  }
  if (res.status === 404) return { kind: "unavailable" };
  if (!res.ok) return { kind: "error", message: await detail(res) };
  try {
    return { kind: "ok", data: (await res.json()) as T };
  } catch {
    return { kind: "error", message: "The server sent an answer we could not read." };
  }
}

const json = (body: unknown): RequestInit => ({
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

/** `resume` must be the export view: toStructured(data) (no builder-only fields). */
export function fetchStructuredScores(resume: ResumeData, signal?: AbortSignal) {
  return call<StructuredScores>("/v2/structured/scores", json({ resume }), signal);
}

export function exportDocx(resume: ResumeData, style: DocxStyle, signal?: AbortSignal) {
  return call<DocxResult>("/v2/exports/docx", json({ resume, style }), signal);
}

export function verifyExport(file: File, resume: ResumeData, signal?: AbortSignal) {
  const form = new FormData();
  form.append("file", file);
  form.append("resume", JSON.stringify(resume));
  return call<VerifyResult>("/v2/exports/verify", { method: "POST", body: form }, signal);
}

/** Save a base64 file from the server to the user's downloads. */
export function saveBase64(filename: string, b64: string, mime: string) {
  const bin = atob(b64);
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
  const url = URL.createObjectURL(new Blob([bytes], { type: mime }));
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 4000);
}
