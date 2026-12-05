"""Phase 2: reading scanned resumes, and the clean-ups for common recognition slips."""
import fitz

from app.models import build
from app.parsing import extract_text
from app.resume.ocr import _fix
from app.resume.structure import _heading, analyze_text


def _picture_pdf(lines):
    src = fitz.open()
    page = src.new_page()
    for k, l in enumerate(lines):
        page.insert_text((50, 60 + k * 18), l, fontsize=11)
    pix = page.get_pixmap(dpi=200, colorspace=fitz.csGRAY)
    out = fitz.open()
    out.new_page(width=page.rect.width, height=page.rect.height).insert_image(page.rect, stream=pix.tobytes("png"))
    return out.tobytes()


RESUME = ["Meera Krishnan", "meera.k@example.com | +91 98765 43210 | Chennai, India", "Skills",
          "Python, SQL, Excel, Power BI", "Experience", "Data Analyst, Orbit Health   Jan 2023 - Present",
          "• Built 12 dashboards used by the finance team every week", "• Cut report preparation time by 30 percent",
          "Education", "B.Sc Statistics, Example University, 2022"]


def test_scanned_pdf_is_read_with_text_recognition():
    r = extract_text("scan.pdf", _picture_pdf(RESUME))
    assert r["method"] == "ocr" and not r["needs_ocr"]
    assert "meera.k@example.com" in r["text"] and "Orbit Health" in r["text"]
    codes = [w["code"] for w in r["warnings"]]
    assert "read_from_picture" in codes and "scanned" not in codes


def test_scanned_resume_is_marked_less_certain():
    r = extract_text("scan.pdf", _picture_pdf(RESUME))
    ocr = build(r["text"], fmt="pdf", method="ocr")
    text = build(r["text"], fmt="pdf")
    assert ocr.source.method == "ocr"
    assert ocr.contact["email"].confidence < text.contact["email"].confidence


def test_blank_picture_still_says_it_cannot_be_read():
    r = extract_text("blank.pdf", _picture_pdf([" "]))
    assert r["method"] == "text" and r["needs_ocr"]
    assert any(w["code"] == "scanned" for w in r["warnings"])


def test_recognition_slips_are_fixed():
    assert _fix("Marketing Executive, Delta Motors BSep'22 - Nov'24") == "Marketing Executive, Delta Motors B Sep'22 - Nov'24"
    assert _fix("Priya lyer") == "Priya Iyer"
    assert _fix("MathematicsTeacher, Pioneer Pharma B") == "Mathematics Teacher, Pioneer Pharma B"
    assert _fix("Used HubSpot, JavaScript and LinkedIn") == "Used HubSpot, JavaScript and LinkedIn"
    assert _fix("led the team of five") == "led the team of five"


def test_heading_without_spaces():
    assert _heading("TECHNICALSKILLS") == ("skills", "")


def test_wrapped_bullet_is_not_taken_as_the_next_company():
    r = analyze_text("Jane Doe\nExperience\nAccountant, Acme Retail A   Oct 2023 - Present\n"
                     "• Reconciled 54 vendor accounts across teams, reviewed\nweekly with stakeholders\n"
                     "Audit Associate, Pioneer Pharma B   Dec 2022 - Sep 2023\n• Prepared GST returns")
    assert [j.company for j in r.jobs] == ["Acme Retail A", "Pioneer Pharma B"]
