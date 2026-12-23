"""
One SQLite file (backend/data/landed.db, or LANDED_DB) holds accounts, sessions, payments, the usage
ledger, settings and the audit log. SQLite needs no server and fits the one small machine this runs on.

- WAL mode: readers never wait for the writer.
- tx(): BEGIN IMMEDIATE takes the write lock at the start, so "count, then insert" in one transaction
  can never interleave with another request doing the same (this is what stops double spending).
- One connection per thread (sqlite3 connections must not be shared between threads).
"""
from __future__ import annotations

import contextlib
import os
import sqlite3
import threading
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parents[2] / "data"
_local = threading.local()
_lock = threading.Lock()
_path: str | None = None
_generation = 0          # bumped by use(); threads notice and reopen


def path() -> str:
    global _path
    if _path is None:
        _path = os.environ.get("LANDED_DB") or str(DATA_DIR / "landed.db")
    return _path


def use(new_path: str) -> None:
    """Point every thread at another database file (tests)."""
    global _path, _generation
    with _lock:
        _path, _generation = new_path, _generation + 1
    _migrated.discard(new_path)


def conn() -> sqlite3.Connection:
    c = getattr(_local, "conn", None)
    if c is None or getattr(_local, "gen", -1) != _generation:
        if c is not None:
            c.close()
        p = path()
        if p != ":memory:":
            Path(p).parent.mkdir(parents=True, exist_ok=True)
        c = sqlite3.connect(p, timeout=10, isolation_level=None)   # autocommit; tx() opens transactions
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("PRAGMA synchronous=NORMAL")
        c.execute("PRAGMA foreign_keys=ON")
        c.execute("PRAGMA busy_timeout=10000")
        _local.conn, _local.gen = c, _generation
        migrate(c, p)
    return c


# Writers in this process queue on a Python lock before asking SQLite for its write lock. Without it,
# a writer that finds the database busy sleeps in SQLite's back-off steps (up to 100 ms each) even if the
# lock frees a moment later; measured p99 for a metered request at 25 parallel requests: 1.9 s without,
# see docs. SQLite's own busy_timeout still covers other processes (the owner CLI).
_write_lock = threading.RLock()   # re-entrant: a nested tx() fails loudly in SQLite instead of hanging


@contextlib.contextmanager
def tx():
    """A write transaction. Everything inside commits together or not at all."""
    c = conn()
    if not _write_lock.acquire(timeout=10):
        raise sqlite3.OperationalError("database is locked (waited 10 s for another write)")
    try:
        c.execute("BEGIN IMMEDIATE")
        try:
            yield c
        except BaseException:
            c.execute("ROLLBACK")
            raise
        c.execute("COMMIT")
    finally:
        _write_lock.release()


def one(sql: str, args: tuple = ()) -> dict | None:
    row = conn().execute(sql, args).fetchone()
    return dict(row) if row else None


def all_(sql: str, args: tuple = ()) -> list[dict]:
    return [dict(r) for r in conn().execute(sql, args).fetchall()]


def scalar(sql: str, args: tuple = ()):
    row = conn().execute(sql, args).fetchone()
    return row[0] if row else None


