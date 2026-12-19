"""
Google sign-in: the ONLY way to sign in or register. OpenID Connect authorization-code flow:

  /auth/google/start    makes a one-time `state`, a PKCE code verifier and a `nonce`, stores their hashes
                        (10 minutes), ties them to this browser with a short-lived cookie, and redirects to Google.
  /auth/google/callback checks the state (single use, same browser), swaps the code for tokens on the server
                        (client secret + PKCE verifier), verifies the ID token's signature against Google's
                        published keys, its audience, issuer and expiry, the nonce, and that the email is
                        verified. Then it finds or creates the account by Google's stable user id (`sub`),
                        starts a session and redirects back to the site.

Accounts are keyed by `sub`, never by email: a different Google account that happens to show the same
email address gets its own account (no silent merging, which would let one person take over another's).

purpose=admin is the owner's separate admin sign-in. It only succeeds for the configured owner account
and gives a short admin session on top of the normal one.

Needs in .env: GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET, OAUTH_REDIRECT_URI, APP_BASE_URL.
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
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, RedirectResponse

from . import audit, db, events, keys, metrics, sessions, settings

router = APIRouter(prefix="/auth")
log = logging.getLogger("uvicorn.error")
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
STATE_TTL = 600


def client_id() -> str:
    return os.environ.get("GOOGLE_CLIENT_ID", "").strip()


def configured() -> bool:
    return bool(client_id() and os.environ.get("GOOGLE_CLIENT_SECRET", "").strip() and redirect_uri())


def redirect_uri() -> str:
    return os.environ.get("OAUTH_REDIRECT_URI", "").strip()


def _safe_next(nxt: str | None, purpose: str) -> str:
    """Only a path on this site: blocks open redirects such as //evil.com or https://evil.com."""
    default = "/admin" if purpose == "admin" else "/"
    if not nxt or not nxt.startswith("/") or nxt.startswith("//") or "\\" in nxt or len(nxt) > 300:
        return default
    return nxt


def _fail(reason: str, purpose: str = "login") -> RedirectResponse:
    target = "/admin" if purpose == "admin" else "/account"
    r = RedirectResponse(f"{sessions.app_base()}{target}?signin_error={reason}", status_code=303)
    r.headers.append("set-cookie", sessions.clear(sessions.OAUTH_COOKIE))
    return r


@router.get("/google/start")
def start(request: Request, next: str | None = None, purpose: str = "login"):
    if purpose not in ("login", "admin"):
        purpose = "login"
    if not configured():
        return JSONResponse({"detail": "Google sign-in isn't set up on this server yet.", "code": "auth_unconfigured"},
                            status_code=503)
    state, binding = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    verifier, nonce = secrets.token_urlsafe(64), secrets.token_urlsafe(32)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    with db.tx() as c:
        c.execute("INSERT INTO oauth_states (state_hash, binding_hash, code_verifier, nonce, purpose, next, created_at) "
                  "VALUES (?,?,?,?,?,?,?)", (keys.token_hash(state), keys.token_hash(binding), verifier, nonce,
                                             purpose, _safe_next(next, purpose), time.time()))
    params = {"client_id": client_id(), "redirect_uri": redirect_uri(), "response_type": "code",
              "scope": "openid email profile", "state": state, "nonce": nonce,
              "code_challenge": challenge, "code_challenge_method": "S256", "access_type": "online",
              "prompt": "select_account"}
    if purpose == "admin":
        params["max_age"] = "600"     # ask Google for a recent sign-in; checked below when Google reports auth_time
    r = RedirectResponse(f"{AUTH_URL}?{urlencode(params)}", status_code=303)
    r.headers.append("set-cookie", sessions.cookie(sessions.OAUTH_COOKIE, binding, STATE_TTL))
    return r


def _exchange(code: str, verifier: str) -> dict:
    resp = requests.post(TOKEN_URL, data={
        "code": code, "client_id": client_id(), "client_secret": os.environ.get("GOOGLE_CLIENT_SECRET", "").strip(),
        "redirect_uri": redirect_uri(), "grant_type": "authorization_code", "code_verifier": verifier}, timeout=15)
    if resp.status_code != 200:
        raise ValueError(f"token endpoint answered {resp.status_code}")
    return resp.json()


def verify_id_token(token: str) -> dict:
    """Signature (Google's JWKS), audience, issuer and expiry, by Google's own library."""
    from google.auth.transport import requests as g_requests
    from google.oauth2 import id_token
    claims = id_token.verify_oauth2_token(token, g_requests.Request(), client_id(), clock_skew_in_seconds=10)
    if claims.get("iss") not in ("accounts.google.com", "https://accounts.google.com"):
        raise ValueError("wrong issuer")
    return claims


