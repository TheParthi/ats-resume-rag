// Search-engine-style suggestions for the Job Search box. Everything here is
// local and synchronous: no network call per keystroke. The lists are curated
// for job seekers in India (plus remote / big world cities).

export type SuggestionKind = "recent" | "title" | "skill" | "location" | "live";

export interface Suggestion {
  text: string;
  kind: SuggestionKind;
}

// ---- Curated lists ---------------------------------------------------------
export const JOB_TITLES: string[] = [
  // Software / web
  "Software Engineer", "Software Developer", "Senior Software Engineer", "Associate Software Engineer",
  "Frontend Developer", "Frontend Engineer", "Backend Developer", "Backend Engineer",
  "Full Stack Developer", "Full Stack Engineer", "Web Developer", "React Developer",
  "Angular Developer", "Vue.js Developer", "Node.js Developer", "Python Developer",
  "Java Developer", "Java Full Stack Developer", ".NET Developer", "PHP Developer",
  "Golang Developer", "Ruby on Rails Developer", "JavaScript Developer", "TypeScript Developer",
  "Mobile App Developer", "Android Developer", "iOS Developer", "Flutter Developer",
  "React Native Developer", "Game Developer", "Embedded Software Engineer", "Firmware Engineer",
  "Salesforce Developer", "SAP Consultant", "SAP ABAP Developer", "WordPress Developer",
  "Shopify Developer", "Blockchain Developer", "Technical Lead", "Engineering Manager",
  "Solutions Architect", "Software Architect",
  // Data / AI
  "Data Analyst", "Junior Data Analyst", "Business Intelligence Analyst", "Power BI Developer",
  "Data Scientist", "Data Engineer", "Big Data Engineer", "Machine Learning Engineer",
  "AI Engineer", "Generative AI Engineer", "NLP Engineer", "Computer Vision Engineer",
  "MLOps Engineer", "Database Administrator", "SQL Developer", "PL/SQL Developer",
  "ETL Developer", "Data Entry Operator", "MIS Executive", "Research Analyst",
  "Statistician",
  // Cloud / infra / security
  "DevOps Engineer", "Cloud Engineer", "AWS Engineer", "Azure Engineer", "Site Reliability Engineer",
  "Platform Engineer", "System Administrator", "Linux Administrator", "Network Engineer",
  "Network Administrator", "Cyber Security Analyst", "Security Engineer", "SOC Analyst",
  "Penetration Tester", "IT Support Engineer", "Technical Support Engineer", "Desktop Support Engineer",
  "IT Administrator",
  // QA
  "QA Engineer", "QA Analyst", "Software Tester", "Manual Tester", "Automation Test Engineer",
  "Selenium Tester", "Performance Test Engineer", "SDET",
  // Design / product
  "UI/UX Designer", "UI Designer", "UX Designer", "Product Designer", "Graphic Designer",
  "Visual Designer", "Motion Graphics Designer", "Video Editor", "Animator", "Interior Designer",
  "Fashion Designer", "Product Manager", "Associate Product Manager", "Product Owner",
  "Project Manager", "Program Manager", "Scrum Master", "Business Analyst", "Technical Writer",
  // Business / people
  "HR Executive", "HR Generalist", "HR Manager", "HR Intern", "Recruiter", "Technical Recruiter",
  "Talent Acquisition Specialist", "Operations Executive", "Operations Manager", "Office Administrator",
  "Executive Assistant", "Admin Executive",
  // Sales / marketing / content
  "Sales Executive", "Sales Manager", "Business Development Executive", "Business Development Manager",
  "Inside Sales Representative", "Account Manager", "Marketing Executive", "Marketing Manager",
  "Digital Marketing Executive", "Digital Marketing Specialist", "SEO Specialist", "SEO Analyst",
  "Social Media Manager", "Performance Marketing Manager", "Content Writer", "Copywriter",
  "Content Strategist", "Content Creator", "Public Relations Executive",
  // Finance
  "Accountant", "Accounts Executive", "Chartered Accountant", "Financial Analyst", "Finance Executive",
  "Auditor", "Tax Consultant", "Investment Banking Analyst", "Credit Analyst", "Bank PO",
  // Customer-facing
  "Customer Support Executive", "Customer Service Representative", "Customer Success Manager",
  "Call Center Executive", "BPO Voice Process", "BPO Non Voice Process", "Telecaller",
  "Front Office Executive", "Receptionist",
  // Education / health
  "Teacher", "Primary Teacher", "Mathematics Teacher", "English Teacher", "Lecturer",
  "Assistant Professor", "Tutor", "Nurse", "Staff Nurse", "Pharmacist", "Medical Coder",
  "Medical Representative", "Lab Technician", "Physiotherapist", "Doctor",
  // Engineering (core)
  "Mechanical Engineer", "Civil Engineer", "Electrical Engineer", "Electronics Engineer",
  "Production Engineer", "Quality Engineer", "Quality Control Inspector", "Maintenance Engineer",
  "Site Engineer", "Design Engineer", "AutoCAD Draftsman", "Chemical Engineer", "Process Engineer",
  "Automobile Engineer", "Instrumentation Engineer",
  // Logistics / other
  "Supply Chain Analyst", "Logistics Executive", "Warehouse Supervisor", "Purchase Executive",
  "Store Keeper", "Delivery Executive", "Driver", "Chef", "Hotel Management Trainee",
  "Legal Associate", "Lawyer", "Company Secretary", "Graduate Engineer Trainee", "Management Trainee",
  "Data Analyst Intern", "Software Engineer Intern", "Marketing Intern", "Graphic Design Intern",
];

