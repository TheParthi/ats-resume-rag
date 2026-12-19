"""
Editable Word (.docx) export of a StructuredResume, written as plain WordprocessingML (no extra library),
and the check that any exported file (DOCX or PDF) still holds the final resume.

The document uses real Word features only: styles (Title, Heading 1), a bullet list in numbering.xml,
right-aligned tab stops for dates, hyperlinks for email and links, A4 page size and the chosen margins.
Headings and job title lines are "keep with next", so a heading is never left alone at a page bottom.
"""
from __future__ import annotations

import io
import re
import zipfile
from datetime import datetime, timezone
from xml.sax.saxutils import escape

from pydantic import BaseModel, ConfigDict, Field

from .structured import StructuredResume, to_text

FONTS = {"sans": "Calibri", "serif": "Georgia"}
A4_W, A4_H = 11906, 16838                       # twips
TWIP_PER_MM = 56.6929


class Style(BaseModel):
    model_config = ConfigDict(extra="forbid")
    font: str = Field(default="sans", pattern="^(sans|serif)$")
    size_pt: float = Field(default=10.5, ge=9, le=12)
    accent: str = Field(default="#1f3a5a", pattern=r"^#[0-9a-fA-F]{6}$")
    margin_mm: float = Field(default=16, ge=10, le=25)
    line: float = Field(default=1.15, ge=1.0, le=1.6)


