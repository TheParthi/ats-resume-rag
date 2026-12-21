// A small JSON caller for the account, billing and admin endpoints. It never throws: every answer comes back
// as { ok, data } or { ok: false, status, detail } with the backend's own "detail" text made readable.
// (Cookies and the CSRF header are added by the global fetch wrapper in apiFetch.ts.)
import { API_BASE } from "../config";

export type Result<T> = { ok: true; status: number; data: T } | { ok: false; status: number; detail: string; code?: string };

/** FastAPI "detail" can be a string or a list of validation errors: always a sentence. */
export function readableDetail(detail: unknown, status: number): string {
  if (typeof detail === "string" && detail.trim()) return detail;
  if (detail && typeof detail === "object" && typeof (detail as { message?: unknown }).message === "string") return (detail as { message: string }).message;
  if (Array.isArray(detail) && detail.length) {
    return detail
      .slice(0, 3)
      .map((e) => {
        const loc = Array.isArray(e?.loc) ? e.loc.filter((x: unknown) => x !== "body").join(".") : "";
        const msg = typeof e?.msg === "string" ? e.msg.replace(/^Value error, /, "") : "is not valid";
        return loc ? `${loc}: ${msg}` : msg;
      })
      .join(" · ");
  }
  if (status === 0) return "Couldn't reach the server. Check your connection and try again.";
  if (status >= 500) return "The server had a problem. Please try again in a minute.";
  return `The request failed (${status}).`;
}

export async function call<T>(path: string, init?: { method?: string; body?: unknown; signal?: AbortSignal }): Promise<Result<T>> {
  let res: Response;
  try {
    res = await fetch(`${API_BASE}${path}`, {
      method: init?.method ?? "GET",
      headers: init?.body !== undefined ? { "Content-Type": "application/json" } : undefined,
      body: init?.body !== undefined ? JSON.stringify(init.body) : undefined,
      signal: init?.signal,
    });
  } catch (e) {
    if ((e as Error)?.name === "AbortError") return { ok: false, status: -1, detail: "cancelled" };
    return { ok: false, status: 0, detail: readableDetail(null, 0) };
  }
  let body: unknown = null;
  try {
    body = await res.json();
  } catch {
    body = null;
  }
  if (res.ok) return { ok: true, status: res.status, data: body as T };
  const b = (body ?? {}) as { detail?: unknown; code?: string };
  const code = b.code ?? (b.detail && typeof b.detail === "object" ? (b.detail as { code?: string }).code : undefined);
  return { ok: false, status: res.status, detail: readableDetail(b.detail, res.status), code };
}
