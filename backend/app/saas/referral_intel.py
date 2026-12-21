"""Referral Intelligence (Phase 6): referral conversations found in email the inbox ALREADY stored.

Nothing here calls Gmail or sends anything. Each Gmail thread that holds a referral request you sent, or an
employee's referral reply, becomes one conversation with one contact (an email address). Every value shown is
read from the stored emails; anything the emails don't say stays empty. Rerunning discovery is idempotent:
contacts are unique per (user, email), conversations per (user, thread), events per (conversation, Gmail id).
"""
from __future__ import annotations

import re
import time

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from . import db, inbox

router = APIRouter(prefix="/me/inbox/referrals")

STATUSES = ("draft", "request_sent", "awaiting_response", "response_received", "resume_requested",
            "referral_promised", "referral_submitted", "declined", "followup_needed")
STATUS_LABEL = {
    "draft": "Draft", "request_sent": "Request sent", "awaiting_response": "Awaiting response",
    "response_received": "Response received", "resume_requested": "Resume requested",
    "referral_promised": "Referral promised", "referral_submitted": "Referral submitted",
    "declined": "Declined", "followup_needed": "Follow-up needed",
}
KIND_LABEL = {
    "request": "You asked for a referral", "followup": "You followed up", "you_replied": "You replied",
    "declined": "Declined to refer", "submitted": "Says the referral is submitted", "promised": "Agreed to refer",
    "resume_requested": "Asked for your resume", "jobid_requested": "Asked for the job ID or link",
    "response": "Replied", "recruiter_mention": "Recruiter mentioned an employee referral",
}
DEFAULT_FOLLOWUP_DAYS = 7
NEW_REQUEST_DAYS = 2          # "Request sent" for the first two days, then "Awaiting response"

# ---- detection (pure functions, unit-tested) ---------------------------------------------------------------

# You asking someone to refer you. Needs an explicit ask: mentioning a company or a job is not enough.
REFERRAL_ASK = re.compile(
    r"\b(refer(?:ral)? (?:me|for me)|could you (?:please |kindly )?refer|can you (?:please |kindly )?refer|"
    r"would you (?:be (?:willing|open|able) to |mind |kindly )?refer|(?:ask|asking|request|requesting) (?:you )?(?:for )?"
    r"(?:a |an )?(?:employee )?referral|referral request|request for (?:a |an )?(?:employee )?referral|"
    r"(?:looking|hoping) for (?:a |an )?referral|refer my (?:profile|resume|cv)|referral (?:for|to) (?:the|a|an) .{0,60}"
    r"(?:role|position|opening|job)|(?:seeking|seek) (?:a |an |your )?referral)\b", re.I)
# Referral marketing: "refer a friend", bonuses, codes. Never a referral conversation.
REFERRAL_MARKETING = re.compile(
    r"\b(refer (?:a|your) friends?|refer (?:and|&) earn|referral (?:bonus|program(?:me)?|code|link|reward|credits?|"
    r"cash|rewards?)|invite (?:your )?friends|earn .{0,20} for every referral)\b", re.I)
REFERRAL_WORD = re.compile(r"\b(refer|referral|referred|referring)\b", re.I)

DECLINED = re.compile(
    r"\b((?:can ?not|can'?t|unable to|not able to|won'?t be able to|will not be able to|don'?t think i can|am not able to) "
    r"(?:refer|provide (?:you )?(?:a |with a )?referral|give (?:you )?(?:a )?referral|help with (?:the|a|your) referral)|"
    r"not (?:eligible|allowed|permitted) to refer|referrals? (?:are|is) (?:closed|not (?:open|possible|allowed))|"
    r"no longer (?:at|with|working (?:at|for|with)) |(?:i|we) do not do referrals)\b", re.I)
SUBMITTED = re.compile(
    r"\b((?:i(?:'ve| have)?|have|just) (?:submitted|referred|put in|added) (?:you|your (?:profile|referral|resume|cv|name|"
    r"application))|referral (?:has been |is |was )?(?:submitted|done|completed|raised|sent)|(?:i|have) referred you|"
    r"you should (?:soon )?(?:receive|get) (?:an? )?(?:e-?mail|mail|link) (?:from|regarding|about))\b", re.I)
