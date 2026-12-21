"""C2 contact ranking: rules only, stored data only, no provider calls."""
import pytest

from app.saas import contact_rank as cr
from app.saas import contacts, db
from tests.test_saas_contacts import FakeHunter, hunter, owner, person  # noqa: F401

FRESHER = {"stage": "fresher", "experience_months": 0, "skills": ["Java", "Spring Boot", "SQL"]}
EXPERIENCED = {"stage": "experienced", "experience_months": 48, "skills": ["Java", "Spring Boot", "Kafka"]}
JOB = {"title": "Java Backend Developer", "description": "Build Java and Spring Boot services."}


def c(i, title, dept="it", status="provider_found", seniority="senior", **kw):
    return {"id": i, "name": f"P{i}", "title": title, "department": dept, "seniority": seniority, "email": f"p{i}@x.com",
            "email_status": status, "verification_status": None, "email_type": "personal", **kw}


PEOPLE = [c(1, "Technical Recruiter", "hr"), c(2, "HR Manager", "hr"), c(3, "Engineering Manager", "management"),
          c(4, "Senior Java Developer"), c(5, "Senior Data Scientist"), c(6, "VP Sales", "sales"),
          c(7, "Chief Executive Officer", "executive", seniority="executive")]


def order(res):
    return [x["id"] for x in res["contacts"]]


def by_id(res, i):
    return next(x for x in res["contacts"] if x["id"] == i)


def test_fresher_puts_recruiters_first_and_senior_engineer_as_referral():
    r = cr.rank(PEOPLE, FRESHER, JOB)
    o = order(r)
    assert o[0] == 1 and o.index(2) < o.index(3)
    assert by_id(r, 4)["group"] == "Referral" and o.index(4) < o.index(3)
    assert r["candidate"]["bucket"] == "fresh"


def test_experienced_raises_hiring_manager_above_hr():
    r = cr.rank(PEOPLE, EXPERIENCED, JOB)
    o = order(r)
    assert o.index(3) < o.index(2) and o[0] in (1, 3)
    assert r["candidate"]["bucket"] == "experienced"


def test_domain_match_and_mismatch_are_explained():
    r = cr.rank(PEOPLE, EXPERIENCED, JOB)
    java, ds = by_id(r, 4), by_id(r, 5)
    assert java["score"] > ds["score"]
    assert any("same field" in x["text"] for x in java["reasons"])
    assert any("Different field" in x["text"] for x in ds["reasons"]) and ds["cautions"]


def test_skill_overlap_from_title():
    r = cr.rank(PEOPLE, FRESHER, JOB)
    assert any("java" in x["text"] for x in by_id(r, 4)["reasons"])


def test_senior_title_alone_earns_nothing():
    r = cr.rank(PEOPLE, EXPERIENCED, JOB)
    ceo, sales = by_id(r, 7), by_id(r, 6)
    assert ceo["role"] == "other" and sales["role"] == "other"
    assert ceo["score"] <= 10 and ceo["score"] < by_id(r, 2)["score"]


def test_every_contact_has_reasons_with_evidence():
    for prof in (FRESHER, EXPERIENCED, None):
        for x in cr.rank(PEOPLE, prof, JOB)["contacts"]:
            assert x["reasons"] and all(rr["text"] and rr["evidence"] for rr in x["reasons"])
            assert sum(rr["points"] for rr in x["reasons"]) == x["score"] or x["score"] in (0, 100)


def test_missing_resume_data_is_reported_not_guessed():
    r = cr.rank(PEOPLE, None, None)
    assert r["candidate"]["bucket"] == "unknown" and r["candidate"]["stage"] == "unknown"
    assert any("career stage" in m for m in r["missing"]) and any("job title" in m for m in r["missing"])
    assert any("skills" in m for m in r["missing"])
    assert all(x["reasons"] for x in r["contacts"])


def test_unknown_stage_from_profile_question():
    r = cr.rank(PEOPLE, {"stage": "unknown"}, JOB)
    assert r["candidate"]["bucket"] == "unknown" and any("career stage" in m for m in r["missing"])


@pytest.mark.parametrize("stage,months,bucket", [("final_year", 0, "fresh"), ("first_year", 0, "fresh"), ("senior", 120, "experienced"),
                                                 ("career_switcher", 6, "fresh"), ("career_switcher", 36, "experienced")])
def test_stage_buckets(stage, months, bucket):
    assert cr.stage_bucket({"stage": stage, "experience_months": months}) == bucket


def test_job_link_needs_evidence_and_hiring_team_role_is_not_identity():
    links = {2: "This address appears in the application's own emails."}
    r = cr.rank(PEOPLE, FRESHER, {**JOB, "hiring_team_roles": [{"role": "recruiter"}]}, links)
    hr, rec = by_id(r, 2), by_id(r, 1)
    assert hr["job_link"] is True and any(x["points"] == 25 for x in hr["reasons"])
    assert rec["job_link"] is False
    assert any("NOT confirmed" in x["text"] for x in rec["reasons"])
    assert all(not x["job_link"] for x in r["contacts"] if x["id"] != 2)


