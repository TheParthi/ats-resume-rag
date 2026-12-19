/**
 * Referral tracking on the server, owned by the signed-in account (Phase 3.5). The backend works out whose
 * records these are from the session cookie; nothing here sends a user id.
 */
import { call, type Result } from "../auth/http";
import type { Outreach, OutreachEvent, OutreachStatus } from "./outreach";

export interface ServerEvent {
  id: number;
  type: string;
  at: string;
  meta: Record<string, unknown>;
  source: "server" | "client" | "import";
}

export interface ServerReferral {
  id: number;
  version: number;
  company: string;
  title: string;
  job_url: string;
  job_status: "Saved" | "Applied" | "Interview" | "Offer" | "Rejected";
  job_date: string;
  notes: string;
  channel: "email" | "linkedin";
  contact_role: string;
  status: OutreachStatus;
  generated_at: string;
  sent_at: string | null;
  /** the sender's calendar date of the send, and their zone (fixed when it was marked sent) */
  sent_date: string | null;
  sent_tz: string | null;
  /** when the one-year retention removes this record */
  delete_after: string;
  followups: { "3": string | null; "7": string | null };
  message: { channel: string; subject: string; body: string; saved_at: string; edited_at: string | null } | null;
  origin: "app" | "import";
  created_at: string;
  updated_at: string;
  last_activity_at: string;
  events: ServerEvent[];
  events_total: number;
  existing?: boolean;
}

export type ImportResult = {
  client_key: string;
  result: "imported" | "already_imported" | "conflict" | "invalid" | "error";
  id?: number | null;
  reason?: string;
};

export interface LegacyRecord {
  client_key: string;
  company: string;
  title: string;
  job_url: string;
  job_status: string;
  job_date: string;
  notes: string;
  channel: string;
  contact_role: string;
  status: string;
  generated_at: string | null;
  sent_at: string | null;
  followup3_at: string | null;
  followup7_at: string | null;
  history: { at: string; type: string; text: string }[];
}

const base = "/me/referrals";

export const listReferrals = () => call<{ items: ServerReferral[]; total: number }>(`${base}?limit=200`);
export const createReferral = (body: {
  company: string;
  title: string;
  job_url: string;
  channel: "email" | "linkedin";
  contact_role: string;
  events: { type: "generated" | "regenerated" | "copied"; at: string }[];
  message?: { subject: string; body: string };
}) => call<ServerReferral>(base, { method: "POST", body });

export type ServerAction =
  | { action: "sent"; local_date: string; tz: string }
  | { action: "reply" | "copied" | "regenerated" }
  | { action: "followup_done"; step: 3 | 7 }
  | { action: "outcome"; status: "offered" | "declined" | "no_response" | "applied" | "closed" }
  | { action: "set_status"; status: OutreachStatus; version: number }
  | { action: "correct_sent"; sent_on: string; version: number };

export const referralAction = (id: number, a: ServerAction) =>
  call<ServerReferral>(`${base}/${id}/actions`, { method: "POST", body: a });
export const patchReferral = (id: number, body: Record<string, unknown> & { version: number }) =>
  call<ServerReferral>(`${base}/${id}`, { method: "PATCH", body });
export const saveMessage = (id: number, body: { subject: string; body: string; version: number }) =>
  call<ServerReferral>(`${base}/${id}/message`, { method: "PUT", body });
export const deleteMessage = (id: number) => call<ServerReferral>(`${base}/${id}/message`, { method: "DELETE" });
export const listEvents = (id: number, beforeId: number) =>
  call<{ items: ServerEvent[]; next_before_id: number | null }>(`${base}/${id}/events?limit=100&before_id=${beforeId}`);
export const deleteReferral = (id: number) => call<{ ok: true }>(`${base}/${id}`, { method: "DELETE" });
export const importLocal = (records: LegacyRecord[]): Promise<Result<{ results: ImportResult[] }>> =>
  call<{ results: ImportResult[] }>(`${base}/import`, { method: "POST", body: { records } });

/** Plain-English history line for a stored event (events hold only small facts, never message text). */
export function eventText(e: ServerEvent): string {
  const m = e.meta as Record<string, string | number>;
  const via = m.channel === "linkedin" ? " (LinkedIn note)" : m.channel === "email" ? " (email)" : "";
  const T: Record<string, string> = {
    generated: `Message written${via}.`,
    regenerated: `Message written again${via}.`,
    copied: "Message copied.",
    created: "Added to the Job Tracker.",
    attached: "Referral page used again for this job (no second job made).",
    added: "Added to the Job Tracker.",
    imported: "Moved from this browser to your account.",
    sent: "You marked the message as sent.",
    sent_corrected: `You corrected the sent date${m.from ? ` from ${String(m.from).slice(0, 10)}` : ""}${m.to ? ` to ${String(m.to).slice(0, 10)}` : ""}.`,
    job_edited: `You edited the job's ${Array.isArray(m.fields) ? (m.fields as unknown as string[]).map((f) => (f === "title" ? "role" : f === "job_url" ? "link" : f)).join(", ") : "details"}.`,
    followup_done: `You marked the day-${m.step ?? "?"} follow-up as done.`,
    replied: "You recorded a reply.",
    offered: "You recorded that a referral was offered.",
    declined: "You recorded that the referral was declined.",
    no_response: "You marked this outreach as having no response.",
    applied: "You marked the application as submitted.",
    closed: "You closed this outreach.",
    status: `Status changed${m.from ? ` from “${m.from}”` : ""}${m.to ? ` to “${m.to}”` : ""}.`,
    job_status: `Job moved${m.from ? ` from “${m.from}”` : ""}${m.to ? ` to “${m.to}”` : ""} on the board.`,
    contact: "Contact role changed.",
    contact_changed: "Contact role changed.",
    notes_edited: "Notes edited.",
    message_saved: "Message saved to your tracker.",
    message_edited: "Saved message edited.",
    message_deleted: "Saved message removed.",
  };
  return T[e.type] ?? "Updated.";
}

/** The server record in the shape the tracker panel already understands. */
export function toOutreach(r: ServerReferral): Outreach {
  return {
    status: r.status,
    channel: r.channel,
    contactRole: r.contact_role,
    generatedAt: r.generated_at,
    sentAt: r.sent_at ?? undefined,
    followUp3DoneAt: r.followups["3"] ?? undefined,
    followUp7DoneAt: r.followups["7"] ?? undefined,
    history: r.events.map((e) => ({ at: e.at, type: e.type as OutreachEvent["type"], text: eventText(e) })),
    // Records marked sent before Phase 3.6 were backfilled on the IST calendar on the server.
    sentDate: r.sent_date ?? undefined,
    tz: r.sent_tz ?? undefined,
  };
}
