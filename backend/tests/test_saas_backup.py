"""Phase 3: backups are consistent and verifiable, restores never touch the live database, and a restored
copy opens in the real app with the same data (in a separate process, isolated temp folder)."""
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from app.saas import backup, db, integrations
from tests.saas_helpers import client_for, make_plan, new_user, pay_through_fake, use_fake_razorpay

BACKEND = Path(__file__).resolve().parents[1]


@pytest.fixture
def dest(tmp_path):
    return tmp_path / "backups"


def test_backup_while_writing_is_consistent_and_verified(dest):
    for _ in range(5):
        new_user()
    stop, written = threading.Event(), [0]

    def writer():
        while not stop.is_set():
            new_user()
            written[0] += 1
    t = threading.Thread(target=writer)
    t.start()
    try:
        out = backup.create(dest)
    finally:
        stop.set()
        t.join()
    meta = json.loads(out.with_suffix(".json").read_text())
    assert written[0] > 0                                   # the site really was writing during the backup
    assert meta["integrity"] == "ok" and meta["source_schema_version"] == len(db.MIGRATIONS)
    assert backup.verify(out)["ok"]
    assert out.name.startswith("landed-") and "@" not in out.name
    assert db.scalar("SELECT COUNT(*) FROM users") >= meta["rows"]["users"]   # a moment in time, not torn


def test_a_damaged_or_edited_backup_is_detected(dest):
    out = backup.create(dest)
    with open(out, "r+b") as f:
        f.seek(200)
        f.write(b"\x00\xff" * 50)
    r = backup.verify(out)
    assert not r["ok"] and any("SHA-256" in p or "integrity" in p for p in r["problems"])


def test_restore_refuses_the_live_database_and_existing_files(dest, tmp_path):
    out = backup.create(dest)
    live_before = Path(db.path()).stat().st_mtime_ns
    with pytest.raises(SystemExit):
        backup.restore(out, Path(db.path()))
    existing = tmp_path / "exists.db"
    existing.write_bytes(b"keep me")
    with pytest.raises(SystemExit):
        backup.restore(out, existing)
    assert existing.read_bytes() == b"keep me"
    assert Path(db.path()).stat().st_mtime_ns == live_before


def test_retention_only_removes_this_tools_oldest_backups(dest):
    dest.mkdir(parents=True)
    other = dest / "my-notes.db"
    other.write_bytes(b"x")
    made = [backup.create(dest, now=time.time() - 300 + i) for i in range(4)]
    removed = backup.prune(dest, 2)
    assert removed == [made[0].name, made[1].name]
    assert [p.name for p in backup.list_backups(dest)] == [made[2].name, made[3].name]
    assert other.exists()


def test_restored_copy_opens_in_the_app_with_the_same_data(dest, tmp_path, monkeypatch):
    fake = use_fake_razorpay(monkeypatch)
    u = new_user(email="restore.check@example.com")
    pay_through_fake(client_for(u), fake, make_plan()["code"])
    integrations.save("JOOBLE_API_KEY", "restore-test-key-4321", u["id"])
    try:
        out = backup.create(dest)
        restored = backup.restore(out, tmp_path / "isolated" / "restored.db")
        counts = json.loads(out.with_suffix(".json").read_text())["rows"]
        code = (
            "import json; from app.saas import db, integrations, observability;"
            "integrations.load_all(); import os;"
            "ok, checks = observability.readiness();"
            "print(json.dumps({'ready': ok, 'users': db.scalar('SELECT COUNT(*) FROM users'),"
            "'payments': db.scalar(\"SELECT COUNT(*) FROM payments WHERE status='paid'\"),"
            "'invoices': db.scalar('SELECT COUNT(*) FROM invoices'),"
            "'key_ok': os.environ.get('JOOBLE_API_KEY') == 'restore-test-key-4321'}))"
        )
        env = {k: v for k, v in os.environ.items() if k != "JOOBLE_API_KEY"}   # only the restored DB may supply it
        env.update(LANDED_DB=str(restored), APP_SECRET=os.environ["APP_SECRET"])
        r = subprocess.run([sys.executable, "-c", code], cwd=BACKEND, env=env, capture_output=True, text=True, timeout=120)
        assert r.returncode == 0, r.stderr[-2000:]
        got = json.loads(r.stdout.strip().splitlines()[-1])
        assert got["ready"] and got["users"] == counts["users"] and got["invoices"] == counts["invoices"]
        assert got["payments"] >= 1 and got["key_ok"]
        # with a different APP_SECRET the copy still opens, but the saved key can't be read
        env["APP_SECRET"] = "a-different-secret-for-this-test-only-0000"
        r2 = subprocess.run([sys.executable, "-c", code], cwd=BACKEND, env=env, capture_output=True, text=True, timeout=120)
        assert json.loads(r2.stdout.strip().splitlines()[-1])["key_ok"] is False
    finally:
        integrations.remove("JOOBLE_API_KEY")


def test_backup_command_output_holds_no_secrets(dest, capsys):
    integrations.save("GROQ_API_KEY", "gsk_cli_output_test_9999", None)
    try:
        assert backup.main(["create", "--dest", str(dest)]) == 0
        out = capsys.readouterr().out
        assert "gsk_cli_output_test" not in out and os.environ["APP_SECRET"] not in out
        meta = next(dest.glob("*.json")).read_text()
        assert "gsk_cli_output_test" not in meta and os.environ["APP_SECRET"] not in meta
    finally:
        integrations.remove("GROQ_API_KEY")
