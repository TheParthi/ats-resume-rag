"""
Second contact source for company contact searches (owner decision, 22 Dec 2026). Users never see the provider's
name: to them it is just "contact search".

Facts used (Apollo's official API docs, read 22 Dec 2026):
- Base https://api.apollo.io/api/v1, key in the `x-api-key` header.
- People search: POST /mixed_people/api_search. 0 credits. Returns NO email addresses. Filters used here:
  q_organization_domains_list[], person_titles[], include_similar_titles, person_seniorities[], page, per_page.
- People enrichment: POST /people/match with `id` (from search). About 1 credit when an email is returned, 0 when
  nothing is found. Personal emails are only revealed with reveal_personal_emails=true, which Landed never sends.
- 429 = rate limit (a `retry-after` header may be sent). 401/403 = key or plan problem.
Not confirmed in the docs and handled defensively: the exact search response field names, and the error sent when
credits run out (any 402/403/422 stops the search and nothing is retried).

Rules kept, same as the first source:
- Runs only when a person presses the search button, never in the background.
- Only addresses the provider returned are stored; nothing is guessed. Only business addresses at the searched domain.
- Credits: an admin monthly cap, a per-person monthly share (the owner exempt), and at most N reveals per search.
  One search at a time (a lock), so two clicks can't both spend the last credits.
- 30-day cache: repeating a search or a reveal costs nothing.
"""
from __future__ import annotations

import threading
import time

import requests

from . import db
from . import contacts as C

BASE = "https://api.apollo.io/api/v1"
TIMEOUT = 15
_lock = threading.Lock()

# What each Landed category asks for. Titles are matched loosely by the provider (include_similar_titles).
TITLES = {
    "recruiting": ["recruiter", "talent acquisition", "human resources", "hr manager", "hr business partner"],
    "hiring": ["engineering manager", "hiring manager", "head of engineering", "director of engineering"],
    "engineering": ["senior software engineer", "staff engineer", "lead engineer", "principal engineer"],
}
SENIORITIES = {"recruiting": [], "hiring": ["manager", "head", "director"], "engineering": ["senior"]}
PLACEHOLDER = ("email_not_unlocked", "not_unlocked")


def configured() -> bool:
    from . import data_accounts
    return data_accounts.configured("apollo")


def enabled() -> bool:
    return bool(C.cfg().get("apollo_enabled")) and configured()


def credits_this_month(user_id: int | None = None, now: float | None = None) -> float:
    sql = "SELECT COALESCE(SUM(credits),0) FROM provider_usage WHERE provider = 'apollo' AND created_at >= ?"
    args: list = [C._month_start(now)]
    if user_id is not None:
        sql += " AND user_id = ?"
        args.append(user_id)
    return float(db.scalar(sql, tuple(args)) or 0)


def _post(path: str, params: list | dict) -> dict:
    """One request. Errors never carry the key, the URL or the provider's name."""
    try:
        r = requests.post(f"{BASE}{path}", params=params, timeout=TIMEOUT,
                          headers={"x-api-key": C._key("APOLLO_API_KEY"), "Content-Type": "application/json",
                                   "Cache-Control": "no-cache", "Accept": "application/json"})
    except requests.Timeout:
        raise C.ProviderError("timeout", "The contact search didn't answer in time. Nothing was charged; try again later.", 504)
    except requests.RequestException:
        raise C.ProviderError("unreachable", "The contact search couldn't be reached. Try again later.", 502)
    if r.status_code == 429:
        raise C.ProviderError("rate_limited", "Contact search is busy right now. Try again in a little while.", 429)
    if r.status_code in (401, 403):
        raise C.ProviderError("auth", "Contact search isn't available right now (the owner has been told).", 502)
    if r.status_code == 402:                       # out of credits on this account: the next account may answer
        raise C.ProviderError("account_exhausted", "Contact search has reached its limit for now.", 429)
    if r.status_code == 422:
        raise C.ProviderError("bad_request", "Contact search couldn't run that search.", 422)
    if r.status_code != 200:
        raise C.ProviderError("provider_error", "Contact search had a problem. Try again later.", 502)
    try:
        data = r.json()
    except ValueError:
        raise C.ProviderError("provider_error", "Contact search sent an answer that couldn't be read.", 502)
    return data if isinstance(data, dict) else {}


def _search_params(domain: str, category: str, country: str | None = None) -> list:
    p: list = [("q_organization_domains_list[]", domain), ("include_similar_titles", "true"),
               ("page", "1"), ("per_page", "25")]
    if country:
        p.append(("person_locations[]", country))       # docs: where the person lives, e.g. "india"
    p += [("person_titles[]", t) for t in TITLES[category]]
    p += [("person_seniorities[]", s) for s in SENIORITIES[category]]
    return p


