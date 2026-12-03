"""
Direct company career boards — jobs straight from the employer's own careers page.

Many companies publish their openings through an applicant-tracking system (ATS)
that has a free, public, read-only JSON "job board" API (no key, no login):

  Greenhouse       https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true
  Lever            https://api.lever.co/v0/postings/{slug}?mode=json
  Ashby            https://api.ashbyhq.com/posting-api/job-board/{slug}?includeCompensation=true
  SmartRecruiters  https://api.smartrecruiters.com/v1/companies/{id}/postings
  Workable         https://apply.workable.com/api/v1/widget/accounts/{slug}?details=true
  Recruitee        https://{slug}.recruitee.com/api/offers/
  Workday          POST https://{tenant}.{wdN}.myworkdayjobs.com/wday/cxs/{tenant}/{site}/jobs
                   (the JSON endpoint the company's own Workday career site calls from
                   the browser; slug = "tenant/wdN/site"). Big employers have thousands
                   of openings there, so we only ask for the India ones — with the site's
                   own India location filter (facet), else searchText "India" — at most
                   WD_MAX_PAGES × 20 per refresh and ≤ 2 requests/second per tenant.

Which companies? app/company_boards.json — the VERIFIED list (only boards that
answered HTTP 200 with at least one job when probed). Re-probe with:
    venv\\Scripts\\python.exe -m app.company_boards probe
which tries every entry in CANDIDATES below and rewrites the JSON.

How it runs (never blocks a search):
  - A daemon thread (started once, by the FastAPI startup hook or lazily by the
    first search) fetches every verified board every 3 hours, ≤ 6 at a time.
  - Each job is normalised + tagged with jobs._job(...) (company_direct=True,
    source "Company careers · <Provider>"), and kept in an in-memory index.
    Full descriptions are stored zlib-compressed and only unpacked for the jobs a
    search actually returns (they then go into the normal _JD_STORE).
  - The index is saved to backend/data/company_index.json, so a restart serves
    jobs immediately and refreshes in the background.
  - search_index() is what search_jobs() calls: keyword / location / remote
    filtering over the index, plus one aggregated sources[] entry per provider
    ("warming up — N of M boards indexed" until the first pass finishes).

SmartRecruiters' and Workday's list APIs have no description. We use the title (+
department/function) for tagging, and fetch the full description (one extra call per
posting) only for jobs that land on a returned results page — time-boxed, cached in
the index afterwards. Jobs whose details didn't arrive in time show
has_description=false for that search.

New companies: `python -m app.board_discovery` guesses slugs for a long company list
on every provider, probes them and merges the verified boards into the JSON.
"""
from __future__ import annotations

import base64
import json
import math
import os
import re
import sys
import threading
import time
import zlib
from concurrent.futures import ThreadPoolExecutor, as_completed, wait

import requests

from .job_tags import india_eligibility, parse_location, tag_job
from .jobs import HEADERS, _as_list, _error_text, _has, _job, _salary, _salary_text

APP_DIR = os.path.dirname(os.path.abspath(__file__))
BOARDS_FILE = os.path.join(APP_DIR, "company_boards.json")
DATA_DIR = os.path.join(os.path.dirname(APP_DIR), "data")
INDEX_FILE = os.path.join(DATA_DIR, "company_index.json")

# A small server sets these (see docker-compose.yml) so refreshing 340 boards never
# starves visitors of CPU: once a day, one board at a time, with a rest in between.
REFRESH_EVERY = float(os.environ.get("COMPANY_REFRESH_HOURS") or 3) * 3600
INDEX_WORKERS = int(os.environ.get("COMPANY_INDEX_WORKERS") or 6)
INDEX_PAUSE = float(os.environ.get("COMPANY_INDEX_PAUSE") or 0)   # seconds after each board
WORKERS = 6                     # boards fetched at the same time (politeness cap)
TIMEOUT = (6, 20)               # (connect, read) seconds per board at runtime
PROBE_TIMEOUT = 10              # seconds per board while probing candidates
MAX_PER_BOARD = 300             # jobs kept per board (India-located first, then newest)
DETAIL_BUDGET = 4.0             # seconds a search may spend fetching SmartRecruiters details
DETAIL_TIMEOUT = 5
WD_PAGE = 20                    # Workday's cxs API allows at most 20 per page
WD_MAX_PAGES = 10               # ≤ 200 India postings per Workday tenant per refresh
WD_MIN_GAP = 0.5                # seconds between two requests to one Workday tenant (≤ 2/s)

PROVIDERS = {
    "greenhouse": ("Greenhouse", "https://www.greenhouse.com"),
    "lever": ("Lever", "https://www.lever.co"),
    "ashby": ("Ashby", "https://www.ashbyhq.com"),
    "smartrecruiters": ("SmartRecruiters", "https://www.smartrecruiters.com"),
    "workable": ("Workable", "https://www.workable.com"),
    "recruitee": ("Recruitee", "https://recruitee.com"),
    "workday": ("Workday", "https://www.workday.com"),
}


def source_name(provider: str) -> str:
    return f"Company careers · {PROVIDERS[provider][0]}"


def board_url(provider: str, slug: str) -> str:
    if provider == "workday":
        tenant, wd, site = slug.split("/", 2)
        return f"https://{tenant}.{wd}.myworkdayjobs.com/en-US/{site}"
    return {
        "greenhouse": f"https://job-boards.greenhouse.io/{slug}",
        "lever": f"https://jobs.lever.co/{slug}",
        "ashby": f"https://jobs.ashbyhq.com/{slug}",
        "smartrecruiters": f"https://careers.smartrecruiters.com/{slug}",
        "workable": f"https://apply.workable.com/{slug}",
        "recruitee": f"https://{slug}.recruitee.com",
    }[provider]


def _getj(url: str, timeout, **kw):
    resp = requests.get(url, headers=HEADERS, timeout=timeout, **kw)
    resp.raise_for_status()
    return json.loads(resp.content)


def _mk(provider, slug, name, **kw):
    return _job(source=source_name(provider), source_url=board_url(provider, slug),
                company=name, company_direct=True, **kw)


