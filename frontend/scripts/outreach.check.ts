// Logic checks for src/referral/outreach.ts. No test runner in this project, so:
//   node scripts/outreach.check.ts            (Node 22.6+ with type stripping; Node 24 runs it as is)
//   TZ=America/Los_Angeles node scripts/outreach.check.ts   (repeat in other time zones)
import assert from "node:assert/strict";
import {
  addDays, apply, localDate, newOutreach, nextFollowUp, normalize, shownStatus, stats, type Outreach,
} from "../src/referral/outreach.ts";

let n = 0;
function t(name: string, fn: () => void) {
  fn();
  n++;
  console.log("ok  " + name);
}
const at = (y: number, m: number, d: number, h = 12, mi = 0) => new Date(y, m - 1, d, h, mi);

t("generating or copying never marks a message as sent", () => {
  let o = newOutreach("email", "", at(2026, 3, 1));
  o = apply(o, { kind: "event", type: "generated", text: "g" }, at(2026, 3, 1));
  o = apply(o, { kind: "event", type: "copied", text: "c" }, at(2026, 3, 1));
  assert.equal(o.status, "prepared");
  assert.equal(o.sentAt, undefined);
  assert.equal(nextFollowUp(o, at(2026, 3, 20)), null, "no reminders before a confirmed send");
});

t("day 3 and day 7 count from the user-confirmed sent date", () => {
  let o = newOutreach("email", "", at(2026, 3, 1));
  o = apply(o, { kind: "sent" }, at(2026, 3, 10, 23, 30));
  assert.equal(addDays(o.sentAt!, 3), "2026-03-13");
  assert.equal(nextFollowUp(o, at(2026, 3, 12, 23, 59))?.due, false);
  const f = nextFollowUp(o, at(2026, 3, 13, 0, 1))!;
  assert.deepEqual([f.day, f.due, f.overdue], [3, true, false]);
  assert.equal(nextFollowUp(o, at(2026, 3, 14))!.overdue, true);
  assert.equal(shownStatus(o, at(2026, 3, 14)), "Follow-up overdue (day 3)");
});

t("day 7 comes after day 3 is done, and both done means no more reminders", () => {
  let o = apply(newOutreach("linkedin", "", at(2026, 1, 1)), { kind: "sent" }, at(2026, 1, 1));
  o = apply(o, { kind: "followup_done", day: 3 }, at(2026, 1, 4));
  assert.equal(o.status, "followup_done");
  const f = nextFollowUp(o, at(2026, 1, 8))!;
  assert.deepEqual([f.day, f.date, f.due, f.overdue], [7, "2026-01-08", true, false]);
  o = apply(o, { kind: "followup_done", day: 7 }, at(2026, 1, 8));
  assert.equal(nextFollowUp(o, at(2026, 2, 1)), null);
});

t("month, year and leap-day boundaries", () => {
  assert.equal(addDays(at(2026, 1, 29).toISOString(), 3), "2026-02-01");
  assert.equal(addDays(at(2026, 12, 28).toISOString(), 7), "2027-01-04");
  assert.equal(addDays(at(2028, 2, 27).toISOString(), 3), "2028-03-01");
  assert.equal(addDays(at(2028, 2, 26).toISOString(), 3), "2028-02-29");
});

t("a send just before or after local midnight lands on that local day", () => {
  const late = at(2026, 6, 30, 23, 59);
  const early = at(2026, 7, 1, 0, 1);
  assert.equal(addDays(late.toISOString(), 3), "2026-07-03");
  assert.equal(addDays(early.toISOString(), 3), "2026-07-04");
  assert.equal(localDate(late), "2026-06-30");
});

t("repeated clicks and reminders add no duplicate history", () => {
  let o = apply(newOutreach("email", "", at(2026, 5, 1)), { kind: "sent" }, at(2026, 5, 1));
  const again = apply(o, { kind: "sent" }, at(2026, 5, 2));
  assert.equal(again, o, "second 'sent' is ignored");
  o = apply(o, { kind: "reminders" }, at(2026, 5, 4));
  const r2 = apply(o, { kind: "reminders" }, at(2026, 5, 5));
  assert.equal(r2, o, "same day-3 reminder is recorded once");
  assert.equal(o.history.filter((e) => e.type === "followup_due").length, 1);
  o = apply(o, { kind: "followup_done", day: 3 }, at(2026, 5, 5));
  assert.equal(apply(o, { kind: "followup_done", day: 3 }, at(2026, 5, 6)), o);
  o = apply(o, { kind: "reminders" }, at(2026, 5, 9));
  assert.equal(o.history.filter((e) => e.type === "followup_due").length, 2, "one per step");
});

