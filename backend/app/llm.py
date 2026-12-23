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

import contextvars
import json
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
FALLBACK = "gemini" if PROVIDER == "groq" else "groq"

# A fixed model, so results don't change when a provider adds new models. Set GROQ_MODEL /
# GEMINI_MODEL in .env to change it; LLM_AUTO_MODEL=1 restores automatic picking.
PINNED = {"groq": "openai/gpt-oss-120b", "gemini": "gemini-2.5-flash"}
AUTO_MODEL = os.environ.get("LLM_AUTO_MODEL") == "1"
REQUEST_TIMEOUT = 30        # seconds per HTTP request
ATTEMPTS = 3                # per provider, for overload errors only

# Which model answered the calls made while handling the current request (for the result).
_used: contextvars.ContextVar[tuple] = contextvars.ContextVar("llm_used", default=())

# HTTP status codes that mean "temporary, just retry" (overload / rate blip).
TRANSIENT = (429, 500, 502, 503)

# Cache auto-detected model names so we only look them up once per run.
_resolved_gemini_model: str | None = None
_resolved_groq_model: str | None = None
# Models that returned 404 (retired) during this run — never pick them again.
_dead_models: set[str] = set()


class LLMError(Exception):
    """Raised with a human-readable message when the LLM can't be used."""


class LLMHTTPError(LLMError):
    """10J: a provider answered with an error. `category` decides what the key pool does next:
    auth (key refused: stop using it), quota (billing/credit used up), rate_limited (wait), transient (5xx/timeout),
    model (model id not available), bad_request (anything else)."""

    def __init__(self, message: str, status: int | None, category: str, retry_after: float | None = None):
        super().__init__(message)
        self.status, self.category, self.retry_after = status, category, retry_after


OPENAI_BASE = "https://api.openai.com/v1"
# 10J: who is asking, set by the SaaS gate for each request (feature name, user id, owner?). Never prompt text.
call_context: contextvars.ContextVar[dict] = contextvars.ContextVar("llm_call_context", default={})
# 10J: the admin-managed key pool (app/saas/ai_pool.py). None, or a pool with no keys, keeps the .env behaviour.
pool = None


# Set by the admin panel (app/saas): switch AI off, change the first provider, or override a model.
# Empty values mean "use .env". Listeners get (provider, model, ok, ms, tokens_in, tokens_out) per call.
overrides: dict = {"enabled": True, "primary": "", "groq_model": "", "gemini_model": ""}
listeners: list = []
error_listeners: list = []   # (provider, message) per failed call; the message never contains a key
_tokens: contextvars.ContextVar[tuple] = contextvars.ContextVar("llm_tokens", default=(0, 0))


def _note_tokens(tokens_in, tokens_out) -> None:
    try:
        _tokens.set((int(tokens_in or 0), int(tokens_out or 0)))
    except (TypeError, ValueError):
        pass


def _emit(provider: str, ok: bool, ms: float) -> None:
    tin, tout = _tokens.get()
    _tokens.set((0, 0))
    for fn in list(listeners):
        try:
            fn(provider, model_name(provider) if ok else _safe_model(provider), ok, ms, tin, tout)
        except Exception:  # noqa: BLE001 - counting must never break an answer
            pass


def _safe_model(provider: str) -> str:
    try:
        return model_name(provider)
    except Exception:  # noqa: BLE001
        return "unknown"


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

    explicit = overrides.get("gemini_model") or os.environ.get("GEMINI_MODEL", "").strip()
    if explicit:
        return explicit
    if not AUTO_MODEL:
        return PINNED["gemini"]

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
    explicit = overrides.get("groq_model") or os.environ.get("GROQ_MODEL", "").strip()
    if explicit:
        return explicit
    if not AUTO_MODEL:
        return PINNED["groq"]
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
def _configured(provider: str) -> bool:
    if provider == "groq":
        return bool(os.environ.get("GROQ_API_KEY", "").strip())
    return bool((os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or "").strip())


def _call(provider: str, prompt: str, system: str | None, temperature: float) -> str:
    try:
        return _call_once(provider, prompt, system, temperature)
    except requests.RequestException as exc:          # timeout or no connection
        raise LLMError(f"{provider.capitalize()} could not be reached ({type(exc).__name__}).") from exc


def _call_once(provider: str, prompt: str, system: str | None, temperature: float) -> str:
    if provider == "groq":
        return _ask_groq(prompt, system, temperature)
    if provider == "gemini":
        return _ask_gemini(prompt, system, temperature)
    raise LLMError(f"Provider '{provider}' is not wired yet. Use LLM_PROVIDER=groq or gemini.")


def model_name(provider: str) -> str:
    return _resolve_groq_model() if provider == "groq" else _resolve_gemini_model()


