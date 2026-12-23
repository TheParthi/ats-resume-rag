"""
Several accounts per DATA provider (Hunter, Apollo, Headcount Labs) with automatic account-level fallback.
The AI providers (Groq / Gemini / OpenAI) already have the same thing in ai_pool.py; this module mirrors its rules.

Accounts
- The key saved in Admin > API keys is the "main key": it is always an account (priority 0, not editable here).
  Extra accounts are added in Admin > Providers. Keys are write-only, Fernet-encrypted with the same key as every
  other stored secret; only a label and the last 4 characters are shown again. Deleting wipes the encrypted value.
- Compliance: a provider's second, third... account is used ONLY after the owner confirms (data_providers.
  multi_account_confirmed) that each account is separately entitled under the provider's terms. Until then only the
  first USABLE account is used (a disabled or refused key may be replaced, but limits are never stretched).

Picking an account (inside one lock per provider, so two requests can't both take the last unit of a budget)
- skipped: disabled / invalid / deleted, cooling down (rate limit or circuit breaker), exhausted for the month
  (the provider itself reported the allowance used up), over the owner's monthly budget or daily request cap.
- among the rest: priority, then id. At most `max_accounts_per_request` are tried per request (never a loop).

What moves on to the next account, and what doesn't
- next account: rate limited, timeout, unreachable, server error, unreadable answer, provider-confirmed exhaustion.
- key refused (auth): the account is marked invalid, then the next one is tried.
- stops at once (same answer on every account): the person's own share used up, the platform cap reached, feature
  switched off, a bad request.
A temporary failure never marks an account exhausted; only the provider's own numbers do.

Every usage row written while an account is active carries its id, the feature, a request id and the attempt number.
"""
from __future__ import annotations

import contextvars
import datetime as dt
import threading
import time
import uuid

from . import audit, db, settings

PROVIDERS = {"hunter": "HUNTER_API_KEY", "apollo": "APOLLO_API_KEY", "headcount": "HEADCOUNT_API_KEY"}
LABELS = {"hunter": "Hunter", "apollo": "Apollo.io", "headcount": "Headcount Labs"}
CAPABILITY = {"hunter": "contact_discovery", "apollo": "contact_discovery", "headcount": "company_job_data"}
BUDGET_UNIT = {"hunter": "credits", "apollo": "credits", "headcount": "records"}
MAIN = 0                                 # the virtual account id of the Admin > API keys value

TEMPORARY = {"rate_limited", "timeout", "unreachable", "provider_error", "bad_json", "usage_unknown"}
BUDGET = {"account_budget"}                  # the owner's per-account budget: skip it, nothing is marked
EXHAUSTED = {"account_exhausted"}
AUTH = {"auth"}

_locks = {p: threading.RLock() for p in PROVIDERS}
_current: contextvars.ContextVar[dict | None] = contextvars.ContextVar("data_account", default=None)
_request: contextvars.ContextVar[dict | None] = contextvars.ContextVar("data_request", default=None)


def cfg() -> dict:
    return settings.get("data_providers")


def _month_start(now: float | None = None) -> float:
    d = dt.datetime.fromtimestamp(now or time.time(), tz=dt.timezone.utc)
    return dt.datetime(d.year, d.month, 1, tzinfo=dt.timezone.utc).timestamp()


def _next_month(now: float | None = None) -> float:
    d = dt.datetime.fromtimestamp(now or time.time(), tz=dt.timezone.utc)
    y, m = (d.year + 1, 1) if d.month == 12 else (d.year, d.month + 1)
    return dt.datetime(y, m, 1, tzinfo=dt.timezone.utc).timestamp()


def _day_start(now: float | None = None) -> float:
    d = dt.datetime.fromtimestamp(now or time.time(), tz=dt.timezone.utc)
    return dt.datetime(d.year, d.month, d.day, tzinfo=dt.timezone.utc).timestamp()


def _enc(secret: str) -> str:
    from .ai_pool import _enc as enc
    return enc(secret)


def _dec(blob: str) -> str | None:
    from .ai_pool import _dec as dec
    return dec(blob)


def _env(name: str) -> str:
    import os
    return (os.environ.get(name) or "").strip()


