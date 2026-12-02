// Faceted filter panel for the Job Search page. The same <FilterPanel> is
// shown as a sticky sidebar on wide screens and inside <FilterDrawer> (a
// slide-over dialog) on narrow ones. Counts next to each option are true
// faceted counts: jobs that have that value AND pass every OTHER filter.
import {
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
  type KeyboardEvent as ReactKeyboardEvent,
  type ReactNode,
} from "react";
import { createPortal } from "react-dom";
import { INDIA_ELIGIBILITY } from "../jobsApi";
import {
  FIELDS,
  JOB_TYPES,
  LEVELS,
  NOT_SPECIFIED,
  POSTED_OPTIONS,
  WORK_MODES,
  facetCounts,
  isDefaultEligible,
  isSelected,
  postedCounts,
  toggleCounts,
  toggleValue,
  type FacetOption,
  type Filters,
  type Job,
  type MultiFacet,
  type PostedKey,
  type ToggleKey,
} from "./filters";
import "./filters.css";

const LEVEL_ORDER: string[] = [...LEVELS, NOT_SPECIFIED];
const TYPE_ORDER: string[] = [...JOB_TYPES, NOT_SPECIFIED];
const FIELD_ORDER: string[] = [...FIELDS];

/** Put options into a fixed order (unknown values go last, by count). */
function ordered(options: FacetOption[], order: string[]): FacetOption[] {
  const rank = (v: string) => {
    const i = order.findIndex((o) => o.toLowerCase() === v.toLowerCase());
    return i === -1 ? order.length : i;
  };
  return [...options].sort((a, b) => rank(a.value) - rank(b.value) || b.count - a.count);
}

/** Visible options: non-zero ones, plus selected ones (even at 0). */
function withSelected(options: FacetOption[], selected: string[]): FacetOption[] {
  const out = options.filter((o) => o.count > 0 || selected.some((s) => s.toLowerCase() === o.value.toLowerCase()));
  for (const s of selected) {
    if (!out.some((o) => o.value.toLowerCase() === s.toLowerCase())) out.push({ value: s, count: 0 });
  }
  return out;
}

export function FilterPanel({
  jobs,
  filters,
  onChange,
}: {
  jobs: Job[];
  filters: Filters;
  onChange: (next: Filters) => void;
}) {
  const counts = useMemo(() => {
    const multi = (facet: MultiFacet) => withSelected(facetCounts(jobs, filters, facet), filters[facet]);
    // Always list all three (even at 0) so the default is visible and changeable.
    const elig = facetCounts(jobs, filters, "eligible");
    return {
      eligible: INDIA_ELIGIBILITY.map(
        (v) => elig.find((o) => o.value.toLowerCase() === v.toLowerCase()) ?? { value: v, count: 0 },
      ),
      country: multi("country"),
      city: multi("city"),
      mode: ordered(multi("mode"), [...WORK_MODES]),
      level: ordered(multi("level"), LEVEL_ORDER),
      type: ordered(multi("type"), TYPE_ORDER),
      field: ordered(multi("field"), FIELD_ORDER),
      tech: multi("tech"),
      source: multi("source"),
      posted: postedCounts(jobs, filters),
      toggles: toggleCounts(jobs, filters),
    };
  }, [jobs, filters]);

  const toggle = (facet: MultiFacet, value: string) => onChange(toggleValue(filters, facet, value));
  const locSelected = filters.country.length + filters.city.length + filters.mode.length;
  const hasLocation = counts.country.length + counts.city.length + counts.mode.length > 0;
  const refineSelected = Number(filters.direct) + Number(filters.salary) + Number(filters.ai);

  return (
    <div className="jf-panel">
      <Section title="Who can apply" selected={isDefaultEligible(filters) ? 0 : 1}>
        <div className="jf-list" role="group" aria-label="Who can apply (India eligibility)">
          {counts.eligible.map((o) => (
            <CheckRow
              key={o.value}
              label={o.value}
              count={o.count}
              checked={isSelected(filters, "eligible", o.value)}
              onChange={() => toggle("eligible", o.value)}
            />
          ))}
        </div>
        <p className="jf-elig-hint">Region-restricted jobs are hidden by default.</p>
      </Section>

      {hasLocation && (
        <Section title="Location" selected={locSelected}>
          {counts.mode.length > 0 && (
            <div className="jf-sub">
              <div className="jf-sub-title">Work mode</div>
              <div className="jf-modes" role="group" aria-label="Work mode">
                {counts.mode.map((o) => {
                  const on = isSelected(filters, "mode", o.value);
                  return (
                    <button
                      key={o.value}
                      type="button"
                      className={"jf-mode" + (on ? " on" : "")}
                      aria-pressed={on}
                      onClick={() => toggle("mode", o.value)}
                    >
                      {o.value} <span className="jf-count">{o.count}</span>
                    </button>
                  );
                })}
              </div>
            </div>
          )}
          {counts.country.length > 0 && (
            <div className="jf-sub">
              <div className="jf-sub-title">Country</div>
              <CheckList facet="country" options={counts.country} filters={filters} onToggle={toggle} limit={8} />
            </div>
          )}
          {counts.city.length > 0 && (
            <div className="jf-sub">
              <div className="jf-sub-title">City</div>
              <CheckList
                facet="city"
                options={counts.city}
                filters={filters}
                onToggle={toggle}
                limit={12}
                searchLabel="Filter cities"
              />
            </div>
          )}
        </Section>
      )}

      <Section title="Experience" selected={filters.level.length}>
        <CheckList facet="level" options={counts.level} filters={filters} onToggle={toggle} />
      </Section>

      <Section title="Job type" selected={filters.type.length}>
        <CheckList facet="type" options={counts.type} filters={filters} onToggle={toggle} />
      </Section>

      {counts.field.length > 0 && (
        <Section title="Field" selected={filters.field.length}>
          <CheckList facet="field" options={counts.field} filters={filters} onToggle={toggle} limit={10} />
        </Section>
      )}

      {counts.tech.length > 0 && (
        <Section title="Technology" selected={filters.tech.length}>
          <CheckList
            facet="tech"
            options={counts.tech}
            filters={filters}
            onToggle={toggle}
            limit={30}
            searchLabel="Search technologies"
          />
        </Section>
      )}

      <Section title="Posted within" selected={filters.posted === "any" ? 0 : 1}>
        <PostedGroup
          value={filters.posted}
          counts={counts.posted}
          onPick={(posted) => onChange({ ...filters, posted })}
        />
      </Section>

      {counts.source.length > 0 && (
        <Section title="Platform" selected={filters.source.length}>
          <CheckList facet="source" options={counts.source} filters={filters} onToggle={toggle} limit={10} />
        </Section>
      )}

      <Section title="Refine" selected={refineSelected}>
        <div className="jf-list">
          {(
            [
              ["direct", "Company direct only"],
              ["salary", "Salary shown only"],
              ["ai", "Has AI summary"],
            ] as [ToggleKey, string][]
          ).map(([key, label]) => (
            <CheckRow
              key={key}
              label={label}
              count={counts.toggles[key]}
              checked={filters[key]}
              disabled={!filters[key] && counts.toggles[key] === 0}
              onChange={() => onChange({ ...filters, [key]: !filters[key] })}
            />
          ))}
        </div>
      </Section>
    </div>
  );
}