PROMISED = re.compile(
    r"\b((?:i(?:'ll| will| can| would be (?:happy|glad) to| am (?:happy|glad) to)|happy to|glad to|sure,? i(?:'ll| will)?|"
    r"will) (?:definitely |surely |gladly )?(?:refer|submit (?:a |your )?referral|put in (?:a |your )?referral|"
    r"pass (?:your|it|this) (?:on|along)|forward your (?:profile|resume|cv)))\b", re.I)
RESUME_ASK = re.compile(
    r"\b((?:send|share|forward|attach|mail|drop) (?:me )?(?:your|ur|the) (?:updated |latest )?(?:resume|cv)|"
    r"(?:resume|cv) (?:please|pls|plz)|need your (?:resume|cv)|(?:resume|cv) and (?:the )?job (?:id|link))\b", re.I)
JOBID_ASK = re.compile(
    r"\b((?:send|share|forward|give) (?:me )?(?:the )?(?:job|req(?:uisition)?|position|opening) ?(?:id|link|url|number|code)|"
    r"which (?:role|position|job ?id|opening)|job (?:id|link) (?:please|pls|plz))\b", re.I)
RECRUITER_MENTION = re.compile(r"\b(employee referral|referred by|referral from|your referr(?:er|al) (?:at|from))\b", re.I)
JOB_URL = re.compile(
    r"https?://[^\s<>\"')\]]*(?:myworkdayjobs\.com|greenhouse\.io|lever\.co|ashbyhq\.com|smartrecruiters\.com|"
    r"linkedin\.com/jobs/view|/careers?/|/jobs?/)[^\s<>\"')\]]*", re.I)
ROLE_SELF = re.compile(r"\bI(?:'m| am) (?:a |an |the )?((?:senior |staff |lead |principal |associate )?[A-Za-z][A-Za-z /&-]{2,40}?) "
                       r"(?:at|with|in) [A-Z]", re.I)
GREETING = re.compile(r"^\s*(?i:hi|hello|dear|hey)\s+([A-Z][a-z]+(?: [A-Z][a-z]+)?)\s*[,!\n]", re.M)
ROLE_WORD = re.compile(r"\b(engineer|developer|manager|scientist|analyst|recruiter|architect|designer|consultant|lead|"
                       r"director|intern|specialist|associate|sde|swe|hr|talent)\b", re.I)


def _snip(text: str, m: re.Match | None, width: int = 70) -> str:
    """A short piece of the email around what matched: enough evidence, never the whole body."""
    if not m:
        return ""
    a, b = max(0, m.start() - width), min(len(text), m.end() + width)
    s = re.sub(r"\s+", " ", text[a:b]).strip()
    return ("…" if a else "") + s + ("…" if b < len(text) else "")


def is_request(subject: str, body: str) -> bool:
    text = f"{subject}\n{body or ''}"
    return bool(REFERRAL_ASK.search(text)) and not REFERRAL_MARKETING.search(text)


def reply_kind(subject: str, body: str) -> tuple[str, str]:
    """What a contact's reply says about the referral, strongest first. Returns (kind, evidence)."""
    text = f"{subject}\n{_strip_quote(body or '')}"
    for kind, rx in (("declined", DECLINED), ("submitted", SUBMITTED), ("promised", PROMISED),
                     ("resume_requested", RESUME_ASK), ("jobid_requested", JOBID_ASK)):
        m = rx.search(text)
        if m:
            return kind, _snip(text, m)
    return "response", ""


def _strip_quote(body: str) -> str:
    """Only the new part of a reply: drop '> quoted' lines and everything after 'On … wrote:'."""
    body = re.split(r"\n\s*On .{5,200}wrote:\s*\n|\n-{2,}\s*Original Message\s*-{2,}|\nFrom: .+\nSent: ", body or "")[0]
    return "\n".join(l for l in body.splitlines() if not l.lstrip().startswith(">"))


def inbound_referral(from_addr: str, subject: str, body: str) -> str | None:
    """A message NOT in one of your referral threads that is still clearly about an employee referral
    (an employee writing 'I have referred you', or a recruiter mentioning an employee referral)."""
    text = f"{subject}\n{_strip_quote(body or '')}"
    if REFERRAL_MARKETING.search(text) or inbox.is_noise_sender(from_addr):
        return None
    if SUBMITTED.search(text) and REFERRAL_WORD.search(text):
        return "submitted"
    if RECRUITER_MENTION.search(text):
        return "recruiter_mention"
    return None


