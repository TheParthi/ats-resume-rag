import { useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { PageHeader } from "../components/common";
import Pager from "../components/Pager";
import { usePaged } from "../components/usePaged";
import { ResumePreview } from "../builder/templates";
import { Paper } from "../builder/Paper";
import {
  TEMPLATE_SPECS,
  CATEGORIES,
  DEFAULT_TEMPLATE_ID,
  isTemplateId,
  isAtsSafe,
  type Category,
} from "../builder/templateSpecs";
import { sampleResume, type TemplateId } from "../builder/model";
import "../builder/resume.css";

const TPL_KEY = "resume-ai:template";
type Filter = "All" | Category;
const FILTERS: Filter[] = ["All", ...CATEGORIES];

function loadTemplate(): TemplateId {
  try {
    const raw = localStorage.getItem(TPL_KEY);
    if (raw && isTemplateId(raw)) return raw;
  } catch {
    /* ignore unreadable storage */
  }
  return DEFAULT_TEMPLATE_ID;
}

export default function Templates() {
  const [selected, setSelected] = useState<TemplateId>(loadTemplate);
  const [filter, setFilter] = useState<Filter>("All");

  const shown = useMemo(
    () =>
      filter === "All"
        ? TEMPLATE_SPECS
        : TEMPLATE_SPECS.filter((s) => s.category === filter),
    [filter],
  );

  const paged = usePaged(shown, 12, filter);
  const listTop = useRef<HTMLDivElement>(null);

  function choose(id: TemplateId) {
    setSelected(id);
    try {
      localStorage.setItem(TPL_KEY, id);
    } catch {
      /* ignore */
    }
  }

  return (
    <>
      <PageHeader
        title={`${TEMPLATE_SPECS.length} resume templates`}
        subtitle="Professional, recruiter-ready designs on a real A4 page. Single-column templates are marked ATS-safe — the most reliable choice for applicant tracking systems."
      />

      <div className="row-gap" style={{ marginBottom: 18 }}>
        <Link className="btn btn-primary" to="/builder" style={{ width: "auto" }}>
          Open the builder →
        </Link>
      </div>

      {/* Category filter tabs */}
      <div className="tpl-cats" role="tablist" aria-label="Template categories">
        {FILTERS.map((f) => (
          <button
            key={f}
            type="button"
            role="tab"
            aria-selected={filter === f}
            className={`tpl-cat ${filter === f ? "active" : ""}`}
            onClick={() => setFilter(f)}
          >
            {f}
          </button>
        ))}
      </div>

      <p className="tpl-count">
        Showing {shown.length} {filter === "All" ? "templates" : `${filter} templates`}
      </p>

      <div className="templates" ref={listTop}>
        {paged.shown.map((t) => {
          const isSelected = selected === t.id;
          return (
            <div
              key={t.id}
              className={`tpl ${isSelected ? "selected" : ""}`}
              role="button"
              tabIndex={0}
              aria-pressed={isSelected}
              aria-label={`${t.name} template`}
              onClick={() => choose(t.id)}
              onKeyDown={(e) => {
                if (e.key === "Enter" || e.key === " ") {
                  e.preventDefault();
                  choose(t.id);
                }
              }}
            >
              <div className="tpl-preview">
                <Paper mode="width">
                  <ResumePreview data={sampleResume} templateId={t.id} />
                </Paper>
              </div>
              <div className="tpl-name">
                <span>
                  {t.name}
                  <span className="tpl-sub">
                    {t.category}
                    {isAtsSafe(t) && " · ATS-safe"}
                  </span>
                </span>
                {isSelected && <span className="tpl-badge">Selected</span>}
              </div>
            </div>
          );
        })}
      </div>
      <Pager page={paged.page} pages={paged.pages} onChange={paged.setPage} top={listTop} label="Template pages" />
    </>
  );
}
