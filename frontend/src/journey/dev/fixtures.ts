// DEV ONLY. Contract-shaped responses for the endpoints that the server doesn't have yet, so
// the journey can be built and screenshotted. Built for the synthetic corpus resume
// r01-data-junior-pdf-2col.pdf (Arjun Das, example.com address); every line number below
// refers to that file's lines. Never imported by the app; App.tsx loads the harness only
// when import.meta.env.DEV is true.
import type { ResumeDocument } from "../../resumeModel";

type Req = { url: string; method: string; body: Record<string, unknown> | null };

export const FIXTURE_JD = `Junior Data Analyst, Northwind Retail Analytics (Bengaluru, hybrid)

We are hiring a Junior Data Analyst to turn store and e-commerce data into weekly decisions for our merchandising team.

Requirements
- Bachelor's degree in Computer Science, Statistics or a related field
- 1+ years of experience in a data analyst or similar role
- Strong SQL skills (joins, window functions)
- Python with Pandas for data cleaning
- Experience building dashboards in Power BI or Tableau
- Advanced Excel (pivot tables, lookups)
- Clear written and verbal communication with non-technical stakeholders

Nice to have
- Experience with AWS or another cloud data warehouse
- Knowledge of A/B testing and basic statistics
- Familiarity with Git
- Retail or e-commerce domain experience`;

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

function ev(doc: ResumeDocument, line: number, term: string | null, context: string) {
  const l = doc.lines.find((x) => x.n === line);
  const text = l?.text ?? "";
  const at = term ? text.indexOf(term) : -1;
  return { line, text, section: l?.section ?? "", context, start: at >= 0 ? at : null, end: at >= 0 ? at + term!.length : null };
}

