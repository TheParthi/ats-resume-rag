"""Phase 4A: Gmail connection (gmail.send only). Google is always faked: no network, no real credentials,
no email is sent or read."""
import base64
import hashlib
import logging
import time
from urllib.parse import parse_qs, urlparse

import pytest
import requests

from app.saas import db, gmail, google
from tests.saas_helpers import client_for, new_user, reset_settings

GMAIL_ID = "gmail-test-client.apps.googleusercontent.com"
SECRET = "fake-gmail-client-secret-value"
REFRESH = "1//fake-refresh-token-value-ABC"
ACCESS = "ya29.fake-access-token-value-XYZ"


def app_logs(caplog) -> str:
    """Log lines written by the app (the test client's own httpx request log is not the app's)."""
    return "\n".join(r.getMessage() for r in caplog.records if not r.name.startswith(("httpx", "httpcore")))


class Resp:
    def __init__(self, status: int, body: dict | None = None, text: str = ""):
        self.status_code, self._body, self.text = status, body, text or str(body or "")

    def json(self):
        if self._body is None:
            raise ValueError("no json")
        return self._body


class FakeGoogle:
    """Records every call; answers from a queue per URL."""

    def __init__(self):
        self.calls: list[tuple[str, dict]] = []
        self.answers: dict[str, list] = {gmail.TOKEN_URL: [], gmail.REVOKE_URL: []}

    def queue(self, url, *answers):
        self.answers[url].extend(answers)

    def __call__(self, url, data):
        self.calls.append((url, dict(data)))
        q = self.answers[url]
        a = q.pop(0) if q else Resp(500)
        if isinstance(a, Exception):
            raise a
        return a

    def to(self, url):
        return [d for u, d in self.calls if u == url]


@pytest.fixture(autouse=True)
def env(monkeypatch):
    reset_settings()
    monkeypatch.setenv("GMAIL_CLIENT_ID", GMAIL_ID)
    monkeypatch.setenv("GMAIL_CLIENT_SECRET", SECRET)
    monkeypatch.setenv("GMAIL_REDIRECT_URI", "http://localhost:8100/auth/gmail/callback")
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "signin-client.apps.googleusercontent.com")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "signin-secret")
    monkeypatch.setenv("OAUTH_REDIRECT_URI", "http://localhost:8100/auth/google/callback")
    monkeypatch.setenv("APP_BASE_URL", "http://localhost:5173")
    fake = FakeGoogle()
    monkeypatch.setattr(gmail, "_post", fake)
    yield fake


def token_ok(scope=gmail.SEND_SCOPE, refresh=REFRESH, access=ACCESS):
    body = {"access_token": access, "expires_in": 3599, "scope": scope, "token_type": "Bearer"}
    if refresh:
        body["refresh_token"] = refresh
    return Resp(200, body)


def begin(c):
    r = c.post("/auth/gmail/start")
    assert r.status_code == 200, r.text
    q = {k: v[0] for k, v in parse_qs(urlparse(r.json()["url"]).query).items()}
    return q


def finish(c, **params):
    r = c.get("/auth/gmail/callback", params=params, follow_redirects=False)
    assert r.status_code == 303
    return r.headers["location"]


def connect(c, fake, **answer):
    q = begin(c)
    fake.queue(gmail.TOKEN_URL, token_ok(**answer))
    return finish(c, state=q["state"], code="auth-code-1"), q


# ---- 1. successful authorization ------------------------------------------------------------------------

def test_successful_connect_requests_send_scope_only_and_stores_tokens_encrypted(env):
    u = new_user()
    c = client_for(u)
    q = begin(c)
    assert q["scope"] == gmail.SEND_SCOPE                              # nothing else, no readonly, no openid
    assert q["client_id"] == GMAIL_ID and q["redirect_uri"].endswith("/auth/gmail/callback")
    assert q["access_type"] == "offline" and q["prompt"] == "consent" and q["code_challenge_method"] == "S256"
    env.queue(gmail.TOKEN_URL, token_ok())
    loc = finish(c, state=q["state"], code="auth-code-1")
    assert loc == "http://localhost:5173/account?gmail=connected"
    sent = env.to(gmail.TOKEN_URL)[0]
    assert sent["grant_type"] == "authorization_code" and sent["client_id"] == GMAIL_ID
    challenge = base64.urlsafe_b64encode(hashlib.sha256(sent["code_verifier"].encode()).digest()).rstrip(b"=").decode()
    assert challenge == q["code_challenge"]                             # PKCE verifier matches
    s = c.get("/me/gmail").json()
    assert s["connected"] and s["scopes"] == [gmail.SEND_SCOPE] and s["status"] == "connected"
    assert REFRESH not in str(s) and ACCESS not in str(s)


