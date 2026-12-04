"""
Word (.docx) -> lines of visible text in reading order.

Reads the file's XML directly, so page headers, footers, text boxes and nested tables are
included, nothing is read twice, and an oversized file is refused before it fills the memory.
"""
from __future__ import annotations

import io
import re
import zipfile

from lxml import etree

MAX_PART = 12 * 1024 * 1024       # one unpacked part of the document (text of a resume: well under 1 MB)
MAX_PARTS = 2000
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
MC = "{http://schemas.openxmlformats.org/markup-compatibility/2006}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
_PARSER = dict(resolve_entities=False, no_network=True, huge_tree=False, load_dtd=False, remove_comments=True)
TOO_LARGE = "This Word file is too large inside to read safely. Please save it again as a new file."
DAMAGED = "This Word file is damaged and can't be opened. Please save it again and retry."


def _part(z: zipfile.ZipFile, name: str):
    """Parsed XML of one part, read with a hard limit (the size a zip claims can be false)."""
    with z.open(name) as fh:
        data = fh.read(MAX_PART + 1)
    if len(data) > MAX_PART:
        raise ValueError(TOO_LARGE)
    return etree.fromstring(data, etree.XMLParser(**_PARSER))


def _on(el, tag: str) -> bool:
    e = el.find(W + tag) if el is not None else None
    return e is not None and e.get(W + "val", "true") not in ("0", "false", "off")


def _is_light(hex_color: str | None) -> bool:
    if not hex_color or not re.fullmatch(r"[0-9A-Fa-f]{6}", hex_color):
        return False
    return min(int(hex_color[i:i + 2], 16) for i in (0, 2, 4)) >= 235


def _dark_behind(el) -> bool:
    """Is there a coloured background (paragraph, cell or shape) behind this run?"""
    for a in el.iterancestors():
        for props in ("pPr", "tcPr", "rPr", "tblPr"):
            p = a.find(W + props)
            shd = p.find(W + "shd") if p is not None else None
            if shd is not None:
                fill = shd.get(W + "fill")
                return fill not in (None, "auto") and not _is_light(fill)
        tag = etree.QName(a).localname
        if tag in ("shape", "rect", "roundrect") and a.get("fillcolor") and a.get("filled") != "f":
            return True
        if tag == "wsp" and any(etree.QName(x).localname == "solidFill" for x in a.iter()):
            return True
    return False


def _hidden(run) -> bool:
    pr = run.find(W + "rPr")
    if pr is None:
        return False
    if _on(pr, "vanish") or _on(pr, "webHidden"):
        return True
    size = pr.find(W + "sz")
    if size is not None and (size.get(W + "val") or "").isdigit() and int(size.get(W + "val")) < 8:
        return True                                        # under 4 points
    color = pr.find(W + "color")
    if color is not None and (_is_light(color.get(W + "val")) or color.get(W + "themeColor") in ("background1", "light1")):
        shd = pr.find(W + "shd")
        shaded = shd is not None and not _is_light(shd.get(W + "fill")) and shd.get(W + "fill") not in (None, "auto")
        return not shaded and not _dark_behind(run)
    return False