# --------------------------------------------------------------------------- #
# Provider fetchers: (slug, display name, timeout) → list of jobs (contract shape)
# --------------------------------------------------------------------------- #
def _greenhouse(slug, name, timeout):
    data = _getj(f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs",
                 timeout, params={"content": "true"})
    out = []
    for j in data.get("jobs", []) or []:
        depts = [d.get("name") for d in j.get("departments") or [] if isinstance(d, dict)]
        offices = [o.get("name") for o in j.get("offices") or [] if isinstance(o, dict)]
        loc = (j.get("location") or {}).get("name") or ""
        etype, workplace = [], None
        for m in j.get("metadata") or []:
            if not isinstance(m, dict):
                continue
            key, val = str(m.get("name") or "").lower(), m.get("value")
            if isinstance(val, list):
                val = ", ".join(str(x) for x in val)
            if not val:
                continue
            if re.search(r"employment|job type|time type|contract type", key):
                etype.append(str(val))
            elif re.search(r"workplace|remote|location type|work type", key):
                workplace = str(val)
        out.append(_mk(
            "greenhouse", slug, name, title=j.get("title"), location=loc,
            remote="remote" in loc.lower(), url=j.get("absolute_url"),
            posted=j.get("first_published") or j.get("updated_at"),
            tags=[d for d in depts if d and not re.match(r"^\d+\s", d)] or depts,
            text=j.get("content"), description=j.get("content"),
            hints={"department": depts, "location_extra": offices,
                   "employment_type": etype, "workplace": workplace},
        ))
    return [x for x in out if x]


_LEVER_PERIOD = {"per-hour-wage": "hour", "per-month-salary": "month"}


def _lever(slug, name, timeout):
    data = _getj(f"https://api.lever.co/v0/postings/{slug}", timeout, params={"mode": "json"})
    out = []
    for j in data if isinstance(data, list) else []:
        if not isinstance(j, dict):
            continue
        cat = j.get("categories") or {}
        parts = [j.get("description") or j.get("descriptionPlain") or ""]
        for lst in j.get("lists") or []:
            if isinstance(lst, dict):
                parts.append(f"<h3>{lst.get('text') or ''}</h3><ul>{lst.get('content') or ''}</ul>")
        parts.append(j.get("additional") or j.get("additionalPlain") or "")
        desc = "\n".join(p for p in parts if p)
        sal = j.get("salaryRange") or {}
        wp = j.get("workplaceType") or ""
        out.append(_mk(
            "lever", slug, name, title=j.get("text"), location=cat.get("location"),
            remote=wp == "remote", url=j.get("hostedUrl"), posted=j.get("createdAt"),
            salary=_salary(sal.get("min"), sal.get("max"), sal.get("currency"),
                           _LEVER_PERIOD.get(sal.get("interval"))) if sal else None,
            tags=[cat.get("team"), cat.get("department")], text=j.get("descriptionPlain") or desc,
            description=desc,
            hints={"employment_type": cat.get("commitment"), "workplace": wp,
                   "department": [cat.get("team"), cat.get("department")],
                   "location_extra": _as_list(cat.get("allLocations")) +
                   ([str(j.get("country")).upper()] if j.get("country") else [])},
        ))
    return [x for x in out if x]


def _ashby(slug, name, timeout):
    data = _getj(f"https://api.ashbyhq.com/posting-api/job-board/{slug}", timeout,
                 params={"includeCompensation": "true"})
    out = []
    for j in data.get("jobs", []) or []:
        if j.get("isListed") is False:
            continue
        comp = j.get("compensation") or {}
        sec = [s.get("location") for s in j.get("secondaryLocations") or [] if isinstance(s, dict)]
        addr = ((j.get("address") or {}).get("postalAddress") or {})
        extra = sec + [x for x in (addr.get("addressLocality"), addr.get("addressCountry")) if x]
        out.append(_mk(
            "ashby", slug, name, title=j.get("title"), location=j.get("location"),
            remote=bool(j.get("isRemote")), url=j.get("jobUrl"), posted=j.get("publishedAt"),
            salary=_salary_text(comp.get("scrapeableCompensationSalarySummary")
                                or comp.get("compensationTierSummary")),
            tags=[j.get("department"), j.get("team")],
            text=j.get("descriptionPlain") or j.get("descriptionHtml"),
            description=j.get("descriptionHtml") or j.get("descriptionPlain"),
            hints={"employment_type": j.get("employmentType"), "workplace": j.get("workplaceType"),
                   "department": [j.get("department"), j.get("team")], "location_extra": extra},
        ))
    return [x for x in out if x]


def _sr_job(slug, name, j):
    loc = j.get("location") or {}
    country = str(loc.get("country") or "").upper()
    loc_text = loc.get("fullLocation") or ", ".join(
        x for x in (loc.get("city"), loc.get("region"), country) if x)
    dept = (j.get("department") or {}).get("label")
    func = (j.get("function") or {}).get("label")
    exp = (j.get("experienceLevel") or {}).get("label")
    emp = (j.get("typeOfEmployment") or {}).get("label")
    workplace = "remote" if loc.get("remote") else "hybrid" if loc.get("hybrid") else None
    hints = {"employment_type": emp, "experience": exp, "department": [dept, func],
             "workplace": workplace, "location_extra": [country] if country else []}
    text = " · ".join(x for x in (j.get("name"), dept, func) if x)
    job = _mk("smartrecruiters", slug, name, title=j.get("name"), location=loc_text,
              remote=bool(loc.get("remote")),
              url=f"https://jobs.smartrecruiters.com/{slug}/{j.get('id')}",
              posted=j.get("releasedDate"), tags=[dept, func], text=text, description=text,
              hints=hints)
    if job:
        job["_sr"] = j.get("ref") or \
            f"https://api.smartrecruiters.com/v1/companies/{slug}/postings/{j.get('id')}"
        job["_hints"] = hints
        job["_loc"] = loc_text
    return job


def _smartrecruiters(slug, name, timeout):
    base = f"https://api.smartrecruiters.com/v1/companies/{slug}/postings"
    data = _getj(base, timeout, params={"limit": 100})
    rows = list(data.get("content") or [])
    if (data.get("totalFound") or 0) > len(rows):
        # Big employer: make sure its India openings are in too.
        try:
            rows += _getj(base, timeout, params={"limit": 100, "country": "in"}).get("content") or []
        except Exception:  # noqa: BLE001 - the main page is enough
            pass
    out, seen = [], set()
    for j in rows:
        if not isinstance(j, dict) or j.get("id") in seen:
            continue
        seen.add(j.get("id"))
        job = _sr_job(slug, name, j)
        if job:
            out.append(job)
    return out


def _workable(slug, name, timeout):
    data = _getj(f"https://apply.workable.com/api/v1/widget/accounts/{slug}", timeout,
                 params={"details": "true"})
    out = []
    for j in data.get("jobs", []) or []:
        locs = [", ".join(x for x in (l.get("city"), l.get("region"), l.get("country")) if x)
                for l in j.get("locations") or [] if isinstance(l, dict)]
        loc = ", ".join(x for x in (j.get("city"), j.get("state"), j.get("country")) if x)
        out.append(_mk(
            "workable", slug, name, title=j.get("title"), location=loc,
            remote=bool(j.get("telecommuting")), url=j.get("url") or j.get("shortlink"),
            posted=j.get("published_on") or j.get("created_at"),
            tags=[j.get("department"), j.get("function")], text=j.get("description"),
            description=j.get("description"),
            hints={"employment_type": j.get("employment_type"), "experience": j.get("experience"),
                   "department": [j.get("department"), j.get("function")],
                   "location_extra": locs},
        ))
    return [x for x in out if x]


