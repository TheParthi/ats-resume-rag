"""Career Analytics (Phase 8): application and referral figures built ONLY from what Landed already stored.

Read-only by design: it calls inbox.applications() and referral_intel.conversations(), which only read. It never
runs the purge, reclassify or referral discovery that the list pages run, never calls Gmail and never writes.

Accuracy rules
- One application = one entry from inbox.applications() (repeated emails are already merged; two roles at one company
  stay two entries; alerts, marketing and unrelated mail never reach it).
- "Reached" stages come from the employer emails in the timeline, so an interview later followed by a rejection still
  counts as an interview.
- Entries that need manual review stay visible and counted in totals, but are left out of every conversion rate.
- Every rate carries its sample size; below MIN_SAMPLE it is reported as not enough data (value None).
- Response time is measured only when there is proof of when you applied (your own email or a job-board
  confirmation) and a later employer update that is not an automatic acknowledgement.
"""
from __future__ import annotations

import csv
import datetime as dt
import io
import statistics
import time

from fastapi import APIRouter, Query, Request
from fastapi.responses import Response

from . import inbox, referral_intel

router = APIRouter(prefix="/me/analytics")

MIN_SAMPLE = 10
ASSESSMENT = ("online_assessment", "technical_assessment", "info_request")
INTERVIEW = ("interview_invitation", "interview_scheduling")
STAGES = tuple(inbox.STAGE_LABEL)
# "We received your application" mail is sent automatically within seconds, so it says nothing about how fast an
# employer responds. Response time counts from the first update after that (review, assessment, interview, decision).
AUTO_ACK = ("application_received", "general_update", "uncertain")
AWAITING = ("request_sent", "awaiting_response")
RESPONDED = ("response_received", "resume_requested", "referral_promised", "referral_submitted", "declined")


def rate(num: int, den: int) -> dict:
    return {"num": num, "den": den, "pct": round(100 * num / den, 1) if den >= MIN_SAMPLE else None,
            "enough": den >= MIN_SAMPLE}


def _day(ts: float) -> dt.date:
    return dt.datetime.fromtimestamp(ts).date()


def week_key(ts: float) -> str:
    y, w, _ = _day(ts).isocalendar()
    return f"{y}-W{w:02d}"


def month_key(ts: float) -> str:
    return _day(ts).strftime("%Y-%m")


def app_row(a: dict) -> dict:
    """The analytics view of one application: no subjects, senders or email text."""
    employer = [t for t in a["timeline"] if not t["applicant_side"]]
    proof = [t for t in a["timeline"] if t["applicant_side"]]
    cats = {t["category"] for t in employer}
    first_reply = next((t["at"] for t in employer if proof and t["at"] > proof[0]["at"] and t["category"] not in AUTO_ACK), None)
    # A few stored entries carry a sender address where the company name should be. That is not a company name:
    # show it as unknown rather than export an address or guess a name from it.
    company = a["company"] if a["company"] and "@" not in a["company"] else None
    return {
        "key": a["key"], "company": company, "job_title": a["job_title"], "req_id": a["req_id"],
        "stage": a["stage"], "stage_label": a["stage_label"], "applied_at": a["applied_at"], "last_at": a["last_at"],
        "acknowledged": bool(employer),
        # 10H: a real response is an employer email other than the automatic "we received it" receipt; response
        # rates use this, so automatic receipts can no longer make every application look answered.
        "responded": any(t["category"] not in AUTO_ACK for t in employer),
        "assessment": bool(cats & set(ASSESSMENT)) or a["stage"] == "assessment",
        "interview": bool(cats & set(INTERVIEW)) or a["stage"] == "interview",
        "rejected": a["stage"] == "rejected", "offer": a["stage"] == "offer",
        "response_days": round((first_reply - proof[0]["at"]) / 86400, 1) if first_reply else None,
        "needs_review": a["needs_review"], "review_reason": a["review_reason"],
        "proof": bool(proof),      # your own email or a job-board confirmation shows you applied
    }


def _match(text: str | None, q: str | None) -> bool:
    return not q or all(w in (text or "").lower() for w in q.lower().split())


def filter_apps(rows: list[dict], start: float | None, end: float | None, company: str | None, title: str | None,
                status: str | None) -> list[dict]:
    return [r for r in rows if (start is None or r["applied_at"] >= start) and (end is None or r["applied_at"] < end)
            and _match(r["company"], company) and _match(r["job_title"], title) and (not status or r["stage"] == status)]


def _trend(ts: list[float], key) -> list[dict]:
    counts: dict[str, int] = {}
    for t in ts:
        counts[key(t)] = counts.get(key(t), 0) + 1
    return [{"period": k, "count": counts[k]} for k in sorted(counts)]


