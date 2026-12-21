"""Referral Intelligence (Phase 6): synthetic emails only, through the fake Gmail used by the inbox tests."""
import time

from app.saas import db, inbox, referral_intel as ri
from tests.test_saas_gmail import env as gmail_env  # noqa: F401  (autouse: fake token endpoint + Gmail client env)
from tests.test_saas_inbox import connected_user, g, msg, sent  # noqa: F401  (g is a fixture)

DAY = 86400


def refs(c, **params):
    r = c.get("/me/inbox/referrals", params=params)
    assert r.status_code == 200, r.text
    return r.json()


def ask(mid, to="priya.s@acme.com", thread="t1", at=None, body=None, subject="Referral request - Backend Engineer (R0123456)"):
    return sent(mid, subject, body or "Hi Priya,\nCould you please refer me for the Backend Engineer role (Job ID: R0123456)? "
                "https://acme.wd1.myworkdayjobs.com/en-US/careers/job/R0123456\nThanks", to=to, thread=thread, at=at)


def reply(mid, body, sender="Priya Sharma <priya.s@acme.com>", thread="t1", at=None, subject="Re: Referral request - Backend Engineer"):
    return msg(mid, subject, body, sender=sender, thread=thread, at=at)


# ---- extraction (pure) -----------------------------------------------------------------------------------------

def test_a_referral_request_needs_an_explicit_ask():
    assert ri.is_request("Referral request", "Could you please refer me for the SDE role?")
    assert ri.is_request("Hello", "I am seeking a referral for the Data Analyst opening at your company.")
    assert not ri.is_request("Application for SDE", "Please find my resume for the SDE role at Acme.")   # just applying
    assert not ri.is_request("Refer a friend!", "Refer a friend and earn a referral bonus of Rs 500")     # marketing


def test_reply_kinds_strongest_first_and_quotes_ignored():
    assert ri.reply_kind("", "Sorry, I can't refer for this role as I'm not in that team.")[0] == "declined"
    assert ri.reply_kind("", "Done! I have referred you, you should receive an email from the portal.")[0] == "submitted"
    assert ri.reply_kind("", "Sure, I'll refer you this week.")[0] == "promised"
    assert ri.reply_kind("", "Please send me your updated resume.")[0] == "resume_requested"
    assert ri.reply_kind("", "Can you share the job id?")[0] == "jobid_requested"
    assert ri.reply_kind("", "Thanks for reaching out, great to hear from you!")[0] == "response"   # friendly is not a referral
    quoted = "Thanks!\n\nOn Mon, 1 Dec 2026 at 10:00, Me <me@example.com> wrote:\n> could you refer me?\n> I'll refer you"
    assert ri.reply_kind("", quoted)[0] == "response"          # words inside the quoted original don't count


def test_status_transitions():
    now = 100 * DAY
    asked = [{"kind": "request", "from_you": 1, "at": now - 1 * DAY}]
    assert ri.status_from(asked, now, 7)[0] == "request_sent"
    assert ri.status_from([{**asked[0], "at": now - 4 * DAY}], now, 7)[0] == "awaiting_response"
    assert ri.status_from([{**asked[0], "at": now - 9 * DAY}], now, 7)[0] == "followup_needed"
    assert ri.status_from([{**asked[0], "at": now - 9 * DAY}], now, 14)[0] == "awaiting_response"   # threshold is configurable
    seq = asked + [{"kind": "response", "from_you": 0, "at": now}]
    assert ri.status_from(seq, now, 7)[0] == "response_received"
    assert ri.status_from(asked + [{"kind": "resume_requested", "from_you": 0, "at": now}], now, 7)[0] == "resume_requested"
    assert ri.status_from(asked + [{"kind": "promised", "from_you": 0, "at": now}], now, 7)[0] == "referral_promised"
    assert ri.status_from(asked + [{"kind": "promised", "from_you": 0, "at": now},
                                   {"kind": "submitted", "from_you": 0, "at": now + 1}], now, 7)[0] == "referral_submitted"
    assert ri.status_from(asked + [{"kind": "promised", "from_you": 0, "at": now},
                                   {"kind": "declined", "from_you": 0, "at": now + 1}], now, 7)[0] == "declined"


# ---- discovery through the inbox ------------------------------------------------------------------------------

