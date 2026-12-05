// Data model for the resume builder.
// A single ResumeData object drives every template and the live preview.

// A template id is just a string key into the TEMPLATE_SPECS list
// (see templateSpecs.ts). It used to be a fixed 4-value union; it is now open
// so the library can hold 50+ templates without touching this type.
export type TemplateId = string;

export interface ExperienceEntry {
  company: string;
  role: string;
  dates: string;
  bullets: string[];
}

export interface EducationEntry {
  school: string;
  degree: string;
  year: string;
}

// Skills grouped under a heading, e.g. { name: "Languages", items: ["Python", "SQL"] }.
export interface SkillGroup {
  name: string;
  items: string[];
}

// A user-added section (Achievements, Projects, Certifications, …):
// a title plus a list of lines rendered as bullets.
export interface CustomSection {
  id: string;
  title: string;
  items: string[];
}

export type BuiltinSection = "summary" | "experience" | "skills" | "education";
export const BUILTIN_SECTIONS: BuiltinSection[] = [
  "summary",
  "experience",
  "skills",
  "education",
];
export const BUILTIN_LABELS: Record<BuiltinSection, string> = {
  summary: "Profile",
  experience: "Experience",
  skills: "Skills",
  education: "Education",
};

/** Ready-made section names offered by "Add a section". */
export const SECTION_PRESETS = [
  "Achievements",
  "Projects",
  "Certifications",
  "Awards",
  "Languages",
  "Volunteering",
  "Publications",
];

/** How many printed pages the resume should fit on. */
export type PageTarget = 1 | 2;

export interface ResumeData {
  name: string;
  title: string;
  email: string;
  phone: string;
  location: string;
  links: string[];
  summary: string;
  /** Legacy flat list — kept so older saved resumes still load (see normalizeResume). */
  skills: string[];
  /** Categorised skills — what the builder edits and the templates render. */
  skillGroups: SkillGroup[];
  experience: ExperienceEntry[];
  education: EducationEntry[];
  customSections: CustomSection[];
  /** Section keys in display order: a BuiltinSection or "custom:<id>". */
  sectionOrder: string[];
  pageTarget: PageTarget;
  /** Optional: section keys (same keys as sectionOrder) that stay in the editor but are left
      out of the page, the PDF, the DOCX and every server call. Hiding never deletes content. */
  hidden?: string[];
  /** Optional: design choices on top of the template (see builder/style.ts). Missing = template defaults. */
  style?: ResumeStyle;
}

// ---- Design choices ------------------------------------------------------------------------
/** Typefaces the builder offers: the three the templates already use, two system standards,
    and the app's display face (Design mode only; ATS-friendly mode swaps it out). */
export type FontFamilyId = "inter" | "plex" | "source-serif" | "arial" | "georgia" | "space-grotesk";
export type HeadingStyle = "hairline" | "rule" | "uppercase" | "uppercase-rule" | "plain";
export type BuilderMode = "ats" | "design";
export type SkillsDisplay = "inline" | "chips" | "bars";

export interface ResumeStyle {
  /** "ats" forces a single reading order and plain styling; "design" allows everything with warnings. */
  mode?: BuilderMode;
  font?: FontFamilyId;
  /** Base body size in points, 9 to 12. */
  sizePt?: number;
  /** Accent colour, #rrggbb. */
  accent?: string;
  /** Page margin in millimetres, 10 to 25. */
  marginMm?: number;
  /** Line height, 1.0 to 1.6. */
  line?: number;
  /** Space above each section in px at 100% size, 8 to 32. */
  sectionGap?: number;
  heading?: HeadingStyle;
  /** Only sidebar templates can change this: "single" folds the sidebar into one column. */
  columns?: "template" | "single";
  skills?: SkillsDisplay;
}

export const STYLE_LIMITS = {
  sizePt: [9, 12],
  marginMm: [10, 25],
  line: [1, 1.6],
  sectionGap: [8, 32],
} as const;

const FONT_IDS: FontFamilyId[] = ["inter", "plex", "source-serif", "arial", "georgia", "space-grotesk"];
const HEADINGS: HeadingStyle[] = ["hairline", "rule", "uppercase", "uppercase-rule", "plain"];
const SKILLS: SkillsDisplay[] = ["inline", "chips", "bars"];

