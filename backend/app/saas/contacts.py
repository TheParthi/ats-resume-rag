"""
Recruiter & hiring contact intelligence (C0 + C1).

C1 — Hunter.io: published business emails at a company domain (recruiters / HR, managers, senior engineers).
C0 — Headcount Labs: job and company data (no contact details exist in that API).

Rules this module keeps:
- Every provider call is started by a person (a POST). Nothing runs in the background and nothing loops over companies.
- Only addresses a provider actually returned are stored. No address is ever built from a pattern or guessed.
- Hunter credits: checked against Hunter's own /v2/account (free) before every paid search; the search is refused
  when usage can't be confirmed, when it would pass the admin cap, or when it would eat into the reserve.
  One search at a time (a lock), so two clicks can't both spend the last credit.
- Headcount Labs: stops at the admin record/request caps and on any 429; never touches the overage endpoint.
- 30-day cache per identical request, so repeating a search costs nothing; "refresh" is explicit.
- Stored contacts are never deleted because a later search returned fewer people.
- Keys stay on the server (admin Integrations panel, encrypted). Errors never include a URL or a key.
- Owner-only by default: Hunter's terms don't yet clearly allow showing results to every SaaS user.
- A second source (saas/apollo.py) fills in when the first finds too few people. Users never see provider names.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import logging
import os
import re
import threading
import time
import uuid
from collections import Counter

import requests
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from ..models import ResumeDocument
from . import audit, db, sessions, settings

log = logging.getLogger("landed.contacts")

router = APIRouter(prefix="/me/contacts")
HUNTER = "https://api.hunter.io/v2"
HEADCOUNT = "https://api.headcountlabs.com"
TIMEOUT = 15
ATTRIBUTION = "Data: Headcount Labs"
ATTRIBUTION_LINK = "https://headcountlabs.com"

# What a "category" asks Hunter for. Only documented Hunter filters (department, seniority); one search = one request.
CATEGORIES = {
    "recruiting": {"label": "Recruiters and HR", "params": {"department": "hr"}},
    "hiring": {"label": "Hiring and engineering managers", "params": {"department": "management"}},
    "engineering": {"label": "Senior engineers (referral contacts)", "params": {"department": "it", "seniority": "senior"}},
}
FREE_MAIL = {"gmail.com", "googlemail.com", "yahoo.com", "yahoo.co.in", "outlook.com", "hotmail.com", "live.com",
             "icloud.com", "me.com", "aol.com", "proton.me", "protonmail.com", "rediffmail.com", "zoho.com", "ymail.com",
             "gmx.com", "mail.com"}
# Hiring systems and mail relays: their domain is never the employer's.
VENDOR_DOMAINS = {"greenhouse.io", "greenhouse-mail.io", "lever.co", "hire.lever.co", "myworkday.com", "workday.com",
                  "myworkdayjobs.com", "smartrecruiters.com", "smartrecruitersmail.com", "ashbyhq.com", "icims.com",
                  "taleo.net", "successfactors.com", "successfactors.eu", "zohorecruit.com", "zohorecruit.in",
                  "freshteam.com", "keka.com", "darwinbox.in", "darwinbox.com", "jobvite.com", "recruitee.com",
                  "workable.com", "breezy.hr", "bamboohr.com", "teamtailor.com", "personio.de", "amazonses.com",
                  "sendgrid.net", "mailchimp.com", "mandrillapp.com", "hackerrank.com", "hackerearth.com",
                  "mettl.com", "codility.com", "imocha.io", "talview.com", "calendly.com", "google.com"}
SECOND_LEVEL = {"co", "com", "org", "net", "ac", "gov", "edu", "res", "gen", "firm", "ind"}
DOMAIN_RE = re.compile(r"^(?=.{4,253}$)([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,24}$")
EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[a-z0-9.-]{3,253}$", re.I)

_hunter_lock = threading.Lock()      # one paid Hunter search at a time in this process
_headcount_lock = threading.Lock()


class ProviderError(Exception):
    """A provider problem the user should see in plain words. Never carries a URL or a key."""

    def __init__(self, code: str, message: str, status: int = 502):
        super().__init__(message)
        self.code, self.message, self.status = code, message, status


def cfg() -> dict:
    return settings.get("contact_intel")


def _key(name: str) -> str:
    from . import data_accounts
    k = data_accounts.key_for(name)          # the account chosen for this request, when one is active
    return k if k is not None else (os.environ.get(name) or "").strip()


def _configured(provider: str) -> bool:
    from . import data_accounts
    return data_accounts.configured(provider)


def delete_for_user(c, user_id: int) -> None:
    c.execute("DELETE FROM contact_job_links WHERE user_id = ?", (user_id,))
    c.execute("DELETE FROM contacts WHERE user_id = ?", (user_id,))
    c.execute("DELETE FROM contact_companies WHERE user_id = ?", (user_id,))
    c.execute("DELETE FROM user_quota_overrides WHERE user_id = ?", (user_id,))
    c.execute("UPDATE provider_usage SET user_id = NULL WHERE user_id = ?", (user_id,))


# ---- domains ---------------------------------------------------------------------------------------------------
def registrable(host: str) -> str:
    """mail.careers.acme.co.in -> acme.co.in ; jobs.acme.com -> acme.com"""
    parts = host.lower().strip(".").split(".")
    if len(parts) >= 3 and len(parts[-1]) == 2 and parts[-2] in SECOND_LEVEL:
        return ".".join(parts[-3:])
    return ".".join(parts[-2:])


def normalize_domain(raw: str | None) -> str | None:
    """A company domain from what a person typed: a domain, a website address or an email address."""
    if not raw:
        return None
    s = raw.strip().lower()
    if "@" in s and "/" not in s:
        s = s.rsplit("@", 1)[1]
    s = re.sub(r"^[a-z][a-z0-9+.-]*://", "", s)
    s = s.split("/")[0].split("?")[0].split("#")[0].split(":")[0].strip(".")
    if s.startswith("www."):
        s = s[4:]
    if not DOMAIN_RE.match(s):
        return None
    return registrable(s)


# Companies whose own domain is also a public mail service: fine when the person TYPES it as the employer.
MAIL_AND_EMPLOYER = {"zoho.com"}


def unusable(domain: str, typed: bool = False) -> str | None:
    """Why a domain can't be an employer's, or None when it can. `typed` = the person entered it as the company."""
    from . import inbox
    if domain.endswith(".jobs"):
        main = domain.rsplit(".", 1)[0] + ".com"
        return (f"{domain} is a careers site, which usually lists only a shared jobs inbox. "
                f"Use the company's main website instead, e.g. {main}.")
    if domain in FREE_MAIL and not (typed and domain in MAIL_AND_EMPLOYER):
        return "That is a personal email provider, not a company domain."
    if any(domain == v or domain.endswith("." + v) for v in VENDOR_DOMAINS):
        return "That domain belongs to a hiring system or mail service, not to the employer."
    if any(domain == b or domain.endswith("." + b) for b in inbox.JOB_BOARD_DOMAINS):
        return "That is a job board, not the employer."
    return None


def domain_from_application(user_id: int, app_key: str) -> tuple[dict | None, dict]:
    """The employer's domain, read from the addresses in that application's own emails. Returns (app, evidence)."""
    from . import inbox
    app = next((a for a in inbox.applications(user_id) if a["key"] == app_key), None)
    if not app:
        raise HTTPException(status_code=404, detail="Application not found.")
    ids = [t["id"] for t in app.get("timeline", []) if t.get("id")]
    counts: Counter = Counter()
    addrs: dict[str, set] = {}
    if ids:
        marks = ",".join("?" * len(ids))
        mine = normalize_domain(db.scalar("SELECT email FROM users WHERE id = ?", (user_id,)) or "")
        for r in db.all_(f"SELECT from_addr, to_addr, category FROM gmail_messages WHERE user_id = ? AND id IN ({marks})",
                         (user_id, *ids)):
            # only the employer's side: where your own email went, or who wrote to you
            field = r["to_addr"] if r["category"] in ("application_sent", "referral_request") else r["from_addr"]
            for a in re.findall(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", field or ""):
                d = normalize_domain(a)
                if d and d != mine and not unusable(d):
                    counts[d] += 1
                    addrs.setdefault(d, set()).add(a.lower())
    if not counts:
        return app, {"domain": None, "reason": "None of this application's emails came from or went to a company "
                                                 "address (only job boards, hiring systems or personal mail). Type the company's website."}
    (dom, n), *rest = counts.most_common()
    if rest and rest[0][1] == n:
        return app, {"domain": None, "candidates": [d for d, _ in counts.most_common(5)],
                     "reason": "This application's emails use more than one company domain. Pick the right one."}
    return app, {"domain": dom, "source": "application_emails", "addresses": sorted(addrs[dom]),
                 "evidence": f"{n} address(es) in this application's emails use {dom}."}


# ---- usage ledger ------------------------------------------------------------------------------------------------
def _month_start(now: float | None = None) -> float:
    d = dt.datetime.fromtimestamp(now or time.time())
    return dt.datetime(d.year, d.month, 1).timestamp()


def _day_start(now: float | None = None) -> float:
    d = dt.datetime.fromtimestamp(now or time.time(), tz=dt.timezone.utc)
    return dt.datetime(d.year, d.month, d.day, tzinfo=dt.timezone.utc).timestamp()


def record_usage(provider: str, operation: str, user_id: int | None, target: str | None, *, credits: float = 0,
                 records: int = 0, cached: bool = False, ok: bool = True, status: str | None = None,
                 provider_used: float | None = None, provider_available: float | None = None) -> None:
    from . import data_accounts
    t = data_accounts.usage_tags()
    with db.tx() as c:
        c.execute("INSERT INTO provider_usage (provider, operation, user_id, target, credits, records, cached, ok, status, "
                  "provider_used, provider_available, created_at, account_id, feature, request_id, attempt, fallback_reason) "
                  "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                  (provider, operation, user_id, target, credits, records, int(cached), int(ok), status,
                   provider_used, provider_available, time.time(), None if cached else t["account_id"], t["feature"],
                   t["request_id"], t["attempt"], t["fallback_reason"]))


def user_hunter_credits(user_id: int, now: float | None = None) -> float:
    """Hunter credits this person's own searches used this calendar month (cached answers cost 0)."""
    return float(db.scalar("SELECT COALESCE(SUM(credits),0) FROM provider_usage WHERE provider = 'hunter' AND user_id = ? "
                           "AND created_at >= ?", (user_id, _month_start(now))) or 0)


