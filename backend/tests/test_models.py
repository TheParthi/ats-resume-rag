import pytest
from pydantic import ValidationError

from app.models import Edit, ResumeDocument, build, details, rebuild, validate_edit
from tests.test_structure_skills import RESUME


def test_build_is_complete_and_repeatable():
    a, b = build(RESUME), build(RESUME)
    assert a.model_dump(exclude={"source"}) == b.model_dump(exclude={"source"})
    assert a.contact["email"].value == "kavya.raman@example.com" and a.contact["email"].lines
    assert [j.company for j in a.experience] == ["Acme Retail", "Beta Foods"]
    assert {s.name for s in a.skills} >= {"Power BI", "PostgreSQL"}
    assert next(s for s in a.skills if s.name == "Power BI").used_in_work
    assert a.section_order[:3] == ["summary", "skills", "experience"]


def test_round_trip_through_json():
    doc = build(RESUME)
    again = ResumeDocument.model_validate_json(doc.model_dump_json(by_alias=True))
    assert again == doc and doc.model_dump(by_alias=True)["schema"] == "resume/1"


def test_server_ignores_a_changed_structure():
    raw = build(RESUME).model_dump(by_alias=True)
    raw["skills"].append({"name": "Kubernetes", "lines": [0], "used_in_work": True})
    raw["experience"] = []
    raw["warnings"].append({"code": "fake", "message": "x"})
    clean = rebuild(ResumeDocument.model_validate(raw))
    assert "Kubernetes" not in {s.name for s in clean.skills} and len(clean.experience) == 2
    assert all(w.code != "fake" for w in clean.warnings)


def test_corrections_are_kept_apart_from_what_was_read():
    doc = build(RESUME)
    doc.edits.append(Edit(path="contact.email", value="kavya@new.example", at="2026-12-04"))
    d = details(rebuild(doc))
    assert d["email"] == "kavya@new.example" and d["email_corrected"]
    assert rebuild(doc).contact["email"].value == "kavya.raman@example.com"


@pytest.mark.parametrize("bad", [
    {"lines": [{"n": 0, "text": "x" * 1501, "section": "top"}]},
    {"extra": 1}, {"schema": "resume/9"},
    {"edits": [{"path": "skills", "value": "Java", "at": "x"}]}])
def test_bad_documents_are_refused(bad):
    raw = build(RESUME).model_dump(by_alias=True) | bad
    with pytest.raises(ValidationError):
        ResumeDocument.model_validate(raw)


@pytest.mark.parametrize("path,value,ok", [("contact.email", "a@b.co", True), ("contact.email", "nope", False),
                                           ("contact.phone", "+91 98765 43210", True), ("contact.phone", "12", False),
                                           ("experience", "x", False)])
def test_edit_validation(path, value, ok):
    assert (validate_edit(path, value) is None) == ok


def test_partial_resume():
    doc = build("Just a name\nSome words about me")
    assert doc.experience == [] and doc.contact["email"] is None and doc.lines