export const SKILLS: string[] = [
  "React", "Angular", "Vue.js", "Next.js", "JavaScript", "TypeScript", "HTML", "CSS", "Tailwind CSS",
  "Redux", "Node.js", "Express.js", "NestJS", "Python", "Django", "Flask", "FastAPI", "Java",
  "Spring Boot", "Hibernate", "Kotlin", "Swift", "Flutter", "Dart", "React Native", "C", "C++", "C#",
  ".NET", "ASP.NET", "Go", "Rust", "PHP", "Laravel", "Ruby on Rails", "SQL", "MySQL", "PostgreSQL",
  "MongoDB", "Oracle", "PL/SQL", "SQL Server", "Redis", "Elasticsearch", "GraphQL", "REST API",
  "Microservices", "AWS", "Azure", "Google Cloud", "Docker", "Kubernetes", "Terraform", "Jenkins",
  "CI/CD", "Git", "Linux", "Ansible", "Excel", "Advanced Excel", "Power BI", "Tableau", "Looker",
  "Pandas", "NumPy", "Machine Learning", "Deep Learning", "TensorFlow", "PyTorch", "NLP", "LLM",
  "Generative AI", "Spark", "Hadoop", "Airflow", "Snowflake", "Databricks", "Statistics", "R",
  "Figma", "Adobe XD", "Photoshop", "Illustrator", "Canva", "Selenium", "Cypress", "Playwright",
  "JMeter", "Postman", "Jira", "Salesforce", "SAP", "Tally", "GST", "SEO", "Google Ads",
  "Google Analytics", "AutoCAD", "SolidWorks", "CATIA", "MATLAB",
];

export const LOCATIONS: string[] = [
  "Bangalore", "Chennai", "Hyderabad", "Bengaluru", "Pune", "Mumbai", "Delhi NCR", "Delhi", "Noida",
  "Gurgaon", "Gurugram", "Kolkata", "Coimbatore", "Kochi", "Ahmedabad", "Jaipur", "Trichy",
  "Madurai", "Chandigarh", "Indore", "Lucknow", "Bhubaneswar", "Thiruvananthapuram", "Mysore",
  "Mangalore", "Nagpur", "Vadodara", "Surat", "Visakhapatnam", "Vijayawada", "Salem", "Tirunelveli",
  "Puducherry", "Hosur", "Navi Mumbai", "Thane", "Remote", "Work from home", "India",
  "Singapore", "Dubai", "London", "Berlin", "Amsterdam", "Toronto", "New York", "San Francisco",
  "Sydney",
];

export const MODIFIERS: string[] = [
  "fresher", "intern", "internship", "remote", "work from home", "hybrid", "part time", "full time",
  "contract", "freelance", "senior", "junior", "entry level", "lead", "1 year experience",
  "2 years experience", "3 years experience", "5 years experience", "night shift", "immediate joiner",
];

// Shown as "{role} in X" when the input already looks like a complete role.
const TOP_LOCATIONS = ["Bangalore", "Chennai", "Hyderabad"];

