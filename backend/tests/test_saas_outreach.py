"""Referral Outreach (Phase 7): draft -> review -> approve -> send, with Gmail's send call ALWAYS faked.

tests/conftest.py makes any unfaked send fail the test, so nothing here can reach Gmail."""
import base64
import email
import pathlib
import time

import pytest
import requests

from app.saas import db, outreach, settings
from tests.saas_helpers import client_for, new_user
from tests.test_saas_gmail import Resp, env as gmail_env  # noqa: F401  (fake Google token endpoint)
from tests.test_saas_inbox import connected_user, g, msg, sent  # noqa: F401
from tests.test_saas_referral_intel import ask

DAY = 86400


class FakeSend:
    """Stands in for Gmail's send endpoint. Records each call; answers from a queue."""

    def __init__(self):
        self.calls, self.answers = [], []

    def __call__(self, token, payload):
        self.calls.append(payload)
        a = self.answers.pop(0) if self.answers else Resp(200, {"id": f"sent{len(self.calls)}", "threadId": payload.get("threadId", "tnew")})
        if isinstance(a, Exception):
            raise a
        return a

    def mail(self, i=-1):
        return email.message_from_bytes(base64.urlsafe_b64decode(self.calls[i]["raw"]))


@pytest.fixture
def fake_send(monkeypatch):
    f = FakeSend()
    monkeypatch.setattr(outreach, "_send_http", f)
    return f


def sending(on=True, cap=10, minutes=15):
    settings.put("outreach", {"send_enabled": on, "daily_cap": cap, "approval_minutes": minutes}, None)


def new_draft(c, to="priya.s@acme.com", subject="Referral request - Backend Engineer", body="Hi Priya,\nCould you refer me?\nThanks"):
    r = c.post("/me/outreach/drafts", json={"to_addr": to, "subject": subject, "body": body})
    assert r.status_code == 200, r.text
    return r.json()


def approve(c, d):
    r = c.post(f"/me/outreach/drafts/{d['id']}/approve")
    assert r.status_code == 200, r.text
    return r.json()


def send(c, d, confirm=None, **kw):
    return c.post(f"/me/outreach/drafts/{d['id']}/send",
                  json={"approved_hash": d["approved_hash"], "confirm_to": confirm if confirm is not None else d["to_addr"], **kw})


# ---- safety: nothing can send by accident -----------------------------------------------------------------

def test_sending_is_off_by_default():
    assert settings.DEFAULTS["outreach"] == {"send_enabled": False, "daily_cap": 10, "approval_minutes": 15}


def test_only_one_place_in_landed_calls_gmail_send():
    root = pathlib.Path(outreach.__file__).resolve().parents[1]
    hits = [p for p in root.rglob("*.py") if "messages/send" in p.read_text(encoding="utf-8", errors="ignore")]
    assert hits == [pathlib.Path(outreach.__file__).resolve()]
    src = pathlib.Path(outreach.__file__).read_text(encoding="utf-8")
    assert src.count("def _send_http(") == 1 and src.count("= _send_http(token, payload)") == 1   # defined once, called once (in send())


def test_the_test_suite_blocks_real_sends():
    with pytest.raises(pytest.fail.Exception):
        outreach._send_http("token", {"raw": "x"})
    with pytest.raises(pytest.fail.Exception):
        requests.post(outreach.SEND_URL, json={})


# ---- the full workflow ---------------------------------------------------------------------------------------

def test_draft_review_approve_is_send_ready_but_switch_off_refuses(gmail_env, g, fake_send):
    u, c = connected_user(gmail_env)
    d = new_draft(c)
    assert d["status"] == "draft" and d["problems"] == []
    a = approve(c, d)
    assert a["status"] == "approved" and len(a["approved_hash"]) == 64 and a["approval_expires_at"]
    r = send(c, a)
    assert r.status_code == 403 and r.json()["detail"]["code"] == "sending_off"
    assert fake_send.calls == []
    assert c.get("/me/outreach").json()["items"][0]["status"] == "approved"     # still approved, nothing sent


def test_send_with_switch_on_goes_once_through_the_fake(gmail_env, g, fake_send):
    u, c = connected_user(gmail_env)
    sending()
    a = approve(c, new_draft(c))
    r = send(c, a)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["status"] == "sent" and out["gmail_id"] == "sent1"
    m = fake_send.mail()
    assert m["To"] == "priya.s@acme.com" and m["Subject"] == "Referral request - Backend Engineer"
    assert "Could you refer me?" in m.get_payload(decode=True).decode()
    again = send(c, a)
    assert again.status_code == 409 and again.json()["detail"]["code"] == "already_sent"
    assert len(fake_send.calls) == 1
    # recorded where the rest of Landed sees it: a referral conversation exists now
    assert db.scalar("SELECT COUNT(*) FROM referral_conversations WHERE user_id = ?", (u["id"],)) == 1
    log = db.one("SELECT details FROM audit_log WHERE action = 'referral_email_sent' ORDER BY id DESC LIMIT 1")
    assert "acme.com" in log["details"] and "Could you" not in log["details"]  # domain only, never the text


