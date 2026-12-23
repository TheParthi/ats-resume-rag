"""Recruiter & hiring contact intelligence (C0/C1). Every provider call is mocked: no Hunter credits, no Headcount
records, no Apollo, no email."""
import json
import logging
import pathlib
import threading
import time

import pytest
import requests

from app.saas import contacts, db, integrations, settings
from tests.saas_helpers import client_for, new_user, reset_settings
from tests.test_saas_gmail import env as gmail_env  # noqa: F401
from tests.test_saas_inbox import connected_user, g, msg, sent  # noqa: F401

HKEY = "hunterTESTkey0000000000000000000000000001"
CKEY = "hc_live_TESTKEY.secretpart000000000000"
SRC = pathlib.Path(contacts.__file__).read_text(encoding="utf-8")


class Resp:
    def __init__(self, status=200, body=None, headers=None):
        self.status_code, self._body, self.headers = status, body, headers or {}

    def json(self):
        if isinstance(self._body, Exception):
            raise self._body
        return self._body


def person(email, first="Asha", last="Rao", position="Talent Acquisition Lead", dept="hr", **kw):
    return {"value": email, "type": "personal", "confidence": 94, "first_name": first, "last_name": last,
            "position": position, "seniority": "senior", "department": dept, "linkedin": None,
            "sources": [{"domain": "kovaan.com", "uri": "https://kovaan.com/team", "extracted_on": "2026-10-01"}],
            "verification": {"date": "2026-11-01", "status": "valid"}, **kw}


class FakeHunter:
    """Hunter /account + /domain-search. Each non-cached domain search that finds people costs 1 credit."""

    def __init__(self, people=None, available=50.0, used=0.0):
        self.people = people if people is not None else [person("asha.rao@kovaan.com")]
        self.available, self.used = available, used
        self.searches, self.account_calls, self.fail = 0, 0, None
        self.seen_headers = []

    def get(self, url, params=None, headers=None, timeout=None):
        self.seen_headers.append(dict(headers or {}))
        assert "apollo" not in url
        if self.fail:
            f = self.fail
            if isinstance(f, Exception):
                raise f
            return f
        if url.endswith("/account"):
            self.account_calls += 1
            return Resp(200, {"data": {"reset_date": "2027-01-21", "requests": {"credits": {
                "used": self.used, "available": self.available, "remaining": self.available - self.used}}}})
        if url.endswith("/domain-search"):
            self.searches += 1
            if self.people:
                self.used += 1
            return Resp(200, {"data": {"domain": params["domain"], "organization": "Kovaan", "emails": self.people},
                              "meta": {"results": len(self.people)}})
        raise AssertionError(url)


@pytest.fixture
def owner(monkeypatch):
    reset_settings()
    u = new_user()
    monkeypatch.setenv("OWNER_GOOGLE_SUB", u["google_sub"])
    monkeypatch.setenv("HUNTER_API_KEY", HKEY)
    monkeypatch.setenv("HEADCOUNT_API_KEY", CKEY)
    with db.tx() as c:
        for t in ("contact_job_links", "contacts", "contact_companies", "provider_cache", "provider_usage"):
            c.execute(f"DELETE FROM {t}")
    return u, client_for(u)


@pytest.fixture
def hunter(monkeypatch):
    f = FakeHunter()
    monkeypatch.setattr(contacts.requests, "get", f.get)
    return f


def look(c, **kw):
    return c.post("/me/contacts/lookup", json={"domain": "kovaan.com", **kw})


# ---- safety ------------------------------------------------------------------------------------------------------
def test_no_apollo_no_overage_no_sending_in_code():
    for banned in ("apollo.io", "/v1/account/overage\"", "outreach.send(", "_send_http", "gmail.send", "smtplib"):
        assert banned not in SRC, banned


def test_settings_defaults():
    reset_settings()
    s = settings.get("contact_intel")
    assert s["hunter_monthly_cap"] == 40 and s["hunter_reserve"] == 10 and s["cache_days"] == 30 and s["owner_only"] is True
    assert s["headcount_monthly_records"] <= 100000 and s["headcount_daily_requests"] <= 1000


