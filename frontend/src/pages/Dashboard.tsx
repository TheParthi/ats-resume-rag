import { lazy, Suspense, type ChangeEvent, type CSSProperties } from "react";
import { Link, useNavigate } from "react-router-dom";
import { UploadCard } from "../components/common";
import MyResumes from "../components/MyResumes";
import { useResume } from "../context/ResumeContext";
import { useAuth } from "../auth/AuthContext";
import { Reveal, CountUp } from "../components/Reveal";
import InView from "../components/InView";
import ScanStage from "../components/ScanStage";
import Stories from "../components/Stories";
import { UpNextCard } from "./CareerIntel";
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


export default function Dashboard() {
  const { resume, parsing, uploadFile } = useResume();
  const navigate = useNavigate();
  const { user, config, signIn } = useAuth();
  // Signed-out visitors see the pitch, but every action starts with signing in.
  const canSignIn = !user && !!config?.google_sign_in;
  // The hero button uploads directly and starts the guided journey (/start), which shows the
  // upload's progress and moves on to the analysis when it's read.
  function onPick(e: ChangeEvent<HTMLInputElement>) {
    const f = e.target.files?.[0];
    e.target.value = "";
    if (!f) return;
    uploadFile(f);
    navigate("/start/upload");
  }
  return (
    <>
      {/* ---------------------------------------------------------- HERO */}
      <section className="hx" aria-labelledby="hx-title">
        <p className="hx-kicker hero-rise" style={{ "--d": "0ms" } as CSSProperties}>
          Free resume checker and job search for India
        </p>
        <h1 id="hx-title" className="hx-title">
          <span className="ln"><span style={{ "--i": 0 } as CSSProperties}>Get read.</span></span>
          <span className="ln"><span style={{ "--i": 1 } as CSSProperties}>Get <span className="hero-serif">shortlisted.</span></span></span>
          <span className="ln"><span style={{ "--i": 2 } as CSSProperties}>Get landed.</span></span>
        </h1>
        <div className="hx-foot hero-rise" style={{ "--d": "560ms" } as CSSProperties}>
          <div>
            <p className="hx-sub">
              See your resume the way an applicant tracking system reads it, fix what it
              misses, and apply to live jobs. Free, start to finish.
            </p>
            <div className="hero-cta">
              {!user ? (canSignIn && (
                <button type="button" className="btn-cta volt" onClick={() => signIn("/start")}>
                  Sign in to get started <IconArrow width={17} height={17} />
                </button>
              )) : (<>
              <label className="btn-cta volt hx-upload">
                <input type="file" accept=".pdf,.docx,.txt" onChange={onPick} disabled={parsing} />
                {parsing ? "Reading your resume…" : "Upload your resume"} <IconArrow width={17} height={17} />
              </label>
              <Link to="/jobs" className="btn-cta ghost">
                Search jobs
              </Link>
              </>)}
            </div>
          </div>
          <ul className="hx-trust">
            <li><IconCheck width={15} height={15} /> Sign in with Google</li>
            <li><IconShield width={15} height={15} /> We don’t keep your file</li>
            <li><IconBolt width={15} height={15} /> Scored in under 10 seconds</li>
          </ul>
        </div>
      </section>

      {/* ----------------------------------------- SCROLL MOMENT: THE SCAN */}
      <ScanStage />

      {/* --------------------------------------------------------- FACTS */}
      <dl className="facts">
        <div><dt>ATS-friendly templates</dt><dd><CountUp to={56} /></dd></div>
        <div><dt>Tools, one resume</dt><dd><CountUp to={7} /></dd></div>
        <div><dt>Free, no card needed</dt><dd><CountUp to={100} suffix="%" /></dd></div>
        <div><dt>To score a resume</dt><dd>&lt;10s</dd></div>
      </dl>

      {/* ------------------------------------------------------- UPLOAD */}
      {user && <section id="start" className="section">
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
      </section>}

      {/* ---------------------------------------- CAREER INTELLIGENCE (Phase 9) */}
      {user && <UpNextCard />}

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
        <div className="band-inner">
          <div className="section-head">
            <span className="eyebrow lime">Why it works</span>
            <h2 className="band-title">
              Everything a strong<br />
              application needs
            </h2>
          </div>
          <div className="band-grid">
            {WHY.map((f, i) => (
              <Reveal key={f.title} delay={i * 90}>
                <div className="band-feat">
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
          <span className="eyebrow">New every day</span>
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
          <p>Score your resume in under 10 seconds — free.</p>
          {user ? (
            <a href="#start" className="btn-cta volt">
              Upload your resume <IconArrow width={17} height={17} />
            </a>
          ) : canSignIn && (
            <button type="button" className="btn-cta volt" onClick={() => signIn("/start")}>
              Sign in to get started <IconArrow width={17} height={17} />
            </button>
          )}
        </div>
      </section>
    </>
  );
}
