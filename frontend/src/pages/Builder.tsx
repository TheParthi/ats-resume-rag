import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { PageHeader } from "../components/common";
import { ResumePreview } from "../builder/templates";
import { Paper, type FitMode, type FitResult } from "../builder/Paper";
import PrintSheet from "../builder/PrintSheet";
import {
  blankResume,
  sampleResume,
  normalizeResume,
  customKey,
  newSectionId,
  BUILTIN_LABELS,
  SECTION_PRESETS,
  type BuiltinSection,
  type PageTarget,
  type ResumeData,
  type TemplateId,
} from "../builder/model";
import {
  TEMPLATE_SPECS,
  CATEGORIES,
  DEFAULT_TEMPLATE_ID,
  getSpec,
  isTemplateId,
} from "../builder/templateSpecs";
import "../builder/resume.css";

const DATA_KEY = "resume-ai:builder";
const TPL_KEY = "resume-ai:template";

// --- localStorage helpers (all wrapped so private/blocked storage can't crash)
function loadData(): ResumeData {
  try {
    const raw = localStorage.getItem(DATA_KEY);
    // normalizeResume also moves an old flat skills list into a category.
    if (raw) return normalizeResume(JSON.parse(raw) as Partial<ResumeData>);
  } catch {
    /* ignore unreadable storage */
  }
  // First visit: start from the sample so the preview looks real right away.
  return sampleResume;
}
function loadTemplate(): TemplateId {
  try {
    const raw = localStorage.getItem(TPL_KEY);
    if (raw && isTemplateId(raw)) return raw;
  } catch {
    /* ignore */
  }
  return DEFAULT_TEMPLATE_ID;
}

