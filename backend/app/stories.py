"""
Career Stories — a free, credited, daily COMMUNITY JOB-MARKET FEED plus a daily
resume tip.

Where the content comes from (all free, no API keys, every item credited):
- Reddit: ONE request per day to the public "top of the day" JSON for a few
  career subreddits (r/jobs, r/cscareerquestions, r/careerguidance, r/resumes,
  r/ITCareerQuestions). Each item links to the Reddit discussion and credits the
  poster (u/name) and the subreddit.
- Hacker News: the official, free Algolia search API (hn.algolia.com). We search
  recent stories (last 48h, more than 3 points) about the job market / hiring /
  layoffs / tech jobs. Each item links to the HN discussion page and credits the
  poster.
- dev.to: the free public articles API, tags career / jobsearch / resume. Each
  item links to the article and credits its author.
- The "tip of the day" is a short, generic resume/ATS tip written by us, picked
  deterministically from the day-of-year. No external source.

Daily + never repeating:
- A module-level cache tagged with the UTC date: the first call on a new UTC day
  builds the feed; every later call that day returns the same items.
- A small JSON history file (backend/data/stories_seen.json) maps each shown URL
  to the date it was first shown. When building a NEW day's feed we skip any URL
  shown in the previous 14 days, then record today's URLs. Entries older than 14
  days are pruned. A missing or corrupt file just means "start fresh". Writes are
  atomic (temp file + os.replace) so a crash can't leave a half-written file.

Robustness: each source is fetched inside its own try/except, so one failing
source never breaks the others. get_stories() never raises and never invents
items; an "error" field is added only when ALL sources failed.
"""
from __future__ import annotations

import html
import json
import os
import re
import tempfile
import threading
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import requests

# ---- Source endpoints --------------------------------------------------------
_REDDIT_URL = (
    "https://www.reddit.com/r/jobs+cscareerquestions+careerguidance+resumes+"
    "ITCareerQuestions/top.json"
)
_HN_SEARCH_URL = "https://hn.algolia.com/api/v1/search_by_date"
_HN_QUERIES = ["job market", "hiring", "layoffs", "tech jobs"]
_DEVTO_URL = "https://dev.to/api/articles"
_DEVTO_TAGS = ["career", "jobsearch", "resume"]

# Never send personal/user info in headers — only generic client strings.
_REDDIT_HEADERS = {
    "User-Agent": "web:landed-resume-ai:1.0 (personal free project)",
    "Accept": "application/json",
}
_HEADERS = {"User-Agent": "resume-ai/1.0 (career-stories)", "Accept": "application/json"}
_REDDIT_TIMEOUT = 8  # seconds
_TIMEOUT = 6  # seconds

# How many items each source may contribute, and the overall cap.
_MAX_REDDIT = 6
_MAX_HN = 4
_MAX_DEVTO = 4
_MAX_TOTAL = 14

# "Never repeated" window and where the history lives.
_REPEAT_WINDOW_DAYS = 14
_DATA_DIR = Path(__file__).resolve().parent.parent / "data"
_SEEN_FILE = _DATA_DIR / "stories_seen.json"

# If every source fails, wait this long before trying again (don't hammer them).
_RETRY_AFTER_FAIL_SECONDS = 600

_SOURCE_LIST = "Reddit, Hacker News, dev.to"

# Module-level cache: `date` is the UTC day (YYYY-MM-DD) the feed was built for.
_cache: dict[str, object | None] = {"date": None, "data": None, "sources": None}
# Last all-sources-failed attempt: (monotonic time, payload) — for the backoff.
_last_fail: dict[str, object | None] = {"at": None, "date": None, "payload": None}
# Serialises the daily build so two simultaneous first requests fetch only once.
_lock = threading.Lock()

