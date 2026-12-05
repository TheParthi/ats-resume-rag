// Design controls on top of a template.
//
// A template (templateSpecs.ts) sets a layout, a typeface, an accent, a skills style and a
// density. The user's `ResumeData.style` can override each of those; resolveDesign() merges
// the two into the spec the renderer draws plus a few CSS variables (--r-size, --r-pad-x,
// --r-pad-y, --r-gap, --r-accent, --r-accent-soft, line-height, font-family). The same
// variables drive the on-screen sheet and the printed one, so the preview IS the PDF.
//
// Two modes:
// - "ats"    : forces one reading order and plain styling, and lists every choice it changed.
// - "design" : allows everything, and designNotes() explains the trade-off of risky choices.
import type { CSSProperties } from "react";
import type {
  BuilderMode,
  FontFamilyId,
  HeadingStyle,
  ResumeData,
  ResumeStyle,
  SkillsDisplay,
} from "./model";
import { getSpec, PALETTE, type FontId, type LayoutId, type TemplateSpec } from "./templateSpecs";
import { atsResult } from "./atsResults";

export interface FontOption {
  id: FontFamilyId;
  label: string;
  /** Which template font class it rides on (keeps that family's weight tweaks). */
  base: FontId;
  /** Explicit stack when the base class's stack is not this face. */
  stack?: string;
  /** Common text faces; ATS-friendly mode allows only these. */
  standard: boolean;
  /** What the DOCX writer can use for it. */
  docx: "sans" | "serif";
}

export const FONT_OPTIONS: FontOption[] = [
  { id: "inter", label: "Inter", base: "sans", standard: true, docx: "sans" },
  { id: "plex", label: "IBM Plex Sans", base: "slab", standard: true, docx: "sans" },
  { id: "source-serif", label: "Source Serif", base: "serif", standard: true, docx: "serif" },
  { id: "arial", label: "Arial", base: "sans", stack: 'Arial, "Helvetica Neue", Helvetica, sans-serif', standard: true, docx: "sans" },
  { id: "georgia", label: "Georgia", base: "serif", stack: 'Georgia, "Times New Roman", serif', standard: true, docx: "serif" },
  { id: "space-grotesk", label: "Space Grotesk (display)", base: "sans", stack: '"Space Grotesk", Inter, Arial, sans-serif', standard: false, docx: "sans" },
];
const FONT_BY_ID = new Map(FONT_OPTIONS.map((f) => [f.id, f]));
const TEMPLATE_FONT: Record<FontId, FontFamilyId> = { sans: "inter", slab: "plex", serif: "source-serif" };

export const HEADING_OPTIONS: { id: HeadingStyle; label: string }[] = [
  { id: "hairline", label: "Title case, thin line" },
  { id: "rule", label: "Title case, accent line" },
  { id: "uppercase", label: "Uppercase, thin line" },
  { id: "uppercase-rule", label: "Uppercase, accent line" },
  { id: "plain", label: "Title case, no line" },
];

export const SKILLS_OPTIONS: { id: SkillsDisplay; label: string }[] = [
  { id: "inline", label: "List" },
  { id: "chips", label: "Chips" },
  { id: "bars", label: "Grid" },
];

/** Accent swatches: the template palette's strong tones (deep, print-safe). */
export const ACCENT_SWATCHES: { name: string; hex: string }[] = Object.entries(PALETTE).map(([name, [hex]]) => ({
  name,
  hex,
}));

// What resume.css gives each density (kept in step with the .dens-* rules).
const DENSITY: Record<TemplateSpec["density"], { fsPx: number; padX: number; padY: number; gap: number; line: number }> = {
  airy: { fsPx: 12.5, padX: 62, padY: 58, gap: 24, line: 1.6 },
  normal: { fsPx: 12.5, padX: 56, padY: 50, gap: 18, line: 1.5 },
  compact: { fsPx: 12, padX: 46, padY: 40, gap: 13, line: 1.42 },
};
const PX_PER_MM = 96 / 25.4;
const round = (v: number, step: number) => Math.round(v / step) * step;

