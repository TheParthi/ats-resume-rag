"""
PDF -> lines of visible text in reading order.

Two things plain text extraction gets wrong are handled here:
  * Hidden text (white on white, covered, tiny, off the page). Each piece of text is
    compared with a picture of the page: if a person can't see it, it isn't used.
  * Two columns that were saved row by row. The empty strip between the columns is found
    and each column is read from top to bottom.
"""
from __future__ import annotations

import re

import fitz  # PyMuPDF
import numpy as np

MAX_PAGES = 15
MIN_FONT = 4.0          # points; smaller text can't be read on paper
_ZOOM = 1.5
_DATE_LIKE = re.compile(r"(?i)\b(?:19|20)\d\d\b|\bpresent\b|\bcurrent\b")


def _visible(pix: np.ndarray, bbox, color) -> bool:
    """Would a person see text of this colour here?"""
    h, w, _ = pix.shape
    x0, y0, x1, y1 = (int(v * _ZOOM) for v in bbox)
    x0, y0, x1, y1 = max(0, x0), max(0, y0), min(w, x1 + 1), min(h, y1 + 1)
    if x1 - x0 < 2 or y1 - y0 < 2:
        return False                                       # outside the page
    area = pix[y0:y1, x0:x1].reshape(-1, 3).astype(np.int16)
    # The background is the most common colour behind the text.
    keys = (area[:, 0] >> 4) * 256 + (area[:, 1] >> 4) * 16 + (area[:, 2] >> 4)
    values, counts = np.unique(keys, return_counts=True)
    back = area[keys == values[counts.argmax()]].mean(axis=0)
    contrast = float(np.abs(np.array(color, dtype=float) - back).max())
    if contrast < 24:                                      # same colour as the background
        return False
    # Something must really be drawn there (not covered by a shape).
    return float(np.abs(area - back).max()) >= 0.3 * contrast


def _spans(page) -> tuple[list[dict], list[str]]:
    zoom = fitz.Matrix(_ZOOM, _ZOOM)
    pm = page.get_pixmap(matrix=zoom, alpha=False)
    pix = np.frombuffer(pm.samples, dtype=np.uint8).reshape(pm.height, pm.width, pm.n)[:, :, :3]
    trace = page.get_texttrace()
    total = sum(len(t["chars"]) for t in trace)
    drawn = sum(len(t["chars"]) for t in trace if t["type"] != 3)
    # A scan with a text layer: every letter is "invisible" on purpose, on top of the picture.
    scan_layer = total > 0 and drawn == 0 and bool(page.get_images())
    spans, hidden = [], []
    for t in trace:
        text = "".join(chr(c[0]) for c in t["chars"] if c[0] > 31)
        if not text.strip():
            continue
        color = t.get("color") or (0,)
        if len(color) == 1:
            rgb = [color[0] * 255] * 3
        elif len(color) == 4:
            rgb = [255 * (1 - c) * (1 - color[3]) for c in color[:3]]
        else:
            rgb = [c * 255 for c in color[:3]]
        ok = scan_layer or (t["type"] != 3 and t.get("opacity", 1) > 0.1
                            and t["size"] >= MIN_FONT and _visible(pix, t["bbox"], rgb))
        if ok:
            spans.append(fitz.Rect(t["bbox"]))
        else:
            hidden.append((text.strip(), fitz.Rect(t["bbox"])))
    return spans, hidden


def _lines(page, hidden) -> list[dict]:
    """The page's text lines, without hidden pieces."""
    out = []
    bad = [(" ".join(t.split()), r) for t, r in hidden]
    for block in page.get_text("dict", flags=fitz.TEXT_PRESERVE_WHITESPACE, clip=fitz.INFINITE_RECT())["blocks"]:
        for line in block.get("lines", []):
            if abs(line["dir"][1]) > 0.5:                  # sideways decoration
                continue
            parts = []
            for s in line["spans"]:
                r = fitz.Rect(s["bbox"])
                text = " ".join(s["text"].split())
                if any(text and (text == t or text in t or t in text) and (r & b).get_area() > 0.4 * min(
                        r.get_area(), b.get_area()) for t, b in bad):
                    continue
                parts.append(s)
            text = re.sub(r"\s+", " ", "".join(s["text"] for s in parts)).strip()
            if text:
                x0, x1 = min(s["bbox"][0] for s in parts), max(s["bbox"][2] for s in parts)
                y0, y1 = min(s["bbox"][1] for s in parts), max(s["bbox"][3] for s in parts)
                out.append({"text": text, "x0": x0, "x1": x1, "y0": y0, "y1": y1,
                            "size": max(s["size"] for s in parts),
                            "bold": all(s["flags"] & 16 for s in parts)})
    return out


