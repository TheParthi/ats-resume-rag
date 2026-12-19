// Optimise for the job: ask about gaps first, run the server's optimiser and show its real
// stages, then let the visitor accept or reject every change before anything is carried forward.
import { useEffect, useMemo, useRef, useState } from "react";
import { useResume } from "../../context/ResumeContext";
import { IconArrow, IconCheck } from "../../components/icons";
import { IconX } from "../../components/report/icons";
import {
  NotAvailable,
  failMessage,
  getOptimization,
  startOptimization,
  structuredScores,
  type Answer,
  type OptResult,
  type OptStage,
  type Scores,
} from "../../journeyApi";
import { applyChanges, asText, wordDiff } from "../changes";
import { Busy, ErrorNote, StepHead, Unavailable, cleanName } from "../bits";
import { useJourney } from "../state";
import AllowanceHint from "../../auth/AllowanceHint";

const POLL_MS = 800;
const SLOW_MS = 20_000;

type Phase =
  | { k: "ask" }
  | { k: "running"; stages: OptStage[]; since: number }
  | { k: "failed"; message: string }
  | { k: "expired" }
  | { k: "unavailable" };

export default function OptimizeStep() {
  const { doc } = useResume();
  const { s, update, advance, go } = useJourney();
  const result = s.cache.optimization;
  const [phase, setPhase] = useState<Phase>(() => (s.optimizationId && !result ? { k: "running", stages: [], since: Date.now() } : { k: "ask" }));
  const [slow, setSlow] = useState(false);
  const pollId = useRef(s.optimizationId && !result ? s.optimizationId : null);
  const [pollKey, setPollKey] = useState(0);

  // Poll the server's job until it finishes. Every stage shown comes from the server.
  useEffect(() => {
    const id = pollId.current;
    if (!id) return;
    const ctl = new AbortController();
    let timer = 0;
    const started = Date.now();
    let misses = 0; // network blips in a row; a few are retried before giving up
    const slowT = window.setTimeout(() => setSlow(true), SLOW_MS);
    const tick = async () => {
      try {
        const o = await getOptimization(id, ctl.signal);
        if (ctl.signal.aborted) return;
        misses = 0;
        if (o.state === "done" && o.result) {
          pollId.current = null;
          const decisions: Record<string, boolean> = {};
          update((p) => ({ ...p, cache: { ...p.cache, optimization: o.result, decisions } }));
          setPhase({ k: "ask" });
          return;
        }
        if (o.state === "failed") {
          pollId.current = null;
          setPhase({ k: "failed", message: o.error ?? "The optimiser stopped without saying why." });
          return;
        }
        setPhase({ k: "running", stages: o.stages, since: started });
        timer = window.setTimeout(tick, POLL_MS);
      } catch (e) {
        if (ctl.signal.aborted) return;
        if (e instanceof TypeError && ++misses <= 5) {
          timer = window.setTimeout(tick, POLL_MS * 2 * misses);
          return;
        }
        pollId.current = null;
        if (e instanceof NotAvailable) {
          // The server forgets finished jobs after 15 minutes.
          update((p) => ({ ...p, optimizationId: null }));
          setPhase({ k: "expired" });
        } else setPhase({ k: "failed", message: failMessage(e) });
      }
    };
    tick();
    return () => {
      ctl.abort();
      clearTimeout(timer);
      clearTimeout(slowT);
    };
  }, [pollKey, update]);

  async function start(answers: Answer[]) {
    if (!doc) return;
    setSlow(false);
    setPhase({ k: "running", stages: [], since: Date.now() });
    try {
      const { id } = await startOptimization(doc, s.job, answers);
      pollId.current = id;
      update((p) => ({ ...p, optimizationId: id, cache: { ...p.cache, answers, optimization: null, decisions: {} } }));
      setPollKey((n) => n + 1);
    } catch (e) {
      if (e instanceof NotAvailable) setPhase({ k: "unavailable" });
      else setPhase({ k: "failed", message: failMessage(e) });
    }
  }

  const keepOriginal = () => {
    update((p) => ({ ...p, accepted: null, versions: { ...p.versions, optimized: null, original: result?.base ?? p.versions.original } }));
    advance("optimize", "template");
  };

  if (!doc) return null;
  const jobName = s.job?.title || "this job";

  return (
    <section aria-labelledby="jy-opt-title">
      <StepHead
        id="jy-opt-title"
        title={phase.k === "running" ? "We’re building your job-targeted resume" : result ? "Review every change" : "Optimise for " + jobName}
        lede={
          result && phase.k !== "running"
            ? "Nothing is applied until you accept it. Rejected changes leave your original wording."
            : "We only reword what your resume already says. Anything missing becomes a question for you, never new text."
        }
      />

      {phase.k === "running" && <Progress stages={phase.stages} slow={slow} />}

      {phase.k === "unavailable" && (
        <Unavailable what="Resume optimisation">
          <p>Your original resume is unchanged. You can carry it forward to a template now, and optimise later.</p>
          <div className="jy-actions">
            <button type="button" className="jy-btn is-primary" onClick={keepOriginal}>
              Continue with my original resume <IconArrow width={17} height={17} />
            </button>
            <button type="button" className="jy-btn" onClick={() => setPhase({ k: "ask" })}>
              Back
            </button>
          </div>
        </Unavailable>
      )}

      {phase.k === "failed" && (
        <ErrorNote message={`The optimisation didn’t finish: ${phase.message}`} onRetry={() => start(s.cache.answers)}>
          <p>Your original resume is kept exactly as it was.</p>
          <button type="button" className="jy-btn is-quiet" onClick={keepOriginal}>
            Continue with my original
          </button>
        </ErrorNote>
      )}

      {phase.k === "expired" && (
        <ErrorNote message="This optimisation finished more than 15 minutes ago, and the server no longer keeps it." onRetry={() => start(s.cache.answers)}>
          <p>Nothing was lost from your resume. Run it again to see the changes.</p>
        </ErrorNote>
      )}

      {phase.k === "ask" && !result && <Ask onStart={start} onSkip={keepOriginal} />}

      {phase.k === "ask" && result && <Results result={result} onRerun={start} onOriginal={keepOriginal} />}

      {!s.job && phase.k === "ask" && !result && (
        <p className="jy-aside-link">
          Without a job description, the optimiser can only tidy wording in general.{" "}
          <button type="button" className="jy-link" onClick={() => go("job")}>
            Add a job description
          </button>
        </p>
      )}
    </section>
  );
}

