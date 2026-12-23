"""
Test setup shared by every test file.

- The accounts/usage database is a throw-away file per test run (never backend/data/landed.db).
- The older feature tests call endpoints many times as a guest, so for them guests get unlimited use.
  The SaaS tests (test_saas_*.py) set the allowances they test explicitly.
"""
import os
import tempfile

_tmp = tempfile.mkdtemp(prefix="landed-test-")
os.environ["LANDED_DB"] = os.path.join(_tmp, "landed.db")
os.environ.setdefault("APP_SECRET", "test-secret-not-used-anywhere-else")
os.environ.setdefault("COMPANY_INDEX", "0")
os.environ.setdefault("LANDED_RETENTION_AUTO", "0")   # retention tests call sweep() themselves

import pytest  # noqa: E402

from app.saas import db, outreach, settings  # noqa: E402


def unlimited_guests() -> None:
    tiers = settings.get("tiers")
    open_all = {f: {"enabled": True, "limit": None, "period": "day", "custom_days": None} for f in settings.FEATURES}
    settings.put("tiers", {"guest": open_all, "free": tiers["free"]}, None)


@pytest.fixture(autouse=True)
def _guests_unlimited_for_feature_tests(request):
    if "test_saas" not in request.node.module.__name__:
        unlimited_guests()
    yield


@pytest.fixture(autouse=True)
def _no_real_email(monkeypatch):
    """No test can send a real email: Landed's one Gmail send call fails the test unless the test replaced it
    with a fake. requests.post to Gmail's send URL is blocked as a second line of defence."""
    def blocked(*a, **k):
        pytest.fail("a test tried to send a real email through Gmail")
    monkeypatch.setattr(outreach, "_send_http", blocked)
    import requests
    real_post = requests.post

    def guarded_post(url, *a, **k):
        if "gmail.googleapis.com" in str(url) and "/send" in str(url):
            pytest.fail("a test tried to call Gmail's send endpoint")
        return real_post(url, *a, **k)
    monkeypatch.setattr(requests, "post", guarded_post)
    yield


@pytest.fixture(autouse=True)
def _no_real_ai_calls(monkeypatch):
    """10I: no test may reach Groq or Gemini, even when the developer's .env has keys. app.llm gets its own copy of
    `requests` whose get/post fail like a dropped connection (so callers take their normal 'AI is down' path). A test
    that wants an AI answer replaces ask_llm / _ask_* / llm.requests.post itself, which still works."""
    import types

    import requests as real_requests

    from app import llm, matching

    def offline(*a, **k):
        raise real_requests.ConnectionError("tests run offline: no real AI calls")
    stub = types.SimpleNamespace(**{k: getattr(real_requests, k) for k in dir(real_requests) if not k.startswith("_")})
    stub.get = stub.post = stub.request = offline
    monkeypatch.setattr(llm, "requests", stub)
    matching._AI_REQS.clear()                 # 10I cache: one test's fake AI answer never leaks into another test
    yield
    matching._AI_REQS.clear()