_RC_EXPERIENCE = {"student": "Internship", "entry_level": "Entry level", "mid_level": "Mid level",
                  "senior_level": "Senior", "manager": "Manager", "executive": "Executive"}


def _recruitee(slug, name, timeout):
    data = _getj(f"https://{slug}.recruitee.com/api/offers/", timeout)
    out = []
    for j in data.get("offers", []) or []:
        if j.get("status") not in (None, "published"):
            continue
        sal = j.get("salary") or {}
        desc = (j.get("description") or "") + (j.get("requirements") or "")
        workplace = "remote" if j.get("remote") else "hybrid" if j.get("hybrid") else \
            "onsite" if j.get("on_site") else None
        out.append(_mk(
            "recruitee", slug, name, title=j.get("title"),
            location=j.get("location") or ", ".join(x for x in (j.get("city"), j.get("country")) if x),
            remote=bool(j.get("remote")), url=j.get("careers_url") or j.get("url"),
            posted=j.get("published_at") or j.get("created_at"),
            salary=_salary(sal.get("min"), sal.get("max"), sal.get("currency"), sal.get("period"))
            if sal.get("min") or sal.get("max") else None,
            tags=[j.get("department")] + list(j.get("tags") or []), text=desc, description=desc,
            hints={"employment_type": j.get("employment_type_code"),
                   "experience": _RC_EXPERIENCE.get(j.get("experience_code") or ""),
                   "department": j.get("department"), "workplace": workplace,
                   "location_extra": [j.get("country_code") or ""]},
        ))
    return [x for x in out if x]


# ---- Workday -------------------------------------------------------------- #
_WD_HEADERS = {**HEADERS, "Content-Type": "application/json"}
_wd_lock = threading.Lock()
_wd_next: dict[str, float] = {}          # tenant host → earliest time of its next request


def _wd_wait(host: str) -> None:
    """≤ 2 requests per second to one Workday tenant (list pages and detail calls)."""
    with _wd_lock:
        now = time.time()
        at = max(now, _wd_next.get(host, 0.0))
        _wd_next[host] = at + WD_MIN_GAP
    if at > now:
        time.sleep(at - now)


def _wd_parts(slug: str) -> tuple[str, str, str, str]:
    tenant, wd, site = slug.split("/", 2)
    host = f"{tenant}.{wd}.myworkdayjobs.com"
    return tenant, wd, site, host


def _wd_post(slug: str, body: dict, timeout) -> dict:
    tenant, _, site, host = _wd_parts(slug)
    _wd_wait(host)
    resp = requests.post(f"https://{host}/wday/cxs/{tenant}/{site}/jobs", headers=_WD_HEADERS,
                         json=body, timeout=timeout)
    resp.raise_for_status()
    return json.loads(resp.content)


def _wd_india_facet(facets) -> tuple[str, list[str]] | None:
    """The site's own India location filter: (facetParameter, [value ids]).
    Prefers a country-level value named exactly "India"; else every location value
    that names India or an Indian city (several ids of one facet = OR)."""
    exact, partial = [], {}

    def walk(items, param):
        for f in items or []:
            if not isinstance(f, dict):
                continue
            p = f.get("facetParameter") or param
            if isinstance(f.get("values"), list):
                walk(f["values"], p)
                continue
            d = str(f.get("descriptor") or "").strip()
            fid = f.get("id")
            if not fid or not d or not re.search(r"(?i)loc|country|region|site|hierarchy", p or ""):
                continue
            if d.lower() in ("india", "ind", "in"):
                exact.append((p, fid))
            elif parse_location(d)[1] == "India":
                partial.setdefault(p, []).append(fid)

    walk(facets, None)
    if exact:
        p = exact[0][0]
        return p, [fid for q, fid in exact if q == p]
    if partial:
        p = max(partial, key=lambda k: len(partial[k]))
        return p, partial[p]
    return None


_WD_POSTED = re.compile(r"(?i)posted\s+(today|yesterday|(\d+)\+?\s+days?\s+ago)")


def _wd_posted(text) -> str | None:
    """'Posted Today' / 'Posted 3 Days Ago' / 'Posted 30+ Days Ago' → 'YYYY-MM-DD'
    ('30+' becomes 30 days ago: at least that old)."""
    from datetime import date, timedelta
    m = _WD_POSTED.search(str(text or ""))
    if not m:
        return None
    w = m.group(1).lower()
    days = 0 if w == "today" else 1 if w == "yesterday" else int(m.group(2))
    return (date.today() - timedelta(days=days)).isoformat()


_WD_MULTI = re.compile(r"(?i)^\s*\d+\s+locations?\s*$")


def _wd_loc(j: dict, india_facet: bool) -> str:
    """The list's locationsText; some tenants (e.g. Accenture) leave it empty — then the
    place in the posting path ("/job/Bengaluru/…"), and with the India facet applied at
    least "India"."""
    loc = str(j.get("locationsText") or "").strip()
    if loc:
        return loc
    m = re.match(r"/job/([^/]+)/", j.get("externalPath") or "")
    seg = m.group(1).replace("-", " ").strip() if m else ""
    if seg and parse_location(seg)[1]:
        return seg
    return "India" if india_facet else ""


def _wd_job(slug, name, j, india_facet: bool):
    tenant, wd, site, host = _wd_parts(slug)
    path = j.get("externalPath") or ""
    loc = _wd_loc(j, india_facet)
    multi = bool(_WD_MULTI.match(loc))
    # The India facet proves an India location even when the list only says "2 Locations".
    extra = ["India"] if india_facet else []
    hints = {"location_extra": extra}
    title = j.get("title")
    job = _mk("workday", slug, name, title=title,
              location=(f"{loc} (incl. India)" if multi and india_facet else loc),
              remote=bool(re.search(r"(?i)\bremote\b", loc)),
              url=f"https://{host}/en-US/{site}{path}" if path else None,
              posted=_wd_posted(j.get("postedOn")), tags=[], text=title, description=title,
              hints=hints)
    if job:
        job["_wd"] = f"https://{host}/wday/cxs/{tenant}/{site}{path}"
        job["_hints"] = hints
        job["_loc"] = job["location"]
    return job


