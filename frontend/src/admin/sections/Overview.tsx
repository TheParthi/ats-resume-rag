import { Link } from "react-router-dom";
import { IconAlert } from "../../builder/icons";
import { IconCheck } from "../../components/icons";
import { money } from "../../auth/format";
import { useLoad, type Overview as O, type SettingsResponse } from "../api";
import { LoadError, Loading, Panel, SectionHead, n } from "../ui";

export default function Overview() {
  const { data, error, loading, reload } = useLoad<O>("/admin/overview");
  const settings = useLoad<SettingsResponse>("/admin/settings");

  const head = (
    <SectionHead
      title="Overview"
      sub="The site right now. Counts are for the last 24 hours unless a row says otherwise; times are UTC days."
      actions={
        <button type="button" className="btn" onClick={reload} disabled={loading}>
          {loading ? "Refreshing…" : "Refresh"}
        </button>
      }
    />
  );
  if (error && !data) return (<>{head}<LoadError error={error} onRetry={reload} /></>);
  if (!data) return (<>{head}<Loading /></>);

  const integ = settings.data?.integrations;
  const issues: { text: string; to?: string; link?: string }[] = [];
  if (data.maintenance) issues.push({ text: "Maintenance mode is on: visitors can't use the tools.", to: "/admin/system", link: "System" });
  if (!data.google_sign_in) issues.push({ text: "Google sign-in isn't configured on the server (GOOGLE_CLIENT_ID / SECRET), so nobody can sign in." });
  if (!data.billing.configured) issues.push({ text: "Razorpay isn't configured (RAZORPAY_KEY_ID / SECRET), so paid plans can't be sold." });
  else if (!data.billing.enabled) issues.push({ text: "Razorpay is configured but billing is switched off.", to: "/admin/system", link: "System" });
  if (integ && data.billing.configured && !integ.razorpay_webhook)
    issues.push({ text: "The Razorpay webhook secret is missing: payments only activate when the buyer's browser confirms them." });
  if (integ && !integ.groq_key && !integ.gemini_key) issues.push({ text: "No AI provider key is set: the AI tools will fail." });
  if (integ && !integ.rate_limits_on) issues.push({ text: "Rate limits are off on the server (RATE_LIMITS isn't 1).", to: "/admin/system", link: "System" });
  if (settings.data && !settings.data.owner_configured) issues.push({ text: "No owner is configured (OWNER_GOOGLE_SUB)." });
  if (data.server_errors_24h > 0) issues.push({ text: `${n(data.server_errors_24h)} server errors in the last 24 hours.`, to: "/admin/ops", link: "AI & operations" });

  const failRate = data.ai_24h.calls + data.ai_24h.failures > 0 ? Math.round((100 * data.ai_24h.failures) / (data.ai_24h.calls + data.ai_24h.failures)) : 0;

  return (
    <>
      {head}
      <dl className="ad-facts">
        <div className="ad-fact">
          <dt>Accounts</dt>
          <dd>
            {n(data.users.total)}
            <small>
              {n(data.users.active)} active, {n(data.users.suspended)} suspended, {n(data.users.deleted)} deleted
            </small>
          </dd>
        </div>
        <div className="ad-fact">
          <dt>New accounts</dt>
          <dd>
            {n(data.users.new_7d)}
            <small>
              in 7 days. {n(data.users.new_1d)} today, {n(data.users.new_30d)} in 30 days
            </small>
          </dd>
        </div>
        <div className="ad-fact">
          <dt>Active people</dt>
          <dd>
            {n(data.active.dau)}
            <small>
              today. {n(data.active.wau)} this week, {n(data.active.mau)} in 30 days
            </small>
          </dd>
        </div>
        <div className="ad-fact">
          <dt>Paying now</dt>
          <dd>
            {n(data.paying_users)}
            <small>people with a current plan</small>
          </dd>
        </div>
      </dl>

      <div className="ad-cols">
        <Panel title="Revenue, last 30 days" sub="Gross is what was paid; refunds are subtracted for net.">
          {data.revenue_30d.length === 0 ? (
            <p className="ad-empty">No payments in the last 30 days.</p>
          ) : (
            <div className="ad-table-wrap">
              <table className="ad-table">
                <thead>
                  <tr>
                    <th scope="col">Currency</th>
                    <th scope="col" className="num">Payments</th>
                    <th scope="col" className="num">Gross</th>
                    <th scope="col" className="num">Refunded</th>
                    <th scope="col" className="num">Net</th>
                  </tr>
                </thead>
                <tbody>
                  {data.revenue_30d.map((r) => (
                    <tr key={r.currency}>
                      <td>{r.currency}</td>
                      <td className="num">{n(r.n)}</td>
                      <td className="num">{money(r.gross, r.currency)}</td>
                      <td className="num">{money(r.refunded, r.currency)}</td>
                      <td className="num">
                        <strong>{money(r.gross - r.refunded, r.currency)}</strong>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Panel>

        <Panel title="Health, last 24 hours">
          <dl className="ad-facts">
            <div className="ad-fact">
              <dt>AI calls</dt>
              <dd>
                {n(data.ai_24h.calls)}
                <small>succeeded</small>
              </dd>
            </div>
            <div className={"ad-fact" + (data.ai_24h.failures > 0 ? " is-bad" : "")}>
              <dt>AI failures</dt>
              <dd>
                {n(data.ai_24h.failures)}
                <small>{failRate}% of AI calls</small>
              </dd>
            </div>
            <div className={"ad-fact" + (data.server_errors_24h > 0 ? " is-bad" : "")}>
              <dt>Server errors</dt>
              <dd>
                {n(data.server_errors_24h)}
                <small>5xx answers</small>
              </dd>
            </div>
          </dl>
        </Panel>
      </div>

      <Panel title="Needs attention">
        {issues.length === 0 ? (
          <ul className="ad-alerts">
            <li className="is-ok">
              <IconCheck width={18} height={18} /> Everything is configured and running.
            </li>
          </ul>
        ) : (
          <ul className="ad-alerts">
            {issues.map((i) => (
              <li key={i.text} className="is-warn">
                <IconAlert width={18} height={18} />
                <span>{i.text}</span>
                {i.to && <Link to={i.to}>{i.link}</Link>}
              </li>
            ))}
          </ul>
        )}
      </Panel>

      <Panel title="Feature use, last 24 hours" sub="Successful, counted uses only.">
        {data.usage_24h.length === 0 ? (
          <p className="ad-empty">No counted uses in the last 24 hours.</p>
        ) : (
          <div className="ad-table-wrap">
            <table className="ad-table">
              <thead>
                <tr>
                  <th scope="col">Feature</th>
                  <th scope="col" className="num">Uses</th>
                </tr>
              </thead>
              <tbody>
                {[...data.usage_24h]
                  .sort((a, b) => b.n - a.n)
                  .map((u) => (
                    <tr key={u.feature}>
                      <td>{settings.data?.features[u.feature]?.label ?? u.feature}</td>
                      <td className="num">{n(u.n)}</td>
                    </tr>
                  ))}
              </tbody>
            </table>
          </div>
        )}
      </Panel>
    </>
  );
}
