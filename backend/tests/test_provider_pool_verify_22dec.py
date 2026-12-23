"""22 Dec 2026 verification pass: the scenarios from the final provider-pool brief that the first test file did not cover.
Every provider is faked: no Hunter, Apollo or Headcount credits are used and no real request leaves the machine."""
import threading

import requests

from app.saas import apollo, data_accounts, db
from tests.saas_helpers import client_for, new_user
from tests.test_contacts_apollo_10j import AKEY  # noqa: F401
from tests.test_provider_accounts_22dec import K2, add, both, charged, env, look, member  # noqa: F401
from tests.test_saas_contacts import HKEY, Resp, owner, person  # noqa: F401


def hunter_searches_with(h, key):
    return [k for k in h.searches if k == key]


# ---- provider-level fallback --------------------------------------------------------------------------------------
def test_every_hunter_account_exhausted_goes_to_apollo_and_skips_hunter_next_time(both):
    (u, c), h, a = both
    h.acct[HKEY].update(used=45, available=50)               # 50 - 10 reserve - 45 used: nothing left
    add("hunter", K2, priority=1)
    h.add(K2, used=45, available=50)
    d = look(c).json()
    assert d["found"] == 3 and a.reveals == 3                # Apollo answered
    assert h.searches == []                                  # no paid Hunter search on an exhausted account
    states = {x["id"]: x["state"] for x in data_accounts.account_rows() if x["provider"] == "hunter"}
    assert set(states.values()) == {"exhausted"}
    before = len(h.calls)
    a.fail = Resp(500, {})                                   # keep the fake to its one domain
    look(c, domain="other.com")
    assert len(h.calls) == before                            # marked exhausted: not even asked again this month


def test_all_contact_sources_down_is_neutral_bounded_and_invents_nobody(member):
    m, c, h, a = member
    h.acct[HKEY]["fail"] = requests.Timeout()
    a.fail = Resp(500, {})
    r = look(c)
    body = r.text.lower()
    assert "hunter" not in body and "apollo" not in body     # provider names never reach a user
    assert db.scalar("SELECT COUNT(*) FROM contacts WHERE user_id = ?", (m["id"],)) == 0
    assert len(h.calls) <= 3 and a.searches == 0             # bounded, no retry loop
    assert charged(m["id"]) == 0                             # a failed search does not use the allowance


def test_company_data_provider_is_never_asked_for_people(both, monkeypatch):
    from tests.test_saas_contacts import CKEY, FakeHeadcount
    (u, c), h, a = both
    f = FakeHeadcount()
    monkeypatch.setenv("HEADCOUNT_API_KEY", CKEY)
    monkeypatch.setattr("app.saas.contacts.requests.request", f.request, raising=False)
    h.acct[HKEY]["fail"] = requests.Timeout()
    a.fail = Resp(500, {})
    look(c)
    assert not any("person" in str(x).lower() or "email" in str(x).lower() for x in f.calls)
    assert db.scalar("SELECT COUNT(*) FROM contacts WHERE source_provider = 'headcount'") == 0


def test_second_source_answers_are_cleaned(both):
    (u, c), h, a = both
    h.people = []
    mails = {"p0": "email_not_unlocked@domain.com", "p1": "someone@gmail.com", "p2": "p2.lead@kovaan.com",
             "p3": "p3.lead@kovaan.com", "p4": "not-an-email"}
    a.email_for = lambda pid: mails[pid]
    look(c)
    stored = {r["business_email"] for r in db.all_("SELECT business_email FROM contacts WHERE user_id = ?", (u["id"],))}
    assert stored == {"p2.lead@kovaan.com"}                  # 3 paid reveals max: p3 is never revealed


# ---- user allowance -----------------------------------------------------------------------------------------------
def test_two_simultaneous_searches_cannot_pass_a_limit_of_one(member):
    m, c, h, a = member
    h.per_domain = True
    c2 = client_for(m)
    out = []
    ts = [threading.Thread(target=lambda cl=cl, d=d: out.append(look(cl, domain=d).status_code))
          for cl, d in ((c, "one.com"), (c2, "two.com"))]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert sorted(out) == [200, 429] and charged(m["id"]) == 1


def test_allowances_are_per_person_and_return_next_month(member):
    m, c, h, a = member
    h.per_domain = True
    other = new_user()
    oc = client_for(other)
    assert look(c, domain="a.com").status_code == 200
    assert look(oc, domain="b.com").status_code == 200       # someone else's use does not count against you
    assert look(c, domain="c.com").status_code == 429
    with db.tx() as t:                                       # pretend the month has turned
        t.execute("UPDATE usage_events SET bucket = 'old' WHERE user_id = ?", (m["id"],))
    assert look(c, domain="c.com").status_code == 200


def test_a_person_cannot_change_their_own_limit(member):
    m, c, h, a = member
    assert c.put(f"/admin/users/{m['id']}/quotas", json={"feature": "contact_search", "limit": 999}).status_code in (401, 403)
    assert c.get("/admin/providers").status_code in (401, 403)
    r = c.post("/me/contacts/lookup", json={"domain": "x.com", "limit": 999, "owner": True})
    assert r.status_code in (200, 422, 429)
    assert db.scalar("SELECT COUNT(*) FROM user_quota_overrides WHERE user_id = ?", (m["id"],)) == 0


# ---- ledger -------------------------------------------------------------------------------------------------------
def test_ledger_rows_name_the_user_feature_account_attempt_and_reason(both):
    (u, c), h, a = both
    h.acct[HKEY]["fail"] = requests.Timeout()
    add("hunter", K2, priority=1)
    h.add(K2)
    look(c)
    rows = db.all_("SELECT * FROM provider_usage WHERE cached = 0 ORDER BY id")
    assert rows and all(r["user_id"] == u["id"] and r["feature"] == "contact_search" and r["request_id"] for r in rows)
    assert len({r["request_id"] for r in rows}) == 1
    second = [r for r in rows if r["account_id"] not in (None, 0)]
    assert second and second[0]["attempt"] >= 2 and second[0]["fallback_reason"]


def test_paid_reveals_are_capped_even_when_answers_are_unusable(both):
    (u, c), h, a = both
    h.people = []
    a.email_for = lambda pid: f"{pid}@gmail.com"              # every reveal returns an email Landed discards
    look(c)
    assert a.reveals == 3                                     # never more than apollo_reveals_per_search
    spent = db.scalar("SELECT COALESCE(SUM(credits), 0) FROM provider_usage WHERE provider = 'apollo' AND cached = 0")
    assert spent == 3                                         # returned emails are counted even when discarded


def test_a_refused_second_source_call_is_in_the_ledger(both):
    (u, c), h, a = both
    h.people = []
    a.fail = Resp(403, {})
    look(c)
    row = db.one("SELECT * FROM provider_usage WHERE provider = 'apollo' ORDER BY id DESC LIMIT 1")
    assert row and row["ok"] == 0 and row["status"] == "auth" and row["credits"] == 0
