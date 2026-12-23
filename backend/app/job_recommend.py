"""
Resume-based job recommendations (POST /jobs/recommend) and "is this job still open?"
checks (POST /jobs/status).

recommend(resume_text, location, refresh):
  1. Profile: ONE low-temperature LLM call turns the resume into target titles, level and
     location (facts from the resume only). Skills are deterministic: the technology
     dictionary in job_tags.py run over the whole resume. If the LLM fails we fall back
     to titles guessed from the resume's first lines / skills — never an error.
  2. Run search_jobs() for each title (location applied), merge + de-duplicate.
     JSearch (paid quota): only the first query may make a live call, and only while
     more than JSEARCH_RESERVE calls remain this month; the rest read its cache only.
  3. Fit per job = share of the job's technologies the resume mentions (alias-aware,
     jobs.job_fit). strong = "Strong fit", good = "Good fit", stretch = "Partial fit";
     each bucket sorted by fit then recency, at most 30.
  4. Cached 24 h per sha256(resume)+location (memory + backend/data/recommend_cache.json).

check_status(items): see the docstring of that function. Never raises.
"""
from __future__ import annotations

import hashlib
import ipaddress
import json
import os
import re
import socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urljoin, urlparse

import certifi
import requests
import urllib3

from . import company_boards
from .job_tags import _scan_techs, parse_location, years_required
from .jobs import _iso_ts, _jd_lookup, _norm_key, job_fit, search_jobs
from .llm import ask_llm
from .resume.structure import safe_text

DATA_DIR = company_boards.DATA_DIR
CACHE_FILE = os.path.join(DATA_DIR, "recommend_cache.json")
CACHE_TTL = 24 * 3600
BUCKET_CAP = 30
LLM_TIMEOUT = 25
UA = {"User-Agent": "landed-job-search/1.0"}
JSEARCH_RESERVE = 50             # recommendations never spend the last 50 JSearch calls

_cache_lock = threading.Lock()
_cache: dict[str, dict] = {}
_cache_loaded = False
_llm_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="recommend-llm")

# --------------------------------------------------------------------------- #
# Profile
# --------------------------------------------------------------------------- #
_PROFILE_SYSTEM = ("You read a resume and reply with ONE strict JSON object and nothing else. "
                   "Use only facts stated in the resume. Never invent experience.")
_PROFILE_PROMPT = """From this resume, return JSON with exactly these keys:
- "titles": 1-3 job titles this person should search for next, most suitable first (e.g. "Data Analyst").
- "level": one of "Internship", "Fresher", "Junior", "Mid", "Senior", "Lead" based on the experience stated, or null.
- "location": the city/country the resume says the person is based in, or null.

Resume:
\"\"\"
<<RESUME>>
\"\"\"
JSON:"""
_LEVELS = {"Internship", "Fresher", "Junior", "Mid", "Senior", "Lead"}
_ROLE_WORDS = re.compile(r"(?i)\b(engineer|developer|analyst|designer|manager|scientist|"
                         r"consultant|architect|administrator|specialist|tester|intern)\b")


def _skills(resume: str) -> list[str]:
    out: list[str] = []
    _scan_techs(resume or "", False, out)
    return out[:12]


def _fallback_titles(resume: str, skills: list[str]) -> list[str]:
    titles = []
    for line in (resume or "").splitlines()[:12]:
        line = line.strip(" •|-:\t")
        if 3 <= len(line) <= 60 and _ROLE_WORDS.search(line) and "@" not in line:
            titles.append(re.sub(r"\s+", " ", line))
        if len(titles) >= 2:
            break
    if not titles:
        sk = set(skills)
        if sk & {"Power BI", "Tableau", "Excel", "SQL", "Pandas"}:
            titles.append("Data Analyst")
        if sk & {"PyTorch", "TensorFlow", "LLM", "scikit-learn"}:
            titles.append("Machine Learning Engineer")
        if sk & {"React", "Node.js", "Java", "Python", "JavaScript", "Django", "Spring Boot"}:
            titles.append("Software Engineer")
    return titles[:3] or ["Software Engineer"]


