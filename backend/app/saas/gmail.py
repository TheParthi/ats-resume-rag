"""
Gmail connection (Phase 4A, extended in 4F): lets a signed-in user give Landed permission to SEND email from
their Gmail (4A) and, as a separate opt-in, to READ it (4F, gmail.readonly) so job replies can be found.
Nothing here sends email; the inbox reader is inbox.py.

Separate from Google sign-in on purpose:
  - its own OAuth client and settings: GMAIL_CLIENT_ID / GMAIL_CLIENT_SECRET / GMAIL_REDIRECT_URI
    (never GOOGLE_CLIENT_*; a Gmail client id equal to the sign-in client id is refused);
  - its own routes, its own browser-binding cookie, and oauth_states rows with purpose='gmail' that also
    record WHICH account started the flow;
  - the default flow asks for gmail.send only. POST /auth/gmail/start?access=read is the incremental
    opt-in: it asks for gmail.readonly as well (include_granted_scopes=true keeps send), returns to
    /responses, and a user who unticks the read box keeps their send connection.

  POST /auth/gmail/start       signed in + CSRF header. Makes a single-use state, a PKCE verifier and a
                               browser-binding cookie; answers {"url": <Google consent URL>}.
  GET  /auth/gmail/callback    state must exist, be fresh, be purpose 'gmail', match this browser AND the
                               account signed in now. The code is exchanged on the server; the refresh token
                               is stored encrypted. Redirects to /account?gmail=connected or ?gmail_error=...
  GET  /me/gmail               connection status (never a token).
  POST /me/gmail/disconnect    revokes the grant at Google, then deletes the stored tokens.

Tokens are encrypted with a key derived from APP_SECRET (separate from the admin key store's key), never
logged, never put in a URL, never sent to the browser.
"""
from __future__ import annotations

import base64
import hashlib
import logging
import os
import secrets
import time
from urllib.parse import urlencode

import requests
from cryptography.fernet import Fernet, InvalidToken
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse

from . import audit, db, keys, metrics, sessions

router = APIRouter()
log = logging.getLogger("uvicorn.error")

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
SEND_SCOPE = "https://www.googleapis.com/auth/gmail.send"
READ_SCOPE = "https://www.googleapis.com/auth/gmail.readonly"
SCOPES = (SEND_SCOPE,)
KNOWN_SCOPES = (SEND_SCOPE, READ_SCOPE)
READ_MARK = "read"          # stored in oauth_states.nonce for the read opt-in flow
PURPOSE = "gmail"
BIND_COOKIE = "landed_oauth_gmail"
STATE_TTL = 600
CALLBACK_PATH = "/auth/gmail/callback"
EXPIRY_MARGIN = 60          # refresh an access token this many seconds before Google says it expires


class GmailError(Exception):
    """Base: the message is safe to show (never contains a token)."""


class NotConnected(GmailError):
    pass


class ReconnectNeeded(GmailError):
    pass


class Unavailable(GmailError):
    pass


# ---- configuration --------------------------------------------------------------------------------------

def client_id() -> str:
    return os.environ.get("GMAIL_CLIENT_ID", "").strip()


def _client_secret() -> str:
    return os.environ.get("GMAIL_CLIENT_SECRET", "").strip()


def redirect_uri() -> str:
    return os.environ.get("GMAIL_REDIRECT_URI", "").strip()


def config_problem() -> str | None:
    """Why Gmail can't be used yet, or None. Never mentions a secret's value."""
    if not (client_id() and _client_secret() and redirect_uri()):
        return "not_configured"
    if client_id() == os.environ.get("GOOGLE_CLIENT_ID", "").strip():
        return "same_client_as_sign_in"          # must be the separate Gmail OAuth client
    if not redirect_uri().endswith(CALLBACK_PATH):
        return "bad_redirect_uri"
    return None


def configured() -> bool:
    return config_problem() is None


# ---- encryption ----------------------------------------------------------------------------------------

def _fernet() -> Fernet:
    k = hashlib.sha256(b"landed-gmail-tokens:" + keys.secret()).digest()
    return Fernet(base64.urlsafe_b64encode(k))


def _enc(value: str) -> str:
    return _fernet().encrypt(value.encode()).decode()


def _dec(value: str) -> str:
    return _fernet().decrypt(value.encode()).decode()


# ---- Google calls (patched in tests) -----------------------------------------------------------------

def _post(url: str, data: dict) -> requests.Response:
    return requests.post(url, data=data, timeout=15)


