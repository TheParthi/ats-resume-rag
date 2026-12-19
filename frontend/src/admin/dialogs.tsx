// Confirmations for actions that change someone's account or money. Each shows what will happen,
// disables itself while the request runs, and shows the backend's own message if it refuses.
import { useState, type ReactNode } from "react";
import Dialog from "../components/Dialog";
import { fractionDigits, money, toMinor } from "../auth/format";
import { useSave, type Payment, type Subscription } from "./api";

/** Confirm, optionally with a reason field. `onDone` runs after the backend said yes. */
export function ConfirmAction({
  open,
  onClose,
  onDone,
  title,
  children,
  path,
  body,
  confirmLabel,
  reason,
  danger = false,
}: {
  open: boolean;
  onClose: () => void;
  onDone: () => void;
  title: string;
  children: ReactNode;
  path: string;
  body?: Record<string, unknown>;
  confirmLabel: string;
  /** Ask for a reason (sent as body.reason). */
  reason?: { label: string; required?: boolean; placeholder?: string };
  danger?: boolean;
}) {
  const save = useSave();
  const [why, setWhy] = useState("");
  const close = () => {
    if (save.saving) return;
    setWhy("");
    save.reset();
    onClose();
  };
  const go = async () => {
    const r = await save.run(path, "POST", reason ? { ...body, reason: why.trim() } : (body ?? {}));
    if (r) {
      setWhy("");
      onDone();
    }
  };
  const blocked = !!reason?.required && why.trim().length < 3;
  return (
    <Dialog
      open={open}
      onClose={close}
      title={title}
      tone={danger ? "danger" : "default"}
      dismissable={!save.saving}
      actions={
        <>
          <button type="button" className="btn" onClick={close} disabled={save.saving}>
            Cancel
          </button>
          <button type="button" className={"btn " + (danger ? "btn-danger" : "ad-btn-ink")} onClick={go} disabled={save.saving || blocked}>
            {save.saving ? "Working…" : confirmLabel}
          </button>
        </>
      }
    >
      <div className="ad-dlg-form">
        <div>{children}</div>
        {reason && (
          <div>
            <label htmlFor="ad-reason">{reason.label}</label>
            <textarea
              id="ad-reason"
              rows={3}
              maxLength={300}
              value={why}
              placeholder={reason.placeholder}
              onChange={(e) => setWhy(e.target.value)}
              data-autofocus
            />
            <p className="ad-hint">
              {reason.required ? "Required, at least 3 characters. " : "Optional. "}Saved in the audit log.
            </p>
          </div>
        )}
        {save.error && (
          <p className="ad-dlg-error" role="alert">
            {save.error}
          </p>
        )}
      </div>
    </Dialog>
  );
}

export function CancelSubscription({ sub, onClose, onDone }: { sub: Subscription | null; onClose: () => void; onDone: () => void }) {
  return (
    <ConfirmAction
      open={!!sub}
      onClose={onClose}
      onDone={onDone}
      danger
      title="Cancel this plan?"
      path={`/admin/subscriptions/${sub?.id}/cancel`}
      confirmLabel="Cancel plan now"
      reason={{ label: "Reason", placeholder: "For example: requested by the customer" }}
    >
      <p>
        <strong>{sub?.plan_name}</strong>
        {sub?.email ? ` for ${sub.email}` : ""} ends right away and the account goes back to the Free allowance.
      </p>
      <p className="ad-hint">This doesn't refund anything. To give money back, refund the payment under Billing, Payments.</p>
    </ConfirmAction>
  );
}