// ---- Matching helpers --------------------------------------------------------
const norm = (s: string) => s.toLowerCase().replace(/\s+/g, " ").trim();

const KIND_ORDER: Record<SuggestionKind, number> = {
  recent: 0,
  live: 0, // "recent and live titles first among equals"
  title: 1,
  skill: 2,
  location: 3,
};

/** 0 = prefix of the whole string, 1 = prefix of a word, 2 = substring, -1 = none. */
function matchTier(candidate: string, q: string): number {
  const c = candidate.toLowerCase();
  if (c.startsWith(q)) return 0;
  const at = c.indexOf(q);
  if (at < 0) return -1;
  // Any occurrence that starts right after a non-alphanumeric char is a word prefix.
  for (let i = at; i >= 0; i = c.indexOf(q, i + 1)) {
    if (i === 0 || !/[a-z0-9]/.test(c[i - 1])) return 1;
  }
  return 2;
}

interface Ranked extends Suggestion {
  tier: number;
}

function byRank(a: Ranked, b: Ranked): number {
  return (
    a.tier - b.tier ||
    KIND_ORDER[a.kind] - KIND_ORDER[b.kind] ||
    a.text.length - b.text.length ||
    a.text.localeCompare(b.text)
  );
}

function rankPool(pool: Suggestion[], q: string): Ranked[] {
  const out: Ranked[] = [];
  for (const s of pool) {
    const tier = matchTier(s.text, q);
    if (tier >= 0) out.push({ ...s, tier });
  }
  return out.sort(byRank);
}

// Push suggestions in order, skipping case-insensitive duplicates and the
// input itself (picking that would just re-run what is already typed).
function collect(lists: Suggestion[][], input: string, max: number): Suggestion[] {
  const seen = new Set<string>([norm(input)]);
  const out: Suggestion[] = [];
  for (const list of lists) {
    for (const s of list) {
      if (out.length >= max) return out;
      const key = norm(s.text);
      if (!key || seen.has(key)) continue;
      seen.add(key);
      out.push({ text: s.text, kind: s.kind });
    }
  }
  return out;
}

// "python developer in ch" → { head: "python developer", frag: "ch" }.
// Also matches a trailing " in" (frag = ""). "intern" does not match.
function splitIn(raw: string): { head: string; frag: string } | null {
  const m = /^(.*\S)\s+in(?:\s+(.*))?$/i.exec(raw);
  if (!m) return null;
  return { head: m[1].replace(/\s+/g, " "), frag: (m[2] ?? "").trim() };
}

/**
 * Suggestions for the job search box, best first.
 * - empty input → up to 5 recent searches
 * - ranking: prefix of whole string > prefix of a word > substring;
 *   recent + live titles win ties; de-duplicated case-insensitively
 * - "… in ch" completes the location ("… in Chennai")
 * - a complete-looking role also gets "{role} in {city}", "{role} remote", "{role} fresher"
 */