def app_summary(rows: list[dict]) -> dict:
    sure = [r for r in rows if not r["needs_review"]]
    times = [r["response_days"] for r in sure if r["response_days"] is not None]
    by_co: dict[str, dict] = {}
    for r in rows:
        k = inbox._key(r["company"]) or "?"
        c = by_co.setdefault(k, {"company": r["company"] or "Unknown company", "applications": 0, "acknowledged": 0,
                                 "interview": 0, "offer": 0, "rejected": 0, "review": 0})
        c["applications"] += 1
        for f in ("acknowledged", "interview", "offer", "rejected"):
            c[f] += r[f]
        c["review"] += r["needs_review"]
    titles: dict[str, dict] = {}
    for r in rows:
        k = inbox._role_key(r["job_title"]) if r["job_title"] else ""
        t = titles.setdefault(k, {"job_title": r["job_title"] or "Role not stated", "applications": 0, "interview": 0, "offer": 0})
        t["applications"] += 1
        t["interview"] += r["interview"]
        t["offer"] += r["offer"]
    return {
        "total": len(rows), "review": len(rows) - len(sure),
        "acknowledged": sum(r["acknowledged"] for r in rows), "no_response": sum(not r["acknowledged"] for r in rows),
        "assessment": sum(r["assessment"] for r in rows), "interview": sum(r["interview"] for r in rows),
        "rejected": sum(r["rejected"] for r in rows), "offer": sum(r["offer"] for r in rows),
        "stages": {s: sum(r["stage"] == s for r in rows) for s in STAGES},
        "conversion": {
            # Only applications with proof YOU applied (your own email or a job-board confirmation). An entry Landed
            # knows about only from an employer email has "responded" by construction and would inflate the rate.
            "response": rate(sum(r["responded"] for r in sure if r["proof"]), sum(1 for r in sure if r["proof"])),
            "interview": rate(sum(r["interview"] for r in sure), len(sure)),
            "offer": rate(sum(r["offer"] for r in sure), len(sure)),
        },
        "response_time": {"n": len(times), "enough": len(times) >= MIN_SAMPLE,
                          "median_days": round(statistics.median(times), 1) if len(times) >= MIN_SAMPLE else None,
                          "measurable_of": len(sure)},
        "weekly": _trend([r["applied_at"] for r in rows], week_key),
        "monthly": _trend([r["applied_at"] for r in rows], month_key),
        "companies": sorted(by_co.values(), key=lambda c: (-c["applications"], c["company"].lower())),
        "titles": sorted(titles.values(), key=lambda t: (-t["applications"], t["job_title"].lower())),
    }


def ref_row(c: dict) -> dict:
    """The analytics view of one referral conversation: no email text, no contact address."""
    linked = c["application"] if c["application"] and not c["needs_review"] else None
    return {
        "id": c["id"], "status": c["status"], "status_label": c["status_label"], "company": c["company"],
        "job_title": c["job_title"], "started_at": c["started_at"], "last_activity_at": c["last_activity_at"],
        "responded": c["last_response_at"] is not None or c["status"] in RESPONDED,
        "request_sent": any(e["kind"] in ("request", "followup") and e["from_you"] for e in c["events"]),
        "contact_key": (c["contact"] or {}).get("email"),
        "contact_name": (c["contact"] or {}).get("name"),
        "linked_stage": linked["stage_label"] if linked else None,
        "linked_interview": bool(linked) and linked["stage_label"] in (inbox.STAGE_LABEL["interview"], inbox.STAGE_LABEL["offer"]),
        "needs_review": c["needs_review"], "review_reason": c["review_reason"],
    }


def ref_summary(rows: list[dict]) -> dict:
    linked = [r for r in rows if r["linked_stage"]]
    by = {s: sum(r["status"] == s for r in rows) for s in referral_intel.STATUSES}
    return {
        "conversations": len(rows), "contacts": len({r["contact_key"] for r in rows if r["contact_key"]}),
        "requests_sent": sum(r["request_sent"] for r in rows),
        "awaiting": sum(r["status"] in AWAITING for r in rows), "responses": sum(r["responded"] for r in rows if r["request_sent"]),
        "resume_requested": by["resume_requested"], "promised": by["referral_promised"],
        "submitted": by["referral_submitted"], "declined": by["declined"], "followup_needed": by["followup_needed"],
        "review": sum(r["needs_review"] for r in rows), "statuses": by,
        "linked": len(linked),
        "to_interview": rate(sum(r["linked_interview"] for r in linked), len(linked)),
        # 10H: numerator and denominator are the same set (requests you sent), so the rate can't pass 100%.
        "response_rate": rate(sum(r["responded"] for r in rows if not r["needs_review"] and r["request_sent"]),
                              sum(1 for r in rows if not r["needs_review"] and r["request_sent"])),
        "monthly": _trend([r["started_at"] for r in rows], month_key),
    }


def _ts(d: str | None, end: bool = False) -> float | None:
    if not d:
        return None
    x = dt.datetime.strptime(d, "%Y-%m-%d") + (dt.timedelta(days=1) if end else dt.timedelta())
    return x.timestamp()


