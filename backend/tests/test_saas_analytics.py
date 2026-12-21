"""Career Analytics (Phase 8). Synthetic mail through the fake Gmail only; analytics itself never calls Gmail."""
import csv
import io
import time

import pytest

from app.saas import analytics, db, inbox
from tests.saas_helpers import client_for, new_user
from tests.test_saas_gmail import env as gmail_env  # noqa: F401
from tests.test_saas_inbox import connected_user, g, msg, sent  # noqa: F401

DAY = 86400


# ---- pure calculations ------------------------------------------------------------------------------------
def _app(stage="no_reply", review=False, cats=(), proof_at=None, at=1_700_000_000, company="Acme", title="Engineer"):
    tl = ([{"at": proof_at, "category": "applied_confirmation", "applicant_side": True}] if proof_at else []) + \
         [{"at": at + i * DAY, "category": c, "applicant_side": False} for i, c in enumerate(cats, 1)]
    return {"key": f"k{id(tl)}", "company": company, "job_title": title, "req_id": None, "stage": stage,
            "stage_label": inbox.STAGE_LABEL[stage], "applied_at": proof_at or at, "last_at": at, "timeline": tl,
            "needs_review": review, "review_reason": "check" if review else None}


def test_rates_below_the_minimum_sample_are_not_reported():
    assert analytics.rate(3, 9) == {"num": 3, "den": 9, "pct": None, "enough": False}
    assert analytics.rate(3, 10) == {"num": 3, "den": 10, "pct": 30.0, "enough": True}
    assert analytics.rate(0, 0)["pct"] is None


def test_reached_stages_survive_a_later_rejection():
    r = analytics.app_row(_app("rejected", cats=("application_received", "interview_invitation", "rejection")))
    assert r["interview"] and r["rejected"] and r["acknowledged"] and not r["offer"]


def test_no_reply_is_not_acknowledged():
    r = analytics.app_row(_app("no_reply"))
    assert not r["acknowledged"] and r["response_days"] is None


def test_response_time_needs_proof_of_applying_and_ignores_auto_acknowledgements():
    t0 = 1_700_000_000
    # no proof of when you applied: not measured
    assert analytics.app_row(_app("rejected", cats=("rejection",), at=t0))["response_days"] is None
    # proof, then an instant auto "we received it", then a rejection 3 days after applying
    a = _app("rejected", cats=("application_received", "rejection"), proof_at=t0 - DAY, at=t0)
    a["timeline"][1]["at"] = t0 - DAY + 60
    a["timeline"][2]["at"] = t0 + 2 * DAY
    assert analytics.app_row(a)["response_days"] == 3.0


def test_review_entries_count_in_totals_but_not_in_conversions():
    rows = [analytics.app_row(_app("interview", cats=("interview_invitation",))) for _ in range(10)]
    rows += [analytics.app_row(_app("offer", review=True, cats=("offer",)))]
    s = analytics.app_summary(rows)
    assert s["total"] == 11 and s["review"] == 1 and s["offer"] == 1
    assert s["conversion"]["offer"] == {"num": 0, "den": 10, "pct": 0.0, "enough": True}
    assert s["conversion"]["interview"]["pct"] == 100.0


def test_small_samples_say_not_enough():
    s = analytics.app_summary([analytics.app_row(_app("interview", cats=("interview_invitation",)))])
    assert s["conversion"]["interview"]["pct"] is None and s["conversion"]["interview"]["den"] == 1
    assert s["response_time"]["median_days"] is None


def test_company_title_and_trend_breakdowns():
    t = 1_767_225_600   # 2026-01-01 (UTC); grouping uses local dates
    rows = [analytics.app_row(_app(at=t, company="Acme", title="Data Analyst")),
            analytics.app_row(_app(at=t + 40 * DAY, company="Acme Pvt Ltd", title="Backend Engineer")),
            analytics.app_row(_app(at=t + 41 * DAY, company=None, title=None))]
    s = analytics.app_summary(rows)
    assert s["companies"][0]["applications"] == 2                       # "Acme" and "Acme Pvt Ltd" are one employer
    assert any(c["company"] == "Unknown company" for c in s["companies"])  # missing names stay visible, not invented
    assert {x["job_title"] for x in s["titles"]} == {"Data Analyst", "Backend Engineer", "Role not stated"}
    assert sum(m["count"] for m in s["monthly"]) == 3 and len(s["monthly"]) == 2
    assert sum(w["count"] for w in s["weekly"]) == 3


