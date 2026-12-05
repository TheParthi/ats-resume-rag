import { isAtsSafe, type TemplateSpec } from "../../builder/templateSpecs";

// Plain-English descriptions of a template spec, for the showroom desk and the viewer.
const LAYOUT: Record<TemplateSpec["layout"], string> = {
  single: "One column",
  banner: "One column, banner header",
  centered: "One column, centred header",
  compact: "One column, dense",
  timeline: "One column, timeline",
  "sidebar-left": "Two columns, sidebar on the left",
  "sidebar-right": "Two columns, sidebar on the right",
};
const TYPE: Record<TemplateSpec["font"], string> = {
  sans: "Sans serif",
  serif: "Serif",
  slab: "Slab serif",
};
const SPACING: Record<TemplateSpec["density"], string> = {
  airy: "airy",
  normal: "balanced",
  compact: "compact",
};

export function templateFacts(s: TemplateSpec) {
  const safe = isAtsSafe(s);
  return {
    layout: LAYOUT[s.layout],
    type: TYPE[s.font],
    spacing: SPACING[s.density],
    safe,
    atsShort: safe
      ? "Tracking systems read it top to bottom, in the order you wrote it."
      : "Most tracking systems read it, but some older ones mix up the columns.",
  };
}