/* ---- Real progress ------------------------------------------------------ */

const STAGE_WORD: Record<OptStage["state"], string> = { pending: "Waiting", running: "Working", done: "Done", skipped: "Skipped", failed: "Failed" };

function Progress({ stages, slow }: { stages: OptStage[]; slow: boolean }) {
  const now = stages.find((x) => x.state === "running");
  return (
    <div className="jy-progress">
      <p className="az-sr" aria-live="polite">
        {now ? now.label : stages.length ? "Finishing" : "Starting"}
      </p>
      {stages.length === 0 ? (
        <Busy label="Sending your resume to the optimiser…" />
      ) : (
        <ol className="jy-stages">
          {stages.map((st) => (
            <li key={st.key} className={"jy-stage is-" + st.state}>
              <span className="jy-stage-mark" aria-hidden="true">
                {st.state === "done" ? <IconCheck width={14} height={14} /> : st.state === "failed" ? <IconX width={13} height={13} /> : st.state === "skipped" ? "–" : null}
              </span>
              <span className="jy-stage-label">{st.label}</span>
              <span className="jy-stage-state">{STAGE_WORD[st.state]}</span>
              {st.note && <span className="jy-stage-note">{st.note}</span>}
            </li>
          ))}
        </ol>
      )}
      {slow && (
        <p className="jy-fine jy-slow" role="status">
          This is taking longer than usual. The rewrite stage uses an AI model that can queue for up to a minute on the free tier. Your original resume
          is untouched; you can leave this tab open and come back.
        </p>
      )}
    </div>
  );
}

