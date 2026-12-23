"""
10J: AI key pool. The owner adds any number of Groq, Gemini or OpenAI API keys in Admin > AI management.

Rules
- Keys are write-only: encrypted at rest with the same Fernet key as Admin > API keys (derived from APP_SECRET,
  which comes from the deployment environment or the server's own git-ignored key file). Only a label and the
  last 4 characters are ever shown again. Deleting a key wipes its encrypted value.
- A key is chosen by ELIGIBILITY, never to get around a provider's own limits: switched on, not paused (cool-down
  after a rate limit, circuit breaker after repeated failures), under its own and the provider's / site's request,
  token and budget limits. Among eligible keys: priority, least used this month, or round robin (owner's choice).
- A refused key (401/403/"API key not valid") is marked invalid and never picked again until the owner edits it.
- OpenAI is a paid API: used only when the owner switches on paid AI, enables OpenAI, sets prices and a monthly
  budget, and the estimated spend this month is under that budget. Costs are ESTIMATES from the owner's prices and
  the token counts the provider reported; a call without token counts is counted at the configured ceiling.
- Every call reserves a ledger row first (inside one lock + transaction), so simultaneous requests can't all pass
  a limit that only one more call fits under. The ledger holds provider, model, feature, user id, token counts,
  timing and an error CATEGORY: never prompts, answers, resume or email text, never a key.
- No keys in the pool -> the app keeps using the .env / Admin > API keys values exactly as before.
"""
from __future__ import annotations

import datetime as dt
import itertools
import threading
import time

from . import audit, db, integrations, settings

PROVIDERS = ("groq", "gemini", "openai")
PAID = {"openai"}
DEFAULT_MODEL = {"groq": "openai/gpt-oss-120b", "gemini": "gemini-2.5-flash", "openai": ""}
LABELS = {"groq": "Groq", "gemini": "Google Gemini", "openai": "OpenAI API (paid, separate from ChatGPT)"}

_lock = threading.Lock()
_rr = {p: itertools.count() for p in PROVIDERS}


def cfg() -> dict:
    return settings.get("ai_pool")


def _month_start(now: float | None = None) -> float:
    d = dt.datetime.fromtimestamp(now or time.time(), tz=dt.timezone.utc)
    return dt.datetime(d.year, d.month, 1, tzinfo=dt.timezone.utc).timestamp()


def _day_start(now: float | None = None) -> float:
    d = dt.datetime.fromtimestamp(now or time.time(), tz=dt.timezone.utc)
    return dt.datetime(d.year, d.month, d.day, tzinfo=dt.timezone.utc).timestamp()


# ---- storage ----------------------------------------------------------------------------------------------------
def _enc(secret: str) -> str:
    return integrations._fernet().encrypt(secret.encode()).decode()


def _dec(blob: str) -> str | None:
    try:
        return integrations._fernet().decrypt(blob.encode()).decode()
    except Exception:  # noqa: BLE001 - APP_SECRET changed or value wiped
        return None


def add_key(provider: str, label: str, secret: str, *, model: str = "", priority: int = 100,
            daily_requests: int | None = None, monthly_requests: int | None = None, monthly_tokens: int | None = None,
            actor: int | None = None, ip: str | None = None) -> int:
    secret = secret.strip()
    if provider not in PROVIDERS:
        raise ValueError("Unknown provider.")
    if len(secret) < 16 or len(secret) > 400 or any(ch.isspace() for ch in secret):
        raise ValueError("That doesn't look like an API key.")
    now = time.time()
    with db.tx() as c:
        kid = c.execute("INSERT INTO ai_keys (provider, label, secret_enc, last4, model, priority, daily_requests, "
                        "monthly_requests, monthly_tokens, created_at, updated_at, created_by) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                        (provider, label.strip()[:80] or f"{provider} key", _enc(secret), secret[-4:], model, priority,
                         daily_requests, monthly_requests, monthly_tokens, now, now, actor)).lastrowid
        audit.record("ai_key_added", actor=actor, target=f"ai_key:{kid}",
                     details={"provider": provider, "label": label.strip()[:80]}, ip=ip, c=c)
    return kid


