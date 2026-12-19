// Edits allowances, one row per feature: on/off, a limit (empty = unlimited) and when the count resets.
// Only the fields that apply are shown: no reset choice for an unlimited feature, the number of days only
// for "every N days". Plans also choose which features they include at all.
import type { Allowance, FeatureMeta } from "./api";
import { allowanceText, PERIOD_LABEL, type Period } from "../auth/format";
import { Switch } from "./ui";

const TIER_PERIODS: Period[] = ["day", "week", "month", "lifetime", "custom"];
const PLAN_PERIODS: Period[] = ["term", "day", "week", "month", "lifetime", "custom"];

export const DEFAULT_ALLOWANCE: Allowance = { enabled: true, limit: null, period: "month", custom_days: null };

export default function AllowanceEditor({
  features,
  value,
  onChange,
  mode,
  compare,
  idPrefix,
}: {
  features: Record<string, FeatureMeta>;
  value: Record<string, Allowance>;
  onChange: (next: Record<string, Allowance>) => void;
  mode: "plan" | "tier";
  /** Shown under each feature for reference, e.g. the other tier's or Free's value. */
  compare?: { label: string; values: Record<string, Allowance> };
  idPrefix: string;
}) {
  const periods = mode === "plan" ? PLAN_PERIODS : TIER_PERIODS;
  const set = (key: string, patch: Partial<Allowance>) => {
    const cur = value[key] ?? (mode === "plan" ? { ...DEFAULT_ALLOWANCE, period: "term" as Period } : DEFAULT_ALLOWANCE);
    const next = { ...cur, ...patch };
    if (next.period !== "custom") next.custom_days = null;
    else if (patch.period === "custom" && !next.custom_days) next.custom_days = 30;
    onChange({ ...value, [key]: next });
  };
  const toggleInclude = (key: string, on: boolean) => {
    const next = { ...value };
    if (on) next[key] = { ...DEFAULT_ALLOWANCE, period: "term", limit: compare?.values[key]?.limit ?? null };
    else delete next[key];
    onChange(next);
  };
  const inc = mode === "plan";

  return (
    <div className="ad-allow" role="group" aria-label="Allowances per feature">
      <div className={"ad-allow-row ad-allow-head" + (inc ? " has-include" : "")} aria-hidden="true">
        {inc && <span>In this plan</span>}
        <span>Feature</span>
        <span>On</span>
        <span>Limit</span>
        <span>Resets</span>
        <span>Every</span>
      </div>
      {Object.entries(features).map(([key, meta]) => {
        const included = !inc || key in value;
        const a = value[key] ?? (inc ? undefined : DEFAULT_ALLOWANCE);
        const id = `${idPrefix}-${key}`;
        const cls =
          "ad-allow-row" + (inc ? " has-include" : "") + (!included ? " is-excluded" : a && !a.enabled ? " is-off" : "");
        return (
          <div key={key} className={cls}>
            {inc && (
              <div className="ad-allow-include">
                <Switch checked={included} onChange={(v) => toggleInclude(key, v)} label={`Include ${meta.label} in this plan`} hideLabel />
              </div>
            )}
            <div className="ad-allow-name">
              <strong>
                {meta.label}
                {!meta.metered && <span className="ad-tag">not counted</span>}
              </strong>
              <span>{meta.help}</span>
              {compare && (
                <em>
                  {inc && !included ? `Stays on ${compare.label}` : compare.label}:{" "}
                  {compare.values[key] ? allowanceText(compare.values[key]) : "Unlimited"}
                </em>
              )}
            </div>
            {included && a ? (
              <div className="ad-allow-fields">
                <div>
                  <Switch checked={a.enabled} onChange={(v) => set(key, { enabled: v })} label={`${meta.label} on`} hideLabel />
                </div>
                <div>
                  <label className="ad-mini" htmlFor={`${id}-limit`}>
                    Limit
                  </label>
                  <div className="ad-unit has-post">
                    <input
                      id={`${id}-limit`}
                      type="number"
                      min={0}
                      max={1000000}
                      step={1}
                      inputMode="numeric"
                      placeholder="Unlimited"
                      value={a.limit ?? ""}
                      disabled={!a.enabled}
                      aria-label={`${meta.label} limit, empty for unlimited`}
                      onChange={(e) => {
                        const raw = e.target.value;
                        if (raw === "") return set(key, { limit: null });
                        const v = Math.floor(Number(raw));
                        if (Number.isFinite(v) && v >= 0) set(key, { limit: v });
                      }}
                    />
                    <span className="post">uses</span>
                  </div>
                </div>
                <div>
                  <label className="ad-mini" htmlFor={`${id}-period`}>
                    Resets
                  </label>
                  {a.limit === null ? (
                    <span className="ad-allow-na">No limit, nothing to reset</span>
                  ) : (
                    <select
                      id={`${id}-period`}
                      value={a.period}
                      disabled={!a.enabled}
                      aria-label={`${meta.label} reset period`}
                      onChange={(e) => set(key, { period: e.target.value as Period })}
                    >
                      {periods.map((p) => (
                        <option key={p} value={p}>
                          {PERIOD_LABEL[p]}
                        </option>
                      ))}
                      {!periods.includes(a.period) && <option value={a.period}>{PERIOD_LABEL[a.period]}</option>}
                    </select>
                  )}
                </div>
                <div>
                  {a.limit !== null && a.period === "custom" ? (
                    <>
                      <label className="ad-mini" htmlFor={`${id}-days`}>
                        Every
                      </label>
                      <div className="ad-unit has-post">
                        <input
                          id={`${id}-days`}
                          type="number"
                          min={1}
                          max={3650}
                          inputMode="numeric"
                          value={a.custom_days ?? ""}
                          disabled={!a.enabled}
                          aria-label={`${meta.label}: reset every how many days`}
                          onChange={(e) => {
                            const v = Math.floor(Number(e.target.value));
                            set(key, { custom_days: Number.isFinite(v) && v > 0 ? v : null });
                          }}
                        />
                        <span className="post">days</span>
                      </div>
                    </>
                  ) : null}
                </div>
              </div>
            ) : (
              <div className="ad-allow-fields">
                <div />
                <div />
                <div />
                <div />
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}
