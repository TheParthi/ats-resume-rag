"""
JSearch (RapidAPI) — Google-for-Jobs coverage: postings from LinkedIn, Naukri, Indeed,
Glassdoor and company career sites, through a LICENSED aggregator API (no scraping).

Enabled only when JSEARCH_API_KEY is set in backend/.env. The free BASIC plan is tiny
(~200 requests a month), so every call is guarded:

  * Quota: a persistent monthly counter in backend/data/jsearch_usage.json
    {"month": "YYYY-MM", "used": n}. Hard budget JSEARCH_MONTHLY_BUDGET (default 180,
    below the real 200 so a few manual tests never cause a paid overage). The counter is
    bumped BEFORE the HTTP call, so even a failed/timed-out call is counted.
  * Cache: backend/data/jsearch_cache.json, one entry per normalised
    (keywords, location, remote, filters) for 12 hours — survives a server restart.
    A cache hit costs nothing and is served even when the budget is used up.
  * Who may spend: /jobs/search ("live", one call per unique query); /jobs/recommend
    spends at most ONE call per build (first title + location) and only while more than
    50 calls remain; its other queries only read the cache ("cache").

fetch(ctx, mode, reserve) never raises: it returns (jobs, source_entry).
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
from datetime import datetime, timezone

import requests

from .job_tags import ISO2, parse_location

# "/search" was retired by the provider (404 "Endpoint does not exist", Dec 2026).
API_URL = "https://jsearch.p.rapidapi.com/search-v2"
API_HOST = "jsearch.p.rapidapi.com"
NAME = "Google Jobs"
SOURCE_URL = "https://rapidapi.com/letscrape-6bRBa3QguO5/api/jsearch"
TIMEOUT = 30                     # /search-v2 often takes 15–20 s on a cold query
CACHE_TTL = 12 * 3600
CACHE_MAX = 300                  # cached queries kept on disk
DEFAULT_BUDGET = 180
APPLY_OPTIONS_MAX = 5
SHORT_DESC = 500                 # below this, the "highlights" are appended to the description

_DATA_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")
USAGE_FILE = os.path.join(_DATA_DIR, "jsearch_usage.json")
CACHE_FILE = os.path.join(_DATA_DIR, "jsearch_cache.json")

_lock = threading.Lock()         # guards usage + cache files
_fetch_lock = threading.Lock()   # guards the two dicts below
_key_locks: dict[str, threading.Lock] = {}   # one live call per unique query
_failed_at: dict[str, float] = {}            # don't spend quota retrying a failure at once
RETRY_AFTER = 600
_cache: dict[str, dict] | None = None

# Country name (from job_tags.parse_location) → JSearch `country` code. Default India.
_COUNTRY_CODES = {"India": "in", "United States": "us", "United Kingdom": "gb",
                  "Canada": "ca", "Australia": "au", "Germany": "de", "Singapore": "sg",
                  "United Arab Emirates": "ae", "Netherlands": "nl", "France": "fr",
                  "Ireland": "ie"}


def api_key() -> str:
    return os.environ.get("JSEARCH_API_KEY", "").strip()


def configured() -> bool:
    return bool(api_key())


def budget() -> int:
    try:
        return max(0, int(os.environ.get("JSEARCH_MONTHLY_BUDGET", "").strip() or DEFAULT_BUDGET))
    except ValueError:
        return DEFAULT_BUDGET


# --------------------------------------------------------------------------- #
# Small JSON-file helpers (atomic write; a broken file just means "empty")
# --------------------------------------------------------------------------- #
def _read_json(path: str):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _write_json(path: str, data) -> None:
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        os.replace(tmp, path)
    except OSError:
        pass


# --------------------------------------------------------------------------- #
# Monthly quota
# --------------------------------------------------------------------------- #
def _month(now: datetime | None = None) -> str:
    return (now or datetime.now(timezone.utc)).strftime("%Y-%m")


def _resets(now: datetime | None = None) -> str:
    """First day of next month (UTC), YYYY-MM-DD."""
    now = now or datetime.now(timezone.utc)
    y, m = (now.year + 1, 1) if now.month == 12 else (now.year, now.month + 1)
    return f"{y:04d}-{m:02d}-01"


def _usage_locked() -> dict:
    data = _read_json(USAGE_FILE)
    month = _month()
    if not isinstance(data, dict) or data.get("month") != month:
        return {"month": month, "used": 0}
    try:
        used = max(0, int(data.get("used") or 0))
    except (TypeError, ValueError):
        used = 0
    return {"month": month, "used": used}


def usage() -> dict:
    """{"used", "budget", "resets"} for the current month."""
    with _lock:
        u = _usage_locked()
    return {"used": u["used"], "budget": budget(), "resets": _resets()}


def _try_spend(reserve: int) -> bool:
    """Count one call if the budget allows (more than `reserve` calls must remain)."""
    with _lock:
        u = _usage_locked()
        if budget() - u["used"] <= reserve:
            return False
        u["used"] += 1
        _write_json(USAGE_FILE, u)
        return True


# --------------------------------------------------------------------------- #
# Persistent 12-hour query cache
# --------------------------------------------------------------------------- #
def _load_cache_locked() -> dict:
    global _cache
    if _cache is None:
        data = _read_json(CACHE_FILE)
        _cache = data if isinstance(data, dict) else {}
    return _cache


def _cache_get(key: str) -> dict | None:
    with _lock:
        hit = _load_cache_locked().get(key)
    if isinstance(hit, dict) and time.time() - float(hit.get("ts") or 0) < CACHE_TTL:
        return hit
    return None


def _cache_put(key: str, jobs: list[dict]) -> None:
    now = time.time()
    with _lock:
        cache = _load_cache_locked()
        cache.pop(key, None)
        cache[key] = {"ts": now, "jobs": jobs}
        for k in [k for k, v in cache.items() if now - float(v.get("ts") or 0) >= CACHE_TTL]:
            del cache[k]
        while len(cache) > CACHE_MAX:
            del cache[next(iter(cache))]
        _write_json(CACHE_FILE, cache)


# --------------------------------------------------------------------------- #
# Request building
# --------------------------------------------------------------------------- #
def _filters(ctx) -> dict:
    """Extra JSearch params derived from the parsed query (also part of the cache key)."""
    f: dict = {"date_posted": "month"}
    level = (ctx.get("level") or "").lower()
    if level in ("intern", "internship", "trainee"):
        f["employment_types"] = "INTERN"
    if level in ("intern", "internship", "trainee", "junior", "fresher", "entry", "entry level"):
        f["job_requirements"] = "no_experience,under_3_years_experience"
    if ctx.get("remote") is True:
        f["work_from_home"] = "true"
    return f


def _country_code(location: str | None) -> str:
    if not location:
        return "in"
    _city, country = parse_location(location)
    return _COUNTRY_CODES.get(country or "", "in")


def _norm(s) -> str:
    return re.sub(r"\s+", " ", str(s or "").strip().lower())


def cache_key(ctx) -> str:
    return json.dumps([_norm(ctx.get("search_keywords") or ctx.get("keywords")), _norm(ctx.get("location")),
                       ctx.get("remote") is True, _filters(ctx)], sort_keys=True)


def _params(ctx) -> dict:
    kw = str(ctx.get("search_keywords") or ctx.get("keywords") or "").strip()
    loc = str(ctx.get("location") or "").strip()
    query = f"{kw} in {loc}" if loc else kw
    if not loc and ctx.get("remote") is not True:
        query = f"{kw} in India"          # no place given: this app's users are India-based
    return {"query": query, "page": 1, "num_pages": 1,
            "country": _country_code(loc or None), **_filters(ctx)}


# --------------------------------------------------------------------------- #
# Mapping one JSearch record → the standard job shape (via jobs._job)
# --------------------------------------------------------------------------- #
def _experience_hint(req) -> str | None:
    if not isinstance(req, dict):
        return None
    if req.get("no_experience_required") is True:
        return "fresher"
    months = req.get("required_experience_in_months")
    try:
        years = float(months) / 12 if months not in (None, "") else None
    except (TypeError, ValueError):
        years = None
    if years is None:
        return None
    if years < 1:
        return "fresher"
    if years < 3:
        return "junior"
    if years < 6:
        return "mid"
    return "senior"


def _highlights_text(h) -> str:
    if not isinstance(h, dict):
        return ""
    parts = []
    for name in ("Qualifications", "Responsibilities", "Benefits"):
        items = [str(x).strip() for x in (h.get(name) or []) if str(x).strip()]
        if items:
            parts.append(name + ":\n" + "\n".join("• " + x for x in items))
    return "\n\n".join(parts)


def _apply_options(j: dict) -> list[dict]:
    out: list[dict] = []
    seen: set[str] = set()
    opts = j.get("apply_options") if isinstance(j.get("apply_options"), list) else []
    main = j.get("job_apply_link")
    if isinstance(main, str) and main.strip():
        opts = [{"publisher": j.get("job_publisher"), "apply_link": main}] + opts
    for o in opts:
        if not isinstance(o, dict):
            continue
        url = o.get("apply_link") or o.get("url")
        if not isinstance(url, str) or not url.strip().lower().startswith(("http://", "https://")):
            continue
        url = url.strip()
        if url in seen:
            continue
        seen.add(url)
        pub = o.get("publisher")
        out.append({"publisher": str(pub).strip()[:60] if pub else None, "url": url})
        if len(out) >= APPLY_OPTIONS_MAX:
            break
    return out


def map_job(j: dict) -> dict | None:
    """One JSearch `data[]` record → job dict (with private `_description`), or None."""
    from .jobs import _job, _salary   # lazy: jobs.py imports this module

    if not isinstance(j, dict):
        return None
    country_raw = str(j.get("job_country") or "").strip()
    country = ISO2.get(country_raw.upper(), country_raw) if country_raw else ""
    loc_bits = [str(x).strip() for x in (j.get("job_city"), j.get("job_state"), country)
                if x and str(x).strip()]
    location = ", ".join(dict.fromkeys(loc_bits))
    remote = bool(j.get("job_is_remote"))
    if remote and not location:
        location = "Remote"

    desc = str(j.get("job_description") or "")
    if len(desc) < SHORT_DESC:
        extra = _highlights_text(j.get("job_highlights"))
        if extra:
            desc = (desc + "\n\n" + extra).strip()

    currency = j.get("job_salary_currency") or ("INR" if country == "India" else "USD")
    emp = j.get("job_employment_types") or j.get("job_employment_type")
    publisher = j.get("job_publisher")
    publisher = str(publisher).strip()[:60] if publisher else None
    posted = j.get("job_posted_at_datetime_utc") or j.get("job_posted_at_timestamp")

    return _job(
        source=NAME, source_url=SOURCE_URL,
        title=j.get("job_title"), company=j.get("employer_name"),
        location=location, remote=remote,
        url=j.get("job_apply_link") or j.get("job_google_link"),
        salary=_salary(j.get("job_min_salary"), j.get("job_max_salary"), currency,
                       j.get("job_salary_period")),
        posted=posted, tags=[], text=desc, description=desc,
        hints={"employment_type": emp, "experience": _experience_hint(j.get("job_required_experience")),
               "location_extra": country or None, "remote": remote,
               "workplace": "remote" if remote else None},
        company_direct=bool(j.get("job_apply_is_direct")),
        publisher=publisher, apply_options=_apply_options(j),
    )


# --------------------------------------------------------------------------- #
# Public entry point
# --------------------------------------------------------------------------- #
def _entry(ok: bool, count: int, error: str | None) -> dict:
    return {"name": NAME, "url": SOURCE_URL, "ok": ok, "count": count, "error": error}


def _call(ctx) -> list[dict]:
    resp = requests.get(API_URL, params=_params(ctx), timeout=TIMEOUT,
                        headers={"X-RapidAPI-Key": api_key(), "X-RapidAPI-Host": API_HOST,
                                 "Accept": "application/json"})
    resp.raise_for_status()
    data = json.loads(resp.content)
    if not isinstance(data, dict):
        raise ValueError("bad response")
    raw = data.get("data")
    # /search-v2 returns {"data": {"jobs": [...], "cursor": ...}}; the old /search
    # returned {"data": [...]}. Accept both.
    if isinstance(raw, dict):
        raw = raw.get("jobs")
    jobs = [map_job(j) for j in (raw or []) if isinstance(j, dict)]
    return [j for j in jobs if j]


def fetch(ctx, mode: str = "live", reserve: int = 0) -> tuple[list[dict], dict]:
    """
    mode: "live" = cache, else one API call if the budget allows (more than `reserve`
    calls left); "cache" = cache only; "off" = skip. Returns (jobs, source entry).
    Jobs are fresh copies (with private `_description`). Never raises.
    """
    from .jobs import _error_text

    if not configured():
        return [], _entry(False, 0, "not configured")
    try:
        if mode == "off":
            return [], _entry(True, 0, "skipped")
        key = cache_key(ctx)
        hit = _cache_get(key)
        if hit is None and mode == "live":
            with _fetch_lock:
                if len(_key_locks) > 500:
                    _key_locks.clear()
                    _failed_at.clear()
                key_lock = _key_locks.setdefault(key, threading.Lock())
            with key_lock:
                hit = _cache_get(key)              # another thread may have just fetched it
                if hit is None and time.time() - _failed_at.get(key, 0) < RETRY_AFTER:
                    return [], _entry(False, 0, "unavailable right now")
                if hit is None:
                    if not _try_spend(reserve):
                        u = usage()
                        if u["used"] >= u["budget"]:
                            msg = (f"monthly free quota used ({u['used']}/{u['budget']}) — "
                                   f"resets {u['resets']}")
                        else:
                            msg = f"skipped to save the monthly free quota ({u['used']}/{u['budget']} used)"
                        return [], _entry(True, 0, msg)
                    try:
                        jobs = _call(ctx)
                    except Exception:
                        _failed_at[key] = time.time()
                        raise
                    _cache_put(key, jobs)
                    hit = {"jobs": jobs}
        if hit is None:
            return [], _entry(True, 0, "skipped (cache only, saves the monthly free quota)")
        jobs = [dict(j) for j in hit.get("jobs") or [] if isinstance(j, dict)]
        for j in jobs:                             # cached before these fields existed
            j.setdefault("publisher", None)
            j["apply_options"] = [dict(o) for o in j.get("apply_options") or []]
        return jobs, _entry(True, len(jobs), None)
    except Exception as exc:  # noqa: BLE001 - JSearch must never break the search
        return [], _entry(False, 0, _error_text(exc))