EDITABLE = ("label", "model", "priority", "daily_requests", "monthly_requests", "monthly_tokens", "status")


def update_key(kid: int, changes: dict, *, secret: str | None = None, actor: int | None = None,
               ip: str | None = None) -> None:
    row = db.one("SELECT * FROM ai_keys WHERE id = ? AND status != 'deleted'", (kid,))
    if not row:
        raise LookupError("No such key.")
    sets, args = [], []
    for k in EDITABLE:
        if k in changes:
            v = changes[k]
            if k == "status" and v not in ("active", "disabled"):
                raise ValueError("Status must be active or disabled.")
            sets.append(f"{k} = ?")
            args.append(v)
    if secret is not None:
        secret = secret.strip()
        if len(secret) < 16 or len(secret) > 400 or any(ch.isspace() for ch in secret):
            raise ValueError("That doesn't look like an API key.")
        sets += ["secret_enc = ?", "last4 = ?"]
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
        c.execute(f"UPDATE ai_keys SET {', '.join(sets)} WHERE id = ?", (*args, kid))   # noqa: S608 (column names are constants)
        audit.record("ai_key_changed", actor=actor, target=f"ai_key:{kid}",
                     details={"fields": sorted([k for k in EDITABLE if k in changes] + (["secret"] if secret else []))},
                     ip=ip, c=c)


def delete_key(kid: int, *, actor: int | None = None, ip: str | None = None) -> None:
    """The encrypted value is overwritten; the row stays (status 'deleted') so past usage keeps its label."""
    with db.tx() as c:
        n = c.execute("UPDATE ai_keys SET status = 'deleted', secret_enc = '', last4 = '', updated_at = ? "
                      "WHERE id = ? AND status != 'deleted'", (time.time(), kid)).rowcount
        if not n:
            raise LookupError("No such key.")
        audit.record("ai_key_deleted", actor=actor, target=f"ai_key:{kid}", ip=ip, c=c)


# ---- usage --------------------------------------------------------------------------------------------------------
def _count(c, where: str, args: tuple) -> dict:
    r = c.execute(f"SELECT COUNT(*) AS n, COALESCE(SUM(COALESCE(tokens_in,0) + COALESCE(tokens_out,0)),0) AS t, "   # noqa: S608
                  f"COALESCE(SUM(est_cost),0) AS cost FROM ai_usage WHERE state != 'failed' AND {where}", args).fetchone()
    return {"requests": r["n"], "tokens": r["t"], "cost": r["cost"]}


def _model_for(provider: str, key_row, route: dict | None) -> str:
    p = cfg()["providers"][provider]
    model = (route or {}).get("model") or key_row["model"] or p["model"] or DEFAULT_MODEL[provider]
    if p["allowed_models"] and model not in p["allowed_models"]:
        model = p["fallback_model"] if p["fallback_model"] in p["allowed_models"] else ""
    return model


def _blocked(c, provider: str, key, ctx: dict, now: float) -> str | None:
    """Why this key can't be used now (None = eligible). Every limit is checked, whatever the selection policy."""
    conf = cfg()
    p = conf["providers"][provider]
    if not p["enabled"]:
        return "provider_off"
    if provider in PAID:
        if not conf["paid_allowed"] or p["monthly_budget"] <= 0 or not (p["price_input_per_million"] and p["price_output_per_million"]):
            return "paid_not_configured"
        if _count(c, "provider = ? AND created_at >= ?", (provider, _month_start(now)))["cost"] >= p["monthly_budget"]:
            return "budget"
    if key["status"] != "active":
        return key["status"]
    if key["cooldown_until"] and key["cooldown_until"] > now:
        return "cooling_down"
    ms, ds = _month_start(now), _day_start(now)
    if key["daily_requests"] is not None and _count(c, "key_id = ? AND created_at >= ?", (key["id"], ds))["requests"] >= key["daily_requests"]:
        return "key_daily_limit"
    km = None
    if key["monthly_requests"] is not None or key["monthly_tokens"] is not None:
        km = _count(c, "key_id = ? AND created_at >= ?", (key["id"], ms))
        if key["monthly_requests"] is not None and km["requests"] >= key["monthly_requests"]:
            return "key_monthly_limit"
        if key["monthly_tokens"] is not None and km["tokens"] >= key["monthly_tokens"]:
            return "key_token_limit"
    if p["daily_requests"] is not None and _count(c, "provider = ? AND created_at >= ?", (provider, ds))["requests"] >= p["daily_requests"]:
        return "provider_daily_limit"
    if p["monthly_requests"] is not None or p["monthly_tokens"] is not None:
        pm = _count(c, "provider = ? AND created_at >= ?", (provider, ms))
        if p["monthly_requests"] is not None and pm["requests"] >= p["monthly_requests"]:
            return "provider_monthly_limit"
        if p["monthly_tokens"] is not None and pm["tokens"] >= p["monthly_tokens"]:
            return "provider_token_limit"
    return None