class _Reader:
    def __init__(self):
        self.lines: list[dict] = []
        self.hidden: list[str] = []
        self.tables = self.boxes = 0

    def walk(self, parent, where: str) -> None:
        for el in parent:
            if not isinstance(el.tag, str):
                continue
            if el.tag == W + "p":
                self.paragraph(el, where)
            elif el.tag == W + "tbl":
                self.tables += 1
                for cell in el.iter(W + "tc"):             # merged cells exist once in the XML
                    if next(cell.iterancestors(W + "tbl")) is el:
                        self.walk(cell, where)
            elif el.tag in (W + "sdt", W + "sdtContent", W + "ins", W + "smartTag", W + "customXml"):
                self.walk(el, where)

    def paragraph(self, p, where: str) -> None:
        text: list[str] = []
        boxes: list = []
        sizes: list[int] = []
        bold: list[bool] = []

        def scan(el) -> None:
            for c in el:
                if not isinstance(c.tag, str) or c.tag in (MC + "Fallback", W + "del", W + "moveFrom", W + "pPr"):
                    continue
                if c.tag == W + "txbxContent":
                    boxes.append(c)
                elif c.tag == W + "r":
                    t = "".join("\t" if x.tag == W + "tab" else "\n" if x.tag in (W + "br", W + "cr")
                                else "-" if x.tag == W + "noBreakHyphen" else (x.text or "")
                                for x in c if x.tag in (W + "t", W + "tab", W + "br", W + "cr", W + "noBreakHyphen"))
                    if t:
                        if t.strip() and _hidden(c):
                            self.hidden.append(t.strip())
                        else:
                            text.append(t)
                            if t.strip():
                                pr = c.find(W + "rPr")
                                bold.append(_on(pr, "b"))
                                sz = pr.find(W + "sz") if pr is not None else None
                                sizes.append(int(sz.get(W + "val")) // 2 if sz is not None and (sz.get(W + "val") or "").isdigit() else 0)
                    scan(c)                                # drawings (text boxes) live inside runs
                else:
                    scan(c)

        scan(p)
        pr = p.find(W + "pPr")
        style = pr.find(W + "pStyle") if pr is not None else None
        heading = style is not None and "heading" in (style.get(W + "val") or "").lower()
        bullet = pr is not None and pr.find(W + "numPr") is not None
        for line in "".join(text).split("\n"):
            line = re.sub(r" *\t+ *", "   ", line)
            line = re.sub(r"[^\S\n]{4,}", "   ", line).strip()
            if line:
                self.lines.append({"text": ("• " if bullet else "") + line, "size": max(sizes or [0]),
                                   "bold": heading or bool(bold) and all(bold), "where": where})
        for box in boxes:
            self.boxes += 1
            self.walk(box, "text box")


def read_docx(data: bytes) -> dict:
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
        names = set(z.namelist())
    except (zipfile.BadZipFile, ValueError, OSError) as exc:
        raise ValueError(DAMAGED) from exc
    if len(names) > MAX_PARTS:
        raise ValueError(TOO_LARGE)
    if "word/document.xml" not in names:
        raise ValueError(DAMAGED if "[Content_Types].xml" not in names else
                         "This isn't a Word document. Please upload a PDF, DOCX or TXT file.")
    try:
        reader = _Reader()
        sides = {}
        for kind in ("header", "footer"):
            part = _Reader()
            for n in sorted(x for x in names if re.fullmatch(rf"word/{kind}\d*\.xml", x))[:12]:
                part.walk(_part(z, n), f"page {kind}")
            sides[kind] = part
        body = _part(z, "word/document.xml").find(W + "body")
        if body is None:
            raise ValueError(DAMAGED)
        reader.walk(body, "body")
        links = []
        if "word/_rels/document.xml.rels" in names:
            for rel in _part(z, "word/_rels/document.xml.rels"):
                if (rel.get("Type") or "").endswith("/hyperlink") and (rel.get("Target") or "").startswith(("http", "mailto")):
                    links.append(rel.get("Target"))
    except ValueError:
        raise
    except (etree.XMLSyntaxError, zipfile.BadZipFile, KeyError, OSError, RuntimeError, EOFError) as exc:
        raise ValueError(DAMAGED) from exc

    def unique(lines):                                     # the same header is stored per section
        seen, out = set(), []
        for l in lines:
            if l["text"] not in seen:
                seen.add(l["text"])
                out.append(l)
        return out

    head, foot = unique(sides["header"].lines), unique(sides["footer"].lines)
    warnings = []
    if any("@" in l["text"] or len(re.findall(r"\d", l["text"])) >= 10 for l in head + foot):
        warnings.append(("contact_in_header", "Contact details are in the page header or footer. Many ATS skip that area."))
    if reader.boxes:
        warnings.append(("text_boxes", "Some text is inside text boxes. Many ATS skip them."))
    if reader.tables:
        warnings.append(("tables", "The layout uses tables. Some ATS read them in the wrong order."))
    hidden = reader.hidden + sides["header"].hidden + sides["footer"].hidden
    return {"lines": [head + reader.lines + foot], "pages": None, "hidden": hidden, "links": links,
            "warnings": warnings, "pictures": 0}
