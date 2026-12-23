"""Phase 10G: GET /me/export (download my data). Own data only, complete, no secrets, safe download."""
import json
import time

import pytest
import requests

from app.saas import db, export, gmail, sessions
from tests.saas_helpers import client_for, new_user

SECRET_TOKEN = "ya29.EXPORT-MUST-NOT-CONTAIN-THIS"
APPROVED = "a" * 64


def _seed(user: dict, tag: str) -> dict:
    """Rows in the main user-owned tables, each carrying `tag` so leaks between users are visible."""
    uid, now = user["id"], time.time()
    r = client_for(user).post("/me/referrals", json={"company": f"Company-{tag}", "title": f"Role-{tag}", "channel": "email"})
    assert r.status_code == 200, r.text
    rid = r.json().get("id") or r.json()["record"]["id"]
    with db.tx() as c:
        co = c.execute("INSERT INTO contact_companies (user_id, domain, name, domain_source, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                       (uid, f"{tag}.example", f"Co {tag}", "user", now, now)).lastrowid
        c.execute("INSERT INTO contacts (user_id, company_id, full_name, business_email, email_norm, email_status, "
                  "source_provider, source_urls, discovery_method, first_discovered_at, last_checked_at, created_at, updated_at) "
                  "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                  (uid, co, f"Person {tag}", f"p@{tag}.example", f"p@{tag}.example", "verified", "hunter", "[]",
                   "hunter_domain_search", now, now, now, now))
        d = c.execute("INSERT INTO outreach_drafts (user_id, kind, to_addr, subject, body, status, approved_hash, "
                      "idempotency_key, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                      (uid, "request", f"p@{tag}.example", f"Subject {tag}", f"Body {tag}", "approved", APPROVED,
                       f"idem-{tag}-{uid}", now, now)).lastrowid
        c.execute("INSERT INTO outreach_events (draft_id, at, kind) VALUES (?,?,?)", (d, now, "approved"))
        c.execute("INSERT INTO gmail_connections (user_id, scopes, refresh_token_enc, access_token_enc, status, connected_at, "
                  "updated_at) VALUES (?,?,?,?,?,?,?)", (uid, "gmail.readonly", SECRET_TOKEN, SECRET_TOKEN, "connected",
                                                         now, now))
        c.execute("INSERT INTO gmail_messages (user_id, gmail_id, thread_id, received_at, job_related, from_addr, subject, "
                  "body_text, category, auto_category, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                  (uid, f"g-{tag}", f"t-{tag}", now, 0, f"hr@{tag}.example", f"Interview {tag}", f"Mail body {tag}",
                   "interview", "interview", now, now))
    return {"referral": rid, "draft": d}


@pytest.fixture(autouse=True)
def _no_cooldown(monkeypatch):
    monkeypatch.setattr(export, "_last", {})


@pytest.fixture
def two_users():
    a, b = new_user(), new_user()
    return a, _seed(a, "alpha"), b, _seed(b, "bravo")


def test_signed_out_gets_401():
    r = client_for(None).get("/me/export")
    assert r.status_code == 401


def test_export_holds_only_your_own_data(two_users):
    a, _, b, _ = two_users
    r = client_for(a).get("/me/export")
    assert r.status_code == 200
    text = r.text
    assert "alpha" in text and "bravo" not in text                       # nothing of user B anywhere in the file
    assert b["email"] not in text
    data = r.json()
    assert data["profile"]["id"] == a["id"] and data["profile"]["email"] == a["email"]
    for name, sec in data["sections"].items():
        for row in sec["rows"]:
            if "user_id" in row:
                assert row["user_id"] == a["id"], name


def test_export_is_complete_for_the_seeded_tables(two_users):
    a, ids, _, _ = two_users
    s = client_for(a).get("/me/export").json()["sections"]
    assert [x["company"] for x in s["referrals"]["rows"]] == ["Company-alpha"]
    assert s["referral_events"]["count"] >= 1
    assert s["contacts"]["rows"][0]["full_name"] == "Person alpha"
    assert s["contact_companies"]["count"] == 1
    assert s["outreach_drafts"]["rows"][0]["subject"] == "Subject alpha"
    assert s["outreach_events"]["count"] == 1
    assert s["gmail_connection"]["rows"][0]["status"] == "connected"
    assert s["gmail_messages"]["rows"][0]["body_text"] == "Mail body alpha"
    assert s["sign_in_sessions"]["count"] >= 1
    assert all(sec["count"] == len(sec["rows"]) for sec in s.values())


def test_no_secrets_in_the_export(two_users):
    a, _, _, _ = two_users
    c = client_for(a)
    session_token = c.cookies.get(sessions.USER_COOKIE)
    text = c.get("/me/export").text
    for secret in (SECRET_TOKEN, APPROVED, "idem-alpha", session_token, a.get("subject") or "no-subject"):
        assert secret not in text
    for column in ("token_hash", "refresh_token_enc", "access_token_enc", "approved_hash", "idempotency_key",
                   "ip_hash", "code_verifier", "binding_hash"):
        assert f'"{column}"' not in text