def status_from(events: list[dict], now: float, followup_days: int) -> tuple[str, float | None]:
    """The status the emails support. events: [{kind, from_you, at}] in time order. Returns (status, last_response_at).
    A friendly reply is NOT a submitted referral: only explicit wording moves the status past 'Response received'."""
    asked = [e for e in events if e["from_you"] and e["kind"] in ("request", "followup")]
    replies = [e for e in events if not e["from_you"]]
    last_reply = replies[-1]["at"] if replies else None
    if not replies:
        if not asked:
            return "draft", None
        age = now - asked[-1]["at"]
        if age > followup_days * 86400:
            return "followup_needed", None
        return ("request_sent" if age <= NEW_REQUEST_DAYS * 86400 else "awaiting_response"), None
    decisive = [e for e in replies if e["kind"] in ("declined", "submitted", "promised")]
    if decisive and decisive[-1]["kind"] == "declined":
        return "declined", last_reply
    if any(e["kind"] == "submitted" for e in replies):
        return "referral_submitted", last_reply
    if any(e["kind"] == "promised" for e in replies):
        return "referral_promised", last_reply
    if any(e["kind"] == "resume_requested" for e in replies):
        return "resume_requested", last_reply
    return "response_received", last_reply


# ---- discovery (stored mail only) --------------------------------------------------------------------------

def _first_addr(to_addr: str) -> tuple[str | None, int]:
    addrs = [a.strip().lower() for a in (to_addr or "").split(",") if "@" in a]
    return (addrs[0] if addrs else None), len(addrs)


def _company_from_addr(addr: str) -> str | None:
    return inbox._corporate_label((addr or "").partition("@")[2].lower())


def followup_days(user_id: int) -> int:
    v = db.scalar("SELECT followup_days FROM referral_prefs WHERE user_id = ?", (user_id,))
    return int(v) if v else DEFAULT_FOLLOWUP_DAYS


def discover(user_id: int, now: float | None = None) -> dict:
    """Build or refresh referral conversations from stored emails. Safe to run any number of times."""
    now = now or time.time()
    own = inbox._own(user_id)
    days = followup_days(user_id)
    seeds = db.all_("SELECT DISTINCT thread_id FROM gmail_messages WHERE user_id = ? AND job_related = 1 AND "
                    "category IN ('referral_request', 'referral_reply')", (user_id,))
    found = 0
    for s in seeds:
        rows = db.all_("SELECT * FROM gmail_messages WHERE user_id = ? AND thread_id = ? AND job_related = 1 "
                       "ORDER BY received_at, id", (user_id, s["thread_id"]))
        if not rows:
            continue
        found += 1
        _upsert_conversation(user_id, s["thread_id"], rows, own, days, now)
    # conversations whose emails are gone (account data removed) keep their history; nothing is deleted here
    return {"conversations": found}


def _event_for(r, own: str) -> dict:
    you = r["category"] in ("referral_request", "application_sent") or (bool(own) and own in (r["from_addr"] or "").lower())
    subject, body = r["subject"] or "", r["body_text"] or ""
    if you:
        # In a reply, the quoted "Re: Referral request" subject is not a new ask: read only what you wrote now.
        own_subject = "" if re.match(r"^\s*(re|fwd?)\s*:", subject, re.I) else subject
        kind = "request" if is_request(own_subject, _strip_quote(body)) else "you_replied"
        ev = _snip(f"{subject}\n{body}", REFERRAL_ASK.search(f"{subject}\n{body}")) if kind == "request" else ""
        return {"kind": kind, "from_you": 1, "evidence": ev}
    kind, ev = reply_kind(subject, body)
    if kind == "response":
        m = RECRUITER_MENTION.search(f"{subject}\n{body}")
        if m:
            kind, ev = "recruiter_mention", _snip(f"{subject}\n{body}", m)
    return {"kind": kind, "from_you": 0, "evidence": ev}


