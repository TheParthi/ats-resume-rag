"""
Everything the owner controls from the admin panel. The database is the source of truth; the values
below are only the starting point for a brand-new database. Every value is validated before it is
saved, and the backend reads these values on every request, so a change applies at once.

Feature registry: each feature is a group of endpoints. "metered" features record every successful
use in the usage ledger and can have a limit; the others can still be switched off or limited.
"""
from __future__ import annotations

import json
import os
import threading
import time
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from . import db


def _open_unless_private_beta() -> bool:
    """23 Dec 2026: a server started with LANDED_PRIVATE_BETA=1 begins with sign-ups and Apollo OFF, so a fresh
    database is safe even before deploy/beta_lock.py runs. Without the variable (laptop, tests) they stay on."""
    return os.environ.get("LANDED_PRIVATE_BETA", "").strip() != "1"

FEATURES: dict[str, dict] = {
    "optimization":   {"label": "Resume optimisation", "metered": True,
                       "help": "AI rewrite of a resume for a job (the guided journey's main step)."},
    "ats_analysis":   {"label": "ATS analysis", "metered": True, "help": "Full ATS and quality score of a resume."},
    "jd_analysis":    {"label": "Job description analysis", "metered": True,
                       "help": "Match against a job description and the keyword gap."},
    "cover_letter":   {"label": "Cover letters", "metered": True, "help": "AI cover letter."},
    "interview_prep": {"label": "Interview preparation", "metered": True, "help": "AI interview questions."},
    "referral_assist": {"label": "Referral requests", "metered": True,
                        "help": "AI referral request, who to contact (search links only) and follow-ups. "
                                "Nothing is sent or looked up by Landed."},
    "export_docx":    {"label": "Word (DOCX) export", "metered": True, "help": "Built on the server."},
    "export_pdf":     {"label": "PDF export", "metered": True,
                       "help": "Printed by the browser. The allowance is checked before printing, but a visitor "
                               "can still use the browser's own Print command (see the setup guide)."},
    "job_ai":         {"label": "AI job insights", "metered": True,
                       "help": "Recommended jobs and the AI summary of a job posting."},
    "contact_search": {"label": "Contact searches", "metered": True,
                       "help": "Company contact searches that needed a new lookup. A search answered from the saved "
                               "copy is free; one search counts once however many sources it used."},
    "inbox_ai":       {"label": "AI reading of job replies", "metered": True,
                       "help": "AI summary of one job email from the user's own Gmail, on request. Reading and "
                               "rule-based sorting of replies is not metered."},
    "resume_upload":  {"label": "Resume upload and reading", "metered": False, "help": "Reading PDF/DOCX/text resumes."},
    "live_scoring":   {"label": "Live scores in the builder", "metered": False,
                       "help": "Re-scores while the visitor edits and checks downloaded files. Runs on every edit."},
    "job_search":     {"label": "Job search", "metered": False, "help": "Search and job status checks."},
    "career_news":    {"label": "Career news", "metered": False, "help": "Pulse news and career stories."},
}

# (method, path) -> feature. Paths are as the backend sees them (Caddy removes /api).
ROUTES: dict[tuple[str, str], str] = {}
for _feature, _paths in {
    "optimization": ["/v2/optimizations"],
    "ats_analysis": ["/score", "/v2/scores"],
    "jd_analysis": ["/match", "/v2/matches", "/keywords", "/v2/keywords"],
    "cover_letter": ["/cover-letter", "/v2/cover-letters"],
    "interview_prep": ["/interview", "/v2/interviews"],
    "referral_assist": ["/v2/referrals"],
    "export_docx": ["/v2/exports/docx"],
    "export_pdf": ["/v2/exports/pdf"],
    "job_ai": ["/jobs/recommend", "/jobs/summarize"],
    "inbox_ai": ["/me/inbox/analyze"],
    "resume_upload": ["/parse", "/v2/resumes/parse", "/v2/resumes/from-text", "/v2/resumes/check",
                      "/v2/resumes/structured", "/v2/profile"],
    "live_scoring": ["/v2/structured/scores", "/v2/exports/verify"],
    "job_search": ["/jobs/search", "/jobs/status"],
}.items():
    for _p in _paths:
        ROUTES[("POST", _p)] = _feature
