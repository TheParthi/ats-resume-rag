import { useEffect, useState } from "react";
import AllowanceEditor from "../AllowanceEditor";
import { useLoad, useSave, type SettingsResponse, type SettingsValues } from "../api";
import { LoadError, Loading, SaveBar, SectionHead, Seg } from "../ui";

type Tiers = SettingsValues["tiers"];

/** The entitlement rules from backend/app/saas/entitlements.py, in plain words. */
export function EntitlementRules() {
  return (
    <aside className="ad-rules" aria-labelledby="ad-rules-h">
      <h2 id="ad-rules-h">How allowances work</h2>
      <ol>
        <li>
          <strong>Who is counted.</strong> Signed-in people by account. Deleting an account and signing up again does not
          give a fresh allowance. Guests by a hash of their network address, which is shared by everyone on the same Wi-Fi
          or office network, so keep guest numbers small.
        </li>
        <li>
          <strong>Which allowance applies.</strong> A paid plan that lists the feature uses the plan's allowance, counted from
          zero for that plan. Otherwise signed-in people use Free and guests use Guest.
        </li>
        <li>
          <strong>Resets</strong> happen at midnight UTC (5:30 am in India): daily, weekly on Monday, monthly on the 1st.
          "Every N days" counts from the day the account was created. Lifetime never resets.
        </li>
        <li>
          <strong>Changes apply on the next request.</strong> Raising a limit gives the extra uses at once. Lowering it
          below what someone has used blocks them until the next reset; nothing already used is taken back. Changing the
          reset re-counts uses inside the new window. Switching a feature off (Features) blocks everyone, paid plans too.
        </li>
        <li>
          <strong>One use</strong> is one successful request. Failed requests (AI down, bad input, server error) are not
          charged, and a retried request isn't charged twice.
        </li>
      </ol>
    </aside>
  );
}

export default function Allowances() {
  const { data, error, reload } = useLoad<SettingsResponse>("/admin/settings");
  const save = useSave();
  const [tier, setTier] = useState<"free" | "guest">("free");
  const [value, setValue] = useState<Tiers | null>(null);
  const [initial, setInitial] = useState("");

  useEffect(() => {
    if (data) {
      setValue(data.values.tiers);
      setInitial(JSON.stringify(data.values.tiers));
    }
  }, [data]);

  const head = (
    <SectionHead
      title="Free & guest allowances"
      sub="What people get without a paid plan. Guests haven't signed in; Free is every signed-in account. Paid plans override these feature by feature."
    />
  );
  if (error && !data) return (<>{head}<LoadError error={error} onRetry={reload} /></>);
  if (!data || !value) return (<>{head}<Loading /></>);

  const dirty = JSON.stringify(value) !== initial;
  const other = tier === "free" ? "guest" : "free";

  return (
    <>
      {head}
      <div className="ad-split">
        <div>
          <div className="ad-toolbar">
            <Seg
              label="Which allowance"
              value={tier}
              onChange={setTier}
              options={[
                { value: "free", label: "Free (signed in)" },
                { value: "guest", label: "Guest (not signed in)" },
              ]}
            />
          </div>
          <AllowanceEditor
            key={tier}
            idPrefix={`tier-${tier}`}
            mode="tier"
            features={data.features}
            value={value[tier]}
            onChange={(v) => setValue({ ...value, [tier]: v })}
            compare={{ label: other === "free" ? "Free" : "Guest", values: value[other] }}
          />
          <SaveBar
            saving={save.saving}
            error={save.error}
            saved={save.saved}
            dirty={dirty}
            note="Saves both Free and Guest together."
            onSave={async () => {
              const r = await save.run<{ value: Tiers }>("/admin/settings/tiers", "PUT", value, "Saved. Applies from the next request.");
              if (r) {
                setValue(r.value);
                setInitial(JSON.stringify(r.value));
              }
            }}
          />
        </div>
        <EntitlementRules />
      </div>
    </>
  );
}