# ~15 short, factual, non-controversial resume/ATS tips. We pick one per day.
_TIPS = [
    "Start each bullet with a strong action verb and a measurable result.",
    "Tailor your resume to each job by mirroring the key terms in the posting.",
    "Keep your resume to one page if you have under ten years of experience.",
    "Save and send your resume as a PDF unless the posting asks for another format.",
    "Use a clean, single-column layout so applicant tracking systems can read it.",
    "Quantify impact with numbers: percentages, dollars, counts, or time saved.",
    "Put your most relevant experience near the top, not in chronological habit.",
    "Spell out an acronym once before using it, in case a screener doesn't know it.",
    "Match the job title language of the posting when it honestly fits your role.",
    "Cut the generic objective statement; use the space for a short, specific summary.",
    "List skills the job actually asks for, and only ones you can speak to in an interview.",
    "Use a standard font and normal section headings like Experience and Education.",
    "Remove photos, tables, and text boxes that can confuse an ATS parser.",
    "Proofread out loud and have one other person check for typos before you send it.",
    "Keep file names professional, like Firstname_Lastname_Resume.pdf.",
]


# ---- Small helpers -----------------------------------------------------------
def _today_utc() -> str:
    """Return today's date in UTC as YYYY-MM-DD (the cache key)."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _tip_for_today() -> str:
    """Pick one tip deterministically from the UTC day-of-year (1-366)."""
    day_of_year = datetime.now(timezone.utc).timetuple().tm_yday
    return _TIPS[day_of_year % len(_TIPS)]


def _trim(text: str | None, limit: int = 160) -> str:
    """Trim text to ~`limit` chars on a word boundary, adding an ellipsis."""
    s = " ".join((text or "").split())  # collapse newlines / repeated spaces
    if len(s) <= limit:
        return s
    cut = s[:limit].rsplit(" ", 1)[0].rstrip()
    return (cut or s[:limit].rstrip()) + "…"


_TAG_RE = re.compile(r"<[^>]+>")


def _strip_html(text: str | None) -> str:
    """Remove HTML tags and decode entities (&amp; -> &). Plain text only."""
    return html.unescape(_TAG_RE.sub(" ", text or ""))


def _iso_from_epoch(value: object) -> str:
    """Unix seconds -> 'YYYY-MM-DD' (UTC), or '' if not a number."""
    try:
        return datetime.fromtimestamp(float(value), tz=timezone.utc).strftime("%Y-%m-%d")  # type: ignore[arg-type]
    except (TypeError, ValueError, OverflowError, OSError):
        return ""


def _int(value: object) -> int:
    """Best-effort int (0 for missing/garbage)."""
    try:
        return int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 0


# ---- Source 1: Reddit --------------------------------------------------------
_REDDIT_OAUTH_URL = (
    "https://oauth.reddit.com/r/jobs+cscareerquestions+careerguidance+resumes+"
    "ITCareerQuestions/top"
)


def _reddit_token() -> str | None:
    """Application-only OAuth token from Reddit's official API, if the owner
    put free app credentials in backend/.env (REDDIT_CLIENT_ID /
    REDDIT_CLIENT_SECRET). Reddit blocks logged-out JSON from many IPs, so
    this is the reliable path. Credentials are never logged or returned."""
    cid = os.environ.get("REDDIT_CLIENT_ID", "").strip()
    secret = os.environ.get("REDDIT_CLIENT_SECRET", "").strip()
    if not cid or not secret:
        return None
    resp = requests.post(
        "https://www.reddit.com/api/v1/access_token",
        auth=(cid, secret),
        data={"grant_type": "client_credentials"},
        headers=_REDDIT_HEADERS,
        timeout=_REDDIT_TIMEOUT,
    )
    resp.raise_for_status()
    return (resp.json() or {}).get("access_token") or None


def _fetch_reddit() -> list[dict]:
    """One request: today's top posts across the career subreddits."""
    token = _reddit_token()
    if token:
        url = _REDDIT_OAUTH_URL
        headers = {**_REDDIT_HEADERS, "Authorization": f"bearer {token}"}
    else:
        url, headers = _REDDIT_URL, _REDDIT_HEADERS
    resp = requests.get(
        url,
        params={"t": "day", "limit": 40},
        headers=headers,
        timeout=_REDDIT_TIMEOUT,
    )
    resp.raise_for_status()
    children = ((resp.json() or {}).get("data") or {}).get("children") or []

    items: list[dict] = []
    for child in children:
        post = (child or {}).get("data") if isinstance(child, dict) else None
        if not isinstance(post, dict):
            continue
        if post.get("over_18") or post.get("stickied"):
            continue
        title = html.unescape((post.get("title") or "").strip())
        permalink = post.get("permalink") or ""
        subreddit = post.get("subreddit") or ""
        author = post.get("author") or ""
        if not title or not permalink or not subreddit:
            continue
        has_author = bool(author) and author != "[deleted]"
        items.append(
            {
                "title": title,
                "url": "https://www.reddit.com" + permalink,
                "author": ("u/" + author) if has_author else "Reddit user",
                "author_url": (
                    "https://www.reddit.com/user/" + author
                    if has_author
                    else "https://www.reddit.com/r/" + subreddit
                ),
                "source": "Reddit · r/" + subreddit,
                "source_url": "https://www.reddit.com/r/" + subreddit,
                "description": _trim(html.unescape(post.get("selftext") or ""), 180),
                "published": _iso_from_epoch(post.get("created_utc")),
                "meta": f"{_int(post.get('score'))} upvotes · {_int(post.get('num_comments'))} comments",
                "cover_image": None,
            }
        )
    return items