function Section({ title, selected, children }: { title: string; selected: number; children: ReactNode }) {
  const [open, setOpen] = useState(true);
  const bodyId = useId();
  return (
    <section className="jf-section">
      <h3 className="jf-section-h">
        <button
          type="button"
          className="jf-section-btn"
          aria-expanded={open}
          aria-controls={bodyId}
          onClick={() => setOpen((v) => !v)}
        >
          <span>{title}</span>
          {selected > 0 && (
            <span className="jf-selcount" aria-label={`${selected} selected`}>
              {selected}
            </span>
          )}
          <span className={"jf-caret" + (open ? " open" : "")} aria-hidden="true" />
        </button>
      </h3>
      <div id={bodyId} className="jf-section-body" hidden={!open}>
        {children}
      </div>
    </section>
  );
}

function CheckRow({
  label,
  count,
  checked,
  disabled,
  onChange,
}: {
  label: string;
  count: number;
  checked: boolean;
  disabled?: boolean;
  onChange: () => void;
}) {
  return (
    <label className={"jf-check" + (disabled ? " disabled" : "") + (checked ? " on" : "")}>
      <input type="checkbox" checked={checked} disabled={disabled} onChange={onChange} />
      <span className="jf-check-label">{label}</span>
      <span className="jf-count">{count}</span>
    </label>
  );
}

