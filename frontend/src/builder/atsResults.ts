// Results of the template export test (scripts/template-export-test.mjs). Every template is
// printed to PDF by headless Chrome and re-read with PyMuPDF; the verdict comes from that real
// test, not from how the template looks. Re-run the script to refresh templateAts.json.
import raw from "./templateAts.json";

export type AtsVerdict = "ats-safe" | "ats-caution" | "ats-risky";

export interface AtsResult {
  verdict: AtsVerdict;
  readingOrderOk: boolean;
  allTextFound: boolean;
  /** Text columns detected in the printed PDF (1 or 2). */
  columns: number;
  checkedAt: string;
  /** Short reasons, already in plain English. */
  notes?: string[];
}

interface AtsFile {
  checkedAt: string | null;
  method: string;
  templates: Record<string, AtsResult>;
}

const FILE = raw as unknown as AtsFile;

export const ATS_CHECKED_AT: string | null = FILE.checkedAt;

export function atsResult(templateId: string): AtsResult | null {
  return FILE.templates[templateId] ?? null;
}

export const VERDICT_LABEL: Record<AtsVerdict, string> = {
  "ats-safe": "ATS-safe",
  "ats-caution": "ATS caution",
  "ats-risky": "ATS risky",
};
