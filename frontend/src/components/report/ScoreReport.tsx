import type { CSSProperties } from "react";
import { Link } from "react-router-dom";
import type { Check, ParseResult, ScoreResult } from "../../api";
import { IconCheck } from "../icons";
import { IconQuote, IconWarn } from "./icons";
import { useCountUp } from "./motion";
import { BAND_WORD, band, deduction, lostChecks, passedChecks, slug, verdict, type Dim } from "./score";

/* ---- The reading: score, ruler, verdict ---------------------------------- */

export function ScoreHero({ score, dims, file }: { score: ScoreResult; dims: Dim[]; file?: ParseResult | null }) {
  const value = score.ats_score;
  const shown = useCountUp(value);
  const losses = dims.reduce((n, d) => n + lostChecks(d).length, 0);
  const lossDims = dims.filter((d) => lostChecks(d).length > 0).length;
  const scored = dims.filter((d) => d.score !== null).length;
  return (
    <section className="az-hero" aria-labelledby="az-hero-title">
      <h2 id="az-hero-title" className="az-sr">Your ATS score</h2>
      <div className="az-hero-grid">
        <div className="az-numeral" data-band={value === null ? undefined : band(value)}>
          {value === null ? (
            <span className="az-num">
              <span className="az-num-in">–</span>
            </span>
          ) : (
            <span className="az-num" aria-label={`${value} out of 100`} role="img">
              <span className="az-num-in" aria-hidden="true">
                <span className="az-num-ghost">{value}</span>
                <span>{shown}</span>
              </span>
            </span>
          )}
          <span className="az-num-label">
            ATS compatibility<span className="az-of">, out of 100</span>
          </span>
        </div>
        <div className="az-verdict">
          {value === null ? (
            <p className="az-verdict-line">{score.categories[0]?.detail ?? "This resume couldn't be scored."}</p>
          ) : (
            <p className="az-verdict-line">{verdict(value)}</p>
          )}
          <p className="az-verdict-sub">
            {losses > 0
              ? `${losses} ${losses === 1 ? "check" : "checks"} cost points in ${lossDims} of ${scored} scores. Each one is listed below with the line it came from and how to fix it.`
              : `Nothing cost points in the ${scored} scores that apply.`}
          </p>
          {file?.warnings && file.warnings.length > 0 && (
            <ul className="az-warnings">
              {file.warnings.map((w) => (
                <li key={w.code}>
                  <IconWarn width={16} height={16} /> {w.message}
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>
      {value !== null && (
        <div className="az-ruler" style={{ "--v": value } as CSSProperties} aria-hidden="true">
          <span className="az-ruler-track">
            <i className="az-ruler-fill" />
          </span>
          <span className="az-ruler-mark">
            <i />
          </span>
          <span className="az-ruler-ticks">
            <b style={{ "--t": 0 } as CSSProperties}>Weak</b>
            <b style={{ "--t": 50 } as CSSProperties}>
              Fair <span>50+</span>
            </b>
            <b style={{ "--t": 75 } as CSSProperties}>
              Strong <span>75+</span>
            </b>
            <b className="az-ruler-end">100</b>
          </span>
        </div>
      )}
    </section>
  );
}

/* ---- The six scores at a glance ------------------------------------------ */

export function Dimensions({ dims }: { dims: Dim[] }) {
  return (
    <section className="az-block" aria-labelledby="az-dims-title">
      <header className="az-block-head">
        <h2 id="az-dims-title">Six separate scores</h2>
        <p>Each one is scored on its own. None of them predicts whether you will be hired.</p>
      </header>
      <ol className="az-dims">
        {dims.map((d, i) => {
          const lost = lostChecks(d).length;
          const b = d.score === null ? null : band(d.score);
          return (
            <li key={d.name} className="az-dim" data-band={b ?? "none"} style={{ "--i": i, "--v": d.score ?? 0 } as CSSProperties}>
              <span className="az-dim-name">{d.name}</span>
              {d.score !== null ? (
                <span className="az-dim-score">
                  {d.score}
                  <span className="az-sr"> out of 100, {BAND_WORD[b!]}</span>
                </span>
              ) : (
                <span className="az-dim-na">{d.state === "not_applicable" ? "Needs a job description" : "Not scored"}</span>
              )}
              <span className="az-dim-bar" aria-hidden="true">
                <i />
              </span>
              <span className="az-dim-detail">
                {d.detail}
                {d.fromMatch && <span className="az-dim-from"> From the job match.</span>}
              </span>
              {d.name === "Keyword relevance" && d.score !== null && lost === 0 && (
                <Link className="az-dim-jump" to="/keywords">
                  Word-by-word gap
                </Link>
              )}
              {lost > 0 && (
                <a className="az-dim-jump" href={"#" + slug(d.name)}>
                  {lost} {lost === 1 ? "fix" : "fixes"}
                </a>
              )}
            </li>
          );
        })}
      </ol>
    </section>
  );
}

/* ---- Why points were lost ------------------------------------------------ */

export function Losses({ dims }: { dims: Dim[] }) {
  const withChecks = dims.filter((d) => d.score !== null && (d.checks?.length ?? 0) > 0);
  if (withChecks.length === 0) return null;
  const clean = withChecks.filter((d) => lostChecks(d).length === 0);
  const lossy = withChecks.filter((d) => lostChecks(d).length > 0);
  return (
    <section className="az-block" aria-labelledby="az-loss-title">
      <header className="az-block-head">
        <h2 id="az-loss-title">Why points were lost</h2>
        <p>
          Points are taken off a score. Penalties, shown as a percentage, reduce the whole score. Quoted lines are
          what we read in your file.
        </p>
      </header>

      {lossy.map((d) => {
        const lost = lostChecks(d);
        const passed = passedChecks(d);
        return (
          <article key={d.name} id={slug(d.name)} className="az-loss-group" tabIndex={-1}>
            <h3 className="az-loss-dim">
              <span>{d.name}</span>
              <span className="az-loss-dim-score" data-band={band(d.score!)}>
                {d.score}
              </span>
            </h3>
            <ol className="az-losses">
              {lost.map((k, i) => (
                <li key={i} className={"az-loss" + (k.kind === "penalty" ? " is-penalty" : "")}>
                  <span className="az-loss-amt">
                    <span className="az-minus">−</span>
                    {deduction(k).slice(1)}
                    <span className="az-sr">{k.kind === "penalty" ? " penalty" : " points"}</span>
                  </span>
                  <div className="az-loss-body">
                    <p className="az-loss-reason">{k.reason}</p>
                    {k.evidence.length > 0 && (
                      <ul className="az-quotes" aria-label="From your resume">
                        {k.evidence.map((e, n) => (
                          <li key={n}>
                            <IconQuote width={14} height={14} />
                            <span>{e}</span>
                          </li>
                        ))}
                      </ul>
                    )}
                    {k.fix && (
                      <p className="az-fix">
                        <strong>Fix</strong> {k.fix}
                      </p>
                    )}
                  </div>
                </li>
              ))}
            </ol>
            {passed.length > 0 && <Passed checks={passed} />}
          </article>
        );
      })}

      {clean.length > 0 && (
        <ul className="az-clean">
          {clean.map((d) => (
            <li key={d.name}>
              <IconCheck width={16} height={16} />
              <span>
                <strong>{d.name}</strong> lost no points. All {d.checks!.length} checks passed.
              </span>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function Passed({ checks }: { checks: Check[] }) {
  return (
    <details className="az-passed">
      <summary>
        {checks.length} {checks.length === 1 ? "check" : "checks"} passed
      </summary>
      <ul>
        {checks.map((k, i) => (
          <li key={i}>
            <IconCheck width={15} height={15} /> {k.reason}
          </li>
        ))}
      </ul>
    </details>
  );
}

/* ---- AI wording suggestions ---------------------------------------------- */

export function Suggestions({ items }: { items: string[] }) {
  if (items.length === 0) return null;
  return (
    <section className="az-block" aria-labelledby="az-sug-title">
      <header className="az-block-head">
        <h2 id="az-sug-title">Wording suggestions</h2>
        <p>Written by AI from your resume text. They never change a score.</p>
      </header>
      <ul className="az-sugs">
        {items.map((s, i) => {
          // Most suggestions start with the quoted resume line they are about.
          const m = /^\s*[“"]([^”"]{2,})[”"]\s*(.+)$/s.exec(s);
          return (
            <li key={i}>
              {m ? (
                <>
                  <span className="az-sug-line">
                    <IconQuote width={14} height={14} />
                    <span>{m[1]}</span>
                  </span>
                  <span className="az-sug-text">{m[2]}</span>
                </>
              ) : (
                <span className="az-sug-text">{s}</span>
              )}
            </li>
          );
        })}
      </ul>
    </section>
  );
}
