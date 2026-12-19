// One accessible modal for the whole site, built on the native <dialog> element:
// - showModal() puts it in the top layer and makes the page behind it inert,
// - Tab / Shift+Tab wrap inside it, Esc closes it,
// - focus goes back to whatever opened it.
import { useEffect, useId, useRef, type ReactNode } from "react";
import "./dialog.css";

const FOCUSABLE =
  'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

export default function Dialog({
  open,
  onClose,
  title,
  children,
  actions,
  tone = "default",
  wide = false,
  dismissable = true,
}: {
  open: boolean;
  onClose: () => void;
  title: ReactNode;
  children: ReactNode;
  /** Buttons along the bottom edge. */
  actions?: ReactNode;
  tone?: "default" | "danger";
  wide?: boolean;
  /** False while something is saving: Esc and the close button do nothing. */
  dismissable?: boolean;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const returnTo = useRef<HTMLElement | null>(null);
  const titleId = useId();
  const canClose = useRef(dismissable);
  useEffect(() => {
    canClose.current = dismissable;
  }, [dismissable]);

  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    if (open && !el.open) {
      returnTo.current = document.activeElement as HTMLElement | null;
      el.showModal();
      // Focus the field marked data-autofocus, else the first control in the body, else the first button.
      const first =
        el.querySelector<HTMLElement>("[data-autofocus]") ??
        el.querySelector(".dlg-body")?.querySelector<HTMLElement>(FOCUSABLE) ??
        el.querySelector<HTMLElement>(".dlg-actions " + "button:not([disabled])");
      (first ?? el.querySelector<HTMLElement>(FOCUSABLE))?.focus();
    } else if (!open && el.open) {
      el.close();
    }
  }, [open]);

  // Give focus back to the opener once the dialog has closed (also on unmount while open).
  useEffect(() => {
    if (open) return;
    const back = returnTo.current;
    returnTo.current = null;
    if (back && document.contains(back)) back.focus();
  }, [open]);

  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const onCancel = (e: Event) => {
      e.preventDefault(); // we close through state, so React stays the source of truth
      if (canClose.current) onClose();
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Tab") return;
      const items = [...el.querySelectorAll<HTMLElement>(FOCUSABLE)].filter((n) => n.offsetParent !== null);
      if (items.length === 0) return;
      const first = items[0];
      const last = items[items.length - 1];
      if (e.shiftKey && document.activeElement === first) {
        e.preventDefault();
        last.focus();
      } else if (!e.shiftKey && document.activeElement === last) {
        e.preventDefault();
        first.focus();
      }
    };
    el.addEventListener("cancel", onCancel);
    el.addEventListener("keydown", onKey);
    return () => {
      el.removeEventListener("cancel", onCancel);
      el.removeEventListener("keydown", onKey);
    };
  }, [onClose]);

  return (
    <dialog
      ref={ref}
      className={"dlg" + (tone === "danger" ? " dlg-danger" : "") + (wide ? " dlg-wide" : "")}
      aria-labelledby={titleId}
      onClick={(e) => {
        // A click on the backdrop (the dialog element itself, outside the panel) closes it.
        if (e.target === ref.current && canClose.current) onClose();
      }}
    >
      {open && (
        <div className="dlg-panel">
          <div className="dlg-head">
            <h2 id={titleId}>{title}</h2>
            <button type="button" className="dlg-x" onClick={onClose} disabled={!dismissable} aria-label="Close">
              <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" aria-hidden="true">
                <path d="M6 6l12 12M18 6 6 18" />
              </svg>
            </button>
          </div>
          <div className="dlg-body">{children}</div>
          {actions && <div className="dlg-actions">{actions}</div>}
        </div>
      )}
    </dialog>
  );
}
