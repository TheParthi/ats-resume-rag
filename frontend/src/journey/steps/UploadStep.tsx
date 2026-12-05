import { useEffect, useRef, useState, type ChangeEvent, type DragEvent } from "react";
import { useResume } from "../../context/ResumeContext";
import { IconArrow, IconCheck, IconShield, IconUpload } from "../../components/icons";
import { IconWarn } from "../../components/report/icons";
import { StepHead } from "../bits";
import { useJourney } from "../state";

const MAX_MB = 5;
const OK_EXT = /\.(pdf|docx|txt)$/i;

export default function UploadStep({ reason }: { reason?: string }) {
  const { resume, resumes, activeId, selectResume, uploadFile, parsing, uploadPercent, parseError } = useResume();
  const { advance } = useJourney();
  const [local, setLocal] = useState<string | null>(null);
  const [name, setName] = useState<string | null>(null);
  const [drag, setDrag] = useState(false);
  // Arriving mid-upload (from the home page button) counts as an upload started here.
  const started = useRef(parsing);

  // A finished upload moves on to the analysis by itself.
  useEffect(() => {
    if (parsing || !started.current) return;
    started.current = false;
    if (!parseError && resume) advance("upload", "ats");
  }, [parsing, parseError, resume, advance]);

  function take(f: File | undefined) {
    if (!f) return;
    setLocal(null);
    if (!OK_EXT.test(f.name)) {
      setLocal(`“${f.name}” isn’t a PDF, DOCX or TXT file. Save it in one of those formats and try again.`);
      return;
    }
    if (f.size > MAX_MB * 1024 * 1024) {
      setLocal(`“${f.name}” is ${(f.size / 1048576).toFixed(1)} MB. The limit is ${MAX_MB} MB; export a smaller PDF (no images) and try again.`);
      return;
    }
    setName(f.name);
    started.current = true;
    uploadFile(f);
  }

  function onPick(e: ChangeEvent<HTMLInputElement>) {
    take(e.target.files?.[0]);
    e.target.value = "";
  }
  function onDrop(e: DragEvent) {
    e.preventDefault();
    setDrag(false);
    if (!parsing) take(e.dataTransfer.files?.[0]);
  }

  const error = local ?? (name ? parseError : null);
  const others = resumes.filter((r) => r.id !== activeId);

  return (
    <section aria-labelledby="jy-up-title">
      <StepHead
        id="jy-up-title"
        title={resume ? "Your resume" : "Upload your resume"}
        lede={reason ?? "We read it the way a hiring system does, then walk you from the score to a resume aimed at one job."}
      />

      {resume && !parsing && (
        <div className="jy-current">
          <IconCheck width={18} height={18} />
          <p>
            <strong>{resume.filename}</strong>
            <span>
              {resume.word_count} words{resume.pages ? `, ${resume.pages} ${resume.pages === 1 ? "page" : "pages"}` : ""}. Read and kept in this browser.
            </span>
          </p>
          <button type="button" className="jy-btn is-primary" onClick={() => advance("upload", "ats")}>
            Continue with this resume <IconArrow width={17} height={17} />
          </button>
        </div>
      )}

      <div
        className={"jy-drop" + (drag ? " is-drag" : "") + (parsing ? " is-busy" : "") + (resume ? " is-replace" : "")}
        onDragOver={(e) => {
          e.preventDefault();
          if (!parsing) setDrag(true);
        }}
        onDragLeave={() => setDrag(false)}
        onDrop={onDrop}
      >
        {parsing ? (
          <div className="jy-drop-busy" role="status" aria-live="polite">
            <p className="jy-drop-name">{name ?? "Your resume"}</p>
            <span className="jy-meter" role="progressbar" aria-label="Upload progress" aria-valuemin={0} aria-valuemax={100} aria-valuenow={uploadPercent}>
              <i style={{ transform: `scaleX(${uploadPercent / 100})` }} />
            </span>
            <p className="jy-drop-state">{uploadPercent < 100 ? `Uploading, ${uploadPercent}%` : "Reading your sections, dates and contact details…"}</p>
          </div>
        ) : (
          <label className="jy-drop-label">
            <input type="file" accept=".pdf,.docx,.txt" onChange={onPick} />
            <IconUpload width={28} height={28} />
            <span className="jy-drop-main">{resume ? "Replace with another file" : "Drop your resume here, or choose a file"}</span>
            <span className="jy-drop-sub">PDF, DOCX or TXT, up to {MAX_MB} MB</span>
          </label>
        )}
      </div>

      {error && (
        <p className="jy-inline-error" role="alert">
          <IconWarn width={16} height={16} /> {error}
        </p>
      )}

      {others.length > 0 && !parsing && (
        <div className="jy-saved">
          <p className="jy-saved-title">Or use a resume you saved earlier</p>
          <ul>
            {others.slice(0, 4).map((r) => (
              <li key={r.id}>
                <button type="button" className="jy-btn is-quiet" onClick={() => selectResume(r.id)}>
                  {r.label}
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}

      <p className="jy-privacy">
        <IconShield width={16} height={16} />
        Your resume is kept in this browser; the file isn’t stored on our server. It is sent only to be read and checked.
      </p>
    </section>
  );
}
