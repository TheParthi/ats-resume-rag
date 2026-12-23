"""Connects the SaaS layer to the existing app: routers, the gate middleware, AI counters and live settings."""
from __future__ import annotations

from fastapi import FastAPI

from . import ai_pool, account, admin, analytics, billing, contacts, export, gate, gmail, google, inbox, integrations, intel, metrics, observability, outreach, referral_intel, settings, tracking


def _ai_call(provider: str, model: str, ok: bool, ms: float, tokens_in: int, tokens_out: int) -> None:
    name = f"{provider}/{model}"
    metrics.incr("ai_call", f"{name}:{'ok' if ok else 'error'}", 1, ms)
    if tokens_in or tokens_out:
        metrics.incr("ai_tokens_in", name, 1, tokens_in)
        metrics.incr("ai_tokens_out", name, 1, tokens_out)


def _ai_error(provider: str, message: str) -> None:
    import logging
    kind = observability.classify_ai_error(message)
    metrics.incr("ai_error", f"{provider}:{kind}")
    observability.event("ai_error", logging.WARNING, provider=provider, kind=kind)


def _apply(key: str, value: dict) -> None:
    from .. import limits, llm
    if key == "ai":
        llm.overrides.update(enabled=value["enabled"], primary=value["primary"],
                             groq_model=value["groq_model"], gemini_model=value["gemini_model"])
    elif key == "rate_limits":
        limits.shared.set_limits(value)


def install(app: FastAPI) -> None:
    """Call BEFORE the rate limiter and CORS are added, so the gate runs inside them."""
    from .. import llm
    app.include_router(google.router)
    app.include_router(account.router)
    app.include_router(billing.router)
    app.include_router(admin.router)
    app.include_router(tracking.router)
    app.include_router(gmail.router)
    app.include_router(referral_intel.router)
    app.include_router(outreach.router)
    app.include_router(analytics.router)
    app.include_router(intel.router)
    app.include_router(contacts.router)
    app.include_router(contacts.admin_router)
    app.include_router(inbox.router)
    app.include_router(export.router)          # 10G: download my data
    app.add_middleware(gate.SaasGate)
    ai_pool.install()                          # 10J: admin-managed AI keys (inactive while the pool is empty)
    if _ai_call not in llm.listeners:
        llm.listeners.append(_ai_call)
    if _ai_error not in llm.error_listeners:
        llm.error_listeners.append(_ai_error)
    observability.setup()
    settings.on_change(_apply)


def startup() -> None:
    """Load the saved settings into the AI layer and the limiter, and start the counter thread."""
    integrations.load_all()          # owner-managed API keys into this process's environment
    for key in ("ai", "rate_limits"):
        _apply(key, settings.get(key))
    metrics.start()


def shutdown() -> None:
    metrics.stop()
