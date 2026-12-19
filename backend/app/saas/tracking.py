"""
Referral tracking owned by the signed-in account (Phase 3.5): the referral jobs, what the user recorded
about each outreach, the day-3 / day-7 follow-ups they marked done, an optional saved message, and a
history of events.

Ownership: the owner is ALWAYS request.state.user (resolved by the gate from the session cookie). No
request carries a user id, and every query is scoped by user_id, so another account's record answers
404 exactly like a record that doesn't exist.

Nothing here is inferred: "sent", "replied", "offered" are only what the user pressed. Landed never reads
mail or LinkedIn. Message bodies are stored only when the user saves one and are never logged.
"""
from __future__ import annotations

import json
import re
import time
from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from . import db, retention

router = APIRouter(prefix="/me/referrals")

STATUSES = ("not_contacted", "prepared", "sent", "followup_done", "replied", "offered", "declined",
            "no_response", "applied", "closed")
SETTLED = ("replied", "offered", "declined", "no_response", "applied", "closed")
JOB_STATUSES = ("Saved", "Applied", "Interview", "Offer", "Rejected")
MAX_RECORDS = 500                   # per account; far above real use, stops a runaway client
EVENTS_INLINE = 50                  # newest events returned with each record; older ones via /events
IMPORT_BATCH = 50
EARLIEST = datetime(2024, 1, 1, tzinfo=timezone.utc).timestamp()

Status = Literal["not_contacted", "prepared", "sent", "followup_done", "replied", "offered", "declined",
                 "no_response", "applied", "closed"]