export default function Builder() {
  const [data, setData] = useState<ResumeData>(loadData);
  const [templateId, setTemplateId] = useState<TemplateId>(loadTemplate);
  const [fit, setFit] = useState<FitMode>("page");
  const [fitInfo, setFitInfo] = useState<FitResult | null>(null);
  // Each skill category keeps its own text buffer so commas/spaces can be
  // typed freely while the parsed items stay clean.
  const [skillText, setSkillText] = useState<string[]>(() =>
    data.skillGroups.map((g) => g.items.join(", ")),
  );

  // Persist on every change.
  useEffect(() => {
    try {
      localStorage.setItem(DATA_KEY, JSON.stringify(data));
    } catch {
      /* ignore */
    }
  }, [data]);
  useEffect(() => {
    try {
      localStorage.setItem(TPL_KEY, templateId);
    } catch {
      /* ignore */
    }
  }, [templateId]);

  // --- field updaters -------------------------------------------------------
  function set<K extends keyof ResumeData>(key: K, value: ResumeData[K]) {
    setData((d) => ({ ...d, [key]: value }));
  }

  // Skill categories
  function addSkillGroup() {
    set("skillGroups", [...data.skillGroups, { name: "", items: [] }]);
    setSkillText((t) => [...t, ""]);
  }
  function renameSkillGroup(i: number, name: string) {
    set(
      "skillGroups",
      data.skillGroups.map((g, idx) => (idx === i ? { ...g, name } : g)),
    );
  }
  function editSkillItems(i: number, text: string) {
    setSkillText((t) => t.map((v, idx) => (idx === i ? text : v)));
    const items = text
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean);
    set(
      "skillGroups",
      data.skillGroups.map((g, idx) => (idx === i ? { ...g, items } : g)),
    );
  }
  function removeSkillGroup(i: number) {
    set(
      "skillGroups",
      data.skillGroups.filter((_, idx) => idx !== i),
    );
    setSkillText((t) => t.filter((_, idx) => idx !== i));
  }

  // Links
  function addLink() {
    set("links", [...data.links, ""]);
  }
  function updateLink(i: number, value: string) {
    set(
      "links",
      data.links.map((l, idx) => (idx === i ? value : l)),
    );
  }
  function removeLink(i: number) {
    set(
      "links",
      data.links.filter((_, idx) => idx !== i),
    );
  }

  // Experience
  function addExp() {
    set("experience", [
      ...data.experience,
      { company: "", role: "", dates: "", bullets: [] },
    ]);
  }
  function updateExp(i: number, patch: Partial<ResumeData["experience"][number]>) {
    set(
      "experience",
      data.experience.map((e, idx) => (idx === i ? { ...e, ...patch } : e)),
    );
  }
  function removeExp(i: number) {
    set(
      "experience",
      data.experience.filter((_, idx) => idx !== i),
    );
  }

  // Education
  function addEdu() {
    set("education", [...data.education, { school: "", degree: "", year: "" }]);
  }
  function updateEdu(i: number, patch: Partial<ResumeData["education"][number]>) {
    set(
      "education",
      data.education.map((e, idx) => (idx === i ? { ...e, ...patch } : e)),
    );
  }
  function removeEdu(i: number) {
    set(
      "education",
      data.education.filter((_, idx) => idx !== i),
    );
  }

  // --- toolbar actions ------------------------------------------------------
  function loadSample() {
    setData(sampleResume);
    setSkillText(sampleResume.skillGroups.map((g) => g.items.join(", ")));
  }
  function clearAll() {
    setData(blankResume);
    setSkillText([]);
  }
  // --- layout: page target, section order, custom sections ----------------
  function setPageTarget(n: PageTarget) {
    set("pageTarget", n);
  }
  function moveSection(i: number, dir: -1 | 1) {
    const j = i + dir;
    const order = [...data.sectionOrder];
    if (j < 0 || j >= order.length) return;
    [order[i], order[j]] = [order[j], order[i]];
    set("sectionOrder", order);
  }
  function addSection(title: string) {
    const id = newSectionId();
    setData((d) => ({
      ...d,
      customSections: [...d.customSections, { id, title, items: [] }],
      sectionOrder: [...d.sectionOrder, customKey(id)],
    }));
  }
  function removeSection(id: string) {
    setData((d) => ({
      ...d,
      customSections: d.customSections.filter((c) => c.id !== id),
      sectionOrder: d.sectionOrder.filter((k) => k !== customKey(id)),
    }));
  }
  function updateSection(id: string, patch: { title?: string; items?: string[] }) {
    set(
      "customSections",
      data.customSections.map((c) => (c.id === id ? { ...c, ...patch } : c)),
    );
  }
  function sectionLabel(key: string): string {
    if (key.startsWith("custom:")) {
      const c = data.customSections.find((s) => customKey(s.id) === key);
      return c?.title.trim() || "Untitled section";
    }
    return BUILTIN_LABELS[key as BuiltinSection] ?? key;
  }

  function downloadPdf() {
    // The browser suggests the page title as the file name.
    const title = document.title;
    document.title = data.name.trim() ? `${data.name.trim()} - Resume` : "Resume";
    window.addEventListener("afterprint", () => (document.title = title), { once: true });
    window.print();
  }

  return (
    <>
      <PageHeader
        title="Resume Builder"
        subtitle="Fill in your details on the left and watch the resume update on the right. Pick a template, then export to PDF."
      />

      <div className="builder-actions">
        <button className="btn btn-primary" onClick={downloadPdf}>
          ⬇ Download PDF
        </button>
        <button className="btn" onClick={loadSample}>
          Load sample
        </button>
        <button className="btn" onClick={clearAll}>
          Clear
        </button>
        <Link className="btn" to="/templates" style={{ textDecoration: "none" }}>
          Browse templates
        </Link>
      </div>

      <PrintSheet data={data} templateId={templateId} k={fitInfo?.k ?? 1} />

      <div className="builder-grid">
        {/* ---------------------------------------------------------- LEFT */}
        <div className="builder-form">
          <section className="card">
            <h2>Template</h2>
            <select
              className="tpl-select"
              value={templateId}
              onChange={(e) => setTemplateId(e.target.value)}
              aria-label="Choose a resume template"
            >
              {CATEGORIES.map((cat) => (
                <optgroup key={cat} label={cat}>
                  {TEMPLATE_SPECS.filter((s) => s.category === cat).map((s) => (
                    <option key={s.id} value={s.id}>
                      {s.name}
                    </option>
                  ))}
                </optgroup>
              ))}
            </select>
            <p className="tpl-meta">
              {getSpec(templateId).name} · {getSpec(templateId).category} —{" "}
              <Link to="/templates">
                browse all {TEMPLATE_SPECS.length} templates
              </Link>
            </p>
          </section>

          <section className="card">
            <h2>Page &amp; sections</h2>

            <span className="sub-label" style={{ marginTop: 0 }}>Resume length</span>
            <div className="seg" role="group" aria-label="Resume length">
              {([1, 2] as PageTarget[]).map((n) => (
                <button
                  key={n}
                  type="button"
                  className={data.pageTarget === n ? "on" : ""}
                  aria-pressed={data.pageTarget === n}
                  onClick={() => setPageTarget(n)}
                >
                  {n} page{n > 1 ? "s" : ""}
                </button>
              ))}
            </div>
            <p className="builder-hint">
              Text and spacing shrink slightly (never below 80%) to keep the
              resume within {data.pageTarget} page{data.pageTarget > 1 ? "s" : ""}.
            </p>

            <span className="sub-label">Section order</span>
            <ol className="sec-order">
              {data.sectionOrder.map((key, i) => {
                const isCustom = key.startsWith("custom:");
                return (
                  <li key={key}>
                    <span className="sec-num">{i + 1}</span>
                    <span className="sec-name">{sectionLabel(key)}</span>
                    {isCustom && <span className="sec-tag">custom</span>}
                    <button
                      type="button"
                      className="icon-btn move"
                      onClick={() => moveSection(i, -1)}
                      disabled={i === 0}
                      aria-label={`Move ${sectionLabel(key)} up`}
                    >
                      ↑
                    </button>
                    <button
                      type="button"
                      className="icon-btn move"
                      onClick={() => moveSection(i, 1)}
                      disabled={i === data.sectionOrder.length - 1}
                      aria-label={`Move ${sectionLabel(key)} down`}
                    >
                      ↓
                    </button>
                  </li>
                );
              })}
            </ol>

            <span className="sub-label">Add a section</span>
            <div className="sec-presets">
              {SECTION_PRESETS.map((p) => (
                <button key={p} type="button" onClick={() => addSection(p)}>
                  + {p}
                </button>
              ))}
              <button type="button" onClick={() => addSection("")}>
                + Custom section
              </button>
            </div>
          </section>

          <section className="card">
            <h2>Basics</h2>
            <div className="field">
              <label>Full name</label>
              <input
                type="text"
                value={data.name}
                onChange={(e) => set("name", e.target.value)}
                placeholder="Alex Morgan"
              />
            </div>
            <div className="field">
              <label>Professional title</label>
              <input
                type="text"
                value={data.title}
                onChange={(e) => set("title", e.target.value)}
                placeholder="Senior Frontend Engineer"
              />
            </div>
            <div className="field-grid">
              <div className="field">
                <label>Email</label>
                <input
                  type="email"
                  value={data.email}
                  onChange={(e) => set("email", e.target.value)}
                  placeholder="you@email.com"
                />
              </div>
              <div className="field">
                <label>Phone</label>
                <input
                  type="text"
                  value={data.phone}
                  onChange={(e) => set("phone", e.target.value)}
                  placeholder="+1 (555) 123-4567"
                />
              </div>
            </div>
            <div className="field">
              <label>Location</label>
              <input
                type="text"
                value={data.location}
                onChange={(e) => set("location", e.target.value)}
                placeholder="San Francisco, CA"
              />
            </div>
            <div className="field">
              <label>Links</label>
              {data.links.map((l, i) => (
                <div className="link-row" key={i}>
                  <input
                    type="text"
                    value={l}
                    onChange={(e) => updateLink(i, e.target.value)}
                    placeholder="linkedin.com/in/you"
                  />
                  <button
                    type="button"
                    className="icon-btn"
                    onClick={() => removeLink(i)}
                    aria-label="Remove link"
                  >
                    Remove
                  </button>
                </div>
              ))}
              <button type="button" className="icon-btn" onClick={addLink}>
                + Add link
              </button>
            </div>
          </section>

          <section className="card">
            <h2>Summary</h2>
            <textarea
              rows={5}
              value={data.summary}
              onChange={(e) => set("summary", e.target.value)}
              placeholder="A short professional summary — 2 to 4 sentences."
            />
          </section>

          <section className="card">
            <h2>Skills by category</h2>
            <p className="builder-hint" style={{ margin: "-6px 0 12px" }}>
              Group your skills — e.g. <strong>Languages</strong>,{" "}
              <strong>Frameworks</strong>, <strong>Tools</strong>. Separate skills
              with commas. Grouped skills read faster for recruiters and ATS.
            </p>
            {data.skillGroups.map((g, i) => (
              <div className="skill-cat" key={i}>
                <input
                  type="text"
                  value={g.name}
                  onChange={(e) => renameSkillGroup(i, e.target.value)}
                  placeholder="Category"
                  aria-label={`Skill category ${i + 1} name`}
                />
                <input
                  type="text"
                  value={skillText[i] ?? ""}
                  onChange={(e) => editSkillItems(i, e.target.value)}
                  placeholder="Python, SQL, TypeScript"
                  aria-label={`Skills in category ${g.name || i + 1}`}
                />
                <button
                  type="button"
                  className="icon-btn"
                  onClick={() => removeSkillGroup(i)}
                  aria-label={`Remove category ${g.name || i + 1}`}
                  style={{ height: "100%" }}
                >
                  Remove
                </button>
              </div>
            ))}
            <button type="button" className="icon-btn add" onClick={addSkillGroup}>
              + Add category
            </button>
          </section>

          <section className="card">
            <h2>Experience</h2>
            {data.experience.map((e, i) => (
              <div className="entry" key={i}>
                <div className="entry-head">
                  <h4>Experience {i + 1}</h4>
                  <button
                    type="button"
                    className="icon-btn"
                    onClick={() => removeExp(i)}
                  >
                    Remove
                  </button>
                </div>
                <div className="field-grid">
                  <div className="field">
                    <label>Role</label>
                    <input
                      type="text"
                      value={e.role}
                      onChange={(ev) => updateExp(i, { role: ev.target.value })}
                      placeholder="Senior Frontend Engineer"
                    />
                  </div>
                  <div className="field">
                    <label>Company</label>
                    <input
                      type="text"
                      value={e.company}
                      onChange={(ev) =>
                        updateExp(i, { company: ev.target.value })
                      }
                      placeholder="Brightwave"
                    />
                  </div>
                </div>
                <div className="field">
                  <label>Dates</label>
                  <input
                    type="text"
                    value={e.dates}
                    onChange={(ev) => updateExp(i, { dates: ev.target.value })}
                    placeholder="2021 — Present"
                  />
                </div>
                <div className="field">
                  <label>Highlights (one per line)</label>
                  <textarea
                    rows={4}
                    value={e.bullets.join("\n")}
                    onChange={(ev) =>
                      updateExp(i, { bullets: ev.target.value.split("\n") })
                    }
                    placeholder={
                      "Rebuilt the checkout flow, lifting conversion 18%.\nMentored 4 engineers."
                    }
                  />
                </div>
              </div>
            ))}
            <button type="button" className="icon-btn" onClick={addExp}>
              + Add experience
            </button>
          </section>

          <section className="card">
            <h2>Education</h2>
            {data.education.map((e, i) => (
              <div className="entry" key={i}>
                <div className="entry-head">
                  <h4>Education {i + 1}</h4>
                  <button
                    type="button"
                    className="icon-btn"
                    onClick={() => removeEdu(i)}
                  >
                    Remove
                  </button>
                </div>
                <div className="field">
                  <label>Degree</label>
                  <input
                    type="text"
                    value={e.degree}
                    onChange={(ev) => updateEdu(i, { degree: ev.target.value })}
                    placeholder="B.S. in Computer Science"
                  />
                </div>
                <div className="field-grid">
                  <div className="field">
                    <label>School</label>
                    <input
                      type="text"
                      value={e.school}
                      onChange={(ev) =>
                        updateEdu(i, { school: ev.target.value })
                      }
                      placeholder="UC Berkeley"
                    />
                  </div>
                  <div className="field">
                    <label>Year</label>
                    <input
                      type="text"
                      value={e.year}
                      onChange={(ev) => updateEdu(i, { year: ev.target.value })}
                      placeholder="2014 — 2018"
                    />
                  </div>
                </div>
              </div>
            ))}
            <button type="button" className="icon-btn" onClick={addEdu}>
              + Add education
            </button>
          </section>

          {/* User-added sections: Achievements, Projects, Certifications, … */}
          {data.customSections.map((c) => (
            <section className="card" key={c.id}>
              <div className="card-head-row">
                <h2>{c.title.trim() || "Custom section"}</h2>
                <button
                  type="button"
                  className="icon-btn"
                  style={{ padding: "8px 12px" }}
                  onClick={() => removeSection(c.id)}
                >
                  Remove section
                </button>
              </div>
              <div className="field">
                <label>Section title</label>
                <input
                  type="text"
                  value={c.title}
                  onChange={(e) => updateSection(c.id, { title: e.target.value })}
                  placeholder="e.g. Achievements"
                />
              </div>
              <div className="field">
                <label>Items (one per line)</label>
                <textarea
                  rows={4}
                  value={c.items.join("\n")}
                  onChange={(e) => updateSection(c.id, { items: e.target.value.split("\n") })}
                  placeholder={
                    "Won 1st place at HackSprint 2025 out of 120 teams.\nAWS Certified Cloud Practitioner (2025)."
                  }
                />
              </div>
            </section>
          ))}
        </div>

        {/* --------------------------------------------------------- RIGHT */}
        <div className="builder-preview">
          <div className="preview-bar">
            <span className="preview-label">
              Live preview · A4 · <strong>{getSpec(templateId).name}</strong>
            </span>
            {fitInfo && (
              <span
                className={
                  "fit-status" +
                  (fitInfo.overflow ? " warn" : fitInfo.k < 0.995 ? " shrunk" : "")
                }
              >
                {fitInfo.overflow
                  ? `Too long for ${data.pageTarget} page${data.pageTarget > 1 ? "s" : ""} — trim some text`
                  : fitInfo.k < 0.995
                    ? `Fitted to ${data.pageTarget} page${data.pageTarget > 1 ? "s" : ""} (${Math.round(fitInfo.k * 100)}% size)`
                    : `Fits on ${fitInfo.pages} page${fitInfo.pages > 1 ? "s" : ""}`}
              </span>
            )}
            <div className="seg" role="group" aria-label="Preview zoom">
              <button
                type="button"
                className={fit === "page" ? "on" : ""}
                aria-pressed={fit === "page"}
                onClick={() => setFit("page")}
              >
                Fit page
              </button>
              <button
                type="button"
                className={fit === "width" ? "on" : ""}
                aria-pressed={fit === "width"}
                onClick={() => setFit("width")}
              >
                Fit width
              </button>
            </div>
          </div>
          <div className="resume-canvas">
              <Paper mode={fit} fitPages={data.pageTarget} onFit={setFitInfo}>
                <ResumePreview data={data} templateId={templateId} />
              </Paper>
          </div>
        </div>
      </div>
    </>
  );
}
