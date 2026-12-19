"""
Consistent backups of the Landed database, checked restores, and optional retention. Server shell only.

    python -m app.saas.backup create [--dest DIR] [--keep N]
    python -m app.saas.backup verify FILE
    python -m app.saas.backup restore FILE --to NEW_FILE
    python -m app.saas.backup list [--dest DIR]

In Docker:  docker compose exec backend python -m app.saas.backup create
            (default DIR is /app/data/backups, on the same volume: copy backups OFF the server too)

- `create` uses SQLite's online backup API, so the copy is one consistent moment even while the site is
  writing (WAL included). The live database is opened read-only and never changed.
- Next to every backup it writes `<name>.json`: time, schema version, size, SHA-256, integrity result and row
  counts per table. Names carry only a UTC timestamp: no emails, ids or secrets.
- `verify` re-checks a backup on its own: SHA-256, `PRAGMA integrity_check`, foreign keys, schema version.
- `restore` writes a checked copy to a NEW file that must not exist and must not be the live database. Swapping
  it in is a deliberate manual step with the backend stopped (see the backup guide).
- `--keep N` deletes the oldest backups made by this tool beyond N (only files named landed-YYYYMMDDTHHMMSSZ.db
  and their .json in that folder). Without --keep nothing is ever deleted.
- The backup holds personal data and the ENCRYPTED API keys; it does NOT contain APP_SECRET. Keep APP_SECRET
  backed up separately (a password manager): without it, saved API keys can't be decrypted and guest counters
  reset after a restore.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import sys
import time
from pathlib import Path

from . import db

NAME_RE = re.compile(r"^landed-(\d{8}T\d{6}Z)\.db$")


def _sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _inspect(p: Path) -> dict:
    c = sqlite3.connect(f"file:{p.as_posix()}?mode=ro", uri=True)
    try:
        integrity = c.execute("PRAGMA integrity_check").fetchone()[0]
        fk = c.execute("PRAGMA foreign_key_check").fetchall()
        version = c.execute("PRAGMA user_version").fetchone()[0]
        tables = [r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
        counts = {t: c.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0] for t in tables}
    finally:
        c.close()
    return {"integrity": integrity, "foreign_key_problems": len(fk), "schema_version": version, "rows": counts}


def default_dest() -> Path:
    return Path(db.path()).resolve().parent / "backups"


def create(dest: Path | None = None, keep: int | None = None, now: float | None = None) -> Path:
    src = Path(db.path()).resolve()
    if not src.exists():
        raise SystemExit(f"No database at {src}")
    dest = (dest or default_dest()).resolve()
    dest.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime(now or time.time()))
    out = dest / f"landed-{stamp}.db"
    if out.exists():
        raise SystemExit(f"{out.name} already exists; wait a second and run again.")
    tmp = out.with_suffix(".db.partial")
    source = sqlite3.connect(f"file:{src.as_posix()}?mode=ro", uri=True, timeout=30)
    target = sqlite3.connect(tmp)
    try:
        source.backup(target, pages=1024, sleep=0.005)     # small steps: the site keeps writing meanwhile
        target.execute("PRAGMA journal_mode=DELETE")        # a single self-contained file
    finally:
        target.close()
        source.close()
    info = _inspect(tmp)
    if info["integrity"] != "ok":
        tmp.unlink()
        raise SystemExit(f"Backup failed its integrity check ({info['integrity']}); the live database was not changed.")
    os.replace(tmp, out)
    try:
        os.chmod(out, 0o600)
    except OSError:
        pass
    meta = {"file": out.name, "created_utc": stamp, "source_schema_version": info["schema_version"],
            "bytes": out.stat().st_size, "sha256": _sha256(out), "integrity": info["integrity"],
            "foreign_key_problems": info["foreign_key_problems"], "rows": info["rows"],
            "note": "Contains personal data and encrypted API keys. Does not contain APP_SECRET."}
    out.with_suffix(".json").write_text(json.dumps(meta, indent=1))
    if keep:
        prune(dest, keep)
    return out


def list_backups(dest: Path) -> list[Path]:
    return sorted(p for p in dest.glob("landed-*.db") if NAME_RE.match(p.name))


def prune(dest: Path, keep: int) -> list[str]:
    if keep < 1:
        raise SystemExit("--keep must be at least 1")
    old = list_backups(dest)[:-keep]
    for p in old:
        p.unlink()
        meta = p.with_suffix(".json")
        if meta.exists():
            meta.unlink()
    return [p.name for p in old]


def verify(p: Path) -> dict:
    p = p.resolve()
    meta_path = p.with_suffix(".json")
    meta = json.loads(meta_path.read_text()) if meta_path.exists() else None
    info = _inspect(p)
    problems = []
    if info["integrity"] != "ok":
        problems.append(f"integrity_check: {info['integrity']}")
    if info["foreign_key_problems"]:
        problems.append(f"{info['foreign_key_problems']} foreign key problem(s)")
    if info["schema_version"] > len(db.MIGRATIONS):
        problems.append(f"schema {info['schema_version']} is newer than this app ({len(db.MIGRATIONS)})")
    if meta is None:
        problems.append("no .json metadata next to the backup (can't check the checksum)")
    elif meta["sha256"] != _sha256(p):
        problems.append("SHA-256 doesn't match the metadata: the file changed or is damaged")
    return {"ok": not problems, "problems": problems, "schema_version": info["schema_version"], "rows": info["rows"]}


def restore(backup: Path, to: Path) -> Path:
    backup, to = backup.resolve(), to.resolve()
    live = Path(db.path()).resolve()
    if to == live or to.exists():
        raise SystemExit("Refusing: restore only into a NEW file that doesn't exist (never over the live database).")
    check = verify(backup)
    if not check["ok"]:
        raise SystemExit("Refusing: the backup failed verification: " + "; ".join(check["problems"]))
    to.parent.mkdir(parents=True, exist_ok=True)
    src = sqlite3.connect(f"file:{backup.as_posix()}?mode=ro", uri=True)
    dst = sqlite3.connect(to)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    if _inspect(to)["integrity"] != "ok":
        raise SystemExit("The restored copy failed its integrity check.")
    return to


def main(argv: list[str]) -> int:
    args = list(argv)
    cmd = args.pop(0) if args else "help"

    def opt(name: str) -> str | None:
        if name in args:
            i = args.index(name)
            val = args[i + 1] if i + 1 < len(args) else None
            del args[i:i + 2]
            return val
        return None

    if cmd == "create":
        dest, keep = opt("--dest"), opt("--keep")
        out = create(Path(dest) if dest else None, int(keep) if keep else None)
        meta = json.loads(out.with_suffix(".json").read_text())
        print(f"Backup written: {out} ({meta['bytes']} bytes, schema {meta['source_schema_version']}, integrity {meta['integrity']})")
        return 0
    if cmd == "verify" and args:
        r = verify(Path(args[0]))
        print(("OK: " if r["ok"] else "PROBLEM: ") + (", ".join(r["problems"]) or f"schema {r['schema_version']}, "
              f"{sum(r['rows'].values())} rows in {len(r['rows'])} tables"))
        return 0 if r["ok"] else 1
    if cmd == "restore" and args:
        to = opt("--to")
        if not to:
            print("Usage: restore FILE --to NEW_FILE")
            return 2
        out = restore(Path(args[0]), Path(to))
        print(f"Restored a verified copy to {out}. The live database was not touched.")
        return 0
    if cmd == "list":
        dest = opt("--dest")
        for p in list_backups(Path(dest).resolve() if dest else default_dest()):
            print(p.name, p.stat().st_size)
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