export function getSuggestions(
  input: string,
  recent: string[],
  liveTitles: string[],
  max = 8,
): Suggestion[] {
  const raw = input.replace(/\s+/g, " ").replace(/^\s+/, "");
  const q = norm(raw);

  if (!q) {
    return collect([recent.map((text) => ({ text, kind: "recent" as const }))], "", Math.min(5, max));
  }

  const pool: Suggestion[] = [
    ...recent.map((text) => ({ text, kind: "recent" as const })),
    ...liveTitles.map((text) => ({ text, kind: "live" as const })),
    ...JOB_TITLES.map((text) => ({ text, kind: "title" as const })),
    ...SKILLS.map((text) => ({ text, kind: "skill" as const })),
    ...LOCATIONS.map((text) => ({ text, kind: "location" as const })),
  ];
  const direct = rankPool(pool, q);

  // 1) "{role} in {loc…}" → complete the location.
  const inParts = splitIn(raw);
  if (inParts) {
    const locs: Suggestion[] = inParts.frag
      ? rankPool(
          LOCATIONS.map((text) => ({ text, kind: "location" as const })),
          norm(inParts.frag),
        )
      : LOCATIONS.slice(0, max).map((text) => ({ text, kind: "location" as const }));
    const completions = locs.map((l) => ({ text: `${inParts.head} in ${l.text}`, kind: "location" as const }));
    // Matching recent searches still come first (they are the user's own words).
    const recentHits = direct.filter((s) => s.kind === "recent");
    return collect([recentHits, completions, direct], raw, max);
  }

  // 2) Complete the last word of a multi-word input: "data analyst sq" → "data analyst SQL".
  const words = q.split(" ");
  const lastWordCompletions: Suggestion[] = [];
  const endsWithSpace = /\s$/.test(input);
  if (words.length >= 2 && !endsWithSpace) {
    const frag = words[words.length - 1];
    if (frag.length >= 2) {
      const head = raw.trimEnd().slice(0, raw.trimEnd().length - frag.length).trimEnd();
      const extra = [
        ...SKILLS.map((text) => ({ text, kind: "skill" as const })),
        ...MODIFIERS.map((text) => ({ text, kind: "title" as const })),
      ];
      for (const s of rankPool(extra, frag)) {
        if (s.tier === 0) lastWordCompletions.push({ text: `${head} ${s.text}`, kind: s.kind });
      }
    }
  }

  // 3) Complete-looking role → offer location / remote / fresher variants.
  const exactTitle = JOB_TITLES.some((t) => norm(t) === q) || liveTitles.some((t) => norm(t) === q);
  const extensions: Suggestion[] = [];
  // (Skipped while the last word is clearly half-typed, e.g. "data analyst sq"
  // or "react dev" → "React Developer".)
  const midWord = direct.some((s) => {
    const t = norm(s.text);
    return s.tier === 0 && t.length > q.length && t[q.length] !== " ";
  });
  if (exactTitle || (words.length >= 2 && lastWordCompletions.length === 0 && !midWord)) {
    const base = raw.trimEnd();
    for (const loc of TOP_LOCATIONS) {
      if (!q.includes(loc.toLowerCase())) extensions.push({ text: `${base} in ${loc}`, kind: "location" });
    }
    if (!/\bremote\b/.test(q)) extensions.push({ text: `${base} remote`, kind: "location" });
    if (!/\bfresher\b/.test(q)) extensions.push({ text: `${base} fresher`, kind: "title" });
  }

  if (extensions.length === 0) {
    return collect([direct, lastWordCompletions], raw, max);
  }
  // Leave room for the extensions, then let direct matches fill any gap.
  const directFirst = direct.slice(0, Math.max(0, max - extensions.length));
  return collect([directFirst, extensions, direct], raw, max);
}

/** Split `text` into parts with the typed input marked, for bolding in the UI. */
export function highlightParts(text: string, input: string): { text: string; hit: boolean }[] {
  const q = norm(input);
  if (!q) return [{ text, hit: false }];
  const lower = text.toLowerCase();
  let at = lower.indexOf(q);
  let len = q.length;
  if (at < 0) {
    // e.g. last-word completion: bold the last typed word instead.
    const last = q.split(" ").pop() ?? "";
    at = last ? lower.lastIndexOf(last) : -1;
    len = last.length;
  }
  if (at < 0 || len === 0) return [{ text, hit: false }];
  const parts: { text: string; hit: boolean }[] = [];
  if (at > 0) parts.push({ text: text.slice(0, at), hit: false });
  parts.push({ text: text.slice(at, at + len), hit: true });
  if (at + len < text.length) parts.push({ text: text.slice(at + len), hit: false });
  return parts;
}

// ---- Recent searches (localStorage) -------------------------------------------
const RECENT_KEY = "resume-ai:recent-searches";
const RECENT_MAX = 8;

export function readRecent(): string[] {
  try {
    const raw = localStorage.getItem(RECENT_KEY);
    if (!raw) return [];
    const parsed: unknown = JSON.parse(raw);
    return Array.isArray(parsed)
      ? parsed.filter((x): x is string => typeof x === "string").slice(0, RECENT_MAX)
      : [];
  } catch {
    return [];
  }
}

/** Put `query` at the front (case-insensitive de-dupe), keep the last 8. Returns the new list. */
export function pushRecent(query: string): string[] {
  const text = query.replace(/\s+/g, " ").trim();
  const prev = readRecent();
  if (!text) return prev;
  const next = [text, ...prev.filter((q) => norm(q) !== norm(text))].slice(0, RECENT_MAX);
  try {
    localStorage.setItem(RECENT_KEY, JSON.stringify(next));
  } catch {
    // storage full / blocked — suggestions still work for this session
  }
  return next;
}
