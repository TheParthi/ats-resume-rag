import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import Dialog from "../../components/Dialog";
import { IconAlert } from "../../builder/icons";
import { IconCheck } from "../../components/icons";
import { useLoad, useSave, type BusinessConfig, type SettingsResponse, type SettingsValues } from "../api";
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
  const [confirmMaint, setConfirmMaint] = useState(false);

  const head = <SectionHead title="System" sub="Limits that protect the server, maintenance mode, sign-in and billing switches, and what the server has been set up with." />;
  if (error && !data) return (<>{head}<LoadError error={error} onRetry={reload} /></>);
  if (!data || !rl.v || !mt.v || !au.v || !bi.v || !gu.v || !bz.v) return (<>{head}<Loading /></>);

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

      <Panel title="Billing" sub={data.integrations.razorpay ? "Razorpay is configured on the server." : "Razorpay isn't configured on the server, so switching billing on has no effect yet."}>
        <div className="ad-form">
          <div className="ad-field">
            <span className="ad-field-label">Paid plans</span>
            <Switch checked={bi.v.enabled} onChange={(x) => bi.setV({ ...bi.v, enabled: x })} label={bi.v.enabled ? "On sale" : "Not on sale"} />
          </div>
          <Field label="Name on the payment screen" htmlFor="bi-name" hint="Shown in Razorpay Checkout. 1 to 40 characters.">
            <input id="bi-name" type="text" maxLength={40} value={bi.v.statement_name} onChange={(e) => bi.setV({ ...bi.v, statement_name: e.target.value })} />
          </Field>
        </div>
        <SaveBar saving={bi.save.saving} error={bi.save.error} saved={bi.save.saved} dirty={bi.dirty} onSave={() => void bi.commit()} />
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
