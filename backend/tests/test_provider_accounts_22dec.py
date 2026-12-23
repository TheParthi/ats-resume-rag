"""22 Dec 2026: several accounts per data provider, account + provider fallback, usage tagging, user quotas.
Every provider is faked: no Hunter credits, no Apollo credits, no Headcount records are used."""
import json
import threading
import time

import pytest

from app.saas import apollo, contacts, data_accounts, db, entitlements, settings
from tests.saas_helpers import client_for, new_user
from tests.test_contacts_apollo_10j import AKEY, FakeApollo
from tests.test_saas_contacts import HKEY, Resp, owner, person  # noqa: F401

K2 = "hunterTESTkey0000000000000000000000000002"
K3 = "hunterTESTkey0000000000000000000000000003"
A2 = "apollo_TEST_key_0000000000000002"


class MultiHunter:
    """Hunter faked per API key: each key is its own account with its own balance (or failure)."""

    def __init__(self):
        self.acct = {}
        self.searches = []                       # the key each domain search used
        self.calls = []                          # every request: (key, path)
        self.people = [person("asha.rao@kovaan.com")]
        self.per_domain = False                  # True: 3 recruiters at whatever domain is searched

    def add(self, key, used=0.0, available=50.0, fail=None):
        self.acct[key] = {"used": used, "available": available, "fail": fail}

    def get(self, url, params=None, headers=None, timeout=None):
        key = (headers or {}).get("X-API-KEY")
        self.calls.append((key, url.rsplit("/", 1)[-1]))
        a = self.acct[key]
        if a["fail"] is not None:
            if isinstance(a["fail"], Exception):
                raise a["fail"]
            return a["fail"]
        if url.endswith("/account"):
            return Resp(200, {"data": {"reset_date": "2027-01-21", "requests": {"credits": {
                "used": a["used"], "available": a["available"]}}}})
        if url.endswith("/domain-search"):
            self.searches.append(key)
            people = [person(f"r{i}@{params['domain']}", first=f"R{i}") for i in range(3)] if self.per_domain else self.people
            if people:
                a["used"] += 1
            return Resp(200, {"data": {"domain": params["domain"], "organization": "Kovaan", "emails": people}})
        raise AssertionError(url)


@pytest.fixture
def env(monkeypatch, owner):  # noqa: F811
    h = MultiHunter()
    h.add(HKEY)
    monkeypatch.setattr(contacts.requests, "get", h.get)
    monkeypatch.delenv("APOLLO_API_KEY", raising=False)
    with db.tx() as c:
        for t in ("provider_accounts", "provider_main_state", "user_quota_overrides", "usage_events"):
            c.execute(f"DELETE FROM {t}")
    settings.put("data_providers", {**settings.get("data_providers"),
                                    "multi_account_confirmed": {"hunter": True, "apollo": True, "headcount": True},
                                    "backoff_seconds": 0}, None)
    yield owner, h
    with db.tx() as c:                                         # leave no accounts behind for other test files
        for t in ("provider_accounts", "provider_main_state", "user_quota_overrides"):
            c.execute(f"DELETE FROM {t}")


def look(c, domain="kovaan.com", **kw):
    return c.post("/me/contacts/lookup", json={"domain": domain, **kw})


def add(provider, key, **kw):
    return data_accounts.add_account(provider, f"{provider} {key[-1]}", key, **kw)


# ---- account selection --------------------------------------------------------------------------------------------
def test_main_key_is_used_first(env):
    (u, c), h = env
    add("hunter", K2, priority=1)
    assert look(c).status_code == 200
    assert h.searches == [HKEY]


def test_exhausted_main_key_moves_to_the_next_account_and_is_marked(env):
    (u, c), h = env
    h.acct[HKEY].update(used=40, available=50)          # 50 - reserve 10 - 40 = 0 left on this account
    h.add(K2)
    add("hunter", K2, priority=1)
    d = look(c).json()
    assert d["found"] == 1 and h.searches == [K2]
    rows = {a["id"]: a for a in data_accounts.account_rows() if a["provider"] == "hunter"}
    assert rows[0]["state"] == "exhausted" and rows[0]["exhausted_until"] > time.time()
    usage = db.one("SELECT account_id, attempt, fallback_reason, request_id, feature FROM provider_usage "
                   "WHERE provider = 'hunter' AND credits > 0")
    assert usage["account_id"] and usage["attempt"] == 2 and usage["fallback_reason"] == "account_exhausted"
    assert usage["feature"] == "contact_search" and usage["request_id"]