def user_headcount_requests(user_id: int, now: float | None = None) -> int:
    return int(db.scalar("SELECT COUNT(*) FROM provider_usage WHERE provider = 'headcount' AND cached = 0 AND user_id = ? "
                         "AND created_at >= ?", (user_id, _day_start(now))) or 0)


def user_share(user_id: int, exempt: bool = False) -> dict:
    """This person's fair-use position, for the page. `exempt` = the owner (only the shared caps apply)."""
    c = cfg()
    h_used, hc_used = user_hunter_credits(user_id), user_headcount_requests(user_id)
    return {"exempt": exempt,
            "hunter": {"used": round(h_used, 2), "limit": None if exempt else c["hunter_user_monthly"],
                       "left": None if exempt else max(0.0, c["hunter_user_monthly"] - h_used), "resets": "1st of each month"},
            "headcount": {"requests_today": hc_used, "limit": None if exempt else c["headcount_user_daily_requests"],
                          "left": None if exempt else max(0, c["headcount_user_daily_requests"] - hc_used),
                          "resets": "00:00 UTC"}}


def usage_summary() -> dict:
    ms, ds = _month_start(), _day_start()
    h = db.one("SELECT COALESCE(SUM(credits),0) AS credits, COUNT(*) AS calls, SUM(cached) AS cached FROM provider_usage "
               "WHERE provider = 'hunter' AND created_at >= ?", (ms,)) or {}
    last = db.one("SELECT provider_used, provider_available, created_at FROM provider_usage WHERE provider = 'hunter' "
                  "AND provider_used IS NOT NULL ORDER BY id DESC LIMIT 1")
    hc = db.one("SELECT COALESCE(SUM(records),0) AS records, COUNT(*) AS calls FROM provider_usage "
                "WHERE provider = 'headcount' AND cached = 0 AND created_at >= ?", (ms,)) or {}
    hd = db.scalar("SELECT COUNT(*) FROM provider_usage WHERE provider = 'headcount' AND cached = 0 AND created_at >= ?", (ds,))
    hlast = db.one("SELECT provider_used, provider_available, created_at FROM provider_usage WHERE provider = 'headcount' "
                   "AND provider_used IS NOT NULL ORDER BY id DESC LIMIT 1")
    c = cfg()
    return {
        "hunter": {"configured": _configured("hunter"), "enabled": c["hunter_enabled"],
                   "cap": c["hunter_monthly_cap"], "reserve": c["hunter_reserve"],
                   "credits_this_month": round(float(h.get("credits") or 0), 2), "searches_this_month": h.get("calls") or 0,
                   "cached_this_month": h.get("cached") or 0,
                   "provider_used": last["provider_used"] if last else None,
                   "provider_available": last["provider_available"] if last else None,
                   "provider_checked_at": last["created_at"] if last else None},
        "headcount": {"configured": _configured("headcount"), "enabled": c["headcount_enabled"],
                      "records_cap": c["headcount_monthly_records"], "daily_requests_cap": c["headcount_daily_requests"],
                      "records_this_month": hc.get("records") or 0, "requests_today": hd or 0,
                      "provider_records_used": hlast["provider_used"] if hlast else None,
                      "provider_records_limit": hlast["provider_available"] if hlast else None,
                      "attribution": ATTRIBUTION},
        "apollo": {"enabled": False, "note": "Not used: this key can't search people or emails, and Apollo's terms "
                                             "forbid showing its data to other people."},
    }


# ---- cache ---------------------------------------------------------------------------------------------------------
def _cache_key(op: str, params: dict) -> str:
    return hashlib.sha256((op + "|" + json.dumps(params, sort_keys=True)).encode()).hexdigest()


