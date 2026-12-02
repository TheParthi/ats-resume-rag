"""
Careerjet job search (official partner API) — an optional source for jobs.py.

Two ways in, picked by which env var is set (the v4 key wins if both are):
  * CAREERJET_API_KEY  -> current v4 API: GET https://search.api.careerjet.net/v4/query,
                          HTTP Basic auth (key = username, empty password). Careerjet
                          also requires the calling server's IP to be declared in the
                          publisher account (no dynamic IPs / serverless).
  * CAREERJET_AFFID    -> older public API: GET http://public.api.careerjet.net/search
                          with an affiliate id (that host only answers on plain HTTP).
CAREERJET_LOCALE (default en_IN) picks the country site. CAREERJET_SITE_URL (optional)
is the publisher page that shows the results (sent as Referer / the legacy `url`).

Both APIs REQUIRE the end user's IP and browser user agent on every call (HTTP 403 /
"missing param user_ip or user_agent" otherwise). main.py's /jobs/search route sets
them with set_end_user(); nothing else about the user is sent. If they are missing
(e.g. a call that did not come from a browser request) this source is skipped with
the error "MissingEndUser" instead of inventing values.

Results are cached 2 h per (keywords, location), like Jooble. Careerjet returns
snippets, not full descriptions, so has_description is usually false.
"""
from __future__ import annotations

import contextvars
import json
import os
import time
from email.utils import parsedate_to_datetime

import requests

V4_URL = "https://search.api.careerjet.net/v4/query"
LEGACY_URL = "http://public.api.careerjet.net/search"
CAREERJET_TTL = 2 * 3600
PAGE_SIZE = 50
ENV_ANY = "CAREERJET_API_KEY|CAREERJET_AFFID"   # either one configures the source

_cache: dict[tuple, tuple[float, list[dict]]] = {}

# (user_ip, user_agent) of the browser request that triggered this search.
_end_user: contextvars.ContextVar[tuple[str, str] | None] = \
    contextvars.ContextVar("careerjet_end_user", default=None)


class MissingEndUser(RuntimeError):
    """The API needs the end user's IP + user agent and we do not have them."""


class CareerjetError(RuntimeError):
    """The API answered 200 but with {"type": "ERROR", "error": ...}."""


def set_end_user(user_ip: str | None, user_agent: str | None) -> None:
    """Called by the web route: remember who is searching (for this request only)."""
    ip, ua = (user_ip or "").strip(), (user_agent or "").strip()
    _end_user.set((ip, ua[:512]) if ip and ua else None)


def _iso(value) -> str | None:
    """Careerjet dates are RFC 2822 ('Tue, 25 Nov 2025 08:00:00 GMT') -> ISO 8601."""
    if not value:
        return None
    try:
        return parsedate_to_datetime(str(value)).isoformat()
    except (TypeError, ValueError, IndexError):
        return str(value)        # jobs._date copes with ISO / YYYY-MM-DD itself


_PERIOD = {"H": "hour", "M": "month"}   # Y = yearly (no suffix); W/D use the text form


def _salary(j: dict, jobs_mod) -> str | None:
    kind = str(j.get("salary_type") or "").upper()
    if (j.get("salary_min") or j.get("salary_max")) and kind in ("", "Y", "M", "H"):
        s = jobs_mod._salary(j.get("salary_min"), j.get("salary_max"),
                             j.get("salary_currency_code") or "INR", _PERIOD.get(kind))
        if s:
            return s
    return jobs_mod._salary_text(j.get("salary"))


def _request(kw: str, location: str, ip: str, ua: str) -> dict:
    from . import jobs as J
    locale = os.environ.get("CAREERJET_LOCALE", "en_IN").strip() or "en_IN"
    site = os.environ.get("CAREERJET_SITE_URL", "").strip()
    key = os.environ.get("CAREERJET_API_KEY", "").strip()
    headers = dict(J.HEADERS)
    if site:
        headers["Referer"] = site
    if key:
        params = {"locale_code": locale, "keywords": kw, "user_ip": ip, "user_agent": ua,
                  "sort": "date", "page_size": PAGE_SIZE, "page": 1}
        if location:
            params["location"] = location
        resp = requests.get(V4_URL, params=params, headers=headers, auth=(key, ""),
                            timeout=J.TIMEOUT)
    else:
        params = {"locale_code": locale, "keywords": kw,
                  "affid": os.environ.get("CAREERJET_AFFID", "").strip(),
                  "user_ip": ip, "user_agent": ua, "sort": "date",
                  "pagesize": PAGE_SIZE, "page": 1}
        if location:
            params["location"] = location
        if site:
            params["url"] = site
        resp = requests.get(LEGACY_URL, params=params, headers=headers, timeout=J.TIMEOUT)
    resp.raise_for_status()
    data = json.loads(resp.content)
    if isinstance(data, dict) and str(data.get("type")).upper() == "ERROR":
        raise CareerjetError(str(data.get("error") or "")[:120])   # shown as "CareerjetError"
    return data if isinstance(data, dict) else {}


def careerjet(ctx) -> list[dict]:
    """Source function for jobs.SOURCES. Cached 2 h per (keywords, location)."""
    from . import jobs as J
    kw = ctx.get("search_keywords") or ctx["keywords"]
    location = (ctx["location"] or "").strip()
    ckey = ((kw or "").strip().lower(), location.lower())
    with J._lock:
        hit = _cache.get(ckey)
        if hit and time.time() - hit[0] < CAREERJET_TTL:
            return [dict(j) for j in hit[1]]
    who = _end_user.get()
    if not who:
        raise MissingEndUser()
    data = _request(kw or "", location, *who)
    # type "LOCATIONS" = ambiguous/unknown location: no jobs list, nothing to show.
    raw = data.get("jobs") if str(data.get("type")).upper() == "JOBS" else None
    jobs = []
    for j in raw or []:
        if not isinstance(j, dict):
            continue
        link = str(j.get("url") or "")
        if not link.startswith(("http://", "https://")):
            continue
        text = J._strip_html(j.get("description"))
        pub = J._pretty_publisher(j.get("site"))   # legacy API only; v4 has no "site"
        jobs.append(J._job(
            source="Careerjet", source_url="https://www.careerjet.co.in",
            title=j.get("title"), company=j.get("company"), location=j.get("locations"),
            remote="remote" in (str(j.get("title")) + " " + text + " " +
                                str(j.get("locations"))).lower(),
            salary=_salary(j, J), posted=_iso(j.get("date")), url=link, text=text,
            description=j.get("description"),
            publisher=pub,
            apply_options=[{"publisher": pub or "Careerjet", "url": link}],
        ))
    jobs = [j for j in jobs if j]
    with J._lock:
        if len(_cache) > 200:
            _cache.clear()
        _cache[ckey] = (time.time(), [dict(j) for j in jobs])
    return jobs
