#!/usr/bin/env node
// Template export test: prints EVERY template to PDF through the real builder page and re-reads
// each PDF with PyMuPDF (scripts/check_template_pdfs.py).
//
// How to run (dev server must be up; nothing here starts or stops servers):
//   cd frontend
//   node scripts/template-export-test.mjs [--base http://localhost:5174] [--out <dir>]
//        [--only harvard,vertex] [--variants short,long,long-ats] [--python <python.exe>] [--no-write]
//        [--dump <file>]   (only write the synthetic resumes as JSON)
//
// For each template x variant it: writes the synthetic resume + template into the builder's
// localStorage keys, opens /builder in headless Chrome, waits for fonts and the fit-to-page
// measurement, then calls CDP Page.printToPDF (A4 via @page, preferCSSPageSize) - the same
// print sheet the "Download PDF" button prints. The Python checker then verifies: every resume
// line is in the extracted text, page count = the builder's prediction (and <= target), no blank
// page, section headings in sectionOrder order for a top-to-bottom reader, text columns, and no
// text drawn outside the page box. Results go to src/builder/templateAts.json (used for the
// Templates page labels) and a full report next to the PDFs.
//
// Only synthetic resumes are used (below). Default PDF folder: <os tmp>/landed-template-test.
import { spawn, spawnSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(here, "..");
const arg = (name, dflt) => {
  const i = process.argv.indexOf(`--${name}`);
  return i > -1 ? process.argv[i + 1] : dflt;
};
const BASE = arg("base", "http://localhost:5174").replace(/\/+$/, "");
const OUT = path.resolve(arg("out", path.join(os.tmpdir(), "landed-template-test")));
const PY = arg("python", path.resolve(root, "../backend/venv/Scripts/python.exe"));
const ONLY = arg("only", "") ? arg("only").split(",") : null;
const VARIANTS = arg("variants", "short,long,long-ats").split(",");
const WRITE = !process.argv.includes("--no-write");
const CHROME = [
  "C:/Program Files/Google/Chrome/Application/chrome.exe",
  "C:/Program Files (x86)/Google/Chrome/Application/chrome.exe",
  "/usr/bin/google-chrome",
  "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
].find((f) => fs.existsSync(f));

// ---- template ids, read from the source so the list can never drift --------------------------
const specSrc = fs.readFileSync(path.join(root, "src/builder/templateSpecs.ts"), "utf8");
const TEMPLATES = [...specSrc.matchAll(/^\s*spec\("([a-z0-9-]+)",\s*"([^"]+)",\s*"([^"]+)",\s*"([a-z-]+)"/gm)].map((m) => ({
  id: m[1],
  name: m[2],
  category: m[3],
  layout: m[4],
}));
if (TEMPLATES.length < 50) throw new Error(`Only found ${TEMPLATES.length} templates in templateSpecs.ts`);

// ---- synthetic resumes ---------------------------------------------------------------------------
const SHORT = {
  name: "Priya Raman",
  title: "Junior Data Analyst",
  email: "priya.raman@example.com",
  phone: "+91 90000 12345",
  location: "Chennai, India",
  links: ["linkedin.com/in/priya-raman-example"],
  summary: "Analyst with one year of SQL and Python reporting work for a retail team.",
  skills: [],
  skillGroups: [{ name: "Skills", items: ["SQL", "Python", "Excel", "Power BI"] }],
  experience: [
    {
      company: "Example Retail Pvt Ltd",
      role: "Data Analyst Intern",
      dates: "Jan 2025 — Jun 2025",
      bullets: [
        "Built a weekly sales dashboard in Power BI used by 12 store managers.",
        "Cleaned 40k rows of order data in Python, cutting report errors by a third.",
      ],
    },
  ],
  education: [{ school: "Example Institute of Technology", degree: "B.Sc. Computer Science", year: "2021 — 2024" }],
  customSections: [],
  sectionOrder: ["summary", "experience", "skills", "education"],
  pageTarget: 1,
};

const bullets = (role) => [
  `Led the ${role} roadmap for a checkout service handling 2 million orders a month across web and mobile.`,
  "Cut p95 page load from 3.8s to 1.6s by moving rendering to the edge and splitting the bundle by route.",
  "Introduced contract tests between 6 services, which caught 31 breaking changes before release in a year.",
  "Mentored 5 engineers through code review and pairing; two were promoted within twelve months.",
  "Partnered with design to ship an accessible component library, reaching WCAG 2.1 AA on all core flows.",
  "Automated the release pipeline with GitHub Actions, taking deploys from weekly to several times a day.",
];
const LONG = {
  name: "Alexandra Morgan-Venkataraman",
  title: "Senior Software Engineer, Payments Platform",
  email: "alexandra.morgan.venkataraman@example.com",
  phone: "+1 (555) 234-9870",
  location: "Bengaluru, India",
  links: ["linkedin.com/in/alexandra-morgan-example", "github.com/alexmorgan-example/accessible-component-library-for-design-systems"],
  summary:
    "Engineer with eight years of building payment and checkout systems in TypeScript, Go and PostgreSQL. Known for measurable performance work, careful migrations and growing the engineers around me.",
  skills: [],
  skillGroups: [
    { name: "Languages", items: ["TypeScript", "Go", "Python", "SQL"] },
    { name: "Frameworks", items: ["React", "Next.js", "Node.js", "gRPC"] },
    { name: "Data & Cloud", items: ["PostgreSQL", "Redis", "Kafka", "AWS", "Terraform"] },
    { name: "Practices", items: ["Accessibility (WCAG)", "Observability", "Design systems"] },
  ],
  experience: [
    { company: "Northbridge Financial Technology Solutions Private Limited", role: "Senior Software Engineer", dates: "2022 — Present", bullets: bullets("payments") },
    { company: "Brightwave Commerce", role: "Software Engineer II", dates: "2019 — 2022", bullets: bullets("storefront") },
    { company: "Nimbus Labs", role: "Software Engineer", dates: "2017 — 2019", bullets: bullets("dashboard") },
  ],
  education: [
    { school: "Example University of Engineering", degree: "B.Tech. in Computer Science", year: "2013 — 2017" },
    { school: "Example Online Academy", degree: "Graduate Certificate in Distributed Systems", year: "2020" },
  ],
  customSections: [
    {
      id: "projects",
      title: "Projects",
      items: [
        "Ledgerline: an open-source double-entry ledger in Go with 1.2k stars and 40 contributors.",
        "Queue Lens: a Kafka lag dashboard used by three teams to spot stuck consumers within minutes.",
        "A11y Lint: a CI check that blocks pull requests which drop colour contrast below 4.5:1.",
        "Rate Card: a pricing simulator that let finance test 20 fee models before launch.",
      ],
    },
    {
      id: "certs",
      title: "Certifications",
      items: [
        "AWS Certified Solutions Architect – Associate (2024)",
        "Certified Kubernetes Application Developer (2023)",
        "Google Professional Cloud Developer (2022)",
      ],
    },
  ],
  sectionOrder: ["summary", "experience", "skills", "custom:projects", "custom:certs", "education"],
  pageTarget: 2,
};
const VARIANT_DATA = {
  short: SHORT,
  long: LONG,
  "long-ats": { ...LONG, style: { mode: "ats" } },
};
// --dump <file>: write the synthetic resumes as JSON and stop (used by the UI checks).
if (arg("dump", "")) {
  fs.writeFileSync(arg("dump"), JSON.stringify(VARIANT_DATA, null, 1));
  process.exit(0);
}

function expectations(data) {
  const ats = data.style?.mode === "ats";
  const lines = [data.name, data.title, data.email, data.phone, data.location, ...data.links, data.summary];
  for (const e of data.experience) lines.push(e.role, e.company, e.dates, ...e.bullets);
  for (const e of data.education) lines.push(e.degree, e.school, e.year);
  const showLabels = !(data.skillGroups.length === 1 && /^skills$/i.test(data.skillGroups[0].name));
  for (const g of data.skillGroups) {
    if (showLabels) lines.push(g.name);
    lines.push(...g.items);
  }
  for (const c of data.customSections) lines.push(c.title, ...c.items);
  const label = (k) =>
    k === "summary" ? (ats ? "Summary" : "Profile") : k.startsWith("custom:") ? data.customSections.find((c) => `custom:${c.id}` === k).title : k[0].toUpperCase() + k.slice(1);
  const headings = data.sectionOrder.map(label);
  lines.push(...headings);
  // which lines belong to which section (for the "content stays under its heading" check)
  const sections = {};
  for (const k of data.sectionOrder) {
    const h = label(k);
    if (k === "summary") sections[h] = [data.summary];
    else if (k === "experience") sections[h] = data.experience.flatMap((e) => e.bullets);
    else if (k === "education") sections[h] = data.education.map((e) => e.degree);
    else if (k === "skills") sections[h] = data.skillGroups.flatMap((g) => g.items).filter((s) => s.length >= 6).slice(0, 4);
    else sections[h] = data.customSections.find((c) => `custom:${c.id}` === k).items;
  }
  return { lines: lines.filter(Boolean), headings, sections };
}

// ---- headless Chrome over CDP --------------------------------------------------------------------
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
async function chrome() {
  if (!CHROME) throw new Error("Chrome not found");
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "tpl-test-"));
  const port = 9600 + Math.floor(Math.random() * 300);
  const proc = spawn(CHROME, ["--headless=new", `--remote-debugging-port=${port}`, `--user-data-dir=${dir}`, "--no-first-run", "about:blank"], {
    stdio: "ignore",
  });
  let target;
  for (let i = 0; i < 60 && !target; i++) {
    await sleep(200);
    try {
      target = (await (await fetch(`http://127.0.0.1:${port}/json`)).json()).find((t) => t.type === "page");
    } catch {
      /* not up yet */
    }
  }
  const ws = new WebSocket(target.webSocketDebuggerUrl);
  await new Promise((r) => (ws.onopen = r));
  let id = 0;
  const pending = {};
  const errors = [];
  ws.onmessage = (e) => {
    const m = JSON.parse(e.data);
    if (m.id) {
      pending[m.id]?.(m.error ? { __error: m.error } : m.result);
      delete pending[m.id];
    }
    if (m.method === "Runtime.exceptionThrown") errors.push(m.params.exceptionDetails.exception?.description ?? m.params.exceptionDetails.text);
  };
  const send = (method, params = {}) =>
    new Promise((r) => {
      const i = ++id;
      pending[i] = r;
      ws.send(JSON.stringify({ id: i, method, params }));
    });
  await send("Page.enable");
  await send("Runtime.enable");
  await send("Emulation.setDeviceMetricsOverride", { width: 1440, height: 1000, deviceScaleFactor: 1, mobile: false });
  const evaluate = async (expression) => {
    const r = await send("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true });
    if (r.__error || r.exceptionDetails) throw new Error(JSON.stringify(r.__error ?? r.exceptionDetails).slice(0, 300));
    return r.result.value;
  };
  const close = async () => {
    ws.close();
    proc.kill();
    await sleep(600);
    try {
      fs.rmSync(dir, { recursive: true, force: true, maxRetries: 3 });
    } catch {
      /* best effort */
    }
  };
  return { send, evaluate, close, errors };
}

async function printOne(b, tpl, variant) {
  const data = VARIANT_DATA[variant];
  await b.evaluate(`localStorage.setItem("resume-ai:builder", ${JSON.stringify(JSON.stringify(data))});
    localStorage.setItem("resume-ai:template", ${JSON.stringify(tpl.id)}); true`);
  await b.send("Page.navigate", { url: `${BASE}/builder` });
  let fit = null;
  for (let i = 0; i < 80 && !fit; i++) {
    await sleep(150);
    try {
      fit = await b.evaluate(`(async()=>{const s=document.querySelector(".bd-stage");
        if(!s||!s.dataset.fitPages)return null; await document.fonts.ready;
        return {pages:+s.dataset.fitPages,k:+s.dataset.fitK,overflow:s.dataset.fitOverflow==="true",
          sheet:!!document.querySelector(".print-sheet .resume")}})()`);
    } catch {
      /* page still loading */
    }
  }
  if (!fit) throw new Error(`builder did not render for ${tpl.id}/${variant}`);
  await sleep(250); // let a re-fit after font load settle
  fit = await b.evaluate(`(()=>{const s=document.querySelector(".bd-stage");return {pages:+s.dataset.fitPages,k:+s.dataset.fitK,overflow:s.dataset.fitOverflow==="true"}})()`);
  const pdf = await b.send("Page.printToPDF", { preferCSSPageSize: true, printBackground: true });
  if (pdf.__error) throw new Error(JSON.stringify(pdf.__error));
  const file = path.join(OUT, `${tpl.id}__${variant}.pdf`);
  fs.writeFileSync(file, Buffer.from(pdf.data, "base64"));
  return { template: tpl.id, variant, file, predictedPages: fit.pages, k: fit.k, fitOverflow: fit.overflow, pageTarget: data.pageTarget, layout: tpl.layout, ...expectations(data) };
}

// ---- run -----------------------------------------------------------------------------------------
fs.mkdirSync(OUT, { recursive: true });
const list = TEMPLATES.filter((t) => !ONLY || ONLY.includes(t.id));
const started = Date.now();
const b = await chrome();
await b.send("Page.navigate", { url: `${BASE}/builder` });
await sleep(1500);
const manifest = [];
for (const tpl of list) {
  for (const v of VARIANTS) {
    const t0 = Date.now();
    manifest.push(await printOne(b, tpl, v));
    process.stdout.write(`printed ${tpl.id}/${v} in ${Date.now() - t0} ms\n`);
  }
}
await b.close();
if (b.errors.length) console.log("page errors:", b.errors.slice(0, 5));
const manifestFile = path.join(OUT, "manifest.json");
fs.writeFileSync(manifestFile, JSON.stringify(manifest, null, 1));

const py = spawnSync(PY, ["-I", path.join(here, "check_template_pdfs.py"), manifestFile], { encoding: "utf8", maxBuffer: 64 * 1024 * 1024 });
if (py.status !== 0) {
  console.error(py.stderr || py.stdout);
  process.exit(1);
}
const results = JSON.parse(py.stdout);
fs.writeFileSync(path.join(OUT, "report.json"), JSON.stringify(results, null, 1));

// ---- verdicts ---------------------------------------------------------------------------------------
const RANK = { "ats-safe": 0, "ats-caution": 1, "ats-risky": 2 };
function verdictOf(r) {
  const notes = [];
  if (!r.allTextFound) notes.push(`${r.missing.length} line(s) not found in the PDF text`);
  if (!r.readingOrderOk) notes.push("sections read out of order top to bottom");
  if (r.blankPages) notes.push(`${r.blankPages} blank page(s)`);
  if (r.outsidePage) notes.push(`${r.outsidePage} text span(s) outside the page`);
  const risky = notes.length > 0;
  if (r.columns > 1) notes.push("two text columns");
  if (!r.pagesOk) notes.push(`PDF has ${r.pages} page(s), builder predicted ${r.predictedPages} (target ${r.pageTarget})`);
  if (r.orphanHeadings.length) notes.push(`heading left at a page bottom: ${r.orphanHeadings.join(", ")}`);
  if (r.sectionContentOk === false) notes.push("some lines read under the wrong heading");
  return { verdict: risky ? "ats-risky" : notes.length ? "ats-caution" : "ats-safe", notes };
}
const checkedAt = new Date().toISOString();
const out = {};
const rows = [];
for (const tpl of list) {
  const mine = results.filter((r) => r.template === tpl.id);
  const design = mine.filter((r) => r.variant !== "long-ats");
  let verdict = "ats-safe";
  const notes = [];
  for (const r of design) {
    const v = verdictOf(r);
    if (RANK[v.verdict] > RANK[verdict]) verdict = v.verdict;
    notes.push(...v.notes.map((n) => `${r.variant}: ${n}`));
  }
  const atsRun = mine.find((r) => r.variant === "long-ats");
  out[tpl.id] = {
    verdict,
    readingOrderOk: design.every((r) => r.readingOrderOk),
    allTextFound: design.every((r) => r.allTextFound),
    columns: Math.max(...design.map((r) => r.columns)),
    checkedAt,
    notes,
    ...(atsRun ? { atsModeVerdict: verdictOf(atsRun).verdict } : {}),
  };
  for (const r of mine) {
    rows.push({ t: tpl.id, v: r.variant, verdict: verdictOf(r).verdict, pages: `${r.pages}/${r.predictedPages}`, cols: r.columns, order: r.readingOrderOk, text: r.allTextFound, blank: r.blankPages, out: r.outsidePage, orphan: r.orphanHeadings.length });
  }
}
console.table(rows);
const per = (v) => rows.filter((r) => r.verdict === v).length;
const summary = {
  templates: list.length,
  runs: rows.length,
  seconds: Math.round((Date.now() - started) / 1000),
  runVerdicts: { safe: per("ats-safe"), caution: per("ats-caution"), risky: per("ats-risky") },
  templateVerdicts: {
    safe: Object.values(out).filter((x) => x.verdict === "ats-safe").length,
    caution: Object.values(out).filter((x) => x.verdict === "ats-caution").length,
    risky: Object.values(out).filter((x) => x.verdict === "ats-risky").length,
  },
  allTextFound: rows.filter((r) => r.text).length,
  readingOrderOk: rows.filter((r) => r.order).length,
  pagesMatch: results.filter((r) => r.pagesOk).length,
  blankPageRuns: rows.filter((r) => r.blank).length,
  outsidePageRuns: rows.filter((r) => r.out).length,
  orphanHeadingRuns: rows.filter((r) => r.orphan).length,
};
console.log(JSON.stringify(summary, null, 1));
fs.writeFileSync(path.join(OUT, "summary.json"), JSON.stringify(summary, null, 1));
if (WRITE && !ONLY) {
  const file = {
    checkedAt,
    method:
      "Headless Chrome Page.printToPDF (A4, preferCSSPageSize) of the builder print sheet; PyMuPDF text re-read. Variants: short (1 page), long (3 jobs x 6 bullets, projects, certifications; 2 pages) in Design mode; long-ats = the long resume in ATS-friendly mode. Verdict uses the Design-mode runs.",
    templates: out,
  };
  fs.writeFileSync(path.join(root, "src/builder/templateAts.json"), JSON.stringify(file, null, 1) + "\n");
  console.log("wrote src/builder/templateAts.json");
}
console.log(`PDFs and report: ${OUT}`);
