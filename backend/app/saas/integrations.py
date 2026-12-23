"""
Third-party API keys, managed by the owner from /admin instead of the server's .env.

- Write-only: once saved, a key is never sent back to any browser, only its last 4 characters.
- Encrypted at rest (Fernet = AES-128-CBC + HMAC-SHA256) with a key derived from APP_SECRET, so a copy of
  the database alone does not reveal them. If APP_SECRET changes, saved keys can't be decrypted and the
  panel says so (enter them again).
- A key saved here overrides the same name in .env; removing it falls back to the .env value.
- The app's modules read keys from the environment at call time, so a change applies to the next call.
- Google sign-in keys are NOT here on purpose: they are needed to sign in to /admin in the first place.
- Every change is audited (name only, never the value).
"""
from __future__ import annotations

import base64
import hashlib
import os
import threading
import time

import requests
from cryptography.fernet import Fernet, InvalidToken

from . import db, keys

# name -> (label, group, secret?)
KEYS: dict[str, tuple[str, str, bool]] = {
    "GROQ_API_KEY": ("Groq API key", "groq", True),
    "GEMINI_API_KEY": ("Gemini API key", "gemini", True),
    "RAZORPAY_KEY_ID": ("Razorpay key id", "razorpay", False),
    "RAZORPAY_KEY_SECRET": ("Razorpay key secret", "razorpay", True),
    "RAZORPAY_WEBHOOK_SECRET": ("Razorpay webhook secret", "razorpay", True),
    # 10J: Cashfree PG. Test (sandbox) and live credentials are separate names, so they can never be mixed up.
    "CASHFREE_TEST_APP_ID": ("Cashfree TEST app id (sandbox)", "cashfree", False),
    "CASHFREE_TEST_SECRET_KEY": ("Cashfree TEST secret key (sandbox)", "cashfree", True),
    "CASHFREE_LIVE_APP_ID": ("Cashfree LIVE app id", "cashfree", False),
    "CASHFREE_LIVE_SECRET_KEY": ("Cashfree LIVE secret key", "cashfree", True),
    "JSEARCH_API_KEY": ("JSearch (RapidAPI) key", "jsearch", True),
    "JSEARCH_MONTHLY_BUDGET": ("JSearch calls per month", "jsearch", False),
    "ADZUNA_APP_ID": ("Adzuna app id", "adzuna", False),
    "ADZUNA_APP_KEY": ("Adzuna app key", "adzuna", True),
    "JOOBLE_API_KEY": ("Jooble API key", "jooble", True),
    "CAREERJET_API_KEY": ("Careerjet API key", "careerjet", True),
    "CAREERJET_AFFID": ("Careerjet affiliate id", "careerjet", False),
    "REDDIT_CLIENT_ID": ("Reddit client id (career stories)", "reddit", False),
    "REDDIT_CLIENT_SECRET": ("Reddit client secret", "reddit", True),
    # The SEPARATE Gmail OAuth client (send permission). Never the Google sign-in client.
    "GMAIL_CLIENT_ID": ("Gmail OAuth client id", "gmail", False),
    "GMAIL_CLIENT_SECRET": ("Gmail OAuth client secret", "gmail", True),
    "GMAIL_REDIRECT_URI": ("Gmail redirect URI (ends in /auth/gmail/callback)", "gmail", False),
    # Contact intelligence (C0/C1). Backend only; never sent to a browser.
    "HUNTER_API_KEY": ("Hunter.io API key", "hunter", True),
    "APOLLO_API_KEY": ("Apollo.io API key", "apollo", True),
    "HEADCOUNT_API_KEY": ("Headcount Labs API key", "headcount", True),
}
GROUPS = {"groq": "Groq (AI, primary)", "gemini": "Google Gemini (AI, fallback)", "razorpay": "Razorpay (payments)",
          "cashfree": "Cashfree (payments)",
          "jsearch": "JSearch (job search)", "adzuna": "Adzuna (job search)", "jooble": "Jooble (job search)",
          "careerjet": "Careerjet (job search)", "reddit": "Reddit (career stories)",
          "gmail": "Gmail (users connect their own Gmail to send)",
          "hunter": "Hunter.io (recruiter and HR business emails)", "apollo": "Apollo.io (extra contact search)", "headcount": "Headcount Labs (jobs and companies)"}

_env_original: dict[str, str | None] = {}
_lock = threading.Lock()
_broken: set[str] = set()


def _fernet() -> Fernet:
    k = hashlib.sha256(b"landed-integrations:" + keys.secret()).digest()
    return Fernet(base64.urlsafe_b64encode(k))


def _remember_env() -> None:
    with _lock:
        for name in KEYS:
            _env_original.setdefault(name, os.environ.get(name))


def _set_env(name: str, value: str | None) -> None:
    if value:
        os.environ[name] = value
    else:
        orig = _env_original.get(name)
        if orig is None:
            os.environ.pop(name, None)
        else:
            os.environ[name] = orig


def load_all() -> None:
    """At start-up: put every saved key into this process's environment."""
    _remember_env()
    rows = db.all_("SELECT name, ciphertext FROM integration_keys")
    f = _fernet()
    for r in rows:
        if r["name"] not in KEYS:
            continue
        try:
            _set_env(r["name"], f.decrypt(r["ciphertext"].encode()).decode())
            _broken.discard(r["name"])
        except InvalidToken:
            _broken.add(r["name"])