def test_keys_are_registered_as_secret_and_never_returned(owner, monkeypatch):
    u, _ = owner
    assert integrations.KEYS["HUNTER_API_KEY"][2] is True and integrations.KEYS["HEADCOUNT_API_KEY"][2] is True
    for row in integrations.status():
        if row["name"] in ("HUNTER_API_KEY", "HEADCOUNT_API_KEY"):
            assert row["value"] is None
    admin = client_for(u, admin=True)
    body = admin.get("/admin/integrations").text + admin.get("/admin/contacts/usage").text
    assert HKEY not in body and CKEY not in body


# ---- access ----------------------------------------------------------------------------------------------------
def test_signed_out_and_non_owner_are_refused(owner, hunter):
    assert client_for(None).post("/me/contacts/lookup", json={"domain": "kovaan.com"}).status_code in (401, 403)
    other = client_for(new_user())
    assert look(other).status_code == 403
    assert other.get("/me/contacts").status_code == 403
    assert hunter.searches == 0


def test_admin_usage_needs_owner_admin_session(owner):
    assert client_for(new_user()).get("/admin/contacts/usage").status_code in (401, 403)


# ---- C1 Hunter ---------------------------------------------------------------------------------------------------
def test_lookup_stores_real_returned_contacts_with_sources(owner, hunter):
    u, c = owner
    r = look(c)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["found"] == 1 and d["cached"] is False and d["credits_charged"] == 1
    k = d["contacts"][0]
    assert k["email"] == "asha.rao@kovaan.com" and k["title"] == "Talent Acquisition Lead" and k["email_status"] == "verified"
    assert k["source_urls"] == ["https://kovaan.com/team"] and k["source"] == "contact_search" and k["category"] == "recruiting"
    row = db.one("SELECT * FROM contacts WHERE user_id = ?", (u["id"],))
    assert row["discovery_method"] == "hunter_domain_search" and row["company_id"]
    assert db.one("SELECT * FROM contact_companies WHERE user_id = ?", (u["id"],))["domain"] == "kovaan.com"
    assert hunter.seen_headers[0]["X-API-KEY"] == HKEY       # key in a header, never in the URL


def test_repeat_lookup_uses_cache_and_costs_nothing(owner, hunter):
    _, c = owner
    look(c)
    r = look(c).json()
    assert r["cached"] is True and r["credits_charged"] == 0 and hunter.searches == 1
    r = look(c, refresh=True).json()
    assert r["cached"] is False and hunter.searches == 2


def test_dedup_by_email_and_never_delete_on_smaller_result(owner, hunter):
    u, c = owner
    hunter.people = [person("asha.rao@kovaan.com"), person("ravi@kovaan.com", "Ravi", "K", "HR Manager")]
    look(c)
    hunter.people = [person("ASHA.RAO@kovaan.com", position="Senior Talent Partner")]
    look(c, refresh=True)
    rows = db.all_("SELECT * FROM contacts WHERE user_id = ? ORDER BY id", (u["id"],))
    assert len(rows) == 2                                      # Ravi kept; Asha not duplicated
    assert rows[0]["job_title"] == "Senior Talent Partner"


def test_same_name_different_email_is_not_merged(owner, hunter):
    u, c = owner
    hunter.people = [person("asha.rao@kovaan.com"), person("asha.r@kovaan.com")]
    look(c)
    assert db.scalar("SELECT COUNT(*) FROM contacts WHERE user_id = ?", (u["id"],)) == 2


def test_addresses_at_another_domain_are_not_stored(owner, hunter):
    u, c = owner
    hunter.people = [person("someone@gmail.com"), person("x@other.com"), {"value": "not-an-email"}, {"first_name": "No email"}]
    assert look(c).json()["found"] == 0
    assert db.scalar("SELECT COUNT(*) FROM contacts WHERE user_id = ?", (u["id"],)) == 0


def test_missing_fields_are_tolerated(owner, hunter):
    _, c = owner
    hunter.people = [{"value": "talent@kovaan.com"}]
    k = look(c).json()["contacts"][0]
    assert k["email"] == "talent@kovaan.com" and k["name"] is None and k["email_status"] == "provider_found"


def test_empty_result(owner, hunter):
    _, c = owner
    hunter.people = []
    d = look(c).json()
    assert d["found"] == 0 and d["message"] and d["credits_charged"] == 0


@pytest.mark.parametrize("bad", ["not a domain", "gmail.com", "someone@gmail.com", "boards.greenhouse.io", "jobs.lever.co",
                                 "linkedin.com", "myworkdayjobs.com"])
