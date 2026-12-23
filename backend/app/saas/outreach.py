"""
Referral Outreach (Phase 7): referral emails and follow-ups that Landed prepares and the USER sends.

Nothing here sends on its own. The only code in Landed that calls Gmail's send endpoint is _send_http(), and the
only caller of that is send() below, which runs when the user presses Send. No timer, sync, retry or background job
calls it. The path an email takes:

  draft    Landed (or the user) fills in To, Subject and Body. The user can change any of it.
  approve  The user approves. Landed stores a fingerprint (SHA-256) of exactly what would be sent, and the time.
           Changing the recipient, subject or body afterwards clears the approval. It also expires after
           settings.outreach.approval_minutes (15 by default).
  send     Needs: the approval fingerprint the page showed, still matching the draft; the approval not expired;
           the recipient typed or confirmed again (confirm_to); sending switched on by the owner (off by default);
           the daily cap not reached; no email to the same person within the follow-up wait, unless the user says so.
           The draft moves approved -> sending in one guarded update, so a double press sends at most once.
           A clear "not sent" answer from Gmail -> failed (the user may approve and try again). No answer, a time-out
           or a server error -> unknown: never sent again automatically; the user checks Gmail and says what happened.

Owner-only: every query is scoped to request.state.user; another account's draft answers 404.
Privacy: bodies are never logged; events and the audit log hold the draft id, recipient domain and result only.
"""
from __future__ import annotations

import base64
import hashlib
import json
import logging
import re
import secrets
import time
from email.message import EmailMessage
from email.utils import parseaddr

import requests
from fastapi import APIRouter, File, HTTPException, Request, UploadFile
from pydantic import BaseModel, ConfigDict, Field

from . import audit, db, gmail, inbox, metrics, settings

log = logging.getLogger("landed.outreach")
router = APIRouter(prefix="/me/outreach")

SEND_URL = "https://gmail.googleapis.com/gmail/v1/users/me/messages/send"
SEND_TIMEOUT = 20
STUCK_SECONDS = 120                 # a draft left in 'sending' this long (process stopped mid-send) counts as unknown
MAX_SUBJECT, MAX_BODY = 300, 20_000
EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+'-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}$")
PLACEHOLDER = re.compile(r"\[\[[^\]]*\]\]")
EDITABLE = ("draft", "approved", "failed")


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class DraftIn(_In):
    to_addr: str = Field(default="", max_length=320)
    subject: str = Field(default="", max_length=MAX_SUBJECT)
    body: str = Field(default="", max_length=MAX_BODY)
    referral_id: int | None = None


class EditIn(_In):
    to_addr: str | None = Field(default=None, max_length=320)
    subject: str | None = Field(default=None, max_length=MAX_SUBJECT)
    body: str | None = Field(default=None, max_length=MAX_BODY)


class SendIn(_In):
    approved_hash: str = Field(min_length=64, max_length=64)
    confirm_to: str = Field(max_length=320)
    override_cooldown: bool = False


class ResolveIn(_In):
    sent: bool


# ---- pure helpers (unit-tested) ------------------------------------------------------------------------------

