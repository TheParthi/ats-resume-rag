// Where you stand, then jobs that fit it. Picking "Tailor my resume to this job" carries the
// posting into the job workspace (journey B joins journey A there).
import { useEffect, useState } from "react";
import { useResume } from "../../context/ResumeContext";
import { IconArrow, IconBriefcase } from "../../components/icons";
import { IconQuote } from "../../components/report/icons";
import { jobFreshness } from "../../jobs/freshness";
import { PostedLine } from "../../jobs/JobBits";
import {
  NotAvailable,
  STAGE_LABEL,
  failMessage,
  getJobDescription,
  getProfile,
  getRecommendations,
  type MatchLabel,
  type Profile,
  type RecJob,
  type Recs,
  type Stage,
} from "../../journeyApi";
import { Busy, ErrorNote, StepHead, Unavailable } from "../bits";
import { useJourney } from "../state";
import "../../jobs/recommend.css";

const LABEL: Record<MatchLabel, string> = { strong: "Strong match", good: "Good match", potential: "Potential match", low: "Low match" };
const FIT_TO_LABEL: Record<string, MatchLabel> = { "Strong fit": "strong", "Good fit": "good", "Partial fit": "potential", "Low fit": "low" };
const PER_SECTION = 6;

function months(n: number) {
  if (n < 12) return `${n} ${n === 1 ? "month" : "months"}`;
  const y = Math.floor(n / 12);
  const m = n % 12;
  return `${y} ${y === 1 ? "year" : "years"}${m ? ` ${m} mo` : ""}`;
}

function ProfileCard({ profile, onConfirm, busy }: { profile: Profile; onConfirm: (s: Stage) => void; busy: boolean }) {
  const [pick, setPick] = useState<Stage | null>(null);
  return (
    <section className="jy-profile" aria-labelledby="jy-pf-t">
      <p className="jy-profile-k" id="jy-pf-t">
        Your stage
      </p>
      <p className="jy-profile-stage">{profile.label || STAGE_LABEL[profile.stage]}</p>
      <p className="jy-fine">
        {profile.confident ? "From your resume:" : "Our best reading, not certain:"}{" "}
        {[
          profile.graduation && `${profile.graduation.expected ? "graduating" : "graduated"} ${profile.graduation.year}`,
          profile.experience_months > 0 && `${months(profile.experience_months)} of work`,
          profile.internship_months > 0 && `${months(profile.internship_months)} of internships`,
        ]
          .filter(Boolean)
          .join(", ") || "no dates we could rely on"}
        .
      </p>
      {profile.evidence.length > 0 && (
        <ul className="jy-issue-where">
          {profile.evidence.slice(0, 3).map((e) => (
            <li key={e.line}>
              <IconQuote width={13} height={13} />
              <span>{e.text}</span>
              <small>line {e.line}</small>
            </li>
          ))}
        </ul>
      )}
      {profile.question && (
        <fieldset className="jy-tones">
          <legend>{profile.question.text}</legend>
          {profile.question.options.map((o) => (
            <label key={o} className={"jy-opt" + (pick === o ? " is-on" : "")}>
              <input type="radio" name="jy-stage" checked={pick === o} onChange={() => setPick(o)} />
              {STAGE_LABEL[o]}
            </label>
          ))}
          <button type="button" className="jy-btn" disabled={!pick || busy} onClick={() => pick && onConfirm(pick)}>
            Confirm my stage
          </button>
        </fieldset>
      )}
    </section>
  );
}