def test_every_table_is_classified():
    """A new table must be added to export.TABLES or export.NOT_EXPORTED (with a reason), never silently skipped."""
    tables = {r["name"] for r in db.all_("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
    classified = set(export.TABLES) | set(export.NOT_EXPORTED)
    assert tables - classified == set(), f"unclassified tables: {sorted(tables - classified)}"
    assert set(export.TABLES) & set(export.NOT_EXPORTED) == set()


def test_download_headers(two_users):
    a, _, _, _ = two_users
    r = client_for(a).get("/me/export")
    assert r.headers["content-type"].startswith("application/json")
    assert r.headers["content-disposition"].startswith('attachment; filename="landed-export-')
    assert r.headers["cache-control"] == "no-store"
    d = r.json()
    assert d["format"] == "landed-export" and d["version"] == 1
    assert any("browser" in n for n in d["notes"])                 # resumes live in the browser, and the file says so


def test_gmail_bodies_can_be_left_out(two_users):
    a, _, _, _ = two_users
    rows = client_for(a).get("/me/export?gmail_bodies=0").json()["sections"]["gmail_messages"]["rows"]
    assert rows and "body_text" not in rows[0] and "ai_result" not in rows[0] and rows[0]["subject"] == "Interview alpha"


def test_after_gmail_disconnect_no_gmail_data_is_exported(two_users, monkeypatch):
    a, _, _, _ = two_users
    monkeypatch.setattr(gmail, "_dec", lambda v: v)
    monkeypatch.setattr(gmail, "revoke_quietly", lambda token: True)
    c = client_for(a)
    assert c.post("/me/gmail/disconnect").status_code == 200
    s = c.get("/me/export").json()["sections"]
    assert s["gmail_connection"]["count"] == 0 and s["gmail_messages"]["count"] == 0
    assert s["outreach_drafts"]["count"] == 0                      # drafts are removed with the Gmail data (Phase 7)
    assert s["referrals"]["count"] == 1                            # the tracker is the user's own and stays


def test_export_makes_no_outbound_call(two_users, monkeypatch):
    a, _, _, _ = two_users

    def boom(*args, **kwargs):
        raise AssertionError("export must not call any external service")
    for m in ("get", "post", "request"):
        monkeypatch.setattr(requests, m, boom)
    monkeypatch.setattr(requests.Session, "request", boom)
    assert client_for(a).get("/me/export").status_code == 200


def test_audit_records_the_export_without_contents(two_users):
    a, _, _, _ = two_users
    client_for(a).get("/me/export")
    row = db.one("SELECT details FROM audit_log WHERE action = 'data_exported' AND target = ? ORDER BY id DESC",
                 (f"user:{a['id']}",))
    assert row and "alpha" not in row["details"] and json.loads(row["details"])["bytes"] > 0


def test_revoked_session_cannot_export(two_users):
    a, _, _, _ = two_users
    c = client_for(a)
    with db.tx() as t:
        t.execute("UPDATE sessions SET revoked_at = ? WHERE user_id = ?", (time.time(), a["id"]))
    assert c.get("/me/export").status_code == 401


def test_deleted_account_cannot_export(two_users):
    a, _, _, _ = two_users
    c = client_for(a)
    assert c.post("/me/delete", json={"confirm": "DELETE MY ACCOUNT"}).status_code == 200
    assert c.get("/me/export").status_code == 401


def test_one_export_per_user_per_minute(two_users, monkeypatch):
    a, _, b, _ = two_users
    ca = client_for(a)
    assert ca.get("/me/export").status_code == 200
    r = ca.get("/me/export")
    assert r.status_code == 429 and int(r.headers["retry-after"]) <= export.COOLDOWN
    assert client_for(b).get("/me/export").status_code == 200        # the cooldown is per user, not site-wide
    monkeypatch.setattr(export, "_last", {a["id"]: time.time() - export.COOLDOWN - 1})
    assert ca.get("/me/export").status_code == 200


def test_user_text_that_looks_like_json_stays_text_and_unicode_survives(two_users):
    """10H: only Landed's own JSON columns are decoded; a user's subject/body is exported exactly as typed."""
    a, seeded, _, _ = two_users
    odd = '[1, 2] {"a": null} — நன்றி 🙂 <script>x</script>'
    with db.tx() as c:
        c.execute("UPDATE outreach_drafts SET subject = ?, body = ? WHERE id = ?", (odd, "{}", seeded["draft"]))
    r = client_for(a).get("/me/export")
    assert r.status_code == 200 and r.headers["content-type"].startswith("application/json")
    row = next(d for d in r.json()["sections"]["outreach_drafts"]["rows"] if d["id"] == seeded["draft"])
    assert row["subject"] == odd and row["body"] == "{}"


def test_cooldown_holds_under_concurrent_requests(two_users):
    """10H: two exports fired at the same moment: exactly one is built, the other gets 429."""
    import concurrent.futures
    a, _, _, _ = two_users
    c1, c2 = client_for(a), client_for(a)
    with concurrent.futures.ThreadPoolExecutor(2) as pool:
        codes = sorted(f.result().status_code for f in [pool.submit(c.get, "/me/export") for c in (c1, c2)])
    assert codes == [200, 429]


def test_site_credit_balance_is_not_exported(two_users):
    """10H: provider_usage rows keep the user's lookups but not the site's provider credit balance."""
    a, _, _, _ = two_users
    now = time.time()
    with db.tx() as c:
        c.execute("INSERT INTO provider_usage (provider, operation, user_id, target, credits, ok, provider_used, "
                  "provider_available, created_at) VALUES ('hunter', 'domain_search', ?, 'alpha.example', 1, 1, 17, 33, ?)",
                  (a["id"], now))
    rows = client_for(a).get("/me/export").json()["sections"]["provider_lookups"]["rows"]
    assert len(rows) == 1 and rows[0]["target"] == "alpha.example"
    assert "provider_used" not in rows[0] and "provider_available" not in rows[0]


def test_failed_build_does_not_start_the_cooldown(two_users, monkeypatch):
    a, _, _, _ = two_users
    real = export.build
    monkeypatch.setattr(export, "build", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    c = client_for(a)
    with pytest.raises(RuntimeError):
        c.get("/me/export")
    monkeypatch.setattr(export, "build", real)
    assert c.get("/me/export").status_code == 200