# ---- what the provider modules call ----------------------------------------------------------------------------------
def key_for(env_name: str) -> str | None:
    """The key of the account in use for this request, or None (= use the main key as before)."""
    cur = _current.get()
    if cur and PROVIDERS.get(cur["provider"]) == env_name:
        return cur["key"]
    return None


def usage_tags() -> dict:
    """Columns added to a provider_usage row: which account, feature, request and attempt."""
    cur, req = _current.get(), _request.get() or {}
    return {"account_id": (cur or {}).get("id") or None, "feature": req.get("feature"), "request_id": req.get("id"),
            "attempt": (cur or {}).get("attempt"), "fallback_reason": (cur or {}).get("fallback_reason")}


def active() -> bool:
    """True while run() has picked an account (the main key included) for this call."""
    return _current.get() is not None


def current_account_id() -> int | None:
    cur = _current.get()
    return cur["id"] if cur and cur["id"] else None


class request:
    """`with data_accounts.request("contact_search"):` tags every provider call made inside with one request id."""

    def __init__(self, feature: str):
        self.value = {"id": uuid.uuid4().hex[:16], "feature": feature}

    def __enter__(self):
        self.token = _request.set(self.value)
        return self.value

    def __exit__(self, *exc):
        _request.reset(self.token)


# ---- account storage ---------------------------------------------------------------------------------------------
def _check_secret(secret: str) -> str:
    secret = secret.strip()
    if len(secret) < 16 or len(secret) > 400 or any(ch.isspace() for ch in secret):
        raise ValueError("That doesn't look like an API key.")
    return secret


def add_account(provider: str, label: str, secret: str, *, priority: int = 100, monthly_budget: float | None = None,
                daily_requests: int | None = None, actor: int | None = None, ip: str | None = None) -> int:
    if provider not in PROVIDERS:
        raise ValueError("Unknown provider.")
    secret = _check_secret(secret)
    now = time.time()
    with db.tx() as c:
        aid = c.execute("INSERT INTO provider_accounts (provider, label, secret_enc, last4, priority, monthly_budget, "
                        "daily_requests, created_at, updated_at, created_by) VALUES (?,?,?,?,?,?,?,?,?,?)",
                        (provider, label.strip()[:80] or f"{LABELS[provider]} account", _enc(secret), secret[-4:],
                         max(1, int(priority)), monthly_budget, daily_requests, now, now, actor)).lastrowid
        audit.record("provider_account_added", actor=actor, target=f"provider_account:{aid}",
                     details={"provider": provider, "label": label.strip()[:80]}, ip=ip, c=c)
    return aid


EDITABLE = ("label", "priority", "monthly_budget", "daily_requests", "status")


def update_account(aid: int, changes: dict, *, secret: str | None = None, actor: int | None = None,
                   ip: str | None = None, provider: str | None = None) -> None:
    if aid == MAIN:                                   # the main key: only its state can be reset here
        if provider not in PROVIDERS or secret is not None or set(changes) - {"status"}:
            raise ValueError("The main key is changed in Admin › API keys.")
        with db.tx() as c:
            _save_main(c, provider, {"status": changes.get("status", "active"), "fail_streak": 0,
                                     "cooldown_until": None, "exhausted_until": None})
            audit.record("provider_account_changed", actor=actor, target=f"provider_main:{provider}",
                         details={"fields": ["status"]}, ip=ip, c=c)
        return
    row = db.one("SELECT * FROM provider_accounts WHERE id = ? AND status != 'deleted'", (aid,))
    if not row:
        raise LookupError("No such account.")
    sets, args = [], []
    for k in EDITABLE:
        if k in changes:
            v = changes[k]
            if k == "status" and v not in ("active", "disabled"):
                raise ValueError("Status must be active or disabled.")
            if k == "priority":
                v = max(1, int(v))
            if k == "label":
                v = str(v).strip()[:80] or row["label"]
            sets.append(f"{k} = ?")
            args.append(v)
    if secret is not None:
        secret = _check_secret(secret)
        sets += ["secret_enc = ?", "last4 = ?", "exhausted_until = NULL", "provider_used = NULL", "provider_available = NULL"]
        args += [_enc(secret), secret[-4:]]
    if secret is not None or changes.get("status") == "active":
        sets += ["fail_streak = 0", "cooldown_until = NULL"]
        if row["status"] == "invalid" and "status" not in changes:
            sets.append("status = 'active'")
    if not sets:
        return
    sets.append("updated_at = ?")
    args.append(time.time())
    with db.tx() as c:
        c.execute(f"UPDATE provider_accounts SET {', '.join(sets)} WHERE id = ?", (*args, aid))  # noqa: S608 (constant names)
        audit.record("provider_account_changed", actor=actor, target=f"provider_account:{aid}",
                     details={"fields": sorted([k for k in EDITABLE if k in changes] + (["secret"] if secret else []))},
                     ip=ip, c=c)