export interface DesignValues {
  font: FontFamilyId;
  sizePt: number;
  accent: string;
  marginMm: number;
  line: number;
  sectionGap: number;
  heading: HeadingStyle;
  skills: SkillsDisplay;
  layout: LayoutId;
}

export interface DesignChange {
  id: string;
  label: string;
  from: string;
  to: string;
  why: string;
}

export interface Design {
  mode: BuilderMode;
  ats: boolean;
  /** The template as designed. */
  base: TemplateSpec;
  /** What the renderer draws after the user's choices and the mode. */
  spec: TemplateSpec;
  defaults: DesignValues;
  values: DesignValues;
  /** Extra classes for the .resume root. */
  classes: string[];
  /** Inline style for the .resume root: the CSS variables above. */
  css: CSSProperties;
  /** Choices ATS-friendly mode overrode (empty in Design mode). */
  changes: DesignChange[];
  docxFont: "sans" | "serif";
}

export const isSidebarLayout = (l: LayoutId) => l === "sidebar-left" || l === "sidebar-right";

function headingOf(spec: TemplateSpec): HeadingStyle {
  if (spec.uppercaseTitles && spec.rule) return "uppercase-rule";
  if (spec.uppercaseTitles) return "uppercase";
  if (spec.rule) return "rule";
  return "hairline";
}

// ---- colour helpers --------------------------------------------------------------------------
function channel(c: number) {
  const s = c / 255;
  return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4;
}
function luminance(hex: string) {
  const n = parseInt(hex.slice(1), 16);
  return 0.2126 * channel((n >> 16) & 255) + 0.7152 * channel((n >> 8) & 255) + 0.0722 * channel(n & 255);
}
/** WCAG contrast ratio of a colour against white paper. */
export function contrastOnWhite(hex: string): number {
  return 1.05 / (luminance(hex) + 0.05);
}
/** A light tint of the accent for chips and soft sidebars. */
export function tint(hex: string, amount = 0.88): string {
  const n = parseInt(hex.slice(1), 16);
  const mix = (c: number) => Math.round(c + (255 - c) * amount);
  const r = mix((n >> 16) & 255);
  const g = mix((n >> 8) & 255);
  const b = mix(n & 255);
  return "#" + ((1 << 24) | (r << 16) | (g << 8) | b).toString(16).slice(1);
}

const LAYOUT_NAME: Record<LayoutId, string> = {
  single: "One column",
  banner: "Coloured header band",
  "sidebar-left": "Two columns (sidebar left)",
  "sidebar-right": "Two columns (sidebar right)",
  centered: "Centred header",
  compact: "Dense one column",
  timeline: "Timeline",
};
const SKILLS_NAME: Record<SkillsDisplay, string> = { inline: "Comma list", chips: "Chips", bars: "Grid" };

