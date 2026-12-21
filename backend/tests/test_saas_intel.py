"""Career Intelligence (Phase 9). Synthetic mail through the fake Gmail only. Phase 9 never calls Gmail or sends."""
import pathlib
import time

import pytest

from app.saas import db, intel, settings
from tests.saas_helpers import client_for, new_user
from tests.test_saas_gmail import env as gmail_env  # noqa: F401
from tests.test_saas_inbox import add_referral, connected_user, g, msg, sent  # noqa: F401
from tests.test_saas_outreach import fake_send  # noqa: F401
from tests.test_saas_referral_intel import ask, refs, reply

DAY = 86400
INTEL = pathlib.Path(intel.__file__)


def _fp():
    return [db.all_(f"SELECT * FROM {t} ORDER BY rowid") for t in
            ("gmail_messages", "referrals", "referral_events", "referral_conversations", "referral_status_history")]


@pytest.fixture
def box(gmail_env, g):
    u, c = connected_user(gmail_env)
    now = time.time()
    g.add(
        # your own application email, no reply for 12 days -> follow-up (address known, same thread)
        sent("p1", "Application for Backend Engineer", "Dear team,\nPlease find my resume for the Backend Engineer role at Kovaan.",
             to="careers@kovaan.com", thread="t-k", at=now - 12 * DAY),
        # your own application 40 days ago, never answered -> follow-up AND optional close
        sent("p2", "Application for Data Analyst", "Dear team,\nPlease find my resume for the Data Analyst role at Zentro.",
             to="hr@zentro.io", thread="t-z", at=now - 40 * DAY),
        # a fresh interview invite -> prepare
        msg("i1", "Interview invitation - SDE", "We would like to invite you to an interview for the SDE position at Orbit.",
            sender="Orbit Talent <talent@orbit.com>", thread="t-o", at=now - 2 * DAY),
        # an application 5 days ago: too early for anything
        sent("p3", "Application for QA Engineer", "Dear team,\nPlease find my resume for the QA Engineer role at Nimbus.",
             to="jobs@nimbus.dev", thread="t-n", at=now - 5 * DAY),
    )
    assert c.post("/me/inbox/sync").status_code == 200
    return u, c


def _kinds(c):
    r = c.get("/me/intel/actions")
    assert r.status_code == 200, r.text
    return r.json()


# ---- safety --------------------------------------------------------------------------------------------------
def test_phase9_code_has_no_route_to_gmail_or_sending():
    src = INTEL.read_text(encoding="utf-8")
    for banned in ("_send_http", "outreach.send(", "SEND_URL", "requests.", "inbox._get", "inbox._api", "googleapis", "inbox.sync("):
        assert banned not in src, banned


def test_settings_defaults_match_the_owner_decisions():
    s = settings.get("career_intel")
    assert s["followup_days"] == 10 and s["stale_days"] == 30 and s["ai_wording"] is False and s["digest_enabled"] is True
    assert settings.get("outreach")["send_enabled"] is False


# ---- 9A actions ------------------------------------------------------------------------------------------------
def test_actions_follow_the_rules(box, g):
    u, c = box
    calls = len(g.calls)
    before = _fp()
    j = _kinds(c)
    by = {}
    for i in j["items"]:
        by.setdefault(i["kind"], []).append(i)
    assert len(by["app_followup"]) == 2                      # 12 and 40 days; the 5-day one is too early
    assert len(by["stale"]) == 1 and by["stale"][0]["can_close"]
    assert len(by["interview_prep"]) == 1
    assert all("Nimbus" not in i["title"] for i in j["items"])
    assert j["items"][0]["kind"] == "interview_prep"          # ranked by priority
    assert _fp() == before and len(g.calls) == calls          # no record changed, no Gmail request


def test_threshold_is_configurable(box):
    u, c = box
    settings.put("career_intel", {**settings.get("career_intel"), "followup_days": 15}, None)
    assert len([i for i in _kinds(c)["items"] if i["kind"] == "app_followup"]) == 1