def _site_blocked(c, ctx: dict, now: float) -> str | None:
    conf = cfg()
    ds, ms = _day_start(now), _month_start(now)
    if conf["global_daily_requests"] is not None and _count(c, "created_at >= ?", (ds,))["requests"] >= conf["global_daily_requests"]:
        return "The site's AI limit for today is reached. It resets at 00:00 UTC."
    if conf["global_monthly_requests"] is not None and _count(c, "created_at >= ?", (ms,))["requests"] >= conf["global_monthly_requests"]:
        return "The site's AI limit for this month is reached."
    uid, feature = ctx.get("user_id"), ctx.get("feature")
    if uid and not ctx.get("owner") and conf["user_daily_requests"] is not None and \
            _count(c, "user_id = ? AND created_at >= ?", (uid, ds))["requests"] >= conf["user_daily_requests"]:
        return "You've reached today's AI limit. It resets at 00:00 UTC."
    if feature and feature in conf["feature_daily_requests"] and \
            _count(c, "feature = ? AND created_at >= ?", (feature, ds))["requests"] >= conf["feature_daily_requests"][feature]:
        return "This AI feature has reached its limit for today. It resets at 00:00 UTC."
    return None


class Pool:
    """Installed as app.llm.pool."""

    def active(self) -> bool:
        return bool(db.scalar("SELECT 1 FROM ai_keys WHERE status != 'deleted' LIMIT 1"))

    def max_attempts(self) -> int:
        return cfg()["max_attempts"]

    def backoff(self) -> float:
        return cfg()["backoff_seconds"]

    def _order(self, ctx: dict) -> list[str]:
        conf = cfg()
        order = [p for p in conf["order"] if p in PROVIDERS] + [p for p in PROVIDERS if p not in conf["order"]]
        route = conf["feature_routes"].get(ctx.get("feature") or "", {})
        if route.get("provider"):
            order = [route["provider"]] + [p for p in order if p != route["provider"]]
        return order

    def acquire(self, ctx: dict, exclude: set) -> dict | None:
        """Pick an eligible key and reserve a ledger row for it, atomically. None when no other key is eligible."""
        from .. import llm
        conf = cfg()
        now = time.time()
        route = conf["feature_routes"].get(ctx.get("feature") or "") or None
        with _lock, db.tx() as c:
            why = _site_blocked(c, ctx, now)
            if why:
                if exclude:
                    return None
                raise llm.LLMError(why)
            for provider in self._order(ctx):
                rows = [r for r in c.execute("SELECT * FROM ai_keys WHERE provider = ? AND status != 'deleted' ORDER BY "
                                             "priority, id", (provider,)).fetchall() if r["id"] not in exclude]
                ok = [r for r in rows if _blocked(c, provider, r, ctx, now) is None]
                if not ok:
                    continue
                if conf["selection"] == "least_used":
                    ms = _month_start(now)
                    ok.sort(key=lambda r: (_count(c, "key_id = ? AND created_at >= ?", (r["id"], ms))["requests"], r["priority"], r["id"]))
                elif conf["selection"] == "round_robin":
                    i = next(_rr[provider]) % len(ok)
                    ok = ok[i:] + ok[:i]
                for r in ok:
                    secret = _dec(r["secret_enc"])
                    if not secret:
                        c.execute("UPDATE ai_keys SET status = 'invalid', last_error = 'cannot_decrypt', last_error_at = ? "
                                  "WHERE id = ?", (now, r["id"]))
                        continue
                    model = _model_for(provider, r, route if route and route.get("provider") in ("", provider) else None)
                    if not model:
                        continue
                    uid = c.execute("INSERT INTO ai_usage (key_id, provider, model, feature, user_id, state, created_at) "
                                    "VALUES (?,?,?,?,?,'pending',?)", (r["id"], provider, model, ctx.get("feature"),
                                                                       ctx.get("user_id"), now)).lastrowid
                    return {"key_id": r["id"], "provider": provider, "model": model, "key": secret,
                            "label": r["label"], "usage_id": uid}
        if exclude:
            return None
        raise llm.LLMError("No AI key is available right now (all are switched off, paused or at their limits).")

    def finish(self, cand: dict, *, ok: bool, category: str, ms: float, fallback: bool,
               tokens_in=None, tokens_out=None, retry_after: float | None = None) -> None:
        conf = cfg()
        now = time.time()
        p = conf["providers"][cand["provider"]]
        measured = tokens_in is not None and tokens_out is not None
        cost = None
        if cand["provider"] in PAID:
            if measured:
                cost = (tokens_in * p["price_input_per_million"] + tokens_out * p["price_output_per_million"]) / 1e6
            elif ok:           # not reported: count the whole remaining budget share conservatively (one request = 1%)
                cost = p["monthly_budget"] * 0.01
        with _lock, db.tx() as c:
            c.execute("UPDATE ai_usage SET state = ?, category = ?, tokens_in = ?, tokens_out = ?, measured = ?, est_cost = ?, "
                      "ms = ?, fallback = ? WHERE id = ?", ("ok" if ok else "failed", category, tokens_in, tokens_out,
                                                           int(measured), cost, int(ms), int(fallback), cand["usage_id"]))
            if ok:
                c.execute("UPDATE ai_keys SET last_ok_at = ?, fail_streak = 0 WHERE id = ?", (now, cand["key_id"]))
                return
            row = c.execute("SELECT fail_streak FROM ai_keys WHERE id = ?", (cand["key_id"],)).fetchone()
            streak = (row["fail_streak"] if row else 0) + 1
            cool = None
            if category in ("rate_limited", "quota"):
                cool = now + max(retry_after or 0, conf["cooldown_seconds"] if category == "rate_limited" else 3600)
            elif streak >= conf["breaker_failures"]:
                cool = now + conf["breaker_seconds"]          # circuit breaker: a key that keeps failing rests
            status_sql = ", status = 'invalid'" if category == "auth" else ""
            c.execute(f"UPDATE ai_keys SET last_error_at = ?, last_error = ?, fail_streak = ?, "   # noqa: S608
                      f"cooldown_until = COALESCE(?, cooldown_until){status_sql} WHERE id = ?",
                      (now, category, streak, cool, cand["key_id"]))
            if category == "auth":
                audit.record("ai_key_refused", target=f"ai_key:{cand['key_id']}",
                             details={"provider": cand["provider"]}, c=c)


