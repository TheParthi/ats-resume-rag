// Tiny dependency-free SVG charts for the admin panel. One series per chart, one hue (ink), a recessive
// grid, a hover tooltip per bar, and the numbers available as a table for screen readers and checking.
import { useEffect, useId, useRef, useState } from "react";

/** The element's current width, so the SVG is drawn at real pixels and its text stays 11px. */
function useWidth<T extends HTMLElement>(fallback = 640) {
  const ref = useRef<T>(null);
  const [w, setW] = useState(fallback);
  useEffect(() => {
    const el = ref.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(([e]) => setW(Math.max(200, Math.round(e.contentRect.width))));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  return [ref, w] as const;
}

function niceMax(v: number): number {
  if (v <= 4) return Math.max(1, Math.ceil(v));
  const p = 10 ** Math.floor(Math.log10(v));
  const n = v / p;
  const step = n <= 1 ? 1 : n <= 2 ? 2 : n <= 5 ? 5 : 10;
  return step * p;
}

export function shortDay(d: string): string {
  const dt = new Date(d + "T00:00:00Z");
  return Number.isNaN(dt.getTime()) ? d : dt.toLocaleDateString(undefined, { day: "numeric", month: "short", timeZone: "UTC" });
}

export function BarChart({
  points,
  label,
  format = (v) => v.toLocaleString(),
  height = 150,
  showTotal = true,
}: {
  points: { x: string; y: number }[];
  /** What the chart shows, e.g. "Sign-ups per day". */
  label: string;
  format?: (v: number) => string;
  height?: number;
  showTotal?: boolean;
}) {
  const [hover, setHover] = useState<number | null>(null);
  const tid = useId();
  const [box, W] = useWidth<HTMLDivElement>();
  const H = height;
  const top = 8;
  const bottom = 22;
  const maxRaw = Math.max(0, ...points.map((p) => p.y));
  const left = Math.max(28, format(niceMax(maxRaw)).length * 6.5 + 10); // room for the widest axis label
  const plotH = H - top - bottom;
  const plotW = W - left;
  const max = niceMax(Math.max(0, ...points.map((p) => p.y)));
  const slot = plotW / Math.max(1, points.length);
  const gap = Math.min(2, slot * 0.25);
  const bw = Math.max(1, slot - gap);
  const total = points.reduce((s, p) => s + p.y, 0);
  const ticks = [0, max / 2, max];
  const labelIdx = points.length <= 1 ? [0] : [0, Math.floor((points.length - 1) / 2), points.length - 1];

  return (
    <div className="ad-chart" ref={box}>
      {showTotal && (
        <p className="ad-chart-total">
          <strong>{format(total)}</strong>in {points.length} days
        </p>
      )}
      <div className="ad-chart-plot">
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-labelledby={tid} width={W} height={H}>
        <title id={tid}>
          {label}: {format(total)} in total over {points.length} days, highest {format(Math.max(0, ...points.map((p) => p.y)))} in a day.
        </title>
        {ticks.map((t) => {
          const y = top + plotH - (t / max) * plotH;
          return (
            <g key={t}>
              <line className="grid" x1={left} x2={W} y1={y} y2={y} />
              <text className="axis" x={left - 6} y={y + 4} textAnchor="end">
                {Number.isInteger(t) ? format(t) : ""}
              </text>
            </g>
          );
        })}
        {points.map((p, i) => {
          const h = p.y > 0 ? Math.max(2, (p.y / max) * plotH) : 0;
          const x = left + i * slot + gap / 2;
          return (
            <g key={p.x} onMouseEnter={() => setHover(i)} onMouseLeave={() => setHover(null)}>
              <rect className="ad-bar-hit" x={left + i * slot} y={top} width={slot} height={plotH} />
              {h > 0 ? (
                <rect className="ad-bar" x={x} y={top + plotH - h} width={bw} height={h} rx={Math.min(2, bw / 2)} />
              ) : (
                <rect className="ad-bar is-zero" x={x} y={top + plotH - 1} width={bw} height={1} />
              )}
            </g>
          );
        })}
        {labelIdx.map((i) =>
          points[i] ? (
            <text
              key={i}
              className="axis"
              x={left + i * slot + slot / 2}
              y={H - 6}
              textAnchor={i === 0 ? "start" : i === points.length - 1 ? "end" : "middle"}
            >
              {shortDay(points[i].x)}
            </text>
          ) : null,
        )}
      </svg>
      {hover !== null && points[hover] && (
        <div
          className="ad-tip"
          style={{
            left: Math.min(W - 60, Math.max(60, left + hover * slot + slot / 2)),
            top: top + plotH - (points[hover].y / max) * plotH,
          }}
          aria-hidden="true"
        >
          {shortDay(points[hover].x)}: <strong>{format(points[hover].y)}</strong>
        </div>
      )}
      </div>
      <details className="ad-table-toggle">
        <summary>Show as a table</summary>
        <div className="ad-table-wrap">
          <table className="ad-table">
            <thead>
              <tr>
                <th scope="col">Day (UTC)</th>
                <th scope="col" className="num">
                  {label}
                </th>
              </tr>
            </thead>
            <tbody>
              {points
                .filter((p) => p.y > 0)
                .map((p) => (
                  <tr key={p.x}>
                    <td>{shortDay(p.x)}</td>
                    <td className="num">{format(p.y)}</td>
                  </tr>
                ))}
              {points.every((p) => p.y === 0) && (
                <tr>
                  <td colSpan={2} className="muted">
                    Nothing in this period.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </details>
    </div>
  );
}
