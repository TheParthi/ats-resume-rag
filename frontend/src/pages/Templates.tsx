import { useLayoutEffect, useMemo, useRef, useState, type CSSProperties } from "react";
import { Link } from "react-router-dom";
import { ResumePreview } from "../builder/templates";
import { Paper } from "../builder/Paper";
import {
  TEMPLATE_SPECS,
  DEFAULT_TEMPLATE_ID,
  getSpec,
  isTemplateId,
  type TemplateSpec,
} from "../builder/templateSpecs";
import { atsResult, ATS_CHECKED_AT, VERDICT_LABEL, type AtsResult } from "../builder/atsResults";
import { TPL_KEY } from "../builder/versions";
import { sampleResume, type TemplateId } from "../builder/model";
import LazySheet from "../components/studio/LazySheet";
import { templateFacts } from "../components/studio/facts";
import { prefersStill } from "../components/studio/useMedia";
import { IconArrow, IconCheck, IconShield } from "../components/icons";
import { IconAlert, IconInfo } from "../builder/icons";
import { IconChevronLeft, IconChevronRight, IconClose, IconColumns, IconExpand } from "../components/studio/icons";
import "../builder/resume.css";
import "./templates.css";

// Filters. How each one is defined (an honest mapping onto the template specs; only
// "ATS-friendly" comes from a test, the rest are groupings of the existing categories):
// - ATS-friendly : the template's verdict in builder/templateAts.json is "ats-safe", i.e. it
//                  passed the real PDF export test (scripts/template-export-test.mjs).
// - Modern, Minimal, Technical : that category in templateSpecs.ts.
// - Professional : the Professional and Executive categories.
// - Creative     : the Creative and Two-Column categories (the sidebar designs).
// - Graduate     : one-column designs from ATS-Optimized, Minimal and Modern with normal or airy
//                  spacing, so a short first resume fills the page. A recommendation, not a
//                  separate design.
// - Experienced  : Professional, Executive and every compact-density design, which leave room
//                  for several roles.
type Filter = "All" | "ATS-friendly" | "Modern" | "Minimal" | "Professional" | "Technical" | "Graduate" | "Experienced" | "Creative";
const FILTERS: Filter[] = ["All", "ATS-friendly", "Modern", "Minimal", "Professional", "Technical", "Graduate", "Experienced", "Creative"];
const isSidebar = (s: TemplateSpec) => s.layout === "sidebar-left" || s.layout === "sidebar-right";
const tested = (s: TemplateSpec) => atsResult(s.id)?.verdict === "ats-safe";
const MATCH: Record<Filter, (s: TemplateSpec) => boolean> = {
  All: () => true,
  "ATS-friendly": tested,
  Modern: (s) => s.category === "Modern",
  Minimal: (s) => s.category === "Minimal",
  Professional: (s) => s.category === "Professional" || s.category === "Executive",
  Technical: (s) => s.category === "Technical",
  Graduate: (s) =>
    !isSidebar(s) && ["ATS-Optimized", "Minimal", "Modern"].includes(s.category) && s.density !== "compact",
  Experienced: (s) => s.category === "Professional" || s.category === "Executive" || s.density === "compact",
  Creative: (s) => s.category === "Creative" || s.category === "Two-Column",
};

/** The card/desk label for a template's tested ATS result. */
function AtsBadge({ r, long = false }: { r: AtsResult | null; long?: boolean }) {
  if (!r) {
    return (
      <span className="tp-verdict none">
        <IconInfo width={14} height={14} /> Not tested
      </span>
    );
  }
  return (
    <span className={"tp-verdict " + r.verdict}>
      {r.verdict === "ats-safe" ? <IconShield width={14} height={14} /> : <IconAlert width={14} height={14} />}
      {VERDICT_LABEL[r.verdict]}
      {long && <span className="tp-verdict-sub"> in our PDF test</span>}
    </span>
  );
}
const EASE = "cubic-bezier(0.16, 1, 0.3, 1)";