def test_request_and_replies_become_one_conversation_with_history(gmail_env, g):
    u, c = connected_user(gmail_env)
    now = time.time()
    g.add(ask("s1", at=now - 5 * DAY),
          reply("r1", "Hi! Please send me your resume and I'll take a look.", at=now - 4 * DAY),
          sent("s2", "Re: Referral request - Backend Engineer", "Attached my resume. Thank you!", to="priya.s@acme.com",
               thread="t1", at=now - 4 * DAY + 600),
          reply("r2", "Done, I have referred you. You should receive an email from Workday soon.", at=now - 2 * DAY))
    c.post("/me/inbox/sync")
    out = refs(c)
    assert out["total"] == 1
    v = out["items"][0]
    assert v["status"] == "referral_submitted"
    assert v["contact"] == {"email": "priya.s@acme.com", "name": "Priya Sharma", "company": "Acme", "role": None}
    assert v["req_id"] == "R0123456" and "myworkdayjobs.com" in v["job_url"]
    assert [e["kind"] for e in v["events"]] == ["request", "resume_requested", "you_replied", "submitted"]
    assert all(len(e["evidence"]) <= 300 for e in v["events"])
    assert out["summary"]["contacts"] == 1 and out["summary"]["requests_sent"] == 1
    # referral mail never shows up as a job application
    apps = c.get("/me/inbox/applications").json()["items"]
    assert not any(a["company"] == "Acme" for a in apps)


def test_unanswered_request_needs_follow_up_after_the_users_threshold(gmail_env, g):
    u, c = connected_user(gmail_env)
    g.add(ask("s1", at=time.time() - 10 * DAY))
    c.post("/me/inbox/sync")
    v = refs(c)["items"][0]
    assert v["status"] == "followup_needed" and v["contact"]["name"] == "Priya"      # from the greeting "Hi Priya,"
    assert c.put("/me/inbox/referrals/prefs", json={"followup_days": 14}).status_code == 200
    assert refs(c)["items"][0]["status"] == "awaiting_response"
    assert c.put("/me/inbox/referrals/prefs", json={"followup_days": 0}).status_code == 422


def test_discovery_is_idempotent_and_history_only_grows_on_change(gmail_env, g):
    u, c = connected_user(gmail_env)
    g.add(ask("s1", at=time.time() - 3 * DAY), reply("r1", "Sure, I'll refer you."))
    c.post("/me/inbox/sync")
    for _ in range(3):
        refs(c)
        ri.discover(u["id"])
    assert db.scalar("SELECT COUNT(*) FROM referral_conversations WHERE user_id = ?", (u["id"],)) == 1
    assert db.scalar("SELECT COUNT(*) FROM referral_contacts WHERE user_id = ?", (u["id"],)) == 1
    cid = db.scalar("SELECT id FROM referral_conversations WHERE user_id = ?", (u["id"],))
    assert db.scalar("SELECT COUNT(*) FROM referral_conversation_events WHERE conversation_id = ?", (cid,)) == 2
    assert db.scalar("SELECT COUNT(*) FROM referral_status_history WHERE conversation_id = ?", (cid,)) == 1


def test_one_person_two_roles_is_one_contact_two_conversations_and_colleagues_stay_apart(gmail_env, g):
    u, c = connected_user(gmail_env)
    now = time.time()
    g.add(ask("s1", thread="t1", at=now - 3 * DAY),
          ask("s2", thread="t2", at=now - 3 * DAY, subject="Referral request - Data Engineer",
              body="Hi Priya,\nCould you refer me for the Data Engineer role as well?"),
          ask("s3", thread="t3", to="ravi.k@acme.com", at=now - 3 * DAY, subject="Referral request - Backend Engineer",
              body="Hi Ravi,\nCould you please refer me for the Backend Engineer role?"))
    c.post("/me/inbox/sync")
    out = refs(c)
    assert out["total"] == 3
    assert db.scalar("SELECT COUNT(*) FROM referral_contacts WHERE user_id = ?", (u["id"],)) == 2   # Priya once, Ravi once
    assert out["summary"]["contacts"] == 2 and out["summary"]["companies"] == 1


def test_marketing_alerts_and_plain_applications_are_not_referrals(gmail_env, g):
    u, c = connected_user(gmail_env)
    g.add(msg("m1", "Refer a friend and earn", "Refer a friend to Acme and get a referral bonus!", sender="Acme <news@acme.com>"),
          msg("m2", "Thank you for applying", "Thank you for applying for the Backend Engineer role. We received your application.",
              sender="Acme <jobs@acme.com>"),
          sent("m3", "Application for Backend Engineer", "Please find my resume for the Backend Engineer role.", to="hr@acme.com"),
          msg("m4", "Online assessment", "Please complete the online assessment for the role you applied for.",
              sender="HackerRank <no-reply@hackerrank.com>"))
    c.post("/me/inbox/sync")
    assert refs(c)["total"] == 0


