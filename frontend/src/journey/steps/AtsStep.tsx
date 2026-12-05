import { useEffect, useState, type CSSProperties } from "react";
import { useResume } from "../../context/ResumeContext";
import { IconArrow, IconSearch } from "../../components/icons";
import { IconQuote } from "../../components/report/icons";
import { NotAvailable, failMessage, getScores, type JCheck, type JScores, type Parsing, type ScoreSplit } from "../../journeyApi";
import { Busy, ErrorNote, StepHead } from "../bits";
import ResumeSheet from "../ResumeSheet";
import { useJourney } from "../state";

type Issue = { check: JCheck; dim: string; lost: string };

function issuesOf(scores: JScores): { critical: Issue[]; improvement: Issue[]; ranked: boolean } {
  const all: Issue[] = [];
  for (const c of scores.categories) {
    if (c.score === null) continue;
    for (const k of c.checks ?? []) {
      if (k.ok) continue;
      const lost = k.kind === "penalty" ? `${Math.abs(k.points)}% off the score` : `${Math.max(0, Math.round(k.points - k.earned))} points`;
      all.push({ check: k, dim: c.name, lost });
    }
  }
  const ranked = all.some((i) => i.check.severity);
  return {
    ranked,
    critical: all.filter((i) => i.check.severity === "critical"),
    improvement: all.filter((i) => i.check.severity !== "critical"),
  };
}

function ParsingBadge({ parsing }: { parsing: Parsing | null }) {
  if (!parsing) {
    return (
      <p className="jy-parse is-none">
        <span className="jy-parse-word">Reading confidence</span> not reported by this server version yet.
      </p>
    );
  }
  const word = { high: "High", medium: "Medium", low: "Low" }[parsing.level];
  return (
    <div className={"jy-parse is-" + parsing.level}>
      <p>
        <span className="jy-parse-word">Reading confidence: {word}</span> ({Math.round(parsing.confidence * 100)}%)
      </p>
      {parsing.reasons.length > 0 && (
        <ul>
          {parsing.reasons.map((r, i) => (
            <li key={i}>{r}</li>
          ))}
        </ul>
      )}
    </div>
  );
}

function ScoreCol({
  name,
  split,
  fallback,
  pending,
  low,
}: {
  name: string;
  split: ScoreSplit | null;
  fallback?: { score: number | null; note: string };
  pending?: string;
  low?: boolean;
}) {
  const score = split?.score ?? fallback?.score ?? null;
  return (
    <div className="jy-score">
      <p className="jy-score-name">{name}</p>
      {score !== null ? (
        <p className="jy-score-num" style={{ "--v": score } as CSSProperties}>
          <span>{score}</span>
          <small>/100</small>
        </p>
      ) : (
        <p className="jy-score-num is-na">–</p>
      )}
      <span className="jy-score-bar" aria-hidden="true" style={{ "--v": score ?? 0 } as CSSProperties}>
        <i />
      </span>
      {low && score !== null && <p className="jy-score-flag">Read with low confidence: treat this score as a rough guide.</p>}
      <p className="jy-score-text">{split?.explanation ?? fallback?.note ?? pending}</p>
      {split && split.parts.length > 0 && (
        <details className="jy-parts">
          <summary>How it adds up</summary>
          <ul>
            {split.parts.map((p) => (
              <li key={p.name}>
                <span>{p.name}</span>
                <span>
                  {p.score ?? "–"} <small>weight {Math.round(p.weight * (p.weight <= 1 ? 100 : 1))}%</small>
                </span>
              </li>
            ))}
          </ul>
        </details>
      )}
    </div>
  );
}

function IssueList({ items }: { items: Issue[] }) {
  return (
    <ol className="jy-issues">
      {items.map(({ check: k, dim, lost }, i) => (
        <li key={i} className="jy-issue">
          <p className="jy-issue-what">{k.reason}</p>
          <p className="jy-issue-why">
            Costs {lost} in {dim}.
          </p>
          {k.evidence.length > 0 && (
            <ul className="jy-issue-where" aria-label="Where in your resume">
              {k.evidence.slice(0, 3).map((e, n) => {
                const text = typeof e === "string" ? e : e.text;
                const line = typeof e === "string" ? (k.evidence_lines?.[n] ?? null) : e.line;
                return (
                  <li key={n}>
                    <IconQuote width={13} height={13} />
                    <span>{text}</span>
                    {line !== null && <small>line {line}</small>}
                  </li>
                );
              })}
            </ul>
          )}
          {k.fix && (
            <p className="jy-issue-fix">
              <strong>How to fix</strong> {k.fix}
            </p>
          )}
        </li>
      ))}
    </ol>
  );
}