ROUTES[("GET", "/news")] = "career_news"
ROUTES[("GET", "/stories")] = "career_news"


def feature_for(method: str, path: str) -> str | None:
    return ROUTES.get((method.upper(), path.rstrip("/") or "/"))


# --------------------------------------------------------------------------- #
# Shapes (validated on every save)
# --------------------------------------------------------------------------- #
Period = Literal["day", "week", "month", "lifetime", "custom", "term"]


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Allowance(_M):
    enabled: bool = True
    limit: int | None = Field(default=None, ge=0, le=1_000_000)     # None = unlimited
    period: Period = "month"
    custom_days: int | None = Field(default=None, ge=1, le=3650)

    @model_validator(mode="after")
    def _custom(self):
        if self.period == "custom" and not self.custom_days:
            raise ValueError("a custom reset period needs custom_days")
        if self.period != "custom":
            self.custom_days = None
        return self


def _check_features(v: dict) -> dict:
    unknown = set(v) - set(FEATURES)
    if unknown:
        raise ValueError(f"unknown feature(s): {', '.join(sorted(unknown))}")
    return v


class TierAllowances(_M):
    """Allowances for visitors without a paid plan. "term" is only for paid plans."""
    guest: dict[str, Allowance]
    free: dict[str, Allowance]

    @field_validator("guest", "free")
    @classmethod
    def _features(cls, v):
        _check_features(v)
        if any(a.period == "term" for a in v.values()):
            raise ValueError("'term' (length of a paid plan) is only for paid plans")
        return v


class PlanAllowances(_M):
    allowances: dict[str, Allowance]

    @field_validator("allowances")
    @classmethod
    def _features(cls, v):
        return _check_features(v)


class FeatureSwitch(_M):
    enabled: bool = True
    message: str = Field(default="", max_length=300)


class RateLimit(_M):
    per_visitor_10min: int = Field(ge=1, le=100_000)
    site_per_day: int | None = Field(default=None, ge=1, le=10_000_000)


class Maintenance(_M):
    enabled: bool = False
    message: str = Field(default="Landed is being updated. Please try again in a few minutes.", max_length=300)


class AIPrice(_M):
    input_per_million: float = Field(default=0, ge=0, le=1000)
    output_per_million: float = Field(default=0, ge=0, le=1000)


class AIConfig(_M):
    enabled: bool = True
    primary: Literal["groq", "gemini"] = "groq"
    groq_model: str = Field(default="", max_length=120, pattern=r"^[A-Za-z0-9._/:-]*$")
    gemini_model: str = Field(default="", max_length=120, pattern=r"^[A-Za-z0-9._/:-]*$")
    prices: dict[Literal["groq", "gemini"], AIPrice] = Field(default_factory=lambda: {"groq": AIPrice(), "gemini": AIPrice()})
    price_currency: str = Field(default="USD", pattern=r"^[A-Z]{3}$")


_MODEL_ID = r"^[A-Za-z0-9._/:-]*$"


class AIProviderPool(_M):
    enabled: bool = True
    model: str = Field(default="", max_length=120, pattern=_MODEL_ID)            # "" = the built-in default
    fallback_model: str = Field(default="", max_length=120, pattern=_MODEL_ID)
    allowed_models: list[str] = Field(default_factory=list, max_length=50)       # [] = any; retired ids can be removed
    daily_requests: int | None = Field(default=None, ge=0, le=10_000_000)
    monthly_requests: int | None = Field(default=None, ge=0, le=100_000_000)
    monthly_tokens: int | None = Field(default=None, ge=0, le=10_000_000_000)
    price_input_per_million: float = Field(default=0, ge=0, le=1000)            # owner-entered, for ESTIMATES only
    price_output_per_million: float = Field(default=0, ge=0, le=1000)
    monthly_budget: float = Field(default=0, ge=0, le=100000)                    # in price_currency; 0 = no paid spend


