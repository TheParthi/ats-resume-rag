import { useState } from "react";
import { PageHeader, UploadCard, JDField } from "../components/common";
import { useResume } from "../context/ResumeContext";
import { IconPen, IconCheck } from "../components/icons";
import { letterDoc } from "../api";

// Tones the user can pick from; each is sent straight to the backend.
const TONES = ["professional", "enthusiastic", "concise", "formal"] as const;
type Tone = (typeof TONES)[number];

export default function CoverLetter() {
  const { resume, doc, jd } = useResume();
  const [tone, setTone] = useState<Tone>("professional");
  const [letter, setLetter] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const [check, setCheck] = useState<string[]>([]);

  async function generate() {
    if (!resume) return;
    setError(null);
    setLetter(null);
    setCopied(false);
    setBusy(true);
    try {
      const res = await letterDoc(doc, resume.text, jd, tone);
      setLetter(res.cover_letter);
      setCheck(res.check ?? []);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  async function copy() {
    if (!letter) return;
    try {
      await navigator.clipboard.writeText(letter);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }

  function download() {
    if (!letter) return;
    const blob = new Blob([letter], { type: "text/plain;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "cover-letter.txt";
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
  }

  return (
    <>
      <PageHeader
        title="Cover Letter"
        subtitle="Generate a tailored cover letter from your resume. Add a job description to make it more specific."
      />

      {!resume ? (
        <>
          <div className="banner info">
            Upload a resume to write a cover letter — use the{" "}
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

          <section className="card">
            <div className="field" style={{ marginBottom: 0 }}>
              <label htmlFor="tone">Tone — choose the voice of your letter</label>
              <select
                id="tone"
                value={tone}
                onChange={(e) => setTone(e.target.value as Tone)}
              >
                {TONES.map((t) => (
                  <option key={t} value={t}>
                    {t.charAt(0).toUpperCase() + t.slice(1)}
                  </option>
                ))}
              </select>
            </div>
          </section>

          {error && <div className="banner error">⚠ {error}</div>}

          <button className="btn btn-primary" onClick={generate} disabled={busy}>
            {busy ? "Generating…" : "Generate cover letter"}
          </button>

          {/* result area (fills the width; info until a letter exists) */}
          {letter ? (
            <section className="card result-card">
              <h2><IconPen width={18} height={18} /> Your cover letter</h2>
              <div className="row-gap" style={{ marginBottom: 14 }}>
                <button className="btn" onClick={copy}>
                  {copied ? "Copied!" : "Copy"}
                </button>
                <button className="btn" onClick={download}>
                  Download .txt
                </button>
              </div>
              {check.length > 0 && (
                <div className="banner error">
                  ⚠ Check before sending: your resume doesn't show {check.join(", ")}. Edit or remove these.
                </div>
              )}
              <div className="output">{letter}</div>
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
          <h3><IconPen width={17} height={17} /> How it works</h3>
          <ol className="steps-list">
            <li><strong>Load your resume</strong>Upload it from the header; add a job description for a tailored letter.</li>
            <li><strong>Pick a tone</strong>Professional, enthusiastic, concise or formal — match the company.</li>
            <li><strong>Generate, then copy or download</strong>Review and personalise before you send.</li>
          </ol>
        </div>
        <div className="info-card">
          <h3><IconCheck width={17} height={17} /> What makes a cover letter land</h3>
          <ul className="checklist">
            <li>Open with the specific role and company — never "To whom it may concern".</li>
            <li>Mirror two or three exact keywords from the job description.</li>
            <li>Show one concrete achievement with a real number (%, $, time saved).</li>
            <li>Keep it to one page — about 250–350 words.</li>
            <li>Close with a clear, confident call to action.</li>
          </ul>
        </div>
      </div>
      <div className="callout">
        <strong>Tip:</strong> Recruiters skim the first line. Make it specific to
        the company, not a generic greeting.
      </div>
    </div>
  );
}