export default function AtsStep() {
  const { doc } = useResume();
  const { s, update, advance } = useJourney();
  const scores = s.cache.scores;
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [tries, setTries] = useState(0);

  useEffect(() => {
    if (!doc || scores) return;
    let alive = true;
    setBusy(true);
    setError(null);
    getScores(doc)
      .then((r) => alive && update((p) => ({ ...p, cache: { ...p.cache, scores: r } })))
      .catch((e) => alive && setError(e instanceof NotAvailable ? "Scoring isn’t available on the server right now." : failMessage(e)))
      .finally(() => alive && setBusy(false));
    return () => {
      alive = false;
    };
  }, [doc, scores, update, tries]);

  if (!doc) return null;
  const summary = scores?.summary ?? null;
  const low = summary?.parsing.level === "low";
  const match = s.job && s.cache.match && s.cache.matchFor === s.job.text ? s.cache.match : null;
  const issues = scores ? issuesOf(scores) : null;

  return (
    <section aria-labelledby="jy-ats-title">
      <StepHead
        id="jy-ats-title"
        title="What a hiring system reads"
        lede="Three separate checks on your document. No score guarantees an interview; each one shows what to fix and where."
      />
      <div className="jy-split is-ats">
        <div className="jy-main">
          {busy && <Busy label="Running every check on your resume…" />}
          {error && <ErrorNote message={error} onRetry={() => setTries((n) => n + 1)} />}
          {scores && (
            <>
              <ParsingBadge parsing={summary?.parsing ?? null} />
              <div className={"jy-scores" + (match ? " has-3" : "")}>
                <ScoreCol
                  name="ATS compatibility"
                  split={summary?.ats_compatibility ?? null}
                  fallback={{ score: scores.ats_score, note: "Can software read your contact details, sections and dates?" }}
                  low={low}
                />
                <ScoreCol
                  name="Resume quality"
                  split={summary?.resume_quality ?? null}
                  pending="A separate quality score (structure, wording, impact) isn’t available on this server version yet."
                  low={low}
                />
                {match && (
                  <ScoreCol
                    name="Job match"
                    split={null}
                    fallback={{ score: match.fit, note: `Against ${s.job?.title || "your job description"}. ${match.method ?? ""}` }}
                    low={low}
                  />
                )}
              </div>
              {summary && <p className="jy-fine">Weights {summary.weights_version}.</p>}

              {issues && issues.critical.length + issues.improvement.length === 0 ? (
                <p className="jy-clean">No check lost points. Nothing to fix before you aim it at a job.</p>
              ) : (
                issues && (
                  <>
                    {issues.critical.length > 0 && (
                      <section className="jy-block" aria-labelledby="jy-crit">
                        <h2 id="jy-crit" className="jy-h2">
                          Fix these first <span className="jy-count">{issues.critical.length}</span>
                        </h2>
                        <p className="jy-block-lede">These can stop a system reading parts of your resume.</p>
                        <IssueList items={issues.critical} />
                      </section>
                    )}
                    {issues.improvement.length > 0 && (
                      <section className="jy-block" aria-labelledby="jy-impr">
                        <h2 id="jy-impr" className="jy-h2">
                          {issues.ranked ? "Improvements" : "What lost points"} <span className="jy-count">{issues.improvement.length}</span>
                        </h2>
                        <p className="jy-block-lede">
                          {issues.ranked
                            ? "Worth doing; none of these stops your resume being read."
                            : "This server version doesn’t rank them as critical or minor yet, so they’re listed in the order checked."}
                        </p>
                        <IssueList items={issues.improvement} />
                      </section>
                    )}
                  </>
                )
              )}
            </>
          )}

          <div className="jy-actions">
            <button type="button" className="jy-btn is-primary" onClick={() => advance("ats", "job")}>
              Next: analyse against a job description <IconArrow width={17} height={17} />
            </button>
            <button
              type="button"
              className="jy-btn"
              onClick={() => {
                update((p) => ({ ...p, mode: "B" }));
                advance("ats", "jobs");
              }}
            >
              <IconSearch width={17} height={17} /> Explore jobs matching my profile
            </button>
          </div>
        </div>

        <aside className="jy-side" aria-label="What was extracted">
          <div className="jy-side-in">
            <p className="jy-side-title">
              What we extracted <span>{doc.lines.filter((l) => l.text.trim()).length} lines</span>
            </p>
            {doc.warnings.length > 0 && (
              <ul className="jy-warns">
                {doc.warnings.map((w) => (
                  <li key={w.code}>{w.message}</li>
                ))}
              </ul>
            )}
            <ResumeSheet doc={doc} label="Your resume as extracted" />
          </div>
        </aside>
      </div>
    </section>
  );
}
