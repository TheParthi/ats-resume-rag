import { Fragment, type CSSProperties, type ReactNode } from "react";
import {
  customKey,
  sectionTitle,
  type ResumeData,
  type ExperienceEntry,
  type EducationEntry,
  type SkillGroup,
  type TemplateId,
} from "./model";
import { type SkillsStyle } from "./templateSpecs";
import { resolveDesign, isSidebarLayout, type Design } from "./style";
import "./resume.css";

/* -------------------------------------------------------------------------
   ONE renderer drives every template. A template is a spec (layout + font +
   accent + skills style + density, see templateSpecs.ts). The spec's colours
   become CSS variables on the `.resume` root and its layout/font/density
   become classes; resume.css does the rest. Every template emits the same
   semantic markup (real <h1>/<h2>/<ul>, real text), so all of them stay
   ATS-readable — the differences are purely visual.
   ------------------------------------------------------------------------- */

function contactItems(data: ResumeData): string[] {
  return [data.email, data.phone, data.location, ...data.links].filter(Boolean);
}

/** Groups to render: the categorised groups, or the legacy flat list. */
function skillGroupsOf(data: ResumeData): SkillGroup[] {
  const groups = (data.skillGroups ?? [])
    .map((g) => ({ name: g.name.trim(), items: g.items.filter((s) => s.trim()) }))
    .filter((g) => g.items.length > 0);
  if (groups.length > 0) return groups;
  return data.skills.length > 0 ? [{ name: "", items: data.skills }] : [];
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="r-section">
      <h2 className="r-sec-title">{title}</h2>
      {children}
    </section>
  );
}

function ContactLine({ items }: { items: string[] }) {
  return (
    <p className="r-contact">
      {items.map((c, i) => (
        <Fragment key={i}>
          {i > 0 && <span className="r-sep" aria-hidden="true">|</span>}
          <span>{c}</span>
        </Fragment>
      ))}
    </p>
  );
}

function SkillsBlock({ groups, style }: { groups: SkillGroup[]; style: SkillsStyle }) {
  // A single unnamed (or generic "Skills") group needs no category label.
  const showLabels = !(
    groups.length === 1 && (groups[0].name === "" || /^skills$/i.test(groups[0].name))
  );

  return (
    <div className={`r-skills sk-${style}`}>
      {groups.map((g, gi) => (
        <div className="r-skgroup" key={gi}>
          {showLabels && g.name && <span className="r-sklabel">{g.name}</span>}
          {style === "chips" ? (
            <span className="r-chips">
              {g.items.map((s, i) => (
                <span className="r-chip" key={i}>{s}</span>
              ))}
            </span>
          ) : style === "bars" ? (
            // Accent-bulleted grid. Deliberately NOT a proficiency meter — we
            // have no skill-level data and will not invent one.
            <span className="r-skillgrid">
              {g.items.map((s, i) => (
                <span className="r-skillgrid-item" key={i}>{s}</span>
              ))}
            </span>
          ) : (
            <span className="r-skitems">{g.items.join(", ")}</span>
          )}
        </div>
      ))}
    </div>
  );
}

function ExperienceList({ items }: { items: ExperienceEntry[] }) {
  return (
    <>
      {items.map((e, i) => {
        const bullets = e.bullets.filter((b) => b.trim());
        return (
          <div className="r-exp" key={i}>
            <div className="r-exp-head">
              <span className="r-exp-role">{e.role || "Role"}</span>
              {e.dates && <span className="r-exp-dates">{e.dates}</span>}
            </div>
            {e.company && <div className="r-exp-company">{e.company}</div>}
            {bullets.length > 0 && (
              <ul className="r-bullets">
                {bullets.map((b, j) => (
                  <li key={j}>{b}</li>
                ))}
              </ul>
            )}
          </div>
        );
      })}
    </>
  );
}

function EducationList({ items }: { items: EducationEntry[] }) {
  return (
    <>
      {items.map((e, i) => (
        <div className="r-edu" key={i}>
          <div className="r-exp-head">
            <span className="r-edu-degree">{e.degree || "Degree"}</span>
            {e.year && <span className="r-exp-dates">{e.year}</span>}
          </div>
          {e.school && <div className="r-edu-school">{e.school}</div>}
        </div>
      ))}
    </>
  );
}