# Role families: a job is recommended only if its title belongs to a family of one of
# the profile's target titles ("Data Analyst" → analyst/BI/reporting/data titles).
ROLE_FAMILIES = {
    "data": r"analyst|analytics|business intelligence|\bbi\b|reporting|\bmis\b|insights|"
            r"\bdata\b(?!\s+entry)|\bsql\b|power bi|tableau|\betl\b",
    "software": r"engineer|developer|software|programmer|\bsde\b|\bswe\b|full[- ]?stack|"
                r"back[- ]?end|front[- ]?end|web|mobile|android|\bios\b",
    "ml": r"machine learning|\bml\b|\bai\b|data scien\w*|\bnlp\b|\bllm\b|scientist",
    "devops": r"devops|cloud|\bsre\b|site reliability|infrastructure|platform engineer",
    "qa": r"\bqa\b|test\w*|quality|\bsdet\b",
    "design": r"design\w*|\bux\b|\bui\b",
    "product": r"product (?:manager|owner|analyst)|\bpm\b",
    "marketing": r"marketing|\bseo\b|content|growth|brand|social media",
    "sales": r"sales|business development|account (?:executive|manager)|\bbd[er]\b",
    "hr": r"recruit\w*|talent|\bhr\b|people",
    "finance": r"account\w*|financ\w*|audit\w*|\btax\b",
    "support": r"support|customer (?:success|service)",
    "ops": r"operations|supply chain|logistics|procurement",
}
_FAM_RE = {k: re.compile(r"(?i)" + v) for k, v in ROLE_FAMILIES.items()}
_SENIOR_WORDS = re.compile(r"(?i)\b(senior|sr\.?|lead|staff|principal|director|manager|head|vp|"
                           r"vice president|architect|chief)\b")
_LEAD_WORDS = re.compile(r"(?i)\b(lead|principal|director|head|vp|vice president|chief)\b")


def _families(titles: list[str]) -> set[str]:
    fams = set()
    for t in titles:
        hit = {k for k, rx in _FAM_RE.items() if rx.search(t)}
        if "data" in hit:                  # "Data Engineer" is a data role, not generic software
            hit.discard("software")
        fams |= hit
    # "Data Analyst" also matches the software family's nothing, but "Data Engineer"
    # would match both — keep only the most specific family when "analyst" is the noun.
    if "data" in fams and not any(re.search(r"(?i)engineer|developer", t) for t in titles):
        fams.discard("software")
    return fams or {"software"}


def _relevant(title: str, fams: set[str]) -> bool:
    return any(_FAM_RE[f].search(title or "") for f in fams)


_ENTRY = ("Internship", "Trainee", "Fresher", "Junior")
_AM = re.compile(r"\bAM\b|(?i:\bassistant manager\b)")
FEW_NOTE = ("Few entry-level jobs matching your profile in free sources right now — "
            "also check the platform links below.")
# Extra entry-level titles searched for fresher/junior profiles, per role family.
ENTRY_TITLES = {
    "data": ["Data Analyst Intern", "Analyst Trainee", "MIS Executive", "Reporting Analyst",
             "Business Analyst"],
    "software": ["Software Engineer Intern", "Graduate Software Engineer", "Junior Developer"],
    "qa": ["QA Intern", "Junior QA Engineer"],
    "design": ["Design Intern", "Junior UI/UX Designer"],
}


def _level_ok(job: dict, level: str | None) -> tuple[bool, bool]:
    """(allowed, stretch_only) for this job and the profile level."""
    title = job.get("title") or ""
    if level in _ENTRY:
        if _SENIOR_WORDS.search(title) or _AM.search(title) or \
                job.get("level") in ("Senior", "Lead"):
            return False, False
        if job.get("level") == "Mid":
            # Mid is fine only when the posting asks for <= 2 years (or doesn't say).
            yrs = years_required(((_jd_lookup(job["id"]) or {}).get("text")) or "")
            return (yrs is None or yrs <= 2), True
        return True, False
    if level == "Mid":
        return (not _LEAD_WORDS.search(title) and job.get("level") != "Lead"), False
    return True, False


