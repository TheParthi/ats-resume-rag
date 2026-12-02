// One job result card — shared by the Search tab and the Recommended tab so
// both look and behave the same (click → detail drawer, Apply ↗, Save to tracker).
import type { MouseEvent } from "react";
import { IconSparkle } from "../components/icons";
import type { FitLabel } from "../jobsApi";
import type { Job } from "./filters";
import { jobFreshness } from "./freshness";
import { EligibilityBadge, FitBadge, PostedLine } from "./JobBits";

function matchTone(match: number): string {
  if (match >= 75) return "good";
  if (match >= 50) return "mid";
  return "low";
}

const MAX_SKILLS = 4;

export default function JobCard({
  job,
  isNew = false,
  inResume,
  saved,
  onSave,
  onOpen,
  showFit = false,
  fitFallback,
  showSkills = false,
}: {
  job: Job;
  /** "New since your last visit" (saved searches) */
  isNew?: boolean;
  inResume: ((tech: string) => boolean) | null;
  saved: boolean;
  onSave: () => void;
  onOpen: () => void;
  /** Show the resume-fit badge when the job has one (or `fitFallback`) */
  showFit?: boolean;
  /** Badge text when the job has no fit_label (e.g. its recommendation bucket) */
  fitFallback?: FitLabel | "Stretch";
  /** Show "✓ matched" / "✗ missing" skill chips instead of the technology tags */
  showSkills?: boolean;
}) {
  const fresh = jobFreshness(job);
  const place = [job.city, job.country].filter(Boolean).join(", ");
  const techs = (job.technologies.length ? job.technologies : job.tags).slice(0, 4);
  const fit = showFit ? (job.fit_label ?? fitFallback ?? null) : null;
  const matched = showSkills ? job.matched_skills.slice(0, MAX_SKILLS) : [];
  const missing = showSkills ? job.missing_skills.slice(0, MAX_SKILLS) : [];
  const hasSkills = matched.length > 0 || missing.length > 0;
  const newReasons = [
    fresh?.isNew ? "Posted in the last 2 days" : "",
    isNew ? "New since your last visit" : "",
  ].filter(Boolean);

  // Clicking anywhere on the card opens the details — except on its own
  // links/buttons, and not when the user was just selecting text.
  function onCardClick(e: MouseEvent<HTMLElement>) {
    if (e.target instanceof Element && e.target.closest("a, button")) return;
    if (window.getSelection()?.toString()) return;
    onOpen();
  }
  const stop = (e: MouseEvent) => e.stopPropagation();
  return (
    <article className="jb-card jb-clickable" onClick={onCardClick}>
      <div className="jb-card-top">
        <div className="jb-card-head">
          <h3 className="jb-title">
            <button
              type="button"
              className="jb-title-btn"
              onClick={(e) => {
                e.stopPropagation();
                onOpen();
              }}
            >
              {job.title}
            </button>
          </h3>
          <div className="jb-company">{job.company}</div>
          <PostedLine fresh={fresh} className="jr-card-posted" />
        </div>
        <div className="jb-card-pills">
          {newReasons.length > 0 && (
            <span className="jb-new" title={newReasons.join(" · ")}>
              New<span className="jb-sr"> — {newReasons.join(", ").toLowerCase()}</span>
            </span>
          )}
          {fit && <FitBadge label={fit} />}
          {job.match != null && (
            <span className={`jb-match ${matchTone(job.match)}`}>{Math.round(job.match)}% match</span>
          )}
        </div>
      </div>

      <div className="jb-badges">
        <EligibilityBadge value={job.india_eligibility} note={job.eligibility_note} />
        {job.company_direct && <span className="jb-badge direct">Company direct</span>}
        {job.level && <span className="jb-badge">{job.level}</span>}
        {job.job_type && <span className="jb-badge">{job.job_type}</span>}
        {job.work_mode && (
          <span className={"jb-badge" + (job.work_mode === "Remote" ? " remote" : "")}>{job.work_mode}</span>
        )}
        {place && <span className="jb-badge place">📍 {place}</span>}
        {job.field !== "Other" && <span className="jb-badge field">{job.field}</span>}
      </div>

      {((!place && job.location) || job.salary) && (
        <div className="jb-meta">
          {!place && job.location && <span>{job.location}</span>}
          {job.salary && <span className="jb-salary">{job.salary}</span>}
        </div>
      )}

      {job.snippet && <p className="jb-snippet">{job.snippet}</p>}

      {hasSkills ? (
        <div className="jr-skills">
          {matched.length > 0 && (
            <ul className="jr-skill-list" aria-label="Skills you have">
              {matched.map((s) => (
                <li key={s} className="jr-skill yes">
                  <span aria-hidden="true">✓ </span>
                  {s}
                </li>
              ))}
            </ul>
          )}
          {missing.length > 0 && (
            <ul className="jr-skill-list" aria-label="Skills you're missing">
              {missing.map((s) => (
                <li key={s} className="jr-skill no">
                  <span aria-hidden="true">✗ </span>
                  {s}
                </li>
              ))}
            </ul>
          )}
        </div>
      ) : (
        techs.length > 0 && (
          <div className="jb-tags">
            {techs.map((t) => {
              const hit = !!inResume?.(t);
              return (
                <span key={t} className={"jb-tag" + (hit ? " hit" : "")} title={hit ? "Also in your resume" : undefined}>
                  {hit && <span aria-hidden="true">✓ </span>}
                  {t}
                  {hit && <span className="jb-sr"> (in your resume)</span>}
                </span>
              );
            })}
          </div>
        )
      )}

      <div className="jb-foot">
        <a
          className="jb-apply"
          href={job.url}
          target="_blank"
          rel="noopener noreferrer"
          aria-label={`Apply for ${job.title} at ${job.company} (opens in a new tab)`}
          onClick={stop}
        >
          Apply ↗
        </a>
        <button
          type="button"
          className="jb-save"
          onClick={(e) => {
            e.stopPropagation();
            onSave();
          }}
          disabled={saved}
          aria-label={saved ? "Saved to tracker" : `Save ${job.title} to tracker`}
        >
          {saved ? "Saved ✓" : "Save to tracker"}
        </button>
        <button
          type="button"
          className="jb-details"
          onClick={(e) => {
            e.stopPropagation();
            onOpen();
          }}
          aria-label={`AI summary of ${job.title} at ${job.company}`}
        >
          <IconSparkle width={15} height={15} />
          AI summary
        </button>
        <a
          className="jb-via"
          href={job.source_url}
          target="_blank"
          rel="noopener noreferrer"
          onClick={stop}
          title={job.publisher ? `Found through ${job.source}` : undefined}
        >
          via {job.publisher ?? job.source}
        </a>
      </div>
    </article>
  );
}
