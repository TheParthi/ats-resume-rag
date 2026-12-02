// Right-side drawer for one job: header + Apply/Save, then an AI summary of the
// posting's own description (POST /jobs/summarize), an optional "You vs this
// job" fit block, shortcuts to the Keywords / Cover letter pages, and the full
// original description. Rendered into <body> through a portal.
import { useEffect, useId, useRef, useState, type KeyboardEvent as ReactKeyboardEvent } from "react";
import { createPortal } from "react-dom";
import { useNavigate } from "react-router-dom";
import { useResume } from "../context/ResumeContext";
import { summarizeJob, type FitLabel, type JobFit, type JobItem, type JobSummaryResult } from "../jobsApi";
import { cleanApplyOptions } from "./filters";
import { jobFreshness } from "./freshness";
import { EligibilityBadge, FitBadge, PostedLine } from "./JobBits";
import "./jobDetail.css";

type LoadState =
  | { status: "loading" }
  | { status: "done"; data: JobSummaryResult }
  | { status: "failed"; message: string };

const FOCUSABLE =
  'a[href], button:not([disabled]), textarea, input, select, summary, [tabindex]:not([tabindex="-1"])';

function friendlyError(e: unknown): string {
  if (e instanceof TypeError) {
    return "Couldn't reach the server (http://localhost:8000) to summarise this job. You can still open the original posting.";
  }
  return e instanceof Error ? e.message : String(e);
}

function hostOf(url: string): string {
  try {
    return new URL(url).hostname.replace(/^www\./, "");
  } catch {
    return "Apply link";
  }
}

