"""
One middleware in front of every endpoint. In order:

1. Who is this? The session cookie -> the signed-in user (or a guest, counted by IP hash).
2. CSRF: a request that changes something AND carries a live session must send X-CSRF-Token.
3. /admin/*: only with a live owner admin session (the admin router checks again).
4. Maintenance mode: everything except sign-in, account, config and admin answers 503 (the owner still gets through).
5. Features: the endpoint's feature must be switched on, and a metered feature is reserved in the usage
   ledger BEFORE the endpoint runs; it is charged only if the endpoint succeeds (status < 400).
6. Counters for the admin panel.

Database work runs in a worker thread so the event loop never waits on SQLite.
"""
from __future__ import annotations

import hashlib
import json
import re
import time
import uuid

from anyio import to_thread

from . import entitlements, keys, metrics, observability, sessions, settings
from .entitlements import Denied

SAFE = {"GET", "HEAD", "OPTIONS"}
CSRF_EXEMPT = {"/billing/webhook", "/billing/cashfree/webhook"}          # signed by the provider instead
MAINTENANCE_OPEN = ("/health", "/auth/", "/me", "/config/public", "/admin", "/billing/webhook", "/billing/cashfree/webhook")
GUEST_COOKIE = "landed_guest"
GUEST_RE = re.compile(r"^[A-Za-z0-9_-]{22}\.[0-9a-f]{16}$")


def _guest_id(raw: str | None) -> str | None:
    """The browser's guest id, only if the server signed it (a made-up value counts as no cookie)."""
    if not raw or not GUEST_RE.match(raw):
        return None
    gid, sig = raw.split(".")
    return gid if keys.same(sig, keys.keyed("guest-cookie", gid)[:16]) else None


def _new_guest_cookie() -> tuple[str, bytes]:
    import secrets
    gid = secrets.token_urlsafe(16)
    value = f"{gid}.{keys.keyed('guest-cookie', gid)[:16]}"
    return gid, sessions.cookie(GUEST_COOKIE, value, 365 * 86400).encode()


IDEM_RE = re.compile(r"^[A-Za-z0-9_.:-]{8,100}$")
MAX_BODY = 12 * 1024 * 1024


def _json(status: int, body: dict, extra: list | None = None):
    data = json.dumps(body).encode()
    return {"type": "http.response.start", "status": status,
            "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(data)).encode()),
                        (b"cache-control", b"no-store"), *(extra or [])]}, {"type": "http.response.body", "body": data}


async def _respond(send, status: int, body: dict, extra: list | None = None) -> None:
    start, msg = _json(status, body, extra)
    await send(start)
    await send(msg)


def _group(feature: str | None, path: str) -> str:
    if feature:
        return feature
    if path.startswith("/admin"):
        return "admin"
    if path.startswith(("/auth", "/me", "/billing", "/config")):
        return path.split("/")[1]
    return "other"