def test_invalid_or_unusable_domains_are_refused_without_a_call(owner, hunter, bad):
    _, c = owner
    assert c.post("/me/contacts/lookup", json={"domain": bad}).status_code == 422
    assert hunter.searches == 0 and hunter.account_calls == 0


def test_domain_normalization():
    assert contacts.normalize_domain("https://www.Careers.Kovaan.co.in/jobs?x=1") == "kovaan.co.in"
    assert contacts.normalize_domain("hr@mail.kovaan.com") == "kovaan.com"
    assert contacts.normalize_domain("kovaan") is None


def test_timeout_auth_and_rate_limit_are_plain_errors(owner, hunter):
    _, c = owner
    hunter.fail = requests.Timeout("https://api.hunter.io/v2/account?api_key=" + HKEY)
    r = look(c)
    assert r.status_code == 504 and HKEY not in r.text and "hunter.io" not in r.text
    hunter.fail = Resp(401, {})
    assert look(c).status_code == 502
    hunter.fail = Resp(429, {})
    assert look(c).status_code == 429


def test_rate_limit_on_search_keeps_stored_contacts(owner, hunter):
    u, c = owner
    look(c)
    real = hunter.get

    def flaky(url, **kw):
        return Resp(429, {}) if url.endswith("/domain-search") else real(url, **kw)
    hunter_get = flaky
    import app.saas.contacts as m
    m.requests.get = hunter_get
    try:
        assert look(c, refresh=True).status_code == 429
    finally:
        m.requests.get = real
    assert db.scalar("SELECT COUNT(*) FROM contacts WHERE user_id = ?", (u["id"],)) == 1


def test_cap_reached_blocks_before_any_search(owner, hunter):
    _, c = owner
    hunter.used = 40.0                 # 50 available, 10 reserve, cap 40 -> nothing left
    r = look(c)
    assert r.status_code == 429 and r.json()["detail"]["code"] == "cap_reached"
    assert hunter.searches == 0


def test_reserve_applies_when_provider_allowance_is_small(owner, hunter):
    _, c = owner
    hunter.available, hunter.used = 25.0, 15.0   # limit = min(40, 25-10) = 15 -> used up
    assert look(c).status_code == 429 and hunter.searches == 0


def test_admin_cap_change_is_honoured(owner, hunter):
    _, c = owner
    s = settings.get("contact_intel")
    settings.put("contact_intel", {**s, "hunter_monthly_cap": 1}, None)
    assert look(c).status_code == 200
    assert look(c, refresh=True).status_code == 429 and hunter.searches == 1


def test_usage_unknown_means_no_search(owner, hunter):
    _, c = owner
    hunter.fail = Resp(200, ValueError("bad json"))
    assert look(c).status_code == 502 and hunter.searches == 0


def test_concurrent_requests_cannot_pass_the_cap(owner, hunter):
    _, c = owner
    hunter.used = 39.0                 # exactly one credit left
    slow = hunter.get

    def delayed(url, **kw):
        if url.endswith("/domain-search"):
            time.sleep(0.2)
        return slow(url, **kw)
    contacts.requests.get = delayed
    codes = []
    try:
        ts = [threading.Thread(target=lambda d=d: codes.append(c.post("/me/contacts/lookup",
              json={"domain": d}).status_code)) for d in ("kovaan.com", "zentro.io", "orbit.com")]
        [t.start() for t in ts]
        [t.join() for t in ts]
    finally:
        contacts.requests.get = slow
    assert hunter.searches == 1 and codes.count(200) == 1 and codes.count(429) == 2


def test_usage_ledger_records_credits_and_cache(owner, hunter):
    _, c = owner
    look(c)
    look(c)
    rows = db.all_("SELECT * FROM provider_usage WHERE provider = 'hunter' ORDER BY id")
    assert [(r["credits"], r["cached"]) for r in rows] == [(1.0, 0), (0.0, 1)]
    assert rows[0]["provider_used"] == 1.0 and rows[0]["provider_available"] == 50.0
    p = c.get("/me/contacts/providers").json()
    assert p["hunter"]["credits_this_month"] == 1 and p["apollo"]["enabled"] is False


def test_key_never_logged(owner, hunter, caplog):
    _, c = owner
    caplog.set_level(logging.DEBUG)
    hunter.fail = requests.ConnectionError("https://api.hunter.io/v2/account?api_key=" + HKEY)
    look(c)
    hunter.fail = None
    look(c)
    assert HKEY not in caplog.text and CKEY not in caplog.text


