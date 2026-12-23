// API keys for the services Landed calls (backend/app/saas/integrations.py). Write-only: a saved secret is
// never sent back, only its last four characters, so this screen has nothing to reveal.
import { useState } from "react";
import Dialog from "../../components/Dialog";
import { IconAlert } from "../../builder/icons";
import { IconCheck } from "../../components/icons";
import { ago, dateTime } from "../../auth/format";
import { useAdminCall, useLoad, useSave, type IntegrationKey, type IntegrationsResponse } from "../api";
import { LoadError, Loading, Panel, SectionHead, Status } from "../ui";

/** What each service is for, in the owner's terms. */
const ABOUT: Record<string, string> = {
  groq: "One of the two AI providers. Which one is tried first is set in AI & operations.",
  gemini: "The other AI provider, used first or as the fallback depending on AI & operations.",
  razorpay: "Takes payments for paid plans. The webhook secret lets a plan start even if the buyer closes the tab before returning.",
  jsearch: "Job listings for Job search. The monthly call budget stops searches before the RapidAPI quota runs out.",
  adzuna: "Job listings for Job search.",
  jooble: "Job listings for Job search.",
  careerjet: "Job listings for Job search.",
  reddit: "Career stories on Pulse.",
  apollo: "Extra recruiter and HR contacts when Hunter finds too few. Users never see the name. Searching people is free; each email revealed costs about 1 Apollo credit.",
};

/** Services with a safe test call (the backend has none for the others). */
const TESTABLE: Record<string, string> = {
  groq: "Makes one real request to Groq with the saved key: it lists the available models. No AI is run and nothing is charged.",
  gemini: "Makes one real request to Google with the saved key: it lists the available models. No AI is run and nothing is charged.",
  razorpay: "Makes one real request to Razorpay with the saved keys: it reads one order. Nothing is charged. The result says whether these are test or live keys.",
  hunter: "Makes one real request to Hunter with the saved key: it reads the account's usage. No search is made and no credit is used.",
  headcount: "Makes one real request to Headcount Labs with the saved key: it counts jobs. No job records are charged.",
};

const SOURCE: Record<IntegrationKey["source"], { tone: string; label: string; text: string }> = {
  admin: { tone: "key_admin", label: "Saved here", text: "Encrypted in the database. Overrides the same key in the server's .env." },
  env: { tone: "key_env", label: "From the server's .env", text: "Saving a value here overrides it without touching the .env file." },
  none: { tone: "key_none", label: "Not set", text: "Not set here or in the server's .env." },
  unreadable: {
    tone: "key_unreadable",
    label: "Can't be read",
    text: "This key was saved while the server had a different APP_SECRET, so it can't be decrypted now. The server is using the .env value, if there is one. Enter the key again to replace it.",
  },
};

function KeyRow({ k, onChange }: { k: IntegrationKey; onChange: (k: IntegrationKey) => void }) {
  const save = useSave();
  const remove = useSave();
  const [typed, setTyped] = useState("");
  const [confirm, setConfirm] = useState(false);
  const id = `key-${k.name}`;
  const src = SOURCE[k.source];
  const value = typed.trim();
  const canSave = value.length > 0 && !save.saving;

  async function submit() {
    if (!canSave) return;
    remove.reset();
    const r = await save.run<{ key: IntegrationKey }>(`/admin/integrations/${k.name}`, "PUT", { value }, "Saved. Used from the next request.");
    if (r) {
      setTyped("");
      onChange(r.key);
    }
  }

  async function doRemove() {
    save.reset();
    const r = await remove.run<{ key: IntegrationKey }>(`/admin/integrations/${k.name}`, "DELETE", undefined, "Removed. The server's .env value applies again.");
    if (r) {
      setConfirm(false);
      onChange(r.key);
    }
  }

  const msg = save.error ?? remove.error;
  const ok = save.saved ?? remove.saved;

  return (
    <li className="ad-key">
      <div className="ad-key-text">
        <strong>{k.label}</strong>
        <span className="ad-cellsub ad-mono">{k.name}</span>
        <p className="ad-key-state">
          <Status value={src.tone} label={src.label} />
          {k.source === "admin" && k.last4 && <span className="ad-key-meta">Ends in {k.last4}</span>}
          {k.updated_at && (
            <span className="ad-key-meta" title={dateTime(k.updated_at)}>
              Saved {ago(k.updated_at)}
            </span>
          )}
          {!k.secret && k.value && (
            <span className="ad-key-meta">
              Current value: <span className="ad-mono">{k.value}</span>
            </span>
          )}
        </p>
        {k.source !== "none" && <p className={"ad-hint" + (k.source === "unreadable" ? " ad-key-warn" : "")}>{src.text}</p>}
      </div>
      <form
        className="ad-key-form"
        onSubmit={(e) => {
          e.preventDefault();
          void submit();
        }}
      >
        <label htmlFor={id} className="ad-sr">
          {k.source === "none" ? k.label : `New ${k.label}`}
        </label>
        <input
          id={id}
          type={k.secret ? "password" : "text"}
          inputMode={k.name === "JSEARCH_MONTHLY_BUDGET" ? "numeric" : undefined}
          autoComplete="off"
          spellCheck={false}
          maxLength={500}
          placeholder={k.source === "none" ? (k.secret ? "Paste the key" : "Enter the value") : k.secret ? "Paste a new key to replace it" : "Enter a new value"}
          value={typed}
          onChange={(e) => {
            setTyped(e.target.value);
            if (save.error) save.reset();
          }}
          aria-describedby={msg ? `${id}-msg` : undefined}
          aria-invalid={save.error ? true : undefined}
        />
        <button type="submit" className="btn ad-btn-ink" disabled={!canSave}>
          {save.saving ? "Saving…" : "Save"}
        </button>
        {(k.source === "admin" || k.source === "unreadable") && (
          <button type="button" className="btn ad-btn-danger" onClick={() => setConfirm(true)} disabled={remove.saving}>
            Remove…
          </button>
        )}
        <div className="ad-save-msg ad-key-msg" aria-live="polite" id={`${id}-msg`}>
          {msg ? (
            <span className="ad-save-err" role="alert">
              <IconAlert width={16} height={16} /> {msg}
            </span>
          ) : ok ? (
            <span className="ad-save-ok">
              <IconCheck width={16} height={16} /> {ok}
            </span>
          ) : null}
        </div>
      </form>
      <Dialog
        open={confirm}
        onClose={() => {
          if (remove.saving) return;
          remove.reset();
          setConfirm(false);
        }}
        dismissable={!remove.saving}
        tone="danger"
        title={`Remove the saved ${k.label}?`}
        actions={
          <>
            <button type="button" className="btn" onClick={() => setConfirm(false)} disabled={remove.saving}>
              Keep it
            </button>
            <button type="button" className="btn btn-danger" onClick={doRemove} disabled={remove.saving}>
              {remove.saving ? "Removing…" : "Remove key"}
            </button>
          </>
        }
      >
        <p>
          The key saved here is deleted. From the next request the server uses <span className="ad-mono">{k.name}</span> from its .env
          file if it is set there. If it isn't, anything that needs this key stops working until a key is saved again.
        </p>
        {remove.error && (
          <p className="ad-dlg-error" role="alert">
            {remove.error}
          </p>
        )}
      </Dialog>
    </li>
  );
}

