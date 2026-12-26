// The allowance as one instrument on ink: every use is a tick, lit while you still have it. Features are
// grouped by when they start again, so the reset is said once per group instead of once per row.
// Used on /account. The admin user view keeps the plainer AllowanceLedger.
import type { FeatureUsage } from "./AuthContext";
import { date, resetMoment } from "./format";
import "./board.css";

/** More ticks than this can't be told apart, so the bar is drawn solid. */
const MAX_TICKS = 100;

function groupTitle(f: FeatureUsage): string {
  switch (f.period) {
    case "day": return "Today";
    case "week": return "This week";
    case "month": return "This month";
    case "term": return "For your whole plan";
    case "lifetime": return "In total";
    case "custom": return `Every ${f.custom_days ?? "?"} days`;
  }
}

function groupReset(f: FeatureUsage): string {
  if (f.period === "lifetime") return "Doesn't start again";
  if (f.period === "term") return f.resets_at ? `Lasts until ${date(f.resets_at)}` : "Lasts until the plan ends";
  if (!f.resets_at) return "Starts again each period";
  return `Starts again ${resetMoment(f.resets_at)}`;
}

function Row({ f, preview }: { f: FeatureUsage; preview: boolean }) {
  const limit = f.limit!;
  const left = preview ? limit : Math.max(0, Math.min(limit, f.remaining ?? 0));
  const out = left === 0;
  const ticks = limit <= MAX_TICKS;
  return (
    <li className={"ab-row" + (out ? " is-out" : "")}>
      <span className="ab-label">{f.label}</span>
      <span className="ab-count">
        {preview ? (
          <strong>{limit.toLocaleString()}</strong>
        ) : out ? (
          <strong>Used up</strong>
        ) : (
          <>
            <strong>{left.toLocaleString()}</strong> of {limit.toLocaleString()} left
          </>
        )}
      </span>
      <span
        className={"ab-ticks" + (ticks ? "" : " is-solid")}
        style={{ ["--n" as string]: limit, ["--share" as string]: left / limit }}
        {...(preview
          ? { "aria-hidden": true }
          : { role: "meter", "aria-label": `${f.label}, left`, "aria-valuemin": 0, "aria-valuemax": limit, "aria-valuenow": left })}
      >
        <span />
      </span>
    </li>
  );
}

function Words({ label, items }: { label: string; items: FeatureUsage[] }) {
  if (items.length === 0) return null;
  return (
    <div>
      <dt>{label}</dt>
      <dd>{items.map((f) => f.label).join(", ")}</dd>
    </div>
  );
}

/** One sentence about where things stand, for the top of the panel. */
export function allowanceSummary(features: FeatureUsage[]): string {
  const live = features.filter((f) => f.enabled && f.limit);
  const out = live.filter((f) => f.remaining === 0);
  if (out.length === 1) return `${out[0].label}: used up for now. The rest is still yours to use.`;
  if (out.length > 1) return `${out.length} features are used up for now. The rest are still yours to use.`;
  if (live.every((f) => !f.used)) return "Nothing used yet. Every tick below is one use you still have.";
  const low = live.reduce((a, b) => ((b.remaining ?? 0) / b.limit! < (a.remaining ?? 0) / a.limit! ? b : a));
  return `Every tick is one use you still have. Running lowest: ${low.label.charAt(0).toLowerCase() + low.label.slice(1)}, ${low.remaining} left.`;
}

export default function AllowanceBoard({ features, preview = false }: { features: FeatureUsage[]; preview?: boolean }) {
  const paused = features.filter((f) => !f.enabled);
  const on = features.filter((f) => f.enabled);
  const counted = on.filter((f) => f.limit !== null && f.limit > 0);
  const groups = new Map<string, FeatureUsage[]>();
  for (const f of counted) {
    const key = [f.period, f.custom_days, f.resets_at, f.source].join("|");
    groups.set(key, [...(groups.get(key) ?? []), f]);
  }
  // Biggest group first: it fills the wide column, the short ones stack beside it.
  const list = [...groups.values()].sort((a, b) => b.length - a.length);
  const sources = new Set(counted.map((f) => f.source));
  const [main, ...rest] = list;

  const group = (g: FeatureUsage[]) => (
    <section className="ab-group" key={g[0].feature}>
      <h3>{preview ? groupTitle(g[0]).replace("Today", "Every day").replace("This ", "Every ") : groupTitle(g[0])}</h3>
      {!preview && (
        <p className="ab-reset">
          {sources.size > 1 && `From ${g[0].source}. `}
          {groupReset(g[0])}
        </p>
      )}
      <ul>
        {g.map((f) => (
          <Row key={f.feature} f={f} preview={preview} />
        ))}
      </ul>
    </section>
  );

  const words = (
    <dl className="ab-words">
      <Words label="No limit" items={on.filter((f) => f.limit === null)} />
      <Words label="Not included" items={on.filter((f) => f.limit === 0)} />
      <Words label="Paused for everyone right now" items={paused} />
    </dl>
  );
  // The words go under whichever column is shorter (on a phone they always come last).
  const wordsLeft = rest.length > 1 && rest.flat().length >= main.length;

  return (
    <div className={"ab" + (preview ? " is-preview" : "")}>
      {main && (
        <div className="ab-col">
          {group(main)}
          {wordsLeft && words}
        </div>
      )}
      <div className="ab-col">
        {rest.map(group)}
        {!wordsLeft && words}
      </div>
    </div>
  );
}
