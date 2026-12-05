import { useEffect, useRef, useState } from "react";
import { Paper } from "../../builder/Paper";
import { ResumePreview } from "../../builder/templates";
import { sampleResume, type TemplateId } from "../../builder/model";

/** A template thumbnail that only renders its resume once it is near the viewport.
    Until then it shows a blank sheet with ruled placeholder lines, the gallery's loading state. */
export default function LazySheet({ templateId }: { templateId: TemplateId }) {
  const ref = useRef<HTMLDivElement>(null);
  const [seen, setSeen] = useState(() => typeof IntersectionObserver === "undefined");

  useEffect(() => {
    const el = ref.current;
    if (!el || seen) return;
    const io = new IntersectionObserver(
      (entries) => {
        if (entries.some((e) => e.isIntersecting)) setSeen(true);
      },
      { rootMargin: "400px 0px" },
    );
    io.observe(el);
    return () => io.disconnect();
  }, [seen]);

  return (
    <div ref={ref} className="tp-lazy">
      {seen ? (
        <div className="tp-lazy-in">
          <Paper mode="width">
            <ResumePreview data={sampleResume} templateId={templateId} />
          </Paper>
        </div>
      ) : (
        <div className="tp-ghost" aria-hidden="true">
          <i style={{ width: "46%" }} />
          <i style={{ width: "30%" }} />
          <i style={{ width: "88%", marginTop: "14%" }} />
          <i style={{ width: "80%" }} />
          <i style={{ width: "84%" }} />
          <i style={{ width: "70%", marginTop: "10%" }} />
          <i style={{ width: "86%" }} />
        </div>
      )}
    </div>
  );
}