def _eligible_place(job: dict) -> bool:
    e = job.get("india_eligibility")
    if e == "Region-restricted":
        return False
    if e == "Unclear" and job.get("country") != "India" and job.get("work_mode") != "Remote":
        return False                       # office abroad / unknown place, no sign it's open to India
    return True


def _place_tier(job: dict, pcity, pcountry) -> int:
    if pcity and job.get("city") == pcity:
        return 0
    if job.get("country") == pcountry:
        return 1
    if job.get("work_mode") == "Remote" and job.get("india_eligibility") == "Open to India":
        return 2
    return 3


def build_profile(resume: str, location: str | None) -> dict:
    skills = _skills(resume)
    titles, level, loc = [], None, None
    try:
        fut = _llm_pool.submit(ask_llm, _PROFILE_PROMPT.replace("<<RESUME>>", safe_text(resume)),
                               _PROFILE_SYSTEM, 0.1)
        raw = fut.result(timeout=LLM_TIMEOUT)
        m = re.search(r"\{.*\}", raw or "", re.S)
        data = json.loads(m.group(0)) if m else {}
        titles = [str(t).strip()[:60] for t in (data.get("titles") or [])
                  if isinstance(t, str) and t.strip()][:3]
        level = data.get("level") if data.get("level") in _LEVELS else None
        loc = data.get("location") if isinstance(data.get("location"), str) else None
    except Exception:  # noqa: BLE001 - LLM down/slow/bad JSON → deterministic fallback
        pass
    if not titles:
        titles = _fallback_titles(resume, skills)
    return {"titles": titles, "skills": skills, "level": level,
            "location": (location or "").strip() or (loc.strip() if loc else None)}


# --------------------------------------------------------------------------- #
# Cache
# --------------------------------------------------------------------------- #
def _load_cache() -> None:
    global _cache_loaded
    if _cache_loaded:
        return
    _cache_loaded = True
    try:
        with open(CACHE_FILE, encoding="utf-8") as f:
            data = json.load(f)
        now = time.time()
        for k, v in (data or {}).items():
            if isinstance(v, dict) and now - v.get("_ts", 0) < CACHE_TTL:
                _cache[k] = v
    except (OSError, ValueError):
        pass


def _save_cache() -> None:
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        now = time.time()
        live = {k: v for k, v in _cache.items() if now - v.get("_ts", 0) < CACHE_TTL}
        tmp = CACHE_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(live, f, ensure_ascii=False)
        os.replace(tmp, CACHE_FILE)
    except OSError:
        pass


# --------------------------------------------------------------------------- #
# Recommend
# --------------------------------------------------------------------------- #
def _empty(error: str | None) -> dict:
    now = time.time()
    return {"ok": False, "error": error, "profile": None,
            "buckets": {"strong": [], "good": [], "stretch": []},
            "counts": {"strong": 0, "good": 0, "stretch": 0},
            "generated_at": _iso_ts(now), "next_refresh_at": _iso_ts(now + CACHE_TTL),
            "cached": False, "searched": [], "note": None}


