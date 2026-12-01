"""
Resume text extraction.

Goal of this module: take an uploaded resume file (PDF / DOCX / TXT) and pull out
its plain text, plus a few facts about it (format, page count, word count).
Everything else in the platform — scoring, keyword matching, AI rewriting — runs
on the text this module produces. So this is the foundation.

Libraries used (all free / open-source):
- fitz  = PyMuPDF, reads PDF files.
- docx  = python-docx, reads Word .docx files.
"""

import fitz  # PyMuPDF
from docx import Document
import io

# File types we can read right now. (.doc and scanned-PDF OCR come in a later step.)
SUPPORTED_EXTENSIONS = {".pdf", ".docx", ".txt"}


def _extension(filename: str) -> str:
    """Return the lowercase extension including the dot, e.g. '.pdf'. '' if none."""
    if "." not in filename:
        return ""
    return "." + filename.rsplit(".", 1)[-1].lower()


def _from_pdf(data: bytes) -> tuple[str, int]:
    """Extract text from a PDF. Returns (text, page_count)."""
    parts = []
    # Open the PDF from the raw bytes we received (no temp file needed).
    with fitz.open(stream=data, filetype="pdf") as doc:
        page_count = doc.page_count
        for page in doc:
            parts.append(page.get_text())
    return "\n".join(parts), page_count


def _from_docx(data: bytes) -> str:
    """Extract text from a Word .docx file (paragraphs + table cells)."""
    document = Document(io.BytesIO(data))
    lines = [p.text for p in document.paragraphs]
    # Word resumes often put details in tables, so read those cells too.
    for table in document.tables:
        for row in table.rows:
            for cell in row.cells:
                if cell.text:
                    lines.append(cell.text)
    return "\n".join(lines)


def extract_text(filename: str, data: bytes) -> dict:
    """
    Main entry point. Given a filename and its raw bytes, return a dict with the
    extracted text and metadata. Raises ValueError for an unsupported file type.
    """
    ext = _extension(filename)
    if ext not in SUPPORTED_EXTENSIONS:
        raise ValueError(
            f"Unsupported file type '{ext or 'unknown'}'. "
            f"Please upload a PDF, DOCX or TXT file."
        )

    page_count = None
    if ext == ".pdf":
        text, page_count = _from_pdf(data)
    elif ext == ".docx":
        text = _from_docx(data)
    elif ext == ".txt":
        # errors='ignore' = drop any bytes we can't decode instead of crashing.
        text = data.decode("utf-8", errors="ignore")

    text = text.strip()
    words = text.split()

    # Heuristic flag: a PDF that yielded almost no text is probably a *scanned*
    # image (a photo of a resume). Those need OCR, which we add in a later step.
    needs_ocr = bool(ext == ".pdf" and len(words) < 30)

    return {
        "filename": filename,
        "format": ext.lstrip("."),
        "pages": page_count,
        "char_count": len(text),
        "word_count": len(words),
        "needs_ocr": needs_ocr,
        "text": text,
    }
