"""Phase 3.6: one-year referral retention, account deletion, the sender's-calendar follow-up policy, job edits,
history paging. Synthetic data only; the retention job is called directly (its timer is off in tests)."""
import json
import sqlite3
import time
from pathlib import Path

import pytest

from app.saas import backup, db, retention
from tests.saas_helpers import client_for, new_user, reset_settings

DAY = 86400


@pytest.fixture(autouse=True)
def fresh():
    reset_settings()
    with db.tx() as c:                       # start each test from an empty tracker (other tests leave records)
        c.execute("DELETE FROM referrals")
        c.execute("DELETE FROM referral_imports")
        c.execute("DELETE FROM job_runs")
    yield
    reset_settings()


def make(c, company="Acme", title="SDE I", **kw):
    r = c.post("/me/referrals", json={"company": company, "title": title, "channel": "email", **kw})
    assert r.status_code == 200, r.text
    return r.json()


def act(c, rid, **kw):
    return c.post(f"/me/referrals/{rid}/actions", json=kw)


def age(rid, days, extra=0.0):
    """Make a record look `days` old. Only a test can do this: the app's trigger forbids it, so drop/re-add it."""
    with db.tx() as c:
        c.execute("DROP TRIGGER referrals_retention_immutable")
        c.execute("UPDATE referrals SET retention_from = ?, created_at = ? WHERE id = ?",
                  (time.time() - days * DAY - extra, time.time() - days * DAY - extra, rid))
        c.execute("CREATE TRIGGER referrals_retention_immutable BEFORE UPDATE OF retention_from, created_at ON referrals "
                  "WHEN NEW.retention_from IS NOT OLD.retention_from OR NEW.created_at IS NOT OLD.created_at "
                  "BEGIN SELECT RAISE(ABORT, 'referral retention basis is immutable'); END")


def exists(rid):
    return db.scalar("SELECT COUNT(*) FROM referrals WHERE id = ?", (rid,)) == 1


def children(rid):
    return sum(db.scalar(f"SELECT COUNT(*) FROM {t} WHERE referral_id = ?", (rid,))
               for t in ("referral_events", "referral_followups", "referral_messages"))


# ---- retention ---------------------------------------------------------------------------------------------

def test_retention_basis_cannot_be_changed_by_the_app():
    c = client_for(new_user())
    rid = make(c)["id"]
    with pytest.raises(sqlite3.IntegrityError):
        with db.tx() as t:
            # A value guaranteed to differ from the stored basis: time.time() can repeat within one clock
            # tick, and then the trigger (correctly) sees no change and the test would flake.
            t.execute("UPDATE referrals SET retention_from = retention_from + 86400 WHERE id = ?", (rid,))
    with pytest.raises(sqlite3.IntegrityError):
        with db.tx() as t:
            t.execute("INSERT INTO referrals (user_id, company, company_key, job_date, channel, status, generated_at, "
                      "created_at, updated_at, last_activity_at) SELECT user_id, 'X', 'x', job_date, channel, status, "
                      "generated_at, created_at, updated_at, last_activity_at FROM referrals WHERE id = ?", (rid,))


def test_edits_and_steps_do_not_restart_the_clock():
    c = client_for(new_user())
    rec = make(c, message={"body": "draft"})
    before = db.one("SELECT retention_from, created_at FROM referrals WHERE id = ?", (rec["id"],))
    time.sleep(0.01)
    v = c.patch(f"/me/referrals/{rec['id']}", json={"version": rec["version"], "notes": "n", "company": "Acme2"}).json()
    c.put(f"/me/referrals/{rec['id']}/message", json={"body": "edited", "version": v["version"]})
    act(c, rec["id"], action="sent")
    act(c, rec["id"], action="followup_done", step=3)
    act(c, rec["id"], action="reply")
    after = c.get(f"/me/referrals/{rec['id']}").json()
    act(c, rec["id"], action="set_status", status="closed", version=after["version"])
    now = db.one("SELECT retention_from, created_at FROM referrals WHERE id = ?", (rec["id"],))
    assert now == before
    assert after["delete_after"] == c.get(f"/me/referrals/{rec['id']}").json()["delete_after"]


