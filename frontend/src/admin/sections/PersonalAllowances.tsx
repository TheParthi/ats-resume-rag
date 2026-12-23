// Per-person allowance overrides (backend: user_quota_overrides via /admin/users/{id}/quotas). An override wins over
// the plan or free tier for one feature and keeps counting in the same usage bucket. Every change is audited.
import { useState } from "react";
import { useLoad, useSave } from "../api";
import { Empty, Field, LoadError, Loading, n, Panel, SaveBar, Switch } from "../ui";

type Override = { feature: string; limit_value: number | null; period: string | null; disabled: number; note: string | null; expires_at: number | null };
type Quotas = { overrides: Override[]; features: Record<string, string> };

export default function PersonalAllowances({ uid, onChange }: { uid: number; onChange: () => void }) {
  const { data, error, loading, reload } = useLoad<Quotas>(`/admin/users/${uid}/quotas`);
  const save = useSave();
  const [f, setF] = useState({ feature: "contact_search", limit: "" as string, period: "", disabled: false, note: "", days: "" });
  if (loading && !data) return <Loading label="Loading personal allowances" />;
  if (error || !data) return <LoadError error={error ?? "Couldn't load."} onRetry={reload} />;
  const label = (k: string) => data.features[k] ?? k;
  const done = () => {
    reload();
    onChange();
  };
  async function submit() {
    const limit = f.limit.trim() === "" ? null : Math.max(0, Math.floor(Number(f.limit)));
    const body = { feature: f.feature, limit: Number.isFinite(limit as number) || limit === null ? limit : null, disabled: f.disabled, period: f.period || null, note: f.note.trim(), expires_days: f.days.trim() ? Math.max(1, Math.floor(Number(f.days))) : null };
    if (await save.run(`/admin/users/${uid}/quotas`, "PUT", body, "Allowance saved.")) done();
  }
  return (
    <Panel title="Personal allowances" sub="Overrides the plan or free allowance for this person only. Empty limit = no limit. Every change goes in the audit log.">
      {data.overrides.length ? (
        <div className="ad-table-wrap">
          <table className="ad-table">
            <thead>
              <tr>
                <th scope="col">Feature</th>
                <th scope="col" className="num">Limit</th>
                <th scope="col">Period</th>
                <th scope="col">Note</th>
                <th scope="col">
                  <span className="ad-sr">Actions</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {data.overrides.map((o) => (
                <tr key={o.feature}>
                  <td>{label(o.feature)}</td>
                  <td className="num">{o.disabled ? "Turned off" : o.limit_value == null ? "No limit" : n(o.limit_value)}</td>
                  <td>
                    {o.period ?? "Plan's period"}
                    {o.expires_at && <span className="ad-cellsub">until {new Date(o.expires_at * 1000).toLocaleDateString()}</span>}
                  </td>
                  <td>{o.note ?? "—"}</td>
                  <td className="ad-actions-cell">
                    <button
                      type="button"
                      className="ad-linkbtn"
                      disabled={save.saving}
                      onClick={async () => {
                        if (await save.run(`/admin/users/${uid}/quotas/${o.feature}`, "DELETE", undefined, "Back to the plan's allowance.")) done();
                      }}
                    >
                      Remove
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <Empty>No personal allowances. This person has their plan's allowances.</Empty>
      )}
      <form
        className="ad-form"
        onSubmit={(e) => {
          e.preventDefault();
          void submit();
        }}
      >
        <Field label="Feature" htmlFor="pa-f">
          <select id="pa-f" value={f.feature} onChange={(e) => setF({ ...f, feature: e.target.value })}>
            {Object.entries(data.features).map(([k, v]) => (
              <option key={k} value={k}>
                {v}
              </option>
            ))}
          </select>
        </Field>
        <Field label="Limit" htmlFor="pa-l" hint="Empty = no limit.">
          <input id="pa-l" type="text" inputMode="numeric" placeholder="No limit" value={f.limit} onChange={(e) => setF({ ...f, limit: e.target.value.replace(/\D/g, "") })} />
        </Field>
        <Field label="Period" htmlFor="pa-p">
          <select id="pa-p" value={f.period} onChange={(e) => setF({ ...f, period: e.target.value })}>
            <option value="">Same as the plan</option>
            <option value="day">Per day</option>
            <option value="week">Per week</option>
            <option value="month">Per month</option>
            <option value="lifetime">In total</option>
          </select>
        </Field>
        <Field label="Ends after (days)" htmlFor="pa-d" hint="Empty = until removed.">
          <input id="pa-d" type="text" inputMode="numeric" value={f.days} onChange={(e) => setF({ ...f, days: e.target.value.replace(/\D/g, "") })} />
        </Field>
        <Field label="Note" htmlFor="pa-n" hint="Why — shown in the audit log.">
          <input id="pa-n" type="text" maxLength={200} value={f.note} onChange={(e) => setF({ ...f, note: e.target.value })} />
        </Field>
        <div className="ad-field">
          <Switch checked={!f.disabled} onChange={(x) => setF({ ...f, disabled: !x })} label={f.disabled ? "Feature turned off for this person" : "Feature on"} />
        </div>
        <SaveBar saving={save.saving} error={save.error} saved={save.saved} dirty={!save.saving} label="Save allowance" onSave={() => void submit()} />
      </form>
    </Panel>
  );
}