def cache_get(provider: str, op: str, params: dict) -> tuple[dict, float] | None:
    row = db.one("SELECT response, fetched_at FROM provider_cache WHERE provider = ? AND cache_key = ?",
                 (provider, _cache_key(op, params)))
    if row and time.time() - row["fetched_at"] < cfg()["cache_days"] * 86400:
        return json.loads(row["response"]), row["fetched_at"]
    return None


def cache_put(provider: str, op: str, params: dict, data: dict) -> float:
    now = time.time()
    with db.tx() as c:
        c.execute("INSERT INTO provider_cache (provider, cache_key, response, fetched_at) VALUES (?,?,?,?) "
                  "ON CONFLICT(provider, cache_key) DO UPDATE SET response = excluded.response, fetched_at = excluded.fetched_at",
                  (provider, _cache_key(op, params), json.dumps(data), now))
    return now


# ---- Hunter -----------------------------------------------------------------------------------------------------
def _hunter_get(path: str, params: dict | None = None) -> requests.Response:
    try:
        return requests.get(f"{HUNTER}{path}", params=params or {}, headers={"X-API-KEY": _key("HUNTER_API_KEY")},
                            timeout=TIMEOUT)
    except requests.Timeout:
        raise ProviderError("timeout", "Contact search didn't answer in time. Nothing was saved or charged; try again later.", 504)
    except requests.RequestException as exc:      # str(exc) can contain the URL: never shown or logged
        raise ProviderError("unreachable", "Contact search couldn't be reached. Try again later.", 502)


def _hunter_fail(r: requests.Response) -> ProviderError:
    if r.status_code == 401:
        return ProviderError("auth", "Contact search isn't available right now (the owner has been told).", 502)
    if r.status_code == 429:
        return ProviderError("rate_limited", "Contact search has reached its limit for now. Try again later.", 429)
    if r.status_code in (400, 422):
        return ProviderError("bad_request", "That company website couldn't be searched.", 422)
    return ProviderError("provider_error", "Contact search had a problem. Try again later.", 502)


def hunter_account() -> dict:
    """Hunter's own usage numbers (free call). Raises when they can't be read."""
    r = _hunter_get("/account")
    if r.status_code != 200:
        raise _hunter_fail(r)
    try:
        cr = r.json()["data"]["requests"]["credits"]
        out = {"used": float(cr["used"]), "available": float(cr["available"]),
               "reset_date": r.json()["data"].get("reset_date")}
    except (ValueError, KeyError, TypeError):
        raise ProviderError("usage_unknown", "Contact search couldn't check its remaining allowance, so no search was made.", 502)
    from . import data_accounts
    data_accounts.note_provider_numbers(out["used"], out["available"], out["reset_date"])
    return out


def hunter_allowance(acct: dict, per_account: bool = False) -> dict:
    """`per_account`: several accounts are set up, so the account's own room is checked separately (by the provider's
    numbers) and this is only the platform-wide monthly cap."""
    c = cfg()
    local = float(db.scalar("SELECT COALESCE(SUM(credits),0) FROM provider_usage WHERE provider = 'hunter' AND created_at >= ?",
                            (_month_start(),)) or 0)
    if per_account:
        limit = float(c["hunter_monthly_cap"])
        return {"limit": limit, "used": local, "left": max(0.0, limit - local)}
    limit = min(float(c["hunter_monthly_cap"]), acct["available"] - float(c["hunter_reserve"]))
    used = max(acct["used"], local)            # whichever is more cautious
    return {"limit": limit, "used": used, "left": max(0.0, limit - used)}


def _clean(v, n=300):
    return v.strip()[:n] if isinstance(v, str) and v.strip() else None


def parse_domain_search(data: dict) -> tuple[str | None, list[dict]]:
    """Hunter's domain-search body -> (organization, people). Missing fields are fine; entries without a usable
    email are skipped (never filled in)."""
    d = data.get("data") if isinstance(data, dict) else None
    if not isinstance(d, dict):
        return None, []
    people = []
    for e in d.get("emails") or []:
        if not isinstance(e, dict):
            continue
        email = _clean(e.get("value"), 254)
        if not email or not EMAIL_RE.match(email):
            continue
        ver = e.get("verification") if isinstance(e.get("verification"), dict) else {}
        srcs = [s.get("uri") for s in (e.get("sources") or []) if isinstance(s, dict) and isinstance(s.get("uri"), str)
                and s["uri"].startswith(("http://", "https://"))][:10]
        conf = e.get("confidence")
        people.append({
            "email": email, "first_name": _clean(e.get("first_name"), 80), "last_name": _clean(e.get("last_name"), 80),
            "position": _clean(e.get("position"), 200), "department": _clean(e.get("department"), 60),
            "seniority": _clean(e.get("seniority"), 40), "type": _clean(e.get("type"), 20),
            "confidence": int(conf) if isinstance(conf, (int, float)) else None,
            "linkedin": _clean(e.get("linkedin"), 300), "verification_status": _clean(ver.get("status"), 30),
            "verification_date": _clean(ver.get("date"), 30), "sources": srcs,
        })
    return _clean(d.get("organization"), 200), people


def _status_for(p: dict) -> str:
    v = (p.get("verification_status") or "").lower()
    if v == "valid":
        return "verified"
    if v == "invalid":
        return "invalid"
    return "provider_found"