def recommend(resume_text: str, location: str | None = None, refresh: bool = False) -> dict:
    """Never raises; always the contract shape."""
    try:
        resume = (resume_text or "").strip()
        if not resume:
            return _empty("Upload or paste a resume first.")
        loc = (location or "").strip() or None
        key = hashlib.sha256(resume.encode("utf-8")).hexdigest() + "|" + (loc or "").lower() + "|v4"
        with _cache_lock:
            _load_cache()
            hit = _cache.get(key)
        if hit and not refresh and time.time() - hit["_ts"] < CACHE_TTL:
            out = {k: v for k, v in hit.items() if not k.startswith("_")}
            out["cached"] = True
            return out

        profile = build_profile(resume, loc)
        fams = _families(profile["titles"])
        pcity, pcountry = parse_location(profile["location"]) if profile["location"] else (None, None)
        pcountry = pcountry or "India"
        # Queries: profile titles, entry-level titles for the family, then top skills.
        terms = list(profile["titles"])
        if profile["level"] in _ENTRY or profile["level"] is None:
            for f in sorted(fams):
                terms += ENTRY_TITLES.get(f, [])
        terms += profile["skills"][:4]
        terms = list(dict.fromkeys(t for t in terms if t))[:12]
        where = f" in {profile['location']}" if profile["location"] else ""
        searched = [t + where for t in terms]
        # JSearch (tiny paid-quota source): only the FIRST query (first title + location)
        # may spend a call, and only while more than 50 remain this month; the other
        # queries read its 12 h cache only.
        def run(i_q):
            i, q = i_q
            return search_jobs(q, None, False, 250,
                               jsearch_mode="live" if i == 0 else "cache",
                               jsearch_reserve=JSEARCH_RESERVE)
        with ThreadPoolExecutor(max_workers=4, thread_name_prefix="recommend-q") as qpool:
            results = list(qpool.map(run, enumerate(searched)))

        seen, pool = set(), []
        for res in results:
            for j in res.get("jobs") or []:
                k = (_norm_key(j["title"]), _norm_key(j["company"]))
                if k in seen:
                    continue
                seen.add(k)
                if not _eligible_place(j) or not _relevant(j["title"], fams):
                    continue
                ok, stretch_only = _level_ok(j, profile["level"])
                if not ok:
                    continue
                if j.get("india_eligibility") == "Unclear":
                    stretch_only = True        # remote / India-ish but not confirmed open
                fit = job_fit(j, resume)
                j = {**j, "fit_label": fit["fit_label"], "matched_skills": fit["matched_skills"],
                     "missing_skills": fit["missing_skills"]}
                pool.append((_place_tier(j, pcity, pcountry), fit["fit_pct"] or 0, stretch_only, j))

        buckets = {"strong": [], "good": [], "stretch": []}
        which = {"Strong fit": "strong", "Good fit": "good", "Partial fit": "stretch"}
        pool.sort(key=lambda x: x[3].get("posted") or "", reverse=True)    # newest …
        pool.sort(key=lambda x: (x[0], -x[1]))           # … within place tier, then fit
        for _tier, _pct, stretch_only, j in pool:
            b = which.get(j["fit_label"])
            if b and stretch_only:
                b = "stretch"                  # capped: never Strong/Good
            if b and len(buckets[b]) < BUCKET_CAP:
                buckets[b].append(j)
        now = time.time()
        counts = {k: len(v) for k, v in buckets.items()}
        out = {"ok": True, "error": None, "profile": profile, "buckets": buckets,
               "counts": counts,
               "generated_at": _iso_ts(now), "next_refresh_at": _iso_ts(now + CACHE_TTL),
               "cached": False, "searched": searched,
               "note": FEW_NOTE if counts["strong"] + counts["good"] < 5 else None}
        with _cache_lock:
            _cache[key] = {**out, "_ts": now}
            _save_cache()
        return out
    except Exception:  # noqa: BLE001 - the endpoint must always answer
        return _empty("Recommendations hit an unexpected error. Please try again.")


# --------------------------------------------------------------------------- #
# Is the posting still open?
# --------------------------------------------------------------------------- #
STATUS_MAX = 30
STATUS_TIMEOUT = 8
_CLOSED_TEXT = re.compile(r"(?i)no longer accepting|position has been filled|job has expired|"
                          r"no longer available|this job (?:is|has been) closed|"
                          r"job (?:posting )?(?:is )?no longer (?:open|active)")


ALLOWED_PORTS = {80, 443, 8080, 8443}
_BLOCKED_NAMES = re.compile(r"(?i)(?:^|\.)(?:localhost|local|localdomain|internal|intranet|lan|home|corp|arpa)\.?$")


