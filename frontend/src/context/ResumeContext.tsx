import { createContext, useContext, useState, type ReactNode } from "react";
import { parseResume, type ParseResult } from "../api";

// Shared state for the whole app: the uploaded resume and the current job
// description. Upload once, use it on every page (Analyze, Keywords, etc.).
interface ResumeCtx {
  resume: ParseResult | null;
  jd: string;
  parsing: boolean;
  parseError: string | null;
  uploadFile: (f: File) => Promise<void>;
  setJd: (v: string) => void;
  clearResume: () => void;
}

const MAX_MB = 5; // same limit as the server

/** Upload with a few retries: a dropped connection (or a server update) lasts seconds. */
async function parseWithRetry(f: File): Promise<ParseResult> {
  if (f.size > MAX_MB * 1024 * 1024) {
    throw new Error(`This file is too big. Please upload a resume under ${MAX_MB} MB.`);
  }
  for (const wait of [2000, 4000, 8000, 0]) {
    try {
      return await parseResume(f);
    } catch (e) {
      const offline = e instanceof TypeError || /^50[234]/.test(e instanceof Error ? e.message : "");
      if (!offline) throw e;
      if (wait) await new Promise((r) => setTimeout(r, wait));
    }
  }
  throw new Error("Couldn't reach the server. Check your internet connection and upload it again.");
}

const Ctx = createContext<ResumeCtx | null>(null);

export function ResumeProvider({ children }: { children: ReactNode }) {
  const [resume, setResume] = useState<ParseResult | null>(null);
  const [jd, setJd] = useState("");
  const [parsing, setParsing] = useState(false);
  const [parseError, setParseError] = useState<string | null>(null);

  async function uploadFile(f: File) {
    setParseError(null);
    setParsing(true);
    try {
      setResume(await parseWithRetry(f));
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
      value={{ resume, jd, parsing, parseError, uploadFile, setJd, clearResume }}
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
