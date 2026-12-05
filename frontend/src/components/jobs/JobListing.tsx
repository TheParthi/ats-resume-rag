// One search result, set as a ledger row rather than a card. The left column
// answers the two questions an Indian fresher scans for before anything else:
// "can I apply from India?" and "is this my level?". Same behaviour as
// jobs/JobCard: click anywhere opens the detail drawer, Apply opens the posting,
// Save adds it to the tracker.
import type { MouseEvent } from "react";
import { IconCheck, IconSparkle } from "../icons";
import { IconBan, IconBookmark, IconExternal, IconHelp, IconPin } from "./extraIcons";
import type { IndiaEligibility } from "../../jobsApi";
import { LEVELS, type Job } from "../../jobs/filters";
import { jobFreshness } from "../../jobs/freshness";
import { FitBadge, PostedLine } from "../../jobs/JobBits";

function matchTone(match: number): string {
  if (match >= 75) return "good";
  if (match >= 50) return "mid";
  return "low";
}

/** India eligibility as icon + words (never colour alone). */
export function Eligibility({ value, note }: { value: IndiaEligibility | null | undefined; note: string | null | undefined }) {
  if (value === "Open to India") {
    return (
      <span className="jl-elig open" title={note || "Open to applicants in India"}>
        <IconCheck width={15} height={15} strokeWidth={2.2} /> Open to India
      </span>
    );
  }
  if (value === "Region-restricted") {
    const text = note?.trim() || "Region-restricted";
    return (
      <span className="jl-elig restricted" title={note ? `From the posting: “${note}”` : "Not open to applicants in India"}>
        <IconBan width={15} height={15} /> <span className="jl-elig-text">{text}</span>
      </span>
    );
  }
  return (
    <span className="jl-elig unclear" title="The posting doesn't say where applicants can be">
      <IconHelp width={15} height={15} /> India unclear
    </span>
  );
}

/** A seven-step scale, Internship → Lead: one ink marker at this job's level.
    The first four steps (the fresher range) sit on a shared base line. */
export function LevelLadder({ level }: { level: string | null }) {
  const idx = level ? LEVELS.findIndex((l) => l === level) : -1;
  return (
    <span className={"jl-level" + (idx < 0 ? " none" : idx <= 3 ? " entry" : "")}>
      <span className="jl-ladder" aria-hidden="true">
        {LEVELS.map((l, i) => (
          <i key={l} className={(i === idx ? "on" : "") + (i <= 3 ? " fresh" : "")} />
        ))}
      </span>
      <span className="jl-level-text">{idx < 0 ? "Level not listed" : level}</span>
    </span>
  );
}

