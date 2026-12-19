"""Phase 3.5: server-side referral tracking. Ownership, idempotent actions, optimistic concurrency, import of the
old browser-only tracker, account deletion, privacy-safe logs, backup + restore. No AI and no network."""
import json
import logging
import sqlite3
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.saas import backup, db
from tests.saas_helpers import client_for, new_user, reset_settings


@pytest.fixture(autouse=True)
def fresh():
    reset_settings()
    yield
    reset_settings()


def make(c, company="Acme", title="SDE I", **kw):
    body = {"company": company, "title": title, "channel": "email", **kw}
    r = c.post("/me/referrals", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def act(c, rid, **kw):
    return c.post(f"/me/referrals/{rid}/actions", json=kw)


# ---- authentication and ownership ------------------------------------------------------------------------

def test_guests_cannot_read_or_write():
    g = TestClient(app)
    assert g.get("/me/referrals").status_code == 401
    assert g.post("/me/referrals", json={"company": "Acme", "channel": "email"}).status_code == 401
    assert g.get("/me/referrals/1").status_code == 401
    assert g.post("/me/referrals/import", json={"records": [{"client_key": "x", "company": "A"}]}).status_code == 401


def test_one_account_cannot_touch_another_accounts_records():
    a, b = client_for(new_user()), client_for(new_user())
    rec = make(a)
    rid = rec["id"]
    missing = 10_000_000
    for path in (f"/me/referrals/{rid}", f"/me/referrals/{rid}/events"):
        ra, rm = b.get(path), b.get(path.replace(str(rid), str(missing)))
        assert ra.status_code == rm.status_code == 404 and ra.json() == rm.json()      # no existence leak
    assert b.patch(f"/me/referrals/{rid}", json={"version": 1, "notes": "x"}).status_code == 404
    assert act(b, rid, action="sent").status_code == 404
    assert b.put(f"/me/referrals/{rid}/message", json={"body": "hi"}).status_code == 404
    assert b.delete(f"/me/referrals/{rid}/message").status_code == 404
    assert b.delete(f"/me/referrals/{rid}").status_code == 404
    assert b.get("/me/referrals").json()["total"] == 0
    a_view = a.get(f"/me/referrals/{rid}").json()
    assert a_view["status"] == "prepared" and a_view["notes"] == "" and a_view["version"] == rec["version"]


def test_a_user_id_in_the_body_is_refused_not_trusted():
    a, b = client_for(new_user()), client_for(new_user())
    victim = new_user()
    r = a.post("/me/referrals", json={"company": "Acme", "channel": "email", "user_id": victim["id"]})
    assert r.status_code == 422                                     # extra fields are rejected
    r = a.post("/me/referrals/import", json={"records": [{"client_key": "k1", "company": "Acme", "user_id": victim["id"]}]})
    assert r.status_code == 200                                     # old builds' extra fields are ignored...
    rid = r.json()["results"][0]["id"]
    assert db.scalar("SELECT user_id FROM referrals WHERE id = ?", (rid,)) != victim["id"]   # ...never used
    assert b.get(f"/me/referrals/{rid}").status_code == 404


# ---- creating, duplicates, actions --------------------------------------------------------------------------

def test_create_never_marks_sent_and_repeat_attaches_to_the_same_job():
    c = client_for(new_user())
    first = make(c, events=[{"type": "generated"}, {"type": "copied"}])
    assert first["status"] == "prepared" and first["sent_at"] is None and first["existing"] is False
    again = make(c, company=" acme ", title="sde  i", events=[{"type": "regenerated"}])
    assert again["id"] == first["id"] and again["existing"] is True
    assert c.get("/me/referrals").json()["total"] == 1
    types = [e["type"] for e in again["events"]]
    assert types == ["generated", "copied", "created", "regenerated", "attached"]
    assert again["status"] == "prepared"


def test_client_event_times_cannot_be_in_the_future():
    c = client_for(new_user())
    rec = make(c, events=[{"type": "generated", "at": "2099-01-01T00:00:00Z"}, {"type": "copied", "at": "garbage"}])
    for e in rec["events"]:
        assert e["at"] < "2099"


def test_full_outreach_flow_with_idempotent_steps():
    c = client_for(new_user())
    rid = make(c)["id"]
    assert act(c, rid, action="followup_done", step=3).status_code == 409      # not sent yet
    s1 = act(c, rid, action="sent").json()
    s2 = act(c, rid, action="sent").json()
    assert s1["status"] == "sent" and s1["sent_at"] == s2["sent_at"] and s1["version"] == s2["version"]
    f1 = act(c, rid, action="followup_done", step=3).json()
    f2 = act(c, rid, action="followup_done", step=3).json()
    assert f1["status"] == "followup_done" and f1["followups"]["3"] and f1["version"] == f2["version"]
    act(c, rid, action="followup_done", step=7)
    act(c, rid, action="reply")
    act(c, rid, action="outcome", status="offered")
    done = act(c, rid, action="outcome", status="applied").json()
    assert done["status"] == "applied" and done["job_status"] == "Applied"
    types = [e["type"] for e in done["events"]]
    assert types.count("sent") == 1 and types.count("followup_done") == 2
    assert types[-4:] == ["replied", "offered", "applied", "job_status"]
    ats = [e["at"] for e in done["events"]]
    assert ats == sorted(ats)                                                  # chronological
    assert db.scalar("SELECT COUNT(*) FROM referral_followups WHERE referral_id = ?", (rid,)) == 2


def test_parallel_duplicate_clicks_record_one_event():
    c = client_for(new_user())
    rid = make(c)["id"]
    act(c, rid, action="sent")
    codes = []

    def hit():
        codes.append(act(c, rid, action="followup_done", step=3).status_code)
    ts = [threading.Thread(target=hit) for _ in range(6)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert codes == [200] * 6
    assert db.scalar("SELECT COUNT(*) FROM referral_events WHERE referral_id = ? AND type = 'followup_done'", (rid,)) == 1


def test_stale_version_is_refused_with_409():
    c = client_for(new_user())
    rec = make(c)
    ok = c.patch(f"/me/referrals/{rec['id']}", json={"version": rec["version"], "notes": "from tab A"})
    assert ok.status_code == 200
    stale = c.patch(f"/me/referrals/{rec['id']}", json={"version": rec["version"], "notes": "from tab B"})
    assert stale.status_code == 409
    assert c.get(f"/me/referrals/{rec['id']}").json()["notes"] == "from tab A"
    assert act(c, rec["id"], action="set_status", status="closed", version=rec["version"]).status_code == 409


def test_concurrent_patches_one_wins_one_conflicts():
    c = client_for(new_user())
    rec = make(c)
    codes = []

    def hit(n):
        codes.append(c.patch(f"/me/referrals/{rec['id']}", json={"version": rec["version"], "notes": f"n{n}"}).status_code)
    ts = [threading.Thread(target=hit, args=(i,)) for i in range(5)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert sorted(codes) == [200, 409, 409, 409, 409]


def test_board_status_change_and_sent_correction_are_recorded():
    c = client_for(new_user())
    rec = make(c)
    p = c.patch(f"/me/referrals/{rec['id']}", json={"version": rec["version"], "job_status": "Interview"}).json()
    assert p["job_status"] == "Interview" and p["events"][-1]["meta"] == {"from": "Saved", "to": "Interview"}
    s = act(c, rec["id"], action="sent").json()
    y = time.strftime("%Y-%m-%d", time.gmtime(time.time() - 86400))   # Phase 3.6: can't predate the message
    corr = act(c, rec["id"], action="correct_sent", sent_on=y, version=s["version"]).json()
    assert corr["sent_at"].startswith(y) and corr["events"][-1]["type"] == "sent_corrected"
    assert corr["events"][-1]["meta"] == {"from": s["sent_date"], "to": y}   # Phase 3.6: calendar dates
    assert corr["sent_date"] == y
    assert act(c, rec["id"], action="correct_sent", sent_on="2099-01-01", version=corr["version"]).status_code == 422


def test_saved_message_is_optional_and_editable():
    c = client_for(new_user())
    rec = make(c)
    assert rec["message"] is None                                              # nothing stored unless asked
    rec2 = make(c, company="Beta", message={"subject": "Hi", "body": "Hello there"})
    assert rec2["message"]["body"] == "Hello there"
    e = c.put(f"/me/referrals/{rec2['id']}/message", json={"body": "Edited", "version": rec2["version"]}).json()
    assert e["message"]["body"] == "Edited" and e["message"]["edited_at"]
    d = c.delete(f"/me/referrals/{rec2['id']}/message").json()
    assert d["message"] is None and d["events"][-1]["type"] == "message_deleted"


def test_validation():
    c = client_for(new_user())
    assert c.post("/me/referrals", json={"company": "", "channel": "email"}).status_code == 422
    assert c.post("/me/referrals", json={"company": "A" * 121, "channel": "email"}).status_code == 422
    assert c.post("/me/referrals", json={"company": "A", "channel": "sms"}).status_code == 422
    assert c.post("/me/referrals", json={"company": "\x00\x01 ", "channel": "email"}).status_code == 422
    rec = make(c, job_url="javascript:alert(1)")
    assert rec["job_url"] == ""
    assert act(c, rec["id"], action="outcome", status="sent").status_code == 422
    assert c.get("/me/referrals?limit=500").status_code == 422


def test_pagination_of_list_and_events():
    c = client_for(new_user())
    for i in range(5):
        make(c, company=f"Co{i}")
    page = c.get("/me/referrals?limit=2&offset=2").json()
    assert page["total"] == 5 and len(page["items"]) == 2
    rid = page["items"][0]["id"]
    for _ in range(4):
        act(c, rid, action="copied")
    ev = c.get(f"/me/referrals/{rid}/events?limit=2").json()
    assert len(ev["items"]) == 2 and ev["next_before_id"]
    older = c.get(f"/me/referrals/{rid}/events?limit=10&before_id={ev['next_before_id']}").json()
    assert len(older["items"]) == 3 and older["next_before_id"] is None


def test_delete_removes_the_record_and_its_history():
    c = client_for(new_user())
    rid = make(c, message={"body": "x"})["id"]
    act(c, rid, action="sent")
    assert c.delete(f"/me/referrals/{rid}").status_code == 200
    assert c.get(f"/me/referrals/{rid}").status_code == 404
    for t in ("referral_events", "referral_followups", "referral_messages"):
        assert db.scalar(f"SELECT COUNT(*) FROM {t} WHERE referral_id = ?", (rid,)) == 0


# ---- import of the old browser-only tracker ---------------------------------------------------------------

LEGACY = {"client_key": "local-1", "company": "Acme", "title": "SDE I", "job_status": "Saved", "job_date": "2026-12-10",
          "channel": "linkedin", "contact_role": "Engineering Manager", "status": "followup_done",
          "generated_at": "2026-12-10T05:00:00Z", "sent_at": "2026-12-11T05:00:00Z", "followup3_at": "2026-12-14T05:00:00Z",
          "notes": "met at meetup", "history": [{"at": "2026-12-10T05:00:00Z", "type": "generated", "text": "Message written"},
                                                {"at": "2026-12-11T05:00:00Z", "type": "sent", "text": "You marked..."},
                                                {"at": "2026-12-12T05:00:00Z", "type": "followup_due", "text": "due"}],
          "someOldField": True}


def test_import_preserves_data_and_is_idempotent():
    c = client_for(new_user())
    r1 = c.post("/me/referrals/import", json={"records": [LEGACY]}).json()["results"]
    assert r1[0]["result"] == "imported"
    rec = c.get(f"/me/referrals/{r1[0]['id']}").json()
    assert rec["status"] == "followup_done" and rec["sent_at"].startswith("2026-12-11") and rec["followups"]["3"]
    assert rec["origin"] == "import" and rec["notes"] == "met at meetup" and rec["channel"] == "linkedin"
    assert [e["type"] for e in rec["events"]] == ["generated", "sent", "imported"]   # derived "due" not stored
    assert all("text" not in e and "You marked" not in json.dumps(e) for e in rec["events"])
    r2 = c.post("/me/referrals/import", json={"records": [LEGACY]}).json()["results"]
    assert r2[0] == {"client_key": "local-1", "result": "already_imported", "id": r1[0]["id"]}
    assert c.get("/me/referrals").json()["total"] == 1


def test_partial_import_retry_and_malformed_records():
    c = client_for(new_user())
    bad = [dict(LEGACY, client_key="b1", company=""), dict(LEGACY, client_key="b2", status="weird"),
           dict(LEGACY, client_key="b3", company="Gamma", sent_at="not a date"),
           dict(LEGACY, client_key="b4", company="Delta", sent_at=None)]
    good = dict(LEGACY, client_key="g1", company="Beta")
    res = c.post("/me/referrals/import", json={"records": [good, *bad]}).json()["results"]
    assert [r["result"] for r in res] == ["imported", "invalid", "invalid", "invalid", "invalid"]
    assert all(r.get("reason") for r in res[1:])
    retry = c.post("/me/referrals/import", json={"records": [good, dict(bad[0], company="Fixed")]}).json()["results"]
    assert [r["result"] for r in retry] == ["already_imported", "imported"]
    assert c.get("/me/referrals").json()["total"] == 2
    assert c.post("/me/referrals/import", json={"records": "nope"}).status_code == 422
    assert c.post("/me/referrals/import", json={"records": []}).status_code == 422


def test_import_conflict_with_a_record_already_in_the_account():
    c = client_for(new_user())
    existing = make(c, company="Acme", title="SDE I")
    res = c.post("/me/referrals/import", json={"records": [LEGACY]}).json()["results"][0]
    assert res["result"] == "conflict" and res["id"] == existing["id"]
    assert c.get("/me/referrals").json()["total"] == 1                           # nothing merged or overwritten
    assert c.get(f"/me/referrals/{existing['id']}").json()["status"] == "prepared"


def test_import_is_per_account():
    a, b = client_for(new_user()), client_for(new_user())
    ra = a.post("/me/referrals/import", json={"records": [LEGACY]}).json()["results"][0]
    rb = b.post("/me/referrals/import", json={"records": [LEGACY]}).json()["results"][0]
    assert ra["result"] == rb["result"] == "imported" and ra["id"] != rb["id"]
    assert b.get(f"/me/referrals/{ra['id']}").status_code == 404


def test_a_deleted_import_is_not_brought_back_by_a_retry():
    c = client_for(new_user())
    rid = c.post("/me/referrals/import", json={"records": [LEGACY]}).json()["results"][0]["id"]
    c.delete(f"/me/referrals/{rid}")
    again = c.post("/me/referrals/import", json={"records": [LEGACY]}).json()["results"][0]
    assert again["result"] == "already_imported" and again["id"] is None
    assert c.get("/me/referrals").json()["total"] == 0


# ---- account deletion, logs, backup ------------------------------------------------------------------------

def test_account_deletion_removes_referral_tracking():
    u = new_user()
    c = client_for(u)
    rid = make(c, message={"body": "private draft"})["id"]
    c.post("/me/referrals/import", json={"records": [LEGACY]})
    other = client_for(new_user())
    keep = make(other)["id"]
    assert c.post("/me/delete", json={"confirm": "DELETE MY ACCOUNT"}).status_code == 200
    assert db.scalar("SELECT COUNT(*) FROM referrals WHERE user_id = ?", (u["id"],)) == 0
    assert db.scalar("SELECT COUNT(*) FROM referral_messages WHERE referral_id = ?", (rid,)) == 0
    assert db.scalar("SELECT COUNT(*) FROM referral_imports WHERE user_id = ?", (u["id"],)) == 0
    assert other.get(f"/me/referrals/{keep}").status_code == 200


def test_private_text_never_reaches_the_logs(caplog):
    caplog.set_level(logging.DEBUG)
    c = client_for(new_user())
    rec = make(c, company="SecretCo", message={"subject": "PRIVATE-SUBJ", "body": "PRIVATE-BODY-123"})
    c.patch(f"/me/referrals/{rec['id']}", json={"version": rec["version"], "notes": "PRIVATE-NOTE"})
    c.post("/me/referrals/import", json={"records": [dict(LEGACY, notes="PRIVATE-NOTE-2")]})
    for s in ("PRIVATE-SUBJ", "PRIVATE-BODY-123", "PRIVATE-NOTE", "SecretCo"):
        assert s not in caplog.text
    assert "PRIVATE" not in "".join(r["meta"] for r in db.all_("SELECT meta FROM referral_events"))


def test_backup_and_restore_keep_referral_records(tmp_path: Path):
    c = client_for(new_user())
    rec = make(c, message={"body": "kept"})
    act(c, rec["id"], action="sent")
    snap = backup.create(tmp_path / "bk", keep=3)
    info = backup.verify(snap)
    assert not info.get("problems"), info
    restored = backup.restore(snap, tmp_path / "restored.db")
    r = sqlite3.connect(restored)
    assert r.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert r.execute("PRAGMA foreign_key_check").fetchall() == []
    assert r.execute("PRAGMA user_version").fetchone()[0] == len(db.MIGRATIONS)
    row = r.execute("SELECT status, sent_at FROM referrals WHERE id = ?", (rec["id"],)).fetchone()
    assert row[0] == "sent" and row[1]
    assert r.execute("SELECT body FROM referral_messages WHERE referral_id = ?", (rec["id"],)).fetchone()[0] == "kept"
    r.close()
