import { useEffect, useEffectEvent, useRef, useState } from "react";
import { PageHeader, UploadCard, JDField } from "../components/common";
import ProgressCard from "../components/ProgressCard";
import Ring, { tone } from "../components/Ring";
import { useResume } from "../context/ResumeContext";
import { IconBolt, IconGauge, IconCheck, IconUpload } from "../components/icons";
import {
  scoreResume,
  matchResume,
  type ScoreResult,
  type MatchResult,
  type Status,
} from "../api";

const STATUS_LABEL: Record<Status, string> = {
  MATCHED: "Matched",
  PARTIAL: "Partial",
  MISSING: "Missing",
};

// The real 100-point breakdown the backend scorer uses (app/scoring.py).
const WEIGHTS = [
  { name: "Impact & achievements", pts: 25 },
  { name: "ATS readability", pts: 20 },
  { name: "Contact info", pts: 15 },
  { name: "Key sections", pts: 15 },
  { name: "Writing quality", pts: 15 },
  { name: "Length", pts: 10 },
];

// The last score, so coming back to this page doesn't score the same resume again.
let last: { text: string; score: ScoreResult } | null = null;

export default function Analyze() {
  const { resume, jd, parsing, uploadPercent } = useResume();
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
      const result = await scoreResume(text);
      if (id !== runId.current) return;
      last = { text, score: result };
      setScore(result);
      if (hasJd) {
        const m = await matchResume(text, jd);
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
          {score ? <ScoreCard score={score} /> : busy ? <ProgressCard key="score" label="Scoring your resume…" from={48} to={98} seconds={5} /> : <InfoPanel />}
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
            <li><strong>Get your score + fixes</strong>A 0–100 score with specific, actionable suggestions.</li>
          </ol>
        </div>
        <div className="info-card">
          <h3><IconCheck width={17} height={17} /> What the 100-point score measures</h3>
          <ul className="weigh-list">
            {WEIGHTS.map((w) => (
              <li className="weigh-row" key={w.name}>
                <span>{w.name}</span>
                <span className="weigh-pts">{w.pts} pts</span>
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

function ScoreCard({ score }: { score: ScoreResult }) {
  return (
    <section className="card result-card">
      <h2><IconGauge width={18} height={18} /> Your ATS score</h2>
      <div className="score-head">
        <Ring value={score.ats_score} label="ATS score" />
        <div className="cats">
          {score.categories.map((c) => (
            <div className="cat" key={c.name}>
              <div className="cat-top">
                <span className="cat-name">{c.name}</span>
                <span className="cat-score" style={{ color: tone(c.score) }}>
                  {c.score}
                </span>
              </div>
              <div className="bar">
                <div
                  className="bar-fill"
                  style={{ width: `${c.score}%`, background: tone(c.score) }}
                />
              </div>
              <p className="cat-detail">{c.detail}</p>
            </div>
          ))}
        </div>
      </div>
      {score.suggestions.length > 0 && (
        <div className="suggestions">
          <h3><IconBolt width={16} height={16} /> How to improve</h3>
          <ul>
            {score.suggestions.map((s, i) => (
              <li key={i}>{s}</li>
            ))}
          </ul>
        </div>
      )}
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
      <div className="summary">
        <Ring value={fit_percent} label="job fit" />
        <div className="chips">
          <span className="chip status-matched">{counts.MATCHED} matched</span>
          <span className="chip status-partial">{counts.PARTIAL} partial</span>
          <span className="chip status-missing">{counts.MISSING} missing</span>
        </div>
      </div>
      <ul className="rows">
        {requirements.map((r, i) => (
          <li key={i} className={`row status-${r.status.toLowerCase()}`}>
            <div className="row-head">
              <span className="dot" />
              <span className="req">{r.requirement}</span>
              <span className="tag">{STATUS_LABEL[r.status]}</span>
            </div>
            {r.reason && <p className="reason">{r.reason}</p>}
            {r.evidence[0] && <p className="evidence">“{r.evidence[0].text}”</p>}
          </li>
        ))}
      </ul>
      {match.llm_error && (
        <p className="meta">Note: AI judge unavailable ({match.llm_error}).</p>
      )}
    </section>
  );
}