# ---- application-based lookups -----------------------------------------------------------------------------------
@pytest.fixture
def app_box(gmail_env, g, monkeypatch):
    reset_settings()
    u, c = connected_user(gmail_env)
    monkeypatch.setenv("OWNER_GOOGLE_SUB", u["google_sub"])
    monkeypatch.setenv("HUNTER_API_KEY", HKEY)
    with db.tx() as x:
        for t in ("contact_job_links", "contacts", "contact_companies", "provider_cache", "provider_usage"):
            x.execute(f"DELETE FROM {t}")
    now = time.time()
    g.add(sent("p1", "Application for Backend Engineer", "Dear team,\nPlease find my resume for the Backend Engineer role at Kovaan.",
               to="asha.rao@kovaan.com", thread="t-k", at=now - 12 * 86400),
          msg("b1", "Application received", "Thanks for applying to the Data Analyst role at Zentro.",
              sender="Zentro <no-reply@greenhouse.io>", thread="t-z", at=now - 3 * 86400))
    assert c.post("/me/inbox/sync").status_code == 200
    from app.saas import inbox
    return u, c, inbox.applications(u["id"])


def test_lookup_from_application_uses_its_email_domain_and_links_with_evidence(app_box, hunter):
    u, c, apps = app_box
    a = next(x for x in apps if "Kovaan" in (x.get("company") or "") or "Backend" in (x.get("job_title") or ""))
    r = c.post("/me/contacts/lookup", json={"app_key": a["key"]})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["domain"] == "kovaan.com" and d["domain_source"] == "application_emails" and d["linked_to_application"] == 1
    link = db.one("SELECT * FROM contact_job_links WHERE user_id = ?", (u["id"],))
    assert link["app_key"] == a["key"] and "appears in the application" in link["evidence"]


def test_application_known_only_through_a_hiring_system_needs_a_typed_domain(app_box, hunter):
    _, c, apps = app_box
    a = next(x for x in apps if "Zentro" in (x.get("company") or "") or "Data Analyst" in (x.get("job_title") or ""))
    r = c.post("/me/contacts/lookup", json={"app_key": a["key"]})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "domain_needed"
    assert hunter.searches == 0


def test_no_link_without_evidence(app_box, hunter):
    u, c, apps = app_box
    hunter.people = [person("ravi@kovaan.com", "Ravi", "K", "HR Manager")]
    a = next(x for x in apps if "Kovaan" in (x.get("company") or "") or "Backend" in (x.get("job_title") or ""))
    d = c.post("/me/contacts/lookup", json={"app_key": a["key"]}).json()
    assert d["found"] == 1 and d["linked_to_application"] == 0


def test_lookup_does_not_change_application_or_mail_records(app_box, hunter):
    u, c, apps = app_box
    before = [db.all_(f"SELECT * FROM {t} ORDER BY rowid") for t in ("gmail_messages", "referrals")]
    a = apps[0]
    c.post("/me/contacts/lookup", json={"app_key": a["key"]})
    c.post("/me/contacts/lookup", json={"domain": "kovaan.com"})
    assert [db.all_(f"SELECT * FROM {t} ORDER BY rowid") for t in ("gmail_messages", "referrals")] == before


def test_account_deletion_removes_contacts(owner, hunter, monkeypatch):
    u, c = owner
    look(c)
    other = new_user()
    oc = client_for(other)
    monkeypatch.setenv("OWNER_GOOGLE_SUB", other["google_sub"])   # the owner account itself can't be deleted
    r = c.post("/me/delete", json={"confirm": "DELETE MY ACCOUNT"})
    assert r.status_code == 200, r.text
    assert db.scalar("SELECT COUNT(*) FROM contacts WHERE user_id = ?", (u["id"],)) == 0
    assert db.scalar("SELECT COUNT(*) FROM provider_usage WHERE user_id = ?", (u["id"],)) == 0
    assert oc is not None


# ---- C0 Headcount Labs ------------------------------------------------------------------------------------------
JOB = {"job_id": "j1", "company_id": "c1", "employer_name": "Kovaan", "title": {"state": "known", "value": "Backend Engineer"},
       "work_arrangement": {"state": "known", "value": "hybrid"},
       "locations": [{"state": "known", "value": {"city": "Chennai", "region": "TN", "country": "IN"}}],
       "postings": [{"source": "greenhouse", "posting_url": {"state": "known", "value": "https://job-boards.greenhouse.io/kovaan/jobs/1"},
                     "application_url": {"state": "source_omitted"}, "attribution": {"required": False, "text": None, "link": None},
                     "hiring_team": [{"role": "Recruiter", "title": "Technical Recruiter"}]}]}