function clampNum(v: unknown, [lo, hi]: readonly [number, number]): number | undefined {
  if (typeof v !== "number" || !Number.isFinite(v)) return undefined;
  return Math.min(hi, Math.max(lo, v));
}

/** Keep only valid design values; anything unknown falls back to the template's own. */
export function sanitizeStyle(raw: unknown): ResumeStyle | undefined {
  if (!raw || typeof raw !== "object") return undefined;
  const r = raw as Record<string, unknown>;
  const out: ResumeStyle = {};
  if (r.mode === "ats" || r.mode === "design") out.mode = r.mode;
  if (FONT_IDS.includes(r.font as FontFamilyId)) out.font = r.font as FontFamilyId;
  if (typeof r.accent === "string" && /^#[0-9a-f]{6}$/i.test(r.accent)) out.accent = r.accent.toLowerCase();
  if (HEADINGS.includes(r.heading as HeadingStyle)) out.heading = r.heading as HeadingStyle;
  if (r.columns === "single" || r.columns === "template") out.columns = r.columns;
  if (SKILLS.includes(r.skills as SkillsDisplay)) out.skills = r.skills as SkillsDisplay;
  const size = clampNum(r.sizePt, STYLE_LIMITS.sizePt);
  if (size !== undefined) out.sizePt = size;
  const margin = clampNum(r.marginMm, STYLE_LIMITS.marginMm);
  if (margin !== undefined) out.marginMm = margin;
  const line = clampNum(r.line, STYLE_LIMITS.line);
  if (line !== undefined) out.line = line;
  const gap = clampNum(r.sectionGap, STYLE_LIMITS.sectionGap);
  if (gap !== undefined) out.sectionGap = gap;
  return Object.keys(out).length ? out : undefined;
}

export const customKey = (id: string) => `custom:${id}`;

export function newSectionId(): string {
  return Math.random().toString(36).slice(2, 9);
}

// An empty resume — the starting point when the user clears everything.
export const blankResume: ResumeData = {
  name: "",
  title: "",
  email: "",
  phone: "",
  location: "",
  links: [],
  summary: "",
  skills: [],
  skillGroups: [],
  experience: [],
  education: [],
  customSections: [],
  sectionOrder: [...BUILTIN_SECTIONS],
  pageTarget: 1,
};

/**
 * Fill in missing fields so resumes saved by older versions keep working:
 * - an old flat skills list becomes a single "Skills" category;
 * - the section order always lists every section exactly once;
 * - page target defaults to one page.
 */
export function normalizeResume(raw: Partial<ResumeData>): ResumeData {
  const merged: ResumeData = { ...blankResume, ...raw };

  let skillGroups = Array.isArray(merged.skillGroups) ? merged.skillGroups : [];
  let skills = Array.isArray(merged.skills) ? merged.skills : [];
  if (skillGroups.length === 0 && skills.length > 0) {
    skillGroups = [{ name: "Skills", items: skills }];
    skills = [];
  }

  const customSections = Array.isArray(merged.customSections)
    ? merged.customSections
    : [];
  const valid = [
    ...BUILTIN_SECTIONS,
    ...customSections.map((c) => customKey(c.id)),
  ];
  const sectionOrder = (Array.isArray(merged.sectionOrder) ? merged.sectionOrder : [])
    .filter((k, i, arr) => valid.includes(k) && arr.indexOf(k) === i);
  for (const k of valid) if (!sectionOrder.includes(k)) sectionOrder.push(k);

  const hidden = (Array.isArray(merged.hidden) ? merged.hidden : []).filter(
    (k, i, arr) => valid.includes(k) && arr.indexOf(k) === i,
  );
  const style = sanitizeStyle(merged.style);

  const out: ResumeData = {
    ...merged,
    skills,
    skillGroups,
    customSections,
    sectionOrder,
    pageTarget: merged.pageTarget === 2 ? 2 : 1,
  };
  // Optional fields are left off entirely when empty, so older saved data compares equal.
  delete out.hidden;
  delete out.style;
  if (hidden.length) out.hidden = hidden;
  if (style) out.style = style;
  return out;
}

/** Section label as printed. ATS-friendly mode uses the standard word "Summary". */
export function sectionTitle(data: ResumeData, key: string, ats = false): string {
  if (key.startsWith("custom:")) {
    const c = data.customSections.find((s) => customKey(s.id) === key);
    return c?.title.trim() || "Section";
  }
  if (key === "summary" && ats) return "Summary";
  return BUILTIN_LABELS[key as BuiltinSection] ?? key;
}

/**
 * The resume exactly as it is exported: hidden sections and blank lines removed, builder-only
 * fields (hidden, style) dropped. This is the `StructuredResume` the server endpoints accept
 * (they reject unknown fields), and what the PDF/DOCX checks compare against.
 */
export function toStructured(data: ResumeData): ResumeData {
  const hidden = new Set(data.hidden ?? []);
  const clean = (xs: string[]) => xs.map((x) => x.trim()).filter(Boolean);
  const { hidden: _h, style: _s, ...rest } = data;
  return {
    ...rest,
    links: clean(rest.links),
    summary: hidden.has("summary") ? "" : rest.summary.trim(),
    skills: [],
    skillGroups: hidden.has("skills")
      ? []
      : rest.skillGroups.map((g) => ({ name: g.name.trim(), items: clean(g.items) })).filter((g) => g.items.length),
    experience: hidden.has("experience") ? [] : rest.experience.map((e) => ({ ...e, bullets: clean(e.bullets) })),
    education: hidden.has("education") ? [] : rest.education,
    customSections: rest.customSections
      .filter((c) => !hidden.has(customKey(c.id)))
      .map((c) => ({ ...c, items: clean(c.items) })),
    sectionOrder: rest.sectionOrder.filter((k) => !hidden.has(k)),
  };
}

// A realistic filled-in resume used for the "Load sample" button and the
// template gallery thumbnails.
export const sampleResume: ResumeData = {
  name: "Alex Morgan",
  title: "Senior Frontend Engineer",
  email: "alex.morgan@email.com",
  phone: "+1 (555) 234-9870",
  location: "San Francisco, CA",
  links: ["linkedin.com/in/alexmorgan", "github.com/alexmorgan"],
  summary:
    "Frontend engineer with 7+ years building fast, accessible web apps in React and TypeScript. Led design-system and performance work that cut load times in half and shipped features used by millions of people.",
  skills: [],
  skillGroups: [
    { name: "Languages", items: ["TypeScript", "JavaScript", "HTML", "CSS"] },
    { name: "Frameworks", items: ["React", "Next.js", "Node.js", "Redux"] },
    { name: "Testing & Tools", items: ["Jest", "Playwright", "Git", "CI/CD", "Figma"] },
    { name: "Practices", items: ["Accessibility (WCAG)", "Performance", "Design systems"] },
  ],
  experience: [
    {
      company: "Brightwave",
      role: "Senior Frontend Engineer",
      dates: "2021 — Present",
      bullets: [
        "Rebuilt the checkout flow in React and TypeScript, lifting conversion by 18% and cutting bounce rate on mobile.",
        "Created a shared component library adopted by 5 teams, reducing duplicate UI code by roughly 40%.",
        "Mentored 4 engineers and introduced automated accessibility checks into the CI pipeline.",
      ],
    },
    {
      company: "Nimbus Labs",
      role: "Frontend Engineer",
      dates: "2018 — 2021",
      bullets: [
        "Shipped a real-time dashboard handling 10k concurrent users with sub-second updates.",
        "Improved Largest Contentful Paint from 4.1s to 1.9s through code-splitting and image optimisation.",
      ],
    },
  ],
  education: [
    {
      school: "University of California, Berkeley",
      degree: "B.S. in Computer Science",
      year: "2014 — 2018",
    },
  ],
  customSections: [
    {
      id: "achievements",
      title: "Achievements",
      items: [
        "Speaker at a regional React meetup on design-system performance.",
        "Maintainer of an open-source accessible component library.",
      ],
    },
  ],
  sectionOrder: ["summary", "experience", "skills", "custom:achievements", "education"],
  pageTarget: 1,
};