def gather(user_id: int, start=None, end=None, company=None, title=None, status=None, ref_status=None):
    apps = filter_apps([app_row(a) for a in inbox.applications(user_id)], start, end, company, title, status)
    refs = [ref_row(c) for c in referral_intel.conversations(user_id)]
    refs = [r for r in refs if (start is None or r["started_at"] >= start) and (end is None or r["started_at"] < end)
            and _match(r["company"], company) and _match(r["job_title"], title) and (not ref_status or r["status"] == ref_status)]
    return apps, refs


def _user(request: Request) -> dict:
    return inbox._user(request)


def _dates(start: str | None, end: str | None):
    from fastapi import HTTPException
    try:
        return _ts(start), _ts(end, end=True)
    except ValueError:
        raise HTTPException(status_code=422, detail="Dates must look like 2026-01-31.") from None


# Each parameter needs its own Query object (FastAPI keeps per-parameter state on it).
def DATE():
    return Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$")


def TEXT():
    return Query(None, max_length=80)


@router.get("")
def overview(request: Request, start: str | None = DATE(), end: str | None = DATE(), company: str | None = TEXT(),
             title: str | None = TEXT(), status: str | None = Query(None, max_length=40),
             ref_status: str | None = Query(None, max_length=40)):
    user = _user(request)
    if status and status not in STAGES:
        from fastapi import HTTPException
        raise HTTPException(status_code=422, detail="Unknown status.")
    if ref_status and ref_status not in referral_intel.STATUSES:
        from fastapi import HTTPException
        raise HTTPException(status_code=422, detail="Unknown referral status.")
    s, e = _dates(start, end)
    apps, refs = gather(user["id"], s, e, company, title, status, ref_status)
    pending = {
        "applications_review": [{"key": r["key"], "company": r["company"], "job_title": r["job_title"],
                                 "reason": r["review_reason"]} for r in apps if r["needs_review"]][:50],
        "referrals_review": [{"id": r["id"], "company": r["company"], "status_label": r["status_label"],
                              "reason": r["review_reason"]} for r in refs if r["needs_review"]],
        "followups": [{"id": r["id"], "company": r["company"], "contact_name": r["contact_name"]}
                      for r in refs if r["status"] == "followup_needed"],
        "awaiting_long": sum(1 for r in apps if not r["acknowledged"] and r["applied_at"] < time.time() - 30 * 86400),
    }
    return {"applications": app_summary(apps), "referrals": ref_summary(refs), "pending": pending,
            "min_sample": MIN_SAMPLE, "stage_labels": inbox.STAGE_LABEL, "referral_labels": referral_intel.STATUS_LABEL,
            "generated_at": time.time()}


def _cell(v) -> str:
    """CSV cell safe to open in a spreadsheet: a leading = + - @ is neutralised."""
    s = "" if v is None else str(v)
    return "'" + s if s[:1] in ("=", "+", "-", "@", "\t", "\r") else s


def _csv(name: str, header: list[str], rows: list[list]) -> Response:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(header)
    for r in rows:
        w.writerow([_cell(v) for v in r])
    return Response(buf.getvalue(), media_type="text/csv; charset=utf-8",
                     headers={"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store"})


def _iso(ts: float | None) -> str:
    return _day(ts).isoformat() if ts else ""


@router.get("/applications.csv")
def applications_csv(request: Request, start: str | None = DATE(), end: str | None = DATE(), company: str | None = TEXT(),
                     title: str | None = TEXT(), status: str | None = Query(None, max_length=40)):
    user = _user(request)
    s, e = _dates(start, end)
    apps, _ = gather(user["id"], s, e, company, title, status if status in STAGES else None)
    return _csv("landed-applications.csv",
                ["company", "job_title", "req_id", "applied_on", "last_activity_on", "current_stage", "acknowledged",
                 "assessment", "interview", "rejected", "offer", "first_response_days", "needs_review"],
                [[r["company"], r["job_title"], r["req_id"], _iso(r["applied_at"]), _iso(r["last_at"]), r["stage_label"],
                  int(r["acknowledged"]), int(r["assessment"]), int(r["interview"]), int(r["rejected"]), int(r["offer"]),
                  r["response_days"], int(r["needs_review"])] for r in apps])


@router.get("/referrals.csv")
def referrals_csv(request: Request, start: str | None = DATE(), end: str | None = DATE(), company: str | None = TEXT(),
                  title: str | None = TEXT(), ref_status: str | None = Query(None, max_length=40)):
    user = _user(request)
    s, e = _dates(start, end)
    _, refs = gather(user["id"], s, e, company, title, None,
                     ref_status if ref_status in referral_intel.STATUSES else None)
    return _csv("landed-referrals.csv",
                ["company", "job_title", "status", "started_on", "last_activity_on", "request_sent", "response_received",
                 "linked_application_stage", "needs_review"],
                [[r["company"], r["job_title"], r["status_label"], _iso(r["started_at"]), _iso(r["last_activity_at"]),
                  int(r["request_sent"]), int(r["responded"]), r["linked_stage"], int(r["needs_review"])] for r in refs])