def test_any_edit_clears_the_approval(gmail_env, g, fake_send):
    u, c = connected_user(gmail_env)
    sending()
    for field, value in (("to_addr", "other@acme.com"), ("subject", "New subject"), ("body", "Changed body")):
        a = approve(c, new_draft(c))
        e = c.patch(f"/me/outreach/drafts/{a['id']}", json={field: value}).json()
        assert e["status"] == "draft" and e["approved_hash"] is None
        r = send(c, {**a, "to_addr": e["to_addr"]})
        assert r.status_code == 409 and r.json()["detail"]["code"] == "not_approved"
    assert fake_send.calls == []


def test_unchanged_save_keeps_the_approval(gmail_env, g):
    u, c = connected_user(gmail_env)
    a = approve(c, new_draft(c))
    e = c.patch(f"/me/outreach/drafts/{a['id']}", json={"subject": a["subject"]}).json()
    assert e["status"] == "approved" and e["approved_hash"] == a["approved_hash"]


def test_approval_expires(gmail_env, g, fake_send):
    u, c = connected_user(gmail_env)
    sending()
    a = approve(c, new_draft(c))
    with db.tx() as x:
        x.execute("UPDATE outreach_drafts SET approved_at = ? WHERE id = ?", (time.time() - 16 * 60, a["id"]))
    shown = c.get("/me/outreach").json()["items"][0]
    assert shown["status"] == "draft" and shown["approval_expired"]
    r = send(c, a)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "expired"
    assert fake_send.calls == []


def test_stale_fingerprint_and_wrong_recipient_confirmation_refused(gmail_env, g, fake_send):
    u, c = connected_user(gmail_env)
    sending()
    a = approve(c, new_draft(c))
    r = send(c, {**a, "approved_hash": "0" * 64})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "changed"
    r = send(c, a, confirm="priya@acme.com")
    assert r.status_code == 409 and r.json()["detail"]["code"] == "confirm_to"
    assert send(c, a, confirm="PRIYA.S@acme.com ").status_code == 200       # same address, case and spaces ignored
    assert len(fake_send.calls) == 1


def test_unknown_outcome_is_never_retried(gmail_env, g, fake_send):
    u, c = connected_user(gmail_env)
    sending()
    a = approve(c, new_draft(c))
    fake_send.answers.append(requests.Timeout())
    out = send(c, a).json()
    assert out["status"] == "unknown"
    r = send(c, a)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "in_flight"
    assert c.post(f"/me/outreach/drafts/{a['id']}/approve").status_code == 409
    assert len(fake_send.calls) == 1
    # only the user resolves it; "not sent" puts it back to a draft that needs a fresh approval
    back = c.post(f"/me/outreach/drafts/{a['id']}/resolve", json={"sent": False}).json()
    assert back["status"] == "draft" and back["approved_hash"] is None
    assert len(fake_send.calls) == 1


def test_server_error_is_unknown_and_refusal_is_failed(gmail_env, g, fake_send):
    u, c = connected_user(gmail_env)
    sending()
    fake_send.answers += [Resp(503, {}), Resp(400, {"error": {"message": "bad"}})]
    a = approve(c, new_draft(c, to="a@acme.com"))
    assert send(c, a).json()["status"] == "unknown"
    b = approve(c, new_draft(c, to="b@acme.com"))
    f = send(c, b).json()
    assert f["status"] == "failed" and f["approved_hash"] is None
    b2 = approve(c, f)                                    # the user may approve again after a clear refusal
    assert send(c, b2).json()["status"] == "sent"
    assert len(fake_send.calls) == 3


def test_resolving_unknown_as_sent(gmail_env, g, fake_send):
    u, c = connected_user(gmail_env)
    sending()
    fake_send.answers.append(requests.ConnectionError())
    a = approve(c, new_draft(c))
    send(c, a)
    out = c.post(f"/me/outreach/drafts/{a['id']}/resolve", json={"sent": True}).json()
    assert out["status"] == "sent"


def test_daily_cap(gmail_env, g, fake_send):
    u, c = connected_user(gmail_env)
    sending(cap=2)
    for i in range(2):
        assert send(c, approve(c, new_draft(c, to=f"p{i}@acme.com"))).status_code == 200
    r = send(c, approve(c, new_draft(c, to="p9@acme.com")))
    assert r.status_code == 429 and r.json()["detail"]["code"] == "daily_cap"
    assert len(fake_send.calls) == 2


def test_cooldown_for_the_same_person(gmail_env, g, fake_send):
    u, c = connected_user(gmail_env)
    sending()
    assert send(c, approve(c, new_draft(c))).status_code == 200
    a = approve(c, new_draft(c, subject="Again"))
    r = send(c, a)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "cooldown"
    assert send(c, a, override_cooldown=True).status_code == 200
    assert len(fake_send.calls) == 2


