import { Suspense, useEffect, useState, type ChangeEvent } from "react";
import { NavLink, Outlet, Link, useLocation } from "react-router-dom";
import { useResume } from "../context/ResumeContext";
import { useUpload } from "./useUpload";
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

/** Phone tab bar: the four most-used pages; everything else is under "More". */
const TABS = ["/", "/jobs", "/pulse", "/tracker"];

function TabBar() {
  const { pathname } = useLocation();
  const [open, setOpen] = useState(false);
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open]);
  const more = NAV.filter((n) => !TABS.includes(n.to));
  const close = () => setOpen(false);
  return (
    <>
      {open && <div className="tabbar-backdrop" onClick={close} aria-hidden="true" />}
      <nav className="tabbar" aria-label="Main menu">
        {open && (
          <div className="tabbar-more" id="tabbar-more">
            {more.map(({ to, label, Icon }) => (
              <NavLink key={to} to={to} onClick={close}>
                <Icon />
                {label}
              </NavLink>
            ))}
          </div>
        )}
        {TABS.map((to) => {
          const { label, Icon, end } = NAV.find((n) => n.to === to)!;
          return (
            <NavLink key={to} to={to} end={end} className="tabbar-item" onClick={close}>
              <Icon />
              {to === "/" ? "Home" : label}
            </NavLink>
          );
        })}
        <button
          type="button"
          className={"tabbar-item" + (more.some((n) => n.to === pathname) ? " active" : "")}
          aria-expanded={open}
          aria-controls="tabbar-more"
          onClick={() => setOpen((o) => !o)}
        >
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={2} strokeLinecap="round" aria-hidden="true">
            <path d="M4 7h16M4 12h16M4 17h16" />
          </svg>
          More
        </button>
      </nav>
    </>
  );
}

function BrandMark() {
  return <img className="brand-logo" src="/logo.webp" alt="" width={42} height={42} />;
}

function Footer() {
  const year = new Date().getFullYear();
  return (
    <footer className="footer">
      <div className="footer-glow" aria-hidden="true" />
      <div className="footer-inner">
        <div className="footer-brand">
          <Link to="/" className="footer-logo">
            <BrandMark />
            Landed
          </Link>
          <p>
            Score, optimize and build an ATS-ready resume — against any job, in
            seconds. Free, no sign-up.
          </p>
          <span className="footer-tag">
            <IconCheck width={14} height={14} /> 100% free · no sign-up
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
  const { resume, parsing, uploadPercent, parseError } = useResume();
  const upload = useUpload();
  const { pathname } = useLocation();
  useEffect(() => {
    if (!window.location.hash) window.scrollTo({ top: 0, behavior: "instant" });
  }, [pathname]);
  const home = pathname === "/";
  // Builder (form + full A4 page) and the template gallery need more room.
  const wide = pathname === "/builder" || pathname === "/templates";

  function onPick(e: ChangeEvent<HTMLInputElement>) {
    const f = e.target.files?.[0];
    if (f) upload(f);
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
              uploadPercent < 100 ? `Uploading ${uploadPercent}%` : "Reading…"
            ) : resume ? (
              <>
                <IconCheck width={14} height={14} />
                <span className="nav-upload-name">{resume.filename}</span>
              </>
            ) : (
              <>
                <IconUpload width={15} height={15} />
                <span>Upload<span className="nav-upload-long"> resume</span></span>
              </>
            )}
          </label>
        </div>
      </header>

      <main className={"page " + (home ? "home" : wide ? "wide" : "narrow")}>
        {parseError && (
          <div className="banner error" role="alert">
            ⚠ {parseError}
          </div>
        )}
        <Suspense fallback={<div className="page-loading" role="status">Loading…</div>}>
          <Outlet />
        </Suspense>
      </main>

      <Footer />
      <TabBar />
    </>
  );
}
