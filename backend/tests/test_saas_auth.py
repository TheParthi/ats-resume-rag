"""Google sign-in, sessions, CSRF and the single owner."""
import time
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.saas import audit, db, google, keys, sessions, settings
from tests.saas_helpers import client_for, new_user, reset_settings


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    reset_settings()
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "cid.apps.googleusercontent.com")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "csecret")
    monkeypatch.setenv("OAUTH_REDIRECT_URI", "http://testserver/auth/google/callback")
    monkeypatch.setenv("APP_BASE_URL", "http://localhost:5174")
    monkeypatch.delenv("OWNER_GOOGLE_SUB", raising=False)
    yield


def start(c: TestClient, **params):
    r = c.get("/auth/google/start", params=params, follow_redirects=False)
    assert r.status_code == 303
    q = parse_qs(urlparse(r.headers["location"]).query)
    return r, {k: v[0] for k, v in q.items()}


def fake_google(monkeypatch, claims: dict, seen: dict | None = None):
    def exchange(code, verifier):
        if seen is not None:
            seen["verifier"] = verifier
        return {"id_token": "signed.jwt"}
    monkeypatch.setattr(google, "_exchange", exchange)
    monkeypatch.setattr(google, "verify_id_token", lambda tok: dict(claims))


def test_start_refuses_when_not_configured(monkeypatch):
    monkeypatch.delenv("GOOGLE_CLIENT_SECRET")
    r = TestClient(app).get("/auth/google/start", follow_redirects=False)
    assert r.status_code == 503 and r.json()["code"] == "auth_unconfigured"


def test_start_uses_state_nonce_and_pkce_and_safe_next():
    c = TestClient(app)
    r, q = start(c, next="//evil.example/steal")
    assert q["code_challenge_method"] == "S256" and len(q["code_challenge"]) == 43
    assert q["state"] and q["nonce"] and q["scope"] == "openid email profile"
    assert sessions.OAUTH_COOKIE in r.headers["set-cookie"] and "HttpOnly" in r.headers["set-cookie"]
    row = db.one("SELECT * FROM oauth_states WHERE state_hash = ?", (keys.token_hash(q["state"]),))
    assert row["next"] == "/"                                   # open redirect refused
    assert q["state"] not in str(row)                           # only the hash is stored