class AIFeatureRoute(_M):
    provider: Literal["", "groq", "gemini", "openai"] = ""
    model: str = Field(default="", max_length=120, pattern=_MODEL_ID)


class AIPoolConfig(_M):
    """10J: several keys per AI provider, chosen by eligibility (limits, cool-downs), never to dodge a provider's
    own limits. OpenAI is a PAID API: it is used only when switched on AND given a budget and prices."""
    selection: Literal["priority", "least_used", "round_robin"] = "priority"
    order: list[Literal["groq", "gemini", "openai"]] = Field(default_factory=lambda: ["groq", "gemini", "openai"])
    providers: dict[Literal["groq", "gemini", "openai"], AIProviderPool] = Field(default_factory=lambda: {
        "groq": AIProviderPool(), "gemini": AIProviderPool(), "openai": AIProviderPool(enabled=False)})
    paid_allowed: bool = False                     # master switch for any paid provider (OpenAI)
    global_daily_requests: int | None = Field(default=None, ge=0, le=10_000_000)
    global_monthly_requests: int | None = Field(default=None, ge=0, le=100_000_000)
    user_daily_requests: int | None = Field(default=None, ge=0, le=100_000)      # per signed-in person (owner exempt)
    feature_daily_requests: dict[str, int] = Field(default_factory=dict)
    feature_routes: dict[str, AIFeatureRoute] = Field(default_factory=dict)
    max_attempts: int = Field(default=4, ge=1, le=10)
    cooldown_seconds: int = Field(default=60, ge=5, le=86400)
    backoff_seconds: float = Field(default=0.5, ge=0, le=10)
    breaker_failures: int = Field(default=3, ge=1, le=50)       # consecutive failures that pause a key
    breaker_seconds: int = Field(default=300, ge=10, le=86400)


class GuestConfig(_M):
    cookie_identity: bool = True                                 # count guests per browser (signed cookie), not per IP
    per_network_multiplier: int = Field(default=3, ge=1, le=100)  # whole network ceiling = guest limit x this


class AuthConfig(_M):
    allow_signups: bool = Field(default_factory=_open_unless_private_beta)
    session_days: int = Field(default=30, ge=1, le=90)
    idle_days: int = Field(default=7, ge=1, le=30)
    admin_session_minutes: int = Field(default=240, ge=15, le=720)
    admin_idle_minutes: int = Field(default=30, ge=5, le=120)


# GST state codes (first two digits of a GSTIN; also used for the place of supply)
STATES: dict[str, str] = {
    "01": "Jammu and Kashmir", "02": "Himachal Pradesh", "03": "Punjab", "04": "Chandigarh", "05": "Uttarakhand",
    "06": "Haryana", "07": "Delhi", "08": "Rajasthan", "09": "Uttar Pradesh", "10": "Bihar", "11": "Sikkim",
    "12": "Arunachal Pradesh", "13": "Nagaland", "14": "Manipur", "15": "Mizoram", "16": "Tripura", "17": "Meghalaya",
    "18": "Assam", "19": "West Bengal", "20": "Jharkhand", "21": "Odisha", "22": "Chhattisgarh", "23": "Madhya Pradesh",
    "24": "Gujarat", "26": "Dadra and Nagar Haveli and Daman and Diu", "27": "Maharashtra", "29": "Karnataka",
    "30": "Goa", "31": "Lakshadweep", "32": "Kerala", "33": "Tamil Nadu", "34": "Puducherry",
    "35": "Andaman and Nicobar Islands", "36": "Telangana", "37": "Andhra Pradesh", "38": "Ladakh", "97": "Other Territory",
}
_B36 = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"


def gstin_valid(g: str) -> bool:
    """Format (state code + PAN + entity + Z + check) and the official mod-36 check character."""
    import re
    if not re.fullmatch(r"\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]", g or "") or g[:2] not in STATES:
        return False
    total = 0
    for i, ch in enumerate(g[:14]):
        p = _B36.index(ch) * (2 if i % 2 else 1)
        total += p // 36 + p % 36
    return g[14] == _B36[(36 - total % 36) % 36]


