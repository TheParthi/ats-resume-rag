"""
Referral retention (owner decision B, Phase 3.6): a referral record and everything attached to it (saved message,
follow-ups, history) is deleted once it is 365 days old, counted from `retention_from`.

- `retention_from` is set once when the record is created (for an imported browser record: the original
  generation time) and a database trigger refuses any later change, so edits, follow-ups, replies or status
  changes can never restart the clock.
- Runs inside the existing housekeeping thread (metrics._loop) every 6 hours: one process, no new service.
- Batches of 200, each its own transaction: an interruption keeps what was done, a re-run continues. Deleting an
  already-deleted record is a no-op, so the job is idempotent.
- Fails closed: if the server clock is behind the newest record by more than a day, nothing is deleted.
- Logs and stores only counts. Never a company, email, message or note.
- Import markers (referral_imports) are kept: they hold only the browser's opaque id, and keeping them stops an
  old browser copy from bringing an expired record back.
"""
from __future__ import annotations

import logging
import time

from . import db, metrics

log = logging.getLogger("uvicorn.error")
DAYS = 365
PERIOD = DAYS * 86400
JOB = "referral_retention"
INTERVAL = 6 * 3600
BATCH = 200


def cutoff(now: float) -> float:
    return now - PERIOD


def sweep(now: float | None = None, batch: int = BATCH, fail_after: int | None = None) -> dict:
    """Delete expired referral records. Returns {"ok", "deleted", "error"}. `fail_after` is for tests only:
    raise after that many batches to prove an interrupted run is safe."""
    now = time.time() if now is None else now
    started = time.time()
    with db.tx() as c:
        run_id = c.execute("INSERT INTO job_runs (job, started_at) VALUES (?, ?)", (JOB, started)).lastrowid
    deleted, batches = 0, 0
    try:
        newest = db.scalar("SELECT MAX(created_at) FROM referrals")
        if newest is not None and newest > now + 86400:
            raise RuntimeError("clock_behind_data")          # fail closed: never delete on a wrong clock
        while True:
            with db.tx() as c:
                ids = [r[0] for r in c.execute(
                    "SELECT id FROM referrals WHERE retention_from <= ? ORDER BY id LIMIT ?", (cutoff(now), batch))]
                if not ids:
                    break
                marks = ",".join("?" * len(ids))
                n = c.execute(f"DELETE FROM referrals WHERE id IN ({marks})", ids).rowcount
            deleted += n                                         # counted only after the batch committed
            batches += 1
            if fail_after is not None and batches >= fail_after:
                raise RuntimeError("test_interrupt")
        orphans = db.scalar(
            "SELECT (SELECT COUNT(*) FROM referral_events WHERE referral_id NOT IN (SELECT id FROM referrals))"
            " + (SELECT COUNT(*) FROM referral_followups WHERE referral_id NOT IN (SELECT id FROM referrals))"
            " + (SELECT COUNT(*) FROM referral_messages WHERE referral_id NOT IN (SELECT id FROM referrals))")
        if orphans:
            raise RuntimeError("orphans_found")
    except Exception as exc:  # noqa: BLE001
        err = str(exc) if str(exc) in ("clock_behind_data", "orphans_found", "test_interrupt") else type(exc).__name__
        _finish(run_id, False, deleted, err)
        metrics.incr("retention", "failed")
        log.warning("referral retention: failed (%s) after deleting %d", err, deleted)
        return {"ok": False, "deleted": deleted, "error": err}
    _finish(run_id, True, deleted, None)
    if deleted:
        metrics.incr("retention", "deleted", deleted)
    log.info("referral retention: deleted %d expired records", deleted)
    return {"ok": True, "deleted": deleted, "error": None}


def _finish(run_id: int, ok: bool, deleted: int, error: str | None) -> None:
    with db.tx() as c:
        c.execute("UPDATE job_runs SET finished_at = ?, ok = ?, deleted = ?, error = ? WHERE id = ?",
                  (time.time(), int(ok), deleted, error, run_id))
        # keep the run log short: the last 500 runs
        c.execute("DELETE FROM job_runs WHERE job = ? AND id NOT IN (SELECT id FROM job_runs WHERE job = ? "
                  "ORDER BY id DESC LIMIT 500)", (JOB, JOB))


def due(now: float | None = None) -> bool:
    last = db.scalar("SELECT MAX(started_at) FROM job_runs WHERE job = ?", (JOB,))
    return last is None or (time.time() if now is None else now) - last >= INTERVAL


def health(now: float | None = None) -> dict:
    """Aggregate numbers for the admin panel only."""
    now = time.time() if now is None else now
    ok = db.one("SELECT started_at, finished_at, deleted FROM job_runs WHERE job = ? AND ok = 1 ORDER BY id DESC LIMIT 1", (JOB,))
    bad = db.one("SELECT started_at, error FROM job_runs WHERE job = ? AND ok = 0 ORDER BY id DESC LIMIT 1", (JOB,))
    last = db.scalar("SELECT MAX(started_at) FROM job_runs WHERE job = ?", (JOB,))
    return {
        "retention_days": DAYS,
        "last_success_at": ok["finished_at"] if ok else None,
        "last_success_deleted": ok["deleted"] if ok else None,
        "deleted_30d": db.scalar("SELECT COALESCE(SUM(deleted),0) FROM job_runs WHERE job = ? AND started_at >= ?",
                                 (JOB, now - 30 * 86400)),
        "failures_30d": db.scalar("SELECT COUNT(*) FROM job_runs WHERE job = ? AND ok = 0 AND started_at >= ?",
                                  (JOB, now - 30 * 86400)),
        "last_failure_at": bad["started_at"] if bad else None,
        "last_failure_reason": bad["error"] if bad else None,
        "next_run_at": (last + INTERVAL) if last else None,
        "referral_records": db.scalar("SELECT COUNT(*) FROM referrals"),
        "expiring_30d": db.scalar("SELECT COUNT(*) FROM referrals WHERE retention_from <= ?", (cutoff(now) + 30 * 86400,)),
    }
