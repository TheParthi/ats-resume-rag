import { useEffect, useRef, useState } from "react";

/** True when the visitor asked for less motion. Read once; the pages are short-lived. */
export function prefersStill(): boolean {
  return typeof window !== "undefined" && !!window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
}

/** Counts from 0 up to `to` on the site's one curve (ease-out, long tail). Reduced motion,
    or a value that isn't a number, gives the final value at once. */
export function useCountUp(to: number | null, ms = 1100): number | null {
  const still = prefersStill();
  const [n, setN] = useState(0);
  useEffect(() => {
    if (to === null || still) return;
    let raf = 0;
    const start = performance.now();
    // cubic-bezier(.16,1,.3,1) is close to an exponential ease-out; this matches its feel.
    const ease = (t: number) => 1 - Math.pow(1 - t, 4);
    const tick = (now: number) => {
      const t = Math.min(1, (now - start) / ms);
      setN(Math.round(to * ease(t)));
      if (t < 1) raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [to, ms, still]);
  return to === null || still ? to : n;
}

/** Brings a freshly arrived result into view and moves focus to it, so keyboard and
    screen-reader users land on it too. An instant jump when motion is reduced. */
export function useRevealOnRun(jump: number) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const el = ref.current;
    if (!jump || !el) return;
    el.focus({ preventScroll: true });
    el.scrollIntoView({ behavior: prefersStill() ? "auto" : "smooth", block: "start" });
  }, [jump]);
  return ref;
}

/** Progress that the server can't report: moves from `from` towards `to` by itself and
    never quite arrives. `value` (a real percentage) wins when given. */
export function useAutoProgress(from: number, to: number, seconds: number, value?: number): number {
  const [auto, setAuto] = useState(from);
  useEffect(() => {
    const start = performance.now();
    const t = setInterval(() => {
      const s = (performance.now() - start) / 1000;
      setAuto(from + (to - from) * (1 - Math.exp((-1.6 * s) / seconds)));
    }, 80);
    return () => clearInterval(t);
  }, [from, to, seconds]);
  return Math.round(value ?? auto);
}