def _upsert_conversation(user_id: int, thread_id: str, rows, own: str, days: int, now: float) -> None:
    events = []
    asked_before = False
    for r in rows:
        e = _event_for(r, own)
        unanswered = bool(events) and not any(not x["from_you"] for x in events[-1:])   # last word was yours
        if e["from_you"] and asked_before and (e["kind"] == "request" or (e["kind"] == "you_replied" and unanswered)):
            e["kind"] = "followup"              # you wrote again before they answered
        if e["from_you"] and e["kind"] == "request":
            asked_before = True
        events.append({**e, "row": r, "at": r["received_at"]})
    mine = [e for e in events if e["from_you"]]
    theirs = [e for e in events if not e["from_you"]]
    request = next((e for e in mine if e["kind"] == "request"), None)

    # the contact: the person who wrote back, else the person you wrote to (never invented)
    reasons = []
    if theirs:
        c_row = theirs[0]["row"]
        email, name = (c_row["from_addr"] or "").lower() or None, (c_row["from_name"] or None)
    else:
        src = (request or mine[0])["row"] if mine else rows[0]
        email, n = _first_addr(src["to_addr"])
        name = None
        if n > 1:
            reasons.append("Your request went to several people; the first one is shown.")
        g = GREETING.search(src["body_text"] or "")
        if g and email and g.group(1).split()[0].lower() in email.split("@")[0].replace(".", " ").replace("_", " "):
            name = g.group(1)                    # "Hi Priya," to priya.s@… : the greeting names the contact
    role = None
    for e in theirs:
        m = ROLE_SELF.search(_strip_quote(e["row"]["body_text"] or ""))
        if m and ROLE_WORD.search(m.group(1)):
            role = m.group(1).strip()
            break
    texts = [(r["subject"] or "", r["body_text"] or "") for r in rows]
    company = _company_from_addr(email) if email else None
    if not company:
        for subj, body in texts:
            company = inbox.company_of(subj, body, "", "")
            if company:
                break
    names = inbox._names(user_id)
    title = next((t for t in (inbox.title_of(sj, bd, company, names) for sj, bd in texts) if t), None)
    req = next((q for q in (inbox.req_of(sj, bd) for sj, bd in texts) if q), None)
    url = next((m.group(0).rstrip(".,") for sj, bd in texts for m in [JOB_URL.search(bd)] if m), None)

    status, last_resp = status_from([{"kind": e["kind"], "from_you": e["from_you"], "at": e["at"]} for e in events], now, days)
    if not request:
        reasons.append("No referral request from you was found in this conversation.")
    if theirs and status == "response_received" and not any(e["kind"] == "jobid_requested" for e in theirs):
        reasons.append("The reply doesn't clearly say whether they will refer you.")
    if not company:
        reasons.append("The company could not be told from the emails.")
    if not email:
        reasons.append("No contact address was found.")
    if any(e["row"]["body_text"] is None for e in theirs):
        reasons.append("Some email text has expired; only subjects were read.")

    with db.tx() as c:
        contact_id = None
        if email:
            c.execute("INSERT INTO referral_contacts (user_id, email, name, company, role, first_seen_at, last_seen_at, "
                      "created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?) ON CONFLICT(user_id, email) DO UPDATE SET "
                      "name = COALESCE(referral_contacts.name, excluded.name), "
                      "company = COALESCE(referral_contacts.company, excluded.company), "
                      "role = COALESCE(referral_contacts.role, excluded.role), "
                      "first_seen_at = MIN(referral_contacts.first_seen_at, excluded.first_seen_at), "
                      "last_seen_at = MAX(referral_contacts.last_seen_at, excluded.last_seen_at), updated_at = excluded.updated_at",
                      (user_id, email, name, company, role, rows[0]["received_at"], rows[-1]["received_at"], now, now))
            contact_id = c.execute("SELECT id FROM referral_contacts WHERE user_id = ? AND email = ?", (user_id, email)).fetchone()["id"]
        cur = c.execute("SELECT * FROM referral_conversations WHERE user_id = ? AND thread_id = ?", (user_id, thread_id)).fetchone()
        review = 1 if reasons else 0
        if cur is None:
            cid = c.execute(
                "INSERT INTO referral_conversations (user_id, thread_id, contact_id, company, job_title, req_id, job_url, status, "
                "needs_review, review_reason, started_at, last_activity_at, last_response_at, created_at, updated_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (user_id, thread_id, contact_id, company, title, req, url, status, review, " ".join(reasons) or None,
                 rows[0]["received_at"], rows[-1]["received_at"], last_resp, now, now)).lastrowid
            c.execute("INSERT INTO referral_status_history (conversation_id, at, from_status, to_status, source) "
                      "VALUES (?,?,?,?,?)", (cid, now, None, status, "emails"))
        else:
            cid = cur["id"]
            if cur["status"] != status:
                src = "time" if status == "followup_needed" and cur["status"] in ("request_sent", "awaiting_response") else "emails"
                c.execute("INSERT INTO referral_status_history (conversation_id, at, from_status, to_status, source) "
                          "VALUES (?,?,?,?,?)", (cid, now, cur["status"], status, src))
            changed = (cur["status"], cur["contact_id"], cur["company"], cur["job_title"], cur["req_id"], cur["job_url"],
                       cur["needs_review"], cur["review_reason"], cur["last_activity_at"], cur["last_response_at"]) != \
                      (status, contact_id, company, title, req, url, review, " ".join(reasons) or None,
                       rows[-1]["received_at"], last_resp)
            if changed:
                c.execute("UPDATE referral_conversations SET contact_id = ?, company = ?, job_title = ?, req_id = ?, job_url = ?, "
                          "status = ?, needs_review = ?, review_reason = ?, last_activity_at = ?, last_response_at = ?, "
                          "updated_at = ? WHERE id = ?",
                          (contact_id, company, title, req, url, status, review, " ".join(reasons) or None,
                           rows[-1]["received_at"], last_resp, now, cid))
        for e in events:
            r = e["row"]
            c.execute("INSERT INTO referral_conversation_events (conversation_id, message_id, gmail_id, at, kind, from_you, evidence) "
                      "VALUES (?,?,?,?,?,?,?) ON CONFLICT(conversation_id, gmail_id) DO UPDATE SET kind = excluded.kind, "
                      "evidence = excluded.evidence, message_id = excluded.message_id",
                      (cid, r["id"], r["gmail_id"], r["received_at"], e["kind"], e["from_you"], e["evidence"][:300]))


