// "Market insights" for the CURRENT filtered results. Every number is a real
// count from the jobs on screen — nothing is estimated or invented. Salaries
// are only listed as written (no averages across currencies / periods).
import { useId, useMemo, useState } from "react";
import { LEVELS, NOT_SPECIFIED, hasSalary, type Job } from "./filters";

const OPEN_KEY = "resume-ai:jobs-insights-open";

function readOpen(): boolean {
  try {
    const v = localStorage.getItem(OPEN_KEY);
    return v === null ? window.innerWidth > 760 : v !== "0"; // phones: jobs first
  } catch {
    return true;
  }
}

interface Row {
  label: string;
  count: number;
}

/** Count values case-insensitively (first-seen spelling wins), top N. */
function tally(values: Iterable<string>, top: number): Row[] {
  const map = new Map<string, Row>();
  for (const v of values) {
    const k = v.toLowerCase();
    const cur = map.get(k);
    if (cur) cur.count++;
    else map.set(k, { label: v, count: 1 });
  }
  return [...map.values()].sort((a, b) => b.count - a.count || a.label.localeCompare(b.label)).slice(0, top);
}

export default function Insights({ jobs }: { jobs: Job[] }) {
  const [open, setOpen] = useState(readOpen);
  const bodyId = useId();
  const n = jobs.length;

  const data = useMemo(() => {
    const skills = tally(
      jobs.flatMap((j) => j.technologies),
      8,
    );
    const levelCounts = new Map<string, number>();
    for (const j of jobs) {
      const k = j.level ?? NOT_SPECIFIED;
      levelCounts.set(k, (levelCounts.get(k) ?? 0) + 1);
    }
    const levels: Row[] = [...LEVELS, NOT_SPECIFIED]
      .map((l) => ({ label: l, count: levelCounts.get(l) ?? 0 }))
      .filter((r) => r.count > 0);
    const cities = tally(
      jobs.flatMap((j) => (j.city ? [j.city] : [])),
      5,
    );
    const countries = tally(
      jobs.flatMap((j) => (j.country ? [j.country] : [])),
      4,
    );
    // Older backends don't send city/country — fall back to the raw location text.
    const locations =
      cities.length + countries.length === 0
        ? tally(
            jobs.flatMap((j) => (j.location?.trim() ? [j.location.trim()] : [])),
            6,
          )
        : [];
    const salaried = jobs.filter(hasSalary);
    return { skills, levels, cities, countries, locations, salaried };
  }, [jobs]);

  function toggle() {
    const next = !open;
    setOpen(next);
    try {
      localStorage.setItem(OPEN_KEY, next ? "1" : "0");
    } catch {
      /* per-viewer convenience only */
    }
  }

  if (n === 0) return null;

  return (
    <section className="jf-insights" aria-label="Market insights">
      <button type="button" className="jf-ins-toggle" aria-expanded={open} aria-controls={bodyId} onClick={toggle}>
        <span className="jf-ins-title">Market insights</span>
        <span className="jf-ins-sub">from the {n} {n === 1 ? "job" : "jobs"} shown</span>
        <span className={"jf-caret" + (open ? " open" : "")} aria-hidden="true" />
      </button>
      <div id={bodyId} className="jf-ins-body" hidden={!open}>
        <div className="jf-ins-col">
          <h4 className="jf-ins-h">Skills in demand</h4>
          {data.skills.length > 0 ? (
            <BarList rows={data.skills} max={data.skills[0].count} total={n} showPct />
          ) : (
            <p className="jf-ins-none">No technology data in these results.</p>
          )}
        </div>
        <div className="jf-ins-col">
          <h4 className="jf-ins-h">Experience mix</h4>
          <BarList rows={data.levels} max={Math.max(...data.levels.map((r) => r.count))} total={n} />
        </div>
        <div className="jf-ins-col">
          <h4 className="jf-ins-h">Where</h4>
          {data.cities.length > 0 && (
            <BarList rows={data.cities} max={data.cities[0].count} total={n} caption="Cities" />
          )}
          {data.countries.length > 0 && (
            <BarList rows={data.countries} max={data.countries[0].count} total={n} caption="Countries" />
          )}
          {data.locations.length > 0 && (
            <BarList rows={data.locations} max={data.locations[0].count} total={n} caption="Locations (as posted)" />
          )}
          {data.cities.length + data.countries.length + data.locations.length === 0 && (
            <p className="jf-ins-none">No location data in these results.</p>
          )}
        </div>
        <div className="jf-ins-col">
          <h4 className="jf-ins-h">Salary snapshot</h4>
          <p className="jf-ins-stat">
            <strong>{data.salaried.length}</strong> of {n} {n === 1 ? "job" : "jobs"} state a salary
          </p>
          {data.salaried.length > 0 && (
            <ul className="jf-ins-sal">
              {data.salaried.slice(0, 5).map((j) => (
                <li key={j.id}>
                  <span className="jf-ins-sal-amt">{j.salary}</span>
                  <span className="jf-ins-sal-job">
                    {j.title} · {j.company}
                  </span>
                </li>
              ))}
            </ul>
          )}
          {data.salaried.length > 0 && (
            <p className="jf-ins-foot">Shown as posted — currencies and periods differ, so no average.</p>
          )}
        </div>
      </div>
    </section>
  );
}

function BarList({
  rows,
  max,
  total,
  caption,
  showPct,
}: {
  rows: Row[];
  max: number;
  total: number;
  caption?: string;
  showPct?: boolean;
}) {
  return (
    <div className="jf-bars">
      {caption && <div className="jf-bars-cap">{caption}</div>}
      <ul className="jf-bars-list">
        {rows.map((r) => {
          const pct = Math.round((r.count / total) * 100);
          return (
            <li
              key={r.label}
              className="jf-bar"
              title={`${r.label}: ${r.count} of ${total} jobs (${pct}%)`}
            >
              <span className="jf-bar-label">{r.label}</span>
              <span className="jf-bar-track" aria-hidden="true">
                <span className="jf-bar-fill" style={{ width: `${Math.max(4, (r.count / max) * 100)}%` }} />
              </span>
              <span className="jf-bar-val">
                {r.count}
                {showPct && <span className="jf-bar-pct"> · {pct}%</span>}
              </span>
            </li>
          );
        })}
      </ul>
    </div>
  );
}