function JobRow({ job, onTailor, tailoring }: { job: RecJob; onTailor: () => void; tailoring: boolean }) {
  const label = job.match_label ?? (job.fit_label ? FIT_TO_LABEL[job.fit_label] : undefined);
  const list = (v: unknown): string[] => (Array.isArray(v) ? v.filter((x) => typeof x === "string") : typeof v === "string" && v.trim() ? [v] : []);
  const why = list(job.why);
  const missing = list(job.missing ?? job.missing_skills);
  const place = [job.location, job.remote && !/remote/i.test(job.location ?? "") ? "Remote" : null].filter(Boolean).join(", ");
  return (
    <li className="jy-job">
      <div className="jy-job-top">
        <h3 className="jy-job-title">{job.title}</h3>
        {label && <span className={"jy-match is-" + label}>{LABEL[label]}</span>}
      </div>
      <p className="jy-job-co">
        {job.company}
        {place && <span>, {place}</span>}
      </p>
      <PostedLine fresh={jobFreshness(job)} />
      {why.length > 0 && (
        <ul className="jy-job-why" aria-label="Why it matches">
          {why.slice(0, 3).map((w, i) => (
            <li key={i}>{w}</li>
          ))}
        </ul>
      )}
      {missing.length > 0 && (
        <p className="jy-job-miss">
          <strong>Missing:</strong> {missing.slice(0, 5).join(", ")}
        </p>
      )}
      <div className="jy-job-acts">
        <button type="button" className="jy-btn is-primary" disabled={tailoring} onClick={onTailor}>
          {tailoring ? "Getting the full posting…" : "Tailor my resume to this job"}
        </button>
        <a className="jy-btn is-quiet" href={job.url} target="_blank" rel="noopener noreferrer">
          Original posting<span className="az-sr"> (opens in a new tab)</span>
        </a>
      </div>
    </li>
  );
}

