// Who is signed in, what the site allows right now, and how much of each allowance is left.
// Everything comes from the backend (/auth/me, /config/public, /me/usage); the backend enforces it all,
// this only displays it.
import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { API_BASE } from "../config";
import { GATE_EVENT } from "./apiFetch";

export interface Me {
  id: number;
  email: string | null;
  name: string | null;
  picture: string | null;
  is_owner: boolean;
}

export interface PublicConfig {
  maintenance: { enabled: boolean; message: string };
  google_sign_in: boolean;
  /** False while new accounts are closed (admin → System → Sign-in). */
  signups_open?: boolean;
  billing: boolean;
  features: Record<string, { enabled: boolean; message: string }>;
  /** What the owner entered in /admin → System → Business ("" = not set). */
  business?: { legal_name: string; trade_name: string; address: string; support_email: string; support_phone: string };
}

export interface FeatureUsage {
  feature: string;
  label: string;
  metered: boolean;
  enabled: boolean;
  limit: number | null; // null = unlimited
  used: number | null;
  remaining: number | null;
  period: "day" | "week" | "month" | "lifetime" | "custom" | "term";
  custom_days: number | null;
  resets_at: string | null;
  source: string; // "Guest", "Free" or the plan's name
}

export interface Usage {
  signed_in: boolean;
  plan: { code: string; name: string; subscription_id: number; starts_at: string; ends_at: string } | null;
  features: FeatureUsage[];
}

interface AuthState {
  loading: boolean;
  user: Me | null;
  config: PublicConfig | null;
  usage: Usage | null;
  /** Re-read who is signed in, the site config and the allowances. */
  refresh: () => Promise<void>;
  refreshUsage: () => Promise<void>;
  /** Leaves the page for Google's sign-in; comes back to `next` (default: this page). */
  signIn: (next?: string) => void;
  /** The owner's separate admin sign-in. */
  signInAdmin: () => void;
  signOut: () => Promise<void>;
}

const AuthContext = createContext<AuthState | null>(null);

async function getJson<T>(path: string): Promise<T | null> {
  try {
    const res = await fetch(`${API_BASE}${path}`);
    return res.ok ? ((await res.json()) as T) : null;
  } catch {
    return null;
  }
}

export function startUrl(next: string, purpose: "login" | "admin" = "login"): string {
  return `${API_BASE}/auth/google/start?next=${encodeURIComponent(next)}&purpose=${purpose}`;
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [loading, setLoading] = useState(true);
  const [user, setUser] = useState<Me | null>(null);
  const [config, setConfig] = useState<PublicConfig | null>(null);
  const [usage, setUsage] = useState<Usage | null>(null);

  const refreshUsage = useCallback(async () => {
    setUsage(await getJson<Usage>("/me/usage"));
  }, []);

  const refresh = useCallback(async () => {
    const [me, cfg, use] = await Promise.all([
      getJson<{ user: Me | null }>("/auth/me"),
      getJson<PublicConfig>("/config/public"),
      getJson<Usage>("/me/usage"),
    ]);
    setUser(me?.user ?? null);
    setConfig(cfg);
    setUsage(use);
    setLoading(false);
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  // After any "allowance used up" or "sign in" answer the counts on screen are stale.
  useEffect(() => {
    const onGate = () => void refreshUsage();
    window.addEventListener(GATE_EVENT, onGate);
    return () => window.removeEventListener(GATE_EVENT, onGate);
  }, [refreshUsage]);

  const signIn = useCallback((next?: string) => {
    window.location.assign(startUrl(next ?? window.location.pathname + window.location.search));
  }, []);

  const signInAdmin = useCallback(() => {
    window.location.assign(startUrl("/admin", "admin"));
  }, []);

  const signOut = useCallback(async () => {
    try {
      await fetch(`${API_BASE}/auth/logout`, { method: "POST" });
    } finally {
      await refresh();
    }
  }, [refresh]);

  const value = useMemo(
    () => ({ loading, user, config, usage, refresh, refreshUsage, signIn, signInAdmin, signOut }),
    [loading, user, config, usage, refresh, refreshUsage, signIn, signInAdmin, signOut],
  );
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthState {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside <AuthProvider>");
  return ctx;
}

/** Asks the backend for one PDF export (checked and counted there). True = go ahead and print. */
export async function claimPdfExport(): Promise<boolean> {
  try {
    const res = await fetch(`${API_BASE}/v2/exports/pdf`, { method: "POST" });
    return res.ok;
  } catch {
    return false;
  }
}
