"""The /v2 endpoints, compared with the old ones, without the AI."""
import json

import pytest
from fastapi.testclient import TestClient

from app import features
from app.main import app
from app.models import build
from tests import resume_files as f
from tests.test_structure_skills import RESUME

client = TestClient(app)
JD = "Must have: SQL, Java, 5+ years experience. Nice to have: Power BI."


def doc():
    return build(RESUME).model_dump(by_alias=True)


def test_parse_returns_a_document():
    r = client.post("/v2/resumes/parse", files={"file": ("cv.docx", f.docx(f.docx_header_contact))})
    assert r.status_code == 200 and r.json()["schema"] == "resume/1"
    assert r.json()["contact"]["email"]["value"] == "kavya.raman@example.com"
    assert "contact_in_header" in {w["code"] for w in r.json()["warnings"]}


def test_same_results_as_the_old_endpoints():
    old = client.post("/score", json={"resume_text": RESUME, "use_llm": False}).json()
    new = client.post("/v2/scores", json={"resume": doc(), "use_ai": False}).json()
    assert [c["score"] for c in old["categories"]] == [c["score"] for c in new["categories"]]
    assert new["version"] and new["models"] == []
    old = client.post("/match", json={"resume_text": RESUME, "jd_text": JD, "use_llm": False}).json()
    new = client.post("/v2/matches", json={"resume": doc(), "job": {"text": JD}, "use_ai": False}).json()
    assert old["fit_percent"] == new["fit_percent"] and new["job"]["requirements"]


def test_a_tampered_document_earns_nothing():
    d = doc()
    d["skills"].append({"name": "Java", "lines": [0], "used_in_work": True})
    d["experience"].append({"role": "CTO", "company": "X", "start": "2000-01", "end": None, "lines": [0], "bullets": []})
    new = client.post("/v2/matches", json={"resume": d, "job": {"text": JD}, "use_ai": False}).json()
    q = {x["requirement"]: x["status"] for x in new["requirements"]}
    assert q["Java"] == "MISSING" and q["5+ years experience"] == "MISSING"


@pytest.mark.parametrize("body", [{"resume": {"schema": "resume/1"}}, {"resume": "x"}, {}])
def test_invalid_documents(body):
    assert client.post("/v2/scores", json=body).status_code == 422


def test_switch_off(monkeypatch):
    monkeypatch.setenv("FEATURE_V2_API", "0")
    assert client.post("/v2/scores", json={"resume": doc()}).status_code == 404
    assert features.all_features() == {"v2_api": False}


def test_check_applies_corrections():
    d = doc()
    d["edits"] = [{"path": "contact.name", "value": "Kavya R.", "at": "2026-12-04"}]
    out = client.post("/v2/resumes/check", json={"resume": d}).json()
    assert out["details"]["name"] == "Kavya R." and out["details"]["name_corrected"]
