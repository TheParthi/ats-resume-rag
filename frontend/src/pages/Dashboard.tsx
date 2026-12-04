import { lazy, Suspense } from "react";
import { Link } from "react-router-dom";
import { UploadCard } from "../components/common";
import MyResumes from "../components/MyResumes";
import { useResume } from "../context/ResumeContext";
import { Reveal, CountUp } from "../components/Reveal";
import InView from "../components/InView";
import Stories from "../components/Stories";
import {
  IconGauge,
  IconKeywords,
  IconPen,
  IconChat,
  IconTemplates,
  IconSparkle,
  IconList,
  IconArrow,
  IconCheck,
  IconBolt,
  IconShield,
} from "../components/icons";

const RecommendedTeaser = lazy(() => import("../jobs/RecommendedTeaser"));

const TOOLS = [
  { to: "/analyze", Icon: IconGauge, title: "ATS Score", desc: "Score your resume — with or without a job description." },
  { to: "/keywords", Icon: IconKeywords, title: "Keyword Gap", desc: "See which JD keywords you have and which you're missing." },
  { to: "/cover-letter", Icon: IconPen, title: "Cover Letter", desc: "Generate a tailored letter in seconds." },
  { to: "/interview", Icon: IconChat, title: "Interview Prep", desc: "Practice likely questions for the role." },
  { to: "/templates", Icon: IconTemplates, title: "56 Templates", desc: "Pick an ATS-friendly resume design." },
  { to: "/builder", Icon: IconSparkle, title: "Resume Builder", desc: "Build and export a clean resume to PDF." },
  { to: "/tracker", Icon: IconList, title: "Job Tracker", desc: "Track every application in one place." },
];

const WHY = [
  { Icon: IconGauge, title: "Instant ATS score", desc: "Upload a resume and get a transparent, category-by-category score in seconds — a job description is optional." },
  { Icon: IconKeywords, title: "Keyword gap, highlighted", desc: "See exactly which job-description keywords you have and which you're missing, highlighted right inside your resume." },
  { Icon: IconBolt, title: "Tailored in one click", desc: "Generate a matching cover letter and likely interview questions for any role you're targeting." },
];

const MARQUEE = [
  "ATS Score", "Keyword Match", "56 Templates", "Cover Letters",
  "Interview Prep", "Resume Builder", "Job Tracker", "100% Free",
];