function CheckList({
  facet,
  options,
  filters,
  onToggle,
  limit,
  searchLabel,
}: {
  facet: MultiFacet;
  options: FacetOption[];
  filters: Filters;
  onToggle: (facet: MultiFacet, value: string) => void;
  /** Show this many, then a "Show all" button. */
  limit?: number;
  /** When set, a small text box filters the list. */
  searchLabel?: string;
}) {
  const [text, setText] = useState("");
  const [all, setAll] = useState(false);
  const needle = text.trim().toLowerCase();
  const matched = needle ? options.filter((o) => o.value.toLowerCase().includes(needle)) : options;
  let shown = matched;
  const capped = !!limit && !all && !needle && matched.length > limit;
  if (capped && limit) {
    // Top N, plus any selected option that falls below the cut.
    shown = matched.filter((o, i) => i < limit || isSelected(filters, facet, o.value));
  }
  return (
    <>
      {searchLabel && options.length > 8 && (
        <input
          type="search"
          className="jf-find"
          placeholder={searchLabel + "…"}
          aria-label={searchLabel}
          value={text}
          onChange={(e) => setText(e.target.value)}
        />
      )}
      <div className="jf-list">
        {shown.map((o) => (
          <CheckRow
            key={o.value}
            label={o.value}
            count={o.count}
            checked={isSelected(filters, facet, o.value)}
            onChange={() => onToggle(facet, o.value)}
          />
        ))}
        {shown.length === 0 && <p className="jf-empty">No match for “{text.trim()}”.</p>}
      </div>
      {limit && !needle && matched.length > limit && (
        <button type="button" className="jf-more" aria-expanded={all} onClick={() => setAll((v) => !v)}>
          {all ? "Show fewer" : `Show all ${matched.length}`}
        </button>
      )}
    </>
  );
}

function PostedGroup({
  value,
  counts,
  onPick,
}: {
  value: PostedKey;
  counts: Record<PostedKey, number>;
  onPick: (v: PostedKey) => void;
}) {
  const name = useId();
  return (
    <div className="jf-list" role="radiogroup" aria-label="Posted within">
      {POSTED_OPTIONS.map((o) => {
        const on = value === o.key;
        const disabled = !on && o.key !== "any" && counts[o.key] === 0;
        return (
          <label key={o.key} className={"jf-check" + (on ? " on" : "") + (disabled ? " disabled" : "")}>
            <input
              type="radio"
              name={name}
              checked={on}
              disabled={disabled}
              onChange={() => onPick(o.key)}
            />
            <span className="jf-check-label">{o.label}</span>
            <span className="jf-count">{counts[o.key]}</span>
          </label>
        );
      })}
    </div>
  );
}

// ---- Slide-over drawer (narrow screens) --------------------------------------
const FOCUSABLE =
  'a[href], button:not([disabled]), textarea, input:not([disabled]), select, [tabindex]:not([tabindex="-1"])';

export function FilterDrawer({
  onClose,
  resultCount,
  activeCount,
  onClearAll,
  children,
}: {
  onClose: () => void;
  resultCount: number;
  activeCount: number;
  onClearAll: () => void;
  children: ReactNode;
}) {
  const panelRef = useRef<HTMLDivElement>(null);
  const titleId = useId();

  // Focus the panel, lock body scroll, restore focus to the opener on close.
  useEffect(() => {
    const opener = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    const prevOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    panelRef.current?.focus();
    return () => {
      document.body.style.overflow = prevOverflow;
      if (opener && document.contains(opener)) opener.focus();
    };
  }, []);

  // Esc closes, wherever focus is.
  const onCloseRef = useRef(onClose);
  useEffect(() => {
    onCloseRef.current = onClose;
  }, [onClose]);
  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (e.key === "Escape") {
        e.preventDefault();
        onCloseRef.current();
      }
    }
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, []);

  function trapTab(e: ReactKeyboardEvent<HTMLDivElement>) {
    if (e.key !== "Tab" || !panelRef.current) return;
    const items = Array.from(panelRef.current.querySelectorAll<HTMLElement>(FOCUSABLE)).filter(
      (el) => el.offsetParent !== null || el === document.activeElement,
    );
    if (items.length === 0) {
      e.preventDefault();
      return;
    }
    const first = items[0];
    const last = items[items.length - 1];
    const active = document.activeElement;
    if (e.shiftKey && (active === first || active === panelRef.current)) {
      e.preventDefault();
      last.focus();
    } else if (!e.shiftKey && active === last) {
      e.preventDefault();
      first.focus();
    }
  }

  return createPortal(
    <div className="jf-drawer-root">
      <div className="jf-backdrop" onClick={onClose} aria-hidden="true" />
      <div
        ref={panelRef}
        className="jf-drawer"
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        tabIndex={-1}
        onKeyDown={trapTab}
      >
        <div className="jf-drawer-head">
          <h2 id={titleId} className="jf-drawer-title">
            Filters{activeCount > 0 && <span className="jf-selcount">{activeCount}</span>}
          </h2>
          {activeCount > 0 && (
            <button type="button" className="jf-clear" onClick={onClearAll}>
              Clear all
            </button>
          )}
          <button type="button" className="jf-close" onClick={onClose} aria-label="Close filters">
            ✕
          </button>
        </div>
        <div className="jf-drawer-body">{children}</div>
        <div className="jf-drawer-foot">
          <button type="button" className="jf-show" onClick={onClose}>
            Show {resultCount} {resultCount === 1 ? "job" : "jobs"}
          </button>
        </div>
      </div>
    </div>,
    document.body,
  );
}
