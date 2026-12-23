// Recruiter contacts (C3): published business contacts for a company (from Landed's contact sources), stored, ranked for you and the job.
// Rules the page keeps: a search happens only when you press the button, and its cost is shown first;
// nothing here sends an email or drafts one; every reason shown comes from the stored contact or your application.
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { PageHeader } from "../components/common";
import Pager from "../components/Pager";
import { usePaged } from "../components/usePaged";
import { call } from "../auth/http";
import { date } from "../auth/format";
import { useResume } from "../context/ResumeContext";
import { getProfile } from "../journeyApi";
import DraftEmail from "../contacts/DraftEmail";
import "./responses.css";
import "./referral-tracker.css";
import "./recruiter-contacts.css";

type Category = "recruiting" | "hiring" | "engineering";
type Group = "Recruiting" | "Hiring" | "Referral" | "Other";
type Reason = { points: number; text: string; evidence: string };
type Contact = {
  id: number;
  name: string | null;
  title: string | null;
  department: string | null;
  seniority: string | null;
  category: string | null;
  email: string;
  email_status: "published" | "provider_found" | "verified" | "unverified" | "invalid";
  verification_status: string | null;
  confidence: number | null;
  email_type: string | null;
  linkedin_url: string | null;
  source: string;
  source_urls: string[];
  company_domain: string;
  company_name: string | null;
  country?: string | null;
  city?: string | null;
  first_discovered_at: number;
  last_checked_at: number;
  saved: boolean;
  note: string;
  role_label: string;
  group: Group;
  score: number;
  reasons: Reason[];
  cautions: string[];
  job_link: boolean;
};
// Where contacts are based. Sent to the search as a plain country name.
const COUNTRIES = ["India", "United States", "United Kingdom", "Canada", "Germany", "Singapore", "United Arab Emirates", "Australia"];
const NO_PLACE = "__none";

type Ranked = {
  domain: string | null;
  candidate: { bucket: string; stage: string; target_title: string | null; target_field: string | null };
  missing: string[];
  contacts: Contact[];
  message: string | null;
};
type Summary = { total: number; saved: number; recruiting: number; hiring: number; referral: number; verified: number; unverified: number; companies: number };
type Company = { domain: string; name: string | null; contacts: number };
type Providers = { hunter: { configured: boolean; enabled: boolean; cap: number; reserve: number; credits_this_month: number } };
type Preview = {
  domain: string;
  cached: boolean;
  cached_at: number | null;
  credits_needed: number;
  credits_used: number;
  cap: number;
  reserve: number;
  credits_left_estimate: number;
  note: string;
};
type Lookup = { domain: string; company: string | null; cached: boolean; checked_at: number; credits_charged: number; found: number; linked_to_application: number; message: string | null };
type Resolved = { domain: string | null; reason?: string | null; candidates?: string[]; evidence?: string; source?: string };
type AppHit = { key: string; company: string | null; job_title: string | null };
type ProfileHint = { stage?: string; experience_months?: number; skills?: string[] };

