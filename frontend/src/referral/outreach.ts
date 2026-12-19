/**
 * Referral outreach tracking (Step A): a MANUAL record kept in this browser, next to the Job Tracker.
 *
 * Landed never sees whether a message was sent, read or answered. "Generated" and "copied" are things Landed
 * did or saw in the page; "sent", "replied", "referral offered" and so on are only ever what the user confirms.
 * Nothing here is inferred from a generated message, copied text or an opened search link.
 *
 * Pure functions only (no React, no DOM) so the rules can be checked with plain Node.
 */

export type OutreachStatus =
  | "not_contacted"
  | "prepared"
  | "sent"
  | "followup_done"
  | "replied"
  | "offered"
  | "declined"
  | "no_response"
  | "applied"
  | "closed";

export const OUTREACH_STATUSES: OutreachStatus[] = [
  "not_contacted",
  "prepared",
  "sent",
  "followup_done",
  "replied",
  "offered",
  "declined",
  "no_response",
  "applied",
  "closed",
];

export const OUTREACH_LABEL: Record<OutreachStatus, string> = {
  not_contacted: "Not contacted",
  prepared: "Message prepared",
  sent: "Sent (you confirmed)",
  followup_done: "Follow-up completed",
  replied: "Replied",
  offered: "Referral offered",
  declined: "Referral declined",
  no_response: "No response",
  applied: "Application submitted",
  closed: "Closed",
};

/** Waiting on the other person: follow-ups apply only in these states. */
const AWAITING: OutreachStatus[] = ["sent", "followup_done"];
/** The conversation has an outcome; no more reminders. */
export const SETTLED: OutreachStatus[] = ["replied", "offered", "declined", "no_response", "applied", "closed"];

export type OutreachEventType =
  | "generated"
  | "regenerated"
  | "copied"
  | "added"
  | "sent"
  | "followup_due"
  | "followup_done"
  | "replied"
  | "offered"
  | "declined"
  | "no_response"
  | "applied"
  | "closed"
  | "status"
  | "contact"
  | "job_status"
  // stored on the server (Phase 3.5)
  | "created"
  | "attached"
  | "imported"
  | "sent_corrected"
  | "contact_changed"
  | "notes_edited"
  | "message_saved"
  | "message_edited"
  | "message_deleted"
  | "job_edited";

export interface OutreachEvent {
  /** ISO time */
  at: string;
  type: OutreachEventType;
  text: string;
}

export interface Outreach {
  status: OutreachStatus;
  channel: "email" | "linkedin";
  /** e.g. "Engineering Manager": only what the user picked or typed */
  contactRole: string;
  /** first time a message was generated for this job (ISO) */
  generatedAt: string;
  /** when the user said they sent it (ISO) */
  sentAt?: string;
  followUp3DoneAt?: string;
  followUp7DoneAt?: string;
  history: OutreachEvent[];
  /** Phase 3.6: the sender's calendar date of the send (YYYY-MM-DD) and their time zone, fixed at send time.
   *  When present, follow-ups are counted on that calendar, whatever device or zone is viewing. */
  sentDate?: string;
  tz?: string;
}

export const FOLLOW_UP_STEPS = [3, 7] as const;
const DAY = 86_400_000;
const HISTORY_MAX = 200;

/** Local calendar date YYYY-MM-DD (reminders follow the user's own calendar days, not UTC). */
export function localDate(d: Date): string {
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return `${y}-${m}-${day}`;
}

/** The local calendar date N days after the day of `iso` (time of day ignored, DST-safe). */
export function addDays(iso: string, n: number): string {
  const d = new Date(iso);
  return localDate(new Date(d.getFullYear(), d.getMonth(), d.getDate() + n));
}

/** YYYY-MM-DD plus n calendar days (pure date maths: no clock, no zone, no daylight-saving effect). */
export function addDaysToDate(ymd: string, n: number): string {
  const [y, m, d] = ymd.split("-").map(Number);
  const t = new Date(Date.UTC(y, m - 1, d + n));
  return t.toISOString().slice(0, 10);
}

/** Today's date on a given zone's calendar; falls back to this device's calendar if the zone is unknown. */
export function dateIn(tz: string | undefined, now: Date = new Date()): string {
  if (!tz) return localDate(now);
  try {
    return new Intl.DateTimeFormat("en-CA", { timeZone: tz, year: "numeric", month: "2-digit", day: "2-digit" }).format(now);
  } catch {
    return localDate(now);
  }
}

/** This device's IANA zone (sent with "Mark as sent" so follow-ups use the sender's calendar). */
export function deviceZone(): string {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || "Asia/Kolkata";
  } catch {
    return "Asia/Kolkata";
  }
}

export function followUpDates(o: Outreach): { day: number; date: string; doneAt?: string }[] {
  if (!o.sentAt) return [];
  const base = o.sentDate;
  return [
    { day: 3, date: base ? addDaysToDate(base, 3) : addDays(o.sentAt, 3), doneAt: o.followUp3DoneAt },
    { day: 7, date: base ? addDaysToDate(base, 7) : addDays(o.sentAt, 7), doneAt: o.followUp7DoneAt },
  ];
}