def test_dismiss_snooze_done_and_they_stay_put(box):
    u, c = box
    items = _kinds(c)["items"]
    a, b = [i for i in items if i["kind"] == "app_followup"]
    assert c.post(f"/me/intel/actions/{a['id']}/dismiss").json()["state"] == "dismissed"
    assert c.post(f"/me/intel/actions/{b['id']}/snooze", json={"days": 3}).json()["state"] == "snoozed"
    ids = {i["id"] for i in _kinds(c)["items"]}
    assert a["id"] not in ids and b["id"] not in ids          # a refresh does not bring them back
    assert c.post(f"/me/intel/actions/{a['id']}/reopen").json()["state"] == "open"
    assert c.post(f"/me/intel/actions/{a['id']}/bogus").status_code == 404


def test_job_board_applications_never_get_an_email_followup(gmail_env, g):
    u, c = connected_user(gmail_env)
    g.add(msg("lb", "Your application was sent to Acme", "Your application was sent to Acme for the Data Analyst role.",
              sender="LinkedIn <jobs-noreply@linkedin.com>", at=time.time() - 45 * DAY))
    c.post("/me/inbox/sync")
    kinds = [i["kind"] for i in _kinds(c)["items"]]
    assert "app_followup" not in kinds


def test_review_items_go_to_review_not_followup():
    now = time.time()
    a = {"key": "k1", "company": None, "job_title": None, "req_id": None, "stage": "no_reply", "stage_label": "No reply yet",
         "applied_at": now - 40 * DAY, "last_at": now - 40 * DAY, "applied_via": [], "needs_review": True,
         "review_reason": "Landed couldn't tell which company this is.",
         "timeline": [{"id": 1, "at": now - 40 * DAY, "category": "application_sent", "applicant_side": True, "from_you": True}]}
    out = intel.candidates(0, now, apps=[a], convs=[])
    assert [x["kind"] for x in out] == ["review_application"]


# ---- 9F drafts --------------------------------------------------------------------------------------------------
def test_followup_draft_goes_to_the_outbox_and_is_never_sent(box, fake_send):
    u, c = box
    a = next(i for i in _kinds(c)["items"] if i["kind"] == "app_followup" and "Kovaan" in i["title"])
    r = c.post(f"/me/intel/actions/{a['id']}/draft")
    assert r.status_code == 200, r.text
    d = r.json()["draft"]
    assert d["status"] == "draft" and d["to_addr"] == "careers@kovaan.com" and d["thread_id"] == "t-k"
    assert d["subject"].startswith("Re: Application for Backend Engineer")
    assert "Kovaan" in d["body"] and "Backend Engineer" in d["body"]
    assert c.post(f"/me/intel/actions/{a['id']}/draft").json()["draft"]["id"] == d["id"]     # no duplicate
    assert fake_send.calls == []
    # sending still needs approval + typed recipient + the switch, which is off
    appr = c.post(f"/me/outreach/drafts/{d['id']}/approve").json()
    s = c.post(f"/me/outreach/drafts/{d['id']}/send", json={"approved_hash": appr["approved_hash"], "confirm_to": d["to_addr"]})
    assert s.status_code == 403 and fake_send.calls == []


def test_template_is_editable_and_unknown_company_is_a_gap(box):
    u, c = box
    settings.put("career_intel", {**settings.get("career_intel"), "followup_template": "Hello {company}, any news on {role}? ({applied_on})"}, None)
    a = next(i for i in _kinds(c)["items"] if i["kind"] == "app_followup" and "Zentro" in i["title"])
    body = c.post(f"/me/intel/actions/{a['id']}/draft").json()["draft"]["body"]
    assert body.startswith("Hello Zentro, any news on the Data Analyst role?")
    app = {"company": None, "job_title": None, "timeline": [{"id": -1, "at": time.time(), "from_you": True}]}
    _to, _s, text, *_ = intel.app_followup_draft(u["id"], app)
    assert "[[company]]" in text


def test_non_email_actions_cannot_draft(box):
    u, c = box
    a = next(i for i in _kinds(c)["items"] if i["kind"] == "stale")
    assert c.post(f"/me/intel/actions/{a['id']}/draft").status_code == 409


