// The header's account control: "Sign in with Google" for visitors, or the signed-in person's
// avatar + first name opening a small menu (Account, Plans, Admin for the owner, Sign out).
import { useEffect, useRef, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { useAuth } from "./AuthContext";
import GoogleButton from "./GoogleButton";
import { IconShield } from "../components/icons";

export function Avatar({ name, email, picture, size = 30 }: { name?: string | null; email?: string | null; picture?: string | null; size?: number }) {
  const [broken, setBroken] = useState(false);
  const initial = (name || email || "?").trim().charAt(0).toUpperCase();
  if (picture && !broken) {
    return (
      <img
        className="avatar"
        src={picture}
        alt=""
        width={size}
        height={size}
        referrerPolicy="no-referrer"
        onError={() => setBroken(true)}
      />
    );
  }
  return (
    <span className="avatar avatar-initial" style={{ width: size, height: size, fontSize: Math.round(size * 0.45) }} aria-hidden="true">
      {initial}
    </span>
  );
}

const IconUser = () => (
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.7} strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <circle cx="12" cy="8" r="4" />
    <path d="M4 21a8 8 0 0 1 16 0" />
  </svg>
);
const IconTag = () => (
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.7} strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d="M3 12V4a1 1 0 0 1 1-1h8l9 9-9 9-9-9Z" />
    <circle cx="8" cy="8" r="1.5" />
  </svg>
);
const IconLogout = () => (
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.7} strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d="M15 4h3a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2h-3" />
    <path d="M10 17l-5-5 5-5M5 12h11" />
  </svg>
);

export default function AccountMenu() {
  const { loading, user, config, signIn, signOut } = useAuth();
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const wrap = useRef<HTMLDivElement>(null);
  const btn = useRef<HTMLButtonElement>(null);
  const list = useRef<HTMLUListElement>(null);
  const { pathname } = useLocation();

  useEffect(() => {
    if (!open) return;
    const onDown = (e: PointerEvent) => {
      if (!wrap.current?.contains(e.target as Node)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setOpen(false);
        btn.current?.focus();
        return;
      }
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        const items = [...(list.current?.querySelectorAll<HTMLElement>("a, button") ?? [])];
        if (!items.length) return;
        e.preventDefault();
        const i = items.indexOf(document.activeElement as HTMLElement);
        const next = e.key === "ArrowDown" ? (i + 1) % items.length : (i - 1 + items.length) % items.length;
        items[next].focus();
      }
    };
    document.addEventListener("pointerdown", onDown);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("pointerdown", onDown);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  if (loading) return <span className="acct-slot" aria-hidden="true" />;

  if (!user) {
    // No Google sign-in on this server: nothing to offer, so nothing is shown.
    if (!config?.google_sign_in) return null;
    // /account is the sign-in page: it has the one button.
    if (pathname === "/account") return null;
    return (
      <div className="acct-slot">
        <GoogleButton onClick={() => signIn()} compact />
      </div>
    );
  }

  const first = (user.name || user.email || "Account").split(/[\s@]/)[0];
  return (
    <div className="acct-slot acct-menu" ref={wrap}>
      <button
        ref={btn}
        type="button"
        className={"acct-btn" + (open ? " is-open" : "")}
        aria-expanded={open}
        aria-controls="acct-dropdown"
        aria-label={`Account menu for ${user.name || user.email || "you"}`}
        onClick={() => setOpen((o) => !o)}
      >
        <Avatar name={user.name} email={user.email} picture={user.picture} />
        <span className="acct-first">{first}</span>
        <svg className={"topnav-caret" + (open ? " is-open" : "")} viewBox="0 0 12 12" aria-hidden="true">
          <path d="M3 4.5 6 7.5 9 4.5" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" />
        </svg>
      </button>
      {open && (
        <div className="acct-dropdown" id="acct-dropdown">
          <div className="acct-who">
            <strong>{user.name || "Signed in"}</strong>
            {user.email && <span>{user.email}</span>}
          </div>
          <ul ref={list}>
            <li>
              <Link to="/account" className="topnav-drop-link" onClick={() => setOpen(false)}>
                <IconUser />
                Account
              </Link>
            </li>
            {config?.billing && (
              <li>
                <Link to="/pricing" className="topnav-drop-link" onClick={() => setOpen(false)}>
                  <IconTag />
                  Plans
                </Link>
              </li>
            )}
            {user.is_owner && (
              <li>
                <Link to="/admin" className="topnav-drop-link" onClick={() => setOpen(false)}>
                  <IconShield />
                  Admin
                </Link>
              </li>
            )}
            <li className="acct-sep">
              <button
                type="button"
                className="topnav-drop-link"
                disabled={busy}
                onClick={async () => {
                  setBusy(true);
                  try {
                    await signOut();
                  } finally {
                    setBusy(false);
                    setOpen(false);
                  }
                }}
              >
                <IconLogout />
                {busy ? "Signing out…" : "Sign out"}
              </button>
            </li>
          </ul>
        </div>
      )}
    </div>
  );
}