def _workday(slug, name, timeout):
    """India postings of one Workday tenant (≤ WD_MAX_PAGES pages of 20)."""
    body = {"appliedFacets": {}, "limit": WD_PAGE, "offset": 0, "searchText": ""}
    first = _wd_post(slug, body, timeout)
    facet = _wd_india_facet(first.get("facets"))
    if facet:
        body["appliedFacets"] = {facet[0]: facet[1]}
    else:
        body["searchText"] = "India"
    rows, seen, offset, total = [], set(), 0, None
    for _page in range(WD_MAX_PAGES):
        data = _wd_post(slug, {**body, "offset": offset}, timeout)
        posts = data.get("jobPostings") or []
        rows += posts
        offset += WD_PAGE
        if total is None:                # Workday sends the real total on page 1 only
            total = int(data.get("total") or 0)
        if len(posts) < WD_PAGE or offset >= total:
            break
    out = []
    for j in rows:
        if not isinstance(j, dict) or not j.get("externalPath") or j["externalPath"] in seen:
            continue
        seen.add(j["externalPath"])
        loc = _wd_loc(j, bool(facet))
        india_loc = parse_location(loc)[1] == "India" or bool(re.search(r"(?i)\bindia\b", loc))
        remote = bool(re.search(r"(?i)\bremote\b", loc))
        multi = bool(_WD_MULTI.match(loc))
        # Only India / Remote postings; "N Locations" only when the India facet was applied.
        if not (india_loc or remote or (multi and facet)):
            continue
        job = _wd_job(slug, name, j, bool(facet))
        if job:
            out.append(job)
    return out


def _wd_detail(job: dict) -> tuple[str, dict]:
    host = job["_wd"].split("/")[2]
    _wd_wait(host)
    resp = requests.get(job["_wd"], headers=HEADERS, timeout=DETAIL_TIMEOUT)
    resp.raise_for_status()
    info = (json.loads(resp.content).get("jobPostingInfo") or {})
    locs = [info.get("location")] + list(info.get("additionalLocations") or [])
    country = ((info.get("country") or {}).get("descriptor")) or \
        (((info.get("jobRequisitionLocation") or {}).get("country") or {}).get("descriptor"))
    extra = {"loc": ", ".join(x for x in locs if x),
             "hints": {"employment_type": info.get("timeType"),
                       "location_extra": [x for x in locs[1:] if x] + ([country] if country else []),
                       "workplace": info.get("remoteType")},
             "posted": info.get("startDate")}
    return info.get("jobDescription") or "", extra


FETCHERS = {"greenhouse": _greenhouse, "lever": _lever, "ashby": _ashby,
            "smartrecruiters": _smartrecruiters, "workable": _workable, "recruitee": _recruitee,
            "workday": _workday}


def fetch_board(provider: str, slug: str, name: str, timeout=TIMEOUT) -> list[dict]:
    return FETCHERS[provider](slug, name, timeout)


# --------------------------------------------------------------------------- #
# Verified board list
# --------------------------------------------------------------------------- #
def load_boards() -> list[dict]:
    try:
        with open(BOARDS_FILE, encoding="utf-8") as f:
            data = json.load(f)
        return [b for b in data if isinstance(b, dict) and b.get("provider") in PROVIDERS
                and b.get("slug") and b.get("name")]
    except (OSError, ValueError):
        return []


def _key(b: dict) -> str:
    return f"{b['provider']}:{b['slug']}"


# --------------------------------------------------------------------------- #
# In-memory index + background refresher
# --------------------------------------------------------------------------- #
_idx_lock = threading.Lock()
_start_lock = threading.Lock()
_state: dict = {
    "boards": {},          # key → {"ok", "error", "ts", "jobs": [...]}
    "by_id": {},           # job id → indexed job (shared dict)
    "complete": False,     # a full pass (or a saved full pass) is available
    "last_full": 0.0,
    "started": False,
}
_detail_pool = ThreadPoolExecutor(max_workers=WORKERS, thread_name_prefix="jobs-srdetail")


def _hay(j: dict) -> str:
    return " ".join([j["title"], " ".join(j.get("tags") or []), j.get("snippet") or "",
                     j.get("level") or "", j.get("job_type") or "", j.get("field") or "",
                     " ".join(j.get("technologies") or [])]).lower()


def _pack(job: dict) -> dict:
    """Fresh job from a fetcher → index entry (description compressed, private keys)."""
    desc = job.pop("_description", "") or ""
    job["_dz"] = zlib.compress(desc.encode("utf-8"), 6)
    job["_dlen"] = len(desc)
    job["_hay"] = _hay(job)
    return job


def _unpack_desc(job: dict) -> str:
    try:
        return zlib.decompress(job["_dz"]).decode("utf-8") if job.get("_dz") else ""
    except (zlib.error, UnicodeError):
        return ""


def _select(jobs: list[dict]) -> list[dict]:
    """Keep at most MAX_PER_BOARD: India-located first, then newest."""
    if len(jobs) <= MAX_PER_BOARD:
        return jobs
    jobs = sorted(jobs, key=lambda j: j.get("posted") or "", reverse=True)
    jobs.sort(key=lambda j: j.get("country") != "India")     # stable: India first
    return jobs[:MAX_PER_BOARD]


def _set_board(key: str, entry: dict) -> None:
    with _idx_lock:
        old = _state["boards"].get(key)
        if old and not entry["ok"] and old.get("jobs"):
            # Keep the last good jobs when a refresh fails.
            entry = {**entry, "jobs": old["jobs"]}
        if old:
            for j in old.get("jobs") or []:
                _state["by_id"].pop(j["id"], None)
        _state["boards"][key] = entry
        for j in entry.get("jobs") or []:
            _state["by_id"][j["id"]] = j


def _fetch_one(b: dict) -> tuple[str, dict]:
    try:
        jobs = fetch_board(b["provider"], b["slug"], b["name"])
        jobs = [_pack(j) for j in _select(jobs)]
        for j in jobs:
            j["_board"] = _key(b)
        return _key(b), {"ok": True, "error": None, "ts": time.time(), "jobs": jobs}
    except Exception as exc:  # noqa: BLE001 - one bad board never stops the index
        return _key(b), {"ok": False, "error": _error_text(exc), "ts": time.time(), "jobs": []}
    finally:
        if INDEX_PAUSE:
            time.sleep(INDEX_PAUSE)


def refresh_all() -> None:
    boards = load_boards()
    with ThreadPoolExecutor(max_workers=INDEX_WORKERS, thread_name_prefix="jobs-boards") as pool:
        futs = [pool.submit(_fetch_one, b) for b in boards]
        for f in as_completed(futs):
            key, entry = f.result()
            _set_board(key, entry)
    keep = {_key(b) for b in boards}
    with _idx_lock:
        for k in list(_state["boards"]):
            if k not in keep:
                for j in _state["boards"][k].get("jobs") or []:
                    _state["by_id"].pop(j["id"], None)
                del _state["boards"][k]
        _state["complete"] = True
        _state["last_full"] = time.time()
    _save()


