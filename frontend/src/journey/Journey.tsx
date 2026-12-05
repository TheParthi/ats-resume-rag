// /start — the guided path from upload to applying. One route per step (/start/<step>), the
// progress route on top, and the journey state in localStorage so a refresh keeps your place.
import { useCallback, useEffect, useId, useState, type CSSProperties } from "react";
import { Link, Navigate, useNavigate, useParams } from "react-router-dom";
import { useResume } from "../context/ResumeContext";
import { IconCheck } from "../components/icons";
import { IconChevron } from "../components/report/icons";
import { JourneyProvider, STOPS, isStep, reachable, stopIndex, stopOf, useJourney, type JourneyState, type StepKey } from "./state";
import UploadStep from "./steps/UploadStep";
import AtsStep from "./steps/AtsStep";
import JobStep from "./steps/JobStep";
import OptimizeStep from "./steps/OptimizeStep";
import TemplateStep from "./steps/TemplateStep";
import BuildStep from "./steps/BuildStep";
import DownloadStep from "./steps/DownloadStep";
import JobsStep from "./steps/JobsStep";
import "../components/report/report.css";
import "./journey.css";

function storedStep(key: string): StepKey | null {
  try {
    const s = JSON.parse(localStorage.getItem(key) ?? "null") as { v?: number; step?: string } | null;
    return s?.v === 1 && isStep(s.step) ? s.step : null;
  } catch {
    return null;
  }
}

export default function Journey({ base = "/start", storageKey = "landed:journey" }: { base?: string; storageKey?: string }) {
  const { step } = useParams();
  const navigate = useNavigate();
  const onNavigate = useCallback((to: StepKey) => navigate(`${base}/${to}`), [navigate, base]);
  if (!isStep(step)) return <Navigate to={`${base}/${storedStep(storageKey) ?? "upload"}`} replace />;
  return (
    <JourneyProvider step={step} base={base} storageKey={storageKey} onNavigate={onNavigate}>
      <Shell />
    </JourneyProvider>
  );
}

function Shell() {
  const { s, update, storageOk } = useJourney();
  const { resume, doc, activeId, parsing } = useResume();
  const [settled, setSettled] = useState(false);

  // Saved resumes come back from IndexedDB a moment after load; wait for them before
  // deciding that there is no resume.
  useEffect(() => {
    const t = setTimeout(() => setSettled(true), 450);
    return () => clearTimeout(t);
  }, []);

  // A different resume became active: everything worked out for the old one is dropped.
  // The job description stays, so you can compare two resumes against one job.
  useEffect(() => {
    if (!activeId || activeId === s.resumeId) return;
    update((p) => ({
      ...p,
      resumeId: activeId,
      done: p.resumeId ? p.done.filter((d) => d === "upload") : p.done,
      optimizationId: p.resumeId ? null : p.optimizationId,
      accepted: p.resumeId ? null : p.accepted,
      versions: p.resumeId ? { original: null, optimized: null, edited: null, exported: null } : p.versions,
      cache: p.resumeId
        ? { ...p.cache, scores: null, match: null, matchFor: null, optimization: null, decisions: {}, answers: [], profile: null, letter: null, recheck: null }
        : p.cache,
    }));
  }, [activeId, s.resumeId, update]);

  const needsResume = s.step !== "upload";
  let body;
  if (needsResume && !resume && !parsing) {
    body = settled ? <UploadStep reason="Upload a resume to continue. Your progress picks up from here." /> : <div className="jy-hold" aria-hidden="true" />;
  } else if (needsResume && resume && !doc && !parsing) {
    body = (
      <div className="jy-note is-pending" role="status">
        <p className="jy-note-title">The guided path needs the newer resume reader, which is switched off on this server.</p>
        <div className="jy-note-body">
          <p>
            You can still use the <Link to="/analyze">ATS score</Link> and <Link to="/builder">builder</Link> pages.
          </p>
        </div>
      </div>
    );
  } else {
    body = <StepBody step={s.step} />;
  }

  return (
    <div className="jr">
      <Route />
      {!storageOk && (
        <p className="jy-note is-pending jy-storage" role="status">
          This browser is blocking storage, so your progress lasts only until this tab closes.
        </p>
      )}
      <div className="jy-step" key={stopOf(s.step)}>
        {body}
      </div>
    </div>
  );
}

function StepBody({ step }: { step: StepKey }) {
  switch (step) {
    case "upload":
      return <UploadStep />;
    case "ats":
      return <AtsStep />;
    case "job":
      return <JobStep />;
    case "optimize":
      return <OptimizeStep />;
    case "template":
      return <TemplateStep />;
    case "build":
      return <BuildStep />;
    case "download":
    case "letter":
      return <DownloadStep />;
    case "jobs":
      return <JobsStep />;
  }
}

/* ---- The progress route ------------------------------------------------ */

function stateOf(s: JourneyState, key: StepKey, hasResume: boolean): "done" | "current" | "open" | "locked" {
  if (stopOf(s.step) === key) return "current";
  if (s.done.includes(key) && (hasResume || key === "upload")) return "done";
  return reachable(s, key, hasResume) ? "open" : "locked";
}

const STATE_WORD = { done: "completed", current: "current step", open: "available", locked: "not available yet" };

function Stops({ onPick }: { onPick?: () => void }) {
  const { s, base } = useJourney();
  const { resume } = useResume();
  return (
    <ol className="jy-route-list">
      {STOPS.map((st, i) => {
        const state = stateOf(s, st.key, !!resume);
        const inner = (
          <>
            <span className="jy-route-n" aria-hidden="true">
              {state === "done" ? <IconCheck width={13} height={13} /> : i + 1}
            </span>
            <span className="jy-route-label">{st.label}</span>
            <span className="az-sr">, {STATE_WORD[state]}</span>
          </>
        );
        return (
          <li key={st.key} className={"jy-route-stop is-" + state}>
            {state === "locked" ? (
              <span className="jy-route-link" aria-disabled="true">
                {inner}
              </span>
            ) : (
              <Link
                className="jy-route-link"
                to={`${base}/${st.key}`}
                aria-current={state === "current" ? "step" : undefined}
                onClick={onPick}
              >
                {inner}
              </Link>
            )}
          </li>
        );
      })}
    </ol>
  );
}

function Route() {
  const { s } = useJourney();
  const [open, setOpen] = useState(false);
  const listId = useId();
  const i = stopIndex(s.step);
  const here = STOPS[i];
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open]);
  return (
    <nav className="jy-route" aria-label="Your progress" style={{ "--jy-p": (i + 1) / STOPS.length } as CSSProperties}>
      <div className="jy-route-wide">
        <Stops />
      </div>
      <div className="jy-route-compact">
        <button type="button" className="jy-route-toggle" aria-expanded={open} aria-controls={listId} onClick={() => setOpen((o) => !o)}>
          <span>
            Step {i + 1} of {STOPS.length}
            <strong>{here.label}</strong>
          </span>
          <IconChevron width={18} height={18} className={open ? "is-open" : ""} />
        </button>
        <span className="jy-route-bar" aria-hidden="true">
          <i />
        </span>
        {open && (
          <div id={listId} className="jy-route-drop">
            <Stops onPick={() => setOpen(false)} />
          </div>
        )}
      </div>
    </nav>
  );
}
