import type { Category, Check, MatchResult, ScoreResult } from "../../api";

/* ---- Shared helpers ------------------------------------------------------ */

export type Band = "strong" | "fair" | "weak";
/** The same thresholds as Ring's tone(): 75+ strong, 50+ fair, below that weak. */
export function band(v: number): Band {
  return v >= 75 ? "strong" : v >= 50 ? "fair" : "weak";
}
export const BAND_WORD: Record<Band, string> = { strong: "Strong", fair: "Fair", weak: "Weak" };

export function slug(s: string) {
  return "az-" + s.toLowerCase().replace(/[^a-z0-9]+/g, "-");
}

/** "−5" for points, "−10%" for a penalty. Below one point keeps a decimal. */
export function deduction(k: Check): string {
  if (k.kind === "penalty") return `−${Math.abs(k.points)}%`;
  const lost = Math.max(0, k.points - k.earned);
  return `−${lost >= 1 ? Math.round(lost) : lost.toFixed(1)}`;
}

export const lostChecks = (c: Category) => (c.checks ?? []).filter((k) => !k.ok);
export const passedChecks = (c: Category) => (c.checks ?? []).filter((k) => k.ok);

export type Dim = Category & { fromMatch?: boolean };

/** The six dimensions. The two job dimensions are "needs a job" in the plain score; when a
    match was run, the scores it returned for them are shown in their place. */
export function dimensions(score: ScoreResult, match?: MatchResult | null): Dim[] {
  return score.categories.map((c) => {
    if (c.score !== null || !match?.categories) return c;
    const m = match.categories.find((x) => x.name === c.name && x.score !== null);
    return m ? { ...m, fromMatch: true } : c;
  });
}

export function verdict(v: number) {
  if (v >= 75) return "Software can read this resume well.";
  if (v >= 50) return "Software can read most of this resume.";
  return "Software will struggle to read this resume.";
}

