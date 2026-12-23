"""
Download my data (Phase 10G): GET /me/export returns everything the server holds about the signed-in user as one
JSON file. Format documented in FORMAT below and in docs (landed-phase10g report).

Safety rules:
- Only the signed-in user's own rows. Every table is read by an explicit WHERE on that user's id (or, for child
  tables, on ids that belong to that user). No table is read "in full".
- Every table in the database must be classified here: exported (TABLES) or deliberately left out (NOT_EXPORTED,
  with the reason). A test fails if a new table appears in neither, so a future table can't leak or be forgotten.
- Secret or internal columns are removed by name (OMIT): session token hashes, Gmail OAuth tokens, approval hashes,
  idempotency keys, IP hashes, request fingerprints, internal pseudonyms.
- Built in memory and streamed once; nothing is written to disk, so there is no temporary file to expire or leak.
- No third-party call is made. The audit log records only that an export happened (no contents).
- Gmail-derived data is whatever is currently stored: disconnecting Gmail or deleting the account already removes
  it, so it cannot reappear in an export. ?gmail_bodies=0 leaves the email body texts out.
- Resumes, the resume builder and the local job tracker live in the user's BROWSER, not on the server; the file says
  so (they are exported from the builder itself).
"""
from __future__ import annotations

import json
import threading
import time
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response

from . import audit, db, metrics

router = APIRouter(prefix="/me")

FORMAT = "landed-export"
VERSION = 1

# Columns never exported, from any table. ("subject" is NOT here: in usage_events/analytics_events it is an internal
# pseudonym and is omitted per table below, but in drafts and Gmail messages it is the email subject the user wants.)
OMIT = {
    "token_hash", "refresh_token_enc", "access_token_enc", "approved_hash", "idempotency_key", "ip_hash",
    "request_hash", "idem_key", "binding_hash", "code_verifier", "nonce", "scan_token", "history_id",
}

# table -> (section name, description, WHERE clause, extra omitted columns). "?" is the user's id.
_MINE = "user_id = ?"
TABLES: dict[str, tuple[str, str, str, set[str]]] = {
    "referrals": ("referrals", "Referral / application tracker records", _MINE, set()),
    "referral_events": ("referral_events", "History of each tracker record",
                        "referral_id IN (SELECT id FROM referrals WHERE user_id = ?)", set()),
    "referral_followups": ("referral_followups", "Follow-up steps you marked done",
                           "referral_id IN (SELECT id FROM referrals WHERE user_id = ?)", set()),
    "referral_messages": ("referral_messages", "Messages you saved with a tracker record",
                          "referral_id IN (SELECT id FROM referrals WHERE user_id = ?)", set()),
    "referral_imports": ("referral_imports", "Tracker records imported from this browser", _MINE, set()),
    "referral_prefs": ("referral_prefs", "Your follow-up preference", _MINE, set()),
    "referral_contacts": ("referral_contacts", "People found in your referral emails", _MINE, set()),
    "referral_conversations": ("referral_conversations", "Referral conversations built from your Gmail", _MINE, set()),
    "referral_conversation_events": ("referral_conversation_events", "Messages linked to each conversation",
                                     "conversation_id IN (SELECT id FROM referral_conversations WHERE user_id = ?)", set()),
    "referral_status_history": ("referral_status_history", "Status changes of each conversation",
                                "conversation_id IN (SELECT id FROM referral_conversations WHERE user_id = ?)", set()),
    "contacts": ("contacts", "Recruiter contacts you saved", _MINE, set()),
    "contact_companies": ("contact_companies", "Companies you looked up contacts for", _MINE, set()),
    "contact_job_links": ("contact_job_links", "Contacts linked to your applications", _MINE, set()),
    "provider_usage": ("provider_lookups", "Contact lookups made for you (provider, time, result size)", _MINE,
                       {"provider_used", "provider_available"}),      # 10H: the site's credit balance, not yours
    "ai_usage": ("ai_requests", "AI requests made for you (provider, model, feature, token counts, time; no text)",
                 _MINE, {"key_id", "est_cost"}),                              # 10J: which site key / site cost is internal
    "user_quota_overrides": ("user_quota_overrides", "Personal allowances the owner set for you", _MINE, {"created_by"}),
    "outreach_drafts": ("outreach_drafts", "Referral emails you drafted (and any sent)", _MINE, {"attach_data"}),
    "outreach_events": ("outreach_events", "History of each drafted email",
                        "draft_id IN (SELECT id FROM outreach_drafts WHERE user_id = ?)", set()),
    "gmail_connections": ("gmail_connection", "Your Gmail connection (permissions and status only, never tokens)",
                          _MINE, set()),
    "gmail_sync": ("gmail_sync", "Gmail sync progress", _MINE, {"error"}),
    "gmail_messages": ("gmail_messages", "Job-related emails read from your Gmail and how Landed classified them",
                       _MINE, set()),
    "gmail_message_events": ("gmail_message_events", "Changes to each email's classification", _MINE, set()),
    "intel_actions": ("career_intel_actions", "Suggested next steps", _MINE, set()),
    "intel_suggestions": ("career_intel_suggestions", "Suggested status changes", _MINE, set()),
    "intel_labels": ("career_intel_labels", "Labels you set on applications", _MINE, set()),
    "intel_digests": ("career_intel_digests", "Weekly summaries", _MINE, set()),
    "payments": ("payments", "Your payments", _MINE, set()),
    "refunds": ("refunds", "Refunds of your payments", "payment_id IN (SELECT id FROM payments WHERE user_id = ?)", set()),
    "invoices": ("invoices", "Your invoices", "payment_id IN (SELECT id FROM payments WHERE user_id = ?)", set()),
    "subscriptions": ("subscriptions", "Your plans", _MINE, set()),
    "usage_events": ("feature_usage", "Feature use counted against your allowance", _MINE, {"subject"}),
    "activity": ("activity_days", "Days you used Landed", _MINE, set()),
    "analytics_events": ("product_events", "Product events recorded for your account", _MINE, {"subject"}),
    "sessions": ("sign_in_sessions", "Your sign-in sessions (device and times; never the session secret)", _MINE,
                 set()),
    "audit_log": ("account_audit_log", "Security events about your account", "target = 'user:' || ?",
                  {"actor_user_id", "details"}),
}

