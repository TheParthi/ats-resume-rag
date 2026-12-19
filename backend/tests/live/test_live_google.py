"""LIVE Google OAuth configuration check (opt-in). Uses the real authorization endpoint WITHOUT signing in:
Google answers an unknown client or a redirect URI that isn't registered with an error page before any login,
so a clean response proves the client id + redirect URI pair is registered. A full sign-in needs a person."""
import os
from urllib.parse import parse_qs, urlparse

import pytest
import requests
from fastapi.testclient import TestClient

pytestmark = pytest.mark.skipif(os.environ.get("LANDED_LIVE_TESTS") != "1", reason="live checks are opt-in")


@pytest.fixture(scope="module")
def configured():
    from app.saas import google
    if not google.configured():
        pytest.skip("GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET / OAUTH_REDIRECT_URI not set")
    ru = google.redirect_uri()
    assert ru.startswith(("http://localhost", "http://127.0.0.1")), "use a LOCALHOST redirect for this test"
    return google


def test_google_discovery_and_signing_keys_are_reachable():
    d = requests.get("https://accounts.google.com/.well-known/openid-configuration", timeout=10).json()
    assert d["issuer"] == "https://accounts.google.com" and "S256" in d.get("code_challenge_methods_supported", [])
    assert requests.get(d["jwks_uri"], timeout=10).json()["keys"]


def test_authorization_url_is_complete_and_google_accepts_the_client(configured):
    from app.main import app
    r = TestClient(app).get("/auth/google/start", params={"next": "/start"}, follow_redirects=False)
    assert r.status_code in (302, 303, 307)
    url = r.headers["location"]
    q = {k: v[0] for k, v in parse_qs(urlparse(url).query).items()}
    assert url.startswith("https://accounts.google.com/")
    assert q["response_type"] == "code" and q["code_challenge_method"] == "S256" and len(q["code_challenge"]) >= 43
    assert set(q["scope"].split()) >= {"openid", "email", "profile"}
    assert len(q["state"]) >= 20 and len(q["nonce"]) >= 16 and q["redirect_uri"] == configured.redirect_uri()
    page = requests.get(url, timeout=15, allow_redirects=True)
    body = page.text.lower()
    for bad in ("redirect_uri_mismatch", "invalid_client", "deleted_client", "unauthorized_client", "invalid_request"):
        assert bad not in body, f"Google refused the request: {bad} (check the client id and the registered redirect URI)"
    print("\nGoogle accepted the client id and redirect URI. To finish the live test, a person must sign in:\n"
          "  1. start the backend on the port of OAUTH_REDIRECT_URI, and the frontend\n"
          "  2. click 'Sign in with Google' and complete the sign-in\n"
          "  3. run: venv\Scripts\python.exe -m pytest -q tests/live/test_live_google.py -k after_sign_in -s")


def test_after_sign_in_one_account_and_a_live_session_exist(configured):
    if os.environ.get("LANDED_LIVE_AFTER_SIGN_IN") != "1":
        pytest.skip("set LANDED_LIVE_AFTER_SIGN_IN=1 after completing a real sign-in (see the previous test)")
    from app.saas import db
    users = db.scalar("SELECT COUNT(*) FROM users WHERE google_sub IS NOT NULL")
    live = db.scalar("SELECT COUNT(*) FROM sessions WHERE revoked_at IS NULL AND expires_at > strftime('%s','now')")
    assert users >= 1 and live >= 1
    print(f"\n{users} Google account(s), {live} live session(s) in {db.path()} (no personal data printed)")
