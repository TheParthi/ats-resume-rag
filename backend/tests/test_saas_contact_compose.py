"""C4: personalised email proposals for saved contacts, saved through the Phase 7 draft flow.
Nothing here can reach Hunter or Gmail: Hunter is FakeHunter, Gmail send is FakeSend (and conftest blocks real sends)."""
import json
import re
import time

import pytest

from app.models import build
from app.saas import contacts, db, outreach, settings
from tests.saas_helpers import client_for, new_user, reset_settings
from tests.test_saas_contacts import FakeHunter, HKEY, person
from tests.test_saas_gmail import env as gmail_env  # noqa: F401
from tests.test_saas_inbox import connected_user, g  # noqa: F401
from tests.test_saas_outreach import FakeSend, approve, fake_send  # noqa: F401

FRESHER = """Ananya Iyer
ananya.iyer@example.com | Chennai
EDUCATION
B.Tech in Computer Science, Anna University, 2022 - 2026
SKILLS
Python, Java, SQL, React
PROJECTS
Built a campus placement tracker in Python and Flask with 300 student users
"""
EXPERIENCED = """Rahul Menon
rahul.menon@example.com | Bengaluru
EXPERIENCE
Senior Software Engineer, Zentrix Systems
Jan 2019 - Present
- Led a team of 4 building Java microservices
Software Engineer, Orbit Labs
Jun 2016 - Dec 2018
- Built REST APIs in Java and Spring
SKILLS
Java, Spring, Kubernetes, SQL
EDUCATION
B.E. in Electronics, VIT, 2012 - 2016
"""
PEOPLE = [
    person("asha.rao@kovaan.com", "Asha", "Rao", "Technical Recruiter", "hr"),
    person("meera.k@kovaan.com", "Meera", "K", "Engineering Manager", "management"),
    person("dev.j@kovaan.com", "Dev", "J", "Senior Java Developer", "it", verification={"date": None, "status": "accept_all"}),
    person("x.y@kovaan.com", "Xavier", "Y", "Talent Partner", "hr", verification={"date": None, "status": "invalid"}),
]


def doc(text):
    return json.loads(build(text).model_dump_json(by_alias=True))


@pytest.fixture
def setup(gmail_env, g, monkeypatch):  # noqa: F811
    reset_settings()
    u, c = connected_user(gmail_env)
    monkeypatch.setenv("OWNER_GOOGLE_SUB", u["google_sub"])
    monkeypatch.setenv("HUNTER_API_KEY", HKEY)
    with db.tx() as x:
        for t in ("contact_job_links", "contacts", "contact_companies", "provider_cache", "provider_usage"):
            x.execute(f"DELETE FROM {t}")
    f = FakeHunter(people=PEOPLE)
    monkeypatch.setattr(contacts.requests, "get", f.get)
    r = c.post("/me/contacts/lookup", json={"domain": "kovaan.com"})
    assert r.status_code == 200, r.text
    ids = {k["email"].split("@")[0]: k["id"] for k in c.get("/me/contacts").json()["contacts"]}
    return u, c, ids, f