# Tables deliberately NOT exported, and why. Anything not in TABLES must be here (see the completeness test).
NOT_EXPORTED = {
    "users": "exported separately as `profile` (safe columns only)",
    "oauth_states": "10-minute sign-in secrets (PKCE verifier, nonce); not personal content",
    "integration_keys": "site-wide encrypted API keys; not about any user",
    "settings": "site-wide admin settings",
    "plans": "site-wide plan catalogue (each payment keeps its own plan snapshot)",
    "metrics": "site-wide anonymous counters",
    "job_runs": "background job log, no user data",
    "provider_cache": "shared cache of public provider answers, not tied to a user",
    "webhook_events": "payment provider delivery ids, not tied to a user",
    "invoice_counters": "invoice numbering",
    "ai_keys": "the site's own AI provider keys (encrypted), not about you",
    "provider_accounts": "the site's own contact / company data provider accounts (encrypted keys), not about you",
    "provider_main_state": "health state of the site's own provider keys, not about you",
}

COOLDOWN = 60          # seconds between exports per user: a full export reads every row (about 4 s for ~5,000 emails)
_last: dict[int, float] = {}
_last_lock = threading.Lock()

PROFILE_COLUMNS = ("id", "email", "email_verified", "name", "picture", "status", "created_at", "last_login_at",
                   "last_seen_at")

BROWSER_ONLY = ("Resumes, the resume builder, saved templates and the job tracker on the Jobs page are stored only in "
                "your browser, never on Landed's server, so they are not in this file. Use Export in the resume "
                "builder to save them.")


# Columns Landed itself writes as JSON. Only these are decoded; free text a user typed (a subject or body that
# happens to look like "[1, 2]") is always exported exactly as stored.
JSON_COLUMNS = {"attachments", "evidence", "match_candidates", "meta", "source_urls", "details", "props", "ai_result",
                "counts", "domain_evidence"}
# Derived from the email text, so left out together with it when gmail_bodies=0.
BODY_DERIVED = ("body_text", "ai_result")


def _value(k: str, v):
    if k in JSON_COLUMNS and isinstance(v, str) and v[:1] in "[{":
        try:
            return json.loads(v)
        except ValueError:
            return v
    return v


def _rows(c, table: str, where: str, uid: int, omit: set[str], gmail_bodies: bool) -> list[dict]:
    out = []
    for r in c.execute(f"SELECT * FROM {table} WHERE {where}", (uid,)):       # noqa: S608 (names are constants above)
        d = {k: _value(k, r[k]) for k in r.keys() if k not in OMIT and k not in omit}
        if table == "gmail_messages" and not gmail_bodies:
            for k in BODY_DERIVED:
                d.pop(k, None)
        out.append(d)
    return out


def build(uid: int, gmail_bodies: bool = True) -> dict:
    c = db.conn()
    u = c.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
    if not u:
        raise LookupError("no such user")
    sections = {}
    for table, (name, desc, where, omit) in TABLES.items():
        rows = _rows(c, table, where, uid, omit, gmail_bodies)
        sections[name] = {"description": desc, "count": len(rows), "rows": rows}
    now = time.time()
    return {
        "format": FORMAT, "version": VERSION,
        "generated_at": datetime.fromtimestamp(now, timezone.utc).isoformat(timespec="seconds"),
        "notes": [
            "Times are Unix seconds (UTC) unless the field name says otherwise.",
            "Secrets are never included: no session secrets, Gmail tokens, API keys, approval hashes or IP hashes.",
            BROWSER_ONLY,
            "Email body texts and AI readings of them are " + ("included." if gmail_bodies else "left out (gmail_bodies=0)."),
        ],
        "profile": {k: u[k] for k in PROFILE_COLUMNS},
        "sections": sections,
    }


@router.get("/export")
def export(request: Request, gmail_bodies: int = 1):
    user = request.state.user
    if not user:
        raise HTTPException(status_code=401, detail="Please sign in with Google first.")
    now = time.time()
    with _last_lock:
        wait = COOLDOWN - (now - _last.get(user["id"], 0))
        if wait > 0:
            raise HTTPException(status_code=429, detail=f"Your data was just exported. Try again in {int(wait) + 1} seconds.",
                                headers={"Retry-After": str(int(wait) + 1)})
        _last[user["id"]] = now
    try:
        data = build(user["id"], gmail_bodies=bool(gmail_bodies))
    except Exception:
        with _last_lock:                    # 10H: a failed build must not lock the user out for a minute
            if _last.get(user["id"]) == now:
                _last.pop(user["id"], None)
        raise
    body = json.dumps(data, ensure_ascii=False, indent=1, default=str).encode("utf-8")
    audit.record("data_exported", actor=user["id"], target=f"user:{user['id']}",
                 details={"bytes": len(body), "gmail_bodies": bool(gmail_bodies)}, ip=request.state.ip)
    metrics.incr("account", "data_exported")
    day = time.strftime("%Y-%m-%d", time.gmtime())
    return Response(body, media_type="application/json", headers={
        "Content-Disposition": f'attachment; filename="landed-export-{day}.json"',
        "Cache-Control": "no-store",
        "X-Content-Type-Options": "nosniff",
    })