def _save() -> None:
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        with _idx_lock:
            boards = {k: {"ok": v["ok"], "error": v["error"], "ts": v["ts"],
                          "jobs": [{**{kk: vv for kk, vv in j.items()
                                       if kk not in ("_dz", "_hay")},
                                    "_dz": base64.b64encode(j.get("_dz") or b"").decode("ascii")}
                                   for j in v.get("jobs") or []]}
                      for k, v in _state["boards"].items()}
            payload = {"version": 1, "saved_at": _state["last_full"], "boards": boards}
        tmp = INDEX_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, separators=(",", ":"))
        os.replace(tmp, INDEX_FILE)
    except Exception:  # noqa: BLE001 - persistence is best effort
        pass


def _load() -> None:
    try:
        with open(INDEX_FILE, encoding="utf-8") as f:
            payload = json.load(f)
    except (OSError, ValueError):
        return
    wanted = {_key(b) for b in load_boards()}
    for key, v in (payload.get("boards") or {}).items():
        if key not in wanted:
            continue
        jobs = []
        for j in v.get("jobs") or []:
            try:
                j["_dz"] = base64.b64decode(j.get("_dz") or "")
            except ValueError:
                j["_dz"] = b""
            j["_hay"] = _hay(j)
            if "india_eligibility" not in j:      # saved before this field existed
                j["india_eligibility"], j["eligibility_note"] = india_eligibility(
                    j["title"], j.get("location") or "", j.get("country"),
                    j.get("work_mode"), _unpack_desc(j))
            jobs.append(j)
        _set_board(key, {"ok": bool(v.get("ok")), "error": v.get("error"),
                         "ts": v.get("ts") or 0, "jobs": jobs})
    with _idx_lock:
        if _state["boards"]:
            _state["complete"] = True
            _state["last_full"] = float(payload.get("saved_at") or 0)


def _loop() -> None:
    while True:
        try:
            if time.time() - _state["last_full"] >= REFRESH_EVERY:
                refresh_all()
        except Exception:  # noqa: BLE001 - keep the thread alive
            pass
        time.sleep(60)


def ensure_started() -> None:
    """Start the background indexer once (safe to call on every search)."""
    if _state["started"]:
        return
    with _start_lock:
        if _state["started"]:
            return
        _load()        # saved index → searches have company jobs right away (~1 s)
        threading.Thread(target=_loop, name="company-boards-indexer", daemon=True).start()
        _state["started"] = True


# --------------------------------------------------------------------------- #
# Search over the index (called by jobs.search_jobs)
# --------------------------------------------------------------------------- #
def _kw_ok(hay: str, tokens: list[str]) -> bool:
    """Most query words must appear (all of them for 1–2 words): this index holds
    thousands of jobs, so 'any word' would drown the results in noise."""
    if not tokens:
        return True
    need = len(tokens) if len(tokens) <= 2 else math.ceil(0.6 * len(tokens))
    hits = sum(1 for t in tokens if t in hay and _has(t, hay))
    return hits >= need


def _loc_ok(j: dict, loc: str, qcity, qcountry) -> bool:
    if qcity and j.get("city") == qcity:
        return True
    if qcountry and j.get("country") == qcountry:      # same country (ranked below the city)
        return True
    if loc.lower() in (j.get("location") or "").lower():
        return True
    # Remote roles open to that country (or worldwide) are relevant too.
    return j.get("work_mode") == "Remote" and j.get("country") in (None, qcountry)


def search_index(ctx: dict, qcity: str | None, qcountry: str | None) -> tuple[list, list]:
    ensure_started()
    tokens = ctx.get("tokens") or []
    loc = (ctx.get("location") or "").strip()
    remote = ctx.get("remote")
    boards = load_boards()
    with _idx_lock:
        entries = {k: _state["boards"].get(k) for k in (_key(b) for b in boards)}
        complete = _state["complete"]

    jobs: list[dict] = []
    per_provider: dict[str, dict] = {}
    for b in boards:
        p = b["provider"]
        stat = per_provider.setdefault(p, {"total": 0, "indexed": 0, "failed": 0, "count": 0})
        stat["total"] += 1
        e = entries.get(_key(b))
        if e is None:
            continue
        stat["indexed"] += 1
        if not e["ok"] and not e.get("jobs"):
            stat["failed"] += 1
        for j in e.get("jobs") or []:
            if remote is True and not (j.get("remote") or j.get("work_mode") == "Remote"):
                continue
            if loc and remote is not True and not _loc_ok(j, loc, qcity, qcountry):
                continue
            if not _kw_ok(j["_hay"], tokens):
                continue
            pub = {k: v for k, v in j.items() if not k.startswith("_")}
            pub["_dlen"] = j.get("_dlen", 0)
            pub["_seen"] = e.get("ts")
            jobs.append(pub)
            stat["count"] += 1

    sources = []
    for p, stat in per_provider.items():
        name, site = PROVIDERS[p]
        src = {"name": source_name(p), "url": site, "ok": True, "count": stat["count"],
               "error": None}
        if not complete and stat["indexed"] < stat["total"]:
            src["error"] = f"warming up — {stat['indexed']} of {stat['total']} boards indexed"
        elif stat["indexed"] and stat["failed"] == stat["indexed"]:
            src.update(ok=False, error=f"all {stat['failed']} boards unreachable")
        sources.append(src)
    return jobs, sources


def board_of(job_id: str) -> dict | None:
    """The verified board a company-direct job id belongs to (None if not in the index)."""
    with _idx_lock:
        ix = _state["by_id"].get(job_id)
        if ix is None:
            return None
        key = ix.get("_board")
        if not key:
            key = next((k for k, e in _state["boards"].items()
                        if any(j is ix for j in e.get("jobs") or [])), None)
    if not key:
        return None
    return next((b for b in load_boards() if _key(b) == key), None)


def _sr_detail(job: dict) -> str:
    data = _getj(job["_sr"], DETAIL_TIMEOUT)
    secs = ((data.get("jobAd") or {}).get("sections") or {})
    parts = []
    for k in ("jobDescription", "qualifications", "additionalInformation", "companyDescription"):
        s = secs.get(k) or {}
        if s.get("text"):
            parts.append(f"<h3>{s.get('title') or ''}</h3>{s['text']}")
    return "\n".join(parts)


def _detail(ix: dict) -> tuple[str, dict]:
    """Full description (+ Workday's exact location/date) for a lazily-detailed job."""
    if ix.get("_wd"):
        return _wd_detail(ix)
    return _sr_detail(ix), {}


