"""
Offline regression tests for the job-search rules fixed on 2026-12-02.

No network, no API keys, no LLM: they only exercise the deterministic helpers,
so they run in CI in a couple of seconds.
"""
from fastapi.testclient import TestClient

from app import jobs
from app.job_tags import parse_location, tag_job
from app.main import app


def _tags(title, location="", description="", remote=False, hints=None):
    return tag_job(title=title, location=location, remote=remote, tags=[],
                   description=description, hints=hints)


# --- API is alive (no lifespan → the background company indexer is not started) ---
def test_health_endpoint():
    resp = TestClient(app).get("/health")
    assert resp.status_code == 200


# --- level intent: "software engineer intern" must mean internships ---------------
def test_level_intent_from_query():
    assert jobs._level_intent(None, "software engineer intern") == "Internship"
    assert jobs._level_intent(None, "fresher data analyst") == "Fresher"
    assert jobs._level_intent(None, "python developer") is None
    # "manager" is a role here, not a seniority request
    assert jobs._level_intent(None, "product manager") is None
    assert jobs._level_intent(None, "get me react jobs") is None


def test_level_word_is_sent_to_keyed_sources():
    assert jobs._with_level_word("software engineer", "Internship") == "software engineer intern"
    assert jobs._with_level_word("software engineer intern", "Internship") == "software engineer intern"
    assert jobs._with_level_word("data analyst", None) == "data analyst"


def test_internal_is_not_an_internship():
    assert jobs._fits_intent({"title": "Software Engineer Intern", "level": None}, "Internship")
    assert not jobs._fits_intent({"title": "Internal Tools Engineer", "level": "Senior"}, "Internship")
    assert not jobs._fits_intent({"title": "Senior Software Engineer", "level": "Senior"}, "Fresher")


def test_role_synonyms_for_engineer():
    head = jobs._role_head(jobs._tokens("software engineer"))
    for title in ("Software Engineering Intern", "Software Developer Intern", "SDE Intern"):
        assert head.search(title), title
    analyst = jobs._role_head(jobs._tokens("data analyst"))
    assert not analyst.search("Data Entry medewerker")


# --- publisher names shown to people --------------------------------------------
def test_pretty_publisher():
    assert jobs._pretty_publisher("adsolave.monster.com") == "foundit (Monster)"
    assert jobs._pretty_publisher("in.linkedin.com") == "LinkedIn"
    assert jobs._pretty_publisher("LinkedIn") == "LinkedIn"
    assert jobs._pretty_publisher("") is None


# --- location + India eligibility --------------------------------------------------
def test_city_aliases_and_roads():
    assert parse_location("Hosur Road Bangalore") == ("Bengaluru", "India")
    assert parse_location("OMR Chennai") == ("Chennai", "India")
    assert parse_location("Hinjewadi Pune") == ("Pune", "India")


def test_eligibility_rules():
    assert _tags("Data Analyst", "Chennai, India")["india_eligibility"] == "Open to India"
    assert _tags("Backend Engineer", "Remote - US", remote=True)["india_eligibility"] == "Region-restricted"
    # German "ist" must not count as the IST time zone
    munich = _tags("Pricing & Data Analyst", "Munich (DE)",
                   description="Da wir ein Startup-Team sind, ist dies kein starr definierter Job.")
    assert munich["india_eligibility"] == "Region-restricted"


def test_simple_searches_skip_the_ai():
    def p(q):
        r = jobs._simple_parse(q)
        return r and (r["keywords"], r["location"], r["remote"])

    assert p("php developer Chennai") == ("php developer", "Chennai", None)
    assert p("data analyst in Chennai") == ("data analyst", "Chennai", None)
    assert p("data analyst fresher in Chennai") == ("data analyst", "Chennai", None)
    assert p("software engineer intern") == ("software engineer", None, None)
    assert p("remote react jobs") == ("react", None, True)
    assert p("sales manager New Delhi") == ("sales manager", "New Delhi", None)
    assert p("HR") == ("HR", None, None)
    assert p("head of IT") is None or p("head of IT")[1] is None
    assert p("I know SQL, want 2 years experience jobs near my home") is None   # AI reads this