function match(doc: ResumeDocument) {
  const R = (
    id: string,
    requirement: string,
    priority: "must" | "nice",
    category: string,
    status: string,
    strength: string,
    confidence: number,
    reason: string,
    fix: string,
    evidence: ReturnType<typeof ev>[],
  ) => ({ id, requirement, priority, kind: category, category, status, strength, confidence, score: status === "MATCHED" ? 1 : 0.5, reason, fix, evidence });
  const requirements = [
    R("r1", "SQL", "must", "skill", "MATCHED", "demonstrated", 0.92, "Your capstone project shows you cleaning data with SQL.", "", [ev(doc, 20, "SQL", "project"), ev(doc, 3, "SQL", "skills_list")]),
    R("r2", "Python", "must", "skill", "MATCHED", "demonstrated", 0.9, "Your Delta Motors role shows Python used on real data.", "", [ev(doc, 17, "Python", "employment"), ev(doc, 7, "Python", "skills_list")]),
    R("r3", "Pandas", "must", "tool", "UNVERIFIED", "mentioned", 0.6, "Pandas is in your skills list, but no job or project shows you using it.", "If you used Pandas for the Python cleaning work, say so in that point.", [ev(doc, 4, "Pandas", "skills_list")]),
    R("r4", "Power BI", "must", "tool", "MATCHED", "demonstrated", 0.88, "Shown in your current role.", "", [ev(doc, 15, "Power BI", "employment"), ev(doc, 5, "Power BI", "skills_list")]),
    R("r5", "Tableau", "must", "tool", "MISSING", "transferable", 0.7, "Tableau isn’t in your resume. Power BI is a related dashboard tool, so the job may accept it (it says “Power BI or Tableau”).", "Mention Tableau only if you have used it.", [ev(doc, 15, "Power BI", "employment")]),
    R("r6", "Advanced Excel (pivot tables, lookups)", "must", "tool", "PARTIAL", "mentioned", 0.55, "Excel is listed, but pivot tables and lookups aren’t mentioned.", "If you use pivot tables or lookups, add one point that shows it.", [ev(doc, 6, "Excel", "skills_list")]),
    R("r7", "1+ years of experience as a data analyst or similar", "must", "experience", "MATCHED", "demonstrated", 0.8, "Data Scientist at Delta Motors since 08/2023, more than two years.", "", [ev(doc, 14, null, "employment")]),
    R("r8", "Bachelor’s degree in Computer Science, Statistics or related", "must", "education", "PARTIAL", "partial", 0.65, "A BCA is a related bachelor’s degree; the job may count it.", "Spell out “Bachelor of Computer Applications” so the system can match it.", [ev(doc, 9, null, "education")]),
    R("r9", "Communication with non-technical stakeholders", "must", "soft", "UNVERIFIED", "unverifiable", 0.3, "A resume can’t prove this by itself.", "Show it: a point where you explained results to a team or manager.", []),
    R("r10", "AWS or a cloud data warehouse", "nice", "tool", "MISSING", "missing", 0.85, "No cloud platform appears in your resume.", "", []),
    R("r11", "A/B testing and basic statistics", "nice", "skill", "MISSING", "missing", 0.8, "Not mentioned.", "", []),
    R("r12", "Git", "nice", "tool", "MISSING", "missing", 0.85, "Not mentioned.", "", []),
    R("r13", "Retail or e-commerce domain", "nice", "domain", "MISSING", "missing", 0.6, "Your work is at a motors company; no retail work is shown.", "", []),
  ];
  const counts = { MATCHED: 0, PARTIAL: 0, UNVERIFIED: 0, MISSING: 0 } as Record<string, number>;
  for (const r of requirements) counts[r.status]++;
  const kw = (name: string, lines: number[]) => ({ name, found: lines.length > 0, lines });
  return {
    fit_percent: 58,
    must: { total: 9, met: 4, percent: 44 },
    nice: { total: 4, met: 0, percent: 0 },
    counts,
    requirements,
    keywords: [kw("SQL", [3, 20]), kw("Python", [7, 17]), kw("Pandas", [4]), kw("Power BI", [5, 15]), kw("Excel", [6]), kw("Tableau", []), kw("AWS", []), kw("Git", []), kw("A/B testing", [])],
    experience_required: { min_years: 1, max_years: null },
    candidate_experience_months: 28,
    score: { fit: 58, must_percent: 44, nice_percent: 0, weights: { must: 0.8, nice: 0.2 }, method: "Rules w-2026.12-1: mandatory 80%, preferred 20%; partial counts half." },
    version: "fixture",
  };
}

const STRUCTURED = {
  name: "Arjun Das",
  title: "",
  email: "arjun.das1@example.com",
  phone: "+91 94931 10332",
  location: "Kochi, India",
  links: [],
  summary: "Junior data analyst focused on clear, measurable results.",
  skills: [],
  skillGroups: [{ name: "Technical skills", items: ["SQL", "Pandas", "Power BI", "Excel", "Python"] }],
  experience: [
    {
      company: "Delta Motors",
      role: "Data Scientist",
      dates: "08/2023 - Present",
      bullets: ["Cleaned 48 thousand rows with Power BI, cutting errors by 32 percent", "Cleaned 85 thousand rows with Python, cutting errors by 14 percent"],
    },
  ],
  education: [{ school: "Example University", degree: "BCA", year: "2023" }],
  customSections: [{ id: "projects", title: "Academic projects", items: ["Capstone: Cleaned 8 thousand rows with SQL, cutting errors by 27 percent"] }],
  sectionOrder: ["summary", "experience", "skills", "education", "custom:projects"],
  pageTarget: 1,
  sources: { summary: [12], "experience.0.bullets.0": [15, 16], "experience.0.bullets.1": [17, 18], "custom:projects.items.0": [20, 21] },
};

