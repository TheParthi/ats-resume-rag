"""
Sign-in sessions and the owner check.

- A session is a random 256-bit token in an HttpOnly cookie; the database keeps only its SHA-256, so a
  leaked database copy cannot be used to sign in. Every sign-in gets a new token (no session fixation).
- Two kinds: 'user' (normal, 30 days, ends after 7 idle days) and 'admin' (owner only, a few hours,
  ends after 30 idle minutes). Both lengths come from the admin settings.
- CSRF: requests that change something and carry a valid session must send the X-CSRF-Token header
  equal to the landed_csrf cookie (a page on another site can't read that cookie, so it can't forge the header).
- The owner is ONE Google account, fixed on the server: OWNER_GOOGLE_SUB in .env, or set once from the
  server's shell with `python -m app.saas.owner claim <email>`. Nothing a browser sends can change it.
"""
from __future__ import annotations

import os
import secrets
import time

from . import db, keys, settings

USER_COOKIE, ADMIN_COOKIE, CSRF_COOKIE, OAUTH_COOKIE = "landed_session", "landed_admin", "landed_csrf", "landed_oauth"
TOUCH_EVERY = 60


def app_base() -> str:
    return os.environ.get("APP_BASE_URL", "http://localhost:5173").rstrip("/")


def secure_cookies() -> bool:
    return app_base().startswith("https://")


def owner_sub() -> str | None:
    env = os.environ.get("OWNER_GOOGLE_SUB", "").strip()
    if env:
        return env
    row = db.one("SELECT value FROM settings WHERE key = 'owner_sub'")
    return row["value"].strip('"') if row else None


def is_owner(user: dict | None) -> bool:
    sub = owner_sub()
    return bool(user and sub and user.get("status") == "active" and keys.same(user.get("google_sub"), sub))


def create(user_id: int, kind: str, ip: str, user_agent: str) -> tuple[str, float]:
    auth = settings.get("auth")
    if kind == "admin":
        ttl, idle = auth["admin_session_minutes"] * 60, auth["admin_idle_minutes"] * 60
    else:
        ttl, idle = auth["session_days"] * 86400, auth["idle_days"] * 86400
    token, now = secrets.token_urlsafe(32), time.time()
    with db.tx() as c:
        c.execute("INSERT INTO sessions (token_hash, user_id, kind, created_at, last_seen_at, expires_at, idle_seconds, "
                  "ip_hash, user_agent) VALUES (?,?,?,?,?,?,?,?,?)",
                  (keys.token_hash(token), user_id, kind, now, now, now + ttl, idle,
                   keys.keyed("ip", ip), (user_agent or "")[:200]))
    return token, ttl


def resolve(token: str | None, kind: str, now: float | None = None) -> tuple[dict, dict] | None:
    """(session, user) for a live session of this kind, else None."""
    if not token or len(token) > 100:
        return None
    now = time.time() if now is None else now
    row = db.one("SELECT s.*, u.id AS uid FROM sessions s JOIN users u ON u.id = s.user_id WHERE s.token_hash = ? AND s.kind = ?",
                 (keys.token_hash(token), kind))
    if not row or row["revoked_at"] or row["expires_at"] <= now or row["last_seen_at"] + row["idle_seconds"] <= now:
        return None
    user = db.one("SELECT * FROM users WHERE id = ?", (row["user_id"],))
    if not user or user["status"] != "active":
        return None
    if kind == "admin" and not is_owner(user):
        return None
    if now - row["last_seen_at"] > TOUCH_EVERY:
        with db.tx() as c:
            c.execute("UPDATE sessions SET last_seen_at = ? WHERE token_hash = ?", (now, row["token_hash"]))
            c.execute("UPDATE users SET last_seen_at = ? WHERE id = ?", (now, user["id"]))
    return row, user


def revoke(token: str | None) -> None:
    if token:
        with db.tx() as c:
            c.execute("UPDATE sessions SET revoked_at = ? WHERE token_hash = ? AND revoked_at IS NULL",
                      (time.time(), keys.token_hash(token)))


def revoke_all(user_id: int, kind: str | None = None) -> int:
    with db.tx() as c:
        q = "UPDATE sessions SET revoked_at = ? WHERE user_id = ? AND revoked_at IS NULL"
        args: tuple = (time.time(), user_id)
        if kind:
            q, args = q + " AND kind = ?", args + (kind,)
        return c.execute(q, args).rowcount


def cookie(name: str, value: str, max_age: int, http_only: bool = True, same_site: str = "Lax") -> str:
    parts = [f"{name}={value}", "Path=/", f"Max-Age={max_age}", f"SameSite={same_site}"]
    if http_only:
        parts.append("HttpOnly")
    if secure_cookies():
        parts.append("Secure")
    return "; ".join(parts)


def clear(name: str) -> str:
    return cookie(name, "", 0)


def parse_cookies(header: str) -> dict[str, str]:
    out = {}
    for part in (header or "").split(";"):
        if "=" in part:
            k, v = part.split("=", 1)
            out.setdefault(k.strip(), v.strip())
    return out


def public_user(user: dict) -> dict:
    return {"id": user["id"], "email": user["email"], "name": user["name"], "picture": user["picture"],
            "created_at": user["created_at"], "is_owner": is_owner(user)}
