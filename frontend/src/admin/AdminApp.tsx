// /admin — the owner's control panel. Lives outside the public Layout: its own sidebar, its own sign-in.
// The backend checks the owner's admin session on every call; this screen only follows what it says.
import { lazy, Suspense, useCallback, useEffect, useMemo, useState } from "react";
import { Link, NavLink, Navigate, Route, Routes, useLocation, useSearchParams } from "react-router-dom";
import { useAuth } from "../auth/AuthContext";
import { Avatar } from "../auth/AccountMenu";
import GoogleButton from "../auth/GoogleButton";
import { call } from "../auth/http";
import { signinErrorMessage } from "../auth/signinErrors";
import { AdminCtx, type Owner } from "./api";
import { Loading } from "./ui";
import {
  IconBack,
  IconCard,
  IconCpu,
  IconExit,
  IconGear,
  IconKey,
  IconLayers,
  IconOverview,
  IconScroll,
  IconSliders,
  IconToggle,
  IconTrend,
  IconUsers,
} from "./icons";
import "../auth/auth.css";
import "../components/dialog.css";
import "./admin.css";

const Overview = lazy(() => import("./sections/Overview"));
const Users = lazy(() => import("./sections/Users"));
const UserView = lazy(() => import("./sections/UserView"));
const Billing = lazy(() => import("./sections/Billing"));
const Plans = lazy(() => import("./sections/Plans"));
const PlanEdit = lazy(() => import("./sections/PlanEdit"));
const Allowances = lazy(() => import("./sections/Allowances"));
const Features = lazy(() => import("./sections/Features"));
const Ops = lazy(() => import("./sections/Ops"));
const Analytics = lazy(() => import("./sections/Analytics"));
const System = lazy(() => import("./sections/System"));
const Keys = lazy(() => import("./sections/Keys"));
const Audit = lazy(() => import("./sections/Audit"));

const NAV = [
  { to: "overview", label: "Overview", Icon: IconOverview },
  { to: "users", label: "Users", Icon: IconUsers },
  { to: "billing", label: "Billing", Icon: IconCard },
  { to: "plans", label: "Plans", Icon: IconLayers },
  { to: "allowances", label: "Free & guest allowances", short: "Allowances", Icon: IconSliders },
  { to: "features", label: "Features", Icon: IconToggle },
  { to: "ops", label: "AI & operations", short: "AI & ops", Icon: IconCpu },
  { to: "analytics", label: "Analytics", Icon: IconTrend },
  { to: "system", label: "System", Icon: IconGear },
  { to: "keys", label: "API keys", Icon: IconKey },
  { to: "audit", label: "Audit log", Icon: IconScroll },
];

type Gate = { kind: "checking" } | { kind: "in"; owner: Owner } | { kind: "out"; note?: string; error?: string };

function OwnerSignIn({ note, error }: { note?: string; error?: string }) {
  const { config, user, signInAdmin, loading } = useAuth();
  const [params] = useSearchParams();
  const reason = params.get("signin_error");
  const msg = signinErrorMessage(reason);
  return (
    <main className="ad-gate">
      <div className="ad-gate-box">
        <Link to="/" className="ad-gate-brand">
          <img src="/logo.webp" alt="" width={36} height={36} />
          Landed
        </Link>
        <h1>Owner sign-in</h1>
        <p>
          The control panel is only for the site owner. It needs a fresh Google sign-in, separate from the normal site
          sign-in, and ends after a period without activity.
        </p>
        {msg && (
          <p className="ad-gate-msg is-error" role="alert">
            {reason === "not_owner" ? "This Google account isn't the owner." : msg}
          </p>
        )}
        {!msg && error && (
          <p className="ad-gate-msg is-error" role="alert">
            {error}
          </p>
        )}
        {!msg && !error && note && (
          <p className="ad-gate-msg" role="status">
            {note}
          </p>
        )}
        {loading ? null : config?.google_sign_in ? (
          <GoogleButton size="lg" label="Sign in as owner" onClick={signInAdmin} />
        ) : (
          <p className="ad-gate-msg is-error">Google sign-in isn't set up on this server, so the owner can't sign in yet.</p>
        )}
        {user && !user.is_owner && <p className="ad-gate-fine">You're signed in on the site as {user.email}, which isn't the owner account.</p>}
        <Link to="/" className="ad-gate-back">
          <IconBack width={16} height={16} /> Back to Landed
        </Link>
      </div>
    </main>
  );
}