def _ip_refused(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """True for anything that is not a plain public address, including addresses hidden inside IPv6 forms."""
    if isinstance(ip, ipaddress.IPv6Address):
        for inner in (ip.ipv4_mapped, ip.sixtofour, ip.teredo[1] if ip.teredo else None):
            if inner is not None and _ip_refused(inner):
                return True
        if ip in ipaddress.ip_network("64:ff9b::/96") or ip in ipaddress.ip_network("64:ff9b:1::/48"):   # NAT64
            return _ip_refused(ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF))
    return (not ip.is_global or ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved
            or ip.is_multicast or ip.is_unspecified)


def _resolve_public(host: str) -> tuple[list[str], str | None]:
    """Resolve once. Returns (addresses, None) when EVERY address is public, else ([], reason).
    10I: the caller connects to these exact addresses, so DNS cannot change the answer between check and connect."""
    if not host or len(host) > 253 or _BLOCKED_NAMES.search(host) or "%" in host:
        return [], "private or local address refused"
    try:
        infos = socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)
    except (OSError, UnicodeError):
        return [], "host does not resolve"
    ips: list[str] = []
    for info in infos:
        try:
            ip = ipaddress.ip_address(info[4][0].split("%")[0])
        except ValueError:
            return [], "private or local address refused"
        if _ip_refused(ip):
            return [], "private or local address refused"
        if str(ip) not in ips:
            ips.append(str(ip))
    return (ips, None) if ips else ([], "host does not resolve")


def _safe_host(host: str) -> str | None:
    """None if every address of host is public; else the reason it is refused (SSRF guard)."""
    return _resolve_public(host)[1]


def _pinned_get(url: str, ip: str):
    """GET `url` over a connection to the already-checked `ip`. TLS still verifies the certificate for the real
    hostname (SNI + hostname check), the Host header is the real host, redirects are never followed here."""
    p = urlparse(url)
    https = p.scheme == "https"
    port = p.port or (443 if https else 80)
    host_header = p.hostname if p.port is None else f"{p.hostname}:{p.port}"
    target = (p.path or "/") + (f"?{p.query}" if p.query else "")
    timeout = urllib3.Timeout(connect=5, read=STATUS_TIMEOUT)
    if https:
        pool = urllib3.HTTPSConnectionPool(ip, port, timeout=timeout, retries=False, cert_reqs="CERT_REQUIRED",
                                           ca_certs=certifi.where(), server_hostname=p.hostname,
                                           assert_hostname=p.hostname)
    else:
        pool = urllib3.HTTPConnectionPool(ip, port, timeout=timeout, retries=False)
    return pool, pool.urlopen("GET", target, headers={**UA, "Host": host_header}, redirect=False,
                              preload_content=False, retries=False)


def _generic_landing(orig: str, final: str) -> bool:
    """Redirected from a specific posting to a home/listing page."""
    o, f = urlparse(orig), urlparse(final)
    fp = f.path.rstrip("/").lower()
    if fp == "" or re.search(r"(?:^|/)(?:jobs|careers|search|positions|openings|job-search)$", fp):
        return o.path.rstrip("/").lower() != fp
    return "error=true" in (f.query or "").lower()