# ---- reading ------------------------------------------------------------------------------------------------

def _link(conv: dict, apps: list[dict]) -> dict | None:
    """The application this referral is for, only when company AND (requisition id OR role) agree."""
    if not conv["company"]:
        return None
    ck = inbox._key(conv["company"])
    for a in apps:
        if not a["company"] or inbox._key(a["company"]) != ck:
            continue
        if conv["req_id"] and a.get("req_id") and conv["req_id"] == a["req_id"]:
            return a
        if conv["job_title"] and a["job_title"] and inbox._role_key(conv["job_title"]) == inbox._role_key(a["job_title"]):
            return a
    return None


def conversations(user_id: int) -> list[dict]:
    rows = db.all_("SELECT v.*, k.email AS c_email, k.name AS c_name, k.company AS c_company, k.role AS c_role "
                   "FROM referral_conversations v LEFT JOIN referral_contacts k ON k.id = v.contact_id "
                   "WHERE v.user_id = ? ORDER BY v.last_activity_at DESC, v.id DESC", (user_id,))
    apps = inbox.applications(user_id) if rows else []
    out = []
    for v in rows:
        v = dict(v)
        evs = db.all_("SELECT e.*, m.subject AS subject FROM referral_conversation_events e LEFT JOIN gmail_messages m "
                      "ON m.id = e.message_id WHERE e.conversation_id = ? ORDER BY e.at, e.id", (v["id"],))
        hist = db.all_("SELECT at, from_status, to_status, source FROM referral_status_history WHERE conversation_id = ? "
                       "ORDER BY at, id", (v["id"],))
        status = v["status_override"] or v["status"]
        app = _link(v, apps)
        out.append({
            "id": v["id"], "thread_id": v["thread_id"], "status": status, "status_label": STATUS_LABEL[status],
            "status_from_emails": v["status"], "overridden": bool(v["status_override"]),
            "company": v["company"], "job_title": v["job_title"], "req_id": v["req_id"], "job_url": v["job_url"],
            "contact": {"email": v["c_email"], "name": v["c_name"], "company": v["c_company"], "role": v["c_role"]}
            if v["c_email"] else None,
            "started_at": v["started_at"], "last_activity_at": v["last_activity_at"], "last_response_at": v["last_response_at"],
            "needs_review": bool(v["needs_review"]) and not v["reviewed_at"], "review_reason": v["review_reason"],
            "reviewed_at": v["reviewed_at"],
            "application": {"key": app["key"], "company": app["company"], "job_title": app["job_title"],
                            "stage_label": app["stage_label"]} if app else None,
            "events": [{"message_id": e["message_id"], "gmail_id": e["gmail_id"], "at": e["at"], "kind": e["kind"],
                        "label": KIND_LABEL.get(e["kind"], e["kind"]), "from_you": bool(e["from_you"]),
                        "subject": e["subject"] or "", "evidence": e["evidence"]} for e in evs],
            "history": [dict(h) for h in hist],
        })
    return out


