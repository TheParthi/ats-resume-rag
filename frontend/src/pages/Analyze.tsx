import { useEffect, useEffectEvent, useRef, useState, type CSSProperties } from "react";
import { Link } from "react-router-dom";
import { PageHeader, UploadCard, JDField } from "../components/common";
import MyResumes from "../components/MyResumes";
import ScoreMethod from "../components/ScoreMethod";
import Working from "../components/report/Working";
import { ScoreHero, Dimensions, Losses, Suggestions } from "../components/report/ScoreReport";
import { dimensions } from "../components/report/score";
import MatchReport from "../components/report/MatchReport";
import { IconWarn } from "../components/report/icons";
import { useRevealOnRun } from "../components/report/motion";
import { useResume } from "../context/ResumeContext";
import { IconArrow, IconKeywords, IconSparkle } from "../components/icons";
import { scoreDoc, matchDoc, type ScoreResult, type MatchResult, type ParseResult } from "../api";
import "../components/report/report.css";
import "./analyze.css";

// What each score checks (backend: app/scoring.py and app/matching.py).
const MEASURES = [
  { name: "ATS compatibility", what: "Can software read your contact details, sections and dates?" },
  { name: "Resume structure", what: "Are the main sections there, in a sensible order and length?" },
  { name: "Content quality", what: "Do your points say what you did and what it achieved?" },
  { name: "Readability", what: "Is it easy to scan, without stuffed keywords or repeats?" },
  { name: "Keyword relevance", what: "With a job description: do you show the skills it asks for?" },
  { name: "Experience relevance", what: "With a job description: years, degree and duties." },
];

// The last score, so coming back to this page doesn't score the same resume again.
let last: { text: string; score: ScoreResult } | null = null;

export default function Analyze() {
  const { resume, doc, jd, parsing, uploadPercent } = useResume();
  const file = resume?.warnings ? { warnings: resume.warnings.map((w) => w.code), pages: resume.pages ?? null } : undefined;
  const text = resume?.text ?? "";
  // A scanned PDF is a picture: there is no text to score.
  const unreadable = !!resume && text.trim().length < 50;
  const runId = useRef(0);
  const [score, setScore] = useState<ScoreResult | null>(() => (last && last.text === text ? last.score : null));
  const [match, setMatch] = useState<MatchResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const hasJd = jd.trim().length > 0;
  const [jump, setJump] = useState(0);
  const resultRef = useRevealOnRun(jump);

  // `reveal`: a run the visitor asked for scrolls to its result; the automatic one doesn't.
  async function run(reveal = false) {
    if (!resume || unreadable) return;
    const id = ++runId.current; // a newer upload replaces this run
    setError(null);
    setScore(null);
    setMatch(null);
    setBusy(true);
    try {
      const result = await scoreDoc(doc, text, file);
      if (id !== runId.current) return;
      last = { text, score: result };
      setScore(result);
      if (reveal) setJump((n) => n + 1);
      if (hasJd) {
        const m = await matchDoc(doc, text, jd);
        if (id === runId.current) setMatch(m);
      }
    } catch (e) {
      if (id !== runId.current) return;
      setError(e instanceof TypeError ? "Couldn't reach the server. Please try again." : e instanceof Error ? e.message : String(e));
    } finally {
      if (id === runId.current) setBusy(false);
    }
  }

  // Score a newly uploaded resume straight away.
  const autoScore = useEffectEvent(() => {
    if (last?.text !== text) run();
  });
  useEffect(() => {
    if (text) autoScore();
  }, [text]);

  const label = busy
    ? "Analyzing…"
    : hasJd
      ? "Score resume + match to job"
      : score
        ? "Score again"
        : "Get ATS score";

  return (
    <div className="az">
      <PageHeader
        title="ATS Score"
        subtitle="Score your resume on its own, or add a job description to also see a match report."
      />

      {parsing ? (
        uploadPercent < 100 ? (
          <Working key="upload" label="Uploading your resume" value={uploadPercent * 0.3} />
        ) : (
          <Working key="read" label="Reading your resume" note="Finding your sections, dates and contact details." from={30} to={48} seconds={2} />
        )
      ) : !resume ? (
        <div className="az-start rp-start">
          <div className="az-start-upload">
            <p className="rp-start-lead">Upload a resume to score it.</p>
            <p className="rp-start-note">
              Use the <strong>Upload resume</strong> button at the top, or choose a PDF, DOCX or TXT file below. We don’t keep the file.
            </p>
            <UploadCard />
          </div>
          <EmptyLedger />
        </div>
      ) : (
        <div className="az-shell">
          <div className="az-main">
            <div className="az-run">
              <JDField optional />
              {error && (
                <div className="banner error az-banner" role="alert">
                  <IconWarn width={17} height={17} />
                  <span>
                    {error} <span className="rp-err-note">Nothing you entered was lost. Try again in a moment.</span>
                  </span>
                </div>
              )}
              {unreadable && (
                <div className="banner error az-banner" role="alert">
                  <IconWarn width={17} height={17} /> We couldn’t find text in this file. It may be a scanned picture.
                  Please upload a PDF or DOCX saved from Word or Google Docs.
                </div>
              )}
              <div className="az-run-row">
                <button className="btn btn-primary az-go" onClick={() => run(true)} disabled={busy || unreadable}>
                  {label}
                </button>
                <p className="az-run-note">
                  {hasJd ? "Scores your resume, then matches it to this job." : "Without a job description you get the four resume scores."}
                </p>
              </div>
            </div>

            {score ? (
              <div ref={resultRef} tabIndex={-1} className="rp-target" aria-label="Your ATS report">
                <Report score={score} match={match} busyMatch={busy} file={resume} />
              </div>
            ) : busy ? (
              <Working key="score" label="Scoring your resume" note="Running every check. Each lost point will say why." from={48} to={98} seconds={5} />
            ) : (
              <EmptyLedger />
            )}
          </div>

          <aside className="az-aside" aria-label="Your resume file">
            <MyResumes />
          </aside>
        </div>
      )}
    </div>
  );
}

