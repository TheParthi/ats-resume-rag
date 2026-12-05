// Small pieces every journey step uses: the step head, honest "not available" and error
// notes, the working rule, and the requirement status badge (text + icon, never colour alone).
import type { ReactNode } from "react";
import { IconCheck } from "../components/icons";
import { IconHalf, IconPlus, IconRefresh, IconUnknown, IconWarn, IconX } from "../components/report/icons";
import type { ReqStatus, Strength, EvidenceContext } from "../journeyApi";

export function StepHead({ title, lede, id }: { title: string; lede?: ReactNode; id: string }) {
  return (
    <header className="jy-head">
      <h1 id={id} className="jy-title" tabIndex={-1}>
        <span className="ph-ln">
          <span>{title}</span>
        </span>
      </h1>
      {lede && <p className="jy-lede">{lede}</p>}
    </header>
  );
}

/** The server doesn't have this yet. Says so, and what still works. */
export function Unavailable({ what, children }: { what: string; children?: ReactNode }) {
  return (
    <div className="jy-note is-pending" role="status">
      <IconUnknown width={18} height={18} />
      <div>
        <p className="jy-note-title">{what} isn’t available yet</p>
        {children && <div className="jy-note-body">{children}</div>}
      </div>
    </div>
  );
}

export function ErrorNote({ message, onRetry, children }: { message: string; onRetry?: () => void; children?: ReactNode }) {
  return (
    <div className="jy-note is-error" role="alert">
      <IconWarn width={18} height={18} />
      <div>
        <p className="jy-note-title">{message}</p>
        {children && <div className="jy-note-body">{children}</div>}
        {onRetry && (
          <button type="button" className="jy-btn is-quiet jy-note-retry" onClick={onRetry}>
            <IconRefresh width={16} height={16} /> Try again
          </button>
        )}
      </div>
    </div>
  );
}

/** Work in progress without a percentage: a scan line reads across, and the label is announced. */
export function Busy({ label, note }: { label: string; note?: string }) {
  return (
    <div className="jy-busy" role="status" aria-live="polite">
      <span className="jy-busy-rule" aria-hidden="true">
        <i />
      </span>
      <p className="jy-busy-label">{label}</p>
      {note && <p className="jy-busy-note">{note}</p>}
    </div>
  );
}

export const STATUS: Record<ReqStatus, { label: string; tone: string; Icon: (p: { width?: number; height?: number }) => ReactNode }> = {
  MATCHED: { label: "Matched", tone: "pass", Icon: IconCheck },
  PARTIAL: { label: "Partially matched", tone: "warn", Icon: IconHalf },
  UNVERIFIED: { label: "Unverified", tone: "unk", Icon: IconUnknown },
  MISSING: { label: "Missing", tone: "lost", Icon: IconX },
};

export function StatusBadge({ status }: { status: ReqStatus }) {
  const { label, tone, Icon } = STATUS[status];
  return (
    <span className={"jy-status is-" + tone}>
      <Icon width={14} height={14} />
      {label}
    </span>
  );
}

const CONTEXT_WORD: Record<EvidenceContext, string> = {
  employment: "employment",
  internship: "an internship",
  project: "a project",
  skills_list: "the skills list",
  education: "education",
  summary: "the summary",
  other: "another section",
};

/** "Demonstrated in employment", "Listed only", "Transferable"… */
export function strengthText(strength: Strength | null, context: EvidenceContext | null): string | null {
  if (!strength) return null;
  switch (strength) {
    case "demonstrated":
      return context ? `Demonstrated in ${CONTEXT_WORD[context]}` : "Demonstrated";
    case "mentioned":
      return context === "skills_list" ? "Listed only, in the skills list" : "Mentioned, not shown in use";
    case "partial":
      return "Partly shown";
    case "transferable":
      return "Transferable: a related skill, not the same one";
    case "missing":
      return "Not found";
    case "unverifiable":
      return "Can’t be checked from a resume";
  }
}

/** The three evidence tones on the resume sheet. */
export type Tone = "shown" | "listed" | "related";
export const TONE_LABEL: Record<Tone, string> = {
  shown: "Demonstrated",
  listed: "Partial or listed only",
  related: "Related information",
};
export function ToneGlyph({ tone }: { tone: Tone }) {
  if (tone === "shown") return <IconCheck width={13} height={13} />;
  if (tone === "listed") return <IconHalf width={13} height={13} />;
  return <IconPlus width={13} height={13} />;
}

/** Requirement names as the server extracted them can carry a stray bracket ("window functions)"). */
export function cleanName(s: string): string {
  let t = s.trim().replace(/^[-–•·,;:\s]+|[,;:\s]+$/g, "");
  const open = (t.match(/\(/g) ?? []).length;
  const close = (t.match(/\)/g) ?? []).length;
  if (close > open) t = t.replace(/\)+$/, "").replace(/^\)+/, "").trim();
  if (open > close) t = t.replace(/\(+$/, "").replace(/^\(+/, "").trim();
  return t ? t[0].toUpperCase() + t.slice(1) : s;
}

export const pct = (n: number | null | undefined) => (typeof n === "number" ? `${Math.round(n * 100)}%` : null);