/* ---- Before starting: gaps the visitor can confirm --------------------- */

function Ask({ onStart, onSkip }: { onStart: (a: Answer[]) => void; onSkip: () => void }) {
  const { s } = useJourney();
  const match = s.job && s.cache.matchFor === s.job.text ? s.cache.match : null;
  const gaps = useMemo(
    () => (match?.requirements ?? []).filter((r) => r.id && (r.status === "MISSING" || r.status === "UNVERIFIED") && r.strength !== "unverifiable"),
    [match],
  );
  const [ans, setAns] = useState<Record<string, { has: boolean | null; detail: string }>>(() =>
    Object.fromEntries(s.cache.answers.map((a) => [a.requirement_id, { has: a.confirmed, detail: a.detail }])),
  );
  const answers: Answer[] = gaps
    .filter((g) => ans[g.id!]?.has !== null && ans[g.id!]?.has !== undefined)
    .map((g) => ({ requirement_id: g.id!, confirmed: !!ans[g.id!].has, detail: ans[g.id!].has ? ans[g.id!].detail.trim().slice(0, 300) : "" }));
  const needsDetail = gaps.some((g) => ans[g.id!]?.has === true && !ans[g.id!].detail.trim());

  return (
    <div className="jy-ask">
      {gaps.length > 0 ? (
        <section aria-labelledby="jy-ask-t" className="jy-block">
          <h2 id="jy-ask-t" className="jy-h2">
            Before we start: do you have these? <span className="jy-count">{gaps.length}</span>
          </h2>
          <p className="jy-block-lede">
            The job asks for them and your resume doesn’t show them. If you do have one, say where; we’ll only use what you write. Skip any you’re
            unsure about.
          </p>
          <ul className="jy-qs">
            {gaps.map((g) => {
              const a = ans[g.id!] ?? { has: null, detail: "" };
              const set = (v: Partial<typeof a>) => setAns((p) => ({ ...p, [g.id!]: { ...a, ...v } }));
              return (
                <li key={g.id} className="jy-q">
                  <fieldset>
                    <legend>
                      {cleanName(g.requirement)}
                      {g.priority === "must" && <span className="jy-prio">Mandatory</span>}
                    </legend>
                    <div className="jy-q-opts">
                      <label className={"jy-opt" + (a.has === true ? " is-on" : "")}>
                        <input type="radio" name={"q-" + g.id} checked={a.has === true} onChange={() => set({ has: true })} />I do have this
                      </label>
                      <label className={"jy-opt" + (a.has === false ? " is-on" : "")}>
                        <input type="radio" name={"q-" + g.id} checked={a.has === false} onChange={() => set({ has: false })} />I don’t
                      </label>
                    </div>
                    {a.has === true && (
                      <label className="jy-field">
                        <span>Where, briefly (a job, project or course)</span>
                        <input value={a.detail} maxLength={300} onChange={(e) => set({ detail: e.target.value })} placeholder="e.g. Built a Tableau dashboard in my final-year project" />
                      </label>
                    )}
                  </fieldset>
                </li>
              );
            })}
          </ul>
        </section>
      ) : (
        match &&
        !match.extended && <p className="jy-fine">Gap questions need the updated matcher, which this server doesn’t have yet; the optimiser will ask any it needs.</p>
      )}
      {needsDetail && <p className="jy-fine">Add a few words for each “I do have this”, so the wording can point to something real.</p>}
      <div className="jy-actions">
        <button type="button" className="jy-btn is-primary" disabled={needsDetail} onClick={() => onStart(answers)}>
          Optimise my resume <IconArrow width={17} height={17} />
        </button>
        <button type="button" className="jy-btn" onClick={onSkip}>
          Use my original resume
        </button>
      </div>
      <AllowanceHint feature="optimization" className="jy-fine" />
    </div>
  );
}