const STAGES = [
  ["understand", "Reading your resume"],
  ["requirements", "Listing what the job asks for"],
  ["mapping", "Matching each requirement to your lines"],
  ["opportunities", "Finding wording that undersells you"],
  ["rewrite", "Rewording from your own lines"],
  ["keywords", "Using the job’s terms where you already qualify"],
  ["validate", "Checking every change against your resume"],
  ["rescore", "Scoring the new version"],
  ["prepare", "Preparing your review"],
] as const;

const RESULT = {
  base: STRUCTURED,
  changes: [
    {
      id: "c1",
      kind: "summary",
      op: "set",
      path: "summary",
      before: "Junior data analyst focused on clear, measurable results.",
      after: "Junior data analyst who cleans and reports on data with SQL, Python and Power BI, focused on clear, measurable results.",
      reason: "Names the three tools this job asks for first. All three are already in your skills and your work.",
      source_lines: [12, 3, 7, 5],
      status: "proposed",
      validator_note: null,
    },
    {
      id: "c2",
      kind: "rewrite",
      op: "set",
      path: "experience.0.bullets.0",
      before: "Cleaned 48 thousand rows with Power BI, cutting errors by 32 percent",
      after: "Cleaned 48 thousand rows of data in Power BI, cutting errors by 32 percent",
      reason: "Reads as data work, in the job’s words, without changing the numbers.",
      source_lines: [15, 16],
      status: "proposed",
      validator_note: null,
    },
    {
      id: "c3",
      kind: "rewrite",
      op: "set",
      path: "experience.0.bullets.1",
      before: "Cleaned 85 thousand rows with Python, cutting errors by 14 percent",
      after: "Cleaned 85 thousand rows of data with Python, cutting errors by 14 percent",
      reason: "Matches the job’s “Python for data cleaning” wording.",
      source_lines: [17, 18],
      status: "proposed",
      validator_note: null,
    },
    {
      id: "c4",
      kind: "skills_order",
      op: "order",
      order: [0, 4, 2, 3, 1],
      path: "skillGroups.0.items",
      before: ["SQL", "Pandas", "Power BI", "Excel", "Python"],
      after: ["SQL", "Python", "Power BI", "Excel", "Pandas"],
      reason: "Puts the job’s mandatory skills first, so they’re read first.",
      source_lines: [3, 4, 5, 6, 7],
      status: "proposed",
      validator_note: null,
    },
    {
      id: "c5",
      kind: "rewrite",
      op: "set",
      path: "custom:projects.items.0",
      before: "Capstone: Cleaned 8 thousand rows with SQL, cutting errors by 27 percent",
      after: "Capstone: Built a Tableau dashboard after cleaning 8 thousand rows with SQL, cutting errors by 27 percent",
      reason: "Would show a dashboard tool the job asks for.",
      source_lines: [20, 21],
      status: "rejected",
      validator_note: "Adds “Tableau”, which isn’t on line 20 or anywhere in your resume.",
    },
    {
      id: "c6",
      kind: "summary",
      op: "set",
      path: "summary",
      before: "Junior data analyst focused on clear, measurable results.",
      after: "Data analyst with 2+ years of experience focused on clear, measurable results.",
      reason: "States your experience up front.",
      source_lines: [12, 14],
      status: "rejected",
      validator_note: "Adds “2+ years”, a number your resume doesn’t state.",
    },
  ],
  original: { ats: 87, quality: 64, fit: 58, must_met: 4, must_total: 9, nice_met: 0, nice_total: 4 },
  optimized: { ats: 88, quality: 70, fit: 61, must_met: 4, must_total: 9, nice_met: 0, nice_total: 4 },
  questions: [
    { requirement_id: "r5", requirement: "Tableau", status: "MISSING", question: "Have you built anything in Tableau? If so, where?" },
    { requirement_id: "r10", requirement: "AWS", status: "MISSING", question: "Have you used AWS or another cloud data warehouse?" },
  ],
  remaining_gaps: [
    { requirement: "Tableau", priority: "must", why: "No line shows Tableau. Power BI is related, and the job accepts either, but it isn’t the same tool." },
    { requirement: "AWS or a cloud data warehouse", priority: "nice", why: "No cloud platform appears in your resume." },
    { requirement: "A/B testing and basic statistics", priority: "nice", why: "Not mentioned anywhere." },
  ],
  iterations: 2,
  stop_reason: "a second pass raised no score",
};

