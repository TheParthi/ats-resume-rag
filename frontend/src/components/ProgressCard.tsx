import { useEffect, useState } from "react";

const R = 52;
const LENGTH = 2 * Math.PI * R;

/** Percentage circle. `value` = a real percentage; otherwise it moves from `from`
    towards `to` by itself, for steps whose exact progress the server can't report. */
export default function ProgressCard({
  label,
  value,
  from = 0,
  to = 100,
  seconds = 3,
}: {
  label: string;
  value?: number;
  from?: number;
  to?: number;
  seconds?: number;
}) {
  const [auto, setAuto] = useState(from);
  useEffect(() => {
    const start = performance.now();
    const t = setInterval(() => {
      const s = (performance.now() - start) / 1000;
      setAuto(from + (to - from) * (1 - Math.exp((-1.6 * s) / seconds)));
    }, 80);
    return () => clearInterval(t);
  }, [from, to, seconds]);
  const percent = Math.round(value ?? auto);
  return (
    <div className="card working">
      <div className="working-ring" role="progressbar" aria-label={label} aria-valuenow={percent}
        aria-valuemin={0} aria-valuemax={100}>
        <svg viewBox="0 0 120 120" aria-hidden="true">
          <circle cx="60" cy="60" r={R} className="track" />
          <circle cx="60" cy="60" r={R} className="value" strokeDasharray={LENGTH}
            strokeDashoffset={LENGTH * (1 - percent / 100)} />
        </svg>
        <span>{percent}%</span>
      </div>
      <strong>{label}</strong>
    </div>
  );
}
