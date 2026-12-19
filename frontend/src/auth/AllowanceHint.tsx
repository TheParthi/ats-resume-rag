// One quiet line next to an action that uses an allowance: "Resume optimisation: 2 of 3 left this month."
// Shows nothing when the allowance is unlimited or not loaded. The backend still decides; this only informs.
import { useAuth } from "./AuthContext";
import { resetMoment } from "./format";

const WHEN: Record<string, string> = {
  day: "today",
  week: "this week",
  month: "this month",
  lifetime: "in total",
  term: "on your plan",
};

export default function AllowanceHint({ feature, className }: { feature: string; className?: string }) {
  const { usage } = useAuth();
  const f = usage?.features.find((x) => x.feature === feature);
  if (!f || !f.enabled || f.limit === null || f.remaining === null) return null;
  const when = f.period === "custom" ? "in this period" : WHEN[f.period] ?? "";
  if (f.remaining === 0) {
    return (
      <p className={className}>
        {f.label}: none left {when}
        {f.resets_at && f.period !== "lifetime" && f.period !== "term" ? `; more ${resetMoment(f.resets_at)}` : ""}.
      </p>
    );
  }
  return (
    <p className={className}>
      {f.label}: {f.remaining.toLocaleString()} of {f.limit.toLocaleString()} left {when}.
    </p>
  );
}
