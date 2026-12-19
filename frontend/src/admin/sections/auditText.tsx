// Audit entries in plain words: the action name as a sentence, the details as "key: value" lines,
// and changes ({path: [old, new]}) as "old → new".
import { dateTime } from "../../auth/format";

const ACTIONS: Record<string, string> = {
  admin_signin: "Owner signed in to admin",
  admin_signout: "Owner signed out of admin",
  user_suspended: "Account suspended",
  user_reactivated: "Account reactivated",
  user_sessions_revoked: "Sessions ended",
  plan_granted: "Plan given",
  usage_waived: "Uses given back",
  subscription_cancelled: "Plan cancelled",
  payment_paid: "Payment received",
  payment_refunded: "Payment refunded",
  payment_signature_invalid: "Payment signature didn't match",
  payment_mismatch: "Payment didn't match its order",
  plan_created: "Plan created",
  plan_updated: "Plan changed",
  account_deleted: "Account deleted by its owner",
};

export function actionLabel(a: string): string {
  if (ACTIONS[a]) return ACTIONS[a];
  const m = a.match(/^settings_(.+)_changed$/);
  if (m) return `Settings changed: ${m[1].replace(/_/g, " ")}`;
  const s = a.replace(/_/g, " ");
  return s.charAt(0).toUpperCase() + s.slice(1);
}

/** The user-detail endpoint sends epoch seconds; the audit list sends ISO strings. */
export function auditWhen(at: string | number): string {
  if (typeof at === "number") return dateTime(new Date(at * 1000).toISOString());
  return dateTime(at);
}

function show(v: unknown): string {
  if (v === null || v === undefined || v === "") return "none";
  if (typeof v === "boolean") return v ? "on" : "off";
  if (typeof v === "object") return JSON.stringify(v);
  return String(v);
}

export function AuditDetails({ details }: { details: Record<string, unknown> | string }) {
  let d: Record<string, unknown> = {};
  if (typeof details === "string") {
    try {
      d = JSON.parse(details || "{}");
    } catch {
      return <span className="muted">{details}</span>;
    }
  } else d = details ?? {};
  const entries = Object.entries(d);
  if (entries.length === 0) return <span className="muted">—</span>;
  return (
    <ul className="ad-details">
      {entries.slice(0, 12).map(([k, v]) => (
        <li key={k}>
          <b>{k.replace(/_/g, " ")}:</b>{" "}
          {Array.isArray(v) && v.length === 2 ? (
            <>
              {show(v[0])} → {show(v[1])}
            </>
          ) : (
            show(v)
          )}
        </li>
      ))}
      {entries.length > 12 && <li className="muted">and {entries.length - 12} more</li>}
    </ul>
  );
}
