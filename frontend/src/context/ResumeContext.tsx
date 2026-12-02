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
      setResume(await parseResume(f));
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