# ---- close - no reply -------------------------------------------------------------------------------------------
def test_close_no_reply_is_manual_and_reversible(box):
    u, c = box
    before = _fp()
    st = next(i for i in _kinds(c)["items"] if i["kind"] == "stale")
    assert c.put(f"/me/intel/labels/{st['target_key']}").status_code == 200
    kinds = [(i["kind"], i["target_key"]) for i in _kinds(c)["items"]]
    assert all(k != st["target_key"] for _, k in kinds)       # every action for it is gone
    assert len(c.get("/me/intel/labels").json()["items"]) == 1
    assert c.delete(f"/me/intel/labels/{st['target_key']}").status_code == 200
    assert any(i["target_key"] == st["target_key"] for i in _kinds(c)["items"])
    assert c.delete(f"/me/intel/labels/{st['target_key']}").status_code == 404
    assert _fp() == before                                    # stored emails and statuses untouched


def test_nothing_is_closed_automatically(box):
    u, c = box
    _kinds(c)
    intel.run_digests()
    assert db.scalar("SELECT COUNT(*) FROM intel_labels") == 0


# ---- 9B suggestions ---------------------------------------------------------------------------------------------
def test_conversation_suggestion_needs_accept_and_shows_evidence(gmail_env, g):
    u, c = connected_user(gmail_env)
    g.add(ask("s1", at=time.time() - 3 * DAY), reply("r1", "Thanks for reaching out!", at=time.time() - 2 * DAY))
    c.post("/me/inbox/sync")
    v = refs(c)["items"][0]
    c.patch(f"/me/inbox/referrals/{v['id']}", json={"status": "awaiting_response"})
    g.add(reply("r2", "Done! I have referred you, you should receive an email from the portal.", at=time.time() + 60))
    c.post("/me/inbox/sync")
    refs(c)
    assert refs(c)["items"][0]["status"] == "awaiting_response"           # nothing changed by itself
    s = c.get("/me/intel/suggestions").json()["items"]
    assert len(s) == 1 and s[0]["from_status"] == "awaiting_response" and s[0]["to_status"] == "referral_submitted"
    assert "referred" in s[0]["evidence"].lower() or "submitted" in s[0]["evidence"].lower()
    assert refs(c)["items"][0]["status"] == "awaiting_response"
    assert c.post(f"/me/intel/suggestions/{s[0]['id']}/accept").status_code == 200
    v2 = refs(c)["items"][0]
    assert v2["status"] == "referral_submitted" and v2["history"][-1]["source"] == "user" and not v2["overridden"]
    assert db.scalar("SELECT state FROM intel_suggestions WHERE id = ?", (s[0]["id"],)) == "accepted"
    assert c.post(f"/me/intel/suggestions/{s[0]['id']}/accept").status_code == 409


def test_tracker_suggestion_dismiss_and_stale_guard(gmail_env, g):
    u, c = connected_user(gmail_env)
    rid = add_referral(u["id"], "Acme", "Data Analyst")
    now = time.time()
    with db.tx() as x:
        x.execute("INSERT INTO gmail_messages (user_id, gmail_id, thread_id, received_at, job_related, subject, category, "
                  "auto_category, referral_id, created_at, updated_at) VALUES (?,?,?,?,1,?,?,?,?,?,?)",
                  (u["id"], "gm1", "tz", now + 5, "Interview invitation - Data Analyst", "interview_invitation",
                   "interview_invitation", rid, now, now))
    s = c.get("/me/intel/suggestions").json()["items"]
    assert len(s) == 1 and s[0]["from_status"] == "Applied" and s[0]["to_status"] == "Interview" and "Interview" in s[0]["evidence"]
    assert db.scalar("SELECT job_status FROM referrals WHERE id = ?", (rid,)) == "Applied"
    # someone changes the status by hand first: accept must refuse and change nothing
    with db.tx() as x:
        x.execute("UPDATE referrals SET job_status = 'Rejected' WHERE id = ?", (rid,))
    assert c.post(f"/me/intel/suggestions/{s[0]['id']}/accept").status_code == 409
    assert db.scalar("SELECT job_status FROM referrals WHERE id = ?", (rid,)) == "Rejected"