def _http_check(url: str) -> tuple[str, str]:
    cur = url
    for _ in range(6):                      # follow redirects by hand: guard every hop
        p = urlparse(cur)
        if p.scheme not in ("http", "https") or not p.hostname:
            return "unknown", "only http(s) URLs are checked"
        if p.username or p.password:
            return "unknown", "URLs with a user name or password are not checked"
        try:
            port = p.port or (443 if p.scheme == "https" else 80)
        except ValueError:
            return "unknown", "invalid port"
        if port not in ALLOWED_PORTS:
            return "unknown", "unusual port refused"
        ips, bad = _resolve_public(p.hostname)
        if bad:
            return "unknown", bad
        try:
            pool, r = _pinned_get(cur, ips[0])
        except urllib3.exceptions.TimeoutError:
            return "unknown", "timeout"
        except (urllib3.exceptions.HTTPError, OSError, ValueError):
            return "unknown", "connection error"
        try:
            if r.status in (301, 302, 303, 307, 308):
                loc = r.headers.get("Location")
                if not loc:
                    return "unknown", f"HTTP {r.status} without location"
                cur = urljoin(cur, loc)
                continue
            if r.status in (404, 410):
                return "closed", f"HTTP {r.status}"
            if r.status in (401, 403, 429) or r.status >= 500:
                return "unknown", f"HTTP {r.status}"
            if r.status != 200:
                return "unknown", f"HTTP {r.status}"
            if cur != url and _generic_landing(url, cur):
                return "closed", "redirected to a general listing page"
            body = b""
            try:
                for chunk in r.stream(16384):
                    body += chunk
                    if len(body) > 300_000:
                        break
            except (urllib3.exceptions.HTTPError, OSError):
                return "unknown", "connection error"
            m = _CLOSED_TEXT.search(body.decode("utf-8", "ignore"))
            if m:
                return "closed", f'page says "{m.group(0)}"'
            return "open", "HTTP 200"
        finally:
            r.release_conn()
            pool.close()
    return "unknown", "too many redirects"


def _board_check(job_id: str, url: str, board_cache: dict, lock) -> tuple[str, str] | None:
    """Exact check for company-board jobs: is the posting still in the board's live API?"""
    b = company_boards.board_of(job_id) if job_id else None
    if not b:
        return None
    key = f"{b['provider']}:{b['slug']}"
    with lock:
        ev = board_cache.get(key)
        if ev is None:
            ev = board_cache[key] = {"event": threading.Event(), "ids": None, "err": None}
            owner = True
        else:
            owner = False
    if owner:
        try:
            live = company_boards.fetch_board(b["provider"], b["slug"], b["name"],
                                              company_boards.PROBE_TIMEOUT)
            ev["ids"] = {j["id"] for j in live} | {j["url"] for j in live}
        except Exception as exc:  # noqa: BLE001
            ev["err"] = type(exc).__name__
        ev["event"].set()
    else:
        ev["event"].wait(30)
    if ev["ids"] is None:
        return "unknown", f"could not reach the company board ({ev['err'] or 'timeout'})"
    name = company_boards.PROVIDERS[b["provider"]][0]
    if job_id in ev["ids"] or url in ev["ids"]:
        return "open", f"still listed on the company's {name} board"
    return "closed", f"no longer on the company's {name} board"


def check_status(items) -> dict:
    """
    items: [{"id": str|None, "url": str}] (max 30). Company-board jobs (known id in the
    index) are checked exactly against that board's live API. Anything else: HTTP GET
    (8 s, ≤ 6 at a time): 404/410 → closed; redirect to a home/listing page or "no longer
    accepting…" text → closed; 200 → open; other errors / 403 / 429 → unknown.
    Only public http(s) hosts are contacted. Never raises.
    """
    checked = _iso_ts(time.time())
    try:
        items = [i for i in (items or []) if isinstance(i, dict)][:STATUS_MAX]
        board_cache: dict = {}
        lock = threading.Lock()

        def one(item):
            url = str(item.get("url") or "").strip()
            jid = item.get("id") if isinstance(item.get("id"), str) else None
            try:
                if not url:
                    return {"url": url, "status": "unknown", "reason": "no url"}
                res = _board_check(jid, url, board_cache, lock)
                if res is None:
                    res = _http_check(url)
                return {"url": url, "status": res[0], "reason": res[1]}
            except Exception as exc:  # noqa: BLE001
                return {"url": url, "status": "unknown", "reason": type(exc).__name__}

        with ThreadPoolExecutor(max_workers=6, thread_name_prefix="jobs-status") as pool:
            results = list(pool.map(one, items))
        return {"checked_at": checked, "results": results}
    except Exception:  # noqa: BLE001
        return {"checked_at": checked, "results": []}
