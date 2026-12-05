import { useState } from "react";
import { getScoreMethod, type ScoreMethod as Method } from "../api";
import { IconPlus } from "./report/icons";

/** "How these scores work": the published formula, loaded only when opened. */
export default function ScoreMethod() {
  const [m, setM] = useState<Method | null>(null);
  const [err, setErr] = useState(false);

  function load(open: boolean) {
    if (open && !m) {
      setErr(false);
      getScoreMethod().then(setM).catch(() => setErr(true));
    }
  }

  return (
    <details className="score-method az-method" onToggle={(e) => load((e.target as HTMLDetailsElement).open)}>
      <summary>
        <span className="az-method-title">How these scores work</span>
        <span className="az-method-sub">The published formula: every check, its points, and every penalty.</span>
        <IconPlus className="az-method-icon" width={20} height={20} />
      </summary>
      {err && <p className="az-method-msg">The method couldn't be loaded right now. Close this and open it again to retry.</p>}
      {!m && !err && <p className="az-method-msg" role="status">Loading the method…</p>}
      {m && (
        <div className="az-method-body">
          <p className="az-method-how">{m.how}</p>
          <div className="az-method-dims">
            {Object.entries(m.dimensions).map(([name, d]) => (
              <section key={name} className="az-method-dim">
                <h3>{name}</h3>
                <ul>
                  {d.points.map(([p, what]) => (
                    <li key={what}>
                      <span>{what}</span>
                      <strong>{p}</strong>
                    </li>
                  ))}
                  {d.penalties?.map(([p, what]) => (
                    <li key={what} className="is-penalty">
                      <span>{what}</span>
                      <strong>−{p}%</strong>
                    </li>
                  ))}
                </ul>
                {d.cap && <p className="az-method-meta">{d.cap}</p>}
                {d.needs && <p className="az-method-meta">Needs: {d.needs}</p>}
              </section>
            ))}
          </div>
          <p className="az-method-meta">
            Not scored: {m.not_scored.join(", ")}. Method version {m.version}.
          </p>
        </div>
      )}
    </details>
  );
}
