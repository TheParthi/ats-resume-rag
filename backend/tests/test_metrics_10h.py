"""10H regressions: honest rates and counts, classifier conflicts, SSRF guard, Razorpay without keys."""
import ipaddress
import sys

import pytest

from app import job_recommend
from app.saas import analytics as an, billing, intel

sys.path.insert(0, "tests")
from test_saas_inbox import cls  # noqa: E402

T = 1.7e9


def _app(cats, proof=True):
    tl = ([{"applicant_side": True, "at": T, "category": "application_sent"}] if proof else []) + \
         [{"applicant_side": False, "at": T + 60 * (i + 1), "category": c} for i, c in enumerate(cats)]
    return {"key": "k", "company": "Acme", "job_title": "Dev", "req_id": None, "stage": "applied", "stage_label": "Applied",
            "applied_at": T, "last_at": T, "needs_review": False, "review_reason": None, "timeline": tl}


def test_automatic_receipt_is_acknowledged_but_not_a_response():
    r = an.app_row(_app(["application_received"]))
    assert r["acknowledged"] is True and r["responded"] is False
    assert an.app_row(_app(["application_received", "interview_invitation"]))["responded"] is True


def test_referral_reply_rate_cannot_pass_100_percent():
    base = {"linked_stage": None, "contact_key": "c", "status": "response_received", "needs_review": False,
            "linked_interview": False, "started_at": T}
    rows = [{**base, "request_sent": True, "responded": i < 5} for i in range(10)] + \
           [{**base, "request_sent": False, "responded": True} for _ in range(10)]   # conversations they started
    s = an.ref_summary(rows)
    assert s["response_rate"]["num"] == 5 and s["response_rate"]["den"] == 10
    assert s["responses"] <= s["requests_sent"]


def test_digest_counts_interviews_per_application_not_per_email():
    a = _app(["interview_invitation", "interview_scheduling", "interview_scheduling"])
    assert intel.digest_counts([a], T - 1, T + 86400)["interviews"] == 1


@pytest.mark.parametrize("subject,body", [
    ("Interview update", "We regret to inform you that your interviewer is unavailable tomorrow. "
                         "Please share your availability for a new interview slot."),
    ("Your application", "Thank you for your application. The position has been filled internally for one location, "
                         "but we are still reviewing you for Bangalore."),
])
def test_rejection_words_with_scheduling_or_review_go_to_a_person(subject, body):
    assert cls(subject, body)["category"] == "uncertain"


def test_plain_rejection_is_still_a_rejection():
    assert cls("Update", "Thank you for completing the assessment. We have decided to move forward with other "
                         "candidates.")["category"] == "rejection"


def test_job_status_check_refuses_cgnat(monkeypatch):
    monkeypatch.setattr(job_recommend.socket, "getaddrinfo", lambda h, p, *a, **k: [(0, 0, 0, "", ("100.64.0.1", 0))])
    assert job_recommend._safe_host("x.example") is not None
    assert not ipaddress.ip_address("100.64.0.1").is_global


def test_checkout_signature_fails_without_a_key(monkeypatch):
    monkeypatch.setattr(billing, "_secret", lambda: "")
    import hashlib, hmac
    forged = hmac.new(b"", b"o|p", hashlib.sha256).hexdigest()
    assert billing.checkout_signature_ok("o", "p", forged) is False