# ---- 5. encrypted persistence ---------------------------------------------------------------------------

def test_tokens_are_encrypted_at_rest_and_never_in_audit_or_logs(env, caplog):
    caplog.set_level(logging.DEBUG)
    u = new_user()
    c = client_for(u)
    connect(c, env)
    row = db.one("SELECT * FROM gmail_connections WHERE user_id = ?", (u["id"],))
    assert REFRESH not in row["refresh_token_enc"] and ACCESS not in row["access_token_enc"]
    assert gmail._dec(row["refresh_token_enc"]) == REFRESH
    dump = " ".join(str(dict(r)) for r in db.all_("SELECT * FROM audit_log"))
    for secret in (REFRESH, ACCESS, SECRET, "auth-code-1"):
        assert secret not in dump and secret not in app_logs(caplog)


def test_a_changed_app_secret_means_reconnect_not_a_crash(env, monkeypatch):
    u = new_user()
    connect(client_for(u), env)
    with db.tx() as c:
        c.execute("UPDATE gmail_connections SET access_expires_at = 0 WHERE user_id = ?", (u["id"],))
    monkeypatch.setattr(gmail.keys, "secret", lambda: b"a-different-app-secret")
    with pytest.raises(gmail.ReconnectNeeded):
        gmail.access_token_for(u["id"])
    assert db.one("SELECT status, refresh_token_enc FROM gmail_connections WHERE user_id = ?", (u["id"],)) == \
        {"status": "reconnect_needed", "refresh_token_enc": None}


# ---- 2. invalid state -----------------------------------------------------------------------------------

def test_unknown_reused_expired_and_wrong_purpose_states_are_refused(env):
    u = new_user()
    c = client_for(u)
    assert finish(c, code="x").endswith("gmail_error=missing_state")
    assert finish(c, state="made-up", code="x").endswith("gmail_error=invalid_state")
    q = begin(c)
    env.queue(gmail.TOKEN_URL, token_ok())
    finish(c, state=q["state"], code="auth-code-1")
    assert finish(c, state=q["state"], code="auth-code-1").endswith("gmail_error=invalid_state")   # single use
    q = begin(c)
    with db.tx() as x:
        x.execute("UPDATE oauth_states SET created_at = created_at - 3600")
    assert finish(c, state=q["state"], code="x").endswith("gmail_error=invalid_state")             # expired
    # a sign-in state can't be used to finish a Gmail connection
    r = c.get("/auth/google/start", follow_redirects=False)
    login_state = parse_qs(urlparse(r.headers["location"]).query)["state"][0]
    assert finish(c, state=login_state, code="x").endswith("gmail_error=invalid_state")
    assert len(env.to(gmail.TOKEN_URL)) == 1                            # no exchange for any refused state


# ---- 3. missing code / user cancelled -------------------------------------------------------------------

def test_missing_code_and_cancelled_consent(env):
    u = new_user()
    c = client_for(u)
    q = begin(c)
    assert finish(c, state=q["state"]).endswith("gmail_error=missing_code")
    q = begin(c)
    assert finish(c, state=q["state"], error="access_denied").endswith("gmail_error=cancelled")
    assert not env.calls and not c.get("/me/gmail").json()["connected"]


# ---- 4. token exchange failure --------------------------------------------------------------------------

@pytest.mark.parametrize("answer", [Resp(400, {"error": "invalid_grant"}), requests.ConnectionError("down")])
def test_token_exchange_failure_stores_nothing_and_logs_no_secrets(env, answer, caplog):
    caplog.set_level(logging.DEBUG)
    u = new_user()
    c = client_for(u)
    q = begin(c)
    env.queue(gmail.TOKEN_URL, answer)
    assert finish(c, state=q["state"], code="secret-code-77").endswith("gmail_error=google_error")
    assert db.scalar("SELECT COUNT(*) FROM gmail_connections WHERE user_id = ?", (u["id"],)) == 0
    logs = app_logs(caplog)
    assert "secret-code-77" not in logs and SECRET not in logs


def test_send_scope_unticked_or_no_refresh_token_is_refused_and_the_grant_revoked(env):
    u = new_user()
    c = client_for(u)
    env.queue(gmail.REVOKE_URL, Resp(200), Resp(200))
    assert connect(c, env, scope="")[0].endswith("gmail_error=scope_missing")
    assert connect(c, env, refresh=None)[0].endswith("gmail_error=no_refresh_token")
    assert [d["token"] for d in env.to(gmail.REVOKE_URL)] == [REFRESH, ACCESS]
    assert not c.get("/me/gmail").json()["connected"]


# ---- 6. token refresh -----------------------------------------------------------------------------------