export function RefundPayment({ pay, onClose, onDone }: { pay: Payment | null; onClose: () => void; onDone: () => void }) {
  const save = useSave();
  const [mode, setMode] = useState<"full" | "part">("full");
  const [amount, setAmount] = useState("");
  const [reason, setReason] = useState("");
  const [endPlan, setEndPlan] = useState(true);
  const left = pay ? pay.amount_minor - pay.refunded_minor : 0;
  const cur = pay?.currency ?? "INR";
  const minor = mode === "full" ? left : toMinor(amount, cur);
  const amountError =
    mode === "part" && amount.trim()
      ? minor === null
        ? `Enter an amount like ${(left / 10 ** fractionDigits(cur) / 2).toFixed(fractionDigits(cur))}.`
        : minor < 1 || minor > left
          ? `Between ${money(1, cur)} and ${money(left, cur)}.`
          : null
      : null;
  const valid = reason.trim().length >= 3 && minor !== null && minor >= 1 && minor <= left;

  const close = () => {
    if (save.saving) return;
    save.reset();
    setMode("full");
    setAmount("");
    setReason("");
    setEndPlan(true);
    onClose();
  };
  const go = async () => {
    const r = await save.run(`/admin/payments/${pay!.id}/refund`, "POST", {
      amount_minor: mode === "full" ? null : minor,
      reason: reason.trim(),
      end_plan: mode === "full" ? true : endPlan,
    });
    if (r) {
      setAmount("");
      setReason("");
      setMode("full");
      onDone();
    }
  };
  const planName = pay ? (typeof pay.plan === "string" ? pay.plan : pay.plan.name) : "";

  return (
    <Dialog
      open={!!pay}
      onClose={close}
      tone="danger"
      dismissable={!save.saving}
      title="Refund payment"
      actions={
        <>
          <button type="button" className="btn" onClick={close} disabled={save.saving}>
            Cancel
          </button>
          <button type="button" className="btn btn-danger" onClick={go} disabled={!valid || save.saving}>
            {save.saving ? "Refunding…" : minor && valid ? `Refund ${money(minor, cur)}` : "Refund"}
          </button>
        </>
      }
    >
      {pay && (
        <div className="ad-dlg-form">
          <p>
            {planName}, paid {money(pay.amount_minor, cur)}
            {pay.email ? ` by ${pay.email}` : ""}.{" "}
            {pay.refunded_minor > 0 && <>Already refunded {money(pay.refunded_minor, cur)}. </>}
            Up to <strong>{money(left, cur)}</strong> can be refunded. The money goes back through Razorpay.
          </p>
          <fieldset className="ad-fieldset">
            <legend className="ad-sr">Refund amount</legend>
            <label className="ad-check">
              <input type="radio" name="ad-rf-mode" checked={mode === "full"} onChange={() => setMode("full")} />
              <span>Full refund of what's left ({money(left, cur)}). The plan ends.</span>
            </label>
            <label className="ad-check">
              <input type="radio" name="ad-rf-mode" checked={mode === "part"} onChange={() => setMode("part")} />
              <span>Part of it</span>
            </label>
          </fieldset>
          {mode === "part" && (
            <>
              <div>
                <label htmlFor="ad-rf-amt">Amount ({cur})</label>
                <input
                  id="ad-rf-amt"
                  type="text"
                  inputMode="decimal"
                  placeholder={`e.g. ${(left / 10 ** fractionDigits(cur) / 2).toFixed(0)}`}
                  value={amount}
                  onChange={(e) => setAmount(e.target.value)}
                  aria-invalid={!!amountError}
                  aria-describedby="ad-rf-amt-h"
                />
                <p className="ad-hint" id="ad-rf-amt-h" role={amountError ? "alert" : undefined}>
                  {amountError ?? "In rupees (or the payment's currency), not paise."}
                </p>
              </div>
              <label className="ad-check">
                <input type="checkbox" checked={endPlan} onChange={(e) => setEndPlan(e.target.checked)} />
                <span>End the plan now as well</span>
              </label>
            </>
          )}
          <div>
            <label htmlFor="ad-rf-why">Reason</label>
            <textarea id="ad-rf-why" rows={2} maxLength={300} value={reason} onChange={(e) => setReason(e.target.value)} />
            <p className="ad-hint">Required, at least 3 characters. Sent to Razorpay as a note and saved in the audit log.</p>
          </div>
          {save.error && (
            <p className="ad-dlg-error" role="alert">
              {save.error}
            </p>
          )}
        </div>
      )}
    </Dialog>
  );
}