def test_full_sign_in_creates_one_account_and_a_session(monkeypatch):
    sub = f"g-{time.time_ns()}"
    c = TestClient(app)
    _, q = start(c, next="/account")
    claims = {"sub": sub, "email": "new.person@example.com", "email_verified": True, "name": "New", "nonce": q["nonce"],
              "iss": "accounts.google.com"}
    seen = {}
    fake_google(monkeypatch, claims, seen)
    r = c.get("/auth/google/callback", params={"code": "abc", "state": q["state"]}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "http://localhost:5174/account"
    assert seen["verifier"]                                     # PKCE verifier sent to the token endpoint
    me = c.get("/auth/me").json()
    assert me["user"]["email"] == "new.person@example.com" and me["user"]["is_owner"] is False
    # second sign-in: same account, new session token
    old = c.cookies.get(sessions.USER_COOKIE)
    _, q2 = start(c)
    fake_google(monkeypatch, {**claims, "nonce": q2["nonce"]})
    c.get("/auth/google/callback", params={"code": "abc", "state": q2["state"]}, follow_redirects=False)
    assert db.scalar("SELECT COUNT(*) FROM users WHERE google_sub = ?", (sub,)) == 1
    assert c.cookies.get(sessions.USER_COOKIE) != old
    assert sessions.resolve(old, "user") is None                # the old token was ended


def test_state_is_single_use_and_bound_to_the_browser(monkeypatch):
    c = TestClient(app)
    _, q = start(c)
    fake_google(monkeypatch, {"sub": "x1", "email": "a@example.com", "email_verified": True, "nonce": q["nonce"]})
    other = TestClient(app)                                     # attacker's browser has no binding cookie
    r = other.get("/auth/google/callback", params={"code": "abc", "state": q["state"]}, follow_redirects=False)
    assert "signin_error=browser_mismatch" in r.headers["location"]
    r = c.get("/auth/google/callback", params={"code": "abc", "state": q["state"]}, follow_redirects=False)
    assert "signin_error=expired" in r.headers["location"]      # already consumed
    assert c.get("/auth/me").json()["user"] is None


@pytest.mark.parametrize("bad", [{"nonce": "wrong"}, {"email_verified": False}])
def test_bad_nonce_or_unverified_email_is_refused(monkeypatch, bad):
    c = TestClient(app)
    _, q = start(c)
    fake_google(monkeypatch, {"sub": f"s-{time.time_ns()}", "email": "b@example.com", "email_verified": True,
                              "nonce": q["nonce"], **bad})
    r = c.get("/auth/google/callback", params={"code": "abc", "state": q["state"]}, follow_redirects=False)
    assert "signin_error" in r.headers["location"] and c.get("/auth/me").json()["user"] is None


def test_suspended_account_cannot_sign_in(monkeypatch):
    u = new_user()
    with db.tx() as cx:
        cx.execute("UPDATE users SET status='suspended' WHERE id=?", (u["id"],))
    c = TestClient(app)
    _, q = start(c)
    fake_google(monkeypatch, {"sub": u["google_sub"], "email": u["email"], "email_verified": True, "nonce": q["nonce"]})
    r = c.get("/auth/google/callback", params={"code": "abc", "state": q["state"]}, follow_redirects=False)
    assert "signin_error=suspended" in r.headers["location"]


def test_public_config_says_whether_signups_are_open():
    auth = settings.get("auth")
    for is_open in (False, True):
        settings.put("auth", {**auth, "allow_signups": is_open}, None)
        assert TestClient(app).get("/config/public").json()["signups_open"] is is_open


def test_closed_signups_block_new_accounts_but_not_the_owner(monkeypatch):
    settings.put("auth", {**settings.get("auth"), "allow_signups": False}, None)
    monkeypatch.setenv("OWNER_GOOGLE_SUB", "owner-sub-closed")
    _, err = google.upsert_user({"sub": "stranger-closed", "email": "s@example.com", "email_verified": True}, "1.1.1.1")
    assert err == "signups_closed"
    user, err = google.upsert_user({"sub": "owner-sub-closed", "email": "o@example.com", "email_verified": True}, "1.1.1.1")
    assert err is None and user


def test_same_email_different_google_account_is_not_merged():
    a = new_user(email="shared@example.com")
    b = new_user(email="shared@example.com")
    assert a["id"] != b["id"] and a["subject"] != b["subject"]


def test_csrf_header_required_for_changes_with_a_session():
    u = new_user()
    c = client_for(u)
    del c.headers["X-CSRF-Token"]
    r = c.post("/auth/logout")
    assert r.status_code == 403 and r.json()["code"] == "csrf"
    c.headers["X-CSRF-Token"] = "not-the-cookie"
    assert c.post("/auth/logout").status_code == 403
    c.headers["X-CSRF-Token"] = c.cookies.get(sessions.CSRF_COOKIE)
    assert c.post("/auth/logout").status_code == 200


def test_logout_ends_the_session():
    u = new_user()
    c = client_for(u)
    token = c.cookies.get(sessions.USER_COOKIE)
    assert c.get("/auth/me").json()["user"]["id"] == u["id"]
    c.post("/auth/logout")
    stolen = TestClient(app)
    stolen.cookies.set(sessions.USER_COOKIE, token)
    assert stolen.get("/auth/me").json()["user"] is None


def test_expired_and_idle_sessions_are_refused():
    u = new_user()
    token, _ = sessions.create(u["id"], "user", "1.1.1.1", "x")
    assert sessions.resolve(token, "user")
    later = time.time() + 8 * 86400                              # idle limit is 7 days
    assert sessions.resolve(token, "user", now=later) is None
    assert sessions.resolve("made-up-token", "user") is None


# --------------------------------------------------------------------------- #
# The owner
# --------------------------------------------------------------------------- #
def test_admin_requires_owner_and_an_admin_session(monkeypatch):
    owner, other = new_user(), new_user()
    monkeypatch.setenv("OWNER_GOOGLE_SUB", owner["google_sub"])
    assert TestClient(app).get("/admin/overview").status_code == 401             # nobody
    assert client_for(other).get("/admin/overview").status_code == 403          # signed-in stranger
    assert client_for(other, admin=True).get("/admin/overview").status_code == 403   # stranger with forged admin session
    assert client_for(owner).get("/admin/overview").status_code == 403          # owner, but no admin sign-in
    assert client_for(owner, admin=True).get("/admin/overview").status_code == 200


def test_admin_session_must_belong_to_the_signed_in_user(monkeypatch):
    owner, other = new_user(), new_user()
    monkeypatch.setenv("OWNER_GOOGLE_SUB", owner["google_sub"])
    oc = client_for(owner, admin=True)
    c = client_for(other)
    c.cookies.set(sessions.ADMIN_COOKIE, oc.cookies.get(sessions.ADMIN_COOKIE))   # stolen admin cookie alone
    assert c.get("/admin/overview").status_code == 403


def test_every_admin_route_refuses_non_owners(monkeypatch):
    owner, other = new_user(), new_user()
    monkeypatch.setenv("OWNER_GOOGLE_SUB", owner["google_sub"])
    c = client_for(other, admin=True)
    from app.saas import admin
    routes = [(m, r.path) for r in admin.router.routes for m in r.methods]
    assert all(p.startswith("/admin") for _, p in routes)
    assert len(routes) >= 20
    for method, path in routes:
        r = c.request(method, path.replace("{uid}", "1").replace("{sid}", "1").replace("{pid}", "1")
                      .replace("{plan_id}", "1").replace("{key}", "tiers"), json={})
        assert r.status_code == 403, (method, path, r.status_code)


def test_changing_the_owner_ends_the_old_owners_admin_access(monkeypatch):
    owner, other = new_user(), new_user()
    monkeypatch.setenv("OWNER_GOOGLE_SUB", owner["google_sub"])
    c = client_for(owner, admin=True)
    assert c.get("/admin/session").status_code == 200
    monkeypatch.setenv("OWNER_GOOGLE_SUB", other["google_sub"])
    assert c.get("/admin/session").status_code == 403


def test_admin_sign_in_for_a_non_owner_is_refused_and_logged(monkeypatch):
    stranger = new_user()
    monkeypatch.setenv("OWNER_GOOGLE_SUB", "someone-else")
    c = TestClient(app)
    _, q = start(c, purpose="admin")
    fake_google(monkeypatch, {"sub": stranger["google_sub"], "email": stranger["email"], "email_verified": True,
                              "nonce": q["nonce"]})
    r = c.get("/auth/google/callback", params={"code": "abc", "state": q["state"]}, follow_redirects=False)
    assert "signin_error=not_owner" in r.headers["location"]
    assert sessions.ADMIN_COOKIE not in c.cookies
    assert db.one("SELECT 1 FROM audit_log WHERE action='admin_signin_denied' AND target=?", (f"user:{stranger['id']}",))


def test_owner_admin_sign_in_sets_a_strict_admin_cookie(monkeypatch):
    owner = new_user()
    monkeypatch.setenv("OWNER_GOOGLE_SUB", owner["google_sub"])
    c = TestClient(app)
    _, q = start(c, purpose="admin")
    assert q.get("max_age") == "600"
    fake_google(monkeypatch, {"sub": owner["google_sub"], "email": owner["email"], "email_verified": True,
                              "nonce": q["nonce"]})
    r = c.get("/auth/google/callback", params={"code": "abc", "state": q["state"]}, follow_redirects=False)
    cookies = r.headers.get_list("set-cookie")
    assert any(x.startswith(sessions.ADMIN_COOKIE) and "SameSite=Strict" in x for x in cookies)
    c.headers["X-CSRF-Token"] = c.cookies.get(sessions.CSRF_COOKIE)
    assert c.get("/admin/session").json()["owner"]["id"] == owner["id"]


def test_users_cannot_make_themselves_owner(monkeypatch):
    owner, u = new_user(), new_user()
    monkeypatch.setenv("OWNER_GOOGLE_SUB", owner["google_sub"])
    c = client_for(u, admin=True)
    for body in ({"is_owner": True}, {"owner_sub": u["google_sub"]}):
        assert c.put("/admin/settings/auth", json=body).status_code == 403
    assert client_for(u).get("/auth/me").json()["user"]["is_owner"] is False


def test_owner_cli_claim(monkeypatch, capsys):
    from app.saas import owner as cli
    u = new_user(email=f"claim-{time.time_ns()}@example.com")
    with db.tx() as c:
        c.execute("DELETE FROM settings WHERE key='owner_sub'")
    assert cli.main(["claim", u["email"]]) == 0
    assert sessions.owner_sub() == u["google_sub"]
    v = new_user()
    assert cli.main(["claim", v["email"]]) == 1                 # needs --replace
    assert cli.main(["release"]) == 0 and sessions.owner_sub() is None


def test_audit_log_cannot_be_changed():
    audit.record("test_event", details={"a": 1})
    import sqlite3
    with pytest.raises(sqlite3.DatabaseError):
        with db.tx() as c:
            c.execute("UPDATE audit_log SET action='edited'")
    with pytest.raises(sqlite3.DatabaseError):
        with db.tx() as c:
            c.execute("DELETE FROM audit_log")


def test_google_id_token_check_rejects_a_forged_token(monkeypatch):
    """The real check (Google's library), offline: a token not signed by Google never gets through."""
    import base64
    import json as _json
    def b64(d):
        return base64.urlsafe_b64encode(_json.dumps(d).encode()).rstrip(b"=").decode()
    forged = f"{b64({'alg': 'RS256', 'kid': 'made-up'})}.{b64({'sub': 'x', 'aud': 'cid.apps.googleusercontent.com', 'iss': 'accounts.google.com', 'exp': 9999999999})}.c2ln"
    monkeypatch.setattr("google.auth.transport.requests.Request.__call__",
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError("no network in tests")), raising=False)
    with pytest.raises(Exception):
        google.verify_id_token(forged)
    with pytest.raises(Exception):
        google.verify_id_token("not-a-jwt")