def _x(text: str) -> str:
    return escape(re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", text or ""))


class _Doc:
    def __init__(self, style: Style):
        self.s = style
        self.body: list[str] = []
        self.links: list[str] = []

    def link(self, url: str, text: str) -> str:
        self.links.append(url)
        rid = f"rIdL{len(self.links)}"
        return (f'<w:hyperlink r:id="{rid}" w:history="1"><w:r><w:rPr><w:rStyle w:val="Hyperlink"/></w:rPr>'
                f'<w:t xml:space="preserve">{_x(text)}</w:t></w:r></w:hyperlink>')

    @staticmethod
    def run(text: str, bold: bool = False, italic: bool = False, size: float | None = None, color: str | None = None) -> str:
        pr = ("<w:b/>" if bold else "") + ("<w:i/>" if italic else "") + \
             (f'<w:sz w:val="{round(size * 2)}"/>' if size else "") + (f'<w:color w:val="{color.lstrip("#")}"/>' if color else "")
        return f'<w:r>{f"<w:rPr>{pr}</w:rPr>" if pr else ""}<w:t xml:space="preserve">{_x(text)}</w:t></w:r>'

    def para(self, runs: str, style: str | None = None, keep_next: bool = False, bullet: bool = False,
             tab_right: bool = False, after: int | None = None, align: str | None = None) -> None:
        pr = (f'<w:pStyle w:val="{style}"/>' if style else "") + ("<w:keepNext/>" if keep_next else "") + \
             ('<w:numPr><w:ilvl w:val="0"/><w:numId w:val="1"/></w:numPr>' if bullet else "") + \
             (f'<w:tabs><w:tab w:val="right" w:pos="{A4_W - 2 * round(self.s.margin_mm * TWIP_PER_MM)}"/></w:tabs>' if tab_right else "") + \
             (f'<w:spacing w:after="{after}"/>' if after is not None else "") + (f'<w:jc w:val="{align}"/>' if align else "")
        self.body.append(f"<w:p>{f'<w:pPr>{pr}</w:pPr>' if pr else ''}{runs}</w:p>")


def build_docx(resume: StructuredResume, style: Style) -> bytes:
    d = _Doc(style)
    r = resume
    if r.name:
        d.para(d.run(r.name), style="Title")
    if r.title:
        d.para(d.run(r.title, size=style.size_pt + 1.5, color=style.accent), after=60)
    contact = []
    if r.email:
        contact.append(d.link(f"mailto:{r.email}", r.email))
    for v in (r.phone, r.location):
        if v:
            contact.append(d.run(v))
    for l in r.links:
        if l:
            contact.append(d.link(l if re.match(r"(?i)https?://", l) else f"https://{l}", l))
    if contact:
        d.para(d.run("  |  ").join(contact), after=120)

    customs = {f"custom:{c.id}": c for c in r.customSections}
    for key in r.sectionOrder:
        if key in r.hidden:
            continue
        if key == "summary" and r.summary.strip():
            d.para(d.run("Summary"), style="Heading1", keep_next=True)
            d.para(d.run(r.summary.strip()))
        elif key == "experience" and r.experience:
            d.para(d.run("Experience"), style="Heading1", keep_next=True)
            for e in r.experience:
                head = d.run(e.role, bold=True) + (d.run(", " + e.company) if e.role and e.company else d.run(e.company))
                if e.dates:
                    head += '<w:r><w:tab/></w:r>' + d.run(e.dates, italic=True)
                d.para(head, keep_next=True, tab_right=True, after=40)
                for b in e.bullets:
                    if b.strip():
                        d.para(d.run(b.strip()), bullet=True, after=20)
        elif key == "skills" and (r.skillGroups or r.skills):
            d.para(d.run("Skills"), style="Heading1", keep_next=True)
            for g in r.skillGroups:
                if g.items:
                    lead = d.run(f"{g.name}: ", bold=True) if g.name and g.name != "Skills" else ""
                    d.para(lead + d.run(", ".join(g.items)), after=40)
            if r.skills:
                d.para(d.run(", ".join(r.skills)))
        elif key == "education" and r.education:
            d.para(d.run("Education"), style="Heading1", keep_next=True)
            for e in r.education:
                runs = d.run(e.degree, bold=True) + (d.run(", " + e.school) if e.school else "")
                if e.year:
                    runs += '<w:r><w:tab/></w:r>' + d.run(e.year, italic=True)
                d.para(runs, tab_right=True, after=40)
        elif key in customs and customs[key].items:
            c = customs[key]
            d.para(d.run(c.title or "Additional information"), style="Heading1", keep_next=True)
            for it in c.items:
                if it.strip():
                    d.para(d.run(it.strip()), bullet=True, after=20)

    margin = round(style.margin_mm * TWIP_PER_MM)
    W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" ' \
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
    document = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document {W}><w:body>{"".join(d.body)}'
                f'<w:sectPr><w:pgSz w:w="{A4_W}" w:h="{A4_H}"/><w:pgMar w:top="{margin}" w:right="{margin}" '
                f'w:bottom="{margin}" w:left="{margin}" w:header="400" w:footer="400" w:gutter="0"/></w:sectPr>'
                '</w:body></w:document>')
    font, size, line = FONTS[style.font], round(style.size_pt * 2), round(240 * style.line)
    accent = style.accent.lstrip("#")
    styles = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:styles {W}>'
              f'<w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="{font}" w:hAnsi="{font}" w:cs="{font}" w:eastAsia="{font}"/>'
              f'<w:sz w:val="{size}"/><w:szCs w:val="{size}"/><w:lang w:val="en-IN"/></w:rPr></w:rPrDefault>'
              f'<w:pPrDefault><w:pPr><w:spacing w:after="60" w:line="{line}" w:lineRule="auto"/></w:pPr></w:pPrDefault></w:docDefaults>'
              '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/></w:style>'
              f'<w:style w:type="paragraph" w:styleId="Title"><w:name w:val="Title"/><w:basedOn w:val="Normal"/><w:next w:val="Normal"/>'
              f'<w:pPr><w:spacing w:after="40"/></w:pPr><w:rPr><w:b/><w:sz w:val="{size + 22}"/></w:rPr></w:style>'
              f'<w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/><w:basedOn w:val="Normal"/>'
              f'<w:next w:val="Normal"/><w:pPr><w:keepNext/><w:spacing w:before="200" w:after="80"/>'
              f'<w:pBdr><w:bottom w:val="single" w:sz="6" w:space="1" w:color="{accent}"/></w:pBdr><w:outlineLvl w:val="0"/></w:pPr>'
              f'<w:rPr><w:b/><w:color w:val="{accent}"/><w:sz w:val="{size + 4}"/></w:rPr></w:style>'
              f'<w:style w:type="character" w:styleId="Hyperlink"><w:name w:val="Hyperlink"/><w:rPr><w:color w:val="{accent}"/>'
              '<w:u w:val="single"/></w:rPr></w:style></w:styles>')
    numbering = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:numbering {W}>'
                 '<w:abstractNum w:abstractNumId="0"><w:multiLevelType w:val="singleLevel"/><w:lvl w:ilvl="0"><w:start w:val="1"/>'
                 '<w:numFmt w:val="bullet"/><w:lvlText w:val="•"/><w:lvlJc w:val="left"/>'
                 '<w:pPr><w:ind w:left="360" w:hanging="240"/></w:pPr></w:lvl></w:abstractNum>'
                 '<w:num w:numId="1"><w:abstractNumId w:val="0"/></w:num></w:numbering>')
    rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rIdS" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
            '<Relationship Id="rIdN" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/numbering" Target="numbering.xml"/>'
            + "".join(f'<Relationship Id="rIdL{i}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink" '
                      f'Target="{_x(u)}" TargetMode="External"/>' for i, u in enumerate(d.links, 1)) + "</Relationships>")
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    core = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><cp:coreProperties '
            'xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" xmlns:dc="http://purl.org/dc/elements/1.1/" '
            'xmlns:dcterms="http://purl.org/dc/terms/" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
            f'<dc:title>{_x((r.name + " - Resume").strip(" -"))}</dc:title><dc:creator>{_x(r.name)}</dc:creator>'
            f'<dcterms:created xsi:type="dcterms:W3CDTF">{now}</dcterms:created></cp:coreProperties>')
    types = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
             '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
             '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
             '<Default Extension="xml" ContentType="application/xml"/>'
             '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
             '<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>'
             '<Override PartName="/word/numbering.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.numbering+xml"/>'
             '<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/></Types>')
    root_rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                 '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                 '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
                 '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/>'
                 '</Relationships>')
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", types)
        z.writestr("_rels/.rels", root_rels)
        z.writestr("word/document.xml", document)
        z.writestr("word/styles.xml", styles)
        z.writestr("word/numbering.xml", numbering)
        z.writestr("word/_rels/document.xml.rels", rels)
        z.writestr("docProps/core.xml", core)
    return buf.getvalue()