def compose(c, cid, **body):
    r = c.post(f"/me/contacts/{cid}/compose", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def resume_words(text):
    return set(re.findall(r"[A-Za-z][A-Za-z.+#-]{2,}", text.lower()))


def unsupported(draft, resume_text, contact, title):
    """Capitalised words in the body that come from none of: the resume, the contact, the role, the company,
    or the fixed template. A non-empty result means the draft said something the inputs don't support."""
    allowed = resume_words(resume_text) | resume_words(" ".join(str(v) for v in contact.values() if isinstance(v, str))) \
        | resume_words(title or "") | {"kovaan", "kovaan.com", "hi", "hello", "my", "most", "one", "i'm", "i'd", "if",
                                     "could", "would", "thank", "best", "regards", "introduction", "advice", "openings"}
    found = {w.rstrip(".") for w in re.findall(r"\b[A-Z][A-Za-z.+#-]{2,}", draft["body"] + " " + draft["subject"])}
    return {w for w in found if w.lower() not in allowed}


def test_fresher_to_recruiter_uses_only_resume_facts(setup):
    u, c, ids, _ = setup
    d = compose(c, ids["asha.rao"], resume=doc(FRESHER), job_title="Python Developer")
    assert d["candidate_stage"] in ("fresher", "final_year") and d["group"] == "Recruiting"
    assert d["to_addr"] == "asha.rao@kovaan.com" and d["subject"] == "Python Developer at Kovaan"
    b = d["body"]
    assert b.startswith("Hi Asha,") and "Ananya Iyer" in b and "early-career" in b
    assert "Python" in b and "campus placement tracker" in b
    assert "years of experience" not in b and "worked as" not in b          # no invented professional experience
    assert "Would you be the right person" in b and not d["has_gaps"]
    assert not unsupported(d, FRESHER, {"name": "Asha Rao", "title": "Technical Recruiter"}, "Python Developer")
    assert {f["label"] for f in d["used"]} >= {"Recipient", "Your name", "Target role", "Skill", "Project"}
    assert all(f["source"] for f in d["used"])


def test_experienced_to_hiring_manager(setup):
    u, c, ids, _ = setup
    d = compose(c, ids["meera.k"], resume=doc(EXPERIENCED), job_title="Senior Java Engineer")
    assert d["candidate_stage"] in ("experienced", "senior") and d["group"] == "Hiring"
    b = d["body"]
    assert "Senior Software Engineer at Zentrix Systems" in b and "year" in b and "Java" in b
    assert d["subject"] == "Introduction: Senior Java Engineer"
    assert "early-career" not in b and "refer" not in b.lower()
    assert not unsupported(d, EXPERIENCED, {"name": "Meera K", "title": "Engineering Manager"}, "Senior Java Engineer")


def test_senior_engineer_gets_a_polite_referral_ask(setup):
    u, c, ids, _ = setup
    d = compose(c, ids["dev.j"], resume=doc(EXPERIENCED), job_title="Backend Engineer")
    assert d["group"] == "Referral" and d["subject"].startswith("Advice about")
    assert "would you consider referring me" in d["body"] and "isn't possible" in d["body"]
    assert any("accepts every address" in w for w in d["warnings"])


def test_missing_resume_leaves_gaps_never_invented(setup):
    u, c, ids, _ = setup
    d = compose(c, ids["asha.rao"], job_title="Data Analyst")
    assert d["has_gaps"] and "[[Your name]]" in d["body"] and any("resume" in m for m in d["missing"])
    assert "early-career" not in d["body"] and "experience" not in d["body"]


def test_missing_job_is_reported_and_no_role_invented(setup):
    u, c, ids, _ = setup
    d = compose(c, ids["asha.rao"], resume=doc(FRESHER))
    assert any("target job" in m for m in d["missing"]) and d["subject"] == "Openings at Kovaan"
    assert "openings that fit" in d["body"]


def test_unverified_and_invalid_recipients_warned(setup):
    u, c, ids, _ = setup
    assert any("invalid" in w for w in compose(c, ids["x.y"], resume=doc(FRESHER))["warnings"])
    assert not any("isn't verified" in w for w in compose(c, ids["asha.rao"], resume=doc(FRESHER))["warnings"])


def test_compose_saves_and_sends_nothing(setup, fake_send):  # noqa: F811
    u, c, ids, f = setup
    before = (f.searches, f.account_calls)
    compose(c, ids["asha.rao"], resume=doc(FRESHER), job_title="Python Developer")
    assert db.scalar("SELECT COUNT(*) FROM outreach_drafts WHERE user_id = ?", (u["id"],)) == 0
    assert fake_send.calls == [] and (f.searches, f.account_calls) == before


def test_through_phase7_edit_clears_approval_expiry_and_switch_off(setup, fake_send):  # noqa: F811
    u, c, ids, _ = setup
    p = compose(c, ids["asha.rao"], resume=doc(FRESHER), job_title="Python Developer")
    d = c.post("/me/outreach/drafts", json={k: p[k] for k in ("to_addr", "subject", "body")}).json()
    assert d["status"] == "draft"
    a = approve(c, d)
    assert a["status"] == "approved"
    # sending switch is OFF by default: a correct send is still refused, nothing reaches Gmail
    r = c.post(f"/me/outreach/drafts/{a['id']}/send", json={"approved_hash": a["approved_hash"], "confirm_to": "asha.rao@kovaan.com"})
    assert r.status_code in (403, 409) and fake_send.calls == []
    e = c.patch(f"/me/outreach/drafts/{a['id']}", json={"body": p["body"] + "\nP.S. edited"}).json()
    assert e["status"] == "draft" and e["approved_hash"] is None
    a2 = approve(c, e)
    with db.tx() as x:
        x.execute("UPDATE outreach_drafts SET approved_at = ? WHERE id = ?", (time.time() - 16 * 60, a2["id"]))
    assert c.get("/me/outreach").json()["items"][0]["approval_expired"]
    assert fake_send.calls == [] and settings.get("outreach")["send_enabled"] is False


def test_gap_draft_cannot_be_approved(setup):
    u, c, ids, _ = setup
    p = compose(c, ids["asha.rao"])
    d = c.post("/me/outreach/drafts", json={k: p[k] for k in ("to_addr", "subject", "body")}).json()
    r = c.post(f"/me/outreach/drafts/{d['id']}/approve")
    assert r.status_code == 422 and "[[" in r.json()["detail"]


def test_missing_recipient_blocks_approval(setup):
    u, c, ids, _ = setup
    p = compose(c, ids["asha.rao"], resume=doc(FRESHER), job_title="Python Developer")
    d = c.post("/me/outreach/drafts", json={"to_addr": "", "subject": p["subject"], "body": p["body"]}).json()
    assert c.post(f"/me/outreach/drafts/{d['id']}/approve").status_code == 422


def test_other_users_cannot_compose_from_your_contacts(setup, monkeypatch):
    u, c, ids, _ = setup
    settings.put("contact_intel", {**settings.get("contact_intel"), "owner_only": False}, None)
    other = client_for(new_user())
    assert other.post(f"/me/contacts/{ids['asha.rao']}/compose", json={}).status_code == 404
    assert client_for(None).post(f"/me/contacts/{ids['asha.rao']}/compose", json={}).status_code in (401, 403)


def test_compose_module_has_no_send_or_provider_or_ai_call():
    import pathlib
    from app.saas import contact_compose
    src = pathlib.Path(contact_compose.__file__).read_text(encoding="utf-8")
    for banned in ("requests", "_send_http", "llm", "gemini", "outreach.send", "INSERT"):
        assert banned not in src, banned
