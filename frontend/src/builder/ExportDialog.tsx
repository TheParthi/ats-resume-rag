// The download step: a pre-download checklist (measured on the laid-out page), PDF and DOCX
// downloads, and "Check my PDF", where the user drops the file they saved and the server
// re-reads it (POST /v2/exports/verify). A missing endpoint shows "not available yet".
import { useEffect, useId, useRef, useState, type DragEvent } from "react";
import type { ResumeData } from "./model";
import type { PrintCheck } from "./pagination";
import type { DesignNote } from "./style";
import { exportDocx, saveBase64, verifyExport, type DocxStyle, type VerifyResult } from "./exportApi";
import { NoteList } from "./DesignPanel";
import { IconDownload } from "../components/studio/icons";
import { IconAlert, IconFileCheck, IconFileDoc, IconInfo, IconOk, IconUpload, IconX } from "./icons";
import AllowanceHint from "../auth/AllowanceHint";

export type ExportStage = "checks" | "verify";

type Docx =
  | { phase: "idle" }
  | { phase: "busy" }
  | { phase: "done"; missing: string[]; ok: boolean; pages: number }
  | { phase: "unavailable" }
  | { phase: "error"; message: string };

type Verify =
  | { phase: "idle" }
  | { phase: "busy"; name: string }
  | { phase: "done"; name: string; result: VerifyResult }
  | { phase: "unavailable" }
  | { phase: "error"; message: string };

const STATUS_WORD: Record<PrintCheck["status"], string> = { pass: "Pass", warn: "Check", fail: "Problem", info: "Note" };

function StatusIcon({ s }: { s: PrintCheck["status"] }) {
  if (s === "pass") return <IconOk />;
  if (s === "fail") return <IconX />;
  if (s === "warn") return <IconAlert />;
  return <IconInfo />;
}

