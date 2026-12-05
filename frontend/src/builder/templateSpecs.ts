// =========================================================================
// Template library — 56 resume templates.
//
// A template is NOT a hand-written component. It is a small spec: a structural
// LAYOUT + a FONT + an ACCENT colour + a SKILLS style + a DENSITY. One renderer
// (templates.tsx) turns any spec into a real, ATS-friendly resume, and one set
// of CSS variables (resume.css) themes it. That is exactly how the big resume
// builders ship "50+ templates": a handful of layouts crossed with colour/font
// themes. Every template outputs real headings, lists and text (no images of
// text), so they all stay ATS-readable.
// =========================================================================

export type LayoutId =
  | "single" // classic: full-width header on top, one column
  | "banner" // header is a solid accent band
  | "sidebar-left" // contact + skills + education in a left column
  | "sidebar-right" // same, mirrored
  | "centered" // centered minimal header, one column
  | "compact" // dense one column, fits more on a page
  | "timeline"; // experience shown as a vertical timeline

export type FontId = "sans" | "serif" | "slab";
export type SkillsStyle = "inline" | "chips" | "bars";
export type Density = "airy" | "normal" | "compact";
export type SidebarTone = "soft" | "dark"; // used by sidebar layouts only

export type Category =
  | "ATS-Optimized"
  | "Professional"
  | "Modern"
  | "Minimal"
  | "Creative"
  | "Technical"
  | "Executive"
  | "Two-Column";

export interface TemplateSpec {
  id: string;
  name: string;
  category: Category;
  layout: LayoutId;
  font: FontId;
  accent: string;
  accentSoft: string;
  skills: SkillsStyle;
  density: Density;
  sidebarTone?: SidebarTone;
  rule?: boolean; // underline rule beneath section titles
  uppercaseTitles?: boolean;
}

// accent (strong) + accentSoft (tint for chips / soft sidebars).
type ColorKey = keyof typeof PALETTE;
// Deep, muted, print-safe tones only — the kind recruiters see on real
// professional resumes. (Keys kept stable so every spec still resolves.)
export const PALETTE = {
  indigo: ["#33306f", "#eceaf5"],
  blue: ["#1f3f8f", "#e6eaf4"],
  royal: ["#1c3474", "#e5e8f1"],
  sky: ["#2a587f", "#e6ecf2"],
  cyan: ["#185a6c", "#e3edf0"],
  teal: ["#165c57", "#e2eeec"],
  emerald: ["#1c5c46", "#e2ede8"],
  green: ["#2f5f3a", "#e5ede6"],
  olive: ["#56632c", "#eeefe3"],
  amber: ["#80561e", "#f3ece1"],
  orange: ["#8c4627", "#f4e9e3"],
  red: ["#842e2e", "#f3e7e7"],
  rose: ["#782a45", "#f2e6ea"],
  pink: ["#713156", "#f1e7ed"],
  fuchsia: ["#62305d", "#efe7ee"],
  purple: ["#47317c", "#ebe8f2"],
  violet: ["#3f2c70", "#eae7f1"],
  plum: ["#4b2c58", "#ede7f0"],
  slate: ["#334155", "#e9ecf1"],
  gray: ["#3a3f47", "#ecedef"],
  navy: ["#1f3a5a", "#e5eaf0"],
  steel: ["#44546a", "#e8ebf0"],
  maroon: ["#6c2029", "#f1e6e7"],
  forest: ["#204a34", "#e3ebe6"],
  charcoal: ["#23272f", "#e9eaec"],
  bronze: ["#73502a", "#f1ebe3"],
  black: ["#17191e", "#ebebed"],
} as const;

function spec(
  id: string,
  name: string,
  category: Category,
  layout: LayoutId,
  font: FontId,
  color: ColorKey,
  skills: SkillsStyle,
  density: Density = "normal",
  opts: Partial<Pick<TemplateSpec, "sidebarTone" | "rule" | "uppercaseTitles">> = {},
): TemplateSpec {
  const [accent, accentSoft] = PALETTE[color];
  return { id, name, category, layout, font, accent, accentSoft, skills, density, ...opts };
}

