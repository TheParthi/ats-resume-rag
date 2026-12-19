// Every call to the backend goes through the browser's fetch. This file wraps it once, at start-up, so that
// calls to OUR API (and only our API):
//  - send the sign-in cookie (credentials: "include"; needed locally where the site and API use different ports),
//  - send the CSRF token on anything that changes data (the backend refuses those without it when signed in),
//  - announce "sign in / allowance used up / feature off / maintenance" answers as a window event, so one
//    dialog can explain them wherever the call came from.
// Nothing here is trusted by the backend: it only carries what the backend checks.
import { API_BASE } from "../config";

export const GATE_EVENT = "landed:gate";
export type GateCode = "sign_in_required" | "quota_exceeded" | "feature_not_in_plan" | "feature_disabled" | "maintenance";
export interface GateInfo {
  status: number;
  code: GateCode;
  detail: string;
  feature?: string;
  limit?: number;
  used?: number;
  period?: string;
  resets_at?: string | null;
  plan?: string;
}

const GATE_CODES = new Set<string>(["sign_in_required", "quota_exceeded", "feature_not_in_plan", "feature_disabled", "maintenance"]);

export function csrfToken(): string {
  const m = document.cookie.match(/(?:^|;\s*)landed_csrf=([^;]+)/);
  return m ? decodeURIComponent(m[1]) : "";
}

const apiBase = new URL(API_BASE, window.location.href);

export function isApiUrl(url: string): boolean {
  try {
    const u = new URL(url, window.location.href);
    const prefix = apiBase.pathname.replace(/\/+$/, "");
    return u.origin === apiBase.origin && (prefix === "" || u.pathname === prefix || u.pathname.startsWith(prefix + "/"));
  } catch {
    return false;
  }
}

/** Headers our API needs on a request with this method (used by fetch below and by the upload XHR). */
export function apiHeaders(method: string): Record<string, string> {
  const m = method.toUpperCase();
  if (m === "GET" || m === "HEAD") return {};
  const t = csrfToken();
  return t ? { "X-CSRF-Token": t } : {};
}

/** Tell the page about a gate answer (sign-in needed, allowance used up…). Returns true when it was one. */
export async function announceGate(res: Response): Promise<boolean> {
  if (![401, 402, 403, 503].includes(res.status)) return false;
  try {
    const body = await res.clone().json();
    if (body && typeof body.code === "string" && GATE_CODES.has(body.code)) {
      window.dispatchEvent(new CustomEvent<GateInfo>(GATE_EVENT, { detail: { ...body, status: res.status } }));
      return true;
    }
  } catch {
    /* not JSON: not a gate answer */
  }
  return false;
}

let installed = false;

export function installApiFetch(): void {
  if (installed) return;
  installed = true;
  const original = window.fetch.bind(window);
  window.fetch = async (input: RequestInfo | URL, init?: RequestInit): Promise<Response> => {
    const url = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
    if (!isApiUrl(url)) return original(input, init);
    const method = (init?.method ?? (input instanceof Request ? input.method : "GET")).toUpperCase();
    const headers = new Headers(init?.headers ?? (input instanceof Request ? input.headers : undefined));
    for (const [k, v] of Object.entries(apiHeaders(method))) headers.set(k, v);
    const res = await original(input, { ...init, headers, credentials: "include" });
    void announceGate(res);
    return res;
  };
}
