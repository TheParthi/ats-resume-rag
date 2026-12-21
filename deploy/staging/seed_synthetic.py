"""
LOCAL STAGING ONLY: create a SYNTHETIC owner account and test sessions, because staging has no Google OAuth client yet.

    docker compose -f deploy/staging/compose.yml exec -T backend python - < deploy/staging/seed_synthetic.py > sessions.json

Refuses to run unless APP_BASE_URL is https://localhost:8443 (so it can never touch a real server's database).
The account uses a reserved .invalid email (it cannot receive mail). Prints the session cookies as JSON on stdout:
keep that file local and delete it after testing. `docker compose ... down -v` removes the account with the volume.
"""
import json
import os
import secrets
import sys

if os.environ.get("APP_BASE_URL") != "https://localhost:8443":
    sys.exit("refusing: this seed is for local Docker staging only")

sys.path.insert(0, "/app")
from app.saas import google, owner, sessions  # noqa: E402

EMAIL = "staging.owner@example.invalid"
user, err = google.upsert_user({"sub": "staging-synthetic-owner-0001", "email": EMAIL, "name": "Staging Tester",
                                "picture": None}, "127.0.0.1")
if err:
    sys.exit(f"could not create the synthetic user: {err}")
if not sessions.owner_sub():
    import contextlib
    with contextlib.redirect_stdout(sys.stderr):      # keep stdout pure JSON
        owner.main(["claim", EMAIL])
token, _ = sessions.create(user["id"], "user", "127.0.0.1", "staging-seed")
admin, _ = sessions.create(user["id"], "admin", "127.0.0.1", "staging-seed")
print(json.dumps({"user_id": user["id"], "landed_session": token, "landed_admin": admin,
                  "landed_csrf": secrets.token_urlsafe(16)}))