t("an outcome stops reminders", () => {
  let o = apply(newOutreach("email", "", at(2026, 5, 1)), { kind: "sent" }, at(2026, 5, 1));
  for (const s of ["replied", "offered", "declined", "no_response", "applied", "closed"] as const) {
    const x = s === "replied" ? apply(o, { kind: "reply" }) : apply(o, { kind: "outcome", status: s });
    assert.equal(nextFollowUp(x, at(2026, 6, 1)), null, s);
  }
  o = apply(o, { kind: "reply" }, at(2026, 5, 2));
  assert.equal(apply(o, { kind: "reply" }, at(2026, 5, 3)), o);
});

t("choosing a 'sent' status from the select records a sent date", () => {
  const o = apply(newOutreach("email", "", at(2026, 5, 1)), { kind: "set_status", status: "sent" }, at(2026, 5, 2));
  assert.ok(o.sentAt);
  assert.equal(o.history.at(-1)!.type, "status");
});

t("old {askedAt} records become 'Message prepared', never 'sent'", () => {
  const o = normalize(undefined, { askedAt: at(2026, 4, 1).toISOString(), channel: "linkedin" })!;
  assert.equal(o.status, "prepared");
  assert.equal(o.channel, "linkedin");
  assert.equal(o.sentAt, undefined);
  assert.equal(o.history[0].type, "generated");
  assert.equal(normalize({ status: "bogus" }), undefined);
  assert.equal(normalize(null), undefined);
});

t("stats come only from the records", () => {
  const base = newOutreach("email", "", at(2026, 5, 1));
  const sent = apply(base, { kind: "sent" }, at(2026, 5, 1));
  const overdue = sent; // day 3 was 5/4; on 5/10 it is overdue
  const pending = apply(base, { kind: "sent" }, at(2026, 5, 9));
  let offered = apply(apply(sent, { kind: "reply" }), { kind: "outcome", status: "offered" });
  offered = apply(offered, { kind: "outcome", status: "applied" });
  const s = stats([base, overdue, pending, offered] as Outreach[], at(2026, 5, 10));
  assert.deepEqual(s, { generated: 4, sent: 3, pending: 1, overdue: 1, responses: 1, offered: 1, applied: 1 });
  assert.deepEqual(stats([]), { generated: 0, sent: 0, pending: 0, overdue: 0, responses: 0, offered: 0, applied: 0 });
});

console.log(`\n${n} checks passed (TZ=${Intl.DateTimeFormat().resolvedOptions().timeZone})`);

// ---- Phase 3.6: follow-ups on the sender's calendar ------------------------------------------------------
import { addDaysToDate, dateIn } from "../src/referral/outreach.ts";
let m = 0;
function t2(name: string, fn: () => void) { fn(); m++; console.log("ok  " + name); }
const sentIST: Outreach = { ...newOutreach("email", ""), status: "sent", sentAt: "2026-03-07T20:00:00Z", sentDate: "2026-03-08", tz: "Asia/Kolkata" };

t2("fixed sender calendar: same due dates on every device", () => {
  const f = nextFollowUp(sentIST, new Date("2026-03-11T00:00:00Z"))!;
  assert.equal(f.date, "2026-03-11");
  // 2026-03-11 00:00Z is 05:30 IST on the 11th -> due, whatever this machine's own zone is
  assert.deepEqual([f.due, f.overdue], [true, false]);
  assert.equal(nextFollowUp(sentIST, new Date("2026-03-10T18:00:00Z"))!.due, false); // 23:30 IST on the 10th
  assert.equal(nextFollowUp(sentIST, new Date("2026-03-10T18:31:00Z"))!.due, true);  // 00:01 IST on the 11th
});

t2("pure date maths across DST and month ends", () => {
  assert.equal(addDaysToDate("2026-03-06", 3), "2026-03-09");   // US DST starts 8 Mar
  assert.equal(addDaysToDate("2026-10-23", 7), "2026-10-30");   // EU DST ends 25 Oct
  assert.equal(addDaysToDate("2028-02-26", 3), "2028-02-29");
  assert.equal(addDaysToDate("2026-12-28", 7), "2027-01-04");
});

t2("a New York sender: due on New York's calendar even when viewed from India", () => {
  const ny: Outreach = { ...sentIST, sentAt: "2026-03-07T03:00:00Z", sentDate: "2026-03-06", tz: "America/New_York" };
  assert.equal(nextFollowUp(ny, new Date("2026-03-09T03:30:00Z"))!.due, false); // 23:30 on the 8th in NY (DST now on)
  assert.equal(nextFollowUp(ny, new Date("2026-03-09T04:01:00Z"))!.due, true);  // 00:01 on the 9th in NY
});

t2("today in a zone; unknown zone falls back to this device", () => {
  assert.equal(dateIn("Asia/Kolkata", new Date("2026-06-30T18:31:00Z")), "2026-07-01");
  assert.equal(dateIn("Pacific/Auckland", new Date("2026-06-30T12:01:00Z")), "2026-07-01");
  assert.equal(dateIn("Not/AZone", new Date("2026-06-30T12:00:00Z")), localDate(new Date("2026-06-30T12:00:00Z")));
});
console.log(`${m} sender-calendar checks passed`);
