// Referral Intelligence (Phase 6): referral conversations Landed found in the Gmail mail it already stored.
// Reading is read-only towards Gmail. Referral emails (Phase 7, Outreach.tsx) go out only after your approval and Send.
import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { PageHeader } from "../components/common";
import Pager from "../components/Pager";
import { call } from "../auth/http";
import { date } from "../auth/format";
import OutboxSection from "./Outreach";
import "./responses.css";
import "./referral-tracker.css";

type Status =
  | "draft"
  | "request_sent"
  | "awaiting_response"
  | "response_received"
  | "resume_requested"
  | "referral_promised"
  | "referral_submitted"
  | "declined"
  | "followup_needed";

type Event = { message_id: number | null; at: number; kind: string; label: string; from_you: boolean; subject: string; evidence: string };
type Conv = {
  id: number;
  thread_id: string;
  status: Status;
  status_label: string;
  status_from_emails: Status;
  overridden: boolean;
  company: string | null;
  job_title: string | null;
  req_id: string | null;
  job_url: string | null;
  contact: { email: string; name: string | null; company: string | null; role: string | null } | null;
  started_at: number;
  last_activity_at: number;
  last_response_at: number | null;
  needs_review: boolean;
  review_reason: string | null;
  application: { key: string; company: string | null; job_title: string | null; stage_label: string } | null;
  events: Event[];
};
type Summary = Record<Status, number> & { contacts: number; conversations: number; companies: number; requests_sent: number; review: number };
type Page = { items: Conv[]; total: number; summary: Summary; counts: Summary; statuses: Record<Status, string>; followup_days: number };

const PER_PAGE = 20;
const day = (ts: number) => date(new Date(ts * 1000).toISOString());
const TONE: Record<Status, string> = {
  draft: "plain",
  request_sent: "plain",
  awaiting_response: "plain",
  response_received: "plain",
  resume_requested: "warn",
  referral_promised: "good",
  referral_submitted: "good",
  declined: "bad",
  followup_needed: "warn",
};
// The order the counts are shown in: the path a referral normally takes.
const ORDER: Status[] = [
  "awaiting_response",
  "followup_needed",
  "resume_requested",
  "referral_promised",
  "referral_submitted",
  "declined",
  "response_received",
  "request_sent",
];

