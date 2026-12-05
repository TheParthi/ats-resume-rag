// The "Design" panel: ATS-friendly / Design mode, then typeface, size, accent, margins,
// spacing, headings, columns and skills display. Every value starts at the template's own
// and writes to ResumeData.style; the renderer turns it into CSS variables (style.ts).
import { useId, type ReactNode } from "react";
import type { ResumeStyle } from "./model";
import {
  ACCENT_SWATCHES,
  FONT_OPTIONS,
  HEADING_OPTIONS,
  SKILLS_OPTIONS,
  contrastOnWhite,
  isSidebarLayout,
  type Design,
  type DesignNote,
} from "./style";
import { IconAlert, IconInfo, IconOk } from "./icons";

type Patch = Partial<Record<keyof ResumeStyle, ResumeStyle[keyof ResumeStyle] | undefined>>;

// A short, varied set of the palette's tones (the full palette has near-duplicates).
const SWATCH_NAMES = ["black", "charcoal", "slate", "navy", "blue", "teal", "forest", "olive", "bronze", "maroon", "plum", "purple"];
const SWATCHES = ACCENT_SWATCHES.filter((s) => SWATCH_NAMES.includes(s.name));

export function NoteList({ notes }: { notes: DesignNote[] }) {
  if (!notes.length) return null;
  return (
    <ul className="bd-notes">
      {notes.map((n) => (
        <li key={n.id} className={"bd-note " + n.level}>
          {n.level === "ok" ? <IconOk /> : n.level === "info" ? <IconInfo /> : <IconAlert />}
          <span>
            <strong>
              {n.title}
              <span className="bd-note-tag">
                {n.level === "risk" ? "Risky" : n.level === "caution" ? "Trade-off" : n.level === "ok" ? "Fine" : "Note"}
              </span>
            </strong>
            {n.text}
          </span>
        </li>
      ))}
    </ul>
  );
}

function Range({
  label,
  value,
  min,
  max,
  step,
  unit,
  isDefault,
  onChange,
  onReset,
  format,
}: {
  label: string;
  value: number;
  min: number;
  max: number;
  step: number;
  unit: string;
  isDefault: boolean;
  onChange: (v: number) => void;
  onReset: () => void;
  format?: (v: number) => string;
}) {
  const id = useId();
  const shown = format ? format(value) : `${value}${unit}`;
  return (
    <div className="bd-range">
      <div className="bd-range-top">
        <label htmlFor={id}>{label}</label>
        <output htmlFor={id}>{shown}</output>
        {isDefault ? (
          <span className="bd-range-def">Template</span>
        ) : (
          <button type="button" className="bd-link" onClick={onReset} aria-label={`Reset ${label.toLowerCase()} to the template's`}>
            Reset
          </button>
        )}
      </div>
      <input
        id={id}
        type="range"
        min={min}
        max={max}
        step={step}
        value={value}
        aria-valuetext={shown}
        onChange={(e) => onChange(parseFloat(e.target.value))}
      />
    </div>
  );
}

function Seg<T extends string>({
  label,
  value,
  options,
  onChange,
  hint,
}: {
  label: string;
  value: T;
  options: { id: T; label: string; disabled?: boolean }[];
  onChange: (v: T) => void;
  hint?: ReactNode;
}) {
  const id = useId();
  return (
    <div className="bd-group">
      <h3 className="bd-sub" id={id}>{label}</h3>
      <div className="bd-seg wrap" role="group" aria-labelledby={id}>
        {options.map((o) => (
          <button
            key={o.id}
            type="button"
            aria-pressed={value === o.id}
            disabled={o.disabled}
            onClick={() => onChange(o.id)}
          >
            {o.label}
          </button>
        ))}
      </div>
      {hint && <p className="bd-field-hint">{hint}</p>}
    </div>
  );
}