class BusinessConfig(_M):
    """The seller details printed on receipts and invoices. Nothing is assumed: GST invoices are only issued once
    the owner enters verified details and switches GST on."""
    legal_name: str = Field(default="", max_length=120)
    trade_name: str = Field(default="", max_length=120)
    address: str = Field(default="", max_length=500)
    state_code: str = Field(default="", pattern=r"^(\d{2})?$")
    gstin: str = Field(default="", max_length=15)
    gst_enabled: bool = False
    gst_rate_percent: float | None = Field(default=None, gt=0, le=28)
    prices_include_gst: bool = True
    sac_code: str = Field(default="", pattern=r"^(\d{6})?$")
    invoice_prefix: str = Field(default="LND", pattern=r"^[A-Z0-9]{1,6}$")
    support_email: str = Field(default="", max_length=120)
    support_phone: str = Field(default="", max_length=30)

    @model_validator(mode="after")
    def _gst(self):
        self.gstin = self.gstin.strip().upper()
        if self.state_code and self.state_code not in STATES:
            raise ValueError("unknown state code")
        if self.gstin and not gstin_valid(self.gstin):
            raise ValueError("this GSTIN is not valid (format or check character)")
        if self.gstin and self.state_code and self.gstin[:2] != self.state_code:
            raise ValueError("the GSTIN's first two digits must match the state")
        if self.gst_enabled:
            missing = [n for n, v in (("legal name", self.legal_name), ("address", self.address), ("state", self.state_code),
                                      ("GSTIN", self.gstin), ("GST rate", self.gst_rate_percent), ("SAC code", self.sac_code))
                       if not v]
            if missing:
                raise ValueError("GST invoices need: " + ", ".join(missing))
        return self


class OutreachConfig(_M):
    """Referral emails sent from the user's own Gmail (Phase 7). Off until the owner switches it on: while off,
    drafts and approvals work but the server refuses every send."""
    send_enabled: bool = False
    daily_cap: int = Field(default=10, ge=1, le=50)            # per user, rolling 24 hours
    approval_minutes: int = Field(default=15, ge=1, le=60)     # an approval expires after this


class CareerIntelConfig(_M):
    """Career Intelligence (Phase 9): thresholds for the action list and insights. Nothing here sends email or
    changes a status by itself; follow-ups become drafts and status changes become suggestions the user accepts."""
    followup_days: int = Field(default=10, ge=3, le=60)          # no employer reply after your application email
    stale_days: int = Field(default=30, ge=7, le=180)            # offer "Close - no reply" (optional, reversible)
    interview_window_days: int = Field(default=14, ge=1, le=60)
    assessment_window_days: int = Field(default=7, ge=1, le=30)
    min_sample: int = Field(default=10, ge=5, le=100)
    digest_enabled: bool = True                                  # in-app weekly summary only, never an email
    ai_wording: bool = False                                     # off: follow-ups use the editable template
    followup_template: str = Field(
        default=("Hi,\n\nI applied for {role} at {company} on {applied_on} and wanted to check whether there is any "
                 "update on my application. I'm still very interested and happy to share anything else you need."
                 "\n\nThank you for your time."),
        min_length=20, max_length=2000)