pool = Pool()


def install() -> None:
    from .. import llm
    llm.pool = pool


# ---- admin views ----------------------------------------------------------------------------------------------------
def key_rows(now: float | None = None) -> list[dict]:
    now = now or time.time()
    ds, ms = _day_start(now), _month_start(now)
    out = []
    with db.tx() as c:
        for r in c.execute("SELECT * FROM ai_keys WHERE status != 'deleted' ORDER BY provider, priority, id").fetchall():
            day, month = _count(c, "key_id = ? AND created_at >= ?", (r["id"], ds)), _count(c, "key_id = ? AND created_at >= ?", (r["id"], ms))
            fails = c.execute("SELECT COUNT(*) FROM ai_usage WHERE key_id = ? AND state = 'failed' AND created_at >= ?",
                              (r["id"], ms)).fetchone()[0]
            limited = c.execute("SELECT COUNT(*) FROM ai_usage WHERE key_id = ? AND category IN ('rate_limited','quota') "
                                "AND created_at >= ?", (r["id"], ms)).fetchone()[0]
            why = _blocked(c, r["provider"], r, {}, now)
            left = None
            if r["monthly_requests"] is not None:
                left = max(0, r["monthly_requests"] - month["requests"])
            out.append({
                "id": r["id"], "provider": r["provider"], "label": r["label"], "masked": f"••••{r['last4']}",
                "model": r["model"] or cfg()["providers"][r["provider"]]["model"] or DEFAULT_MODEL[r["provider"]],
                "status": r["status"], "eligible": why is None, "blocked_reason": why, "priority": r["priority"],
                "rate_limited_until": r["cooldown_until"] if r["cooldown_until"] and r["cooldown_until"] > now else None,
                "limits": {"daily_requests": r["daily_requests"], "monthly_requests": r["monthly_requests"],
                           "monthly_tokens": r["monthly_tokens"]},
                "usage": {"today": day["requests"], "month": month["requests"], "month_tokens": month["tokens"],
                          "month_failed": fails, "month_rate_limited": limited,
                          "month_est_cost": round(month["cost"], 4) if r["provider"] in PAID else None},
                "monthly_requests_left": left,
                "last_ok_at": r["last_ok_at"], "last_error_at": r["last_error_at"], "last_error": r["last_error"],
                "created_at": r["created_at"],
            })
    return out


