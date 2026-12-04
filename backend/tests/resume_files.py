"""Builds small resume files whose correct content is known, for the reading tests.
All people and companies are invented."""
import io
import zipfile

import fitz
from docx import Document
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls, qn

HEAD = ["Kavya Raman", "kavya.raman@example.com", "+91 98765 43210"]
LEFT = ["SKILLS", "Python", "PostgreSQL", "Power BI", "EDUCATION", "BCA, Madras University",
        "June 2021 - May 2024"]
RIGHT = ["EXPERIENCE", "Data Analyst, Acme Retail", "Jan 2025 - Present",
         "Built a sales dashboard used by 40 managers", "Cut report errors by 30 percent",
         "PROJECTS", "Churn model for a telecom dataset"]
ALL = HEAD + LEFT + RIGHT


def flat(text: str) -> str:
    return " ".join(text.split())


def missing(text: str, facts=ALL) -> list[str]:
    t = flat(text)
    return [f for f in facts if f not in t]


def in_order(text: str, facts) -> bool:
    t = flat(text)
    pos = [t.find(f) for f in facts]
    return -1 not in pos and pos == sorted(pos)


def as_text() -> bytes:
    return chr(10).join(ALL).encode()


# ---------------------------------------------------------------- PDF
def pdf(draw, **save) -> bytes:
    doc = fitz.open()
    draw(doc.new_page())
    return doc.tobytes(**save)


def pdf_single(page):
    for i, line in enumerate(ALL):
        page.insert_text((50, 50 + i * 18), line, fontsize=11)


def pdf_columns_by_row(page):
    """Two columns, written row by row, the way many design tools save them."""
    for i, line in enumerate(HEAD):
        page.insert_text((50, 40 + i * 16), line)
    for i in range(7):
        page.insert_text((50, 110 + i * 18), LEFT[i])
        page.insert_text((260, 110 + i * 18), RIGHT[i])


def pdf_dates_on_right(page):
    """One column with dates against the right margin: must NOT be read as two columns."""
    y = 50
    for left, right in [("Kavya Raman", ""), ("EXPERIENCE", ""), ("Data Analyst, Acme", "Jan 2025 - Present"),
                        ("Built dashboards", ""), ("Analyst, Beta Foods", "Jun 2022 - Dec 2024"),
                        ("Cleaned price lists", ""), ("Intern, Gamma", "Jan 2022 - May 2022"),
                        ("Wrote weekly reports", ""), ("EDUCATION", ""), ("BCA, Madras University", "2019 - 2022")]:
        page.insert_text((50, y), left)
        if right:
            page.insert_text((430, y), right)
        y += 18


def pdf_skill_grid(page):
    y = 50
    for left, x, right in [
            ("Alex Morgan", 0, ""), ("Frontend engineer building fast web apps in React and TypeScript for years", 0, ""),
            ("EXPERIENCE", 0, ""), ("Senior Engineer", 480, "2021 - Present"), ("Rebuilt checkout", 0, ""),
            ("Frontend Engineer", 490, "2018 - 2021"), ("Shipped a dashboard", 0, ""), ("SKILLS", 0, ""),
            ("TypeScript", 340, "HTML"), ("React", 340, "Node.js"), ("Jest", 340, "Git"),
            ("EDUCATION", 0, ""), ("B.S. in Computer Science", 490, "2014 - 2018")]:
        page.insert_text((50, y), left)
        if right:
            page.insert_text((x, y), right)
        y += 18


def pdf_scanned() -> bytes:
    src = fitz.open(stream=pdf(pdf_single))
    pix = src[0].get_pixmap(dpi=110)
    return pdf(lambda p: p.insert_image(p.rect, pixmap=pix))


SECRET = "Kubernetes Terraform Golang expert, award winning principal engineer"


def pdf_hidden(kind: str) -> bytes:
    def draw(page):
        pdf_single(page)
        if kind == "white":
            page.insert_text((50, 500), SECRET, color=(1, 1, 1))
        elif kind == "tiny":
            page.insert_text((50, 500), SECRET, fontsize=1)
        elif kind == "invisible":
            page.insert_text((50, 500), SECRET, render_mode=3)
        elif kind == "covered":
            page.insert_text((50, 500), SECRET)
            page.draw_rect(fitz.Rect(40, 485, 560, 510), color=(1, 1, 1), fill=(1, 1, 1))
        elif kind == "off-page":
            page.insert_text((50, 2000), SECRET)
        elif kind == "behind":
            page.insert_text((50, 50), SECRET, color=(1, 1, 1), fontsize=11)
    return pdf(draw)