export default function Dashboard() {
  const { resume } = useResume();
  return (
    <>
      {/* ---------------------------------------------------------- HERO */}
      <section className="hero">
        <div className="hero-glow" aria-hidden="true" />
        <div className="hero-lines" aria-hidden="true" />
        <div className="hero-inner">
          <div className="hero-copy">
            <span className="hero-badge">
              <IconSparkle width={15} height={15} /> Free · AI-powered · zero cost
            </span>
            <h1 className="hero-title">
              Land more offers<br />
              with an <span className="hero-serif">AI résumé</span> engine
            </h1>
            <p className="hero-sub">
              Instantly score your resume against any role, close keyword gaps,
              and build an ATS-friendly resume from 56 professional templates —
              all in one place.
            </p>
            <div className="hero-cta">
              <a href="#start" className="btn-cta volt">
                Upload your resume <IconArrow width={17} height={17} />
              </a>
              <Link to="/templates" className="btn-cta ghost">
                Browse templates
              </Link>
            </div>
            <div className="hero-trust">
              <span><IconCheck width={15} height={15} /> No sign-up</span>
              <span><IconShield width={15} height={15} /> We don’t keep your file</span>
            </div>
          </div>

          {/* floating resume mock */}
          <div className="hero-mock" aria-hidden="true">
            <div className="mock-card mock-score float-a">
              <div className="mock-ring">
                <svg viewBox="0 0 80 80" width="78" height="78">
                  <circle cx="40" cy="40" r="34" className="mk-track" />
                  <circle cx="40" cy="40" r="34" className="mk-val" />
                </svg>
                <div className="mock-ring-num">
                  <strong>92</strong>
                  <small>Excellent</small>
                </div>
              </div>
              <div className="mock-score-body">
                <span className="mk-line w80" />
                <span className="mk-line w60" />
                <span className="mk-bar"><i style={{ width: "88%" }} /></span>
                <span className="mk-bar"><i style={{ width: "74%" }} /></span>
              </div>
            </div>

            <div className="mock-card mock-doc float-b">
              <div className="mock-doc-head">
                <span className="mk-avatar" />
                <span>
                  <span className="mk-line w70" />
                  <span className="mk-line w40 soft" />
                </span>
              </div>
              <span className="mk-line full" />
              <span className="mk-line full" />
              <span className="mk-line w80" />
              <div className="mock-chips">
                <span>React</span><span>TypeScript</span><span>Node</span>
              </div>
            </div>

            <div className="mock-pill float-c">
              <IconCheck width={14} height={14} /> Keyword match
            </div>
            <div className="mock-pill alt float-a">
              <IconCheck width={14} height={14} /> ATS ready
            </div>
          </div>
        </div>
      </section>

      {/* ------------------------------------------------------- MARQUEE */}
      <div className="marquee" aria-hidden="true">
        <div className="marquee-track">
          {[...MARQUEE, ...MARQUEE].map((m, i) => (
            <span className="marquee-item" key={i}>
              {m} <span className="marquee-dot">✦</span>
            </span>
          ))}
        </div>
      </div>

      {/* --------------------------------------------------------- STATS */}
      <Reveal>
        <div className="stats">
          <div className="stat">
            <div className="stat-num"><CountUp to={56} /></div>
            <div className="stat-label">ATS-friendly templates</div>
          </div>
          <div className="stat">
            <div className="stat-num"><CountUp to={7} /></div>
            <div className="stat-label">AI-powered tools</div>
          </div>
          <div className="stat">
            <div className="stat-num"><CountUp to={100} suffix="%" /></div>
            <div className="stat-label">Free — no card needed</div>
          </div>
          <div className="stat">
            <div className="stat-num">&lt;10s</div>
            <div className="stat-label">To score a resume</div>
          </div>
        </div>
      </Reveal>

      {/* ------------------------------------------------------- UPLOAD */}
      <section id="start" className="section">
        <div className="section-head">
          <span className="eyebrow">Start here</span>
          <h2 className="section-title">Upload your resume to begin</h2>
          <p className="section-sub">
            PDF, DOCX or TXT. We don’t keep the file. AI features send its text to an AI service (Groq).
          </p>
        </div>
        <UploadCard />
        <div style={{ marginTop: 14 }}>
          <MyResumes />
        </div>
        {resume && (
          <div className="banner info" style={{ marginTop: 14 }}>
            Resume loaded — jump into{" "}
            <Link to="/analyze" style={{ textDecoration: "underline" }}>
              ATS Score
            </Link>
            .
          </div>
        )}
      </section>

      {/* ------------------------------------- RECOMMENDED JOBS (resume only) */}
      {resume && (
        <InView minHeight={1}>
          <Suspense fallback={null}>
            <RecommendedTeaser />
          </Suspense>
        </InView>
      )}

      {/* ------------------------------------------------- DARK FEATURE BAND */}
      <section className="band-dark">
        <div className="band-lines" aria-hidden="true" />
        <div className="band-inner">
          <div className="section-head">
            <span className="eyebrow lime">Why it works</span>
            <h2 className="band-title">
              Everything a strong<br />
              application <span className="band-serif">needs</span>
            </h2>
          </div>
          <div className="band-grid">
            {WHY.map((f, i) => (
              <Reveal key={f.title} delay={i * 90}>
                <div className="band-feat">
                  <span className="band-num">0{i + 1}</span>
                  <span className="band-ico"><f.Icon width={22} height={22} /></span>
                  <h3>{f.title}</h3>
                  <p>{f.desc}</p>
                </div>
              </Reveal>
            ))}
          </div>
        </div>
      </section>

      {/* --------------------------------------------- KEYWORD SHOWCASE */}
      <section className="section">
        <Reveal>
          <div className="showcase">
            <div className="showcase-doc">
              <div className="showcase-tag">
                <IconCheck width={14} height={14} /> Optimized
              </div>
              <p>
                <mark className="hl">Detail-oriented</mark> frontend engineer with 7+
                years building <mark className="hl">accessible</mark>,{" "}
                <mark className="hl">high-performance</mark> web apps in{" "}
                <mark className="hl">React</mark> and{" "}
                <mark className="hl">TypeScript</mark>. Led{" "}
                <mark className="hl">design-system</mark> and{" "}
                <mark className="hl">CI/CD</mark> work that cut load times in half and
                shipped features used by millions.
              </p>
            </div>
            <div className="showcase-copy">
              <span className="eyebrow">Keyword optimization</span>
              <h2 className="section-title">
                Match the job description, keyword for keyword
              </h2>
              <p className="section-sub">
                We pull the most relevant keywords from the job description and show
                you exactly which ones already appear in your resume — highlighted in
                place — and which ones are missing, so you know what to add.
              </p>
              <Link to="/keywords" className="btn-cta sm">
                Try keyword gap <IconArrow width={16} height={16} />
              </Link>
            </div>
          </div>
        </Reveal>
      </section>

      {/* ------------------------------------------- CAREER STORIES (daily) */}
      <section className="section">
        <div className="section-head">
          <span className="eyebrow">Fresh every day · never repeated</span>
          <h2 className="section-title">Job market pulse</h2>
          <p className="section-sub">
            What people are saying about hiring, layoffs and interviews right now —
            community posts from Hacker News, dev.to and Reddit, refreshed daily with
            a resume tip to start.
          </p>
        </div>
        <InView>
          <Stories />
        </InView>
      </section>

      {/* ------------------------------------------------------- TOOLS */}
      <section className="section">
        <div className="section-head">
          <span className="eyebrow">All tools</span>
          <h2 className="section-title">Your full resume toolkit</h2>
        </div>
        <div className="tool-grid">
          {TOOLS.map((t, i) => (
            <Reveal key={t.to} delay={i * 60}>
              <Link to={t.to} className="tool">
                <span className="tool-ico"><t.Icon width={20} height={20} /></span>
                <div className="tool-body">
                  <h3>{t.title}</h3>
                  <p>{t.desc}</p>
                </div>
                <IconArrow className="tool-arrow" width={18} height={18} />
              </Link>
            </Reveal>
          ))}
        </div>
      </section>

      {/* --------------------------------------------------- FINAL CTA */}
      <section className="cta-band">
        <div className="cta-inner">
          <h2 className="cta-title">Ready to beat the bots?</h2>
          <p>Score your resume in under 10 seconds — free, no sign-up.</p>
          <a href="#start" className="btn-cta volt">
            Upload your resume <IconArrow width={17} height={17} />
          </a>
        </div>
      </section>
    </>
  );
}