def hunter_domain_search(user_id: int, domain: str, category: str, refresh: bool = False, exempt: bool = False,
                         cache_only: bool = False) -> dict:
    """`exempt` = the owner: only the shared caps apply. Everyone else also has a monthly personal share, and only the
    owner can force a fresh search past the saved copy (10I fair use)."""
    c = cfg()
    refresh = refresh and exempt
    if not c["hunter_enabled"]:
        raise ProviderError("disabled", "Contact search is switched off right now.", 409)
    if not _key("HUNTER_API_KEY"):
        raise ProviderError("not_configured", "Contact search isn't set up yet.", 409)
    params = {"domain": domain, "limit": 10, **CATEGORIES[category]["params"]}
    if not refresh:
        hit = cache_get("hunter", "domain-search", params)
        if hit:
            record_usage("hunter", "domain-search", user_id, domain, cached=True, status="cache")
            return {"data": hit[0], "cached": True, "fetched_at": hit[1], "credits": 0.0}
    with _hunter_lock:                       # check + spend + record as one step
        if not refresh:                      # 10I: someone else may have just searched the same thing while we waited
            hit = cache_get("hunter", "domain-search", params)
            if hit:
                record_usage("hunter", "domain-search", user_id, domain, cached=True, status="cache")
                return {"data": hit[0], "cached": True, "fetched_at": hit[1], "credits": 0.0}
        if cache_only:
            record_usage("hunter", "domain-search", user_id, domain, ok=False, status="user_cap")
            raise ProviderError("user_cap", "You've used this month's new contact searches. Saved contacts and companies "
                                "someone has already searched still work. Your allowance resets next period.", 429)
        if not exempt:
            mine = user_hunter_credits(user_id)
            if mine + 1 > c["hunter_user_monthly"]:
                record_usage("hunter", "domain-search", user_id, domain, ok=False, status="user_cap")
                raise ProviderError("user_cap", f"You've used your share of new contact searches this month ({mine:g} of "
                                    f"{c['hunter_user_monthly']} credits). Saved contacts and companies someone has already "
                                    f"searched still work. Your share resets on the 1st.", 429)
        from . import data_accounts
        if not data_accounts.can_spend(1):
            raise ProviderError("account_budget", "Contact search has reached its limit for now.", 429)
        acct = hunter_account()
        allow = hunter_allowance(acct, per_account=data_accounts.active())
        if data_accounts.active() and acct["available"] - float(c["hunter_reserve"]) - acct["used"] < 1:
            record_usage("hunter", "domain-search", user_id, domain, ok=False, status="account_exhausted",
                         provider_used=acct["used"], provider_available=acct["available"])
            raise ProviderError("account_exhausted", "Contact search has reached its limit for now.", 429)
        if allow["left"] < 1:
            record_usage("hunter", "domain-search", user_id, domain, ok=False, status="cap_reached",
                         provider_used=acct["used"], provider_available=acct["available"])
            raise ProviderError("cap_reached", "This month's contact search allowance is used up. Saved contacts are still here; it resets next month.", 429)
        r = _hunter_get("/domain-search", params)
        if r.status_code != 200:
            err = _hunter_fail(r)
            record_usage("hunter", "domain-search", user_id, domain, ok=False, status=err.code)
            raise err
        try:
            data = r.json()
        except ValueError:
            record_usage("hunter", "domain-search", user_id, domain, ok=False, status="bad_json")
            raise ProviderError("provider_error", "Contact search sent an answer that couldn't be read.", 502)
        try:
            after = hunter_account()
            charged = max(0.0, after["used"] - acct["used"])
            pu, pa = after["used"], after["available"]
        except ProviderError:
            charged, pu, pa = 1.0, None, None     # can't confirm: count the most a search costs
        record_usage("hunter", "domain-search", user_id, domain, credits=charged, status="ok",
                     provider_used=pu, provider_available=pa)
        fetched = cache_put("hunter", "domain-search", params, data)   # 10I: inside the lock, so a waiting duplicate sees it
    return {"data": data, "cached": False, "fetched_at": fetched, "credits": charged}


# ---- storing contacts ---------------------------------------------------------------------------------------------
def upsert_company(user_id: int, domain: str, name: str | None, source: str, evidence: str | None) -> int:
    now = time.time()
    with db.tx() as c:
        c.execute("INSERT INTO contact_companies (user_id, domain, name, domain_source, domain_evidence, created_at, updated_at) "
                  "VALUES (?,?,?,?,?,?,?) ON CONFLICT(user_id, domain) DO UPDATE SET "
                  "name = COALESCE(excluded.name, contact_companies.name), updated_at = excluded.updated_at",
                  (user_id, domain, name, source, evidence, now, now))
    return db.scalar("SELECT id FROM contact_companies WHERE user_id = ? AND domain = ?", (user_id, domain))


def store_people(user_id: int, company_id: int, domain: str, people: list[dict], category: str,
                 provider: str = "hunter") -> list[int]:
    """Insert or refresh each person by normalized email. Never deletes; keeps the first-discovered time and merges
    source URLs. A full name (first + last) already saved at the same company *by the other source* is treated as the same
    person, so two sources never list one person twice. Within one source, two addresses under one name stay apart
    (they can be two people); a single-word name is never merged."""
    now, ids = time.time(), []
    with db.tx() as c:
        for p in people:
            norm = p["email"].strip().lower()
            if normalize_domain(norm) != domain:          # an address at another domain isn't this company's
                continue
            full = " ".join(x for x in (p.get("first_name"), p.get("last_name")) if x) or None
            old = c.execute("SELECT id, source_urls FROM contacts WHERE user_id = ? AND email_norm = ?", (user_id, norm)).fetchone()
            if not old and full and len(full.split()) >= 2:
                # Same full name at the same company from the other source = the same person. Keep the address we
                # already have (it isn't overwritten) and only fill in what was missing, so nobody is listed twice.
                same = c.execute("SELECT id FROM contacts WHERE user_id = ? AND company_id = ? AND lower(full_name) = ? "
                                 "AND source_provider != ?", (user_id, company_id, full.lower(), provider)).fetchone()
                if same:
                    c.execute("UPDATE contacts SET job_title = COALESCE(job_title, ?), seniority = COALESCE(seniority, ?), "
                              "linkedin_url = COALESCE(linkedin_url, ?), country = COALESCE(country, ?), "
                              "city = COALESCE(city, ?), updated_at = ? WHERE id = ?",
                              (p.get("position"), p.get("seniority"), p.get("linkedin"), p.get("country"), p.get("city"),
                               now, same["id"]))
                    ids.append(same["id"])
                    continue
            if old:
                srcs = list(dict.fromkeys(json.loads(old["source_urls"] or "[]") + p["sources"]))[:20]
                c.execute("UPDATE contacts SET full_name = COALESCE(?, full_name), first_name = COALESCE(?, first_name), "
                          "last_name = COALESCE(?, last_name), job_title = COALESCE(?, job_title), "
                          "department = COALESCE(?, department), seniority = COALESCE(?, seniority), "
                          "email_status = ?, verification_status = COALESCE(?, verification_status), "
                          "verification_date = COALESCE(?, verification_date), email_confidence = COALESCE(?, email_confidence), "
                          "email_type = COALESCE(?, email_type), linkedin_url = COALESCE(?, linkedin_url), source_urls = ?, "
                          "country = COALESCE(?, country), city = COALESCE(?, city), "
                          "last_checked_at = ?, updated_at = ? WHERE id = ?",
                          (full, p.get("first_name"), p.get("last_name"), p.get("position"), p.get("department"),
                           p.get("seniority"), _status_for(p), p.get("verification_status"), p.get("verification_date"),
                           p.get("confidence"), p.get("type"), p.get("linkedin"), json.dumps(srcs), p.get("country"), p.get("city"),
                           now, now, old["id"]))
                ids.append(old["id"])
            else:
                cur = c.execute(
                    "INSERT INTO contacts (user_id, company_id, full_name, first_name, last_name, job_title, department, "
                    "seniority, category, business_email, email_norm, email_status, verification_status, verification_date, "
                    "email_confidence, email_type, linkedin_url, source_provider, source_urls, discovery_method, "
                    "first_discovered_at, last_checked_at, created_at, updated_at, country, city) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (user_id, company_id, full, p.get("first_name"), p.get("last_name"), p.get("position"),
                     p.get("department"), p.get("seniority"), category, p["email"].strip(), norm, _status_for(p),
                     p.get("verification_status"), p.get("verification_date"), p.get("confidence"), p.get("type"),
                     p.get("linkedin"), provider, json.dumps(p["sources"][:20]), "hunter_domain_search" if provider == "hunter" else f"{provider}_search", now, now, now, now,
                     p.get("country"), p.get("city")))
                ids.append(cur.lastrowid)
    return ids


