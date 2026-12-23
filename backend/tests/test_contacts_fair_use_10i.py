"""10I: per-person fair use on top of the shared Hunter/Headcount budgets. Every provider call is faked."""
import threading
import time

from app.saas import contacts, db, settings
from tests.saas_helpers import client_for, new_user, reset_settings
from tests.test_saas_contacts import FakeHeadcount, FakeHunter, owner  # noqa: F401  (fixtures)


def _open_to_everyone(**kw):
    settings.put("contact_intel", {**settings.get("contact_intel"), "owner_only": False, **kw}, None)


def _fake_hunter(monkeypatch, **kw):
    f = FakeHunter(**kw)
    monkeypatch.setattr(contacts.requests, "get", f.get)
    return f


def _member():
    u = new_user()
    return u, client_for(u)


def look(c, domain="kovaan.com", **kw):
    return c.post("/me/contacts/lookup", json={"domain": domain, **kw})


def test_a_person_cannot_spend_more_than_their_share(owner, monkeypatch):
    _open_to_everyone(hunter_user_monthly=2)
    f = _fake_hunter(monkeypatch)
    _, c = _member()
    assert look(c, "a1.com").status_code == 200 and look(c, "a2.com").status_code == 200
    r = look(c, "a3.com")
    assert r.status_code == 429 and r.json()["detail"]["code"] == "user_cap"
    assert f.searches == 2                                   # refused before Hunter was asked anything
    assert "resets on the 1st" in r.json()["detail"]["message"]


def test_shared_budget_outlasts_one_heavy_user(owner, monkeypatch):
    _open_to_everyone(hunter_user_monthly=3)
    f = _fake_hunter(monkeypatch)
    _, heavy = _member()
    _, other = _member()
    codes = [look(heavy, f"h{i}.com").status_code for i in range(10)]
    assert codes.count(200) == 3 and codes.count(429) == 7
    assert look(other, "o1.com").status_code == 200        # the second person still has their share
    assert f.searches == 4


def test_cached_answers_are_free_and_do_not_use_the_share(owner, monkeypatch):
    _open_to_everyone(hunter_user_monthly=1)
    f = _fake_hunter(monkeypatch)
    _, a = _member()
    _, b = _member()
    assert look(a).status_code == 200
    for _ in range(3):
        r = look(b)
        assert r.status_code == 200 and r.json()["cached"] is True and r.json()["credits_charged"] == 0
    assert f.searches == 1 and contacts.user_hunter_credits(b_id := db.scalar("SELECT MAX(id) FROM users")) == 0, b_id


def test_refresh_is_owner_only(owner, monkeypatch):
    _open_to_everyone(hunter_user_monthly=5)
    f = _fake_hunter(monkeypatch)
    _, c = _member()
    look(c)
    r = look(c, refresh=True)                              # a member's refresh is answered from the saved copy
    assert r.json()["cached"] is True and f.searches == 1
    _, oc = owner
    assert look(oc, refresh=True).json()["cached"] is False and f.searches == 2


def test_duplicate_concurrent_requests_spend_one_credit(owner, monkeypatch):
    _open_to_everyone(hunter_user_monthly=5)
    f = _fake_hunter(monkeypatch)
    slow = f.get

    def delayed(url, **kw):
        if url.endswith("/domain-search"):
            time.sleep(0.2)
        return slow(url, **kw)
    monkeypatch.setattr(contacts.requests, "get", delayed)
    clients = [_member()[1] for _ in range(4)]
    out = []
    ts = [threading.Thread(target=lambda c=c: out.append(look(c).json())) for c in clients]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert f.searches == 1 and sum(1 for o in out if not o["cached"]) == 1 and len(out) == 4
    assert db.scalar("SELECT SUM(credits) FROM provider_usage WHERE provider = 'hunter'") == 1


def test_concurrent_users_cannot_pass_their_share(owner, monkeypatch):
    _open_to_everyone(hunter_user_monthly=1)
    _fake_hunter(monkeypatch)
    _, c = _member()
    codes = []
    ts = [threading.Thread(target=lambda d=d: codes.append(look(c, d).status_code)) for d in ("x1.com", "x2.com", "x3.com")]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert sorted(codes) == [200, 429, 429]


def test_project_cap_and_reserve_still_win(owner, monkeypatch):
    _open_to_everyone(hunter_user_monthly=100)
    f = _fake_hunter(monkeypatch, used=40.0)               # 50 available - 10 reserve = 40 usable, all used
    _, c = _member()
    r = look(c, "z.com")
    assert r.status_code == 429 and r.json()["detail"]["code"] == "cap_reached" and f.searches == 0


def test_monthly_share_resets_on_the_first(owner, monkeypatch):
    _open_to_everyone(hunter_user_monthly=1)
    _fake_hunter(monkeypatch)
    u, c = _member()
    assert look(c, "m1.com").status_code == 200
    assert look(c, "m2.com").status_code == 429
    with db.tx() as x:                                     # move last month's spend to before this month started
        x.execute("UPDATE provider_usage SET created_at = ? WHERE user_id = ?", (contacts._month_start() - 3600, u["id"]))
    assert contacts.user_hunter_credits(u["id"]) == 0
    assert look(c, "m3.com").status_code == 200


def test_share_is_shown_accurately(owner, monkeypatch):
    _open_to_everyone(hunter_user_monthly=4)
    _fake_hunter(monkeypatch)
    _, c = _member()
    look(c)
    you = c.get("/me/contacts/providers").json()["you"]
    assert you["exempt"] is False and you["hunter"] == {"used": 1.0, "limit": 4, "left": 3.0, "resets": "1st of each month"}
    p = c.post("/me/contacts/preview", json={"domain": "fresh.com"}).json()
    assert p["credits_needed"] == 1 and p["credits_left_estimate"] <= 3 and p["you"]["hunter"]["left"] == 3.0
    _, oc = owner
    assert oc.get("/me/contacts/providers").json()["you"]["exempt"] is True


def test_headcount_daily_share_and_count_cache(owner, monkeypatch):
    _open_to_everyone(headcount_user_daily_requests=2)
    f = FakeHeadcount()
    monkeypatch.setattr(contacts.requests, "request", f.request)
    _, c = _member()
    assert c.post("/me/contacts/jobs", json={"company": "A"}).status_code == 200
    assert c.post("/me/contacts/jobs", json={"company": "A"}).json()["cached"] is True     # cache reuse is free
    assert c.get("/me/contacts/jobs/count?company=A").status_code == 200
    assert c.get("/me/contacts/jobs/count?company=A").status_code == 200                    # cached count
    r = c.post("/me/contacts/jobs", json={"company": "B"})
    assert r.status_code == 429 and r.json()["detail"]["code"] == "user_cap"
    assert len(f.calls) == 2                                # one search + one count reached the provider
    # Headcount job records are never charged against anyone's Hunter (email) share
    assert contacts.user_hunter_credits(db.scalar("SELECT MAX(id) FROM users")) == 0


def test_settings_defaults_and_limits():
    reset_settings()
    s = settings.get("contact_intel")
    assert s["hunter_monthly_cap"] == 40 and s["hunter_reserve"] == 10
    assert s["hunter_user_monthly"] == 5 and s["headcount_user_daily_requests"] == 50
