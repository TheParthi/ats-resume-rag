// Hand a resume to the builder. The builder stream (W3) exports
// `loadIntoBuilder(resume, version, templateId?)` from src/builder/versions.ts; until that
// file exists we write the builder's own storage keys (documented in pages/Builder.tsx).
// import.meta.glob finds the module only if it's there, so this compiles either way.
import { normalizeResume } from "../builder/model";
import type { StructuredResume } from "../journeyApi";

export type Version = "original" | "optimized" | "edited";
type Loader = (resume: StructuredResume, version: Version, templateId?: string) => unknown;

const found = import.meta.glob<{ loadIntoBuilder?: Loader }>("../builder/versions.ts");

const DATA_KEY = "resume-ai:builder";
const TPL_KEY = "resume-ai:template";

/** true when the builder holds something other than this resume (it would be replaced). */
export function builderHasOtherWork(resume: StructuredResume | null): boolean {
  try {
    const raw = localStorage.getItem(DATA_KEY);
    if (!raw) return false;
    if (!resume) return true;
    const { sources: _s, ...plain } = resume;
    void _s;
    return JSON.stringify(normalizeResume(JSON.parse(raw))) !== JSON.stringify(normalizeResume(plain));
  } catch {
    return false;
  }
}

/** Returns how it was loaded, so the screen can be honest about it. */
export async function loadIntoBuilder(resume: StructuredResume, version: Version, templateId?: string): Promise<"builder" | "storage"> {
  const mod = await Object.values(found)[0]?.().catch(() => null);
  if (mod?.loadIntoBuilder) {
    await mod.loadIntoBuilder(resume, version, templateId);
    return "builder";
  }
  // TODO(W3): remove once src/builder/versions.ts exports loadIntoBuilder.
  const { sources: _s, ...plain } = resume;
  void _s;
  localStorage.setItem(DATA_KEY, JSON.stringify(normalizeResume(plain)));
  if (templateId) localStorage.setItem(TPL_KEY, templateId);
  return "storage";
}
