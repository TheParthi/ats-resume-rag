import {
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type ReactNode,
} from "react";

// A4 at 96 dpi — the resume is laid out at real paper size, then scaled to
// fit the preview, so what you see has the exact proportions of the printed
// page (instead of a squashed narrow column).
export const PAGE_W = 794;
export const PAGE_H = 1123;

/** Never shrink text/spacing below this — below ~80% resumes get hard to read. */
export const MIN_K = 0.8;

/** Printed pages after the first repeat the top and bottom margin, which takes this much room. */
const PAGE_GAP = 100;

export type FitMode = "page" | "width";

export interface FitResult {
  /** size factor applied (1 = as designed) */
  k: number;
  /** printed pages the content now occupies */
  pages: number;
  /** true when it still doesn't fit even at MIN_K */
  overflow: boolean;
}

export function Paper({
  children,
  mode,
  fitPages,
  onFit,
}: {
  children: ReactNode;
  mode: FitMode;
  /** When set, shrink the resume (down to MIN_K) to fit this many pages. */
  fitPages?: number;
  onFit?: (r: FitResult) => void;
}) {
  const outer = useRef<HTMLDivElement | null>(null);
  const inner = useRef<HTMLDivElement | null>(null);
  const lastFit = useRef<string>("");
  const [scale, setScale] = useState(0.6);
  const [outerW, setOuterW] = useState(0);
  const [contentH, setContentH] = useState(PAGE_H);

  // Scale the sheet to the available width — and, in "page" mode, also to
  // the viewport height so the whole sheet is visible without scrolling.
  useEffect(() => {
    const el = outer.current;
    if (!el) return;
    const update = () => {
      const w = el.clientWidth;
      const byWidth = w / PAGE_W;
      const byHeight = (window.innerHeight - 190) / PAGE_H;
      const s = mode === "page" ? Math.min(byWidth, byHeight) : byWidth;
      setOuterW(w);
      setScale(Math.max(0.1, Math.min(1, s)));
    };
    update();
    const ro = new ResizeObserver(update);
    ro.observe(el);
    window.addEventListener("resize", update);
    return () => {
      ro.disconnect();
      window.removeEventListener("resize", update);
    };
  }, [mode]);

  // Track the real content height (a long resume grows past one page).
  useEffect(() => {
    const el = inner.current;
    if (!el) return;
    const ro = new ResizeObserver(() => setContentH(Math.max(PAGE_H, el.offsetHeight)));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  // Fit-to-pages. Runs after every render: measure the natural content height
  // (min-height switched off for a moment) and binary-search the largest size
  // factor --k that keeps it within fitPages × A4. All reads/writes happen
  // synchronously on the DOM, so there is no visible flicker.
  useLayoutEffect(() => {
    const res = inner.current?.querySelector<HTMLElement>(".resume");
    if (!res) return;
    if (!fitPages) {
      res.style.removeProperty("--k");
      return;
    }
    const target = fitPages * PAGE_H - (fitPages - 1) * PAGE_GAP;
    res.style.setProperty("--page-min", "0px");
    const heightAt = (k: number) => {
      res.style.setProperty("--k", String(k));
      return res.offsetHeight;
    };

    let k = 1;
    let overflow = false;
    if (heightAt(1) > target) {
      if (heightAt(MIN_K) > target) {
        k = MIN_K;
        overflow = true;
      } else {
        let lo = MIN_K;
        let hi = 1;
        for (let i = 0; i < 9; i++) {
          const mid = (lo + hi) / 2;
          if (heightAt(mid) <= target) lo = mid;
          else hi = mid;
        }
        k = Math.floor(lo * 1000) / 1000;
      }
    }
    const natural = heightAt(k);
    res.style.removeProperty("--page-min");

    const result: FitResult = {
      k,
      pages: Math.max(1, Math.ceil((natural - 1 - PAGE_GAP) / (PAGE_H - PAGE_GAP))),
      overflow,
    };
    const sig = `${result.k}|${result.pages}|${result.overflow}`;
    if (sig !== lastFit.current) {
      lastFit.current = sig;
      onFit?.(result);
    }
  });

  const pages = Math.ceil(contentH / PAGE_H);

  return (
    <div ref={outer} className="paper-fit" style={{ height: contentH * scale }}>
      <div
        ref={inner}
        className="paper"
        style={{
          width: PAGE_W,
          minHeight: PAGE_H,
          transform: `scale(${scale})`,
          left: Math.max(0, (outerW - PAGE_W * scale) / 2),
        }}
      >
        {children}
        {/* dashed guides where a printed page would break */}
        {Array.from({ length: pages - 1 }, (_, i) => (
          <div
            key={i}
            className="paper-break"
            style={{ top: PAGE_H * (i + 1) }}
            aria-hidden="true"
          >
            <span>Page {i + 2}</span>
          </div>
        ))}
      </div>
    </div>
  );
}