/* ---- Results ----------------------------------------------------------- */

function where(path: string): string {
  const p = path.split(".");
  if (p[0] === "summary") return "Summary";
  if (p[0] === "experience") return `Experience ${Number(p[1]) + 1}${p[2] === "bullets" ? `, point ${Number(p[3]) + 1}` : ""}`;
  if (p[0] === "skillGroups" || p[0] === "skills") return "Skills order";
  if (p[0] === "sectionOrder") return "Section order";
  if (p[0].startsWith("custom:")) return `${p[0].slice(7).replace(/^\w/, (c) => c.toUpperCase())}${p[2] ? `, item ${Number(p[2]) + 1}` : ""}`;
  return path;
}
const KIND: Record<string, string> = {
  rewrite: "Reworded",
  summary: "Rewritten",
  skills_order: "Skills reordered",
  section_order: "Sections reordered",
  remove: "Removed",
};

function Diff({ before, after }: { before: string; after: string }) {
  const parts = wordDiff(before, after);
  return (
    <p className="jy-diff">
      {parts.map((d, i) =>
        d.t === "same" ? (
          <span key={i}>{d.s}</span>
        ) : d.t === "add" ? (
          <ins key={i}>
            <span className="az-sr">[added: </span>
            {d.s}
            <span className="az-sr">]</span>
          </ins>
        ) : (
          <del key={i}>
            <span className="az-sr">[removed: </span>
            {d.s}
            <span className="az-sr">]</span>
          </del>
        ),
      )}
    </p>
  );
}

function moved(a: Scores, b: Scores): boolean {
  return a.ats !== b.ats || a.quality !== b.quality || a.fit !== b.fit || a.must_met !== b.must_met || a.nice_met !== b.nice_met;
}

// The server writes orders with arrows or commas; show both the same way.
const list = (t: string) =>
  t
    .split(/\s*(?:→|,)\s*/)
    .filter(Boolean)
    .join(", ");

function Reorder({ before, after }: { before: string; after: string }) {
  return (
    <dl className="jy-reorder">
      <div>
        <dt>Before</dt>
        <dd>{list(before)}</dd>
      </div>
      <div>
        <dt>After</dt>
        <dd>{list(after)}</dd>
      </div>
    </dl>
  );
}