# ---- Source 2: Hacker News (Algolia) ----------------------------------------
def _fetch_hn() -> list[dict]:
    """Recent (48h) HN stories about the job market, deduped, best first."""
    since = int(time.time()) - 172800
    hits_by_id: dict[str, dict] = {}
    failures = 0
    for q in _HN_QUERIES:
        try:
            resp = requests.get(
                _HN_SEARCH_URL,
                params={
                    "tags": "story",
                    "query": q,
                    "numericFilters": f"created_at_i>{since},points>3",
                    "hitsPerPage": 20,
                    # Match the words in the TITLE only, exactly (no fuzzy
                    # "Hiding" ~ "hiring" matches), to keep the feed on-topic.
                    "restrictSearchableAttributes": "title",
                    "typoTolerance": "false",
                },
                headers=_HEADERS,
                timeout=_TIMEOUT,
            )
            resp.raise_for_status()
            hits = (resp.json() or {}).get("hits") or []
        except Exception:  # noqa: BLE001 - one query failing shouldn't sink HN
            failures += 1
            continue
        for hit in hits:
            if isinstance(hit, dict) and hit.get("objectID"):
                hits_by_id.setdefault(str(hit["objectID"]), hit)
    if failures == len(_HN_QUERIES):
        raise RuntimeError("all Hacker News queries failed")

    items: list[dict] = []
    for object_id, hit in hits_by_id.items():
        title = html.unescape((hit.get("title") or "").strip())
        if not title:
            continue
        author = hit.get("author") or ""
        items.append(
            {
                "title": title,
                "url": "https://news.ycombinator.com/item?id=" + object_id,
                "author": author or "HN user",
                "author_url": (
                    "https://news.ycombinator.com/user?id=" + author
                    if author
                    else "https://news.ycombinator.com"
                ),
                "source": "Hacker News",
                "source_url": "https://news.ycombinator.com",
                "description": _trim(_strip_html(hit.get("story_text")), 180),
                "published": (hit.get("created_at") or "")[:10],
                "meta": f"{_int(hit.get('points'))} points · {_int(hit.get('num_comments'))} comments",
                "cover_image": None,
                "_rank": _int(hit.get("points")),
            }
        )
    items.sort(key=lambda s: s["_rank"], reverse=True)
    for s in items:
        s.pop("_rank", None)
    return items


# ---- Source 3: dev.to --------------------------------------------------------
def _map_devto(a: dict) -> dict | None:
    """Turn one dev.to article into our story shape (or None if unusable)."""
    url = a.get("url")
    title = a.get("title")
    if not url or not title:
        return None
    user = a.get("user") or {}
    username = user.get("username") or ""
    minutes = a.get("reading_time_minutes")
    return {
        "title": title,
        "url": url,
        "author": user.get("name") or username or "dev.to author",
        "author_url": ("https://dev.to/" + username) if username else "https://dev.to",
        "source": "dev.to",
        "source_url": "https://dev.to",
        "description": _trim(a.get("description")),
        "published": (a.get("published_at") or "")[:10] or a.get("readable_publish_date") or "",
        "meta": f"{minutes} min read" if isinstance(minutes, int) else None,
        "cover_image": a.get("cover_image") or a.get("social_image"),
        "reading_minutes": minutes if isinstance(minutes, int) else None,
    }