function loadTemplate(): TemplateId {
  try {
    const raw = localStorage.getItem(TPL_KEY);
    if (raw && isTemplateId(raw)) return raw;
  } catch {
    /* ignore unreadable storage */
  }
  return DEFAULT_TEMPLATE_ID;
}

/** How the sheet on the desk should arrive after a change. */
type Arrival = { from: DOMRect } | { step: 1 | -1 } | null;

export default function Templates() {
  const [selected, setSelected] = useState<TemplateId>(loadTemplate);
  const [filter, setFilter] = useState<Filter>("All");
  const [safeOnly, setSafeOnly] = useState(false);

  const deskSheet = useRef<HTMLDivElement>(null);
  const dockSheet = useRef<HTMLSpanElement>(null);
  const viewerSheet = useRef<HTMLDivElement>(null);
  const viewer = useRef<HTMLDialogElement>(null);
  const arrival = useRef<Arrival>(null);

  const pool = useMemo(() => (safeOnly ? TEMPLATE_SPECS.filter(tested) : TEMPLATE_SPECS), [safeOnly]);
  const shown = useMemo(() => {
    if (filter !== "All") return pool.filter(MATCH[filter]);
    // "All" opens with one design from each family, so the first rows show the range.
    const cats = [...new Set(TEMPLATE_SPECS.map((s) => s.category))];
    const firsts = cats.map((c) => pool.find((s) => s.category === c)).filter((s) => s !== undefined);
    return [...firsts, ...pool.filter((s) => !firsts.includes(s))];
  }, [filter, pool]);
  const counts = useMemo(() => new Map(FILTERS.map((f) => [f, pool.filter(MATCH[f]).length])), [pool]);

  const spec = getSpec(selected);
  const facts = templateFacts(spec);
  const result = atsResult(spec.id);

  function choose(id: TemplateId, how: Arrival) {
    if (id === selected) return;
    arrival.current = how;
    setSelected(id);
    try {
      localStorage.setItem(TPL_KEY, id);
    } catch {
      /* ignore */
    }
  }

  // Step through the templates currently on the rack (or all of them if the rack is empty).
  function step(dir: 1 | -1) {
    const list = shown.length ? shown : TEMPLATE_SPECS;
    const i = list.findIndex((s) => s.id === selected);
    const next = i === -1 ? list[0] : list[(i + dir + list.length) % list.length];
    choose(next.id, { step: dir });
  }

  // The signature moment: a chosen sheet is lifted off the rack and set down on the desk
  // (or into the dock on smaller screens). Transform only; skipped for reduced motion.
  useLayoutEffect(() => {
    const how = arrival.current;
    arrival.current = null;
    if (!how || prefersStill()) return;
    const candidates: (HTMLElement | null)[] = [
      viewer.current?.open ? viewerSheet.current : null,
      deskSheet.current,
      dockSheet.current,
    ];
    const target = candidates.find((el) => !!el && el.getBoundingClientRect().width > 0);
    if (!target?.animate) return;
    if ("from" in how) {
      const to = target.getBoundingClientRect();
      const s = how.from.width / to.width;
      target.animate(
        [
          { transform: `translate(${how.from.left - to.left}px, ${how.from.top - to.top}px) scale(${s})` },
          { transform: "none" },
        ],
        { duration: 900, easing: EASE },
      );
    } else {
      target.animate(
        [
          { transform: `translateX(${how.step * 28}px)`, opacity: 0 },
          { transform: "none", opacity: 1 },
        ],
        { duration: 280, easing: EASE },
      );
    }
  }, [selected]);

  function openViewer() {
    const d = viewer.current;
    if (d && !d.open) d.showModal?.();
  }

  const useLabel = `Use ${spec.name} in the builder`;

  return (
    <div className="tp">
      {/* ------------------------------------------------------------ HEAD */}
      <header className="tp-head">
        <h1 className="tp-title">
          <span className="ph-ln"><span>Pick the page</span></span>
          <span className="ph-ln"><span style={{ animationDelay: "170ms" } as CSSProperties}>they’ll read.</span></span>
        </h1>
        <p className="tp-lede">
          {TEMPLATE_SPECS.length} designs, each set on a real A4 page.
          <span className="tp-lede-more">
            {" "}One-column templates are the safest for applicant tracking systems. Two-column ones
            look sharper, but some older systems read them out of order.
          </span>
        </p>
      </header>

      {/* ------------------------------------------------------------ FILTER */}
      <div className="tp-bar">
        <div className="tp-cats" role="group" aria-label="Filter templates">
          {FILTERS.map((f) => (
            <button
              key={f}
              type="button"
              className="tp-cat"
              aria-pressed={filter === f}
              onClick={() => setFilter(f)}
            >
              {f}
              <span className="tp-n">{counts.get(f) ?? 0}</span>
            </button>
          ))}
        </div>
      </div>

      <div className="tp-body">
        {/* -------------------------------------------------------- DESK */}
        <aside className="tp-desk" aria-label="Selected template">
          <div className="tp-desk-row">
            <div>
              <p className="tp-desk-kicker">Selected</p>
              <h2 className="tp-desk-name">{spec.name}</h2>
            </div>
            <div className="tp-stepper">
              <button type="button" className="tp-icon-btn" onClick={() => step(-1)} aria-label="Previous template">
                <IconChevronLeft />
              </button>
              <button type="button" className="tp-icon-btn" onClick={() => step(1)} aria-label="Next template">
                <IconChevronRight />
              </button>
            </div>
          </div>
          <Link className="tp-use" to="/builder">
            {useLabel} <IconArrow width={17} height={17} />
          </Link>
          <div className="tp-tray">
            <div className="tp-desk-sheet" ref={deskSheet}>
              <Paper mode="width">
                <ResumePreview data={sampleResume} templateId={selected} />
              </Paper>
            </div>
          </div>
          <div className="tp-desk-meta">
            <p className="tp-facts">
              {spec.category}. {facts.layout}. {facts.type} type, {facts.spacing} spacing.
            </p>
            <div className={"tp-ats" + (result?.verdict === "ats-safe" ? " is-safe" : "")}>
              <AtsBadge r={result} long />
              <AtsFacts r={result} />
            </div>
          </div>
        </aside>

        {/* -------------------------------------------------------- RACK */}
        <section className="tp-rack" aria-label="Templates">
          <div className="tp-rack-head">
            <p className="tp-count" aria-live="polite">
              {shown.length} {shown.length === 1 ? "template" : "templates"}
              {filter !== "All" && <> in {filter}</>}
              {safeOnly && <>, tested ATS-safe only</>}
            </p>
            <button
              type="button"
              role="switch"
              aria-checked={safeOnly}
              className="tp-switch"
              onClick={() => setSafeOnly((v) => !v)}
            >
              <span className="tp-switch-track" aria-hidden="true"><span /></span>
              Tested ATS-safe only
            </button>
          </div>

          {shown.length === 0 ? (
            <div className="tp-empty">
              <h3>No {filter} template passed as ATS-safe.</h3>
              <p>
                {ATS_CHECKED_AT
                  ? `In our PDF export test none of the ${filter} designs read back fully in order. Show them anyway, or go back to the ones that passed.`
                  : "The PDF export test has not been run yet, so no template is marked ATS-safe."}
              </p>
              <div className="tp-empty-actions">
                <button type="button" className="tp-btn ink" onClick={() => setSafeOnly(false)}>
                  Show {filter} templates
                </button>
                <button type="button" className="tp-btn" onClick={() => setFilter("All")}>
                  See all ATS-safe templates
                </button>
              </div>
            </div>
          ) : (
            <ul className="tp-grid">
              {shown.map((t) => {
                const on = selected === t.id;
                const r = atsResult(t.id);
                return (
                  <li key={t.id}>
                    <button
                      type="button"
                      className="tp-item"
                      aria-pressed={on}
                      aria-label={`${t.name}, ${t.category}, ${r ? VERDICT_LABEL[r.verdict] + " in our PDF test" : "not tested"}${isSidebar(t) ? ", two columns" : ""}`}
                      onClick={(e) => {
                        const sheet = e.currentTarget.querySelector<HTMLElement>(".tp-sheet");
                        choose(t.id, sheet ? { from: sheet.getBoundingClientRect() } : null);
                      }}
                    >
                      <span className="tp-sleeve">
                        <span className="tp-sheet">
                          <LazySheet templateId={t.id} />
                        </span>
                      </span>
                      <span className="tp-cap">
                        <span className="tp-name-row">
                          <span className="tp-name">{t.name}</span>
                          {on && (
                            <span className="tp-flag">
                              <IconCheck width={14} height={14} /> Selected
                            </span>
                          )}
                        </span>
                        <span className="tp-kind">
                          <span>{t.category}</span>
                          {isSidebar(t) && (
                            <span className="tp-cols">
                              <IconColumns width={14} height={14} /> Two columns
                            </span>
                          )}
                        </span>
                        <AtsBadge r={r} />
                      </span>
                    </button>
                  </li>
                );
              })}
            </ul>
          )}
        </section>
      </div>

      {/* ------------------------------------- DOCK (tablet and phone only) */}
      <div className="tp-dock" role="region" aria-label="Selected template on small screens">
        <button type="button" className="tp-dock-thumb" onClick={openViewer} aria-label={`View ${spec.name} larger`}>
          <span className="tp-dock-sheet" ref={dockSheet}>
            <Paper mode="width">
              <ResumePreview data={sampleResume} templateId={selected} />
            </Paper>
          </span>
          <span className="tp-dock-zoom" aria-hidden="true"><IconExpand width={12} height={12} /></span>
        </button>
        <div className="tp-dock-text">
          <span>Selected</span>
          <strong>{spec.name}</strong>
        </div>
        <Link className="tp-dock-use" to="/builder" aria-label={useLabel}>
          Use it
        </Link>
      </div>

      {/* ----------------------------------------- VIEWER (phone and tablet) */}
      <dialog
        ref={viewer}
        className="tp-viewer"
        aria-label={`${spec.name} template, full page`}
        onClick={(e) => {
          if (e.target === e.currentTarget) e.currentTarget.close();
        }}
      >
        <div className="tp-viewer-inner">
          <div className="tp-viewer-top">
            <div>
              <p className="tp-desk-kicker">{spec.category}</p>
              <h2 className="tp-viewer-name">{spec.name}</h2>
            </div>
            <button type="button" className="tp-icon-btn" onClick={() => viewer.current?.close()} aria-label="Close">
              <IconClose />
            </button>
          </div>
          <div className="tp-viewer-sheet" ref={viewerSheet}>
            <Paper mode="width">
              <ResumePreview data={sampleResume} templateId={selected} />
            </Paper>
          </div>
          <div className="tp-viewer-ats">
            <AtsBadge r={result} long />
            <AtsFacts r={result} />
          </div>
          <div className="tp-viewer-foot">
            <button type="button" className="tp-icon-btn" onClick={() => step(-1)} aria-label="Previous template">
              <IconChevronLeft />
            </button>
            <Link className="tp-use" to="/builder">
              Use {spec.name}
            </Link>
            <button type="button" className="tp-icon-btn" onClick={() => step(1)} aria-label="Next template">
              <IconChevronRight />
            </button>
          </div>
        </div>
      </dialog>
    </div>
  );
}

/** What the PDF test found, in plain words. */
function AtsFacts({ r }: { r: AtsResult | null }) {
  if (!r) return <p className="tp-ats-facts">This template has not been through the PDF export test yet.</p>;
  const day = new Date(r.checkedAt);
  return (
    <p className="tp-ats-facts">
      Printed to PDF and read back: {r.allTextFound ? "every line found" : "some lines missing"},{" "}
      {r.readingOrderOk ? "sections in order" : "sections out of order"} for a top-to-bottom reader,{" "}
      {r.columns === 1 ? "one text column" : "two text columns"}.
      {r.notes && r.notes.length > 0 && <> Found: {r.notes.slice(0, 2).join("; ")}.</>}
      {!Number.isNaN(day.getTime()) && <> Tested {day.toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" })}.</>}
    </p>
  );
}