function Report({
  score,
  match,
  busyMatch,
  file,
}: {
  score: ScoreResult;
  match: MatchResult | null;
  busyMatch: boolean;
  file: ParseResult | null;
}) {
  const dims = dimensions(score, match);
  return (
    <div className="az-report">
      <ScoreHero score={score} dims={dims} file={file} />
      <Dimensions dims={dims} />
      <Losses dims={dims} />
      {match ? (
        <MatchReport match={match} />
      ) : (
        busyMatch && <Working key="match" label="Matching to the job" note="Checking each must-have against your resume." from={10} to={96} seconds={6} />
      )}
      <Suggestions items={score.suggestions} />
      <ScoreMethod />
      <nav className="az-next" aria-label="Next steps">
        <Link to="/keywords">
          <IconKeywords width={20} height={20} />
          <span>
            <strong>Close the keyword gaps</strong>
            <small>See which job keywords your resume is missing.</small>
          </span>
          <IconArrow className="az-next-arrow" width={20} height={20} />
        </Link>
        <Link to="/builder">
          <IconSparkle width={20} height={20} />
          <span>
            <strong>Rebuild in a clean template</strong>
            <small>One column, real headings, nothing an ATS can trip on.</small>
          </span>
          <IconArrow className="az-next-arrow" width={20} height={20} />
        </Link>
      </nav>
    </div>
  );
}

/** Before a score exists: the report's shape, empty. Each row says what it will check. */
function EmptyLedger() {
  return (
    <section className="az-block az-ghost" aria-labelledby="az-ghost-title">
      <header className="az-block-head">
        <h2 id="az-ghost-title">What gets checked</h2>
        <p>
          Six separate scores. The first four need only your resume; the last two need a job description. Every lost
          point says why and how to fix it.
        </p>
      </header>
      <ol className="az-dims">
        {MEASURES.map((m, i) => (
          <li key={m.name} className="az-dim" data-band="none" style={{ "--i": i } as CSSProperties}>
            <span className="az-dim-name">{m.name}</span>
            <span className="az-dim-na" aria-hidden="true">–</span>
            <span className="az-dim-bar" aria-hidden="true">
              <i />
            </span>
            <span className="az-dim-detail">{m.what}</span>
          </li>
        ))}
      </ol>
      <p className="az-ghost-foot">
        No score predicts whether you will be hired. These are checks on your document, not on any company’s system.
      </p>
    </section>
  );
}