def link_to_application(user_id: int, app_key: str, contact_ids: list[int], addresses: list[str]) -> int:
    """Link a contact to an application only with evidence: their exact address appears in that application's emails."""
    if not contact_ids or not addresses:
        return 0
    marks = ",".join("?" * len(contact_ids))
    rows = db.all_(f"SELECT id, email_norm FROM contacts WHERE user_id = ? AND id IN ({marks})", (user_id, *contact_ids))
    n, now, addrs = 0, time.time(), {a.lower() for a in addresses}
    with db.tx() as c:
        for r in rows:
            if r["email_norm"] in addrs:
                c.execute("INSERT OR IGNORE INTO contact_job_links (contact_id, user_id, app_key, evidence, created_at) "
                          "VALUES (?,?,?,?,?)", (r["id"], user_id, app_key, "This address appears in the application's own emails.", now))
                n += 1
    return n


def contact_out(r: dict) -> dict:
    return {"id": r["id"], "name": r["full_name"], "first_name": r["first_name"], "last_name": r["last_name"],
            "title": r["job_title"], "department": r["department"], "seniority": r["seniority"], "category": r["category"],
            "email": r["business_email"], "email_status": r["email_status"], "verification_status": r["verification_status"],
            "confidence": r["email_confidence"], "email_type": r["email_type"], "linkedin_url": r["linkedin_url"],
            "source": "contact_search", "source_urls": json.loads(r["source_urls"] or "[]"),
            "company_domain": r.get("domain"), "company_name": r.get("company_name"),
            "country": r.get("country"), "city": r.get("city"),
            "first_discovered_at": r["first_discovered_at"], "last_checked_at": r["last_checked_at"],
            "saved": bool(r.get("saved_at")), "saved_at": r.get("saved_at"),
            "note": "Found by Landed's contact search. A verified address works; it doesn't prove the person still works there."}


def list_contacts(user_id: int, domain: str | None = None) -> list[dict]:
    sql = ("SELECT k.*, co.domain, co.name AS company_name FROM contacts k JOIN contact_companies co ON co.id = k.company_id "
           "WHERE k.user_id = ?")
    args: list = [user_id]
    if domain:
        sql += " AND co.domain = ?"
        args.append(domain)
    return [contact_out(r) for r in db.all_(sql + " ORDER BY co.domain, k.category, k.full_name", tuple(args))]


# ---- Headcount Labs (C0) ------------------------------------------------------------------------------------------
def _known(field):
    return field.get("value") if isinstance(field, dict) and field.get("state") in ("known", "derived") else None


def _headcount_call(method: str, path: str, user_id: int | None, target: str | None, *, params: dict | None = None,
                    body: dict | None = None, free: bool = False, exempt: bool = False) -> dict:
    """With account fallback (data_accounts.run): the next Headcount account answers when one is used up or busy."""
    from . import data_accounts
    return data_accounts.run("headcount", lambda: _headcount_once(method, path, user_id, target, params=params, body=body,
                                                                  free=free, exempt=exempt))


def _headcount_once(method: str, path: str, user_id: int | None, target: str | None, *, params: dict | None = None,
                    body: dict | None = None, free: bool = False, exempt: bool = False) -> dict:
    c = cfg()
    if not c["headcount_enabled"]:
        raise ProviderError("disabled", "Headcount Labs is switched off in Admin > System.", 409)
    if not _key("HEADCOUNT_API_KEY"):
        raise ProviderError("not_configured", "Add the Headcount Labs API key in Admin > API keys first.", 409)
    assert "overage" not in path
    from . import data_accounts
    with _headcount_lock:
        if not free:
            month = int(db.scalar("SELECT COALESCE(SUM(records),0) FROM provider_usage WHERE provider = 'headcount' "
                                  "AND created_at >= ?", (_month_start(),)) or 0)
            if month + c["headcount_page_size"] > c["headcount_monthly_records"]:
                raise ProviderError("cap_reached", f"The Headcount Labs record cap for this month is reached ({month:,} of "
                                    f"{c['headcount_monthly_records']:,}).", 429)
            from . import data_accounts
            aid = data_accounts.current_account_id()
            last = db.one("SELECT provider_used, provider_available FROM provider_usage WHERE provider = 'headcount' "
                          "AND provider_used IS NOT NULL AND created_at >= ? AND " +
                          ("account_id = ?" if aid else "account_id IS NULL") + " ORDER BY id DESC LIMIT 1",
                          (_month_start(), aid) if aid else (_month_start(),))
            if last and last["provider_available"] is not None and \
                    last["provider_available"] - last["provider_used"] < c["headcount_page_size"]:
                raise ProviderError("account_exhausted" if data_accounts.active() else "cap_reached",
                                    "Headcount Labs' free monthly records are used up.", 429)
            if not data_accounts.can_spend(c["headcount_page_size"]):
                raise ProviderError("account_budget", "Headcount Labs' budget for this account is used up.", 429)
        today = db.scalar("SELECT COUNT(*) FROM provider_usage WHERE provider = 'headcount' AND cached = 0 AND created_at >= ?",
                          (_day_start(),)) or 0
        if today >= c["headcount_daily_requests"]:
            raise ProviderError("cap_reached", "Today's Headcount Labs request cap is reached. It resets at 00:00 UTC.", 429)
        if user_id is not None and not exempt and user_headcount_requests(user_id) >= c["headcount_user_daily_requests"]:
            raise ProviderError("user_cap", f"You've used your {c['headcount_user_daily_requests']} job-data searches for "
                                "today. Earlier results are still shown. Your share resets at 00:00 UTC.", 429)
        try:
            r = requests.request(method, f"{HEADCOUNT}{path}", params=params, json=body, timeout=TIMEOUT,
                                 headers={"Authorization": f"Bearer {_key('HEADCOUNT_API_KEY')}", "Accept": "application/json"})
        except requests.Timeout:
            raise ProviderError("timeout", "Headcount Labs didn't answer in time.", 504)
        except requests.RequestException as exc:
            raise ProviderError("unreachable", f"Couldn't reach Headcount Labs ({type(exc).__name__}).", 502)
        h = {k.lower(): v for k, v in r.headers.items()}

        def num(name):
            try:
                return float(h[name])
            except (KeyError, ValueError):
                return None
        charged = int(num("x-data-records-charged") or 0)
        record_usage("headcount", path.split("?")[0], user_id, target, records=charged, ok=r.status_code == 200,
                     status=str(r.status_code), provider_used=num("x-data-records-used"),
                     provider_available=num("x-data-records-limit"))
        data_accounts.note_provider_numbers(num("x-data-records-used"), num("x-data-records-limit"))
    if r.status_code == 429:
        raise ProviderError("rate_limited", "Headcount Labs' limit was reached (its free plan stops instead of charging).", 429)
    if r.status_code == 401:
        raise ProviderError("auth", "Headcount Labs refused the API key.", 502)
    if r.status_code in (400, 422):
        raise ProviderError("bad_request", "Headcount Labs couldn't run that search.", 422)
    if r.status_code != 200:
        raise ProviderError("provider_error", f"Headcount Labs answered with HTTP {r.status_code}.", 502)
    try:
        return r.json()
    except ValueError:
        raise ProviderError("provider_error", "Headcount Labs sent an answer that couldn't be read.", 502)