export default function JobDetail({
  job,
  fitFallback,
  saved,
  onSave,
  onClose,
}: {
  job: JobItem;
  /** Fit badge text when the job carries no fit_label (e.g. its recommendation bucket) */
  fitFallback?: FitLabel | "Stretch";
  saved: boolean;
  onSave: () => void;
  onClose: () => void;
}) {
  const { resume, setJd } = useResume();
  const navigate = useNavigate();
  const resumeText = resume?.text ?? null;
  const [state, setState] = useState<LoadState>({ status: "loading" });
  const panelRef = useRef<HTMLDivElement>(null);
  const titleId = useId();

  // ---- Fetch the summary (the parent keys this component by job.id) --------
  useEffect(() => {
    let alive = true;
    summarizeJob(job.id, resumeText)
      .then((data) => {
        if (alive) setState({ status: "done", data });
      })
      .catch((e: unknown) => {
        if (alive) setState({ status: "failed", message: friendlyError(e) });
      });
    return () => {
      alive = false;
    };
  }, [job.id, resumeText]);

  // ---- Focus the panel, lock body scroll, restore focus on close ------------
  useEffect(() => {
    const opener = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    const prevOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    panelRef.current?.focus();
    return () => {
      document.body.style.overflow = prevOverflow;
      if (opener && document.contains(opener)) opener.focus();
    };
  }, []);

  // ---- Esc closes (listen on document so it works wherever focus is) -------
  const onCloseRef = useRef(onClose);
  useEffect(() => {
    onCloseRef.current = onClose;
  }, [onClose]);
  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (e.key === "Escape") {
        e.preventDefault();
        onCloseRef.current();
      }
    }
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, []);

  // Keep Tab / Shift+Tab inside the panel.
  function trapTab(e: ReactKeyboardEvent<HTMLDivElement>) {
    if (e.key !== "Tab" || !panelRef.current) return;
    const items = Array.from(panelRef.current.querySelectorAll<HTMLElement>(FOCUSABLE)).filter(
      (el) => el.offsetParent !== null || el === document.activeElement,
    );
    if (items.length === 0) {
      e.preventDefault();
      return;
    }
    const first = items[0];
    const last = items[items.length - 1];
    const active = document.activeElement;
    if (e.shiftKey && (active === first || active === panelRef.current)) {
      e.preventDefault();
      last.focus();
    } else if (!e.shiftKey && active === last) {
      e.preventDefault();
      first.focus();
    }
  }

  const fresh = jobFreshness(job);
  const fit = job.fit_label ?? fitFallback ?? null;
  const data = state.status === "done" ? state.data : null;
  const description = data?.description.trim() ?? "";
  const applyUrl = data?.url || job.url;
  const source = data?.source || job.source;
  // `job` may be un-normalised (e.g. from recommendations), so clean these here.
  const publisher = typeof job.publisher === "string" && job.publisher.trim() ? job.publisher.trim() : null;
  const applyOptions = cleanApplyOptions(job.apply_options);

  // Hand the description to another page as its job description.
  function openWithJd(path: string) {
    if (!description) return;
    setJd(description);
    navigate(path);
  }

  return createPortal(
    <div className="jdp-root">
      <div className="jdp-backdrop" onClick={onClose} aria-hidden="true" />
      <div
        ref={panelRef}
        className="jdp-panel"
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        tabIndex={-1}
        onKeyDown={trapTab}
      >
        {/* ---- Header ---------------------------------------------------- */}
        <header className="jdp-head">
          <div className="jdp-head-text">
            <h2 id={titleId} className="jdp-title">{job.title}</h2>
            <div className="jdp-company">{job.company}</div>
            <div className="jdp-fresh">
              <PostedLine fresh={fresh} className="jdp-posted" />
              {fresh?.isNew && (
                <span className="jb-new" title="Posted in the last 2 days">New</span>
              )}
              {fit && <FitBadge label={fit} />}
              <EligibilityBadge
                value={job.india_eligibility ?? "Unclear"}
                note={job.eligibility_note}
                unclearText="Eligibility not stated — check the posting"
              />
            </div>
            <div className="jdp-meta">
              {job.location && <span>{job.location}</span>}
              {job.remote && <span className="jdp-remote">Remote</span>}
              <span title={publisher ? `Found through ${job.source}` : undefined}>
                via {publisher ?? job.source}
              </span>
            </div>
          </div>
          <button type="button" className="jdp-close" onClick={onClose} aria-label="Close job details">
            <span aria-hidden="true">×</span>
          </button>
        </header>

        <div className="jdp-body">
          <div className="jdp-cta">
            <a
              className="jdp-apply"
              href={applyUrl}
              target="_blank"
              rel="noopener noreferrer"
              aria-label={`Apply for ${job.title} at ${job.company} (opens in a new tab)`}
            >
              Apply ↗
            </a>
            <button
              type="button"
              className="jdp-save"
              onClick={onSave}
              disabled={saved}
              aria-label={saved ? "Saved to tracker" : `Save ${job.title} to tracker`}
            >
              {saved ? "Saved ✓" : "Save to tracker"}
            </button>
            {job.has_description === false && (
              <span className="jdp-limited">Limited description from this source</span>
            )}
          </div>

          {applyOptions.length > 0 && (
            <div className="jdp-apply-on">
              <span className="jdp-apply-on-label">Apply on:</span>
              {applyOptions.map((o) => (
                <a
                  key={o.url}
                  className="jdp-apply-opt"
                  href={o.url}
                  target="_blank"
                  rel="noopener noreferrer"
                  aria-label={`Apply on ${o.publisher ?? "this site"} (opens in a new tab)`}
                >
                  {o.publisher ?? hostOf(o.url)} ↗
                </a>
              ))}
            </div>
          )}

          {state.status === "loading" && <Skeleton />}

          {state.status === "failed" && <div className="banner error jdp-error">⚠ {state.message}</div>}

          {data && !data.ok && (
            <div className="banner error jdp-error">
              ⚠ {data.error || "Couldn't summarise this job right now."}
              {description ? " The original description is below." : ""}
            </div>
          )}

          {data?.summary && <SummaryView data={data} />}

          {data && (data.fit ? (
            <FitView fit={data.fit} />
          ) : !resume ? (
            <p className="jdp-hint">Upload a resume in the header to see how you match.</p>
          ) : null)}

          {data && (
            <section className="jdp-section" aria-label="Use this job description">
              <div className="jdp-actions">
                <button
                  type="button"
                  className="btn"
                  onClick={() => openWithJd("/keywords")}
                  disabled={!description}
                >
                  Check keyword gap
                </button>
                <button
                  type="button"
                  className="btn"
                  onClick={() => openWithJd("/cover-letter")}
                  disabled={!description}
                >
                  Write cover letter
                </button>
              </div>
              {!description && (
                <p className="jdp-fine">No description text came with this posting — open the original instead.</p>
              )}
            </section>
          )}

          {description && (
            <details className="jdp-original">
              <summary>Original job description</summary>
              <div className="jdp-original-text">{description}</div>
              <a className="jdp-via" href={applyUrl} target="_blank" rel="noopener noreferrer">
                via {source} ↗
              </a>
            </details>
          )}
        </div>
      </div>
    </div>,
    document.body,
  );
}

function Skeleton() {
  return (
    <div className="jdp-loading" aria-busy="true">
      <p className="jdp-status" role="status">
        <span className="jb-spinner" aria-hidden="true" />
        Reading the job description…
      </p>
      <div className="jdp-skel" aria-hidden="true">
        <div className="jb-bone w95" />
        <div className="jb-bone w80" />
        <div className="jb-bone w60" />
        <div className="jdp-skel-chips">
          <div className="jb-bone w35" />
          <div className="jb-bone w35" />
        </div>
        <div className="jb-bone w50 h16" />
        <div className="jb-bone w95" />
        <div className="jb-bone w80" />
        <div className="jb-bone w95" />
      </div>
    </div>
  );
}