class ContactIntelConfig(_M):
    """Recruiter & hiring contact intelligence (C0/C1). Every provider call is started by a person; nothing runs in
    the background. Hunter results stay owner-only until Hunter confirms in writing that SaaS users may see them."""
    enabled: bool = True
    owner_only: bool = True                                    # Hunter terms unclear for public SaaS display
    hunter_enabled: bool = True
    hunter_monthly_cap: int = Field(default=40, ge=0, le=1000)  # app cap; never above provider allowance minus reserve
    hunter_reserve: int = Field(default=10, ge=0, le=1000)      # credits always left untouched
    cache_days: int = Field(default=30, ge=1, le=90)
    # 10I fair use: each person's share of the shared budgets above (the owner is not limited by these). Answers from the
    # saved copy are free and never count.
    hunter_user_monthly: int = Field(default=5, ge=0, le=1000)          # Hunter credits per person per calendar month
    headcount_user_daily_requests: int = Field(default=50, ge=0, le=1000)  # Headcount requests per person per UTC day
    # 22 Dec 2026 (owner): a second contact source, used when the first finds fewer than `apollo_min_results`.
    apollo_enabled: bool = Field(default_factory=_open_unless_private_beta)
    apollo_min_results: int = Field(default=3, ge=0, le=10)
    apollo_monthly_credits: int = Field(default=50, ge=0, le=10000)     # app cap on reveal credits per month
    apollo_user_monthly: int = Field(default=5, ge=0, le=1000)          # per person per month (owner exempt)
    apollo_reveals_per_search: int = Field(default=3, ge=0, le=10)      # most new emails one search may reveal
    headcount_enabled: bool = True
    headcount_monthly_records: int = Field(default=90000, ge=0, le=100000)   # free plan: 100,000 / month
    headcount_daily_requests: int = Field(default=900, ge=0, le=1000)        # free plan: 1,000 / day
    headcount_page_size: int = Field(default=20, ge=1, le=50)


class DataProvidersConfig(_M):
    """22 Dec 2026: several accounts per data provider (contact search, company data) and the order sources are tried.
    A further account is used ONLY when the owner has confirmed that account is separately entitled under the
    provider's terms (`multi_account_confirmed`). Until then only the first usable account is ever used, so account
    rotation can never be used to stretch a free tier or dodge a provider's limits."""
    multi_account_confirmed: dict[Literal["hunter", "apollo", "headcount"], bool] = Field(
        default_factory=lambda: {"hunter": False, "apollo": False, "headcount": False})
    contact_order: list[Literal["hunter", "apollo"]] = Field(default_factory=lambda: ["hunter", "apollo"], min_length=1)
    max_accounts_per_request: int = Field(default=3, ge=1, le=10)   # bounded: never loops through every account
    cooldown_seconds: int = Field(default=60, ge=5, le=86400)       # after a rate limit
    breaker_failures: int = Field(default=3, ge=1, le=50)            # consecutive failures that rest an account
    breaker_seconds: int = Field(default=300, ge=10, le=86400)
    backoff_seconds: float = Field(default=0.3, ge=0, le=10)         # wait before trying the next account


class BillingConfig(_M):
    enabled: bool = False
    gateway: Literal["razorpay", "cashfree"] = "razorpay"      # 10J: the one gateway used for NEW checkouts
    mode: Literal["test", "live"] = "test"                     # live only after the owner confirms it
    live_confirmed: bool = False
    statement_name: str = Field(default="Landed", min_length=1, max_length=40)


def _a(limit, period="month", enabled=True, custom_days=None) -> dict:
    return {"enabled": enabled, "limit": limit, "period": period, "custom_days": custom_days}


_UNLIMITED = {k: _a(None) for k, v in FEATURES.items() if not v["metered"]}
DEFAULTS: dict[str, dict] = {
    "features": {k: {"enabled": True, "message": ""} for k in FEATURES},
    "tiers": {
        # Visitors who have not signed in: counted by (hashed) IP address, so kept small.
        "guest": {**_UNLIMITED, "ats_analysis": _a(3, "day"), "jd_analysis": _a(3, "day"),
                  "optimization": _a(0, "day"), "cover_letter": _a(0, "day"), "interview_prep": _a(0, "day"), "referral_assist": _a(0, "day"),
                  "export_docx": _a(0, "day"), "export_pdf": _a(0, "day"), "job_ai": _a(30, "day"),
                  "inbox_ai": _a(0, "day"), "contact_search": _a(0, "day")},
        "free": {**_UNLIMITED, "optimization": _a(3), "ats_analysis": _a(30), "jd_analysis": _a(30),
                 "cover_letter": _a(5), "interview_prep": _a(5), "referral_assist": _a(3, "day"), "export_docx": _a(10), "export_pdf": _a(10),
                 "job_ai": _a(100, "day"), "inbox_ai": _a(20, "day"), "contact_search": _a(5)},
    },
    "rate_limits": {"ai": {"per_visitor_10min": 20, "site_per_day": 600},
                    "search": {"per_visitor_10min": 60, "site_per_day": 2000},
                    "other": {"per_visitor_10min": 90, "site_per_day": None}},
    "maintenance": Maintenance().model_dump(),
    "ai": AIConfig().model_dump(),
    "auth": AuthConfig().model_dump(),
    "guests": GuestConfig().model_dump(),
    "business": BusinessConfig().model_dump(),
    "billing": BillingConfig().model_dump(),
    "outreach": OutreachConfig().model_dump(),
    "career_intel": CareerIntelConfig().model_dump(),
    "contact_intel": ContactIntelConfig().model_dump(),
    "ai_pool": AIPoolConfig().model_dump(),
    "data_providers": DataProvidersConfig().model_dump(),
}