def search(user_id: int, domain: str, category: str, refresh: bool = False, country: str | None = None) -> list[dict]:
    """People at the domain (no emails; 0 credits). Cached like every other provider answer."""
    key = {"domain": domain, "category": category}
    if country:
        key["country"] = country.lower()
    hit = None if refresh else C.cache_get("apollo", "people-search", key)
    if hit:
        C.record_usage("apollo", "people-search", user_id, domain, cached=True, status="cache")
        data = hit[0]
    else:
        try:
            data = _post("/mixed_people/api_search", _search_params(domain, category, country))
        except C.ProviderError as e:                         # failures go in the ledger too, like the first source
            C.record_usage("apollo", "people-search", user_id, domain, ok=False, status=e.code)
            raise
        C.record_usage("apollo", "people-search", user_id, domain, status="ok")
        C.cache_put("apollo", "people-search", key, data)
    out = []
    for p in (data.get("people") or []) + (data.get("contacts") or []):
        if isinstance(p, dict) and isinstance(p.get("id"), str) and p.get("has_email", True) is not False:
            out.append({"id": p["id"], "title": C._clean(p.get("title"), 200)})
    return out


def parse_person(data: dict) -> dict | None:
    """Enrichment answer -> the same shape the first source's parser makes, or None when there's no usable email."""
    p = data.get("person") if isinstance(data, dict) else None
    if not isinstance(p, dict):
        return None
    email = C._clean(p.get("email"), 254)
    if not email or not C.EMAIL_RE.match(email) or any(x in email.lower() for x in PLACEHOLDER):
        return None
    status = (C._clean(p.get("email_status"), 30) or "").lower()
    return {"email": email, "first_name": C._clean(p.get("first_name"), 80), "last_name": C._clean(p.get("last_name"), 80),
            "position": C._clean(p.get("title"), 200), "department": None, "seniority": C._clean(p.get("seniority"), 40),
            "type": "personal", "confidence": None, "linkedin": C._clean(p.get("linkedin_url"), 300),
            "verification_status": "valid" if status == "verified" else None, "verification_date": None, "sources": [],
            "country": C._clean(p.get("country"), 60), "city": C._clean(p.get("city"), 80)}


def reveal(user_id: int, pid: str, domain: str) -> tuple[dict | None, float]:
    """One person's business email. Cached per person, so a second reveal is free."""
    key = {"id": pid}
    hit = C.cache_get("apollo", "people-match", key)
    if hit:
        C.record_usage("apollo", "people-match", user_id, domain, cached=True, status="cache")
        return parse_person(hit[0]), 0.0
    try:
        data = _post("/people/match", [("id", pid), ("reveal_personal_emails", "false"), ("reveal_phone_number", "false")])
    except C.ProviderError as e:
        C.record_usage("apollo", "people-match", user_id, domain, ok=False, status=e.code)
        raise
    person = parse_person(data)
    # docs: 1 credit when an email is returned, 0 when nothing is. An email Landed then discards (personal, another
    # company) was still returned, so it still counts.
    raw = (data.get("person") or {}).get("email") if isinstance(data, dict) and isinstance(data.get("person"), dict) else None
    returned = bool(raw) and not any(x in str(raw).lower() for x in PLACEHOLDER)
    # Apollo pricing docs (read 22 Dec 2026): 1 credit when demographics OR an email is found, 0 when nothing is.
    # Matching by id normally returns demographics, so any returned person counts: the ledger may over-count, never under.
    found = isinstance(data, dict) and isinstance(data.get("person"), dict) and bool(data["person"])
    charged = 1.0 if (person or returned or found) else 0.0
    C.record_usage("apollo", "people-match", user_id, domain, credits=charged, records=1 if person else 0, status="ok")
    C.cache_put("apollo", "people-match", key, data)
    return person, charged


def find(user_id: int, domain: str, category: str, *, known: set[str], exempt: bool, refresh: bool = False,
         country: str | None = None) -> dict:
    """Up to `apollo_reveals_per_search` new business emails at the domain. Stops at every cap before spending."""
    c = C.cfg()
    if not enabled():
        return {"people": [], "credits": 0.0, "stopped": "off"}
    with _lock:
        people, spent, stopped, paid = [], 0.0, None, 0
        for cand in search(user_id, domain, category, refresh=refresh, country=country):
            if len(people) >= c["apollo_reveals_per_search"]:
                break
            cached = C.cache_get("apollo", "people-match", {"id": cand["id"]})
            if not cached:                                   # a new reveal may cost a credit: check every cap first
                if paid >= c["apollo_reveals_per_search"]:   # cap paid reveals, not just usable answers
                    stopped = "reveals"
                    break
                if credits_this_month() + 1 > c["apollo_monthly_credits"]:
                    stopped = "cap"
                    break
                if not exempt and credits_this_month(user_id) + 1 > c["apollo_user_monthly"]:
                    stopped = "user_cap"
                    break
                from . import data_accounts
                if not data_accounts.can_spend(1):
                    if people:                       # keep what this account found; the rest waits for next search
                        stopped = "account_budget"
                        break
                    raise C.ProviderError("account_budget", "Contact search has reached its limit for now.", 429)
            person, charged = reveal(user_id, cand["id"], domain)
            paid += 0 if cached else 1
            spent += charged
            if person and person["email"].lower() not in known and C.normalize_domain(person["email"]) == domain:
                people.append(person)
                known.add(person["email"].lower())
        return {"people": people, "credits": spent, "stopped": stopped}