function ChipList({ items, tone }: { items: string[]; tone?: "plain" | "strong" }) {
  return (
    <ul className={"jdp-chips" + (tone === "strong" ? " strong" : "")}>
      {items.map((t, i) => (
        <li key={`${t}-${i}`} className="jdp-chip">{t}</li>
      ))}
    </ul>
  );
}

function SummaryView({ data }: { data: JobSummaryResult }) {
  const s = data.summary;
  if (!s) return null;
  const facts: { k: string; v: string }[] = [];
  if (s.seniority) facts.push({ k: "Level", v: s.seniority });
  if (s.experience) facts.push({ k: "Experience", v: s.experience });
  if (s.employment_type) facts.push({ k: "Type", v: s.employment_type });
  if (s.location) facts.push({ k: "Location", v: s.location });
  if (s.salary) facts.push({ k: "Salary", v: s.salary });

  return (
    <div className="jdp-summary">
      <div className="jdp-ai-label">
        AI summary{data.cached && <span className="jdp-cached">cached</span>}
      </div>

      {s.overview && <p className="jdp-overview">{s.overview}</p>}

      {facts.length > 0 && (
        <ul className="jdp-facts" aria-label="Key facts">
          {facts.map((f) => (
            <li key={f.k} className="jdp-fact">
              <span className="jdp-fact-k">{f.k}</span> {f.v}
            </li>
          ))}
        </ul>
      )}

      {s.responsibilities.length > 0 && (
        <section className="jdp-section">
          <h3>What you'll do</h3>
          <ul className="jdp-bullets">
            {s.responsibilities.map((r, i) => <li key={i}>{r}</li>)}
          </ul>
        </section>
      )}

      {s.must_have.length > 0 && (
        <section className="jdp-section">
          <h3>Must-have</h3>
          <ChipList items={s.must_have} tone="strong" />
        </section>
      )}

      {s.nice_to_have.length > 0 && (
        <section className="jdp-section">
          <h3>Nice to have</h3>
          <ChipList items={s.nice_to_have} />
        </section>
      )}

      {s.tech_stack.length > 0 && (
        <section className="jdp-section">
          <h3>Tech stack</h3>
          <ChipList items={s.tech_stack} />
        </section>
      )}

      {s.benefits.length > 0 && (
        <section className="jdp-section">
          <h3>Benefits</h3>
          <ul className="jdp-bullets">
            {s.benefits.map((b, i) => <li key={i}>{b}</li>)}
          </ul>
        </section>
      )}

      {s.tips.length > 0 && (
        <section className="jdp-section">
          <h3>How to tailor your resume</h3>
          <div className="callout jdp-tips">
            <ul className="jdp-bullets">
              {s.tips.map((t, i) => <li key={i}>{t}</li>)}
            </ul>
          </div>
        </section>
      )}

      <p className="jdp-fine">
        AI summary of the posting's own text — always check the original before applying.
      </p>
    </div>
  );
}

function fitTone(score: number): "good" | "mid" | "low" {
  if (score >= 75) return "good";
  if (score >= 50) return "mid";
  return "low";
}

function FitView({ fit }: { fit: JobFit }) {
  const score = Math.max(0, Math.min(100, Math.round(fit.score)));
  const r = 26;
  const circ = 2 * Math.PI * r;
  const tone = fitTone(score);
  return (
    <section className="jdp-fit" aria-label="You vs this job">
      <h3>You vs this job</h3>
      <div className="jdp-fit-top">
        <svg className={`jdp-ring ${tone}`} width="68" height="68" viewBox="0 0 68 68" role="img"
          aria-label={`${score}% match`}>
          <circle className="jdp-ring-track" cx="34" cy="34" r={r} />
          <circle
            className="jdp-ring-value"
            cx="34"
            cy="34"
            r={r}
            strokeDasharray={circ}
            strokeDashoffset={circ * (1 - score / 100)}
            transform="rotate(-90 34 34)"
          />
          <text x="34" y="39" className="jdp-ring-num">{score}%</text>
        </svg>
        {fit.verdict && <p className="jdp-verdict">{fit.verdict}</p>}
      </div>
      {fit.matched.length > 0 && (
        <div className="jdp-fit-group">
          <div className="jdp-fit-label">You have</div>
          <ul className="jdp-chips">
            {fit.matched.map((m, i) => (
              <li key={`${m}-${i}`} className="jdp-chip yes">
                <span aria-hidden="true">✓ </span>{m}
              </li>
            ))}
          </ul>
        </div>
      )}
      {fit.missing.length > 0 && (
        <div className="jdp-fit-group">
          <div className="jdp-fit-label">Missing from your resume</div>
          <ul className="jdp-chips">
            {fit.missing.map((m, i) => (
              <li key={`${m}-${i}`} className="jdp-chip no">
                <span aria-hidden="true">✗ </span>{m}
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}