def ask_llm(prompt: str, system: str | None = None, temperature: float = 0.4) -> str:
    """
    Ask the configured model; if it fails and the other provider has a key, ask that one.
    Every answer is recorded (provider/model, and whether it was the fallback): see used_models().
    """
    if not overrides.get("enabled", True):
        raise LLMError("AI features are switched off by the site owner right now.")
    if pool is not None and pool.active():
        return _ask_pooled(prompt, system, temperature)
    primary = overrides.get("primary") or PROVIDER
    second = "gemini" if primary == "groq" else "groq"
    errors = []
    for provider in (primary, second):
        if provider == second and not _configured(second):
            break
        t0 = time.perf_counter()
        try:
            answer = _call(provider, prompt, system, temperature)
            _emit(provider, True, (time.perf_counter() - t0) * 1000)
            _used.set(_used.get() + (f"{provider}/{model_name(provider)}" + (" (fallback)" if provider != primary else ""),))
            return answer
        except LLMError as exc:
            _emit(provider, False, (time.perf_counter() - t0) * 1000)
            for fn in list(error_listeners):
                try:
                    fn(provider, str(exc))
                except Exception:  # noqa: BLE001
                    pass
            errors.append(str(exc))
    raise LLMError(" | ".join(errors) or "No AI provider is configured.")


# --------------------------------------------------------------------------- #
# 10J: admin-managed keys (several per provider), with bounded failover
# --------------------------------------------------------------------------- #
def _retry_after(resp) -> float | None:
    try:
        return max(0.0, float(resp.headers.get("Retry-After", "")))
    except (TypeError, ValueError):
        return None


def _classify(provider: str, resp) -> LLMHTTPError:
    status = resp.status_code
    msg = _describe_http_error(resp)
    try:
        err = (resp.json() or {}).get("error") or {}
    except ValueError:
        err = {}
    err = err if isinstance(err, dict) else {}
    code, etype = str(err.get("code") or ""), str(err.get("type") or err.get("status") or "")
    text = (str(err.get("message") or "")).lower()
    if status in (401, 403) or (status == 400 and ("api key not valid" in text or code == "API_KEY_INVALID")):
        return LLMHTTPError(msg, status, "auth")
    if status == 429:
        billing = etype == "insufficient_quota" or code in (
            "insufficient_quota", "credit_balance_exhausted", "organization_spend_limit_exceeded",
            "project_spend_limit_exceeded", "api_key_spend_limit_exceeded", "organization_usage_limit_exceeded")
        return LLMHTTPError(msg, status, "quota" if billing else "rate_limited", _retry_after(resp))
    if status == 404:
        return LLMHTTPError(msg, status, "model")
    if status >= 500:
        return LLMHTTPError(msg, status, "transient", _retry_after(resp))
    return LLMHTTPError(msg, status, "bad_request")


def _ask_direct(provider: str, key: str, model: str, prompt: str, system: str | None,
                temperature: float) -> tuple[str, int | None, int | None]:
    """ONE request with this key and model. No retries here: the pool decides what to try next.
    Returns (text, input tokens, output tokens); tokens are None when the provider didn't report them."""
    try:
        if provider == "gemini":
            body: dict = {"contents": [{"parts": [{"text": prompt}]}], "generationConfig": {"temperature": temperature}}
            if system:
                body["systemInstruction"] = {"parts": [{"text": system}]}
            resp = requests.post(f"{GEMINI_BASE}/models/{model}:generateContent", headers={"x-goog-api-key": key},
                                 json=body, timeout=REQUEST_TIMEOUT)
        elif provider in ("groq", "openai"):
            base = GROQ_BASE if provider == "groq" else OPENAI_BASE
            messages = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": prompt}]
            resp = requests.post(f"{base}/chat/completions", headers={"Authorization": f"Bearer {key}"},
                                 json={"model": model, "messages": messages, "temperature": temperature},
                                 timeout=REQUEST_TIMEOUT)
        else:
            raise LLMHTTPError(f"Unknown AI provider {provider}.", None, "bad_request")
    except requests.RequestException as exc:
        raise LLMHTTPError(f"{provider.capitalize()} could not be reached ({type(exc).__name__}).", None, "transient") from exc
    if resp.status_code != 200:
        raise _classify(provider, resp)
    try:
        data = resp.json()
        if provider == "gemini":
            meta = data.get("usageMetadata") or {}
            text = data["candidates"][0]["content"]["parts"][0]["text"].strip()
            return text, meta.get("promptTokenCount"), meta.get("candidatesTokenCount")
        usage = data.get("usage") or {}
        return data["choices"][0]["message"]["content"].strip(), usage.get("prompt_tokens"), usage.get("completion_tokens")
    except (ValueError, KeyError, IndexError, TypeError, AttributeError):
        raise LLMHTTPError(f"{provider.capitalize()} gave no answer.", 200, "bad_request")