function ContactSection({ items }: { items: string[] }) {
  if (items.length === 0) return null;
  return (
    <section className="r-section">
      <h2 className="r-sec-title">Contact</h2>
      <ul className="r-contact-list">
        {items.map((c, i) => (
          <li key={i}>{c}</li>
        ))}
      </ul>
    </section>
  );
}

function ResumeDoc({ data, design }: { data: ResumeData; design: Design }) {
  const spec = design.spec;
  const hidden = new Set(data.hidden ?? []);
  const cls = [
    "resume",
    `lay-${spec.layout}`,
    `font-${spec.font}`,
    `dens-${spec.density}`,
    spec.rule ? "has-rule" : "",
    spec.uppercaseTitles ? "upper" : "",
    spec.sidebarTone ? `aside-${spec.sidebarTone}` : "",
    ...design.classes,
  ]
    .filter(Boolean)
    .join(" ");

  const style = {
    "--r-accent": spec.accent,
    "--r-accent-soft": spec.accentSoft,
    ...design.css,
  } as CSSProperties;

  const isSidebar = isSidebarLayout(spec.layout);
  const contact = contactItems(data);
  const groups = skillGroupsOf(data);

  const summaryEl = data.summary ? (
    <Section title={sectionTitle(data, "summary", design.ats)}>
      <p className="r-summary">{data.summary}</p>
    </Section>
  ) : null;
  const skillsEl =
    groups.length > 0 ? (
      <Section title="Skills">
        {/* In a narrow sidebar, chips/grids read better than long inline rows */}
        <SkillsBlock
          groups={groups}
          style={isSidebar && spec.skills === "inline" ? "chips" : spec.skills}
        />
      </Section>
    ) : null;
  const experienceEl =
    data.experience.length > 0 ? (
      <Section title="Experience">
        <ExperienceList items={data.experience} />
      </Section>
    ) : null;
  const educationEl =
    data.education.length > 0 ? (
      <Section title="Education">
        <EducationList items={data.education} />
      </Section>
    ) : null;

  // Every renderable block, keyed like data.sectionOrder.
  const blocks: Record<string, ReactNode> = {
    summary: summaryEl,
    experience: experienceEl,
    skills: skillsEl,
    education: educationEl,
  };
  for (const c of data.customSections ?? []) {
    const lines = c.items.filter((s) => s.trim());
    if (lines.length === 0) continue;
    blocks[customKey(c.id)] = (
      <Section title={c.title.trim() || "Section"}>
        <ul className="r-bullets">
          {lines.map((line, i) => (
            <li key={i}>{line}</li>
          ))}
        </ul>
      </Section>
    );
  }
  // Hidden sections stay in the data but are not drawn (and so not printed or exported).
  for (const k of hidden) delete blocks[k];
  // The user's order first, then anything not listed (defensive).
  const order = data.sectionOrder ?? [];
  const keys = [
    ...order.filter((k) => k in blocks),
    ...Object.keys(blocks).filter((k) => !order.includes(k)),
  ];
  const render = (list: string[]) =>
    list.map((k) => <Fragment key={k}>{blocks[k]}</Fragment>);

  if (isSidebar) {
    const asideKeys: string[] = keys.filter((k) => k === "skills" || k === "education");
    const mainKeys = keys.filter((k) => !asideKeys.includes(k));
    return (
      <div className={cls} style={style}>
        <header className="r-head">
          <h1 className="r-name">{data.name || "Your Name"}</h1>
          {data.title && <p className="r-title">{data.title}</p>}
        </header>
        <div className="r-cols">
          <aside className="r-aside">
            <ContactSection items={contact} />
            {render(asideKeys)}
          </aside>
          <main className="r-main">{render(mainKeys)}</main>
        </div>
      </div>
    );
  }

  return (
    <div className={cls} style={style}>
      <header className="r-head">
        <h1 className="r-name">{data.name || "Your Name"}</h1>
        {data.title && <p className="r-title">{data.title}</p>}
        {contact.length > 0 && <ContactLine items={contact} />}
      </header>
      {render(keys)}
    </div>
  );
}

// Renders `data` using the chosen template (falls back to the default), with the user's
// design choices and mode from `data.style` applied (see style.ts).
export function ResumePreview({
  data,
  templateId,
}: {
  data: ResumeData;
  templateId: TemplateId;
}) {
  return <ResumeDoc data={data} design={resolveDesign(templateId, data.style)} />;
}
