import { useEffect, useState } from "react";
import { useLoad, useSave, type SettingsResponse, type SettingsValues } from "../api";
import { LoadError, Loading, SaveBar, SectionHead, Switch } from "../ui";

type Feats = SettingsValues["features"];

export default function Features() {
  const { data, error, reload } = useLoad<SettingsResponse>("/admin/settings");
  const save = useSave();
  const [value, setValue] = useState<Feats | null>(null);
  const [initial, setInitial] = useState("");
  useEffect(() => {
    if (data) {
      setValue(data.values.features);
      setInitial(JSON.stringify(data.values.features));
    }
  }, [data]);

  const head = (
    <SectionHead
      title="Features"
      sub="Switch a feature off for everyone at once, paid plans included, for example while an AI provider is down. Visitors see your message instead."
    />
  );
  if (error && !data) return (<>{head}<LoadError error={error} onRetry={reload} /></>);
  if (!data || !value) return (<>{head}<Loading /></>);

  const dirty = JSON.stringify(value) !== initial;
  const offCount = Object.values(value).filter((f) => !f.enabled).length;

  return (
    <>
      {head}
      <p className="ad-note" style={{ margin: "-8px 0 14px" }}>
        {offCount === 0 ? "Every feature is on." : `${offCount} feature${offCount === 1 ? " is" : "s are"} off.`}
      </p>
      <ul className="ad-feats">
        {Object.entries(data.features).map(([key, meta]) => {
          const f = value[key] ?? { enabled: true, message: "" };
          return (
            <li key={key} className="ad-feat">
              <div className="ad-feat-text">
                <strong>
                  {meta.label}
                  {!meta.metered && <span className="ad-tag">not counted</span>}
                </strong>
                <p>{meta.help}</p>
              </div>
              <Switch checked={f.enabled} onChange={(v) => setValue({ ...value, [key]: { ...f, enabled: v } })} label={f.enabled ? "On" : "Off"} />
              {!f.enabled && (
                <div className="ad-feat-msg">
                  <label htmlFor={`ft-${key}`}>Message visitors see</label>
                  <input
                    id={`ft-${key}`}
                    type="text"
                    maxLength={300}
                    value={f.message}
                    placeholder="For example: Cover letters are paused while we fix a problem. Back soon."
                    onChange={(e) => setValue({ ...value, [key]: { ...f, message: e.target.value } })}
                  />
                  <p className="ad-hint">Optional. Without one, visitors see "{meta.label} is turned off right now."</p>
                </div>
              )}
            </li>
          );
        })}
      </ul>
      <SaveBar
        saving={save.saving}
        error={save.error}
        saved={save.saved}
        dirty={dirty}
        onSave={async () => {
          const r = await save.run<{ value: Feats }>("/admin/settings/features", "PUT", value, "Saved. Applies from the next request.");
          if (r) {
            setValue(r.value);
            setInitial(JSON.stringify(r.value));
          }
        }}
      />
    </>
  );
}