export interface FollowUpState {
  day: 3 | 7;
  date: string;
  /** today is on or after the follow-up date */
  due: boolean;
  /** the follow-up date has passed */
  overdue: boolean;
}

/** The next follow-up still to do, or null (not sent yet, both done, or the outreach is settled). */
export function nextFollowUp(o: Outreach, now: Date = new Date()): FollowUpState | null {
  if (!o.sentAt || !AWAITING.includes(o.status)) return null;
  const today = o.sentDate ? dateIn(o.tz, now) : localDate(now);
  for (const f of followUpDates(o)) {
    if (!f.doneAt) {
      return { day: f.day as 3 | 7, date: f.date, due: today >= f.date, overdue: today > f.date };
    }
  }
  return null;
}

/** What the tracker shows as the status: "Follow-up due" is derived from the dates, never stored. */
export function shownStatus(o: Outreach, now: Date = new Date()): string {
  const f = nextFollowUp(o, now);
  if (f?.overdue) return `Follow-up overdue (day ${f.day})`;
  if (f?.due) return `Follow-up due (day ${f.day})`;
  return OUTREACH_LABEL[o.status];
}

export function fmtDate(yyyyMmDd: string): string {
  const [y, m, d] = yyyyMmDd.split("-").map(Number);
  return new Date(y, m - 1, d).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
}

export function nextAction(o: Outreach, now: Date = new Date()): string {
  const f = nextFollowUp(o, now);
  switch (o.status) {
    case "not_contacted":
    case "prepared":
      return "Send the message yourself, then press “Mark as sent”.";
    case "sent":
    case "followup_done":
      if (f?.overdue) return `Day-${f.day} follow-up was due ${fmtDate(f.date)}. Send it, then mark it done.`;
      if (f?.due) return `Send the day-${f.day} follow-up today, then mark it done.`;
      if (f) return `Day-${f.day} follow-up on ${fmtDate(f.date)}.`;
      return "Both follow-ups done. Record a reply, or mark “No response”.";
    case "replied":
      return "Record the outcome: referral offered or declined.";
    case "offered":
      return "Apply through the link they send you, then mark “Application submitted”.";
    case "declined":
    case "no_response":
      return "Try another contact, or close this outreach.";
    case "applied":
      return "Track the application on the board.";
    case "closed":
      return "Nothing to do.";
  }
}

function push(o: Outreach, type: OutreachEventType, text: string, now: Date): Outreach {
  const history = [...o.history, { at: now.toISOString(), type, text }].slice(-HISTORY_MAX);
  return { ...o, history };
}

export function newOutreach(channel: "email" | "linkedin", contactRole: string, now: Date = new Date()): Outreach {
  return { status: "prepared", channel, contactRole, generatedAt: now.toISOString(), history: [] };
}

export function lastActivity(o: Outreach): string | null {
  return o.history.length ? o.history[o.history.length - 1].at : null;
}

export function lastGenerated(o: Outreach): string {
  for (let i = o.history.length - 1; i >= 0; i--) {
    const e = o.history[i];
    if (e.type === "generated" || e.type === "regenerated") return e.at;
  }
  return o.generatedAt;
}

export type OutreachAction =
  | { kind: "event"; type: "generated" | "regenerated" | "copied" | "added"; text: string }
  | { kind: "sent" }
  | { kind: "followup_done"; day: 3 | 7 }
  | { kind: "reply" }
  | { kind: "outcome"; status: "offered" | "declined" | "no_response" | "applied" | "closed" }
  | { kind: "set_status"; status: OutreachStatus }
  | { kind: "contact"; role: string }
  | { kind: "job_status"; from: string; to: string }
  | { kind: "reminders" };

/**
 * Apply one user action. Returns the SAME object when nothing changes (a repeated click, a reminder already
 * recorded), so callers can skip saving and duplicate history entries can't happen.
 */