def test_invalid_email_drops_and_warns():
    r = cr.rank([c(1, "Technical Recruiter", "hr", status="invalid"), c(2, "HR Manager", "hr")], FRESHER, JOB)
    assert order(r) == [2, 1] and by_id(r, 1)["cautions"]


def test_verified_beats_unverified_same_role():
    r = cr.rank([c(1, "HR Manager", "hr"), c(2, "HR Manager", "hr", status="verified", verification_status="valid")], FRESHER, JOB)
    assert order(r) == [2, 1]


def test_non_tech_job_gives_no_tech_recruiter_bonus():
    r = cr.rank([c(1, "Technical Recruiter", "hr")], FRESHER, {"title": "Sales Executive"})
    assert not any(x["points"] == 8 for x in r["contacts"][0]["reasons"])


def test_role_detection():
    assert cr.contact_role("Talent Acquisition Partner", "hr", None) == "recruiter"
    assert cr.contact_role("Technical Recruiter", "hr", None) == "tech_recruiter"
    assert cr.contact_role("People Partner", "hr", None) == "hr"
    assert cr.contact_role("Head of Engineering", "management", None) == "eng_manager"
    assert cr.contact_role("Tech Lead - Backend", "it", None) == "team_lead"
    assert cr.contact_role("Software Engineer", "it", "junior") == "engineer"
    assert cr.contact_role(None, "hr", None) == "hr"
    assert cr.contact_role(None, None, None) == "other"


def test_scores_stay_in_range():
    many = [c(i, t) for i, t in enumerate(["Senior Java Developer"] * 3)]
    for x in cr.rank(many, EXPERIENCED, JOB)["contacts"]:
        assert 0 <= x["score"] <= 100


# ---- endpoint -------------------------------------------------------------------------------------------------
def test_ranked_endpoint_uses_stored_contacts_only(owner, hunter):
    _, cl = owner
    hunter.people = [person("asha.rao@kovaan.com", position="Technical Recruiter"),
                     person("ravi@kovaan.com", "Ravi", "K", "Engineering Manager", "management"),
                     person("meena@kovaan.com", "Meena", "S", "Senior Java Developer", "it")]
    cl.post("/me/contacts/lookup", json={"domain": "kovaan.com"})
    calls = hunter.searches + hunter.account_calls
    r = cl.post("/me/contacts/ranked", json={"domain": "kovaan.com", "profile": FRESHER, "job": JOB})
    assert r.status_code == 200, r.text
    d = r.json()
    assert [x["email"] for x in d["contacts"]][0] == "asha.rao@kovaan.com"
    assert hunter.searches + hunter.account_calls == calls          # ranking never calls a provider
    e = cl.post("/me/contacts/ranked", json={"domain": "kovaan.com", "profile": EXPERIENCED, "job": JOB}).json()
    assert [x["email"] for x in e["contacts"]].index("ravi@kovaan.com") < 2


def test_ranked_endpoint_accepts_profile_output_shape(owner, hunter):
    _, cl = owner
    cl.post("/me/contacts/lookup", json={"domain": "kovaan.com"})
    prof = {"stage": "fresher", "label": "Recent graduate / fresher", "confident": True, "graduation": {"year": 2026},
            "experience_months": 0, "internship_months": 6, "evidence": [], "question": None}
    assert cl.post("/me/contacts/ranked", json={"domain": "kovaan.com", "profile": prof}).status_code == 200


def test_ranked_endpoint_empty_and_refused(owner, hunter):
    from tests.saas_helpers import client_for, new_user
    _, cl = owner
    d = cl.post("/me/contacts/ranked", json={"domain": "nobody.com"}).json()
    assert d["contacts"] == [] and d["message"]
    # C3: no company and no application ranks every stored contact (here: none)
    allr = cl.post("/me/contacts/ranked", json={})
    assert allr.status_code == 200 and allr.json()["contacts"] == [] and allr.json()["domain"] is None
    assert client_for(new_user()).post("/me/contacts/ranked", json={"domain": "kovaan.com"}).status_code == 403


def test_ranking_reads_only_and_changes_nothing(owner, hunter):
    _, cl = owner
    cl.post("/me/contacts/lookup", json={"domain": "kovaan.com"})
    before = [db.all_(f"SELECT * FROM {t} ORDER BY rowid") for t in ("contacts", "contact_companies", "contact_job_links", "provider_usage")]
    cl.post("/me/contacts/ranked", json={"domain": "kovaan.com", "profile": FRESHER, "job": JOB})
    after = [db.all_(f"SELECT * FROM {t} ORDER BY rowid") for t in ("contacts", "contact_companies", "contact_job_links", "provider_usage")]
    assert before == after


def test_rank_module_has_no_provider_calls():
    import pathlib
    src = pathlib.Path(cr.__file__).read_text(encoding="utf-8")
    assert "requests" not in src and "hunter_domain_search" not in src and "_headcount_call" not in src
    assert contacts is not None