def delete_account(aid: int, *, actor: int | None = None, ip: str | None = None) -> None:
    """The encrypted value is overwritten; the row stays ('deleted') so past usage keeps its label."""
    with db.tx() as c:
        n = c.execute("UPDATE provider_accounts SET status = 'deleted', secret_enc = '', last4 = '', updated_at = ? "
                      "WHERE id = ? AND status != 'deleted'", (time.time(), aid)).rowcount
        if not n:
            raise LookupError("No such account.")
        audit.record("provider_account_deleted", actor=actor, target=f"provider_account:{aid}", ip=ip, c=c)


# ---- eligibility -------------------------------------------------------------------------------------------------
def _spent(c, provider: str, aid: int | None, since: float) -> float:
    """Units this account used: credits for Hunter/Apollo, records for Headcount. Cached answers cost 0."""
    col = "records" if provider == "headcount" else "credits"
    where = "account_id IS NULL" if not aid else "account_id = ?"
    args = (provider, since) if not aid else (provider, since, aid)
    return float(c.execute(f"SELECT COALESCE(SUM({col}),0) FROM provider_usage WHERE provider = ? AND created_at >= ? "  # noqa: S608
                           f"AND {where}", args).fetchone()[0] or 0)


def _requests_today(c, provider: str, aid: int | None, now: float) -> int:
    where = "account_id IS NULL" if not aid else "account_id = ?"
    args = (provider, _day_start(now)) if not aid else (provider, _day_start(now), aid)
    return int(c.execute(f"SELECT COUNT(*) FROM provider_usage WHERE provider = ? AND cached = 0 AND created_at >= ? "  # noqa: S608
                         f"AND {where}", args).fetchone()[0] or 0)


def _main_row(provider: str) -> dict | None:
    if not _env(PROVIDERS[provider]):
        return None
    st = db.one("SELECT value FROM provider_main_state WHERE provider = ?", (provider,))
    import json
    s = json.loads(st["value"]) if st else {}
    return {"id": MAIN, "provider": provider, "label": "Main key (Admin › API keys)", "status": s.get("status", "active"),
            "priority": 0, "monthly_budget": None, "daily_requests": None, "cooldown_until": s.get("cooldown_until"),
            "exhausted_until": s.get("exhausted_until"), "fail_streak": s.get("fail_streak", 0),
            "last_ok_at": s.get("last_ok_at"), "last_error_at": s.get("last_error_at"), "last_error": s.get("last_error"),
            "last_check_at": s.get("last_check_at"), "provider_used": s.get("provider_used"),
            "provider_available": s.get("provider_available"), "provider_reset": s.get("provider_reset"),
            "last4": _env(PROVIDERS[provider])[-4:], "main": True}


def _save_main(c, provider: str, changes: dict) -> None:
    import json
    row = c.execute("SELECT value FROM provider_main_state WHERE provider = ?", (provider,)).fetchone()
    s = json.loads(row["value"]) if row else {}
    s.update(changes)
    c.execute("INSERT INTO provider_main_state (provider, value, updated_at) VALUES (?,?,?) ON CONFLICT(provider) "
              "DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at", (provider, json.dumps(s), time.time()))


def accounts(provider: str) -> list[dict]:
    """Every account of a provider in routing order (main key first), deleted ones left out."""
    rows = [dict(r) for r in db.all_("SELECT * FROM provider_accounts WHERE provider = ? AND status != 'deleted' "
                                     "ORDER BY priority, id", (provider,))]
    for r in rows:
        r["main"] = False
    main = _main_row(provider)
    return ([main] if main else []) + rows


