// The shared resume model ("resume/1"). Mirrors backend/app/models.py — keep the two in step
// (backend/tests/test_models.py checks the backend side; resumeModel.check.ts this side).

export interface ResumeLine {
  n: number;
  text: string;
  section: string;
  heading: boolean;
}
export interface FoundValue {
  value: string;
  lines: number[];
  confidence: number;
}
export interface ResumeJob {
  role: string;
  company: string;
  start: string;
  end: string | null;
  lines: number[];
  bullets: number[];
}
export type EditPath = "contact.name" | "contact.email" | "contact.phone" | "contact.location";
export interface ResumeEdit {
  path: EditPath;
  value: string;
  at: string;
}
export interface ResumeDocument {
  schema: "resume/1";
  source: { format: "pdf" | "docx" | "txt" | "text"; filename: string; pages: number | null; method: "text" | "ocr"; read_at: string };
  lines: ResumeLine[];
  links: string[];
  warnings: { code: string; message: string }[];
  section_order: string[];
  contact: Partial<Record<"name" | "email" | "phone" | "location", FoundValue | null>>;
  summary: number[];
  experience: ResumeJob[];
  education: { degree: string; level: number; line: number }[];
  skills: { name: string; lines: number[]; used_in_work: boolean }[];
  other_sections: Record<string, number[]>;
  edits: ResumeEdit[];
}

export const CONTACT_FIELDS = ["name", "email", "phone", "location"] as const;
export type ContactField = (typeof CONTACT_FIELDS)[number];

/** The visible text, exactly as read. */
export function docText(doc: ResumeDocument): string {
  return doc.lines.map((l) => l.text).join("\n");
}

/** A contact field with the visitor's latest correction applied. */
export function contactValue(doc: ResumeDocument, field: ContactField): { value: string; corrected: boolean } {
  for (let i = doc.edits.length - 1; i >= 0; i--) {
    if (doc.edits[i].path === `contact.${field}`) return { value: doc.edits[i].value, corrected: true };
  }
  return { value: doc.contact[field]?.value ?? "", corrected: false };
}

/** null when acceptable, else a message (same rules as the server). */
export function checkEdit(field: ContactField, value: string): string | null {
  const v = value.trim();
  if (field === "email" && v && !/^[^@\s]{1,64}@[^@\s]{1,190}\.[A-Za-z]{2,}$/.test(v)) return "That doesn't look like an email address.";
  if (field === "phone" && v) {
    const d = v.replace(/\D/g, "").length;
    if (d < 7 || d > 15) return "That doesn't look like a phone number.";
  }
  if (v.length > 300) return "That's too long.";
  return null;
}

/** Is this a usable stored document? (Old or damaged entries are dropped, never shown half-broken.) */
export function isDocument(x: unknown): x is ResumeDocument {
  const d = x as ResumeDocument;
  return !!d && d.schema === "resume/1" && Array.isArray(d.lines) && Array.isArray(d.edits) && !!d.source;
}