def _user(request: Request) -> dict:
    return inbox._user(request)


@router.get("")
def list_referrals(request: Request, q: str | None = Query(None, max_length=80), status: str | None = None,
                   review: bool = False, limit: int = Query(20, ge=1, le=100), offset: int = Query(0, ge=0, le=10_000)):
    user = _user(request)
    if status and status not in STATUSES:
        raise HTTPException(status_code=422, detail="Unknown status.")
    inbox.reclassify(user["id"])
    discover(user["id"])
    items = conversations(user["id"])
    everything = items
    if q and q.strip():
        words = q.lower().split()
        items = [i for i in items if all(w in " ".join(str(x or "") for x in (
            i["company"], i["job_title"], i["req_id"], (i["contact"] or {}).get("name"), (i["contact"] or {}).get("email"))).lower()
            for w in words)]
    def tally(rows: list[dict]) -> dict:
        counts = {s: 0 for s in STATUSES}
        for i in rows:
            counts[i["status"]] += 1
        return {
            "contacts": len({(i["contact"] or {}).get("email") for i in rows if i["contact"]}),
            "conversations": len(rows),
            "companies": len({inbox._key(i["company"]) for i in rows if i["company"]}),
            "requests_sent": sum(1 for i in rows if any(e["kind"] in ("request", "followup") and e["from_you"] for e in i["events"])),
            "review": sum(1 for i in rows if i["needs_review"]),
            **counts,
        }
    summary = tally(everything)                 # the totals: never narrowed by the search box
    counts = tally(items)                       # the filter chips: what the current search contains
    if review:
        items = [i for i in items if i["needs_review"]]
    if status:
        items = [i for i in items if i["status"] == status]
    return {"items": items[offset:offset + limit], "total": len(items), "offset": offset, "limit": limit,
            "summary": summary, "counts": counts, "statuses": STATUS_LABEL, "followup_days": followup_days(user["id"])}


class Review(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: str | None = None          # a status to set by hand, or null to go back to what the emails say
    reviewed: bool | None = None


@router.patch("/{conversation_id}")
def review_referral(request: Request, conversation_id: int, body: Review):
    user = _user(request)
    v = db.one("SELECT * FROM referral_conversations WHERE id = ? AND user_id = ?", (conversation_id, user["id"]))
    if not v:
        raise HTTPException(status_code=404, detail="Not found.")
    if body.status is not None and body.status not in STATUSES:
        raise HTTPException(status_code=422, detail="Unknown status.")
    now = time.time()
    with db.tx() as c:
        if "status" in body.model_fields_set:
            before = v["status_override"] or v["status"]
            c.execute("UPDATE referral_conversations SET status_override = ?, updated_at = ? WHERE id = ?",
                      (body.status, now, conversation_id))
            after = body.status or v["status"]
            if after != before:
                c.execute("INSERT INTO referral_status_history (conversation_id, at, from_status, to_status, source) "
                          "VALUES (?,?,?,?,?)", (conversation_id, now, before, after, "user"))
        if body.reviewed is not None:
            c.execute("UPDATE referral_conversations SET reviewed_at = ?, updated_at = ? WHERE id = ?",
                      (now if body.reviewed else None, now, conversation_id))
    return {"ok": True}


class Prefs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    followup_days: int = Field(ge=1, le=60)


@router.put("/prefs")
def set_prefs(request: Request, body: Prefs):
    user = _user(request)
    with db.tx() as c:
        c.execute("INSERT INTO referral_prefs (user_id, followup_days) VALUES (?, ?) ON CONFLICT(user_id) DO UPDATE SET "
                  "followup_days = excluded.followup_days", (user["id"], body.followup_days))
    return {"followup_days": body.followup_days}