export default function AdminApp() {
  const [gate, setGate] = useState<Gate>({ kind: "checking" });
  const [menuOpen, setMenuOpen] = useState(false);
  const [signingOut, setSigningOut] = useState(false);
  const { pathname } = useLocation();

  useEffect(() => {
    const before = document.title;
    document.title = "Admin | Landed";
    let live = true;
    call<{ owner: Owner }>("/admin/session").then((r) => {
      if (!live) return;
      if (r.ok) setGate({ kind: "in", owner: r.data.owner });
      else if (r.status === 401 || r.status === 403) setGate({ kind: "out" });
      else setGate({ kind: "out", error: `The panel couldn't check your session. ${r.detail}` });
    });
    return () => {
      live = false;
      document.title = before;
    };
  }, []);

  useEffect(() => {
    setMenuOpen(false);
    document.getElementById("ad-main")?.focus({ preventScroll: true });
    window.scrollTo({ top: 0, behavior: "instant" });
  }, [pathname]);

  const lost = useCallback(() => setGate({ kind: "out", note: "Your admin session has ended. Sign in again to continue." }), []);
  const ctx = useMemo(() => ({ lost }), [lost]);

  async function signOut() {
    setSigningOut(true);
    await call("/admin/logout", { method: "POST" });
    setSigningOut(false);
    setGate({ kind: "out", note: "You've signed out of the admin panel. Your normal site sign-in is unchanged." });
  }

  if (gate.kind === "checking") {
    return (
      <main className="ad-gate">
        <div className="ad-gate-box">
          <Loading label="Checking your admin session" />
        </div>
      </main>
    );
  }
  if (gate.kind === "out") return <OwnerSignIn note={gate.note} error={gate.error} />;

  const owner = gate.owner;
  const current = NAV.find((n) => pathname.startsWith(`/admin/${n.to}`));

  return (
    <AdminCtx.Provider value={ctx}>
      <div className="ad">
        <a href="#ad-main" className="ad-skip">
          Skip to content
        </a>
        <aside className={"ad-side" + (menuOpen ? " is-open" : "")}>
          <div className="ad-brand-row">
            <Link to="/admin/overview" className="ad-brand">
              <img src="/logo.webp" alt="" width={30} height={30} />
              <span>
                Landed <em>admin</em>
              </span>
            </Link>
            <button
              type="button"
              className="ad-menu-btn"
              aria-expanded={menuOpen}
              aria-controls="ad-nav"
              onClick={() => setMenuOpen((o) => !o)}
            >
              {current?.short ?? current?.label ?? "Menu"}
              <svg className={"topnav-caret" + (menuOpen ? " is-open" : "")} viewBox="0 0 12 12" aria-hidden="true">
                <path d="M3 4.5 6 7.5 9 4.5" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" />
              </svg>
            </button>
          </div>
          <nav id="ad-nav" className="ad-nav" aria-label="Admin sections">
            {NAV.map(({ to, label, Icon }) => (
              <NavLink key={to} to={`/admin/${to}`} className={({ isActive }) => "ad-nav-link" + (isActive ? " active" : "")}>
                <Icon />
                {label}
              </NavLink>
            ))}
            <div className="ad-side-foot">
              <div className="ad-owner">
                <Avatar name={owner.name} email={owner.email} picture={owner.picture} size={28} />
                <span>
                  <strong>{owner.name || "Owner"}</strong>
                  <small>{owner.email}</small>
                </span>
              </div>
              <Link to="/" className="ad-nav-link">
                <IconBack />
                Back to the site
              </Link>
              <button type="button" className="ad-nav-link" onClick={signOut} disabled={signingOut}>
                <IconExit />
                {signingOut ? "Signing out…" : "Sign out of admin"}
              </button>
            </div>
          </nav>
        </aside>

        <main id="ad-main" className="ad-main" tabIndex={-1}>
          <Suspense fallback={<Loading label="Loading section" />}>
            <Routes>
              <Route index element={<Navigate to="overview" replace />} />
              <Route path="overview" element={<Overview />} />
              <Route path="users" element={<Users />} />
              <Route path="users/:id" element={<UserView />} />
              <Route path="billing" element={<Navigate to="payments" replace />} />
              <Route path="billing/:tab" element={<Billing />} />
              <Route path="plans" element={<Plans />} />
              <Route path="plans/new" element={<PlanEdit />} />
              <Route path="plans/:id" element={<PlanEdit />} />
              <Route path="allowances" element={<Allowances />} />
              <Route path="features" element={<Features />} />
              <Route path="ops" element={<Ops />} />
              <Route path="analytics" element={<Analytics />} />
              <Route path="system" element={<System />} />
              <Route path="keys" element={<Keys />} />
              <Route path="audit" element={<Audit />} />
              <Route path="*" element={<Navigate to="overview" replace />} />
            </Routes>
          </Suspense>
        </main>
      </div>
    </AdminCtx.Provider>
  );
}