def test_disabled_and_invalid_accounts_are_skipped(env):
    (u, c), h = env
    h.acct[HKEY]["fail"] = Resp(401, {})
    a2 = add("hunter", K2, priority=1)
    h.add(K2)
    h.add(K3)
    add("hunter", K3, priority=2)
    data_accounts.update_account(a2, {"status": "disabled"})
    assert look(c).json()["found"] == 1
    assert h.searches == [K3]
    states = {a["label"]: a["state"] for a in data_accounts.account_rows() if a["provider"] == "hunter"}
    assert states["Main key (Admin › API keys)"] == "invalid" and states["hunter 2"] == "disabled"


def test_rate_limited_account_cools_down_then_recovers(env):
    (u, c), h = env
    h.acct[HKEY]["fail"] = Resp(429, {})
    h.add(K2)
    add("hunter", K2, priority=1)
    look(c)
    assert h.searches == [K2]
    st = {a["id"]: a for a in data_accounts.account_rows() if a["provider"] == "hunter"}[0]
    assert st["state"] == "cooling_down"
    h.acct[HKEY]["fail"] = None
    with db.tx() as cx:                                    # the cool-down has passed
        data_accounts._save_main(cx, "hunter", {"cooldown_until": time.time() - 1})
    look(c, domain="other.com")
    assert h.searches[-1] == HKEY


def test_every_account_exhausted_is_a_neutral_error(env):
    (u, c), h = env
    h.acct[HKEY].update(used=40)
    h.add(K2, used=40)
    add("hunter", K2, priority=1)
    r = look(c)
    assert r.status_code == 429
    body = r.text.lower()
    assert "hunter" not in body and "apollo" not in body
    assert h.searches == []


def test_month_reset_makes_an_exhausted_account_eligible_again(env):
    (u, c), h = env
    add("hunter", K2, priority=1)
    h.add(K2)
    with db.tx() as cx:
        data_accounts._save_main(cx, "hunter", {"exhausted_until": time.time() - 1})   # last month's mark
    look(c)
    assert h.searches == [HKEY]


def test_second_account_needs_the_owners_terms_confirmation(env):
    (u, c), h = env
    settings.put("data_providers", {**settings.get("data_providers"),
                                    "multi_account_confirmed": {"hunter": False, "apollo": False, "headcount": False}}, None)
    h.acct[HKEY].update(used=40)
    h.add(K2)
    add("hunter", K2, priority=1)
    assert look(c).status_code == 429 and h.searches == []
    assert [a["state"] for a in data_accounts.account_rows() if a["provider"] == "hunter"][1] == "not_confirmed"


def test_a_replacement_for_a_refused_main_key_is_allowed_without_confirmation(env):
    (u, c), h = env
    settings.put("data_providers", {**settings.get("data_providers"),
                                    "multi_account_confirmed": {"hunter": False, "apollo": False, "headcount": False}}, None)
    with db.tx() as cx:
        data_accounts._save_main(cx, "hunter", {"status": "invalid"})
    h.add(K2)
    add("hunter", K2, priority=1)
    assert look(c).json()["found"] == 1 and h.searches == [K2]


def test_account_budget_is_respected(env):
    (u, c), h = env
    h.add(K2)
    h.add(K3)
    with db.tx() as cx:
        data_accounts._save_main(cx, "hunter", {"status": "disabled"})
    add("hunter", K2, priority=1, monthly_budget=1)
    add("hunter", K3, priority=2)
    look(c)
    look(c, domain="second.com")
    assert h.searches == [K2, K3]                           # K2's budget of 1 credit was used by the first search


def test_a_temporary_failure_never_marks_an_account_exhausted(env):
    (u, c), h = env
    import requests
    h.acct[HKEY]["fail"] = requests.Timeout()
    h.add(K2)
    add("hunter", K2, priority=1)
    look(c)
    main = {a["id"]: a for a in data_accounts.account_rows() if a["provider"] == "hunter"}[0]
    assert main["exhausted_until"] is None and main["state"] == "ready"


