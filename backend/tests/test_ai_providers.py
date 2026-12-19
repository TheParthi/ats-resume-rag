"""Phase 3: provider behaviour at the HTTP level, with MOCKED provider responses (no network, no key spent):
retries on overload, no retry on auth errors, timeouts, empty answers, owner switching and token recording."""
import pytest
import requests

from app import llm

FAKE_KEY = "gsk_FAKE_KEY_FOR_TESTS_ONLY_123"


class Resp:
    def __init__(self, status, body=None):
        self.status_code, self._body = status, body or {}
        self.text = str(self._body)

    def json(self):
        return self._body


def ok_answer(text="pong", tin=11, tout=2):
    return Resp(200, {"choices": [{"message": {"content": text}}], "usage": {"prompt_tokens": tin, "completion_tokens": tout}})


@pytest.fixture
def groq_only(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", FAKE_KEY)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    monkeypatch.setattr(llm, "PROVIDER", "groq")
    monkeypatch.setattr(llm, "_resolve_groq_model", lambda: "test-model")
    monkeypatch.setattr(llm.time, "sleep", lambda s: None)
    monkeypatch.setitem(llm.overrides, "enabled", True)
    monkeypatch.setitem(llm.overrides, "primary", "")
    calls = []
    return calls


def script(monkeypatch, calls, responses):
    seq = iter(responses)

    def fake_post(url, **kw):
        calls.append(kw)
        r = next(seq)
        if isinstance(r, Exception):
            raise r
        return r
    monkeypatch.setattr(llm.requests, "post", fake_post)


def test_overload_is_retried_then_answers(monkeypatch, groq_only):
    script(monkeypatch, groq_only, [Resp(429, {"error": {"message": "rate limit"}}), Resp(503), ok_answer()])
    assert llm.ask_llm("hi") == "pong" and len(groq_only) == 3


def test_persistent_overload_gives_up_after_the_retry_budget(monkeypatch, groq_only):
    script(monkeypatch, groq_only, [Resp(503, {"error": {"message": "overloaded"}})] * llm.ATTEMPTS)
    with pytest.raises(llm.LLMError, match="usually temporary"):
        llm.ask_llm("hi")
    assert len(groq_only) == llm.ATTEMPTS


def test_auth_errors_are_not_retried_and_never_echo_the_key(monkeypatch, groq_only):
    script(monkeypatch, groq_only, [Resp(401, {"error": {"message": "Invalid API Key"}})])
    with pytest.raises(llm.LLMError) as e:
        llm.ask_llm("hi")
    assert len(groq_only) == 1 and FAKE_KEY not in str(e.value) and "401" in str(e.value)


def test_timeout_becomes_a_clear_error(monkeypatch, groq_only):
    script(monkeypatch, groq_only, [requests.exceptions.ReadTimeout("read timed out")])
    with pytest.raises(llm.LLMError, match="could not be reached"):
        llm.ask_llm("hi")
    assert groq_only[0]["timeout"] == llm.REQUEST_TIMEOUT


def test_an_empty_answer_is_an_error_not_a_blank_result(monkeypatch, groq_only):
    script(monkeypatch, groq_only, [Resp(200, {"choices": []})])
    with pytest.raises(llm.LLMError, match="no answer"):
        llm.ask_llm("hi")


def test_owner_switch_off_stops_every_call(monkeypatch, groq_only):
    script(monkeypatch, groq_only, [])
    monkeypatch.setitem(llm.overrides, "enabled", False)
    with pytest.raises(llm.LLMError, match="switched off"):
        llm.ask_llm("hi")
    assert groq_only == []


def test_owner_can_make_gemini_primary(monkeypatch, groq_only):
    monkeypatch.setenv("GEMINI_API_KEY", "fake-gemini")
    monkeypatch.setitem(llm.overrides, "primary", "gemini")
    seen = []
    monkeypatch.setattr(llm, "_call", lambda provider, *a: seen.append(provider) or "ok")
    assert llm.ask_llm("hi") == "ok" and seen == ["gemini"]


def test_tokens_and_timing_reach_the_listeners(monkeypatch, groq_only):
    script(monkeypatch, groq_only, [ok_answer(tin=40, tout=5)])
    got = []
    monkeypatch.setattr(llm, "listeners", [lambda *a: got.append(a)])
    llm.ask_llm("hi")
    provider, model, ok, ms, tin, tout = got[0]
    assert (provider, model, ok, tin, tout) == ("groq", "test-model", True, 40, 5) and ms >= 0
