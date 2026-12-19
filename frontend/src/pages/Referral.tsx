import { useState } from "react";
import type { OutreachEvent } from "../referral/outreach";
import { createReferral, referralAction } from "../referral/serverApi";
import { useAuth } from "../auth/AuthContext";
import { Link } from "react-router-dom";
import { PageHeader, UploadCard, JDField } from "../components/common";
import { useResume } from "../context/ResumeContext";
import { IconCheck } from "../components/icons";
import { IconCopy, IconWarn } from "../components/report/icons";
import { IconExternal, IconClock, IconPlus } from "../components/jobs/extraIcons";
import { referralDoc, type ReferralChannel, type ReferralResult } from "../api";
import { useRevealOnRun } from "../components/report/motion";
import "../components/report/report.css";
import "./cover-letter.css";
import "./referral.css";

const CHANNELS: { id: ReferralChannel; label: string; note: string }[] = [
  { id: "email", label: "Email", note: "A short email with a subject line." },
  { id: "linkedin", label: "LinkedIn note", note: "Short enough for a LinkedIn connection note (300 characters at most)." },
];

const TIPS = [
  "Ask for the referral before you apply on the careers page. At some companies a referral only counts if it comes first.",
  "Contact two or three people, not the whole company.",
  "Send it yourself, and read it once before you do.",
  "If someone says yes, apply through the link they send you.",
];

const LINKEDIN_MAX = 300;
const ev = (type: OutreachEvent["type"], text: string): OutreachEvent => ({ at: new Date().toISOString(), type, text });

