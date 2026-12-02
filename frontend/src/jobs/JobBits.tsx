// Small presentational pieces shared by the job card, the detail drawer, the
// Recommended tab and the Dashboard teaser.
import type { FitLabel, IndiaEligibility } from "../jobsApi";
import { fitTone } from "./fit";
import { shortAgo, type Freshness } from "./freshness";
import { useNow } from "./useNow";
import "./recommend.css";

/** Coloured "Strong fit" / "Good fit" / "Partial fit" / "Stretch" pill (colour + text). */
export function FitBadge({ label }: { label: FitLabel | "Stretch" }) {
  return <span className={`jr-fit ${fitTone(label)}`}>{label}</span>;
}

/**
 * India eligibility: green "✓ Open to India", red "✗ {note}" (note also as
 * tooltip). "Unclear" renders nothing unless `unclearText` is given.
 */
export function EligibilityBadge({
  value,
  note,
  unclearText,
}: {
  value: IndiaEligibility | null | undefined;
  note: string | null | undefined;
  unclearText?: string;
}) {
  if (value === "Open to India") {
    return (
      <span className="jr-elig open" title={note || "Open to applicants in India"}>
        <span aria-hidden="true">✓ </span>Open to India
      </span>
    );
  }
  if (value === "Region-restricted") {
    const text = note?.trim() || "Region-restricted";
    return (
      <span className="jr-elig restricted" title={note ? `From the posting: “${note}”` : "Not open to applicants in India"}>
        <span aria-hidden="true">✗ </span>
        <span className="jr-elig-text">{text}</span>
        {note && <span className="jb-sr"> (region-restricted)</span>}
      </span>
    );
  }
  return unclearText ? <span className="jr-elig unclear">{unclearText}</span> : null;
}

/** "Posted 3 days ago" with the exact date/time as a tooltip, or "Date not listed". */
export function PostedLine({
  fresh,
  className = "",
}: {
  fresh: Freshness | null;
  className?: string;
}) {
  if (!fresh) return <span className={`jr-posted none ${className}`}>Date not listed</span>;
  return (
    <span
      className={`jr-posted${fresh.isNew ? " recent" : ""} ${className}`}
      title={`Posted ${fresh.exact}`}
    >
      <ClockIcon />
      <time dateTime={fresh.date.toISOString()}>{fresh.label}</time>
    </span>
  );
}

/** "Live · updated 2 min ago" — re-renders itself every minute. Renders nothing for a missing/bad date. */
export function LiveUpdated({ iso }: { iso: string | null | undefined }) {
  const now = useNow(60_000);
  const ago = shortAgo(iso, now);
  if (!ago) return null;
  return (
    <span className="jr-live" title={iso ? `Fetched ${new Date(iso).toLocaleString("en-IN")}` : undefined}>
      <span className="jr-live-dot" aria-hidden="true" />
      Live · updated {ago}
    </span>
  );
}

function ClockIcon() {
  return (
    <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2"
      strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" className="jr-clock">
      <circle cx="12" cy="12" r="9" />
      <path d="M12 7v5l3 2" />
    </svg>
  );
}
