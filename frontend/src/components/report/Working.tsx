import type { CSSProperties } from "react";
import { useAutoProgress } from "./motion";
import "./report.css";

/** The shared "working" state for the tool pages: a big percentage and a reading rule
    that fills from the left. Same percentage logic as ProgressCard. */
export default function Working({
  label,
  note,
  value,
  from = 0,
  to = 100,
  seconds = 3,
}: {
  label: string;
  note?: string;
  value?: number;
  from?: number;
  to?: number;
  seconds?: number;
}) {
  const percent = useAutoProgress(from, to, seconds, value);
  return (
    <div
      className="rp-working"
      role="progressbar"
      aria-label={label}
      aria-valuenow={percent}
      aria-valuemin={0}
      aria-valuemax={100}
      style={{ "--rp-p": percent / 100 } as CSSProperties}
    >
      <div className="rp-working-top">
        <span className="rp-working-num" aria-hidden="true">
          {percent}
          <small>%</small>
        </span>
        <span className="rp-working-text">
          <strong>{label}</strong>
          {note && <span>{note}</span>}
        </span>
      </div>
      <span className="rp-working-rule" aria-hidden="true">
        <i />
      </span>
    </div>
  );
}