def normalize_job(j: dict) -> dict:
    """A Headcount Labs job in the shape Landed uses. Only known values; nothing filled in."""
    postings = [p for p in (j.get("postings") or []) if isinstance(p, dict)]
    p0 = postings[0] if postings else {}
    locs = []
    for l in (j.get("locations") or []):
        v = _known(l)
        if isinstance(v, dict):
            locs.append(", ".join(x for x in (v.get("city"), v.get("region"), v.get("country")) if x))
    team = []
    for p in postings:
        for t in p.get("hiring_team") or []:
            if isinstance(t, dict) and (t.get("role") or t.get("title")):
                team.append({"role": _clean(t.get("role"), 80), "title": _clean(t.get("title"), 120)})
    apply = next((_known(p.get("application_url")) for p in postings if _known(p.get("application_url"))), None)
    url = next((_known(p.get("posting_url")) for p in postings if _known(p.get("posting_url"))), None)
    src_attr = [p["attribution"] for p in postings if isinstance(p.get("attribution"), dict) and p["attribution"].get("required")]
    company = j.get("company") if isinstance(j.get("company"), dict) else None
    emp = j.get("employer_name")
    emp = emp if isinstance(emp, str) else _known(emp)          # live API sends a field-state object
    return {"id": j.get("job_id"), "title": _known(j.get("title")), "company": emp or (company or {}).get("name"),
            "company_id": j.get("company_id"), "locations": [x for x in locs if x],
            "work_arrangement": _known(j.get("work_arrangement")), "apply_url": apply, "url": url,
            "source": p0.get("source"), "first_seen_at": j.get("job_first_seen_at"),
            "hiring_team_roles": team, "source_attribution": src_attr[:1],
            "attribution": {"text": ATTRIBUTION, "link": ATTRIBUTION_LINK}}


def _dedupe_jobs(user_id: int, jobs: list[dict]) -> list[dict]:
    from . import inbox
    tracked = {((a.get("company") or "").lower().strip(), (a.get("job_title") or "").lower().strip())
               for a in inbox.applications(user_id)}
    seen, out = set(), []
    for j in jobs:
        k = (j["company"] or "").lower().strip(), (j["title"] or "").lower().strip(), tuple(j["locations"][:1])
        if j["id"] in seen or k in seen:
            continue
        seen.update({j["id"], k})
        j["already_tracked"] = (k[0], k[1]) in tracked
        out.append(j)
    return out


# ---- API ------------------------------------------------------------------------------------------------------------
def _user(request: Request) -> dict:
    user = request.state.user
    if not user:
        raise HTTPException(status_code=401, detail="Please sign in with Google first.")
    c = cfg()
    if not c["enabled"]:
        raise HTTPException(status_code=404, detail="Contact intelligence is switched off.")
    if c["owner_only"] and not sessions.is_owner(user):
        raise HTTPException(status_code=403, detail="Recruiter contacts are in a private test for now.")
    return user


def _own_domain(user: dict, domain: str) -> str | None:
    mine = normalize_domain(user.get("email") or "")
    return "That's your own email domain, not the employer's." if mine and mine == domain else None


def _fail(exc: ProviderError):
    raise HTTPException(status_code=exc.status, detail={"code": exc.code, "message": exc.message})


class LookupIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    domain: str | None = Field(default=None, max_length=300)
    app_key: str | None = Field(default=None, max_length=200)
    company: str | None = Field(default=None, max_length=200)
    category: str = Field(default="recruiting", pattern="^(recruiting|hiring|engineering)$")
    country: str | None = Field(default=None, max_length=40, pattern="^[A-Za-z][A-Za-z .-]*$")
    refresh: bool = False


@router.get("/providers")
def providers(request: Request):
    user = _user(request)
    return {**usage_summary(), "you": user_share(user["id"], sessions.is_owner(user)),
            "categories": {k: v["label"] for k, v in CATEGORIES.items()}}


@router.post("/resolve")
def resolve(body: LookupIn, request: Request):
    """Which domain a lookup would use, and why. No provider call."""
    user = _user(request)
    if body.domain:
        d = normalize_domain(body.domain)
        if not d:
            raise HTTPException(status_code=422, detail="That doesn't look like a company website or domain.")
        bad = unusable(d, typed=True) or _own_domain(user, d)
        return {"domain": None if bad else d, "source": "typed", "reason": bad}
    if body.app_key:
        _, ev = domain_from_application(user["id"], body.app_key)
        return ev
    raise HTTPException(status_code=422, detail="Give a company website or pick an application.")


@router.post("/lookup")
def lookup(body: LookupIn, request: Request):
    user = _user(request)
    app, ev = None, {}
    if body.domain:
        domain = normalize_domain(body.domain)
        if not domain:
            raise HTTPException(status_code=422, detail="That doesn't look like a company website or domain.")
        bad = unusable(domain, typed=True) or _own_domain(user, domain)
        if bad:
            raise HTTPException(status_code=422, detail=bad)
        ev = {"source": "typed", "evidence": "Typed by you."}
    elif body.app_key:
        app, ev = domain_from_application(user["id"], body.app_key)
        domain = ev.get("domain")
        if not domain:
            raise HTTPException(status_code=422, detail={"code": "domain_needed", "message": ev["reason"],
                                                         "candidates": ev.get("candidates", [])})
    else:
        raise HTTPException(status_code=422, detail="Give a company website or pick an application.")
    from . import apollo, data_accounts, entitlements
    from .contact_rank import GROUP, contact_role
    owner = sessions.is_owner(user)
    # One person operation = at most one use of their "Contact searches" allowance, however many sources or accounts
    # it took. It is reserved first and committed only if a new (non-saved) lookup was made; otherwise released.
    res, cache_only = None, False
    if not owner:
        try:
            res = entitlements.reserve(entitlements.for_user(user), "contact_search", uuid.uuid4().hex,
                                       f"{domain}|{body.category}|{body.country or ''}")
        except entitlements.Denied as d:
            if d.code != "quota_exceeded":
                raise HTTPException(status_code=d.status, detail={"code": d.code, "message": d.message})
            cache_only = True                         # allowance used up: saved answers still work, nothing new
    want = (body.country or "").strip().lower() or None
    fits = {"recruiting": "Recruiting", "hiring": "Hiring", "engineering": "Referral"}[body.category]

    def relevant() -> int:
        # Only real people in the right role (and country, when one is picked) count as "enough". Shared inboxes and
        # unrelated roles don't, so the next source still fills in when the first one returns mostly noise.
        return len([k for k in list_contacts(user["id"], domain)
                    if k["email_type"] != "generic"
                    and GROUP[contact_role(k["title"], k["department"], k["seniority"])] == fits
                    and (not want or (k.get("country") or "").lower() == want)])

    name = body.company or (app or {}).get("company")
    cid = upsert_company(user["id"], domain, name, ev.get("source", "typed"), ev.get("evidence"))
    errors, ids, credits, cached, fetched, live = [], [], 0.0, True, time.time(), False
    try:
        with data_accounts.request("contact_search"):
            for i, source in enumerate(data_accounts.cfg()["contact_order"]):
                # The first source always runs (Hunter answers repeats from its saved copy for free). A later source runs
                # only while fewer than `apollo_min_results` relevant people are saved, so a good first answer costs
                # nothing more.
                if i > 0 and relevant() >= cfg()["apollo_min_results"]:
                    break
                try:
                    if source == "hunter":
                        r = data_accounts.run("hunter", lambda: hunter_domain_search(
                            user["id"], domain, body.category, refresh=body.refresh, exempt=owner, cache_only=cache_only))
                        org, people = parse_domain_search(r["data"])
                        if org and not name:
                            name = org
                            upsert_company(user["id"], domain, name, ev.get("source", "typed"), ev.get("evidence"))
                        ids += store_people(user["id"], cid, domain, people, body.category)
                        credits += r["credits"]
                        cached, fetched, live = cached and r["cached"], r["fetched_at"], live or not r["cached"]
                    elif source == "apollo":
                        if not apollo.enabled() or cache_only:
                            continue
                        known = {k["email"].lower() for k in list_contacts(user["id"], domain)}
                        more = data_accounts.run("apollo", lambda: apollo.find(
                            user["id"], domain, body.category, known=set(known), exempt=owner,
                            refresh=body.refresh and owner, country=body.country))
                        ids += store_people(user["id"], cid, domain, more["people"], body.category, provider="apollo")
                        credits += more["credits"]
                        cached = cached and more["credits"] == 0
                        live = live or more["credits"] > 0
                except ProviderError as exc:
                    errors.append(exc)                        # try the next compatible source
    finally:
        if res is not None:
            entitlements.finish(res, live)           # charged once, only when something new was looked up
    first_err, extra_err = (errors[0] if errors else None), (errors[1] if len(errors) > 1 else None)
    if not ids and (first_err or extra_err):
        _fail(first_err or extra_err)
    linked = link_to_application(user["id"], body.app_key, ids, ev.get("addresses", [])) if app else 0
    if not cached:
        audit.record("contacts_lookup", actor=user["id"], target=f"domain:{domain}",
                     details={"category": body.category, "found": len(ids), "credits": credits}, ip=request.state.ip)
    found = [c for c in list_contacts(user["id"], domain) if c["id"] in set(ids) or c["category"] == body.category]
    return {"domain": domain, "domain_source": ev.get("source"), "domain_evidence": ev.get("evidence"),
            "company": name, "category": body.category, "cached": cached,
            "checked_at": fetched, "credits_charged": credits, "linked_to_application": linked,
            "contacts": found, "found": len(found),
            "message": (None if found else "No published work emails were found for this group at this company.")}