def _same_row(a: dict, b: dict) -> bool:
    return abs((a["y0"] + a["y1"]) / 2 - (b["y0"] + b["y1"]) / 2) < 0.45 * min(a["y1"] - a["y0"], b["y1"] - b["y0"])


def _rows(lines: list[dict]) -> list[dict]:
    """Top to bottom, joining pieces that stand on the same row (job ... dates)."""
    out: list[dict] = []
    for ln in sorted(lines, key=lambda l: (round((l["y0"] + l["y1"]) / 2, 1), l["x0"])):
        if out and _same_row(out[-1], ln):
            row = out[-1]
            left, right = (row, ln) if row["x0"] <= ln["x0"] else (ln, row)
            gap = "   " if right["x0"] - left["x1"] > 12 else " "
            out[-1] = {**row, "text": left["text"] + gap + right["text"], "x0": left["x0"],
                       "x1": max(left["x1"], right["x1"]), "bold": row["bold"]}
        else:
            out.append(dict(ln))
    return out


def _gutter(lines: list[dict], width: float) -> float | None:
    """x of an empty strip that separates two real columns, or None."""
    if len(lines) < 8:
        return None
    best = None
    for x in range(int(width * 0.2), int(width * 0.8), 4):
        crossing = [l for l in lines if l["x0"] < x - 3 and l["x1"] > x + 3]
        left = [l for l in lines if l["x1"] <= x + 3]
        right = [l for l in lines if l["x0"] >= x - 3]
        if len(left) < 4 or len(right) < 4 or len(crossing) > 0.15 * len(lines):
            continue
        # Dates or places lined up on the right belong to the row beside them.
        beside = [r for r in right if any(_same_row(r, l) for l in left)]
        short = [r for r in right if len(r["text"]) <= 28]
        dates = [r for r in right if _DATE_LIKE.search(r["text"]) and len(r["text"]) <= 28]
        if len(dates) >= 0.6 * len(right) or (len(beside) == len(right) == len(short) and len(dates) * 2 >= len(right)):
            continue
        # A real column starts at one left edge and holds a fair share of the text. Skill grids
        # and scattered dates don't.
        edge = min(r["x0"] for r in right)
        share = sum(len(r["text"]) for r in right) / max(1, sum(len(l["text"]) for l in lines))
        if sum(r["x0"] <= edge + 26 for r in right) < 0.7 * len(right) or share < 0.1:
            continue
        strip = min(r["x0"] for r in right) - max(l["x1"] for l in left)
        score = (len(crossing), -strip)
        if best is None or score < best[0]:
            best = (score, x)
    return best[1] if best else None


def _order(lines: list[dict], width: float) -> tuple[list[dict], bool]:
    x = _gutter(lines, width)
    if x is None:
        return _rows(lines), False
    out: list[dict] = []
    band: list[dict] = []

    def flush():
        out.extend(_rows([l for l in band if l["x1"] <= x + 3]))
        out.extend(_rows([l for l in band if l["x1"] > x + 3]))
        band.clear()

    for ln in sorted(lines, key=lambda l: l["y0"]):
        if ln["x0"] < x - 3 and ln["x1"] > x + 3:          # full-width line: ends the band
            flush()
            out.append(ln)
        else:
            band.append(ln)
    flush()
    return out, True


def read_pdf(data: bytes) -> dict:
    try:
        doc = fitz.open(stream=data, filetype="pdf")
    except Exception as exc:  # noqa: BLE001 - any failure to open means a damaged file
        raise ValueError("This PDF is damaged and can't be opened. Please save it again and retry.") from exc
    with doc:
        if doc.needs_pass:
            raise ValueError("This PDF is protected with a password. Please remove the password and upload it again.")
        warnings: list[tuple[str, str]] = []
        if doc.is_repaired:
            warnings.append(("damaged", "This PDF is damaged, so some text may be missing. Save it again as a new PDF."))
        pages, hidden_all, columns, pictures = [], [], False, 0
        for page in list(doc)[:MAX_PAGES]:
            page.remove_rotation()
            _, hidden = _spans(page)
            hidden_all += [t for t, _ in hidden]
            ordered, two = _order(_lines(page, hidden), page.rect.width)
            columns = columns or two
            pictures += bool(page.get_images())
            pages.append(ordered)
        links = [l["uri"] for p in list(doc)[:MAX_PAGES] for l in p.get_links() if l.get("uri")]
        if doc.page_count > MAX_PAGES:
            warnings.append(("too_many_pages", f"Only the first {MAX_PAGES} pages were read."))
        if columns:
            warnings.append(("two_columns", "The page has two columns. Some ATS mix them up."))
        return {"lines": [[{"text": l["text"], "size": round(l["size"], 1), "bold": l["bold"], "where": "body"}
                           for l in page] for page in pages],
                "pages": doc.page_count, "hidden": hidden_all, "links": links, "warnings": warnings,
                "pictures": pictures}
