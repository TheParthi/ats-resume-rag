"""Phase 5: evidence, career stage, builder round-trip, optimiser safety, Word export, export check, stage-aware jobs."""
import base64
import glob
import io
import json
import os
import zipfile
from datetime import date

import pytest
from fastapi.testclient import TestClient

from app.export_docx import Style, build_docx, compare, validate_docx
from app.main import app
from app.matching import analyze
from app.models import build
from app.optimize import apply_changes, validate_rewrite
from app.parsing import extract_text
from app.profile import classify
from app.recommend_stage import arrange
from app.resume.structure import analyze_text
from app.structured import StructuredResume, from_document, to_text
from tests.eval import phase5_eval
from tests.test_structure_skills import RESUME

client = TestClient(app)
CORPUS = sorted(glob.glob(os.path.join(os.path.dirname(__file__), "corpus", "files*", "*")))


def _structured(path: str) -> StructuredResume:
    r = extract_text(os.path.basename(path), open(path, "rb").read())
    return from_document(build(r["text"], fmt=r["format"]))


# ---------------------------------------------------------------- evidence
def test_requirements_carry_evidence_strength_and_confidence():
    out = analyze(RESUME, "Must have: SQL, Java, 5+ years experience. Nice to have: Power BI.", use_llm=False)
    for q in out["requirements"]:
        assert {"id", "category", "strength", "confidence", "evidence"} <= set(q)
        assert 0 <= q["confidence"] <= 1
        if q["status"] == "MISSING" and q["kind"] == "skill":     # a missing "5+ years" still shows the jobs it counted
            assert q["strength"] == "missing" and not q["evidence"]
        for e in q["evidence"]:
            assert e["context"] in ("employment", "internship", "project", "skills_list", "education", "summary", "other")


@pytest.mark.parametrize("cid,kw,need,expect", phase5_eval.SKILL_CASES, ids=[c[0] for c in phase5_eval.SKILL_CASES])
def test_skill_false_positives(cid, kw, need, expect):
    q = phase5_eval._req(phase5_eval._resume(**kw), need)
    assert bool(q and phase5_eval._present(q["status"])) is expect


def test_company_name_is_not_skill_evidence():
    q = phase5_eval._req(phase5_eval._resume(company="MySQL Cafe Pvt Ltd", work="Served customers."), "SQL")
    assert q["status"] == "MISSING"


# ---------------------------------------------------------------- career stage
@pytest.mark.parametrize("cid,text,expect", phase5_eval.STAGE_CASES, ids=[c[0] for c in phase5_eval.STAGE_CASES])
def test_stage(cid, text, expect):
    assert classify(analyze_text(text), today=phase5_eval.TODAY)["stage"] == expect


def test_unknown_stage_asks_and_answer_wins():
    r = analyze_text("Sam T\nsam@example.com\n\nSkills\nPython, SQL")
    out = classify(r, today=date(2026, 12, 5))
    assert out["stage"] == "unknown" and out["question"]["options"]
    assert classify(r, confirmed="fresher")["stage"] == "fresher"


def test_profile_endpoint():
    d = build(RESUME).model_dump(by_alias=True)
    out = client.post("/v2/profile", json={"resume": d}).json()
    assert out["stage"] in ("experienced", "senior", "fresher", "unknown", "career_switcher") and "evidence" in out


# ---------------------------------------------------------------- builder round-trip
def test_structured_round_trip_keeps_every_line():
    for path in CORPUS[:20]:
        s = _structured(path)
        again = from_document(build(to_text(s)))
        assert compare(s, to_text(again))["ok"], path


# ---------------------------------------------------------------- optimiser safety
@pytest.mark.parametrize("after,bad", [
    ("Built dashboards in Power BI for 3 teams.", False),
    ("Built dashboards in Tableau for 3 teams.", True),          # new tool
    ("Built dashboards in Power BI for 12 teams.", True),        # new number
    ("Led the dashboard programme in Power BI for 3 teams.", True),  # upgraded responsibility
    ("I built dashboards in Power BI for 3 teams.", True),       # first person
    ("Built dashboards in Power BI for Infosys and 3 teams.", True),  # new name
])
def test_validator_rejects_invented_facts(after, bad):
    before = "Made dashboards in Power BI for three teams."
    assert (validate_rewrite(before, after, before) is not None) is bad


def test_apply_changes_order_then_set_then_append_only_accepted():
    base = {"skillGroups": [{"name": "Skills", "items": ["Excel", "SQL", "Python"]}], "summary": "Old",
            "experience": [{"bullets": ["a", "b"]}]}
    changes = [
        {"id": "c1", "op": "set", "path": "summary", "value": "New", "status": "proposed"},
        {"id": "c2", "op": "order", "path": "skillGroups.0.items", "order": [2, 1], "status": "proposed"},
        {"id": "c3", "op": "append", "path": "skillGroups.0.items", "value": "Power BI", "status": "proposed"},
        {"id": "c4", "op": "set", "path": "experience.0.bullets.1", "value": "B", "status": "rejected_by_validator"},
    ]
    out = apply_changes(base, changes, accepted={"c1", "c2", "c3", "c4"})
    assert out["summary"] == "New"
    assert out["skillGroups"][0]["items"] == ["Python", "SQL", "Excel", "Power BI"]
    assert out["experience"][0]["bullets"] == ["a", "b"]           # validator-rejected never applies
    assert base["summary"] == "Old"                                 # base untouched
    assert apply_changes(base, changes, accepted={"c3"})["summary"] == "Old"


