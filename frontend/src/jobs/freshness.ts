// "How fresh is this?" helpers for job postings, live results and status checks.
// Pure functions only (no React, no DOM) so they can be sanity-checked with
//   node --experimental-strip-types src/jobs/freshness.check.ts
// All wording comes from Intl.RelativeTimeFormat / Intl.DateTimeFormat ("en-IN").

const LOCALE = "en-IN";
export const MINUTE = 60_000;
export const HOUR = 3_600_000;
export const DAY = 86_400_000;
/** A posting this many days old (or newer) gets the "New" pill. */
export const NEW_DAYS = 2;

const rtfAuto = new Intl.RelativeTimeFormat(LOCALE, { numeric: "auto" }); // "today", "yesterday"
const rtf = new Intl.RelativeTimeFormat(LOCALE, { numeric: "always" }); // "2 weeks ago"
const rtfShort = new Intl.RelativeTimeFormat(LOCALE, { numeric: "always", style: "short" }); // "2 min ago"
const dateTimeFmt = new Intl.DateTimeFormat(LOCALE, { dateStyle: "medium", timeStyle: "short" });
const dateFmt = new Intl.DateTimeFormat(LOCALE, { dateStyle: "medium" });
const whenFmt = new Intl.DateTimeFormat(LOCALE, {
  weekday: "short",
  day: "numeric",
  month: "short",
  hour: "numeric",
  minute: "2-digit",
});

const DAY_ONLY = /^(\d{4})-(\d{2})-(\d{2})$/;

/** A real instant (ISO date + time). Date-only strings and junk give null. */
export function parseInstant(v: unknown): Date | null {
  if (typeof v !== "string") return null;
  const s = v.trim();
  if (!s || DAY_ONLY.test(s)) return null; // no time part → not an instant
  const t = Date.parse(s);
  return Number.isNaN(t) ? null : new Date(t);
}

/** A calendar day "YYYY-MM-DD" (or the date part of an ISO string) at local midnight. */
export function parseDay(v: unknown): Date | null {
  if (typeof v !== "string") return null;
  const m = DAY_ONLY.exec(v.trim().slice(0, 10));
  if (!m) return null;
  const [y, mo, d] = [Number(m[1]), Number(m[2]), Number(m[3])];
  const date = new Date(y, mo - 1, d);
  // Reject impossible dates like 2026-02-31 (Date would roll them over).
  if (date.getFullYear() !== y || date.getMonth() !== mo - 1 || date.getDate() !== d) return null;
  return date;
}

function startOfDay(d: Date): number {
  return new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
}

/** Whole local calendar days from `then` to `now` (negative if `then` is in the future). */
export function calendarDaysBetween(then: Date, now: Date): number {
  return Math.round((startOfDay(now) - startOfDay(then)) / DAY);
}

/** "today", "yesterday", "3 days ago", "2 weeks ago", "4 months ago", "1 year ago". */
export function relativeDays(days: number): string {
  if (days <= 0) return rtfAuto.format(0, "day");
  if (days === 1) return rtfAuto.format(-1, "day");
  if (days < 7) return rtf.format(-days, "day");
  if (days < 30) return rtf.format(-Math.floor(days / 7), "week");
  if (days < 365) return rtf.format(-Math.max(1, Math.floor(days / 30)), "month");
  return rtf.format(-Math.floor(days / 365), "year");
}

/**
 * Relative time from `date` to `now`. `precise` (we know the time of day) gives
 * "just now" / "5 minutes ago" / "5 hours ago" inside the last day; otherwise
 * (or beyond a day) it is calendar-day wording. Future dates read as "just now"/"today".
 */
export function relativeFrom(date: Date, now: Date, precise: boolean): string {
  if (precise) {
    const diff = now.getTime() - date.getTime();
    if (diff < MINUTE) return "just now";
    if (diff < HOUR) return rtf.format(-Math.floor(diff / MINUTE), "minute");
    if (diff < DAY) return rtf.format(-Math.floor(diff / HOUR), "hour");
  }
  return relativeDays(calendarDaysBetween(date, now));
}

export interface Freshness {
  date: Date;
  /** true when the source gave a time of day (posted_at), false for a date only */
  precise: boolean;
  /** "3 days ago" */
  relative: string;
  /** "Posted 3 days ago" */
  label: string;
  /** Tooltip text: "2 Dec 2026, 3:15 pm" (or "2 Dec 2026" for a date only) */
  exact: string;
  /** Whole calendar days since posting, never negative */
  ageDays: number;
  /** Posted within the last NEW_DAYS days */
  isNew: boolean;
}

/** Freshness of a posting from `posted_at` (preferred) or `posted`; null when neither is usable. */
export function postedFreshness(
  postedAt: string | null | undefined,
  posted: string | null | undefined,
  now: Date = new Date(),
): Freshness | null {
  const instant = parseInstant(postedAt);
  const date = instant ?? parseDay(posted) ?? parseDay(postedAt);
  if (!date) return null;
  const precise = instant !== null;
  const ageDays = Math.max(0, calendarDaysBetween(date, now));
  const relative = relativeFrom(date, now, precise);
  return {
    date,
    precise,
    relative,
    label: `Posted ${relative}`,
    exact: precise ? dateTimeFmt.format(date) : dateFmt.format(date),
    ageDays,
    isNew: precise ? now.getTime() - date.getTime() <= NEW_DAYS * DAY : ageDays <= NEW_DAYS,
  };
}

/** Freshness straight from a job's posted_at / posted. */
export function jobFreshness(
  job: { posted_at?: string | null; posted?: string | null },
  now: Date = new Date(),
): Freshness | null {
  return postedFreshness(job.posted_at, job.posted, now);
}

/** Sort key for "newest first": epoch ms of posted_at / posted, or null when unknown. */
export function postedMs(postedAt: string | null | undefined, posted: string | null | undefined): number | null {
  const d = parseInstant(postedAt) ?? parseDay(posted) ?? parseDay(postedAt);
  return d ? d.getTime() : null;
}

/** Compact "updated …" wording: "just now", "2 min ago", "3 hr ago", "yesterday", "4 days ago". */
export function shortAgo(iso: string | null | undefined, now: Date = new Date()): string | null {
  const d = parseInstant(iso) ?? parseDay(iso);
  if (!d) return null;
  const diff = now.getTime() - d.getTime();
  if (diff < MINUTE) return "just now";
  if (diff < HOUR) return rtfShort.format(-Math.floor(diff / MINUTE), "minute");
  if (diff < DAY) return rtfShort.format(-Math.floor(diff / HOUR), "hour");
  return relativeDays(calendarDaysBetween(d, now));
}

/** "Wed, 3 Dec, 6:00 am" — for a scheduled time such as the next refresh. */
export function formatWhen(iso: string | null | undefined): string | null {
  const d = parseInstant(iso);
  return d ? whenFmt.format(d) : null;
}

/** "2 Dec 2026, 3:15 pm" for an instant, "2 Dec 2026" for a date only. */
export function formatExact(iso: string | null | undefined): string | null {
  const instant = parseInstant(iso);
  if (instant) return dateTimeFmt.format(instant);
  const day = parseDay(iso);
  return day ? dateFmt.format(day) : null;
}

/** true when `iso` is missing/invalid or more than `ms` before `now`. */
export function isOlderThan(iso: string | null | undefined, ms: number, now: Date = new Date()): boolean {
  const d = parseInstant(iso);
  return !d || now.getTime() - d.getTime() > ms;
}