def _apply_detail(ix: dict, html_desc: str, extra: dict | None = None) -> None:
    from .jobs import _date, _full_text
    full = _full_text(html_desc)
    if not full:
        return
    extra = extra or {}
    hints = ix.get("_hints") or {}
    if extra.get("hints"):
        hints = {**hints, **{k: v for k, v in extra["hints"].items() if v}}
        hints["location_extra"] = list(dict.fromkeys(
            list((ix.get("_hints") or {}).get("location_extra") or [])
            + list(extra["hints"].get("location_extra") or [])))
    loc = extra.get("loc") or ix.get("_loc") or ix["location"]
    if extra.get("loc") and re.match(r"(?i)^\s*(\d+\s+locations?\b|india\s*$)", ix["location"]):
        ix["location"] = extra["loc"][:120]          # "2 Locations" / "India" → the real places
    if extra.get("posted") and _date(extra["posted"]):
        ix["posted"] = _date(extra["posted"])
    attrs = tag_job(title=ix["title"], location=loc,
                    remote=ix["remote"], tags=ix.get("tags") or [], description=full,
                    hints=hints, company_direct=True)
    ix.update(attrs)
    ix["_dz"] = zlib.compress(full.encode("utf-8"), 6)
    ix["_dlen"] = len(full)
    ix["_srdone"] = True
    ix["_hay"] = _hay(ix)


def _is_lazy(ix: dict | None) -> bool:
    return bool(ix and (ix.get("_sr") or ix.get("_wd")) and not ix.get("_srdone"))


def load_description(job_id: str) -> str:
    """Full description of one company job, fetched now if it hasn't been yet."""
    with _idx_lock:
        ix = _state["by_id"].get(job_id)
    if not ix:
        return ""
    if _is_lazy(ix):
        try:
            _apply_detail(ix, *_detail(ix))
        except Exception:  # noqa: BLE001 - the caller still has the short text
            pass
    return _unpack_desc(ix)


def page_descriptions(page_jobs: list[dict], fetch: int = 24) -> dict[str, str]:
    """id → full description for the company-board jobs on a results page.
    The first `fetch` SmartRecruiters / Workday postings without one get it now (≤
    DETAIL_BUDGET s; Workday calls also respect the ≤ 2 req/s per tenant limit). The rest
    are marked "_lazy": load_description() gets theirs when someone opens the job."""
    with _idx_lock:
        idx = {j["id"]: _state["by_id"].get(j["id"]) for j in page_jobs}
    todo = [ix for ix in idx.values() if _is_lazy(ix)][:fetch]
    if todo:
        futs = {_detail_pool.submit(_detail, ix): ix for ix in todo}
        done, _ = wait(futs, timeout=DETAIL_BUDGET)
        for f in done:
            try:
                _apply_detail(futs[f], *f.result())
            except Exception:  # noqa: BLE001 - keep the short text
                futs[f]["_srdone"] = True
    out = {}
    for j in page_jobs:
        ix = idx.get(j["id"])
        if not ix:
            continue
        out[j["id"]] = _unpack_desc(ix)
        j["_lazy"] = _is_lazy(ix)
        if ix.get("_srdone"):               # refreshed tags for the page copy
            for k in ("technologies", "level", "job_type", "field", "work_mode", "city",
                      "country", "location", "posted", "india_eligibility",
                      "eligibility_note"):
                j[k] = ix.get(k)
    return out