# ---------------------------------------------------------------- Word export
def test_docx_is_a_real_word_package():
    s = _structured(CORPUS[1])
    data = build_docx(s, Style())
    z = zipfile.ZipFile(io.BytesIO(data))
    assert {"[Content_Types].xml", "word/document.xml", "word/styles.xml", "word/numbering.xml"} <= set(z.namelist())
    doc = z.read("word/document.xml").decode()
    assert 'w:val="Heading1"' in doc and "<w:numPr>" in doc and 'w:w="11906"' in doc


@pytest.mark.parametrize("style", [Style(), Style(font="serif", size_pt=12, margin_mm=25, line=1.6, accent="#7a1f1f"),
                                   Style(size_pt=9, margin_mm=10, line=1.0)])
def test_docx_round_trip_over_corpus(style):
    for path in CORPUS:
        s = _structured(path)
        if len(to_text(s).split()) < 30:
            continue
        v = validate_docx(build_docx(s, style), s, style)
        assert v["ok"], (path, v["missing"])


def test_docx_check_catches_lost_text():
    s = next(x for x in map(_structured, CORPUS) if x.experience and x.experience[0].bullets)
    t = s.model_copy(deep=True)
    gone = t.experience[0].bullets.pop(0)
    v = validate_docx(build_docx(t, Style()), s, Style())
    assert not v["ok"] and any(gone[:30] in m for m in v["missing"])


def test_export_endpoints():
    s = _structured(CORPUS[1]).model_dump()
    r = client.post("/v2/exports/docx", json={"resume": s, "style": {"font": "serif", "size_pt": 11}})
    assert r.status_code == 200 and r.json()["validation"]["ok"]
    data = base64.b64decode(r.json()["file_b64"])
    v = client.post("/v2/exports/verify", files={"file": ("cv.docx", data)}, data={"resume": json.dumps(s)}).json()
    assert v["ok"] and v["format"] == "docx" and v["missing"] == [] and v["extra_pages_blank"] == 0
    same = client.post("/v2/structured/scores", json={"resume": s}).json()
    assert v["scores"]["ats_compatibility"]["score"] == same["ats_compatibility"]["score"]
    assert client.post("/v2/exports/docx", json={"resume": s, "style": {"size_pt": 30}}).status_code == 422
    assert client.post("/v2/exports/verify", files={"file": ("cv.docx", data)}, data={"resume": "{x"}).status_code == 422


# ---------------------------------------------------------------- stage-aware jobs
_JOBS = {"ok": True, "profile": {"titles": ["Data Analyst"]}, "buckets": {
    "strong": [{"id": "1", "title": "Data Analyst Intern", "level": "Internship", "fit_label": "Strong fit",
                "matched_skills": ["SQL", "Python", "Power BI"], "missing_skills": ["Tableau"]}],
    "good": [{"id": "2", "title": "Junior Data Analyst", "level": "Junior", "fit_label": "Good fit",
              "matched_skills": ["SQL", "Excel"], "missing_skills": ["R"]}],
    "stretch": [{"id": "3", "title": "Analyst", "level": "Mid", "fit_label": "Partial fit",
                 "matched_skills": ["SQL"], "missing_skills": ["dbt"]}]}}


def test_students_see_internships_first_experienced_see_none():
    student = arrange(_JOBS, RESUME, "second_year")
    assert student["sections"][0]["id"] == "internships" and [j["id"] for j in student["sections"][0]["jobs"]] == ["1"]
    senior = arrange(_JOBS, RESUME, "experienced")
    assert all(s["id"] != "internships" for s in senior["sections"])
    assert all(j["id"] != "1" for s in senior["sections"] for j in s["jobs"])


def test_each_job_explains_itself_and_nothing_is_invented():
    out = arrange(_JOBS, RESUME, "fresher")
    ids = {j["id"] for s in out["sections"] for j in s["jobs"]}
    assert ids <= {"1", "2", "3"}
    j = out["buckets"]["strong"][0]
    assert j["match_label"] == "strong" and "SQL" in j["why"] and j["missing"] == ["Tableau"]
    empty = arrange({**_JOBS, "buckets": {"strong": [], "good": [], "stretch": []}}, RESUME, "fresher")
    assert all(s["jobs"] == [] and s["note"] for s in empty["sections"])


# ---------------------------------------------------------------- evaluation floor
def test_evaluation_floor():
    res = phase5_eval.run()
    assert res["skills"]["false_positive_rate"] == 0 and res["skills"]["recall"] >= 0.9
    assert res["holdout_skills"]["precision"] >= 0.9
    assert res["priority"]["accuracy"] >= 0.9 and res["stage"]["accuracy"] >= 0.9