# --------------------------------------------------------------------------- #
# Schema. Add a new entry to MIGRATIONS for every change; never edit an old one.
# --------------------------------------------------------------------------- #
MIGRATIONS = [
    """
    CREATE TABLE users (
        id INTEGER PRIMARY KEY,
        google_sub TEXT UNIQUE,                 -- NULL once the account is deleted
        subject TEXT NOT NULL,                  -- keyed hash of google_sub: usage survives deletion
        email TEXT, email_verified INTEGER NOT NULL DEFAULT 0, name TEXT, picture TEXT,
        status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','suspended','deleted')),
        status_reason TEXT,
        created_at REAL NOT NULL, last_login_at REAL, last_seen_at REAL, deleted_at REAL
    );
    CREATE INDEX users_subject ON users(subject);
    CREATE INDEX users_email ON users(email);
    CREATE INDEX users_created ON users(created_at);

    CREATE TABLE sessions (
        token_hash TEXT PRIMARY KEY,
        user_id INTEGER NOT NULL REFERENCES users(id),
        kind TEXT NOT NULL CHECK (kind IN ('user','admin')),
        created_at REAL NOT NULL, last_seen_at REAL NOT NULL, expires_at REAL NOT NULL,
        idle_seconds INTEGER NOT NULL, ip_hash TEXT, user_agent TEXT, revoked_at REAL
    );
    CREATE INDEX sessions_user ON sessions(user_id);

    CREATE TABLE oauth_states (
        state_hash TEXT PRIMARY KEY, binding_hash TEXT NOT NULL, code_verifier TEXT NOT NULL,
        nonce TEXT NOT NULL, purpose TEXT NOT NULL, next TEXT NOT NULL, created_at REAL NOT NULL
    );

    CREATE TABLE settings (
        key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_at REAL NOT NULL, updated_by INTEGER
    );

    CREATE TABLE plans (
        id INTEGER PRIMARY KEY,
        code TEXT NOT NULL UNIQUE, name TEXT NOT NULL, description TEXT NOT NULL DEFAULT '',
        price_minor INTEGER NOT NULL CHECK (price_minor > 0), currency TEXT NOT NULL,
        period_days INTEGER NOT NULL CHECK (period_days > 0),
        active INTEGER NOT NULL DEFAULT 0, sort INTEGER NOT NULL DEFAULT 0,
        entitlements TEXT NOT NULL, created_at REAL NOT NULL, updated_at REAL NOT NULL
    );

    CREATE TABLE payments (
        id INTEGER PRIMARY KEY,
        user_id INTEGER NOT NULL REFERENCES users(id),
        plan_id INTEGER NOT NULL REFERENCES plans(id),
        plan_snapshot TEXT NOT NULL,            -- name, price and length as bought
        provider TEXT NOT NULL, order_id TEXT NOT NULL UNIQUE, payment_id TEXT UNIQUE,
        amount_minor INTEGER NOT NULL, currency TEXT NOT NULL,
        status TEXT NOT NULL CHECK (status IN ('created','paid','failed','refunded','partially_refunded')),
        refunded_minor INTEGER NOT NULL DEFAULT 0, failure_reason TEXT,
        created_at REAL NOT NULL, paid_at REAL, updated_at REAL NOT NULL
    );
    CREATE INDEX payments_user ON payments(user_id);

    CREATE TABLE subscriptions (
        id INTEGER PRIMARY KEY,
        user_id INTEGER NOT NULL REFERENCES users(id),
        plan_id INTEGER NOT NULL REFERENCES plans(id),
        payment_id INTEGER UNIQUE REFERENCES payments(id),   -- NULL when the owner granted it
        status TEXT NOT NULL CHECK (status IN ('active','replaced','refunded','cancelled')),
        starts_at REAL NOT NULL, ends_at REAL NOT NULL, created_at REAL NOT NULL,
        granted_by INTEGER, note TEXT
    );
    CREATE INDEX subs_user ON subscriptions(user_id, status, ends_at);

    CREATE TABLE refunds (
        id INTEGER PRIMARY KEY,
        payment_id INTEGER NOT NULL REFERENCES payments(id),
        provider_refund_id TEXT UNIQUE, amount_minor INTEGER NOT NULL,
        status TEXT NOT NULL, reason TEXT, created_at REAL NOT NULL, updated_at REAL NOT NULL
    );

    CREATE TABLE webhook_events (
        event_id TEXT PRIMARY KEY, provider TEXT NOT NULL, type TEXT NOT NULL, received_at REAL NOT NULL
    );

    -- The usage ledger. One row per metered request. 'reserved' while the request runs,
    -- 'committed' when it succeeded, 'released' when it failed (not charged), 'waived' when the owner reset it.
    CREATE TABLE usage_events (
        id INTEGER PRIMARY KEY,
        subject TEXT NOT NULL, user_id INTEGER, feature TEXT NOT NULL, bucket TEXT NOT NULL,
        idem_key TEXT NOT NULL, request_hash TEXT,
        status TEXT NOT NULL CHECK (status IN ('reserved','committed','released','waived')),
        replays INTEGER NOT NULL DEFAULT 0,
        created_at REAL NOT NULL, updated_at REAL NOT NULL,
        UNIQUE (subject, feature, idem_key)
    );
    CREATE INDEX usage_lookup ON usage_events(subject, feature, bucket, created_at);
    CREATE INDEX usage_time ON usage_events(created_at);
    CREATE INDEX usage_user ON usage_events(user_id, created_at);

    CREATE TABLE audit_log (
        id INTEGER PRIMARY KEY, at REAL NOT NULL, actor_user_id INTEGER, action TEXT NOT NULL,
        target TEXT, details TEXT, ip_hash TEXT
    );
    CREATE INDEX audit_at ON audit_log(at);
    CREATE TRIGGER audit_no_update BEFORE UPDATE ON audit_log BEGIN SELECT RAISE(ABORT, 'audit log is append-only'); END;
    CREATE TRIGGER audit_no_delete BEFORE DELETE ON audit_log BEGIN SELECT RAISE(ABORT, 'audit log is append-only'); END;

    CREATE TABLE activity (day TEXT NOT NULL, user_id INTEGER NOT NULL, PRIMARY KEY (day, user_id));

    CREATE TABLE metrics (
        day TEXT NOT NULL, name TEXT NOT NULL, dim TEXT NOT NULL DEFAULT '',
        count INTEGER NOT NULL DEFAULT 0, total REAL NOT NULL DEFAULT 0,
        PRIMARY KEY (day, name, dim)
    );
    """,
    # 2: owner-managed API keys, analytics events, guest cookies, receipts / GST invoices
    """
    CREATE TABLE integration_keys (
        name TEXT PRIMARY KEY, ciphertext TEXT NOT NULL, last4 TEXT, updated_at REAL NOT NULL, updated_by INTEGER
    );

    -- Product analytics. No resume text, no personal data: ids, feature names and amounts only.
    CREATE TABLE analytics_events (
        id INTEGER PRIMARY KEY, name TEXT NOT NULL, at REAL NOT NULL, day TEXT NOT NULL,
        user_id INTEGER, subject TEXT, feature TEXT, ref TEXT, props TEXT,
        dedupe_key TEXT UNIQUE
    );
    CREATE INDEX events_name_day ON analytics_events(name, day);
    CREATE INDEX events_user ON analytics_events(user_id, name);

    ALTER TABLE usage_events ADD COLUMN ip_hash TEXT;
    CREATE INDEX usage_ip ON usage_events(ip_hash, feature, bucket, created_at);

    ALTER TABLE payments ADD COLUMN billing_state TEXT;
    ALTER TABLE subscriptions ADD COLUMN expiry_recorded INTEGER NOT NULL DEFAULT 0;

    CREATE TABLE invoices (
        id INTEGER PRIMARY KEY,
        payment_id INTEGER NOT NULL UNIQUE REFERENCES payments(id),
        number TEXT NOT NULL UNIQUE, kind TEXT NOT NULL CHECK (kind IN ('receipt','tax_invoice')),
        fy TEXT NOT NULL, seq INTEGER NOT NULL, issued_at REAL NOT NULL,
        customer_name TEXT, customer_email TEXT, customer_state TEXT,
        seller TEXT NOT NULL, lines TEXT NOT NULL,
        subtotal_minor INTEGER NOT NULL, tax TEXT NOT NULL, total_minor INTEGER NOT NULL, currency TEXT NOT NULL
    );
    CREATE TABLE invoice_counters (series TEXT PRIMARY KEY, last INTEGER NOT NULL);
    """,
    # 3: Referral Assist tracking, owned by the signed-in account (Phase 3.5). Additive only: no existing table
    # is changed. Messages are kept only when the user chooses to save one; no resume text is stored here.
    """
    CREATE TABLE referrals (
        id INTEGER PRIMARY KEY,
        user_id INTEGER NOT NULL REFERENCES users(id),
        client_key TEXT,                        -- the browser tracker's id; only used to make imports idempotent
        company TEXT NOT NULL, company_key TEXT NOT NULL,
        title TEXT NOT NULL DEFAULT '', title_key TEXT NOT NULL DEFAULT '',
        job_url TEXT NOT NULL DEFAULT '',
        job_status TEXT NOT NULL DEFAULT 'Saved' CHECK (job_status IN ('Saved','Applied','Interview','Offer','Rejected')),
        job_date TEXT NOT NULL,
        notes TEXT NOT NULL DEFAULT '',
        channel TEXT NOT NULL CHECK (channel IN ('email','linkedin')),
        contact_role TEXT NOT NULL DEFAULT '',
        status TEXT NOT NULL CHECK (status IN ('not_contacted','prepared','sent','followup_done','replied','offered',
                                               'declined','no_response','applied','closed')),
        generated_at REAL NOT NULL,
        sent_at REAL,
        origin TEXT NOT NULL DEFAULT 'app' CHECK (origin IN ('app','import')),
        created_at REAL NOT NULL, updated_at REAL NOT NULL, last_activity_at REAL NOT NULL,
        version INTEGER NOT NULL DEFAULT 1
    );
    CREATE UNIQUE INDEX referrals_client_key ON referrals(user_id, client_key) WHERE client_key IS NOT NULL;
    CREATE UNIQUE INDEX referrals_job ON referrals(user_id, company_key, title_key);
    CREATE INDEX referrals_user_updated ON referrals(user_id, updated_at);

    CREATE TABLE referral_followups (
        referral_id INTEGER NOT NULL REFERENCES referrals(id) ON DELETE CASCADE,
        step INTEGER NOT NULL CHECK (step IN (3, 7)),
        done_at REAL NOT NULL,
        PRIMARY KEY (referral_id, step)
    );

    CREATE TABLE referral_messages (
        referral_id INTEGER PRIMARY KEY REFERENCES referrals(id) ON DELETE CASCADE,
        channel TEXT NOT NULL CHECK (channel IN ('email','linkedin')),
        subject TEXT NOT NULL DEFAULT '', body TEXT NOT NULL,
        saved_at REAL NOT NULL, edited_at REAL
    );

    CREATE TABLE referral_events (
        id INTEGER PRIMARY KEY,
        referral_id INTEGER NOT NULL REFERENCES referrals(id) ON DELETE CASCADE,
        type TEXT NOT NULL,
        at REAL NOT NULL,
        meta TEXT NOT NULL DEFAULT '{}',        -- small structured facts only (from/to status, step); never text
        source TEXT NOT NULL DEFAULT 'server' CHECK (source IN ('server','client','import'))
    );
    CREATE INDEX referral_events_ref ON referral_events(referral_id, at, id);

    CREATE TABLE referral_imports (            -- one row per browser record imported, so a retry never duplicates
        user_id INTEGER NOT NULL REFERENCES users(id),
        client_key TEXT NOT NULL,
        referral_id INTEGER REFERENCES referrals(id) ON DELETE SET NULL,
        imported_at REAL NOT NULL,
        PRIMARY KEY (user_id, client_key)
    );
    """,
    # 4: Phase 3.6. Referral retention (365 days from an immutable basis), follow-ups on the sender's calendar,
    # and a record of housekeeping runs. Additive; existing rows are backfilled, nothing is deleted here.
    """
    ALTER TABLE referrals ADD COLUMN retention_from REAL;
    UPDATE referrals SET retention_from = CASE WHEN origin = 'import' THEN MIN(generated_at, created_at) ELSE created_at END;
    ALTER TABLE referrals ADD COLUMN sent_date TEXT;
    ALTER TABLE referrals ADD COLUMN sent_tz TEXT;
    UPDATE referrals SET sent_date = strftime('%Y-%m-%d', sent_at + 19800, 'unixepoch'), sent_tz = 'Asia/Kolkata'
        WHERE sent_at IS NOT NULL;
    CREATE INDEX referrals_retention ON referrals(retention_from);
    CREATE TRIGGER referrals_retention_immutable BEFORE UPDATE OF retention_from, created_at ON referrals
        WHEN NEW.retention_from IS NOT OLD.retention_from OR NEW.created_at IS NOT OLD.created_at
    BEGIN
        SELECT RAISE(ABORT, 'referral retention basis is immutable');
    END;
    CREATE TRIGGER referrals_retention_set AFTER INSERT ON referrals WHEN NEW.retention_from IS NULL
    BEGIN
        SELECT RAISE(ABORT, 'referral retention basis is required');
    END;

    CREATE TABLE job_runs (
        id INTEGER PRIMARY KEY, job TEXT NOT NULL, started_at REAL NOT NULL, finished_at REAL,
        ok INTEGER, deleted INTEGER NOT NULL DEFAULT 0, error TEXT
    );
    CREATE INDEX job_runs_job ON job_runs(job, started_at);
    """,
    # 5: Phase 4A. Gmail connection (send scope only), separate from Google sign-in. Tokens are stored
    # encrypted (gmail.py); an OAuth state can now be tied to the signed-in account that started it.
    # Additive only.
    """
    ALTER TABLE oauth_states ADD COLUMN user_id INTEGER;
    CREATE TABLE gmail_connections (
        user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
        scopes TEXT NOT NULL,
        refresh_token_enc TEXT,
        access_token_enc TEXT,
        access_expires_at REAL,
        status TEXT NOT NULL CHECK (status IN ('connected', 'reconnect_needed')),
        connected_at REAL NOT NULL,
        updated_at REAL NOT NULL
    );
    """,
    # 6: Phase 4F. Job replies read from Gmail (gmail.readonly, user opt-in). Only job-related messages keep
    # sender/subject/body; unrelated ones keep just Gmail ids (so they are never fetched twice). Bodies are
    # cleared after inbox.BODY_DAYS; everything here is deleted on Gmail disconnect or account deletion.
    # Additive only.
    """
    CREATE TABLE gmail_sync (
        user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
        history_id TEXT,
        status TEXT NOT NULL DEFAULT 'never' CHECK (status IN ('never','running','ok','partial','error')),
        started_at REAL, last_ok_at REAL,
        error TEXT,
        fetched_total INTEGER NOT NULL DEFAULT 0,
        updated_at REAL NOT NULL
    );
    CREATE TABLE gmail_messages (
        id INTEGER PRIMARY KEY,
        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        gmail_id TEXT NOT NULL,
        thread_id TEXT NOT NULL,
        received_at REAL NOT NULL,
        job_related INTEGER NOT NULL DEFAULT 0 CHECK (job_related IN (0, 1)),
        from_addr TEXT NOT NULL DEFAULT '', from_name TEXT NOT NULL DEFAULT '', to_addr TEXT NOT NULL DEFAULT '',
        subject TEXT NOT NULL DEFAULT '',
        body_text TEXT,
        body_truncated INTEGER NOT NULL DEFAULT 0,
        attachments TEXT NOT NULL DEFAULT '[]',
        category TEXT NOT NULL,
        confidence REAL NOT NULL DEFAULT 0,
        evidence TEXT NOT NULL DEFAULT '[]',
        auto_category TEXT NOT NULL,
        category_source TEXT NOT NULL DEFAULT 'rules' CHECK (category_source IN ('rules','ai','user')),
        referral_id INTEGER REFERENCES referrals(id) ON DELETE SET NULL,
        match_confidence REAL NOT NULL DEFAULT 0,
        match_source TEXT NOT NULL DEFAULT 'none' CHECK (match_source IN ('none','auto','thread','user')),
        match_candidates TEXT NOT NULL DEFAULT '[]',
        reviewed_at REAL,
        ai_status TEXT NOT NULL DEFAULT 'none' CHECK (ai_status IN ('none','done','failed')),
        ai_result TEXT,
        ai_error TEXT,
        ai_attempts INTEGER NOT NULL DEFAULT 0,
        created_at REAL NOT NULL, updated_at REAL NOT NULL
    );
    CREATE UNIQUE INDEX gmail_messages_uniq ON gmail_messages(user_id, gmail_id);
    CREATE INDEX gmail_messages_list ON gmail_messages(user_id, job_related, received_at);
    CREATE INDEX gmail_messages_thread ON gmail_messages(user_id, thread_id);
    CREATE INDEX gmail_messages_referral ON gmail_messages(referral_id);
    CREATE TABLE gmail_message_events (
        id INTEGER PRIMARY KEY,
        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        message_id INTEGER NOT NULL REFERENCES gmail_messages(id) ON DELETE CASCADE,
        at REAL NOT NULL,
        kind TEXT NOT NULL,
        meta TEXT NOT NULL DEFAULT '{}'      -- small facts only (from/to category or referral); never email text
    );
    CREATE INDEX gmail_message_events_msg ON gmail_message_events(message_id, at);
    """,
    # 7: how many days back the mailbox has been read (1 month .. 1 year, chosen by the user)
    "ALTER TABLE gmail_sync ADD COLUMN covered_days INTEGER NOT NULL DEFAULT 0",
    # 8: where the period scan stands (Gmail page token, period, progress), so it resumes after a restart
    """
    ALTER TABLE gmail_sync ADD COLUMN scan_days INTEGER;
    ALTER TABLE gmail_sync ADD COLUMN scan_token TEXT;
    ALTER TABLE gmail_sync ADD COLUMN scan_before REAL;
    ALTER TABLE gmail_sync ADD COLUMN scan_head TEXT;
    ALTER TABLE gmail_sync ADD COLUMN scan_seen INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE gmail_sync ADD COLUMN scan_estimate INTEGER;
    ALTER TABLE gmail_sync ADD COLUMN scan_cut REAL;
    """,
    # 9: when an email set aside as unrelated was re-read by the targeted re-check (also its resume point)
    "ALTER TABLE gmail_messages ADD COLUMN rechecked_at REAL",
    # 10: Referral Intelligence (Phase 6). Built ONLY from emails already stored by the inbox; nothing is sent.
    # A contact is one email address per user; a conversation is one Gmail thread. Separate from the Referral
    # Assist tables (referrals*), which hold jobs the user tracks by hand.
    """
    CREATE TABLE referral_contacts (
        id INTEGER PRIMARY KEY,
        user_id INTEGER NOT NULL REFERENCES users(id),
        email TEXT NOT NULL,
        name TEXT,
        company TEXT,
        role TEXT,
        first_seen_at REAL NOT NULL, last_seen_at REAL NOT NULL,
        created_at REAL NOT NULL, updated_at REAL NOT NULL
    );
    CREATE UNIQUE INDEX referral_contacts_email ON referral_contacts(user_id, email);

    CREATE TABLE referral_conversations (
        id INTEGER PRIMARY KEY,
        user_id INTEGER NOT NULL REFERENCES users(id),
        thread_id TEXT NOT NULL,
        contact_id INTEGER REFERENCES referral_contacts(id) ON DELETE SET NULL,
        company TEXT, job_title TEXT, req_id TEXT, job_url TEXT,
        status TEXT NOT NULL CHECK (status IN ('draft','request_sent','awaiting_response','response_received',
            'resume_requested','referral_promised','referral_submitted','declined','followup_needed')),
        status_override TEXT CHECK (status_override IS NULL OR status_override IN ('draft','request_sent',
            'awaiting_response','response_received','resume_requested','referral_promised','referral_submitted',
            'declined','followup_needed')),
        needs_review INTEGER NOT NULL DEFAULT 0, review_reason TEXT, reviewed_at REAL,
        started_at REAL NOT NULL, last_activity_at REAL NOT NULL, last_response_at REAL,
        created_at REAL NOT NULL, updated_at REAL NOT NULL
    );
    CREATE UNIQUE INDEX referral_conversations_thread ON referral_conversations(user_id, thread_id);
    CREATE INDEX referral_conversations_user ON referral_conversations(user_id, last_activity_at);

    CREATE TABLE referral_conversation_events (
        id INTEGER PRIMARY KEY,
        conversation_id INTEGER NOT NULL REFERENCES referral_conversations(id) ON DELETE CASCADE,
        message_id INTEGER REFERENCES gmail_messages(id) ON DELETE SET NULL,
        gmail_id TEXT NOT NULL,
        at REAL NOT NULL,
        kind TEXT NOT NULL,
        from_you INTEGER NOT NULL DEFAULT 0,
        evidence TEXT NOT NULL DEFAULT ''
    );
    CREATE UNIQUE INDEX referral_events_msg ON referral_conversation_events(conversation_id, gmail_id);

    CREATE TABLE referral_status_history (
        id INTEGER PRIMARY KEY,
        conversation_id INTEGER NOT NULL REFERENCES referral_conversations(id) ON DELETE CASCADE,
        at REAL NOT NULL,
        from_status TEXT, to_status TEXT NOT NULL,
        source TEXT NOT NULL CHECK (source IN ('emails','user','time'))
    );
    CREATE INDEX referral_history_conv ON referral_status_history(conversation_id, at, id);

    CREATE TABLE referral_prefs (
        user_id INTEGER PRIMARY KEY REFERENCES users(id),
        followup_days INTEGER NOT NULL DEFAULT 7 CHECK (followup_days BETWEEN 1 AND 60)
    );
    """,
    # 11: Referral Outreach (Phase 7). Drafts live only in Landed; an email is sent only by the user's own
    # approve-then-send presses (see outreach.py). Bodies are stored for review; events never hold body text.
    """
    CREATE TABLE outreach_drafts (
        id INTEGER PRIMARY KEY,
        user_id INTEGER NOT NULL REFERENCES users(id),
        conversation_id INTEGER REFERENCES referral_conversations(id) ON DELETE SET NULL,
        referral_id INTEGER REFERENCES referrals(id) ON DELETE SET NULL,
        kind TEXT NOT NULL CHECK (kind IN ('request','followup')),
        thread_id TEXT,
        reply_to_gmail_id TEXT,
        to_addr TEXT NOT NULL DEFAULT '',
        subject TEXT NOT NULL DEFAULT '',
        body TEXT NOT NULL DEFAULT '',
        status TEXT NOT NULL CHECK (status IN ('draft','approved','sending','sent','failed','unknown','discarded')),
        approved_hash TEXT, approved_at REAL,
        idempotency_key TEXT NOT NULL,
        attempted_at REAL, sent_at REAL, gmail_id TEXT, sent_thread_id TEXT,
        error TEXT,
        created_at REAL NOT NULL, updated_at REAL NOT NULL
    );
    CREATE UNIQUE INDEX outreach_drafts_key ON outreach_drafts(idempotency_key);
    CREATE INDEX outreach_drafts_user ON outreach_drafts(user_id, updated_at);

    CREATE TABLE outreach_events (
        id INTEGER PRIMARY KEY,
        draft_id INTEGER NOT NULL REFERENCES outreach_drafts(id) ON DELETE CASCADE,
        at REAL NOT NULL,
        kind TEXT NOT NULL,
        detail TEXT NOT NULL DEFAULT ''
    );
    CREATE INDEX outreach_events_draft ON outreach_events(draft_id, at, id);
    """,
    # 12: Career Intelligence (Phase 9). New tables only: actions to take, status SUGGESTIONS (applied only when the
    # user accepts), local labels over derived applications, and the weekly in-app summary. No existing row changes.
    """
    CREATE TABLE intel_actions (
        id INTEGER PRIMARY KEY,
        user_id INTEGER NOT NULL REFERENCES users(id),
        kind TEXT NOT NULL,
        target_type TEXT NOT NULL CHECK (target_type IN ('application','conversation')),
        target_key TEXT NOT NULL,
        anchor_message_id INTEGER,
        title TEXT NOT NULL DEFAULT '',
        reason TEXT NOT NULL DEFAULT '',
        evidence TEXT NOT NULL DEFAULT '',
        priority INTEGER NOT NULL DEFAULT 50,
        state TEXT NOT NULL CHECK (state IN ('open','done','dismissed','snoozed','resolved')),
        snoozed_until REAL,
        draft_id INTEGER REFERENCES outreach_drafts(id) ON DELETE SET NULL,
        created_at REAL NOT NULL, updated_at REAL NOT NULL, resolved_at REAL
    );
    CREATE UNIQUE INDEX intel_actions_key ON intel_actions(user_id, kind, target_key);

    CREATE TABLE intel_suggestions (
        id INTEGER PRIMARY KEY,
        user_id INTEGER NOT NULL REFERENCES users(id),
        target_type TEXT NOT NULL CHECK (target_type IN ('tracker_job','conversation')),
        target_id INTEGER NOT NULL,
        from_status TEXT NOT NULL,
        to_status TEXT NOT NULL,
        evidence TEXT NOT NULL DEFAULT '',
        message_id INTEGER,
        evidence_at REAL,
        state TEXT NOT NULL CHECK (state IN ('open','accepted','dismissed','stale')),
        created_at REAL NOT NULL, resolved_at REAL
    );
    CREATE UNIQUE INDEX intel_suggestions_key ON intel_suggestions(user_id, target_type, target_id, to_status);

    CREATE TABLE intel_labels (
        user_id INTEGER NOT NULL REFERENCES users(id),
        app_key TEXT NOT NULL,
        anchor_message_id INTEGER,
        label TEXT NOT NULL CHECK (label IN ('closed_no_reply')),
        created_at REAL NOT NULL,
        PRIMARY KEY (user_id, app_key)
    );

    CREATE TABLE intel_digests (
        user_id INTEGER NOT NULL REFERENCES users(id),
        week TEXT NOT NULL,
        counts TEXT NOT NULL,
        created_at REAL NOT NULL,
        PRIMARY KEY (user_id, week)
    );
    """,
    # 13: recruiter & hiring contact intelligence (C0/C1). New tables only; nothing existing changes.
    """
    CREATE TABLE contact_companies (
        id INTEGER PRIMARY KEY,
        user_id INTEGER NOT NULL REFERENCES users(id),
        domain TEXT NOT NULL,
        name TEXT,
        domain_source TEXT NOT NULL,
        domain_evidence TEXT,
        created_at REAL NOT NULL,
        updated_at REAL NOT NULL,
        UNIQUE (user_id, domain)
    );

    CREATE TABLE contacts (
        id INTEGER PRIMARY KEY,
        user_id INTEGER NOT NULL REFERENCES users(id),
        company_id INTEGER NOT NULL REFERENCES contact_companies(id),
        full_name TEXT,
        first_name TEXT,
        last_name TEXT,
        job_title TEXT,
        department TEXT,
        seniority TEXT,
        category TEXT,
        business_email TEXT NOT NULL,
        email_norm TEXT NOT NULL,
        email_status TEXT NOT NULL CHECK (email_status IN ('published', 'provider_found', 'verified', 'unverified', 'invalid')),
        verification_status TEXT,
        verification_date TEXT,
        email_confidence INTEGER,
        email_type TEXT,
        linkedin_url TEXT,
        source_provider TEXT NOT NULL,
        source_urls TEXT NOT NULL DEFAULT '[]',
        discovery_method TEXT NOT NULL,
        first_discovered_at REAL NOT NULL,
        last_checked_at REAL NOT NULL,
        created_at REAL NOT NULL,
        updated_at REAL NOT NULL,
        UNIQUE (user_id, email_norm)
    );
    CREATE INDEX contacts_company ON contacts (company_id);

    CREATE TABLE contact_job_links (
        contact_id INTEGER NOT NULL REFERENCES contacts(id),
        user_id INTEGER NOT NULL REFERENCES users(id),
        app_key TEXT NOT NULL,
        evidence TEXT NOT NULL,
        created_at REAL NOT NULL,
        PRIMARY KEY (contact_id, app_key)
    );

    CREATE TABLE provider_cache (
        provider TEXT NOT NULL,
        cache_key TEXT NOT NULL,
        response TEXT NOT NULL,
        fetched_at REAL NOT NULL,
        PRIMARY KEY (provider, cache_key)
    );

    CREATE TABLE provider_usage (
        id INTEGER PRIMARY KEY,
        provider TEXT NOT NULL,
        operation TEXT NOT NULL,
        user_id INTEGER,
        target TEXT,
        credits REAL NOT NULL DEFAULT 0,
        records INTEGER NOT NULL DEFAULT 0,
        cached INTEGER NOT NULL DEFAULT 0,
        ok INTEGER NOT NULL,
        status TEXT,
        provider_used REAL,
        provider_available REAL,
        created_at REAL NOT NULL
    );
    CREATE INDEX provider_usage_at ON provider_usage (provider, created_at);
    """,
    # 14: C3 — a person can shortlist ("save") a discovered contact. One nullable column; nothing existing changes.
    """
    ALTER TABLE contacts ADD COLUMN saved_at REAL;
    """,
    # 15: 10J — several AI keys per provider (encrypted, write-only) and a per-key usage ledger. New tables only.
    # The ledger never holds prompts, answers, resume or email text: provider, model, feature, counts, timings.
    """
    CREATE TABLE ai_keys (
        id INTEGER PRIMARY KEY,
        provider TEXT NOT NULL CHECK (provider IN ('groq','gemini','openai')),
        label TEXT NOT NULL,
        secret_enc TEXT NOT NULL,
        last4 TEXT NOT NULL,
        model TEXT NOT NULL DEFAULT '',
        status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','disabled','invalid','deleted')),
        priority INTEGER NOT NULL DEFAULT 100,
        daily_requests INTEGER, monthly_requests INTEGER, monthly_tokens INTEGER,
        cooldown_until REAL, fail_streak INTEGER NOT NULL DEFAULT 0,
        last_ok_at REAL, last_error_at REAL, last_error TEXT,
        created_at REAL NOT NULL, updated_at REAL NOT NULL, created_by INTEGER
    );
    CREATE INDEX ai_keys_provider ON ai_keys (provider, status);
    CREATE TABLE ai_usage (
        id INTEGER PRIMARY KEY,
        key_id INTEGER REFERENCES ai_keys(id),
        provider TEXT NOT NULL, model TEXT NOT NULL DEFAULT '', feature TEXT,
        user_id INTEGER,
        state TEXT NOT NULL CHECK (state IN ('pending','ok','failed')),
        category TEXT,
        tokens_in INTEGER, tokens_out INTEGER, measured INTEGER NOT NULL DEFAULT 0,
        est_cost REAL, ms INTEGER, fallback INTEGER NOT NULL DEFAULT 0,
        created_at REAL NOT NULL
    );
    CREATE INDEX ai_usage_key ON ai_usage (key_id, created_at);
    CREATE INDEX ai_usage_at ON ai_usage (created_at);
    CREATE INDEX ai_usage_user ON ai_usage (user_id, created_at);
    """,
    # 16: one file (résumé PDF / DOCX) attached to a referral email draft. Columns only; nothing existing changes.
    """
    ALTER TABLE outreach_drafts ADD COLUMN attach_name TEXT;
    ALTER TABLE outreach_drafts ADD COLUMN attach_type TEXT;
    ALTER TABLE outreach_drafts ADD COLUMN attach_size INTEGER;
    ALTER TABLE outreach_drafts ADD COLUMN attach_sha TEXT;
    ALTER TABLE outreach_drafts ADD COLUMN attach_data BLOB;
    """,
    # 17: where a contact is based, when the contact search says so (it isn't always known). Columns only.
    """
    ALTER TABLE contacts ADD COLUMN country TEXT;
    ALTER TABLE contacts ADD COLUMN city TEXT;
    """,
    # 18: several accounts per data provider (Hunter / Apollo / Headcount Labs), the account on every usage row, and
    # per-person allowance overrides. New tables and nullable columns only; no existing row changes.
    """
    CREATE TABLE provider_accounts (
        id INTEGER PRIMARY KEY,
        provider TEXT NOT NULL CHECK (provider IN ('hunter','apollo','headcount')),
        label TEXT NOT NULL,
        secret_enc TEXT NOT NULL,
        last4 TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','disabled','invalid','deleted')),
        priority INTEGER NOT NULL DEFAULT 100,
        monthly_budget REAL, daily_requests INTEGER,
        cooldown_until REAL, exhausted_until REAL, fail_streak INTEGER NOT NULL DEFAULT 0,
        last_ok_at REAL, last_error_at REAL, last_error TEXT, last_check_at REAL,
        provider_used REAL, provider_available REAL, provider_reset TEXT,
        created_at REAL NOT NULL, updated_at REAL NOT NULL, created_by INTEGER
    );
    CREATE INDEX provider_accounts_p ON provider_accounts (provider, status, priority);
    ALTER TABLE provider_usage ADD COLUMN account_id INTEGER;
    ALTER TABLE provider_usage ADD COLUMN feature TEXT;
    ALTER TABLE provider_usage ADD COLUMN request_id TEXT;
    ALTER TABLE provider_usage ADD COLUMN attempt INTEGER;
    ALTER TABLE provider_usage ADD COLUMN fallback_reason TEXT;
    CREATE INDEX provider_usage_acct ON provider_usage (account_id, created_at);
    CREATE TABLE provider_main_state (provider TEXT PRIMARY KEY, value TEXT NOT NULL, updated_at REAL NOT NULL);
    CREATE TABLE user_quota_overrides (
        user_id INTEGER NOT NULL,
        feature TEXT NOT NULL,
        limit_value INTEGER,
        period TEXT,
        disabled INTEGER NOT NULL DEFAULT 0,
        note TEXT,
        expires_at REAL,
        created_by INTEGER,
        created_at REAL NOT NULL,
        updated_at REAL NOT NULL,
        PRIMARY KEY (user_id, feature)
    );
    """,
]

_migrated: set[str] = set()


def migrate(c: sqlite3.Connection, p: str) -> None:
    if p in _migrated:
        return
    with _lock:
        version = c.execute("PRAGMA user_version").fetchone()[0]
        for i, script in enumerate(MIGRATIONS[version:], start=version + 1):
            c.execute("BEGIN IMMEDIATE")
            try:
                for stmt in _split(script):
                    c.execute(stmt)
                c.execute(f"PRAGMA user_version = {i}")
            except BaseException:
                c.execute("ROLLBACK")
                raise
            c.execute("COMMIT")
        _migrated.add(p)


def _split(script: str) -> list[str]:
    """Split a migration into statements (triggers contain ';' inside BEGIN ... END)."""
    out, buf = [], ""
    for line in script.splitlines():
        if line.strip().startswith("--") or not line.strip():
            continue
        buf += line + "\n"
        if sqlite3.complete_statement(buf):
            out.append(buf.strip())
            buf = ""
    if buf.strip():
        out.append(buf.strip())
    return out
