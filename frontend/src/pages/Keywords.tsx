import { useMemo, useState, type ReactNode } from "react";
import { PageHeader, UploadCard, JDField } from "../components/common";
import Ring from "../components/Ring";
import { useResume } from "../context/ResumeContext";
import { IconKeywords, IconCheck } from "../components/icons";
import { keywordsDoc, type KeywordGap } from "../api";
import "./keywords.css";

export default function Keywords() {
  const { resume, doc, jd } = useResume();
  const [result, setResult] = useState<KeywordGap | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const hasJd = jd.trim().length > 0;

  async function run() {
    if (!resume || !hasJd) return;
    setError(null);
    setResult(null);
    setBusy(true);
    try {
      setResult(await keywordsDoc(doc, resume.text, jd));
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <PageHeader
        title="Keyword Gap"
        subtitle="Compare your resume against the job description to see which important keywords you have and which you are missing."
      />

      {!resume ? (
        <>
          <div className="banner info">
            Upload a resume to check keyword gaps — use the{" "}
            <strong>Upload resume</strong> button in the header, or choose a file
            below.
          </div>
          <UploadCard />
          <InfoPanel />
        </>
      ) : (
        <>
          {/* compact controls, full width */}
          <JDField />
          {error && <div className="banner error">⚠ {error}</div>}
          <button
            className="btn btn-primary"
            onClick={run}
            disabled={busy || !hasJd}
          >
            {busy ? "Finding keyword gaps…" : "Find keyword gaps"}
          </button>
          {!hasJd && (
            <p className="meta" style={{ marginTop: 10 }}>
              Paste a job description above to run the check.
            </p>
          )}

          {/* result area: info until a result exists, then summary + preview */}
          {result ? (
            <div className="kwp-result">
              <GapSummary result={result} />
              <ResumePreview
                text={resume.text}
                filename={resume.filename}
                present={result.present}
              />
            </div>
          ) : (
            <InfoPanel />
          )}
        </>
      )}
    </>
  );
}

/* ---- Explainer shown before a result exists (and with no resume) -------- */
function InfoPanel() {
  return (
    <div className="ws-empty">
      <div className="ws-grid">
        <div className="info-card">
          <h3><IconKeywords width={17} height={17} /> How keyword matching works</h3>
          <ol className="steps-list">
            <li><strong>Paste the job description</strong>We pull out the skills and terms the role actually asks for.</li>
            <li><strong>We scan your resume</strong>Each keyword is checked against your resume text.</li>
            <li><strong>See matched vs missing</strong>Matched ones are highlighted in your resume; missing ones are listed so you can add them.</li>
          </ol>
        </div>
        <div className="info-card">
          <h3><IconCheck width={17} height={17} /> Why it matters</h3>
          <ul className="checklist">
            <li>Many ATS filters rank resumes by how many job keywords they contain.</li>
            <li>Use the exact wording from the job description (e.g. "Kubernetes", not just "containers").</li>
            <li>Only add keywords you genuinely have — interviews will test them.</li>
          </ul>
        </div>
      </div>
      <div className="callout">
        <strong>Tip:</strong> Work the missing keywords into real bullet points
        with context, not a keyword dump.
      </div>
    </div>
  );
}

/* ---- Left result column: coverage ring, counts and keyword tag lists ---- */
function GapSummary({ result }: { result: KeywordGap }) {
  const { coverage_percent, total, present, missing } = result;
  return (
    <section className="card">
      <h2>Keyword coverage</h2>

      <div className="summary">
        <Ring value={coverage_percent} label="coverage" />
        <div className="kwp-counts">
          <p className="meta" style={{ margin: 0 }}>
            {present.length} of {total} keywords found
          </p>
          {missing.length > 0 ? (
            <div className="kwp-miss-banner" role="status">
              <strong>{missing.length}</strong>{" "}
              {missing.length === 1 ? "keyword is" : "keywords are"} missing from
              your resume
            </div>
          ) : (
            <div className="kwp-ok-banner" role="status">
              Every job keyword appears in your resume.
            </div>
          )}
        </div>
      </div>

      <h3>Matched keywords</h3>
      {present.length > 0 ? (
        <div className="kw-wrap">
          {present.map((kw) => (
            <span key={kw} className="kwp-present" title={result.evidence?.[kw] ? `Found in: ${result.evidence[kw]}` : undefined}>
              <span className="kwp-ico" aria-hidden="true">
                ✓
              </span>
              {kw}
            </span>
          ))}
        </div>
      ) : (
        <p className="meta" style={{ marginTop: 0 }}>
          None of the job keywords were found in your resume yet.
        </p>
      )}

      <h3 style={{ marginTop: 22 }}>Missing from your resume</h3>
      {missing.length > 0 ? (
        <div className="kw-wrap">
          {missing.map((kw) => (
            <span key={kw} className="kwp-missing">
              <span className="kwp-ico" aria-hidden="true">
                ✗
              </span>
              {kw}
              <span className="kwp-sr">(missing)</span>
            </span>
          ))}
        </div>
      ) : (
        <p className="meta" style={{ marginTop: 0 }}>
          🎉 Great — your resume covers every keyword from this job description.
        </p>
      )}
    </section>
  );
}

/* ---- Right result column: the resume rendered with highlights ----------- */
function ResumePreview({
  text,
  filename,
  present,
}: {
  text: string;
  filename: string;
  present: string[];
}) {
  // Build the highlighted nodes once per (text, present) change.
  const nodes = useMemo(() => highlight(text, present), [text, present]);
  const hasHits = present.length > 0;

  return (
    <section className="card kwp-doc-card">
      <h2>
        Resume preview
        <span className="kwp-filename">{filename}</span>
      </h2>

      {hasHits ? (
        <p className="kwp-legend">
          <mark className="kwp-hit">matched keywords</mark> are highlighted in
          your resume text below.
        </p>
      ) : (
        <p className="meta kwp-legend-hint">
          No job keywords were found in your resume text.
        </p>
      )}

      <div className="kwp-doc" tabIndex={0} aria-label="Resume text">
        {text.trim().length > 0 ? (
          nodes
        ) : (
          <span className="kwp-empty">This resume has no readable text.</span>
        )}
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
      <mark key={`h${key++}`} className="kwp-hit">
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
