import { type ChangeEvent } from "react";
import { NavLink, Outlet, Link, useLocation } from "react-router-dom";
import { useResume } from "../context/ResumeContext";
import {
  IconDashboard,
  IconGauge,
  IconKeywords,
  IconPen,
  IconChat,
  IconTemplates,
  IconSparkle,
  IconList,
  IconCheck,
  IconUpload,
  IconSearch,
  IconBolt,
} from "./icons";

const NAV = [
  { to: "/", label: "Dashboard", Icon: IconDashboard, end: true },
  { to: "/jobs", label: "Jobs", Icon: IconSearch },
  { to: "/pulse", label: "Pulse", Icon: IconBolt },
  { to: "/analyze", label: "ATS Score", Icon: IconGauge },
  { to: "/keywords", label: "Keywords", Icon: IconKeywords },
  { to: "/cover-letter", label: "Cover Letter", Icon: IconPen },
  { to: "/interview", label: "Interview", Icon: IconChat },
  { to: "/templates", label: "Templates", Icon: IconTemplates },
  { to: "/builder", label: "Builder", Icon: IconSparkle },
  { to: "/tracker", label: "Tracker", Icon: IconList },
];

// Brand mark: a rising trajectory (career growth → you get "landed").
function BrandMark({ size = 18 }: { size?: number }) {
  return (
    <span className="brand-badge" aria-hidden="true">
      <svg viewBox="0 0 24 24" width={size} height={size} fill="none"
        stroke="currentColor" strokeWidth={2.2} strokeLinecap="round" strokeLinejoin="round">
        <path d="M4 16 L10 10 L13 13 L20 6" />
        <path d="M20 6 h-4 M20 6 v4" />
      </svg>
    </span>
  );
}

function Footer() {
  const year = new Date().getFullYear();
  return (
    <footer className="footer">
      <div className="footer-glow" aria-hidden="true" />
      <div className="footer-inner">
        <div className="footer-brand">
          <Link to="/" className="footer-logo">
            <BrandMark size={18} />
            Landed
          </Link>
          <p>
            Score, optimize and build an ATS-ready resume — against any job, in
            seconds. Free, no sign-up.
          </p>
          <span className="footer-tag">
            <IconCheck width={14} height={14} /> 100% free · runs locally + free API
          </span>
        </div>

        <div className="footer-cols">
          <div className="footer-col">
            <h4>Analyze</h4>
            <Link to="/analyze">ATS Score</Link>
            <Link to="/keywords">Keyword Gap</Link>
            <Link to="/cover-letter">Cover Letter</Link>
            <Link to="/interview">Interview Prep</Link>
          </div>
          <div className="footer-col">
            <h4>Build</h4>
            <Link to="/templates">56 Templates</Link>
            <Link to="/builder">Resume Builder</Link>
            <Link to="/tracker">Job Tracker</Link>
          </div>
          <div className="footer-col">
            <h4>Get started</h4>
            <Link to="/">Dashboard</Link>
            <a href="/#start">Upload resume</a>
            <a href="https://dev.to" target="_blank" rel="noopener noreferrer">
              Career stories ↗
            </a>
          </div>
        </div>
      </div>

      <div className="footer-bar">
        <span>© {year} Landed · Free &amp; open</span>
        <span>
          Career stories via{" "}
          <a href="https://dev.to" target="_blank" rel="noopener noreferrer">dev.to</a>{" "}
          · Built with React + FastAPI
        </span>
      </div>
    </footer>
  );
}

export default function Layout() {
  const { resume, parsing, uploadFile } = useResume();
  const { pathname } = useLocation();
  const home = pathname === "/";
  // Builder (form + full A4 page) and the template gallery need more room.
  const wide = pathname === "/builder" || pathname === "/templates";

  function onPick(e: ChangeEvent<HTMLInputElement>) {
    const f = e.target.files?.[0];
    if (f) uploadFile(f);
    e.target.value = ""; // allow re-selecting the same file
  }

  return (
    <>
      <header className="topnav">
        <div className="topnav-inner">
          <NavLink to="/" className="brand-mark" end>
            <BrandMark />
            Landed
          </NavLink>

          <nav className="topnav-links" aria-label="Primary">
            {NAV.map(({ to, label, Icon, end }) => (
              <NavLink
                key={to}
                to={to}
                end={end}
                className={({ isActive }) =>
                  "topnav-link" + (isActive ? " active" : "")
                }
              >
                <Icon />
                {label}
              </NavLink>
            ))}
          </nav>

          <label
            className={"nav-upload" + (resume ? " ok" : "")}
            title={resume ? `${resume.filename} — click to replace` : "Upload a resume"}
          >
            <input type="file" accept=".pdf,.docx,.txt" onChange={onPick} />
            {parsing ? (
              "Reading…"
            ) : resume ? (
              <>
                <IconCheck width={14} height={14} />
                <span className="nav-upload-name">{resume.filename}</span>
              </>
            ) : (
              <>
                <IconUpload width={15} height={15} />
                Upload resume
              </>
            )}
          </label>
        </div>
      </header>

      <main className={"page " + (home ? "home" : wide ? "wide" : "narrow")}>
        <Outlet />
      </main>

      <Footer />
    </>
  );
}