def test_attempts_are_bounded(env):
    (u, c), h = env
    settings.put("data_providers", {**settings.get("data_providers"), "max_accounts_per_request": 2}, None)
    h.acct[HKEY]["fail"] = Resp(500, {})
    for i, k in enumerate((K2, K3), 1):
        h.add(k, fail=Resp(500, {}))
        add("hunter", k, priority=i)
    look(c)
    assert len({k for k, _ in h.calls}) == 2                  # only 2 of the 3 accounts were tried


def test_concurrent_requests_cannot_overspend_an_account_budget(env, monkeypatch):
    (u, c), h = env
    with db.tx() as cx:
        data_accounts._save_main(cx, "hunter", {"status": "disabled"})
    add("hunter", K2, priority=1, monthly_budget=1)
    h.add(K2)
    out = []

    def go(i):
        out.append(look(client_for(u), domain=f"site{i}.com").status_code)
    ts = [threading.Thread(target=go, args=(i,)) for i in range(4)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert len(h.searches) == 1 and sorted(out).count(200) == 1


# ---- provider fallback ---------------------------------------------------------------------------------------------
@pytest.fixture
def both(env, monkeypatch):
    (u, c), h = env
    a = FakeApollo()
    monkeypatch.setattr(apollo.requests, "post", a.post)
    monkeypatch.setenv("APOLLO_API_KEY", AKEY)
    return (u, c), h, a


def test_good_first_answer_never_spends_the_second_source(both):
    (u, c), h, a = both
    h.people = [person(f"r{i}@kovaan.com", first=f"R{i}") for i in range(3)]
    look(c)
    assert a.searches == 0 and a.reveals == 0


def test_first_source_down_uses_the_second(both):
    (u, c), h, a = both
    import requests
    h.acct[HKEY]["fail"] = requests.Timeout()
    d = look(c).json()
    assert d["found"] == 3 and a.reveals == 3
    req = {r["request_id"] for r in db.all_("SELECT request_id FROM provider_usage")}
    assert len(req) == 1                                     # one user operation, one request id across sources


def test_order_can_put_the_second_source_first(both):
    (u, c), h, a = both
    settings.put("data_providers", {**settings.get("data_providers"), "contact_order": ["apollo", "hunter"]}, None)
    look(c)
    assert a.searches == 1 and h.searches == []              # 3 relevant people found: Hunter not needed


def test_apollo_accounts_fall_back_too(both, monkeypatch):
    (u, c), h, a = both
    h.people = []
    calls = []
    orig = a.post

    def post(url, params=None, headers=None, timeout=None):
        calls.append(headers["x-api-key"])
        if headers["x-api-key"] == AKEY and url.endswith("/people/match"):
            return Resp(402, {})                              # account 1 out of credits
        return orig(url, params=params, headers=headers, timeout=timeout)
    monkeypatch.setattr(apollo.requests, "post", post)
    add("apollo", A2, priority=1)
    d = look(c).json()
    assert d["found"] == 3 and A2 in calls
    main = [x for x in data_accounts.account_rows() if x["provider"] == "apollo" and x["id"] == 0][0]
    assert main["state"] == "exhausted"


def test_company_data_provider_can_never_be_a_contact_source():
    with pytest.raises(Exception):
        settings.put("data_providers", {**settings.get("data_providers"), "contact_order": ["hunter", "headcount"]}, None)


# ---- user quota -------------------------------------------------------------------------------------------------------
@pytest.fixture
def member(both):
    (u, c), h, a = both
    settings.put("contact_intel", {**settings.get("contact_intel"), "owner_only": False}, None)
    tiers = settings.get("tiers")
    tiers["free"]["contact_search"] = {"enabled": True, "limit": 1, "period": "month", "custom_days": None}
    settings.put("tiers", tiers, None)
    m = new_user()
    return m, client_for(m), h, a


def charged(uid):
    return db.scalar("SELECT COUNT(*) FROM usage_events WHERE user_id = ? AND feature = 'contact_search' "
                     "AND status = 'committed'", (uid,))


def test_one_search_is_charged_once_even_across_two_sources(member):
    m, c, h, a = member
    h.people = [person("x@kovaan.com", position="Employer", dept=None)]
    assert look(c).status_code == 200
    assert h.searches and a.reveals >= 1 and charged(m["id"]) == 1


def test_saved_answers_are_free_and_still_work_after_the_allowance(member):
    m, c, h, a = member
    owner_c = client_for(new_user())  # noqa: F841 (just another account)
    h.people = [person(f"r{i}@kovaan.com", first=f"R{i}") for i in range(3)]
    look(c)
    assert charged(m["id"]) == 1
    before = len(h.searches)
    r = look(c)                                              # same search: answered from the saved copy
    assert r.status_code == 200 and charged(m["id"]) == 1 and len(h.searches) == before
    r = look(c, domain="new.com")                            # allowance used: nothing new is looked up
    assert r.status_code == 429 and len(h.searches) == before


def test_personal_override_raises_the_allowance_and_is_audited(member, monkeypatch):
    m, c, h, a = member
    admin_user = db.one("SELECT * FROM users WHERE google_sub = ?", (__import__("os").environ["OWNER_GOOGLE_SUB"],))
    admin = client_for(dict(admin_user), admin=True)
    r = admin.put(f"/admin/users/{m['id']}/quotas", json={"feature": "contact_search", "limit": 3, "note": "beta"})
    assert r.status_code == 200
    h.per_domain = True
    for d in ("a.com", "b.com", "c.com"):
        assert look(c, domain=d).status_code == 200
    assert charged(m["id"]) == 3 and look(c, domain="d.com").status_code == 429
    assert db.scalar("SELECT COUNT(*) FROM audit_log WHERE action = 'quota_override_set'") >= 1
    s = entitlements.summary(entitlements.for_user(m))
    row = next(f for f in s["features"] if f["feature"] == "contact_search")
    assert row["limit"] == 3 and row["source"] == "Personal allowance"
    admin.put(f"/admin/users/{m['id']}/quotas", json={"feature": "contact_search", "limit": 3, "disabled": True})
    assert look(c, domain="e.com").status_code == 403


# ---- admin ------------------------------------------------------------------------------------------------------------
def test_admin_screens_never_return_a_key(env):
    (u, c), h = env
    admin = client_for(u, admin=True)
    r = admin.post("/admin/providers/accounts", json={"provider": "hunter", "label": "Second", "secret": K2, "priority": 2})
    assert r.status_code == 200 and r.json()["account"]["masked"].endswith(K2[-4:])
    body = admin.get("/admin/providers").text + admin.get("/admin/providers/usage").text
    assert K2 not in body and HKEY not in body
    view = admin.get("/admin/providers").json()
    contact = next(x for x in view["routing"] if x["capability"] == "contact_discovery")
    assert contact["primary"]["account"].startswith("Main key") and contact["next"]["account"] == "Second"
    assert client_for(new_user()).get("/admin/providers").status_code in (401, 403)


def test_admin_test_uses_only_the_free_account_check(env):
    (u, c), h = env
    admin = client_for(u, admin=True)
    aid = add("hunter", K2)
    h.add(K2, used=3, available=50)
    r = admin.post(f"/admin/providers/accounts/{aid}/test").json()
    assert r["ok"] is True and r["used"] == 3 and h.searches == []
    row = next(a for a in data_accounts.account_rows() if a["id"] == aid)
    assert row["provider_reported"]["left"] == 47


def test_usage_ledger_never_stores_a_key(env):
    (u, c), h = env
    add("hunter", K2, priority=1)
    h.add(K2)
    look(c)
    dump = json.dumps(db.all_("SELECT * FROM provider_usage"))
    assert HKEY not in dump and K2 not in dump


def test_company_data_falls_back_between_its_own_accounts(env, monkeypatch):
    from tests.test_saas_contacts import CKEY, FakeHeadcount
    (u, c), h = env
    f = FakeHeadcount()
    seen = []
    orig = f.request

    def request(method, url, params=None, json=None, timeout=None, headers=None):
        seen.append(headers["Authorization"])
        if headers["Authorization"].endswith(CKEY):
            return Resp(429, {})                             # main account rate limited
        return orig(method, url, params=params, json=json, timeout=timeout, headers=headers)
    monkeypatch.setattr(contacts.requests, "request", request)
    add("headcount", "hc_TEST_second_account_key_00002", priority=1)
    r = c.post("/me/contacts/jobs", json={"company": "Kovaan"})
    assert r.status_code == 200 and len(seen) == 2
    assert db.scalar("SELECT COUNT(*) FROM provider_usage WHERE provider = 'headcount' AND account_id IS NOT NULL") >= 1