def test_filters():
    rows = [analytics.app_row(_app("rejected", at=1_767_225_600, company="Acme", title="Data Analyst")),
            analytics.app_row(_app("no_reply", at=1_767_225_600 + 30 * DAY, company="Globex", title="Engineer"))]
    assert len(analytics.filter_apps(rows, None, None, "acme", None, None)) == 1
    assert len(analytics.filter_apps(rows, None, None, None, "engineer", None)) == 1
    assert len(analytics.filter_apps(rows, None, None, None, None, "rejected")) == 1
    assert len(analytics.filter_apps(rows, 1_767_225_600 + DAY, None, None, None, None)) == 1


def test_referral_summary_and_verified_link_only():
    base = {"thread_id": "t", "job_title": None, "started_at": 1, "last_activity_at": 2, "review_reason": None,
            "contact": {"email": "a@x.com", "name": "A"}, "events": [{"kind": "request", "from_you": True}]}
    convs = [
        {**base, "id": 1, "status": "followup_needed", "status_label": "Follow-up needed", "company": None,
         "last_response_at": None, "needs_review": True, "application": {"stage_label": "Interview"}},
        {**base, "id": 2, "status": "referral_submitted", "status_label": "Referral submitted", "company": "Acme",
         "last_response_at": 5, "needs_review": False, "application": {"stage_label": "Interview"}},
    ]
    s = analytics.ref_summary([analytics.ref_row(c) for c in convs])
    assert s["conversations"] == 2 and s["contacts"] == 1 and s["requests_sent"] == 2
    assert s["followup_needed"] == 1 and s["submitted"] == 1 and s["responses"] == 1 and s["review"] == 1
    assert s["linked"] == 1                         # the conversation that needs review does not count as linked
    assert s["to_interview"]["pct"] is None and s["to_interview"]["den"] == 1


def test_csv_cells_cannot_start_a_formula():
    assert analytics._cell("=HYPERLINK(1)") == "'=HYPERLINK(1)" and analytics._cell("@x") == "'@x"
    assert analytics._cell(None) == "" and analytics._cell("Acme") == "Acme"


# ---- API on synthetic mail --------------------------------------------------------------------------------
@pytest.fixture
def mailbox(gmail_env, g):
    u, c = connected_user(gmail_env)
    now = time.time()
    g.add(
        # one application, the same email twice in one thread: still ONE application
        msg("a1", "Thank you for applying", "Thank you for applying for the Data Analyst role at Cognizant.",
            sender="Cognizant Careers <careers@cognizant.com>", thread="t-c1", at=now - 9 * DAY),
        msg("a1b", "Thank you for applying", "Thank you for applying for the Data Analyst role at Cognizant.",
            sender="Cognizant Careers <careers@cognizant.com>", thread="t-c1", at=now - 9 * DAY + 5),
        # a second role at the same company: a separate application
        msg("a2", "Thank you for applying", "Thank you for applying for the Program Manager role at Cognizant.",
            sender="Cognizant Careers <careers@cognizant.com>", thread="t-c2", at=now - 8 * DAY),
        msg("a3", "Interview invitation - Data Analyst", "We would like to invite you to an interview for the Data Analyst position at Cognizant.",
            sender="<talentacquisition@cognizant.com>", thread="t-c1", at=now - 5 * DAY),
        # a job alert / marketing mail: never an application
        msg("m1", "10 new jobs for you", "Jobs you may like: Data Analyst at Acme. Unsubscribe.",
            sender="Job Alerts <alerts@jobs-mailer.example>", at=now - 4 * DAY),
    )
    assert c.post("/me/inbox/sync").status_code == 200
    return u, c


def _fingerprint():
    return [db.all_(f"SELECT * FROM {t} ORDER BY id") for t in
            ("gmail_messages", "referrals", "referral_conversations", "referral_contacts", "outreach_drafts")]


def test_overview_counts_on_synthetic_mail(mailbox, g):
    u, c = mailbox
    calls = len(g.calls) if hasattr(g, "calls") else None
    before = _fingerprint()
    r = c.get("/me/analytics")
    assert r.status_code == 200, r.text
    a = r.json()["applications"]
    co = [x for x in a["companies"] if x["company"] == "Cognizant"]
    assert co and co[0]["applications"] == 2                           # two roles, the repeated email merged
    assert a["total"] == 2 and a["interview"] == 1
    assert a["conversion"]["interview"]["pct"] is None                 # 2 applications: not enough data
    assert _fingerprint() == before                                    # analytics changed nothing
    if calls is not None:
        assert len(g.calls) == calls                                   # and made no Gmail request


