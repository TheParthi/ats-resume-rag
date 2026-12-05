// The journey's memory: which step you're on and what each step produced. Kept in
// localStorage under `landed:journey` (versioned) so a refresh lands you where you were.
// The resume itself stays in IndexedDB (ResumeContext); this only remembers its id.
import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import type { Answer, JMatch, JScores, JobInput, OptResult, Profile, Stage, StructuredResume, StructuredScores } from "../journeyApi";

export type StepKey = "upload" | "ats" | "job" | "optimize" | "template" | "build" | "download" | "letter" | "jobs";

/** The eight stops shown in the progress route. `download` and `letter` share one stop. */
export const STOPS: { key: StepKey; label: string; short: string }[] = [
  { key: "upload", label: "Upload", short: "Upload" },
  { key: "ats", label: "ATS analysis", short: "ATS" },
  { key: "job", label: "Target job", short: "Job" },
  { key: "optimize", label: "Optimize", short: "Optimize" },
  { key: "template", label: "Template", short: "Template" },
  { key: "build", label: "Build", short: "Build" },
  { key: "download", label: "Download", short: "Download" },
  { key: "jobs", label: "Jobs", short: "Jobs" },
];
export const stopOf = (s: StepKey): StepKey => (s === "letter" ? "download" : s);
export const stopIndex = (s: StepKey) => STOPS.findIndex((x) => x.key === stopOf(s));
export const isStep = (s: string | undefined): s is StepKey =>
  !!s && ["upload", "ats", "job", "optimize", "template", "build", "download", "letter", "jobs"].includes(s);

export interface JourneyState {
  v: 1;
  step: StepKey;
  /** Stops finished at least once (they can be revisited). */
  done: StepKey[];
  /** "A" = aiming at one job. "B" = no job yet: profile → recommended jobs → pick one → back into A. */
  mode: "A" | "B";
  resumeId: string | null;
  job: JobInput | null;
  matchAt: string | null;
  optimizationId: string | null;
  accepted: { changeIds: string[]; at: string } | null;
  versions: {
    original: StructuredResume | null;
    optimized: StructuredResume | null;
    edited: StructuredResume | null;
    exported: StructuredResume | null;
  };
  templateId: string | null;
  exportedAt: string | null;
  // Results kept so a refresh doesn't ask the server again (all from this browser's own calls).
  cache: {
    scores: JScores | null;
    match: JMatch | null;
    /** the job text the match was made for */
    matchFor: string | null;
    answers: Answer[];
    optimization: OptResult | null;
    /** change id → accepted? (decisions before "Continue") */
    decisions: Record<string, boolean>;
    profile: Profile | null;
    confirmedStage: Stage | null;
    letter: { text: string; general: boolean; check: string[] } | null;
    /** the server's re-check of the version carried forward (null when not run or unavailable) */
    recheck: StructuredScores | null;
  };
}

export const EMPTY: JourneyState = {
  v: 1,
  step: "upload",
  done: [],
  mode: "A",
  resumeId: null,
  job: null,
  matchAt: null,
  optimizationId: null,
  accepted: null,
  versions: { original: null, optimized: null, edited: null, exported: null },
  templateId: null,
  exportedAt: null,
  cache: {
    scores: null,
    match: null,
    matchFor: null,
    answers: [],
    optimization: null,
    decisions: {},
    profile: null,
    confirmedStage: null,
    letter: null,
    recheck: null,
  },
};

function load(key: string): JourneyState {
  try {
    const raw = localStorage.getItem(key);
    if (!raw) return EMPTY;
    const s = JSON.parse(raw) as Partial<JourneyState>;
    if (s.v !== 1 || !isStep(s.step)) return EMPTY;
    return { ...EMPTY, ...s, versions: { ...EMPTY.versions, ...s.versions }, cache: { ...EMPTY.cache, ...s.cache } } as JourneyState;
  } catch {
    return EMPTY;
  }
}

interface Ctx {
  s: JourneyState;
  storageOk: boolean;
  update: (fn: (s: JourneyState) => JourneyState) => void;
  /** Mark `from` finished and move to `to`. */
  advance: (from: StepKey, to: StepKey) => void;
  go: (to: StepKey) => void;
  /** Base path of the journey routes ("/start", or the harness's own). */
  base: string;
  restart: () => void;
}
const JourneyCtx = createContext<Ctx | null>(null);

export function JourneyProvider({
  storageKey = "landed:journey",
  base = "/start",
  step,
  onNavigate,
  children,
}: {
  storageKey?: string;
  base?: string;
  /** the step in the URL */
  step: StepKey;
  onNavigate: (to: StepKey) => void;
  children: ReactNode;
}) {
  const [s, setS] = useState<JourneyState>(() => load(storageKey));
  const [storageOk, setOk] = useState(true);

  // The URL decides the visible step; the stored step follows it.
  const current = useMemo(() => (s.step === step ? s : { ...s, step }), [s, step]);
  useEffect(() => {
    try {
      localStorage.setItem(storageKey, JSON.stringify(current));
      setOk(true);
    } catch {
      setOk(false);
    }
  }, [current, storageKey]);

  const update = useCallback((fn: (s: JourneyState) => JourneyState) => setS((prev) => fn({ ...prev, step })), [step]);
  const value = useMemo<Ctx>(
    () => ({
      s: current,
      storageOk,
      update,
      base,
      go: (to) => onNavigate(to),
      advance: (from, to) => {
        setS((prev) => ({ ...prev, step: to, done: prev.done.includes(stopOf(from)) ? prev.done : [...prev.done, stopOf(from)] }));
        onNavigate(to);
      },
      restart: () => {
        setS(EMPTY);
        onNavigate("upload");
      },
    }),
    [current, storageOk, update, base, onNavigate],
  );
  return <JourneyCtx.Provider value={value}>{children}</JourneyCtx.Provider>;
}

// eslint-disable-next-line react-refresh/only-export-components
export function useJourney(): Ctx {
  const c = useContext(JourneyCtx);
  if (!c) throw new Error("useJourney must be used within JourneyProvider");
  return c;
}

/** Can this stop be opened from the route? Finished stops, the current one, and the next one. */
export function reachable(s: JourneyState, key: StepKey, hasResume: boolean): boolean {
  const k = stopOf(key);
  if (k === "upload") return true;
  if (!hasResume) return false;
  if (s.done.includes(k) || stopOf(s.step) === k) return true;
  // With a resume, the analysis and the two "where next" stops are always open.
  if (k === "ats" || k === "job" || k === "jobs") return true;
  return false;
}
