import { useState } from "react";
import { IconCheck } from "../components/icons";
import { IconClock } from "../components/jobs/extraIcons";
import {
  OUTREACH_LABEL,
  OUTREACH_STATUSES,
  SETTLED,
  fmtDate,
  followUpDates,
  lastActivity,
  lastGenerated,
  localDate,
  nextAction,
  nextFollowUp,
  shownStatus,
  type Outreach,
  type OutreachAction,
  type OutreachStatus,
  type ReferralStats,
} from "./outreach";
import "./outreach.css";

const when = (iso?: string | null) =>
  iso ? new Date(iso).toLocaleString(undefined, { day: "numeric", month: "short", year: "numeric", hour: "numeric", minute: "2-digit" }) : "—";
const day = (iso?: string | null) => (iso ? fmtDate(localDate(new Date(iso))) : "—");

/**
 * The referral part of one tracked job: where the outreach stands, the next step, the buttons to record what
 * the user did, and the history. Collapsed by default so the board stays scannable.
 */
export interface ServerExtras {
  notes: string;
  onNotes: (notes: string) => void;
  message: { subject: string; body: string } | null;
  onDeleteMessage: () => void;
  historyTotal: number;
  // Phase 3.6. Each returns true only after the server confirmed the change.
  job: { company: string; title: string; url: string };
  onSaveJob: (job: { company: string; title: string; url: string }) => Promise<boolean>;
  onSaveMessage: (subject: string, body: string) => Promise<boolean>;
  onCorrectSent: (date: string) => Promise<boolean>;
  onLoadOlder: () => Promise<void>;
  canLoadOlder: boolean;
  sentDate?: string;
  tz?: string;
  deleteAfter: string;
}