export function resolveDesign(templateId: string, style?: ResumeStyle): Design {
  const base = getSpec(templateId);
  const s = style ?? {};
  const mode: BuilderMode = s.mode === "ats" ? "ats" : "design";
  const ats = mode === "ats";
  const dens = DENSITY[base.density];

  const defaults: DesignValues = {
    font: TEMPLATE_FONT[base.font],
    sizePt: round(dens.fsPx * 0.75, 0.05),
    accent: base.accent,
    marginMm: round(dens.padX / PX_PER_MM, 0.5),
    line: dens.line,
    sectionGap: dens.gap,
    heading: headingOf(base),
    skills: base.skills,
    layout: base.layout,
  };
  const values: DesignValues = {
    font: s.font ?? defaults.font,
    sizePt: s.sizePt ?? defaults.sizePt,
    accent: s.accent ?? defaults.accent,
    marginMm: s.marginMm ?? defaults.marginMm,
    line: s.line ?? defaults.line,
    sectionGap: s.sectionGap ?? defaults.sectionGap,
    heading: s.heading ?? defaults.heading,
    skills: s.skills ?? defaults.skills,
    layout: isSidebarLayout(base.layout) && s.columns === "single" ? "single" : base.layout,
  };

  const changes: DesignChange[] = [];
  if (ats) {
    if (isSidebarLayout(values.layout)) {
      changes.push({
        id: "columns",
        label: "Layout",
        from: LAYOUT_NAME[values.layout],
        to: "One column",
        why: "A system reading top to bottom would mix the sidebar into your main sections.",
      });
      values.layout = "single";
    } else if (values.layout === "banner") {
      changes.push({
        id: "banner",
        label: "Header",
        from: LAYOUT_NAME.banner,
        to: "Plain header",
        why: "White text on a colour band is lost if a system or printer drops backgrounds.",
      });
      values.layout = "single";
    } else if (values.layout === "timeline") {
      changes.push({
        id: "timeline",
        label: "Experience",
        from: "Timeline dots and rail",
        to: "Plain list",
        why: "The rail and dots are drawings with no text; a plain list is the same in every reader.",
      });
      values.layout = "single";
    }
    if (values.skills !== "inline") {
      changes.push({
        id: "skills",
        label: "Skills",
        from: SKILLS_NAME[values.skills],
        to: SKILLS_NAME.inline,
        why: "Boxes and grids are graphics around the words; a comma list reads the same everywhere.",
      });
      values.skills = "inline";
    }
    const font = FONT_BY_ID.get(values.font);
    if (font && !font.standard) {
      changes.push({
        id: "font",
        label: "Font",
        from: font.label,
        to: FONT_BY_ID.get(defaults.font)!.label,
        why: "A standard text face is what every reader and Word install has.",
      });
      values.font = defaults.font;
    }
    const ratio = contrastOnWhite(values.accent);
    if (ratio < 4.5) {
      const safe = contrastOnWhite(defaults.accent) >= 4.5 ? defaults.accent : "#1f3a5a";
      changes.push({
        id: "accent",
        label: "Accent colour",
        from: `${values.accent} (${ratio.toFixed(1)}:1)`,
        to: safe,
        why: "Headings and company names are in the accent; under 4.5:1 they print faint.",
      });
      values.accent = safe;
    }
    changes.push({
      id: "summary-heading",
      label: "Profile heading",
      from: "Profile",
      to: "Summary",
      why: "Summary is the heading name tracking systems look for.",
    });
  }

  const font = FONT_BY_ID.get(values.font) ?? FONT_BY_ID.get("inter")!;
  const heading = values.heading;
  const spec: TemplateSpec = {
    ...base,
    layout: values.layout,
    font: font.base,
    accent: values.accent,
    accentSoft: values.accent === base.accent ? base.accentSoft : tint(values.accent),
    skills: values.skills,
    uppercaseTitles: heading === "uppercase" || heading === "uppercase-rule",
    rule: heading === "rule" || heading === "uppercase-rule",
  };

  const css: Record<string, string | number> = {};
  if (values.sizePt !== defaults.sizePt) css["--r-size"] = (values.sizePt / 0.75 / dens.fsPx).toFixed(4);
  if (values.marginMm !== defaults.marginMm) {
    const px = (values.marginMm * PX_PER_MM).toFixed(1) + "px";
    css["--r-pad-x"] = px;
    css["--r-pad-y"] = px;
  }
  if (values.sectionGap !== defaults.sectionGap) css["--r-gap"] = values.sectionGap + "px";
  if (values.line !== defaults.line) css.lineHeight = values.line;
  if (font.stack) css.fontFamily = font.stack;

  return {
    mode,
    ats,
    base,
    spec,
    defaults,
    values,
    classes: heading === "plain" ? ["no-rule"] : [],
    css: css as CSSProperties,
    changes,
    docxFont: font.docx,
  };
}

// ---- Design-mode notes ------------------------------------------------------------------------
export interface DesignNote {
  id: string;
  level: "ok" | "info" | "caution" | "risk";
  title: string;
  text: string;
}

/**
 * Plain-English trade-offs of the current choices. `k` is the fit-to-page size factor the
 * builder applied (1 = as designed), so "very small text" uses the size that will print.
 */