@router.get("/google/callback")
def callback(request: Request, code: str | None = None, state: str | None = None, error: str | None = None):
    ip, ua = request.state.ip, request.state.user_agent
    binding = sessions.parse_cookies(request.headers.get("cookie", "")).get(sessions.OAUTH_COOKIE)
    if not state:
        return _fail("missing_state")
    with db.tx() as c:   # single use: read and delete together
        row = c.execute("SELECT * FROM oauth_states WHERE state_hash = ?", (keys.token_hash(state),)).fetchone()
        if row:
            c.execute("DELETE FROM oauth_states WHERE state_hash = ?", (row["state_hash"],))
    if not row or time.time() - row["created_at"] > STATE_TTL:
        metrics.incr("auth", "bad_state")
        return _fail("expired")
    purpose = row["purpose"]
    if not keys.same(keys.token_hash(binding or ""), row["binding_hash"]):
        metrics.incr("auth", "browser_mismatch")
        audit.record("signin_rejected", target="oauth", details={"reason": "browser_mismatch"}, ip=ip)
        return _fail("browser_mismatch", purpose)
    if error or not code:
        return _fail("cancelled", purpose)
    try:
        tokens = _exchange(code, row["code_verifier"])
        claims = verify_id_token(tokens.get("id_token", ""))
    except Exception as exc:  # noqa: BLE001
        log.warning("google sign-in failed: %s", type(exc).__name__)
        metrics.incr("auth", "token_failed")
        return _fail("google_error", purpose)
    if not keys.same(claims.get("nonce"), row["nonce"]):
        metrics.incr("auth", "bad_nonce")
        return _fail("google_error", purpose)
    if not claims.get("email_verified"):
        return _fail("email_unverified", purpose)
    if purpose == "admin" and claims.get("auth_time") and time.time() - float(claims["auth_time"]) > 900:
        return _fail("admin_reauth", purpose)

    user, error = upsert_user(claims, ip)
    if error:
        return _fail(error, purpose)

    if purpose == "admin" and not sessions.is_owner(user):
        audit.record("admin_signin_denied", actor=user["id"], target=f"user:{user['id']}", ip=ip)
        metrics.incr("security", "admin_signin_denied")
        return _fail("not_owner", purpose)

    old = sessions.parse_cookies(request.headers.get("cookie", ""))
    sessions.revoke(old.get(sessions.USER_COOKIE))          # a new token on every sign-in
    token, ttl = sessions.create(user["id"], "user", ip, ua)
    csrf = secrets.token_urlsafe(24)
    r = RedirectResponse(f"{sessions.app_base()}{row['next']}", status_code=303)
    r.headers.append("set-cookie", sessions.cookie(sessions.USER_COOKIE, token, int(ttl)))
    r.headers.append("set-cookie", sessions.cookie(sessions.CSRF_COOKIE, csrf, int(ttl), http_only=False))
    r.headers.append("set-cookie", sessions.clear(sessions.OAUTH_COOKIE))
    if purpose == "admin":
        sessions.revoke(old.get(sessions.ADMIN_COOKIE))
        atoken, attl = sessions.create(user["id"], "admin", ip, ua)
        r.headers.append("set-cookie", sessions.cookie(sessions.ADMIN_COOKIE, atoken, int(attl), same_site="Strict"))
        audit.record("admin_signin", actor=user["id"], target=f"user:{user['id']}", ip=ip)
    metrics.incr("auth", f"signin_{purpose}")
    return r


def upsert_user(claims: dict, ip: str) -> tuple[dict | None, str | None]:
    sub = str(claims["sub"])
    now = time.time()
    with db.tx() as c:
        row = c.execute("SELECT * FROM users WHERE google_sub = ?", (sub,)).fetchone()
        if row:
            if row["status"] == "suspended":
                return None, "suspended"
            c.execute("UPDATE users SET email = ?, email_verified = 1, name = ?, picture = ?, last_login_at = ?, "
                      "last_seen_at = ? WHERE id = ?", (claims.get("email"), claims.get("name"), claims.get("picture"),
                                                        now, now, row["id"]))
            return dict(c.execute("SELECT * FROM users WHERE id = ?", (row["id"],)).fetchone()), None
        if not settings.get("auth")["allow_signups"] and not keys.same(sub, sessions.owner_sub()):
            return None, "signups_closed"
        same_email = c.execute("SELECT COUNT(*) FROM users WHERE email = ? AND status != 'deleted'",
                               (claims.get("email"),)).fetchone()[0]
        cur = c.execute("INSERT INTO users (google_sub, subject, email, email_verified, name, picture, created_at, "
                        "last_login_at, last_seen_at) VALUES (?,?,?,?,?,?,?,?,?)",
                        (sub, "u:" + keys.keyed("google", sub), claims.get("email"), 1, claims.get("name"),
                         claims.get("picture"), now, now, now))
        uid = cur.lastrowid
        audit.record("user_registered", actor=uid, target=f"user:{uid}",
                     details={"same_email_accounts": same_email} if same_email else None, ip=ip, c=c)
        metrics.incr("auth", "registered")
        events.record("signed_up", user_id=uid, dedupe=f"signup:{uid}", c=c)
        return dict(c.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()), None


@router.get("/me")
def me(request: Request):
    user, admin = request.state.user, request.state.admin
    if not user:
        return {"user": None, "google": configured()}
    return {"user": sessions.public_user(user), "google": configured(), "admin_session": bool(admin)}


@router.post("/logout")
def logout(request: Request):
    sessions.revoke(request.state.user_token)
    sessions.revoke(request.state.admin_token)
    r = JSONResponse({"ok": True})
    for name in (sessions.USER_COOKIE, sessions.ADMIN_COOKIE, sessions.CSRF_COOKIE):
        r.headers.append("set-cookie", sessions.clear(name))
    return r


@router.post("/logout-all")
def logout_all(request: Request):
    user = request.state.user
    if not user:
        return JSONResponse({"detail": "Please sign in first.", "code": "sign_in_required"}, status_code=401)
    n = sessions.revoke_all(user["id"])
    r = JSONResponse({"ok": True, "ended": n})
    for name in (sessions.USER_COOKIE, sessions.ADMIN_COOKIE, sessions.CSRF_COOKIE):
        r.headers.append("set-cookie", sessions.clear(name))
    return r
