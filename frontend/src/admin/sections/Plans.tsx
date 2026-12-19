import { Link } from "react-router-dom";
import { allowanceText, money } from "../../auth/format";
import { useLoad, type AdminPlan, type SettingsResponse } from "../api";
import { Empty, LoadError, Loading, SectionHead, Status, n } from "../ui";

export default function Plans() {
  const { data, error, reload } = useLoad<{ plans: AdminPlan[] }>("/admin/plans");
  const settings = useLoad<SettingsResponse>("/admin/settings");
  const label = (f: string) => settings.data?.features[f]?.label ?? f;

  return (
    <>
      <SectionHead
        title="Plans"
        sub="Paid plans people can buy. A plan's price affects only new purchases; its allowances apply to everyone on it at once."
        actions={
          <Link to="/admin/plans/new" className="btn ad-btn-ink">
            New plan
          </Link>
        }
      />
      {error && !data ? (
        <LoadError error={error} onRetry={reload} />
      ) : !data ? (
        <Loading />
      ) : data.plans.length === 0 ? (
        <Empty>No plans yet. Create one, then switch it on for sale when it's ready.</Empty>
      ) : (
        <div className="ad-table-wrap">
          <table className="ad-table">
            <thead>
              <tr>
                <th scope="col">Plan</th>
                <th scope="col">On sale</th>
                <th scope="col" className="num">Price</th>
                <th scope="col" className="num">Length</th>
                <th scope="col">What it changes</th>
                <th scope="col" className="num">People on it</th>
                <th scope="col" className="num">Order</th>
              </tr>
            </thead>
            <tbody>
              {data.plans.map((p) => {
                const changes = Object.entries(p.allowances);
                return (
                  <tr key={p.id}>
                    <td>
                      <Link className="ad-rowlink" to={`/admin/plans/${p.id}`}>
                        {p.name}
                      </Link>
                      <span className="ad-cellsub ad-mono">{p.code}</span>
                    </td>
                    <td>
                      <Status value={p.active ? "active" : "cancelled"} label={p.active ? "On sale" : "Hidden"} />
                    </td>
                    <td className="num">{money(p.price_minor, p.currency)}</td>
                    <td className="num">{p.period_days} days</td>
                    <td>
                      {changes.length === 0 ? (
                        <span className="muted">Nothing yet: same as Free</span>
                      ) : (
                        <ul className="ad-details">
                          {changes.slice(0, 4).map(([f, a]) => (
                            <li key={f}>
                              <b>{label(f)}:</b> {allowanceText(a)}
                            </li>
                          ))}
                          {changes.length > 4 && <li className="muted">and {changes.length - 4} more</li>}
                        </ul>
                      )}
                    </td>
                    <td className="num">{n(p.active_subscriptions)}</td>
                    <td className="num">{p.sort}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}
