// Resume-fit labels from the backend ("Strong fit" … "Low fit") → colour tone
// and sort rank. Pure helpers shared by the job card, search sort and teaser.
import type { FitLabel, RecommendBucket } from "../jobsApi";

export type FitTone = "strong" | "good" | "muted";

export function fitTone(label: FitLabel | "Stretch"): FitTone {
  if (label === "Strong fit") return "strong";
  if (label === "Good fit") return "good";
  return "muted";
}

const RANK: Record<FitLabel, number> = { "Strong fit": 3, "Good fit": 2, "Partial fit": 1, "Low fit": 0 };

/** Higher = better fit; -1 when unknown (sorts last). */
export function fitRank(label: FitLabel | null | undefined): number {
  return label ? RANK[label] : -1;
}

/** Badge text for a recommendation bucket when a job carries no fit_label of its own. */
export const BUCKET_FALLBACK: Record<RecommendBucket, FitLabel | "Stretch"> = {
  strong: "Strong fit",
  good: "Good fit",
  stretch: "Stretch",
};
