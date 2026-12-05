import { useState } from "react";
import { useResume } from "../context/ResumeContext";
import { CONTACT_FIELDS, contactValue, type ContactField } from "../resumeModel";
import { IconX } from "./report/icons";

const LABEL: Record<ContactField, string> = { name: "Name", email: "Email", phone: "Phone", location: "Location" };

/** The visitor's saved resumes: switch, check what was read, correct it, delete. */
export default function MyResumes() {
  const { resumes, activeId, doc, storageOk, selectResume, removeResume, deleteAllData, correct } = useResume();
  const [editing, setEditing] = useState<ContactField | null>(null);
  const [draft, setDraft] = useState("");
  const [msg, setMsg] = useState<string | null>(null);
  const [confirmAll, setConfirmAll] = useState(false);
  const [confirmOne, setConfirmOne] = useState<string | null>(null);

  if (!doc && resumes.length === 0) return null;

  async function save() {
    if (!editing) return;
    const problem = await correct(editing, draft);
    setMsg(problem);
    if (!problem) setEditing(null);
  }

  return (
    <section className="card my-resumes" aria-label="My resumes">
      <div className="mr-head">
        <h2>My resumes</h2>
        {!storageOk && <span className="mr-note">Your browser blocks storage, so this resume is kept only until you close the page.</span>}
      </div>

      {resumes.length > 1 && (
        <ul className="mr-list">
          {resumes.map((r) => (
            <li key={r.id} className={r.id === activeId ? "on" : ""}>
              <button type="button" className="mr-pick" onClick={() => selectResume(r.id)} aria-pressed={r.id === activeId}>
                {r.label}
                <span>{new Date(r.savedAt).toLocaleDateString("en-IN")}</span>
              </button>
              {confirmOne === r.id ? (
                <button type="button" className="mr-del sure" onClick={() => { removeResume(r.id); setConfirmOne(null); }}>Delete?</button>
              ) : (
                <button type="button" className="mr-del" aria-label={`Delete ${r.label}`} onClick={() => setConfirmOne(r.id)}><IconX width={16} height={16} /></button>
              )}
            </li>
          ))}
        </ul>
      )}

      {doc && (
        <>
          <p className="meta">What we read from <strong>{doc.source.filename || "your resume"}</strong>. Correct anything that's wrong — your corrections are kept separately and the original stays as it was.</p>
          {doc.warnings.filter((w) => w.code === "read_from_picture" || w.code === "unclear_scan").map((w) => (
            <p key={w.code} className="mr-note">{w.message}</p>
          ))}
          <dl className="mr-fields">
            {CONTACT_FIELDS.map((f) => {
              const { value, corrected } = contactValue(doc, f);
              return (
                <div key={f} className="mr-field">
                  <dt>{LABEL[f]}</dt>
                  {editing === f ? (
                    <dd>
                      <input value={draft} onChange={(e) => setDraft(e.target.value)} aria-label={LABEL[f]} maxLength={300} autoFocus
                        onKeyDown={(e) => { if (e.key === "Enter") save(); if (e.key === "Escape") setEditing(null); }} />
                      <button type="button" className="btn btn-primary" onClick={save}>Save</button>
                      <button type="button" className="btn" onClick={() => setEditing(null)}>Cancel</button>
                    </dd>
                  ) : (
                    <dd>
                      <span className="mr-val">{value || <em>Not found</em>}</span>
                      {corrected && <span className="mr-tag">corrected</span>}
                      {!corrected && value && doc.source.method === "ocr" && <span className="mr-tag mr-check">please check</span>}
                      <button type="button" className="mr-edit" onClick={() => { setEditing(f); setDraft(value); setMsg(null); }}>Edit</button>
                    </dd>
                  )}
                </div>
              );
            })}
          </dl>
          {msg && <p className="banner error">{msg}</p>}
          <p className="meta">Corrections change what Landed shows and uses in letters. Scores still check what an ATS would read in your file.</p>
        </>
      )}

      <div className="mr-foot">
        <span className="meta">Saved only in this browser, never on our server. They won't appear on another device.</span>
        {confirmAll ? (
          <span className="mr-sure">
            This deletes every resume, your job tracker and saved searches from this browser.
            <button type="button" className="btn mr-danger" onClick={() => { deleteAllData(); setConfirmAll(false); }}>Delete everything</button>
            <button type="button" className="btn" onClick={() => setConfirmAll(false)}>Cancel</button>
          </span>
        ) : (
          <button type="button" className="btn" onClick={() => setConfirmAll(true)}>Delete my data</button>
        )}
      </div>
    </section>
  );
}
