"""
Live job search — one query, many free job boards, ranked for YOUR resume.

How a search flows (search_jobs):
  1. Understand the query: the LLM (temperature 0) turns free text such as
     "senior react developer remote in Bangalore" into
     {keywords, location, remote, level}. Any failure → we just use the raw text.
  2. Fetch: every source below is called AT THE SAME TIME (a thread pool), so the
     wait is about as long as the slowest source, not the sum of all of them.
     Each source has its own try/except + 8 s timeout, so one broken board never
     breaks the search — it just shows up in "sources" with ok=false.
  3. Clean: strip HTML, short snippet, date → YYYY-MM-DD, salary → "$90k–$120k",
     keyword filter for boards that don't search server-side, remote filter,
     then de-duplicate the same job posted on several boards.
  4. Rank: keyword relevance (title 3×, tags 2×, snippet 1×) + recency + location.
     If a resume is given, each job is also compared to the resume with LOCAL
     embeddings (free, no API) → a 0–100 "match" that dominates the order.
  5. Cache: the fetched + cleaned jobs are kept in memory for 30 minutes per
     (keywords, location, remote), so repeat searches don't hammer the boards.
     Resume ranking still re-runs on every call.

Sources (all official, free, no key): Remotive, Arbeitnow, Jobicy, RemoteOK,
Himalayas, The Muse, Hacker News "Who is hiring" (Algolia API), Working Nomads,
We Work Remotely (RSS) — plus direct COMPANY career boards (Greenhouse, Lever,
Ashby, SmartRecruiters, Workable, Recruitee) from a background index, see
company_boards.py. Every job is tagged (city, country, work_mode, level, job_type,
field, technologies, company_direct) by job_tags.py — deterministic, no AI.
Optional, only when free keys are in backend/.env: Adzuna, Jooble, and JSearch
("Google Jobs": LinkedIn / Naukri / Indeed / Glassdoor / company-site postings through a
licensed API, strict monthly quota — see jsearch.py). Every job carries "publisher"
(the site that really lists it, aggregators only, else null) and "apply_options"
([{publisher, url}], JSearch / merged duplicates, else []).
Keys are read from the environment and are NEVER logged or put in error text.

search_jobs() never raises: the API always answers 200 with whatever it found.

Full job descriptions + AI summary (summarize_job):
  Every source's richest description field is cleaned to plain text (line breaks
  kept) and remembered in _JD_STORE by job id for 12 hours, so the UI can later
  ask POST /jobs/summarize for that id. The summary is ONE low-temperature LLM
  call that may only use facts from the description (cached 12 h per id). The
  resume "fit" is deterministic: must-have + tech-stack terms found / not found
  in the resume text — no AI, so the same inputs always give the same score.
"""
from __future__ import annotations

import contextvars
import hashlib
import html
import json
import os
import re
import threading
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from datetime import datetime, timezone

import requests

from . import jsearch
from .careerjet import ENV_ANY as _CAREERJET_ENV, careerjet as _careerjet
from .job_tags import _scan_techs, parse_location, tag_job, tech_canonical, tech_fit_aliases
from .llm import ask_llm

# --------------------------------------------------------------------------- #
# Settings
# --------------------------------------------------------------------------- #
TIMEOUT = 8                      # seconds per HTTP request
STILL_LOADING = "still loading"
DETAIL_JOBS = 24                 # company jobs per search that get full details up front
LLM_TIMEOUT = 12                 # seconds we wait for query understanding
CACHE_TTL = 30 * 60              # 30 minutes
HEADERS = {"User-Agent": "landed-job-search/1.0", "Accept": "application/json"}
SNIPPET_MAX = 220
MAX_TAGS = 6
MAX_EMBED = 200                  # at most this many jobs are embedded per search
JD_MAX = 8000                    # full description kept per job (chars)
JD_TTL = 12 * 3600               # how long a job id stays resolvable / a summary stays cached
JD_STORE_MAX = 4000              # oldest entries are evicted beyond this
JD_MIN_USEFUL = 200              # has_description = stored text is at least this long
JD_LLM_MAX = 6000                # description chars sent to the LLM
SUMMARY_CACHE_MAX = 1000
SUMMARY_TIMEOUT = 45             # seconds we wait for the summary LLM call
RESTRICTED_PENALTY = 8.0         # strong downrank: the posting excludes candidates in India
MAX_LIMIT = 250                  # most jobs one search may return
DIRECT_BOOST = 1.0               # ranking bonus: job straight from the company's own board
CITY_BOOST = 2.0                 # ranking bonus: job city == the city in the query (alias-aware:
                                 # "Bangalore" query ≡ "Bengaluru" job; _score's +2 needs the same spelling)

# No note when the optional keyed boards aren't configured: Adzuna now needs a
# card beyond 25 test calls, and the UI already offers free one-click links to
# LinkedIn / Naukri / Indeed / Google Jobs / Glassdoor / Foundit for every search.
KEYS_NOTE = None

# Words that carry no meaning for matching ("developer" is deliberately kept).
STOP_WORDS = {
    "jobs", "job", "in", "for", "with", "and", "the", "a",
    "years", "year", "experience",
}

# --------------------------------------------------------------------------- #
# Module-level caches (shared by all requests in this server process)
# --------------------------------------------------------------------------- #
_lock = threading.Lock()
_results_cache: dict[tuple, tuple[float, list[dict], list[dict]]] = {}
_parse_cache: dict[tuple, tuple[float, dict]] = {}
_vec_cache: dict[str, object] = {}          # job id → embedding vector
_hn_story: dict = {"id": None, "ts": 0.0}   # latest "Who is hiring" thread
# Long-lived pool for the LLM call so a slow LLM can be abandoned after LLM_TIMEOUT.
_llm_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="jobs-llm")
# Full descriptions by job id → {title, company, location, url, source, text, ts}.
# Insertion order = age (an entry is re-inserted when refreshed), so the first
# key is always the oldest — that makes TTL purge + size eviction cheap.
_JD_STORE: dict[str, dict] = {}
_jd_lock = threading.Lock()
_summary_cache: dict[str, tuple[float, dict]] = {}   # job id → (ts, summary)
_summary_pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="jobs-summary")
_js_pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="jobs-jsearch")


# --------------------------------------------------------------------------- #
# Small text helpers
# --------------------------------------------------------------------------- #
_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")


def _strip_html(text) -> str:
    """HTML → plain text. Unescape twice because some boards double-escape."""
    if not text:
        return ""
    s = html.unescape(str(text))
    s = re.sub(r"(?i)<\s*(br|/p|p|/li|li|/div|/h\d)[^>]*>", " ", s)
    s = _TAG_RE.sub(" ", s)
    s = html.unescape(s)
    return _WS_RE.sub(" ", s).strip()


def _snippet(text: str, limit: int = SNIPPET_MAX) -> str:
    """Cut to ≤ limit chars on a word boundary, with an ellipsis if cut."""
    text = (text or "").strip()
    if len(text) <= limit:
        return text
    cut = text[: limit - 1]
    if " " in cut:
        cut = cut.rsplit(" ", 1)[0]
    return cut.rstrip(" ,.;:-") + "…"


_SCRIPT_RE = re.compile(r"(?is)<\s*(script|style)\b[^>]*>.*?<\s*/\s*\1\s*>")
_LI_RE = re.compile(r"(?i)<\s*li\b[^>]*>")
_BLOCK_RE = re.compile(
    r"(?i)<\s*/?\s*(?:br|p|div|li|ul|ol|h[1-6]|tr|table|section|article|blockquote|pre|hr)\b[^>]*>")
_INLINE_WS_RE = re.compile(r"[ \t\f\v  -​ 　]+")
_BULLETS = ("•", "-", "*", "–", "·")
_MOJIBAKE_RUN_RE = re.compile(r"[\u0080-ÿ]{2,}")


def _fix_mojibake(s: str) -> str:
    """
    Repair UTF-8 that a board decoded as Latin-1 (RemoteOK: '🚀' arrives as 'ð\\x9f\\x9a\\x80').
    Only a run that re-decodes as valid UTF-8 is replaced; real 'é' or '£' stay as they are.
    """
    def fix(m):
        try:
            return m.group(0).encode("latin-1").decode("utf-8")
        except UnicodeError:
            return m.group(0)
    return _MOJIBAKE_RUN_RE.sub(fix, s)


def _full_text(raw, limit: int = JD_MAX) -> str:
    """
    HTML/plain description → readable plain text for the "full description" view.
    Unlike _strip_html it KEEPS structure: paragraphs/headings/<br> become "\\n",
    list items become "• " bullets, at most one blank line in a row.
    """
    if not raw:
        return ""
    s = html.unescape(str(raw))          # boards that double-escape: &lt;p&gt; → <p>
    s = _SCRIPT_RE.sub(" ", s)
    s = _LI_RE.sub("\n• ", s)
    s = _BLOCK_RE.sub("\n", s)
    s = _TAG_RE.sub(" ", s)
    s = _fix_mojibake(html.unescape(s))
    s = s.replace("\r\n", "\n").replace("\r", "\n")

    out: list[str] = []
    pending_bullet = False
    for line in s.split("\n"):
        line = _INLINE_WS_RE.sub(" ", line).strip()
        if line in _BULLETS:             # "<li><p>text</p></li>" → bullet on its own line
            pending_bullet = True
            continue
        if not line:
            if out and out[-1] != "":
                out.append("")
            continue
        if pending_bullet:
            if not line.startswith(_BULLETS):
                line = "• " + line
            pending_bullet = False
        out.append(line)
    text = "\n".join(out).strip()
    if len(text) > limit:
        cut = text[: limit - 1]
        if " " in cut[-200:]:
            cut = cut.rsplit(" ", 1)[0]
        text = cut.rstrip(" ,.;:-\n") + "…"
    return text


def _tokens(keywords: str) -> list[str]:
    """Significant lowercase tokens from the keywords (len ≥ 2, no stop-words)."""
    out = []
    for t in re.split(r"[^\w+#.]+", (keywords or "").lower()):
        t = t.strip(".")
        if len(t) >= 2 and t not in STOP_WORDS and t not in out:
            out.append(t)
    return out