# --------------------------------------------------------------------------- #
# Probing candidates → company_boards.json
# --------------------------------------------------------------------------- #
# "provider slug | Display name". Global tech companies + companies hiring in India.
CANDIDATES = """
greenhouse stripe | Stripe
greenhouse airbnb | Airbnb
greenhouse dropbox | Dropbox
greenhouse figma | Figma
greenhouse discord | Discord
greenhouse reddit | Reddit
greenhouse robinhood | Robinhood
greenhouse coinbase | Coinbase
greenhouse databricks | Databricks
greenhouse cloudflare | Cloudflare
greenhouse gitlab | GitLab
greenhouse twilio | Twilio
greenhouse okta | Okta
greenhouse mongodb | MongoDB
greenhouse elastic | Elastic
greenhouse datadog | Datadog
greenhouse newrelic | New Relic
greenhouse pagerduty | PagerDuty
greenhouse squarespace | Squarespace
greenhouse airtable | Airtable
greenhouse asana | Asana
greenhouse gusto | Gusto
greenhouse brex | Brex
greenhouse chime | Chime
greenhouse affirm | Affirm
greenhouse instacart | Instacart
greenhouse lyft | Lyft
greenhouse doordashusa | DoorDash
greenhouse pinterest | Pinterest
greenhouse roblox | Roblox
greenhouse samsara | Samsara
greenhouse toast | Toast
greenhouse zscaler | Zscaler
greenhouse anthropic | Anthropic
greenhouse scaleai | Scale AI
greenhouse cockroachlabs | Cockroach Labs
greenhouse grafanalabs | Grafana Labs
greenhouse postman | Postman
greenhouse browserstack | BrowserStack
greenhouse phonepe | PhonePe
greenhouse groww | Groww
greenhouse razorpaysoftwareprivatelimited | Razorpay
greenhouse meesho | Meesho
greenhouse sharechat | ShareChat
greenhouse inmobi | InMobi
greenhouse unacademy | Unacademy
greenhouse upgrad | upGrad
greenhouse zeta | Zeta
greenhouse khatabook | Khatabook
greenhouse dreamsports | Dream Sports
greenhouse cars24 | Cars24
greenhouse urbancompany | Urban Company
greenhouse nykaa | Nykaa
greenhouse lenskart | Lenskart
greenhouse policybazaar | Policybazaar
greenhouse paytm | Paytm
greenhouse zepto | Zepto
greenhouse swiggy | Swiggy
greenhouse physicswallah | Physics Wallah
greenhouse practo | Practo
greenhouse delhivery | Delhivery
greenhouse chargebee | Chargebee
greenhouse darwinbox | Darwinbox
greenhouse leadsquared | LeadSquared
greenhouse clevertap | CleverTap
greenhouse moengage | MoEngage
greenhouse hasura | Hasura
greenhouse setu | Setu
greenhouse smallcase | smallcase
greenhouse upstox | Upstox
greenhouse coindcx | CoinDCX
greenhouse coinswitch | CoinSwitch
greenhouse mobikwik | MobiKwik
greenhouse pinelabs | Pine Labs
greenhouse cashfree | Cashfree Payments
greenhouse payu | PayU
greenhouse thoughtspot | ThoughtSpot
greenhouse rubrik | Rubrik
greenhouse cohesity | Cohesity
greenhouse druva | Druva
greenhouse innovaccer | Innovaccer
greenhouse hackerrank | HackerRank
greenhouse agoda | Agoda
greenhouse grab | Grab
greenhouse wise | Wise
greenhouse canva | Canva
greenhouse intercom | Intercom
greenhouse hubspot | HubSpot
greenhouse confluent | Confluent
greenhouse hashicorp | HashiCorp
greenhouse vercel | Vercel
greenhouse netlify | Netlify
greenhouse fivetran | Fivetran
greenhouse dbtlabsinc | dbt Labs
greenhouse amplitude | Amplitude
greenhouse mixpanel | Mixpanel
greenhouse braze | Braze
greenhouse contentful | Contentful
greenhouse sentry | Sentry
greenhouse launchdarkly | LaunchDarkly
greenhouse circleci | CircleCI
greenhouse harness | Harness
greenhouse sprinklr | Sprinklr
greenhouse uniphore | Uniphore
greenhouse observeai | Observe.AI
greenhouse yellowai | Yellow.ai
greenhouse gupshup | Gupshup
greenhouse exotel | Exotel
greenhouse hevodata | Hevo Data
greenhouse sigmoid | Sigmoid
greenhouse mindtickle | Mindtickle
greenhouse whatfix | Whatfix
greenhouse highradius | HighRadius
greenhouse icertis | Icertis
greenhouse tekion | Tekion
greenhouse monzo | Monzo
greenhouse checkoutcom | Checkout.com
greenhouse n26 | N26
greenhouse lattice | Lattice
greenhouse remotecom | Remote
greenhouse andela | Andela
greenhouse thoughtworks | Thoughtworks
greenhouse sumologic | Sumo Logic
greenhouse purestorage | Pure Storage
greenhouse couchbase | Couchbase
greenhouse neo4j | Neo4j
greenhouse yugabyte | Yugabyte
greenhouse singlestore | SingleStore
greenhouse clickhouse | ClickHouse
greenhouse starburst | Starburst
greenhouse duolingo | Duolingo
greenhouse canonical | Canonical
greenhouse gojek | Gojek
greenhouse carousell | Carousell
greenhouse nium | Nium
greenhouse airwallex | Airwallex
greenhouse snyk | Snyk
greenhouse appian | Appian
greenhouse nutanix | Nutanix
greenhouse mozilla | Mozilla
greenhouse wikimedia | Wikimedia Foundation
greenhouse epicgames | Epic Games
greenhouse riotgames | Riot Games
greenhouse twitch | Twitch
greenhouse spacex | SpaceX
greenhouse waymo | Waymo
greenhouse nuro | Nuro
greenhouse oyorooms | OYO
greenhouse acko | Acko
greenhouse slice | Slice
greenhouse fampay | FamPay
greenhouse jupiter | Jupiter
greenhouse spinny | Spinny
greenhouse ixigo | ixigo
greenhouse nobroker | NoBroker
greenhouse games24x7 | Games24x7
greenhouse mpl | Mobile Premier League
greenhouse rapido | Rapido
greenhouse licious | Licious
greenhouse zoomcar | Zoomcar
greenhouse turing | Turing
greenhouse toptal | Toptal
greenhouse gameskraft | Gameskraft
greenhouse simpl | Simpl
greenhouse perfios | Perfios
greenhouse m2p | M2P Fintech
lever netflix | Netflix
lever spotify | Spotify
lever palantir | Palantir
lever cred | CRED
lever meesho | Meesho
lever dream11 | Dream11
lever paytm | Paytm
lever jar-app | Jar
lever sliceit | slice
lever groww | Groww
lever razorpay | Razorpay
lever zomato | Zomato
lever udaan | udaan
lever unacademy | Unacademy
lever navi | Navi
lever licious | Licious
lever mindtickle | Mindtickle
lever whatfix | Whatfix
lever fampay | FamPay
lever juspay | Juspay
lever zeta | Zeta
lever rapido | Rapido
lever swiggy | Swiggy
lever sharechat | ShareChat
lever dunzo | Dunzo
lever bharatpe | BharatPe
lever acko | Acko
lever zetwerk | Zetwerk
lever infra-market | Infra.Market
lever ofbusiness | OfBusiness
lever moglix | Moglix
lever spinny | Spinny
lever cars24 | Cars24
lever oyo | OYO
lever ixigo | ixigo
lever nobroker | NoBroker
lever upgrad | upGrad
lever eruditus | Eruditus
lever simplilearn | Simplilearn
lever scaler | Scaler
lever classplus | Classplus
lever testbook | Testbook
lever vedantu | Vedantu
lever plum | Plum
lever kukufm | Kuku FM
lever pocketfm | Pocket FM
lever glance | Glance
lever inmobi | InMobi
lever dailyhunt | Dailyhunt
lever mpl | Mobile Premier League
lever games24x7 | Games24x7
lever winzo | WinZO
lever outreach | Outreach
lever attentive | Attentive
lever zoox | Zoox
lever eventbrite | Eventbrite
lever mistral | Mistral AI
lever wealthsimple | Wealthsimple
lever atlan | Atlan
lever chargebee | Chargebee
lever postman | Postman
lever hasura | Hasura
lever sprinklr | Sprinklr
lever freshworks | Freshworks
lever highradius | HighRadius
lever leadsquared | LeadSquared
lever smallcase | smallcase
lever uptimerobot | UptimeRobot
lever coindcx | CoinDCX
lever jupiter-money | Jupiter
lever khatabook | Khatabook
lever ultrahuman | Ultrahuman
lever zepto | Zepto
ashby openai | OpenAI
ashby notion | Notion
ashby linear | Linear
ashby ramp | Ramp
ashby deel | Deel
ashby posthog | PostHog
ashby replit | Replit
ashby perplexity | Perplexity
ashby cursor | Cursor
ashby supabase | Supabase
ashby elevenlabs | ElevenLabs
ashby cohere | Cohere
ashby mercor | Mercor
ashby sarvam | Sarvam AI
ashby atlan | Atlan
ashby vanta | Vanta
ashby retool | Retool
ashby airbyte | Airbyte
ashby modal | Modal
ashby runway | Runway
ashby pinecone | Pinecone
ashby weaviate | Weaviate
ashby langchain | LangChain
ashby harvey | Harvey
ashby rippling | Rippling
ashby lovable | Lovable
ashby n8n | n8n
ashby claylabs | Clay
ashby hightouch | Hightouch
ashby temporal | Temporal
ashby sourcegraph | Sourcegraph
ashby raycast | Raycast
ashby warp | Warp
ashby zapier | Zapier
ashby buffer | Buffer
ashby gitbook | GitBook
ashby 1password | 1Password
ashby tailscale | Tailscale
ashby render | Render
ashby railway | Railway
ashby neon | Neon
ashby planetscale | PlanetScale
ashby prisma | Prisma
ashby multiverse | Multiverse
ashby groq | Groq
ashby together | Together AI
ashby fireworks-ai | Fireworks AI
ashby anyscale | Anyscale
ashby baseten | Baseten
ashby composio | Composio
ashby rocketlane | Rocketlane
ashby spotdraft | SpotDraft
ashby sprinto | Sprinto
ashby truefoundry | TrueFoundry
ashby zepto | Zepto
ashby cred | CRED
ashby juspay | Juspay
ashby uniphore | Uniphore
ashby hyperverge | HyperVerge
ashby plum | Plum
ashby jar | Jar
ashby snowflake | Snowflake
ashby confluent | Confluent
ashby kong | Kong
ashby docker | Docker
ashby dbt-labs | dbt Labs
ashby browserbase | Browserbase
ashby vapi | Vapi
smartrecruiters BoschGroup | Bosch Group
smartrecruiters Visa | Visa
smartrecruiters ServiceNow | ServiceNow
smartrecruiters Ubisoft2 | Ubisoft
smartrecruiters IKEA | IKEA
smartrecruiters Sodexo | Sodexo
smartrecruiters Experian | Experian
smartrecruiters WesternDigital | Western Digital
smartrecruiters Freshworks | Freshworks
smartrecruiters Capgemini | Capgemini
smartrecruiters NTTDATA | NTT DATA
smartrecruiters Continental | Continental
smartrecruiters Philips | Philips
smartrecruiters Wipro | Wipro
smartrecruiters Infosys | Infosys
smartrecruiters TechMahindra | Tech Mahindra
smartrecruiters Mphasis | Mphasis
smartrecruiters Hexaware | Hexaware
smartrecruiters SchneiderElectric | Schneider Electric
smartrecruiters Equinox | Equinox
smartrecruiters McDonaldsCorporation | McDonald's
smartrecruiters AveryDennison | Avery Dennison
smartrecruiters DeliveryHero | Delivery Hero
smartrecruiters Bolt | Bolt
smartrecruiters Allianz | Allianz
smartrecruiters PublicisGroupe | Publicis Groupe
smartrecruiters Sutherland | Sutherland
smartrecruiters Teleperformance | Teleperformance
smartrecruiters Concentrix | Concentrix
smartrecruiters Genpact | Genpact
smartrecruiters EXLService | EXL
smartrecruiters WNS | WNS
smartrecruiters UST | UST
smartrecruiters Nagarro | Nagarro
smartrecruiters Globant | Globant
smartrecruiters Endava | Endava
smartrecruiters LTIMindtree | LTIMindtree
smartrecruiters Square | Square
smartrecruiters Skechers | Skechers
smartrecruiters Atos | Atos
workable huggingface | Hugging Face
workable turing | Turing
workable toptal | Toptal
workable airmeet | Airmeet
workable hackerearth | HackerEarth
workable testsigma | Testsigma
workable springworks | Springworks
workable bolt | Bolt
workable typeform | Typeform
workable taxfix | Taxfix
workable skyscanner | Skyscanner
workable kraken | Kraken
workable miro | Miro
workable remote | Remote
workable instahyre | Instahyre
workable betterplace | BetterPlace
workable chargebee | Chargebee
recruitee bunq | bunq
recruitee mollie | Mollie
recruitee bitvavo | Bitvavo
recruitee picnic | Picnic
recruitee bird | Bird
recruitee framer | Framer
recruitee hotjar | Hotjar
recruitee mambu | Mambu
recruitee channable | Channable
recruitee sendcloud | Sendcloud
recruitee productboard | Productboard
"""