export default function JobListing({
  job,
  isNew = false,
  inResume,
  saved,
  onSave,
  onOpen,
  showFit = false,
}: {
  job: Job;
  isNew?: boolean;
  inResume: ((tech: string) => boolean) | null;
  saved: boolean;
  onSave: () => void;
  onOpen: () => void;
  showFit?: boolean;
}) {
  const fresh = jobFreshness(job);
  // The location line often just repeats the work mode ("Remote", "Hybrid").
  const REMOTEISH = /^(remote|distributed|anywhere|worldwide|hybrid|on-?site)$/i;
  const rawPlace = [job.city, job.country].filter(Boolean).join(", ") || job.location || "";
  const place =
    rawPlace && (REMOTEISH.test(rawPlace.trim()) && (job.work_mode || job.remote)) ? "" : rawPlace;
  const techs = (job.technologies.length ? job.technologies : job.tags).slice(0, 5);
  const fit = showFit ? (job.fit_label ?? null) : null;
  const newReasons = [
    fresh?.isNew ? "Posted in the last 2 days" : "",
    isNew ? "New since your last visit" : "",
  ].filter(Boolean);

  function onRowClick(e: MouseEvent<HTMLElement>) {
    if (e.target instanceof Element && e.target.closest("a, button")) return;
    if (window.getSelection()?.toString()) return;
    onOpen();
  }
  const stop = (e: MouseEvent) => e.stopPropagation();

  return (
    <article className={"jl" + (job.india_eligibility === "Region-restricted" ? " is-restricted" : "")} onClick={onRowClick}>
      <div className="jl-signals">
        <Eligibility value={job.india_eligibility} note={job.eligibility_note} />
        <LevelLadder level={job.level} />
        <PostedLine fresh={fresh} className="jl-posted" />
      </div>

      <div className="jl-body">
        <div className="jl-head">
          <h3 className="jl-title">
            <button
              type="button"
              className="jl-title-btn"
              onClick={(e) => {
                e.stopPropagation();
                onOpen();
              }}
            >
              {job.title}
            </button>
          </h3>
          <div className="jl-marks">
            {newReasons.length > 0 && (
              <span className="jl-new" title={newReasons.join(" · ")}>
                New<span className="jb-sr"> — {newReasons.join(", ").toLowerCase()}</span>
              </span>
            )}
            {fit && <FitBadge label={fit} />}
            {job.match != null && (
              <span className={`jl-match ${matchTone(job.match)}`}>
                <strong>{Math.round(job.match)}%</strong> match
              </span>
            )}
          </div>
        </div>

        <p className="jl-where">
          <span className="jl-company">{job.company}</span>
          {place && (
            <span className="jl-place">
              <IconPin width={14} height={14} /> {place}
            </span>
          )}
          {job.work_mode && <span className={job.work_mode === "Remote" ? "jl-remote" : undefined}>{job.work_mode}</span>}
          {job.job_type && <span>{job.job_type}</span>}
          {job.field !== "Other" && <span>{job.field}</span>}
          {job.company_direct && <span className="jl-direct">Company direct</span>}
        </p>

        {job.salary && <p className="jl-salary">{job.salary}</p>}
        {job.snippet && <p className="jl-snippet">{job.snippet}</p>}

        {techs.length > 0 && (
          <ul className="jl-tags" aria-label="Technologies">
            {techs.map((t) => {
              const hit = !!inResume?.(t);
              return (
                <li key={t} className={hit ? "hit" : undefined} title={hit ? "Also in your resume" : undefined}>
                  {hit && <IconCheck width={12} height={12} strokeWidth={2.4} />}
                  {t}
                  {hit && <span className="jb-sr"> (in your resume)</span>}
                </li>
              );
            })}
          </ul>
        )}

        <div className="jl-foot">
          <a
            className="jl-apply"
            href={job.url}
            target="_blank"
            rel="noopener noreferrer"
            aria-label={`Apply for ${job.title} at ${job.company} (opens in a new tab)`}
            onClick={stop}
          >
            Apply <IconExternal width={15} height={15} />
          </a>
          <button
            type="button"
            className={"jl-btn" + (saved ? " is-saved" : "")}
            onClick={(e) => {
              e.stopPropagation();
              onSave();
            }}
            disabled={saved}
            aria-label={saved ? "Saved to tracker" : `Save ${job.title} to tracker`}
          >
            {saved ? <IconCheck width={15} height={15} strokeWidth={2.2} /> : <IconBookmark width={15} height={15} />}
            {saved ? "Saved" : "Save"}
          </button>
          <button
            type="button"
            className="jl-btn"
            onClick={(e) => {
              e.stopPropagation();
              onOpen();
            }}
            aria-label={`AI summary of ${job.title} at ${job.company}`}
          >
            <IconSparkle width={15} height={15} /> AI summary
          </button>
          <a
            className="jl-via"
            href={job.source_url}
            target="_blank"
            rel="noopener noreferrer"
            onClick={stop}
            title={job.publisher ? `Found through ${job.source}` : undefined}
          >
            via {job.publisher ?? job.source}
          </a>
        </div>
      </div>
    </article>
  );
}
