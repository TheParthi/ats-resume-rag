"""Phase 7A safety audit: boundary checks on top of test_saas_outreach.py. Gmail sending is ALWAYS faked
(tests/conftest.py fails any test that reaches the real send call)."""
import logging
import time

import requests

from app.saas import db, gmail, outreach, settings
from app.saas.referral_intel import followup_days
from tests.test_saas_gmail import env as gmail_env  # noqa: F401
from tests.test_saas_inbox import connected_user, g  # noqa: F401
from tests.test_saas_outreach import DAY, approve, fake_send, new_draft, send, sending  # noqa: F401


def _set(draft_id, **cols):
    with db.tx() as x:
        for k, v in cols.items():
            x.execute(f"UPDATE outreach_drafts SET {k} = ? WHERE id = ?", (v, draft_id))


def test_switch_defaults_off_in_a_fresh_database():
    assert settings.DEFAULTS["outreach"]["send_enabled"] is False
    assert settings.get("outreach") == {"send_enabled": False, "daily_cap": 10, "approval_minutes": 15}


def test_approval_still_valid_at_14_minutes_and_expired_just_after_15(gmail_env, g, fake_send):
    u, c = connected_user(gmail_env)
    sending()
    a = approve(c, new_draft(c, to="a@acme.com"))
    _set(a["id"], approved_at=time.time() - 14 * 60)
    assert send(c, a).status_code == 200
    b = approve(c, new_draft(c, to="b@acme.com"))
    _set(b["id"], approved_at=time.time() - (15 * 60 + 2))
    r = send(c, b)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "expired"
    assert len(fake_send.calls) == 1


def test_daily_limit_is_a_rolling_24_hours(gmail_env, g, fake_send):
    u, c = connected_user(gmail_env)
    sending(cap=1)
    first = send(c, approve(c, new_draft(c, to="old@acme.com"))).json()
    _set(first["id"], attempted_at=time.time() - 23 * 3600)          # 23h ago: still counts
    r = send(c, approve(c, new_draft(c, to="n1@acme.com")))
    assert r.status_code == 429 and r.json()["detail"]["code"] == "daily_cap"
    _set(first["id"], attempted_at=time.time() - 25 * 3600)          # 25h ago: out of the window
    assert send(c, approve(c, new_draft(c, to="n2@acme.com"))).status_code == 200
    assert len(fake_send.calls) == 2


def test_unknown_results_count_towards_the_daily_limit(gmail_env, g, fake_send):
    u, c = connected_user(gmail_env)
    sending(cap=1)
    fake_send.answers.append(requests.Timeout())
    assert send(c, approve(c, new_draft(c, to="t@acme.com"))).json()["status"] == "unknown"
    assert send(c, approve(c, new_draft(c, to="u@acme.com"))).status_code == 429
    assert len(fake_send.calls) == 1


def test_cooldown_ends_after_the_followup_window(gmail_env, g, fake_send):
    u, c = connected_user(gmail_env)
    sending()
    first = send(c, approve(c, new_draft(c))).json()
    wait = followup_days(u["id"])
    _set(first["id"], sent_at=time.time() - (wait - 1) * DAY)
    assert send(c, approve(c, new_draft(c, subject="Again"))).json()["detail"]["code"] == "cooldown"
    _set(first["id"], sent_at=time.time() - (wait + 1) * DAY)
    assert send(c, approve(c, new_draft(c, subject="Later"))).status_code == 200
    assert len(fake_send.calls) == 2


def test_cooldown_ignores_case_and_spaces_in_the_address(gmail_env, g, fake_send):
    u, c = connected_user(gmail_env)
    sending()
    assert send(c, approve(c, new_draft(c, to="priya.s@acme.com"))).status_code == 200
    r = send(c, approve(c, new_draft(c, to="Priya.S@ACME.com")))
    assert r.status_code == 409 and r.json()["detail"]["code"] == "cooldown"


def test_a_send_already_in_progress_cannot_start_a_second(gmail_env, g, fake_send):
    u, c = connected_user(gmail_env)
    sending()
    a = approve(c, new_draft(c))
    _set(a["id"], status="sending", attempted_at=time.time())
    r = send(c, a)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "in_flight"
    assert fake_send.calls == []


def test_one_send_action_is_one_gmail_call_with_one_recipient(gmail_env, g, fake_send):
    u, c = connected_user(gmail_env)
    sending()
    a = approve(c, new_draft(c))
    assert send(c, a).status_code == 200
    assert len(fake_send.calls) == 1
    m = fake_send.mail()
    assert m["To"] == "priya.s@acme.com" and m["Cc"] is None and m["Bcc"] is None
    assert not m.is_multipart()                                   # no attachment


def test_send_with_gmail_disconnected_does_not_call_send(gmail_env, g, fake_send, monkeypatch):
    u, c = connected_user(gmail_env)
    sending()
    a = approve(c, new_draft(c))
    def disconnected(uid):
        raise gmail.NotConnected("Connect Gmail first.")
    monkeypatch.setattr(gmail, "access_token_for", disconnected)
    r = send(c, a)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "gmail"
    assert c.get("/me/outreach").json()["items"][0]["status"] == "approved"   # nothing moved to 'sending'
    assert fake_send.calls == []


def test_logs_and_audit_never_hold_body_token_or_full_address(gmail_env, g, fake_send, monkeypatch, caplog):
    u, c = connected_user(gmail_env)
    sending()
    monkeypatch.setattr(gmail, "access_token_for", lambda uid: "ya29.SECRET-TOKEN-MARKER")
    caplog.set_level(logging.DEBUG)
    body = "Hi Priya,\nBODY-MARKER-7A please refer me\nThanks"
    for answer in (None, requests.Timeout(), outreach_resp(503), outreach_resp(400)):
        if answer is not None:
            fake_send.answers.append(answer)
        n = len(fake_send.calls)
        to = f"person{n}@acme.com"
        send(c, approve(c, new_draft(c, to=to, body=body)))
    text = caplog.text
    assert "BODY-MARKER-7A" not in text and "SECRET-TOKEN-MARKER" not in text and "person0@acme.com" not in text
    rows = db.all_("SELECT action, target, details FROM audit_log WHERE action LIKE 'referral_email_%' "
                    "AND actor_user_id = ?", (u["id"],))
    assert len(rows) == 4
    joined = " ".join(str(r) for r in rows)
    assert "BODY-MARKER-7A" not in joined and "SECRET" not in joined and "person" not in joined
    ev = " ".join(str(r) for r in db.all_("SELECT kind, detail FROM outreach_events"))
    assert "BODY-MARKER-7A" not in ev and "SECRET" not in ev


def outreach_resp(code):
    from tests.test_saas_gmail import Resp
    return Resp(code, {"error": {"message": "x"}})
