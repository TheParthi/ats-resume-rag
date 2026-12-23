import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import Dialog from "../../components/Dialog";
import { IconAlert } from "../../builder/icons";
import { IconCheck } from "../../components/icons";
import { useLoad, useSave, type BusinessConfig, type GatewaysView, type ContactUsage, type SettingsResponse, type SettingsValues } from "../api";
import { Field, LoadError, Loading, Panel, SaveBar, SectionHead, Seg, Switch } from "../ui";

/** Local copy of one settings key with dirty tracking and save. */
function useSetting<K extends keyof SettingsValues>(key: K, server: SettingsValues[K] | undefined) {
  const save = useSave();
  const [v, setV] = useState<SettingsValues[K] | undefined>(server);
  const [base, setBase] = useState(JSON.stringify(server));
  useEffect(() => {
    setV(server);
    setBase(JSON.stringify(server));
  }, [server]);
  const dirty = JSON.stringify(v) !== base;
  const commit = async (value: SettingsValues[K] = v as SettingsValues[K], ok = "Saved. Applies from the next request.") => {
    const r = await save.run<{ value: SettingsValues[K] }>(`/admin/settings/${key}`, "PUT", value, ok);
    if (r) {
      setV(r.value);
      setBase(JSON.stringify(r.value));
    }
    return !!r;
  };
  return { v: v as SettingsValues[K], setV, dirty, save, commit };
}

const GROUPS: { key: "ai" | "search" | "other"; label: string; help: string }[] = [
  { key: "ai", label: "AI tools", help: "Optimisation, scores, keyword match, cover letters, interview questions, job insights." },
  { key: "search", label: "Job search", help: "Job search and career news." },
  { key: "other", label: "Everything else", help: "Uploads, live scores, exports and the rest." },
];

function int(raw: string): number | null {
  if (raw.trim() === "") return null;
  const v = Math.floor(Number(raw));
  return Number.isFinite(v) ? v : null;
}

const INTEGRATIONS: { key: string; label: string; off: string }[] = [
  { key: "google_sign_in", label: "Google sign-in", off: "Set GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET in the server's .env." },
  { key: "razorpay", label: "Razorpay payments", off: "Add the Razorpay key id and key secret in API keys." },
  { key: "razorpay_webhook", label: "Razorpay webhook", off: "Add the webhook secret in API keys so payments activate even if the buyer closes the tab." },
  { key: "groq_key", label: "Groq AI key", off: "Add it in API keys." },
  { key: "gemini_key", label: "Gemini AI key", off: "Add it in API keys." },
  { key: "rate_limits_on", label: "Rate limits enforced", off: "Set RATE_LIMITS=1, otherwise the limits below are saved but not applied." },
];