export function designNotes(design: Design, data: ResumeData, k = 1): DesignNote[] {
  const out: DesignNote[] = [];
  const v = design.values;
  if (isSidebarLayout(v.layout)) {
    const tested = atsResult(design.base.id);
    const failed = tested && !tested.readingOrderOk;
    out.push({
      id: "columns",
      level: failed ? "risk" : "caution",
      title: "Two columns",
      text: tested
        ? failed
          ? `In our PDF test of ${design.base.name}, a top-to-bottom reader got the sections out of order. Use one column, or ATS-friendly mode, for job portals.`
          : `Our PDF test of ${design.base.name} kept the section order, but some older systems still read across both columns.`
        : "Some tracking systems read across both columns and mix the sidebar into your main sections.",
    });
  }
  if (v.layout === "banner") {
    out.push({
      id: "banner",
      level: "caution",
      title: "Coloured header band",
      text: "Your name and contact details are white on colour. They stay real text, but a printer or preview that drops backgrounds shows them white on white.",
    });
  }
  if (v.skills === "bars") {
    out.push({
      id: "skills-grid",
      level: "caution",
      title: "Skills in a grid",
      text: "A three-across grid can be read row by row, mixing skills from different groups. A list reads in one order everywhere.",
    });
  } else if (v.skills === "chips") {
    out.push({
      id: "skills-chips",
      level: "ok",
      title: "Skills as chips",
      text: "Each chip is plain text, so it is read correctly; the boxes are decoration only.",
    });
  }
  const printedPt = v.sizePt * k;
  if (printedPt < 8.5) {
    out.push({
      id: "small",
      level: printedPt < 8 ? "risk" : "caution",
      title: "Very small text",
      text: `Body text prints at about ${printedPt.toFixed(1)} pt. Under 9 pt is hard to read and can blur in scans. Trim text or allow 2 pages.`,
    });
  }
  const ratio = contrastOnWhite(v.accent);
  if (ratio < 4.5) {
    out.push({
      id: "contrast",
      level: ratio < 3 ? "risk" : "caution",
      title: "Low-contrast accent",
      text: `The accent is ${ratio.toFixed(1)}:1 on white. Headings and company names in it print faint; 4.5:1 or more reads well.`,
    });
  }
  if (v.heading === "uppercase" || v.heading === "uppercase-rule") {
    out.push({
      id: "upper",
      level: "ok",
      title: "Uppercase headings",
      text: "Fine for tracking systems: they match headings without caring about case.",
    });
  }
  const font = FONT_BY_ID.get(v.font);
  if (font && !font.standard) {
    out.push({
      id: "font",
      level: "caution",
      title: "Display font",
      text: `${font.label} is a headline face. The PDF embeds it, so text stays readable, but the DOCX uses a standard font instead.`,
    });
  }
  if (v.line < 1.15) {
    out.push({
      id: "line",
      level: "caution",
      title: "Tight line spacing",
      text: "Lines this close are harder to scan. 1.3 or more reads comfortably.",
    });
  }
  if (v.marginMm < 12) {
    out.push({
      id: "margin",
      level: "caution",
      title: "Narrow margins",
      text: "Under 12 mm looks crowded and some office printers cut the edge.",
    });
  }
  const hidden = data.hidden ?? [];
  if (hidden.length) {
    out.push({
      id: "hidden",
      level: "info",
      title: `${hidden.length} hidden section${hidden.length > 1 ? "s" : ""}`,
      text: "Hidden sections stay in the editor but are left out of the page, the PDF and the DOCX.",
    });
  }
  return out;
}

/** The DOCX endpoint's style block for the current design. */
export function docxStyle(design: Design) {
  const v = design.values;
  return {
    font: design.docxFont,
    size_pt: Math.min(12, Math.max(9, round(v.sizePt, 0.5))),
    accent: v.accent,
    margin_mm: Math.min(25, Math.max(10, Math.round(v.marginMm))),
    line: Math.min(1.6, Math.max(1, round(v.line, 0.05))),
  };
}