def save(name: str, value: str, actor: int | None) -> None:
    if name not in KEYS:
        raise KeyError(name)
    value = value.strip()
    if not value or len(value) > 500 or any(c in value for c in "\r\n\t "):
        raise ValueError("The value must be one line, without spaces, up to 500 characters.")
    if name == "JSEARCH_MONTHLY_BUDGET" and not value.isdigit():
        raise ValueError("Calls per month must be a whole number.")
    _remember_env()
    token = _fernet().encrypt(value.encode()).decode()
    with db.tx() as c:
        c.execute("INSERT INTO integration_keys (name, ciphertext, last4, updated_at, updated_by) VALUES (?,?,?,?,?) "
                  "ON CONFLICT(name) DO UPDATE SET ciphertext=excluded.ciphertext, last4=excluded.last4, "
                  "updated_at=excluded.updated_at, updated_by=excluded.updated_by",
                  (name, token, value[-4:] if len(value) >= 8 else "", time.time(), actor))
    _set_env(name, value)
    _broken.discard(name)


def remove(name: str) -> bool:
    if name not in KEYS:
        raise KeyError(name)
    _remember_env()
    with db.tx() as c:
        n = c.execute("DELETE FROM integration_keys WHERE name = ?", (name,)).rowcount
    _set_env(name, None)
    _broken.discard(name)
    return bool(n)


def status() -> list[dict]:
    _remember_env()
    saved = {r["name"]: r for r in db.all_("SELECT name, last4, updated_at FROM integration_keys")}
    out = []
    for name, (label, group, secret) in KEYS.items():
        s = saved.get(name)
        env_has = bool((_env_original.get(name) or "").strip())
        if s and name not in _broken:
            source = "admin"
        elif s:
            source = "unreadable"
        else:
            source = "env" if env_has else "none"
        shown = None
        if not secret and source in ("admin", "env"):
            shown = os.environ.get(name, "")
        out.append({"name": name, "label": label, "group": group, "group_label": GROUPS[group], "secret": secret,
                    "source": source, "last4": s["last4"] if s else None, "value": shown,
                    "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(s["updated_at"])) if s else None})
    return out


def test(group: str) -> dict:
    """A cheap, read-only call that proves the keys work. Never spends AI tokens or money."""
    needed = {"groq": ["GROQ_API_KEY"], "gemini": ["GEMINI_API_KEY"], "razorpay": ["RAZORPAY_KEY_ID", "RAZORPAY_KEY_SECRET"],
              "hunter": ["HUNTER_API_KEY"], "headcount": ["HEADCOUNT_API_KEY"]}
    missing = [k for k in needed.get(group, []) if not os.environ.get(k, "").strip()
               and not (k == "GEMINI_API_KEY" and os.environ.get("GOOGLE_API_KEY", "").strip())]
    if missing:
        return {"ok": False, "detail": f"Not set: {', '.join(missing)}."}
    try:
        if group == "groq":
            r = requests.get("https://api.groq.com/openai/v1/models",
                             headers={"Authorization": f"Bearer {os.environ.get('GROQ_API_KEY', '')}"}, timeout=10)
        elif group == "gemini":
            r = requests.get("https://generativelanguage.googleapis.com/v1beta/models",
                             params={"key": os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY", "")}, timeout=10)
        elif group == "razorpay":
            r = requests.get("https://api.razorpay.com/v1/orders", params={"count": 1}, timeout=10,
                             auth=(os.environ.get("RAZORPAY_KEY_ID", ""), os.environ.get("RAZORPAY_KEY_SECRET", "")))
        elif group == "cashfree":      # 10J: reading an order id that can't exist: 404 = keys accepted, 401 = refused
            from . import cashfree, settings as _settings
            mode = _settings.get("billing")["mode"]
            app_id, secret = cashfree.creds(mode)
            if not (app_id and secret):
                return {"ok": False, "detail": f"Not set: the Cashfree {mode.upper()} app id and secret key."}
            r = requests.get(f"{cashfree.BASES[mode]}/orders/landed_connection_test_0", timeout=10,
                             headers={"x-client-id": app_id, "x-client-secret": secret, "x-api-version": cashfree.API_VERSION})
            if r.status_code in (200, 404):
                return {"ok": True, "detail": f"Accepted ({mode} mode)."}
        elif group == "hunter":        # /v2/account costs no credits
            r = requests.get("https://api.hunter.io/v2/account", headers={"X-API-KEY": os.environ.get("HUNTER_API_KEY", "")}, timeout=10)
        elif group == "headcount":     # /v1/jobs/count is free (charges 0 records)
            r = requests.get("https://api.headcountlabs.com/v1/jobs/count", params={"country": "IN"},
                             headers={"Authorization": f"Bearer {os.environ.get('HEADCOUNT_API_KEY', '')}"}, timeout=10)
        else:
            return {"ok": None, "detail": "No safe test call for this service; it is checked when it is used."}
    except requests.RequestException as exc:
        return {"ok": False, "detail": f"Could not reach the service ({type(exc).__name__})."}
    if r.status_code == 200:
        mode = ""
        if group == "razorpay":
            kid = os.environ.get("RAZORPAY_KEY_ID", "")
            mode = (" (test mode)" if kid.startswith("rzp_test_") else " (LIVE mode)" if kid.startswith("rzp_live_")
                    else " (mode unknown: the key id doesn't start with rzp_test_ or rzp_live_)")
        return {"ok": True, "detail": f"Accepted{mode}."}
    return {"ok": False, "detail": f"Refused with HTTP {r.status_code}. Check the key."}