const PER_PAGE = 10;
const CATS: [Category, string][] = [
  ["recruiting", "Recruiters and HR"],
  ["hiring", "Hiring and engineering managers"],
  ["engineering", "Senior engineers (referrals)"],
];
const GROUPS: [Group | "", string][] = [
  ["", "All roles"],
  ["Recruiting", "Recruiters and HR"],
  ["Hiring", "Hiring managers"],
  ["Referral", "Engineers (referral)"],
  ["Other", "Other"],
];
const STATUS_LABEL: Record<Contact["email_status"], string> = {
  verified: "Verified email",
  provider_found: "Not verified",
  published: "Published, not verified",
  unverified: "Not verified",
  invalid: "Invalid email",
};
const STATUS_TONE: Record<Contact["email_status"], string> = { verified: "good", provider_found: "warn", published: "warn", unverified: "warn", invalid: "bad" };
const day = (ts: number | null | undefined) => (ts ? date(new Date(ts * 1000).toISOString()) : "—");
const looksLikeDomain = (s: string) => /^[a-z0-9.-]+\.[a-z]{2,24}$/i.test(s.trim().replace(/^https?:\/\//, "").replace(/\/.*$/, "").replace(/^www\./, ""));

export default function RecruiterContacts() {
  const [params, setParams] = useSearchParams();
  const appKey = params.get("app");
  const { doc } = useResume();

  const [access, setAccess] = useState<"checking" | "ok" | "denied" | "error">("checking");
  const [accessMsg, setAccessMsg] = useState("");
  const [prov, setProv] = useState<Providers | null>(null);
  const [summary, setSummary] = useState<Summary | null>(null);
  const [companies, setCompanies] = useState<Company[]>([]);
  const [profile, setProfile] = useState<ProfileHint | null>(null);
  const [version, setVersion] = useState(0);

  // which contacts the list shows: one company (domain), one application, or everything
  const [scopeDomain, setScopeDomain] = useState<string | null>(params.get("domain"));
  const [app, setApp] = useState<AppHit | null>(appKey ? { key: appKey, company: params.get("company"), job_title: params.get("title") } : null);
  const [appDomainSource, setAppDomainSource] = useState<string | null>(null);
  const [resolved, setResolved] = useState<Resolved | null>(null);

  const [ranked, setRanked] = useState<Ranked | null>(null);
  const [rankErr, setRankErr] = useState<string | null>(null);

  // finder
  const [company, setCompany] = useState(params.get("company") ?? "");
  const [domain, setDomain] = useState(params.get("domain") ?? "");
  const [category, setCategory] = useState<Category>("recruiting");
  const [country, setCountry] = useState("India");
  const [refresh, setRefresh] = useState(false);
  const [appHits, setApps] = useState<AppHit[]>([]);
  const [previewState, setPreviewState] = useState<{ key: string; data?: Preview; err?: string } | null>(null);
  const [confirmKey, setConfirmKey] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<{ tone: "good" | "bad"; text: string } | null>(null);

  // list filters
  const [text, setText] = useState("");
  const [coFilter, setCoFilter] = useState("");
  const [group, setGroup] = useState<Group | "">("");
  const [status, setStatus] = useState("");
  const [savedOnly, setSavedOnly] = useState(false);
  const [place, setPlace] = useState("");
  const [sort, setSort] = useState<"score" | "name" | "checked">("score");
  const [open, setOpen] = useState<number | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [drafting, setDrafting] = useState<Contact | null>(null);
  const top = useRef<HTMLElement | null>(null);

  // 1. access + counters (free endpoints, no provider call)
  useEffect(() => {
    let live = true;
    call<Providers>("/me/contacts/providers").then((r) => {
      if (!live) return;
      if (r.ok) {
        setProv(r.data);
        setAccess("ok");
      } else {
        setAccess(r.status === 401 || r.status === 403 || r.status === 404 ? "denied" : "error");
        setAccessMsg(r.status === 401 ? "Sign in with Google to use recruiter contacts." : r.detail);
      }
    });
    return () => {
      live = false;
    };
  }, []);

  useEffect(() => {
    if (access !== "ok") return;
    call<Summary>("/me/contacts/summary").then((r) => r.ok && setSummary(r.data));
    call<{ companies: Company[] }>("/me/contacts/companies").then((r) => r.ok && setCompanies(r.data.companies));
  }, [access, version]);

  // 2. who you are, from the resume in this browser (never sent anywhere but Landed's own profile check)
  useEffect(() => {
    if (!doc) return;
    let live = true;
    const skills = doc.skills.map((s) => s.name).slice(0, 100);
    getProfile(doc)
      .then((p) => live && setProfile({ stage: p.stage, experience_months: p.experience_months, skills }))
      .catch(() => live && setProfile({ skills }));
    return () => {
      live = false;
    };
  }, [doc]);

  // 3. arriving from an application: work out the employer's domain from that application's own emails
  useEffect(() => {
    if (access !== "ok" || !appKey) return;
    let live = true;
    call<Resolved>("/me/contacts/resolve", { method: "POST", body: { app_key: appKey } }).then((r) => {
      if (!live) return;
      if (!r.ok) {
        setResolved({ domain: null, reason: r.detail });
        return;
      }
      setResolved(r.data);
      if (r.data.domain) {
        setDomain(r.data.domain);
        setScopeDomain(r.data.domain);
        setAppDomainSource(r.data.domain);
      }
    });
    return () => {
      live = false;
    };
  }, [access, appKey]);

  // 4. the ranked list (stored contacts only)
  const waitingForDomain = !!app && !scopeDomain;
  useEffect(() => {
    if (access !== "ok" || waitingForDomain) return;
    let live = true;
    const body: Record<string, unknown> = {};
    if (scopeDomain) body.domain = scopeDomain;
    if (app && scopeDomain) body.app_key = app.key;
    if (profile) body.profile = profile;
    call<Ranked>("/me/contacts/ranked", { method: "POST", body }).then((r) => {
      if (!live) return;
      if (r.ok) {
        setRanked(r.data);
        setRankErr(null);
      } else setRankErr(r.detail);
    });
    return () => {
      live = false;
    };
  }, [access, scopeDomain, app, profile, version, waitingForDomain]);

  // 5. company search: your saved companies, plus your applications (both already stored; no provider call)
  useEffect(() => {
    if (access !== "ok") return;
    const q = company.trim();
    if (q.length < 2 || app) return;
    let live = true;
    const t = window.setTimeout(() => {
      call<{ items: AppHit[] }>(`/me/inbox/applications?limit=6&offset=0&days=365&q=${encodeURIComponent(q)}`).then((r) => {
        if (live) setApps(r.ok ? r.data.items.filter((a) => a.company) : []);
      });
    }, 300);
    return () => {
      live = false;
      window.clearTimeout(t);
    };
  }, [company, access, app]);

  // 6. the cost of the search the button would run (reads Landed's own ledger and cache only)
  const cleanDomain = domain.trim();
  const useAppForLookup = !!app && !!appDomainSource && cleanDomain === appDomainSource;
  // a preview or a confirmation only counts for the exact search it was made for
  const searchKey = `${cleanDomain}|${category}|${refresh}|${version}`;
  const preview = previewState?.key === searchKey ? (previewState.data ?? null) : null;
  const previewErr = previewState?.key === searchKey ? (previewState.err ?? null) : null;
  const confirming = confirmKey === searchKey;
  const setConfirming = (on: boolean) => setConfirmKey(on ? searchKey : null);
  useEffect(() => {
    if (access !== "ok" || !looksLikeDomain(cleanDomain)) return;
    let live = true;
    const key = `${cleanDomain}|${category}|${refresh}|${version}`;
    const t = window.setTimeout(() => {
      call<Preview>("/me/contacts/preview", { method: "POST", body: { domain: cleanDomain, category, refresh } }).then((r) => {
        if (!live) return;
        setPreviewState(r.ok ? { key, data: r.data } : { key, err: r.detail });
      });
    }, 250);
    return () => {
      live = false;
      window.clearTimeout(t);
    };
  }, [cleanDomain, category, refresh, access, version]);

  const runLookup = useCallback(async () => {
    setBusy(true);
    setResult(null);
    const body: Record<string, unknown> = { category, refresh };
    if (country) body.country = country;
    if (useAppForLookup && app) body.app_key = app.key;
    else body.domain = cleanDomain;
    if (company.trim() && !useAppForLookup) body.company = company.trim().slice(0, 200);
    const r = await call<Lookup>("/me/contacts/lookup", { method: "POST", body });
    setBusy(false);
    setConfirmKey(null);
    if (!r.ok) {
      setResult({ tone: "bad", text: r.detail });
      return;
    }
    const d = r.data;
    const where = d.cached ? `From Landed's saved results (checked ${day(d.checked_at)}), 0 credits used.` : `Searched just now, ${d.credits_charged} credit${d.credits_charged === 1 ? "" : "s"} used.`;
    setResult({
      tone: "good",
      text:
        `${where} ${d.found ? `${d.found} contact${d.found === 1 ? "" : "s"} at ${d.domain}.` : d.message ?? "No contacts found."}` +
        (d.linked_to_application ? ` ${d.linked_to_application} appear in this application's own emails.` : ""),
    });
    setRefresh(false);
    setScopeDomain(d.domain);
    setVersion((v) => v + 1);
  }, [app, category, cleanDomain, company, country, refresh, useAppForLookup]);

  async function toggleSave(c: Contact) {
    const r = await call(`/me/contacts/${c.id}/save`, { method: "POST", body: { saved: !c.saved } });
    setNote(r.ok ? (c.saved ? `Removed ${c.name ?? c.email} from your shortlist. The contact itself is kept.` : `Added ${c.name ?? c.email} to your shortlist.`) : r.detail);
    if (r.ok) setVersion((v) => v + 1);
  }

  async function copy(email: string) {
    try {
      await navigator.clipboard.writeText(email);
      setNote(`Copied ${email}.`);
    } catch {
      setNote("Your browser blocked copying. Select the address and copy it yourself.");
    }
  }

  function pickCompany(c: Company) {
    setCompany(c.name ?? c.domain);
    setDomain(c.domain);
    setScopeDomain(c.domain);
    setResult(null);
  }

  function pickApp(a: AppHit) {
    setParams({ app: a.key, ...(a.company ? { company: a.company } : {}), ...(a.job_title ? { title: a.job_title } : {}) });
    setApp(a);
    setCompany(a.company ?? "");
    setDomain("");
    setScopeDomain(null);
    setAppDomainSource(null);
    setResolved(null);
    setResult(null);
  }

  function clearScope() {
    setParams({});
    setApp(null);
    setScopeDomain(null);
    setAppDomainSource(null);
    setResolved(null);
    setCompany("");
    setDomain("");
    setResult(null);
  }

  function confirmDomain(d: string) {
    setDomain(d);
    setScopeDomain(d);
    setResolved((r) => (r ? { ...r, domain: d, source: "picked" } : r));
  }

  // filtering, sorting and paging happen on the stored list
  const list = useMemo(() => {
    const q = text.trim().toLowerCase();
    const rows = (ranked?.contacts ?? []).filter(
      (c) =>
        (!q || [c.name, c.title, c.email, c.company_name, c.company_domain].some((v) => v?.toLowerCase().includes(q))) &&
        (!coFilter || c.company_domain === coFilter) &&
        (!group || c.group === group) &&
        (!status || (status === "unverified" ? c.email_status !== "verified" && c.email_status !== "invalid" : c.email_status === status)) &&
        (!savedOnly || c.saved) &&
        (!place || (place === NO_PLACE ? !c.country : (c.country ?? "").toLowerCase() === place.toLowerCase())),
    );
    if (sort === "name") rows.sort((a, b) => (a.name ?? a.email).localeCompare(b.name ?? b.email));
    else if (sort === "checked") rows.sort((a, b) => b.last_checked_at - a.last_checked_at);
    return rows;
  }, [ranked, text, coFilter, group, status, savedOnly, sort, place]);
  const places = useMemo(
    () => [...new Set((ranked?.contacts ?? []).map((c) => c.country).filter((v): v is string => !!v))].sort(),
    [ranked],
  );
  const filterKey = [text, coFilter, group, status, savedOnly, sort, place, scopeDomain, app?.key].join("|");
  const paged = usePaged(list, PER_PAGE, filterKey);
  const filtersOn = !!(text || coFilter || group || status || savedOnly || place);

  if (access === "checking") return <div className="rs-page"><div className="rs-skel" role="status" aria-label="Loading recruiter contacts" /></div>;
  if (access !== "ok")
    return (
      <div className="rs-page rc-page">
        <PageHeader title="Recruiter contacts" />
        <p className={access === "error" ? "rs-error" : "rs-small"} role={access === "error" ? "alert" : "status"}>
          {accessMsg || "Recruiter contacts aren't available for this account."}
        </p>
      </div>
    );

  const hunter = prov?.hunter;
  const apps = company.trim().length >= 2 && !app ? appHits : [];
  const lookupBlocked = !hunter?.configured ? "Contact search isn't set up yet." : !hunter.enabled ? "Contact search is switched off right now." : null;
  const scopeName = app ? app.company ?? "this application" : scopeDomain ? companies.find((c) => c.domain === scopeDomain)?.name ?? scopeDomain : null;
  const companyMatches = company.trim().length >= 1 && !app
    ? companies.filter((c) => `${c.name ?? ""} ${c.domain}`.toLowerCase().includes(company.trim().toLowerCase())).slice(0, 6)
    : [];
  const stale = ranked && ranked.contacts.length > 0 && preview && !preview.cached;

  return (
    <div className="rs-page rt-page rc-page">
      <PageHeader
        title="Recruiter contacts"
        subtitle="Business contacts from public web pages and business-contact databases, ranked for your resume and the job. Searches run only when you press the button, and Landed never emails anyone from here."
      />

      {summary && (
        <section className="rt-stats rc-stats" aria-label="Contact summary">
          {(
            [
              [summary.total, "Contacts saved"],
              [summary.recruiting, "Recruiters and HR"],
              [summary.hiring, "Hiring managers"],
              [summary.referral, "Engineers (referral)"],
              [summary.verified, "Verified emails"],
              [summary.unverified, "Not verified"],
            ] as [number, string][]
          ).map(([n, label]) => (
            <div className="rt-stat" key={label}>
              <strong>{n}</strong>
              <span>{label}</span>
            </div>
          ))}
        </section>
      )}

      <section className="rc-finder" aria-labelledby="rc-find-title">
        <h2 id="rc-find-title">Find contacts at a company</h2>
        {app && (
          <p className="rc-scope">
            For your application: <strong>{app.company ?? "Company not identified"}</strong>
            {app.job_title ? ` · ${app.job_title}` : ""}
            <button type="button" className="rs-link" onClick={clearScope}>
              Search another company
            </button>
          </p>
        )}

        {!app && (
          <div className="rc-field">
            <label htmlFor="rc-company">Company name</label>
            <input
              id="rc-company"
              type="search"
              value={company}
              onChange={(e) => {
                const v = e.target.value;
                // A website pasted into the name box: move it to the domain box and keep just the name.
                const host = v.trim().replace(/^[a-z]+:\/\//i, "").replace(/^www\./i, "").split(/[/?#]/)[0];
                if (/^(https?:\/\/|www\.)/i.test(v.trim()) && looksLikeDomain(host)) {
                  setDomain(host.toLowerCase());
                  setCompany(host.split(".")[0].replace(/^./, (ch) => ch.toUpperCase()));
                } else setCompany(v);
              }}
              placeholder="e.g. Freshworks"
              autoComplete="off"
              maxLength={120}
            />
            {(companyMatches.length > 0 || apps.length > 0) && (
              <div className="rc-suggest" aria-label="Matching companies">
                {companyMatches.map((c) => (
                  <button key={c.domain} type="button" className="rs-chip" onClick={() => pickCompany(c)}>
                    {c.name ?? c.domain} <span>{c.contacts} saved</span>
                  </button>
                ))}
                {apps.map((a) => (
                  <button key={a.key} type="button" className="rs-chip rs-chip-review" onClick={() => pickApp(a)}>
                    {a.company} <span>{a.job_title ? `application · ${a.job_title}` : "application"}</span>
                  </button>
                ))}
              </div>
            )}
          </div>
        )}

        {app && resolved && !resolved.domain && (
          <div className="rc-resolve" role="status">
            <p>{resolved.reason ?? "Landed couldn't tell this employer's domain from your emails."}</p>
            {!!resolved.candidates?.length && (
              <div className="rc-suggest" aria-label="Domains seen in this application's emails">
                {resolved.candidates.map((d) => (
                  <button key={d} type="button" className="rs-chip" onClick={() => confirmDomain(d)}>
                    {d}
                  </button>
                ))}
              </div>
            )}
          </div>
        )}
        {app && !resolved && <p className="rs-small" role="status">Reading this application's emails for the company's domain…</p>}

        <div className="rc-grid">
          <div className="rc-field">
            <label htmlFor="rc-domain">Company website (domain)</label>
            <input
              id="rc-domain"
              type="text"
              inputMode="url"
              value={domain}
              onChange={(e) => setDomain(e.target.value)}
              onBlur={() => {
                if (app && looksLikeDomain(cleanDomain) && cleanDomain !== scopeDomain) setScopeDomain(cleanDomain);
              }}
              placeholder="e.g. freshworks.com"
              autoComplete="off"
              spellCheck={false}
              maxLength={120}
              aria-describedby="rc-domain-help"
            />
            <span id="rc-domain-help" className="rs-small">
              {useAppForLookup && resolved?.evidence
                ? `From this application: ${resolved.evidence} Change it if it's wrong.`
                : "Check it's the employer's own site, not a job board or hiring system."}
            </span>
          </div>
          <fieldset className="rc-field rc-cats">
            <legend>Who to look for</legend>
            <div className="rs-chips">
              {CATS.map(([k, label]) => (
                <button key={k} type="button" className={"rs-chip" + (category === k ? " on" : "")} aria-pressed={category === k} onClick={() => setCategory(k)}>
                  {label}
                </button>
              ))}
            </div>
          </fieldset>
          <div className="rc-field">
            <label htmlFor="rc-country">Based in</label>
            <select id="rc-country" value={country} onChange={(e) => setCountry(e.target.value)}>
              {COUNTRIES.map((c) => (
                <option key={c} value={c}>
                  {c}
                </option>
              ))}
              <option value="">Any country</option>
            </select>
          </div>
        </div>

        <div className="rc-cost" aria-live="polite">
          {lookupBlocked ? (
            <p className="rs-warn">{lookupBlocked} Contacts already saved still show below.</p>
          ) : previewErr ? (
            <p className="rs-warn">{previewErr}</p>
          ) : preview ? (
            <>
              <p>
                {preview.cached ? (
                  <>
                    <strong>Free:</strong> Landed already has results for this search from {day(preview.cached_at)}.
                  </>
                ) : (
                  <>
                    <strong>Costs up to 1 search credit.</strong> {preview.credits_used} of {preview.cap} used this month, about {preview.credits_left_estimate} left
                    ({preview.reserve} kept in reserve).
                  </>
                )}
              </p>
              {(preview.cached || refresh) && (
                <label className="rc-check">
                  <input type="checkbox" checked={refresh} onChange={(e) => setRefresh(e.target.checked)} />
                  Search again for newer results (1 credit)
                </label>
              )}
            </>
          ) : (
            <p className="rs-small">Enter the company's domain to see what a search costs.</p>
          )}
        </div>

        <div className="rt-actions">
          {!confirming ? (
            <button
              type="button"
              className="rt-btn rc-primary"
              disabled={busy || !!lookupBlocked || !preview || (preview.credits_needed > 0 && preview.credits_left_estimate < 1)}
              onClick={() => (preview && preview.credits_needed > 0 ? setConfirming(true) : void runLookup())}
            >
              {busy ? "Searching…" : preview?.credits_needed ? "Search contacts" : "Show saved results"}
            </button>
          ) : (
            <div className="rc-confirm" role="group" aria-label="Confirm contact search">
              <span>
                Use 1 search credit to search {cleanDomain} for {CATS.find(([k]) => k === category)![1].toLowerCase()}?
              </span>
              <button type="button" className="rt-btn rc-primary" onClick={() => void runLookup()} disabled={busy}>
                {busy ? "Searching…" : "Yes, use 1 credit"}
              </button>
              <button type="button" className="rt-btn" onClick={() => setConfirming(false)} disabled={busy}>
                Cancel
              </button>
            </div>
          )}
        </div>
        {result && (
          <p className={result.tone === "bad" ? "rs-error" : "rc-result"} role={result.tone === "bad" ? "alert" : "status"}>
            {result.text}
          </p>
        )}
      </section>

      <section className="rs-list rc-list" aria-label="Contacts" ref={top}>
        <div className="rc-list-head">
          <h2>{scopeName ? `Contacts at ${scopeName}` : "All your contacts"}</h2>
          {scopeName && !app && (
            <button type="button" className="rs-link" onClick={clearScope}>
              Show all companies
            </button>
          )}
        </div>
        {ranked && (
          <p className="rs-small rc-basis">
            Ranked for{" "}
            {ranked.candidate.stage === "unknown" ? "an unknown career stage" : `a ${ranked.candidate.bucket === "fresh" ? "fresher" : "experienced"} candidate`}
            {ranked.candidate.target_title ? ` applying for “${ranked.candidate.target_title}”` : ""}.
            {ranked.missing.length > 0 && ` Missing: ${ranked.missing.join("; ")}.`}
            {!doc && (
              <>
                {" "}
                <Link to="/start">Add your resume</Link> to rank by your stage and skills.
              </>
            )}
          </p>
        )}

        <div className="rc-filters">
          <div className="rs-search">
            <label htmlFor="rc-search">Search name, title or email</label>
            <input id="rc-search" type="search" value={text} onChange={(e) => setText(e.target.value)} placeholder="e.g. talent, Priya" autoComplete="off" maxLength={80} />
          </div>
          {!scopeDomain && companies.length > 1 && (
            <div className="rc-field">
              <label htmlFor="rc-co">Company</label>
              <select id="rc-co" value={coFilter} onChange={(e) => setCoFilter(e.target.value)}>
                <option value="">All companies</option>
                {companies.map((c) => (
                  <option key={c.domain} value={c.domain}>
                    {c.name ?? c.domain}
                  </option>
                ))}
              </select>
            </div>
          )}
          <div className="rc-field">
            <label htmlFor="rc-status">Email</label>
            <select id="rc-status" value={status} onChange={(e) => setStatus(e.target.value)}>
              <option value="">Any status</option>
              <option value="verified">Verified</option>
              <option value="unverified">Not verified</option>
              <option value="invalid">Invalid</option>
            </select>
          </div>
          <div className="rc-field">
            <label htmlFor="rc-place">Country</label>
            <select id="rc-place" value={place} onChange={(e) => setPlace(e.target.value)}>
              <option value="">All countries</option>
              {places.map((p) => (
                <option key={p} value={p}>
                  {p}
                </option>
              ))}
              <option value={NO_PLACE}>Location not listed</option>
            </select>
          </div>
          <div className="rc-field">
            <label htmlFor="rc-sort">Sort</label>
            <select id="rc-sort" value={sort} onChange={(e) => setSort(e.target.value as typeof sort)}>
              <option value="score">Best match first</option>
              <option value="name">Name A–Z</option>
              <option value="checked">Recently checked</option>
            </select>
          </div>
        </div>
        <div className="rs-chips" role="group" aria-label="Filter by role">
          {GROUPS.map(([k, label]) => (
            <button key={k || "all"} type="button" className={"rs-chip" + (group === k ? " on" : "")} aria-pressed={group === k} onClick={() => setGroup(k)}>
              {label}
            </button>
          ))}
          <button type="button" className={"rs-chip rs-chip-review" + (savedOnly ? " on" : "")} aria-pressed={savedOnly} onClick={() => setSavedOnly(!savedOnly)}>
            Shortlisted <span>{summary?.saved ?? 0}</span>
          </button>
        </div>
        {note && (
          <p className="rs-small" role="status">
            {note}
          </p>
        )}

        {waitingForDomain ? (
          <p className="rs-empty">Confirm the company's domain above to see contacts for this application.</p>
        ) : rankErr ? (
          <p className="rs-error" role="alert">
            {rankErr}
          </p>
        ) : !ranked ? (
          <div className="rs-skel" role="status" aria-label="Loading contacts" />
        ) : ranked.contacts.length === 0 ? (
          <div className="rs-empty">
            <p>
              <strong>{scopeName ? `No saved contacts at ${scopeName} yet.` : "No contacts yet."}</strong>
            </p>
            <p>
              {lookupBlocked
                ? lookupBlocked
                : scopeName
                  ? "Run a search above. Only people whose work email appears on public pages can be found, so some companies have none."
                  : "Type a company above and press the button to search. Nothing is searched automatically."}
            </p>
          </div>
        ) : list.length === 0 ? (
          <p className="rs-empty">{filtersOn ? "No contact matches these filters." : "No contacts to show."}</p>
        ) : (
          <>
            <p className="rs-small rs-showing" role="status">
              Showing {list.length} contact{list.length === 1 ? "" : "s"}
              {filtersOn ? " matching your filters" : ""}.
              {stale && " These were checked earlier; a new search above may find newer ones."}
            </p>
            <ul>
              {paged.shown.map((c) => {
                const isOpen = open === c.id;
                const top3 = c.reasons.filter((r) => r.points > 0)[1] ?? c.reasons[0];  // the most specific reason, else the role
                return (
                  <li key={c.id}>
                    <button type="button" className={"rs-row rc-row" + (isOpen ? " on" : "")} aria-expanded={isOpen} aria-controls={`rc-d-${c.id}`} onClick={() => setOpen(isOpen ? null : c.id)}>
                      <span className="rs-row-top">
                        <strong className={c.name ? undefined : "rs-unknown"}>{c.name ?? "Name not published"}</strong>
                        <span className="rc-score" aria-label={`Match score ${c.score} out of 100`}>
                          {c.score}
                          <small>/100</small>
                        </span>
                      </span>
                      <span className="rs-row-sub">
                        {c.title ?? "Title not published"} · {c.company_name ?? c.company_domain}
                      </span>
                      <span className="rs-row-meta">
                        <span className={`rs-tag rs-tag-${STATUS_TONE[c.email_status]}`}>{STATUS_LABEL[c.email_status]}</span>
                        <span className="rs-tag">{c.role_label}</span>
                        <span className={"rs-tag" + (c.country ? "" : " rs-unknown")}>
                          {c.country ? [c.city, c.country].filter(Boolean).join(", ") : "Location not listed"}
                        </span>
                        {c.job_link && <span className="rs-tag rs-tag-good">In this application's emails</span>}
                        {c.saved && <span className="rs-tag">Shortlisted</span>}
                        {c.email_type === "generic" && <span className="rs-tag rs-tag-warn">Shared inbox, not a person</span>}
                        <span className="rc-email">{c.email}</span>
                        <span>Checked {day(c.last_checked_at)}</span>
                      </span>
                      {top3 && <span className="rc-why">{top3.text}</span>}
                    </button>
                    {isOpen && (
                      <div className="rt-detail rc-detail" id={`rc-d-${c.id}`}>
                        <h3>Why this contact</h3>
                        <ul className="rc-reasons">
                          {c.reasons.map((r, i) => (
                            <li key={i}>
                              <span className={"rc-pts" + (r.points < 0 ? " neg" : "")}>{r.points > 0 ? `+${r.points}` : r.points}</span>
                              <span>
                                {r.text}
                                <small>Evidence: {r.evidence}</small>
                              </span>
                            </li>
                          ))}
                        </ul>
                        {c.cautions.length > 0 && (
                          <ul className="rc-cautions" aria-label="Cautions">
                            {c.cautions.map((t) => (
                              <li key={t}>{t}</li>
                            ))}
                          </ul>
                        )}
                        <dl className="rt-facts">
                          <dt>Email</dt>
                          <dd>{c.email}</dd>
                          <dt>Email status</dt>
                          <dd>
                            {STATUS_LABEL[c.email_status]}
                            
                            {c.confidence != null ? ` · confidence ${c.confidence}%` : ""}
                          </dd>
                          <dt>Department</dt>
                          <dd>{c.department ?? "Not published"}</dd>
                          <dt>Seniority</dt>
                          <dd>{c.seniority ?? "Not published"}</dd>
                          <dt>Company</dt>
                          <dd>
                            {c.company_name ?? "—"} ({c.company_domain})
                          </dd>
                          <dt>Source</dt>
                          <dd>
                            {c.source_urls.length ? `Found on ${c.source_urls.length} public page${c.source_urls.length === 1 ? "" : "s"}` : "Landed's contact search"}
                          </dd>
                          <dt>First found</dt>
                          <dd>{day(c.first_discovered_at)}</dd>
                          <dt>Last checked</dt>
                          <dd>{day(c.last_checked_at)}</dd>
                        </dl>
                        <p className="rs-small">{c.note}</p>
                        <div className="rt-actions">
                          <button type="button" className="rt-btn" aria-pressed={c.saved} onClick={() => void toggleSave(c)}>
                            {c.saved ? "Remove from shortlist" : "Add to shortlist"}
                          </button>
                          <button type="button" className="rt-btn" onClick={() => void copy(c.email)}>
                            Copy email
                          </button>
                          {c.source_urls[0] && (
                            <a className="rt-btn rc-linkbtn" href={c.source_urls[0]} target="_blank" rel="noopener noreferrer nofollow">
                              Open source page
                            </a>
                          )}
                          {c.linkedin_url && (
                            <a className="rt-btn rc-linkbtn" href={c.linkedin_url} target="_blank" rel="noopener noreferrer nofollow">
                              LinkedIn
                            </a>
                          )}
                          <button type="button" className="rt-btn rc-primary" onClick={() => setDrafting(c)}>
                            Draft personalized email
                          </button>
                        </div>
                        {c.source_urls.length > 1 && (
                          <details className="rc-sources">
                            <summary>All {c.source_urls.length} source pages</summary>
                            <ul>
                              {c.source_urls.map((u) => (
                                <li key={u}>
                                  <a href={u} target="_blank" rel="noopener noreferrer nofollow">
                                    {u}
                                  </a>
                                </li>
                              ))}
                            </ul>
                          </details>
                        )}
                      </div>
                    )}
                  </li>
                );
              })}
            </ul>
            <Pager page={paged.page} pages={paged.pages} onChange={(p) => { paged.setPage(p); setOpen(null); }} top={top} label="Contact pages" />
          </>
        )}
      </section>
      {drafting && (
        <DraftEmail
          contactId={drafting.id}
          contactName={drafting.name ?? drafting.email}
          appKey={app && scopeDomain === drafting.company_domain ? app.key : null}
          jobTitle={app && scopeDomain === drafting.company_domain ? app.job_title : null}
          onClose={() => setDrafting(null)}
        />
      )}
    </div>
  );
}
