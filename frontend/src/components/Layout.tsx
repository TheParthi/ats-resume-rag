import { Suspense, useEffect, useRef, useState, type ChangeEvent } from "react";
import { useScrollReveal } from "./useScrollReveal";
import { NavLink, Outlet, Link, useLocation } from "react-router-dom";
import { useResume } from "../context/ResumeContext";
import { useUpload } from "./useUpload";
import { useAuth } from "../auth/AuthContext";
import GoogleButton from "../auth/GoogleButton";
import AccountMenu from "../auth/AccountMenu";
import GateDialog from "../auth/GateDialog";
import "../auth/auth.css";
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
  IconTarget,
  IconBriefcase,
  IconChart,
  IconInbox,
  IconContacts,
} from "./icons";
import { useContactsAccess } from "../contacts/access";

const NAV = [
  { to: "/", label: "Dashboard", Icon: IconDashboard, end: true },
  { to: "/start", label: "Start here", Icon: IconTarget },
  { to: "/jobs", label: "Jobs", Icon: IconSearch },
  { to: "/pulse", label: "Pulse", Icon: IconBolt },
  { to: "/analyze", label: "ATS Score", Icon: IconGauge },
  { to: "/keywords", label: "Keywords", Icon: IconKeywords },
  { to: "/cover-letter", label: "Cover Letter", Icon: IconPen },
  { to: "/interview", label: "Interview", Icon: IconChat },
  { to: "/referral", label: "Referral", Icon: IconBriefcase },
  { to: "/templates", label: "Templates", Icon: IconTemplates },
  { to: "/builder", label: "Builder", Icon: IconSparkle },
  { to: "/tracker", label: "Tracker", Icon: IconList },
  { to: "/responses", label: "Job replies", Icon: IconInbox },
  { to: "/referrals", label: "Referral tracker", Icon: IconBriefcase },
  { to: "/analytics", label: "Career analytics", Icon: IconChart },
  { to: "/contacts", label: "Recruiter contacts", Icon: IconContacts },
];

/** Desktop header: the single-purpose AI tools sit under one "Tools" menu so the row fits and lines up. */
const TOOLS = ["/analyze", "/keywords", "/cover-letter", "/interview", "/referral", "/responses", "/referrals", "/analytics", "/contacts"];
/** Pages only some accounts can open; hidden from the menus for everyone else (the backend still enforces it). */
const GATED = "/contacts";
const HEADER: (string | "tools")[] = ["/", "/start", "/jobs", "/pulse", "tools", "/templates", "/builder", "/tracker"];