@router.get("")
def saved(request: Request, domain: str | None = None):
    user = _user(request)
    d = normalize_domain(domain) if domain else None
    return {"contacts": list_contacts(user["id"], d)}


@router.get("/companies")
def companies(request: Request):
    user = _user(request)
    rows = db.all_("SELECT co.*, (SELECT COUNT(*) FROM contacts k WHERE k.company_id = co.id) AS contacts "
                   "FROM contact_companies co WHERE co.user_id = ? ORDER BY co.updated_at DESC", (user["id"],))
    return {"companies": [{"domain": r["domain"], "name": r["name"], "domain_source": r["domain_source"],
                           "domain_evidence": r["domain_evidence"], "contacts": r["contacts"], "updated_at": r["updated_at"]}
                          for r in rows]}


class ProfileHint(BaseModel):
    model_config = ConfigDict(extra="ignore")          # accepts the /v2/profile output as-is
    stage: str | None = Field(default=None, max_length=30)
    experience_months: int | None = Field(default=None, ge=0, le=900)
    skills: list[str] = Field(default_factory=list, max_length=200)
    target_title: str | None = Field(default=None, max_length=200)


class JobHint(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str | None = Field(default=None, max_length=200)
    description: str | None = Field(default=None, max_length=20000)
    department: str | None = Field(default=None, max_length=120)
    hiring_team_roles: list[dict] = Field(default_factory=list, max_length=20)


class RankIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    domain: str | None = Field(default=None, max_length=300)
    app_key: str | None = Field(default=None, max_length=200)
    profile: ProfileHint | None = None
    job: JobHint | None = None


@router.post("/ranked")
def ranked(body: RankIn, request: Request):
    """C2: saved contacts for one company, ranked for this candidate and job, each with reasons and evidence.
    Reads stored data only; never calls a provider."""
    from . import contact_rank
    user = _user(request)
    job = body.job.model_dump() if body.job else {}
    links: dict[int, str] = {}
    domain = normalize_domain(body.domain) if body.domain else None
    if body.app_key:
        app, ev = domain_from_application(user["id"], body.app_key)
        domain = domain or ev.get("domain")
        job.setdefault("title", None)
        job["title"] = job["title"] or app.get("job_title")
        links = {r["contact_id"]: r["evidence"] for r in db.all_(
            "SELECT contact_id, evidence FROM contact_job_links WHERE user_id = ? AND app_key = ?", (user["id"], body.app_key))}
    if body.app_key and not domain:
        raise HTTPException(status_code=422, detail={"code": "domain_needed", "message": ev.get("reason"),
                                                     "candidates": ev.get("candidates", [])})
    saved_rows = list_contacts(user["id"], domain)          # no domain and no application: every stored contact
    res = contact_rank.rank(saved_rows, body.profile.model_dump() if body.profile else None, job, links)
    return {"domain": domain, **res,
            "message": None if saved_rows else ("No saved contacts for this company yet. Run a lookup first (it's never automatic)."
                                                if domain else "No contacts yet. Search a company to find some.")}


@router.get("/summary")
def summary(request: Request):
    """Counts straight from the stored contacts. No provider call."""
    from . import contact_rank
    user = _user(request)
    rows = list_contacts(user["id"])
    groups = Counter(contact_rank.GROUP[contact_rank.contact_role(r["title"], r["department"], r["seniority"])] for r in rows)
    return {"total": len(rows), "saved": sum(1 for r in rows if r["saved"]),
            "recruiting": groups["Recruiting"], "hiring": groups["Hiring"], "referral": groups["Referral"],
            "other": groups["Other"], "verified": sum(1 for r in rows if r["email_status"] == "verified"),
            "unverified": sum(1 for r in rows if r["email_status"] not in ("verified", "invalid")),
            "invalid": sum(1 for r in rows if r["email_status"] == "invalid"),
            "companies": len({r["company_domain"] for r in rows})}


class SaveIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    saved: bool


@router.post("/{contact_id}/save")
def save(contact_id: int, body: SaveIn, request: Request):
    """Shortlist or un-shortlist one of your contacts. Un-saving never deletes the contact."""
    user = _user(request)
    with db.tx() as c:
        n = c.execute("UPDATE contacts SET saved_at = ? WHERE id = ? AND user_id = ?",
                      (time.time() if body.saved else None, contact_id, user["id"])).rowcount
    if not n:
        raise HTTPException(status_code=404, detail="Contact not found.")
    return {"id": contact_id, "saved": body.saved}


class ComposeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    resume: ResumeDocument | None = None
    app_key: str | None = Field(default=None, max_length=200)
    job_title: str | None = Field(default=None, max_length=200)


@router.post("/{contact_id}/compose")
def compose(contact_id: int, body: ComposeIn, request: Request):
    """C4: propose a personalised email to one of your contacts. Saves nothing and sends nothing; the page saves it
    through the Phase 7 draft endpoint, where approval and every send safeguard apply."""
    from . import contact_compose
    user = _user(request)
    row = next((c for c in list_contacts(user["id"]) if c["id"] == contact_id), None)
    if not row:
        raise HTTPException(status_code=404, detail="Contact not found.")
    job = {"title": (body.job_title or "").strip() or None, "source": "Typed by you"}
    if body.app_key:
        app, _ = domain_from_application(user["id"], body.app_key)
        if app and app.get("job_title") and not job["title"]:
            job = {"title": app["job_title"], "source": f"Your application to {app.get('company') or 'this company'} (from its emails)"}
    return contact_compose.compose(row, contact_compose.candidate_facts(body.resume), job)


@router.post("/preview")
def preview(body: LookupIn, request: Request):
    """What a lookup would cost, before anyone spends a credit. Reads the cache and the local ledger only; no provider call."""
    user = _user(request)
    if body.domain:
        domain = normalize_domain(body.domain)
        if not domain:
            raise HTTPException(status_code=422, detail="That doesn't look like a company website or domain.")
        bad = unusable(domain, typed=True) or _own_domain(user, domain)
        if bad:
            raise HTTPException(status_code=422, detail=bad)
    elif body.app_key:
        _, ev = domain_from_application(user["id"], body.app_key)
        domain = ev.get("domain")
        if not domain:
            raise HTTPException(status_code=422, detail={"code": "domain_needed", "message": ev["reason"],
                                                         "candidates": ev.get("candidates", [])})
    else:
        raise HTTPException(status_code=422, detail="Give a company website or pick an application.")
    params = {"domain": domain, "limit": 10, **CATEGORIES[body.category]["params"]}
    hit = None if body.refresh else cache_get("hunter", "domain-search", params)
    u = usage_summary()["hunter"]
    # same rule as hunter_allowance(), on the last numbers Hunter reported (no new call here)
    limit, used = float(u["cap"]), float(u["credits_this_month"])
    if u["provider_available"] is not None:
        limit = min(limit, float(u["provider_available"]) - float(u["reserve"]))
        used = max(used, float(u["provider_used"] or 0))
    usable = max(0.0, limit - used)
    share = user_share(user["id"], sessions.is_owner(user))
    if share["hunter"]["left"] is not None:
        usable = min(usable, share["hunter"]["left"])
    return {"you": share, "domain": domain, "category": body.category, "cached": bool(hit), "cached_at": hit[1] if hit else None,
            "credits_needed": 0 if hit else 1, "credits_used": u["credits_this_month"], "cap": u["cap"],
            "reserve": u["reserve"], "credits_left_estimate": usable,
            "configured": u["configured"], "enabled": u["enabled"],
            "note": ("Answered from the saved copy: costs nothing." if hit else
                     "A new search costs up to 1 credit, plus up to a few more if extra people are looked up. Limits are checked again just before it runs.")}


class JobsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    company: str | None = Field(default=None, max_length=200)
    q: str | None = Field(default=None, max_length=200)
    title: str | None = Field(default=None, max_length=200)
    country: str | None = Field(default="IN", pattern="^[A-Za-z]{2}$")
    refresh: bool = False


@router.get("/jobs/count")
def jobs_count(request: Request, company: str | None = None, q: str | None = None, country: str = "IN"):
    """Free on Headcount Labs (charges 0 records)."""
    user = _user(request)
    params = {k: v for k, v in {"company": company, "q": q, "country": country.upper()}.items() if v}
    hit = cache_get("headcount", "jobs/count", params)          # 10I: counts are reused too (each call is a request)
    if hit:
        d = hit[0]
    else:
        try:
            d = _headcount_call("GET", "/v1/jobs/count", user["id"], company or q, params=params, free=True,
                                exempt=sessions.is_owner(user))
        except ProviderError as exc:
            _fail(exc)
        cache_put("headcount", "jobs/count", params, d)
    return {"count": d.get("count"), "as_of": d.get("snapshot_watermark"), "attribution": ATTRIBUTION}


@router.post("/jobs")
def jobs(body: JobsIn, request: Request):
    user = _user(request)
    if not (body.company or body.q or body.title):
        raise HTTPException(status_code=422, detail="Give a company, a title or search words.")
    q = {k: v for k, v in {"company": body.company, "q": body.q, "title": body.title,
                           "country": (body.country or "").upper() or None, "limit": cfg()["headcount_page_size"]}.items() if v}
    hit = None if (body.refresh and sessions.is_owner(user)) else cache_get("headcount", "jobs/search", q)
    if hit:
        record_usage("headcount", "/v1/jobs/search", user["id"], body.company or body.q, cached=True, status="cache")
        data, fetched, cached = hit[0], hit[1], True
    else:
        try:
            data = _headcount_call("POST", "/v1/jobs/search", user["id"], body.company or body.q, body=q,
                                   exempt=sessions.is_owner(user))
        except ProviderError as exc:
            _fail(exc)
        fetched, cached = cache_put("headcount", "jobs/search", q, data), False
    rows = [normalize_job(j) for j in (data.get("data") or []) if isinstance(j, dict)]
    return {"jobs": _dedupe_jobs(user["id"], rows), "total": data.get("total"), "cached": cached, "checked_at": fetched,
            "attribution": {"text": ATTRIBUTION, "link": ATTRIBUTION_LINK}}


class CompanySearchIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=2, max_length=200)
    country: str | None = Field(default=None, pattern="^[A-Za-z]{2}$")


