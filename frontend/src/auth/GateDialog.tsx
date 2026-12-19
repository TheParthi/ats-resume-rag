// Mounted once (in Layout). Whenever the backend refuses a request because the visitor must sign in, has used
// up an allowance, or a feature is off / not in their plan, apiFetch fires GATE_EVENT and this explains it.
import { useCallback, useEffect, useState, type ReactNode } from "react";
import { useNavigate } from "react-router-dom";
import Dialog from "../components/Dialog";
import { GATE_EVENT, type GateInfo } from "./apiFetch";
import { useAuth } from "./AuthContext";
import GoogleButton from "./GoogleButton";
import { resetMoment } from "./format";

const PERIOD_WORD: Record<string, string> = {
  day: "today",
  week: "this week",
  month: "this month",
  lifetime: "so far",
  term: "on your plan",
};

function periodWord(p?: string): string {
  if (!p) return "";
  if (p.startsWith("custom")) return "in this period";
  return PERIOD_WORD[p] ?? "in this period";
}

export default function GateDialog() {
  const { config, usage, user, signIn } = useAuth();
  const navigate = useNavigate();
  const [gate, setGate] = useState<GateInfo | null>(null);

  useEffect(() => {
    const on = (e: Event) => setGate((e as CustomEvent<GateInfo>).detail);
    window.addEventListener(GATE_EVENT, on);
    return () => window.removeEventListener(GATE_EVENT, on);
  }, []);

  const close = useCallback(() => setGate(null), []);
  // Always mounted, so focus can return to whatever the visitor was using when it closes.
  if (!gate) return <Dialog open={false} onClose={close} title="">{null}</Dialog>;

  const label = (gate.feature && usage?.features.find((f) => f.feature === gate.feature)?.label) || "this feature";
  const lower = label === "this feature" ? label : label.charAt(0).toLowerCase() + label.slice(1);
  const goPlans = () => {
    close();
    navigate("/pricing");
  };

  let title = "";
  let body: ReactNode = null;
  let actions: ReactNode = null;

  switch (gate.code) {
    case "sign_in_required":
      title = "Sign in to continue";
      body = (
        <>
          <p>{gate.detail || "This needs a free account."}</p>
          <p className="gate-note">
            Signing in is free and uses your Google account. You come straight back to this page afterwards.
          </p>
        </>
      );
      actions = config?.google_sign_in ? (
        <>
          <button type="button" className="btn" onClick={close}>
            Not now
          </button>
          <GoogleButton onClick={() => signIn()} />
        </>
      ) : (
        <button type="button" className="btn" onClick={close}>
          Close
        </button>
      );
      if (!config?.google_sign_in) {
        body = (
          <>
            {body}
            <p className="gate-note">Sign-in isn't available on this site right now. Please try again later.</p>
          </>
        );
      }
      break;
    case "quota_exceeded": {
      const resets =
        gate.period === "lifetime"
          ? "This allowance doesn't reset."
          : gate.period === "term"
            ? "It's the allowance for your whole plan."
            : gate.resets_at
              ? `It resets ${resetMoment(gate.resets_at)}.`
              : null;
      title = "Allowance used up";
      body = (
        <>
          <p className="gate-count">
            You've used <strong>{gate.used ?? gate.limit}</strong> of <strong>{gate.limit}</strong> {lower} {periodWord(gate.period)}.
          </p>
          {resets && <p>{resets}</p>}
          <p className="gate-note">
            {user
              ? config?.billing
                ? "A paid plan raises the limit."
                : "Paid plans aren't available yet."
              : config?.billing
                ? "Signed-in accounts get the Free allowance, and paid plans raise it further."
                : "Signed-in accounts get the Free allowance."}
          </p>
        </>
      );
      actions = (
        <>
          <button type="button" className="btn" onClick={close}>
            Close
          </button>
          {!user && config?.google_sign_in && <GoogleButton onClick={() => signIn()} />}
          {config?.billing && (
            <button type="button" className="btn btn-primary" onClick={goPlans}>
              See plans
            </button>
          )}
        </>
      );
      break;
    }
    case "feature_not_in_plan":
      title = "Not included in your plan";
      body = <p>{gate.detail || `${label} isn't part of your current plan.`}</p>;
      actions = (
        <>
          <button type="button" className="btn" onClick={close}>
            Close
          </button>
          <button type="button" className="btn btn-primary" onClick={goPlans}>
            See plans
          </button>
        </>
      );
      break;
    case "feature_disabled":
      title = "Switched off for now";
      body = <p>{gate.detail || `${label} is switched off at the moment. Please try again later.`}</p>;
      actions = (
        <button type="button" className="btn btn-primary" onClick={close}>
          OK
        </button>
      );
      break;
    case "maintenance":
      title = "Landed is being updated";
      body = <p>{gate.detail || "Please try again in a few minutes."}</p>;
      actions = (
        <button type="button" className="btn btn-primary" onClick={close}>
          OK
        </button>
      );
      break;
  }

  return (
    <Dialog open onClose={close} title={title} actions={actions}>
      {body}
    </Dialog>
  );
}