# --------------------------------------------------------------------------- #
# Did the exported file keep everything?
# --------------------------------------------------------------------------- #
def _norm(text: str) -> str:
    text = re.sub(r"(\w)-[ \t]*\n\s*(\w)", r"\1-\2", text)          # a line wrapped after a hyphen ("morgan-\nexample")
    text = re.sub(r"[•●▪◦‣\-–—|·]", " ", text.lower())
    text = re.sub(r":(?!//)", " ", text)                             # "Languages:" = "Languages"; keep "https://"
    return " ".join(t for t in (w.strip(".") for w in re.findall(r"[\w@.+#%/:]+", text)) if t)


def compare(resume: StructuredResume, extracted: str) -> dict:
    """Every line of the final resume must be found in the file's text (in any order, whitespace and bullets ignored)."""
    have = " " + _norm(extracted) + " "
    words_have = set(have.split())
    missing, altered = [], []
    # Section headings are a template's choice ("Profile" for "Summary"), and a skill group's label may print in its
    # own column without the colon: neither is content, so headings aren't required and labels are checked apart.
    headings = {"summary", "experience", "skills", "education", "additional information"} |                {_norm(c.title) for c in resume.customSections if c.title}
    labels = {_norm(g.name) for g in resume.skillGroups if g.name}
    for line in to_text(resume).splitlines():
        n = _norm(line)
        if n in headings:
            continue
        head, sep, rest = line.partition(": ")
        if sep and _norm(head) in labels:
            n = _norm(rest)
        if not n:
            continue
        if f" {n} " in have or n in have:
            continue
        words = n.split()
        found = sum(w in words_have for w in words) / len(words)
        if found >= 0.9:
            continue                                               # wrapped across lines or columns, words intact
        (altered if found >= 0.5 else missing).append(line[:160])
    return {"ok": not missing and not altered, "missing": missing[:30], "altered": altered[:30]}


def pages_estimate(resume: StructuredResume, style: Style) -> int:
    """Rough page count of the DOCX: wrapped text lines against the lines one A4 page holds at this size."""
    width_pt = (A4_W / 20) - 2 * style.margin_mm * 2.835
    chars = max(40, int(width_pt / (style.size_pt * 0.5)))
    per_page = int(((A4_H / 20) - 2 * style.margin_mm * 2.835) / (style.size_pt * 1.2 * style.line + 2))
    lines = sum(max(1, -(-len(l) // chars)) for l in to_text(resume).splitlines())
    return max(1, -(-lines // max(10, per_page)))


def validate_docx(data: bytes, resume: StructuredResume, style: Style) -> dict:
    """Re-open the file with the same reader as an upload and check every line is still there."""
    from .resume.docx_reader import read_docx
    doc = read_docx(data)
    text = "\n".join(l["text"] for page in doc["lines"] for l in page)
    out = compare(resume, text)
    return {"ok": out["ok"], "missing": out["missing"] + out["altered"], "pages_estimate": pages_estimate(resume, style)}


BLANK_CHECK_PAGES = 20      # an exported resume is a few pages; never walk thousands


def blank_pdf_pages(data: bytes) -> tuple[int, int]:
    """(pages, pages with no text and no drawing) of a PDF, looking at the first BLANK_CHECK_PAGES pages.
    Call it only inside the isolated parse process (parsing.parse_safely(..., blank_pages=True))."""
    import fitz
    with fitz.open(stream=data, filetype="pdf") as doc:
        blank = sum(1 for i in range(min(doc.page_count, BLANK_CHECK_PAGES))
                    if not (p := doc[i]).get_text().strip() and not p.get_images() and not p.get_drawings())
        return doc.page_count, blank


def filename_for(resume: StructuredResume) -> str:
    base = re.sub(r"[^A-Za-z0-9]+", "_", resume.name).strip("_") or "Resume"
    return f"{base}_Resume.docx"
