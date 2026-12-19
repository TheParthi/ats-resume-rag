"""Phase 3: request ids, structured logs without personal data, error visibility, readiness, AI error kinds."""
import json
import logging

import pytest
from fastapi.testclient import TestClient

from app import main as main_mod
from app.main import app
from app.saas import observability
from tests.saas_helpers import client_for, new_user, reset_settings, set_allowance


@pytest.fixture(autouse=True)
def fresh(caplog):
    reset_settings()
    landed = logging.getLogger("landed")          # it doesn't propagate to the root logger; let caplog see it
    landed.addHandler(caplog.handler)
    yield
    landed.removeHandler(caplog.handler)


def test_every_response_carries_a_request_id_and_keeps_a_safe_incoming_one():
    c = TestClient(app)
    rid = c.get("/config/public").headers.get("x-request-id")
    assert rid and len(rid) == 16
    assert c.get("/config/public", headers={"X-Request-ID": "proxy-abc-12345"}).headers["x-request-id"] == "proxy-abc-12345"
    bad = c.get("/config/public", headers={"X-Request-ID": "<script>alert(1)</script>"}).headers["x-request-id"]
    assert "<" not in bad and len(bad) == 16
    # the gate's own refusals carry it too
    assert TestClient(app).get("/admin/overview").headers.get("x-request-id")


def test_readiness_reports_checks_without_secrets():
    r = TestClient(app).get("/health/ready")
    assert r.status_code == 200 and r.json()["status"] == "ready"
    checks = r.json()["checks"]
    assert checks == {"database": True, "schema": True, "journal": True, "settings": True, "disk": True, "background": True}
    assert "secret" not in r.text.lower() and "key" not in r.text.lower()


def test_readiness_fails_when_the_schema_is_behind(monkeypatch):
    from app.saas import db
    monkeypatch.setattr(db, "MIGRATIONS", [*db.MIGRATIONS, "SELECT 1"])
    r = TestClient(app).get("/health/ready")
    assert r.status_code == 503 and r.json()["checks"]["schema"] is False


def test_a_server_error_is_recorded_by_type_only_with_no_resume_text(monkeypatch, caplog):
    set_allowance("free", "ats_analysis", None)
    caplog.set_level(logging.INFO)

    def boom(*a, **k):
        raise RuntimeError("SECRET-RESUME-TEXT priya@example.com")
    monkeypatch.setattr(main_mod, "score_resume", boom)
    c = client_for(new_user(email="private.person@example.com"))
    r = c.post("/score", json={"resume_text": "SECRET-RESUME-TEXT priya@example.com " * 20, "use_llm": False})
    assert r.status_code == 500 and "SECRET" not in r.text
    rid = r.headers["x-request-id"]
    err = observability.recent_errors(5)[0]
    assert err["rid"] == rid and err["route"] == "/score" and err["status"] == 500
    lines = [rec.getMessage() for rec in caplog.records if rec.name == "landed"]
    assert any(json.loads(line)["event"] == "server_error" and json.loads(line)["rid"] == rid for line in lines)
    for text in (caplog.text, json.dumps(observability.recent_errors(50))):
        assert "SECRET-RESUME-TEXT" not in text and "priya@example.com" not in text and "private.person" not in text


def test_an_unhandled_exception_is_recorded_and_the_use_is_given_back(monkeypatch):
    set_allowance("free", "ats_analysis", 1)
    monkeypatch.setattr(main_mod, "score_resume", lambda *a, **k: (_ for _ in ()).throw(MemoryError()))
    monkeypatch.setattr(main_mod, "_failed", lambda what, exc: exc)        # let it escape as unhandled
    signed = client_for(new_user())
    c = TestClient(app, raise_server_exceptions=False, cookies=dict(signed.cookies), headers=dict(signed.headers))
    assert c.post("/score", json={"resume_text": "x " * 50, "use_llm": False}).status_code == 500
    assert observability.recent_errors(1)[0]["error"] == "MemoryError"
    monkeypatch.undo()
    ok = c.post("/score", json={"resume_text": "Python developer " * 20, "use_llm": False})
    assert ok.status_code == 200                                           # the crashed attempt didn't use it up


@pytest.mark.parametrize("msg,kind", [
    ("Groq API error 429: Rate limit reached", "rate_limited"),
    ("Gemini API error 401: API key not valid (check your API key ...)", "auth"),
    ("Groq API error 503: overloaded — usually temporary", "server"),
    ("Groq could not be reached (ReadTimeout).", "unreachable"),
    ("Groq gave no answer (empty response).", "bad_response"),
    ("AI features are switched off by the site owner right now.", "disabled"),
])
def test_ai_failures_are_classified(msg, kind):
    assert observability.classify_ai_error(msg) == kind


def test_ai_errors_are_counted_and_logged_without_the_prompt(monkeypatch, caplog):
    from app import llm
    from app.saas import metrics
    caplog.set_level(logging.INFO)
    monkeypatch.setattr(llm, "_configured", lambda p: True)
    monkeypatch.setattr(llm, "_call", lambda provider, *a: (_ for _ in ()).throw(llm.LLMError(f"{provider} API error 429: slow down")))
    with pytest.raises(llm.LLMError):
        llm.ask_llm("CONFIDENTIAL PROMPT TEXT")
    metrics.flush()
    from app.saas import db
    assert db.scalar("SELECT SUM(count) FROM metrics WHERE name='ai_error' AND dim LIKE '%:rate_limited'") >= 2   # primary + fallback
    assert "CONFIDENTIAL" not in caplog.text


def test_owner_ops_view_has_checks_dependencies_and_recent_errors(monkeypatch):
    o = new_user()
    monkeypatch.setenv("OWNER_GOOGLE_SUB", o["google_sub"])
    data = client_for(o, admin=True).get("/admin/ops").json()
    assert data["ready"] is True and "schema" in data["checks"]
    assert set(data["dependencies"]) >= {"google_sign_in", "razorpay", "groq", "gemini", "app_secret_from_env"}
    assert all(isinstance(v, (bool, type(None))) or v in ("test", "live") for v in data["dependencies"].values())
    assert isinstance(data["recent_errors"], list)


def test_access_log_lines_lose_query_strings_and_ids():
    """Security review F6: uvicorn's access log used to keep ?code=...&state=... and job ids."""
    observability.setup()
    rec = logging.LogRecord("uvicorn.access", logging.INFO, __file__, 1, '%s - "%s %s HTTP/%s" %d',
                            ("1.2.3.4:5", "GET", "/auth/google/callback?state=abc&code=4/SECRETCODE", "1.1", 302), None)
    for f in logging.getLogger("uvicorn.access").filters:
        f.filter(rec)
    line = rec.getMessage()
    assert "SECRETCODE" not in line and "state=" not in line and "/auth/google/callback" in line
    rec2 = logging.LogRecord("uvicorn.access", logging.INFO, __file__, 1, '%s - "%s %s HTTP/%s" %d',
                             ("1.2.3.4:5", "GET", "/v2/optimizations/0f8e2c4a-1b2c-4d5e-8f90-123456789abc", "1.1", 200), None)
    for f in logging.getLogger("uvicorn.access").filters:
        f.filter(rec2)
    assert "0f8e2c4a" not in rec2.getMessage() and "/v2/optimizations/:id" in rec2.getMessage()