def test_sweep_deletes_only_expired_records_and_everything_attached():
    a, b = client_for(new_user()), client_for(new_user())
    young = make(a, company="Young")["id"]
    boundary = make(a, company="Boundary")["id"]
    old = make(a, company="Old", message={"body": "secret"})["id"]
    edited = make(a, company="EditedLate")["id"]
    other_old = make(b, company="OtherOld")["id"]
    other_young = make(b, company="OtherYoung")["id"]
    act(a, old, action="sent")
    act(a, old, action="followup_done", step=3)
    act(a, old, action="followup_done", step=7)
    for _ in range(300):                                        # long history
        act(a, old, action="copied")
    age(young, 364)
    age(boundary, 365)                                          # exactly 365 days: due
    age(old, 400)
    age(edited, 365, extra=-60)                                 # 1 min short of 365 days
    age(other_old, 366)
    rec = a.get(f"/me/referrals/{edited}").json()
    a.patch(f"/me/referrals/{edited}", json={"version": rec["version"], "notes": "edited just before expiry"})
    assert children(old) > 300
    out = retention.sweep()
    assert out == {"ok": True, "deleted": 3, "error": None}
    assert not exists(boundary) and not exists(old) and not exists(other_old)
    assert exists(young) and exists(edited) and exists(other_young)
    assert children(old) == 0 and children(boundary) == 0 and children(other_old) == 0
    assert a.get(f"/me/referrals/{old}").status_code == 404
    # runs twice: nothing more to do
    assert retention.sweep() == {"ok": True, "deleted": 0, "error": None}
    # an hour later the edited record still isn't due (365 days counts from creation, not the edit)... after 2 min it is
    assert retention.sweep(now=time.time() + 120)["deleted"] == 1 and not exists(edited)


def test_interrupted_cleanup_keeps_what_it_did_and_a_rerun_finishes():
    c = client_for(new_user())
    ids = [make(c, company=f"Co{i}")["id"] for i in range(5)]
    for rid in ids:
        age(rid, 400)
    out = retention.sweep(batch=2, fail_after=1)
    assert out["ok"] is False and out["deleted"] == 2 and out["error"] == "test_interrupt"
    assert sum(exists(r) for r in ids) == 3
    run = db.one("SELECT ok, deleted, error FROM job_runs ORDER BY id DESC LIMIT 1")
    assert run == {"ok": 0, "deleted": 2, "error": "test_interrupt"}
    assert retention.sweep(batch=2) == {"ok": True, "deleted": 3, "error": None}
    assert sum(exists(r) for r in ids) == 0
    h = retention.health()
    assert h["failures_30d"] == 1 and h["deleted_30d"] == 5 and h["last_success_deleted"] == 3


def test_cleanup_fails_closed_when_the_clock_is_behind_the_data():
    c = client_for(new_user())
    rid = make(c)["id"]
    make(c, company="Fresh")                                    # created "now" by the real clock
    age(rid, 400)
    out = retention.sweep(now=time.time() - 10 * DAY)
    assert out == {"ok": False, "deleted": 0, "error": "clock_behind_data"}
    assert exists(rid)


def test_imported_records_keep_their_original_age():
    c = client_for(new_user())
    gen = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 200 * DAY))
    res = c.post("/me/referrals/import", json={"records": [{"client_key": "k", "company": "Acme", "generated_at": gen}]}).json()
    rid = res["results"][0]["id"]
    rf = db.scalar("SELECT retention_from FROM referrals WHERE id = ?", (rid,))
    assert abs(rf - (time.time() - 200 * DAY)) < 5
    assert retention.sweep(now=time.time() + 166 * DAY)["deleted"] == 1
    again = c.post("/me/referrals/import", json={"records": [{"client_key": "k", "company": "Acme", "generated_at": gen}]}).json()
    assert again["results"][0]["result"] == "already_imported"   # an old browser copy can't bring it back


def test_retention_logs_counts_only(caplog):
    import logging
    caplog.set_level(logging.DEBUG)
    c = client_for(new_user())
    rid = make(c, company="VerySecretCompany", message={"body": "PRIVATE-BODY"})["id"]
    age(rid, 400)
    retention.sweep()
    assert "VerySecretCompany" not in caplog.text and "PRIVATE-BODY" not in caplog.text
    assert "deleted 1 expired records" in caplog.text


