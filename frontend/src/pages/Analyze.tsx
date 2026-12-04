import { useEffect, useEffectEvent, useRef, useState } from "react";
import { PageHeader, UploadCard, JDField } from "../components/common";
import MyResumes from "../components/MyResumes";
import ProgressCard from "../components/ProgressCard";
import Ring, { tone } from "../components/Ring";
import { useResume } from "../context/ResumeContext";
import { IconBolt, IconGauge, IconCheck, IconUpload } from "../components/icons";
import {
  scoreDoc,
  matchDoc,
  type ScoreResult,
  type MatchResult,
  type Status,
  type ParseResult,
} from "../api";

const STATUS_LABEL: Record<Status, string> = {
  MATCHED: "Matched",
  PARTIAL: "Partly",
  UNVERIFIED: "Not shown",
  MISSING: "Missing",
};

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

  async function run() {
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

  return (
    <>
      <PageHeader
        title="ATS Score"
        subtitle="Score your resume on its own, or add a job description to also see a match report."
      />

      {parsing ? (
        uploadPercent < 100 ? (
          <ProgressCard key="upload" label="Uploading your resume…" value={uploadPercent * 0.3} />
        ) : (
          <ProgressCard key="read" label="Reading your resume…" from={30} to={48} seconds={2} />
        )
      ) : !resume ? (
        <>
          <div className="banner info">
            Upload a resume to score it — use the{" "}
            <strong>Upload resume</strong> button in the header, or choose a file
            below.
          </div>
          <UploadCard />
          <InfoPanel />
        </>
      ) : (
        <>
          <MyResumes />
          {/* compact controls */}
          <JDField optional />
          {error && <div className="banner error">⚠ {error}</div>}
          {unreadable && (
            <div className="banner error">
              ⚠ We couldn’t find text in this file. It may be a scanned picture. Please upload a PDF or DOCX
              saved from Word or Google Docs.
            </div>
          )}
          <button className="btn btn-primary" onClick={run} disabled={busy || unreadable}>
            {busy
              ? "Analyzing…"
              : hasJd
                ? "Score resume + match to job"
                : score
                  ? "Score again"
                  : "Get ATS score"}
          </button>

          {/* result area (fills the width; info until a score exists) */}
          {score ? <ScoreCard score={score} file={resume} /> : busy ? <ProgressCard key="score" label="Scoring your resume…" from={48} to={98} seconds={5} /> : <InfoPanel />}
          {match && <MatchCard match={match} />}
        </>
      )}
    </>
  );
}

function InfoPanel() {
  return (
    <div className="ws-empty">
      <div className="ws-grid">
        <div className="info-card">
          <h3><IconGauge width={17} height={17} /> How it works</h3>
          <ol className="steps-list">
            <li><strong>Upload your resume</strong>PDF, DOCX or TXT. We don’t keep the file.</li>
            <li><strong>Add a job description (optional)</strong>Leave it blank to score the resume on its own.</li>
            <li><strong>Get your scores + fixes</strong>Each lost point says why and how to fix it. No score predicts whether you will be hired.</li>
          </ol>
        </div>
        <div className="info-card">
          <h3><IconCheck width={17} height={17} /> Six separate scores</h3>
          <ul className="weigh-list">
            {MEASURES.map((m) => (
              <li className="weigh-row" key={m.name}>
                <span><strong>{m.name}</strong> — {m.what}</span>
              </li>
            ))}
          </ul>
        </div>
      </div>
      <div className="callout">
        <strong>Tip:</strong> Most real ATS tools reward measurable impact — start
        bullets with an action verb and include a number (%, $, time saved).
      </div>
    </div>
  );
}

