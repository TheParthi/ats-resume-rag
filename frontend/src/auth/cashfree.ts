// Cashfree Checkout (JS SDK v3), loaded only when someone pays through Cashfree. The page hands over a
// payment_session_id made by our server; card / UPI details go straight to Cashfree. The outcome is never
// taken from the browser: on return the server asks Cashfree for the order's status.
const SRC = "https://sdk.cashfree.com/js/v3/cashfree.js";

interface CashfreeInstance {
  checkout: (opts: { paymentSessionId: string; redirectTarget?: "_self" | "_blank" | "_top" }) => Promise<unknown>;
}

declare global {
  interface Window {
    Cashfree?: (opts: { mode: "sandbox" | "production" }) => CashfreeInstance;
  }
}

let loading: Promise<void> | null = null;

export function loadCashfree(): Promise<void> {
  if (window.Cashfree) return Promise.resolve();
  if (loading) return loading;
  loading = new Promise<void>((resolve, reject) => {
    const s = document.createElement("script");
    s.src = SRC;
    s.async = true;
    s.onload = () => (window.Cashfree ? resolve() : reject(new Error("checkout missing")));
    s.onerror = () => {
      loading = null;
      s.remove();
      reject(new Error("checkout failed to load"));
    };
    document.head.appendChild(s);
  });
  return loading;
}

/** Opens Cashfree's page in this tab; it returns to /pricing?cf_order=… when done. */
export async function openCashfree(paymentSessionId: string, mode: "test" | "live"): Promise<void> {
  await loadCashfree();
  await window.Cashfree!({ mode: mode === "live" ? "production" : "sandbox" }).checkout({ paymentSessionId, redirectTarget: "_self" });
}