def fingerprint(d: dict) -> str:
    """What an approval covers: recipient, subject, body and the conversation it replies in."""
    parts = [d["to_addr"].strip().lower(), d["subject"], d["body"], d.get("thread_id") or ""]
    if d.get("attach_sha"):                          # the attached file is part of what was approved
        parts.append(d["attach_sha"])
    raw = json.dumps(parts, ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def problems(d: dict) -> list[str]:
    """Reasons the draft can't be approved or sent. Never filled in by guessing: the user fixes them."""
    out = []
    to = d["to_addr"].strip()
    if not to:
        out.append("Add the recipient's email address.")
    elif "\n" in to or "\r" in to or "," in to or ";" in to or not EMAIL_RE.match(to):
        out.append("The recipient must be one valid email address.")
    if "\n" in d["subject"] or "\r" in d["subject"]:
        out.append("The subject must be one line.")
    if not d["subject"].strip():
        out.append("Add a subject.")
    if not d["body"].strip():
        out.append("Write the message.")
    if PLACEHOLDER.search(d["subject"] + "\n" + d["body"]) or PLACEHOLDER.search(to):
        out.append("Replace every [[ ... ]] gap with the real detail, or remove it.")
    return out


def build_raw(d: dict, message_id: str | None) -> str:
    """The RFC 2822 email, base64url-encoded as Gmail expects. From is set by Gmail to the connected account."""
    m = EmailMessage()
    m["To"] = d["to_addr"].strip()
    m["Subject"] = d["subject"]
    if message_id:                                   # a reply: keeps it in the same conversation for both sides
        m["In-Reply-To"] = message_id
        m["References"] = message_id
    m.set_content(d["body"])
    if d.get("attach_data"):
        main, sub = (d.get("attach_type") or "application/octet-stream").split("/", 1)
        m.add_attachment(bytes(d["attach_data"]), maintype=main, subtype=sub, filename=d.get("attach_name") or "attachment")
    return base64.urlsafe_b64encode(m.as_bytes()).decode("ascii")


def _domain(addr: str) -> str:
    return addr.rsplit("@", 1)[-1].lower() if "@" in addr else ""


# ---- storage ------------------------------------------------------------------------------------------------

def _cfg() -> dict:
    return settings.get("outreach")


def _event(c, draft_id: int, kind: str, detail: str = "") -> None:
    c.execute("INSERT INTO outreach_events (draft_id, at, kind, detail) VALUES (?,?,?,?)",
              (draft_id, time.time(), kind, detail[:300]))


def _own(user_id: int, draft_id: int, c=None) -> dict:
    q = "SELECT * FROM outreach_drafts WHERE id = ? AND user_id = ?"
    r = c.execute(q, (draft_id, user_id)).fetchone() if c is not None else db.one(q, (draft_id, user_id))
    if not r:
        raise HTTPException(status_code=404, detail="Not found.")
    return dict(r)


def _approved_live(d: dict, now: float) -> bool:
    return (d["status"] == "approved" and bool(d["approved_hash"]) and d["approved_hash"] == fingerprint(d)
            and now - (d["approved_at"] or 0) <= _cfg()["approval_minutes"] * 60)


def _status(d: dict, now: float) -> str:
    if d["status"] == "sending" and now - (d["attempted_at"] or now) > STUCK_SECONDS:
        return "unknown"
    if d["status"] == "approved" and not _approved_live(d, now):
        return "draft"                               # expired approval reads as a plain draft again
    return d["status"]


def shape(d: dict, now: float | None = None) -> dict:
    now = now or time.time()
    st = _status(d, now)
    events = db.all_("SELECT at, kind, detail FROM outreach_events WHERE draft_id = ? ORDER BY at, id", (d["id"],))
    return {
        "id": d["id"], "kind": d["kind"], "conversation_id": d["conversation_id"], "referral_id": d["referral_id"],
        "thread_id": d["thread_id"], "to_addr": d["to_addr"], "subject": d["subject"], "body": d["body"],
        "status": st, "problems": problems(d) if st in EDITABLE + ("draft",) else [],
        "approved_hash": d["approved_hash"] if st == "approved" else None,
        "approval_expires_at": (d["approved_at"] + _cfg()["approval_minutes"] * 60) if st == "approved" else None,
        "approval_expired": d["status"] == "approved" and st == "draft",
        "sent_at": d["sent_at"], "gmail_id": d["gmail_id"], "error": d["error"],
        "attachment": ({"name": d["attach_name"], "size": d["attach_size"]} if d.get("attach_name") else None),
        "created_at": d["created_at"], "updated_at": d["updated_at"],
        "events": [dict(e) for e in events],
    }


def _insert(c, user_id: int, kind: str, to_addr: str, subject: str, body: str, conversation_id=None, referral_id=None,
            thread_id=None, reply_to=None) -> int:
    now = time.time()
    cur = c.execute(
        "INSERT INTO outreach_drafts (user_id, conversation_id, referral_id, kind, thread_id, reply_to_gmail_id, to_addr, "
        "subject, body, status, idempotency_key, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,'draft',?,?,?)",
        (user_id, conversation_id, referral_id, kind, thread_id, reply_to, to_addr.strip(), subject, body,
         secrets.token_hex(16), now, now))
    _event(c, cur.lastrowid, "drafted", kind)
    return cur.lastrowid


def followup_text(conv: dict, contact: dict | None, earlier_followups: int) -> tuple[str, str]:
    """A short follow-up built only from what the emails show. Unknown details become [[gaps]] that block sending."""
    what = (f"the {conv['job_title']} role" if conv.get("job_title") else "the role I asked about")
    company = conv.get("company") or "[[company]]"
    first = (contact or {}).get("name")
    hello = f"Hi {first.split()[0]}," if first else "Hi,"
    if earlier_followups == 0:
        body = (f"{hello}\n\nJust following up on my note about {what} at {company}. I know you're busy: if referrals "
                f"aren't something you do, a pointer to the right person would help a lot.\n\nThanks")
    else:
        body = (f"{hello}\n\nOne last note about {what} at {company}, and then I won't follow up again. If you're open to "
                f"referring me, I can send anything you need. Either way, thank you for your time.\n\nThanks")
    return company, body


# ---- the one send path ---------------------------------------------------------------------------------------

def _send_http(token: str, payload: dict) -> requests.Response:
    """THE ONLY call to Gmail's send endpoint in Landed. Tests replace it; see tests/conftest.py."""
    return requests.post(SEND_URL, json=payload, headers={"Authorization": f"Bearer {token}"}, timeout=SEND_TIMEOUT)


def _reply_message_id(user_id: int, gmail_id: str | None) -> str | None:
    """Message-ID header of the email being answered (read-only metadata), so the reply threads for both sides."""
    if not gmail_id or not gmail.can_read(user_id):
        return None
    try:
        m = inbox._api(user_id, f"/messages/{gmail_id}", {"format": "metadata", "metadataHeaders": "Message-ID"})
    except Exception:                                    # threading still works by threadId and subject
        return None
    for h in (m.get("payload") or {}).get("headers") or []:
        if (h.get("name") or "").lower() == "message-id":
            v = (h.get("value") or "").strip()
            return v if v.startswith("<") and "\n" not in v and "\r" not in v else None
    return None


def _after_send(user_id: int, d: dict, gmail_id: str, thread_id: str | None) -> None:
    """Record what was sent where the rest of Landed sees it. Failures here never change the 'sent' result."""
    from . import referral_intel, tracking
    now = time.time()
    try:
        inbox.store(user_id, {"sent": True, "skip": False, "gmail_id": gmail_id, "thread_id": thread_id or gmail_id,
                              "received_at": now, "from_addr": inbox._own(user_id), "from_name": "",
                              "to_addr": d["to_addr"].strip().lower(), "subject": d["subject"], "body_text": d["body"],
                              "body_truncated": False, "attachments": []}, inbox._referrals(user_id))
        referral_intel.discover(user_id)
    except Exception:
        log.exception("outreach: recording the sent email failed (draft %s)", d["id"])
    if d["referral_id"]:
        try:
            with db.tx() as c:
                r = c.execute("SELECT * FROM referrals WHERE id = ? AND user_id = ?", (d["referral_id"], user_id)).fetchone()
                if r and not r["sent_at"]:
                    day = tracking._ist_date(now)
                    tracking._event(c, r["id"], "sent", now, {"date": day, "tz": tracking.DEFAULT_TZ, "via": "landed"})
                    tracking._touch(c, dict(r), now, status="sent", sent_at=now, sent_date=day, sent_tz=tracking.DEFAULT_TZ)
        except Exception:
            log.exception("outreach: marking the referral job as sent failed (draft %s)", d["id"])


def send(user_id: int, draft_id: int, body: SendIn) -> dict:
    now = time.time()
    cfg = _cfg()
    d = _own(user_id, draft_id)
    if d["status"] == "sent":
        raise HTTPException(status_code=409, detail={"code": "already_sent", "message": "This email was already sent."})
    if d["status"] in ("sending", "unknown"):
        raise HTTPException(status_code=409, detail={"code": "in_flight", "message": "This email may already have gone. "
                            "Check your Gmail Sent folder and tell Landed what happened."})
    if d["status"] != "approved" or not d["approved_hash"]:
        raise HTTPException(status_code=409, detail={"code": "not_approved", "message": "Approve the email first."})
    if body.approved_hash != d["approved_hash"] or d["approved_hash"] != fingerprint(d):
        raise HTTPException(status_code=409, detail={"code": "changed", "message": "The email changed after you approved "
                            "it. Review and approve it again."})
    if now - (d["approved_at"] or 0) > cfg["approval_minutes"] * 60:
        raise HTTPException(status_code=409, detail={"code": "expired", "message": "Your approval expired. Review and "
                            "approve it again."})
    if body.confirm_to.strip().lower() != d["to_addr"].strip().lower():
        raise HTTPException(status_code=409, detail={"code": "confirm_to", "message": "Confirm the recipient's address "
                            "exactly as shown."})
    if problems(d):
        raise HTTPException(status_code=422, detail={"code": "problems", "message": problems(d)[0]})
    if not cfg["send_enabled"]:
        raise HTTPException(status_code=403, detail={"code": "sending_off", "message": "Sending is switched off. The "
                            "email is approved and ready; nothing was sent."})
    used = db.scalar("SELECT COUNT(*) FROM outreach_drafts WHERE user_id = ? AND status IN ('sent','sending','unknown') "
                     "AND attempted_at >= ?", (user_id, now - 86400))
    if used >= cfg["daily_cap"]:
        raise HTTPException(status_code=429, detail={"code": "daily_cap", "message": f"You've reached today's limit of "
                            f"{cfg['daily_cap']} referral emails. Try again tomorrow."})
    from .referral_intel import followup_days
    wait = followup_days(user_id)
    recent = db.one("SELECT sent_at FROM outreach_drafts WHERE user_id = ? AND lower(to_addr) = ? AND status = 'sent' "
                    "AND sent_at >= ? ORDER BY sent_at DESC LIMIT 1", (user_id, d["to_addr"].strip().lower(), now - wait * 86400))
    if recent and not body.override_cooldown:
        raise HTTPException(status_code=409, detail={"code": "cooldown", "message": f"You emailed this person less than "
                            f"{wait} days ago. Send anyway only if you're sure."})
    try:
        token = gmail.access_token_for(user_id)
    except (gmail.NotConnected, gmail.ReconnectNeeded) as e:
        raise HTTPException(status_code=409, detail={"code": "gmail", "message": str(e)}) from None
    except gmail.Unavailable as e:
        raise HTTPException(status_code=503, detail={"code": "gmail", "message": str(e)}) from None
    message_id = _reply_message_id(user_id, d["reply_to_gmail_id"]) if d["thread_id"] else None
    with db.tx() as c:                                   # the one-way gate: only one press gets past this
        moved = c.execute("UPDATE outreach_drafts SET status = 'sending', attempted_at = ?, updated_at = ? WHERE id = ? "
                          "AND user_id = ? AND status = 'approved' AND approved_hash = ?",
                          (now, now, draft_id, user_id, body.approved_hash)).rowcount
        if moved != 1:
            raise HTTPException(status_code=409, detail={"code": "in_flight", "message": "This email is already being sent."})
        _event(c, draft_id, "send_started", _domain(d["to_addr"]))
    payload = {"raw": build_raw(d, message_id)}
    if d["thread_id"]:
        payload["threadId"] = d["thread_id"]
    outcome, err, gid, tid = "unknown", None, None, None
    try:
        r = _send_http(token, payload)
        if r.status_code == 200:
            try:
                j = r.json() or {}
            except ValueError:
                j = {}
            gid, tid = str(j.get("id") or ""), str(j.get("threadId") or "") or None
            outcome = "sent" if gid else "unknown"
            err = None if gid else "Gmail answered without a message id."
        elif r.status_code >= 500:
            err = f"Gmail answered {r.status_code}; it may or may not have sent."
        else:                                            # 4xx: Gmail refused, nothing was sent
            outcome, err = "failed", f"Gmail refused the email ({r.status_code})."
    except requests.RequestException:
        err = "No answer from Gmail; it may or may not have sent."
    done = time.time()
    with db.tx() as c:
        c.execute("UPDATE outreach_drafts SET status = ?, sent_at = ?, gmail_id = ?, sent_thread_id = ?, error = ?, "
                  "approved_hash = CASE WHEN ? = 'failed' THEN NULL ELSE approved_hash END, updated_at = ? WHERE id = ?",
                  (outcome, done if outcome == "sent" else None, gid, tid, err, outcome, done, draft_id))
        _event(c, draft_id, outcome, _domain(d["to_addr"]))
        audit.record("referral_email_" + outcome, actor=user_id, target=f"outreach:{draft_id}",
                     details={"recipient_domain": _domain(d["to_addr"]), "reply": bool(d["thread_id"])}, c=c)
    metrics.incr("outreach", outcome)
    if outcome == "sent":
        _after_send(user_id, d, gid, tid or d["thread_id"])
    return shape(_own(user_id, draft_id))


# ---- routes --------------------------------------------------------------------------------------------------

def _user(request: Request) -> dict:
    return inbox._user(request)


@router.get("")
def list_drafts(request: Request):
    user = _user(request)
    now = time.time()
    cfg = _cfg()
    rows = db.all_("SELECT * FROM outreach_drafts WHERE user_id = ? AND status != 'discarded' ORDER BY updated_at DESC "
                   "LIMIT 200", (user["id"],))
    used = db.scalar("SELECT COUNT(*) FROM outreach_drafts WHERE user_id = ? AND status IN ('sent','sending','unknown') "
                     "AND attempted_at >= ?", (user["id"], now - 86400))
    return {"items": [shape(r, now) for r in rows], "send_enabled": cfg["send_enabled"], "daily_cap": cfg["daily_cap"],
            "used_today": used, "approval_minutes": cfg["approval_minutes"], "gmail": gmail.public_status(user["id"])}


@router.post("/drafts")
def create_draft(body: DraftIn, request: Request):
    user = _user(request)
    with db.tx() as c:
        if body.referral_id is not None and not c.execute("SELECT 1 FROM referrals WHERE id = ? AND user_id = ?",
                                                          (body.referral_id, user["id"])).fetchone():
            raise HTTPException(status_code=404, detail="Not found.")
        did = _insert(c, user["id"], "request", body.to_addr, body.subject.strip(), body.body, referral_id=body.referral_id)
    return shape(_own(user["id"], did))


@router.post("/drafts/from-conversation/{conversation_id}")
def draft_followup(conversation_id: int, request: Request):
    """A follow-up in the same Gmail conversation. Returns the open draft for it if there already is one."""
    user = _user(request)
    conv = db.one("SELECT * FROM referral_conversations WHERE id = ? AND user_id = ?", (conversation_id, user["id"]))
    if not conv:
        raise HTTPException(status_code=404, detail="Not found.")
    open_ = db.one("SELECT * FROM outreach_drafts WHERE user_id = ? AND conversation_id = ? AND status IN "
                   "('draft','approved','failed') ORDER BY id DESC LIMIT 1", (user["id"], conversation_id))
    if open_:
        return shape(open_)
    contact = db.one("SELECT * FROM referral_contacts WHERE id = ?", (conv["contact_id"],)) if conv["contact_id"] else None
    msgs = db.all_("SELECT gmail_id, subject, category, received_at FROM gmail_messages WHERE user_id = ? AND thread_id = ? "
                   "AND job_related = 1 ORDER BY received_at, id", (user["id"], conv["thread_id"]))
    first = next((m["subject"] for m in msgs if m["subject"]), "") or "Referral request"
    subject = first if first.lower().startswith("re:") else f"Re: {first}"
    mine = sum(1 for e in db.all_("SELECT from_you FROM referral_conversation_events WHERE conversation_id = ?",
                                  (conversation_id,)) if e["from_you"])
    _, text = followup_text(dict(conv), dict(contact) if contact else None, max(0, mine - 1))
    with db.tx() as c:
        did = _insert(c, user["id"], "followup", contact["email"] if contact else "", subject[:MAX_SUBJECT], text,
                      conversation_id=conversation_id, thread_id=conv["thread_id"],
                      reply_to=msgs[-1]["gmail_id"] if msgs else None)
    return shape(_own(user["id"], did))


@router.patch("/drafts/{draft_id}")
def edit_draft(draft_id: int, body: EditIn, request: Request):
    user = _user(request)
    with db.tx() as c:
        d = _own(user["id"], draft_id, c)
        if d["status"] not in EDITABLE:
            raise HTTPException(status_code=409, detail="This email can't be changed any more.")
        new = {k: v for k, v in (("to_addr", body.to_addr), ("subject", body.subject), ("body", body.body)) if v is not None}
        if "to_addr" in new:
            new["to_addr"] = new["to_addr"].strip()
        if "subject" in new:
            new["subject"] = new["subject"].strip()
        changed = {k: v for k, v in new.items() if v != d[k]}
        if changed:
            sets = ", ".join(f"{k} = ?" for k in changed)
            c.execute(f"UPDATE outreach_drafts SET {sets}, status = 'draft', approved_hash = NULL, approved_at = NULL, "
                      f"error = NULL, updated_at = ? WHERE id = ?", (*changed.values(), time.time(), draft_id))
            _event(c, draft_id, "edited", ",".join(sorted(changed)))
            if d["status"] == "approved":
                _event(c, draft_id, "approval_cleared", "edited after approval")
    return shape(_own(user["id"], draft_id))


@router.post("/drafts/{draft_id}/approve")
def approve(draft_id: int, request: Request):
    user = _user(request)
    with db.tx() as c:
        d = _own(user["id"], draft_id, c)
        if d["status"] not in EDITABLE:
            raise HTTPException(status_code=409, detail="This email can't be approved now.")
        bad = problems(d)
        if bad:
            raise HTTPException(status_code=422, detail=bad[0])
        now = time.time()
        c.execute("UPDATE outreach_drafts SET status = 'approved', approved_hash = ?, approved_at = ?, error = NULL, "
                  "updated_at = ? WHERE id = ?", (fingerprint(d), now, now, draft_id))
        _event(c, draft_id, "approved", _domain(d["to_addr"]))
    return shape(_own(user["id"], draft_id))


@router.post("/drafts/{draft_id}/send")
def send_route(draft_id: int, body: SendIn, request: Request):
    return send(_user(request)["id"], draft_id, body)


@router.post("/drafts/{draft_id}/discard")
def discard(draft_id: int, request: Request):
    user = _user(request)
    with db.tx() as c:
        d = _own(user["id"], draft_id, c)
        if d["status"] not in EDITABLE:
            raise HTTPException(status_code=409, detail="Only an unsent email can be discarded.")
        c.execute("UPDATE outreach_drafts SET status = 'discarded', approved_hash = NULL, updated_at = ? WHERE id = ?",
                  (time.time(), draft_id))
        _event(c, draft_id, "discarded")
    return {"ok": True}


@router.post("/drafts/{draft_id}/resolve")
def resolve(draft_id: int, body: ResolveIn, request: Request):
    """After an unknown outcome the USER says what Gmail shows. Never decided, or re-sent, by Landed."""
    user = _user(request)
    now = time.time()
    with db.tx() as c:
        d = _own(user["id"], draft_id, c)
        if _status(d, now) != "unknown":
            raise HTTPException(status_code=409, detail="Only an email whose result is unknown can be resolved.")
        if body.sent:
            c.execute("UPDATE outreach_drafts SET status = 'sent', sent_at = ?, error = NULL, updated_at = ? WHERE id = ?",
                      (d["attempted_at"] or now, now, draft_id))
            _event(c, draft_id, "confirmed_sent", "by you")
        else:
            c.execute("UPDATE outreach_drafts SET status = 'draft', approved_hash = NULL, approved_at = NULL, error = NULL, "
                      "updated_at = ? WHERE id = ?", (now, draft_id))
            _event(c, draft_id, "confirmed_not_sent", "by you")
    return shape(_own(user["id"], draft_id))


# ---- one attached file (résumé or another document) --------------------------------------------------------------
RESUME_OFFER = "I'd be happy to share my resume."           # the composer's wording; swapped when a file is attached / removed
RESUME_ATTACHED = "I've attached my resume for reference."
ATTACH_MAX = 4 * 1024 * 1024                       # keeps the whole email well inside Gmail's request size
ATTACH_TYPES = {".pdf": ("application/pdf", b"%PDF-"),
                ".docx": ("application/vnd.openxmlformats-officedocument.wordprocessingml.document", b"PK\x03\x04")}


def _safe_name(name: str) -> str:
    base = re.sub(r"[^A-Za-z0-9 ._()-]", "_", (name or "").replace("\\", "/").rsplit("/", 1)[-1]).strip(" .")
    return base[:120] or "attachment"


@router.post("/drafts/{draft_id}/attachment")
async def attach(draft_id: int, request: Request, file: UploadFile = File(...)):
    user = _user(request)
    name = _safe_name(file.filename or "")
    ext = "." + name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if ext not in ATTACH_TYPES:
        raise HTTPException(status_code=422, detail="Attach a PDF or Word (.docx) file.")
    data = await file.read(ATTACH_MAX + 1)
    if len(data) > ATTACH_MAX:
        raise HTTPException(status_code=413, detail="The file is over 4 MB. Attach a smaller file or share a link in the message.")
    ctype, magic = ATTACH_TYPES[ext]
    if not data.startswith(magic):
        raise HTTPException(status_code=422, detail=f"That file isn't a real {ext[1:].upper()} file.")
    sha, now = hashlib.sha256(data).hexdigest(), time.time()
    with db.tx() as c:
        d = _own(user["id"], draft_id, c)
        if d["status"] not in EDITABLE:
            raise HTTPException(status_code=409, detail="This email can't be changed any more.")
        body = d["body"].replace(RESUME_OFFER, RESUME_ATTACHED) if ext and name else d["body"]
        c.execute("UPDATE outreach_drafts SET attach_name = ?, attach_type = ?, attach_size = ?, attach_sha = ?, attach_data = ?, "
                  "body = ?, status = CASE WHEN status = 'approved' THEN 'draft' ELSE status END, approved_hash = NULL, "
                  "updated_at = ? WHERE id = ?", (name, ctype, len(data), sha, data, body, now, draft_id))
        _event(c, draft_id, "attached", ext[1:])
    return shape(_own(user["id"], draft_id))


@router.delete("/drafts/{draft_id}/attachment")
def detach(draft_id: int, request: Request):
    user = _user(request)
    with db.tx() as c:
        d = _own(user["id"], draft_id, c)
        if d["status"] not in EDITABLE:
            raise HTTPException(status_code=409, detail="This email can't be changed any more.")
        c.execute("UPDATE outreach_drafts SET attach_name = NULL, attach_type = NULL, attach_size = NULL, attach_sha = NULL, "
                  "attach_data = NULL, body = ?, status = CASE WHEN status = 'approved' THEN 'draft' ELSE status END, "
                  "approved_hash = NULL, updated_at = ? WHERE id = ?",
                  (d["body"].replace(RESUME_ATTACHED, RESUME_OFFER), time.time(), draft_id))
        _event(c, draft_id, "detached", "")
    return shape(_own(user["id"], draft_id))