function ToolsMenu() {
  const { pathname } = useLocation();
  const [open, setOpen] = useState(false);
  const wrap = useRef<HTMLDivElement>(null);
  const btn = useRef<HTMLButtonElement>(null);
  const contacts = useContactsAccess();
  const active = TOOLS.some((t) => pathname === t || pathname.startsWith(t + "/"));
  useEffect(() => {
    if (!open) return;
    const onDown = (e: PointerEvent) => {
      if (!wrap.current?.contains(e.target as Node)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setOpen(false);
        btn.current?.focus();
      }
    };
    document.addEventListener("pointerdown", onDown);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("pointerdown", onDown);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);
  return (
    <div className="topnav-menu" ref={wrap}>
      <button
        ref={btn}
        type="button"
        className={"topnav-link" + (active ? " active" : "")}
        aria-expanded={open}
        aria-controls="topnav-tools"
        onClick={() => setOpen((o) => !o)}
      >
        <IconGauge />
        Tools
        <svg className={"topnav-caret" + (open ? " is-open" : "")} viewBox="0 0 12 12" aria-hidden="true">
          <path d="M3 4.5 6 7.5 9 4.5" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" />
        </svg>
      </button>
      {open && (
        <ul id="topnav-tools" className="topnav-dropdown">
          {TOOLS.filter((t) => contacts || t !== GATED).map((to) => {
            const { label, Icon } = NAV.find((n) => n.to === to)!;
            return (
              <li key={to}>
                <NavLink
                  to={to}
                  onClick={() => setOpen(false)}
                  className={({ isActive }) => "topnav-drop-link" + (isActive ? " active" : "")}
                >
                  <Icon />
                  {label}
                </NavLink>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}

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
  const contacts = useContactsAccess();
  const more = NAV.filter((n) => !TABS.includes(n.to) && (contacts || n.to !== GATED));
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
          className={"tabbar-item" + (more.some((n) => n.to === pathname || pathname.startsWith(n.to + "/")) ? " active" : "")}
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
  const { config } = useAuth();
  const year = new Date().getFullYear();
  return (
    <footer className="footer">
      <div className="footer-inner">
        <div className="footer-brand">
          <Link to="/" className="footer-logo">
            <BrandMark />
            Landed
          </Link>
          <p>Score, optimise and build an ATS-ready resume for any job, in seconds.</p>
          <span className="footer-tag">
            <IconCheck width={14} height={14} /> Free to start · no card needed
          </span>
        </div>

        <nav className="footer-cols" aria-label="Footer">
          <div className="footer-col">
            <h4>Start</h4>
            <Link to="/start">Start here</Link>
            <Link to="/">Dashboard</Link>
            <Link to="/start/upload">Upload resume</Link>
          </div>
          <div className="footer-col">
            <h4>Find work</h4>
            <Link to="/jobs">Jobs</Link>
            <Link to="/pulse">Pulse</Link>
            <Link to="/tracker">Job Tracker</Link>
          </div>
          <div className="footer-col">
            <h4>Tools</h4>
            <Link to="/analyze">ATS Score</Link>
            <Link to="/keywords">Keyword Gap</Link>
            <Link to="/cover-letter">Cover Letter</Link>
            <Link to="/interview">Interview Prep</Link>
            <Link to="/referral">Referral Request</Link>
          </div>
          <div className="footer-col">
            <h4>Build</h4>
            <Link to="/templates">56 Templates</Link>
            <Link to="/builder">Resume Builder</Link>
          </div>
        </nav>
      </div>

      <div className="footer-legal">
        <nav aria-label="Policies and support">
          {config?.billing && <Link to="/pricing">Plans</Link>}
          <Link to="/terms">Terms</Link>
          <Link to="/privacy">Privacy</Link>
          <Link to="/pricing-terms">Pricing terms</Link>
          <Link to="/refunds">Refunds &amp; cancellation</Link>
          <Link to="/contact">Contact &amp; support</Link>
        </nav>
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

/** Site-wide notice while the owner has maintenance mode on (part of the sticky header). */
function MaintenanceNotice() {
  const { config } = useAuth();
  if (!config?.maintenance.enabled) return null;
  return (
    <div className="site-notice" role="status">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.8} strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <path d="M14.7 6.3a4 4 0 0 0-5.4 5.4L3 18l3 3 6.3-6.3a4 4 0 0 0 5.4-5.4l-2.5 2.5-2.4-.6-.6-2.4Z" />
      </svg>
      <span>
        <strong>Maintenance.</strong> {config.maintenance.message || "Landed is being updated. Please try again in a few minutes."}
      </span>
    </div>
  );
}

// Pages a signed-out visitor may open. Everything else asks them to sign in first.
const PUBLIC = ["/", "/account", "/pricing", "/terms", "/privacy", "/refunds", "/pricing-terms", "/contact"];

function SignInRequired() {
  const { config, signIn } = useAuth();
  const { pathname } = useLocation();
  return (
    <section className="card signin-required">
      <h1>Sign in to continue</h1>
      <p>Landed's tools are for signed-in users. Sign in with your Google account to carry on.</p>
      {config?.google_sign_in ? (
        <GoogleButton onClick={() => signIn(pathname)} />
      ) : (
        <p className="meta">Sign-in is not available right now. Please try again later.</p>
      )}
    </section>
  );
}

export default function Layout() {
  const { resume, parsing, uploadPercent, parseError, uploadFile } = useResume();
  const { loading: authLoading, user } = useAuth();
  const signedIn = !!user;
  const upload = useUpload();
  const { pathname } = useLocation();
  useEffect(() => {
    if (!window.location.hash) window.scrollTo({ top: 0, behavior: "instant" });
  }, [pathname]);
  const home = pathname === "/";
  // One entrance per section of the app; sub-paths (e.g. a job's detail) don't replay it.
  const routeKey = "/" + (pathname.split("/")[1] || "");
  const mainRef = useRef<HTMLElement>(null);
  useScrollReveal(mainRef, routeKey);
  // Sticky panels sit exactly under the top bar: keep --nav-h equal to its real height.
  const headerRef = useRef<HTMLElement>(null);
  useEffect(() => {
    const el = headerRef.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const sync = () => document.documentElement.style.setProperty("--nav-h", `${el.offsetHeight}px`);
    sync();
    const ro = new ResizeObserver(sync);
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  // Builder (form + full A4 page) and the template gallery need more room.
  const wide = pathname === "/builder" || pathname === "/templates";

  function onPick(e: ChangeEvent<HTMLInputElement>) {
    const f = e.target.files?.[0];
    // Inside the guided journey an upload keeps you in the journey (it picks up the new resume).
    if (f && pathname.startsWith("/start")) uploadFile(f);
    else if (f) upload(f);
    e.target.value = ""; // allow re-selecting the same file
  }

  return (
    <>
      <header className="topnav" ref={headerRef}>
        <MaintenanceNotice />
        <div className="topnav-inner">
          <NavLink to="/" className="brand-mark" end>
            <BrandMark />
            Landed
          </NavLink>

          {signedIn && <nav className="topnav-links" aria-label="Primary">
            {HEADER.map((key) => {
              if (key === "tools") return <ToolsMenu key="tools" />;
              const { to, label, Icon, end } = NAV.find((n) => n.to === key)!;
              return (
                <NavLink
                  key={to}
                  to={to}
                  end={end}
                  className={({ isActive }) => "topnav-link" + (isActive ? " active" : "")}
                >
                  <Icon />
                  {label}
                </NavLink>
              );
            })}
          </nav>}

          <div className="topnav-end">
            {signedIn && <label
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
            </label>}
            <AccountMenu />
          </div>
        </div>
      </header>

      <main ref={mainRef} className={"page " + (home ? "home" : wide ? "wide" : "narrow")}>
        {parseError && (
          <div className="banner error" role="alert">
            ⚠ {parseError}
          </div>
        )}
        <Suspense
          fallback={
            <div className="page-loading" role="status" aria-label="Loading page">
              <span className="pl-bar" />
              <span className="pl-bone pl-h" />
              <span className="pl-bone pl-p" />
              <span className="pl-bone pl-card" />
            </div>
          }
        >
          <div className="route" key={routeKey}>
            {signedIn || PUBLIC.includes(pathname) ? (
              <Outlet />
            ) : authLoading ? null : (
              <SignInRequired />
            )}
          </div>
        </Suspense>
      </main>

      <Footer />
      {signedIn && <TabBar />}
      <GateDialog />
    </>
  );
}
