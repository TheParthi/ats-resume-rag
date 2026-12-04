"""The AI service: fixed model, fallback that is recorded, validated JSON. No real AI calls."""
import pytest
import requests

from app import llm


@pytest.fixture
def both(monkeypatch):
    monkeypatch.setattr(llm, "PROVIDER", "groq")
    monkeypatch.setattr(llm, "FALLBACK", "gemini")
    monkeypatch.setenv("GROQ_API_KEY", "x")
    monkeypatch.setenv("GEMINI_API_KEY", "y")
    monkeypatch.delenv("GROQ_MODEL", raising=False)
    monkeypatch.delenv("GEMINI_MODEL", raising=False)
    llm.reset_used()


def test_model_is_fixed_unless_configured(both, monkeypatch):
    assert llm.model_name("groq") == llm.PINNED["groq"]
    monkeypatch.setenv("GROQ_MODEL", "my-model")
    assert llm.model_name("groq") == "my-model"


def test_fallback_is_used_and_recorded(both, monkeypatch):
    def groq(*a):
        raise requests.Timeout()
    monkeypatch.setattr(llm, "_ask_groq", groq)
    monkeypatch.setattr(llm, "_ask_gemini", lambda *a: "hello")
    assert llm.ask_llm("hi") == "hello"
    assert llm.used_models() == [f"gemini/{llm.PINNED['gemini']} (fallback)"]


def test_no_fallback_without_a_key(both, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY")
    def groq(*a):
        raise llm.LLMError("down")
    monkeypatch.setattr(llm, "_ask_groq", groq)
    with pytest.raises(llm.LLMError):
        llm.ask_llm("hi")


def test_json_is_validated_with_one_retry(both, monkeypatch):
    answers = iter(["not json", '["a", "b"]'])
    monkeypatch.setattr(llm, "_ask_groq", lambda *a: next(answers))
    def check(v):
        if not all(isinstance(x, str) for x in v):
            raise ValueError("bad")
        return v
    assert llm.ask_json("list", None, check) == ["a", "b"]
    monkeypatch.setattr(llm, "_ask_groq", lambda *a: '[1, 2]')
    with pytest.raises(ValueError):
        llm.ask_json("list", None, check)