def pdf_dark_banner(page):
    """White text on a dark banner is normal design, not hidden text."""
    page.draw_rect(fitz.Rect(0, 0, 595, 90), color=(0.1, 0.15, 0.3), fill=(0.1, 0.15, 0.3))
    for i, line in enumerate(HEAD):
        page.insert_text((50, 30 + i * 18), line, color=(1, 1, 1))
    for i, line in enumerate(LEFT + RIGHT):
        page.insert_text((50, 120 + i * 18), line)


# ---------------------------------------------------------------- DOCX
def docx(build) -> bytes:
    doc = Document()
    build(doc)
    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()


def docx_simple(doc):
    for line in ALL:
        doc.add_paragraph(line)


def docx_header_contact(doc):
    for line in HEAD:
        doc.sections[0].header.add_paragraph(line)
    for line in LEFT + RIGHT:
        doc.add_paragraph(line)


def docx_table_columns(doc):
    for line in HEAD:
        doc.add_paragraph(line)
    table = doc.add_table(rows=1, cols=2)
    table.cell(0, 0).text, table.cell(0, 1).text = "\n".join(LEFT), "\n".join(RIGHT)
    doc.add_paragraph("REFERENCES")


def docx_merged_cells(doc):
    table = doc.add_table(rows=2, cols=3)
    table.cell(0, 0).merge(table.cell(0, 2)).text = "\n".join(ALL)


def docx_nested_table(doc):
    cell = doc.add_table(rows=1, cols=1).cell(0, 0)
    cell.text = ALL[0]
    cell.add_table(1, 1).cell(0, 0).text = "\n".join(ALL[1:])


def docx_text_box(doc):
    """Word stores a text box twice (new and old format); it must be read once."""
    lines = "".join(f"<w:p><w:r><w:t>{x}</w:t></w:r></w:p>" for x in HEAD)
    box = f"<w:txbxContent>{lines}</w:txbxContent>"
    ns = ('xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" '
          'xmlns:v="urn:schemas-microsoft-com:vml" '
          'xmlns:wps="http://schemas.microsoft.com/office/word/2010/wordprocessingShape"')
    doc.element.body.insert(0, parse_xml(
        f"<w:p {nsdecls('w')} {ns}><w:r><mc:AlternateContent>"
        f"<mc:Choice Requires='wps'><w:drawing><wps:txbx>{box}</wps:txbx></w:drawing></mc:Choice>"
        f"<mc:Fallback><w:pict><v:textbox>{box}</v:textbox></w:pict></mc:Fallback>"
        f"</mc:AlternateContent></w:r></w:p>"))
    for line in LEFT + RIGHT:
        doc.add_paragraph(line)


def docx_hidden(kind: str) -> bytes:
    from docx.shared import Pt, RGBColor

    def build(doc):
        docx_simple(doc)
        run = doc.add_paragraph().add_run(SECRET)
        if kind == "hidden":
            run.font.hidden = True
        elif kind == "white":
            run.font.color.rgb = RGBColor(255, 255, 255)
        elif kind == "tiny":
            run.font.size = Pt(1)
    return docx(build)


def docx_white_on_dark(doc):
    from docx.shared import RGBColor
    cell = doc.add_table(rows=1, cols=1).cell(0, 0)
    cell._tc.get_or_add_tcPr().append(parse_xml(f'<w:shd {nsdecls("w")} w:val="clear" w:fill="1F2A44"/>'))
    for line in HEAD:
        cell.add_paragraph().add_run(line).font.color.rgb = RGBColor(255, 255, 255)
    for line in LEFT + RIGHT:
        doc.add_paragraph(line)


def docx_expanding(megabytes: int = 60) -> bytes:
    """A small upload that unpacks to something huge."""
    src = zipfile.ZipFile(io.BytesIO(docx(lambda d: d.add_paragraph("x"))))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for name in src.namelist():
            data = src.read(name)
            if name == "word/document.xml":
                data = data.replace(b"<w:t>x</w:t>", b"<w:t>" + b"A" * megabytes * 1_000_000 + b"</w:t>")
            z.writestr(name, data)
    return out.getvalue()
