import { useEffect, useRef, type CSSProperties } from "react";

const STEPS = [
  { title: "Reads your contact details", note: "Name, email and phone, where a parser expects them." },
  { title: "Finds your sections", note: "Experience, education and skills, under headings it recognises." },
  { title: "Matches the keywords", note: "The skills the job asks for, and which ones you're missing." },
  { title: "Scores what it could read", note: "Every point lost is explained, so you know what to fix." },
];

const CHECKS = [
  { label: "Contact found", w: 1 },
  { label: "Sections in order", w: 0.92 },
  { label: "Keywords matched", w: 0.78 },
  { label: "Readable format", w: 0.96 },
];

/* A short synthetic resume; marked words are what the scan "finds". */
const SHEET: { t: string; head?: boolean; marks?: string[] }[] = [
  { t: "Experience", head: true },
  { t: "Data analyst intern, Chennai", marks: ["Data analyst"] },
  { t: "Cleaned sales data in SQL and Excel", marks: ["SQL", "Excel"] },
  { t: "Built a weekly Power BI dashboard", marks: ["Power BI"] },
  { t: "Education", head: true },
  { t: "B.Sc. Statistics, 2025" },
  { t: "Skills", head: true },
  { t: "Python, SQL, Power BI, Excel", marks: ["Python", "SQL", "Power BI", "Excel"] },
];

function marked(t: string, marks: string[] = []) {
  if (!marks.length) return t;
  // Marks are plain words from SHEET above, so no regex escaping is needed.
  const re = new RegExp(`(${marks.join("|")})`, "g");
  return t.split(re).map((part, i) => (marks.includes(part) ? <mark key={i}>{part}</mark> : part));
}

const FINAL = 86;

/** The landing page's one scroll-linked moment: a resume is read line by line while the
    checks fill in and the score adds up. Scroll progress is written to `--p` (0–1);
    CSS turns it into transforms. Reduced motion shows the finished, unpinned state. */
export default function ScanStage() {
  const ref = useRef<HTMLElement>(null);
  const scoreRef = useRef<HTMLSpanElement>(null);

  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const still = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    const apply = (p: number) => {
      el.style.setProperty("--p", p.toFixed(4));
      el.dataset.step = String(Math.min(3, Math.floor(p * 4.4)));
      if (scoreRef.current) scoreRef.current.textContent = String(Math.round(Math.min(1, p * 1.12) * FINAL));
    };
    if (still) {
      el.classList.add("still");
      apply(1);
      return;
    }
    let raf = 0;
    const measure = () => {
      raf = 0;
      const r = el.getBoundingClientRect();
      const span = r.height - window.innerHeight;
      apply(span > 0 ? Math.min(1, Math.max(0, -r.top / span)) : 1);
    };
    const onScroll = () => {
      if (!raf) raf = requestAnimationFrame(measure);
    };
    measure();
    window.addEventListener("scroll", onScroll, { passive: true });
    window.addEventListener("resize", onScroll);
    return () => {
      window.removeEventListener("scroll", onScroll);
      window.removeEventListener("resize", onScroll);
      cancelAnimationFrame(raf);
    };
  }, []);

  return (
    <section ref={ref} className="scan" aria-labelledby="scan-title" data-step="0">
      <div className="scan-pin">
        <div className="scan-copy">
          <h2 id="scan-title" className="scan-title">
            What a hiring system reads, before a person does.
          </h2>
          <ol className="scan-steps">
            {STEPS.map((s, i) => (
              <li key={s.title} data-i={i}>
                <strong>{s.title}</strong>
                <span>{s.note}</span>
              </li>
            ))}
          </ol>
        </div>

        <div className="scan-visual" aria-hidden="true">
          <div className="scan-sheet">
            <p className="scan-name">Priya S.</p>
            <p className="scan-sub">priya.s@example.com · Chennai</p>
            {SHEET.map((l, i) => (
              <p
                key={i}
                className={"scan-line" + (l.head ? " head" : "")}
                style={{ "--s": ((i + 1) / (SHEET.length + 1)) * 0.85 } as CSSProperties}
              >
                {marked(l.t, l.marks)}
              </p>
            ))}
            <div className="scan-beam"><i /></div>
          </div>
          <div className="scan-result">
            <div className="scan-score">
              <span ref={scoreRef}>0</span>
              <small>ATS score</small>
            </div>
            <ul className="scan-checks">
              {CHECKS.map((c, i) => (
                <li key={c.label} style={{ "--s": i * 0.22, "--w": c.w } as CSSProperties}>
                  <span>{c.label}</span>
                  <b><i /></b>
                </li>
              ))}
            </ul>
          </div>
        </div>
      </div>
    </section>
  );
}