export default function ReferralTracker() {
  const [status, setStatus] = useState<Status | "">("");
  const [review, setReview] = useState(false);
  const [text, setText] = useState("");
  const [query, setQuery] = useState("");
  const [page, setPage] = useState(1);
  const [version, setVersion] = useState(0);
  const [data, setData] = useState<Page | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [open, setOpen] = useState<number | null>(null);
  const [days, setDays] = useState("");
  const [note, setNote] = useState<string | null>(null);
  const [focus, setFocus] = useState<number | null>(null);
  const [outboxVersion, setOutboxVersion] = useState(0);
  const top = useRef<HTMLElement | null>(null);

  useEffect(() => {
    const t = window.setTimeout(() => {
      setQuery(text.trim());
      setPage(1);
    }, 300);
    return () => window.clearTimeout(t);
  }, [text]);

  useEffect(() => {
    let live = true;
    const q =
      `?limit=${PER_PAGE}&offset=${(page - 1) * PER_PAGE}${status ? `&status=${status}` : ""}` +
      `${review ? "&review=true" : ""}${query ? `&q=${encodeURIComponent(query)}` : ""}`;
    call<Page>(`/me/inbox/referrals${q}`).then((r) => {
      if (!live) return;
      if (r.ok) {
        setData(r.data);
        setDays((d) => d || String(r.data.followup_days));
        setErr(null);
      } else setErr(r.status === 401 ? "Please sign in to see your referral conversations." : r.detail);
    });
    return () => {
      live = false;
    };
  }, [status, review, query, page, version]);

  async function patch(id: number, body: { status?: Status | null; reviewed?: boolean }) {
    const r = await call(`/me/inbox/referrals/${id}`, { method: "PATCH", body });
    setNote(r.ok ? "Saved." : r.detail);
    if (r.ok) setVersion((v) => v + 1);
  }

  async function draftFollowup(id: number) {
    const r = await call<{ id: number }>(`/me/outreach/drafts/from-conversation/${id}`, { method: "POST" });
    setNote(r.ok ? "Follow-up drafted. Review it under Referral emails above." : r.detail);
    if (r.ok) {
      setFocus(r.data.id);
      setOutboxVersion((v) => v + 1);
      document.getElementById("ob-title")?.scrollIntoView({ behavior: "smooth", block: "start" });
    }
  }

  async function saveDays() {
    const n = Number(days);
    if (!Number.isInteger(n) || n < 1 || n > 60) {
      setNote("Choose a whole number of days from 1 to 60.");
      return;
    }
    const r = await call("/me/inbox/referrals/prefs", { method: "PUT", body: { followup_days: n } });
    setNote(r.ok ? `Follow-up reminder set to ${n} day${n === 1 ? "" : "s"} without a reply.` : r.detail);
    if (r.ok) setVersion((v) => v + 1);
  }

  const s = data?.summary;
  const n = data?.counts;
  const pages = data ? Math.max(1, Math.ceil(data.total / PER_PAGE)) : 1;
  // Company-wise grouping of the current page (the list itself is newest activity first).
  const groups: [string, Conv[]][] = [];
  for (const c of data?.items ?? []) {
    const k = c.company ?? "Company not identified";
    const g = groups.find(([name]) => name === k);
    if (g) g[1].push(c);
    else groups.push([k, [c]]);
  }

  return (
    <div className="rs-page rt-page">
      <PageHeader
        title="Referral tracker"
        subtitle="Referral conversations found in the Gmail you connected, and referral emails you write here. Nothing is sent without your approval."
      />

      {err && (
        <p className="rs-error" role="alert">
          {err}
        </p>
      )}
      {!data && !err && <div className="rs-skel" role="status" aria-label="Loading referral conversations" />}

      {data && s && n && (
        <>
          <section className="rt-stats" aria-label="Referral summary">
            <div className="rt-stat">
              <strong>{s.contacts}</strong>
              <span>Contacts</span>
            </div>
            <div className="rt-stat">
              <strong>{s.requests_sent}</strong>
              <span>Requests sent</span>
            </div>
            <div className="rt-stat">
              <strong>{s.companies}</strong>
              <span>Companies</span>
            </div>
            <div className="rt-stat">
              <strong>{s.review}</strong>
              <span>Need your check</span>
            </div>
          </section>

          <div className="rs-search">
            <label htmlFor="rt-search">Search contact, company or job title</label>
            <input
              id="rt-search"
              type="search"
              value={text}
              onChange={(e) => setText(e.target.value)}
              placeholder="e.g. Priya, Acme, backend"
              autoComplete="off"
              maxLength={80}
            />
          </div>

          <div className="rs-chips" role="group" aria-label="Filter by referral status">
            <button
              type="button"
              className={"rs-chip" + (status === "" ? " on" : "")}
              aria-pressed={status === ""}
              onClick={() => {
                setStatus("");
                setPage(1);
              }}
            >
              All <span>{n.conversations}</span>
            </button>
            {ORDER.map((k) => (
              <button
                key={k}
                type="button"
                className={"rs-chip" + (status === k ? " on" : "")}
                aria-pressed={status === k}
                onClick={() => {
                  setStatus(k);
                  setPage(1);
                  setOpen(null);
                }}
              >
                {data.statuses[k]} <span>{n[k]}</span>
              </button>
            ))}
            <button
              type="button"
              className={"rs-chip rs-chip-review" + (review ? " on" : "")}
              aria-pressed={review}
              onClick={() => {
                setReview(!review);
                setPage(1);
                setOpen(null);
              }}
            >
              Needs your check <span>{n.review}</span>
            </button>
          </div>

          <form
            className="rt-days"
            onSubmit={(e) => {
              e.preventDefault();
              void saveDays();
            }}
          >
            <label htmlFor="rt-days">Remind me to follow up after</label>
            <input id="rt-days" type="number" min={1} max={60} inputMode="numeric" value={days} onChange={(e) => setDays(e.target.value)} />
            <span>days without a reply</span>
            <button type="submit" className="rt-btn">
              Save
            </button>
          </form>
          {note && (
            <p className="rs-small" role="status">
              {note}
            </p>
          )}

          <OutboxSection focus={focus} version={outboxVersion} />

          <section className="rs-list rt-list" aria-label="Referral conversations" ref={top}>
            <p className="rs-small rs-showing" role="status">
              Showing {data.total} conversation{data.total === 1 ? "" : "s"}
              {status ? ` · ${data.statuses[status]}` : ""}
              {review ? " · needing your check" : ""}
              {query ? ` matching “${query}”` : ""}.
            </p>

            {data.items.length === 0 ? (
              <div className="rs-empty rt-empty">
                {query || status || review ? (
                  <p>Nothing matches these filters.</p>
                ) : (
                  <>
                    <p>
                      <strong>No referral conversations found yet.</strong>
                    </p>
                    <p>
                      Landed looks for emails where you asked someone to refer you, and their replies, among the emails it has stored from
                      your Gmail. Emails Landed set aside as unrelated are not kept, so older referral emails may not be here.
                    </p>
                    <p>
                      New referral emails are picked up the next time you press <Link to="/responses">Sync now</Link> on Job replies.
                    </p>
                  </>
                )}
              </div>
            ) : (
              groups.map(([company, convs]) => (
                <div key={company} className="rt-group">
                  <h2 className={"rt-company" + (company === "Company not identified" ? " rs-unknown" : "")}>
                    {company} <span>{convs.length}</span>
                  </h2>
                  <ul>
                    {convs.map((c) => {
                      const isOpen = open === c.id;
                      const who = c.contact ? (c.contact.name ?? c.contact.email) : "Contact not identified";
                      return (
                        <li key={c.id}>
                          <button type="button" className={"rs-row" + (isOpen ? " on" : "")} aria-expanded={isOpen} onClick={() => setOpen(isOpen ? null : c.id)}>
                            <span className="rs-row-top">
                              <strong className={c.contact?.name ? undefined : "rs-unknown"}>{who}</strong>
                              <time>{day(c.last_activity_at)}</time>
                            </span>
                            {c.job_title && <span className="rs-row-sub">{c.job_title}</span>}
                            <span className="rs-row-meta">
                              <span className={`rs-tag rs-tag-${TONE[c.status]}`}>{c.status_label}</span>
                              <span>Started {day(c.started_at)}</span>
                              <span>{c.last_response_at ? `Last reply ${day(c.last_response_at)}` : "No reply yet"}</span>
                              {c.needs_review && <span className="rs-tag rs-tag-warn">Needs your check</span>}
                            </span>
                          </button>
                          {isOpen && <Detail c={c} statuses={data.statuses} onPatch={patch} onFollowup={draftFollowup} />}
                        </li>
                      );
                    })}
                  </ul>
                </div>
              ))
            )}
            <Pager page={page} pages={pages} onChange={setPage} top={top} label="Referral pages" />
          </section>
        </>
      )}
    </div>
  );
}