export function DesignPanel({
  design,
  notes,
  onPatch,
}: {
  design: Design;
  notes: DesignNote[];
  /** undefined values reset that choice to the template's. `coalesce` merges slider drags into one undo step. */
  onPatch: (patch: Patch, coalesce?: string) => void;
}) {
  const fontId = useId();
  const accentId = useId();
  const { values: v, defaults: d, ats } = design;
  const sidebarTemplate = isSidebarLayout(design.base.layout);
  const accentRatio = contrastOnWhite(v.accent);
  const forced = new Set(design.changes.map((c) => c.id));

  return (
    <>
      {/* Mode */}
      <div className="bd-group">
        <h3 className="bd-sub" id={fontId + "-mode"}>Mode</h3>
        <div className="bd-mode" role="group" aria-labelledby={fontId + "-mode"}>
          <button type="button" aria-pressed={ats} onClick={() => onPatch({ mode: "ats" })}>
            <strong>ATS-friendly</strong>
            <span>One reading order, plain styling. Best for job portals.</span>
          </button>
          <button type="button" aria-pressed={!ats} onClick={() => onPatch({ mode: undefined })}>
            <strong>Design</strong>
            <span>Every option, with a warning on each trade-off.</span>
          </button>
        </div>
      </div>

      {ats && design.changes.length > 0 && (
        <div className="bd-changes" role="status">
          <h3 className="bd-sub">ATS-friendly mode changed {design.changes.length === 1 ? "1 choice" : `${design.changes.length} choices`}</h3>
          <ul>
            {design.changes.map((c) => (
              <li key={c.id}>
                <span className="bd-change-what">
                  <strong>{c.label}:</strong> {c.from} <span aria-hidden="true">→</span><span className="bd-sr"> to </span> {c.to}
                </span>
                <span className="bd-change-why">{c.why}</span>
              </li>
            ))}
          </ul>
          <p className="bd-field-hint">Your own choices are kept. Switch to Design mode to get them back.</p>
        </div>
      )}

      {notes.length > 0 && (
        <div className="bd-group">
          <h3 className="bd-sub">{ats ? "Also worth knowing" : "What these choices mean for tracking systems"}</h3>
          <NoteList notes={notes} />
        </div>
      )}

      {/* Typeface */}
      <div className="bd-field">
        <label htmlFor={fontId}>Font</label>
        <select
          id={fontId}
          className="bd-select"
          value={v.font === d.font ? "" : v.font}
          onChange={(e) => onPatch({ font: (e.target.value || undefined) as ResumeStyle["font"] })}
        >
          <option value="">Template ({FONT_OPTIONS.find((f) => f.id === d.font)?.label})</option>
          {FONT_OPTIONS.filter((f) => f.id !== d.font).map((f) => (
            <option key={f.id} value={f.id}>
              {f.label}
            </option>
          ))}
        </select>
        {forced.has("font") && <p className="bd-field-hint">ATS-friendly mode is using the template font instead.</p>}
      </div>

      <Range
        label="Text size"
        value={v.sizePt}
        min={9}
        max={12}
        step={0.25}
        unit=" pt"
        format={(x) => `${x.toFixed(2).replace(/0$/, "")} pt`}
        isDefault={v.sizePt === d.sizePt}
        onChange={(x) => onPatch({ sizePt: Math.abs(x - d.sizePt) < 0.01 ? undefined : x }, "style.size")}
        onReset={() => onPatch({ sizePt: undefined })}
      />

      {/* Accent */}
      <div className="bd-group">
        <h3 className="bd-sub" id={accentId}>Accent colour</h3>
        <div className="bd-swatches" role="group" aria-labelledby={accentId}>
          <button
            type="button"
            className="bd-swatch"
            aria-pressed={v.accent === d.accent}
            onClick={() => onPatch({ accent: undefined })}
            aria-label="Template colour"
            title="Template colour"
            style={{ background: d.accent }}
          >
            <span className="bd-swatch-t" aria-hidden="true">T</span>
          </button>
          {SWATCHES.filter((s) => s.hex !== d.accent).map((s) => (
            <button
              key={s.name}
              type="button"
              className="bd-swatch"
              aria-pressed={v.accent === s.hex}
              onClick={() => onPatch({ accent: s.hex })}
              aria-label={s.name}
              title={s.name}
              style={{ background: s.hex }}
            />
          ))}
          <label className="bd-swatch custom" title="Custom colour">
            <span className="bd-sr">Custom colour</span>
            <input
              type="color"
              value={v.accent}
              onChange={(e) => onPatch({ accent: e.target.value.toLowerCase() }, "style.accent")}
            />
          </label>
        </div>
        <p className={"bd-field-hint" + (accentRatio < 4.5 ? " warn" : "")}>
          {v.accent.toUpperCase()}, contrast {accentRatio.toFixed(1)}:1 on white
          {accentRatio < 4.5 ? ". Under 4.5:1 prints faint." : "."}
          {forced.has("accent") && " ATS-friendly mode is using a darker colour."}
        </p>
      </div>

      <Range
        label="Margins"
        value={v.marginMm}
        min={10}
        max={25}
        step={0.5}
        unit=" mm"
        isDefault={v.marginMm === d.marginMm}
        onChange={(x) => onPatch({ marginMm: Math.abs(x - d.marginMm) < 0.01 ? undefined : x }, "style.margin")}
        onReset={() => onPatch({ marginMm: undefined })}
      />
      <Range
        label="Line spacing"
        value={v.line}
        min={1}
        max={1.6}
        step={0.02}
        unit=""
        format={(x) => x.toFixed(2)}
        isDefault={v.line === d.line}
        onChange={(x) => onPatch({ line: Math.abs(x - d.line) < 0.001 ? undefined : x }, "style.line")}
        onReset={() => onPatch({ line: undefined })}
      />
      <Range
        label="Space between sections"
        value={v.sectionGap}
        min={8}
        max={32}
        step={1}
        unit=" px"
        isDefault={v.sectionGap === d.sectionGap}
        onChange={(x) => onPatch({ sectionGap: x === d.sectionGap ? undefined : x }, "style.gap")}
        onReset={() => onPatch({ sectionGap: undefined })}
      />

      <div className="bd-field">
        <label htmlFor={fontId + "-h"}>Section headings</label>
        <select
          id={fontId + "-h"}
          className="bd-select"
          value={v.heading}
          onChange={(e) => {
            const h = e.target.value as ResumeStyle["heading"];
            onPatch({ heading: h === d.heading ? undefined : h });
          }}
        >
          {HEADING_OPTIONS.map((h) => (
            <option key={h.id} value={h.id}>
              {h.label}
              {h.id === d.heading ? " (template)" : ""}
            </option>
          ))}
        </select>
      </div>

      {sidebarTemplate && (
        <Seg
          label="Columns"
          value={design.values.layout === "single" ? "single" : "template"}
          options={[
            { id: "template", label: "Two columns", disabled: ats },
            { id: "single", label: "One column" },
          ]}
          onChange={(c) => onPatch({ columns: c === "single" ? "single" : undefined })}
          hint={ats ? "ATS-friendly mode always uses one column." : "One column moves the sidebar's sections into the main reading order."}
        />
      )}

      <Seg
        label="Skills display"
        value={v.skills}
        options={SKILLS_OPTIONS.map((o) => ({ ...o, disabled: ats && o.id !== "inline" }))}
        onChange={(s) => onPatch({ skills: s === d.skills ? undefined : s })}
        hint={ats ? "ATS-friendly mode uses a plain list." : undefined}
      />
    </>
  );
}
