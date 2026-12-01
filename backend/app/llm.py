"""
LLM layer — one place the whole app asks an AI model a question.

Why a layer? So the rest of the app calls `ask_llm("...")` and never cares WHICH
provider answers. You pick the provider with ONE setting in .env (LLM_PROVIDER).
If a provider changes its free limits or your key expires, you switch providers by
editing only this file + one line in .env — nothing else in the app changes.

Providers wired today:
  - "groq"   → Groq Cloud (free tier, no credit card, ~1,000 requests/day, very fast)
  - "gemini" → Google Gemini (free tier; newest Flash is now limited to ~20 req/day)

Both are called over their plain REST API (no heavy SDK, no native-DLL surprises).
Keys are read from the environment (a `.env` file in the backend folder).
"""

import os
import re
import time
from pathlib import Path
import requests
from dotenv import load_dotenv

# Load backend/.env regardless of which folder the server was started from.
# (Path(__file__) = backend/app/llm.py → parent.parent = backend)
load_dotenv(Path(__file__).resolve().parent.parent / ".env")

GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta"
GROQ_BASE = "https://api.groq.com/openai/v1"

# Which provider to use. Change this in .env, not here.
PROVIDER = os.environ.get("LLM_PROVIDER", "groq").lower()

# HTTP status codes that mean "temporary, just retry" (overload / rate blip).
TRANSIENT = (429, 500, 502, 503)

# Cache auto-detected model names so we only look them up once per run.
_resolved_gemini_model: str | None = None
_resolved_groq_model: str | None = None
# Models that returned 404 (retired) during this run — never pick them again.
_dead_models: set[str] = set()


class LLMError(Exception):
    """Raised with a human-readable message when the LLM can't be used."""


# --------------------------------------------------------------------------- #
# Keys
# --------------------------------------------------------------------------- #
def _gemini_key() -> str:
    key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    if not key:
        raise LLMError(
            "No Gemini API key found. Put it in backend/.env as "
            "GEMINI_API_KEY=... (see .env.example)."
        )
    return key.strip()


def _groq_key() -> str:
    key = os.environ.get("GROQ_API_KEY")
    if not key:
        raise LLMError(
            "No Groq API key found. Get a free one at https://console.groq.com/keys "
            "and put it in backend/.env as GROQ_API_KEY=... (see .env.example)."
        )
    return key.strip()


def key_configured() -> bool:
    """True if a key for the ACTIVE provider is present (never reveals the key)."""
    if PROVIDER == "groq":
        return bool(os.environ.get("GROQ_API_KEY"))
    return bool(os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY"))


# --------------------------------------------------------------------------- #
# Model selection (auto-pick a current model so we survive provider renames)
# --------------------------------------------------------------------------- #
def resolve_model() -> str:
    """Return the model name for the ACTIVE provider."""
    if PROVIDER == "groq":
        return _resolve_groq_model()
    return _resolve_gemini_model()


def _resolve_gemini_model() -> str:
    """
    Decide which Gemini model to use.
    - If GEMINI_MODEL is set in .env, use that exactly.
    - Otherwise auto-pick a current 'flash' model that supports text generation,
      so we keep working even when Google renames models.
    """
    global _resolved_gemini_model
    if _resolved_gemini_model and _resolved_gemini_model not in _dead_models:
        return _resolved_gemini_model

    explicit = os.environ.get("GEMINI_MODEL", "").strip()
    if explicit and explicit not in _dead_models:
        _resolved_gemini_model = explicit
        return _resolved_gemini_model

    key = _gemini_key()
    resp = requests.get(f"{GEMINI_BASE}/models", params={"key": key}, timeout=30)
    if resp.status_code != 200:
        raise LLMError(_describe_http_error(resp))

    usable = [
        m.get("name", "").removeprefix("models/")
        for m in resp.json().get("models", [])
        if "generateContent" in m.get("supportedGenerationMethods", [])
    ]
    usable = [n for n in usable if n and n not in _dead_models]
    if not usable:
        raise LLMError("No usable text-generation model found for this key.")

    def version_of(n: str) -> tuple[int, int]:
        m = re.search(r"(\d+)(?:[.\-](\d+))?", n)
        return (int(m.group(1)), int(m.group(2) or 0)) if m else (0, 0)

    # Prefer: a 'flash' model, a clean (non-preview/lite/special) one, then the
    # NEWEST version number — so e.g. gemini-3.8-flash beats gemini-2.5-flash.
    def score(n: str) -> tuple:
        nl = n.lower()
        major, minor = version_of(nl)
        clean = not any(x in nl for x in (
            "preview", "exp", "tts", "thinking", "image", "vision", "audio", "lite"))
        return ("flash" in nl, clean, major, minor)

    _resolved_gemini_model = max(usable, key=score)
    return _resolved_gemini_model


def _resolve_groq_model() -> str:
    """
    Decide which Groq model to use.
    - If GROQ_MODEL is set in .env, use that exactly.
    - Otherwise auto-pick a current chat model (prefer a big Llama 'versatile'),
      so we keep working even when Groq rotates models.
    """
    global _resolved_groq_model
    explicit = os.environ.get("GROQ_MODEL", "").strip()
    if explicit and explicit not in _dead_models:
        return explicit
    if _resolved_groq_model and _resolved_groq_model not in _dead_models:
        return _resolved_groq_model

    key = _groq_key()
    resp = requests.get(
        f"{GROQ_BASE}/models",
        headers={"Authorization": f"Bearer {key}"},
        timeout=30,
    )
    if resp.status_code != 200:
        raise LLMError(_describe_http_error(resp))

    # Groq lists non-chat models too (speech, moderation); skip those.
    EXCLUDE = ("whisper", "tts", "guard", "embed", "allam", "moderation")
    ids = [m.get("id", "") for m in resp.json().get("data", [])]
    chat = [
        i for i in ids
        if i and i not in _dead_models and not any(x in i.lower() for x in EXCLUDE)
    ]
    if not chat:
        raise LLMError("No usable Groq chat model found for this key.")

    def size_of(n: str) -> int:
        m = re.search(r"(\d+)\s*b", n.lower())  # e.g. '70b' → 70
        return int(m.group(1)) if m else 0

    # Prefer a Llama model, then a 'versatile' one, then the largest size.
    def score(n: str) -> tuple:
        nl = n.lower()
        return ("llama" in nl, "versatile" in nl, size_of(nl))

    _resolved_groq_model = max(chat, key=score)
    return _resolved_groq_model


# --------------------------------------------------------------------------- #
# The one function the rest of the app calls
# --------------------------------------------------------------------------- #
def ask_llm(prompt: str, system: str | None = None, temperature: float = 0.4) -> str:
    """
    Ask the configured LLM a question and return its text answer.
    `system` is an optional instruction about HOW to answer (tone/role).
    """
    if PROVIDER == "groq":
        return _ask_groq(prompt, system, temperature)
    if PROVIDER == "gemini":
        return _ask_gemini(prompt, system, temperature)
    raise LLMError(
        f"Provider '{PROVIDER}' is not wired yet. Use LLM_PROVIDER=groq or gemini."
    )


def _ask_gemini(prompt: str, system: str | None, temperature: float) -> str:
    global _resolved_gemini_model
    key = _gemini_key()
    body: dict = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": temperature},
    }
    if system:
        body["systemInstruction"] = {"parts": [{"text": system}]}

    last_error = None
    for attempt in range(5):
        model = _resolve_gemini_model()
        resp = requests.post(
            f"{GEMINI_BASE}/models/{model}:generateContent",
            params={"key": key}, json=body, timeout=60,
        )
        if resp.status_code == 200:
            data = resp.json()
            try:
                return data["candidates"][0]["content"]["parts"][0]["text"].strip()
            except (KeyError, IndexError):
                reason = data.get("promptFeedback", {}).get("blockReason", "no text returned")
                raise LLMError(f"Gemini gave no answer ({reason}).")
        if resp.status_code == 404:  # model retired → pick another
            _dead_models.add(model)
            _resolved_gemini_model = None
            last_error = _describe_http_error(resp)
            continue
        if resp.status_code in TRANSIENT:  # overload → wait & retry
            last_error = _describe_http_error(resp)
            time.sleep(1 + attempt)  # back off: 1s, 2s, 3s, 4s
            continue
        raise LLMError(_describe_http_error(resp))

    raise LLMError(
        (last_error or "Gemini unavailable")
        + " — usually temporary (free-tier high demand); try again in a moment."
    )