function Detail({
  c,
  statuses,
  onPatch,
  onFollowup,
}: {
  c: Conv;
  statuses: Record<Status, string>;
  onPatch: (id: number, b: { status?: Status | null; reviewed?: boolean }) => void;
  onFollowup: (id: number) => void;
}) {
  const [pick, setPick] = useState<Status | "">(c.overridden ? c.status : "");
  const unknown = <span className="rs-unknown">Not in the emails</span>;
  return (
    <div className="rt-detail">
      {c.needs_review && c.review_reason && <p className="rs-review-note">{c.review_reason}</p>}
      <dl className="rt-facts">
        <dt>Contact</dt>
        <dd>{c.contact?.name ?? unknown}</dd>
        <dt>Email</dt>
        <dd>{c.contact?.email ?? unknown}</dd>
        <dt>Their role</dt>
        <dd>{c.contact?.role ?? unknown}</dd>
        <dt>Company</dt>
        <dd>{c.company ?? unknown}</dd>
        <dt>Job</dt>
        <dd>{c.job_title ?? unknown}</dd>
        <dt>Job ID</dt>
        <dd>{c.req_id ?? unknown}</dd>
        <dt>Job link</dt>
        <dd>
          {c.job_url ? (
            <a href={c.job_url} target="_blank" rel="noreferrer noopener">
              Open the job posting
            </a>
          ) : (
            unknown
          )}
        </dd>
        <dt>Application</dt>
        <dd>
          {c.application ? (
            <Link to="/responses">
              {c.application.company} · {c.application.job_title} ({c.application.stage_label})
            </Link>
          ) : (
            <span className="rs-unknown">No matching application found</span>
          )}
        </dd>
        <dt>Status</dt>
        <dd>
          {c.status_label}
          {c.overridden ? ` (set by you; the emails say “${statuses[c.status_from_emails]}”)` : " (from the emails)"}
        </dd>
        <dt>Source</dt>
        <dd>
          <a href={`https://mail.google.com/mail/u/0/#all/${c.thread_id}`} target="_blank" rel="noreferrer noopener">
            Open this conversation in Gmail
          </a>
        </dd>
      </dl>

      <div className="rt-actions">
        <label htmlFor={`rt-set-${c.id}`}>Correct the status</label>
        <select id={`rt-set-${c.id}`} value={pick} onChange={(e) => setPick(e.target.value as Status | "")}>
          <option value="">Use what the emails say</option>
          {(Object.keys(statuses) as Status[]).map((k) => (
            <option key={k} value={k}>
              {statuses[k]}
            </option>
          ))}
        </select>
        <button type="button" className="rt-btn" onClick={() => onPatch(c.id, { status: pick || null })}>
          Save status
        </button>
        {c.needs_review && (
          <button type="button" className="rt-btn" onClick={() => onPatch(c.id, { reviewed: true })}>
            Mark as checked
          </button>
        )}
        <button type="button" className="rt-btn" onClick={() => onFollowup(c.id)}>
          Draft a follow-up email
        </button>
      </div>

      <ol className="rs-timeline" aria-label={`Emails with ${c.contact?.name ?? c.contact?.email ?? "this contact"}`}>
        {c.events.map((e) => (
          <li key={`${e.at}-${e.kind}-${e.message_id}`}>
            <div className="rs-tl rt-tl">
              <time>{day(e.at)}</time>
              <span className="rs-tl-what">{e.label}</span>
              <span className="rs-tl-sub">{e.subject || "(no subject)"}</span>
              {e.evidence && <q className="rt-evidence">{e.evidence}</q>}
            </div>
          </li>
        ))}
      </ol>
    </div>
  );
}
