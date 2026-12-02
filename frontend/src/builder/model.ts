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

  return {
    ...merged,
    skills,
    skillGroups,
    customSections,
    sectionOrder,
    pageTarget: merged.pageTarget === 2 ? 2 : 1,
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