def _validate(key: str, value: dict) -> dict:
    if key == "features":
        _check_features(value)
        return {k: FeatureSwitch(**v).model_dump() for k, v in value.items()}
    if key == "tiers":
        t = TierAllowances(**value)
        return {"guest": {k: a.model_dump() for k, a in t.guest.items()},
                "free": {k: a.model_dump() for k, a in t.free.items()}}
    if key == "rate_limits":
        if set(value) != {"ai", "search", "other"}:
            raise ValueError("rate limits need exactly the groups ai, search and other")
        out = {}
        for k, v in value.items():
            try:
                out[k] = RateLimit(**v).model_dump()
            except ValueError as exc:
                raise ValueError(f"{k}: {exc}") from exc
        return out
    models = {"maintenance": Maintenance, "ai": AIConfig, "auth": AuthConfig, "billing": BillingConfig,
              "guests": GuestConfig, "business": BusinessConfig, "outreach": OutreachConfig, "career_intel": CareerIntelConfig,
              "contact_intel": ContactIntelConfig, "ai_pool": AIPoolConfig, "data_providers": DataProvidersConfig}
    if key in models:
        return models[key](**value).model_dump()
    raise KeyError(key)


def _merged(key: str, stored: dict | None) -> dict:
    """Stored value over the defaults, so a feature added in a later release gets its default."""
    base = json.loads(json.dumps(DEFAULTS[key]))
    if stored is None:
        return base
    if key == "features":
        return {**base, **stored}
    if key == "tiers":
        return {t: {**base[t], **stored.get(t, {})} for t in base}
    if key == "rate_limits":
        return {**base, **stored}
    return {**base, **stored}


_cache: dict[str, tuple[float, dict]] = {}
_lock = threading.Lock()
_listeners: list = []
CACHE_SECONDS = 5   # this process sees its own changes at once; another worker process within 5 s


def get(key: str) -> dict:
    if key not in DEFAULTS:
        raise KeyError(key)
    now = time.monotonic()
    with _lock:
        hit = _cache.get(key)
        if hit and now - hit[0] < CACHE_SECONDS:
            return hit[1]
    row = db.one("SELECT value FROM settings WHERE key = ?", (key,))
    value = _merged(key, json.loads(row["value"]) if row else None)
    with _lock:
        _cache[key] = (now, value)
    return value


def put(key: str, value: dict, actor: int | None) -> tuple[dict, dict]:
    """Validate and save. Returns (before, after)."""
    clean = _validate(key, _merged(key, value) if key in ("features", "tiers", "rate_limits") else value)
    before = get(key)
    with db.tx() as c:
        c.execute("INSERT INTO settings (key, value, updated_at, updated_by) VALUES (?,?,?,?) "
                  "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at, "
                  "updated_by=excluded.updated_by", (key, json.dumps(clean), time.time(), actor))
    with _lock:
        _cache[key] = (time.monotonic(), clean)
    for fn in list(_listeners):
        fn(key, clean)
    return before, clean


def on_change(fn) -> None:
    _listeners.append(fn)


def clear_cache() -> None:
    with _lock:
        _cache.clear()


def validate_plan_allowances(value: dict) -> dict:
    p = PlanAllowances(allowances=value)
    return {k: a.model_dump() for k, a in p.allowances.items()}