type TestState = { running: boolean; result: { ok: boolean | null; detail: string } | null; error: string | null };

function TestButton({ group, label }: { group: string; label: string }) {
  const api = useAdminCall();
  const [s, setS] = useState<TestState>({ running: false, result: null, error: null });
  async function run() {
    setS({ running: true, result: null, error: null });
    const r = await api<{ ok: boolean | null; detail: string }>(`/admin/integrations/test/${group}`, { method: "POST" });
    setS(r.ok ? { running: false, result: r.data, error: null } : { running: false, result: null, error: r.detail });
  }
  const res = s.result;
  const live = !!res?.ok && /LIVE/.test(res.detail);
  return (
    <div className="ad-key-test">
      <button type="button" className="btn" onClick={run} disabled={s.running} aria-describedby={`test-${group}-note`}>
        {s.running ? "Testing…" : "Test connection"}
      </button>
      <div className="ad-save-msg" aria-live="polite">
        {s.error ? (
          <span className="ad-save-err" role="alert">
            <IconAlert width={16} height={16} /> The test didn't run. {s.error}
          </span>
        ) : res?.ok ? (
          <span className="ad-save-ok">
            <IconCheck width={16} height={16} /> {label}: {res.detail}
          </span>
        ) : res && res.ok === false ? (
          <span className="ad-save-err">
            <IconAlert width={16} height={16} /> {label}: {res.detail}
          </span>
        ) : res ? (
          <span className="ad-save-idle">{res.detail}</span>
        ) : null}
        {live && <Status value="live" label="Live keys: payments take real money" />}
      </div>
    </div>
  );
}

export default function Keys() {
  const { data, error, reload, setData } = useLoad<IntegrationsResponse>("/admin/integrations");
  const head = (
    <SectionHead
      title="API keys"
      sub="Keys for the services Landed calls. A key saved here is encrypted, overrides the same key in the server's .env file, and is used from the next request. Saved keys are never shown again, only their last four characters."
    />
  );
  if (error && !data) return (<>{head}<LoadError error={error} onRetry={reload} /></>);
  if (!data) return (<>{head}<Loading label="Loading API keys" /></>);

  const update = (k: IntegrationKey) => setData({ ...data, keys: data.keys.map((x) => (x.name === k.name ? k : x)) });
  const groups = Object.entries(data.groups).map(([g, label]) => ({ g, label, keys: data.keys.filter((k) => k.group === g) }));

  return (
    <>
      {head}
      <p className="ad-note ad-key-lead">
        Google sign-in keys aren't managed here. They are set in the server's .env file, because they're needed to sign in to this
        panel in the first place.
      </p>
      {groups.map(({ g, label, keys }) =>
        keys.length === 0 ? null : (
          <Panel key={g} title={label} sub={ABOUT[g]}>
            {TESTABLE[g] && (
              <div className="ad-key-testrow">
                <p className="ad-note" id={`test-${g}-note`}>
                  {TESTABLE[g]} It checks the keys already saved, not what's typed below.
                </p>
                <TestButton group={g} label={label.split(" (")[0]} />
              </div>
            )}
            <ul className="ad-keys">
              {keys.map((k) => (
                <KeyRow key={k.name} k={k} onChange={update} />
              ))}
            </ul>
          </Panel>
        ),
      )}
    </>
  );
}
