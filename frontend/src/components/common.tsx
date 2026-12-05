import { useState, type ChangeEvent, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { useResume } from "../context/ResumeContext";
import { IconKeywords } from "./icons";
import { useUpload } from "./useUpload";

// Standard page title + subtitle.
export function PageHeader({ title, subtitle }: { title: string; subtitle?: string }) {
  return (
    <div className="page-head">
      <h1>
        <span className="ph-ln"><span>{title}</span></span>
      </h1>
      {subtitle && <p>{subtitle}</p>}
    </div>
  );
}

// Shared resume uploader (reads/writes the global resume via context).
export function UploadCard() {
  const { resume, parsing } = useResume();
  const upload = useUpload();
  function onChange(e: ChangeEvent<HTMLInputElement>) {
    const f = e.target.files?.[0];
    if (f) upload(f);
    e.target.value = ""; // allow picking the same file again
  }
  return (
    <section className="card">
      <h2>Your resume</h2>
      <label className="upload">
        <input type="file" accept=".pdf,.docx,.txt" onChange={onChange} />
        <span>{parsing ? "Reading…" : "Choose a PDF, DOCX or TXT file"}</span>
      </label>
      {resume && !parsing && (
        <p className="meta">
          ✓ Loaded <strong>{resume.filename}</strong> — {resume.word_count} words
        </p>
      )}
    </section>
  );
}

// Guard: show the upload card (or a prompt) until a resume exists, then render.
export function RequireResume({ children }: { children: ReactNode }) {
  const { resume } = useResume();
  if (!resume) {
    return (
      <>
        <div className="banner info">
          Upload a resume to use this feature. Or go to{" "}
          <Link to="/" style={{ textDecoration: "underline" }}>
            the dashboard
          </Link>
          .
        </div>
        <UploadCard />
      </>
    );
  }
  return <>{children}</>;
}

// Shared job-description input bound to the global JD state.
export function JDField({
  label = "Job description",
  optional = false,
  rows = 6,
}: {
  label?: string;
  optional?: boolean;
  rows?: number;
}) {
  const { jd, setJd } = useResume();
  const [open, setOpen] = useState(() => jd.trim().length > 0);

  // Optional JD stays collapsed until asked for — keeps the page short so the
  // action button and the result sit near the top (no hunting / scrolling).
  if (optional && !open) {
    return (
      <button type="button" className="jd-add" onClick={() => setOpen(true)}>
        <IconKeywords width={16} height={16} />
        Add a job description to also match it
        <span className="jd-add-tag">optional</span>
      </button>
    );
  }

  return (
    <section className="card">
      <div className="card-head-row">
        <h2>
          {label}
          {optional && <span className="optional">optional</span>}
        </h2>
        {optional && (
          <button
            type="button"
            className="jd-collapse"
            onClick={() => {
              setJd("");
              setOpen(false);
            }}
          >
            Remove
          </button>
        )}
      </div>
      <textarea
        placeholder="Paste the job description here…"
        value={jd}
        onChange={(e) => setJd(e.target.value)}
        rows={rows}
      />
    </section>
  );
}