export function apply(o: Outreach, a: OutreachAction, now: Date = new Date()): Outreach {
  switch (a.kind) {
    case "event":
      return push(o, a.type, a.text, now);
    case "sent": {
      if (o.sentAt) return o;
      const sent = { ...o, status: "sent" as const, sentAt: now.toISOString() };
      return push(sent, "sent", `You marked the ${o.channel === "email" ? "email" : "LinkedIn note"} as sent.`, now);
    }
    case "followup_done": {
      if (!o.sentAt) return o;
      const key = a.day === 3 ? "followUp3DoneAt" : "followUp7DoneAt";
      if (o[key]) return o;
      const next = { ...o, [key]: now.toISOString(), status: SETTLED.includes(o.status) ? o.status : ("followup_done" as const) };
      return push(next, "followup_done", `You marked the day-${a.day} follow-up as done.`, now);
    }
    case "reply":
      if (o.status === "replied") return o;
      return push({ ...o, status: "replied" }, "replied", "You recorded a reply.", now);
    case "outcome": {
      if (o.status === a.status) return o;
      const text: Record<typeof a.status, string> = {
        offered: "You recorded that a referral was offered.",
        declined: "You recorded that the referral was declined.",
        no_response: "You marked this outreach as having no response.",
        applied: "You marked the application as submitted.",
        closed: "You closed this outreach.",
      };
      return push({ ...o, status: a.status }, a.status, text[a.status], now);
    }
    case "set_status": {
      if (o.status === a.status) return o;
      let next: Outreach = { ...o, status: a.status };
      // "Sent" always needs a sent date; choosing it here is the user's own confirmation.
      if ((a.status === "sent" || a.status === "followup_done") && !o.sentAt) next = { ...next, sentAt: now.toISOString() };
      return push(next, "status", `Status changed from “${OUTREACH_LABEL[o.status]}” to “${OUTREACH_LABEL[a.status]}”.`, now);
    }
    case "contact": {
      const role = a.role.trim().slice(0, 80);
      if (role === o.contactRole) return o;
      return push({ ...o, contactRole: role }, "contact", role ? `Contact role set to “${role}”.` : "Contact role cleared.", now);
    }
    case "job_status":
      if (a.from === a.to) return o;
      return push(o, "job_status", `Job moved from “${a.from}” to “${a.to}” on the board.`, now);
    case "reminders": {
      // Record "reminder due" once per follow-up step, the first time it is seen due.
      const f = nextFollowUp(o, now);
      if (!f?.due) return o;
      const already = o.history.some((e) => e.type === "followup_due" && e.text.includes(`day-${f.day} `));
      if (already) return o;
      return push(o, "followup_due", `The day-${f.day} follow-up is due (${fmtDate(f.date)}).`, now);
    }
  }
}

/** Read whatever is stored, tolerating old or partial records (never throws). */
export function normalize(raw: unknown, legacy?: { askedAt?: unknown; channel?: unknown }): Outreach | undefined {
  if (raw && typeof raw === "object") {
    const r = raw as Partial<Outreach>;
    if (typeof r.status === "string" && OUTREACH_STATUSES.includes(r.status as OutreachStatus)) {
      return {
        status: r.status as OutreachStatus,
        channel: r.channel === "linkedin" ? "linkedin" : "email",
        contactRole: typeof r.contactRole === "string" ? r.contactRole : "",
        generatedAt: typeof r.generatedAt === "string" ? r.generatedAt : new Date().toISOString(),
        sentAt: typeof r.sentAt === "string" ? r.sentAt : undefined,
        followUp3DoneAt: typeof r.followUp3DoneAt === "string" ? r.followUp3DoneAt : undefined,
        followUp7DoneAt: typeof r.followUp7DoneAt === "string" ? r.followUp7DoneAt : undefined,
        history: Array.isArray(r.history)
          ? r.history.filter((e) => e && typeof e.at === "string" && typeof e.type === "string" && typeof e.text === "string")
          : [],
      };
    }
  }
  // The first Step A build stored only {askedAt, channel}: that was a generated message, not a sent one.
  if (legacy && typeof legacy.askedAt === "string") {
    const o = newOutreach(legacy.channel === "linkedin" ? "linkedin" : "email", "", new Date(legacy.askedAt));
    return { ...o, history: [{ at: legacy.askedAt, type: "generated", text: "Referral message generated." }] };
  }
  return undefined;
}

export interface ReferralStats {
  generated: number;
  sent: number;
  pending: number;
  overdue: number;
  responses: number;
  offered: number;
  applied: number;
}

/** Counts from the stored records only. */
export function stats(items: Outreach[], now: Date = new Date()): ReferralStats {
  const s: ReferralStats = { generated: 0, sent: 0, pending: 0, overdue: 0, responses: 0, offered: 0, applied: 0 };
  for (const o of items) {
    s.generated += 1;
    if (o.sentAt) s.sent += 1;
    const f = nextFollowUp(o, now);
    if (f) {
      if (f.overdue) s.overdue += 1;
      else s.pending += 1;
    }
    if (o.history.some((e) => e.type === "replied") || ["replied", "offered", "declined"].includes(o.status)) s.responses += 1;
    if (o.history.some((e) => e.type === "offered") || o.status === "offered") s.offered += 1;
    if (o.history.some((e) => e.type === "applied") || o.status === "applied") s.applied += 1;
  }
  return s;
}

/** For tests and labels: whole local days between two ISO times. */
export function daysBetween(fromIso: string, to: Date): number {
  const a = new Date(fromIso);
  const start = new Date(a.getFullYear(), a.getMonth(), a.getDate()).getTime();
  const end = new Date(to.getFullYear(), to.getMonth(), to.getDate()).getTime();
  return Math.round((end - start) / DAY);
}