def blocked(c, acct: dict, now: float) -> str | None:
    """Why this account can't take a request now. None = eligible."""
    if acct["status"] != "active":
        return acct["status"]                                 # disabled / invalid
    if acct.get("exhausted_until") and acct["exhausted_until"] > now:
        return "exhausted"
    if acct.get("cooldown_until") and acct["cooldown_until"] > now:
        return "cooling_down"
    aid = acct["id"] or None
    if acct.get("monthly_budget") is not None and _spent(c, acct["provider"], aid, _month_start(now)) >= acct["monthly_budget"]:
        return "budget_used"
    if acct.get("daily_requests") is not None and _requests_today(c, acct["provider"], aid, now) >= acct["daily_requests"]:
        return "daily_limit"
    return None


def route(provider: str, now: float | None = None) -> list[dict]:
    """The accounts this provider would try, in order, each with its blocked reason (None = would be used)."""
    now = now or time.time()
    allowed_many = cfg()["multi_account_confirmed"].get(provider, False)
    out, usable_seen = [], False
    with db.tx() as c:
        for a in accounts(provider):
            why = blocked(c, a, now)
            if usable_seen and not allowed_many:
                why = why or "not_confirmed"                 # a further account needs the owner's terms confirmation
            if a["status"] == "active":
                usable_seen = True
            out.append({**a, "blocked": why})
    return out


# ---- running a call with account fallback --------------------------------------------------------------------------
def _mark(provider: str, aid: int, **changes) -> None:
    with db.tx() as c:
        if aid == MAIN:
            _save_main(c, provider, changes)
            return
        sets = ", ".join(f"{k} = ?" for k in changes)
        c.execute(f"UPDATE provider_accounts SET {sets} WHERE id = ?", (*changes.values(), aid))  # noqa: S608


def note_provider_numbers(used: float | None, available: float | None, reset: str | None = None) -> None:
    """The provider's own usage numbers for the account in use (Hunter /account, Headcount headers)."""
    cur = _current.get()
    if not cur or used is None:
        return
    _mark(cur["provider"], cur["id"], provider_used=used, provider_available=available, provider_reset=reset,
          last_check_at=time.time())


def configured(provider: str) -> bool:
    return bool(_env(PROVIDERS[provider])) or bool(db.scalar(
        "SELECT 1 FROM provider_accounts WHERE provider = ? AND status = 'active' LIMIT 1", (provider,)))


def can_spend(units: float = 1.0) -> bool:
    """False when the account in use would go over the owner's monthly budget for it."""
    cur = _current.get()
    if not cur or not cur["id"]:
        return True
    row = db.one("SELECT monthly_budget FROM provider_accounts WHERE id = ?", (cur["id"],))
    if not row or row["monthly_budget"] is None:
        return True
    with db.tx() as c:
        return _spent(c, cur["provider"], cur["id"], _month_start()) + units <= row["monthly_budget"]