def test_refresh_when_expired_then_cached(env):
    u = new_user()
    connect(client_for(u), env)
    assert gmail.access_token_for(u["id"]) == ACCESS                    # still fresh: no call
    assert len(env.to(gmail.TOKEN_URL)) == 1
    with db.tx() as c:
        c.execute("UPDATE gmail_connections SET access_expires_at = ? WHERE user_id = ?", (time.time() + 30, u["id"]))
    env.queue(gmail.TOKEN_URL, Resp(200, {"access_token": "ya29.new-access", "expires_in": 3599}))
    assert gmail.access_token_for(u["id"]) == "ya29.new-access"         # inside the safety margin: refreshed
    sent = env.to(gmail.TOKEN_URL)[-1]
    assert sent["grant_type"] == "refresh_token" and sent["refresh_token"] == REFRESH
    assert gmail.access_token_for(u["id"]) == "ya29.new-access"         # cached again
    assert len(env.to(gmail.TOKEN_URL)) == 2
    row = db.one("SELECT access_token_enc FROM gmail_connections WHERE user_id = ?", (u["id"],))
    assert "ya29.new-access" not in row["access_token_enc"]


def test_refresh_revoked_grant_needs_reconnect_but_an_outage_keeps_the_connection(env):
    u = new_user()
    c = client_for(u)
    connect(c, env)
    with db.tx() as x:
        x.execute("UPDATE gmail_connections SET access_expires_at = 0 WHERE user_id = ?", (u["id"],))
    env.queue(gmail.TOKEN_URL, Resp(503, {"error": "backend"}), requests.Timeout("slow"))
    for _ in range(2):
        with pytest.raises(gmail.Unavailable):
            gmail.access_token_for(u["id"])
    assert c.get("/me/gmail").json()["connected"]                        # outage: nothing lost
    env.queue(gmail.TOKEN_URL, Resp(400, {"error": "invalid_grant"}))
    with pytest.raises(gmail.ReconnectNeeded):
        gmail.access_token_for(u["id"])
    s = c.get("/me/gmail").json()
    assert not s["connected"] and s["status"] == "reconnect_needed"
    assert db.one("SELECT refresh_token_enc, access_token_enc FROM gmail_connections WHERE user_id = ?",
                  (u["id"],)) == {"refresh_token_enc": None, "access_token_enc": None}


# ---- 7. disconnect and revocation -----------------------------------------------------------------------

def test_disconnect_revokes_at_google_and_deletes_tokens(env):
    u = new_user()
    c = client_for(u)
    connect(c, env)
    env.queue(gmail.REVOKE_URL, Resp(200))
    r = c.post("/me/gmail/disconnect").json()
    assert r["ok"] and r["revoked_at_google"] and r["detail"] is None
    assert env.to(gmail.REVOKE_URL)[0] == {"token": REFRESH}
    assert db.scalar("SELECT COUNT(*) FROM gmail_connections WHERE user_id = ?", (u["id"],)) == 0
    with pytest.raises(gmail.NotConnected):
        gmail.access_token_for(u["id"])


def test_disconnect_still_removes_tokens_when_google_is_unreachable(env):
    u = new_user()
    c = client_for(u)
    connect(c, env)
    env.queue(gmail.REVOKE_URL, requests.ConnectionError("down"))
    r = c.post("/me/gmail/disconnect").json()
    assert r["ok"] and not r["revoked_at_google"] and "myaccount.google.com/permissions" in r["detail"]
    assert db.scalar("SELECT COUNT(*) FROM gmail_connections WHERE user_id = ?", (u["id"],)) == 0


def test_routes_need_a_session_and_csrf(env):
    anon = client_for(None)
    assert anon.post("/auth/gmail/start").status_code == 401
    assert anon.get("/me/gmail").status_code == 401
    assert anon.post("/me/gmail/disconnect").status_code == 401
    c = client_for(new_user())
    del c.headers["X-CSRF-Token"]
    assert c.post("/auth/gmail/start").status_code == 403
    assert c.post("/me/gmail/disconnect").status_code == 403


# ---- 8. cross-account isolation -------------------------------------------------------------------------

def test_a_flow_started_by_one_account_cannot_finish_in_another(env):
    a, b = new_user(), new_user()
    ca, cb = client_for(a), client_for(b)
    q = begin(ca)
    # B's browser presents A's state: no binding cookie for it
    assert finish(cb, state=q["state"], code="x").endswith("gmail_error=browser_mismatch")
    q = begin(ca)
    # same browser, but the session switched to B between start and callback
    from app.saas import sessions
    tok, _ = sessions.create(b["id"], "user", "127.0.0.1", "pytest")
    ca.cookies.set(sessions.USER_COOKIE, tok)
    assert finish(ca, state=q["state"], code="x").endswith("gmail_error=account_mismatch")
    assert not env.to(gmail.TOKEN_URL)
    assert db.scalar("SELECT COUNT(*) FROM gmail_connections WHERE user_id IN (?,?)", (a["id"], b["id"])) == 0


