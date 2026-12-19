"""
Setting the one owner account, from the server's shell only (whoever can run this already controls the server).

    python -m app.saas.owner show
    python -m app.saas.owner claim you@gmail.com      # after signing in once with that Google account
    python -m app.saas.owner claim you@gmail.com --replace
    python -m app.saas.owner release

OWNER_GOOGLE_SUB in .env, if set, wins over this and can't be changed from here.
On the server: docker compose exec backend python -m app.saas.owner claim you@gmail.com
"""
from __future__ import annotations

import json
import os
import sys
import time

from . import audit, db, sessions


def main(argv: list[str]) -> int:
    cmd = argv[0] if argv else "show"
    env = os.environ.get("OWNER_GOOGLE_SUB", "").strip()
    current = sessions.owner_sub()
    if cmd == "show":
        if not current:
            print("No owner set. Sign in on the website with your Google account, then run: claim <your email>")
            return 0
        u = db.one("SELECT id, email, status FROM users WHERE google_sub = ?", (current,))
        where = "OWNER_GOOGLE_SUB in .env" if env else "the database (set with 'claim')"
        print(f"Owner is set from {where}: " + (f"user #{u['id']} {u['email']} ({u['status']})" if u else "account not signed in yet"))
        return 0
    if cmd == "claim":
        if len(argv) < 2:
            print("Usage: claim <email> [--replace]")
            return 2
        if env:
            print("OWNER_GOOGLE_SUB is set in .env; change it there instead.")
            return 1
        if current and "--replace" not in argv:
            print("An owner is already set. Add --replace to change it.")
            return 1
        rows = db.all_("SELECT id, google_sub, email FROM users WHERE lower(email) = lower(?) AND status = 'active' "
                       "AND email_verified = 1 AND google_sub IS NOT NULL", (argv[1],))
        if len(rows) != 1:
            print(f"Found {len(rows)} active accounts with that email; it must be exactly one. Sign in on the website first.")
            return 1
        with db.tx() as c:
            c.execute("INSERT INTO settings (key, value, updated_at, updated_by) VALUES ('owner_sub', ?, ?, NULL) "
                      "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
                      (json.dumps(rows[0]["google_sub"]), time.time()))
            c.execute("UPDATE sessions SET revoked_at = ? WHERE kind = 'admin' AND revoked_at IS NULL", (time.time(),))
            audit.record("owner_claimed", target=f"user:{rows[0]['id']}", details={"via": "server shell"}, c=c)
        print(f"Owner set to user #{rows[0]['id']} {rows[0]['email']}. Open /admin and sign in again.")
        return 0
    if cmd == "release":
        with db.tx() as c:
            c.execute("DELETE FROM settings WHERE key = 'owner_sub'")
            c.execute("UPDATE sessions SET revoked_at = ? WHERE kind = 'admin' AND revoked_at IS NULL", (time.time(),))
            audit.record("owner_released", details={"via": "server shell"}, c=c)
        print("Owner removed from the database" + (" (OWNER_GOOGLE_SUB in .env still applies)." if env else "."))
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