def candidates() -> list[dict]:
    out = []
    for line in CANDIDATES.strip().splitlines():
        if "|" not in line:
            continue
        left, name = line.split("|", 1)
        provider, slug = left.split()
        out.append({"provider": provider, "slug": slug, "name": name.strip()})
    return out


def probe(cands: list[dict] | None = None, save: bool = True) -> dict:
    """Try every candidate (≤ 6 at a time, 10 s timeout); keep HTTP 200 with ≥ 1 job.
    Default candidates = CANDIDATES below + every board already in company_boards.json
    (so boards found by app.board_discovery survive a re-probe)."""
    if cands is None:
        cands, have = [], set()
        for c in candidates() + load_boards():
            k = (c["provider"], c["slug"].lower())
            if k not in have:
                have.add(k)
                cands.append({"provider": c["provider"], "slug": c["slug"], "name": c["name"]})
    results = []

    def one(c):
        t = time.time()
        try:
            jobs = fetch_board(c["provider"], c["slug"], c["name"], PROBE_TIMEOUT)
            india = sum(1 for j in jobs if j.get("country") == "India")
            return {**c, "ok": bool(jobs), "jobs": len(jobs), "india": india,
                    "error": None if jobs else "0 jobs", "secs": round(time.time() - t, 1)}
        except Exception as exc:  # noqa: BLE001
            return {**c, "ok": False, "jobs": 0, "india": 0, "error": _error_text(exc),
                    "secs": round(time.time() - t, 1)}

    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        for r in pool.map(one, cands):
            results.append(r)

    verified = sorted(({"provider": r["provider"], "slug": r["slug"], "name": r["name"]}
                       for r in results if r["ok"]),
                      key=lambda b: (b["provider"], b["name"].lower(), b["slug"]))
    # One board per company per provider is enough; drop exact duplicates.
    seen, uniq = set(), []
    for b in verified:
        k = (b["provider"], b["slug"].lower())
        if k not in seen:
            seen.add(k)
            uniq.append(b)
    if save:
        with open(BOARDS_FILE, "w", encoding="utf-8") as f:
            json.dump(uniq, f, indent=1, ensure_ascii=False)
            f.write("\n")
    return {"results": results, "verified": uniq}


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "probe":
        t0 = time.time()
        rep = probe()
        res = rep["results"]
        by_p: dict[str, list] = {}
        for r in res:
            by_p.setdefault(r["provider"], []).append(r)
        print(f"Tried {len(res)} candidates in {time.time() - t0:.0f}s; "
              f"verified {len(rep['verified'])} boards.")
        for p, rs in by_p.items():
            ok = [r for r in rs if r["ok"]]
            print(f"  {p:16} tried {len(rs):3}  verified {len(ok):3}  "
                  f"jobs {sum(r['jobs'] for r in ok):6}  India-located jobs "
                  f"{sum(r['india'] for r in ok):5}  boards with India jobs "
                  f"{sum(1 for r in ok if r['india']):3}")
        ok = [r for r in res if r["ok"]]
        print(f"TOTAL jobs {sum(r['jobs'] for r in ok)}; India-located jobs "
              f"{sum(r['india'] for r in ok)}; verified boards with >=1 India job "
              f"{sum(1 for r in ok if r['india'])}")
        errs: dict[str, int] = {}
        for r in res:
            if not r["ok"]:
                errs[r["error"]] = errs.get(r["error"], 0) + 1
        print("Rejected by reason:", errs)
        odd = [f"{r['provider']}:{r['slug']} ({r['error']})" for r in res
               if not r["ok"] and r["error"] not in ("HTTP 404", "0 jobs")]
        if odd:
            print("Other failures:", ", ".join(odd))
    else:
        print("usage: python -m app.company_boards probe")