export default function System() {
  const { data, error, reload } = useLoad<SettingsResponse>("/admin/settings");
  const vals = data?.values;
  const rl = useSetting("rate_limits", vals?.rate_limits);
  const mt = useSetting("maintenance", vals?.maintenance);
  const au = useSetting("auth", vals?.auth);
  const bi = useSetting("billing", vals?.billing);
  const gu = useSetting("guests", vals?.guests);
  const bz = useSetting("business", vals?.business);
  const ou = useSetting("outreach", vals?.outreach);
  const ci = useSetting("career_intel", vals?.career_intel);
  const ct = useSetting("contact_intel", vals?.contact_intel);
  const [liveUsage, setLiveUsage] = useState(false);
  const usage = useLoad<ContactUsage>(liveUsage ? "/admin/contacts/usage?live=true" : "/admin/contacts/usage");
  const [confirmSend, setConfirmSend] = useState(false);
  const [confirmMaint, setConfirmMaint] = useState(false);
  const [confirmLive, setConfirmLive] = useState(false);
  const gw = useLoad<GatewaysView>("/admin/billing/gateways");

  const head = <SectionHead title="System" sub="Limits that protect the server, maintenance mode, sign-in and billing switches, and what the server has been set up with." />;
  if (error && !data) return (<>{head}<LoadError error={error} onRetry={reload} /></>);
  if (!data || !rl.v || !mt.v || !au.v || !bi.v || !gu.v || !bz.v || !ou.v || !ci.v || !ct.v) return (<>{head}<Loading /></>);

  const turningOn = mt.v.enabled && !vals!.maintenance.enabled;

  return (
    <>
      {head}

      <Panel
        title="Maintenance mode"
        sub="While on, visitors see your message and every tool answers that the site is being updated. Sign-in, accounts and this panel keep working, and you can still use the site."
      >
        <div className="ad-form">
          <div className="ad-field">
            <span className="ad-field-label">Status</span>
            <Switch checked={mt.v.enabled} onChange={(x) => mt.setV({ ...mt.v, enabled: x })} label={mt.v.enabled ? "On: visitors are blocked" : "Off: the site is open"} />
          </div>
          <Field label="Message visitors see" htmlFor="mt-msg" wide hint="Up to 300 characters. Shown in a bar at the top of every page.">
            <input id="mt-msg" type="text" maxLength={300} value={mt.v.message} onChange={(e) => mt.setV({ ...mt.v, message: e.target.value })} />
          </Field>
        </div>
        <SaveBar
          saving={mt.save.saving}
          error={mt.save.error}
          saved={mt.save.saved}
          dirty={mt.dirty}
          label={turningOn ? "Turn maintenance on…" : "Save"}
          onSave={() => (turningOn ? setConfirmMaint(true) : void mt.commit())}
        />
        <Dialog
          open={confirmMaint}
          onClose={() => !mt.save.saving && setConfirmMaint(false)}
          dismissable={!mt.save.saving}
          tone="danger"
          title="Turn maintenance mode on?"
          actions={
            <>
              <button type="button" className="btn" onClick={() => setConfirmMaint(false)} disabled={mt.save.saving}>
                Cancel
              </button>
              <button
                type="button"
                className="btn btn-danger"
                disabled={mt.save.saving}
                onClick={async () => {
                  if (await mt.commit(mt.v, "Maintenance mode is on.")) setConfirmMaint(false);
                }}
              >
                {mt.save.saving ? "Turning on…" : "Turn on now"}
              </button>
            </>
          }
        >
          <p>Every visitor is blocked from the tools from their next request until you turn it off again. Work in progress on their screens may fail.</p>
          {mt.save.error && (
            <p className="ad-dlg-error" role="alert">
              {mt.save.error}
            </p>
          )}
        </Dialog>
      </Panel>

      <Panel title="Rate limits" sub="Protect the server and the AI budget from floods. Per visitor counts requests from one network address over a rolling 10 minutes; the site limit is everyone together per UTC day. Counters restart when the server restarts.">
        <div className="ad-table-wrap">
          <table className="ad-table">
            <thead>
              <tr>
                <th scope="col">Group</th>
                <th scope="col">Per visitor, 10 minutes</th>
                <th scope="col">Whole site, per day</th>
              </tr>
            </thead>
            <tbody>
              {GROUPS.map((g) => {
                const cur = rl.v[g.key];
                return (
                  <tr key={g.key}>
                    <td>
                      <strong>{g.label}</strong>
                      <span className="ad-cellsub">{g.help}</span>
                    </td>
                    <td style={{ minWidth: 170 }}>
                      <div className="ad-unit has-post">
                        <input
                          type="number"
                          min={1}
                          max={100000}
                          aria-label={`${g.label}: requests per visitor per 10 minutes`}
                          value={cur.per_visitor_10min || ""}
                          onChange={(e) => rl.setV({ ...rl.v, [g.key]: { ...cur, per_visitor_10min: int(e.target.value) ?? 0 } })}
                        />
                        <span className="post">requests</span>
                      </div>
                    </td>
                    <td style={{ minWidth: 190 }}>
                      <div className="ad-unit has-post">
                        <input
                          type="number"
                          min={1}
                          max={10000000}
                          placeholder="No site limit"
                          aria-label={`${g.label}: requests for the whole site per day, empty for no limit`}
                          value={cur.site_per_day ?? ""}
                          onChange={(e) => rl.setV({ ...rl.v, [g.key]: { ...cur, site_per_day: int(e.target.value) } })}
                        />
                        <span className="post">requests</span>
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        {!data.integrations.rate_limits_on && (
          <p className="ad-note">
            <strong>Not enforced right now:</strong> the server runs without RATE_LIMITS=1, so these numbers are saved but not applied.
          </p>
        )}
        <SaveBar saving={rl.save.saving} error={rl.save.error} saved={rl.save.saved} dirty={rl.dirty} onSave={() => void rl.commit()} />
      </Panel>

      <Panel title="Sign-in">
        <div className="ad-form">
          <div className="ad-field">
            <span className="ad-field-label">New accounts</span>
            <Switch checked={au.v.allow_signups} onChange={(x) => au.setV({ ...au.v, allow_signups: x })} label={au.v.allow_signups ? "Anyone can sign up" : "Closed: existing accounts only"} />
          </div>
          <Field label="Stay signed in for" htmlFor="au-sd" hint="1 to 90 days, then sign in again.">
            <div className="ad-unit has-post">
              <input id="au-sd" type="number" min={1} max={90} value={au.v.session_days || ""} onChange={(e) => au.setV({ ...au.v, session_days: int(e.target.value) ?? 0 })} />
              <span className="post">days</span>
            </div>
          </Field>
          <Field label="Sign out after inactivity" htmlFor="au-id" hint="1 to 30 days without a visit.">
            <div className="ad-unit has-post">
              <input id="au-id" type="number" min={1} max={30} value={au.v.idle_days || ""} onChange={(e) => au.setV({ ...au.v, idle_days: int(e.target.value) ?? 0 })} />
              <span className="post">days</span>
            </div>
          </Field>
          <Field label="Admin session length" htmlFor="au-as" hint="15 to 720 minutes, then sign in as owner again.">
            <div className="ad-unit has-post">
              <input id="au-as" type="number" min={15} max={720} value={au.v.admin_session_minutes || ""} onChange={(e) => au.setV({ ...au.v, admin_session_minutes: int(e.target.value) ?? 0 })} />
              <span className="post">minutes</span>
            </div>
          </Field>
          <Field label="Admin sign-out after inactivity" htmlFor="au-ai" hint="5 to 120 minutes.">
            <div className="ad-unit has-post">
              <input id="au-ai" type="number" min={5} max={120} value={au.v.admin_idle_minutes || ""} onChange={(e) => au.setV({ ...au.v, admin_idle_minutes: int(e.target.value) ?? 0 })} />
              <span className="post">minutes</span>
            </div>
          </Field>
        </div>
        <SaveBar saving={au.save.saving} error={au.save.error} saved={au.save.saved} dirty={au.dirty} onSave={() => void au.commit(au.v, "Saved. Applies to new sign-ins.")} />
      </Panel>

      <Panel
        title="Guest counting"
        sub="How visitors who haven't signed in are counted against the guest allowance in Free & guest allowances."
      >
        <div className="ad-form">
          <div className="ad-field ad-field-wide">
            <span className="ad-field-label">Count guests</span>
            <Switch
              checked={gu.v.cookie_identity}
              onChange={(x) => gu.setV({ ...gu.v, cookie_identity: x })}
              label={gu.v.cookie_identity ? "Per browser, with a signed cookie" : "Per network address only"}
            />
            <p className="ad-hint">
              {gu.v.cookie_identity
                ? "Each browser gets its own allowance through a random, signed \"landed_guest\" cookie, so people sharing a college or office network don't use up each other's allowance. No fingerprinting."
                : "Everyone on one network address (a college, an office, a mobile carrier) shares one guest allowance. No cookie is set."}
            </p>
          </div>
          {gu.v.cookie_identity && (
            <Field
              label="Most one network can use"
              htmlFor="gu-mult"
              hint="The guest allowance times this number, however many browsers share the network, so clearing cookies doesn't give a fresh allowance forever. 1 to 100."
            >
              <div className="ad-unit has-post">
                <input
                  id="gu-mult"
                  type="number"
                  min={1}
                  max={100}
                  value={gu.v.per_network_multiplier || ""}
                  onChange={(e) => gu.setV({ ...gu.v, per_network_multiplier: int(e.target.value) ?? 0 })}
                />
                <span className="post">× allowance</span>
              </div>
            </Field>
          )}
        </div>
        <SaveBar saving={gu.save.saving} error={gu.save.error} saved={gu.save.saved} dirty={gu.dirty} onSave={() => void gu.commit()} />
      </Panel>

      <BusinessPanel b={bz} states={data.states} />

      <Panel
        title="Referral emails"
        sub="Referral emails users write in the Referral tracker and send from their own Gmail. While sending is on, pressing “Approve &amp; send” sends that exact email straight away (daily limit and repeat-contact wait still apply). While it's off, drafts and approvals work but nothing is sent."
      >
        <div className="ad-form">
          <div className="ad-field">
            <span className="ad-field-label">Sending</span>
            <Switch checked={ou.v.send_enabled} onChange={(x) => ou.setV({ ...ou.v, send_enabled: x })} label={ou.v.send_enabled ? "On: approved emails can be sent" : "Off: nothing is sent"} />
          </div>
          <Field label="Emails per user per 24 hours" htmlFor="ou-cap" hint="1 to 50.">
            <input id="ou-cap" type="number" min={1} max={50} value={ou.v.daily_cap} onChange={(e) => ou.setV({ ...ou.v, daily_cap: int(e.target.value) ?? 0 })} />
          </Field>
          <Field label="Approval lasts (minutes)" htmlFor="ou-min" hint="1 to 60. After this the user must approve again.">
            <input id="ou-min" type="number" min={1} max={60} value={ou.v.approval_minutes} onChange={(e) => ou.setV({ ...ou.v, approval_minutes: int(e.target.value) ?? 0 })} />
          </Field>
        </div>
        <SaveBar
          saving={ou.save.saving}
          error={ou.save.error}
          saved={ou.save.saved}
          dirty={ou.dirty}
          label={ou.v.send_enabled && !vals!.outreach.send_enabled ? "Turn sending on…" : "Save"}
          onSave={() => (ou.v.send_enabled && !vals!.outreach.send_enabled ? setConfirmSend(true) : void ou.commit())}
        />
        <Dialog
          open={confirmSend}
          onClose={() => !ou.save.saving && setConfirmSend(false)}
          dismissable={!ou.save.saving}
          tone="danger"
          title="Turn referral email sending on?"
          actions={
            <>
              <button type="button" className="btn" onClick={() => setConfirmSend(false)} disabled={ou.save.saving}>
                Cancel
              </button>
              <button
                type="button"
                className="btn btn-danger"
                disabled={ou.save.saving}
                onClick={async () => {
                  if (await ou.commit(ou.v, "Referral email sending is on.")) setConfirmSend(false);
                }}
              >
                {ou.save.saving ? "Turning on…" : "Turn on"}
              </button>
            </>
          }
        >
          <p>Users will be able to send approved referral emails from their own Gmail. Each email is sent the moment they press “Approve &amp; send” on it.</p>
          {ou.save.error && (
            <p className="ad-dlg-error" role="alert">
              {ou.save.error}
            </p>
          )}
        </Dialog>
      </Panel>

      <Panel
        title="Career intelligence"
        sub="Next actions and insights users see on Career analytics and the dashboard. Nothing here sends email or changes a status: follow-ups become drafts in the referral email outbox, and status changes are suggestions the user accepts."
      >
        <div className="ad-form">
          <Field label="Suggest an application follow-up after (days)" htmlFor="ci-fu" hint="3 to 60. Only when the user emailed the application and got no reply.">
            <input id="ci-fu" type="number" min={3} max={60} value={ci.v.followup_days} onChange={(e) => ci.setV({ ...ci.v, followup_days: int(e.target.value) ?? 0 })} />
          </Field>
          <Field label="Offer “Close — no reply” after (days)" htmlFor="ci-st" hint="7 to 180. Optional for the user, never automatic, and can be undone.">
            <input id="ci-st" type="number" min={7} max={180} value={ci.v.stale_days} onChange={(e) => ci.setV({ ...ci.v, stale_days: int(e.target.value) ?? 0 })} />
          </Field>
          <Field label="Interview prep window (days)" htmlFor="ci-iv" hint="1 to 60.">
            <input id="ci-iv" type="number" min={1} max={60} value={ci.v.interview_window_days} onChange={(e) => ci.setV({ ...ci.v, interview_window_days: int(e.target.value) ?? 0 })} />
          </Field>
          <Field label="Assessment window (days)" htmlFor="ci-as" hint="1 to 30.">
            <input id="ci-as" type="number" min={1} max={30} value={ci.v.assessment_window_days} onChange={(e) => ci.setV({ ...ci.v, assessment_window_days: int(e.target.value) ?? 0 })} />
          </Field>
          <Field label="Smallest group shown as a rate" htmlFor="ci-ms" hint="5 to 100. Smaller groups show “Not enough data”.">
            <input id="ci-ms" type="number" min={5} max={100} value={ci.v.min_sample} onChange={(e) => ci.setV({ ...ci.v, min_sample: int(e.target.value) ?? 0 })} />
          </Field>
          <div className="ad-field">
            <span className="ad-field-label">Weekly summary</span>
            <Switch checked={ci.v.digest_enabled} onChange={(x) => ci.setV({ ...ci.v, digest_enabled: x })} label={ci.v.digest_enabled ? "On: in the app only, never emailed" : "Off"} />
          </div>
          <div className="ad-field">
            <span className="ad-field-label">AI wording for follow-ups</span>
            <Switch checked={false} disabled onChange={() => undefined} label="Off: follow-ups use the template below" />
          </div>
          <Field label="Application follow-up template" htmlFor="ci-tpl" hint="Use {company}, {role} and {applied_on}. Users can edit every draft before approving it.">
            <textarea id="ci-tpl" rows={6} maxLength={2000} value={ci.v.followup_template} onChange={(e) => ci.setV({ ...ci.v, followup_template: e.target.value })} />
          </Field>
        </div>
        <SaveBar saving={ci.save.saving} error={ci.save.error} saved={ci.save.saved} dirty={ci.dirty} onSave={() => void ci.commit()} />
      </Panel>

      <Panel
        title="Recruiter contacts"
        actions={
          usage.data?.hunter.configured && !liveUsage ? (
            <button type="button" className="btn" onClick={() => setLiveUsage(true)}>
              Check Hunter's own numbers (free)
            </button>
          ) : undefined
        }
        sub="Business emails of recruiters, HR and senior staff from Hunter, and jobs and companies from Headcount Labs. Every lookup is started by a person. Apollo fills in when Hunter finds too few; users never see which source was used. Results stay owner-only until Hunter confirms in writing that SaaS users may see them."
      >
        {usage.data && (
          <ul className="ad-alerts">
            <li className={usage.data.hunter.configured ? "is-ok" : "is-warn"}>
              {usage.data.hunter.configured ? <IconCheck width={18} height={18} /> : <IconAlert width={18} height={18} />}
              <span>
              <strong>Hunter</strong>: {usage.data.hunter.configured ? "key saved" : "no key yet (add it in API keys)"} · {usage.data.hunter.credits_this_month} credits used this month by Landed
              {usage.data.hunter.provider_used !== null && ` · Hunter reports ${usage.data.hunter.provider_used} of ${usage.data.hunter.provider_available} used`}
              {usage.data.hunter.live && !usage.data.hunter.live.error && ` · live: ${usage.data.hunter.live.left} credits left under the cap, resets ${usage.data.hunter.live.reset_date ?? "—"}`}
              {usage.data.hunter.live?.error && ` · live check failed: ${usage.data.hunter.live.error}`}
              </span>
            </li>
            <li className={usage.data.headcount.configured ? "is-ok" : "is-warn"}>
              {usage.data.headcount.configured ? <IconCheck width={18} height={18} /> : <IconAlert width={18} height={18} />}
              <span>
              <strong>Headcount Labs</strong>: {usage.data.headcount.configured ? "key saved" : "no key yet (add it in API keys)"} · {usage.data.headcount.records_this_month.toLocaleString()} records this month · {usage.data.headcount.requests_today} requests today
              </span>
            </li>
          </ul>
        )}
        <div className="ad-form">
          <div className="ad-field">
            <span className="ad-field-label">Recruiter contacts</span>
            <Switch checked={ct.v.enabled} onChange={(x) => ct.setV({ ...ct.v, enabled: x })} label={ct.v.enabled ? "On" : "Off"} />
          </div>
          <div className="ad-field">
            <span className="ad-field-label">Who can look up contacts</span>
            <Switch checked={ct.v.owner_only} onChange={(x) => ct.setV({ ...ct.v, owner_only: x })} label={ct.v.owner_only ? "Only you (owner)" : "Every signed-in user — needs Hunter's written permission first"} />
          </div>
          <div className="ad-field">
            <span className="ad-field-label">Hunter</span>
            <Switch checked={ct.v.hunter_enabled} onChange={(x) => ct.setV({ ...ct.v, hunter_enabled: x })} label={ct.v.hunter_enabled ? "On" : "Off"} />
          </div>
          <Field label="Hunter credits Landed may use per month" htmlFor="ct-cap" hint="Never more than Hunter's allowance minus the reserve below. Free plan: 50.">
            <input id="ct-cap" type="number" min={0} max={1000} value={ct.v.hunter_monthly_cap} onChange={(e) => ct.setV({ ...ct.v, hunter_monthly_cap: int(e.target.value) ?? 0 })} />
          </Field>
          <Field label="Hunter credits always kept in reserve" htmlFor="ct-res" hint="Searches stop before these are touched.">
            <input id="ct-res" type="number" min={0} max={1000} value={ct.v.hunter_reserve} onChange={(e) => ct.setV({ ...ct.v, hunter_reserve: int(e.target.value) ?? 0 })} />
          </Field>
          <Field label="Reuse saved results for (days)" htmlFor="ct-cache" hint="1 to 90. A repeat search within this time costs nothing.">
            <input id="ct-cache" type="number" min={1} max={90} value={ct.v.cache_days} onChange={(e) => ct.setV({ ...ct.v, cache_days: int(e.target.value) ?? 0 })} />
          </Field>
          <div className="ad-field">
            <span className="ad-field-label">Apollo (extra contacts)</span>
            <Switch checked={ct.v.apollo_enabled} onChange={(x) => ct.setV({ ...ct.v, apollo_enabled: x })} label={ct.v.apollo_enabled ? "On, when Hunter finds too few" : "Off"} />
            <p className="ad-hint">Needs the Apollo key in API keys. Users never see which source found a contact.</p>
          </div>
          {ct.v.apollo_enabled && (
            <>
              <Field label="Use Apollo when Hunter finds fewer than" htmlFor="ct-amin" hint="People saved for that company and group.">
                <input id="ct-amin" type="number" min={0} max={10} value={ct.v.apollo_min_results} onChange={(e) => ct.setV({ ...ct.v, apollo_min_results: int(e.target.value) ?? 0 })} />
              </Field>
              <Field label="Apollo credits per month" htmlFor="ct-acap" hint="About 1 credit per email revealed. Searching people is free.">
                <input id="ct-acap" type="number" min={0} max={10000} value={ct.v.apollo_monthly_credits} onChange={(e) => ct.setV({ ...ct.v, apollo_monthly_credits: int(e.target.value) ?? 0 })} />
              </Field>
              <Field label="Apollo credits per person per month" htmlFor="ct-auser" hint="You are not limited by this.">
                <input id="ct-auser" type="number" min={0} max={1000} value={ct.v.apollo_user_monthly} onChange={(e) => ct.setV({ ...ct.v, apollo_user_monthly: int(e.target.value) ?? 0 })} />
              </Field>
              <Field label="Most emails revealed per search" htmlFor="ct-aper" hint="0 to 10.">
                <input id="ct-aper" type="number" min={0} max={10} value={ct.v.apollo_reveals_per_search} onChange={(e) => ct.setV({ ...ct.v, apollo_reveals_per_search: int(e.target.value) ?? 0 })} />
              </Field>
            </>
          )}
          <div className="ad-field">
            <span className="ad-field-label">Headcount Labs</span>
            <Switch checked={ct.v.headcount_enabled} onChange={(x) => ct.setV({ ...ct.v, headcount_enabled: x })} label={ct.v.headcount_enabled ? "On (shown with “Data: Headcount Labs”)" : "Off"} />
          </div>
          <Field label="Headcount Labs records per month" htmlFor="ct-rec" hint="Free plan: 100,000. It stops at this number; overage billing is never switched on.">
            <input id="ct-rec" type="number" min={0} max={100000} value={ct.v.headcount_monthly_records} onChange={(e) => ct.setV({ ...ct.v, headcount_monthly_records: int(e.target.value) ?? 0 })} />
          </Field>
          <Field label="Headcount Labs requests per day" htmlFor="ct-day" hint="Free plan: 1,000.">
            <input id="ct-day" type="number" min={0} max={1000} value={ct.v.headcount_daily_requests} onChange={(e) => ct.setV({ ...ct.v, headcount_daily_requests: int(e.target.value) ?? 0 })} />
          </Field>
        </div>
        <SaveBar saving={ct.save.saving} error={ct.save.error} saved={ct.save.saved} dirty={ct.dirty} onSave={() => void ct.commit()} />
      </Panel>

      <Panel title="Billing" sub="Paid plans go on sale only when the chosen gateway has keys for the chosen mode.">
        <div className="ad-form">
          <div className="ad-field">
            <span className="ad-field-label">Paid plans</span>
            <Switch checked={bi.v.enabled} onChange={(x) => bi.setV({ ...bi.v, enabled: x })} label={bi.v.enabled ? "On sale" : "Not on sale"} />
          </div>
          <Field label="Name on the payment screen" htmlFor="bi-name" hint="Shown in Razorpay Checkout. 1 to 40 characters.">
            <input id="bi-name" type="text" maxLength={40} value={bi.v.statement_name} onChange={(e) => bi.setV({ ...bi.v, statement_name: e.target.value })} />
          </Field>
          <div className="ad-field">
            <span className="ad-field-label">Payment gateway for new checkouts</span>
            <Seg
              label="Payment gateway"
              value={bi.v.gateway}
              onChange={(x) => bi.setV({ ...bi.v, gateway: x })}
              options={[
                { value: "razorpay", label: "Razorpay" },
                { value: "cashfree", label: "Cashfree" },
              ]}
            />
            <p className="ad-hint">Payments already taken stay with the gateway that took them, including their refunds.</p>
          </div>
          <div className="ad-field">
            <span className="ad-field-label">Mode</span>
            <Seg
              label="Payment mode"
              value={bi.v.mode}
              onChange={(x) => bi.setV({ ...bi.v, mode: x, live_confirmed: x === "live" ? bi.v.live_confirmed : false })}
              options={[
                { value: "test", label: "Test" },
                { value: "live", label: "Live" },
              ]}
            />
            <p className="ad-hint">Test and live use separate keys in API keys. Live needs your confirmation before any checkout starts.</p>
          </div>
        </div>
        {gw.data && (
          <ul className="ad-alerts">
            {(["razorpay", "cashfree"] as const).map((g) => {
              const st = gw.data!.gateways[g];
              return (
                <li key={g} className={st.ready ? "is-ok" : "is-warn"}>
                  <strong>{g === "razorpay" ? "Razorpay" : "Cashfree"}</strong> ({st.mode}):{" "}
                  {st.ready ? "ready for checkouts." : st.reason}
                </li>
              );
            })}
          </ul>
        )}
        <SaveBar
          saving={bi.save.saving}
          error={bi.save.error}
          saved={bi.save.saved}
          dirty={bi.dirty}
          label={bi.v.mode === "live" && !bi.v.live_confirmed ? "Switch to live…" : "Save changes"}
          onSave={() => (bi.v.mode === "live" && !bi.v.live_confirmed ? setConfirmLive(true) : void bi.commit().then(() => gw.reload()))}
        />
        <Dialog
          open={confirmLive}
          onClose={() => !bi.save.saving && setConfirmLive(false)}
          dismissable={!bi.save.saving}
          tone="danger"
          title="Take real payments?"
          actions={
            <>
              <button type="button" className="btn" onClick={() => setConfirmLive(false)} disabled={bi.save.saving}>
                Cancel
              </button>
              <button
                type="button"
                className="btn btn-danger"
                disabled={bi.save.saving}
                onClick={async () => {
                  if (await bi.commit({ ...bi.v, live_confirmed: true }, "Live mode is on.")) {
                    setConfirmLive(false);
                    gw.reload();
                  }
                }}
              >
                {bi.save.saving ? "Switching…" : "Yes, use live keys"}
              </button>
            </>
          }
        >
          <p>
            New checkouts will charge real money through {bi.v.gateway === "razorpay" ? "Razorpay" : "Cashfree"} with its live keys. Check
            your prices, legal pages and refund policy first. You can switch back to test at any time.
          </p>
          {bi.save.error && (
            <p className="ad-dlg-error" role="alert">
              {bi.save.error}
            </p>
          )}
        </Dialog>
      </Panel>

      <Panel
        title="Server setup"
        sub={
          <>
            What the server is running with: its .env file plus any keys saved in <Link to="/admin/keys">API keys</Link>. The owner account
            and Google sign-in can only be changed in the .env file (restart the server after).
          </>
        }
      >
        <ul className="ad-alerts">
          <li className={data.owner_configured ? "is-ok" : "is-warn"}>
            {data.owner_configured ? <IconCheck width={18} height={18} /> : <IconAlert width={18} height={18} />}
            <span>
              <strong>Owner account</strong>: {data.owner_configured ? "configured" : "not configured. Set OWNER_GOOGLE_SUB."}
            </span>
          </li>
          {INTEGRATIONS.map((i) => {
            const on = !!data.integrations[i.key];
            return (
              <li key={i.key} className={on ? "is-ok" : "is-warn"}>
                {on ? <IconCheck width={18} height={18} /> : <IconAlert width={18} height={18} />}
                <span>
                  <strong>{i.label}</strong>: {on ? "set up" : `not set up. ${i.off}`}
                </span>
              </li>
            );
          })}
        </ul>
      </Panel>
    </>
  );
}

// ---- Business details and GST ------------------------------------------------------------------

type Biz = ReturnType<typeof useSetting<"business">>;

/** Which field a backend message is about, so it can be shown next to that field. */
const NEED: Record<string, keyof BusinessConfig> = {
  "legal name": "legal_name",
  address: "address",
  state: "state_code",
  GSTIN: "gstin",
  "GST rate": "gst_rate_percent",
  "SAC code": "sac_code",
};
const FIELD_NAMES = new Set<string>([
  "legal_name", "trade_name", "address", "state_code", "gstin", "gst_enabled", "gst_rate_percent",
  "prices_include_gst", "sac_code", "invoice_prefix", "support_email", "support_phone",
]);

function readBizError(raw: string | null): { text: string | null; fields: Partial<Record<keyof BusinessConfig, string>> } {
  if (!raw) return { text: null, fields: {} };
  const msg = raw.replace(/^Value error,\s*/i, "");
  const fields: Partial<Record<keyof BusinessConfig, string>> = {};
  const loc = msg.match(/^([a-z_]+): (.*)$/);
  if (loc && FIELD_NAMES.has(loc[1])) fields[loc[1] as keyof BusinessConfig] = loc[2].replace(/^Value error,\s*/i, "");
  if (/GSTIN is not valid/i.test(msg)) fields.gstin = "This GSTIN isn't valid: check the format and the last (check) character.";
  if (/must match the state/i.test(msg)) {
    fields.gstin = "The first two digits must be the state's code.";
    fields.state_code = "Must match the GSTIN's first two digits.";
  }
  if (/unknown state code/i.test(msg)) fields.state_code = "Pick a state from the list.";
  const need = msg.match(/GST invoices need: (.*)$/);
  if (need) for (const n of need[1].split(", ")) if (NEED[n]) fields[NEED[n]] = "Needed for GST invoices.";
  const text = msg.charAt(0).toUpperCase() + msg.slice(1);
  return { text: /[.!?]$/.test(text) ? text : text + ".", fields };
}

function rate(raw: string): number | null {
  if (raw.trim() === "") return null;
  const v = Number(raw);
  return Number.isFinite(v) ? v : null;
}

function BusinessPanel({ b, states }: { b: Biz; states: { code: string; name: string }[] }) {
  const v = b.v;
  const set = (patch: Partial<BusinessConfig>) => {
    b.setV({ ...v, ...patch });
    if (b.save.error) b.save.reset();
  };
  const err = readBizError(b.save.error);
  const fe = err.fields;
  const fieldErr = (k: keyof BusinessConfig) =>
    fe[k] ? (
      <p className="ad-field-err" id={`bz-${k}-err`} role="alert">
        {fe[k]}
      </p>
    ) : null;
  const described = (k: keyof BusinessConfig) => ({
    "aria-invalid": fe[k] ? true : undefined,
    "aria-describedby": fe[k] ? `bz-${k}-err` : undefined,
  });

  return (
    <Panel
      title="Business details on receipts"
      sub="Printed on every receipt and invoice when it's issued. Changing them later doesn't rewrite receipts already issued."
    >
      <div className="ad-form">
        <Field label="Legal name" htmlFor="bz-legal_name" hint="The registered name of the business or person selling the plans.">
          <input id="bz-legal_name" type="text" maxLength={120} value={v.legal_name} onChange={(e) => set({ legal_name: e.target.value })} {...described("legal_name")} />
          {fieldErr("legal_name")}
        </Field>
        <Field label="Trade name" htmlFor="bz-trade_name" hint="Optional. The name customers know, if different.">
          <input id="bz-trade_name" type="text" maxLength={120} value={v.trade_name} onChange={(e) => set({ trade_name: e.target.value })} />
        </Field>
        <Field label="State" htmlFor="bz-state_code" hint="Where the business is registered.">
          <select id="bz-state_code" value={v.state_code} onChange={(e) => set({ state_code: e.target.value })} {...described("state_code")}>
            <option value="">Not set</option>
            {states.map((s) => (
              <option key={s.code} value={s.code}>
                {s.name} ({s.code})
              </option>
            ))}
          </select>
          {fieldErr("state_code")}
        </Field>
        <Field label="Address" htmlFor="bz-address" wide hint="As it should appear on receipts. Up to 500 characters; line breaks are kept.">
          <textarea id="bz-address" rows={3} maxLength={500} value={v.address} onChange={(e) => set({ address: e.target.value })} {...described("address")} />
          {fieldErr("address")}
        </Field>
        <Field label="Support email" htmlFor="bz-support_email" hint="Printed on receipts.">
          <input id="bz-support_email" type="email" maxLength={120} value={v.support_email} onChange={(e) => set({ support_email: e.target.value })} {...described("support_email")} />
          {fieldErr("support_email")}
        </Field>
        <Field label="Support phone" htmlFor="bz-support_phone" hint="Optional.">
          <input id="bz-support_phone" type="tel" maxLength={30} value={v.support_phone} onChange={(e) => set({ support_phone: e.target.value })} {...described("support_phone")} />
          {fieldErr("support_phone")}
        </Field>
        <Field
          label="Number prefix"
          htmlFor="bz-invoice_prefix"
          hint={
            <>
              1 to 6 capital letters or digits. Receipts are numbered R{v.invoice_prefix || "…"}2627-00001 and tax invoices{" "}
              {v.invoice_prefix || "…"}2627-00001 (2627 is the financial year).
            </>
          }
        >
          <input
            id="bz-invoice_prefix"
            type="text"
            maxLength={6}
            autoCapitalize="characters"
            spellCheck={false}
            value={v.invoice_prefix}
            onChange={(e) => set({ invoice_prefix: e.target.value.toUpperCase() })}
            {...described("invoice_prefix")}
          />
          {fieldErr("invoice_prefix")}
        </Field>
      </div>

      <div className="ad-gst">
        <h3 className="ad-h3">GST</h3>
        <p className="ad-note ad-gst-note">
          The GST rate, SAC code and GSTIN must come from your own GST registration or your accountant. Landed doesn't suggest any of
          them. While GST is off, buyers get a payment receipt, not a tax invoice.
        </p>
        <div className="ad-form">
          <div className="ad-field ad-field-wide">
            <span className="ad-field-label">Tax invoices</span>
            <Switch
              checked={v.gst_enabled}
              onChange={(x) => set({ gst_enabled: x })}
              label={v.gst_enabled ? "On: issue GST tax invoices" : "Off: issue payment receipts"}
            />
            {fieldErr("gst_enabled")}
          </div>
          {v.gst_enabled && (
            <>
              <Field label="GSTIN" htmlFor="bz-gstin" hint="15 characters. Checked for format, the check character and the state.">
                <input
                  id="bz-gstin"
                  type="text"
                  maxLength={15}
                  autoCapitalize="characters"
                  spellCheck={false}
                  value={v.gstin}
                  onChange={(e) => set({ gstin: e.target.value.toUpperCase().replace(/\s/g, "") })}
                  {...described("gstin")}
                />
                {fieldErr("gstin")}
              </Field>
              <Field label="GST rate" htmlFor="bz-gst_rate_percent" hint="From your registration. More than 0, up to 28.">
                <div className="ad-unit has-post">
                  <input
                    id="bz-gst_rate_percent"
                    type="number"
                    min={0}
                    max={28}
                    step="any"
                    placeholder="Rate"
                    value={v.gst_rate_percent ?? ""}
                    onChange={(e) => set({ gst_rate_percent: rate(e.target.value) })}
                    {...described("gst_rate_percent")}
                  />
                  <span className="post">%</span>
                </div>
                {fieldErr("gst_rate_percent")}
              </Field>
              <Field label="SAC code" htmlFor="bz-sac_code" hint="6 digits, for the service you sell.">
                <input
                  id="bz-sac_code"
                  type="text"
                  inputMode="numeric"
                  maxLength={6}
                  value={v.sac_code}
                  onChange={(e) => set({ sac_code: e.target.value.replace(/\D/g, "") })}
                  {...described("sac_code")}
                />
                {fieldErr("sac_code")}
              </Field>
              <div className="ad-field ad-field-wide">
                <span className="ad-field-label" id="bz-incl-l">
                  Plan prices
                </span>
                <Seg
                  label="Plan prices"
                  value={v.prices_include_gst ? "incl" : "excl"}
                  onChange={(x) => set({ prices_include_gst: x === "incl" })}
                  options={[
                    { value: "incl", label: "Include GST" },
                    { value: "excl", label: "GST added at checkout" },
                  ]}
                />
                <p className="ad-hint">
                  {v.prices_include_gst
                    ? "Buyers pay the plan price you set; the invoice shows how much of it is GST."
                    : "Buyers pay the plan price plus GST at the rate above."}
                </p>
              </div>
            </>
          )}
        </div>
      </div>
      <SaveBar saving={b.save.saving} error={err.text} saved={b.save.saved} dirty={b.dirty} onSave={() => void b.commit()} />
    </Panel>
  );
}
