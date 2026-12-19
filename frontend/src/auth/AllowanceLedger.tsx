// What is left of each allowance, as a ledger: one row per metered feature with the number left set large,
// a meter, and when it starts again. Features without a count (upload, job search…) are listed after it.
// Used on /account and in the admin user view.
import type { FeatureUsage } from "./AuthContext";
import { perPeriod, resetText } from "./format";
import "./ledger.css";

function Row({ f }: { f: FeatureUsage }) {
  const unlimited = f.limit === null;
  const used = f.used ?? 0;
  const left = f.remaining ?? 0;
  const out = !unlimited && left === 0;
  const notIncluded = !unlimited && f.limit === 0;
  const state = !f.enabled ? "off" : notIncluded ? "none" : out ? "out" : unlimited ? "unlimited" : "ok";
  const pct = unlimited || !f.limit ? 0 : Math.min(100, (used / f.limit) * 100);

  return (
    <li className={"lg-row lg-" + state}>
      <div className="lg-name">
        <span className="lg-label">{f.label}</span>
        <span className="lg-source">{f.source}</span>
      </div>
      <div className="lg-figure">
        {state === "off" ? (
          <span className="lg-word">Switched off</span>
        ) : state === "none" ? (
          <span className="lg-word">Not included</span>
        ) : unlimited ? (
          <span className="lg-word">Unlimited</span>
        ) : (
          <>
            <span className="lg-num">{left.toLocaleString()}</span>
            <span className="lg-of">
              left of {f.limit!.toLocaleString()} {perPeriod(f.period, f.custom_days)}
            </span>
          </>
        )}
      </div>
      <div className="lg-meter-wrap">
        {state === "ok" || state === "out" ? (
          <div
            className="lg-meter"
            role="meter"
            aria-label={`${f.label}: ${used} of ${f.limit} used`}
            aria-valuemin={0}
            aria-valuemax={f.limit!}
            aria-valuenow={Math.min(used, f.limit!)}
          >
            <span style={{ transform: `scaleX(${pct / 100})` }} />
          </div>
        ) : null}
        <span className="lg-reset">
          {state === "off"
            ? "The site owner has paused this for everyone."
            : state === "none"
              ? "Sign in or choose a plan that includes it."
              : out
                ? `Used up. ${resetText(f)}`
                : unlimited
                  ? f.used != null
                    ? `${used.toLocaleString()} used`
                    : "No limit"
                  : `${used.toLocaleString()} used. ${resetText(f)}`}
        </span>
      </div>
    </li>
  );
}

export default function AllowanceLedger({ features, compact = false }: { features: FeatureUsage[]; compact?: boolean }) {
  const counted = (f: FeatureUsage) => f.metered || f.limit !== null;
  const metered = features.filter(counted);
  const always = features.filter((f) => !counted(f));
  return (
    <div className={"lg" + (compact ? " lg-compact" : "")}>
      <ul className="lg-rows">
        {metered.map((f) => (
          <Row key={f.feature} f={f} />
        ))}
      </ul>
      {always.length > 0 && (
        <p className="lg-always">
          <span>Also included, not counted:</span>{" "}
          {always.map((f, i) => (
            <span key={f.feature} className={f.enabled ? "" : "lg-always-off"}>
              {f.label}
              {!f.enabled && " (switched off)"}
              {i < always.length - 1 ? ", " : "."}
            </span>
          ))}
        </p>
      )}
    </div>
  );
}