@pytest.mark.parametrize("to,subject,body", [
    ("", "S", "B"), ("not-an-email", "S", "B"), ("a@acme.com, b@acme.com", "S", "B"),
    ("a@acme.com\nBcc: x@evil.com", "S", "B"), ("a@acme.com", "S\r\nBcc: x@evil.com", "B"),
    ("a@acme.com", "", "B"), ("a@acme.com", "S", "  "), ("a@acme.com", "S", "Hi, about [[company]]"),
])
def test_bad_drafts_cannot_be_approved(gmail_env, g, to, subject, body):
    u, c = connected_user(gmail_env)
    d = c.post("/me/outreach/drafts", json={"to_addr": to, "subject": subject, "body": body}).json()
    assert d["problems"]
    assert c.post(f"/me/outreach/drafts/{d['id']}/approve").status_code == 422


def test_followup_replies_in_the_same_thread_and_gaps_block_sending(gmail_env, g, fake_send):
    u, c = connected_user(gmail_env)
    sending()
    now = time.time()
    g.add(ask("s1", at=now - 10 * DAY))
    c.post("/me/inbox/sync")
    conv = c.get("/me/inbox/referrals").json()["items"][0]
    assert conv["status"] == "followup_needed"
    d = c.post(f"/me/outreach/drafts/from-conversation/{conv['id']}").json()
    assert d["kind"] == "followup" and d["thread_id"] == "t1" and d["to_addr"] == "priya.s@acme.com"
    assert d["subject"].startswith("Re: Referral request")
    assert c.post(f"/me/outreach/drafts/from-conversation/{conv['id']}").json()["id"] == d["id"]   # no duplicate draft
    a = approve(c, d)
    assert send(c, a).status_code == 200
    assert fake_send.calls[-1]["threadId"] == "t1"
    assert fake_send.mail()["Subject"].startswith("Re: Referral request")


def test_followup_with_unknown_company_has_a_gap(gmail_env, g):
    u, c = connected_user(gmail_env)
    now = time.time()
    g.add(ask("s1", to="friend@gmail.com", at=now - 10 * DAY, body="Hi,\nCould you please refer me for the opening?\nThanks"))
    c.post("/me/inbox/sync")
    conv = c.get("/me/inbox/referrals").json()["items"][0]
    d = c.post(f"/me/outreach/drafts/from-conversation/{conv['id']}").json()
    assert "[[company]]" in d["body"] and d["problems"]
    assert c.post(f"/me/outreach/drafts/{d['id']}/approve").status_code == 422


def test_another_account_gets_404(gmail_env, g, fake_send):
    u, c = connected_user(gmail_env)
    sending()
    a = approve(c, new_draft(c))
    other = client_for(new_user())
    for method, path, body in (("patch", "", {"body": "x"}), ("post", "/approve", None), ("post", "/discard", None),
                               ("post", "/send", {"approved_hash": a["approved_hash"], "confirm_to": a["to_addr"]}),
                               ("post", "/resolve", {"sent": True})):
        r = getattr(other, method)(f"/me/outreach/drafts/{a['id']}{path}", json=body)
        assert r.status_code == 404, (path, r.text)
    assert other.get("/me/outreach").json()["items"] == []
    assert fake_send.calls == []


def test_send_needs_csrf_and_sign_in(gmail_env, g, fake_send):
    u, c = connected_user(gmail_env)
    sending()
    a = approve(c, new_draft(c))
    del c.headers["X-CSRF-Token"]
    assert send(c, a).status_code == 403
    assert client_for(None).post(f"/me/outreach/drafts/{a['id']}/send", json={}).status_code in (401, 422)
    assert fake_send.calls == []


def test_discard_and_sent_email_cannot_be_edited(gmail_env, g, fake_send):
    u, c = connected_user(gmail_env)
    sending()
    d = new_draft(c)
    assert c.post(f"/me/outreach/drafts/{d['id']}/discard").json() == {"ok": True}
    assert c.get("/me/outreach").json()["items"] == []
    a = approve(c, new_draft(c))
    send(c, a)
    assert c.patch(f"/me/outreach/drafts/{a['id']}", json={"body": "x"}).status_code == 409
    assert c.post(f"/me/outreach/drafts/{a['id']}/discard").status_code == 409


def test_gmail_disconnect_deletes_drafts(gmail_env, g):
    u, c = connected_user(gmail_env)
    new_draft(c)
    assert c.post("/me/gmail/disconnect").status_code == 200
    assert db.scalar("SELECT COUNT(*) FROM outreach_drafts WHERE user_id = ?", (u["id"],)) == 0


def test_existing_applications_untouched_by_drafting(gmail_env, g):
    u, c = connected_user(gmail_env)
    g.add(msg("m1", "Thank you for applying to Acme", "We received your application for Backend Engineer.",
              sender="Acme Careers <careers@acme.com>"))
    c.post("/me/inbox/sync")
    before = c.get("/me/inbox/applications").json()
    a = approve(c, new_draft(c))
    c.patch(f"/me/outreach/drafts/{a['id']}", json={"body": "changed"})
    assert c.get("/me/inbox/applications").json() == before
