"""10J: the second contact source. Mocked only; no network. Users never see provider names."""
import pytest

from app.saas import apollo, contacts, settings
from tests.saas_helpers import client_for
from tests.test_saas_contacts import FakeHunter, Resp, owner  # noqa: F401

AKEY = "apollo_TEST_key_0000000000000001"


class FakeApollo:
    def __init__(self, n=5, email_for=None):
        self.ids = [f"p{i}" for i in range(n)]
        self.email_for = email_for or (lambda pid: f"{pid}.lead@kovaan.com")
        self.searches, self.reveals, self.headers, self.fail = 0, 0, [], None

    def post(self, url, params=None, headers=None, timeout=None):
        self.headers.append(dict(headers or {}))
        assert "api.apollo.io/api/v1/" in url and timeout
        if self.fail:
            return self.fail
        p = dict(params) if params else {}
        if url.endswith("/mixed_people/api_search"):
            self.searches += 1
            assert ("q_organization_domains_list[]", "kovaan.com") in params
            return Resp(200, {"people": [{"id": i, "title": "Recruiter", "has_email": True} for i in self.ids]})
        if url.endswith("/people/match"):
            self.reveals += 1
            assert p["reveal_personal_emails"] == "false"
            e = self.email_for(p["id"])
            return Resp(200, {"person": {"id": p["id"], "first_name": "Ravi", "last_name": "K", "title": "Recruiter",
                                         "email": e, "email_status": "verified"}})
        raise AssertionError(url)


@pytest.fixture
def both(monkeypatch, owner):  # noqa: F811
    h, a = FakeHunter(people=[]), FakeApollo()
    monkeypatch.setattr(contacts.requests, "get", h.get)
    monkeypatch.setattr(apollo.requests, "post", a.post)
    monkeypatch.setenv("APOLLO_API_KEY", AKEY)
    return owner, h, a


def look(c, **kw):
    return c.post("/me/contacts/lookup", json={"domain": "kovaan.com", **kw})


def test_fills_in_when_the_first_source_finds_nobody(both):
    (u, c), h, a = both
    d = look(c).json()
    assert d["found"] == 3 and a.reveals == 3                        # capped by apollo_reveals_per_search
    assert d["credits_charged"] == 3 and all(k["source"] == "contact_search" for k in d["contacts"])
    assert a.headers[0]["x-api-key"] == AKEY
    again = look(c).json()                                           # all cached now: free
    assert again["credits_charged"] == 0 and a.searches == 1 and a.reveals == 3


def test_not_used_when_the_first_source_finds_enough(monkeypatch, owner):  # noqa: F811
    from tests.test_saas_contacts import person
    h = FakeHunter(people=[person(f"x{i}@kovaan.com") for i in range(3)])
    a = FakeApollo()
    monkeypatch.setattr(contacts.requests, "get", h.get)
    monkeypatch.setattr(apollo.requests, "post", a.post)
    monkeypatch.setenv("APOLLO_API_KEY", AKEY)
    assert look(owner[1]).json()["found"] == 3 and a.searches == 0


def test_no_key_means_never_called(monkeypatch, owner):  # noqa: F811
    a = FakeApollo()
    monkeypatch.setattr(contacts.requests, "get", FakeHunter(people=[]).get)
    monkeypatch.setattr(apollo.requests, "post", a.post)
    monkeypatch.delenv("APOLLO_API_KEY", raising=False)
    assert look(owner[1]).json()["found"] == 0 and a.searches == 0


def test_monthly_cap_stops_before_spending(both):
    (u, c), h, a = both
    s = settings.get("contact_intel")
    settings.put("contact_intel", {**s, "apollo_monthly_credits": 2}, actor=u["id"])
    assert look(c).json()["found"] == 2 and a.reveals == 2


def test_placeholder_and_other_domain_emails_are_never_stored(monkeypatch, both):
    (u, c), h, a = both
    a.email_for = lambda pid: {"p0": "email_not_unlocked@domain.com", "p1": "ravi@gmail.com"}.get(pid, f"{pid}@kovaan.com")
    emails = [k["email"] for k in look(c).json()["contacts"]]
    assert emails and all(e.endswith("@kovaan.com") for e in emails)


def test_errors_never_name_the_provider_or_leak_the_key(both):
    (u, c), h, a = both
    a.fail = Resp(429, {})
    r = look(c)
    body = r.text.lower()
    assert r.status_code in (429, 502) and "apollo" not in body and "hunter" not in body and AKEY.lower() not in body


def test_country_is_sent_stored_and_shown(both, monkeypatch):
    (u, c), h, a = both
    sent, orig = [], a.post

    def post(url, params=None, headers=None, timeout=None):
        if url.endswith("/mixed_people/api_search"):
            sent.append(list(params))
        r = orig(url, params=params, headers=headers, timeout=timeout)
        if url.endswith("/people/match"):
            r._body["person"].update(country="India", city="Chennai")
        return r
    monkeypatch.setattr(apollo.requests, "post", post)
    d = look(c, country="India").json()
    assert ("person_locations[]", "India") in sent[0]
    assert d["found"] == 3 and all(k["country"] == "India" and k["city"] == "Chennai" for k in d["contacts"])
    look(c, country="Germany")                     # a different country is a separate (new) search
    assert len(sent) == 2 and ("person_locations[]", "Germany") in sent[1]


def test_bad_country_text_is_refused(both):
    (u, c), h, a = both
    assert look(c, country="India; drop").status_code == 422


def test_same_person_from_both_sources_is_listed_once(both):
    (u, c), h, a = both
    from app.saas import db
    cid = contacts.upsert_company(u["id"], "kovaan.com", "Kovaan", "typed", None)
    contacts.store_people(u["id"], cid, "kovaan.com", [{"email": "ravi.k@kovaan.com", "first_name": "Ravi", "last_name": "K",
                          "position": None, "sources": []}], "recruiting")
    d = look(c).json()                       # the fake second source returns "Ravi K" under other addresses
    names = [k["name"] for k in d["contacts"]]
    assert names.count("Ravi K") == 1
    row = db.one("SELECT business_email, job_title FROM contacts WHERE full_name = 'Ravi K'")
    assert row["business_email"] == "ravi.k@kovaan.com" and row["job_title"] == "Recruiter"


def test_unrelated_roles_dont_stop_the_second_source(monkeypatch, owner):  # noqa: F811
    from tests.test_saas_contacts import person
    h = FakeHunter(people=[person(f"emp{i}@kovaan.com", first=f"Emp{i}", position="Employer", dept=None) for i in range(5)])
    a = FakeApollo()
    monkeypatch.setattr(contacts.requests, "get", h.get)
    monkeypatch.setattr(apollo.requests, "post", a.post)
    monkeypatch.setenv("APOLLO_API_KEY", AKEY)
    u, c = owner
    look(c)
    assert a.searches == 1                    # 5 "Employer" rows aren't recruiters, so it still looked further