def _fetch_devto() -> list[dict]:
    """Popular career / jobsearch / resume articles from the last week."""
    items: list[dict] = []
    seen: set[str] = set()
    failures = 0
    for tag in _DEVTO_TAGS:
        try:
            resp = requests.get(
                _DEVTO_URL,
                params={"tag": tag, "per_page": 12, "top": "7"},
                headers=_HEADERS,
                timeout=_TIMEOUT,
            )
            resp.raise_for_status()
            articles = resp.json()
        except Exception:  # noqa: BLE001 - one tag failing shouldn't sink dev.to
            failures += 1
            continue
        if not isinstance(articles, list):
            continue
        for article in articles:
            if not isinstance(article, dict):
                continue
            story = _map_devto(article)
            if story is None or story["url"] in seen:
                continue
            seen.add(story["url"])
            items.append(story)
    if failures == len(_DEVTO_TAGS):
        raise RuntimeError("all dev.to requests failed")
    return items


# ---- Seen-history file (never repeat within 14 days) -------------------------
def _load_seen() -> dict[str, str]:
    """Read url -> 'YYYY-MM-DD'. Missing or corrupt file -> empty (start fresh)."""
    try:
        raw = json.loads(_SEEN_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(raw, dict):
        return {}
    return {k: v for k, v in raw.items() if isinstance(k, str) and isinstance(v, str)}


def _save_seen(seen: dict[str, str]) -> None:
    """Atomically write the history file (temp file in the same dir + os.replace)."""
    _DATA_DIR.mkdir(parents=True, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=".stories_seen.", suffix=".tmp", dir=_DATA_DIR)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(seen, fh, indent=1, sort_keys=True)
        os.replace(tmp_path, _SEEN_FILE)
    except Exception:
        try:
            os.remove(tmp_path)
        except OSError:
            pass
        raise


def _days_ago(day: str, today: date) -> int | None:
    """How many days before `today` the 'YYYY-MM-DD' string is (None if invalid)."""
    try:
        return (today - date.fromisoformat(day)).days
    except ValueError:
        return None


def _recently_shown(seen: dict[str, str], today_str: str) -> set[str]:
    """URLs shown on an EARLIER day within the repeat window (today's are allowed)."""
    today = date.fromisoformat(today_str)
    blocked: set[str] = set()
    for url, day in seen.items():
        if day == today_str:
            continue
        ago = _days_ago(day, today)
        if ago is not None and 0 <= ago < _REPEAT_WINDOW_DAYS:
            blocked.add(url)
    return blocked


def _prune(seen: dict[str, str], today_str: str) -> dict[str, str]:
    """Drop entries older than the repeat window (and unreadable dates)."""
    today = date.fromisoformat(today_str)
    kept: dict[str, str] = {}
    for url, day in seen.items():
        ago = _days_ago(day, today)
        if ago is not None and ago < _REPEAT_WINDOW_DAYS:
            kept[url] = day
    return kept


# ---- Building the daily feed -------------------------------------------------
def _interleave(groups: list[list[dict]], limit: int) -> list[dict]:
    """Round-robin across sources so the grid isn't all one source."""
    out: list[dict] = []
    i = 0
    while len(out) < limit and any(i < len(g) for g in groups):
        for g in groups:
            if i < len(g) and len(out) < limit:
                out.append(g[i])
        i += 1
    return out


def _sources_payload(ok: dict[str, bool]) -> list[dict]:
    return [
        {"name": "Reddit", "url": "https://www.reddit.com", "ok": ok.get("Reddit", False)},
        {"name": "Hacker News", "url": "https://news.ycombinator.com", "ok": ok.get("Hacker News", False)},
        {"name": "dev.to", "url": "https://dev.to", "ok": ok.get("dev.to", False)},
    ]


def _payload(tip: str, today: str, stories: list[dict], sources: list[dict]) -> dict:
    return {
        "tip_of_the_day": tip,
        "stories": stories,
        "source": _SOURCE_LIST,
        "source_url": "",
        "sources": sources,
        "updated_for": today,
    }


def _build_feed(today: str) -> tuple[list[dict], dict[str, bool], dict[str, str]]:
    """Fetch every source independently, filter recently shown, pick + mix."""
    fetchers = [
        ("Reddit", _fetch_reddit, _MAX_REDDIT),
        ("Hacker News", _fetch_hn, _MAX_HN),
        ("dev.to", _fetch_devto, _MAX_DEVTO),
    ]
    seen = _load_seen()
    blocked = _recently_shown(seen, today)

    ok: dict[str, bool] = {}
    errors: dict[str, str] = {}
    chosen_urls: set[str] = set()
    groups: list[list[dict]] = []
    for name, fetch, cap in fetchers:
        try:
            candidates = fetch()
            ok[name] = True
        except Exception as exc:  # noqa: BLE001 - one source must not break others
            ok[name] = False
            errors[name] = str(exc)[:120]
            groups.append([])
            continue
        picked: list[dict] = []
        for item in candidates:
            url = item.get("url")
            if not url or url in blocked or url in chosen_urls:
                continue
            chosen_urls.add(url)
            picked.append(item)
            if len(picked) >= cap:
                break
        groups.append(picked)

    stories = _interleave(groups, _MAX_TOTAL)

    if stories:
        # Chosen URLs are never "blocked", so any existing entry is either today's
        # or older than the window — either way, today is now its shown date.
        for s in stories:
            seen[s["url"]] = today
        try:
            _save_seen(_prune(seen, today))
        except Exception:  # noqa: BLE001 - history is best-effort, feed still works
            pass
    return stories, ok, errors


def get_stories() -> dict:
    """
    Return the daily community job-market feed. Shape:
        {
          "tip_of_the_day": str,
          "stories": [ ...up to 14 items... ],
          "source": "Reddit, Hacker News, dev.to",
          "source_url": "",
          "sources": [{"name", "url", "ok"}, ...],
          "updated_for": "<YYYY-MM-DD UTC>",
          "error"?: "<only when ALL sources failed>"
        }
    Each item: title, url, author, author_url, source, source_url, description,
    published, meta, cover_image (may be None), reading_minutes (dev.to only).

    Never raises.
    """
    today = _today_utc()
    tip = _tip_for_today()
    try:
        with _lock:
            cached = _cache.get("data")
            if _cache.get("date") == today and isinstance(cached, list) and cached:
                return _payload(tip, today, cached, _cache.get("sources") or _sources_payload({}))  # type: ignore[arg-type]

            # Recent total failure today? Serve that answer instead of re-hitting sources.
            last_at = _last_fail.get("at")
            if (
                _last_fail.get("date") == today
                and isinstance(last_at, float)
                and time.monotonic() - last_at < _RETRY_AFTER_FAIL_SECONDS
                and isinstance(_last_fail.get("payload"), dict)
            ):
                return dict(_last_fail["payload"])  # type: ignore[arg-type]

            stories, ok, errors = _build_feed(today)
            sources = _sources_payload(ok)
            payload = _payload(tip, today, stories, sources)

            if stories:
                _cache["date"] = today
                _cache["data"] = stories
                _cache["sources"] = sources
                return payload

            if not any(ok.values()):
                detail = "; ".join(f"{k}: {v}" for k, v in errors.items())
                payload["error"] = f"Could not load community posts ({detail})"[:300]
            _last_fail.update({"at": time.monotonic(), "date": today, "payload": payload})
            return payload
    except Exception as exc:  # noqa: BLE001 - endpoint must never raise
        return {
            **_payload(tip, today, [], _sources_payload({})),
            "error": f"Could not load community posts: {exc}"[:200],
        }
