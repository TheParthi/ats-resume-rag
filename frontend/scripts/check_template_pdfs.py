"""Re-read the template test PDFs with PyMuPDF and check them against what was printed.

Called by scripts/template-export-test.mjs with the manifest path; prints a JSON list to stdout.
Per PDF it reports:
  allTextFound      every resume line is in the extracted text (whitespace and hyphen-wrap
                    normalised; a line counts if found with spaces collapsed or removed)
  pages / pagesOk   PDF page count equals the builder's prediction and is within the target
  blankPages        pages with no text at all
  readingOrderOk    section headings, read top-to-bottom then left-to-right (a simple ATS
                    reader), appear in the user's sectionOrder
  streamOrderOk     the same, in the PDF's own text order
  sectionContentOk  in that top-to-bottom reading, each section's lines sit between its
                    heading and the next one
  columns           1, or 2 when a vertical gutter separates two runs of body text
  outsidePage       text spans drawn outside the page box
  orphanHeadings    headings that are the last text in their column on a page that is not the last
"""
import json
import re
import sys
import unicodedata

import fitz  # PyMuPDF

NO_CLIP = fitz.TEXT_PRESERVE_WHITESPACE | fitz.TEXT_PRESERVE_LIGATURES  # no TEXT_MEDIABOX_CLIP


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKC", s).replace("­", "").lower()
    s = s.replace("‐", "-").replace("‑", "-")
    s = re.sub(r"-\s*\n\s*", "-", s)  # a wrap right after a hyphen
    return re.sub(r"\s+", " ", s).strip()


def squash(s: str) -> str:
    return re.sub(r"\s+", "", s)


def lines_of(page, flags=None):
    d = page.get_text("dict", flags=flags) if flags is not None else page.get_text("dict")
    out = []
    for b in d["blocks"]:
        if b.get("type") != 0:
            continue
        for ln in b["lines"]:
            text = "".join(sp["text"] for sp in ln["spans"])
            if text.strip():
                out.append({"text": text, "bbox": ln["bbox"]})
    return out


def detect_columns(pages_lines, page_w, page_h):
    """2 when some x in the middle band is crossed by no body line, with enough text either side
    that overlaps vertically; otherwise 1."""
    for pi, lines in enumerate(pages_lines):
        body = [l for l in lines if pi > 0 or l["bbox"][1] > page_h * 0.16]
        if len(body) < 8:
            continue
        for x in range(int(page_w * 0.22), int(page_w * 0.78), 3):
            if any(l["bbox"][0] < x < l["bbox"][2] for l in body):
                continue
            left = [l for l in body if l["bbox"][2] <= x]
            right = [l for l in body if l["bbox"][0] >= x]
            if len(left) < 4 or len(right) < 4:
                continue
            top = max(min(l["bbox"][1] for l in left), min(l["bbox"][1] for l in right))
            bot = min(max(l["bbox"][3] for l in left), max(l["bbox"][3] for l in right))
            if bot - top > page_h * 0.25:
                return 2
    return 1


def check(item):
    doc = fitz.open(item["file"])
    page_w, page_h = doc[0].rect.width, doc[0].rect.height
    pages_lines = [lines_of(p) for p in doc]
    stream_text = "\n".join(p.get_text("text") for p in doc)
    nt = norm(stream_text)
    sq = squash(nt)

    missing = [ln for ln in item["lines"] if norm(ln) not in nt and squash(norm(ln)) not in sq]
    blank = sum(1 for p in doc if not p.get_text("text").strip())

    outside = 0
    for p in doc:
        r = p.rect
        for ln in lines_of(p, NO_CLIP):
            x0, y0, x1, y1 = ln["bbox"]
            if x0 < r.x0 - 1 or y0 < r.y0 - 1 or x1 > r.x1 + 1 or y1 > r.y1 + 1:
                outside += 1

    # Visual reading order: page, then rows (3pt bands), then left to right.
    flat = []
    for pi, lines in enumerate(pages_lines):
        for l in lines:
            flat.append((pi, round(l["bbox"][1] / 3), l["bbox"][0], l))
    flat.sort(key=lambda t: (t[0], t[1], t[2]))
    visual = [norm(t[3]["text"]) for t in flat]
    stream = [norm(l["text"]) for lines in pages_lines for l in lines]

    headings = [norm(h) for h in item["headings"]]

    def order_ok(seq):
        pos = []
        for h in headings:
            idx = next((i for i, t in enumerate(seq) if t == h), None)
            if idx is None:
                return False, None
            pos.append(idx)
        return pos == sorted(pos), pos

    reading_ok, vpos = order_ok(visual)
    stream_ok, _ = order_ok(stream)

    # Each section's lines between its heading and the next heading (visual order).
    content_ok = None
    if vpos:
        content_ok = True
        bounds = vpos + [len(visual)]
        for hi, h in enumerate(item["headings"]):
            lo, hi_ = bounds[hi], bounds[hi + 1]
            for ln in item["sections"].get(h, []):
                target = norm(ln)
                # found somewhere between this heading and the next one
                inside = any(
                    len(t) >= 6 and (target.startswith(t) or target[:30] in t) for t in visual[lo + 1 : hi_]
                )
                if not inside:
                    content_ok = False
                    break
            if not content_ok:
                break

    # Orphan headings: last text in its column on a page that is not the last one.
    orphans = []
    for pi, lines in enumerate(pages_lines[:-1]):
        for l in lines:
            if norm(l["text"]) not in headings:
                continue
            x0, _, x1, y1 = l["bbox"]
            below = [o for o in lines if o is not l and o["bbox"][1] > y1 - 1 and o["bbox"][0] < x1 and o["bbox"][2] > x0]
            if not below:
                orphans.append(l["text"].strip())

    pages = len(doc)
    pages_ok = pages == item["predictedPages"] and (pages <= item["pageTarget"] or item["fitOverflow"])
    return {
        "template": item["template"],
        "variant": item["variant"],
        "pages": pages,
        "predictedPages": item["predictedPages"],
        "pageTarget": item["pageTarget"],
        "pagesOk": pages_ok,
        "k": item["k"],
        "allTextFound": not missing,
        "missing": missing,
        "blankPages": blank,
        "outsidePage": outside,
        "readingOrderOk": bool(reading_ok),
        "streamOrderOk": bool(stream_ok),
        "sectionContentOk": content_ok,
        "columns": detect_columns(pages_lines, page_w, page_h),
        "orphanHeadings": orphans,
    }


def main():
    manifest = json.load(open(sys.argv[1], encoding="utf-8"))
    print(json.dumps([check(it) for it in manifest]))


if __name__ == "__main__":
    main()