function ScoreCard({ score, file }: { score: ScoreResult; file?: ParseResult | null }) {
  const scored = score.categories.filter((c) => c.score !== null);
  return (
    <section className="card result-card">
      <h2><IconGauge width={18} height={18} /> Your resume scores</h2>
      {file?.warnings && file.warnings.length > 0 && (
        <ul className="read-warnings">
          {file.warnings.map((w) => (
            <li key={w.code}>⚠ {w.message}</li>
          ))}
        </ul>
      )}
      <div className="score-head">
        {score.ats_score !== null ? (
          <Ring value={score.ats_score} label="ATS check" />
        ) : (
          <p className="meta">{score.categories[0]?.detail}</p>
        )}
        <div className="cats">
          {score.categories.map((c) => (
            <div className="cat" key={c.name}>
              <div className="cat-top">
                <span className="cat-name">{c.name}</span>
                {c.score !== null ? (
                  <span className="cat-score" style={{ color: tone(c.score) }}>{c.score}</span>
                ) : (
                  <span className="cat-score na">{c.state === "not_applicable" ? "Needs a job" : "Not scored"}</span>
                )}
              </div>
              {c.score !== null && (
                <div className="bar">
                  <div className="bar-fill" style={{ width: `${c.score}%`, background: tone(c.score) }} />
                </div>
              )}
              <p className="cat-detail">{c.detail}</p>
              {c.checks && c.checks.some((k) => !k.ok) && (
                <details className="cat-checks">
                  <summary>Why points were lost</summary>
                  <ul>
                    {c.checks.filter((k) => !k.ok).map((k, i) => (
                      <li key={i}>
                        <strong>−{Math.round(k.points - k.earned)}</strong> {k.reason} <em>{k.fix}</em>
                        {k.evidence.map((e, n) => (
                          <span className="evidence" key={n}>“{e}”</span>
                        ))}
                      </li>
                    ))}
                  </ul>
                </details>
              )}
            </div>
          ))}
        </div>
      </div>
      {score.suggestions.length > 0 && (
        <div className="suggestions">
          <h3><IconBolt width={16} height={16} /> Wording suggestions (AI)</h3>
          <ul>
            {score.suggestions.map((s, i) => (
              <li key={i}>{s}</li>
            ))}
          </ul>
        </div>
      )}
      <p className="meta">
        {scored.length} of {score.categories.length} scores apply. These are checks on your document, not a
        prediction of any company's system or of being hired.
      </p>
      <NextSteps />
    </section>
  );
}

function NextSteps() {
  return (
    <div className="next-steps">
      <span>Next:</span>
      <a href="/keywords"><IconCheck width={14} height={14} /> Close keyword gaps</a>
      <a href="/builder"><IconUpload width={14} height={14} /> Rebuild in a clean template</a>
    </div>
  );
}

function MatchCard({ match }: { match: MatchResult }) {
  const { fit_percent, counts, requirements } = match;
  return (
    <section className="card result-card">
      <h2>Job match</h2>
      {fit_percent === null ? (
        <p className="meta">{match.note}</p>
      ) : (
        <div className="summary">
          <Ring value={fit_percent} label="job match" />
          <div className="chips">
            {match.must && match.must.total > 0 && (
              <span className={"chip " + (match.must.met === match.must.total ? "status-matched" : "status-missing")}>
                {match.must.met} of {match.must.total} must-haves met
              </span>
            )}
            {match.nice && match.nice.total > 0 && (
              <span className="chip status-partial">{match.nice.met} of {match.nice.total} nice-to-haves</span>
            )}
            {counts.UNVERIFIED > 0 && <span className="chip status-unverified">{counts.UNVERIFIED} not shown</span>}
          </div>
        </div>
      )}
      <ul className="rows">
        {requirements.map((r, i) => (
          <li key={i} className={`row status-${r.status.toLowerCase()}`}>
            <div className="row-head">
              <span className="dot" />
              <span className="req">
                {r.requirement}
                {r.priority && <span className="prio">{r.priority === "must" ? "Must have" : "Nice to have"}</span>}
              </span>
              <span className="tag">{STATUS_LABEL[r.status]}</span>
            </div>
            {r.reason && <p className="reason">{r.reason}</p>}
            {r.evidence[0] && <p className="evidence">“{r.evidence[0].text}”</p>}
            {r.fix && <p className="reason">{r.fix}</p>}
          </li>
        ))}
      </ul>
      {match.note && fit_percent !== null && <p className="meta">{match.note}</p>}
      <p className="meta">Must-haves decide most of the match, and missing ones keep it low.</p>
    </section>
  );
}