export function ExportDialog({
  open,
  stage,
  setStage,
  onClose,
  checks,
  notes,
  ats,
  structured,
  docxStyle,
  fileBase,
  onPdf,
  onExported,
}: {
  open: boolean;
  stage: ExportStage;
  setStage: (s: ExportStage) => void;
  onClose: () => void;
  checks: PrintCheck[];
  notes: DesignNote[];
  ats: boolean;
  /** toStructured(data): exactly what is exported. */
  structured: ResumeData;
  docxStyle: DocxStyle;
  fileBase: string;
  onPdf: () => void;
  onExported: (format: "PDF" | "DOCX") => void;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  const fileId = useId();
  const [docx, setDocx] = useState<Docx>({ phase: "idle" });
  const [verify, setVerify] = useState<Verify>({ phase: "idle" });
  const [dragging, setDragging] = useState(false);

  useEffect(() => {
    const d = ref.current;
    if (!d) return;
    if (open && !d.open) d.showModal?.();
    if (!open && d.open) d.close();
  }, [open]);

  const problems = checks.filter((c) => c.status === "fail").length;
  const risky = notes.filter((n) => n.level === "risk" || n.level === "caution");

  async function downloadDocx() {
    setDocx({ phase: "busy" });
    const r = await exportDocx(structured, docxStyle);
    if (r.kind === "unavailable") return setDocx({ phase: "unavailable" });
    if (r.kind === "error") return setDocx({ phase: "error", message: r.message });
    saveBase64(r.data.filename || `${fileBase}.docx`, r.data.file_b64, "application/vnd.openxmlformats-officedocument.wordprocessingml.document");
    onExported("DOCX");
    setDocx({ phase: "done", ok: r.data.validation?.ok ?? false, missing: r.data.validation?.missing ?? [], pages: r.data.validation?.pages_estimate ?? 0 });
  }

  async function check(file: File | undefined) {
    if (!file) return;
    if (!/\.(pdf|docx)$/i.test(file.name)) {
      setVerify({ phase: "error", message: "That is not a PDF or DOCX file. Choose the file you downloaded." });
      return;
    }
    setVerify({ phase: "busy", name: file.name });
    const r = await verifyExport(file, structured);
    if (r.kind === "unavailable") setVerify({ phase: "unavailable" });
    else if (r.kind === "error") setVerify({ phase: "error", message: r.message });
    else setVerify({ phase: "done", name: file.name, result: r.data });
  }

  function onDrop(e: DragEvent) {
    e.preventDefault();
    setDragging(false);
    void check(e.dataTransfer.files?.[0]);
  }

  return (
    <dialog
      ref={ref}
      className="bd-dialog"
      aria-labelledby={titleId}
      onClose={onClose}
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="bd-dialog-inner">
        <header className="bd-dialog-head">
          <h2 id={titleId}>{stage === "checks" ? "Before you download" : "Check my PDF"}</h2>
          <div className="bd-seg" role="group" aria-label="Step">
            <button type="button" aria-pressed={stage === "checks"} onClick={() => setStage("checks")}>
              Checklist
            </button>
            <button type="button" aria-pressed={stage === "verify"} onClick={() => setStage("verify")}>
              Check a file
            </button>
          </div>
        </header>

        {stage === "checks" ? (
          <>
            <p className="bd-dialog-lede">
              {problems
                ? `${problems} problem${problems > 1 ? "s" : ""} to look at. You can still download; nothing is cut from the file.`
                : "Measured on the A4 page that will be printed."}{" "}
              Mode: <strong>{ats ? "ATS-friendly" : "Design"}</strong>.
            </p>
            <ul className="bd-checks">
              {checks.map((c) => (
                <li key={c.id} className={"bd-check " + c.status}>
                  <StatusIcon s={c.status} />
                  <span>
                    <strong>
                      {c.label} <span className="bd-check-tag">{STATUS_WORD[c.status]}</span>
                    </strong>
                    {c.detail}
                    {c.items && c.items.length > 0 && (
                      <ul className="bd-check-items">
                        {c.items.map((it, i) => (
                          <li key={i}>{it}</li>
                        ))}
                      </ul>
                    )}
                  </span>
                </li>
              ))}
            </ul>
            {risky.length > 0 && (
              <details className="bd-risky">
                <summary>
                  {risky.length} design trade-off{risky.length > 1 ? "s" : ""} for tracking systems
                </summary>
                <NoteList notes={risky} />
              </details>
            )}

            {docx.phase !== "idle" && (
              <p className={"bd-dialog-msg" + (docx.phase === "error" || (docx.phase === "done" && !docx.ok) ? " err" : "")} role="status">
                {docx.phase === "busy" && "Making the DOCX…"}
                {docx.phase === "unavailable" && "DOCX download is not available yet on this server. The PDF works now."}
                {docx.phase === "error" && `DOCX failed: ${docx.message}`}
                {docx.phase === "done" &&
                  (docx.ok
                    ? `DOCX saved. The server re-opened it and found every line (about ${docx.pages} page${docx.pages === 1 ? "" : "s"}).`
                    : `DOCX saved, but the server's re-check could not find: ${docx.missing.slice(0, 3).join("; ")}${docx.missing.length > 3 ? "…" : ""}`)}
              </p>
            )}

            <div className="bd-dialog-actions">
              <button type="button" className="bd-download" onClick={onPdf}>
                <IconDownload /> Download PDF
              </button>
              <button type="button" className="bd-btn" onClick={downloadDocx} disabled={docx.phase === "busy"}>
                <IconFileDoc /> {docx.phase === "busy" ? "Making DOCX…" : "Download DOCX"}
              </button>
              <button type="button" className="bd-btn ghost" onClick={onClose}>
                Back to editing
              </button>
            </div>
            <AllowanceHint feature="export_pdf" className="bd-field-hint" />
            <AllowanceHint feature="export_docx" className="bd-field-hint" />
            <p className="bd-field-hint">
              In the print window choose <strong>Save as PDF</strong>. Then use “Check a file” to have the saved file
              read back.
            </p>
          </>
        ) : (
          <>
            <p className="bd-dialog-lede">
              Drop the PDF (or DOCX) you saved. The server reads it back and compares it with your resume line by line.
            </p>
            <label
              htmlFor={fileId}
              className={"bd-drop" + (dragging ? " over" : "")}
              onDragOver={(e) => {
                e.preventDefault();
                setDragging(true);
              }}
              onDragLeave={() => setDragging(false)}
              onDrop={onDrop}
            >
              <IconUpload width={22} height={22} />
              <span>
                <strong>Drop your file here</strong> or choose it
              </span>
              <small>PDF or DOCX, the one you just downloaded</small>
              <input
                id={fileId}
                type="file"
                accept=".pdf,.docx,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document"
                onChange={(e) => {
                  void check(e.target.files?.[0]);
                  e.target.value = "";
                }}
              />
            </label>
            <div role="status" className="bd-verify">
              {verify.phase === "busy" && <p className="bd-dialog-msg"><span className="bd-spin" aria-hidden="true" /> Reading {verify.name}…</p>}
              {verify.phase === "unavailable" && (
                <p className="bd-dialog-msg">Checking a file is not available yet on this server. Nothing was uploaded or stored.</p>
              )}
              {verify.phase === "error" && <p className="bd-dialog-msg err">{verify.message}</p>}
              {verify.phase === "done" && <VerifyView name={verify.name} r={verify.result} />}
            </div>
            <div className="bd-dialog-actions">
              <button type="button" className="bd-btn ghost" onClick={onClose}>
                Close
              </button>
            </div>
          </>
        )}
      </div>
    </dialog>
  );
}

function VerifyView({ name, r }: { name: string; r: VerifyResult }) {
  const clean = r.ok && !r.missing.length && !r.altered.length && !r.extra_pages_blank;
  return (
    <div className={"bd-verify-card" + (clean ? " ok" : " bad")}>
      <p className="bd-verify-head">
        {clean ? <IconFileCheck /> : <IconAlert />}
        <strong>{clean ? "Your file reads back complete." : "Your file does not match your resume exactly."}</strong>
      </p>
      <dl className="bd-verify-facts">
        <div><dt>File</dt><dd>{name} ({r.format?.toUpperCase()})</dd></div>
        <div><dt>Pages</dt><dd>{r.pages}{r.extra_pages_blank ? `, ${r.extra_pages_blank} blank` : ""}</dd></div>
        <div><dt>Missing lines</dt><dd>{r.missing.length}</dd></div>
        <div><dt>Changed lines</dt><dd>{r.altered.length}</dd></div>
        {r.scores?.ats_compatibility?.score != null && (
          <div><dt>ATS compatibility</dt><dd>{Math.round(r.scores.ats_compatibility.score)}</dd></div>
        )}
      </dl>
      {r.missing.length > 0 && (
        <>
          <h3 className="bd-sub">Not found in the file</h3>
          <ul className="bd-check-items">{r.missing.slice(0, 8).map((m, i) => <li key={i}>{m}</li>)}</ul>
        </>
      )}
      {r.altered.length > 0 && (
        <>
          <h3 className="bd-sub">Read differently</h3>
          <ul className="bd-check-items">{r.altered.slice(0, 8).map((m, i) => <li key={i}>{m}</li>)}</ul>
        </>
      )}
    </div>
  );
}
