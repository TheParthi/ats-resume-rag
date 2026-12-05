// The resume as it was read: every line the server extracted, in order, with its number.
// In the job workspace, evidence lines are marked and can be clicked; the selected line
// gets the scan line (the product's one recurring motion: reading).
import type { ReactNode, Ref } from "react";
import type { ResumeDocument } from "../resumeModel";
import { ToneGlyph, TONE_LABEL, type Tone } from "./bits";

export interface LineMark {
  tone: Tone;
  /** requirement keys (or keyword names) this line is evidence for */
  refs: string[];
  /** character spans inside the line; empty = the whole line matched */
  spans: [number, number][];
}

function withSpans(text: string, spans: [number, number][]): ReactNode {
  const clean = spans
    .map(([a, b]) => [Math.max(0, a), Math.min(text.length, b)] as [number, number])
    .filter(([a, b]) => b > a)
    .sort((x, y) => x[0] - y[0]);
  if (clean.length === 0) return text;
  const merged: [number, number][] = [];
  for (const s of clean) {
    const last = merged[merged.length - 1];
    if (last && s[0] <= last[1]) last[1] = Math.max(last[1], s[1]);
    else merged.push([...s]);
  }
  const out: ReactNode[] = [];
  let at = 0;
  merged.forEach(([a, b], i) => {
    if (a > at) out.push(text.slice(at, a));
    out.push(
      <mark key={i} className="jy-span">
        {text.slice(a, b)}
      </mark>,
    );
    at = b;
  });
  if (at < text.length) out.push(text.slice(at));
  return out;
}

export default function ResumeSheet({
  doc,
  marks,
  active,
  pulse = 0,
  onLine,
  describe,
  sheetRef,
  label = "Your resume, as read",
}: {
  doc: ResumeDocument;
  marks?: Map<number, LineMark>;
  active?: Set<number>;
  pulse?: number;
  onLine?: (n: number) => void;
  /** accessible description of a marked line ("evidence for SQL, Python") */
  describe?: (n: number) => string;
  sheetRef?: Ref<HTMLDivElement>;
  label?: string;
}) {
  return (
    <div className="jy-sheet" ref={sheetRef} role="region" aria-label={label}>
      {doc.lines.map((l) => {
        if (!l.text.trim()) return null;
        const m = marks?.get(l.n);
        const on = active?.has(l.n) ?? false;
        if (l.heading) {
          return (
            <p key={l.n} className="jy-sheet-h" data-line={l.n}>
              <span className="jy-ln-n" aria-hidden="true">
                {l.n}
              </span>
              <span>{l.text}</span>
            </p>
          );
        }
        if (!m) {
          return (
            <p key={l.n} className={"jy-ln" + (on ? " is-on" : "")} data-line={l.n}>
              <span className="jy-ln-n" aria-hidden="true">
                {l.n}
              </span>
              <span className="jy-ln-t">{l.text}</span>
              {on && <span key={pulse} className="jy-scan" aria-hidden="true" />}
            </p>
          );
        }
        const body = (
          <>
            <span className="jy-ln-n" aria-hidden="true">
              {l.n}
            </span>
            <span className="jy-ln-t">{withSpans(l.text, m.spans)}</span>
            <span className="jy-ln-g" aria-hidden="true">
              <ToneGlyph tone={m.tone} />
            </span>
            {on && <span key={pulse} className="jy-scan" aria-hidden="true" />}
          </>
        );
        return onLine ? (
          <button
            key={l.n}
            type="button"
            className={`jy-ln is-mark is-${m.tone}` + (on ? " is-on" : "")}
            data-line={l.n}
            aria-pressed={on}
            aria-label={`Line ${l.n}: ${l.text}. ${TONE_LABEL[m.tone]}${describe ? `, ${describe(l.n)}` : ""}`}
            onClick={() => onLine(l.n)}
          >
            {body}
          </button>
        ) : (
          <p key={l.n} className={`jy-ln is-mark is-${m.tone}` + (on ? " is-on" : "")} data-line={l.n}>
            {body}
          </p>
        );
      })}
    </div>
  );
}
