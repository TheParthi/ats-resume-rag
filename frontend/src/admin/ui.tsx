// Small building blocks every admin section shares, so the whole panel reads as one tool.
import { useId, type ReactNode } from "react";
import { IconAlert } from "../builder/icons";
import { IconCheck } from "../components/icons";

export function SectionHead({ title, sub, actions }: { title: string; sub?: ReactNode; actions?: ReactNode }) {
  return (
    <header className="ad-head">
      <div>
        <h1>{title}</h1>
        {sub && <p>{sub}</p>}
      </div>
      {actions && <div className="ad-head-actions">{actions}</div>}
    </header>
  );
}

export function Panel({ title, sub, actions, children, id }: { title?: ReactNode; sub?: ReactNode; actions?: ReactNode; children: ReactNode; id?: string }) {
  const hid = useId();
  return (
    <section className="ad-panel" aria-labelledby={title ? hid : undefined} id={id}>
      {(title || actions) && (
        <div className="ad-panel-head">
          <div>
            {title && <h2 id={hid}>{title}</h2>}
            {sub && <p>{sub}</p>}
          </div>
          {actions && <div className="ad-panel-actions">{actions}</div>}
        </div>
      )}
      {children}
    </section>
  );
}

export function Loading({ label = "Loading" }: { label?: string }) {
  return (
    <div className="ad-loading" role="status" aria-label={label}>
      <span />
      <span />
      <span />
    </div>
  );
}

export function LoadError({ error, onRetry }: { error: string; onRetry: () => void }) {
  return (
    <div className="ad-error" role="alert">
      <IconAlert width={18} height={18} />
      <p>{error}</p>
      <button type="button" className="btn" onClick={onRetry}>
        Try again
      </button>
    </div>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return <p className="ad-empty">{children}</p>;
}

/** Save button + what happened. The backend's own message is shown on failure. */
export function SaveBar({
  saving,
  error,
  saved,
  onSave,
  label = "Save changes",
  dirty = true,
  blocked = false,
  note,
}: {
  saving: boolean;
  error: string | null;
  saved: string | null;
  onSave: () => void;
  label?: string;
  dirty?: boolean;
  /** Changes exist but can't be saved yet (shows `note`). */
  blocked?: boolean;
  note?: ReactNode;
}) {
  return (
    <div className="ad-savebar">
      <button type="button" className="btn ad-btn-ink" onClick={onSave} disabled={saving || !dirty || blocked}>
        {saving ? "Saving…" : label}
      </button>
      <div className="ad-save-msg" aria-live="polite">
        {error ? (
          <span className="ad-save-err" role="alert">
            <IconAlert width={16} height={16} /> {error}
          </span>
        ) : saved ? (
          <span className="ad-save-ok">
            <IconCheck width={16} height={16} /> {saved}
          </span>
        ) : !dirty ? (
          <span className="ad-save-idle">No unsaved changes</span>
        ) : note ? (
          <span className="ad-save-idle">{note}</span>
        ) : null}
      </div>
    </div>
  );
}

const STATUS_TONE: Record<string, "ok" | "warn" | "bad" | "quiet"> = {
  active: "ok",
  paid: "ok",
  current: "ok",
  suspended: "bad",
  failed: "bad",
  deleted: "quiet",
  refunded: "warn",
  partially_refunded: "warn",
  cancelled: "quiet",
  replaced: "quiet",
  created: "quiet",
  processed: "ok",
  pending: "warn",
  live: "warn",
  key_admin: "ok",
  key_env: "ok",
  key_none: "quiet",
  key_unreadable: "bad",
};

const STATUS_WORD: Record<string, string> = {
  partially_refunded: "Part refunded",
  created: "Not finished",
};

/** A status word with a shape, never colour alone. */
export function Status({ value, label }: { value: string; label?: string }) {
  const tone = STATUS_TONE[value] ?? "quiet";
  const word = label ?? STATUS_WORD[value] ?? value.charAt(0).toUpperCase() + value.slice(1).replace(/_/g, " ");
  return <span className={"ad-status ad-st-" + tone}>{word}</span>;
}

/** A labelled on/off switch (a real checkbox underneath). */
export function Switch({
  checked,
  onChange,
  label,
  disabled,
  hideLabel = false,
}: {
  checked: boolean;
  onChange: (v: boolean) => void;
  label: string;
  disabled?: boolean;
  hideLabel?: boolean;
}) {
  return (
    <label className={"ad-switch" + (hideLabel ? " ad-switch-bare" : "")}>
      <input type="checkbox" role="switch" checked={checked} disabled={disabled} onChange={(e) => onChange(e.target.checked)} />
      <span className="ad-switch-track" aria-hidden="true">
        <span />
      </span>
      <span className={hideLabel ? "ad-sr" : "ad-switch-label"}>{label}</span>
    </label>
  );
}

export function Field({ label, hint, children, htmlFor, wide }: { label: string; hint?: ReactNode; children: ReactNode; htmlFor: string; wide?: boolean }) {
  return (
    <div className={"ad-field" + (wide ? " ad-field-wide" : "")}>
      <label htmlFor={htmlFor}>{label}</label>
      {children}
      {hint && <p className="ad-hint">{hint}</p>}
    </div>
  );
}

/** Segmented choice (uses the site's .seg control). */
export function Seg<T extends string | number>({
  value,
  options,
  onChange,
  label,
}: {
  value: T;
  options: { value: T; label: string }[];
  onChange: (v: T) => void;
  label: string;
}) {
  return (
    <div className="seg ad-seg" role="group" aria-label={label}>
      {options.map((o) => (
        <button key={String(o.value)} type="button" className={o.value === value ? "on" : ""} aria-pressed={o.value === value} onClick={() => onChange(o.value)}>
          {o.label}
        </button>
      ))}
    </div>
  );
}

/** "12" or "—". */
export function n(v: number | null | undefined): string {
  return v == null ? "—" : v.toLocaleString();
}

/** Simple previous / next pager for admin lists. */
export function PageNav({ page, per, total, onPage, label }: { page: number; per: number; total: number; onPage: (p: number) => void; label: string }) {
  const pages = Math.max(1, Math.ceil(total / per));
  if (total <= per) return total > 0 ? <p className="ad-count">{total.toLocaleString()} in total</p> : null;
  const from = (page - 1) * per + 1;
  const to = Math.min(total, page * per);
  return (
    <nav className="ad-pagenav" aria-label={label}>
      <span className="ad-count">
        {from.toLocaleString()}–{to.toLocaleString()} of {total.toLocaleString()}
      </span>
      <button type="button" className="btn" onClick={() => onPage(page - 1)} disabled={page <= 1}>
        Previous
      </button>
      <button type="button" className="btn" onClick={() => onPage(page + 1)} disabled={page >= pages}>
        Next
      </button>
    </nav>
  );
}
