// The job workspace. Left: the job description and what it asks for, grouped. Right: your
// resume exactly as read, with the lines that prove (or partly prove) each requirement marked.
// The two sides follow each other: pick a requirement and its lines are scanned; pick a line
// and the requirements it supports are selected.
import { useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import { useResume } from "../../context/ResumeContext";
import { useMedia, prefersStill } from "../../components/studio/useMedia";
import { IconArrow, IconCheck, IconSearch } from "../../components/icons";
import { IconX } from "../../components/report/icons";
import { NotAvailable, failMessage, getMatch, type JMatch, type JRequirement, type JobInput, type ReqStatus } from "../../journeyApi";
import { Busy, ErrorNote, StatusBadge, StepHead, TONE_LABEL, ToneGlyph, cleanName, strengthText, type Tone } from "../bits";
import ResumeSheet, { type LineMark } from "../ResumeSheet";
import { useJourney } from "../state";

const MIN_JD = 80;
const ORDER: Record<ReqStatus, number> = { MISSING: 0, PARTIAL: 1, UNVERIFIED: 2, MATCHED: 3 };
const CROSS = new Set(["experience", "education", "certification", "soft", "domain"]);

type Group = { key: string; title: string; lede: string; items: JRequirement[]; showPriority: boolean };

function groupsOf(m: JMatch): Group[] {
  const sort = (l: JRequirement[]) => [...l].sort((a, b) => ORDER[a.status] - ORDER[b.status]);
  const rs = m.requirements;
  const plain = rs.filter((r) => !CROSS.has(r.category));
  return [
    { key: "must", title: "Mandatory skills", lede: "Required by the job. Required experience, education and soft skills have their own groups below.", items: sort(plain.filter((r) => r.priority === "must")), showPriority: false },
    {
      key: "nice",
      title: "Preferred skills",
      lede: "Nice to have; they lift the match but don’t decide it.",
      items: sort(plain.filter((r) => r.priority === "nice")),
      showPriority: false,
    },
    {
      key: "exp",
      title: "Experience",
      lede: "Years and kind of work asked for.",
      items: sort(rs.filter((r) => r.category === "experience")),
      showPriority: true,
    },
    {
      key: "edu",
      title: "Education & certifications",
      lede: "Degrees and certificates the job names.",
      items: sort(rs.filter((r) => r.category === "education" || r.category === "certification")),
      showPriority: true,
    },
    {
      key: "soft",
      title: "Soft skills & domain",
      lede: "How you work, and the industry you know.",
      items: sort(rs.filter((r) => r.category === "soft" || r.category === "domain")),
      showPriority: true,
    },
    {
      key: "other",
      title: "Other requirements",
      lede: "Not marked as required or preferred.",
      items: sort(plain.filter((r) => !r.priority)),
      showPriority: false,
    },
  ].filter((g) => g.items.length > 0);
}

function toneOf(r: JRequirement): Tone | null {
  if (r.strength === "transferable") return "related";
  if (r.status === "MATCHED") return r.strength === "mentioned" || r.strength === "partial" ? "listed" : "shown";
  if (r.status === "PARTIAL" || r.status === "UNVERIFIED") return "listed";
  if (r.status === "MISSING") return "related"; // evidence on a missing requirement is related, never proof
  return null;
}
const RANK: Record<Tone, number> = { shown: 3, listed: 2, related: 1 };

type Sel = { kind: "req"; key: string } | { kind: "line"; n: number } | { kind: "kw"; name: string } | null;

const linesOf = (r: JRequirement) => [...new Set(r.evidence.map((e) => e.line).filter((n): n is number => n !== null))].sort((a, b) => a - b);

export default function JobStep() {
  const { doc, setJd } = useResume();
  const { s, update, advance, go } = useJourney();
  const narrow = useMedia("(max-width: 899px)");

  const match = s.job && s.cache.match && s.cache.matchFor === s.job.text ? s.cache.match : null;
  const [title, setTitle] = useState(s.job?.title ?? "");
  const [company, setCompany] = useState(s.job?.company ?? "");
  const [location, setLocation] = useState(s.job?.location ?? "");
  const [text, setText] = useState(s.job?.text ?? "");
  const [editing, setEditing] = useState(!match);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [unavailable, setUnavailable] = useState(false);

  const [sel, setSel] = useState<Sel>(null);
  const [pulse, setPulse] = useState(0);
  const [leftPulse, setLeftPulse] = useState(0);
  const [tab, setTab] = useState<"reqs" | "resume">("reqs");
  const scrollRef = useRef<HTMLDivElement>(null);
  const listRef = useRef<HTMLDivElement>(null);
  const focusAfter = useRef(false);

  // A job picked from recommendations arrives with its text but no analysis yet: run it.
  const autoRun = useRef(!!s.job && !match && s.job.text.length >= MIN_JD);

  const byKey = useMemo(() => new Map((match?.requirements ?? []).map((r) => [r.key, r])), [match]);

  const { marks, refsByLine } = useMemo(() => {
    const marks = new Map<number, LineMark>();
    const refsByLine = new Map<number, string[]>();
    for (const r of match?.requirements ?? []) {
      const tone = toneOf(r);
      for (const e of r.evidence) {
        if (e.line === null || !tone) continue;
        const cur = marks.get(e.line);
        const span: [number, number][] = e.start !== null && e.end !== null ? [[e.start, e.end]] : [];
        if (!cur) marks.set(e.line, { tone, refs: [r.key], spans: span });
        else {
          if (RANK[tone] > RANK[cur.tone]) cur.tone = tone;
          if (!cur.refs.includes(r.key)) cur.refs.push(r.key);
          cur.spans.push(...span);
        }
        const list = refsByLine.get(e.line) ?? [];
        if (!list.includes(r.key)) refsByLine.set(e.line, [...list, r.key]);
      }
    }
    return { marks, refsByLine };
  }, [match]);

  const active = useMemo(() => {
    if (!sel) return new Set<number>();
    if (sel.kind === "line") return new Set([sel.n]);
    if (sel.kind === "kw") return new Set(match?.keywords?.find((k) => k.name === sel.name)?.lines ?? []);
    const r = byKey.get(sel.key);
    return new Set(r ? linesOf(r) : []);
  }, [sel, byKey, match]);
  const linked = useMemo(() => (sel?.kind === "line" ? new Set(refsByLine.get(sel.n) ?? []) : new Set<string>()), [sel, refsByLine]);

  // Requirement → its lines: bring the first one into view and scan it.
  useEffect(() => {
    if (!pulse) return;
    const first = [...active].sort((a, b) => a - b)[0];
    const box = scrollRef.current;
    const el = first === undefined ? box?.querySelector<HTMLElement>(".jy-missing") : box?.querySelector<HTMLElement>(`[data-line="${first}"]`);
    if (!box || !el) return;
    const behavior = prefersStill() ? "auto" : "smooth";
    if (narrow || box.scrollHeight <= box.clientHeight + 2) {
      el.scrollIntoView({ block: "center", behavior });
    } else {
      const top = el.getBoundingClientRect().top - box.getBoundingClientRect().top + box.scrollTop;
      const target = Math.max(0, Math.min(top - box.clientHeight / 3, box.scrollHeight - box.clientHeight));
      box.scrollTo({ top: target, behavior });
      // The sheet may itself be partly below the fold (e.g. at the top of the page): bring the line into the window too.
      const lineTop = box.getBoundingClientRect().top + (top - target);
      const lineBottom = lineTop + el.offsetHeight;
      if (lineTop < 80 || lineBottom > window.innerHeight - 16) window.scrollBy({ top: lineTop - window.innerHeight / 2, behavior });
    }
    if (focusAfter.current) {
      focusAfter.current = false;
      el.focus({ preventScroll: true });
    }
  }, [pulse]); // eslint-disable-line react-hooks/exhaustive-deps

  // Line → its requirements: bring the first one into view on the left.
  useEffect(() => {
    if (!leftPulse) return;
    const el = listRef.current?.querySelector<HTMLElement>(".jy-req.is-linked .jy-req-btn");
    if (!el) return;
    el.scrollIntoView({ block: "center", behavior: prefersStill() ? "auto" : "smooth" });
    if (focusAfter.current) {
      focusAfter.current = false;
      el.focus({ preventScroll: true });
    }
  }, [leftPulse]);

  function pickReq(key: string) {
    setSel({ kind: "req", key });
    if (narrow) {
      setTab("resume");
      focusAfter.current = true;
    }
    setPulse((n) => n + 1);
  }
  function pickLine(n: number) {
    setSel({ kind: "line", n });
    setPulse((p) => p + 1);
    if (narrow) {
      setTab("reqs");
      focusAfter.current = true;
    }
    setLeftPulse((p) => p + 1);
  }
  function pickKw(name: string) {
    setSel({ kind: "kw", name });
    if (narrow) setTab("resume");
    setPulse((n) => n + 1);
  }

  async function analyse(job: JobInput) {
    if (!doc) return;
    setBusy(true);
    setError(null);
    setUnavailable(false);
    setSel(null);
    try {
      const m = await getMatch(doc, job);
      setJd(job.text);
      update((p) => {
        const changed = p.job?.text !== job.text;
        return {
          ...p,
          job,
          matchAt: new Date().toISOString(),
          optimizationId: changed ? null : p.optimizationId,
          accepted: changed ? null : p.accepted,
          versions: changed ? { ...p.versions, optimized: null } : p.versions,
          cache: {
            ...p.cache,
            match: m,
            matchFor: job.text,
            ...(changed ? { optimization: null, decisions: {}, answers: [], recheck: null, letter: null } : {}),
          },
        };
      });
      setEditing(false);
    } catch (e) {
      if (e instanceof NotAvailable) setUnavailable(true);
      else setError(failMessage(e));
    } finally {
      setBusy(false);
    }
  }

  useEffect(() => {
    if (autoRun.current && s.job) {
      autoRun.current = false;
      analyse(s.job);
    }
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    const t = text.trim();
    if (t.length < MIN_JD) return;
    const same = s.job?.text === t;
    analyse({ text: t, title: title.trim(), company: company.trim(), location: location.trim(), source: same ? s.job?.source : "pasted" });
  }

  if (!doc) return null;
  const groups = match ? groupsOf(match) : [];
  const missing = match ? match.requirements.filter((r) => linesOf(r).length === 0) : [];
  const short = text.trim().length < MIN_JD;
  const selReq = sel?.kind === "req" ? byKey.get(sel.key) : null;

  const form = (
    <form className="jy-jd-form" onSubmit={onSubmit} aria-describedby="jy-jd-hint">
      <div className="jy-fields">
        <label className="jy-field">
          <span>Job title</span>
          <input value={title} onChange={(e) => setTitle(e.target.value)} maxLength={200} placeholder="e.g. Junior Data Analyst" />
        </label>
        <label className="jy-field">
          <span>
            Company <em>optional</em>
          </span>
          <input value={company} onChange={(e) => setCompany(e.target.value)} maxLength={200} />
        </label>
        <label className="jy-field">
          <span>
            Location <em>optional</em>
          </span>
          <input value={location} onChange={(e) => setLocation(e.target.value)} maxLength={200} />
        </label>
      </div>
      <label className="jy-field is-jd">
        <span>Job description</span>
        <textarea
          value={text}
          onChange={(e) => setText(e.target.value)}
          rows={12}
          maxLength={40000}
          placeholder="Paste the whole job post: responsibilities, requirements and nice-to-haves."
        />
      </label>
      <p id="jy-jd-hint" className="jy-fine">
        {short
          ? `Paste the full description to analyse it (${text.trim().length} of at least ${MIN_JD} characters).`
          : `${text.trim().length.toLocaleString()} characters.`}
      </p>
      <div className="jy-form-row">
        <button type="submit" className="jy-btn is-primary" disabled={busy || short}>
          {busy ? "Analysing…" : "Analyse job description"}
        </button>
        {match && (
          <button type="button" className="jy-btn is-quiet" onClick={() => setEditing(false)}>
            Cancel
          </button>
        )}
      </div>
    </form>
  );

  const caption = (() => {
    if (!match) return <p>Analyse a job description to mark the lines that prove each requirement.</p>;
    if (!sel) return <p>Select a requirement to see its evidence, or a marked line to see what it proves.</p>;
    if (sel.kind === "line") {
      const refs = refsByLine.get(sel.n) ?? [];
      return (
        <div>
          <p>
            <strong>Line {sel.n}</strong> is evidence for:
          </p>
          <ul className="jy-cap-refs">
            {refs.map((k) => (
              <li key={k}>
                <button type="button" className="jy-chip" onClick={() => pickReq(k)}>
                  {cleanName(byKey.get(k)?.requirement ?? "")}
                </button>
              </li>
            ))}
          </ul>
        </div>
      );
    }
    if (sel.kind === "kw") {
      const k = match.keywords?.find((x) => x.name === sel.name);
      return (
        <p>
          <strong>{sel.name}</strong>{" "}
          {k?.found && k.lines.length
            ? `appears on line${k.lines.length > 1 ? "s" : ""} ${k.lines.join(", ")}. Whole lines are marked.`
            : "is not in your resume."}
        </p>
      );
    }
    if (!selReq) return null;
    const ls = linesOf(selReq);
    const exact = selReq.evidence.some((e) => e.start !== null && e.end !== null);
    const byText = selReq.evidence.some((e) => e.located === "text");
    const unplaced = selReq.evidence.filter((e) => e.line === null);
    return (
      <div>
        <p>
          <strong>{selReq.requirement}</strong>{" "}
          {ls.length
            ? `on line${ls.length > 1 ? "s" : ""} ${ls.join(", ")}. ${exact ? "The matched words are underlined." : "Matched by line, not exact words."}`
            : "Not found in your resume."}
        </p>
        {byText && <p className="jy-fine">The server quoted this text without a line number; it is the only line that reads exactly that.</p>}
        {selReq.status === "MISSING" && ls.length > 0 && <p className="jy-fine">These lines are related, not proof: the requirement itself is missing.</p>}
        {unplaced.length > 0 && <p className="jy-fine">Also quoted, but not one whole line of your resume: “{unplaced[0].text}”.</p>}
      </div>
    );
  })();

  return (
    <section aria-labelledby="jy-jd-title">
      <StepHead
        id="jy-jd-title"
        title={match && s.job?.title ? s.job.title : "Job description"}
        lede={
          match && s.job ? (
            <>
              {[s.job.company, s.job.location].filter(Boolean).join(", ") || "Your pasted job"}.{" "}
              <button type="button" className="jy-link" onClick={() => setEditing(true)}>
                Edit the job
              </button>
            </>
          ) : (
            "Paste the job you want. We’ll show which of its requirements your resume proves, and on which line."
          )
        }
      />

      {match && match.requirements.length === 0 && (
        <div className="jy-note is-pending" role="status">
          <div>
            <p className="jy-note-title">We couldn’t find any requirements in this listing.</p>
            <p className="jy-note-body">
              {(s.job?.text.length ?? 0) < 600
                ? "We only have a short summary of this job. Paste the full description from the original posting and we’ll check it again."
                : "Check that you pasted the whole description, including the skills and experience sections."}
            </p>
            <div className="jy-actions">
              <button type="button" className="jy-btn" onClick={() => setEditing(true)}>
                Paste the full description
              </button>
            </div>
          </div>
        </div>
      )}
      {match && match.requirements.length > 0 && <Tally match={match} />}

      <div className={"jy-work" + (narrow ? " is-tabs" : "")}>
        {narrow && match && (
          <div className="jy-tabs" role="tablist" aria-label="Workspace">
            <button type="button" role="tab" id="jy-tab-reqs" aria-controls="jy-pane-reqs" aria-selected={tab === "reqs"} onClick={() => setTab("reqs")}>
              Requirements
            </button>
            <button
              type="button"
              role="tab"
              id="jy-tab-resume"
              aria-controls="jy-pane-resume"
              aria-selected={tab === "resume"}
              onClick={() => setTab("resume")}
            >
              My resume
            </button>
          </div>
        )}

        <div
          className="jy-left"
          ref={listRef}
          id="jy-pane-reqs"
          {...(narrow && match ? { role: "tabpanel", "aria-labelledby": "jy-tab-reqs", hidden: tab !== "reqs" } : {})}
        >
          {(editing || !match) && form}
          {busy && <Busy label="Reading the job and checking each requirement against your resume…" />}
          {unavailable && <ErrorNote message="Job matching isn’t available on the server right now." />}
          {error && <ErrorNote message={error} onRetry={() => s.job && analyse(s.job)} />}

          {match && match.requirements.length === 0 && (
            <p className="jy-clean">{match.note ?? "We couldn’t find clear requirements in this description. Try pasting the full post."}</p>
          )}

          {groups.map((g) => (
            <section key={g.key} className="jy-group" aria-labelledby={`jy-g-${g.key}`}>
              <h2 id={`jy-g-${g.key}`} className="jy-h2">
                {g.title} <span className="jy-count">{g.items.length}</span>
              </h2>
              <p className="jy-block-lede">{g.lede}</p>
              <ul className="jy-reqs">
                {g.items.map((r) => (
                  <ReqRow
                    key={r.key}
                    r={r}
                    showPriority={g.showPriority}
                    selected={sel?.kind === "req" && sel.key === r.key}
                    linked={linked.has(r.key)}
                    onPick={() => pickReq(r.key)}
                  />
                ))}
              </ul>
            </section>
          ))}

          {match && (
            <section className="jy-group" aria-labelledby="jy-g-kw">
              <h2 id="jy-g-kw" className="jy-h2">
                Technical keywords {match.keywords && <span className="jy-count">{match.keywords.length}</span>}
              </h2>
              {match.keywords ? (
                match.keywords.length ? (
                  <>
                    <p className="jy-block-lede">Terms from the job, found or not found word-for-word in your resume.</p>
                    <ul className="jy-kws">
                      {match.keywords.map((k) => (
                        <li key={k.name}>
                          <button
                            type="button"
                            className={"jy-kw" + (k.found ? " is-found" : " is-absent") + (sel?.kind === "kw" && sel.name === k.name ? " is-on" : "")}
                            aria-pressed={sel?.kind === "kw" && sel.name === k.name}
                            onClick={() => pickKw(k.name)}
                          >
                            {k.found ? <IconCheck width={13} height={13} /> : <IconX width={13} height={13} />}
                            {k.name}
                            <span className="az-sr">{k.found ? ", found" : ", not found"}</span>
                          </button>
                        </li>
                      ))}
                    </ul>
                  </>
                ) : (
                  <p className="jy-block-lede">No technical terms found in this description.</p>
                )
              ) : (
                <p className="jy-block-lede">A separate keyword list isn’t available on this server version yet; skills are checked in the groups above.</p>
              )}
            </section>
          )}
        </div>

        <div
          className="jy-right"
          id="jy-pane-resume"
          {...(narrow && match ? { role: "tabpanel", "aria-labelledby": "jy-tab-resume", hidden: tab !== "resume" } : {})}
        >
          <div className="jy-panel">
            <div className="jy-panel-head">
              <p className="jy-panel-title">Your resume, as read</p>
              {match && (
                <ul className="jy-legend" aria-label="Highlight key">
                  {(["shown", "listed", "related"] as Tone[]).map((t) => (
                    <li key={t} className={"is-" + t}>
                      <span className="jy-legend-sw" aria-hidden="true">
                        <ToneGlyph tone={t} />
                      </span>
                      {TONE_LABEL[t]}
                    </li>
                  ))}
                </ul>
              )}
            </div>
            <div className="jy-caption" aria-live="polite">
              {caption}
            </div>
            <div className="jy-panel-scroll" ref={scrollRef}>
              <ResumeSheet
                doc={doc}
                marks={marks}
                active={active}
                pulse={pulse}
                onLine={match ? pickLine : undefined}
                describe={(n) => `evidence for ${(refsByLine.get(n) ?? []).map((k) => byKey.get(k)?.requirement).join(", ")}`}
              />
              {match && missing.length > 0 && (
                <section className="jy-missing" aria-labelledby="jy-missing-t" tabIndex={-1}>
                  <h3 id="jy-missing-t">Not found in your resume</h3>
                  <p>These have no line to point to. They are never highlighted; the fix for each is with the requirement.</p>
                  <ul>
                    {missing.map((r) => (
                      <li key={r.key}>
                        <button
                          type="button"
                          className={"jy-missing-item" + (sel?.kind === "req" && sel.key === r.key ? " is-on" : "")}
                          onClick={() => {
                            setSel({ kind: "req", key: r.key });
                            if (narrow) setTab("reqs");
                            setLeftPulse((p) => p + 1);
                          }}
                        >
                          <StatusBadge status={r.status} />
                          <span>{cleanName(r.requirement)}</span>
                        </button>
                      </li>
                    ))}
                  </ul>
                </section>
              )}
            </div>
          </div>
        </div>
      </div>

      {match && !editing && (
        <section className="jy-decide" aria-labelledby="jy-decide-t">
          <h2 id="jy-decide-t">Would you like us to optimise your resume for this job?</h2>
          <p>
            We reword what your resume already says so it reads in this job’s language. Nothing is invented: anything the job asks for that your resume doesn’t
            show becomes a question for you, never new text. You approve every change.
          </p>
          <div className="jy-actions">
            <button type="button" className="jy-btn is-primary" onClick={() => advance("job", "optimize")}>
              Yes, optimise it <IconArrow width={17} height={17} />
            </button>
            <button
              type="button"
              className="jy-btn"
              onClick={() => {
                update((p) => ({ ...p, accepted: null, versions: { ...p.versions, optimized: null } }));
                advance("job", "template");
              }}
            >
              No, continue with my original
            </button>
          </div>
        </section>
      )}

      {!match && (
        <p className="jy-aside-link">
          No job in mind yet?{" "}
          <button
            type="button"
            className="jy-link"
            onClick={() => {
              update((p) => ({ ...p, mode: "B" }));
              go("jobs");
            }}
          >
            <IconSearch width={15} height={15} /> Find jobs that match your profile
          </button>
        </p>
      )}
    </section>
  );
}

function ReqRow({
  r,
  showPriority,
  selected,
  linked,
  onPick,
}: {
  r: JRequirement;
  showPriority: boolean;
  selected: boolean;
  linked: boolean;
  onPick: () => void;
}) {
  const ls = linesOf(r);
  const context = r.evidence.find((e) => e.context)?.context ?? null;
  const strength = strengthText(r.strength, context);
  const sure = r.confidence === null ? null : r.confidence >= 0.75 ? "We’re fairly sure" : r.confidence >= 0.5 ? "We’re not certain" : "A rough guess";
  return (
    <li className={"jy-req" + (selected ? " is-sel" : "") + (linked ? " is-linked" : "")}>
      <button type="button" className="jy-req-btn" aria-pressed={selected} onClick={onPick}>
        <span className="jy-req-top">
          <StatusBadge status={r.status} />
          {showPriority && r.priority && <span className="jy-prio">{r.priority === "must" ? "Mandatory" : "Preferred"}</span>}
        </span>
        <span className="jy-req-name">{cleanName(r.requirement)}</span>
        <span className={ls.length ? "jy-req-where" : "jy-req-where is-none"}>
          {ls.length ? `Line${ls.length > 1 ? "s" : ""} ${ls.join(", ")}` : "Not found in your resume"}
        </span>
        {(strength || sure) && (
          <span className="jy-req-meta">
            {strength}
            {strength && sure ? ". " : ""}
            {sure}
            {sure ? "." : ""}
          </span>
        )}
      </button>
      {(r.reason || (r.fix && r.status !== "MATCHED")) && (
        <div className="jy-req-body">
          {r.reason && <p>{r.reason}</p>}
          {r.fix && r.status !== "MATCHED" && (
            <p className="jy-req-fix">
              <strong>Fix</strong> {r.fix}
            </p>
          )}
        </div>
      )}
    </li>
  );
}

function Tally({ match }: { match: JMatch }) {
  const c = match.counts;
  const total = c.MATCHED + c.PARTIAL + c.UNVERIFIED + c.MISSING;
  const parts = [
    [c.MATCHED, "matched"],
    [c.PARTIAL, "partly matched"],
    [c.UNVERIFIED, "unverified"],
    [c.MISSING, "missing"],
  ] as const;
  return (
    <div className="jy-tally-wrap">
      <dl className="jy-tally" aria-label="Match summary">
        <div className="is-fit">
          <dt>Fit score</dt>
          <dd>{match.fit === null ? "–" : `${match.fit}%`}</dd>
        </div>
        <div>
          <dt>Mandatory met</dt>
          <dd>{match.must ? `${match.must.met} of ${match.must.total}` : "–"}</dd>
        </div>
        <div>
          <dt>Preferred met</dt>
          <dd>{match.nice ? `${match.nice.met} of ${match.nice.total}` : "–"}</dd>
        </div>
        <div className="is-all">
          <dt>All {total} requirements</dt>
          <dd>
            {parts.map(([n, w], i) => (
              <span key={w}>
                <strong>{n}</strong> {w}
                {i < parts.length - 1 ? ", " : ""}
              </span>
            ))}
          </dd>
        </div>
      </dl>
      <details className="jy-method">
        <summary>How the fit score is worked out</summary>
        <p>{match.method ?? "Rules-based; mandatory requirements weigh most."}</p>
      </details>
    </div>
  );
}