JobStatus = Literal["Saved", "Applied", "Interview", "Offer", "Rejected"]
Channel = Literal["email", "linkedin"]


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _key(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip().lower()


def _clean(s: str, n: int) -> str:
    return re.sub(r"[\x00-\x08\x0b-\x1f\x7f]", "", s).strip()[:n]


def _url(u: str) -> str:
    u = u.strip()
    return u if re.match(r"^https?://", u, re.I) else ""


TZ_RE = re.compile(r"^(UTC|[A-Za-z]+(?:/[A-Za-z0-9_+\-]+){1,2})$")
DEFAULT_TZ = "Asia/Kolkata"      # no per-user time zone setting exists; India is the product's market (IST, no DST)


def _ist_date(ts: float) -> str:
    return time.strftime("%Y-%m-%d", time.gmtime(ts + 19800))


def _date_ok(d: str, now: float) -> bool:
    """A calendar date the browser reports for "today": must be within a day of the UTC date (UTC-12..UTC+14)."""
    try:
        got = datetime.strptime(d, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp()
    except ValueError:
        return False
    return now - 2 * 86400 <= got <= now + 86400


def _iso(ts: float | None) -> str | None:
    return datetime.fromtimestamp(ts, timezone.utc).isoformat().replace("+00:00", "Z") if ts else None


def _user(request: Request) -> dict:
    user = request.state.user
    if not user:
        raise HTTPException(status_code=401, detail="Please sign in to see your referral tracker.",
                            headers=None)
    return user


def _not_found():
    # The same answer whether the record is someone else's or doesn't exist.
    return HTTPException(status_code=404, detail="That referral record was not found.")


def _own(c, user_id: int, rid: int) -> dict:
    row = c.execute("SELECT * FROM referrals WHERE id = ? AND user_id = ?", (rid, user_id)).fetchone()
    if not row:
        raise _not_found()
    return dict(row)


def _event(c, rid: int, type_: str, at: float, meta: dict | None = None, source: str = "server") -> None:
    c.execute("INSERT INTO referral_events (referral_id, type, at, meta, source) VALUES (?,?,?,?,?)",
              (rid, type_, at, json.dumps(meta or {}, separators=(",", ":")), source))


def _shape(c, r: dict, events: int = EVENTS_INLINE) -> dict:
    fu = {row["step"]: row["done_at"] for row in
          c.execute("SELECT step, done_at FROM referral_followups WHERE referral_id = ?", (r["id"],))}
    msg = c.execute("SELECT channel, subject, body, saved_at, edited_at FROM referral_messages WHERE referral_id = ?",
                    (r["id"],)).fetchone()
    ev = [dict(e) for e in c.execute(
        "SELECT id, type, at, meta, source FROM referral_events WHERE referral_id = ? ORDER BY at DESC, id DESC LIMIT ?",
        (r["id"], events))]
    total = c.execute("SELECT COUNT(*) FROM referral_events WHERE referral_id = ?", (r["id"],)).fetchone()[0]
    return {
        "id": r["id"], "version": r["version"],
        "company": r["company"], "title": r["title"], "job_url": r["job_url"], "job_status": r["job_status"],
        "job_date": r["job_date"], "notes": r["notes"],
        "channel": r["channel"], "contact_role": r["contact_role"], "status": r["status"],
        "generated_at": _iso(r["generated_at"]), "sent_at": _iso(r["sent_at"]),
        "sent_date": r["sent_date"], "sent_tz": r["sent_tz"] or (DEFAULT_TZ if r["sent_at"] else None),
        "delete_after": _iso(r["retention_from"] + retention.PERIOD),
        "followups": {"3": _iso(fu.get(3)), "7": _iso(fu.get(7))},
        "message": ({"channel": msg["channel"], "subject": msg["subject"], "body": msg["body"],
                     "saved_at": _iso(msg["saved_at"]), "edited_at": _iso(msg["edited_at"])} if msg else None),
        "origin": r["origin"],
        "created_at": _iso(r["created_at"]), "updated_at": _iso(r["updated_at"]),
        "last_activity_at": _iso(r["last_activity_at"]),
        "events": [{"id": e["id"], "type": e["type"], "at": _iso(e["at"]), "meta": json.loads(e["meta"]),
                    "source": e["source"]} for e in reversed(ev)],
        "events_total": total,
    }


def _touch(c, r: dict, now: float, **cols) -> dict:
    cols.update(updated_at=now, last_activity_at=now)
    sets = ", ".join(f"{k} = ?" for k in cols)
    c.execute(f"UPDATE referrals SET {sets}, version = version + 1 WHERE id = ?", (*cols.values(), r["id"]))
    return dict(c.execute("SELECT * FROM referrals WHERE id = ?", (r["id"],)).fetchone())


def _check_version(r: dict, version: int | None) -> None:
    if version is not None and version != r["version"]:
        raise HTTPException(status_code=409, detail="This record was changed in another tab or device. "
                            "It has been reloaded; check it and try again.")


def _client_time(iso: str | None, now: float, fallback: float) -> float:
    """A time the browser reports (import, or an event that happened before the record existed). Accepted
    only if it parses and is between 2024 and a minute from now; otherwise the server time is used."""
    if not iso:
        return fallback
    try:
        ts = datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return fallback
    return ts if EARLIEST <= ts <= now + 60 else fallback


# ---------------------------------------------------------------------------------------------------------- #
# Read
# ---------------------------------------------------------------------------------------------------------- #

@router.get("")
def list_referrals(request: Request, limit: int = Query(100, ge=1, le=200), offset: int = Query(0, ge=0)):
    user = _user(request)
    c = db.conn()
    rows = [dict(r) for r in c.execute(
        "SELECT * FROM referrals WHERE user_id = ? ORDER BY updated_at DESC, id DESC LIMIT ? OFFSET ?",
        (user["id"], limit, offset))]
    total = c.execute("SELECT COUNT(*) FROM referrals WHERE user_id = ?", (user["id"],)).fetchone()[0]
    return {"items": [_shape(c, r) for r in rows], "total": total, "limit": limit, "offset": offset}


@router.get("/{rid}")
def get_referral(rid: int, request: Request):
    user = _user(request)
    c = db.conn()
    return _shape(c, _own(c, user["id"], rid))


@router.get("/{rid}/events")
def events(rid: int, request: Request, limit: int = Query(100, ge=1, le=500), before_id: int | None = None):
    user = _user(request)
    c = db.conn()
    _own(c, user["id"], rid)
    sql = "SELECT id, type, at, meta, source FROM referral_events WHERE referral_id = ?"
    args: list = [rid]
    if before_id is not None:
        sql += " AND id < ?"
        args.append(before_id)
    rows = c.execute(sql + " ORDER BY at DESC, id DESC LIMIT ?", (*args, limit)).fetchall()
    items = [{"id": e["id"], "type": e["type"], "at": _iso(e["at"]), "meta": json.loads(e["meta"]),
              "source": e["source"]} for e in reversed(rows)]
    return {"items": items, "next_before_id": rows[-1]["id"] if len(rows) == limit else None}


# ---------------------------------------------------------------------------------------------------------- #
# Create (from the Referral Request page)
# ---------------------------------------------------------------------------------------------------------- #

class PageEvent(_In):
    type: Literal["generated", "regenerated", "copied"]
    at: str | None = Field(default=None, max_length=40)


class MessageIn(_In):
    subject: str = Field(default="", max_length=200)
    body: str = Field(min_length=1, max_length=5000)


class CreateIn(_In):
    company: str = Field(min_length=1, max_length=120)
    title: str = Field(default="", max_length=120)
    job_url: str = Field(default="", max_length=500)
    channel: Channel
    contact_role: str = Field(default="", max_length=80)
    events: list[PageEvent] = Field(default_factory=list, max_length=50)
    message: MessageIn | None = None          # only when the user ticked "save this message"


@router.post("")
def create(req: CreateIn, request: Request):
    """Add a referral job. If the same company + role is already tracked, the page's events are added to
    that record instead (200 + "existing": true), so a repeated click never makes a second job."""
    user = _user(request)
    now = time.time()
    company, title = _clean(req.company, 120), _clean(req.title, 120)
    if not company:
        raise HTTPException(status_code=422, detail="Add the company name.")
    with db.tx() as c:
        row = c.execute("SELECT * FROM referrals WHERE user_id = ? AND company_key = ? AND title_key = ?",
                        (user["id"], _key(company), _key(title))).fetchone()
        existing = row is not None
        if existing:
            r = dict(row)
        else:
            if c.execute("SELECT COUNT(*) FROM referrals WHERE user_id = ?", (user["id"],)).fetchone()[0] >= MAX_RECORDS:
                raise HTTPException(status_code=409, detail=f"Your tracker holds up to {MAX_RECORDS} referral jobs. "
                                    "Delete some old ones first.")
            first = min([_client_time(e.at, now, now) for e in req.events] or [now])
            cur = c.execute(
                "INSERT INTO referrals (user_id, company, company_key, title, title_key, job_url, job_date, channel, "
                "contact_role, status, generated_at, created_at, updated_at, last_activity_at, retention_from) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (user["id"], company, _key(company), title, _key(title), _url(req.job_url),
                 time.strftime("%Y-%m-%d", time.gmtime(now)), req.channel, _clean(req.contact_role, 80), "prepared",
                 first, now, now, now, now))
            r = dict(c.execute("SELECT * FROM referrals WHERE id = ?", (cur.lastrowid,)).fetchone())
        for e in req.events:
            _event(c, r["id"], e.type, _client_time(e.at, now, now), {"channel": req.channel}, source="client")
        _event(c, r["id"], "attached" if existing else "created", now)
        if req.message:
            _save_message(c, r, req.channel, req.message, now)
        if existing:
            updates = {}
            if req.contact_role.strip() and not r["contact_role"]:
                updates["contact_role"] = _clean(req.contact_role, 80)
            if _url(req.job_url) and not r["job_url"]:
                updates["job_url"] = _url(req.job_url)
            r = _touch(c, r, now, **updates)
        out = _shape(c, r)
    out["existing"] = existing
    return out


def _save_message(c, r: dict, channel: str, m: MessageIn, now: float) -> None:
    had = c.execute("SELECT 1 FROM referral_messages WHERE referral_id = ?", (r["id"],)).fetchone()
    c.execute("INSERT INTO referral_messages (referral_id, channel, subject, body, saved_at, edited_at) VALUES (?,?,?,?,?,NULL) "
              "ON CONFLICT(referral_id) DO UPDATE SET channel = excluded.channel, subject = excluded.subject, "
              "body = excluded.body, edited_at = ?",
              (r["id"], channel, _clean(m.subject, 200), m.body.replace("\x00", "")[:5000], now, now))
    _event(c, r["id"], "message_edited" if had else "message_saved", now, {"channel": channel})


# ---------------------------------------------------------------------------------------------------------- #
# Update editable fields
# ---------------------------------------------------------------------------------------------------------- #

class PatchIn(_In):
    version: int
    company: str | None = Field(default=None, min_length=1, max_length=120)
    title: str | None = Field(default=None, max_length=120)
    job_url: str | None = Field(default=None, max_length=500)
    notes: str | None = Field(default=None, max_length=2000)
    contact_role: str | None = Field(default=None, max_length=80)
    job_status: JobStatus | None = None


@router.patch("/{rid}")
def patch(rid: int, req: PatchIn, request: Request):
    user = _user(request)
    now = time.time()
    with db.tx() as c:
        r = _own(c, user["id"], rid)
        _check_version(r, req.version)
        cols: dict = {}
        if req.company is not None or req.title is not None:
            company = _clean(req.company if req.company is not None else r["company"], 120)
            title = _clean(req.title if req.title is not None else r["title"], 120)
            if not company:
                raise HTTPException(status_code=422, detail="Add the company name.")
            clash = c.execute("SELECT 1 FROM referrals WHERE user_id = ? AND company_key = ? AND title_key = ? AND id != ?",
                              (user["id"], _key(company), _key(title), rid)).fetchone()
            if clash:
                raise HTTPException(status_code=409, detail="You already track this company and role.")
            cols.update(company=company, company_key=_key(company), title=title, title_key=_key(title))
        if req.job_url is not None and _url(req.job_url) != r["job_url"]:
            cols["job_url"] = _url(req.job_url)
        changed = [k for k in ("company", "title", "job_url") if k in cols and cols[k] != r[k]]
        if changed:
            _event(c, rid, "job_edited", now, {"fields": changed})     # which fields, never the values
        if req.notes is not None:
            cols["notes"] = _clean(req.notes, 2000)
        if req.contact_role is not None and _clean(req.contact_role, 80) != r["contact_role"]:
            cols["contact_role"] = _clean(req.contact_role, 80)
            _event(c, rid, "contact_changed", now)
        if req.job_status is not None and req.job_status != r["job_status"]:
            cols["job_status"] = req.job_status
            _event(c, rid, "job_status", now, {"from": r["job_status"], "to": req.job_status})
        if req.notes is not None and cols.get("notes") != r["notes"]:
            _event(c, rid, "notes_edited", now)
        if not cols:
            return _shape(c, r)
        return _shape(c, _touch(c, r, now, **cols))


# ---------------------------------------------------------------------------------------------------------- #
# Actions: the outreach steps. Repeating one (two tabs, a double click) changes nothing and adds no event.
# ---------------------------------------------------------------------------------------------------------- #

class ActionIn(_In):
    action: Literal["sent", "followup_done", "reply", "outcome", "set_status", "copied", "regenerated", "correct_sent"]
    version: int | None = None
    step: Literal[3, 7] | None = None
    status: Status | None = None
    sent_on: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")   # correct_sent: a past local date
    local_date: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")  # sent: today on the sender's calendar
    tz: str | None = Field(default=None, max_length=64)                            # sent: the sender's IANA time zone


@router.post("/{rid}/actions")
def action(rid: int, req: ActionIn, request: Request):
    user = _user(request)
    now = time.time()
    with db.tx() as c:
        r = _own(c, user["id"], rid)
        a = req.action
        if a in ("copied", "regenerated"):   # page events only; never change the status
            _event(c, rid, a, now)
            return _shape(c, _touch(c, r, now))
        if a in ("set_status", "correct_sent"):
            _check_version(r, req.version)   # deliberate overrides must be based on what the user saw
        if a == "sent":
            if r["sent_at"]:
                return _shape(c, r)
            # Follow-ups run on the sender's calendar: the date and zone come from the browser, checked here,
            # and are then fixed for this record so another device or a trip can't move them.
            tz = req.tz if req.tz and TZ_RE.match(req.tz) else DEFAULT_TZ
            day = req.local_date if req.local_date and _date_ok(req.local_date, now) else _ist_date(now)
            if not (req.local_date and _date_ok(req.local_date, now)):
                tz = DEFAULT_TZ
            _event(c, rid, "sent", now, {"date": day, "tz": tz})
            return _shape(c, _touch(c, r, now, status="sent", sent_at=now, sent_date=day, sent_tz=tz))
        if a == "followup_done":
            if req.step is None:
                raise HTTPException(status_code=422, detail="Say which follow-up (3 or 7).")
            if not r["sent_at"]:
                raise HTTPException(status_code=409, detail="Mark the message as sent first.")
            if c.execute("SELECT 1 FROM referral_followups WHERE referral_id = ? AND step = ?", (rid, req.step)).fetchone():
                return _shape(c, r)
            c.execute("INSERT INTO referral_followups (referral_id, step, done_at) VALUES (?,?,?)", (rid, req.step, now))
            _event(c, rid, "followup_done", now, {"step": req.step})
            return _shape(c, _touch(c, r, now, status=r["status"] if r["status"] in SETTLED else "followup_done"))
        if a == "reply":
            if r["status"] == "replied":
                return _shape(c, r)
            _event(c, rid, "replied", now)
            return _shape(c, _touch(c, r, now, status="replied"))
        if a == "outcome":
            if req.status not in ("offered", "declined", "no_response", "applied", "closed"):
                raise HTTPException(status_code=422, detail="Unknown outcome.")
            if r["status"] == req.status:
                return _shape(c, r)
            _event(c, rid, req.status, now)
            cols: dict = {"status": req.status}
            if req.status == "applied" and r["job_status"] == "Saved":
                cols["job_status"] = "Applied"
                _event(c, rid, "job_status", now, {"from": "Saved", "to": "Applied"})
            return _shape(c, _touch(c, r, now, **cols))
        if a == "set_status":
            if req.status is None:
                raise HTTPException(status_code=422, detail="Choose a status.")
            if r["status"] == req.status:
                return _shape(c, r)
            cols = {"status": req.status}
            if req.status in ("sent", "followup_done") and not r["sent_at"]:
                cols.update(sent_at=now, sent_date=_ist_date(now), sent_tz=DEFAULT_TZ)
            _event(c, rid, "status", now, {"from": r["status"], "to": req.status})
            return _shape(c, _touch(c, r, now, **cols))
        # correct_sent: the user says they actually sent it on another (earlier) day. Kept as its own event.
        if not r["sent_at"] or not req.sent_on:
            raise HTTPException(status_code=422, detail="Choose the date you sent it.")
        y, m, d = map(int, req.sent_on.split("-"))
        try:
            new = datetime(y, m, d, 12, tzinfo=timezone.utc).timestamp()
        except ValueError:
            raise HTTPException(status_code=422, detail="That date is not valid.")
        if not (EARLIEST <= new <= now + 86400):
            raise HTTPException(status_code=422, detail="The sent date must be in the past.")
        if req.sent_on < time.strftime("%Y-%m-%d", time.gmtime(r["generated_at"] - 86400)):
            raise HTTPException(status_code=422, detail="The sent date can't be before the message was written.")
        old = r["sent_date"] or _ist_date(r["sent_at"])
        if old == req.sent_on:
            return _shape(c, r)
        _event(c, rid, "sent_corrected", now, {"from": old, "to": req.sent_on})
        return _shape(c, _touch(c, r, now, sent_at=new, sent_date=req.sent_on, sent_tz=r["sent_tz"] or DEFAULT_TZ))


class SaveMessageIn(MessageIn):
    version: int | None = None


@router.put("/{rid}/message")
def save_message(rid: int, req: SaveMessageIn, request: Request):
    user = _user(request)
    now = time.time()
    with db.tx() as c:
        r = _own(c, user["id"], rid)
        _check_version(r, req.version)
        _save_message(c, r, r["channel"], req, now)
        return _shape(c, _touch(c, r, now))


@router.delete("/{rid}/message")
def delete_message(rid: int, request: Request):
    user = _user(request)
    now = time.time()
    with db.tx() as c:
        r = _own(c, user["id"], rid)
        if c.execute("DELETE FROM referral_messages WHERE referral_id = ?", (rid,)).rowcount:
            _event(c, rid, "message_deleted", now)
            r = _touch(c, r, now)
        return _shape(c, r)


@router.delete("/{rid}")
def delete(rid: int, request: Request):
    """The user deletes the job: the record, its follow-ups, saved message and history are removed (cascade).
    The import marker stays (pointing at nothing) so a later import of the same browser record is skipped."""
    user = _user(request)
    with db.tx() as c:
        _own(c, user["id"], rid)
        c.execute("DELETE FROM referrals WHERE id = ? AND user_id = ?", (rid, user["id"]))
    return {"ok": True}


# ---------------------------------------------------------------------------------------------------------- #
# Import from this browser's old local tracker (one-time, idempotent, per-record results)
# ---------------------------------------------------------------------------------------------------------- #

class LegacyEvent(_In):
    at: str = Field(max_length=40)
    type: str = Field(max_length=40)
    text: str = Field(default="", max_length=400)      # read for nothing but the type; never stored


class LegacyRecord(_In):
    model_config = ConfigDict(extra="ignore")          # old builds stored more fields; ignore, don't fail
    client_key: str = Field(min_length=1, max_length=100)
    company: str = Field(default="", max_length=500)
    title: str = Field(default="", max_length=500)
    job_url: str = Field(default="", max_length=2000)
    job_status: str = Field(default="Saved", max_length=40)
    job_date: str = Field(default="", max_length=40)
    notes: str = Field(default="", max_length=5000)
    channel: str = Field(default="email", max_length=20)
    contact_role: str = Field(default="", max_length=200)
    status: str = Field(default="prepared", max_length=40)
    generated_at: str | None = Field(default=None, max_length=40)
    sent_at: str | None = Field(default=None, max_length=40)
    followup3_at: str | None = Field(default=None, max_length=40)
    followup7_at: str | None = Field(default=None, max_length=40)
    history: list[LegacyEvent] = Field(default_factory=list, max_length=300)


class ImportIn(_In):
    records: list[LegacyRecord] = Field(min_length=1, max_length=IMPORT_BATCH)


EVENT_TYPES = {"generated", "regenerated", "copied", "added", "sent", "followup_done", "replied", "offered",
               "declined", "no_response", "applied", "closed", "status", "contact", "job_status"}


def _strict_time(iso: str | None, now: float) -> float | None:
    if not iso:
        return None
    t = _client_time(iso, now, -1)
    return None if t < 0 else t


@router.post("/import")
def import_local(req: ImportIn, request: Request):
    """Each record is its own transaction, so a failure part-way keeps everything already imported and a retry
    skips it (the (user, client_key) marker). Results: imported / already_imported / conflict / invalid."""
    user = _user(request)
    results = []
    for rec in req.records:
        now = time.time()
        key = rec.client_key.strip()
        problem = None
        company, title = _clean(rec.company, 120), _clean(rec.title, 120)
        if not company:
            problem = "No company name."
        elif rec.status not in STATUSES:
            problem = f"Unknown status “{rec.status[:30]}”."
        elif rec.channel not in ("email", "linkedin"):
            problem = "Unknown channel."
        gen = _strict_time(rec.generated_at, now)
        sent = _strict_time(rec.sent_at, now)
        if not problem and rec.generated_at and gen is None:
            problem = "The generated date is not valid."
        if not problem and rec.sent_at and sent is None:
            problem = "The sent date is not valid."
        if not problem and rec.status in ("sent", "followup_done") and sent is None:
            problem = "Marked as sent but has no valid sent date."
        if problem:
            results.append({"client_key": key, "result": "invalid", "reason": problem})
            continue
        try:
            with db.tx() as c:
                done = c.execute("SELECT referral_id FROM referral_imports WHERE user_id = ? AND client_key = ?",
                                 (user["id"], key)).fetchone()
                if done:
                    results.append({"client_key": key, "result": "already_imported", "id": done["referral_id"]})
                    continue
                clash = c.execute("SELECT id FROM referrals WHERE user_id = ? AND company_key = ? AND title_key = ?",
                                  (user["id"], _key(company), _key(title))).fetchone()
                if clash:
                    results.append({"client_key": key, "result": "conflict", "id": clash["id"],
                                    "reason": "Your account already tracks this company and role."})
                    continue
                if c.execute("SELECT COUNT(*) FROM referrals WHERE user_id = ?", (user["id"],)).fetchone()[0] >= MAX_RECORDS:
                    results.append({"client_key": key, "result": "invalid", "reason": "Your tracker is full."})
                    continue
                job_status = rec.job_status if rec.job_status in JOB_STATUSES else "Saved"
                job_date = rec.job_date if re.match(r"^\d{4}-\d{2}-\d{2}$", rec.job_date or "") else \
                    time.strftime("%Y-%m-%d", time.gmtime(gen or now))
                history = sorted(((_strict_time(e.at, now), e.type) for e in rec.history if e.type in EVENT_TYPES),
                                 key=lambda x: x[0] or 0)
                last = max([t for t, _ in history if t] + [gen or 0, sent or 0, now if not history else 0])
                cur = c.execute(
                    "INSERT INTO referrals (user_id, client_key, company, company_key, title, title_key, job_url, job_status, "
                    "job_date, notes, channel, contact_role, status, generated_at, sent_at, origin, created_at, updated_at, "
                    "last_activity_at, retention_from, sent_date, sent_tz) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'import',?,?,?,?,?,?)",
                    (user["id"], key, company, _key(company), title, _key(title), _url(rec.job_url), job_status, job_date,
                     _clean(rec.notes, 2000), rec.channel, _clean(rec.contact_role, 80), rec.status, gen or now, sent,
                     now, now, last,
                     min(gen or now, now),                       # retention counts from the ORIGINAL creation
                     _ist_date(sent) if sent else None, DEFAULT_TZ if sent else None))
                rid = cur.lastrowid
                for step, iso in ((3, rec.followup3_at), (7, rec.followup7_at)):
                    t = _strict_time(iso, now)
                    if t and sent:
                        c.execute("INSERT OR IGNORE INTO referral_followups (referral_id, step, done_at) VALUES (?,?,?)",
                                  (rid, step, t))
                for t, typ in history:
                    if t:
                        _event(c, rid, typ, t, source="import")
                _event(c, rid, "imported", now, {"events": len(history)})
                c.execute("INSERT INTO referral_imports (user_id, client_key, referral_id, imported_at) VALUES (?,?,?,?)",
                          (user["id"], key, rid, now))
                results.append({"client_key": key, "result": "imported", "id": rid})
        except HTTPException:
            raise
        except Exception as e:                                   # one bad record never stops the rest
            results.append({"client_key": key, "result": "error", "reason": type(e).__name__})
    return {"results": results}


# ---------------------------------------------------------------------------------------------------------- #
# Account deletion (called from account.delete_account inside its transaction)
# ---------------------------------------------------------------------------------------------------------- #

def delete_for_user(c, user_id: int) -> int:
    n = c.execute("DELETE FROM referrals WHERE user_id = ?", (user_id,)).rowcount
    c.execute("DELETE FROM referral_imports WHERE user_id = ?", (user_id,))
    return n