export default function Referral() {
  const { resume, doc, jd } = useResume();
  const [company, setCompany] = useState("");
  const [role, setRole] = useState("");
  const [channel, setChannel] = useState<ReferralChannel>("email");
  const [out, setOut] = useState<ReferralResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [copied, setCopied] = useState<string | null>(null);
  const [saved, setSaved] = useState<"saving" | "added" | "updated" | "failed" | null>(null);
  const [saveError, setSaveError] = useState("");
  const [saveMsg, setSaveMsg] = useState(false);
  const { user } = useAuth();
  // The message as the user edited it (copy and the counter use this, not the AI's first draft).
  const [subject, setSubject] = useState("");
  const [message, setMessage] = useState("");
  const [jobLink, setJobLink] = useState("");
  const [contactRole, setContactRole] = useState("");
  // Events before the job is tracked; after that they go straight onto the tracked job.
  const [pending, setPending] = useState<OutreachEvent[]>([]);
  // The account record this page's message belongs to, once added (and for which company + role).
  const [tracked, setTracked] = useState<{ id: number; key: string } | null>(null);
  const jobKey = `${company.trim().toLowerCase()}|${role.trim().toLowerCase()}`;
  const trackedId = tracked && tracked.key === jobKey ? tracked.id : null;

  /** Page events: kept here until the job is added, then sent to the account (never marks it as sent). */
  function record(e: OutreachEvent) {
    if (trackedId !== null && (e.type === "copied" || e.type === "regenerated")) {
      void referralAction(trackedId, { action: e.type });
      return;
    }
    setPending((p) => [...p, e].slice(-50));
  }
  const [jump, setJump] = useState(0);
  const paperRef = useRevealOnRun(jump);

  async function generate() {
    if (!resume) return;
    if (!company.trim()) {
      setError("Add the company name first.");
      return;
    }
    setError(null);
    setBusy(true);
    const again = !!out;
    try {
      const r = await referralDoc(doc, jd, company.trim(), role.trim(), channel);
      setOut(r);
      setSubject(r.subject ?? "");
      setMessage(r.message);
      const e = ev(again ? "regenerated" : "generated", `${again ? "Message written again" : "Message written"} (${r.channel === "email" ? "email" : "LinkedIn note"}).`);
      if (trackedId !== null && again) {
        record(e);
      } else {
        // A new job (or the company/role changed): start a fresh set of page events and a fresh "Add" button.
        setSaved(null);
        setSaveError("");
        setPending((p) => (again && trackedId === null && !tracked ? [...p, e] : [e]));
      }
      setJump((n) => n + 1);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  async function copy(key: string, text: string) {
    try {
      await navigator.clipboard.writeText(text);
      record(ev("copied", key === "msg" ? "Message copied." : `Day-${key.slice(1)} follow-up text copied.`));
      setCopied(key);
      setTimeout(() => setCopied((k) => (k === key ? null : k)), 1500);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }

  const full = subject.trim() ? `Subject: ${subject.trim()}\n\n${message}` : message;
  const chars = message.length;
  const tooLong = out?.channel === "linkedin" && chars > LINKEDIN_MAX;

  async function addToTracker() {
    if (!out || saved === "saving") return;
    setSaved("saving");
    setSaveError("");
    const link = /^https?:\/\//i.test(jobLink.trim()) ? jobLink.trim() : "";
    const pageEvents = pending
      .filter((e) => e.type === "generated" || e.type === "regenerated" || e.type === "copied")
      .map((e) => ({ type: e.type as "generated" | "regenerated" | "copied", at: e.at }));
    const r = await createReferral({
      company: company.trim(),
      title: role.trim(),
      job_url: link,
      channel: out.channel,
      contact_role: contactRole,
      events: pageEvents,
      ...(saveMsg && message.trim() ? { message: { subject: out.channel === "email" ? subject.trim() : "", body: message } } : {}),
    });
    if (r.ok) {
      setSaved(r.data.existing ? "updated" : "added");
      setTracked({ id: r.data.id, key: jobKey });
      setPending([]);
    } else {
      setSaved("failed");
      setSaveError(
        r.status === 401
          ? "Your session ended. Sign in again, then add it. Your message is still here."
          : r.status === 0
            ? "Couldn't reach the server. Nothing was saved. Try again."
            : r.detail,
      );
    }
  }

  return (
    <div className="cl rf">
      <PageHeader
        title="Referral Request"
        subtitle="Ask someone who works there to refer you. Landed writes the message and shows who to look for; you send it yourself."
      />

      {!resume ? (
        <div className="cl-desk cl-start rp-start">
          <div className="cl-controls">
            <p className="rp-start-lead">Upload a resume to write a referral request.</p>
            <p className="rp-start-note">
              The message is written only from what your resume shows. We don’t keep the file.
            </p>
            <UploadCard />
            <Tips />
          </div>
          <div className="cl-paper">
            <div className="cl-sheet cl-blank">
              <div className="cl-blank-text">
                <p>Your referral request will be written here.</p>
                <span>Upload a resume first.</span>
              </div>
            </div>
          </div>
        </div>
      ) : (
        <div className="cl-desk">
          <div className="cl-controls">
            <div className="rf-fields">
              <div className="field">
                <label htmlFor="rf-company">Company</label>
                <input id="rf-company" type="text" placeholder="e.g. Zoho" autoComplete="organization" maxLength={120}
                  aria-invalid={!!error && !company.trim()} value={company} onChange={(e) => setCompany(e.target.value)} />
              </div>
              <div className="field">
                <label htmlFor="rf-role">Role <span className="optional">optional</span></label>
                <input id="rf-role" type="text" placeholder="e.g. Java Backend Developer" maxLength={120}
                  value={role} onChange={(e) => setRole(e.target.value)} />
              </div>
              <div className="field">
                <label htmlFor="rf-link">Job link <span className="optional">optional</span></label>
                <input id="rf-link" type="url" inputMode="url" placeholder="https://…" maxLength={500}
                  aria-describedby="rf-link-note" value={jobLink} onChange={(e) => setJobLink(e.target.value)} />
                <p id="rf-link-note" className="rf-field-note">Saved with the job in your tracker. Not sent to the AI.</p>
              </div>
            </div>

            <JDField optional />

            <fieldset className="cl-tones">
              <legend>Send it as</legend>
              <p className="cl-tones-hint">Pick where you’ll send it from.</p>
              {CHANNELS.map((c) => (
                <label key={c.id} className={"cl-tone" + (channel === c.id ? " on" : "")}>
                  <input type="radio" name="channel" value={c.id} checked={channel === c.id} onChange={() => setChannel(c.id)} />
                  <span className="cl-tone-dot" aria-hidden="true" />
                  <span className="cl-tone-text">
                    <strong>{c.label}</strong>
                    <span>{c.note}</span>
                  </span>
                </label>
              ))}
            </fieldset>

            {error && (
              <div className="banner error" role="alert">
                <IconWarn width={17} height={17} />
                <span>
                  {error} <span className="rp-err-note">Nothing you entered was lost.</span>
                </span>
              </div>
            )}

            <button className="btn btn-primary" onClick={generate} disabled={busy}>
              {busy ? "Writing…" : out ? "Write again" : "Write referral request"}
            </button>
            <Tips />
          </div>

          <section className="cl-paper rp-target rf-paper" aria-labelledby="rf-title" ref={paperRef} tabIndex={-1}>
            <header className="cl-bar">
              <h2 id="rf-title">
                Your message
                {out && out.channel === "linkedin" && (
                  <span className={"cl-count" + (tooLong ? " off" : "")} aria-live="polite">
                    {chars} of {LINKEDIN_MAX} characters{tooLong ? ". Shorten it before sending" : ""}
                  </span>
                )}
              </h2>
              {out && (
                <div className="cl-actions">
                  <button type="button" className="btn cl-act" onClick={() => copy("msg", full)} disabled={!message.trim()}>
                    {copied === "msg" ? <IconCheck width={16} height={16} /> : <IconCopy width={16} height={16} />}
                    {copied === "msg" ? "Copied!" : "Copy"}
                  </button>
                </div>
              )}
            </header>
            <span className="cl-sr" role="status">{copied ? "Copied to the clipboard." : ""}</span>

            {out && out.check.length > 0 && (
              <aside className="cl-check" aria-label="Check before sending">
                <IconWarn width={18} height={18} />
                <div>
                  <strong>Check before sending.</strong> Your resume doesn't show these. Edit or remove them:
                  <ul>
                    {out.check.map((c) => (
                      <li key={c}>{c}</li>
                    ))}
                  </ul>
                </div>
              </aside>
            )}

            {out ? (
              <>
                <article className="rf-sheet">
                  {out.channel === "email" && (
                    <label className="rf-subject">
                      <span>Subject</span>
                      <input type="text" value={subject} maxLength={200} onChange={(e) => setSubject(e.target.value)} />
                    </label>
                  )}
                  <label className="rf-edit">
                    <span className="cl-sr">Message (you can edit it)</span>
                    <textarea value={message} onChange={(e) => setMessage(e.target.value)}
                      rows={out.channel === "linkedin" ? 6 : 12} aria-invalid={tooLong || !message.trim()} />
                  </label>
                  <p className="rf-edit-note">
                    {message.trim() ? "Edit it here if you like. Copy uses what you see." : "The message is empty. Write something or write it again."}
                  </p>
                </article>

                <section className="rf-block" aria-labelledby="rf-who">
                  <h3 id="rf-who">Who to contact at {company.trim()}</h3>
                  <p className="rf-note">
                    These are roles, not people: Landed doesn't look anyone up. Open a search, pick two or three people, and send the
                    message yourself.
                  </p>
                  <div className="field rf-pick">
                    <label htmlFor="rf-contact">Who will you send it to? <span className="optional">optional</span></label>
                    <select id="rf-contact" value={contactRole} onChange={(e) => setContactRole(e.target.value)}>
                      <option value="">Not decided yet</option>
                      {out.contacts.map((c) => (
                        <option key={c.role} value={c.role}>{c.role}</option>
                      ))}
                    </select>
                  </div>
                  <ul className="rf-contacts">
                    {out.contacts.map((c) => (
                      <li key={c.role}>
                        <div>
                          <strong>{c.role}</strong>
                          <span>{c.why}</span>
                        </div>
                        <div className="rf-links">
                          <a href={c.search.linkedin} target="_blank" rel="noopener noreferrer" className="btn cl-act">
                            LinkedIn <IconExternal width={14} height={14} />
                          </a>
                          <a href={c.search.google} target="_blank" rel="noopener noreferrer" className="btn cl-act">
                            Google <IconExternal width={14} height={14} />
                          </a>
                        </div>
                      </li>
                    ))}
                  </ul>
                </section>

                <section className="rf-block" aria-labelledby="rf-follow">
                  <h3 id="rf-follow">If there’s no reply</h3>
                  <ul className="rf-follows">
                    {out.follow_ups.map((f) => (
                      <li key={f.day}>
                        <p className="rf-day"><IconClock width={14} height={14} /> Day {f.day}</p>
                        <p className="rf-follow-text">{f.message}</p>
                        <button type="button" className="btn cl-act" onClick={() => copy(`f${f.day}`, f.message)}>
                          {copied === `f${f.day}` ? <IconCheck width={16} height={16} /> : <IconCopy width={16} height={16} />}
                          {copied === `f${f.day}` ? "Copied!" : "Copy"}
                        </button>
                      </li>
                    ))}
                  </ul>
                  <div className="rf-save">
                    {saved !== "added" && saved !== "updated" && user && (
                      <label className="rf-savemsg">
                        <input type="checkbox" checked={saveMsg} onChange={(e) => setSaveMsg(e.target.checked)} />
                        Also save this message in my tracker <span className="optional">optional</span>
                      </label>
                    )}
                    <button type="button" className="btn btn-primary"
                      disabled={!user || saved === "saving" || saved === "added" || saved === "updated"}
                      onClick={() => void addToTracker()}>
                      {saved === "added" || saved === "updated" ? <IconCheck width={16} height={16} /> : <IconPlus width={16} height={16} />}
                      {saved === "saving" ? "Adding…" : saved === "added" ? "Added to your tracker" : saved === "updated" ? "Added to the job already tracked" : saved === "failed" ? "Try again" : "Add to Job Tracker"}
                    </button>
                    <p role="status" className="rf-note">
                      {saved === "added" || saved === "updated" ? (
                        <>
                          {saved === "updated" ? "This company and role were already tracked, so no second job was made. " : ""}
                          Next: send the message yourself, then press “Mark as sent” on the job in the tracker. The day-3 and
                          day-7 follow-ups count from that day. <Link to="/tracker">Open the tracker</Link>
                        </>
                      ) : saved === "failed" ? (
                        <span className="rf-save-err">{saveError}</span>
                      ) : !user ? (
                        "Sign in to save referral jobs to your account."
                      ) : (
                        "Adding it doesn’t mark it as sent. It’s saved to your account, so it shows on any device you sign in to. The message itself is saved only if you tick the box."
                      )}
                    </p>
                  </div>
                </section>
              </>
            ) : busy ? (
              <div className="cl-sheet cl-writing rf-wait">
                <p className="cl-writing-label" role="status">Writing your referral request…</p>
              </div>
            ) : (
              <div className="cl-sheet cl-blank rf-wait">
                <div className="cl-blank-text">
                  <p>Your referral request will be written here.</p>
                  <span>Add the company, pick email or LinkedIn, then write it.</span>
                </div>
              </div>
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
      <h3>How referrals work best</h3>
      <ul>
        {TIPS.map((t) => (
          <li key={t}>{t}</li>
        ))}
      </ul>
    </div>
  );
}