def test_filters_through_the_api(mailbox):
    u, c = mailbox
    assert c.get("/me/analytics", params={"title": "program"}).json()["applications"]["total"] == 1
    assert c.get("/me/analytics", params={"status": "interview"}).json()["applications"]["total"] == 1
    assert c.get("/me/analytics", params={"company": "nobody"}).json()["applications"]["total"] == 0
    assert c.get("/me/analytics", params={"status": "bogus"}).status_code == 422
    assert c.get("/me/analytics", params={"start": "2026-13-01"}).status_code == 422


def test_csv_exports_hold_no_email_content(mailbox):
    u, c = mailbox
    r = c.get("/me/analytics/applications.csv")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    rows = list(csv.reader(io.StringIO(r.text)))
    assert rows[0][0] == "company" and len(rows) == 3
    for bad in ("Thank you for applying", "invite you", "talentacquisition@", "careers@", "token"):
        assert bad not in r.text
    rr = c.get("/me/analytics/referrals.csv")
    assert rr.status_code == 200 and rr.text.splitlines()[0].startswith("company,job_title,status")


def test_analytics_is_private_to_each_account(mailbox):
    other = client_for(new_user())
    r = other.get("/me/analytics")
    assert r.status_code in (200, 409)
    if r.status_code == 200:
        assert r.json()["applications"]["total"] == 0
    assert client_for(None).get("/me/analytics").status_code == 401
    assert client_for(None).get("/me/analytics/applications.csv").status_code == 401


# ---- Phase 9 correction: "Got a response" uses only applications with proof you applied ----------------------
def test_response_rate_excludes_applications_known_only_from_employer_mail():
    t0 = 1_700_000_000
    proven_replied = [analytics.app_row(_app("rejected", cats=("rejection",), proof_at=t0 - DAY, at=t0)) for _ in range(3)]
    proven_silent = [analytics.app_row(_app("no_reply", proof_at=t0 - DAY, at=t0)) for _ in range(9)]
    employer_only = [analytics.app_row(_app("received", cats=("application_received",), at=t0)) for _ in range(20)]
    review_proven = [analytics.app_row(_app("rejected", review=True, cats=("rejection",), proof_at=t0 - DAY, at=t0))]
    s = analytics.app_summary(proven_replied + proven_silent + employer_only + review_proven)
    assert s["conversion"]["response"] == {"num": 3, "den": 12, "pct": 25.0, "enough": True}
    # the other Phase 8 figures keep their original definitions
    assert s["total"] == 33 and s["acknowledged"] == 24 and s["no_response"] == 9
    assert s["conversion"]["interview"]["den"] == 32 and s["conversion"]["offer"]["den"] == 32


def test_response_rate_with_no_proven_applications_is_not_enough_data():
    s = analytics.app_summary([analytics.app_row(_app("received", cats=("application_received",))) for _ in range(15)])
    assert s["conversion"]["response"] == {"num": 0, "den": 0, "pct": None, "enough": False}


def test_response_rate_proof_includes_job_board_confirmations_and_your_own_email():
    t0 = 1_700_000_000
    a = _app("no_reply", proof_at=t0)                                 # job-board confirmation (applicant side)
    b = _app("no_reply", at=t0)
    b["timeline"] = [{"at": t0, "category": "application_sent", "applicant_side": True}]
    assert analytics.app_row(a)["proof"] and analytics.app_row(b)["proof"]
    assert not analytics.app_row(_app("received", cats=("application_received",)))["proof"]


def test_response_rate_on_synthetic_mail_counts_only_your_sent_application(mailbox, g):
    u, c = mailbox
    conv = c.get("/me/analytics").json()["applications"]["conversion"]["response"]
    assert conv["den"] == 0                                            # both Cognizant entries are employer-only
    g.add(sent("me1", "Application for QA Engineer", "Dear team,\nPlease find my resume for the QA Engineer role at Nimbus.",
               to="jobs@nimbus.dev", thread="t-n", at=time.time() - 3 * DAY))
    c.post("/me/inbox/sync")
    conv = c.get("/me/analytics").json()["applications"]["conversion"]["response"]
    assert conv["num"] == 0 and conv["den"] == 1
