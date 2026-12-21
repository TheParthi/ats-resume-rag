// C4: propose a personalised email to one saved contact, let the person edit it, and save it as a Phase 7 draft.
// Saving never sends: the draft then needs Approve (fingerprinted, 15 minutes) and Send (recipient typed again,
// owner's send switch) on the Referral tracker page, exactly like every other referral email.
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import Dialog from "../components/Dialog";
import { call } from "../auth/http";
import { useResume } from "../context/ResumeContext";

type Proposal = {
  to_addr: string;
  subject: string;
  body: string;
  contact_role: string;
  candidate_stage: string;
  used: { label: string; value: string; source: string }[];
  missing: string[];
  warnings: string[];
  has_gaps: boolean;
};

export default function DraftEmail({
  contactId,
  contactName,
  appKey,
  jobTitle,
  onClose,
}: {
  contactId: number;
  contactName: string;
  appKey: string | null;
  jobTitle: string | null;
  onClose: () => void;
}) {
  const { doc } = useResume();
  const [p, setP] = useState<Proposal | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [to, setTo] = useState("");
  const [subject, setSubject] = useState("");
  const [body, setBody] = useState("");
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState<number | null>(null);
  const [saveErr, setSaveErr] = useState<string | null>(null);
  const [roleText, setRoleText] = useState(jobTitle ?? "");
  const [role, setRole] = useState(jobTitle ?? "");

  useEffect(() => {
    let live = true;
    const req: Record<string, unknown> = {};
    if (doc) req.resume = doc;
    if (appKey) req.app_key = appKey;
    if (role.trim()) req.job_title = role.trim().slice(0, 200);
    call<Proposal>(`/me/contacts/${contactId}/compose`, { method: "POST", body: req }).then((r) => {
      if (!live) return;
      if (!r.ok) return setErr(r.detail);
      setP(r.data);
      setTo(r.data.to_addr);
      setSubject(r.data.subject);
      setBody(r.data.body);
    });
    return () => {
      live = false;
    };
  }, [contactId, appKey, role, doc]);

  async function save() {
    setBusy(true);
    setSaveErr(null);
    const r = await call<{ id: number }>("/me/outreach/drafts", { method: "POST", body: { to_addr: to.trim(), subject, body } });
    setBusy(false);
    if (r.ok) setSaved(r.data.id);
    else setSaveErr(r.detail);
  }

  const gaps = /\[\[[^\]]*\]\]/.test(subject + body);
  return (
    <Dialog
      open
      wide
      onClose={() => !busy && onClose()}
      dismissable={!busy}
      title={saved ? "Saved as a draft" : `Email to ${contactName}`}
      actions={
        saved ? (
          <>
            <Link className="rt-btn rc-primary rc-linkbtn" to="/referrals">
              Review and approve in Referral tracker
            </Link>
            <button type="button" className="rt-btn" onClick={onClose}>
              Close
            </button>
          </>
        ) : (
          <>
            <button type="button" className="rt-btn rc-primary" onClick={() => void save()} disabled={busy || !p}>
              {busy ? "Saving…" : "Save as draft"}
            </button>
            <button type="button" className="rt-btn" onClick={onClose} disabled={busy}>
              Cancel
            </button>
          </>
        )
      }
    >
      {saved ? (
        <p role="status">
          Nothing was sent. The draft is under <strong>Referral emails</strong> on the Referral tracker. To send it you approve it there (the
          approval lasts 15 minutes and is cancelled by any edit), then type the recipient again. Sending is switched off by the site owner
          for now.
        </p>
      ) : err ? (
        <p className="rs-error" role="alert">
          {err}
        </p>
      ) : !p ? (
        <div className="rs-skel" role="status" aria-label="Writing the draft" />
      ) : (
        <div className="rc-draft">
          {p.warnings.length > 0 && (
            <ul className="rc-cautions" aria-label="Before you write">
              {p.warnings.map((w) => (
                <li key={w}>{w}</li>
              ))}
            </ul>
          )}
          {p.missing.length > 0 && (
            <p className="rs-small">
              Missing, so not written in: {p.missing.join("; ")}.{gaps && " Fill in or delete every [[ … ]] gap; a draft with a gap can't be approved."}
            </p>
          )}
          <form
            className="rc-field rc-role"
            onSubmit={(e) => {
              e.preventDefault();
              setP(null);
              setRole(roleText);
            }}
          >
            <label htmlFor="dr-role">Role you're asking about (optional)</label>
            <div>
              <input id="dr-role" type="text" value={roleText} onChange={(e) => setRoleText(e.target.value)} maxLength={200} placeholder="e.g. Python Developer" />
              <button type="submit" className="rt-btn" disabled={roleText.trim() === role.trim()}>
                Rewrite
              </button>
            </div>
            <span className="rs-small">Rewriting replaces your edits below.</span>
          </form>
          <div className="rc-field">
            <label htmlFor="dr-to">To</label>
            <input id="dr-to" type="email" value={to} onChange={(e) => setTo(e.target.value)} maxLength={320} autoComplete="off" />
          </div>
          <div className="rc-field">
            <label htmlFor="dr-subject">Subject</label>
            <input id="dr-subject" type="text" value={subject} onChange={(e) => setSubject(e.target.value)} maxLength={300} />
          </div>
          <div className="rc-field">
            <label htmlFor="dr-body">Message</label>
            <textarea id="dr-body" rows={12} value={body} onChange={(e) => setBody(e.target.value)} maxLength={20000} />
          </div>
          <details className="rc-sources" open>
            <summary>What this email is based on ({p.used.length})</summary>
            <dl className="rt-facts">
              {p.used.map((f, i) => (
                <div key={i} className="rc-fact">
                  <dt>{f.label}</dt>
                  <dd>
                    {f.value}
                    <small>{f.source}</small>
                  </dd>
                </div>
              ))}
            </dl>
          </details>
          <p className="rs-small">
            Written from the facts above only, with fixed sentences (no AI), so nothing is made up. Edit anything before saving.
          </p>
          {saveErr && (
            <p className="rs-error" role="alert">
              {saveErr}
            </p>
          )}
        </div>
      )}
    </Dialog>
  );
}
