import type { CSSProperties, ReactNode } from "react";
import type { MatchResult, Requirement, Status } from "../../api";
import { IconCheck } from "../icons";
import { IconHalf, IconQuote, IconUnknown, IconX } from "./icons";
import { band } from "./score";
import { useCountUp } from "./motion";

const STATUS: Record<Status, { label: string; Icon: (p: { width?: number; height?: number }) => ReactNode }> = {
  MATCHED: { label: "Matched", Icon: IconCheck },
  PARTIAL: { label: "Partly", Icon: IconHalf },
  UNVERIFIED: { label: "Not shown", Icon: IconUnknown },
  MISSING: { label: "Missing", Icon: IconX },
};
// Most useful first: what's missing, then partly met, then unproven, then met.
const ORDER: Record<Status, number> = { MISSING: 0, PARTIAL: 1, UNVERIFIED: 2, MATCHED: 3 };

function Pips({ met, total, label }: { met: number; total: number; label: string }) {
  return (
    <div className="az-pips-row">
      <span className="az-pips" aria-hidden="true">
        {Array.from({ length: total }, (_, i) => (
          <i key={i} className={i < met ? "on" : ""} style={{ "--i": i } as CSSProperties} />
        ))}
      </span>
      <span className="az-pips-text">
        <strong>
          {met} of {total}
        </strong>{" "}
        {label}
      </span>
    </div>
  );
}

function Req({ r }: { r: Requirement }) {
  const { label, Icon } = STATUS[r.status];
  return (
    <li className={"az-req is-" + r.status.toLowerCase()}>
      <span className="az-req-status">
        <Icon width={15} height={15} />
        {label}
      </span>
      <div className="az-req-body">
        <p className="az-req-name">{r.requirement}</p>
        {r.reason && <p className="az-req-reason">{r.reason}</p>}
        {r.evidence[0] && (
          <p className="az-req-quote">
            <IconQuote width={14} height={14} />
            <span>{r.evidence[0].text}</span>
          </p>
        )}
        {r.fix && (
          <p className="az-fix">
            <strong>Fix</strong> {r.fix}
          </p>
        )}
      </div>
    </li>
  );
}

export default function MatchReport({ match }: { match: MatchResult }) {
  const { fit_percent, counts, requirements } = match;
  const shown = useCountUp(fit_percent);
  const sorted = (list: Requirement[]) => [...list].sort((a, b) => ORDER[a.status] - ORDER[b.status]);
  const groups = [
    { key: "must", title: "Must have", items: sorted(requirements.filter((r) => r.priority === "must")) },
    { key: "nice", title: "Nice to have", items: sorted(requirements.filter((r) => r.priority === "nice")) },
    { key: "other", title: "Other requirements", items: sorted(requirements.filter((r) => !r.priority)) },
  ].filter((g) => g.items.length > 0);

  return (
    <section className="az-block az-match" aria-labelledby="az-match-title">
      <header className="az-block-head">
        <h2 id="az-match-title">Job match</h2>
        <p>Must-haves decide most of the match, and missing ones keep it low.</p>
      </header>

      {fit_percent === null ? (
        <p className="az-note">{match.note}</p>
      ) : (
        <div className="az-match-top">
          <div className="az-match-num" data-band={band(fit_percent)}>
            <span className="az-match-fig" role="img" aria-label={`${fit_percent}% job match`}>
              <span className="az-num-in" aria-hidden="true">
                <span className="az-num-ghost">{fit_percent}</span>
                <span>{shown}</span>
              </span>
              <small aria-hidden="true">%</small>
            </span>
            <span className="az-num-label">Match with this job</span>
          </div>
          <div className="az-match-tally">
            {match.must && match.must.total > 0 && <Pips met={match.must.met} total={match.must.total} label="must-haves met" />}
            {match.nice && match.nice.total > 0 && <Pips met={match.nice.met} total={match.nice.total} label="nice-to-haves met" />}
            {counts.UNVERIFIED > 0 && (
              <p className="az-tally-note">
                <IconUnknown width={15} height={15} /> {counts.UNVERIFIED} not shown in your resume
              </p>
            )}
          </div>
        </div>
      )}

      {groups.map((g) => (
        <div key={g.key} className="az-req-group">
          <h3>
            {g.title} <span>{g.items.length}</span>
          </h3>
          <ul className="az-reqs">
            {g.items.map((r, i) => (
              <Req key={i} r={r} />
            ))}
          </ul>
        </div>
      ))}

      {match.note && fit_percent !== null && <p className="az-note">{match.note}</p>}
    </section>
  );
}