const JOBS = [
  { id: "fx-1", title: "Junior Data Analyst", company: "Northwind Retail Analytics", location: "Bengaluru", remote: false, match_label: "good", why: ["SQL, Python and Power BI are all shown in your work", "Asks for 1+ years; you have about 2"], missing: ["Tableau", "A/B testing"], days: 1 },
  { id: "fx-2", title: "Data Analyst, Reporting", company: "Example Logistics", location: "Kochi", remote: false, match_label: "strong", why: ["Power BI dashboards are the main duty", "In your city"], missing: [], days: 3 },
  { id: "fx-3", title: "Business Intelligence Associate", company: "Sample Fintech", location: "Remote", remote: true, match_label: "potential", why: ["SQL is shown in a project"], missing: ["Looker", "dbt", "Statistics"], days: 6 },
  { id: "fx-4", title: "Analytics Intern (6 months)", company: "Demo Health", location: "Chennai", remote: false, match_label: "low", why: ["Python is shown"], missing: ["R", "Clinical data"], days: 9 },
].map((j) => {
  const d = new Date(Date.now() - j.days * 86400000).toISOString().slice(0, 10);
  return {
    id: j.id,
    title: j.title,
    company: j.company,
    location: j.location,
    remote: j.remote,
    salary: null,
    posted: d,
    url: `https://example.com/jobs/${j.id}`,
    source: "fixture",
    source_url: "https://example.com",
    tags: [],
    snippet: "Synthetic posting for the dev harness.",
    match: null,
    score: 0,
    has_description: true,
    match_label: j.match_label,
    why: j.why,
    missing: j.missing,
  };
});

