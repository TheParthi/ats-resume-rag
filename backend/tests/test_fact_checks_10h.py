"""10H: invented qualifications, scale and employers are caught (offline; no AI call)."""
from app.cover_letter import unsupported
from app.optimize import validate_rewrite

RESUME = "Asha Rao\nData Analyst, Acme Retail, 2025-present\n- Built REST APIs in Python for the billing service\nB.Sc Mathematics"
SRC = "Built REST APIs in Python for the billing service"


def test_cover_letter_flags_invented_degree_certification_and_employer():
    bad = unsupported("I hold a PhD and worked at Google as an engineer. As a certified Scrum Master with a master's degree.", RESUME)
    low = [b.lower() for b in bad]
    assert "phd" in low and "google" in low and any(b.startswith("certif") for b in low) and "master's" in low


def test_cover_letter_keeps_supported_facts_clean():
    assert unsupported("At Acme Retail I built REST APIs in Python for the billing service.", RESUME) == []


def test_rewrite_rejects_invented_claims():
    for after in ("Built REST APIs in Python for the billing service, earning a certification",
                  "Built REST APIs in Python for the billing service as a certified engineer with a master's degree",
                  "Built REST APIs in Python for the billing service at google",
                  "Built REST APIs in Python for the billing service used by millions of customers"):
        assert validate_rewrite(SRC, after, SRC), after


def test_rewrite_still_accepts_an_honest_rewording():
    assert validate_rewrite(SRC, "Developed Python REST APIs for the billing service", SRC) is None
