import { useState, type CSSProperties } from "react";
import { PageHeader, UploadCard, JDField } from "../components/common";
import { useResume } from "../context/ResumeContext";
import { IconCheck } from "../components/icons";
import { IconCopy, IconDownload, IconWarn } from "../components/report/icons";
import { letterDoc } from "../api";
import { useRevealOnRun } from "../components/report/motion";
import "../components/report/report.css";
import "./cover-letter.css";

// Tones the user can pick from; each is sent straight to the backend.
const TONES = ["professional", "enthusiastic", "concise", "formal"] as const;
type Tone = (typeof TONES)[number];

const TONE_NOTE: Record<Tone, string> = {
  professional: "Clear and measured. Fits most roles.",
  enthusiastic: "Warm, with real energy for the role.",
  concise: "Short. The same points in fewer words.",
  formal: "Traditional and reserved.",
};

const TIPS = [
  "Open with the role and the company, never “To whom it may concern”.",
  "Use two or three exact keywords from the job description.",
  "Show one achievement with a real number.",
  "Keep it to one page, about 250 to 350 words.",
  "End by asking for a conversation.",
];

const cap = (t: string) => t.charAt(0).toUpperCase() + t.slice(1);

export default function CoverLetter() {
  const { resume, doc, jd } = useResume();
  const [tone, setTone] = useState<Tone>("professional");
  const [letter, setLetter] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const [check, setCheck] = useState<string[]>([]);
  const [jump, setJump] = useState(0);
  const paperRef = useRevealOnRun(jump);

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
      setJump((n) => n + 1);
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

  const words = letter ? letter.trim().split(/\s+/).filter(Boolean).length : 0;

  return (
    <div className="cl">
      <PageHeader
        title="Cover Letter"
        subtitle="Generate a tailored cover letter from your resume. Add a job description to make it more specific."
      />

      {!resume ? (
        <div className="cl-desk cl-start rp-start">
          <div className="cl-controls">
            <p className="rp-start-lead">Upload a resume to write a cover letter.</p>
            <p className="rp-start-note">
              Use the <strong>Upload resume</strong> button at the top, or choose a PDF, DOCX or TXT file below. We don’t keep the file.
            </p>
            <UploadCard />
            <Tips />
          </div>
          <div className="cl-paper">
            <BlankSheet title="Your letter will be written on this page." note="It is drafted from your resume, so upload one first." />
          </div>
        </div>
      ) : (
        <div className="cl-desk">
          <div className="cl-controls">
            <JDField optional />

            <fieldset className="cl-tones">
              <legend>Tone</legend>
              <p className="cl-tones-hint">Choose the voice of your letter.</p>
              {TONES.map((t) => (
                <label key={t} className={"cl-tone" + (tone === t ? " on" : "")}>
                  <input type="radio" name="tone" value={t} checked={tone === t} onChange={() => setTone(t)} />
                  <span className="cl-tone-dot" aria-hidden="true" />
                  <span className="cl-tone-text">
                    <strong>{cap(t)}</strong>
                    <span>{TONE_NOTE[t]}</span>
                  </span>
                </label>
              ))}
            </fieldset>

            {error && (
              <div className="banner error" role="alert">
                <IconWarn width={17} height={17} />
                  <span>
                    {error} <span className="rp-err-note">Nothing you entered was lost. Try again in a moment.</span>
                  </span>
              </div>
            )}

            <button className="btn btn-primary" onClick={generate} disabled={busy}>
              {busy ? "Generating…" : letter ? "Generate again" : "Generate cover letter"}
            </button>
            <Tips />
          </div>

          <section className="cl-paper rp-target" aria-labelledby="cl-paper-title" ref={paperRef} tabIndex={-1}>
            <header className="cl-bar">
              <h2 id="cl-paper-title">
                Your cover letter
                {letter && (
                  <span className={"cl-count" + (words < 250 || words > 350 ? " off" : "")}>
                    {words} words{words < 250 ? ", short of the 250 to 350 most letters aim for" : words > 350 ? ", over the 350 most letters stay under" : ", a good length"}
                  </span>
                )}
              </h2>
              {letter && (
                <div className="cl-actions">
                  <button type="button" className="btn cl-act" onClick={copy}>
                    {copied ? <IconCheck width={16} height={16} /> : <IconCopy width={16} height={16} />}
                    {copied ? "Copied!" : "Copy"}
                  </button>
                  <button type="button" className="btn cl-act" onClick={download}>
                    <IconDownload width={16} height={16} /> Download .txt
                  </button>
                  <span className="cl-sr" role="status">
                    {copied ? "Letter copied to the clipboard." : ""}
                  </span>
                </div>
              )}
            </header>

            {letter && check.length > 0 && (
              <aside className="cl-check" aria-label="Check before sending">
                <IconWarn width={18} height={18} />
                <div>
                  <strong>Check before sending.</strong> Your resume doesn't show these. Edit or remove them:
                  <ul>
                    {check.map((c) => (
                      <li key={c}>{c}</li>
                    ))}
                  </ul>
                </div>
              </aside>
            )}

            {letter ? (
              <article className="cl-sheet" key={letter}>
                <div className="cl-letter">{letter}</div>
              </article>
            ) : busy ? (
              <WritingSheet tone={tone} />
            ) : (
              <BlankSheet
                title="Your letter will be written on this page."
                note={`Pick a tone, then generate. ${jd.trim() ? "It will be tailored to your job description." : "Add a job description to tailor it to one role."}`}
              />
            )}
          </section>
        </div>
      )}
    </div>
  );
}

function Tips() {
  return (
    <div className="cl-tips">
      <h3>Before you send</h3>
      <ul>
        {TIPS.map((t) => (
          <li key={t}>{t}</li>
        ))}
      </ul>
    </div>
  );
}

function BlankSheet({ title, note }: { title: string; note: string }) {
  return (
    <div className="cl-sheet cl-blank">
      <div className="cl-blank-text">
        <p>{title}</p>
        <span>{note}</span>
      </div>
    </div>
  );
}

// Widths of the lines drawn while the letter is written (a salutation, three paragraphs, a sign-off).
const LINES = [38, 0, 100, 96, 100, 72, 0, 100, 94, 100, 88, 0, 100, 97, 64, 0, 30, 24];

function WritingSheet({ tone }: { tone: Tone }) {
  return (
    <div className="cl-sheet cl-writing">
      <p className="cl-writing-label" role="status">
        Writing your letter in a {tone} tone…
      </p>
      <div aria-hidden="true">
        {LINES.map((w, i) =>
          w === 0 ? (
            <span key={i} className="cl-gap" />
          ) : (
            <span key={i} className="cl-line" style={{ "--w": w / 100, "--i": i } as CSSProperties} />
          ),
        )}
      </div>
    </div>
  );
}
