// Pick a template with your own resume in it. Single-column designs (what tracking systems
// read most reliably) come first; two-column ones are available with a plain warning.
import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { Paper } from "../../builder/Paper";
import { ResumePreview } from "../../builder/templates";
import { TEMPLATE_SPECS, DEFAULT_TEMPLATE_ID, isAtsSafe, type TemplateSpec } from "../../builder/templateSpecs";
import { templateFacts } from "../../components/studio/facts";
import { IconArrow, IconCheck, IconShield } from "../../components/icons";
import { IconWarn } from "../../components/report/icons";
import type { StructuredResume } from "../../journeyApi";
import { Busy, ErrorNote, StepHead, Unavailable } from "../bits";
import { useCarried } from "../useCarried";
import { useJourney } from "../state";
import "../../builder/resume.css";

const FIRST = 9;

function Thumb({ resume, spec }: { resume: StructuredResume; spec: TemplateSpec }) {
  const ref = useRef<HTMLDivElement>(null);
  const [seen, setSeen] = useState(() => typeof IntersectionObserver === "undefined");
  useEffect(() => {
    const el = ref.current;
    if (!el || seen) return;
    const io = new IntersectionObserver((e) => e.some((x) => x.isIntersecting) && setSeen(true), { rootMargin: "300px 0px" });
    io.observe(el);
    return () => io.disconnect();
  }, [seen]);
  return (
    <div ref={ref} className="jy-thumb" aria-hidden="true">
      {seen ? (
        <div className="jy-thumb-in">
          <Paper mode="width">
            <ResumePreview data={resume} templateId={spec.id} />
          </Paper>
        </div>
      ) : (
        <div className="jy-thumb-ghost" />
      )}
    </div>
  );
}

export default function TemplateStep() {
  const { s, update, advance, go } = useJourney();
  const carried = useCarried();
  const [all, setAll] = useState(false);
  const [twoCol, setTwoCol] = useState(false);
  const chosen = s.templateId ?? null;

  const safe = TEMPLATE_SPECS.filter(isAtsSafe);
  const pool = twoCol ? TEMPLATE_SPECS : safe;
  const shown = all ? pool : pool.slice(0, FIRST);
  const recheck = s.cache.recheck;

  return (
    <section aria-labelledby="jy-tp-title">
      <StepHead
        id="jy-tp-title"
        title="Choose a template"
        lede={
          carried.version === "optimized"
            ? `Shown with your optimised resume (${s.accepted?.changeIds.length ?? 0} accepted ${s.accepted?.changeIds.length === 1 ? "change" : "changes"}).`
            : "Shown with your original resume, unchanged."
        }
      />

      {recheck && (
        <p className="jy-recheck">
          <IconCheck width={16} height={16} /> Re-checked with your choices: ATS compatibility {recheck.ats_compatibility.score ?? "–"}, resume quality{" "}
          {recheck.resume_quality.score ?? "–"}
          {recheck.match ? `, job fit ${recheck.match.fit ?? "–"}%` : ""}.
        </p>
      )}

      {carried.state === "loading" && <Busy label="Laying out your resume for the templates…" />}
      {carried.state === "error" && <ErrorNote message={carried.error ?? "Something went wrong."} onRetry={carried.retry} />}
      {carried.state === "unavailable" && (
        <Unavailable what="Loading your resume into templates">
          <p>
            The server can’t yet turn your uploaded resume into builder sections. You can still pick a template in the{" "}
            <Link to="/templates">template gallery</Link> and type your details in the <Link to="/builder">builder</Link>.
          </p>
          <div className="jy-actions">
            <button type="button" className="jy-btn" onClick={() => go("jobs")}>
              Skip to jobs
            </button>
          </div>
        </Unavailable>
      )}

      {carried.resume && (
        <>
          <div className="jy-tp-bar">
            <p>
              <IconShield width={16} height={16} /> {safe.length} single-column templates that tracking systems read top to bottom.
            </p>
            <label className="jy-check">
              <input type="checkbox" checked={twoCol} onChange={(e) => setTwoCol(e.target.checked)} />
              Include two-column designs
            </label>
          </div>
          {twoCol && (
            <p className="jy-fine">
              <IconWarn width={14} height={14} /> Some older tracking systems read two columns across, mixing your sections. Prefer one column when applying
              online.
            </p>
          )}
          <ul className="jy-tps" role="list">
            {shown.map((spec) => {
              const f = templateFacts(spec);
              const on = (chosen ?? "") === spec.id;
              return (
                <li key={spec.id}>
                  <button
                    type="button"
                    className={"jy-tp" + (on ? " is-on" : "")}
                    aria-pressed={on}
                    onClick={() => update((p) => ({ ...p, templateId: spec.id }))}
                  >
                    <Thumb resume={carried.resume!} spec={spec} />
                    <span className="jy-tp-name">
                      {spec.name}
                      {on && (
                        <span className="jy-tp-chosen">
                          <IconCheck width={14} height={14} /> Chosen
                        </span>
                      )}
                    </span>
                    <span className="jy-tp-facts">
                      {f.layout}, {f.type.toLowerCase()}
                      {!f.safe && <strong>, two columns</strong>}
                    </span>
                  </button>
                </li>
              );
            })}
          </ul>
          {!all && pool.length > FIRST && (
            <button type="button" className="jy-btn is-quiet jy-more" onClick={() => setAll(true)}>
              Show all {pool.length} templates
            </button>
          )}
          <div className="jy-actions is-sticky">
            <button
              type="button"
              className="jy-btn is-primary"
              disabled={!chosen}
              onClick={() => advance("template", "build")}
            >
              {chosen ? "Continue to build" : "Pick a template to continue"} <IconArrow width={17} height={17} />
            </button>
            {!chosen && (
              <button
                type="button"
                className="jy-btn is-quiet"
                onClick={() => {
                  update((p) => ({ ...p, templateId: DEFAULT_TEMPLATE_ID }));
                  advance("template", "build");
                }}
              >
                Use the default ({TEMPLATE_SPECS.find((t) => t.id === DEFAULT_TEMPLATE_ID)?.name})
              </button>
            )}
          </div>
        </>
      )}
    </section>
  );
}
