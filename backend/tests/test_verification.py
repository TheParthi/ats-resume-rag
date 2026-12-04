"""Defects found by the independent verification on 4 December 2026."""
import random

import pytest

from app import skills
from app.matching import analyze
from app.parsing import extract_text
from app.resume.structure import analyze_text
from tests import resume_files as f

NL = chr(10)

PROSE = """Asha Iyer
asha@example.com | +91 90000 11111
Skills
JavaScript, Google Analytics, Excellent communication
Experience
Marketing Executive, Gofer Media  Jan 2022 - Present
• Ran a Go-to-market plan with a Rust-resistant packaging client and the Swift delivery team
• Used Spark AR for 12 Instagram filters, cut cost by 20 percent
• Excel-lent results for the Scala Foods account and Javanese clients
Education
BBA, 2021"""


@pytest.mark.parametrize("name", ["Java", "Excel", "Go", "R", "C", "Rust", "Swift", "Spark", "Scala", "Python"])
def test_ordinary_words_are_not_skills(name):
    assert skills.find(name, analyze_text(PROSE)).status == "none"


@pytest.mark.parametrize("line,name", [("Built reports in Excel for 40 managers", "Excel"),
                                       ("Processed 2 TB of logs using Spark", "Spark"),
                                       ("Wrote the iOS app in Swift and Kotlin", "Swift"),
                                       ("Cleaned data with Excel, SQL and Power BI", "Excel")])
def test_real_use_in_a_sentence_still_counts(line, name):
    r = analyze_text(f"Experience{NL}Analyst, Acme  Jan 2022 - Present{NL}- {line}")
    assert skills.find(name, r).status == "shown"


@pytest.mark.parametrize("jd", ["Required: SQL. Python is a plus. Tableau preferred.",
                                NL.join(["Requirements:", "- SQL", "Preferred:", "- Python", "- Tableau"])])
def test_must_and_nice_in_one_paragraph(jd):
    pri = {q["requirement"]: q["priority"] for q in analyze(PROSE, jd, use_llm=False)["requirements"]}
    assert pri == {"SQL": "must", "Python": "nice", "Tableau": "nice"}


def test_damaged_files_never_crash():
    random.seed(7)
    base = [("a.pdf", f.pdf(f.pdf_single)), ("a.docx", f.docx(f.docx_simple))]
    for _ in range(300):
        name, data = random.choice(base)
        b = bytearray(data)
        for _ in range(random.randint(1, 40)):
            b[random.randrange(len(b))] = random.randrange(256)
        if random.random() < 0.3:
            b = b[:random.randrange(len(b))]
        try:
            extract_text(name, bytes(b))
        except ValueError:
            pass
