"""
Scanned PDFs -> text lines, with RapidOCR (Apache-2.0, ONNX models shipped inside the package,
so nothing is downloaded while the site runs).

Only used when a PDF page has (almost) no text but does have a picture. It runs inside the
isolated reading process (parsing.parse_safely), so its time and memory are limited too.
"""
from __future__ import annotations

import re

import fitz

OCR_PAGES = 2            # a scanned resume longer than this gets a warning, not more work
DPI = 200
RETRY_DPI = 300
UNSURE = 0.80            # RapidOCR line score below this = the line may be misread

_engine = None
_MONTH_STUCK = re.compile(r"(?<=[A-Za-z])(?=(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*['’ ]?\d)")


_GLUED = re.compile(r"\b([A-Z]?[a-z]{2,})([A-Z][a-z]{2,})\b")
_KEEP: set[str] | None = None


def _keep() -> set[str]:
    """Names that really are written together (JavaScript, HubSpot): never split them."""
    global _KEEP
    if _KEEP is None:
        from app.job_tags import TECH
        _KEEP = {n for k, v in TECH.items() for n in [k, *v] for n in n.split() if _GLUED.fullmatch(n)}
        _KEEP |= {"LinkedIn", "YouTube", "WordPress", "PowerPoint", "QuickBooks", "SharePoint", "OneDrive", "GitHub",
                  "GitLab", "DevOps", "FastAPI", "MongoDB", "MySQL", "PostgreSQL", "TypeScript", "JavaScript", "HubSpot"}
    return _KEEP


def _fix(text: str) -> str:
    """Common recognition slips: a month glued to the word before it ("BSep'22"), and a capital I
    read as a small l in Title Case lines such as a name ("Priya lyer")."""
    text = _MONTH_STUCK.sub(" ", text)
    text = _GLUED.sub(lambda m: m.group(0) if m.group(0) in _keep() else f"{m.group(1)} {m.group(2)}", text)
    words = text.split()
    if 1 < len(words) <= 5 and sum(w[:1].isupper() for w in words) >= len(words) - 1:
        words = ["I" + w[1:] if re.fullmatch(r"l[a-z]{2,}", w) else w for w in words]
        text = " ".join(words)
    return text


def _ocr():
    global _engine
    if _engine is None:
        from rapidocr import RapidOCR
        _engine = RapidOCR(params={"Global.log_level": "critical"})
    return _engine


def _rows(boxes, texts, scores) -> list[tuple[str, float]]:
    """Words found on the page -> lines in reading order (top to bottom, then left to right)."""
    items = []
    for box, text, score in zip(boxes, texts, scores):
        ys = [p[1] for p in box]
        xs = [p[0] for p in box]
        items.append({"top": min(ys), "bottom": max(ys), "left": min(xs), "text": text.strip(), "score": float(score)})
    items.sort(key=lambda i: (i["top"], i["left"]))
    rows: list[list[dict]] = []
    for it in items:
        if not it["text"]:
            continue
        last = rows[-1] if rows else None
        mid = (it["top"] + it["bottom"]) / 2
        if last and last[0]["top"] <= mid <= last[0]["bottom"]:
            last.append(it)
        else:
            rows.append([it])
    out = []
    for row in rows:
        row.sort(key=lambda i: i["left"])
        out.append((_fix(" ".join(i["text"] for i in row)), min(i["score"] for i in row)))
    return out


def _page(page, dpi: int) -> list[tuple[str, float]]:
    pix = page.get_pixmap(dpi=dpi, colorspace=fitz.csGRAY)
    res = _ocr()(pix.tobytes("png"))
    return _rows(res.boxes, res.txts, res.scores) if res.txts else []


def read_scanned(data: bytes) -> dict:
    """Same shape as pdf_reader.read_pdf(), plus the share of lines that may be misread."""
    doc = fitz.open(stream=data, filetype="pdf")
    pages, unsure, total = [], 0, 0
    with doc:
        for page in list(doc)[:OCR_PAGES]:
            lines = _page(page, DPI)
            if any(s < UNSURE for _, s in lines):          # a line was hard to read: try once more, sharper
                sharper = _page(page, RETRY_DPI)
                if sum(s < UNSURE for _, s in sharper) < sum(s < UNSURE for _, s in lines):
                    lines = sharper
            total += len(lines)
            unsure += sum(s < UNSURE for _, s in lines)
            pages.append([{"text": t, "where": "body"} for t, _ in lines])
        warnings = [("read_from_picture",
                     "This PDF is a picture, so its text was read with text recognition. "
                     "Check your name, email and phone below — they may contain mistakes.")]
        if doc.page_count > OCR_PAGES:
            warnings.append(("too_many_pages", f"Only the first {OCR_PAGES} pages of this scan were read."))
        if total and unsure / total > 0.15:
            warnings.append(("unclear_scan", f"{unsure} of {total} lines were hard to read. "
                             "A clearer scan, or a PDF saved from Word or Google Docs, will give better results."))
        return {"lines": pages, "pages": doc.page_count, "hidden": [], "links": [], "warnings": warnings,
                "pictures": len(pages), "unsure": unsure, "total": total}
