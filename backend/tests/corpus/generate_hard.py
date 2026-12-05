"""
Phase 2 "hard" set: 36 more invented resumes that are harder to read than the first 40.

  scan-clear   the PDF printed to a 200 dpi greyscale picture (a good office scanner)
  scan-noisy   150 dpi, tilted 1 degree, with speckle noise (a phone photo of a printout)
  pdf-2col     two columns, bigger fonts, bullets that wrap over several lines

python -m tests.corpus.generate_hard   (writes files_hard/ and expected_hard.json; same seed = same files)
"""
from __future__ import annotations

import io
import json
import random

import fitz
from PIL import Image, ImageFilter

from tests.corpus.generate import HERE, expected, lines, person

SEED = 2027
FILES = HERE / "files_hard"
LAYOUTS = ["scan-clear", "scan-noisy", "pdf-2col"]


def _text_pdf(p: dict) -> fitz.Document:
    doc = fitz.open()
    page = doc.new_page()
    y = 44
    for l in lines(p):
        size = 15 if l == p["name"] else 10
        for part in [l[k:k + 88] for k in range(0, len(l), 88)]:
            page.insert_text((44, y), part, fontsize=size, fontname="helv")
            y += size + 4
    return doc


def _two_columns(p: dict) -> bytes:
    """Left: contact, skills, education. Right: summary, experience, projects. Long bullets wrap."""
    h = p["heads"]
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((36, 44), p["name"], fontsize=18, fontname="helv")
    left = [x for x in (p["email"], p["phone"], f"{p['city_shown']}, India") if x]
    left += ["", h["skills"], *p["skills"], "", h["education"], p["degree"], "Example University", str(p["grad_year"])]
    right = [h["summary"], p["summary"]]
    if p["jobs"]:
        right.append(h["experience"])
        for j in p["jobs"]:
            right.append(f"{j['role']}, {j['company']}   {j['start_text']} - {j['end_text']}")
            right += [f"• {b} across teams, reviewed weekly with stakeholders" for b in j["bullets"]]
    right += [h["projects"], f"• {p['project']}"]
    y = 76
    for l in left:
        page.insert_text((36, y), l, fontsize=9.5, fontname="helv")
        y += 14
    y = 76
    for l in right:
        words, row = l.split(), ""
        for w in words:                                    # wrap at about 300 pt
            if fitz.get_text_length(row + " " + w, fontname="helv", fontsize=9.5) > 330:
                page.insert_text((210, y), row.strip(), fontsize=9.5, fontname="helv")
                y += 13
                row = "  " if l.startswith("•") else ""
            row += " " + w
        page.insert_text((210, y), row.strip(), fontsize=9.5, fontname="helv")
        y += 14
    return doc.tobytes()


def _scan(p: dict, noisy: bool, rnd: random.Random) -> bytes:
    src = _text_pdf(p)
    pix = src[0].get_pixmap(dpi=150 if noisy else 200, colorspace=fitz.csGRAY)
    img = Image.open(io.BytesIO(pix.tobytes("png"))).convert("L")
    if noisy:
        img = img.rotate(1.0, expand=False, fillcolor=255, resample=Image.BICUBIC)
        px = img.load()
        for _ in range(img.width * img.height // 60):
            x, y = rnd.randrange(img.width), rnd.randrange(img.height)
            px[x, y] = rnd.choice((0, 90, 200))
        img = img.filter(ImageFilter.GaussianBlur(0.4))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=70)                       # keeps the 24 scans small in the repo
    out = fitz.open()
    page = out.new_page(width=src[0].rect.width, height=src[0].rect.height)
    page.insert_image(page.rect, stream=buf.getvalue())
    return out.tobytes()


def main() -> None:
    rnd = random.Random(SEED)
    FILES.mkdir(parents=True, exist_ok=True)
    truth = {}
    for k in range(36):
        p = person(40 + k, rnd)
        p["id"] = f"h{k:02d}"
        layout = LAYOUTS[k % len(LAYOUTS)]
        data = _two_columns(p) if layout == "pdf-2col" else _scan(p, layout == "scan-noisy", rnd)
        name = f"{p['id']}-{p['field']}-{p['level']}-{layout}.pdf"
        (FILES / name).write_bytes(data)
        truth[name] = expected(p) | {"field": p["field"], "level": p["level"], "layout": layout}
    (HERE / "expected_hard.json").write_text(json.dumps(truth, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"wrote {len(truth)} resumes to {FILES}")


if __name__ == "__main__":
    main()