def usage_report(provider: str | None = None, key_id: int | None = None, model: str | None = None,
                 feature: str | None = None, state: str | None = None, since: float | None = None,
                 until: float | None = None) -> dict:
    where, args = ["1=1"], []
    for col, v in (("provider", provider), ("key_id", key_id), ("model", model), ("feature", feature), ("state", state)):
        if v not in (None, ""):
            where.append(f"u.{col} = ?")
            args.append(v)
    if since:
        where.append("u.created_at >= ?")
        args.append(since)
    if until:
        where.append("u.created_at < ?")
        args.append(until)
    w = " AND ".join(where)
    rows = db.all_(f"SELECT date(u.created_at, 'unixepoch') AS day, u.provider, COALESCE(k.label, '') AS label, u.model, "   # noqa: S608
                   f"COALESCE(u.feature, '') AS feature, COUNT(*) AS requests, SUM(u.state = 'ok') AS ok, "
                   f"SUM(u.state = 'failed') AS failed, SUM(u.category IN ('rate_limited','quota')) AS limited, "
                   f"SUM(u.category = 'quota') AS quota, SUM(u.fallback) AS fallback, "
                   f"SUM(CASE WHEN u.measured = 1 THEN u.tokens_in ELSE 0 END) AS tokens_in, "
                   f"SUM(CASE WHEN u.measured = 1 THEN u.tokens_out ELSE 0 END) AS tokens_out, "
                   f"SUM(u.state = 'ok' AND u.measured = 0) AS unmeasured, ROUND(SUM(COALESCE(u.est_cost,0)), 4) AS est_cost "
                   f"FROM ai_usage u LEFT JOIN ai_keys k ON k.id = u.key_id WHERE {w} "
                   f"GROUP BY day, u.provider, label, u.model, feature ORDER BY day DESC, u.provider, label", tuple(args))
    return {"rows": rows, "notes": ["Tokens are what the provider reported (measured). 'unmeasured' = successful "
                                    "calls whose token counts the provider didn't send.",
                                    "Cost is an ESTIMATE from the prices you entered, not the provider's bill."]}


def providers_view() -> dict:
    conf = cfg()
    with db.tx() as c:
        counts = {p: c.execute("SELECT COUNT(*) FROM ai_keys WHERE provider = ? AND status = 'active'", (p,)).fetchone()[0]
                  for p in PROVIDERS}
    return {p: {"label": LABELS[p], "paid": p in PAID, "active_keys": counts[p], **conf["providers"][p],
                "default_model": DEFAULT_MODEL[p] or None} for p in PROVIDERS}
