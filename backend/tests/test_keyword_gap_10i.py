"""10I: keyword gap is repeatable and offline; the AI requirement reader is cached per job text."""
import itertools
import json

from app import keyword_gap, matching

RESUME = ("Asha Rao\nasha@example.com\nSKILLS\nPython, SQL, Excel, Power BI\nEXPERIENCE\nData Analyst, Acme Retail, "
          "Jan 2023 - Present\n- Built Power BI dashboards from SQL queries for 12 stores\n- Automated reports in Python\n"
          "EDUCATION\nB.Sc Mathematics, 2022")
JD = ("Data Analyst\nRequirements:\n- 2+ years of experience\n- Strong SQL and Python\n- Tableau or Power BI\n"
      "- Stakeholder communication\n- Experience with Snowflake and dbt\nNice to have: Airflow")


def test_same_input_gives_the_same_result_every_time(monkeypatch):
    calls = []
    monkeypatch.setattr(matching, "ask_llm", lambda *a, **k: calls.append(1) or "[]")
    first = keyword_gap.keyword_gap(RESUME, JD)
    for _ in range(20):
        assert keyword_gap.keyword_gap(RESUME, JD) == first
    assert calls == []                                     # no AI call at all
    assert first["method"] == "rules" and first["total"] == len(first["present"]) + len(first["missing"])


def test_varying_ai_answers_cannot_change_the_keyword_gap(monkeypatch):
    answers = itertools.cycle([json.dumps([{"text": "Stakeholder communication", "quote": "Stakeholder communication"}]),
                               json.dumps([{"text": "Python programming skill", "quote": "Strong SQL and Python"}])])
    monkeypatch.setattr(matching, "ask_llm", lambda *a, **k: next(answers))
    assert keyword_gap.keyword_gap(RESUME, JD) == keyword_gap.keyword_gap(RESUME, JD)


def test_every_keyword_comes_from_the_job_text_and_evidence_from_the_resume(monkeypatch):
    k = keyword_gap.keyword_gap(RESUME, JD)
    low = JD.lower()
    for name in k["present"] + k["missing"]:
        assert any(w.lower() in low for w in name.replace("/", " ").split()), name     # nothing invented
    for name, line in k["evidence"].items():
        assert line in RESUME, name
    assert "SQL" in k["present"] and "Python" in k["present"] and any("snowflake" in m.lower() for m in k["missing"])


def test_ai_requirement_reading_is_cached_per_job_text(monkeypatch):
    seq = iter([json.dumps([{"text": "SQL", "quote": "Strong SQL and Python"}]),
                json.dumps([{"text": "Python", "quote": "Strong SQL and Python"}])])
    calls = []

    def fake(*a, **k):
        calls.append(1)
        return next(seq)
    monkeypatch.setattr(matching, "ask_llm", fake)
    a, _ = matching.requirements(JD)
    b, _ = matching.requirements(JD)
    assert a == b and len(calls) == 1                      # second identical job: same reading, no second AI call


def test_failed_ai_reading_is_not_cached(monkeypatch):
    state = {"n": 0}

    def flaky(*a, **k):
        state["n"] += 1
        if state["n"] == 1:
            raise matching.LLMError("down")
        return json.dumps([{"text": "SQL", "quote": "Strong SQL and Python"}])
    monkeypatch.setattr(matching, "ask_llm", flaky)
    _, s1 = matching.requirements(JD)
    _, s2 = matching.requirements(JD)
    assert s1 == "rules" and s2 == "llm"


# ---- 10J edge cases -------------------------------------------------------------------------------------------
import pytest  # noqa: E402

EJD = "Requirements:\n- Strong SQL and Python\n- Experience with Snowflake\n- Kubernetes"
ER = "SKILLS\nPython, SQL\nEXPERIENCE\n- Built APIs"


def _pm(r, j):
    out = keyword_gap.keyword_gap(r, j)
    return out["present"], out["missing"], out["total"]


def test_case_punctuation_and_duplicates_do_not_change_the_result():
    base = _pm(ER, EJD)
    assert base == (["SQL", "Python"], ["Snowflake", "Kubernetes"], 4)
    assert _pm(ER.upper(), EJD.lower()) == base
    assert _pm(ER.replace(",", ";"), EJD.replace("Python", "Python.")) == base
    assert _pm(ER, EJD + "\n- SQL\n- sql\n- Python") == base


def test_abbreviations_and_plurals_match():
    assert _pm("SKILLS\nK8s, Postgres", "Requirements:\n- Kubernetes\n- PostgreSQL")[1] == []
    assert _pm("SKILLS\nREST API, dashboard", "Requirements:\n- REST APIs\n- dashboards")[1] == []


@pytest.mark.parametrize("resume,jd", [("", ""), ("   ", " \n "), (ER, ""), ("", EJD)])
def test_empty_input_never_raises(resume, jd):
    present, missing, total = _pm(resume, jd)
    assert total == len(present) + len(missing)
    if not resume.strip():
        assert present == []


@pytest.mark.xfail(strict=True, reason="Known limitation (10J): 'No experience with X' still counts X as present.")
def test_negated_skill_is_not_counted_as_present():
    assert "Kubernetes" not in _pm("SKILLS\nPython\nNo experience with Kubernetes", EJD)[0]