class SaasGate:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] == "OPTIONS":
            return await self.app(scope, receive, send)
        t0 = time.perf_counter()
        method, path = scope["method"], scope["path"].rstrip("/") or "/"
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers", [])}
        rid = observability.request_id(headers.get("x-request-id"))
        rid_token = observability.REQUEST_ID.set(rid)
        outer_send = send

        async def send(msg):  # every response, including the gate's own refusals, carries the request id
            if msg["type"] == "http.response.start":
                msg = {**msg, "headers": [*msg.get("headers", []), (b"x-request-id", rid.encode())]}
            await outer_send(msg)

        try:
            return await self._handle(scope, receive, send, t0, method, path, headers)
        finally:
            observability.REQUEST_ID.reset(rid_token)

    async def _handle(self, scope, receive, send, t0, method, path, headers):
        cookies = sessions.parse_cookies(headers.get("cookie", ""))
        ip = (scope.get("client") or ("unknown",))[0]

        found = await to_thread.run_sync(sessions.resolve, cookies.get(sessions.USER_COOKIE), "user")
        user = found[1] if found else None
        admin = None
        if path.startswith("/admin") and user:
            got = await to_thread.run_sync(sessions.resolve, cookies.get(sessions.ADMIN_COOKIE), "admin")
            admin = got[1] if got and got[1]["id"] == user["id"] else None
        state = scope.setdefault("state", {})
        state.update(user=user, admin=admin, ip=ip, user_agent=headers.get("user-agent", ""),
                     admin_token=cookies.get(sessions.ADMIN_COOKIE), user_token=cookies.get(sessions.USER_COOKIE))

        if method not in SAFE and path not in CSRF_EXEMPT and (found or admin):
            if not keys.same(headers.get("x-csrf-token"), cookies.get(sessions.CSRF_COOKIE)):
                metrics.incr("security", "csrf_rejected")
                return await _respond(send, 403, {"detail": "Your session needs a refresh. Please reload the page.",
                                                  "code": "csrf"})

        if path.startswith("/admin") and not admin:
            metrics.incr("security", "admin_denied")
            code = 401 if not user else 403
            return await _respond(send, code, {"detail": "Owner sign-in required.", "code": "admin_required"})

        maint = await to_thread.run_sync(settings.get, "maintenance")
        if maint["enabled"] and not path.startswith(MAINTENANCE_OPEN) and not sessions.is_owner(user):
            return await _respond(send, 503, {"detail": maint["message"], "code": "maintenance"}, [(b"retry-after", b"300")])

        # Guests get a signed, random, first-party id cookie the first time they use a feature: it counts their
        # allowance per browser. No fingerprinting; the IP is only used as a whole-network ceiling.
        browser_id = None if user else _guest_id(cookies.get(GUEST_COOKIE))
        state["guest_id"] = browser_id          # /me/usage must count the same subject the gate charges
        feature = settings.feature_for(method, path)
        set_guest = None
        if feature and not user and not browser_id and settings.get("guests")["cookie_identity"]:
            browser_id, set_guest = _new_guest_cookie()     # this request already counts for the new id
        reservation = None
        if feature:
            body = b""
            if method not in SAFE:
                chunks, size, more = [], 0, True
                while more:
                    msg = await receive()
                    if msg["type"] == "http.disconnect":
                        return
                    chunk = msg.get("body", b"")
                    size += len(chunk)
                    if size > MAX_BODY:
                        return await _respond(send, 413, {"detail": "This request is too big.", "code": "too_big"})
                    chunks.append(chunk)
                    more = msg.get("more_body", False)
                body = b"".join(chunks)
                sent = False

                async def buffered():  # hand the buffered body to the endpoint
                    nonlocal sent
                    if not sent:
                        sent = True
                        return {"type": "http.request", "body": body, "more_body": False}
                    return {"type": "http.disconnect"}
                receive = buffered

            ident = entitlements.for_user(user) if user else entitlements.guest(ip, browser_id)
            idem = headers.get("idempotency-key", "")
            idem = idem if IDEM_RE.match(idem) else "auto:" + uuid.uuid4().hex
            fingerprint = keys.keyed("req", f"{method} {path} {hashlib.sha256(body).hexdigest()}")
            try:
                reservation = await to_thread.run_sync(entitlements.reserve, ident, feature, idem, fingerprint)
            except Denied as d:
                metrics.incr("quota_denied", f"{feature}:{d.code}")
                return await _respond(send, d.status, d.body(), [(b"set-cookie", set_guest)] if set_guest else None)

        status = 500

        async def send_wrapper(msg):
            nonlocal status
            if msg["type"] == "http.response.start":
                status = msg["status"]
                if set_guest:
                    msg = {**msg, "headers": [*msg.get("headers", []), (b"set-cookie", set_guest)]}
            await send(msg)

        token = entitlements.CURRENT.set(reservation)
        from .. import llm
        ai_token = llm.call_context.set({"feature": feature, "user_id": user["id"] if user else None,   # 10J: no text
                                         "owner": bool(user and sessions.is_owner(user))})
        failed = None
        try:
            await self.app(scope, receive, send_wrapper)
        except Exception as exc:
            failed = type(exc).__name__
            raise
        finally:
            if failed or status >= 500:
                observability.server_error(method, path, status, failed, (time.perf_counter() - t0) * 1000)
            entitlements.CURRENT.reset(token)
            llm.call_context.reset(ai_token)
            if reservation is not None:
                await to_thread.run_sync(entitlements.finish, reservation, status < 400)
                if reservation.id is not None and not reservation.replay and status < 400:
                    metrics.incr("usage", feature)
                elif reservation.id is not None and not reservation.replay:
                    metrics.incr("usage_failed", f"{feature}:{status}")     # given back, not charged
            if not path.startswith("/health"):
                ms = (time.perf_counter() - t0) * 1000
                group = _group(feature, path)
                metrics.incr("http", f"{group}:{status // 100}xx", 1, ms)
                metrics.latency(group, ms)
            if user:
                metrics.active(user["id"])
