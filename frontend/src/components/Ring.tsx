// A circular progress "donut" used for ATS score and job-fit %.
export function tone(v: number): string {
  if (v >= 75) return "var(--green)";
  if (v >= 50) return "var(--amber)";
  return "var(--red)";
}

export default function Ring({ value, label }: { value: number; label: string }) {
  const r = 46;
  const c = 2 * Math.PI * r;
  const clamped = Math.max(0, Math.min(100, value));
  const off = c * (1 - clamped / 100);
  const color = tone(clamped);
  return (
    <svg className="ring" viewBox="0 0 120 120" width="118" height="118">
      <circle cx="60" cy="60" r={r} className="ring-track" />
      <circle
        cx="60"
        cy="60"
        r={r}
        className="ring-value"
        transform="rotate(-90 60 60)"
        style={{ stroke: color, strokeDasharray: c, strokeDashoffset: off }}
      />
      <text x="60" y="56" className="ring-num" style={{ fill: color }}>
        {value}
        <tspan className="ring-pct">%</tspan>
      </text>
      <text x="60" y="80" className="ring-label">
        {label}
      </text>
    </svg>
  );
}