@router.post("/companies/search")
def company_search(body: CompanySearchIn, request: Request):
    user = _user(request)
    q = {k: v for k, v in {"name": body.name, "country": (body.country or "").upper() or None, "limit": 10}.items() if v}
    hit = cache_get("headcount", "companies/search", q)
    if hit:
        data, cached = hit[0], True
    else:
        try:
            data = _headcount_call("POST", "/v1/companies/search", user["id"], body.name, body=q,
                                   exempt=sessions.is_owner(user))
        except ProviderError as exc:
            _fail(exc)
        cache_put("headcount", "companies/search", q, data)
        cached = False
    out = [{"id": c.get("company_id"), "name": c.get("name"), "country": c.get("country"), "region": c.get("region"),
            "status": c.get("status"), "industries": c.get("industries")} for c in (data.get("data") or []) if isinstance(c, dict)]
    return {"companies": out, "cached": cached, "attribution": {"text": ATTRIBUTION, "link": ATTRIBUTION_LINK},
            "note": "Headcount Labs' company registry comes mostly from US government sources; many Indian companies "
                    "aren't in it. It has no website domains, so the domain for a contact search comes from you or your emails."}


# ---- admin -------------------------------------------------------------------------------------------------------
def _owner_dep(request: Request):
    from .admin import owner
    return owner(request)


admin_router = APIRouter(prefix="/admin/contacts", dependencies=[Depends(_owner_dep)])


@admin_router.get("/usage")
def admin_usage(live: bool = False):
    out = usage_summary()
    if live and _key("HUNTER_API_KEY"):          # free call; shows Hunter's own numbers
        try:
            acct = hunter_account()
            out["hunter"]["live"] = {**acct, **hunter_allowance(acct)}
        except ProviderError as exc:
            out["hunter"]["live"] = {"error": exc.message}
    return out
