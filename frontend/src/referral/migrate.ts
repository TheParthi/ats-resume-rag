/**
 * Moving the old browser-only referral records to the signed-in account (Phase 3.5).
 *
 * Safety rules:
 * - Nothing is deleted from this browser. A record that reached the account is only MARKED
 *   (`migrated: {userId, serverId, at}`) after the server list shows it, and is then hidden from the board.
 * - The marker names the account, so another account signing in on this browser is never offered those
 *   records again and never sees them.
 * - The server makes imports idempotent per (account, local id): a retry after a refresh or a dropped
 *   connection never duplicates anything.
 */
import type { Outreach } from "./outreach";
import type { LegacyRecord } from "./serverApi";

export const BACKUP_KEY = "resume-ai:referral-backup";

export interface Migrated {
  userId: number;
  serverId: number | null;
  at: string;
  /** "conflict" = the account already had this company + role; the user chose to keep the account's version */
  how: "imported" | "kept_account_version" | "deleted_on_server";
}

export interface LocalJob {
  id: string;
  company: string;
  role: string;
  status: string;
  date: string;
  link: string;
  notes: string;
  outreach?: Outreach;
  migrated?: Migrated;
}

/** Old referral records in this browser that still need moving. */
export const pendingLocal = <J extends LocalJob>(jobs: J[]) => jobs.filter((j) => j.outreach && !j.migrated);

export function toLegacy(j: LocalJob): LegacyRecord {
  const o = j.outreach!;
  return {
    client_key: String(j.id).slice(0, 100),
    company: j.company ?? "",
    title: j.role ?? "",
    job_url: j.link ?? "",
    job_status: j.status ?? "Saved",
    job_date: j.date ?? "",
    notes: j.notes ?? "",
    channel: o.channel,
    contact_role: o.contactRole ?? "",
    status: o.status,
    generated_at: o.generatedAt ?? null,
    sent_at: o.sentAt ?? null,
    followup3_at: o.followUp3DoneAt ?? null,
    followup7_at: o.followUp7DoneAt ?? null,
    history: (o.history ?? []).map((e) => ({ at: e.at, type: e.type, text: "" })),
  };
}

/** A copy the user can keep before anything moves (also written to a second storage key). */
export function exportJson(jobs: LocalJob[]): string {
  return JSON.stringify({ exported_at: new Date().toISOString(), what: "Landed referral jobs saved in this browser", jobs }, null, 2);
}