def _exchange(code: str, verifier: str) -> dict:
    r = _post(TOKEN_URL, {"code": code, "client_id": client_id(), "client_secret": _client_secret(),
                          "redirect_uri": redirect_uri(), "grant_type": "authorization_code",
                          "code_verifier": verifier})
    if r.status_code != 200:
        raise Unavailable(f"token endpoint answered {r.status_code}")
    return r.json()


def _refresh(refresh_token: str) -> dict:
    r = _post(TOKEN_URL, {"client_id": client_id(), "client_secret": _client_secret(),
                          "refresh_token": refresh_token, "grant_type": "refresh_token"})
    if r.status_code == 200:
        return r.json()
    err = ""
    try:
        err = (r.json() or {}).get("error", "")
    except ValueError:
        pass
    if r.status_code in (400, 401) and err in ("invalid_grant", "unauthorized_client", "invalid_client"):
        raise ReconnectNeeded("Gmail access was withdrawn or expired. Please connect Gmail again.")
    raise Unavailable(f"Google answered {r.status_code} while refreshing access.")


def _revoke(token: str) -> bool:
    """True if Google confirmed (or the token was already invalid). Never raises."""
    try:
        r = _post(REVOKE_URL, {"token": token})
    except requests.RequestException:
        return False
    return r.status_code == 200 or (r.status_code == 400 and "invalid_token" in r.text)


# ---- storage -------------------------------------------------------------------------------------------

def _row(user_id: int):
    return db.one("SELECT * FROM gmail_connections WHERE user_id = ?", (user_id,))


def public_status(user_id: int) -> dict:
    r = _row(user_id)
    problem = config_problem()
    return {
        "available": problem is None,
        "connected": bool(r and r["status"] == "connected"),
        "status": r["status"] if r else "not_connected",
        "scopes": (r["scopes"].split() if r else []),
        "can_read": bool(r and r["status"] == "connected" and READ_SCOPE in r["scopes"].split()),
        "connected_at": r["connected_at"] if r else None,
    }


def delete_for_user(c, user_id: int) -> str | None:
    """Remove the stored connection inside the caller's transaction. Returns the refresh token (decrypted)
    so the caller can revoke it AFTER committing, or None."""
    row = c.execute("SELECT refresh_token_enc FROM gmail_connections WHERE user_id = ?", (user_id,)).fetchone()
    c.execute("DELETE FROM gmail_connections WHERE user_id = ?", (user_id,))
    c.execute("DELETE FROM oauth_states WHERE purpose = ? AND user_id = ?", (PURPOSE, user_id))
    for t in ("intel_actions", "intel_suggestions", "intel_labels", "intel_digests"):       # 9: career intelligence
        c.execute(f"DELETE FROM {t} WHERE user_id = ?", (user_id,))
    c.execute("DELETE FROM outreach_events WHERE draft_id IN (SELECT id FROM outreach_drafts WHERE user_id = ?)", (user_id,))
    c.execute("DELETE FROM outreach_drafts WHERE user_id = ?", (user_id,))                    # 7: referral email drafts
    c.execute("DELETE FROM referral_conversation_events WHERE conversation_id IN "
              "(SELECT id FROM referral_conversations WHERE user_id = ?)", (user_id,))
    c.execute("DELETE FROM referral_status_history WHERE conversation_id IN "
              "(SELECT id FROM referral_conversations WHERE user_id = ?)", (user_id,))
    for table in ("referral_conversations", "referral_contacts", "referral_prefs"):  # 6: built from that mail
        c.execute(f"DELETE FROM {table} WHERE user_id = ?", (user_id,))
    for table in ("gmail_message_events", "gmail_messages", "gmail_sync"):     # 4F: everything read from Gmail
        c.execute(f"DELETE FROM {table} WHERE user_id = ?", (user_id,))
    if row and row["refresh_token_enc"]:
        try:
            return _dec(row["refresh_token_enc"])
        except InvalidToken:
            return None
    return None


def revoke_quietly(token: str | None) -> bool:
    return bool(token) and _revoke(token)


def can_read(user_id: int) -> bool:
    r = _row(user_id)
    return bool(r and r["status"] == "connected" and READ_SCOPE in r["scopes"].split())


def forget_access_token(user_id: int) -> None:
    """Drop the cached access token so the next access_token_for() refreshes (after a Gmail 401)."""
    with db.tx() as c:
        c.execute("UPDATE gmail_connections SET access_token_enc = NULL, access_expires_at = NULL WHERE user_id = ?",
                  (user_id,))