/** A fetch that answers the journey's calls from fixtures. `mode`: "full" (everything works), "fail" (optimiser fails). */
export function fixtureFetch(mode: string, real: (u: string, i?: RequestInit) => Promise<Response>) {
  let polls = 0;
  const wait = (ms: number) => new Promise((r) => setTimeout(r, ms));
  return async (url: string, init?: RequestInit): Promise<Response> => {
    const path = url.replace(/^https?:\/\/[^/]+/, "");
    const req: Req = { url: path, method: init?.method ?? "GET", body: init?.body ? JSON.parse(String(init.body)) : null };
    const doc = req.body?.resume as ResumeDocument | undefined;
    await wait(350);
    if (path === "/v2/scores" && doc) {
      // The live score, with the contract's new summary and severities added.
      const r = await real(url, init);
      const s = await r.json();
      s.summary = {
        weights_version: "w-2026.12-1 (fixture)",
        ats_compatibility: {
          score: s.ats_score,
          parts: [
            { name: "Contact details found", weight: 0.3, score: 100 },
            { name: "Standard section headings", weight: 0.3, score: 92 },
            { name: "Text reads in order", weight: 0.4, score: 74 },
          ],
          explanation: "Can software find your contact details, sections and dates, in order?",
        },
        resume_quality: {
          score: 64,
          parts: [
            { name: "Points show results", weight: 0.5, score: 80 },
            { name: "Length and detail", weight: 0.3, score: 40 },
            { name: "No repeated wording", weight: 0.2, score: 60 },
          ],
          explanation: "Do your points say what you did and what it achieved? Separate from whether software can read it.",
        },
        parsing: {
          confidence: 0.78,
          level: "medium",
          reasons: ["Two-column layout: the left column was read first.", "Two points were split mid-word across lines (17–18, 20–21)."],
        },
      };
      for (const c of s.categories ?? [])
        for (const k of c.checks ?? []) {
          k.severity = k.kind === "penalty" || /contact|email|phone|section/i.test(k.reason) ? "critical" : "improvement";
          k.evidence = (k.evidence ?? []).map((t: string) => ({ text: t, line: doc.lines.find((l) => l.text === t)?.n ?? null }));
        }
      return json(200, s);
    }
    if (path === "/v2/matches" && doc) return json(200, match(doc));
    if (path === "/v2/profile" && doc) {
      const confirmed = req.body?.confirmed_stage as string | undefined;
      return json(200, {
        stage: confirmed ?? "unknown",
        label: confirmed ? { fresher: "Fresher", experienced: "Early career, working", career_switcher: "Changing careers" }[confirmed] ?? confirmed : "Early career",
        confident: !!confirmed,
        evidence: [
          { line: 14, text: doc.lines.find((l) => l.n === 14)?.text ?? "" },
          { line: 10, text: doc.lines.find((l) => l.n === 10)?.text ?? "" },
        ],
        graduation: { year: 2023, month: null, expected: false },
        experience_months: 28,
        internship_months: 0,
        question: confirmed ? null : { text: "Your title says Data Scientist, but the summary says junior. Which describes you best?", options: ["fresher", "experienced", "career_switcher"] },
      });
    }
    if (path === "/v2/resumes/structured") return json(200, { resume: STRUCTURED });
    if (path === "/v2/structured/scores") {
      return json(200, {
        ats_compatibility: { score: 88, parts: [], explanation: "" },
        resume_quality: { score: 69, parts: [], explanation: "" },
        parsing: { confidence: 0.95, level: "high", reasons: [] },
        match: req.body?.job ? { fit: 60, must: 44, nice: 0 } : null,
        text_lines: 18,
      });
    }
    if (path === "/v2/optimizations" && req.method === "POST") {
      polls = 0;
      return json(200, { id: "opt-fixture" });
    }
    if (path.startsWith("/v2/optimizations/")) {
      polls++;
      const at = Math.floor(polls / 2);
      if (mode === "fail" && at >= 4) return json(200, { state: "failed", stages: [], error: "the rewrite model didn’t answer in time", result: null });
      const stages = STAGES.map(([key, label], i) => ({
        key,
        label,
        state: i < at ? (key === "keywords" ? "skipped" : "done") : i === at ? "running" : "pending",
        note: i < at && key === "keywords" ? "Every keyword you qualify for is already in your resume." : i < at && key === "validate" ? "2 changes blocked" : null,
      }));
      if (at >= STAGES.length) return json(200, { state: "done", stages, error: null, result: RESULT });
      return json(200, { state: "running", stages, error: null, result: null });
    }
    if (path === "/jobs/recommend") {
      return json(200, {
        ok: true,
        jobs: JOBS,
        sections: [
          { id: "matching", title: "Analyst roles for your level", note: null, jobs: ["fx-2", "fx-1", "fx-3"].map((i) => JOBS.find((j) => j.id === i)) },
          { id: "intern", title: "Internships", note: "Shown because you said you’re early in your career.", jobs: [JOBS[3]] },
        ],
        generated_at: new Date().toISOString(),
      });
    }
    if (path === "/jobs/summarize") return json(200, { ok: true, description: FIXTURE_JD });
    if (path === "/v2/cover-letters") {
      const job = req.body?.job as { title?: string; company?: string } | null;
      return json(200, {
        cover_letter: `Dear Hiring Manager,\n\nI am applying for the ${job?.title || "analyst"} role${job?.company ? ` at ${job.company}` : ""}. At Delta Motors I clean large datasets with Python and Power BI; in one project I cut errors by 32 percent across 48 thousand rows.\n\nMy capstone used SQL for the same kind of work, and I would bring that care to your weekly merchandising reports.\n\nThank you for your time.\n\nArjun Das`,
        check: [],
      });
    }
    return real(url, init);
  };
}
