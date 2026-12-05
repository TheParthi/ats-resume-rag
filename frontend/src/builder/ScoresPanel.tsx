// Final scores of the resume as it will be exported, from POST /v2/structured/scores.
// Asked again 1.5 s after edits stop; the server renders the resume to text the way a
// template reads and re-scores it with its own rules (nothing is computed in the browser).
import { useEffect, useMemo, useState } from "react";
import type { ResumeData } from "./model";
import { fetchStructuredScores, type StructuredScores } from "./exportApi";

type Phase = "waiting" | "loading" | "ok" | "unavailable" | "error";
interface State {
  phase: Phase;
  /** The request body this phase belongs to; a different body means an edit is waiting. */
  forBody?: string;
  /** Last good answer, kept on screen (dimmed) while a new one is on its way. */
  data: StructuredScores | null;
  message?: string;
}

const DEBOUNCE_MS = 1500;

function Score({ label, value }: { label: string; value: number | null | undefined }) {
  const n = typeof value === "number" ? Math.round(value) : null;
  return (
    <div className="bd-score">
      <span className="bd-score-n">{n ?? "–"}</span>
      <span className="bd-score-l">
        {label}
        <small>{n === null ? "not scored" : "out of 100"}</small>
      </span>
    </div>
  );
}

export function ScoresPanel({ resume }: { resume: ResumeData }) {
  const body = useMemo(() => JSON.stringify(resume), [resume]);
  const [state, setState] = useState<State>({ phase: "waiting", data: null });
  const [retry, setRetry] = useState(0);

  useEffect(() => {
    const ctrl = new AbortController();
    const t = setTimeout(async () => {
      setState((s) => ({ ...s, phase: "loading", forBody: body }));
      try {
        const r = await fetchStructuredScores(JSON.parse(body) as ResumeData, ctrl.signal);
        if (r.kind === "ok") setState({ phase: "ok", data: r.data, forBody: body });
        else if (r.kind === "unavailable") setState({ phase: "unavailable", data: null, forBody: body });
        else setState((s) => ({ phase: "error", data: s.data, message: r.message, forBody: body }));
      } catch {
        /* aborted: a newer edit is on its way */
      }
    }, DEBOUNCE_MS);
    return () => {
      clearTimeout(t);
      ctrl.abort();
    };
  }, [body, retry]);

  const data = state.data;
  // An edit since the last answer: show "waiting" until the debounced request starts.
  const phase: Phase = state.forBody !== body && state.phase !== "unavailable" ? "waiting" : state.phase;
  const busy = phase === "loading" || phase === "waiting";

  return (
    <section className="bd-scores" aria-labelledby="bd-scores-h" aria-busy={busy}>
      <div className="bd-scores-head">
        <h2 id="bd-scores-h">Final scores</h2>
        <span className="bd-scores-state" role="status">
          {phase === "waiting" && (data ? "Will re-check when you pause" : "Checking soon…")}
          {phase === "loading" && <><span className="bd-spin" aria-hidden="true" /> Checking…</>}
          {phase === "ok" && "Up to date"}
        </span>
      </div>
      {phase === "unavailable" ? (
        <p className="bd-scores-msg">
          Live scores are not available yet: this server does not have the scoring check. Your resume and downloads
          are not affected.
        </p>
      ) : phase === "error" && !data ? (
        <div className="bd-scores-msg err">
          <p>{state.message}</p>
          <button type="button" className="bd-btn" onClick={() => setRetry((n) => n + 1)}>
            Try again
          </button>
        </div>
      ) : data ? (
        <>
          <div className={"bd-score-row" + (busy ? " stale" : "")}>
            <Score label="ATS compatibility" value={data.ats_compatibility?.score} />
            <Score label="Resume quality" value={data.resume_quality?.score} />
          </div>
          <p className="bd-scores-foot">
            Read as {data.text_lines} line{data.text_lines === 1 ? "" : "s"} of text. Parsing confidence:{" "}
            <strong>{data.parsing?.level ?? "unknown"}</strong>
            {data.parsing?.level === "low" && " (scores are shown but may be off)"}.
          </p>
          {phase === "error" && (
            <p className="bd-scores-msg err">
              Showing the last result. {state.message}{" "}
              <button type="button" className="bd-link" onClick={() => setRetry((n) => n + 1)}>
                Try again
              </button>
            </p>
          )}
        </>
      ) : (
        <div className="bd-score-row skeleton" aria-hidden="true">
          <div className="bd-score" />
          <div className="bd-score" />
        </div>
      )}
    </section>
  );
}
