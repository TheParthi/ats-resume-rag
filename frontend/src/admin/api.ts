// Admin API: response shapes (from backend/app/saas/admin.py) and two hooks — one to load, one to save.
// When the owner's admin session ends mid-way (401/403 "admin_required"), every call reports it to the
// panel, which swaps to the owner sign-in screen.
import { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";
import { call, type Result } from "../auth/http";
import type { FeatureUsage, Usage } from "../auth/AuthContext";
import type { Period } from "../auth/format";

export const AdminCtx = createContext<{ lost: () => void }>({ lost: () => {} });

function isLost<T>(r: Result<T>): boolean {
  return !r.ok && (r.code === "admin_required" || r.status === 401 || r.status === 403);
}

export function useAdminCall() {
  const { lost } = useContext(AdminCtx);
  return useCallback(
    async <T,>(path: string, init?: { method?: string; body?: unknown; signal?: AbortSignal }): Promise<Result<T>> => {
      const r = await call<T>(path, init);
      if (isLost(r)) lost();
      return r;
    },
    [lost],
  );
}

/** GET a path; reloads when the path changes. */
export function useLoad<T>(path: string | null) {
  const api = useAdminCall();
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [n, setN] = useState(0);
  useEffect(() => {
    if (!path) return;
    const ctl = new AbortController();
    setLoading(true);
    setError(null);
    api<T>(path, { signal: ctl.signal }).then((r) => {
      if (r.ok) {
        setData(r.data);
        setLoading(false);
      } else if (r.status !== -1) {
        setError(r.detail);
        setLoading(false);
      }
    });
    return () => ctl.abort();
  }, [api, path, n]);
  const reload = useCallback(() => setN((x) => x + 1), []);
  return { data, error, loading, reload, setData };
}

/** One save action: disabled while running, the backend's message on failure, a short "Saved" after. */
export function useSave() {
  const api = useAdminCall();
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState<string | null>(null);
  const timer = useRef<number | undefined>(undefined);
  useEffect(() => () => window.clearTimeout(timer.current), []);
  const run = useCallback(
    async <T,>(path: string, method: string, body?: unknown, okText = "Saved"): Promise<T | null> => {
      setSaving(true);
      setError(null);
      setSaved(null);
      const r = await api<T>(path, { method, body });
      setSaving(false);
      if (r.ok) {
        setSaved(okText);
        window.clearTimeout(timer.current);
        timer.current = window.setTimeout(() => setSaved(null), 4000);
        return r.data;
      }
      setError(r.detail);
      return null;
    },
    [api],
  );
  const reset = useCallback(() => {
    setError(null);
    setSaved(null);
  }, []);
  return { saving, error, saved, run, reset };
}

// ---- Shapes -------------------------------------------------------------------------------------
export interface Owner {
  id: number;
  email: string | null;
  name: string | null;
  picture: string | null;
  is_owner: boolean;
}

export interface Allowance {
  enabled: boolean;
  limit: number | null;
  period: Period;
  custom_days: number | null;
}

export interface FeatureMeta {
  label: string;
  metered: boolean;
  help: string;
}

export interface SettingsValues {
  features: Record<string, { enabled: boolean; message: string }>;
  tiers: { guest: Record<string, Allowance>; free: Record<string, Allowance> };
  rate_limits: Record<"ai" | "search" | "other", { per_visitor_10min: number; site_per_day: number | null }>;
  maintenance: { enabled: boolean; message: string };
  ai: {
    enabled: boolean;
    primary: "groq" | "gemini";
    groq_model: string;
    gemini_model: string;
    prices: Record<"groq" | "gemini", { input_per_million: number; output_per_million: number }>;
    price_currency: string;
  };
  auth: { allow_signups: boolean; session_days: number; idle_days: number; admin_session_minutes: number; admin_idle_minutes: number };
  billing: { enabled: boolean; gateway: "razorpay" | "cashfree"; mode: "test" | "live"; live_confirmed: boolean; statement_name: string };
  guests: { cookie_identity: boolean; per_network_multiplier: number };
  business: BusinessConfig;
  outreach: { send_enabled: boolean; daily_cap: number; approval_minutes: number };
  career_intel: {
    followup_days: number;
    stale_days: number;
    interview_window_days: number;
    assessment_window_days: number;
    min_sample: number;
    digest_enabled: boolean;
    ai_wording: boolean;
    followup_template: string;
  };
  contact_intel: {
    enabled: boolean;
    owner_only: boolean;
    hunter_enabled: boolean;
    hunter_monthly_cap: number;
    hunter_reserve: number;
    cache_days: number;
    apollo_enabled: boolean;
    apollo_min_results: number;
    apollo_monthly_credits: number;
    apollo_user_monthly: number;
    apollo_reveals_per_search: number;
    headcount_enabled: boolean;
    headcount_monthly_records: number;
    headcount_daily_requests: number;
    headcount_page_size: number;
  };
}

/** GET /admin/contacts/usage (backend/app/saas/contacts.py usage_summary). Never contains a key. */
export interface ContactUsage {
  hunter: {
    configured: boolean;
    enabled: boolean;
    cap: number;
    reserve: number;
    credits_this_month: number;
    searches_this_month: number;
    cached_this_month: number;
    provider_used: number | null;
    provider_available: number | null;
    live?: { used?: number; available?: number; reset_date?: string | null; limit?: number; left?: number; error?: string };
  };
  headcount: {
    configured: boolean;
    enabled: boolean;
    records_cap: number;
    daily_requests_cap: number;
    records_this_month: number;
    requests_today: number;
    provider_records_used: number | null;
    provider_records_limit: number | null;
    attribution: string;
  };
}

/** Seller details printed on receipts and invoices (backend/app/saas/settings.py BusinessConfig). */
export interface BusinessConfig {
  legal_name: string;
  trade_name: string;
  address: string;
  state_code: string;
  gstin: string;
  gst_enabled: boolean;
  gst_rate_percent: number | null;
  prices_include_gst: boolean;
  sac_code: string;
  invoice_prefix: string;
  support_email: string;
  support_phone: string;
}

export interface SettingsResponse {
  values: SettingsValues;
  features: Record<string, FeatureMeta>;
  states: { code: string; name: string }[];
  owner_configured: boolean;
  integrations: Record<string, boolean>;
}

/** One third-party key (GET /admin/integrations). Secret values never come back, only the last 4 characters. */
export interface IntegrationKey {
  name: string;
  label: string;
  group: string;
  group_label: string;
  secret: boolean;
  source: "admin" | "env" | "none" | "unreadable";
  last4: string | null;
  /** Only for non-secret values (ids, budgets). */
  value: string | null;
  updated_at: string | null;
}

export interface IntegrationsResponse {
  keys: IntegrationKey[];
  groups: Record<string, string>;
  note: string;
}

export type { Invoice } from "../auth/invoices";

export interface Overview {
  users: Record<"total" | "active" | "suspended" | "deleted" | "new_1d" | "new_7d" | "new_30d", number>;
  active: { dau: number; wau: number; mau: number };
  paying_users: number;
  revenue_30d: { currency: string; gross: number; refunded: number; n: number }[];
  usage_24h: { feature: string; n: number }[];
  ai_24h: { calls: number; failures: number };
  server_errors_24h: number;
  maintenance: boolean;
  billing: { configured: boolean; enabled: boolean };
  google_sign_in: boolean;
}

export interface UserRow {
  id: number;
  email: string | null;
  name: string | null;
  status: "active" | "suspended" | "deleted";
  created_at: string;
  last_seen_at: string | null;
  plan: string | null;
  uses_30d: number;
}

export interface Subscription {
  id: number;
  user_id: number;
  plan_id: number;
  payment_id: number | null;
  status: "active" | "replaced" | "refunded" | "cancelled";
  starts_at: string;
  ends_at: string;
  created_at: string;
  granted_by: number | null;
  note: string | null;
  plan_name: string;
  email?: string | null;
  current?: boolean;
}

export interface Payment {
  id: number;
  user_id?: number;
  order_id: string;
  payment_id: string | null;
  amount_minor: number;
  currency: string;
  status: "created" | "paid" | "failed" | "refunded" | "partially_refunded";
  refunded_minor: number;
  created_at: string;
  paid_at: string | null;
  updated_at?: string;
  email?: string | null;
  plan: string | { code: string; name: string; price_minor: number; currency: string; period_days: number };
  failure_reason?: string | null;
}

export interface AuditEntry {
  id?: number;
  at: string | number;
  action: string;
  actor_user_id: number | null;
  actor_email?: string | null;
  target?: string | null;
  details: Record<string, unknown> | string;
}

export interface UserDetail {
  user: {
    id: number;
    email: string | null;
    name: string | null;
    picture: string | null;
    status: "active" | "suspended" | "deleted";
    status_reason: string | null;
    created_at: string;
    last_login_at: string | null;
    last_seen_at: string | null;
    deleted_at: string | null;
    is_owner: boolean;
  };
  sessions: { kind: string; created_at: string; last_seen_at: string; expires_at: string; user_agent: string | null }[];
  subscriptions: Subscription[];
  payments: Payment[];
  active_days_30: string[];
  usage_all_time: { feature: string; n: number; last: string }[];
  allowances: Usage | null;
  audit: AuditEntry[];
}

export interface AdminPlan {
  id: number;
  code: string;
  name: string;
  description: string;
  price_minor: number;
  currency: string;
  period_days: number;
  allowances: Record<string, Allowance>;
  active: boolean;
  sort: number;
  active_subscriptions: number;
  updated_at: string;
}

export type { FeatureUsage };

export interface GatewayState {
  gateway: "razorpay" | "cashfree";
  mode: "test" | "live";
  ready: boolean;
  reason: string | null;
}

export interface GatewaysView {
  active: "razorpay" | "cashfree";
  mode: "test" | "live";
  live_confirmed: boolean;
  enabled: boolean;
  gateways: Record<"razorpay" | "cashfree", GatewayState>;
}

export interface AIKeyRow {
  id: number;
  provider: "groq" | "gemini" | "openai";
  label: string;
  masked: string;
  model: string;
  status: "active" | "disabled" | "invalid";
  eligible: boolean;
  blocked_reason: string | null;
  priority: number;
  rate_limited_until: number | null;
  limits: { daily_requests: number | null; monthly_requests: number | null; monthly_tokens: number | null };
  usage: { today: number; month: number; month_tokens: number; month_failed: number; month_rate_limited: number; month_est_cost: number | null };
  monthly_requests_left: number | null;
  last_ok_at: number | null;
  last_error_at: number | null;
  last_error: string | null;
  created_at: number;
}

export interface AIProviderConf {
  label: string;
  paid: boolean;
  active_keys: number;
  enabled: boolean;
  model: string;
  fallback_model: string;
  allowed_models: string[];
  daily_requests: number | null;
  monthly_requests: number | null;
  monthly_tokens: number | null;
  price_input_per_million: number;
  price_output_per_million: number;
  monthly_budget: number;
  default_model: string | null;
}

export interface AIPoolConfig {
  selection: "priority" | "least_used" | "round_robin";
  order: ("groq" | "gemini" | "openai")[];
  providers: Record<"groq" | "gemini" | "openai", Omit<AIProviderConf, "label" | "paid" | "active_keys" | "default_model">>;
  paid_allowed: boolean;
  global_daily_requests: number | null;
  global_monthly_requests: number | null;
  user_daily_requests: number | null;
  feature_daily_requests: Record<string, number>;
  feature_routes: Record<string, { provider: "" | "groq" | "gemini" | "openai"; model: string }>;
  max_attempts: number;
  cooldown_seconds: number;
  backoff_seconds: number;
  breaker_failures: number;
  breaker_seconds: number;
}

export interface AIOverview {
  keys: AIKeyRow[];
  providers: Record<"groq" | "gemini" | "openai", AIProviderConf>;
  config: AIPoolConfig;
  features: Record<string, string>;
  pool_active: boolean;
  notes: string[];
}

export interface AIUsageRow {
  day: string;
  provider: string;
  label: string;
  model: string;
  feature: string;
  requests: number;
  ok: number;
  failed: number;
  limited: number;
  quota: number;
  fallback: number;
  tokens_in: number;
  tokens_out: number;
  unmeasured: number;
  est_cost: number;
}
