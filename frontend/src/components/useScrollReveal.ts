import { useEffect, type RefObject } from "react";

/* Blocks inside the page that reveal as they enter the viewport. Only the outermost
   match is animated, so a card inside a revealed section does not animate twice. */
const TARGETS = [
  ".page-head",
  ".card",
  ".tool",
  ".stat",
  ".why-card",
  ".section-head",
  ".my-resumes",
  "main.page > section",
].join(",");

/** Staggered, once-only entrance for page blocks. Uses only transform + opacity; reveals
    everything at once when reduced motion is preferred or IntersectionObserver is missing. */
export function useScrollReveal(root: RefObject<HTMLElement | null>, key: string) {
  useEffect(() => {
    const host = root.current;
    if (!host) return;
    const still =
      typeof IntersectionObserver === "undefined" ||
      window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    if (still) return;

    const pending = new Set<HTMLElement>();
    let batch = 0;
    let batchTimer = 0;
    const io = new IntersectionObserver(
      (entries) => {
        for (const e of entries) {
          if (!e.isIntersecting) continue;
          const el = e.target as HTMLElement;
          // Stagger only the blocks that arrive together; later arrivals start fresh.
          el.style.setProperty("--sr-delay", `${Math.min(batch, 6) * 70}ms`);
          batch++;
          el.classList.add("sr-in");
          pending.delete(el);
          io.unobserve(el);
        }
        clearTimeout(batchTimer);
        batchTimer = window.setTimeout(() => (batch = 0), 120);
      },
      { rootMargin: "0px 0px -6% 0px", threshold: 0.01 },
    );

    const scan = () => {
      host.querySelectorAll<HTMLElement>(TARGETS).forEach((el) => {
        if (el.dataset.sr || el.closest(".reveal, .hero")) return;
        const outer = el.parentElement?.closest("[data-sr]");
        el.dataset.sr = outer ? "inner" : "1";
        if (outer) return;
        el.classList.add("sr");
        pending.add(el);
        io.observe(el);
      });
    };
    scan();
    // Results, lists and lazy panels mount after the page; pick them up too.
    const mo = new MutationObserver(scan);
    mo.observe(host, { childList: true, subtree: true });
    return () => {
      // Un-mark anything not yet revealed so a re-run (React dev double-effects,
      // or a later route) observes it again instead of leaving it hidden.
      pending.forEach((el) => {
        el.classList.remove("sr");
        delete el.dataset.sr;
      });
      io.disconnect();
      mo.disconnect();
      clearTimeout(batchTimer);
    };
  }, [root, key]);
}
