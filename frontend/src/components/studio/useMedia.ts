import { useSyncExternalStore } from "react";

// While the page is being printed, media queries are evaluated against the paper, not the
// screen. A re-render then would make the builder's Paper re-measure the resume while the
// screen copy is hidden, and the PDF could pick up the wrong fit. So screen-layout answers
// are frozen for the length of a print.
let printing = false;
if (typeof window !== "undefined") {
  window.addEventListener("beforeprint", () => (printing = true));
  window.addEventListener("afterprint", () => (printing = false));
}
const isPrinting = () => printing || (window.matchMedia?.("print").matches ?? false);
const lastSeen = new Map<string, boolean>();

/** True while the media query matches on screen; follows resizes, ignores printing. */
export function useMedia(query: string): boolean {
  return useSyncExternalStore(
    (onChange) => {
      const mq = window.matchMedia?.(query);
      mq?.addEventListener("change", onChange);
      return () => mq?.removeEventListener("change", onChange);
    },
    () => {
      const seen = lastSeen.get(query);
      if (seen !== undefined && isPrinting()) return seen;
      const now = window.matchMedia?.(query).matches ?? false;
      lastSeen.set(query, now);
      return now;
    },
    () => false,
  );
}

export const prefersStill = () =>
  window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false;
