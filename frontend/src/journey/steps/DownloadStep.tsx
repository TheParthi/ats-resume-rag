import { useState } from "react";
import { Link } from "react-router-dom";
import { useResume } from "../../context/ResumeContext";
import { IconArrow, IconPen } from "../../components/icons";
import { IconCopy, IconDownload, IconRefresh, IconWarn } from "../../components/report/icons";
import { NotAvailable, failMessage, getLetter } from "../../journeyApi";
import { Busy, ErrorNote, StepHead, Unavailable } from "../bits";
import { useJourney } from "../state";

const TONES = ["professional", "enthusiastic", "concise", "formal"] as const;

export default function DownloadStep() {
  const { doc } = useResume();
  const { s, update, advance } = useJourney();
  const letter = s.cache.letter;
  const [want, setWant] = useState<boolean | null>(letter ? true : null);
  const [tone, setTone] = useState<(typeof TONES)[number]>("professional");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [unavailable, setUnavailable] = useState(false);
  const [copied, setCopied] = useState(false);

  async function write() {
    if (!doc) return;
    setBusy(true);
    setError(null);
    try {
      const r = await getLetter(doc, s.job, tone);
      update((p) => ({ ...p, cache: { ...p.cache, letter: { text: r.cover_letter, general: !p.job, check: r.check ?? [] } } }));
    } catch (e) {
      if (e instanceof NotAvailable) setUnavailable(true);
      else setError(failMessage(e));
    } finally {
      setBusy(false);
    }
  }
  const edit = (text: string) => update((p) => ({ ...p, cache: { ...p.cache, letter: p.cache.letter ? { ...p.cache.letter, text } : null } }));

  async function copy() {
    if (!letter) return;
    try {
      await navigator.clipboard.writeText(letter.text);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      setError("Your browser blocked copying. Select the text and copy it yourself.");
    }
  }
  function download() {
    if (!letter) return;
    const url = URL.createObjectURL(new Blob([letter.text], { type: "text/plain;charset=utf-8" }));
    const a = document.createElement("a");
    a.href = url;
    a.download = `cover-letter${s.job?.company ? "-" + s.job.company.replace(/[^\w-]+/g, "-").toLowerCase() : ""}.txt`;
    a.click();
    URL.revokeObjectURL(url);
  }

  return (
    <section aria-labelledby="jy-dl-title">
      <StepHead id="jy-dl-title" title="Download, and a letter" lede="Your resume downloads from the builder, as it looks on the page." />

      <div className="jy-dl">
        <p>
          The builder makes the PDF from the exact page you see, so what you download is what a recruiter opens. Check it fits your page target first.
        </p>
        <Link to="/builder" className="jy-btn is-primary">
          <IconDownload width={17} height={17} /> Open the builder to download
        </Link>
      </div>

      <section className="jy-decide" aria-labelledby="jy-lt-q">
        <h2 id="jy-lt-q">Would you also like a tailored cover letter?</h2>
        {want === null && (
          <div className="jy-actions">
            <button type="button" className="jy-btn" onClick={() => setWant(true)}>
              <IconPen width={17} height={17} /> Yes, write one
            </button>
            <button type="button" className="jy-btn is-quiet" onClick={() => advance("download", "jobs")}>
              No, skip to jobs
            </button>
          </div>
        )}

        {want && !letter && (
          <div className="jy-letter-start">
            <p>
              {s.job
                ? `Written for ${s.job.title || "your job"}${s.job.company ? ` at ${s.job.company}` : ""}, from what your resume says.`
                : "You haven’t added a job, so this will be a general draft, not written for a specific role."}
            </p>
            <fieldset className="jy-tones">
              <legend>Tone</legend>
              {TONES.map((t) => (
                <label key={t} className={"jy-opt" + (tone === t ? " is-on" : "")}>
                  <input type="radio" name="jy-tone" checked={tone === t} onChange={() => setTone(t)} />
                  {t[0].toUpperCase() + t.slice(1)}
                </label>
              ))}
            </fieldset>
            <div className="jy-actions">
              <button type="button" className="jy-btn is-primary" disabled={busy} onClick={write}>
                {busy ? "Writing…" : "Write my cover letter"}
              </button>
              <button type="button" className="jy-btn is-quiet" onClick={() => setWant(null)}>
                Cancel
              </button>
            </div>
          </div>
        )}
        {busy && <Busy label="Writing your letter from your resume…" note="This uses an AI model and can take up to half a minute." />}
        {unavailable && <Unavailable what="Cover letters" />}
        {error && <ErrorNote message={error} onRetry={letter ? undefined : write} />}

        {letter && (
          <div className="jy-letter">
            {letter.general && <p className="jy-tag">General draft, not written for a specific job</p>}
            {letter.check.length > 0 && (
              <p className="jy-fine jy-warn-line">
                <IconWarn width={15} height={15} /> Your resume doesn’t show: {letter.check.join(", ")}. Remove these or make sure they’re true.
              </p>
            )}
            <label className="jy-field">
              <span>Your letter (edit freely; it’s saved in this browser)</span>
              <textarea value={letter.text} onChange={(e) => edit(e.target.value)} rows={16} />
            </label>
            <div className="jy-actions">
              <button type="button" className="jy-btn" onClick={copy}>
                <IconCopy width={16} height={16} /> {copied ? "Copied" : "Copy"}
              </button>
              <button type="button" className="jy-btn" onClick={download}>
                <IconDownload width={16} height={16} /> Download .txt
              </button>
              <button type="button" className="jy-btn is-quiet" disabled={busy} onClick={write}>
                <IconRefresh width={16} height={16} /> Write it again
              </button>
            </div>
            <p className="az-sr" aria-live="polite">
              {copied ? "Copied to clipboard" : ""}
            </p>
          </div>
        )}
      </section>

      <div className="jy-actions">
        <button type="button" className="jy-btn is-primary" onClick={() => advance("download", "jobs")}>
          Next: jobs to apply to <IconArrow width={17} height={17} />
        </button>
      </div>
    </section>
  );
}