export default function JobsStep() {
  const { doc, resume } = useResume();
  const { s, update, go } = useJourney();
  const profile = s.cache.profile;
  const [pState, setPState] = useState<"idle" | "loading" | "unavailable" | "error">(profile ? "idle" : "loading");
  const [pBusy, setPBusy] = useState(false);
  const [recs, setRecs] = useState<Recs | null>(null);
  const [rState, setRState] = useState<"loading" | "done" | "unavailable" | "error">("loading");
  const [rError, setRError] = useState<string | null>(null);
  const [tries, setTries] = useState(0);
  const [tailoring, setTailoring] = useState<string | null>(null);
  const [tailorError, setTailorError] = useState<string | null>(null);
  const [open, setOpen] = useState<Record<string, boolean>>({});
  const stage = s.cache.confirmedStage ?? (profile && profile.stage !== "unknown" ? profile.stage : null);

  useEffect(() => {
    if (!doc || profile) return;
    let alive = true;
    getProfile(doc)
      .then((p) => {
        if (!alive) return;
        update((x) => ({ ...x, cache: { ...x.cache, profile: p } }));
        setPState("idle");
      })
      .catch((e) => alive && setPState(e instanceof NotAvailable ? "unavailable" : "error"));
    return () => {
      alive = false;
    };
  }, [doc, profile, update]);

  const text = resume?.text ?? "";
  const ready = pState !== "loading";
  useEffect(() => {
    if (!text || !ready) return;
    let alive = true;
    setRState("loading");
    setRError(null);
    getRecommendations(text, stage, tries > 0)
      .then((r) => {
        if (!alive) return;
        setRecs(r);
        setRState("done");
      })
      .catch((e) => {
        if (!alive) return;
        if (e instanceof NotAvailable) setRState("unavailable");
        else {
          setRError(failMessage(e));
          setRState("error");
        }
      });
    return () => {
      alive = false;
    };
  }, [text, stage, ready, tries]);

  async function confirm(st: Stage) {
    if (!doc) return;
    setPBusy(true);
    try {
      const p = await getProfile(doc, st);
      update((x) => ({ ...x, cache: { ...x.cache, profile: p, confirmedStage: st } }));
    } catch {
      update((x) => ({ ...x, cache: { ...x.cache, confirmedStage: st } }));
    } finally {
      setPBusy(false);
    }
  }

  async function tailor(job: RecJob) {
    setTailoring(job.id);
    setTailorError(null);
    let text = "";
    try {
      text = await getJobDescription(job.id);
    } catch {
      /* fall back to the snippet below */
    }
    if (text.length < 80) text = job.snippet?.trim() ?? "";
    setTailoring(null);
    if (text.length < 80) {
      setTailorError(`“${job.title}” has only a short blurb here. Open the original posting and paste its description in the job step.`);
      return;
    }
    update((p) => ({
      ...p,
      mode: "A",
      job: { text, title: job.title, company: job.company, location: job.location ?? "", source: "landed-job" },
      done: p.done.includes("jobs") ? p.done : [...p.done, "jobs"],
    }));
    go("job");
  }

  return (
    <section aria-labelledby="jy-jobs-title">
      <StepHead
        id="jy-jobs-title"
        title="Jobs that fit you now"
        lede="Live postings matched to what your resume shows. Pick one to tailor your resume to it."
      />

      <div className="jy-jobs">
        <aside className="jy-jobs-side">
          {pState === "loading" && <Busy label="Working out your career stage…" />}
          {pState === "unavailable" && (
            <Unavailable what="Career stage detection">
              <p>Recommendations below use your skills and job titles only.</p>
            </Unavailable>
          )}
          {pState === "error" && <ErrorNote message="We couldn’t work out your career stage. Recommendations use your skills and titles only." />}
          {profile && <ProfileCard profile={s.cache.confirmedStage ? { ...profile, question: null } : profile} onConfirm={confirm} busy={pBusy} />}
          {!profile && recs?.stage && !s.cache.confirmedStage && (
            <ProfileCard
              profile={{
                stage: (recs.stage.stage as Stage) ?? "unknown",
                label: recs.stage.label ?? "",
                confident: recs.stage.confident,
                evidence: [],
                graduation: null,
                experience_months: 0,
                internship_months: 0,
                question: recs.stage.confident ? null : recs.stage.question,
              }}
              onConfirm={confirm}
              busy={pBusy}
            />
          )}
          {s.cache.confirmedStage && <p className="jy-fine">You confirmed: {STAGE_LABEL[s.cache.confirmedStage]}.</p>}
        </aside>

        <div className="jy-jobs-main">
          {rState === "loading" && <Busy label="Finding live jobs that match your resume…" note="The first search of the day can take up to a minute." />}
          {rState === "unavailable" && <Unavailable what="Job recommendations" />}
          {rState === "error" && <ErrorNote message={rError ?? "Something went wrong."} onRetry={() => setTries((n) => n + 1)} />}
          {tailorError && <ErrorNote message={tailorError} />}
          {rState === "done" && recs && !recs.ok && <ErrorNote message={recs.error ?? "Recommendations couldn’t be built."} onRetry={() => setTries((n) => n + 1)} />}
          {rState === "done" && recs?.ok && recs.sections.length === 0 && (
            <div className="jy-empty">
              <IconBriefcase width={22} height={22} />
              <p>No live jobs match your resume today. Search all jobs, or paste a job you found yourself.</p>
              <div className="jy-actions">
                <button type="button" className="jy-btn" onClick={() => go("job")}>
                  Paste a job description
                </button>
              </div>
            </div>
          )}
          {recs?.note && <p className="jy-fine">{recs.note}</p>}
          {rState === "done" &&
            recs?.ok &&
            recs.sections.map((sec) => {
              const all = open[sec.key];
              const list = all ? sec.jobs : sec.jobs.slice(0, PER_SECTION);
              return (
                <section key={sec.key} className="jy-block" aria-labelledby={`jy-sec-${sec.key}`}>
                  <h2 id={`jy-sec-${sec.key}`} className="jy-h2">
                    {sec.title} <span className="jy-count">{sec.jobs.length}</span>
                  </h2>
                  {sec.note && <p className="jy-block-lede">{sec.note}</p>}
                  <ul className="jy-joblist">
                    {list.map((j) => (
                      <JobRow key={j.id} job={j} tailoring={tailoring === j.id} onTailor={() => tailor(j)} />
                    ))}
                  </ul>
                  {sec.jobs.length > PER_SECTION && !all && (
                    <button type="button" className="jy-btn is-quiet jy-more" onClick={() => setOpen((o) => ({ ...o, [sec.key]: true }))}>
                      Show all {sec.jobs.length}
                    </button>
                  )}
                </section>
              );
            })}
          {rState === "done" && recs && !recs.staged && recs.sections.length > 0 && (
            <p className="jy-fine">Grouped by how well your skills match. Stage-aware sections (internships first for students) arrive with the next server update.</p>
          )}
          {s.mode === "A" && s.job && (
            <button type="button" className="jy-link jy-link-tall" onClick={() => go("job")}>
              Back to {s.job.title || "your job"} <IconArrow width={15} height={15} />
            </button>
          )}
        </div>
      </div>
    </section>
  );
}
