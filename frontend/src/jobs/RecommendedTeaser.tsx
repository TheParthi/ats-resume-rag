// Compact "Recommended for you" block for the Dashboard: the top 3 Strong-fit
// jobs for the loaded resume, each linking to /jobs?tab=recommended. Uses the
// same cached request as the Jobs page (refresh=false), so it costs at most one
// call per resume. Renders nothing without a resume, on any error (including a
// backend that doesn't have /jobs/recommend yet), or when there's nothing to show.
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { useResume } from "../context/ResumeContext";
import { IconArrow } from "../components/icons";
import type { JobItem, RecommendResult } from "../jobsApi";
import { jobFreshness } from "./freshness";
import { FitBadge, PostedLine } from "./JobBits";
import { getRecommendations, peekRecommendations, textKey } from "./recommendStore";
import "../pages/jobs.css";
import "./recommend.css";

const TO = "/jobs?tab=recommended";
const SHOW = 3;

export default function RecommendedTeaser() {
  const { resume } = useResume();
  const text = resume?.text?.trim() ? resume.text : null;
  if (!text) return null;
  return <TeaserFor key={textKey(text)} text={text} />;
}

type State = { status: "loading" } | { status: "done"; data: RecommendResult } | { status: "hidden" };

function TeaserFor({ text }: { text: string }) {
  const [state, setState] = useState<State>(() => {
    const cached = peekRecommendations(text, null);
    return cached ? { status: "done", data: cached } : { status: "loading" };
  });

  useEffect(() => {
    let alive = true;
    getRecommendations(text, null, false)
      .then((data) => {
        if (alive) setState({ status: "done", data });
      })
      .catch(() => {
        if (alive) setState({ status: "hidden" });
      });
    return () => {
      alive = false;
    };
  }, [text]);

  if (state.status === "hidden") return null;

  let jobs: JobItem[] = [];
  let fallback: "Strong fit" | "Good fit" = "Strong fit";
  if (state.status === "done") {
    if (!state.data.ok) return null;
    jobs = state.data.buckets.strong.slice(0, SHOW);
    // No strong fits today → show the best good fits rather than an empty box.
    if (jobs.length === 0) {
      jobs = state.data.buckets.good.slice(0, SHOW);
      fallback = "Good fit";
    }
    if (jobs.length === 0) return null;
  }

  return (
    <section className="section jr-teaser" aria-labelledby="jr-teaser-title" aria-busy={state.status === "loading"}>
      <div className="jr-teaser-head">
        <div>
          <span className="eyebrow">From your resume · refreshed daily</span>
          <h2 id="jr-teaser-title" className="section-title">Recommended for you</h2>
        </div>
        <Link to={TO} className="jr-teaser-all">
          See all recommendations <IconArrow width={15} height={15} />
        </Link>
      </div>

      {state.status === "loading" ? (
        <>
          <p className="jb-sr" role="status">Finding jobs that fit your resume…</p>
          <ul className="jr-teaser-list" aria-hidden="true">
            {Array.from({ length: SHOW }, (_, i) => (
              <li key={i} className="jr-teaser-item jr-teaser-skel">
                <div className="jb-bone w60 h16" />
                <div className="jb-bone w35" />
              </li>
            ))}
          </ul>
        </>
      ) : (
        <ul className="jr-teaser-list">
          {jobs.map((j) => (
            <li key={j.id}>
              <Link to={TO} className="jr-teaser-item">
                <span className="jr-teaser-main">
                  <span className="jr-teaser-title">{j.title}</span>
                  <span className="jr-teaser-sub">
                    {j.company}
                    <PostedLine fresh={jobFreshness(j)} className="jr-teaser-posted" />
                  </span>
                </span>
                <FitBadge label={j.fit_label ?? fallback} />
              </Link>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
