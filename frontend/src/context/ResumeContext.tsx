import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import { parseResume, UploadError, type ParseResult } from "../api";
import { CONTACT_FIELDS, checkEdit, contactValue, docText, isDocument, type ContactField, type ResumeDocument } from "../resumeModel";
import * as store from "../store/resumeStore";

// Shared state for the whole app: the visitor's resumes (kept in this browser), the active one,
// and the current job description. Upload once, use it on every page.
interface ResumeCtx {
  /** The active resume in the old shape every page already uses (text, filename, warnings…). */
  resume: ParseResult | null;
  /** The active resume as the shared document; null only if the server's /v2 is switched off. */
  doc: ResumeDocument | null;
  resumes: store.StoredResume[];
  activeId: string | null;
  /** false = the browser blocks storage; resumes last until the page is closed */
  storageOk: boolean;
  jd: string;
  parsing: boolean;
  /** 0–100 while the file is being sent */
  uploadPercent: number;
  parseError: string | null;
  uploadFile: (f: File) => Promise<void>;
  selectResume: (id: string) => void;
  removeResume: (id: string) => Promise<void>;
  deleteAllData: () => Promise<void>;
  /** Returns an error message, or null when saved. */
  correct: (field: ContactField, value: string) => Promise<string | null>;
  setJd: (v: string) => void;
  clearResume: () => void;
}

const MAX_MB = 5; // same limit as the server

/** Upload with a few retries: a dropped connection (or a server update) lasts seconds. */
async function parseWithRetry(f: File, onProgress: (p: number) => void): Promise<ResumeDocument | ParseResult> {
  if (f.size > MAX_MB * 1024 * 1024) {
    throw new Error(`This file is too big. Please upload a resume under ${MAX_MB} MB.`);
  }
  // Copy the file first: phones can lose access to Google Drive files during an upload.
  let copy: Blob;
  try {
    copy = new Blob([await f.arrayBuffer()], { type: f.type });
  } catch {
    throw new Error(
      "We couldn't open this file. If it's in Google Drive or OneDrive, or open in another app, save a copy to your device and upload that.",
    );
  }
  let reason = "";
  let path = "/v2/resumes/parse";
  for (const wait of [2000, 4000, 8000, 12000, 0]) {
    try {
      return (await parseResume(copy, f.name, onProgress, path)) as unknown as ResumeDocument | ParseResult;
    } catch (e) {
      const status = e instanceof UploadError ? e.status : -1;
      if (status === 404 && path !== "/parse") {
        path = "/parse"; // /v2 switched off: the old way still works
        continue;
      }
      if (![0, 502, 503, 504].includes(status)) throw e;
      reason = status ? `server error ${status}` : (e as Error).message;
      onProgress(0);
      if (wait) await new Promise((r) => setTimeout(r, wait));
    }
  }
  throw new Error(`We couldn't upload your resume (${reason}). Please try again in a minute.`);
}

/** The old shape, built from a document, so no page has to change at once. */
export function asParseResult(doc: ResumeDocument): ParseResult {
  const text = docText(doc);
  const details = Object.fromEntries(CONTACT_FIELDS.map((f) => [f, contactValue(doc, f).value])) as Record<ContactField, string>;
  return {
    filename: doc.source.filename || "Resume",
    format: doc.source.format,
    pages: doc.source.pages ?? 0,
    char_count: text.length,
    word_count: text.split(/\s+/).filter(Boolean).length,
    needs_ocr: doc.warnings.some((w) => w.code === "scanned"),
    text,
    warnings: doc.warnings,
    details: {
      ...details,
      links: doc.links,
      sections: doc.section_order,
      jobs: doc.experience.map((j) => ({ role: j.role, company: j.company, start: j.start, end: j.end, points: j.bullets.length })),
      experience_months: 0,
    },
  };
}

const Ctx = createContext<ResumeCtx | null>(null);

export function ResumeProvider({ children }: { children: ReactNode }) {
  const [resumes, setResumes] = useState<store.StoredResume[]>([]);
  const [activeId, setActive] = useState<string | null>(null);
  const [plain, setPlain] = useState<ParseResult | null>(null); // only when /v2 is off
  const [storageOk, setStorageOk] = useState(true);
  const [jd, setJd] = useState("");
  const [parsing, setParsing] = useState(false);
  const [uploadPercent, setUploadPercent] = useState(0);
  const [parseError, setParseError] = useState<string | null>(null);

  // Bring back the saved resumes after a refresh.
  useEffect(() => {
    let alive = true;
    (async () => {
      const ok = await store.available();
      const list = await store.listResumes().catch(() => []);
      if (!alive) return;
      setStorageOk(ok);
      setResumes(list);
      const want = store.getActiveId();
      setActive(list.some((r) => r.id === want) ? want : (list[0]?.id ?? null));
    })();
    return () => {
      alive = false;
    };
  }, []);

  const active = resumes.find((r) => r.id === activeId) ?? null;
  const doc = active?.doc ?? null;
  const resume = doc ? asParseResult(doc) : plain;

  function select(id: string | null) {
    setActive(id);
    store.setActiveId(id);
  }

  async function uploadFile(f: File) {
    setParseError(null);
    setParsing(true);
    setUploadPercent(0);
    try {
      const got = await parseWithRetry(f, setUploadPercent);
      if (!isDocument(got)) {
        setPlain(got as ParseResult);
        select(null);
        return;
      }
      const list = await store.listResumes().catch(() => resumes);
      if (list.length >= store.MAX_RESUMES) {
        throw new Error(`You already have ${store.MAX_RESUMES} resumes saved. Delete one in "My resumes" first.`);
      }
      // A new entry every time: an upload never replaces another saved resume.
      const entry = { id: crypto.randomUUID(), label: f.name, doc: got, savedAt: new Date().toISOString() };
      await store.saveResume(entry);
      setResumes([entry, ...list]);
      setPlain(null);
      select(entry.id);
    } catch (e) {
      setParseError(e instanceof Error ? e.message : String(e));
    } finally {
      setParsing(false);
    }
  }

  async function removeResume(id: string) {
    await store.deleteResume(id);
    const rest = resumes.filter((r) => r.id !== id);
    setResumes(rest);
    if (id === activeId) select(rest[0]?.id ?? null);
  }

  async function deleteAllData() {
    await store.deleteAllData();
    setResumes([]);
    setPlain(null);
    setJd("");
    select(null);
  }

  async function correct(field: ContactField, value: string): Promise<string | null> {
    if (!active) return "Upload a resume first.";
    const problem = checkEdit(field, value);
    if (problem) return problem;
    const next = {
      ...active,
      doc: { ...active.doc, edits: [...active.doc.edits, { path: `contact.${field}` as const, value: value.trim(), at: new Date().toISOString() }].slice(-50) },
    };
    try {
      await store.saveResume(next);
    } catch (e) {
      return e instanceof Error ? e.message : String(e);
    }
    setResumes((list) => list.map((r) => (r.id === next.id ? next : r)));
    return null;
  }

  return (
    <Ctx.Provider
      value={{
        resume, doc, resumes, activeId, storageOk, jd, parsing, uploadPercent, parseError,
        uploadFile, selectResume: select, removeResume, deleteAllData, correct, setJd,
        clearResume: () => select(null),
      }}
    >
      {children}
    </Ctx.Provider>
  );
}

// eslint-disable-next-line react-refresh/only-export-components
export function useResume(): ResumeCtx {
  const c = useContext(Ctx);
  if (!c) throw new Error("useResume must be used within ResumeProvider");
  return c;
}
