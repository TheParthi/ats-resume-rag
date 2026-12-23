"""Career Intelligence (Phase 9): next actions, status SUGGESTIONS, insights and the weekly in-app summary.

Safety, by construction
- Reads only the local database. Never talks to Gmail (no HTTP client, no Gmail reader) and never uses the send path:
  a follow-up becomes a DRAFT in the Phase 7 outbox (outreach._insert), which still needs approval, a typed
  recipient, the admin switch and the daily limit before anything can leave.
- Never changes an application or referral status by itself. A status change is stored as a suggestion with its
  evidence and is applied only when the user presses Accept (and only if the status is still what it was).
- "Close - no reply" is a local label over a derived application; removing the label undoes it.
- The weekly summary is in-app only (counts, no email text). It is computed lazily on request and by the existing
  housekeeping thread (metrics._loop); there is no new service.
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import re
import time

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from . import analytics, db, inbox, outreach, referral_intel, settings, tracking

log = logging.getLogger("landed.intel")
router = APIRouter(prefix="/me/intel")

JOB = "intel_digest"
DIGEST_EVERY = 6 * 3600
DAY = 86400
NOREPLY = re.compile(r"^(no-?reply|do-?not-?reply|notifications?|mailer-daemon)@", re.I)
DECIDED = ("offer", "rejected")
PRIORITY = {"interview_prep": 90, "assessment": 88, "ref_followup": 85, "app_followup": 80, "review_conversation": 62,
            "review_application": 60, "stale": 30}
JOB_ORDER = {"Saved": 0, "Applied": 1, "Interview": 2, "Offer": 3, "Rejected": 3}


def cfg() -> dict:
    return settings.get("career_intel")


def _date(ts: float | None) -> str:
    return dt.datetime.fromtimestamp(ts).strftime("%d %b %Y") if ts else "an unknown date"


def labels(user_id: int) -> dict[str, dict]:
    return {r["app_key"]: r for r in db.all_("SELECT * FROM intel_labels WHERE user_id = ?", (user_id,))}


def _employer_addr(message_id: int | None) -> str:
    """Where your own application email went, if it is one plain employer address. Otherwise blank (the user fills it)."""
    if not message_id:
        return ""
    to = (db.scalar("SELECT to_addr FROM gmail_messages WHERE id = ?", (message_id,)) or "").strip()
    found = re.findall(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", to)
    if len(found) != 1 or NOREPLY.match(found[0]):
        return ""
    dom = found[0].split("@")[1].lower()
    if any(dom == b or dom.endswith("." + b) for b in inbox.JOB_BOARD_DOMAINS):
        return ""
    return found[0]


# ---- 9A: candidate actions --------------------------------------------------------------------------------------
def candidates(user_id: int, now: float | None = None, apps: list[dict] | None = None,
               convs: list[dict] | None = None) -> list[dict]:
    """Every action the rules produce right now. Pure reading."""
    now = time.time() if now is None else now
    c = cfg()
    apps = inbox.applications(user_id) if apps is None else apps
    convs = referral_intel.conversations(user_id) if convs is None else convs
    closed = labels(user_id)
    out = []

    def add(kind, ttype, key, anchor, title, reason, evidence):
        out.append({"kind": kind, "target_type": ttype, "target_key": key, "anchor_message_id": anchor, "title": title,
                    "reason": reason, "evidence": evidence, "priority": PRIORITY[kind]})

    for a in apps:
        row = analytics.app_row(a)
        who = " · ".join(x for x in (row["company"] or "Company unknown", row["job_title"]) if x)
        anchor = a["timeline"][0]["id"] if a["timeline"] else None
        employer = [t for t in a["timeline"] if not t["applicant_side"]]
        mine = [t for t in a["timeline"] if t["from_you"]]
        if a["key"] in closed:
            continue
        if a["needs_review"]:
            add("review_application", "application", a["key"], anchor, who, "Needs your check before it counts in rates",
                a["review_reason"] or "Marked for review.")
            continue
        if a["stage"] in DECIDED:
            continue
        recent = [t for t in employer if t["category"] in analytics.INTERVIEW and now - t["at"] <= c["interview_window_days"] * DAY]
        if recent:
            add("interview_prep", "application", a["key"], anchor, who, "Interview coming up: prepare for it",
                f"Interview email on {_date(recent[-1]['at'])}.")
        tests = [t for t in employer if t["category"] in ("online_assessment", "technical_assessment")
                 and now - t["at"] <= c["assessment_window_days"] * DAY]
        if tests:
            add("assessment", "application", a["key"], anchor, who, "Assessment to complete",
                f"Assessment email on {_date(tests[-1]['at'])}.")
        if mine:
            last_mine = mine[-1]["at"]
            replied = any(t["at"] > last_mine for t in employer)
            days = int((now - last_mine) // DAY)
            if not replied and days >= c["followup_days"]:
                add("app_followup", "application", a["key"], anchor, who, f"No reply {days} days after your application email",
                    f"You emailed your application on {_date(last_mine)}; no employer reply since.")
        if not employer and now - a["applied_at"] >= c["stale_days"] * DAY:
            add("stale", "application", a["key"], anchor, who, f"No response after {int((now - a['applied_at']) // DAY)} days",
                f"Applied on {_date(a['applied_at'])}; no employer email since. You can close it (you can undo this).")
    for v in convs:
        who = " · ".join(x for x in (v["company"] or "Company unknown", (v["contact"] or {}).get("name")) if x)
        if v["status"] == "followup_needed":
            add("ref_followup", "conversation", str(v["id"]), None, who, "Referral request needs a follow-up",
                f"Last activity {_date(v['last_activity_at'])}; no reply since.")
        if v["needs_review"]:
            add("review_conversation", "conversation", str(v["id"]), None, who, "Referral conversation needs your check",
                v["review_reason"] or "Marked for review.")
    return out


def refresh(user_id: int, now: float | None = None, apps=None, convs=None) -> None:
    """Store the candidates (new tables only). Dismissed / done items stay as they are; items whose condition no longer
    holds are closed quietly as 'resolved'."""
    now = time.time() if now is None else now
    cand = candidates(user_id, now, apps, convs)
    keys = {(x["kind"], x["target_key"]) for x in cand}
    with db.tx() as c:
        for x in cand:
            c.execute(
                "INSERT INTO intel_actions (user_id, kind, target_type, target_key, anchor_message_id, title, reason, evidence, "
                "priority, state, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,'open',?,?) "
                "ON CONFLICT(user_id, kind, target_key) DO UPDATE SET title = excluded.title, reason = excluded.reason, "
                "evidence = excluded.evidence, priority = excluded.priority, anchor_message_id = excluded.anchor_message_id, "
                "updated_at = excluded.updated_at, "
                "state = CASE WHEN intel_actions.state = 'resolved' THEN 'open' "
                "WHEN intel_actions.state = 'snoozed' AND intel_actions.snoozed_until <= excluded.updated_at THEN 'open' "
                "ELSE intel_actions.state END, resolved_at = CASE WHEN intel_actions.state = 'resolved' THEN NULL "
                "ELSE intel_actions.resolved_at END",
                (user_id, x["kind"], x["target_type"], x["target_key"], x["anchor_message_id"], x["title"], x["reason"],
                 x["evidence"], x["priority"], now, now))
        for r in c.execute("SELECT id, kind, target_key FROM intel_actions WHERE user_id = ? AND state IN ('open','snoozed')",
                           (user_id,)).fetchall():
            if (r[1], r[2]) not in keys:
                c.execute("UPDATE intel_actions SET state = 'resolved', resolved_at = ?, updated_at = ? WHERE id = ?",
                          (now, now, r[0]))


def _action_out(r: dict) -> dict:
    return {k: r[k] for k in ("id", "kind", "target_type", "target_key", "title", "reason", "evidence", "priority", "state",
                              "snoozed_until", "draft_id", "created_at")} | {"can_draft": r["kind"] in ("app_followup", "ref_followup"),
                                                                             "can_close": r["kind"] == "stale"}


def _user(request: Request) -> dict:
    return inbox._user(request)


@router.get("/actions")
def list_actions(request: Request, include_done: bool = False):
    user = _user(request)
    refresh(user["id"])
    states = ("open", "done", "dismissed", "snoozed") if include_done else ("open",)
    marks = ",".join("?" * len(states))
    rows = db.all_(f"SELECT * FROM intel_actions WHERE user_id = ? AND state IN ({marks}) ORDER BY priority DESC, updated_at DESC, id",
                   (user["id"], *states))
    counts = {k: 0 for k in PRIORITY}
    for r in rows:
        if r["state"] == "open":
            counts[r["kind"]] += 1
    return {"items": [_action_out(r) for r in rows], "counts": counts, "settings": {k: cfg()[k] for k in (
        "followup_days", "stale_days", "interview_window_days", "assessment_window_days")}}


def _own_action(user_id: int, action_id: int) -> dict:
    r = db.one("SELECT * FROM intel_actions WHERE id = ? AND user_id = ?", (action_id, user_id))
    if not r:
        raise HTTPException(status_code=404, detail="Not found.")
    return r


class Snooze(BaseModel):
    model_config = ConfigDict(extra="forbid")
    days: int = Field(default=7, ge=1, le=60)


@router.post("/actions/{action_id}/{verb}")
def act(action_id: int, verb: str, request: Request, body: Snooze | None = None):
    user = _user(request)
    r = _own_action(user["id"], action_id)
    now = time.time()
    if verb == "draft":
        return draft_for(user, r, request)
    new = {"done": ("done", None), "dismiss": ("dismissed", None), "reopen": ("open", None),
           "snooze": ("snoozed", now + (body.days if body else 7) * DAY)}.get(verb)
    if not new:
        raise HTTPException(status_code=404, detail="Not found.")
    with db.tx() as c:
        c.execute("UPDATE intel_actions SET state = ?, snoozed_until = ?, updated_at = ? WHERE id = ?", (*new, now, action_id))
    return _action_out(db.one("SELECT * FROM intel_actions WHERE id = ?", (action_id,)))


# ---- 9F: follow-up drafts (Phase 7 outbox; never sent from here) ----------------------------------------------
def app_followup_draft(user_id: int, app: dict) -> tuple[str, str, str, str | None, str | None]:
    """(to, subject, body, thread_id, reply_to_gmail_id) for an application follow-up, from the editable template."""
    mine = [t for t in app["timeline"] if t["from_you"]]
    last = mine[-1]
    msg = db.one("SELECT id, gmail_id, thread_id, subject FROM gmail_messages WHERE id = ? AND user_id = ?", (last["id"], user_id))
    subject = (msg["subject"] if msg else "") or "My application"
    subject = subject if subject.lower().startswith("re:") else f"Re: {subject}"
    company = app["company"] if app["company"] and "@" not in app["company"] else "[[company]]"
    values = {"role": f"the {app['job_title']} role" if app["job_title"] else "the role", "company": company,
              "applied_on": _date(mine[0]["at"])}
    try:
        body = cfg()["followup_template"].format(**values)
    except (KeyError, IndexError, ValueError):
        body = settings.CareerIntelConfig().followup_template.format(**values)
    return _employer_addr(last["id"]), subject[:outreach.MAX_SUBJECT], body, msg["thread_id"] if msg else None, \
        msg["gmail_id"] if msg else None


def draft_for(user: dict, action: dict, request: Request) -> dict:
    if action["kind"] == "ref_followup":
        d = outreach.draft_followup(int(action["target_key"]), request)
    elif action["kind"] == "app_followup":
        if action["draft_id"]:
            existing = db.one("SELECT * FROM outreach_drafts WHERE id = ? AND user_id = ? AND status IN ('draft','approved','failed')",
                              (action["draft_id"], user["id"]))
            if existing:
                return {"draft": outreach.shape(existing), "action_id": action["id"]}
        app = next((a for a in inbox.applications(user["id"]) if a["key"] == action["target_key"]), None)
        if not app or not any(t["from_you"] for t in app["timeline"]):
            raise HTTPException(status_code=409, detail="This application changed; refresh the list and try again.")
        to, subject, body, thread, reply_to = app_followup_draft(user["id"], app)
        with db.tx() as c:
            did = outreach._insert(c, user["id"], "followup", to, subject, body, thread_id=thread, reply_to=reply_to)
        d = outreach.shape(db.one("SELECT * FROM outreach_drafts WHERE id = ?", (did,)))
    else:
        raise HTTPException(status_code=409, detail="This action has no email to draft.")
    with db.tx() as c:
        c.execute("UPDATE intel_actions SET draft_id = ?, updated_at = ? WHERE id = ?", (d["id"], time.time(), action["id"]))
    return {"draft": d, "action_id": action["id"]}


# ---- "Close - no reply": a reversible local label --------------------------------------------------------------
@router.put("/labels/{app_key}")
def close_no_reply(app_key: str, request: Request):
    user = _user(request)
    app = next((a for a in inbox.applications(user["id"]) if a["key"] == app_key), None)
    if not app:
        raise HTTPException(status_code=404, detail="Not found.")
    with db.tx() as c:
        c.execute("INSERT OR IGNORE INTO intel_labels (user_id, app_key, anchor_message_id, label, created_at) "
                  "VALUES (?,?,?,'closed_no_reply',?)", (user["id"], app_key, app["timeline"][0]["id"] if app["timeline"] else None, time.time()))
    refresh(user["id"])
    return {"ok": True, "app_key": app_key, "label": "closed_no_reply"}


@router.delete("/labels/{app_key}")
def reopen(app_key: str, request: Request):
    user = _user(request)
    with db.tx() as c:
        n = c.execute("DELETE FROM intel_labels WHERE user_id = ? AND app_key = ?", (user["id"], app_key)).rowcount
    if not n:
        raise HTTPException(status_code=404, detail="Not found.")
    refresh(user["id"])
    return {"ok": True}


@router.get("/labels")
def list_labels(request: Request):
    user = _user(request)
    apps = {a["key"]: a for a in inbox.applications(user["id"])}
    return {"items": [{"app_key": k, "label": v["label"], "created_at": v["created_at"],
                       "company": (apps.get(k) or {}).get("company"), "job_title": (apps.get(k) or {}).get("job_title")}
                      for k, v in labels(user["id"]).items()]}


# ---- 9B: status suggestions (applied only on Accept) -----------------------------------------------------------
def suggest(user_id: int, now: float | None = None, convs=None) -> None:
    now = time.time() if now is None else now
    found: list[tuple] = []
    convs = referral_intel.conversations(user_id) if convs is None else convs
    for v in convs:
        if not v["overridden"] or v["status_from_emails"] == v["status"]:
            continue
        set_at = max((h["at"] for h in v["history"] if h["to_status"] == v["status"]), default=0)
        newer = [e for e in v["events"] if not e["from_you"] and e["at"] > set_at]
        if newer:
            e = newer[-1]
            found.append(("conversation", v["id"], v["status"], v["status_from_emails"],
                          f"{e['label']} on {_date(e['at'])}" + (f": “{e['evidence']}”" if e["evidence"] else ""),
                          e["message_id"], e["at"]))
    for r in db.all_("SELECT * FROM referrals WHERE user_id = ?", (user_id,)):
        last_change = db.scalar("SELECT MAX(at) FROM referral_events WHERE referral_id = ? AND type = 'job_status'", (r["id"],)) \
            or r["created_at"]
        msgs = db.all_("SELECT id, category, subject, received_at FROM gmail_messages WHERE user_id = ? AND referral_id = ? "
                       "AND received_at > ? ORDER BY received_at DESC, id DESC", (user_id, r["id"], last_change))
        m = next((x for x in msgs if inbox.SUGGESTED_JOB_STATUS.get(x["category"])), None)
        if not m:
            continue
        to = inbox.SUGGESTED_JOB_STATUS[m["category"]]
        if to == r["job_status"] or JOB_ORDER.get(to, 0) < JOB_ORDER.get(r["job_status"], 0):
            continue
        found.append(("tracker_job", r["id"], r["job_status"], to,
                      f"{inbox.CATEGORIES.get(m['category'], m['category'])} on {_date(m['received_at'])}: “{(m['subject'] or '')[:140]}”",
                      m["id"], m["received_at"]))
    live = {(t, i, to) for t, i, _f, to, *_ in found}
    with db.tx() as c:
        for t, i, f, to, ev, mid, at in found:
            c.execute("INSERT INTO intel_suggestions (user_id, target_type, target_id, from_status, to_status, evidence, message_id, "
                      "evidence_at, state, created_at) VALUES (?,?,?,?,?,?,?,?,'open',?) ON CONFLICT(user_id, target_type, target_id, "
                      "to_status) DO UPDATE SET evidence = excluded.evidence, message_id = excluded.message_id, from_status = "
                      "excluded.from_status, evidence_at = excluded.evidence_at, state = CASE WHEN intel_suggestions.state = "
                      "'stale' THEN 'open' ELSE intel_suggestions.state END", (user_id, t, i, f, to, ev, mid, at, now))
        for r in c.execute("SELECT id, target_type, target_id, to_status FROM intel_suggestions WHERE user_id = ? AND state = 'open'",
                           (user_id,)).fetchall():
            if (r[1], r[2], r[3]) not in live:
                c.execute("UPDATE intel_suggestions SET state = 'stale', resolved_at = ? WHERE id = ?", (now, r[0]))


def _label(t: str, s: str) -> str:
    return referral_intel.STATUS_LABEL.get(s, s) if t == "conversation" else s


def _sug_out(r: dict) -> dict:
    name = None
    if r["target_type"] == "conversation":
        v = db.one("SELECT company FROM referral_conversations WHERE id = ?", (r["target_id"],))
        name = (v or {}).get("company")
    else:
        v = db.one("SELECT company, title FROM referrals WHERE id = ?", (r["target_id"],))
        name = " · ".join(x for x in ((v or {}).get("company"), (v or {}).get("title")) if x)
    return {"id": r["id"], "target_type": r["target_type"], "target_id": r["target_id"], "name": name or "Company unknown",
            "from_status": r["from_status"], "to_status": r["to_status"], "from_label": _label(r["target_type"], r["from_status"]),
            "to_label": _label(r["target_type"], r["to_status"]), "evidence": r["evidence"], "evidence_at": r["evidence_at"],
            "state": r["state"]}


@router.get("/suggestions")
def list_suggestions(request: Request):
    user = _user(request)
    suggest(user["id"])
    return {"items": [_sug_out(r) for r in db.all_("SELECT * FROM intel_suggestions WHERE user_id = ? AND state = 'open' "
                                                     "ORDER BY evidence_at DESC, id", (user["id"],))]}


@router.post("/suggestions/{sid}/{verb}")
def decide(sid: int, verb: str, request: Request):
    user = _user(request)
    s = db.one("SELECT * FROM intel_suggestions WHERE id = ? AND user_id = ?", (sid, user["id"]))
    if not s or verb not in ("accept", "dismiss"):
        raise HTTPException(status_code=404, detail="Not found.")
    if s["state"] != "open":
        raise HTTPException(status_code=409, detail="This suggestion was already handled.")
    now = time.time()
    with db.tx() as c:
        if verb == "accept":
            if s["target_type"] == "conversation":
                v = c.execute("SELECT * FROM referral_conversations WHERE id = ? AND user_id = ?", (s["target_id"], user["id"])).fetchone()
                cur = v and (v["status_override"] or v["status"])
                if cur != s["from_status"]:
                    c.execute("UPDATE intel_suggestions SET state = 'stale', resolved_at = ? WHERE id = ?", (now, sid))
                    raise HTTPException(status_code=409, detail="The status changed since this was suggested. Nothing was changed.")
                c.execute("UPDATE referral_conversations SET status_override = NULL, updated_at = ? WHERE id = ?", (now, s["target_id"]))
                c.execute("INSERT INTO referral_status_history (conversation_id, at, from_status, to_status, source) VALUES (?,?,?,?,?)",
                          (s["target_id"], now, s["from_status"], s["to_status"], "user"))   # the user accepted it
            else:
                r = c.execute("SELECT * FROM referrals WHERE id = ? AND user_id = ?", (s["target_id"], user["id"])).fetchone()
                if not r or r["job_status"] != s["from_status"]:
                    c.execute("UPDATE intel_suggestions SET state = 'stale', resolved_at = ? WHERE id = ?", (now, sid))
                    raise HTTPException(status_code=409, detail="The status changed since this was suggested. Nothing was changed.")
                tracking._event(c, r["id"], "job_status", now, {"from": r["job_status"], "to": s["to_status"], "via": "suggestion"})
                tracking._touch(c, dict(r), now, job_status=s["to_status"])
        c.execute("UPDATE intel_suggestions SET state = ?, resolved_at = ? WHERE id = ?",
                  ("accepted" if verb == "accept" else "dismissed", now, sid))
    return {"ok": True, "state": "accepted" if verb == "accept" else "dismissed"}


# ---- 9C: insights ---------------------------------------------------------------------------------------------
ROLE_FAMILIES = [("Internship", r"\bintern(ship)?\b|\btrainee\b"), ("AI / ML", r"\b(ai|ml|machine learning|data scien\w*|genai|llm)\b"),
                 ("Data / analytics", r"\b(data|analyst|analytics|bi)\b"), ("Software engineering", r"\b(software|developer|engineer|sde|backend|frontend|full ?stack)\b")]
WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def channel(a: dict) -> str:
    if any(t["from_you"] for t in a["timeline"]):
        return "Your own email"
    if a["applied_via"]:
        return a["applied_via"][0]
    return "Not recorded"


def family(title: str | None) -> str:
    t = (title or "").lower()
    if not t:
        return "Role not stated"
    return next((n for n, rx in ROLE_FAMILIES if re.search(rx, t)), "Other roles")


def _grouped(rows: list[tuple[str, dict]], min_n: int) -> list[dict]:
    g: dict[str, list[dict]] = {}
    for k, r in rows:
        g.setdefault(k, []).append(r)
    out = []
    for k, rs in g.items():
        sure = [r for r in rs if not r["needs_review"]]
        # A response rate only means something where there is proof you applied: an application Landed knows about
        # ONLY because the employer emailed is "acknowledged" by construction, which would inflate the rate.
        proven = [r for r in sure if r["proof"]]
        resp, inter = sum(r["responded"] for r in proven), sum(r["interview"] for r in sure)
        out.append({"group": k, "applications": len(rs), "measured": len(sure),
                    "response": {"num": resp, "den": len(proven), "pct": round(100 * resp / len(proven), 1) if len(proven) >= min_n else None},
                    "interview": {"num": inter, "den": len(sure), "pct": round(100 * inter / len(sure), 1) if len(sure) >= min_n else None},
                    "enough": len(sure) >= min_n})
    return sorted(out, key=lambda x: (-x["applications"], x["group"]))


def insights(user_id: int, apps=None, convs=None) -> dict:
    min_n = cfg()["min_sample"]
    apps = inbox.applications(user_id) if apps is None else apps
    convs = referral_intel.conversations(user_id) if convs is None else convs
    rows = [(a, analytics.app_row(a)) for a in apps]
    by_day = _grouped([(WEEKDAYS[dt.datetime.fromtimestamp(r["applied_at"]).weekday()], r) for _a, r in rows], min_n)
    by_day.sort(key=lambda x: WEEKDAYS.index(x["group"]))
    verified = {v["application"]["key"] for v in convs if v["application"] and not v["needs_review"]}
    times = [r["response_days"] for _a, r in rows if r["response_days"] is not None and not r["needs_review"]]
    return {
        "min_sample": min_n,
        "channels": _grouped([(channel(a), r) for a, r in rows], min_n),
        "roles": _grouped([(family(r["job_title"]), r) for _a, r in rows], min_n),
        "weekdays": by_day, "weekdays_enough": bool(by_day) and len(by_day) == 7 and all(d["enough"] and d["response"]["pct"] is not None for d in by_day),
        "referral_vs_cold": _grouped([("With a verified referral" if a["key"] in verified else "Without a referral", r)
                                      for a, r in rows], min_n),
        "response_time": {"n": len(times), "enough": len(times) >= min_n},
    }


@router.get("/insights")
def get_insights(request: Request):
    return insights(_user(request)["id"])


# ---- 9D: weekly in-app summary --------------------------------------------------------------------------------
def week_of(ts: float) -> tuple[str, float, float]:
    d = dt.datetime.fromtimestamp(ts).date()
    start = dt.datetime.combine(d - dt.timedelta(days=d.weekday()), dt.time())
    y, w, _ = d.isocalendar()
    return f"{y}-W{w:02d}", start.timestamp(), (start + dt.timedelta(days=7)).timestamp()


def digest_counts(apps: list[dict], start: float, end: float) -> dict:
    inside = lambda t: start <= t < end  # noqa: E731
    emp = [t for a in apps for t in a["timeline"] if not t["applicant_side"] and inside(t["at"])]
    return {"applications": sum(inside(a["applied_at"]) for a in apps), "replies": len(emp),
            # 10H: applications with interview mail this week, not emails (an invite plus two scheduling mails = 1)
            "interviews": sum(any(not t["applicant_side"] and inside(t["at"]) and t["category"] in analytics.INTERVIEW
                                  for t in a["timeline"]) for a in apps),
            "assessments": sum(t["category"] in ("online_assessment", "technical_assessment") for t in emp),
            "rejections": sum(t["category"] == "rejection" for t in emp), "offers": sum(t["category"] == "offer" for t in emp)}


def build_digest(user_id: int, now: float | None = None, apps=None) -> dict:
    now = time.time() if now is None else now
    apps = inbox.applications(user_id) if apps is None else apps
    week, start, end = week_of(now)
    cur, prev = digest_counts(apps, start, end), digest_counts(apps, start - 7 * DAY, start)
    open_actions = db.scalar("SELECT COUNT(*) FROM intel_actions WHERE user_id = ? AND state = 'open'", (user_id,)) or 0
    counts = {"week": week, "from": start, "this_week": cur, "last_week": prev, "open_actions": open_actions}
    with db.tx() as c:
        c.execute("INSERT INTO intel_digests (user_id, week, counts, created_at) VALUES (?,?,?,?) ON CONFLICT(user_id, week) "
                  "DO UPDATE SET counts = excluded.counts, created_at = excluded.created_at", (user_id, week, json.dumps(counts), now))
    return counts


@router.get("/digest")
def get_digest(request: Request):
    user = _user(request)
    if not cfg()["digest_enabled"]:
        return {"enabled": False}
    return {"enabled": True, **build_digest(user["id"])}


def digest_due(now: float | None = None) -> bool:
    last = db.scalar("SELECT MAX(started_at) FROM job_runs WHERE job = ?", (JOB,))
    return last is None or (time.time() if now is None else now) - last >= DIGEST_EVERY


def run_digests(now: float | None = None) -> dict:
    """Housekeeping-thread job: refresh the summary (and the action list) for users with stored job mail."""
    now = time.time() if now is None else now
    with db.tx() as c:
        run_id = c.execute("INSERT INTO job_runs (job, started_at) VALUES (?, ?)", (JOB, now)).lastrowid
    done, err = 0, None
    try:
        if cfg()["digest_enabled"]:
            for u in db.all_("SELECT DISTINCT user_id FROM gmail_messages WHERE job_related = 1"):
                apps = inbox.applications(u["user_id"])
                refresh(u["user_id"], now, apps=apps)
                build_digest(u["user_id"], now, apps=apps)
                done += 1
    except Exception as exc:  # noqa: BLE001
        err = type(exc).__name__
        log.warning("intel digest failed: %s", err)
    with db.tx() as c:
        c.execute("UPDATE job_runs SET finished_at = ?, ok = ?, deleted = 0, error = ? WHERE id = ?",
                  (time.time(), 0 if err else 1, err, run_id))
    return {"ok": err is None, "users": done, "error": err}


# ---- one call for the dashboard and analytics page -----------------------------------------------------------
@router.get("")
def overview(request: Request, limit: int = Query(5, ge=1, le=500)):
    user = _user(request)
    apps = inbox.applications(user["id"])
    convs = referral_intel.conversations(user["id"])
    refresh(user["id"], apps=apps, convs=convs)
    suggest(user["id"], convs=convs)
    rows = db.all_("SELECT * FROM intel_actions WHERE user_id = ? AND state = 'open' ORDER BY priority DESC, updated_at DESC, id",
                   (user["id"],))
    sug = db.all_("SELECT * FROM intel_suggestions WHERE user_id = ? AND state = 'open' ORDER BY evidence_at DESC, id", (user["id"],))
    return {"actions": [_action_out(r) for r in rows[:limit]], "open_actions": len(rows),
            "suggestions": [_sug_out(r) for r in sug], "digest": build_digest(user["id"], apps=apps) if cfg()["digest_enabled"] else None}