def test_admin_sees_aggregate_retention_health_only(monkeypatch):
    owner = new_user()
    monkeypatch.setenv("OWNER_GOOGLE_SUB", owner["google_sub"])
    c = client_for(new_user())
    make(c, company="HiddenCo", message={"body": "HIDDEN-BODY"})
    retention.sweep()
    a = client_for(owner, admin=True)
    body = a.get("/admin/ops").json()
    r = body["referrals"]
    assert r["retention"]["referral_records"] == 1 and r["retention"]["last_success_at"] and r["tracked_accounts"] == 1
    text = json.dumps(body)
    assert "HiddenCo" not in text and "HIDDEN-BODY" not in text
    assert client_for(c and new_user()).get("/admin/ops").status_code in (401, 403)


# ---- account deletion -------------------------------------------------------------------------------------

def test_account_deletion_leaves_no_referral_rows_or_orphans():
    u = new_user()
    c = client_for(u)
    rid = make(c, message={"body": "x"})["id"]
    act(c, rid, action="sent")
    act(c, rid, action="followup_done", step=3)
    c.post("/me/referrals/import", json={"records": [{"client_key": "k2", "company": "Beta"}]})
    keep = make(client_for(new_user()), company="Other")["id"]
    assert c.post("/me/delete", json={"confirm": "DELETE MY ACCOUNT"}).status_code == 200
    assert db.scalar("SELECT COUNT(*) FROM referrals WHERE user_id = ?", (u["id"],)) == 0
    assert db.scalar("SELECT COUNT(*) FROM referral_imports WHERE user_id = ?", (u["id"],)) == 0
    assert children(rid) == 0 and exists(keep)
    for t in ("referral_events", "referral_followups", "referral_messages"):
        assert db.scalar(f"SELECT COUNT(*) FROM {t} WHERE referral_id NOT IN (SELECT id FROM referrals)") == 0
    assert db.all_("PRAGMA foreign_key_check") == []


def test_account_deletion_rolls_back_as_one_unit(monkeypatch):
    from app.saas import account, tracking
    u = new_user()
    c = client_for(u)
    make(c)

    def boom(*a, **k):
        raise RuntimeError("simulated")
    monkeypatch.setattr(account.audit, "record", boom)         # fails after the referral delete, same transaction
    with pytest.raises(RuntimeError):
        c.post("/me/delete", json={"confirm": "DELETE MY ACCOUNT"})
    assert db.scalar("SELECT COUNT(*) FROM referrals WHERE user_id = ?", (u["id"],)) == 1
    assert db.scalar("SELECT status FROM users WHERE id = ?", (u["id"],)) == "active"
    assert tracking is not None


# ---- sender's-calendar follow-ups ---------------------------------------------------------------------------

def _utc_date(off_days=0):
    return time.strftime("%Y-%m-%d", time.gmtime(time.time() + off_days * DAY))


def test_sent_date_and_zone_are_fixed_when_marked_sent():
    c = client_for(new_user())
    rid = make(c)["id"]
    day = _utc_date(1)                                          # e.g. Auckland is already tomorrow
    s = act(c, rid, action="sent", local_date=day, tz="Pacific/Auckland").json()
    assert s["sent_date"] == day and s["sent_tz"] == "Pacific/Auckland"
    again = act(c, rid, action="sent", local_date=_utc_date(), tz="America/New_York").json()
    assert again["sent_date"] == day and again["sent_tz"] == "Pacific/Auckland"   # a second device can't move it


def test_bad_browser_dates_and_zones_fall_back_to_ist():
    c = client_for(new_user())
    for bad in ({"local_date": "2020-01-01", "tz": "Asia/Kolkata"}, {"local_date": _utc_date(5), "tz": "Asia/Kolkata"},
                {"local_date": _utc_date(), "tz": "<script>"}, {}):
        rid = make(c, company=f"Co{len(json.dumps(bad))}")["id"]
        s = act(c, rid, action="sent", **bad).json()
        assert s["sent_tz"] == "Asia/Kolkata"
        ist = time.strftime("%Y-%m-%d", time.gmtime(time.time() + 19800))
        assert s["sent_date"] in (ist, bad.get("local_date"))
    assert act(c, rid, action="sent", tz="x" * 65).status_code == 422


