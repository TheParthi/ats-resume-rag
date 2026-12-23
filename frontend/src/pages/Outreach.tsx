// Referral Outreach (Phase 7): referral emails Landed prepares and YOU send.
// Draft -> you review and edit -> Approve (covers exactly this To, Subject and Body for a few minutes) ->
// Send, after typing the recipient's address again. Any edit cancels the approval. The server enforces every step.
import { useEffect, useState } from "react";
import Dialog from "../components/Dialog";
import { call } from "../auth/http";
import { API_BASE } from "../config";
import { date } from "../auth/format";

export type Draft = {
  id: number;
  kind: "request" | "followup";
  conversation_id: number | null;
  thread_id: string | null;
  to_addr: string;
  subject: string;
  body: string;
  status: "draft" | "approved" | "sending" | "sent" | "failed" | "unknown";
  problems: string[];
  approved_hash: string | null;
  approval_expires_at: number | null;
  approval_expired: boolean;
  sent_at: number | null;
  error: string | null;
  attachment: { name: string; size: number } | null;
  updated_at: number;
};
type Outbox = { items: Draft[]; send_enabled: boolean; daily_cap: number; used_today: number; approval_minutes: number };

const LABEL: Record<Draft["status"], string> = {
  draft: "Draft",
  approved: "Approved, ready to send",
  sending: "Sending",
  sent: "Sent",
  failed: "Not sent",
  unknown: "Result unknown",
};
const TONE: Record<Draft["status"], string> = { draft: "plain", approved: "good", sending: "plain", sent: "good", failed: "bad", unknown: "warn" };
const clock = (ts: number) => new Date(ts * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });

export default function OutboxSection({ focus, version }: { focus: number | null; version: number }) {
  const [data, setData] = useState<Outbox | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [open, setOpen] = useState<number | null>(null);
  const [tick, setTick] = useState(0);

  const [seenFocus, setSeenFocus] = useState(focus);
  if (focus !== seenFocus) {
    setSeenFocus(focus);
    if (focus) setOpen(focus);
  }

  useEffect(() => {
    let live = true;
    call<Outbox>("/me/outreach").then((r) => {
      if (!live) return;
      if (r.ok) {
        setData(r.data);
        setErr(null);
      } else setErr(r.detail);
    });
    return () => {
      live = false;
    };
  }, [version, tick]);

  const reload = () => setTick((t) => t + 1);

  async function create() {
    const r = await call<Draft>("/me/outreach/drafts", { method: "POST", body: { to_addr: "", subject: "", body: "" } });
    if (r.ok) {
      setOpen(r.data.id);
      reload();
    } else setErr(r.detail);
  }

  return (
    <section className="ob" aria-labelledby="ob-title">
      <div className="ob-head">
        <h2 id="ob-title">Referral emails</h2>
        <button type="button" className="rt-btn" onClick={() => void create()}>
          New referral email
        </button>
      </div>
      {data && (
        <p className={"ob-switch" + (data.send_enabled ? "" : " off")} role="status">
          {data.send_enabled
            ? `Sending is on. You've sent ${data.used_today} of ${data.daily_cap} referral emails in the last 24 hours. Every email still needs your approval.`
            : "Sending is switched off by the administrator. You can write and approve emails; nothing is sent until sending is switched on."}
        </p>
      )}
      {err && (
        <p className="rs-error" role="alert">
          {err}
        </p>
      )}
      {data && data.items.length === 0 && <p className="rs-small">No referral emails yet. Write one, or draft a follow-up from a conversation below.</p>}
      {data && data.items.length > 0 && (
        <ul className="ob-list">
          {data.items.map((d) => (
            <li key={d.id}>
              <button type="button" className={"rs-row" + (open === d.id ? " on" : "")} aria-expanded={open === d.id} onClick={() => setOpen(open === d.id ? null : d.id)}>
                <span className="rs-row-top">
                  <strong className={d.to_addr ? undefined : "rs-unknown"}>{d.to_addr || "No recipient yet"}</strong>
                  <time>{d.sent_at ? `Sent ${date(new Date(d.sent_at * 1000).toISOString())}` : date(new Date(d.updated_at * 1000).toISOString())}</time>
                </span>
                <span className="rs-row-sub">{d.subject || "(no subject)"}</span>
                <span className="rs-row-meta">
                  <span className={`rs-tag rs-tag-${TONE[d.status]}`}>{LABEL[d.status]}</span>
                  <span>{d.kind === "followup" ? "Follow-up in the same conversation" : "New email"}</span>
                </span>
              </button>
              {open === d.id && <Editor d={d} box={data} onChanged={reload} />}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function Editor({ d, box, onChanged }: { d: Draft; box: Outbox; onChanged: () => void }) {
  const [to, setTo] = useState(d.to_addr);
  const [subject, setSubject] = useState(d.subject);
  const [body, setBody] = useState(d.body);
  const [note, setNote] = useState<string | null>(d.approval_expired ? "Your approval expired. Review the email and approve it again." : null);
  const [busy, setBusy] = useState(false);
  const [confirm, setConfirm] = useState(false);
  const [typed, setTyped] = useState("");
  const [cooldown, setCooldown] = useState(false);
  const [override, setOverride] = useState(false);
  const [sendErr, setSendErr] = useState<string | null>(null);
  const [linkKind, setLinkKind] = useState("LinkedIn");
  const [linkUrl, setLinkUrl] = useState("");
  const linkOk = /^(https?:\/\/)?[\w-]+(\.[\w-]+)+(\/\S*)?$/i.test(linkUrl.trim());

  // Put "LinkedIn: https://…" on its own line just above the sign-off (or at the end). Then Save changes.
  function addLink() {
    if (!linkOk) return;
    const url = /^https?:\/\//i.test(linkUrl.trim()) ? linkUrl.trim() : `https://${linkUrl.trim()}`;
    const line = `${linkKind}: ${url}`;
    const at = body.search(/\n\n(Best regards|Regards|Thanks|Thank you|Sincerely),?\n/i);
    setBody(at >= 0 ? `${body.slice(0, at)}\n\n${line}${body.slice(at)}` : `${body.trimEnd()}\n\n${line}`);
    setLinkUrl("");
  }

  const [seen, setSeen] = useState(d.updated_at);
  if (d.updated_at !== seen) {
    setSeen(d.updated_at);
    setTo(d.to_addr);
    setSubject(d.subject);
    setBody(d.body);
  }

  const editable = d.status === "draft" || d.status === "approved" || d.status === "failed";
  const dirty = to !== d.to_addr || subject !== d.subject || body !== d.body;

  async function run(path: string, payload?: unknown, ok?: string, method?: string) {
    setBusy(true);
    const r = await call<Draft>(`/me/outreach/drafts/${d.id}${path}`, { method: method ?? (path ? "POST" : "PATCH"), body: payload });
    setBusy(false);
    setNote(r.ok ? (ok ?? null) : r.detail);
    if (r.ok) onChanged();
    return r;
  }

  // One PDF or Word file, sent with the email. Changing it cancels an approval (the server checks too).
  async function attachFile(f: File) {
    setBusy(true);
    const fd = new FormData();
    fd.append("file", f);
    try {
      const r = await fetch(`${API_BASE}/me/outreach/drafts/${d.id}/attachment`, { method: "POST", body: fd, credentials: "include" });
      const j = await r.json().catch(() => ({}));
      setNote(r.ok ? `Attached ${f.name}.` : typeof j.detail === "string" ? j.detail : "The file couldn't be attached.");
      if (r.ok) onChanged();
    } catch {
      setNote("The file couldn't be uploaded. Check your connection and try again.");
    }
    setBusy(false);
  }

  async function send() {
    setBusy(true);
    setSendErr(null);
    const r = await call<Draft>(`/me/outreach/drafts/${d.id}/send`, {
      method: "POST",
      body: { approved_hash: d.approved_hash, confirm_to: typed, override_cooldown: override },
    });
    setBusy(false);
    if (r.ok) {
      setConfirm(false);
      setNote(r.data.status === "sent" ? "Sent from your Gmail." : r.data.status === "failed" ? r.data.error : "Gmail didn't confirm. Check your Sent folder.");
      onChanged();
      return;
    }
    if (r.code === "cooldown") setCooldown(true);
    setSendErr(r.detail);
    if (r.code !== "cooldown" && r.code !== "confirm_to") onChanged();
  }

  // Sending on: approving IS the decision to send. One press approves this exact email and sends it from Gmail.
  // The server still checks the daily limit, the repeat-contact wait and the approval fingerprint.
  async function approveAndSend() {
    setBusy(true);
    setSendErr(null);
    const a = await call<Draft>(`/me/outreach/drafts/${d.id}/approve`, { method: "POST" });
    if (!a.ok || !a.data.approved_hash) {
      setBusy(false);
      setNote(a.ok ? "Approved, but it couldn't be sent yet." : a.detail);
      onChanged();
      return;
    }
    const r = await call<Draft>(`/me/outreach/drafts/${d.id}/send`, {
      method: "POST",
      body: { approved_hash: a.data.approved_hash, confirm_to: a.data.to_addr, override_cooldown: false },
    });
    setBusy(false);
    if (r.ok) setNote(r.data.status === "sent" ? "Sent from your Gmail." : r.data.status === "failed" ? r.data.error : "Gmail didn't confirm. Check your Sent folder.");
    else setNote(`Approved but not sent: ${r.detail}${r.code === "cooldown" ? " Use Send… to send anyway." : ""}`);
    onChanged();
  }

  if (d.status === "sent") {
    return (
      <div className="rt-detail ob-edit">
        <p className="rs-small">
          Sent to {d.to_addr}
          {d.sent_at ? ` on ${date(new Date(d.sent_at * 1000).toISOString())} at ${clock(d.sent_at)}` : ""}. It can't be changed.
        </p>
        <pre className="ob-body">{d.body}</pre>
      </div>
    );
  }

  if (d.status === "unknown" || d.status === "sending") {
    return (
      <div className="rt-detail ob-edit">
        <p className="rs-review-note">
          Landed didn't get a clear answer from Gmail, so this email may or may not have gone. It will not be sent again automatically. Check your Gmail Sent
          folder, then tell Landed what you see.
        </p>
        <div className="rt-actions">
          <button type="button" className="rt-btn" disabled={busy} onClick={() => void run("/resolve", { sent: true }, "Marked as sent.")}>
            It's in my Sent folder
          </button>
          <button type="button" className="rt-btn" disabled={busy} onClick={() => void run("/resolve", { sent: false }, "Back to a draft. Approve it again to send.")}>
            It wasn't sent
          </button>
        </div>
        {note && <p className="rs-small" role="status">{note}</p>}
      </div>
    );
  }

  return (
    <div className="rt-detail ob-edit">
      {d.status === "failed" && d.error && <p className="rs-error">{d.error} Nothing was sent. You can fix it and approve again.</p>}
      <div className="ob-field">
        <label htmlFor={`ob-to-${d.id}`}>To</label>
        <input id={`ob-to-${d.id}`} type="email" value={to} onChange={(e) => setTo(e.target.value)} disabled={!editable} autoComplete="off" maxLength={320} />
      </div>
      <div className="ob-field">
        <label htmlFor={`ob-sub-${d.id}`}>Subject</label>
        <input id={`ob-sub-${d.id}`} type="text" value={subject} onChange={(e) => setSubject(e.target.value)} disabled={!editable} maxLength={300} />
      </div>
      <div className="ob-field">
        <label htmlFor={`ob-body-${d.id}`}>Message</label>
        <textarea id={`ob-body-${d.id}`} rows={9} value={body} onChange={(e) => setBody(e.target.value)} disabled={!editable} maxLength={20000} />
      </div>
      {d.kind === "followup" && <p className="rs-small">Sent as a reply in the same Gmail conversation.</p>}
      <div className="ob-field">
        <span className="ob-label">Attachment</span>
        {d.attachment ? (
          <p className="rs-small">
            <strong>{d.attachment.name}</strong> ({Math.max(1, Math.round(d.attachment.size / 1024))} KB){" "}
            {editable && (
              <button type="button" className="rt-btn ob-quiet" disabled={busy} onClick={() => void run("/attachment", undefined, "Attachment removed.", "DELETE")}>
                Remove
              </button>
            )}
          </p>
        ) : (
          editable && (
            <label className="rt-btn ob-attach">
              Attach résumé or document
              <input
                type="file"
                accept=".pdf,.docx,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document"
                className="ob-file"
                disabled={busy}
                onChange={(e) => {
                  const f = e.target.files?.[0];
                  e.target.value = "";
                  if (f) void attachFile(f);
                }}
              />
            </label>
          )
        )}
        <p className="rs-small">PDF or Word, up to 4 MB.</p>
      </div>
      {editable && (
        <div className="ob-field">
          <span className="ob-label">Add a link</span>
          <div className="ob-linkrow">
            <label className="ob-sr" htmlFor={`ob-lk-${d.id}`}>Link type</label>
            <select id={`ob-lk-${d.id}`} value={linkKind} onChange={(e) => setLinkKind(e.target.value)}>
              {["LinkedIn", "GitHub", "Portfolio", "Resume (Drive)", "Project", "Other"].map((k) => (
                <option key={k}>{k}</option>
              ))}
            </select>
            <label className="ob-sr" htmlFor={`ob-lu-${d.id}`}>Link address</label>
            <input
              id={`ob-lu-${d.id}`}
              type="url"
              inputMode="url"
              placeholder="linkedin.com/in/your-name"
              value={linkUrl}
              onChange={(e) => setLinkUrl(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter") {
                  e.preventDefault();
                  addLink();
                }
              }}
            />
            <button type="button" className="rt-btn" disabled={!linkOk || busy} onClick={addLink}>
              Add to message
            </button>
          </div>
          <p className="rs-small">It goes on its own line above “Best regards”. Then press Save changes.</p>
        </div>
      )}

      {!dirty && d.problems.length > 0 && (
        <ul className="ob-problems" role="alert" aria-label="Fix before approving">
          {d.problems.map((p) => (
            <li key={p}>{p}</li>
          ))}
        </ul>
      )}
      {d.status === "approved" && d.approval_expires_at && !dirty && (
        <p className="ob-approved" role="status">
          Approved. The approval covers exactly this email and lasts until {clock(d.approval_expires_at)}. Changing anything cancels it.
        </p>
      )}

      <div className="rt-actions">
        {dirty && (
          <button
            type="button"
            className="rt-btn"
            disabled={busy}
            onClick={() => void run("", { to_addr: to, subject, body }, d.status === "approved" ? "Saved. Your approval was cancelled because the email changed." : "Saved.")}
          >
            Save changes
          </button>
        )}
        {!dirty && d.status !== "approved" && (
          <button type="button" className="rt-btn" disabled={busy || d.problems.length > 0} onClick={() => void (box.send_enabled ? approveAndSend() : run("/approve", undefined, "Approved."))}>
            {box.send_enabled ? `Approve & send to ${d.to_addr}` : "Approve this email"}
          </button>
        )}
        {!dirty && d.status === "approved" && (
          <button
            type="button"
            className="rt-btn ob-send"
            disabled={busy}
            onClick={() => {
              setTyped("");
              setSendErr(null);
              setCooldown(false);
              setOverride(false);
              setConfirm(true);
            }}
          >
            Send…
          </button>
        )}
        <button type="button" className="rt-btn ob-quiet" disabled={busy} onClick={() => void run("/discard", undefined, "Discarded.")}>
          Discard
        </button>
      </div>
      {note && <p className="rs-small" role="status">{note}</p>}

      <Dialog
        open={confirm}
        onClose={() => !busy && setConfirm(false)}
        dismissable={!busy}
        title="Send this email from your Gmail?"
        actions={
          <>
            <button type="button" className="btn" onClick={() => setConfirm(false)} disabled={busy}>
              Cancel
            </button>
            <button
              type="button"
              className="btn btn-primary"
              disabled={busy || typed.trim().toLowerCase() !== d.to_addr.trim().toLowerCase() || (cooldown && !override)}
              onClick={() => void send()}
            >
              {busy ? "Sending…" : "Send now"}
            </button>
          </>
        }
      >
        <dl className="rt-facts">
          <dt>To</dt>
          <dd>
            <strong>{d.to_addr}</strong>
          </dd>
          <dt>Subject</dt>
          <dd>{d.subject}</dd>
        </dl>
        {!box.send_enabled && <p className="rs-review-note">Sending is switched off by the administrator, so Landed will refuse to send. Nothing will go out.</p>}
        <div className="ob-field">
          <label htmlFor={`ob-confirm-${d.id}`}>Type the recipient's address to confirm</label>
          <input id={`ob-confirm-${d.id}`} type="email" value={typed} onChange={(e) => setTyped(e.target.value)} autoComplete="off" spellCheck={false} />
        </div>
        {cooldown && (
          <label className="ob-check">
            <input type="checkbox" checked={override} onChange={(e) => setOverride(e.target.checked)} /> I know I emailed this person recently. Send anyway.
          </label>
        )}
        {sendErr && (
          <p className="ad-dlg-error rs-error" role="alert">
            {sendErr}
          </p>
        )}
      </Dialog>
    </div>
  );
}