def _has(token: str, text: str) -> bool:
    """Whole-word-ish match, so 'go' doesn't match 'google' and 'c++' works."""
    return re.search(r"(?<![a-z0-9])" + re.escape(token) + r"(?![a-z0-9])", text) is not None


def _norm_key(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", (s or "").lower())


def _as_list(value) -> list:
    if not value:
        return []
    if isinstance(value, (list, tuple)):
        return list(value)
    return [value]


def _clean_tags(values) -> list[str]:
    out: list[str] = []
    for v in _as_list(values):
        if isinstance(v, dict):
            v = v.get("name") or ""
        v = _strip_html(v).replace("-", " ").strip()
        if v and v.lower() not in (x.lower() for x in out):
            out.append(v[:40])
        if len(out) >= MAX_TAGS:
            break
    return out


def _date(value) -> str | None:
    """Unix seconds / ISO-8601 / 'YYYY-MM-DD …' → 'YYYY-MM-DD' (or None)."""
    if value in (None, "", 0):
        return None
    try:
        if isinstance(value, (int, float)) or (isinstance(value, str) and value.strip().isdigit()):
            n = float(value)
            if n > 1e12:          # milliseconds
                n /= 1000
            return datetime.fromtimestamp(n, tz=timezone.utc).strftime("%Y-%m-%d")
        s = str(value).strip()
        m = re.match(r"(\d{4})-(\d{2})-(\d{2})", s)
        if m:
            return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
        for fmt in ("%a, %d %b %Y %H:%M:%S %z", "%d %b %Y", "%m/%d/%Y"):
            try:
                return datetime.strptime(s, fmt).strftime("%Y-%m-%d")
            except ValueError:
                pass
    except (ValueError, OverflowError, OSError):
        pass
    return None


_SYMBOLS = {"USD": "$", "EUR": "€", "GBP": "£", "INR": "₹", "CAD": "CA$", "AUD": "A$"}


def _money(n: float, currency: str) -> str:
    cur = (currency or "USD").upper()
    sym = _SYMBOLS.get(cur, cur + " ")
    if cur == "INR":
        if n >= 1e5:
            v = n / 1e5
            return f"{sym}{v:.0f}L" if v >= 10 or v == int(v) else f"{sym}{v:.1f}L"
        return f"{sym}{n:,.0f}"
    if n >= 1000:
        v = n / 1000
        return f"{sym}{v:.0f}k" if v == int(v) or v >= 10 else f"{sym}{v:.1f}k"
    return f"{sym}{n:,.0f}"


def _salary(lo, hi, currency: str | None = "USD", period: str | None = None) -> str | None:
    """Numbers → short human string like '$90k–$120k', '₹8L–₹12L' or '$20–$25/hr'."""
    text = _salary_range(lo, hi, currency)
    p = (period or "").lower()
    suffix = "/hr" if p.startswith("hour") else "/mo" if p.startswith("month") else ""
    return text + suffix if text else None


def _salary_range(lo, hi, currency: str | None) -> str | None:
    def num(x):
        try:
            v = float(x)
            return v if v > 0 else None
        except (TypeError, ValueError):
            return None
    lo, hi = num(lo), num(hi)
    cur = currency or "USD"
    if lo and hi and abs(lo - hi) > 0.5:
        return f"{_money(lo, cur)}–{_money(hi, cur)}"
    if lo or hi:
        return _money(lo or hi, cur)
    return None


def _salary_text(s) -> str | None:
    s = _strip_html(s) if s else ""
    return s[:40] if s else None


def _iso_dt(value) -> str | None:
    """Posting time as ISO-8601 UTC — only when the source gives a TIME (a bare date → None)."""
    if value in (None, "", 0):
        return None
    try:
        if isinstance(value, (int, float)) or (isinstance(value, str) and value.strip().isdigit()):
            n = float(value)
            if n > 1e12:
                n /= 1000
            dt = datetime.fromtimestamp(n, tz=timezone.utc)
        else:
            s = str(value).strip()
            if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
                return None
            if re.match(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}", s):
                s = s.replace(" UTC", "+00:00").replace("Z", "+00:00")
                dt = datetime.fromisoformat(s.replace(" ", "T", 1))
            else:
                from email.utils import parsedate_to_datetime
                dt = parsedate_to_datetime(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except (ValueError, TypeError, OverflowError, OSError, IndexError):
        return None


def _iso_ts(ts: float | None) -> str | None:
    if not ts:
        return None
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


MAX_AGE_DAYS = 60                # jobs posted longer ago than this are dropped


def _too_old(job: dict) -> bool:
    try:
        d = datetime.strptime(job.get("posted") or "", "%Y-%m-%d").date()
    except ValueError:
        return False                 # unknown date → keep
    return (datetime.now(timezone.utc).date() - d).days > MAX_AGE_DAYS


FIT_LABELS = ((75, "Strong fit"), (50, "Good fit"), (25, "Partial fit"), (0, "Low fit"))


def job_fit(job: dict, resume_lower: str) -> dict:
    """Deterministic fit: which of the job's technologies (alias-aware) the resume mentions."""
    techs = job.get("technologies") or []
    if not techs or not resume_lower:
        return {"fit_label": None, "matched_skills": [], "missing_skills": [], "fit_pct": None}
    matched = [t for t in techs if _in_resume(t, resume_lower)]
    missing = [t for t in techs if t not in matched]
    pct = int(round(100 * len(matched) / len(techs)))
    n = len(matched)
    # Labels need evidence, not just a ratio: 1 of 1 matched is not a "Strong fit".
    if n >= 3 and pct >= 75 and len(techs) >= 2:
        label = "Strong fit"
    elif n >= 2 and pct >= 50 and len(techs) >= 2:
        label = "Good fit"
    elif n >= 1:
        label = "Partial fit"
    else:
        label = "Low fit"
    return {"fit_label": label, "matched_skills": matched, "missing_skills": missing,
            "fit_pct": pct}


def _job(*, source: str, source_url: str, title, company, location, remote: bool,
         url, salary=None, posted=None, tags=None, text="",
         description=None, hints: dict | None = None,
         company_direct: bool = False, publisher: str | None = None,
         apply_options: list[dict] | None = None) -> dict | None:
    """
    Build one job in the contract shape (None if it has no title or url).
    `text` feeds the short snippet; `description` is the richest description the
    board gives (falls back to `text`) and is kept, cleaned, in the private
    "_description" key — search_jobs moves it to _JD_STORE and strips it from
    the API response.
    `hints` = structured fields the board provides (employment type, experience
    level, department, workplace type…) — they only feed the tags (job_tags.py).
    `publisher` = the site that really lists the job when the source is an aggregator
    (JSearch: "LinkedIn", "Naukri.com"; Jooble: its "source" field); `apply_options` =
    [{publisher, url}] alternative apply links (JSearch). None / [] for other sources.
    """
    title = _strip_html(title)
    url = (url or "").strip() if isinstance(url, str) else ""
    if not title or not url:
        return None
    location = _strip_html(location) or ("Remote" if remote else "Not specified")
    clean_tags = _clean_tags(tags)
    full = _full_text(description if description else text)
    try:
        attrs = tag_job(title=title, location=location, remote=bool(remote), tags=clean_tags,
                        description=full, hints=hints, company_direct=company_direct)
    except Exception:  # noqa: BLE001 - a tagging bug must never drop the job (or the source)
        attrs = {"city": None, "country": None, "work_mode": None, "level": None,
                 "job_type": None, "field": "Other", "technologies": [],
                 "company_direct": bool(company_direct),
                 "india_eligibility": "Unclear", "eligibility_note": None}
    return {
        "id": hashlib.sha1((source + url).encode("utf-8")).hexdigest()[:12],
        "title": title[:160],
        "company": _strip_html(company) or "Unknown company",
        "location": location[:120],
        "remote": bool(remote),
        "salary": salary,
        "posted": _date(posted),
        "posted_at": _iso_dt(posted),
        "url": url,
        "source": source,
        "source_url": source_url,
        "publisher": publisher or None,
        "apply_options": list(apply_options or []),
        "tags": clean_tags,
        "snippet": _snippet(_strip_html(text)),
        "match": None,
        "score": 0.0,
        **attrs,
        "_description": full,
    }


def _keyword_ok(job: dict, tokens: list[str]) -> bool:
    if not tokens:
        return True
    hay = " ".join([job["title"], " ".join(job["tags"]), job["snippet"]]).lower()
    return any(_has(t, hay) for t in tokens)


def _get(url: str, **kw):
    resp = requests.get(url, headers=HEADERS, timeout=TIMEOUT, **kw)
    resp.raise_for_status()
    # Decode from raw bytes: json detects UTF-8 itself. (resp.json() trusts the
    # charset header, which some boards omit → emoji/accents turn into mojibake.)
    return json.loads(resp.content)


# --------------------------------------------------------------------------- #
# Sources. Each takes ctx = {keywords, tokens, location, remote} and returns a
# list of jobs in the contract shape. They may raise; the caller records it.
# --------------------------------------------------------------------------- #
def _remotive(ctx) -> list[dict]:
    data = _get("https://remotive.com/api/remote-jobs",
                params={"search": ctx["keywords"], "limit": 50})
    jobs = []
    for j in data.get("jobs", []) or []:
        jobs.append(_job(
            source="Remotive", source_url="https://remotive.com",
            title=j.get("title"), company=j.get("company_name"),
            location=j.get("candidate_required_location"), remote=True,
            salary=_salary_text(j.get("salary")), posted=j.get("publication_date"),
            url=j.get("url"), tags=j.get("tags"), text=j.get("description"),
            description=j.get("description"),
            hints={"employment_type": j.get("job_type"), "department": j.get("category")},
        ))
    return [j for j in jobs if j]


def _arbeitnow(ctx) -> list[dict]:
    data = _get("https://www.arbeitnow.com/api/job-board-api")
    jobs = []
    for j in data.get("data", []) or []:
        job = _job(
            source="Arbeitnow", source_url="https://www.arbeitnow.com",
            title=j.get("title"), company=j.get("company_name"),
            location=j.get("location"), remote=bool(j.get("remote")),
            posted=j.get("created_at"), url=j.get("url"),
            tags=j.get("tags"), text=j.get("description"),
            description=j.get("description"),
            hints={"employment_type": j.get("job_types")},
        )
        if job and _keyword_ok(job, ctx["tokens"]):
            jobs.append(job)
    return jobs


def _jobicy(ctx) -> list[dict]:
    params = {"count": 50}
    if ctx["tokens"]:
        params["tag"] = ctx["tokens"][0]
    data = _get("https://jobicy.com/api/v2/remote-jobs", params=params)
    # Note: Jobicy currently ignores `tag` and returns its latest jobs, so we
    # keyword-filter here too (a no-op if the tag filter starts working again).
    jobs = []
    for j in data.get("jobs", []) or []:
        lo = j.get("annualSalaryMin", j.get("salaryMin"))
        hi = j.get("annualSalaryMax", j.get("salaryMax"))
        job = _job(
            source="Jobicy", source_url="https://jobicy.com",
            title=j.get("jobTitle"), company=j.get("companyName"),
            location=j.get("jobGeo"), remote=True,
            salary=_salary(lo, hi, j.get("salaryCurrency") or "USD", j.get("salaryPeriod")),
            posted=j.get("pubDate"), url=j.get("url"),
            tags=_as_list(j.get("jobIndustry")), text=j.get("jobExcerpt"),
            description=j.get("jobDescription") or j.get("jobExcerpt"),
            hints={"employment_type": j.get("jobType"), "experience": j.get("jobLevel"),
                   "department": j.get("jobIndustry")},
        )
        if job and _keyword_ok(job, ctx["tokens"]):
            jobs.append(job)
    return jobs


def _remoteok(ctx) -> list[dict]:
    data = _get("https://remoteok.com/api")
    jobs = []
    for j in data if isinstance(data, list) else []:
        if not isinstance(j, dict) or not j.get("position"):
            continue  # the first element is RemoteOK's legal notice
        job = _job(
            source="RemoteOK", source_url="https://remoteok.com",
            title=j.get("position"), company=j.get("company"),
            location=j.get("location"), remote=True,
            salary=_salary(j.get("salary_min"), j.get("salary_max"), "USD"),
            posted=j.get("date") or j.get("epoch"),
            url=j.get("url") or j.get("apply_url"),
            tags=j.get("tags"), text=j.get("description"),
            description=j.get("description"),
        )
        if job and _keyword_ok(job, ctx["tokens"]):
            jobs.append(job)
    return jobs


def _himalayas(ctx) -> list[dict]:
    # Prefer Himalayas' server-side search; fall back to the latest-100 feed.
    try:
        data = _get("https://himalayas.app/jobs/api/search",
                    params={"q": ctx["keywords"], "limit": 50})
        if not data.get("jobs"):
            raise ValueError("empty search")
    except Exception:  # noqa: BLE001
        data = _get("https://himalayas.app/jobs/api", params={"limit": 100})
    jobs = []
    for j in data.get("jobs", []) or []:
        locs = _as_list(j.get("locationRestrictions"))
        job = _job(
            source="Himalayas", source_url="https://himalayas.app",
            title=j.get("title"), company=j.get("companyName"),
            location=", ".join(str(x) for x in locs) or "Anywhere", remote=True,
            salary=_salary(j.get("minSalary"), j.get("maxSalary"), j.get("currency") or "USD",
                           j.get("salaryPeriod")),
            posted=j.get("pubDate"), url=j.get("applicationLink") or j.get("guid"),
            tags=j.get("categories"), text=j.get("excerpt"),
            description=j.get("description") or j.get("excerpt"),
            hints={"employment_type": j.get("employmentType"),
                   "experience": j.get("seniority"), "department": j.get("categories")},
        )
        if job and _keyword_ok(job, ctx["tokens"]):
            jobs.append(job)
    return jobs


def _the_muse(ctx) -> list[dict]:
    data = _get("https://www.themuse.com/api/public/jobs",
                params={"page": 0, "descending": "true"})
    loc = (ctx["location"] or "").lower()
    jobs = []
    for j in data.get("results", []) or []:
        locs = [x.get("name", "") for x in j.get("locations", []) or [] if isinstance(x, dict)]
        loc_text = ", ".join(locs)
        remote = any("remote" in x.lower() or "flexible" in x.lower() for x in locs)
        job = _job(
            source="The Muse", source_url="https://www.themuse.com",
            title=j.get("name"), company=(j.get("company") or {}).get("name"),
            location=loc_text, remote=remote, posted=j.get("publication_date"),
            url=(j.get("refs") or {}).get("landing_page"),
            tags=[c.get("name") for c in (j.get("categories") or []) + (j.get("levels") or [])
                  if isinstance(c, dict)],
            text=j.get("contents"), description=j.get("contents"),
            hints={"experience": [c.get("name") for c in j.get("levels") or []
                                  if isinstance(c, dict)]},
        )
        if not job or not _keyword_ok(job, ctx["tokens"]):
            continue
        if loc and not remote and loc not in loc_text.lower():
            continue
        jobs.append(job)
    return jobs


def _hn_story_id() -> str | None:
    """Newest 'Ask HN: Who is hiring?' thread id (looked up at most every 6 h)."""
    with _lock:
        if _hn_story["id"] and time.time() - _hn_story["ts"] < 6 * 3600:
            return _hn_story["id"]
    data = _get("https://hn.algolia.com/api/v1/search_by_date",
                params={"tags": "story,author_whoishiring", "query": "who is hiring",
                        "hitsPerPage": 5})
    hits = [h for h in data.get("hits", []) or []
            if str(h.get("title", "")).startswith("Ask HN: Who is hiring")]
    if not hits:
        return None
    newest = max(hits, key=lambda h: h.get("created_at_i") or 0)
    with _lock:
        _hn_story.update(id=str(newest.get("objectID")), ts=time.time())
    return _hn_story["id"]


def _hn(ctx) -> list[dict]:
    story = _hn_story_id()
    if not story:
        return []

    def search(q):
        return _get("https://hn.algolia.com/api/v1/search",
                    params={"tags": f"comment,story_{story}", "query": q,
                            "hitsPerPage": 30}).get("hits", []) or []

    hits = search(ctx["keywords"])
    if not hits and len(ctx["tokens"]) > 1:   # Algolia wants every word; relax it
        hits = search(ctx["tokens"][0])

    jobs = []
    for h in hits:
        if str(h.get("parent_id")) != story:
            continue  # replies, not job posts
        raw = html.unescape(h.get("comment_text") or "")
        lines = re.split(r"(?i)<p>|\n", raw, maxsplit=1)
        first = _strip_html(lines[0])
        rest = lines[1] if len(lines) > 1 else ""
        if "|" not in first:
            continue  # not in the "Company | Role | Location" format (often a job seeker)
        parts = [p.strip() for p in first.split("|") if p.strip()]
        company = parts[0]
        others = [p for p in parts[1:] if not re.match(r"(?i)^(https?://|www\.)", p)]
        loc_parts = [p for p in others if re.search(r"(?i)remote|onsite|on-site|hybrid", p)]
        title = " | ".join(p for p in others if p not in loc_parts) or " | ".join(others) or company
        jobs.append(_job(
            source="HN Who's Hiring", source_url="https://news.ycombinator.com",
            title=title[:140], company=company[:80],
            location=" | ".join(loc_parts)[:120],
            remote="remote" in first.lower(),
            posted=h.get("created_at"),
            url="https://news.ycombinator.com/item?id=" + str(h.get("objectID")),
            tags=[], text=rest or first, description=h.get("comment_text"),
        ))
    return [j for j in jobs if j]


def _working_nomads(ctx) -> list[dict]:
    """Working Nomads' public feed (remote jobs, newest first, no server-side search)."""
    data = _get("https://www.workingnomads.com/api/exposed_jobs/")
    jobs = []
    for j in data if isinstance(data, list) else []:
        if not isinstance(j, dict):
            continue
        tags = [t.strip() for t in str(j.get("tags") or "").split(",") if t.strip()]
        job = _job(
            source="Working Nomads", source_url="https://www.workingnomads.com",
            title=j.get("title"), company=j.get("company_name"),
            location=j.get("location"), remote=True, posted=j.get("pub_date"),
            url=j.get("url"), tags=([j.get("category_name")] if j.get("category_name") else [])
            + tags, text=j.get("description"), description=j.get("description"),
            hints={"department": j.get("category_name")},
        )
        if job and _keyword_ok(job, ctx["tokens"]):
            jobs.append(job)
    return jobs


def _we_work_remotely(ctx) -> list[dict]:
    """We Work Remotely RSS: <item><title>Company: Role</title><region>…</region>…"""
    resp = requests.get("https://weworkremotely.com/remote-jobs.rss", timeout=TIMEOUT,
                        headers={"User-Agent": HEADERS["User-Agent"],
                                 "Accept": "application/rss+xml, application/xml"})
    resp.raise_for_status()
    root = ET.fromstring(resp.content)
    jobs = []
    for item in root.iter("item"):
        def val(tag):
            el = item.find(tag)
            return (el.text or "").strip() if el is not None and el.text else ""
        raw_title = val("title")
        company, _, role = raw_title.partition(": ")
        if not role:
            company, role = "", raw_title
        loc_bits = [x for x in (val("region"), val("state"), val("country")) if x]
        skills = [s.strip() for s in val("skills").split(",") if s.strip()]
        job = _job(
            source="We Work Remotely", source_url="https://weworkremotely.com",
            title=role, company=company, location=", ".join(loc_bits) or "Anywhere",
            remote=True, posted=val("pubDate"), url=val("link") or val("guid"),
            tags=([val("category")] if val("category") else []) + skills,
            text=val("description"), description=val("description"),
            hints={"employment_type": val("type"), "department": val("category")},
        )
        if job and _keyword_ok(job, ctx["tokens"]):
            jobs.append(job)
    return jobs


_COUNTRY_HINTS = {    "us": ["usa", "united states", "america", "new york", "san francisco", "seattle",
           "austin", "boston", "chicago", "los angeles", "california", "texas"],
    "gb": ["uk", "united kingdom", "england", "britain", "london", "manchester",
           "edinburgh", "scotland"],
    "ca": ["canada", "toronto", "vancouver", "montreal", "ottawa", "calgary"],
    "au": ["australia", "sydney", "melbourne", "brisbane", "perth"],
    "de": ["germany", "deutschland", "berlin", "munich", "hamburg", "frankfurt", "cologne"],
}
_COUNTRY_CURRENCY = {"in": "INR", "us": "USD", "gb": "GBP", "ca": "CAD", "au": "AUD", "de": "EUR"}


def _adzuna_country(location: str | None) -> str:
    loc = f" {(location or '').lower()} "
    for code, words in _COUNTRY_HINTS.items():
        if any(_has(w, loc) for w in words):
            return code
    return "in"


def _adzuna(ctx) -> list[dict]:
    app_id = os.environ.get("ADZUNA_APP_ID", "").strip()
    app_key = os.environ.get("ADZUNA_APP_KEY", "").strip()
    country = _adzuna_country(ctx["location"])
    params = {"app_id": app_id, "app_key": app_key, "what": ctx["keywords"],
              "results_per_page": 30, "content-type": "application/json"}
    if ctx["location"]:
        params["where"] = ctx["location"]
    data = _get(f"https://api.adzuna.com/v1/api/jobs/{country}/search/1", params=params)
    cur = _COUNTRY_CURRENCY.get(country, "USD")
    jobs = []
    for j in data.get("results", []) or []:
        text = _strip_html(j.get("description"))
        title = j.get("title") or ""
        jobs.append(_job(
            source="Adzuna", source_url="https://www.adzuna.com",
            title=title, company=(j.get("company") or {}).get("display_name"),
            location=(j.get("location") or {}).get("display_name"),
            remote="remote" in (str(title) + " " + text).lower(),
            salary=_salary(j.get("salary_min"), j.get("salary_max"), cur),
            posted=j.get("created"), url=j.get("redirect_url"),
            tags=[(j.get("category") or {}).get("label")] if j.get("category") else [],
            text=text, description=j.get("description"),
        ))
    return [j for j in jobs if j]


JOOBLE_TTL = 2 * 3600
_jooble_cache: dict[tuple, tuple[float, list[dict]]] = {}

# Jooble's "source" is a raw domain ("adsolave.monster.com", "in.linkedin.com").
# Show people the site's real name; unknown domains become e.g. "Highlisted".
_PUBLISHER_NAMES = {
    "linkedin": "LinkedIn", "naukri": "Naukri.com", "indeed": "Indeed", "monster": "foundit (Monster)",
    "foundit": "foundit", "shine": "Shine", "timesjobs": "TimesJobs", "glassdoor": "Glassdoor",
    "internshala": "Internshala", "apna": "apna", "instahyre": "Instahyre", "cutshort": "Cutshort",
    "wellfound": "Wellfound", "hirist": "hirist", "freshersworld": "Freshersworld",
    "myworkdayjobs": "Company site (Workday)", "greenhouse": "Company site (Greenhouse)",
    "lever": "Company site (Lever)", "zoho": "Company site (Zoho Recruit)",
    "smartrecruiters": "Company site (SmartRecruiters)", "ashbyhq": "Company site (Ashby)",
}


def _pretty_publisher(pub) -> str | None:
    s = str(pub or "").strip().lower()
    if not s:
        return None
    if "." not in s:  # already a name, e.g. "LinkedIn"
        return str(pub).strip()[:60]
    host = s.split("//")[-1].split("/")[0]
    for key, name in _PUBLISHER_NAMES.items():
        if key in host:
            return name
    parts = [p for p in host.split(".") if p not in ("www", "in", "jobs", "careers", "com", "co", "org", "net", "io")]
    return (parts[-1].capitalize() if parts else host)[:60]


def _jooble(ctx) -> list[dict]:
    """Jooble REST API (POST, key in the path). Cached 2 h per (keywords, location)."""
    kw = ctx.get("search_keywords") or ctx["keywords"]   # keeps "intern"/"fresher" for Jooble
    ckey = ((kw or "").strip().lower(), (ctx["location"] or "").strip().lower())
    with _lock:
        hit = _jooble_cache.get(ckey)
        if hit and time.time() - hit[0] < JOOBLE_TTL:
            return [dict(j) for j in hit[1]]
    key = os.environ.get("JOOBLE_API_KEY", "").strip()
    # Jooble keys are issued per country and only work on that country's host
    # (an India key gets HTTP 403 on jooble.org but 200 on in.jooble.org).
    host = os.environ.get("JOOBLE_HOST", "in.jooble.org").strip() or "in.jooble.org"
    resp = requests.post(f"https://{host}/api/{key}", headers=HEADERS, timeout=TIMEOUT,
                         json={"keywords": kw, "location": ctx["location"] or "",
                               "page": 1, "ResultOnPage": 50})
    resp.raise_for_status()
    data = json.loads(resp.content)
    jobs = []
    for j in (data.get("jobs") if isinstance(data, dict) else None) or []:
        if not isinstance(j, dict):
            continue
        text = _strip_html(j.get("snippet"))
        pub = j.get("source")
        if not str(j.get("link") or "").startswith(("http://", "https://")):
            continue
        jobs.append(_job(
            source="Jooble", source_url="https://jooble.org",
            title=j.get("title"), company=j.get("company"), location=j.get("location"),
            remote="remote" in (str(j.get("title")) + " " + text + " " +
                                str(j.get("location"))).lower(),
            salary=_salary_text(j.get("salary")), posted=j.get("updated"),
            url=j.get("link"), tags=[j.get("type")] if j.get("type") else [], text=text,
            description=j.get("snippet"),
            hints={"employment_type": j.get("type")},
            publisher=_pretty_publisher(pub),
            apply_options=([{"publisher": _pretty_publisher(pub) or "Jooble", "url": j.get("link")}]
                           if str(j.get("link") or "").startswith(("http://", "https://")) else []),
        ))
    jobs = [j for j in jobs if j]
    with _lock:
        if len(_jooble_cache) > 200:
            _jooble_cache.clear()
        _jooble_cache[ckey] = (time.time(), [dict(j) for j in jobs])
    return jobs


# (name, public url, fetch function, env vars required or None)
SOURCES = [
    ("Remotive", "https://remotive.com", _remotive, None),
    ("Arbeitnow", "https://www.arbeitnow.com", _arbeitnow, None),
    ("Jobicy", "https://jobicy.com", _jobicy, None),
    ("RemoteOK", "https://remoteok.com", _remoteok, None),
    ("Himalayas", "https://himalayas.app", _himalayas, None),
    ("The Muse", "https://www.themuse.com", _the_muse, None),
    ("HN Who's Hiring", "https://news.ycombinator.com", _hn, None),
    ("Working Nomads", "https://www.workingnomads.com", _working_nomads, None),
    ("We Work Remotely", "https://weworkremotely.com", _we_work_remotely, None),
    ("Adzuna", "https://www.adzuna.com", _adzuna, ("ADZUNA_APP_ID", "ADZUNA_APP_KEY")),
    ("Jooble", "https://jooble.org", _jooble, ("JOOBLE_API_KEY",)),
    ("Careerjet", "https://www.careerjet.co.in", _careerjet, (_CAREERJET_ENV,)),
]


def _error_text(exc: Exception) -> str:
    """Short, key-free description of a failure (request URLs may contain keys)."""
    if isinstance(exc, requests.HTTPError) and exc.response is not None:
        return f"HTTP {exc.response.status_code}"
    if isinstance(exc, requests.Timeout):
        return "timeout"
    if isinstance(exc, requests.ConnectionError):
        return "connection error"
    if isinstance(exc, requests.RequestException):
        return "request failed"
    if isinstance(exc, ValueError):
        return "bad response (not JSON)"
    return type(exc).__name__


def _run_source(name, url, fn, env, ctx):
    # "A|B" in env = either variable is enough (Careerjet: v4 key or legacy affid).
    if env and not all(any(os.environ.get(x, "").strip() for x in v.split("|")) for v in env):
        return [], {"name": name, "url": url, "ok": False, "count": 0, "error": "not configured"}
    try:
        jobs = fn(ctx)
        return jobs, {"name": name, "url": url, "ok": True, "count": len(jobs), "error": None}
    except Exception as exc:  # noqa: BLE001 - one bad source must not break the search
        return [], {"name": name, "url": url, "ok": False, "count": 0,
                    "error": _error_text(exc)}


# --------------------------------------------------------------------------- #
# 1. Query understanding
# --------------------------------------------------------------------------- #
_PARSE_SYSTEM = (
    "You convert a job-search query into strict JSON. Reply with ONE JSON object "
    "and nothing else: no prose, no code fences."
)
_PARSE_PROMPT = """Turn this job-search query into JSON with exactly these keys:
- "keywords": the role and skills to search for, short (e.g. "react developer"). Do NOT include location, "remote", or seniority words.
- "location": a city/region/country if the query names one, else null. "Remote" is NOT a location.
- "remote": true if the query asks for remote work, false if it asks for onsite/office only, else null.
- "level": one of "intern", "junior", "mid", "senior", "lead" if the query states a level, else null.

Query: {query}
JSON:"""


def _fallback_parse(query: str) -> dict:
    return {"keywords": query, "location": None, "remote": None, "level": None}


def _clean_parse(raw: str, query: str) -> dict:
    m = re.search(r"\{.*\}", raw or "", re.DOTALL)
    data = json.loads(m.group(0)) if m else None
    if not isinstance(data, dict):
        raise ValueError("no JSON object")
    kw = data.get("keywords")
    kw = kw.strip() if isinstance(kw, str) and kw.strip() else query
    loc = data.get("location")
    loc = loc.strip() if isinstance(loc, str) and loc.strip() else None
    remote = data.get("remote")
    remote = remote if isinstance(remote, bool) else None
    if loc and loc.lower() in ("null", "none", "n/a", "any", "anywhere", "remote", "worldwide"):
        if loc.lower() == "remote":
            remote = True
        loc = None
    level = data.get("level")
    level = level.strip().lower() if isinstance(level, str) and level.strip() and \
        level.strip().lower() not in ("null", "none") else None
    return {"keywords": kw[:120], "location": loc[:80] if loc else None,
            "remote": remote, "level": level}


_FILLER = re.compile(r"\b(jobs?|openings?|vacanc(?:y|ies)|remote|wfh|work from home)\b", re.I)
_TWO_WORD_PLACE = {"new", "san", "los", "abu", "hong", "united", "kuala", "tel", "navi", "south",
                   "north", "saudi", "sri", "greater"}


def _simple_parse(query: str) -> dict | None:
    """Understands short searches ("php developer Chennai", "remote react jobs") without the
    AI. None = not sure, let the AI read it."""
    if len(query.split()) > 6 or re.search(r"[^\w\s+#./&-]|\d", query):
        return None
    text, location = query.strip(), None
    m = re.match(r"(.+?)\s+in\s+(.+)$", text, re.I)
    if m:
        text, location = m.group(1), m.group(2)
        if not any(parse_location(location)):
            return None
    else:
        words = text.split()
        n = 2 if len(words) > 2 and words[-2].lower() in _TWO_WORD_PLACE else 1
        place = " ".join(words[-n:])
        # 2-3 letter words are too ambiguous to be places ("HR", "IT")
        if len(words) > n and len(place) > 3 and any(parse_location(place)):
            text, location = " ".join(words[:-n]), place
    remote = True if re.search(r"\b(remote|wfh|work from home)\b", query, re.I) else None
    text = _FILLER.sub(" ", text)
    for _, pattern in _INTENT_WORDS:       # the level is picked up from the query itself
        text = re.sub(pattern, " ", text, flags=re.I)
    text = " ".join(text.split())
    if len(text) < 2:
        return None
    return {"keywords": text, "location": location, "remote": remote, "level": None}


def parse_query(query: str) -> dict:
    """Simple rules, else LLM → {keywords, location, remote, level}; raw query on ANY failure."""
    simple = _simple_parse(query)
    if simple:
        return simple
    key = (query.strip().lower(),)
    with _lock:
        hit = _parse_cache.get(key)
        if hit and time.time() - hit[0] < CACHE_TTL:
            return dict(hit[1])
    try:
        fut = _llm_pool.submit(ask_llm, _PARSE_PROMPT.format(query=query),
                               _PARSE_SYSTEM, 0)
        parsed = _clean_parse(fut.result(timeout=LLM_TIMEOUT), query)
    except (Exception, FutureTimeout):  # noqa: BLE001 - any failure/timeout → plain search
        return _fallback_parse(query)
    with _lock:
        _parse_cache[key] = (time.time(), parsed)
    return dict(parsed)


# --------------------------------------------------------------------------- #
# 2–3. Fetch + clean (cached)
# --------------------------------------------------------------------------- #
def _fetch_all(ctx, sink: dict | None = None) -> tuple[list[dict], list[dict]]:
    """All free boards. `sink` (source position -> result) fills up as each one answers,
    so a quick search can use whatever is ready."""
    sink = {} if sink is None else sink

    def one(i, source):
        sink[i] = _run_source(*source, ctx)

    with ThreadPoolExecutor(max_workers=len(SOURCES), thread_name_prefix="jobs-src") as pool:
        # copy_context: sources see per-request context (Careerjet's end-user IP/UA).
        futures = [pool.submit(contextvars.copy_context().run, one, i, s)
                   for i, s in enumerate(SOURCES)]
        for f in futures:
            f.result()
    return _combine(sink, ctx)


def _combine(sink: dict, ctx) -> tuple[list[dict], list[dict]]:
    ready = dict(sink)   # snapshot: other sources may still be arriving
    results = [ready.get(i) or ([], {"name": s[0], "url": s[1], "ok": True, "count": 0,
                                     "error": STILL_LOADING})
               for i, s in enumerate(SOURCES)]
    jobs: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for source_jobs, _ in results:
        for j in source_jobs:
            if ctx["remote"] is True and not j["remote"]:
                continue
            k = (_norm_key(j["title"]), _norm_key(j["company"]))
            if k in seen:
                continue
            seen.add(k)
            jobs.append(j)
    return jobs, [meta for _, meta in results]


# Searches for the same thing share one fetch, which carries on in the background after
# a quick search has answered.
_fetch_pool = ThreadPoolExecutor(max_workers=8, thread_name_prefix="jobs-fetch")
_inflight: dict[tuple, tuple] = {}


def _fetch_and_cache(cache_key, ctx, sink):
    try:
        raw_jobs, sources = _fetch_all(ctx, sink)
        ts = time.time()
        if any(s["ok"] for s in sources):  # don't cache a total outage
            with _lock:
                _results_cache[cache_key] = (ts, raw_jobs, sources)
        return ts, raw_jobs, sources
    finally:
        with _lock:
            _inflight.pop(cache_key, None)


def _start_fetch(cache_key, ctx):
    with _lock:
        if cache_key not in _inflight:
            sink: dict = {}
            _inflight[cache_key] = (_fetch_pool.submit(
                contextvars.copy_context().run, _fetch_and_cache, cache_key, ctx, sink), sink)
        return _inflight[cache_key]


# --------------------------------------------------------------------------- #
# 4. Ranking
# --------------------------------------------------------------------------- #
def _score(job: dict, tokens: list[str], location: str | None, remote) -> float:
    title = job["title"].lower()
    tags = " ".join(job["tags"]).lower()
    snip = job["snippet"].lower()
    s = 0.0
    for t in tokens:
        s += 3 * _has(t, title) + 2 * _has(t, tags) + 1 * _has(t, snip)
    if job["posted"]:
        try:
            days = (datetime.now(timezone.utc).date()
                    - datetime.strptime(job["posted"], "%Y-%m-%d").date()).days
            s += 2.0 if days <= 3 else max(0.0, 2.0 * (1 - (days - 3) / 28))
        except ValueError:
            pass
    if location and remote is not True and location.lower() in job["location"].lower():
        s += 2.0
    return round(s, 3)


# Role nouns: in a multi-word role query the job TITLE must contain this word (or its stem).
_ROLE_NOUNS = ("analyst", "engineer", "developer", "designer", "scientist", "manager",
               "architect", "administrator", "consultant", "specialist", "writer", "tester",
               "recruiter", "accountant", "intern", "lead", "executive", "associate",
               "programmer", "researcher", "coordinator", "officer", "teacher", "nurse")


def _role_head(tokens: list[str]):
    if len(tokens) < 2:
        return None
    for t in reversed(tokens):
        if t in _ROLE_NOUNS:
            stem = t[:-2] if len(t) > 6 else t          # analyst → analy(st|tics|sis)
            alts = [re.escape(stem) + r"\w*"]
            # Same job, different word: "Software Developer Intern" / "SDE Intern" are
            # what people mean by "software engineer intern".
            if t in ("engineer", "developer", "programmer"):
                alts += [r"engineer\w*", r"develop\w*", r"programm\w*", "sde", "swe"]
            return re.compile(r"(?i)\b(?:" + "|".join(dict.fromkeys(alts)) + r")\b")
    return None


def _loc_tier(job: dict, qcity, qcountry) -> int:
    elig = job.get("india_eligibility")
    if elig == "Region-restricted":
        return 4
    if qcity and job.get("city") == qcity:
        return 0
    if qcountry and job.get("country") == qcountry:
        return 1
    if job.get("work_mode") == "Remote" and elig == "Open to India":
        return 2
    return 3


def _boost(job: dict, qcity: str | None, location: str | None) -> float:
    """Small extras on top of _score: direct company posting; city match that _score's
    plain-text location bonus missed because of a different spelling (Bangalore/Bengaluru)."""
    b = DIRECT_BOOST if job.get("company_direct") else 0.0
    # A Google-Jobs (JSearch) posting in the query's Indian city ranks alongside a
    # company-direct city match (it usually IS the company's or Naukri's local listing).
    if not b and qcity and job.get("source") == jsearch.NAME and             job.get("city") == qcity and job.get("country") == "India":
        b = DIRECT_BOOST
    if job.get("india_eligibility") == "Region-restricted":
        b -= RESTRICTED_PENALTY
    if qcity and job.get("city") == qcity and \
            not (location and location.lower() in job["location"].lower()):
        b += CITY_BOOST
    return b


def _apply_resume_match(jobs: list[dict], resume_text: str) -> bool:
    """Fill job['match'] (0–100) from local embeddings. False if embeddings fail."""
    try:
        import numpy as np
        from .embeddings import embed, similarity

        rvec = embed([resume_text[:3000]])[0]
        todo = [j for j in jobs if j["id"] not in _vec_cache]
        if todo:
            vecs = embed([f"{j['title']}. {', '.join(j['tags'])}. {j['snippet']}" for j in todo])
            with _lock:
                if len(_vec_cache) > 5000:
                    _vec_cache.clear()
                for j, v in zip(todo, vecs):
                    _vec_cache[j["id"]] = v
        mat = np.stack([_vec_cache[j["id"]] for j in jobs])
        sims = similarity(rvec, mat)
        for j, sim in zip(jobs, sims):
            j["match"] = int(round(min(1.0, max(0.0, (float(sim) - 0.55) / 0.30)) * 100))
        return True
    except Exception:  # noqa: BLE001 - ranking still works without matches
        for j in jobs:
            j["match"] = None
        return False


# --------------------------------------------------------------------------- #
# Public entry point
# --------------------------------------------------------------------------- #
def _empty(query: str, parsed: dict, note: str | None, sources=None) -> dict:
    return {"query": query, "parsed": parsed, "jobs": [], "sources": sources or [],
            "total": 0, "cached": False, "note": note, "fetched_at": None}


def _merge_dupes(jobs: list[dict]) -> list[dict]:
    """
    One record per (title, company, city). JSearch often returns the same posting that a
    company board / another aggregator already gave us. Keep the record with the richest
    description (`_dl` = its length), but merge every apply link into `apply_options`
    and keep company_direct=True if either copy was direct. Order = first occurrence.
    """
    out: list[dict] = []
    where: dict[tuple, int] = {}
    for j in jobs:
        k = (_norm_key(j["title"]), _norm_key(j["company"]), j.get("city"))
        i = where.get(k)
        if i is None:
            where[k] = len(out)
            out.append(j)
            continue
        a = out[i]
        if not (a.get("apply_options") or j.get("apply_options")):
            continue                     # plain re-post on one board: keep the first, as before
        keep, other = (j, a) if (j.get("_dl") or 0) > (a.get("_dl") or 0) else (a, j)
        keep = dict(keep)
        opts = list(keep.get("apply_options") or [])
        if not opts and keep.get("url"):
            opts.append({"publisher": keep.get("publisher") or keep.get("source"),
                         "url": keep["url"]})
        extra = list(other.get("apply_options") or [])
        if other.get("url"):
            extra.insert(0, {"publisher": other.get("publisher") or other.get("source"),
                             "url": other["url"]})
        seen = {o.get("url") for o in opts}
        for o in extra:
            if o.get("url") and o["url"] not in seen and len(opts) < 5:
                seen.add(o["url"])
                opts.append(dict(o))
        keep["apply_options"] = opts
        keep["company_direct"] = bool(a.get("company_direct") or j.get("company_direct"))
        out[i] = keep

    return out


JSEARCH_WAIT = 18          # seconds a full search waits for a cold JSearch call
QUICK_WAIT = 2.5           # seconds a quick search waits for the job boards


# --------------------------------------------------------------------------- #
# Experience intent in the query ("software engineer intern", "fresher data analyst")
# --------------------------------------------------------------------------- #
_INTENT_WORDS = [
    ("Internship", r"\b(intern|interns|internship|internships)\b"),
    ("Trainee", r"\b(trainee|apprentice|apprenticeship|graduate trainee)\b"),
    ("Fresher", r"\b(fresher|freshers|entry[- ]level|new grad|graduate|0[- ]1 years?|no experience)\b"),
    ("Junior", r"\b(junior|jr)\b"),
    ("Senior", r"\b(senior|sr|staff|principal)\b"),
    # Not "manager": in "product manager" it's the role, not a seniority request.
    ("Lead", r"\b(team lead|tech lead|lead(?!\s+gen)|head of|director)\b"),
]
_SENIOR_TITLE = re.compile(r"\b(senior|sr\.?|staff|principal|lead|manager|director|head|vp|"
                           r"architect|iii|iv)\b", re.I)


def _level_intent(llm_level, query: str) -> str | None:
    """Canonical level the user asked for, from the raw query first, then the LLM."""
    q = (query or "").lower()
    for name, pat in _INTENT_WORDS:
        if re.search(pat, q):
            return name
    lv = str(llm_level or "").lower()
    for name, pat in _INTENT_WORDS:
        if lv and re.search(pat, lv):
            return name
    return None


def _with_level_word(keywords: str, intent: str | None) -> str:
    word = {"Internship": "intern", "Trainee": "trainee", "Fresher": "fresher",
            "Junior": "junior", "Senior": "senior", "Lead": "lead"}.get(intent or "")
    if not word or re.search(rf"\b{word}", (keywords or "").lower()):
        return keywords
    return f"{keywords} {word}".strip()


def _fits_intent(job: dict, intent: str) -> bool:
    title = job.get("title") or ""
    level = job.get("level")
    if intent == "Internship":
        return (level in ("Internship", "Trainee") or job.get("job_type") == "Internship"
                # \bintern alone would also match "Internal Tools Engineer"
                or bool(re.search(r"\bintern(s|ship|ships)?\b", title, re.I)))
    if intent in ("Trainee", "Fresher", "Junior"):
        if level in ("Internship", "Trainee", "Fresher", "Junior"):
            return True
        return level is None and not _SENIOR_TITLE.search(title)
    if intent == "Senior":
        return level in ("Senior", "Lead") or bool(_SENIOR_TITLE.search(title))
    if intent == "Lead":
        return level == "Lead" or bool(re.search(r"\b(lead|manager|head|director)\b", title, re.I))
    return True


def search_jobs(query: str, resume_text: str | None = None,
                remote_only: bool = False, limit: int = 40,
                jsearch_mode: str = "live", jsearch_reserve: int = 0,
                quick: bool = False) -> dict:
    """
    Search all job boards for `query`; rank by resume if given. Never raises.
    jsearch_mode / jsearch_reserve control the paid-quota JSearch source (see jsearch.fetch):
    /jobs/search uses "live"; recommendations pass "cache" or a reserve.
    quick=True answers after ~3 s with what is ready; "partial": true in the reply means
    slower sources are still arriving, so the same search again (quick=False) adds them.
    """
    query = (query or "").strip()
    parsed = _fallback_parse(query)
    if remote_only:
        parsed["remote"] = True
    if not query:
        return _empty(query, parsed, "Type a job title or skill to search.")
    try:
        parsed = parse_query(query)
        if remote_only:
            parsed["remote"] = True
        limit = max(1, min(int(limit or 40), MAX_LIMIT))

        intent = _level_intent(parsed.get("level"), query)
        ctx = {"keywords": parsed["keywords"], "tokens": _tokens(parsed["keywords"]),
               "location": parsed["location"], "remote": parsed["remote"],
               "level": parsed.get("level") or (intent or "").lower() or None,
               # Keyed sources (Jooble, JSearch) search full text, so keep the level word:
               # "software engineer intern" must not become plain "software engineer" there.
               "search_keywords": _with_level_word(parsed["keywords"], intent)}
        # JSearch (paid quota, own 12 h disk cache) runs alongside the free boards.
        js_future = _js_pool.submit(jsearch.fetch, ctx, jsearch_mode, jsearch_reserve)
        cache_key = (parsed["keywords"].lower(),
                     (parsed["location"] or "").lower() or None, parsed["remote"], intent)

        cached = False
        with _lock:
            hit = _results_cache.get(cache_key)
            if hit and time.time() - hit[0] < CACHE_TTL:
                raw_jobs, sources, cached = hit[1], hit[2], True
                fetched_ts = hit[0]
        partial = False
        if not cached:
            fetch, sink = _start_fetch(cache_key, ctx)
            try:
                fetched_ts, raw_jobs, sources = fetch.result(timeout=QUICK_WAIT if quick else None)
            except FutureTimeout:
                partial = True
                (raw_jobs, sources), fetched_ts = _combine(sink, ctx), time.time()

        # Remember full descriptions (also on a cache hit, so every id we return
        # stays resolvable by /jobs/summarize for the next 12 hours).
        _remember_jobs(raw_jobs)
        try:
            # Don't make people wait on a slow cold JSearch call: the call keeps running in
            # its thread and caches its result, so the next search (≤12 h) includes it free.
            js_jobs, js_source = js_future.result(timeout=0.3 if quick else JSEARCH_WAIT)
        except (Exception, FutureTimeout):  # noqa: BLE001 - never break the search
            partial = True
            js_jobs, js_source = [], {"name": jsearch.NAME, "url": jsearch.SOURCE_URL,
                                      "ok": True, "count": 0,
                                      "error": STILL_LOADING}
        if ctx["remote"] is True:
            js_jobs = [j for j in js_jobs if j["remote"]]
        _remember_jobs(js_jobs)

        # Direct company career boards: matched against the background index (never
        # waits for it — while it warms up we use whatever boards are indexed so far).
        from . import company_boards   # lazy import: company_boards imports this module
        qcity, qcountry = parse_location(parsed["location"]) if parsed["location"] else (None, None)
        try:
            direct_jobs, direct_sources = company_boards.search_index(ctx, qcity, qcountry)
        except Exception:  # noqa: BLE001 - the aggregator results must still come back
            direct_jobs, direct_sources = [], []
        # The same job on an aggregator and on the company's own board → keep the direct one.
        direct_keys = {(_norm_key(j["title"]), _norm_key(j["company"])) for j in direct_jobs}

        # Work on copies so the cached list is never mutated by ranking.
        jobs = [dict(j) for j in raw_jobs
                if (_norm_key(j["title"]), _norm_key(j["company"])) not in direct_keys]
        for j in jobs:
            j["_dl"] = len(j.pop("_description", "") or "")
            j["has_description"] = j["_dl"] >= JD_MIN_USEFUL
            j["last_seen"] = _iso_ts(fetched_ts)
        for j in direct_jobs:          # already copies; description stays in the index
            j["_dl"] = j.pop("_dlen", 0) or 0
            j["_idx"] = True           # its id resolves in the company index
            j["has_description"] = j["_dl"] >= JD_MIN_USEFUL
            j["last_seen"] = _iso_ts(j.pop("_seen", None)) or _iso_ts(fetched_ts)
        js_seen = _iso_ts(time.time())
        for j in js_jobs:              # fresh copies from jsearch.fetch
            j["_dl"] = len(j.pop("_description", "") or "")
            j["has_description"] = j["_dl"] >= JD_MIN_USEFUL
            j["last_seen"] = js_seen
        jobs += direct_jobs + js_jobs
        for j in jobs:                 # jobs cached/indexed before these fields existed
            j.setdefault("publisher", None)
            j["apply_options"] = list(j.get("apply_options") or [])
        jobs = [j for j in jobs if not _too_old(j)]
        head = _role_head(ctx["tokens"])
        if head:              # "data analyst" must not return "Data Entry medewerker"
            jobs = [j for j in jobs if head.search(j["title"])]
        # The same role re-posted several times on one board, or the same posting from
        # JSearch and a company board → one record with every apply link.
        jobs = _merge_dupes(jobs)
        # "software engineer intern" → only internship/entry jobs, not 127 Senior roles.
        level_note = None
        if intent:
            kept = [j for j in jobs if _fits_intent(j, intent)]
            if kept:
                jobs = kept
            else:
                level_note = (f"No {intent.lower()} roles found for this search right now — "
                              "showing all levels instead.")
        for j in jobs:
            if "india_eligibility" not in j:       # jobs cached/indexed before this field
                j["india_eligibility"], j["eligibility_note"] = "Unclear", None
        for j in jobs:
            j.setdefault("posted_at", None)   # jobs indexed before this field existed
        for j in jobs:
            j["score"] = round(_score(j, ctx["tokens"], parsed["location"], parsed["remote"])
                               + _boost(j, qcity, parsed["location"]), 3)
            j["match"] = None
        if qcity or qcountry:
            # A place in the query: that city first, then the same country, then remote
            # jobs open to India, then unclear ones; region-restricted jobs last.
            for j in jobs:
                j["_tier"] = _loc_tier(j, qcity, qcountry)
            jobs.sort(key=lambda j: (j["_tier"], -j["score"]))
        else:
            jobs.sort(key=lambda j: j["score"], reverse=True)
        total = len(jobs)

        if resume_text and resume_text.strip() and jobs:
            # Matching is CPU-heavy: a small server compares only the best MATCH_JOBS
            # results with the resume; the rest follow in their normal order.
            cap = int(os.environ.get("MATCH_JOBS") or 0) or max(MAX_EMBED, limit)
            rest, jobs = jobs[cap:], jobs[:cap]
            if _apply_resume_match(jobs, resume_text.strip()):
                top = max(j["score"] for j in jobs) or 1.0
                jobs.sort(key=lambda j: (j.get("_tier", 0),
                                         -((j["match"] or 0) * 0.6 + (j["score"] / top) * 40)))
            jobs += rest

        page = jobs[:limit]
        # Company-board jobs on this page: load their full descriptions from the index
        # (SmartRecruiters ones are fetched now, time-boxed) so /jobs/summarize works.
        direct_page = [j for j in page if j.get("_idx")]
        if direct_page:
            try:
                descs = company_boards.page_descriptions(direct_page, 0 if quick else DETAIL_JOBS)
            except Exception:  # noqa: BLE001 - jobs still show; summary may say "expired"
                descs = {}
            _remember_jobs([{**j, "_description": descs.get(j["id"], "")} for j in direct_page])
            for j in direct_page:
                if j.get("_lazy"):           # loaded when someone opens the job
                    partial = partial or (quick and bool(intent))
                if j.get("_lazy") or len(descs.get(j["id"], "")) >= JD_MIN_USEFUL:
                    j["has_description"] = True
            if intent and not level_note:
                # SmartRecruiters / Workday list rows carry only a title; their full
                # description (fetched just now) can reveal "5+ years" → Senior. Such a
                # job no longer fits a fresher/intern search: drop it from this page.
                misfit = {j["id"] for j in direct_page if not _fits_intent(j, intent)}
                if misfit:
                    page = [j for j in page if j["id"] not in misfit]
                    total -= len(misfit)
        resume_lower = resume_text.lower() if resume_text and resume_text.strip() else ""
        for j in page:
            fit = job_fit(j, resume_lower) if resume_lower else                 {"fit_label": None, "matched_skills": [], "missing_skills": []}
            fit.pop("fit_pct", None)
            j.update(fit)
        page = [{k: v for k, v in j.items() if not k.startswith("_")} for j in page]

        all_sources = [dict(s) for s in sources] + [js_source] + direct_sources
        note = None
        if all(s["error"] == "not configured" for s in sources
               if s["name"] in ("Adzuna", "Jooble")):
            note = KEYS_NOTE
        if level_note:
            note = level_note
        if not any(s["ok"] for s in all_sources):
            note = "No job board could be reached right now. Please try again in a minute."
        if intent and parsed.get("level") is None:
            parsed = {**parsed, "level": intent.lower()}   # show the level chip in the UI

        out = {
            "query": query,
            "parsed": parsed,
            "jobs": page,
            "sources": all_sources,
            "total": total,
            "cached": cached,
            "note": note,
            "fetched_at": _iso_ts(fetched_ts),
            "partial": partial and quick,
        }
        if jsearch.configured():
            out["quota"] = {"jsearch": jsearch.usage()}
        return out
    except Exception:  # noqa: BLE001 - the endpoint must always answer
        return _empty(query, parsed, "Job search hit an unexpected error. Please try again.")


# --------------------------------------------------------------------------- #
# Full-description store: job id → cleaned description (12 h, size-capped)
# --------------------------------------------------------------------------- #
def _purge_jd_locked(now: float) -> None:
    """Drop expired entries, then the oldest beyond the cap. Caller holds _jd_lock."""
    while _JD_STORE:
        oldest = next(iter(_JD_STORE))
        if now - _JD_STORE[oldest]["ts"] < JD_TTL and len(_JD_STORE) <= JD_STORE_MAX:
            break
        del _JD_STORE[oldest]


def _remember_jobs(jobs: list[dict]) -> None:
    """Store/refresh the full description of every job (newest go to the end)."""
    now = time.time()
    with _jd_lock:
        for j in jobs:
            jid = j.get("id")
            if not jid:
                continue
            _JD_STORE.pop(jid, None)     # re-insert so insertion order stays = age
            _JD_STORE[jid] = {
                "title": j.get("title") or "", "company": j.get("company") or "",
                "location": j.get("location") or "", "url": j.get("url") or "",
                "source": j.get("source") or "", "text": j.get("_description") or "",
                "ts": now,
            }
        _purge_jd_locked(now)


def _jd_lookup(job_id: str) -> dict | None:
    with _jd_lock:
        entry = _JD_STORE.get(job_id)
        if entry is None:
            return None
        if time.time() - entry["ts"] >= JD_TTL:
            del _JD_STORE[job_id]
            return None
        return dict(entry)


def _copy_summary(s: dict) -> dict:
    return {k: list(v) if isinstance(v, list) else v for k, v in s.items()}


def _summary_get(job_id: str) -> dict | None:
    with _jd_lock:
        hit = _summary_cache.get(job_id)
        if hit is None:
            return None
        if time.time() - hit[0] >= JD_TTL:
            del _summary_cache[job_id]
            return None
        return _copy_summary(hit[1])


def _summary_put(job_id: str, summary: dict) -> None:
    with _jd_lock:
        _summary_cache.pop(job_id, None)
        _summary_cache[job_id] = (time.time(), _copy_summary(summary))
        while len(_summary_cache) > SUMMARY_CACHE_MAX:
            del _summary_cache[next(iter(_summary_cache))]


# --------------------------------------------------------------------------- #
# AI summary of one job (facts from the description only)
# --------------------------------------------------------------------------- #
_SUM_SYSTEM = (
    "You summarise ONE job posting for a job seeker and reply with STRICT JSON: one JSON "
    "object and nothing else - no prose, no code fences. Use ONLY facts present in the job "
    "description you are given. If something is not stated, use null (text fields) or an "
    "empty list. Never invent or estimate salary, years of experience, or benefits. Keep "
    "every bullet short (a few words, at most about 12)."
)

_SUM_PROMPT = """Summarise this job posting as JSON with exactly these keys:
- "overview": 2-3 plain sentences: what the role is and who it suits.
- "seniority": "Intern", "Junior", "Mid-level", "Senior", "Lead" or "Principal" - only if stated or clearly implied by the title/text, else null.
- "experience": required experience as stated (e.g. "3+ years"), else null.
- "employment_type": "Full-time", "Part-time", "Contract", "Internship" or "Freelance" - only if stated, else null.
- "location": where the job is based, including the remote/hybrid/onsite policy, if stated, else null.
- "salary": the pay exactly as written in the posting, only if stated, else null. Never estimate.
- "responsibilities": 3-6 short bullets of what the person will do.
- "must_have": required skills/qualifications as short noun phrases (e.g. "React", "SQL", "REST API design").
- "nice_to_have": optional/bonus skills as short noun phrases.
- "tech_stack": tools, languages, frameworks and platforms named in the posting, one name per item (e.g. "TypeScript", "AWS").
- "benefits": perks/benefits stated in the posting.
- "tips": 2-3 concrete tips to tailor a resume for THIS job, each grounded in something the posting says.
If the description is short, keep the lists short - do not pad them.

Job title: <<TITLE>>
Company: <<COMPANY>>
Listed location: <<LOCATION>>
Job description:
\"\"\"
<<JD>>
\"\"\"
JSON:"""

_NULLISH = {"", "null", "none", "n/a", "na", "nil", "-", "unknown", "not stated",
            "not specified", "not mentioned", "unspecified", "not provided", "not available"}
_STR_FIELDS = ("seniority", "experience", "employment_type", "location", "salary")
_LIST_CAPS = {"responsibilities": 6, "must_have": 10, "nice_to_have": 8,
              "tech_stack": 12, "benefits": 6, "tips": 3}
_LEVEL_WORDS = {"lead": r"lead|tech lead|team lead", "senior": r"senior|sr",
                "junior": r"junior|jr|entry[- ]level|graduate", "principal": r"principal|staff",
                "intern": r"intern|internship"}


def _parse_json_object(raw: str) -> dict:
    """Model reply → dict: strips ```json fences, parses the first {...} object."""
    s = re.sub(r"(?i)```(?:json)?", "", raw or "").strip()
    i = s.find("{")
    if i < 0:
        raise ValueError("no JSON object")
    try:
        obj, _ = json.JSONDecoder().raw_decode(s[i:])
    except ValueError:
        obj = json.loads(s[i: s.rfind("}") + 1])
    if not isinstance(obj, dict):
        raise ValueError("not a JSON object")
    return obj


def _pick(data: dict, key: str):
    """data[key], tolerating camelCase / no-underscore spellings from the model."""
    if key in data:
        return data[key]
    camel = re.sub(r"_(\w)", lambda m: m.group(1).upper(), key)
    for k in (camel, key.replace("_", ""), key.replace("_", " ")):
        if k in data:
            return data[k]
    return None


def _clean_str(value, max_len: int) -> str | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        value = str(value)
    if isinstance(value, list):
        value = ", ".join(str(v) for v in value if isinstance(v, (str, int, float)))
    if not isinstance(value, str):
        return None
    value = _INLINE_WS_RE.sub(" ", value.replace("\n", " ")).strip()
    if value.lower().strip(" .") in _NULLISH:
        return None
    return value[:max_len]


def _clean_list(value, cap: int, max_len: int = 160) -> list[str]:
    if isinstance(value, str):
        items = re.split(r"\n|;|•", value)
    elif isinstance(value, list):
        items = value
    else:
        items = []
    out: list[str] = []
    for item in items:
        if isinstance(item, dict):   # e.g. {"skill": "React"} → "React"
            item = next((v for v in item.values() if isinstance(v, str) and v.strip()), "")
        item = _clean_str(item, max_len)
        if not item:
            continue
        item = re.sub(r"^(?:[-*•·]+|\d+[.)])\s*", "", item).strip()
        if item and item.lower() not in _NULLISH and \
                item.lower() not in (x.lower() for x in out):
            out.append(item)
        if len(out) >= cap:
            break
    return out


def _grounded(value: str, jd_lower: str) -> bool:
    """Cheap anti-invention check: a number (or a meaningful word) must be in the JD."""
    nums = re.findall(r"\d+", value)
    if nums:
        return any(re.search(r"(?<!\d)" + n, jd_lower) for n in nums)
    words = [w for w in re.findall(r"[a-z]{4,}", value.lower())]
    return not words or any(w in jd_lower for w in words)


def _clean_summary(data: dict, jd_text: str) -> dict:
    jd_lower = jd_text.lower()
    out: dict = {"overview": _clean_str(_pick(data, "overview"), 800) or ""}
    for k in _STR_FIELDS:
        out[k] = _clean_str(_pick(data, k), 140)
    for k in ("salary", "experience"):     # never keep a figure the JD doesn't contain
        if out[k] and not _grounded(out[k], jd_lower):
            out[k] = None
    # A named level must be written in the title/JD ("Mid-level" may be implied by years).
    sen = (out["seniority"] or "").lower()
    for level, words in _LEVEL_WORDS.items():
        if level in sen and not re.search(r"\b(?:" + words + r")\b", jd_lower):
            out["seniority"] = None
            break
    for k, cap in _LIST_CAPS.items():
        out[k] = _clean_list(_pick(data, k), cap)
    if not out["overview"] and not any(out[k] for k in _LIST_CAPS):
        raise ValueError("empty summary")
    return out


def _ask_summary(entry: dict, text: str) -> dict:
    jd = text
    if len(jd) > JD_LLM_MAX:
        jd = jd[:JD_LLM_MAX].rsplit(" ", 1)[0] + " …"
    prompt = (_SUM_PROMPT.replace("<<TITLE>>", entry["title"] or "Not stated")
              .replace("<<COMPANY>>", entry["company"] or "Not stated")
              .replace("<<LOCATION>>", entry["location"] or "Not stated")
              .replace("<<JD>>", jd))
    fut = _summary_pool.submit(ask_llm, prompt, _SUM_SYSTEM, 0.1)
    raw = fut.result(timeout=SUMMARY_TIMEOUT)
    return _clean_summary(_parse_json_object(raw), f"{entry['title']}\n{text}")


# --------------------------------------------------------------------------- #
# Deterministic resume fit (no AI): which must-have / tech-stack terms are in
# the resume text?
# --------------------------------------------------------------------------- #
_FIT_PREFIX = re.compile(r"""^(?:
      \d+\s*\+?\s*(?:-\s*\d+\s*\+?\s*)?(?:years?|yrs?)\.?\s*(?:of\s+)?
          (?:professional\s+|commercial\s+|hands[- ]on\s+)?(?:experience\s+)?(?:with\s+|in\s+|using\s+)?
    | (?:strong|solid|excellent|good|great|deep|proven|hands[- ]on|working|practical|advanced|
         basic|expert|professional|demonstrated|extensive|thorough|in[- ]depth)\s+
    | (?:experience|proficiency|expertise|knowledge|familiarity|understanding|background|
         fluency|skills?)\s+(?:with|in|of|using)\s+
    | (?:proficient|experienced|skilled|fluent|familiar|comfortable)\s+(?:with|in)\s+
)""", re.I | re.X)
_FIT_SUFFIX = re.compile(r"\s+(?:experience|skills?|knowledge|proficiency|expertise)$", re.I)
# Bare words that are too common in English to count without the ".js" (Next.js ≠ "next").
_AMBIGUOUS_JS = {"next", "express", "solid", "ember", "alpine", "meteor", "backbone"}


def _strip_filler(term: str) -> str:
    """'3+ years of experience with React' → 'react'; 'strong SQL skills' → 'sql'."""
    t = term.lower().strip(" .:;-'\"")
    for _ in range(4):
        new = _FIT_SUFFIX.sub("", _FIT_PREFIX.sub("", t)).strip(" .:;-'\"")
        if new == t:
            break
        t = new
    return t


def _fit_variants(item: str) -> list[str]:
    """Terms to look for: the whole phrase, its core, and its alternatives/plural-less forms."""
    whole = re.sub(r"\b(?:e\.g\.|i\.e\.|etc\.?)", " ", item.lower()).strip(" .:;-'\"")
    core = _strip_filler(whole)
    terms = [whole, core]
    if re.search(r"[,;/()]|\bor\b", core):   # "AWS or GCP", "React/Redux", "Cloud (AWS, GCP)"
        terms += [_strip_filler(p) for p in re.split(r"\s*(?:[,;/()]|\bor\b)\s*", core)]
    out: list[str] = []
    for t in terms:
        t = t.strip(" .:;-'\"")
        if not t or (len(t) < 2 and t != core):   # single letters only as the whole term ("C", "R")
            continue
        plural = len(t) > 3 and t.endswith("s") and not t.endswith(("ss", "js"))
        for v in (t, t[:-1] if plural else ""):
            if v and v not in out:
                out.append(v)
    return out


def _term_pattern(term: str) -> str:
    """Whole-word/phrase regex; hyphen/space-insensitive; 'react' ≡ 'react.js' ≡ 'reactjs'."""
    base, had_js = term, False
    m = re.match(r"^(.*?)[\s.]*js$", term)
    if m and len(m.group(1).strip()) >= 2:
        base, had_js = m.group(1).strip(), True
    words = [w for w in re.split(r"[\s\-]+", base) if w]
    body = r"[\s\-]*".join(re.escape(w) for w in words)
    js = r"\s*\.?\s*js" if had_js and base in _AMBIGUOUS_JS else r"(?:\s*\.?\s*js)?"
    plural = r"(?:e?s)?" if re.search(r"[a-z0-9]$", base) else ""
    return r"(?<![a-z0-9+#])" + body + js + plural + r"(?![a-z0-9+#])"


def _in_resume(item: str, resume_lower: str) -> bool:
    variants = _fit_variants(item)
    # Same technology under another name: "Postgres" ≡ "PostgreSQL", "React.js" ≡ "React".
    for v in list(variants):
        for alias in tech_fit_aliases(v):
            if alias not in variants:
                variants.append(alias)
    return any(re.search(_term_pattern(v), resume_lower) for v in variants)


def _fit_key(item: str) -> str:
    k = _norm_key(_strip_filler(item))
    if k.endswith("js") and len(k) > 4:
        k = k[:-2]
    return k or _norm_key(item)


_SOFT = re.compile(
    r"(?i)\b(?:experience|knowledge|understanding|ability|abilit\w+|skills?|familiarity|"
    r"background|industry|mindset|attitude|communication|teamwork|leadership|degree|"
    r"bachelor\w*|master\w*|years?|passion\w*|problem[- ]solving|attention|detail|"
    r"stakeholder\w*|collaborat\w*|ownership|curiosity|self[- ]starter|fluency|english|"
    r"scoring|analysis|analytical|thinking|environment|regulated|domain|exposure|"
    r"proficien\w*|strong|excellent|good|solid|proven)\b")


def _concrete_terms(item: str, others: list[str]) -> list[str]:
    """'Strong SQL skills' → ['SQL']; 'Data science experience' → [] (kept in `others`)."""
    if not isinstance(item, str) or not item.strip():
        return []
    techs: list[str] = []
    _scan_techs(item, False, techs)
    canon = tech_canonical(item.strip())
    if canon and canon not in techs:
        techs.insert(0, canon)
    if techs:
        return techs
    words = item.split()
    if len(words) <= 3 and not _SOFT.search(item):
        return [item.strip()]                  # short concrete noun: "A/B testing", "Statistics"
    if item.strip() not in others:
        others.append(item.strip())
    return []


def _compute_fit(summary: dict | None, resume_text: str | None) -> dict | None:
    if not summary or not resume_text or not resume_text.strip():
        return None
    candidates: list[str] = []
    others: list[str] = []
    seen: set[str] = set()
    for item in list(summary.get("must_have") or []) + list(summary.get("tech_stack") or []):
        for term in _concrete_terms(item, others):
            k = _fit_key(term)
            if k and k not in seen:
                seen.add(k)
                candidates.append(term)
    if not candidates:
        return None
    resume_lower = resume_text.lower()
    matched, missing = [], []
    for item in candidates:
        (matched if _in_resume(item, resume_lower) else missing).append(item)
    score = int(round(100 * len(matched) / max(1, len(candidates))))
    if score >= 75:
        verdict = "Strong match"
    elif score >= 50:
        verdict = "Good match — close a few gaps"
    elif score >= 25:
        verdict = "Partial match"
    else:
        verdict = "Low match — big skill gap"
    others = [o for o in others if _fit_key(o) not in seen]
    return {"matched": matched, "missing": missing, "score": score, "verdict": verdict,
            "other_requirements": others}


# --------------------------------------------------------------------------- #
# Public entry point for POST /jobs/summarize
# --------------------------------------------------------------------------- #
EXPIRED_ERROR = "This job's details have expired — run the search again."
AI_DOWN_ERROR = "AI summary is unavailable right now."
NO_TEXT_ERROR = "This posting has no description to summarise — open the original listing."


def summarize_job(job_id: str, resume_text: str | None = None) -> dict:
    """Full description + AI summary (+ deterministic resume fit) for a job id. Never raises."""
    job_id = job_id.strip() if isinstance(job_id, str) else ""
    out = {"id": job_id, "ok": False, "error": None, "title": "", "company": "", "url": "",
           "source": "", "description": "", "summary": None, "fit": None, "cached": False}
    try:
        entry = _jd_lookup(job_id) if job_id else None
        if entry is None:
            out["error"] = EXPIRED_ERROR
            return out
        text = entry["text"] or ""
        if len(text) < JD_MIN_USEFUL:        # company jobs load their description on demand
            from . import company_boards
            text = company_boards.load_description(job_id) or text
            with _jd_lock:
                if job_id in _JD_STORE:
                    _JD_STORE[job_id]["text"] = text
        out.update(title=entry["title"], company=entry["company"], url=entry["url"],
                   source=entry["source"], description=text)
        if not text.strip():
            out["error"] = NO_TEXT_ERROR
            return out

        summary = _summary_get(job_id)
        if summary is not None:
            out["cached"] = True
        else:
            try:
                summary = _ask_summary(entry, text)
            except (Exception, FutureTimeout):  # noqa: BLE001 - LLM down/slow/bad JSON
                out["error"] = AI_DOWN_ERROR
                return out
            _summary_put(job_id, summary)

        out["summary"] = summary
        out["fit"] = _compute_fit(summary, resume_text)
        out["ok"] = True
        return out
    except Exception:  # noqa: BLE001 - the endpoint must always answer
        out.update(ok=False, summary=None, fit=None, cached=False,
                   error=out["error"] or AI_DOWN_ERROR)
        return out
