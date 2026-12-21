"""Defects found by the 21 Dec 2026 accuracy audit (tests/eval/product_quality_eval.py)."""
from app.saas import inbox


def test_title_stops_where_the_sentence_continues():
    assert inbox.title_of("Thank you for applying to Kovaan",
                          "We have received your application for Data Analyst and will be in touch if there is a match.", "Kovaan") == "Data Analyst"
    assert inbox.title_of("Thanks for applying to Pinnacle", "Your application for DevOps Engineer has been received.", "Pinnacle") == "DevOps Engineer"


def test_sender_name_naming_the_employer():
    assert inbox.company_of("Quick question", "Could you share your notice period?", "Meena from Solaris", "recruiter@solaris.tech") == "Solaris"
    assert inbox.company_of("Online assessment for Trellis", "Please complete the test.", "CodeForge on behalf of Trellis",
                            "assessments@codeforge.dev") == "Trellis"