class FakeHeadcount:
    def __init__(self):
        self.calls, self.status = [], 200

    def request(self, method, url, params=None, json=None, timeout=None, headers=None):
        assert "overage" not in url and "apollo" not in url
        self.calls.append((method, url, params, json))
        h = {"X-Data-Records-Charged": "0", "X-Data-Records-Used": "5", "X-Data-Records-Limit": "100000"}
        if url.endswith("/count"):
            return Resp(self.status, {"count": 420245, "snapshot_watermark": "2026-12-21T08:50:58Z"}, h)
        data = [JOB, dict(JOB), {**JOB, "job_id": "j2"}]
        h["X-Data-Records-Charged"] = str(len(data))
        return Resp(self.status, {"data": data, "total": 3}, h)


@pytest.fixture
def hc(monkeypatch):
    f = FakeHeadcount()
    monkeypatch.setattr(contacts.requests, "request", f.request)
    return f


def test_headcount_jobs_are_normalized_deduped_and_attributed(owner, hc):
    _, c = owner
    r = c.post("/me/contacts/jobs", json={"company": "Kovaan"})
    assert r.status_code == 200, r.text
    d = r.json()
    assert len(d["jobs"]) == 1                            # same job id / same company+title+place once
    j = d["jobs"][0]
    assert j["title"] == "Backend Engineer" and j["locations"] == ["Chennai, TN, IN"] and j["apply_url"] is None
    assert j["url"].startswith("https://job-boards.greenhouse.io") and j["hiring_team_roles"][0]["title"] == "Technical Recruiter"
    assert d["attribution"]["text"] == "Data: Headcount Labs" and j["attribution"]["text"] == "Data: Headcount Labs"


def test_headcount_employer_name_as_field_state():
    j = contacts.normalize_job({**JOB, "employer_name": {"state": "known", "value": "Freshworks"}})
    assert j["company"] == "Freshworks"
    assert contacts.normalize_job({**JOB, "employer_name": {"state": "source_omitted"}, "company": None})["company"] is None


def test_headcount_records_are_counted_and_cached(owner, hc):
    _, c = owner
    c.post("/me/contacts/jobs", json={"company": "Kovaan"})
    c.post("/me/contacts/jobs", json={"company": "Kovaan"})
    assert len([x for x in hc.calls if x[1].endswith("/search")]) == 1
    assert db.scalar("SELECT SUM(records) FROM provider_usage WHERE provider = 'headcount'") == 3


def test_headcount_count_is_free_and_works(owner, hc):
    _, c = owner
    d = c.get("/me/contacts/jobs/count?country=IN").json()
    assert d["count"] == 420245 and d["attribution"] == "Data: Headcount Labs"


def test_headcount_record_cap_and_daily_cap(owner, hc):
    _, c = owner
    s = settings.get("contact_intel")
    settings.put("contact_intel", {**s, "headcount_monthly_records": 20}, None)
    contacts.record_usage("headcount", "/v1/jobs/search", None, "x", records=15)
    assert c.post("/me/contacts/jobs", json={"company": "Zed"}).status_code == 429
    settings.put("contact_intel", {**s, "headcount_daily_requests": 1}, None)
    assert c.post("/me/contacts/jobs", json={"company": "Other"}).status_code == 429
    assert not [x for x in hc.calls if x[1].endswith("/search")]


def test_headcount_failure_is_reported(owner, hc):
    _, c = owner
    hc.status = 429
    assert c.post("/me/contacts/jobs", json={"company": "Kovaan"}).status_code == 429
    hc.status = 500
    assert c.post("/me/contacts/jobs", json={"company": "Other Co"}).status_code == 502


def test_migration_13_adds_tables_only():
    assert len(db.MIGRATIONS) >= 13
    script = db.MIGRATIONS[12]
    assert "DROP" not in script.upper() and "ALTER" not in script.upper() and "DELETE" not in script.upper()
    for t in ("contact_companies", "contacts", "contact_job_links", "provider_cache", "provider_usage"):
        assert f"CREATE TABLE {t}" in script
