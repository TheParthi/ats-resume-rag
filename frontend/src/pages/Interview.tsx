import { useState, type CSSProperties, type KeyboardEvent } from "react";
import { PageHeader, UploadCard, JDField } from "../components/common";
import Working from "../components/report/Working";
import { IconBack, IconChevron, IconEye, IconEyeOff, IconWarn } from "../components/report/icons";
import { useRevealOnRun } from "../components/report/motion";
import { useResume } from "../context/ResumeContext";
import { IconCheck } from "../components/icons";
import { interviewDoc, type InterviewQuestion } from "../api";
import "../components/report/report.css";
import "./interview.css";

// The three filter choices. "All" shows everything; the other two match a
// question's `type` string (case-insensitive, so "Technical" / "technical" both
// count).
type Filter = "All" | "Technical" | "Behavioral";
const FILTERS: Filter[] = ["All", "Technical", "Behavioral"];

const matches = (q: InterviewQuestion, f: Filter) => f === "All" || q.type.toLowerCase() === f.toLowerCase();

export default function Interview() {
  const { resume, doc, jd } = useResume();
  const [questions, setQuestions] = useState<InterviewQuestion[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [filter, setFilter] = useState<Filter>("All");
  const [jump, setJump] = useState(0);
  const deckRef = useRevealOnRun(jump);

  async function run() {
    if (!resume) return;
    setError(null);
    setQuestions(null);
    setFilter("All");
    setBusy(true);
    try {
      const result = await interviewDoc(doc, resume.text, jd);
      setQuestions(result.questions);
      setJump((n) => n + 1);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="iv">
      <PageHeader
        title="Interview Prep"
        subtitle="Likely interview questions tailored to your resume. Add a job description to focus them on the role."
      />

      {!resume ? (
        <div className="iv-start rp-start">
          <div>
            <p className="rp-start-lead">Upload a resume to get practice questions.</p>
            <p className="rp-start-note">
              Use the <strong>Upload resume</strong> button at the top, or choose a PDF, DOCX or TXT file below. We don’t keep the file.
            </p>
            <UploadCard />
          </div>
          <HowToPractise />
        </div>
      ) : (
        <>
          <div className="iv-run">
            <JDField optional />
            {error && (
              <div className="banner error" role="alert">
                <IconWarn width={17} height={17} />
                  <span>
                    {error} <span className="rp-err-note">Nothing you entered was lost. Try again in a moment.</span>
                  </span>
              </div>
            )}
            <div className="iv-run-row">
              <button className="btn btn-primary iv-go" onClick={run} disabled={busy}>
                {busy ? "Generating…" : questions ? "Generate a new set" : "Generate questions"}
              </button>
              <p className="iv-run-note">
                {jd.trim() ? "Questions will focus on this job description." : "Without a job description, questions come from your resume alone."}
              </p>
            </div>
          </div>

          {questions ? (
            // A new set starts a new session (fresh progress and position).
            <div ref={deckRef} tabIndex={-1} className="rp-target" aria-label="Practice questions">
              <Deck key={questions.map((q) => q.question).join("|")} questions={questions} filter={filter} setFilter={setFilter} />
            </div>
          ) : busy ? (
            <Working label="Writing your questions" note="Reading your resume for the skills and stories an interviewer will ask about." from={0} to={95} seconds={6} />
          ) : (
            <HowToPractise />
          )}
        </>
      )}
    </div>
  );
}

/* ---- The study deck: one question at a time, the whole set beside it ------ */
function Deck({
  questions,
  filter,
  setFilter,
}: {
  questions: InterviewQuestion[];
  filter: Filter;
  setFilter: (f: Filter) => void;
}) {
  const [pos, setPos] = useState(0);
  const [open, setOpen] = useState(false);
  const [done, setDone] = useState<Set<number>>(() => new Set());

  // Keep only the questions whose type matches the active filter (with their place in the set).
  const visible = questions.map((q, i) => ({ q, i })).filter(({ q }) => matches(q, filter));
  const at = Math.min(pos, Math.max(0, visible.length - 1));
  const current = visible[at];

  function go(next: number) {
    setPos(Math.max(0, Math.min(visible.length - 1, next)));
    setOpen(false);
  }
  function pick(f: Filter) {
    setFilter(f);
    setPos(0);
    setOpen(false);
  }
  function toggleDone(i: number) {
    setDone((d) => {
      const n = new Set(d);
      if (n.has(i)) n.delete(i);
      else n.add(i);
      return n;
    });
  }
  function onKey(e: KeyboardEvent<HTMLElement>) {
    const t = e.target as HTMLElement;
    if (t.closest("input, textarea, select")) return;
    if (e.key === "ArrowRight") go(at + 1);
    else if (e.key === "ArrowLeft") go(at - 1);
  }

  const total = questions.length;
  const practised = done.size;

  return (
    <section className="iv-deck" aria-label="Practice questions" onKeyDown={onKey}>
      <div className="iv-toolbar">
        <div className="iv-filters" role="group" aria-label="Show questions">
          {FILTERS.map((f) => {
            const n = questions.filter((q) => matches(q, f)).length;
            return (
              <button key={f} type="button" className={filter === f ? "on" : ""} aria-pressed={filter === f} onClick={() => pick(f)}>
                {f}
                <span>{n}</span>
              </button>
            );
          })}
        </div>
        <div className="iv-progress" style={{ "--p": total ? practised / total : 0 } as CSSProperties}>
          <span className="iv-progress-bar" aria-hidden="true">
            <i />
          </span>
          <span role="status">
            <strong>{practised}</strong> of {total} practised
          </span>
        </div>
      </div>

      {total === 0 ? (
        <div className="iv-empty">
          <p>No questions came back this time.</p>
          <span>Use Generate a new set above to try again.</span>
        </div>
      ) : !current ? (
        <div className="iv-empty">
          <p>No {filter.toLowerCase()} questions in this set.</p>
          <button type="button" className="btn" onClick={() => pick("All")}>
            Show all {total} questions
          </button>
        </div>
      ) : (
        <div className="iv-grid">
          <article className="iv-card" aria-labelledby="iv-q">
            <p className="iv-meta">
              <span>
                Question {at + 1} of {visible.length}
              </span>
              <span className="iv-type">{current.q.type}</span>
            </p>
            <h2 id="iv-q" className="iv-q">
              <span key={current.i}>{current.q.question}</span>
            </h2>

            <div className="iv-tip-area">
              <button
                type="button"
                className={"iv-reveal" + (open ? " on" : "")}
                aria-expanded={open}
                aria-controls="iv-tip"
                onClick={() => setOpen((o) => !o)}
              >
                {open ? <IconEyeOff width={18} height={18} /> : <IconEye width={18} height={18} />}
                {open ? "Hide the answer tip" : "Show how to answer"}
              </button>
              <div id="iv-tip" className="iv-tip" hidden={!open}>
                <p>{current.q.tip}</p>
              </div>
              {!open && <p className="iv-hint">Answer out loud first, then compare with the tip.</p>}
            </div>

            <div className="iv-foot">
              <button
                type="button"
                className={"iv-mark" + (done.has(current.i) ? " on" : "")}
                aria-pressed={done.has(current.i)}
                onClick={() => toggleDone(current.i)}
              >
                <span className="iv-mark-box" aria-hidden="true">
                  <IconCheck width={14} height={14} />
                </span>
                {done.has(current.i) ? "Practised" : "Mark as practised"}
              </button>
              <div className="iv-nav">
                <button type="button" className="btn iv-prev" onClick={() => go(at - 1)} disabled={at === 0} aria-label="Previous question">
                  <IconBack width={18} height={18} />
                  <span>Previous</span>
                </button>
                <button type="button" className="btn iv-next" onClick={() => go(at + 1)} disabled={at === visible.length - 1}>
                  Next question
                  <IconChevron width={18} height={18} />
                </button>
              </div>
            </div>
          </article>

          <nav className="iv-index" aria-label="All questions in this set">
            <ol>
              {visible.map(({ q, i }, n) => (
                <li key={i}>
                  <button
                    type="button"
                    className={(n === at ? "on" : "") + (done.has(i) ? " done" : "")}
                    aria-current={n === at ? "true" : undefined}
                    onClick={() => go(n)}
                  >
                    <span className="iv-ix-num">{n + 1}</span>
                    <span className="iv-ix-text">
                      <span className="iv-ix-type">{q.type}</span>
                      <span className="iv-ix-q">{q.question}</span>
                    </span>
                    {done.has(i) && (
                      <span className="iv-ix-done">
                        <IconCheck width={15} height={15} />
                        <span className="iv-sr">practised</span>
                      </span>
                    )}
                  </button>
                </li>
              ))}
            </ol>
          </nav>
        </div>
      )}
    </section>
  );
}

/* ---- Before a set exists: how to use it ---------------------------------- */
function HowToPractise() {
  return (
    <section className="iv-how" aria-labelledby="iv-how-title">
      <div>
        <h2 id="iv-how-title">How to practise</h2>
        <ol className="iv-steps">
          <li>
            <strong>Read the question and answer it out loud</strong>
            <span>Before you look at anything else. Give yourself about two minutes.</span>
          </li>
          <li>
            <strong>Open the tip and compare</strong>
            <span>Each question comes with how to shape a strong answer.</span>
          </li>
          <li>
            <strong>Mark it practised and move on</strong>
            <span>Come back to the ones that felt shaky.</span>
          </li>
        </ol>
      </div>
      <div>
        <h2>What you’ll be asked</h2>
        <dl className="iv-types">
          <div>
            <dt>Technical</dt>
            <dd>Tests a skill on your resume. Explain how you did it, not just what.</dd>
          </div>
          <div>
            <dt>Behavioral</dt>
            <dd>About a past situation. Answer with Situation, Task, Action and Result.</dd>
          </div>
          <div>
            <dt>Role fit</dt>
            <dd>Why this company and this role. Tie it to something specific about them.</dd>
          </div>
        </dl>
      </div>
    </section>
  );
}
