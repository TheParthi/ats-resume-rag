"""
Accounts, usage allowances, payments and the owner's admin panel.

Pieces (each file explains itself):
- db.py           SQLite file in backend/data (one file, no database server)
- secrets.py      the server-side secret used for hashing (never sent to a browser)
- settings.py     everything the owner changes in the admin panel, validated
- entitlements.py who may use which feature how many times, and the usage ledger
- sessions.py     sign-in sessions (cookies) and the CSRF check
- gate.py         one middleware in front of every endpoint: session, CSRF, maintenance, allowances
- google.py       Google sign-in (the only way to sign in)
- billing.py      Razorpay orders, payment checks, webhooks, refunds
- account.py      /me endpoints for the signed-in visitor
- admin.py        /admin endpoints, owner only
- metrics.py      counters for the admin panel (kept in memory, saved every 30 s)
- audit.py        the append-only log of admin actions
"""