def test_sent_correction_is_recorded_and_validated():
    c = client_for(new_user())
    rid = make(c)["id"]
    s = act(c, rid, action="sent", local_date=_utc_date(), tz="Asia/Kolkata").json()
    y = _utc_date(-1)
    corr = act(c, rid, action="correct_sent", sent_on=y, version=s["version"]).json()
    assert corr["sent_date"] == y and corr["sent_tz"] == "Asia/Kolkata"
    assert corr["events"][-1]["type"] == "sent_corrected" and corr["events"][-1]["meta"] == {"from": s["sent_date"], "to": y}
    assert [e["type"] for e in corr["events"]].count("sent") == 1                  # the original event is kept
    assert act(c, rid, action="correct_sent", sent_on="2025-01-01", version=corr["version"]).status_code == 422
    same = act(c, rid, action="correct_sent", sent_on=y, version=corr["version"]).json()
    assert same["version"] == corr["version"]


# ---- job edits, saved messages, history paging ------------------------------------------------------------

def test_job_edits_are_recorded_without_values():
    c = client_for(new_user())
    rec = make(c)
    e = c.patch(f"/me/referrals/{rec['id']}", json={"version": rec["version"], "company": "Acme Corp", "title": "SDE II",
                                                   "job_url": "https://acme.example/jobs/1"}).json()
    assert (e["company"], e["title"], e["job_url"]) == ("Acme Corp", "SDE II", "https://acme.example/jobs/1")
    ev = e["events"][-1]
    assert ev["type"] == "job_edited" and sorted(ev["meta"]["fields"]) == ["company", "job_url", "title"]
    assert "Acme Corp" not in json.dumps(ev)
    other = make(c, company="Zeta", title="QA")
    assert c.patch(f"/me/referrals/{other['id']}", json={"version": other["version"], "company": "acme corp",
                                                       "title": "sde ii"}).status_code == 409
    assert c.patch(f"/me/referrals/{rec['id']}", json={"version": e["version"], "company": ""}).status_code == 422


def test_saved_message_edit_needs_current_version():
    c = client_for(new_user())
    rec = make(c, message={"body": "v1"})
    ok = c.put(f"/me/referrals/{rec['id']}/message", json={"body": "v2", "version": rec["version"]})
    assert ok.status_code == 200
    stale = c.put(f"/me/referrals/{rec['id']}/message", json={"body": "v3", "version": rec["version"]})
    assert stale.status_code == 409 and c.get(f"/me/referrals/{rec['id']}").json()["message"]["body"] == "v2"
    assert c.put(f"/me/referrals/{rec['id']}/message", json={"body": "", "version": ok.json()["version"]}).status_code == 422


def test_full_history_can_be_paged_past_50():
    c = client_for(new_user())
    rid = make(c)["id"]
    for _ in range(120):
        act(c, rid, action="copied")
    rec = c.get(f"/me/referrals/{rid}").json()
    assert rec["events_total"] == 121 and len(rec["events"]) == 50
    seen, before = [], rec["events"][0]["id"]
    while before:
        page = c.get(f"/me/referrals/{rid}/events?limit=40&before_id={before}").json()
        seen = page["items"] + seen
        before = page["next_before_id"] if page["next_before_id"] else None
        if not page["items"]:
            break
    allids = [e["id"] for e in seen] + [e["id"] for e in rec["events"]]
    assert len(allids) == 121 and len(set(allids)) == 121 and allids == sorted(allids)


# ---- database checks --------------------------------------------------------------------------------------

def test_schema_integrity_indexes_and_backup(tmp_path: Path):
    c = client_for(new_user())
    rid = make(c, message={"body": "kept"})["id"]
    conn = db.conn()
    assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type IN ('index','trigger')")}
    assert {"referrals_retention", "referrals_job", "referrals_client_key", "referral_events_ref",
            "referrals_retention_immutable", "referrals_retention_set"} <= names
    snap = backup.create(tmp_path / "bk", keep=2)
    restored = backup.restore(snap, tmp_path / "r.db")
    r = sqlite3.connect(restored)
    assert r.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert r.execute("PRAGMA user_version").fetchone()[0] == len(db.MIGRATIONS) >= 4
    assert r.execute("SELECT retention_from FROM referrals WHERE id = ?", (rid,)).fetchone()[0]
    r.close()