const U = { uppercaseTitles: true } as const;
const UR = { uppercaseTitles: true, rule: true } as const;

export const TEMPLATE_SPECS: TemplateSpec[] = [
  // ---- ATS-Optimized: single column, standard headings, black ink ---------
  // The safest choice for applicant tracking systems.
  spec("harvard", "Harvard", "ATS-Optimized", "single", "serif", "black", "inline", "normal", U),
  spec("atlas", "Atlas", "ATS-Optimized", "single", "sans", "black", "inline", "normal", U),
  spec("standard", "Standard", "ATS-Optimized", "single", "sans", "navy", "inline", "normal", UR),
  spec("cornell", "Cornell", "ATS-Optimized", "centered", "serif", "black", "inline", "normal", U),
  spec("clarity", "Clarity", "ATS-Optimized", "single", "sans", "charcoal", "inline"),
  spec("precise", "Precise", "ATS-Optimized", "compact", "slab", "black", "inline", "compact", U),
  spec("northwind", "Northwind", "ATS-Optimized", "single", "serif", "navy", "inline", "normal", UR),
  spec("simplex", "Simplex", "ATS-Optimized", "single", "sans", "black", "inline", "airy", U),
  spec("ledger", "Ledger", "ATS-Optimized", "compact", "serif", "charcoal", "inline", "compact", U),
  spec("crest", "Crest", "ATS-Optimized", "centered", "sans", "navy", "inline", "normal", UR),

  // ---- Professional --------------------------------------------------------
  spec("cascade", "Cascade", "Professional", "single", "serif", "navy", "inline", "normal", UR),
  spec("meridian", "Meridian", "Professional", "banner", "sans", "navy", "inline", "normal", U),
  spec("summit", "Summit", "Professional", "single", "sans", "slate", "chips"),
  spec("beacon", "Beacon", "Professional", "banner", "serif", "charcoal", "inline", "normal", U),
  spec("oxford", "Oxford", "Professional", "centered", "serif", "maroon", "inline", "normal", UR),
  spec("charter", "Charter", "Professional", "single", "sans", "steel", "inline", "normal", U),
  spec("harbor", "Harbor", "Professional", "single", "sans", "teal", "inline", "normal", { rule: true }),
  spec("granite", "Granite", "Professional", "single", "slab", "gray", "chips", "normal", U),

  // ---- Modern --------------------------------------------------------------
  spec("nimbus", "Nimbus", "Modern", "single", "sans", "royal", "chips"),
  spec("vertex", "Vertex", "Modern", "sidebar-left", "sans", "navy", "chips", "normal", { sidebarTone: "soft" }),
  spec("pulse", "Pulse", "Modern", "banner", "sans", "slate", "chips"),
  spec("quartz", "Quartz", "Modern", "single", "sans", "teal", "chips"),
  spec("horizon", "Horizon", "Modern", "centered", "sans", "navy", "bars"),
  spec("spark", "Spark", "Modern", "single", "sans", "maroon", "chips"),
  spec("drift", "Drift", "Modern", "single", "slab", "forest", "chips"),
  spec("flux", "Flux", "Modern", "sidebar-left", "sans", "charcoal", "chips", "normal", { sidebarTone: "dark" }),

  // ---- Minimal -------------------------------------------------------------
  spec("mono", "Mono", "Minimal", "centered", "sans", "black", "inline", "airy", U),
  spec("blanc", "Blanc", "Minimal", "single", "sans", "gray", "inline", "airy"),
  spec("whisper", "Whisper", "Minimal", "centered", "serif", "charcoal", "inline", "airy"),
  spec("linea", "Linea", "Minimal", "single", "sans", "black", "inline", "airy", U),
  spec("paper", "Paper", "Minimal", "centered", "serif", "black", "inline", "airy"),
  spec("haze", "Haze", "Minimal", "centered", "sans", "slate", "inline", "airy"),

  // ---- Technical -----------------------------------------------------------
  spec("circuit", "Circuit", "Technical", "compact", "slab", "navy", "chips", "compact"),
  spec("stack", "Stack", "Technical", "timeline", "slab", "charcoal", "inline"),
  spec("binary", "Binary", "Technical", "compact", "slab", "black", "bars", "compact", U),
  spec("kernel", "Kernel", "Technical", "timeline", "sans", "royal", "chips"),
  spec("terminal", "Terminal", "Technical", "compact", "slab", "forest", "chips", "compact"),
  spec("matrix", "Matrix", "Technical", "timeline", "sans", "slate", "bars"),
  spec("vector", "Vector", "Technical", "single", "slab", "steel", "bars", "compact", U),
  spec("node", "Node", "Technical", "timeline", "slab", "teal", "inline"),

  // ---- Executive -----------------------------------------------------------
  spec("regent", "Regent", "Executive", "banner", "serif", "navy", "inline", "normal", U),
  spec("estate", "Estate", "Executive", "centered", "serif", "maroon", "inline", "normal", UR),
  spec("capitol", "Capitol", "Executive", "banner", "serif", "charcoal", "inline", "normal", U),
  spec("sterling", "Sterling", "Executive", "single", "serif", "bronze", "inline", "normal", UR),
  spec("monarch", "Monarch", "Executive", "banner", "serif", "forest", "inline", "normal", U),
  spec("baron", "Baron", "Executive", "centered", "serif", "black", "inline", "normal", UR),

  // ---- Two-Column (stylish; some older ATS read columns less reliably) -----
  spec("dualis", "Dualis", "Two-Column", "sidebar-left", "sans", "navy", "inline", "normal", { sidebarTone: "soft" }),
  spec("splitline", "Splitline", "Two-Column", "sidebar-right", "sans", "slate", "chips", "normal", { sidebarTone: "soft" }),
  spec("column", "Column", "Two-Column", "sidebar-left", "serif", "charcoal", "inline", "normal", { sidebarTone: "soft" }),
  spec("panel", "Panel", "Two-Column", "sidebar-right", "sans", "charcoal", "chips", "normal", { sidebarTone: "dark" }),
  spec("axis", "Axis", "Two-Column", "sidebar-left", "sans", "navy", "bars", "normal", { sidebarTone: "dark" }),
  spec("frame", "Frame", "Two-Column", "sidebar-right", "slab", "steel", "inline", "normal", { sidebarTone: "soft" }),

  // ---- Creative (tasteful colour, still recruiter-friendly) ----------------
  spec("aurora", "Aurora", "Creative", "sidebar-left", "sans", "plum", "chips", "normal", { sidebarTone: "dark" }),
  spec("bloom", "Bloom", "Creative", "sidebar-left", "serif", "maroon", "inline", "normal", { sidebarTone: "soft" }),
  spec("coral", "Coral", "Creative", "sidebar-right", "sans", "bronze", "chips", "normal", { sidebarTone: "dark" }),
  spec("verde", "Verde", "Creative", "sidebar-left", "sans", "forest", "chips", "normal", { sidebarTone: "soft" }),
];

export const CATEGORIES: Category[] = [
  "ATS-Optimized",
  "Professional",
  "Modern",
  "Minimal",
  "Technical",
  "Executive",
  "Two-Column",
  "Creative",
];

/** Single-column layouts are what ATS parsers read most reliably. */
export function isAtsSafe(s: TemplateSpec): boolean {
  return s.layout !== "sidebar-left" && s.layout !== "sidebar-right";
}

export const DEFAULT_TEMPLATE_ID = "harvard";

const SPEC_BY_ID = new Map(TEMPLATE_SPECS.map((s) => [s.id, s]));

export function getSpec(id: string): TemplateSpec {
  return SPEC_BY_ID.get(id) ?? SPEC_BY_ID.get(DEFAULT_TEMPLATE_ID)!;
}

export function isTemplateId(id: string): boolean {
  return SPEC_BY_ID.has(id);
}