def _ask_groq(prompt: str, system: str | None, temperature: float) -> str:
    global _resolved_groq_model
    key = _groq_key()
    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})

    last_error = None
    for attempt in range(5):
        model = _resolve_groq_model()
        resp = requests.post(
            f"{GROQ_BASE}/chat/completions",
            headers={"Authorization": f"Bearer {key}"},
            json={"model": model, "messages": messages, "temperature": temperature},
            timeout=60,
        )
        if resp.status_code == 200:
            data = resp.json()
            try:
                return data["choices"][0]["message"]["content"].strip()
            except (KeyError, IndexError):
                raise LLMError("Groq gave no answer (empty response).")
        if resp.status_code == 404:  # model retired → pick another
            _dead_models.add(model)
            _resolved_groq_model = None
            last_error = _describe_http_error(resp)
            continue
        if resp.status_code in TRANSIENT:  # overload → wait & retry
            last_error = _describe_http_error(resp)
            time.sleep(1 + attempt)
            continue
        raise LLMError(_describe_http_error(resp))

    raise LLMError(
        (last_error or "Groq unavailable") + " — usually temporary; try again in a moment."
    )


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def list_models() -> list[str]:
    """Return the model names the ACTIVE provider's key can use (for debugging)."""
    if PROVIDER == "groq":
        key = _groq_key()
        resp = requests.get(
            f"{GROQ_BASE}/models", headers={"Authorization": f"Bearer {key}"}, timeout=30
        )
        if resp.status_code != 200:
            raise LLMError(_describe_http_error(resp))
        return [m.get("id", "") for m in resp.json().get("data", [])]
    key = _gemini_key()
    resp = requests.get(f"{GEMINI_BASE}/models", params={"key": key}, timeout=30)
    if resp.status_code != 200:
        raise LLMError(_describe_http_error(resp))
    return [m["name"].removeprefix("models/") for m in resp.json().get("models", [])]


def _describe_http_error(resp: requests.Response) -> str:
    """Turn a failed HTTP response into a clear message (never leaks the key)."""
    try:
        msg = resp.json().get("error", {}).get("message", resp.text[:200])
    except Exception:  # noqa: BLE001
        msg = resp.text[:200]
    hint = ""
    if resp.status_code in (400, 401, 403):
        hint = " (check your API key is the exact key copied into backend/.env)"
    return f"{PROVIDER.capitalize()} API error {resp.status_code}: {msg}{hint}"