function Compare({ a, b }: { a: Scores; b: Scores }) {
  const rows: { name: string; x: string; y: string; up: boolean | null }[] = [
    { name: "ATS compatibility", x: String(a.ats ?? "–"), y: String(b.ats ?? "–"), up: a.ats !== null && b.ats !== null ? b.ats > a.ats : null },
    { name: "Resume quality", x: String(a.quality ?? "–"), y: String(b.quality ?? "–"), up: a.quality !== null && b.quality !== null ? b.quality > a.quality : null },
    { name: "Job fit", x: a.fit === null ? "–" : `${a.fit}%`, y: b.fit === null ? "–" : `${b.fit}%`, up: a.fit !== null && b.fit !== null ? b.fit > a.fit : null },
    { name: "Mandatory met", x: `${a.must_met}/${a.must_total}`, y: `${b.must_met}/${b.must_total}`, up: b.must_met > a.must_met },
    { name: "Preferred met", x: `${a.nice_met}/${a.nice_total}`, y: `${b.nice_met}/${b.nice_total}`, up: b.nice_met > a.nice_met },
  ];
  return (
    <table className="jy-compare">
      <caption className="az-sr">Scores before and after the proposed changes</caption>
      <thead>
        <tr>
          <th scope="col">Check</th>
          <th scope="col">Before</th>
          <th scope="col">After</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((r) => (
          <tr key={r.name} className={r.up ? "is-up" : ""}>
            <th scope="row">{r.name}</th>
            <td>{r.x}</td>
            <td>
              {r.y}
              {r.up && <span className="jy-up"> raised</span>}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function Results({ result, onRerun, onOriginal }: { result: OptResult; onRerun: (a: Answer[]) => void; onOriginal: () => void }) {
  const { doc } = useResume();
  const { s, update, advance } = useJourney();
  const decisions = s.cache.decisions;
  const proposed = result.changes.filter((c) => c.status === "proposed");
  const blocked = result.changes.filter((c) => c.status === "rejected");
  const accepted = proposed.filter((c) => decisions[c.id] === true);
  const decided = proposed.filter((c) => decisions[c.id] !== undefined).length;
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const listRef = useRef<HTMLElement>(null);
  const [qa, setQa] = useState<Record<string, { has: boolean | null; detail: string }>>({});

  // Section keys read as their names ("custom:projects" → "Academic projects").
  const label = (k: string) =>
    k.startsWith("custom:")
      ? (result.base.customSections.find((c) => c.id === k.slice(7))?.title ?? k.slice(7))
      : ({ summary: "Profile", experience: "Experience", skills: "Skills", education: "Education" } as Record<string, string>)[k] ?? k;
  const show = (v: unknown) => asText(v).replace(/\bcustom:[\w-]+|\b(summary|experience|skills|education)\b(?=\s*(?:,|→|$))/g, (m) => label(m));
  // A gap the optimiser also asks about is shown once, as its question.
  const asked = new Set(result.questions.map((q) => cleanName(q.requirement ?? "").toLowerCase()));
  const gaps = result.remaining_gaps.filter((g) => !asked.has(cleanName(g.requirement).toLowerCase()));
  const decide = (ids: string[], v: boolean) =>
    update((p) => ({ ...p, cache: { ...p.cache, decisions: { ...p.cache.decisions, ...Object.fromEntries(ids.map((id) => [id, v])) } } }));
  const lineText = (n: number) => doc?.lines.find((l) => l.n === n)?.text ?? "";

  async function carryOn() {
    setBusy(true);
    setNote(null);
    const ids = new Set(accepted.map((c) => c.id));
    const { resume, skipped } = applyChanges(result.base, result.changes, ids);
    let recheck = null;
    try {
      recheck = await structuredScores(resume, s.job);
    } catch (e) {
      if (!(e instanceof NotAvailable)) {
        setNote(`We couldn’t re-check your choices (${failMessage(e)}). You can try again, or continue without the re-check.`);
        setBusy(false);
        return;
      }
    }
    update((p) => ({
      ...p,
      accepted: { changeIds: [...ids].filter((id) => !skipped.includes(id)), at: new Date().toISOString() },
      versions: { ...p.versions, original: result.base, optimized: ids.size ? resume : null },
      cache: { ...p.cache, recheck },
    }));
    setBusy(false);
    advance("optimize", "template");
  }

  return (
    <div className="jy-results">
      <div className="jy-res-top">
        {result.stop_reason && (
          <div className="jy-note is-pending" role="status">
            <div>
              <p className="jy-note-title">{/^[a-z]/.test(result.stop_reason) ? `Stopped because ${result.stop_reason}.` : result.stop_reason}</p>
              {result.iterations > 0 && (
                <p className="jy-note-body">
                  {result.iterations} {result.iterations === 1 ? "pass" : "passes"} over your resume.
                </p>
              )}
            </div>
          </div>
        )}
        {moved(result.original, result.optimized) ? (
          <>
            <Compare a={result.original} b={result.optimized} />
            <p className="jy-fine">“After” assumes every proposed change is accepted. When you continue, we re-check exactly the changes you chose.</p>
          </>
        ) : (
          <details className="jy-method">
            <summary>Your scores stay the same with these changes. Show the scores</summary>
            <Compare a={result.original} b={result.optimized} />
          </details>
        )}
      </div>

      <section ref={listRef} className="jy-block" aria-labelledby="jy-ch-t" tabIndex={-1}>
        <div className="jy-ch-head">
          <h2 id="jy-ch-t" className="jy-h2">
            Proposed changes <span className="jy-count">{proposed.length}</span>
          </h2>
          {proposed.length > 1 && (
            <div className="jy-ch-all">
              <button type="button" className="jy-btn is-quiet" onClick={() => decide(proposed.map((c) => c.id), true)}>
                Accept all
              </button>
              <button type="button" className="jy-btn is-quiet" onClick={() => decide(proposed.map((c) => c.id), false)}>
                Reject all
              </button>
            </div>
          )}
        </div>
        <p className="jy-block-lede" aria-live="polite">
          {decided} of {proposed.length} decided, {accepted.length} accepted. Undecided changes are left out.
        </p>
        {proposed.length === 0 && <p className="jy-clean">The optimiser found nothing it could improve without inventing something.</p>}
        <ol className="jy-changes">
          {proposed.map((c) => {
            const d = decisions[c.id];
            return (
              <li key={c.id} className={"jy-change" + (d === true ? " is-yes" : d === false ? " is-no" : "")}>
                <p className="jy-change-where">
                  <span className="jy-change-kind">{KIND[c.kind] ?? "Changed"}</span> {where(c.path)}
                </p>
                {c.kind === "remove" ? (
                  <Diff before={show(c.before)} after="" />
                ) : c.op === "order" || /order/.test(c.kind) || c.path === "sectionOrder" ? (
                  <Reorder before={show(c.before)} after={show(c.after)} />
                ) : (
                  <Diff before={show(c.before)} after={show(c.after)} />
                )}
                <p className="jy-change-why">{c.reason}</p>
                {c.source_lines.length > 0 && (
                  <p className="jy-change-src">
                    From line{c.source_lines.length > 1 ? "s" : ""} {c.source_lines.join(", ")}: “{c.source_lines.map(lineText).filter(Boolean).join(" / ")}”
                  </p>
                )}
                <div className="jy-seg" role="group" aria-label={`Decision for ${where(c.path)}`}>
                  <button type="button" aria-pressed={d === true} className={d === true ? "is-on is-yes" : ""} onClick={() => decide([c.id], true)}>
                    <IconCheck width={15} height={15} /> Accept
                  </button>
                  <button type="button" aria-pressed={d === false} className={d === false ? "is-on is-no" : ""} onClick={() => decide([c.id], false)}>
                    <IconX width={15} height={15} /> Reject
                  </button>
                </div>
                {d === false && <p className="jy-fine">Rejected: your original wording stays.</p>}
              </li>
            );
          })}
        </ol>
      </section>

      {blocked.length > 0 && (
        <section className="jy-block" aria-labelledby="jy-bl-t">
          <h2 id="jy-bl-t" className="jy-h2">
            Changes our checker blocked <span className="jy-count">{blocked.length}</span>
          </h2>
          <p className="jy-block-lede">
            Every rewrite is checked against your own lines. These would have added a tool, number, name or date your resume doesn’t show, so they
            were stopped and can’t be applied.
          </p>
          <ol className="jy-changes is-blocked">
            {blocked.map((c) => (
              <li key={c.id} className="jy-change">
                <p className="jy-change-where">
                  <span className="jy-change-kind">{KIND[c.kind] ?? "Changed"}</span> {where(c.path)}
                </p>
                <Diff before={show(c.before)} after={show(c.after)} />
                <p className="jy-change-why">
                  <strong>Blocked:</strong> {c.validator_note ?? "it didn’t pass the truthfulness check."}
                </p>
              </li>
            ))}
          </ol>
        </section>
      )}

      {gaps.length > 0 && (
        <section className="jy-block" aria-labelledby="jy-gap-t">
          <h2 id="jy-gap-t" className="jy-h2">
            Still missing <span className="jy-count">{gaps.length}</span>
          </h2>
          <p className="jy-block-lede">Rewording can’t add these. Learn or do them, then add them in your own words.</p>
          <ul className="jy-gaps">
            {gaps.map((g, i) => (
              <li key={i}>
                <strong>{cleanName(g.requirement)}</strong>
                {g.priority === "must" && <span className="jy-prio">Mandatory</span>}
                <span>{g.why}</span>
              </li>
            ))}
          </ul>
        </section>
      )}

      {result.questions.length > 0 && (
        <section className="jy-block" aria-labelledby="jy-rq-t">
          <h2 id="jy-rq-t" className="jy-h2">
            Questions for you <span className="jy-count">{result.questions.length}</span>
          </h2>
          <p className="jy-block-lede">Answer any you can and run it again; your answers are the only new facts it may use.</p>
          <ul className="jy-qs">
            {result.questions.map((q) => {
              const a = qa[q.requirement_id] ?? { has: null, detail: "" };
              const set = (v: Partial<typeof a>) => setQa((p) => ({ ...p, [q.requirement_id]: { ...a, ...v } }));
              return (
                <li key={q.requirement_id} className="jy-q">
                  <fieldset>
                    <legend>
                      {q.question ?? q.text ?? q.requirement}
                      {q.status && <span className="jy-prio">{q.status.toLowerCase() === "partial" ? "Partly shown" : q.status.toLowerCase() === "unverified" ? "Not shown in use" : "Missing"}</span>}
                    </legend>
                    <div className="jy-q-opts">
                      <label className={"jy-opt" + (a.has === true ? " is-on" : "")}>
                        <input type="radio" name={"rq-" + q.requirement_id} checked={a.has === true} onChange={() => set({ has: true })} />I do have this
                      </label>
                      <label className={"jy-opt" + (a.has === false ? " is-on" : "")}>
                        <input type="radio" name={"rq-" + q.requirement_id} checked={a.has === false} onChange={() => set({ has: false })} />I don’t
                      </label>
                    </div>
                    {a.has === true && (
                      <label className="jy-field">
                        <span>Where, briefly</span>
                        <input value={a.detail} maxLength={300} onChange={(e) => set({ detail: e.target.value })} />
                      </label>
                    )}
                  </fieldset>
                </li>
              );
            })}
          </ul>
          <button
            type="button"
            className="jy-btn"
            disabled={!Object.values(qa).some((a) => a.has !== null) || Object.values(qa).some((a) => a.has === true && !a.detail.trim())}
            onClick={() =>
              onRerun([
                ...s.cache.answers.filter((a) => !(a.requirement_id in qa)),
                ...Object.entries(qa)
                  .filter(([, a]) => a.has !== null)
                  .map(([id, a]) => ({ requirement_id: id, confirmed: !!a.has, detail: a.has ? a.detail.trim() : "" })),
              ])
            }
          >
            Run again with my answers
          </button>
        </section>
      )}

      {busy && <Busy label="Applying your choices and re-checking the result…" />}
      {note && <ErrorNote message={note} onRetry={carryOn} />}

      <div className="jy-actions is-sticky">
        <button type="button" className="jy-btn is-primary" disabled={busy} onClick={carryOn}>
          {accepted.length ? `Continue to template selection with ${accepted.length} ${accepted.length === 1 ? "change" : "changes"}` : "Continue to template selection"}
          <IconArrow width={17} height={17} />
        </button>
        <button
          type="button"
          className="jy-btn"
          onClick={() => {
            listRef.current?.scrollIntoView({ block: "start" });
            listRef.current?.focus({ preventScroll: true });
          }}
        >
          Back to the changes
        </button>
        <button type="button" className="jy-btn is-quiet" onClick={onOriginal}>
          Use my original resume
        </button>
      </div>
    </div>
  );
}
