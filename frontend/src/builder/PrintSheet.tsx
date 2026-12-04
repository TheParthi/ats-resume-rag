import type { CSSProperties } from "react";
import { createPortal } from "react-dom";
import type { ResumeData, TemplateId } from "./model";
import { ResumePreview } from "./templates";

/** The resume at real size, invisible on screen. "Download PDF" prints only this. */
export default function PrintSheet({ data, templateId, k }: { data: ResumeData; templateId: TemplateId; k: number }) {
  return createPortal(
    <div className="print-sheet" aria-hidden="true" style={{ "--print-k": k } as CSSProperties}>
      <ResumePreview data={data} templateId={templateId} />
    </div>,
    document.body,
  );
}
