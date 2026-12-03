import { createContext, useContext, useState, type ReactNode } from "react";
import { parseResume, UploadError, type ParseResult } from "../api";

// Shared state for the whole app: the uploaded resume and the current job
// description. Upload once, use it on every page (Analyze, Keywords, etc.).
interface ResumeCtx {
  resume: ParseResult | null;
  jd: string;
  parsing: boolean;
  /** 0–100 while the file is being sent */
  uploadPercent: number;
  parseError: string | null;
  uploadFile: (f: File) => Promise<void>;
  setJd: (v: string) => void;
  clearResume: () => void;
}

const MAX_MB = 5; // same limit as the server

/** Upload with a few retries: a dropped connection (or a server update) lasts seconds. */
async function parseWithRetry(f: File, onProgress: (p: number) => void): Promise<ParseResult> {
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
  for (const wait of [2000, 4000, 8000, 12000, 0]) {
    try {
      return await parseResume(copy, f.name, onProgress);
    } catch (e) {
      const status = e instanceof UploadError ? e.status : -1;
      if (![0, 502, 503, 504].includes(status)) throw e;
      reason = status ? `server error ${status}` : (e as Error).message;
      onProgress(0);
      if (wait) await new Promise((r) => setTimeout(r, wait));
    }
  }
  throw new Error(`We couldn't upload your resume (${reason}). Please try again in a minute.`);
}

const Ctx = createContext<ResumeCtx | null>(null);

export function ResumeProvider({ children }: { children: ReactNode }) {
  const [resume, setResume] = useState<ParseResult | null>(null);
  const [jd, setJd] = useState("");
  const [parsing, setParsing] = useState(false);
  const [uploadPercent, setUploadPercent] = useState(0);
  const [parseError, setParseError] = useState<string | null>(null);

  async function uploadFile(f: File) {
    setParseError(null);
    setParsing(true);
    setUploadPercent(0);
    try {
      setResume(await parseWithRetry(f, setUploadPercent));
    } catch (e) {
      setResume(null);
      setParseError(e instanceof Error ? e.message : String(e));
    } finally {
      setParsing(false);
    }
  }

  function clearResume() {
    setResume(null);
  }

  return (
    <Ctx.Provider
      value={{ resume, jd, parsing, uploadPercent, parseError, uploadFile, setJd, clearResume }}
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