def access_token_for(user_id: int) -> str:
    """A valid access token for THIS user's Gmail (Phase 4B will call this). Refreshes when needed.
    Raises NotConnected / ReconnectNeeded / Unavailable with a safe message."""
    r = _row(user_id)
    if not r:
        raise NotConnected("Gmail isn't connected.")
    if r["status"] != "connected" or not r["refresh_token_enc"]:
        raise ReconnectNeeded("Please connect Gmail again.")
    now = time.time()
    if r["access_token_enc"] and (r["access_expires_at"] or 0) - EXPIRY_MARGIN > now:
        try:
            return _dec(r["access_token_enc"])
        except InvalidToken:
            pass                                    # fall through and refresh
    try:
        refresh_token = _dec(r["refresh_token_enc"])
    except InvalidToken:
        _mark_reconnect(user_id, "undecryptable")
        raise ReconnectNeeded("Please connect Gmail again.") from None
    try:
        t = _refresh(refresh_token)
    except ReconnectNeeded:
        _mark_reconnect(user_id, "invalid_grant")
        raise
    except requests.RequestException:
        raise Unavailable("Couldn't reach Google. Try again in a moment.") from None
    access = t.get("access_token") or ""
    if not access:
        raise Unavailable("Google didn't return an access token.")
    with db.tx() as c:
        c.execute("UPDATE gmail_connections SET access_token_enc = ?, access_expires_at = ?, updated_at = ?"
                  + (", refresh_token_enc = ?" if t.get("refresh_token") else "") + " WHERE user_id = ?",
                  (_enc(access), now + float(t.get("expires_in") or 3600), now)
                  + ((_enc(t["refresh_token"]),) if t.get("refresh_token") else ()) + (user_id,))
    metrics.incr("gmail", "refreshed")
    return access


def _mark_reconnect(user_id: int, reason: str) -> None:
    with db.tx() as c:
        c.execute("UPDATE gmail_connections SET status = 'reconnect_needed', refresh_token_enc = NULL, "
                  "access_token_enc = NULL, access_expires_at = NULL, updated_at = ? WHERE user_id = ?",
                  (time.time(), user_id))
        audit.record("gmail_reconnect_needed", actor=user_id, target=f"user:{user_id}",
                     details={"reason": reason}, c=c)
    metrics.incr("gmail", "reconnect_needed")


# ---- routes --------------------------------------------------------------------------------------------

def _signed_in(request: Request) -> dict:
    user = request.state.user
    if not user:
        raise HTTPException(status_code=401, detail="Please sign in with Google first.")
    return user


def _back(query: str, page: str = "/account") -> RedirectResponse:
    page = page if page in ("/account", "/responses") else "/account"
    r = RedirectResponse(f"{sessions.app_base()}{page}?{query}", status_code=303)
    r.headers.append("set-cookie", sessions.clear(BIND_COOKIE))
    return r


def _fail(reason: str, user_id: int | None = None, page: str = "/account") -> RedirectResponse:
    metrics.incr("gmail", f"connect_failed_{reason}")
    if user_id:
        audit.record("gmail_connect_failed", actor=user_id, target=f"user:{user_id}", details={"reason": reason})
    return _back(f"gmail_error={reason}", page)


@router.post("/auth/gmail/start")
def start(request: Request, access: str = "send"):
    user = _signed_in(request)
    if access not in ("send", "read"):
        raise HTTPException(status_code=422, detail="access must be 'send' or 'read'.")
    read = access == "read"
    problem = config_problem()
    if problem:
        raise HTTPException(status_code=503, detail="Gmail connection isn't set up on this server yet.")
    state, binding, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(32), secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    with db.tx() as c:
        c.execute("INSERT INTO oauth_states (state_hash, binding_hash, code_verifier, nonce, purpose, next, "
                  "created_at, user_id) VALUES (?,?,?,?,?,?,?,?)",
                  (keys.token_hash(state), keys.token_hash(binding), verifier, READ_MARK if read else "", PURPOSE,
                   "/responses" if read else "/account", time.time(), user["id"]))
    params = {"client_id": client_id(), "redirect_uri": redirect_uri(), "response_type": "code",
              "scope": " ".join(KNOWN_SCOPES if read else SCOPES), "state": state, "code_challenge": challenge,
              "code_challenge_method": "S256", "access_type": "offline", "prompt": "consent"}
    if read:
        params["include_granted_scopes"] = "true"          # incremental: keep what was already granted
    r = JSONResponse({"url": f"{AUTH_URL}?{urlencode(params)}"})
    r.headers.append("set-cookie", sessions.cookie(BIND_COOKIE, binding, STATE_TTL))
    return r