def test_an_employee_saying_they_referred_you_is_found_and_flagged_for_review(gmail_env, g):
    u, c = connected_user(gmail_env)
    g.add(msg("e1", "Your referral", "Hi, I have referred you for the SRE role at Zeta. Referral submitted on the portal.",
              sender="Kiran <kiran@zeta.io>"))
    c.post("/me/inbox/sync")
    v = refs(c)["items"][0]
    assert v["status"] == "referral_submitted" and v["needs_review"]
    assert "No referral request from you" in v["review_reason"]


def test_application_link_needs_company_and_role_or_requisition(gmail_env, g):
    u, c = connected_user(gmail_env)
    now = time.time()
    g.add(msg("a1", "Thank you for applying", "Thank you for applying for the Backend Engineer role at Acme. Job ID: R0123456. "
              "We received your application.", sender="Acme Careers <careers@acme.com>", at=now - 6 * DAY),
          msg("a2", "Thank you for applying", "Thank you for applying for the Sales Manager role at Acme. We received your application.",
              sender="Acme Careers <careers@acme.com>", thread="t-sales", at=now - 6 * DAY),
          ask("s1", at=now - 3 * DAY))
    c.post("/me/inbox/sync")
    v = refs(c)["items"][0]
    assert v["application"] and v["application"]["job_title"] == "Backend Engineer"
    g.add(ask("s9", thread="t9", to="sam@other.com", at=now - 2 * DAY, subject="Referral request",
              body="Hi Sam,\nCould you please refer me? I'm interested in a role at your company."))
    c.post("/me/inbox/sync")
    other = [i for i in refs(c)["items"] if i["thread_id"] == "t9"][0]
    assert other["application"] is None                       # no company/role evidence: not linked


def test_manual_review_override_and_search(gmail_env, g):
    u, c = connected_user(gmail_env)
    g.add(ask("s1", at=time.time() - 3 * DAY), reply("r1", "Thanks for reaching out!"))
    c.post("/me/inbox/sync")
    v = refs(c)["items"][0]
    assert v["status"] == "response_received" and v["needs_review"]
    r = c.patch(f"/me/inbox/referrals/{v['id']}", json={"status": "referral_promised", "reviewed": True})
    assert r.status_code == 200
    v2 = refs(c)["items"][0]
    assert v2["status"] == "referral_promised" and v2["overridden"] and not v2["needs_review"]
    assert v2["history"][-1]["source"] == "user"
    assert refs(c, q="priya")["total"] == 1 and refs(c, q="backend acme")["total"] == 1 and refs(c, q="nobody")["total"] == 0
    assert refs(c, status="referral_promised")["total"] == 1
    assert c.get("/me/inbox/referrals", params={"status": "bogus"}).status_code == 422
    assert c.patch(f"/me/inbox/referrals/{v['id']}", json={"status": "bogus"}).status_code == 422
    c.patch(f"/me/inbox/referrals/{v['id']}", json={"status": None})
    assert refs(c)["items"][0]["status"] == "response_received"


def test_other_users_cannot_see_or_change_a_referral(gmail_env, g):
    u, c = connected_user(gmail_env)
    g.add(ask("s1", at=time.time() - 3 * DAY))
    c.post("/me/inbox/sync")
    cid = refs(c)["items"][0]["id"]
    u2, c2 = connected_user(gmail_env)
    assert refs(c2)["total"] == 0
    assert c2.patch(f"/me/inbox/referrals/{cid}", json={"reviewed": True}).status_code == 404


def test_disconnecting_gmail_removes_referral_data_built_from_it(gmail_env, g):
    u, c = connected_user(gmail_env)
    g.add(ask("s1", at=time.time() - 3 * DAY))
    c.post("/me/inbox/sync")
    refs(c)
    from app.saas import gmail
    with db.tx() as t:
        gmail.delete_for_user(t, u["id"])
    for table in ("referral_conversations", "referral_contacts"):
        assert db.scalar(f"SELECT COUNT(*) FROM {table} WHERE user_id = ?", (u["id"],)) == 0


def test_summary_totals_are_not_narrowed_by_search(gmail_env, g):
    u, c = connected_user(gmail_env)
    g.add(ask("s1", thread="t1", at=time.time() - 3 * DAY),
          ask("s2", thread="t2", to="ravi.k@zeta.io", at=time.time() - 3 * DAY, body="Hi Ravi,\nCould you please refer me?"))
    c.post("/me/inbox/sync")
    out = refs(c, q="ravi")
    assert out["total"] == 1 and out["counts"]["conversations"] == 1
    assert out["summary"]["conversations"] == 2 and out["summary"]["contacts"] == 2 and out["summary"]["companies"] == 2
