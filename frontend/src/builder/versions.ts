/**
 * Named resume versions for the builder, kept in this browser (localStorage).
 *
 * PUBLIC API for the journey (and anything else that wants to open the builder):
 *
 *   loadIntoBuilder(resume, version, templateId?)
 *     resume     : a ResumeData (= the contract's StructuredResume; `sources` is ignored here)
 *     version    : "original" | "optimized" | "edited"
 *     templateId : optional template id from templateSpecs.ts; unknown ids are ignored
 *   Writes the resume to the same storage keys Builder.tsx reads ("resume-ai:builder",
 *   "resume-ai:template") and records it as that named version. Then navigate to /builder.
 *   If the builder is already open it picks the new resume up at once (window event
 *   "landed:builder-load"), as one undoable step.
 *
 *   resetVersions()   forget all versions (call when the user starts over with a new upload;
 *                     it is the only way the "original" slot is ever replaced).
 *   listVersions()    the saved versions, in the order original, optimized, edited, exported.
 *
 * Rules: one slot per kind. "original" is write-once: a later save is ignored until
 * resetVersions(). "edited" is refreshed by the builder as the user edits; "exported" is
 * written on every PDF or DOCX download. Restoring a version never deletes another one.
 */
import { normalizeResume, type ResumeData, type TemplateId } from "./model";
import { isTemplateId } from "./templateSpecs";

export const DATA_KEY = "resume-ai:builder";
export const TPL_KEY = "resume-ai:template";
export const LOAD_EVENT = "landed:builder-load";
const VERSIONS_KEY = "landed:builder-versions";
const CHANGE_EVENT = "landed:builder-versions-change";

export type VersionKind = "original" | "optimized" | "edited" | "exported";
export const VERSION_KINDS: VersionKind[] = ["original", "optimized", "edited", "exported"];
export const VERSION_LABEL: Record<VersionKind, string> = {
  original: "Original",
  optimized: "Optimized",
  edited: "Edited",
  exported: "Last exported",
};

export interface SavedVersion {
  kind: VersionKind;
  resume: ResumeData;
  templateId: TemplateId;
  /** ISO time it was saved. */
  at: string;
  /** e.g. "PDF" or "DOCX" for an export. */
  note?: string;
}

interface Store {
  v: 1;
  items: Partial<Record<VersionKind, SavedVersion>>;
}

export interface BuilderLoadDetail {
  resume: ResumeData;
  templateId: TemplateId | null;
  version: VersionKind;
}

function read(): Store {
  try {
    const raw = localStorage.getItem(VERSIONS_KEY);
    if (raw) {
      const s = JSON.parse(raw) as Store;
      if (s && s.v === 1 && s.items && typeof s.items === "object") return s;
    }
  } catch {
    /* unreadable storage: start empty */
  }
  return { v: 1, items: {} };
}

let cache: { raw: string | null; list: SavedVersion[] } = { raw: null, list: [] };

function write(s: Store): boolean {
  try {
    localStorage.setItem(VERSIONS_KEY, JSON.stringify(s));
    window.dispatchEvent(new Event(CHANGE_EVENT));
    return true;
  } catch {
    return false;
  }
}

/** Saved versions in a stable order. The array is cached so React can subscribe to it. */
export function listVersions(): SavedVersion[] {
  let raw: string | null = null;
  try {
    raw = localStorage.getItem(VERSIONS_KEY);
  } catch {
    /* ignore */
  }
  if (raw === cache.raw && cache.raw !== null) return cache.list;
  const s = read();
  const list = VERSION_KINDS.map((k) => s.items[k]).filter((v): v is SavedVersion => !!v);
  cache = { raw, list };
  return list;
}

export function getVersion(kind: VersionKind): SavedVersion | null {
  return read().items[kind] ?? null;
}

/**
 * Save `resume` as the named version. Returns false when nothing was written: "original"
 * already exists (it is never overwritten), or the browser refused to store it.
 */
export function saveVersion(kind: VersionKind, resume: ResumeData, templateId: TemplateId, note?: string): boolean {
  const s = read();
  if (kind === "original" && s.items.original) return false;
  s.items[kind] = {
    kind,
    resume: normalizeResume(resume),
    templateId,
    at: new Date().toISOString(),
    ...(note ? { note } : {}),
  };
  return write(s);
}

export function resetVersions(): void {
  write({ v: 1, items: {} });
}

/** For useSyncExternalStore: fires when versions change in this tab or another one. */
export function subscribeVersions(onChange: () => void): () => void {
  const onStorage = (e: StorageEvent) => {
    if (e.key === VERSIONS_KEY) onChange();
  };
  window.addEventListener(CHANGE_EVENT, onChange);
  window.addEventListener("storage", onStorage);
  return () => {
    window.removeEventListener(CHANGE_EVENT, onChange);
    window.removeEventListener("storage", onStorage);
  };
}

function currentTemplate(): TemplateId | null {
  try {
    const t = localStorage.getItem(TPL_KEY);
    return t && isTemplateId(t) ? t : null;
  } catch {
    return null;
  }
}

/**
 * Open the builder with `resume`. See the comment at the top of this file.
 * Returns false if the browser would not store it (private mode with storage blocked).
 */
export function loadIntoBuilder(
  resume: ResumeData,
  version: "original" | "optimized" | "edited",
  templateId?: TemplateId,
): boolean {
  // `sources` (contract field) and any other extra key are not builder data; drop them.
  const { sources: _sources, ...rest } = resume as ResumeData & { sources?: unknown };
  const r = normalizeResume(rest);
  const tpl = templateId && isTemplateId(templateId) ? templateId : null;
  let ok = true;
  try {
    localStorage.setItem(DATA_KEY, JSON.stringify(r));
    if (tpl) localStorage.setItem(TPL_KEY, tpl);
  } catch {
    ok = false;
  }
  saveVersion(version, r, tpl ?? currentTemplate() ?? "harvard");
  window.dispatchEvent(
    new CustomEvent<BuilderLoadDetail>(LOAD_EVENT, { detail: { resume: r, templateId: tpl, version } }),
  );
  return ok;
}