@router.get(CALLBACK_PATH)
def callback(request: Request, code: str | None = None, state: str | None = None, error: str | None = None):
    user = request.state.user
    binding = sessions.parse_cookies(request.headers.get("cookie", "")).get(BIND_COOKIE)
    if not state:
        return _fail("missing_state")
    with db.tx() as c:                       # single use: read and delete together
        row = c.execute("SELECT * FROM oauth_states WHERE state_hash = ?", (keys.token_hash(state),)).fetchone()
        if row:
            c.execute("DELETE FROM oauth_states WHERE state_hash = ?", (row["state_hash"],))
    if not row or row["purpose"] != PURPOSE or time.time() - row["created_at"] > STATE_TTL:
        return _fail("invalid_state")
    read = row["nonce"] == READ_MARK
    page = "/responses" if read else "/account"
    if not keys.same(keys.token_hash(binding or ""), row["binding_hash"]):
        return _fail("browser_mismatch", row["user_id"], page)
    if not user or user["id"] != row["user_id"]:
        return _fail("account_mismatch", row["user_id"], page)
    if error:
        return _fail("cancelled", user["id"], page)
    if not code:
        return _fail("missing_code", user["id"], page)
    if config_problem():
        return _fail("not_configured", user["id"], page)
    try:
        tokens = _exchange(code, row["code_verifier"])
    except Exception as exc:  # noqa: BLE001 - never log the exception text (it could echo request data)
        log.warning("gmail connect: token exchange failed (%s)", type(exc).__name__)
        return _fail("google_error", user["id"], page)
    granted = set((tokens.get("scope") or "").split())
    keep = granted & set(KNOWN_SCOPES)
    refresh_token, access = tokens.get("refresh_token") or "", tokens.get("access_token") or ""
    if not keep or (not read and SEND_SCOPE not in granted):
        revoke_quietly(refresh_token or access)
        return _fail("scope_missing", user["id"], page)
    if not refresh_token:
        revoke_quietly(access)
        return _fail("no_refresh_token", user["id"], page)
    now = time.time()
    with db.tx() as c:
        old = c.execute("SELECT refresh_token_enc FROM gmail_connections WHERE user_id = ?", (user["id"],)).fetchone()
        c.execute("INSERT INTO gmail_connections (user_id, scopes, refresh_token_enc, access_token_enc, "
                  "access_expires_at, status, connected_at, updated_at) VALUES (?,?,?,?,?, 'connected', ?, ?) "
                  "ON CONFLICT(user_id) DO UPDATE SET scopes = excluded.scopes, "
                  "refresh_token_enc = excluded.refresh_token_enc, access_token_enc = excluded.access_token_enc, "
                  "access_expires_at = excluded.access_expires_at, status = 'connected', "
                  "connected_at = excluded.connected_at, updated_at = excluded.updated_at",
                  (user["id"], " ".join(sorted(keep)), _enc(refresh_token),
                   _enc(access) if access else None,
                   now + float(tokens.get("expires_in") or 3600) if access else None, now, now))
        audit.record("gmail_connected", actor=user["id"], target=f"user:{user['id']}",
                     details={"scopes": sorted(keep), "replaced": bool(old)}, c=c)
    metrics.incr("gmail", "connected")
    if read and READ_SCOPE not in keep:
        return _back("gmail_error=read_scope_missing", page)      # send still works; reading was not allowed
    return _back("gmail=connected", page)


@router.get("/me/gmail")
def status(request: Request):
    return public_status(_signed_in(request)["id"])


@router.post("/me/gmail/disconnect")
def disconnect(request: Request):
    user = _signed_in(request)
    existed = _row(user["id"]) is not None
    with db.tx() as c:
        token = delete_for_user(c, user["id"])
    revoked = revoke_quietly(token) if token else False
    audit.record("gmail_disconnected", actor=user["id"], target=f"user:{user['id']}",
                 details={"revoked_at_google": revoked, "had_connection": existed})
    metrics.incr("gmail", "disconnected")
    return {"ok": True, "connected": False, "revoked_at_google": revoked,
            "detail": None if revoked or not existed else
            "Removed from Landed. Google didn't confirm the revocation; you can also remove Landed at "
            "myaccount.google.com/permissions."}