def run(provider: str, fn):
    """Call fn() with the first eligible account active; on an account-level failure try the next one.
    Raises the last error when no account could answer (or immediately for errors that aren't account-specific)."""
    from .contacts import ProviderError
    conf = cfg()
    lock = _locks[provider]
    tried, last_err, reason = 0, None, None
    if not db.scalar("SELECT 1 FROM provider_accounts WHERE provider = ? AND status != 'deleted' LIMIT 1", (provider,)):
        return fn()           # no extra accounts: exactly the behaviour before accounts existed (main key)
    with lock:
        plan = [a for a in route(provider) if a["blocked"] is None]
        if not plan:
            states = {a["blocked"] for a in route(provider)}
            if not accounts(provider):
                raise ProviderError("not_configured", "This search isn't set up yet.", 409)
            raise ProviderError("all_accounts_unavailable", "This search is unavailable right now. Try again later.",
                                429 if states & {"exhausted", "budget_used", "daily_limit", "cooling_down"} else 502)
        for a in plan[:conf["max_accounts_per_request"]]:
            key = _env(PROVIDERS[provider]) if a["id"] == MAIN else _dec(a["secret_enc"])
            if not key:
                _mark(provider, a["id"], status="invalid", last_error="cannot_decrypt", last_error_at=time.time())
                continue
            if tried:
                time.sleep(conf["backoff_seconds"])
            tried += 1
            token = _current.set({"id": a["id"], "provider": provider, "key": key, "attempt": tried,
                                  "fallback_reason": reason})
            try:
                out = fn()
            except ProviderError as e:
                now = time.time()
                if e.code in AUTH:
                    _mark(provider, a["id"], status="invalid", last_error="auth", last_error_at=now)
                    audit.record("provider_account_refused", target=f"provider_account:{a['id']}",
                                 details={"provider": provider})
                elif e.code in EXHAUSTED:
                    _mark(provider, a["id"], exhausted_until=_next_month(now), last_error=e.code, last_error_at=now)
                elif e.code in BUDGET:
                    pass
                elif e.code in TEMPORARY:
                    streak = (a.get("fail_streak") or 0) + 1
                    cool = now + conf["cooldown_seconds"] if e.code == "rate_limited" else \
                        (now + conf["breaker_seconds"] if streak >= conf["breaker_failures"] else None)
                    ch = {"fail_streak": streak, "last_error": e.code, "last_error_at": now}
                    if cool:
                        ch["cooldown_until"] = cool
                    _mark(provider, a["id"], **ch)
                else:
                    raise                                    # not about this account: same answer on every account
                last_err, reason = e, e.code
                continue
            finally:
                _current.reset(token)
            _mark(provider, a["id"], last_ok_at=time.time(), fail_streak=0)
            return out
    if last_err is not None:
        if last_err.code in EXHAUSTED:
            raise ProviderError("all_accounts_unavailable", "This search has reached its limit for now. Saved "
                                "results are still here.", 429)
        raise last_err
    raise ProviderError("all_accounts_unavailable", "This search is unavailable right now. Try again later.", 502)


# ---- admin views ---------------------------------------------------------------------------------------------------
def account_rows(now: float | None = None) -> list[dict]:
    now = now or time.time()
    ms = _month_start(now)
    out = []
    for p in PROVIDERS:
        for a in route(p, now):
            with db.tx() as c:
                spent = _spent(c, p, a["id"] or None, ms)
                aid_sql = "account_id IS NULL" if not a["id"] else "account_id = ?"
                args = (p, ms) if not a["id"] else (p, ms, a["id"])
                stats = c.execute(f"SELECT COUNT(*) AS n, SUM(ok = 0) AS failed, SUM(cached) AS cached, "  # noqa: S608
                                  f"SUM(fallback_reason IS NOT NULL) AS fallback FROM provider_usage "
                                  f"WHERE provider = ? AND created_at >= ? AND {aid_sql}", args).fetchone()
            budget = a.get("monthly_budget")
            pa, pu = a.get("provider_available"), a.get("provider_used")
            out.append({
                "id": a["id"], "main": a.get("main", False), "provider": p, "provider_label": LABELS[p],
                "capability": CAPABILITY[p], "label": a["label"], "masked": f"••••{a.get('last4') or ''}",
                "status": a["status"], "state": a["blocked"] or "ready", "priority": a["priority"],
                "unit": BUDGET_UNIT[p], "monthly_budget": budget, "used_this_month": spent,
                "budget_left": None if budget is None else max(0.0, budget - spent),
                "provider_reported": None if pu is None else {"used": pu, "available": pa,
                                                              "left": None if pa is None else max(0.0, pa - pu),
                                                              "reset": a.get("provider_reset"),
                                                              "checked_at": a.get("last_check_at")},
                "daily_requests": a.get("daily_requests"),
                "requests_this_month": stats["n"] or 0, "failed_this_month": stats["failed"] or 0,
                "cached_this_month": stats["cached"] or 0, "fallback_this_month": stats["fallback"] or 0,
                "cooldown_until": a["cooldown_until"] if a.get("cooldown_until") and a["cooldown_until"] > now else None,
                "exhausted_until": a["exhausted_until"] if a.get("exhausted_until") and a["exhausted_until"] > now else None,
                "last_ok_at": a.get("last_ok_at"), "last_error_at": a.get("last_error_at"),
                "last_error": a.get("last_error"), "last_check_at": a.get("last_check_at"),
                "next_reset": _next_month(now),
            })
    return out
