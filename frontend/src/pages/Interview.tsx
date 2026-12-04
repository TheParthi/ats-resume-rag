import { useState } from "react";
import { PageHeader, UploadCard, JDField } from "../components/common";
import { useResume } from "../context/ResumeContext";
import { IconChat, IconCheck } from "../components/icons";
import { interviewDoc, type InterviewQuestion } from "../api";

// The three filter choices. "All" shows everything; the other two match a
// question's `type` string (case-insensitive, so "Technical" / "technical" both
// count).
type Filter = "All" | "Technical" | "Behavioral";
const FILTERS: Filter[] = ["All", "Technical", "Behavioral"];

export default function Interview() {
  const { resume, doc, jd } = useResume();
  const [questions, setQuestions] = useState<InterviewQuestion[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [filter, setFilter] = useState<Filter>("All");

  async function run() {
    if (!resume) return;
    setError(null);
    setQuestions(null);
    setFilter("All");
    setBusy(true);
    try {
      const result = await interviewDoc(doc, resume.text, jd);
      setQuestions(result.questions);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  // Keep only the questions whose type matches the active filter.
  const visible =
    questions?.filter(
      (q) => filter === "All" || q.type.toLowerCase() === filter.toLowerCase()
    ) ?? [];

  return (
    <>
      <PageHeader
        title="Interview Prep"
        subtitle="Likely interview questions tailored to your resume. Add a job description to focus them on the role."
      />

      {!resume ? (
        <>
          <div className="banner info">
            Upload a resume to get practice questions — use the{" "}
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
          <button className="btn btn-primary" onClick={run} disabled={busy}>
            {busy ? "Generating…" : "Generate questions"}
          </button>

          {/* result area (fills the width; info until questions exist) */}
          {questions ? (
            <section className="card result-card">
              <h2><IconChat width={18} height={18} /> Practice questions</h2>

              <div className="chips" style={{ marginBottom: 16 }}>
                {FILTERS.map((f) => {
                  const active = filter === f;
                  return (
                    <button
                      key={f}
                      type="button"
                      className="chip"
                      onClick={() => setFilter(f)}
                      style={{
                        cursor: "pointer",
                        border: "1px solid var(--border)",
                        background: active ? "var(--accent)" : "var(--track)",
                        color: active ? "var(--accent-text)" : "var(--muted)",
                      }}
                    >
                      {f}
                    </button>
                  );
                })}
              </div>

              {visible.length === 0 ? (
                <div className="empty">No {filter.toLowerCase()} questions.</div>
              ) : (
                visible.map((q, i) => (
                  <div className="qa" key={i}>
                    <div className="qa-type">{q.type}</div>
                    <div className="qa-q">{q.question}</div>
                    <div className="qa-tip">💬 {q.tip}</div>
                  </div>
                ))
              )}
            </section>
          ) : (
            <InfoPanel />
          )}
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
          <h3><IconChat width={17} height={17} /> How it works</h3>
          <ol className="steps-list">
            <li><strong>Load your resume</strong>Add a job description to target questions to the role.</li>
            <li><strong>Generate your question set</strong>A mix of technical and behavioral questions.</li>
            <li><strong>Practice out loud</strong>Use the tip under each question to shape your answer.</li>
          </ol>
        </div>
        <div className="info-card">
          <h3><IconCheck width={17} height={17} /> Question types</h3>
          <ul className="checklist">
            <li>Technical — tests a specific skill listed on your resume; explain how, not just what.</li>
            <li>Behavioral — about past situations; answer with STAR: Situation, Task, Action, Result.</li>
            <li>Role-fit — why this company and role; tie your answer to something specific about them.</li>
          </ul>
        </div>
      </div>
      <div className="callout">
        <strong>Tip:</strong> Prepare two or three real stories with measurable
        outcomes — you can adapt them to most behavioral questions.
      </div>
    </div>
  );
}
