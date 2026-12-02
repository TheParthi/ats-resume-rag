// Sanity check for freshness.ts (pure functions, no test runner needed):
//   cd frontend && node --experimental-strip-types src/jobs/freshness.check.ts
// Dates are built in local time so the result doesn't depend on the time zone.
import {
  DAY,
  HOUR,
  MINUTE,
  calendarDaysBetween,
  formatExact,
  formatWhen,
  isOlderThan,
  parseDay,
  parseInstant,
  postedFreshness,
  postedMs,
  relativeDays,
  shortAgo,
} from "./freshness.ts";

let failed = 0;
let passed = 0;
function eq(name: string, got: unknown, want: unknown) {
  if (Object.is(got, want)) {
    passed++;
  } else {
    failed++;
    console.log(`FAIL ${name}: got ${JSON.stringify(got)}, want ${JSON.stringify(want)}`);
  }
}

const now = new Date(2026, 11, 2, 15, 0, 0); // 2 Dec 2026, 3:00 pm local
const iso = (ms: number) => new Date(ms).toISOString();
const ago = (ms: number) => iso(now.getTime() - ms);

// relativeDays wording
eq("days 0", relativeDays(0), "today");
eq("days -2 (future)", relativeDays(-2), "today");
eq("days 1", relativeDays(1), "yesterday");
eq("days 3", relativeDays(3), "3 days ago");
eq("days 7", relativeDays(7), "1 week ago");
eq("days 14", relativeDays(14), "2 weeks ago");
eq("days 45", relativeDays(45), "1 month ago");
eq("days 400", relativeDays(400), "1 year ago");

// parsing
eq("parseInstant date-only is not an instant", parseInstant("2026-12-01"), null);
eq("parseInstant junk", parseInstant("soon"), null);
eq("parseInstant non-string", parseInstant(42), null);
eq("parseDay impossible date", parseDay("2026-02-31"), null);
eq("parseDay ok", parseDay("2026-12-01")?.getDate(), 1);
eq("calendar days", calendarDaysBetween(new Date(2026, 10, 30, 23, 59), now), 2);

// posted_at (precise)
const p5h = postedFreshness(ago(5 * HOUR), "2026-12-02", now);
eq("5h relative", p5h?.relative, "5 hours ago");
eq("5h label", p5h?.label, "Posted 5 hours ago");
eq("5h precise", p5h?.precise, true);
eq("5h new", p5h?.isNew, true);
eq("30s just now", postedFreshness(ago(30_000), null, now)?.relative, "just now");
eq("12 min", postedFreshness(ago(12 * MINUTE), null, now)?.relative, "12 minutes ago");
eq("future posted_at", postedFreshness(iso(now.getTime() + HOUR), null, now)?.relative, "just now");
eq("3 days precise not new", postedFreshness(ago(3 * DAY), null, now)?.isNew, false);

// posted (date only) fallback
const d0 = postedFreshness(null, "2026-12-02", now);
eq("today", d0?.relative, "today");
eq("today precise", d0?.precise, false);
eq("today exact", d0?.exact, "2 Dec 2026");
eq("yesterday", postedFreshness(null, "2026-12-01", now)?.relative, "yesterday");
eq("2 days new", postedFreshness(null, "2026-11-30", now)?.isNew, true);
eq("3 days not new", postedFreshness(null, "2026-11-29", now)?.isNew, false);
eq("3 days ago", postedFreshness(null, "2026-11-29", now)?.relative, "3 days ago");
eq("2 weeks ago", postedFreshness(undefined, "2026-11-18", now)?.relative, "2 weeks ago");
eq("posted_at date-only used as day", postedFreshness("2026-12-01", null, now)?.relative, "yesterday");
eq("bad posted_at falls back to posted", postedFreshness("garbage", "2026-12-01", now)?.relative, "yesterday");
eq("neither", postedFreshness(null, null, now), null);
eq("empty strings", postedFreshness("", "", now), null);

// exact tooltip for an instant has a time
const exact = postedFreshness(iso(new Date(2026, 11, 2, 9, 5).getTime()), null, now)?.exact ?? "";
eq("exact has date", exact.startsWith("2 Dec 2026"), true);
eq("exact has time", /9:05\s?am/i.test(exact), true);

// sort key
eq("postedMs prefers posted_at", postedMs(ago(HOUR), "2020-01-01"), now.getTime() - HOUR);
eq("postedMs day", postedMs(null, "2026-12-01"), new Date(2026, 11, 1).getTime());
eq("postedMs none", postedMs(null, null), null);

// "updated …"
eq("updated just now", shortAgo(ago(10_000), now), "just now");
eq("updated 2 min", shortAgo(ago(2 * MINUTE + 5_000), now), "2 min ago");
eq("updated 3 hr", shortAgo(ago(3 * HOUR), now), "3 hr ago");
eq("updated missing", shortAgo(undefined, now), null);

// formatting + staleness
eq("formatWhen invalid", formatWhen("nope"), null);
eq("formatWhen has month", (formatWhen(iso(new Date(2026, 11, 3, 6, 0).getTime())) ?? "").includes("3 Dec"), true);
eq("formatExact day", formatExact("2026-12-01"), "1 Dec 2026");
eq("older than 24h: 25h", isOlderThan(ago(25 * HOUR), DAY, now), true);
eq("older than 24h: 2h", isOlderThan(ago(2 * HOUR), DAY, now), false);
eq("older than 24h: missing", isOlderThan(null, DAY, now), true);

console.log(`freshness.ts: ${passed} passed, ${failed} failed`);
if (failed > 0) throw new Error(`${failed} freshness check(s) failed`);
