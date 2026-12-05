import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { getSpec } from "../../builder/templateSpecs";
import { IconArrow, IconSparkle } from "../../components/icons";
import { IconWarn } from "../../components/report/icons";
import { builderHasOtherWork, loadIntoBuilder } from "../builderBridge";
import { Busy, ErrorNote, StepHead, Unavailable } from "../bits";
import { useCarried } from "../useCarried";
import { useJourney } from "../state";
import { failMessage } from "../../journeyApi";

export default function BuildStep() {
  const { s, update, advance, go } = useJourney();
  const carried = useCarried();
  const navigate = useNavigate();
  const [error, setError] = useState<string | null>(null);
  const spec = getSpec(s.templateId ?? "");
  const r = carried.resume;
  const replaces = r ? builderHasOtherWork(r) : false;
  const opened = s.done.includes("build");

  async function open() {
    if (!r) return;
    setError(null);
    try {
      await loadIntoBuilder(r, carried.version, spec.id);
      update((p) => ({ ...p, done: p.done.includes("build") ? p.done : [...p.done, "build"], versions: { ...p.versions, edited: r } }));
      navigate("/builder");
    } catch (e) {
      setError(`We couldn’t hand your resume to the builder: ${failMessage(e)}`);
    }
  }

  const counts = r
    ? [
        r.experience.length && `${r.experience.length} ${r.experience.length === 1 ? "role" : "roles"}`,
        r.education.length && `${r.education.length} education ${r.education.length === 1 ? "entry" : "entries"}`,
        r.customSections.length && `${r.customSections.length} more ${r.customSections.length === 1 ? "section" : "sections"}`,
      ].filter(Boolean)
    : [];

  return (
    <section aria-labelledby="jy-bd-title">
      <StepHead
        id="jy-bd-title"
        title="Build it"
        lede="The builder opens with your resume already in the template. Edit anything, check it fits the page, then download."
      />
      {carried.state === "loading" && <Busy label="Preparing your resume for the builder…" />}
      {carried.state === "error" && <ErrorNote message={carried.error ?? "Something went wrong."} onRetry={carried.retry} />}
      {carried.state === "unavailable" && (
        <Unavailable what="Loading your resume into the builder">
          <p>The builder will open with whatever it holds now; you can type your details in.</p>
        </Unavailable>
      )}

      {r && (
        <div className="jy-handoff">
          <dl>
            <div>
              <dt>Resume</dt>
              <dd>
                {r.name || "Unnamed"}, {carried.version === "optimized" ? `optimised (${s.accepted?.changeIds.length ?? 0} accepted changes)` : "original wording"}
              </dd>
            </div>
            <div>
              <dt>Template</dt>
              <dd>
                {spec.name}{" "}
                <button type="button" className="jy-link" onClick={() => go("template")}>
                  Change
                </button>
              </dd>
            </div>
            <div>
              <dt>Contains</dt>
              <dd>{counts.length ? counts.join(", ") : "Contact details and summary"}</dd>
            </div>
          </dl>
          {replaces && (
            <p className="jy-fine jy-warn-line">
              <IconWarn width={15} height={15} /> The builder already holds a different resume. Opening this one replaces it.
            </p>
          )}
        </div>
      )}
      {error && <ErrorNote message={error} />}

      <div className="jy-actions">
        {r && (
          <button type="button" className="jy-btn is-primary" onClick={open}>
            <IconSparkle width={17} height={17} /> {opened ? "Open it in the builder again" : "Open in the builder"}
          </button>
        )}
        {carried.state === "unavailable" && (
          <button type="button" className="jy-btn is-primary" onClick={() => navigate("/builder")}>
            Open the builder
          </button>
        )}
        <button type="button" className="jy-btn" onClick={() => advance("build", "download")}>
          {opened ? "I’ve finished editing" : "Skip to download"} <IconArrow width={17} height={17} />
        </button>
      </div>
    </section>
  );
}