def test_tracker_suggestion_accept(gmail_env, g):
    u, c = connected_user(gmail_env)
    rid = add_referral(u["id"], "Acme", "Data Analyst")
    now = time.time()
    with db.tx() as x:
        x.execute("INSERT INTO gmail_messages (user_id, gmail_id, thread_id, received_at, job_related, subject, category, "
                  "auto_category, referral_id, created_at, updated_at) VALUES (?,?,?,?,1,?,?,?,?,?,?)",
                  (u["id"], "gm1", "tz", now + 5, "Offer letter", "offer", "offer", rid, now, now))
    s = c.get("/me/intel/suggestions").json()["items"][0]
    assert c.post(f"/me/intel/suggestions/{s['id']}/dismiss").json()["state"] == "dismissed"
    assert c.get("/me/intel/suggestions").json()["items"] == []            # a dismissed one doesn't come back
    assert db.scalar("SELECT job_status FROM referrals WHERE id = ?", (rid,)) == "Applied"


# ---- 9C insights / 9D digest -----------------------------------------------------------------------------------
def test_insights_gate_small_samples_and_avoid_the_known_only_by_reply_bias():
    now = time.time()

    def app(i, proof, replied):
        tl = ([{"id": i, "at": now - 20 * DAY, "category": "application_sent", "applicant_side": True, "from_you": True}] if proof else [])
        if replied:
            tl.append({"id": 1000 + i, "at": now - 10 * DAY, "category": "rejection", "applicant_side": False, "from_you": False})
        return {"key": f"k{i}", "company": "X", "job_title": "Data Analyst", "req_id": None,
                "stage": "rejected" if replied else "no_reply", "stage_label": "", "applied_at": now - 20 * DAY,
                "last_at": now, "applied_via": [], "needs_review": False, "review_reason": None, "timeline": tl}
    apps = [app(i, True, i < 3) for i in range(12)] + [app(100 + i, False, True) for i in range(15)]
    ins = intel.insights(0, apps=apps, convs=[])
    ch = {x["group"]: x for x in ins["channels"]}
    assert ch["Your own email"]["response"] == {"num": 3, "den": 12, "pct": 25.0}
    assert ch["Not recorded"]["response"]["den"] == 0 and ch["Not recorded"]["response"]["pct"] is None
    assert not ins["weekdays_enough"]
    assert ins["response_time"]["enough"] is False


def test_digest_is_in_app_and_runs_in_the_existing_thread(box):
    u, c = box
    d = c.get("/me/intel/digest").json()
    assert d["enabled"] and "this_week" in d and "last_week" in d
    assert db.scalar("SELECT COUNT(*) FROM intel_digests WHERE user_id = ?", (u["id"],)) == 1
    out = intel.run_digests()
    assert out["ok"] and out["users"] >= 1 and intel.digest_due() is False
    src = pathlib.Path(intel.__file__).with_name("metrics.py").read_text(encoding="utf-8")
    assert "intel.run_digests()" in src and "threading.Thread(" not in INTEL.read_text(encoding="utf-8")
    settings.put("career_intel", {**settings.get("career_intel"), "digest_enabled": False}, None)
    assert c.get("/me/intel/digest").json() == {"enabled": False}


def test_overview_endpoint(box):
    u, c = box
    j = c.get("/me/intel", params={"limit": 2}).json()
    assert len(j["actions"]) == 2 and j["open_actions"] >= 4 and j["digest"]["week"]


# ---- access ------------------------------------------------------------------------------------------------------
def test_other_accounts_and_signed_out(box):
    u, c = box
    a = _kinds(c)["items"][0]
    other = client_for(new_user())
    assert other.post(f"/me/intel/actions/{a['id']}/dismiss").status_code == 404
    assert other.post(f"/me/intel/actions/{a['id']}/draft").status_code == 404
    assert other.delete(f"/me/intel/labels/{a['target_key']}").status_code == 404
    assert client_for(None).get("/me/intel").status_code == 401
    del c.headers["X-CSRF-Token"]
    assert c.post(f"/me/intel/actions/{a['id']}/dismiss").status_code == 403


def test_disconnect_removes_phase9_rows(box):
    u, c = box
    _kinds(c)
    c.get("/me/intel/digest")
    assert c.post("/me/gmail/disconnect").status_code == 200
    for t in ("intel_actions", "intel_digests", "intel_labels", "intel_suggestions"):
        assert db.scalar(f"SELECT COUNT(*) FROM {t} WHERE user_id = ?", (u["id"],)) == 0