export function OutreachPanel({
  outreach: o,
  label,
  onAction,
  busy = false,
  error = null,
  where = "browser",
  server,
}: {
  outreach: Outreach;
  label: string;
  onAction: (a: OutreachAction) => void;
  /** a save is in flight (or the browser is offline): buttons wait so a double click can't send twice */
  busy?: boolean;
  error?: string | null;
  /** "account" = saved on the server; "browser" = the old browser-only copy */
  where?: "account" | "browser";
  server?: ServerExtras;
}) {
  const [notes, setNotes] = useState(server?.notes ?? "");
  const [copiedMsg, setCopiedMsg] = useState(false);
  const [editJob, setEditJob] = useState<{ company: string; title: string; url: string } | null>(null);
  const [editMsg, setEditMsg] = useState<{ subject: string; body: string } | null>(null);
  const [fixDate, setFixDate] = useState<string | null>(null);
  const [loadingOlder, setLoadingOlder] = useState(false);
  const f = nextFollowUp(o);
  const dates = followUpDates(o);
  const settled = SETTLED.includes(o.status);
  const [role, setRole] = useState(o.contactRole);
  const tone = f?.overdue ? " is-overdue" : f?.due ? " is-due" : "";

  const btn = (text: string, a: OutreachAction, primary = false) => (
    <button type="button" className={"ro-btn" + (primary ? " ro-primary" : "")} disabled={busy} onClick={() => onAction(a)}>
      {text}
    </button>
  );

  return (
    <details className={"ro" + tone}>
      <summary aria-label={`Referral outreach for ${label}: ${shownStatus(o)}`}>
        <span className="ro-badge">Referral</span>
        <span className="ro-state">
          {f?.due && <IconClock width={13} height={13} />}
          {shownStatus(o)}
        </span>
        {where === "browser" && <span className="ro-local">This browser only</span>}
      </summary>

      <div className="ro-body" aria-busy={busy}>
        {error && (
          <p className="ro-error" role="alert">{error}</p>
        )}
        <p className="ro-next">
          <strong>Next:</strong> {nextAction(o)}
        </p>

        <div className="ro-actions">
          {(o.status === "prepared" || o.status === "not_contacted") && btn("I sent it: mark as sent", { kind: "sent" }, true)}
          {f && btn(`Day-${f.day} follow-up done`, { kind: "followup_done", day: f.day }, f.due)}
          {(o.status === "sent" || o.status === "followup_done") && btn("Record a reply", { kind: "reply" })}
          {(o.status === "sent" || o.status === "followup_done") && btn("No response", { kind: "outcome", status: "no_response" })}
          {o.status === "replied" && btn("Referral offered", { kind: "outcome", status: "offered" }, true)}
          {o.status === "replied" && btn("Referral declined", { kind: "outcome", status: "declined" })}
          {o.status !== "applied" && o.status !== "closed" && btn("Application submitted", { kind: "outcome", status: "applied" }, o.status === "offered")}
          {o.status !== "closed" && btn("Close", { kind: "outcome", status: "closed" })}
        </div>

        <dl className="ro-facts">
          <div><dt>Channel</dt><dd>{o.channel === "email" ? "Email" : "LinkedIn"}</dd></div>
          <div><dt>Message generated</dt><dd>{when(lastGenerated(o))}</dd></div>
          <div>
            <dt>Sent (you confirmed)</dt>
            <dd>
              {o.sentAt ? (server?.sentDate ? fmtDate(server.sentDate) : when(o.sentAt)) : "Not yet"}
              {server && o.sentAt && fixDate === null && (
                <button type="button" className="ro-link" disabled={busy} onClick={() => setFixDate(server.sentDate ?? localDate(new Date(o.sentAt!)))}>
                  Change date
                </button>
              )}
            </dd>
          </div>
          {server && fixDate !== null && (
            <form className="ro-form" onSubmit={async (e) => {
              e.preventDefault();
              if (await server.onCorrectSent(fixDate)) setFixDate(null);
            }}>
              <label>
                <span>The day you actually sent it</span>
                <input type="date" required value={fixDate} max={localDate(new Date())} disabled={busy} onChange={(e) => setFixDate(e.target.value)} />
              </label>
              <p className="ro-fine">The change is added to the history; the original date stays there too. Follow-ups move with it.</p>
              <div className="ro-actions">
                <button type="submit" className="ro-btn ro-primary" disabled={busy}>Save date</button>
                <button type="button" className="ro-btn" onClick={() => setFixDate(null)}>Cancel</button>
              </div>
            </form>
          )}
          {dates.map((d) => (
            <div key={d.day}>
              <dt>Day-{d.day} follow-up</dt>
              <dd>
                {fmtDate(d.date)}
                {d.doneAt ? (
                  <span className="ro-done"><IconCheck width={12} height={12} /> done {day(d.doneAt)}</span>
                ) : f?.day === d.day && f.overdue ? (
                  <span className="ro-late">overdue</span>
                ) : null}
              </dd>
            </div>
          ))}
          {!o.sentAt && (
            <div><dt>Follow-ups</dt><dd>Start when you mark it as sent</dd></div>
          )}
          <div><dt>Outcome</dt><dd>{settled ? OUTREACH_LABEL[o.status] : "None yet"}</dd></div>
          <div><dt>Last activity</dt><dd>{when(lastActivity(o))}</dd></div>
          {server?.tz && o.sentAt && <div><dt>Follow-up calendar</dt><dd>{server.tz.replace(/_/g, " ")}</dd></div>}
          {server && <div><dt>Kept until</dt><dd>{day(server.deleteAfter)}</dd></div>}
        </dl>

        <div className="ro-edit">
          <label>
            <span>Contact role</span>
            <input
              type="text"
              maxLength={80}
              placeholder="e.g. Engineering Manager"
              value={role}
              onChange={(e) => setRole(e.target.value)}
              disabled={busy}
              onBlur={() => onAction({ kind: "contact", role })}
            />
          </label>
          <label>
            <span>Status</span>
            <select
              value={o.status}
              disabled={busy}
              onChange={(e) => onAction({ kind: "set_status", status: e.target.value as OutreachStatus })}
            >
              {OUTREACH_STATUSES.map((s) => (
                <option key={s} value={s}>{OUTREACH_LABEL[s]}</option>
              ))}
            </select>
          </label>
        </div>

        {server && (editJob === null ? (
          <div className="ro-actions ro-tight">
            <button type="button" className="ro-btn" disabled={busy} onClick={() => setEditJob({ ...server.job })}>
              Edit company, role or link
            </button>
          </div>
        ) : (
          <form className="ro-form" onSubmit={async (e) => {
            e.preventDefault();
            if (await server.onSaveJob(editJob)) setEditJob(null);
          }}>
            <label><span>Company</span>
              <input type="text" required maxLength={120} value={editJob.company} disabled={busy}
                onChange={(e) => setEditJob({ ...editJob, company: e.target.value })} /></label>
            <label><span>Role</span>
              <input type="text" maxLength={120} value={editJob.title} disabled={busy}
                onChange={(e) => setEditJob({ ...editJob, title: e.target.value })} /></label>
            <label><span>Job link</span>
              <input type="url" maxLength={500} placeholder="https://…" value={editJob.url} disabled={busy}
                onChange={(e) => setEditJob({ ...editJob, url: e.target.value })} /></label>
            <div className="ro-actions">
              <button type="submit" className="ro-btn ro-primary" disabled={busy || !editJob.company.trim()}>Save</button>
              <button type="button" className="ro-btn" onClick={() => setEditJob(null)}>Cancel</button>
            </div>
          </form>
        ))}

        {server && (
          <div className="ro-edit">
            <label>
              <span>Notes (only you can see these)</span>
              <textarea rows={2} maxLength={2000} value={notes} disabled={busy}
                onChange={(e) => setNotes(e.target.value)}
                onBlur={() => notes !== server.notes && server.onNotes(notes)} />
            </label>
          </div>
        )}

        {server?.message && (
          <div className="ro-msg">
            <span>Saved message</span>
            {editMsg === null ? (
              <>
                {server.message.subject && <strong>{server.message.subject}</strong>}
                <p>{server.message.body}</p>
              </>
            ) : (
              <form className="ro-form" onSubmit={async (e) => {
                e.preventDefault();
                if (await server.onSaveMessage(editMsg.subject, editMsg.body)) setEditMsg(null);
              }}>
                {o.channel === "email" && (
                  <label><span>Subject</span>
                    <input type="text" maxLength={200} value={editMsg.subject} disabled={busy}
                      onChange={(e) => setEditMsg({ ...editMsg, subject: e.target.value })} /></label>
                )}
                <label><span>Message</span>
                  <textarea rows={6} maxLength={5000} required value={editMsg.body} disabled={busy}
                    onChange={(e) => setEditMsg({ ...editMsg, body: e.target.value })} /></label>
                {o.channel === "linkedin" && (
                  <p className={"ro-fine" + (editMsg.body.length > 300 ? " ro-late" : "")}>{editMsg.body.length} of 300 characters</p>
                )}
                <div className="ro-actions">
                  <button type="submit" className="ro-btn ro-primary" disabled={busy || !editMsg.body.trim()}>Save message</button>
                  <button type="button" className="ro-btn" onClick={() => setEditMsg(null)}>Cancel</button>
                </div>
              </form>
            )}
            {editMsg === null && <div className="ro-actions">
              <button type="button" className="ro-btn" disabled={busy} onClick={async () => {
                const m = server.message!;
                try {
                  await navigator.clipboard.writeText(m.subject ? `Subject: ${m.subject}\n\n${m.body}` : m.body);
                  setCopiedMsg(true);
                  setTimeout(() => setCopiedMsg(false), 1500);
                  onAction({ kind: "event", type: "copied", text: "Message copied." });
                } catch {
                  /* clipboard blocked: nothing recorded */
                }
              }}>{copiedMsg ? "Copied!" : "Copy"}</button>
              <button type="button" className="ro-btn" disabled={busy} onClick={() => setEditMsg({ ...server.message! })}>Edit</button>
              <button type="button" className="ro-btn" disabled={busy} onClick={server.onDeleteMessage}>Remove saved message</button>
            </div>}
          </div>
        )}

        <details className="ro-history">
          <summary>History ({server ? server.historyTotal : o.history.length})</summary>
          {o.history.length === 0 ? (
            <p className="ro-empty">Nothing recorded yet.</p>
          ) : (
            <ol>
              {[...o.history].reverse().map((e, i) => (
                <li key={`${e.at}-${i}`}>
                  <time dateTime={e.at}>{when(e.at)}</time>
                  <span>{e.text}</span>
                </li>
              ))}
            </ol>
          )}
          {server?.canLoadOlder && (
            <button type="button" className="ro-btn" disabled={loadingOlder} onClick={async () => {
              setLoadingOlder(true);
              await server.onLoadOlder();
              setLoadingOlder(false);
            }}>{loadingOlder ? "Loading…" : "Show older entries"}</button>
          )}
        </details>
        <p className="ro-fine">
          Landed can’t see your email or LinkedIn. Sent, replies and referrals are only what you record here.
          {where === "account"
            ? " Saved to your account, so it shows on any device you sign in to."
            : " Saved only in this browser."}
          {server && server.historyTotal > o.history.length ? ` Showing ${o.history.length} of ${server.historyTotal} history entries.` : ""}
          {server ? " Deleted automatically one year after it was created; editing doesn’t change that." : ""}
        </p>
      </div>
    </details>
  );
}

/** Counts over every referral job in this browser's tracker. */
export function ReferralActivity({ stats: s }: { stats: ReferralStats }) {
  const items: [string, number, string][] = [
    ["Messages prepared", s.generated, "Referral jobs in your tracker"],
    ["Marked as sent", s.sent, "Only what you confirmed"],
    ["Follow-ups pending", s.pending, "Sent, next follow-up not due yet or due today"],
    ["Overdue", s.overdue, "A follow-up date has passed"],
    ["Responses", s.responses, "Replies you recorded"],
    ["Referrals received", s.offered, "Offers you recorded"],
    ["Applications submitted", s.applied, "After a referral request"],
  ];
  return (
    <section className="ro-activity" aria-labelledby="ro-activity-title">
      <h2 id="ro-activity-title">Referral activity</h2>
      <dl>
        {items.map(([k, v, hint]) => (
          <div key={k} className={k === "Overdue" && v > 0 ? "is-overdue" : ""} title={hint}>
            <dt>{k}</dt>
            <dd>{v}</dd>
          </div>
        ))}
      </dl>
      <p>Counted from the referral jobs saved in this browser. Nothing is read from your email or LinkedIn.</p>
    </section>
  );
}