def test_one_users_connection_is_invisible_and_unusable_for_another(env):
    a, b = new_user(), new_user()
    connect(client_for(a), env)
    cb = client_for(b)
    assert not cb.get("/me/gmail").json()["connected"]
    with pytest.raises(gmail.NotConnected):
        gmail.access_token_for(b["id"])
    env.queue(gmail.REVOKE_URL, Resp(200))
    cb.post("/me/gmail/disconnect")                                      # B disconnecting touches nothing of A's
    assert not env.to(gmail.REVOKE_URL)
    assert client_for(a).get("/me/gmail").json()["connected"]


# ---- 9. account deletion --------------------------------------------------------------------------------

def test_account_deletion_removes_gmail_tokens_and_revokes(env):
    u = new_user()
    c = client_for(u)
    connect(c, env)
    begin(c)                                                             # an unfinished flow too
    env.queue(gmail.REVOKE_URL, Resp(200))
    assert c.post("/me/delete", json={"confirm": "DELETE MY ACCOUNT"}).status_code == 200
    assert db.scalar("SELECT COUNT(*) FROM gmail_connections WHERE user_id = ?", (u["id"],)) == 0
    assert db.scalar("SELECT COUNT(*) FROM oauth_states WHERE user_id = ?", (u["id"],)) == 0
    assert env.to(gmail.REVOKE_URL) == [{"token": REFRESH}]


def test_account_deletion_succeeds_even_if_google_revocation_fails(env):
    u = new_user()
    c = client_for(u)
    connect(c, env)
    env.queue(gmail.REVOKE_URL, requests.ConnectionError("down"))
    assert c.post("/me/delete", json={"confirm": "DELETE MY ACCOUNT"}).status_code == 200
    assert db.scalar("SELECT COUNT(*) FROM gmail_connections WHERE user_id = ?", (u["id"],)) == 0


# ---- 10. separation from Google sign-in -----------------------------------------------------------------

def test_sign_in_is_unchanged_and_separate(env, monkeypatch):
    c = client_for(None)
    r = c.get("/auth/google/start", follow_redirects=False)
    q = parse_qs(urlparse(r.headers["location"]).query)
    assert q["scope"] == ["openid email profile"] and q["client_id"] == ["signin-client.apps.googleusercontent.com"]
    assert "gmail" not in r.headers["location"]
    # a Gmail state presented to the sign-in callback is refused (different binding cookie) and nothing is exchanged
    u = new_user()
    cu = client_for(u)
    gq = begin(cu)
    called = []
    monkeypatch.setattr(google, "_exchange", lambda *a: called.append(1) or {})
    r = cu.get("/auth/google/callback", params={"state": gq["state"], "code": "x"}, follow_redirects=False)
    assert "signin_error=" in r.headers["location"] and not called


@pytest.mark.parametrize("change,problem", [
    ({"GMAIL_CLIENT_ID": "signin-client.apps.googleusercontent.com"}, "same_client_as_sign_in"),
    ({"GMAIL_REDIRECT_URI": "http://localhost:8100/auth/google/callback"}, "bad_redirect_uri"),
    ({"GMAIL_CLIENT_SECRET": ""}, "not_configured"),
])
def test_misconfiguration_is_refused(env, monkeypatch, change, problem):
    for k, v in change.items():
        monkeypatch.setenv(k, v)
    assert gmail.config_problem() == problem
    c = client_for(new_user())
    assert c.post("/auth/gmail/start").status_code == 503
    assert c.get("/me/gmail").json()["available"] is False


def test_admin_key_store_has_gmail_slots_with_the_secret_write_only():
    from app.saas import integrations
    assert integrations.KEYS["GMAIL_CLIENT_SECRET"][2] is True
    assert integrations.KEYS["GMAIL_CLIENT_ID"][2] is False
    assert "GOOGLE_CLIENT_SECRET" not in integrations.KEYS          # sign-in keys still stay out of the panel


def test_audit_records_connect_and_disconnect_without_values(env):
    u = new_user()
    c = client_for(u)
    connect(c, env)
    env.queue(gmail.REVOKE_URL, Resp(200))
    c.post("/me/gmail/disconnect")
    rows = db.all_("SELECT action, details FROM audit_log WHERE actor_user_id = ? AND action LIKE 'gmail_%' ORDER BY id",
                   (u["id"],))
    assert [r["action"] for r in rows] == ["gmail_connected", "gmail_disconnected"]
    assert all(REFRESH not in r["details"] and ACCESS not in r["details"] for r in rows)
