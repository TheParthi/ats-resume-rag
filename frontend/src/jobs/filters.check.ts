// Sanity check for the "Who can apply" (India eligibility) facet in filters.ts:
//   cd frontend && node --experimental-strip-types src/jobs/filters.check.ts
// filters.ts uses bundler-style imports without ".ts", so a resolve hook adds
// the extension before the module is loaded (Node-only; never bundled).
const nodeModule: { registerHooks: (h: unknown) => void } = await import("node:" + "module");
nodeModule.registerHooks({
  resolve(spec: string, ctx: unknown, next: (s: string, c: unknown) => unknown) {
    try {
      return next(spec, ctx);
    } catch (e) {
      if (spec.startsWith(".") && !/\.[a-z]+$/i.test(spec)) return next(`${spec}.ts`, ctx);
      throw e;
    }
  },
});

const F = await import("./filters.ts");
import type { JobItem } from "../jobsApi.ts";

let failed = 0;
let passed = 0;
function eq(name: string, got: unknown, want: unknown) {
  const a = JSON.stringify(got);
  const b = JSON.stringify(want);
  if (a === b) passed++;
  else {
    failed++;
    console.log(`FAIL ${name}: got ${a}, want ${b}`);
  }
}

const base: JobItem = {
  id: "x", title: "Dev", company: "Co", location: "", remote: true, salary: null, posted: "2026-12-01",
  url: "https://x", source: "S", source_url: "https://s", tags: [], snippet: "", match: null, score: 1,
  has_description: true,
};
const now = new Date(2026, 11, 2);
const jobs = [
  F.normalizeJob({ ...base, id: "a", india_eligibility: "Open to India" }, now),
  F.normalizeJob({ ...base, id: "b" }, now), // missing → Unclear
  F.normalizeJob({ ...base, id: "c", india_eligibility: "Region-restricted", eligibility_note: "US only" }, now),
  F.normalizeJob({ ...base, id: "d", india_eligibility: "Region-restricted", level: "Senior" }, now),
];

// normalizeJob defaults
eq("missing → Unclear", jobs[1].india_eligibility, "Unclear");
eq("missing note → null", jobs[1].eligibility_note, null);
eq("note kept", jobs[2].eligibility_note, "US only");
eq("junk → Unclear", F.normalizeJob({ ...base, india_eligibility: "maybe" as never }, now).india_eligibility, "Unclear");

// default selection hides region-restricted
const def = F.filtersFromParams(new URLSearchParams(""));
eq("default eligible", def.eligible, ["Open to India", "Unclear"]);
eq("default is default", F.isDefaultEligible(def), true);
eq("default hides restricted", F.applyFilters(jobs, def).map((j) => j.id), ["a", "b"]);
eq("default not counted active", F.activeCount(def), 0);
eq("default not in URL", F.filtersToParams(def).toString(), "");
eq("hidden count", F.regionHiddenCount(jobs, def), 2);
eq("hidden count respects other filters", F.regionHiddenCount(jobs, { ...def, level: ["Senior"] }), 1);

// faceted counts: each option counted ignoring the eligibility selection itself
const counts = Object.fromEntries(F.facetCounts(jobs, def, "eligible").map((o) => [o.value, o.count]));
eq("facet counts", counts, { "Region-restricted": 2, "Open to India": 1, Unclear: 1 });

// opting in to region-restricted
const all = F.toggleValue(def, "eligible", "Region-restricted");
eq("show all jobs", F.applyFilters(jobs, all).length, 4);
eq("non-default counted once", F.activeCount(all), 1);
eq("non-default serialised", F.filtersToParams(all).get("eligible"), "Open to India,Unclear,Region-restricted");
eq("no hidden when shown", F.regionHiddenCount(jobs, all), 0);

// URL round trips
const rt = (f: ReturnType<typeof F.filtersFromParams>) => F.filtersFromParams(F.filtersToParams(f));
eq("round trip all", rt(all).eligible, ["Open to India", "Unclear", "Region-restricted"]);
const none = { ...def, eligible: [] as string[] };
eq("empty → any", F.filtersToParams(none).get("eligible"), "any");
eq("any round trip", rt(none).eligible, []);
eq("empty shows everything", F.applyFilters(jobs, none).length, 4);
eq("only open", F.filtersFromParams(new URLSearchParams("eligible=open%20to%20india")).eligible, ["Open to India"]);
eq("junk param → default", F.filtersFromParams(new URLSearchParams("eligible=zzz")).eligible, ["Open to India", "Unclear"]);
eq("clear all restores default", F.isDefaultEligible(F.EMPTY_FILTERS), true);
eq("order-insensitive default", F.isDefaultEligible({ ...def, eligible: ["Unclear", "Open to India"] }), true);

console.log(`filters.ts (eligibility): ${passed} passed, ${failed} failed`);
if (failed > 0) throw new Error(`${failed} filter check(s) failed`);
