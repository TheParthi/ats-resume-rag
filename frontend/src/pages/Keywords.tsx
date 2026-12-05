import { useMemo, useState, type CSSProperties, type ReactNode } from "react";
import { PageHeader, UploadCard, JDField } from "../components/common";
import Working from "../components/report/Working";
import { useCountUp, useRevealOnRun } from "../components/report/motion";
import { IconQuote, IconWarn, IconX } from "../components/report/icons";
import { useResume } from "../context/ResumeContext";
import { IconCheck } from "../components/icons";
import { keywordsDoc, type KeywordGap } from "../api";
import "../components/report/report.css";
import "./keywords.css";

export default function Keywords() {
  const { resume, doc, jd } = useResume();
  const [result, setResult] = useState<KeywordGap | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const hasJd = jd.trim().length > 0;
  const [jump, setJump] = useState(0);
  const resultRef = useRevealOnRun(jump);

  async function run() {
    if (!resume || !hasJd) return;
    setError(null);
    setResult(null);
    setBusy(true);
    try {
      setResult(await keywordsDoc(doc, resume.text, jd));
      setJump((n) => n + 1);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="kw-page">
      <PageHeader
        title="Keyword Gap"
        subtitle="Compare your resume against the job description to see which important keywords you have and which you are missing."
      />

      {!resume ? (
        <div className="kw-start rp-start">
          <div>
            <p className="rp-start-lead">Upload a resume to check its keyword gaps.</p>
            <p className="rp-start-note">
              Use the <strong>Upload resume</strong> button at the top, or choose a PDF, DOCX or TXT file below. We don’t keep the file.
            </p>
            <UploadCard />
          </div>
          <HowItWorks />
        </div>
      ) : (
        <>
          <div className="kw-run">
            <JDField />
            {error && (
              <div className="banner error" role="alert">
                <IconWarn width={17} height={17} />
                  <span>
                    {error} <span className="rp-err-note">Nothing you entered was lost. Try again in a moment.</span>
                  </span>
              </div>
            )}
            <div className="kw-run-row">
              <button className="btn btn-primary kw-go" onClick={run} disabled={busy || !hasJd}>
                {busy ? "Finding keyword gaps…" : "Find keyword gaps"}
              </button>
              <p className="kw-run-note">
                {hasJd ? "Every keyword the job asks for, checked against your resume text." : "Paste a job description above to run the check."}
              </p>
            </div>
          </div>

          {result ? (
            <div ref={resultRef} tabIndex={-1} className="rp-target" aria-label="Keyword gap result">
              <Gap result={result} text={resume.text} filename={resume.filename} />
            </div>
          ) : busy ? (
            <Working label="Finding keyword gaps" note="Pulling the skills out of the job, then reading your resume for each one." from={0} to={95} seconds={3} />
          ) : (
            <HowItWorks />
          )}
        </>
      )}
    </div>
  );
}

/* ---- Before a result: the method, in three steps ------------------------- */
function HowItWorks() {
  return (
    <section className="kw-how" aria-labelledby="kw-how-title">
      <h2 id="kw-how-title">How the gap is found</h2>
      <ol>
        <li>
          <strong>We read the job description</strong>
          <span>The skills and terms the role actually asks for are pulled out.</span>
        </li>
        <li>
          <strong>We read your resume for each one</strong>
          <span>By the exact words, so “Kubernetes” is not counted as “containers”.</span>
        </li>
        <li>
          <strong>You see the gap</strong>
          <span>Found keywords are marked in your resume. Missing ones are listed, to add where they’re true.</span>
        </li>
      </ol>
      <p className="kw-how-note">
        Work a missing keyword into a real bullet point with context. Add only what you really have; interviews test it.
      </p>
    </section>
  );
}

/* ---- The result: coverage, the gap, the resume ---------------------------- */
function Gap({ result, text, filename }: { result: KeywordGap; text: string; filename: string }) {
  const { coverage_percent, total, present, missing } = result;
  const shown = useCountUp(coverage_percent);
  return (
    <div className="kw-result">
      <section className="kw-cover" aria-labelledby="kw-cover-title">
        <h2 id="kw-cover-title" className="kw-sr">Keyword coverage</h2>
        <div className="kw-cover-top">
          <span className="kw-cover-num" role="img" aria-label={`${coverage_percent}% coverage`}>
            <span className="kw-num-in" aria-hidden="true">
              <span className="kw-num-ghost">{coverage_percent}</span>
              <span>{shown}</span>
            </span>
            <small aria-hidden="true">%</small>
          </span>
          <div className="kw-cover-text">
            <p className="kw-cover-line">
              {present.length} of {total} job keywords appear in your resume.
            </p>
            <p className="kw-cover-sub">
              {missing.length === 0
                ? "Nothing is missing. Every keyword from this job description is in your resume."
                : `${missing.length} ${missing.length === 1 ? "is" : "are"} missing. Add the ones you really have, inside a real bullet point.`}
            </p>
          </div>
        </div>
        {total > 0 && (
          <div className="kw-strip" aria-hidden="true">
            {present.map((k, i) => (
              <i key={"p" + k} className="on" title={k} style={{ "--i": i } as CSSProperties} />
            ))}
            {missing.map((k) => (
              <i key={"m" + k} title={k} />
            ))}
          </div>
        )}
        <p className="kw-legend" aria-hidden="true">
          <span className="kw-legend-text">One cell for each keyword in the job.</span> <span className="kw-key on" /> Found <span className="kw-key" /> Missing
        </p>
      </section>

      <section className="kw-split" aria-label="Missing and found keywords">
        <div className="kw-col kw-col-miss">
          <h2>
            Missing <span>{missing.length}</span>
          </h2>
          <p className="kw-col-note">Not found word for word. The ATS Score job match also accepts related wording, so it may call some of these “Not shown”.</p>
          {missing.length > 0 ? (
            <ul className="kw-list">
              {missing.map((kw) => (
                <li key={kw} className="kw-item is-missing">
                  <IconX width={16} height={16} />
                  <span className="kw-word">
                    {kw}
                    <span className="kw-sr"> (missing)</span>
                  </span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="kw-none">Nothing missing. Your resume covers every keyword from this job description.</p>
          )}
        </div>
        <div className="kw-col kw-col-found">
          <h2>
            Found <span>{present.length}</span>
          </h2>
          <p className="kw-col-note">With the line in your resume that shows it.</p>
          {present.length > 0 ? (
            <ul className="kw-list">
              {present.map((kw) => (
                <li key={kw} className="kw-item is-found">
                  <IconCheck width={16} height={16} />
                  <span className="kw-word">
                    {kw}
                    <span className="kw-sr"> (found)</span>
                  </span>
                  {result.evidence?.[kw] && (
                    <span className="kw-proof">
                      <IconQuote width={13} height={13} />
                      <span>{result.evidence[kw]}</span>
                    </span>
                  )}
                </li>
              ))}
            </ul>
          ) : (
            <p className="kw-none">None of the job keywords appear in your resume yet.</p>
          )}
        </div>
      </section>

      <ResumeSheet text={text} filename={filename} present={present} />
    </div>
  );
}

/* ---- Your resume, with the found keywords marked ------------------------- */
function ResumeSheet({ text, filename, present }: { text: string; filename: string; present: string[] }) {
  // Build the highlighted nodes once per (text, present) change.
  // Leading blank lines from the file would push the sheet's first line down.
  const nodes = useMemo(() => highlight(text.replace(/^\s*\n/, ""), present), [text, present]);
  const hasHits = present.length > 0;

  return (
    <section className="kw-doc-wrap" aria-labelledby="kw-doc-title">
      <header className="kw-doc-head">
        <h2 id="kw-doc-title">Where they appear</h2>
        <p>
          {hasHits ? (
            <>
              Found keywords are <mark className="kw-hit">marked</mark> in what we read from{" "}
              <span className="kw-filename">{filename}</span>.
            </>
          ) : (
            <>
              No job keywords were found in <span className="kw-filename">{filename}</span>.
            </>
          )}
        </p>
      </header>
      <div className="kw-doc" tabIndex={0} aria-label="Resume text">
        {text.trim().length > 0 ? nodes : <span className="kw-empty">This resume has no readable text.</span>}
      </div>
    </section>
  );
}

/* =========================================================================
   Highlighting — safe tokenisation (no dangerouslySetInnerHTML).
   1. Escape each keyword for regex use.
   2. Add word boundaries only where the keyword edge is a word char, so
      normal words match whole-word while phrases ("machine learning") and
      symbol keywords ("C++", ".NET") still match.
   3. Sort longest-first so longer phrases win over their sub-words.
   4. Walk matches with exec(), emitting plain strings and <mark> nodes.
   ========================================================================= */
function escapeRegExp(s: string): string {
  return s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

function buildAlternative(kw: string): string {
  const esc = escapeRegExp(kw);
  const startBoundary = /^\w/.test(kw) ? "\\b" : "";
  const endBoundary = /\w$/.test(kw) ? "\\b" : "";
  return `${startBoundary}${esc}${endBoundary}`;
}

function highlight(text: string, present: string[]): ReactNode[] {
  const keywords = Array.from(
    new Set(present.map((k) => k.trim()).filter((k) => k.length > 0))
  ).sort((a, b) => b.length - a.length);

  if (keywords.length === 0) return [text];

  const pattern = `(${keywords.map(buildAlternative).join("|")})`;
  const regex = new RegExp(pattern, "gi");

  const out: ReactNode[] = [];
  let last = 0;
  let key = 0;
  let m: RegExpExecArray | null;
  while ((m = regex.exec(text)) !== null) {
    if (m.index > last) out.push(text.slice(last, m.index));
    out.push(
      <mark key={`h${key++}`} className="kw-hit">
        {m[0]}
      </mark>
    );
    last = m.index + m[0].length;
    // Guard against a zero-length match looping forever.
    if (m.index === regex.lastIndex) regex.lastIndex++;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}
