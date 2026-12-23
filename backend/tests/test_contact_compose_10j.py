"""10J: the referral draft reads like a person wrote it, from the resume's own facts only."""
from app.saas.contact_compose import _balanced, nice_name, project_phrase, URL_RE


def test_project_header_becomes_a_readable_phrase():
    assert project_phrase("Landed, AI Resume and Job Search App   FastAPI, React, RAG, AWS | Live | GitHub") == \
        "Landed, an AI Resume and Job Search App (FastAPI, React, RAG, AWS)"
    assert project_phrase("NexaRide – Ride hailing app | Flutter, Laravel") == "NexaRide, a ride hailing app (Flutter, Laravel)"


def test_names_and_brackets_are_cleaned():
    assert _balanced("Dendo (startup") == "Dendo" and _balanced("B.E. CSE (IoT)") == "B.E. CSE (IoT)"
    assert nice_name("PARTHIBAN GUNASEKARAN") == "Parthiban Gunasekaran" and nice_name("Asha deSilva") == "Asha deSilva"


def test_links_come_from_the_resume_and_emails_are_not_links():
    found = URL_RE.findall("rahul.menon@example.com | linkedin.com/in/rahul-m | github.com/rahulm")
    assert found == ["linkedin.com/in/rahul-m", "github.com/rahulm"]
