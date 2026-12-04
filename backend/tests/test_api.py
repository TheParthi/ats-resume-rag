"""The real HTTP endpoints, without the AI."""
import threading
import time

import pytest
from fastapi.testclient import TestClient

from app import cover_letter as letters
from app.main import app
from tests import resume_files as f
from tests.test_structure_skills import RESUME

client = TestClient(app)


def upload(name, data):
    return client.post("/parse", files={"file": (name, data)})


def test_upload_then_score_then_match():
    doc = upload("cv.docx", f.docx(f.docx_header_contact)).json()
    assert doc["details"]["email"] == "kavya.raman@example.com"
    codes = [w["code"] for w in doc["warnings"]]
    assert "contact_in_header" in codes
    score = client.post("/score", json={"resume_text": RESUME, "use_llm": False, "warnings": codes, "pages": doc["pages"]}).json()
    assert score["ats_score"] and len(score["categories"]) == 6
    match = client.post("/match", json={"resume_text": RESUME, "jd_text": "Required: Java, SQL", "use_llm": False}).json()
    assert match["must"] == {"total": 2, "met": match["must"]["met"], "percent": match["must"]["percent"]}


@pytest.mark.parametrize("name,data,status", [("a.exe", b"MZ" + b"0" * 99, 400), ("a.pdf", b"", 400),
                                              ("big.pdf", b"%PDF-" + b"0" * 5_300_000, 413)], ids=["exe", "empty", "big"])
def test_refused_uploads_say_why(name, data, status):
    r = upload(name, data)
    assert r.status_code == status and "Traceback" not in r.text and len(r.json()["detail"]) > 15


def test_huge_text_is_refused():
    r = client.post("/score", json={"resume_text": "a " * 40_000})
    assert r.status_code == 422 and "too long" in r.json()["detail"]


def test_errors_do_not_leak_details(monkeypatch):
    def broken(*a, **k):
        raise RuntimeError("secret path C:/keys")
    monkeypatch.setattr("app.main.analyze", broken)
    r = client.post("/match", json={"resume_text": RESUME, "jd_text": "x"})
    assert r.status_code == 500 and "secret" not in r.text


def test_one_upload_does_not_block_others():
    """Audit: everyone waited while a big file was read."""
    doc = f.fitz.open()
    for i in range(14):
        page = doc.new_page()
        for k in range(60):
            page.insert_text((40, 30 + k * 12), f"line {i} {k} data analyst sql excel power bi reports " * 2, fontsize=7)
    worker = threading.Thread(target=upload, args=("big.pdf", doc.tobytes()))
    worker.start()
    slowest = 0.0
    while worker.is_alive():
        start = time.time()
        client.get("/health")
        slowest = max(slowest, time.time() - start)
    assert slowest < 0.3


def test_cover_letter_is_checked(monkeypatch):
    """Audit: letters claimed Excel when the resume says only Microsoft Office."""
    replies = iter(["I know Excel and led 75 people.", "I know Power BI and built a dashboard for 40 managers."])
    monkeypatch.setattr(letters, "ask_llm", lambda *a, **k: next(replies))
    assert letters.cover_letter(RESUME)["check"] == []
    assert letters.unsupported("I know Excel and led 75 people.", RESUME) == ["Excel", "75"]


def test_the_resume_reaches_the_cover_letter_prompt(monkeypatch):
    """Found during Phase 1: a missing f-prefix sent "{safe_text(...)}" instead of the resume."""
    seen = []
    monkeypatch.setattr(letters, "ask_llm", lambda prompt, **k: seen.append(prompt) or "Power BI dashboards.")
    letters.cover_letter(RESUME, "Data analyst job", name="Kavya")
    assert "Built a Power BI sales dashboard" in seen[0] and "Data analyst job" in seen[0] and "{" not in seen[0]
