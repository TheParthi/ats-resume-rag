import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { fractionDigits, money, toMajor, toMinor } from "../../auth/format";
import AllowanceEditor from "../AllowanceEditor";
import { useLoad, useSave, type AdminPlan, type Allowance, type SettingsResponse } from "../api";
import { IconBack } from "../icons";
import { Field, LoadError, Loading, Panel, SaveBar, SectionHead, Switch } from "../ui";

interface Form {
  code: string;
  name: string;
  description: string;
  price: string;
  currency: string;
  period_days: string;
  active: boolean;
  sort: string;
  allowances: Record<string, Allowance>;
}

const EMPTY: Form = { code: "", name: "", description: "", price: "", currency: "INR", period_days: "30", active: false, sort: "0", allowances: {} };

function fromPlan(p: AdminPlan): Form {
  return {
    code: p.code,
    name: p.name,
    description: p.description,
    price: toMajor(p.price_minor, p.currency),
    currency: p.currency,
    period_days: String(p.period_days),
    active: p.active,
    sort: String(p.sort),
    allowances: p.allowances,
  };
}

export default function PlanEdit() {
  const { id } = useParams();
  const isNew = !id;
  const navigate = useNavigate();
  const plans = useLoad<{ plans: AdminPlan[] }>(isNew ? null : "/admin/plans");
  const settings = useLoad<SettingsResponse>("/admin/settings");
  const save = useSave();
  const plan = plans.data?.plans.find((p) => String(p.id) === id) ?? null;
  const [form, setForm] = useState<Form | null>(isNew ? EMPTY : null);
  const [initial, setInitial] = useState<string>(JSON.stringify(EMPTY));

  useEffect(() => {
    if (plan) {
      const f = fromPlan(plan);
      setForm(f);
      setInitial(JSON.stringify(f));
    }
  }, [plan]);

  const dirty = form ? JSON.stringify(form) !== initial : false;
  const priceMinor = form ? toMinor(form.price, form.currency) : null;
  const problems = useMemo(() => {
    if (!form) return [];
    const out: string[] = [];
    if (isNew && !/^[a-z0-9][a-z0-9-]{1,39}$/.test(form.code)) out.push("Code: 2 to 40 lowercase letters, digits or dashes.");
    if (!form.name.trim()) out.push("Name is needed.");
    if (priceMinor === null || priceMinor < 100) out.push(`Price must be at least ${money(100, /^[A-Z]{3}$/.test(form.currency) ? form.currency : "INR")}.`);
    if (!/^[A-Z]{3}$/.test(form.currency)) out.push("Currency: a 3-letter code such as INR.");
    const d = Number(form.period_days);
    if (!Number.isInteger(d) || d < 1 || d > 3650) out.push("Length: 1 to 3650 days.");
    return out;
  }, [form, isNew, priceMinor]);

  const back = (
    <Link to="/admin/plans" className="ad-back">
      <IconBack width={16} height={16} /> All plans
    </Link>
  );
  if (!isNew && plans.error && !plans.data) return (<>{back}<LoadError error={plans.error} onRetry={plans.reload} /></>);
  if (!isNew && plans.data && !plan) return (<>{back}<SectionHead title="Plan not found" sub="It may have been removed. Go back to the list." /></>);
  if (!form || !settings.data) {
    if (settings.error) return (<>{back}<LoadError error={settings.error} onRetry={settings.reload} /></>);
    return (<>{back}<Loading /></>);
  }

  const up = (patch: Partial<Form>) => setForm((f) => ({ ...(f as Form), ...patch }));
  const digits = /^[A-Z]{3}$/.test(form.currency) ? fractionDigits(form.currency) : 2;

  async function submit() {
    if (!form || problems.length) return;
    const body = {
      code: form.code.trim(),
      name: form.name.trim(),
      description: form.description.trim(),
      price_minor: priceMinor,
      currency: form.currency,
      period_days: Number(form.period_days),
      active: form.active,
      sort: Number(form.sort) || 0,
      allowances: form.allowances,
    };
    const r = await save.run<AdminPlan>(isNew ? "/admin/plans" : `/admin/plans/${id}`, isNew ? "POST" : "PUT", body, isNew ? "Plan created" : "Saved. Current subscribers already have the new allowances.");
    if (r) {
      const f = fromPlan(r);
      setForm(f);
      setInitial(JSON.stringify(f));
      if (isNew) navigate(`/admin/plans/${r.id}`, { replace: true });
    }
  }

  return (
    <>
      {back}
      <SectionHead
        title={isNew ? "New plan" : form.name || "Plan"}
        sub={
          isNew
            ? "Create it hidden, check it, then switch it on for sale."
            : `${plan?.active_subscriptions ?? 0} people are on this plan now.`
        }
      />

      <Panel title="Details">
        <div className="ad-form">
          <Field label="Code" htmlFor="pl-code" hint={isNew ? "Lowercase, digits and dashes, e.g. pro-monthly. Can't be changed later: payments refer to it." : "Can't be changed: payments refer to it."}>
            <input id="pl-code" type="text" value={form.code} disabled={!isNew} onChange={(e) => up({ code: e.target.value.toLowerCase() })} maxLength={40} className="ad-mono" />
          </Field>
          <Field label="Name" htmlFor="pl-name" hint="Shown to buyers and on receipts.">
            <input id="pl-name" type="text" value={form.name} onChange={(e) => up({ name: e.target.value })} maxLength={60} placeholder="Pro (30 days)" />
          </Field>
          <Field label="Description" htmlFor="pl-desc" wide hint="One or two sentences on the pricing page. Optional.">
            <textarea id="pl-desc" rows={2} value={form.description} onChange={(e) => up({ description: e.target.value })} maxLength={500} />
          </Field>
          <Field label="Price" htmlFor="pl-price" hint={`In ${form.currency || "the currency"}, whole units (not paise). ` + (isNew ? "Minimum 1.00." : "A new price applies to new purchases only; people who already paid keep their plan.")}>
            <div className="ad-unit has-post">
              <input
                id="pl-price"
                type="text"
                inputMode="decimal"
                value={form.price}
                onChange={(e) => up({ price: e.target.value })}
                placeholder={digits ? "199.00" : "199"}
                aria-invalid={form.price !== "" && (priceMinor === null || priceMinor < 100)}
              />
              <span className="post">{form.currency}</span>
            </div>
          </Field>
          <Field label="Currency" htmlFor="pl-cur" hint="Razorpay account currency. Usually INR.">
            <input id="pl-cur" type="text" value={form.currency} maxLength={3} onChange={(e) => up({ currency: e.target.value.toUpperCase() })} />
          </Field>
          <Field label="Length" htmlFor="pl-days" hint="How long one purchase lasts.">
            <div className="ad-unit has-post">
              <input id="pl-days" type="number" min={1} max={3650} value={form.period_days} onChange={(e) => up({ period_days: e.target.value })} />
              <span className="post">days</span>
            </div>
          </Field>
          <Field label="Order on the pricing page" htmlFor="pl-sort" hint="Lower numbers come first.">
            <input id="pl-sort" type="number" min={0} max={1000} value={form.sort} onChange={(e) => up({ sort: e.target.value })} />
          </Field>
          <div className="ad-field">
            <span className="ad-field-label">On sale</span>
            <Switch checked={form.active} onChange={(v) => up({ active: v })} label={form.active ? "Shown on the pricing page" : "Hidden from the pricing page"} />
            <p className="ad-hint">Hiding a plan stops new purchases; people on it keep it until it ends.</p>
          </div>
        </div>
      </Panel>

      <Panel
        title="Allowances"
        sub="Switch on the features this plan changes. Features left out stay on the Free allowance. Changes here apply to everyone on the plan straight away."
      >
        <AllowanceEditor
          idPrefix="pl"
          mode="plan"
          features={settings.data.features}
          value={form.allowances}
          onChange={(allowances) => up({ allowances })}
          compare={{ label: "Free", values: settings.data.values.tiers.free }}
        />
        <p className="ad-note">"Length of the plan" counts uses for the whole plan, from the day it starts.</p>
      </Panel>

      {problems.length > 0 && dirty && (
        <ul className="ad-problems" role="status">
          {problems.map((p) => (
            <li key={p}>{p}</li>
          ))}
        </ul>
      )}
      <SaveBar
        saving={save.saving}
        error={save.error}
        saved={save.saved}
        dirty={dirty}
        blocked={problems.length > 0}
        onSave={submit}
        label={isNew ? "Create plan" : "Save plan"}
        note={problems.length ? "Fix the items above to save." : undefined}
      />
    </>
  );
}
