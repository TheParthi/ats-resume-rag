"""Every case here was wrong in the Phase 0 audit, or protects something that was right."""
import pytest

from app.parsing import extract_text, parse_safely
from tests import resume_files as f



def CODES(r):
    return {w["code"] for w in r["warnings"]}


def files(*cases):
    """Parametrize with readable names (pytest would use the whole file as the name)."""
    return pytest.mark.parametrize("name,data,expect", [c[1:] for c in cases], ids=[c[0] for c in cases])


@files(("pdf", "a.pdf", f.pdf(f.pdf_single), None), ("docx", "a.docx", f.docx(f.docx_simple), None),
       ("txt", "a.txt", f.as_text(), None))
def test_simple_files(name, data, expect):
    r = extract_text(name, data)
    assert f.missing(r["text"]) == [] and f.in_order(r["text"], f.ALL)


def test_two_columns_are_not_mixed():
    r = extract_text("a.pdf", f.pdf(f.pdf_columns_by_row))
    assert f.missing(r["text"]) == []
    assert f.in_order(r["text"], f.LEFT) and f.in_order(r["text"], f.RIGHT)
    t = f.flat(r["text"])                                   # no job line between two skills
    assert not t.find("Python") < t.find("Data Analyst") < t.find("Power BI")
    assert "two_columns" in CODES(r)


def test_right_aligned_dates_stay_with_their_job():
    r = extract_text("a.pdf", f.pdf(f.pdf_dates_on_right))
    assert f.in_order(r["text"], ["Data Analyst, Acme", "Jan 2025 - Present", "Built dashboards",
                                  "Analyst, Beta Foods", "Jun 2022 - Dec 2024", "Cleaned price lists"])


def test_skill_grid_and_dates_are_not_a_second_column():
    """Two templates (Binary, Vector) were misread this way while fixing the columns."""
    r = extract_text("a.pdf", f.pdf(f.pdf_skill_grid))
    assert "two_columns" not in CODES(r)
    assert f.in_order(r["text"], ["Frontend Engineer", "2018 - 2021", "Shipped a dashboard", "SKILLS",
                                  "Jest", "Git", "EDUCATION", "2014 - 2018"])


@pytest.mark.parametrize("build", [f.docx_header_contact, f.docx_text_box, f.docx_table_columns,
                                   f.docx_merged_cells, f.docx_nested_table, f.docx_white_on_dark])
def test_word_layouts_lose_and_repeat_nothing(build):
    text = extract_text("a.docx", f.docx(build))["text"]
    assert f.missing(text) == []
    assert f.flat(text).count("kavya.raman@example.com") == 1


def test_word_table_keeps_its_place():
    text = extract_text("a.docx", f.docx(f.docx_table_columns))["text"]
    assert f.in_order(text, f.HEAD + f.LEFT + f.RIGHT + ["REFERENCES"])


@files(*[(f"pdf-{k}", "a.pdf", f.pdf_hidden(k), None) for k in
         ("white", "tiny", "invisible", "covered", "off-page", "behind")],
       *[(f"docx-{k}", "a.docx", f.docx_hidden(k), None) for k in ("hidden", "white", "tiny")])
def test_hidden_text_is_not_part_of_the_resume(name, data, expect):
    r = extract_text(name, data)
    assert "Kubernetes" not in r["text"]
    assert f.missing(r["text"]) == []
    assert "hidden_text" in CODES(r)


def test_white_text_on_a_dark_banner_is_kept():
    r = extract_text("a.pdf", f.pdf(f.pdf_dark_banner))
    assert f.missing(r["text"]) == [] and "hidden_text" not in CODES(r)


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "utf-16", "utf-16-le", "cp1252"])
def test_text_file_encodings(encoding):
    r = extract_text("a.txt", "\n".join(f.ALL).encode(encoding))
    assert f.missing(r["text"]) == []


def test_file_type_comes_from_the_content():
    assert f.missing(extract_text("a.pdf", f.docx(f.docx_simple))["text"]) == []


@files(
    ("password", "a.pdf", f.pdf(f.pdf_single, encryption=f.fitz.PDF_ENCRYPT_AES_256, user_pw="x", owner_pw="y"), "password"),
    ("old-word", "a.doc", bytes.fromhex("d0cf11e0a1b11ae1") + b"0" * 600, "docx"),
    ("expanding-docx", "a.docx", f.docx_expanding(), "too large"),
    ("broken-docx", "a.docx", b"PK" + b"0" * 500, "damaged"),
    ("image", "a.png", b"not a resume" * 40, "pdf"),
    ("empty", "a.pdf", b"", "empty"))
def test_bad_files_get_a_clear_message(name, data, expect):
    with pytest.raises(ValueError) as e:
        extract_text(name, data)
    assert expect in str(e.value).lower()


def test_damaged_pdf_is_reported():
    data = f.pdf(f.pdf_single)
    try:
        r = extract_text("a.pdf", data[:900])
    except ValueError:
        return
    assert "damaged" in CODES(r)


def test_scan_is_read_with_text_recognition():          # Phase 2: scans are read, not refused
    r = extract_text("a.pdf", f.pdf_scanned())
    assert r["method"] == "ocr" and not r["needs_ocr"]
    assert "read_from_picture" in CODES(r) and "Acme Retail" in r["text"]


def test_isolated_reading_gives_the_same_result_and_messages():
    data = f.docx(f.docx_simple)
    assert parse_safely("a.docx", data) == extract_text("a.docx", data)
    with pytest.raises(ValueError, match="too large"):
        parse_safely("a.docx", f.docx_expanding())
