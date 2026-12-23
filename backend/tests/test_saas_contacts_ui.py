"""C3 endpoints behind the Recruiter Contacts page: summary, save/unsave, rank-all, free credit preview.
Every provider call is mocked; none of these endpoints may call a provider at all."""
from app.saas import db
from tests.saas_helpers import client_for, new_user
from tests.test_saas_contacts import FakeHunter, hunter, owner, person  # noqa: F401


def _seed(cl):
    r = cl.post("/me/contacts/lookup", json={"domain": "kovaan.com"})
    assert r.status_code == 200, r.text
    return r.json()["contacts"]


def test_summary_counts_from_stored_rows(owner, monkeypatch):
    _, cl = owner
    f = FakeHunter(people=[person("asha.rao@kovaan.com"),
                           person("dev.k@kovaan.com", "Dev", "K", "Senior Software Engineer", "it",
                                  verification={"date": None, "status": "accept_all"}),
                           person("m.iyer@kovaan.com", "Meera", "Iyer", "Engineering Manager", "management")])
    from app.saas import contacts
    monkeypatch.setattr(contacts.requests, "get", f.get)
    _seed(cl)
    before = f.searches + f.account_calls
    s = cl.get("/me/contacts/summary").json()
    assert s == {"total": 3, "saved": 0, "recruiting": 1, "hiring": 1, "referral": 1, "other": 0,
                 "verified": 2, "unverified": 1, "invalid": 0, "companies": 1}   # 10H: invalid counted apart
    assert f.searches + f.account_calls == before          # no provider call


def test_save_and_unsave_never_deletes(owner, hunter):
    u, cl = owner
    k = _seed(cl)[0]
    assert k["saved"] is False
    assert cl.post(f"/me/contacts/{k['id']}/save", json={"saved": True}).json() == {"id": k["id"], "saved": True}
    assert cl.get("/me/contacts").json()["contacts"][0]["saved"] is True
    assert cl.get("/me/contacts/summary").json()["saved"] == 1
    cl.post(f"/me/contacts/{k['id']}/save", json={"saved": False})
    assert db.scalar("SELECT COUNT(*) FROM contacts WHERE user_id = ?", (u["id"],)) == 1
    assert cl.get("/me/contacts").json()["contacts"][0]["saved"] is False


def test_save_is_per_user(owner, hunter, monkeypatch):
    _, cl = owner
    k = _seed(cl)[0]
    # someone else (even if the gate were open) can't touch it
    from app.saas import settings
    settings.put("contact_intel", {**settings.get("contact_intel"), "owner_only": False}, None)
    other = client_for(new_user())
    assert other.post(f"/me/contacts/{k['id']}/save", json={"saved": True}).status_code == 404
    assert cl.post("/me/contacts/999999/save", json={"saved": True}).status_code == 404


def test_rank_all_contacts_across_companies(owner, hunter):
    _, cl = owner
    _seed(cl)
    d = cl.post("/me/contacts/ranked", json={"profile": {"stage": "fresher"}}).json()
    assert d["domain"] is None and len(d["contacts"]) == 1
    c = d["contacts"][0]
    assert c["company_domain"] == "kovaan.com" and c["reasons"] and c["reasons"][0]["evidence"] and "saved" in c


def test_rank_for_application_without_domain_asks_for_one(owner, hunter, monkeypatch):
    from app.saas import contacts
    monkeypatch.setattr(contacts, "domain_from_application",
                        lambda uid, key: ({"key": key, "job_title": None}, {"domain": None, "reason": "Type it.", "candidates": ["a.com", "b.com"]}))
    _, cl = owner
    r = cl.post("/me/contacts/ranked", json={"app_key": "x"})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "domain_needed"
    assert r.json()["detail"]["candidates"] == ["a.com", "b.com"]


def test_preview_is_free_and_reports_cache(owner, hunter):
    _, cl = owner
    p = cl.post("/me/contacts/preview", json={"domain": "kovaan.com"}).json()
    assert p["cached"] is False and p["credits_needed"] == 1 and p["cap"] == 40 and p["reserve"] == 10
    assert hunter.searches == 0 and hunter.account_calls == 0
    _seed(cl)
    p = cl.post("/me/contacts/preview", json={"domain": "kovaan.com"}).json()
    assert p["cached"] is True and p["credits_needed"] == 0 and p["credits_used"] == 1
    assert p["credits_left_estimate"] == 39      # min(40, 50-10) - 1
    assert cl.post("/me/contacts/preview", json={"domain": "kovaan.com", "refresh": True}).json()["credits_needed"] == 1
    assert cl.post("/me/contacts/preview", json={"domain": "gmail.com"}).status_code == 422
    assert hunter.searches == 1


def test_new_endpoints_are_owner_only(owner):
    other = client_for(new_user())
    assert other.get("/me/contacts/summary").status_code == 403
    assert other.post("/me/contacts/preview", json={"domain": "kovaan.com"}).status_code == 403
    assert other.post("/me/contacts/1/save", json={"saved": True}).status_code == 403
    assert client_for(None).get("/me/contacts/summary").status_code in (401, 403)


def test_own_email_domain_is_refused(owner, hunter):
    u, cl = owner
    mine = u["email"].split("@")[1]
    assert cl.post("/me/contacts/preview", json={"domain": mine}).status_code == 422
    assert cl.post("/me/contacts/lookup", json={"domain": mine}).status_code == 422
    assert cl.post("/me/contacts/resolve", json={"domain": mine}).json()["domain"] is None
    assert hunter.searches == 0