def _ask_pooled(prompt: str, system: str | None, temperature: float) -> str:
    ctx = call_context.get() or {}
    tried: set = set()
    first_provider = None
    errors: list[str] = []
    attempts = pool.max_attempts()
    for n in range(attempts):
        cand = pool.acquire(ctx, exclude=tried)            # reserves a ledger row; raises LLMError when nothing is eligible
        if cand is None:
            break
        tried.add(cand["key_id"])
        first_provider = first_provider or cand["provider"]
        fallback = cand["provider"] != first_provider or n > 0
        t0 = time.perf_counter()
        try:
            text, tin, tout = _ask_direct(cand["provider"], cand["key"], cand["model"], prompt, system, temperature)
        except LLMHTTPError as exc:
            ms = (time.perf_counter() - t0) * 1000
            pool.finish(cand, ok=False, category=exc.category, ms=ms, fallback=fallback, retry_after=exc.retry_after)
            for fn in list(listeners):
                try:
                    fn(cand["provider"], cand["model"], False, ms, 0, 0)
                except Exception:  # noqa: BLE001
                    pass
            for fn in list(error_listeners):
                try:
                    fn(cand["provider"], str(exc))
                except Exception:  # noqa: BLE001
                    pass
            errors.append(f"{cand['provider']}: {exc.category}")
            if exc.category == "transient" and n + 1 < attempts:
                time.sleep(min(pool.backoff() * (2 ** n), 4.0))
            continue
        ms = (time.perf_counter() - t0) * 1000
        pool.finish(cand, ok=True, category="ok", ms=ms, fallback=fallback, tokens_in=tin, tokens_out=tout)
        _note_tokens(tin, tout)
        for fn in list(listeners):
            try:
                fn(cand["provider"], cand["model"], True, ms, int(tin or 0), int(tout or 0))
            except Exception:  # noqa: BLE001
                pass
        _tokens.set((0, 0))
        _used.set(_used.get() + (f"{cand['provider']}/{cand['model']}" + (" (fallback)" if fallback else ""),))
        return text
    if not tried:
        raise LLMError("No AI key is available right now (all are switched off, paused or at their limits).")
    raise LLMError("The AI service is busy or unavailable right now. Please try again in a few minutes. ("
                   + ", ".join(errors[-4:]) + ")")


def used_models() -> list[str]:
    """Models that answered during the current request, in order (duplicates removed)."""
    return list(dict.fromkeys(_used.get()))


def reset_used() -> None:
    _used.set(())


def ask_json(prompt: str, system: str | None, check, temperature: float = 0.0, kind: str = "array"):
    """
    Ask for JSON and validate it with `check(value)`, which returns the cleaned value or raises
    ValueError. One retry with a reminder if the first answer is not valid.
    """
    open_, close = ("[", "]") if kind == "array" else ("{", "}")
    last = None
    for extra in ("", f" Your previous answer was not valid. Reply with ONLY the JSON {kind}."):
        raw = ask_llm(prompt + extra, system=system, temperature=temperature)
        i, j = raw.find(open_), raw.rfind(close)
        try:
            if not 0 <= i < j:
                raise ValueError("no JSON in the answer")
            return check(json.loads(raw[i:j + 1]))
        except (ValueError, TypeError, KeyError) as exc:
            last = exc
    raise ValueError(f"The AI answer was not valid: {last}")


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
    for attempt in range(ATTEMPTS):
        model = _resolve_gemini_model()
        resp = requests.post(
            f"{GEMINI_BASE}/models/{model}:generateContent",
            params={"key": key}, json=body, timeout=REQUEST_TIMEOUT,
        )
        if resp.status_code == 200:
            data = resp.json()
            meta = data.get("usageMetadata") or {}
            _note_tokens(meta.get("promptTokenCount"), meta.get("candidatesTokenCount"))
            try:
                return data["candidates"][0]["content"]["parts"][0]["text"].strip()
            except (KeyError, IndexError):
                reason = data.get("promptFeedback", {}).get("blockReason", "no text returned")
                raise LLMError(f"Gemini gave no answer ({reason}).")
        if resp.status_code == 404:  # model retired
            if not AUTO_MODEL:
                raise LLMError(f"The configured model {model} is no longer available. Set GEMINI_MODEL in .env.")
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
    for attempt in range(ATTEMPTS):
        model = _resolve_groq_model()
        resp = requests.post(
            f"{GROQ_BASE}/chat/completions",
            headers={"Authorization": f"Bearer {key}"},
            json={"model": model, "messages": messages, "temperature": temperature},
            timeout=REQUEST_TIMEOUT,
        )
        if resp.status_code == 200:
            data = resp.json()
            usage = data.get("usage") or {}
            _note_tokens(usage.get("prompt_tokens"), usage.get("completion_tokens"))
            try:
                return data["choices"][0]["message"]["content"].strip()
            except (KeyError, IndexError):
                raise LLMError("Groq gave no answer (empty response).")
        if resp.status_code == 404:  # model retired
            if not AUTO_MODEL:
                raise LLMError(f"The configured model {model} is no longer available. Set GROQ_MODEL in .env.")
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
