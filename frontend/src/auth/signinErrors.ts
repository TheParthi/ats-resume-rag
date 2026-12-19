// The backend sends people back with ?signin_error=<reason> when Google sign-in doesn't finish.
// Each reason in plain words, with what to do next.
const MESSAGES: Record<string, string> = {
  missing_state: "That sign-in link was incomplete. Please start again with the Sign in button.",
  expired: "The sign-in took too long and expired. Please try again.",
  browser_mismatch:
    "Sign-in has to finish in the same browser it started in. Please try again here, without switching browsers or apps.",
  cancelled: "Sign-in was cancelled. You can try again whenever you like.",
  access_denied: "Sign-in was cancelled. You can try again whenever you like.",
  google_error: "Google couldn't complete the sign-in. Please try again in a minute.",
  email_unverified: "This Google account's email address isn't verified yet. Verify it with Google, then sign in again.",
  suspended: "This account is suspended. If you think this is a mistake, contact support.",
  signups_closed: "New sign-ups are closed for now. Existing accounts can still sign in.",
  admin_reauth: "For the admin panel, Google needs a fresh sign-in. Please sign in again.",
  not_owner: "This Google account isn't the owner of this site.",
};

export function signinErrorMessage(reason: string | null): string | null {
  if (!reason) return null;
  return MESSAGES[reason] ?? "Sign-in didn't finish. Please try again.";
}
