// Plain-language formatting shared by the account, pricing and admin screens.
// Dates arrive from the backend as UTC ISO strings and are shown in the visitor's own locale and time zone.
import type { FeatureUsage } from "./AuthContext";

/** Money from the smallest currency unit (19900 INR -> ₹199). */
export function money(minor: number | null | undefined, currency = "INR"): string {
  if (minor == null) return "—";
  const digits = fractionDigits(currency);
  try {
    return new Intl.NumberFormat(undefined, {
      style: "currency",
      currency,
      minimumFractionDigits: minor % 10 ** digits === 0 ? 0 : digits,
      maximumFractionDigits: digits,
    }).format(minor / 10 ** digits);
  } catch {
    return `${(minor / 10 ** digits).toFixed(digits)} ${currency}`;
  }
}

/** How many decimals a currency has (INR 2, JPY 0). */
export function fractionDigits(currency: string): number {
  try {
    return new Intl.NumberFormat("en", { style: "currency", currency }).resolvedOptions().maximumFractionDigits ?? 2;
  } catch {
    return 2;
  }
}

/** "199.50" (major units, as typed) -> 19950. Null when it isn't a valid amount. */
export function toMinor(major: string, currency = "INR"): number | null {
  const s = major.trim().replace(/,/g, "");
  if (!/^\d+(\.\d+)?$/.test(s)) return null;
  const digits = fractionDigits(currency);
  const [whole, frac = ""] = s.split(".");
  if (frac.length > digits) return null;
  return Number(whole) * 10 ** digits + Number((frac + "0".repeat(digits)).slice(0, digits) || 0);
}

export function toMajor(minor: number, currency = "INR"): string {
  const digits = fractionDigits(currency);
  const v = minor / 10 ** digits;
  return minor % 10 ** digits === 0 ? String(v) : v.toFixed(digits);
}

function parse(iso: string | null | undefined): Date | null {
  if (!iso) return null;
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? null : d;
}

/** 7 Dec 2026 (in the visitor's locale). */
export function date(iso: string | null | undefined): string {
  const d = parse(iso);
  return d ? d.toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" }) : "—";
}

/** 7 Dec 2026, 5:30 am */
export function dateTime(iso: string | null | undefined): string {
  const d = parse(iso);
  return d
    ? d.toLocaleString(undefined, { day: "numeric", month: "short", year: "numeric", hour: "numeric", minute: "2-digit" })
    : "—";
}

/** A reset moment: with the time when it's within two days (daily limits reset at 00:00 UTC). */
export function resetMoment(iso: string | null | undefined): string {
  const d = parse(iso);
  if (!d) return "—";
  const soon = d.getTime() - Date.now() < 2 * 86_400_000;
  return soon
    ? d.toLocaleString(undefined, { weekday: "short", hour: "numeric", minute: "2-digit" })
    : d.toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
}

export function ago(iso: string | null | undefined): string {
  const d = parse(iso);
  if (!d) return "never";
  const s = Math.round((Date.now() - d.getTime()) / 1000);
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  const days = Math.floor(s / 86400);
  return days === 1 ? "yesterday" : days < 45 ? `${days} days ago` : date(iso);
}

export type Period = FeatureUsage["period"];

/** "a day", "a month", "for the plan" … used after a number: "3 a day". */
export function perPeriod(period: Period, customDays?: number | null): string {
  switch (period) {
    case "day":
      return "a day";
    case "week":
      return "a week";
    case "month":
      return "a month";
    case "lifetime":
      return "in total";
    case "custom":
      return `every ${customDays ?? "?"} days`;
    case "term":
      return "for the whole plan";
  }
}

/** One allowance as a short phrase: "Unlimited", "3 a day", "Not included". */
export function allowanceText(a: { enabled: boolean; limit: number | null; period: Period; custom_days?: number | null }): string {
  if (!a.enabled) return "Not included";
  if (a.limit === null) return "Unlimited";
  if (a.limit === 0) return "Not included";
  return `${a.limit.toLocaleString()} ${perPeriod(a.period, a.custom_days)}`;
}

/** When the count starts again, in words. */
export function resetText(f: Pick<FeatureUsage, "period" | "resets_at" | "limit">): string {
  if (f.limit === null) return "No limit";
  if (f.period === "lifetime") return "Never resets";
  if (f.period === "term") return f.resets_at ? `Lasts until your plan ends, ${date(f.resets_at)}` : "Resets when the plan ends";
  return f.resets_at ? `Resets ${resetMoment(f.resets_at)}` : "Resets at the end of the period";
}

export const PERIOD_LABEL: Record<Period, string> = {
  day: "Every day",
  week: "Every week (Monday)",
  month: "Every month (the 1st)",
  lifetime: "Never (lifetime)",
  custom: "Every N days",
  term: "Length of the plan",
};
