"""
The shared resume model (ResumeDocument) and job model (JobDocument), version "resume/1".

The browser keeps the document and sends it back. The server never trusts its structure: it is
rebuilt from the document's `lines` (the visible text that was read from the file), so a changed
document can't add skills or jobs. The visitor's corrections live separately in `edits`, are
labelled as theirs, and never overwrite what was read.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .resume.structure import Resume, analyze_text
from .skills import listed_skills, techs_by_line

SCHEMA = "resume/1"
MAX_LINES, MAX_LINE, MAX_CHARS = 2000, 1500, 60_000
EDITABLE = {"contact.name", "contact.email", "contact.phone", "contact.location"}
_EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,190}\.[A-Za-z]{2,}$")


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Line(_Strict):
    n: int = Field(ge=0)
    text: str = Field(max_length=MAX_LINE)
    section: str = Field(max_length=30)
    heading: bool = False


class Value(_Strict):
    """A value read from the resume, with the lines it came from."""
    value: str = Field(max_length=300)
    lines: list[int] = Field(default_factory=list, max_length=20)
    confidence: float = Field(ge=0, le=1)


class Job(_Strict):
    role: str = Field(max_length=200)
    company: str = Field(max_length=200)
    start: str = Field(pattern=r"^\d{4}-\d{2}$")
    end: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}$")
    lines: list[int] = Field(max_length=10)
    bullets: list[int] = Field(max_length=200)


class Education(_Strict):
    degree: str = Field(max_length=40)
    level: int = Field(ge=1, le=4)
    line: int


class Skill(_Strict):
    name: str = Field(max_length=60)
    lines: list[int] = Field(max_length=50)
    used_in_work: bool


class Edit(_Strict):
    path: Literal["contact.name", "contact.email", "contact.phone", "contact.location"]
    value: str = Field(max_length=300)
    at: str = Field(max_length=40)

    @field_validator("value")
    @classmethod
    def _clean(cls, v: str) -> str:
        return " ".join(v.split())


class Warning_(_Strict):
    code: str = Field(max_length=40)
    message: str = Field(max_length=400)


class Source(_Strict):
    format: Literal["pdf", "docx", "txt", "text"]
    filename: str = Field(default="", max_length=200)
    pages: int | None = None
    method: Literal["text", "ocr"] = "text"
    read_at: str = Field(default="", max_length=40)


class ResumeDocument(_Strict):
    schema_: Literal["resume/1"] = Field(default=SCHEMA, alias="schema")
    source: Source
    lines: list[Line] = Field(max_length=MAX_LINES)
    links: list[str] = Field(default_factory=list, max_length=20)
    warnings: list[Warning_] = Field(default_factory=list, max_length=40)
    section_order: list[str] = Field(default_factory=list, max_length=40)
    contact: dict[str, Value | None] = Field(default_factory=dict)
    summary: list[int] = Field(default_factory=list)
    experience: list[Job] = Field(default_factory=list, max_length=60)
    education: list[Education] = Field(default_factory=list, max_length=20)
    skills: list[Skill] = Field(default_factory=list, max_length=200)
    other_sections: dict[str, list[int]] = Field(default_factory=dict)
    edits: list[Edit] = Field(default_factory=list, max_length=50)
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    @field_validator("lines")
    @classmethod
    def _size(cls, lines: list[Line]) -> list[Line]:
        if sum(len(l.text) for l in lines) > MAX_CHARS:
            raise ValueError("the resume text is too long")
        return lines

    def text(self) -> str:
        """The visible text, exactly as read (headings included)."""
        return "\n".join(l.text for l in self.lines)

    def corrected(self, path: str) -> str | None:
        """The visitor's latest correction for a field, if any."""
        for e in reversed(self.edits):
            if e.path == path:
                return e.value
        return None


# --------------------------------------------------------------------------- #
# Building and rebuilding
# --------------------------------------------------------------------------- #
def _value(text: str, r: Resume, confidence: float) -> Value | None:
    if not text:
        return None
    lines = [l.n for l in r.lines if text.lower() in l.text.lower()][:3]
    return Value(value=text[:300], lines=lines, confidence=confidence if lines else 0.5)


def build(text: str, *, fmt: str = "text", filename: str = "", pages: int | None = None,
          links: list[str] | None = None, warnings: list[dict] | None = None,
          edits: list[Edit] | None = None, read_at: str = "", method: str = "text") -> ResumeDocument:
    """Text read from a file (or pasted) -> a ResumeDocument. Rules only, so always the same result."""
    r = analyze_text(text, links)
    ocr = 0.75 if method == "ocr" else 1.0   # text recognition can misread: trust it less
    techs = techs_by_line(r)
    work = {"experience", "projects", "achievements", "volunteering"}
    work_text = " ".join(l.text.lower() for l in r.lines if l.section in work)
    for name, ls in listed_skills(r).items():          # plain skills from the skills list, too
        if name not in techs:
            techs[name] = ls + [l for l in r.lines if l.section in work and name.lower() in l.text.lower()]
    doc = ResumeDocument(
        source=Source(format=fmt if fmt in ("pdf", "docx", "txt") else "text", filename=filename[:200], pages=pages,
                      method="ocr" if method == "ocr" else "text", read_at=read_at or datetime.now(timezone.utc).isoformat(timespec="seconds")),
        lines=[Line(n=l.n, text=l.text[:MAX_LINE], section=l.section, heading=l.heading) for l in r.lines[:MAX_LINES]],
        links=r.links[:20],
        warnings=[Warning_(**w) for w in (warnings or [])][:40],
        section_order=r.sections,
        contact={
            "name": _value(r.name, r, 0.8 * ocr),
            "email": _value((r.emails or [""])[0], r, 0.99 * ocr),
            "phone": _value((r.phones or [""])[0], r, 0.95 * ocr),
            "location": _value(r.location, r, 0.7 * ocr),
        },
        summary=[l.n for l in r.section("summary")],
        experience=[Job(role=j.role[:200], company=j.company[:200], start=f"{j.start:%Y-%m}",
                        end=f"{j.end:%Y-%m}" if j.end else None, lines=j.lines[:10], bullets=j.bullets[:200])
                    for j in r.jobs[:60]],
        education=[Education(degree=name, level=level, line=n) for level, name, n in r.degrees[:20]],
        skills=[Skill(name=t, lines=[l.n for l in ls][:50], used_in_work=any(l.section in work for l in ls) or name.lower() in work_text)
                for t, ls in list(techs.items())[:200]],
        other_sections={s: [l.n for l in r.section(s)] for s in r.sections
                        if s not in ("summary", "experience", "education", "skills")},
        edits=list(edits or []),
    )
    if len(r.emails) > 1:
        doc.warnings.append(Warning_(code="two_emails", message="Two different emails were found: " + ", ".join(r.emails[:3])))
    if r.ignored:
        doc.warnings.append(Warning_(code="instructions", message="Text written for software, not people, was ignored: "
                                     f"“{r.ignored[0][:90]}”"))
    return doc


def rebuild(doc: ResumeDocument) -> ResumeDocument:
    """What the server uses: the structure recomputed from the document's own lines. Everything the
    browser sent except the text, the file facts, the read warnings and the visitor's edits is ignored."""
    read_codes = {"hidden_text", "contact_in_header", "text_boxes", "two_columns", "tables", "damaged", "scanned",
                  "little_text", "too_long", "too_many_pages", "read_from_picture", "unclear_scan"}
    return build(doc.text(), fmt=doc.source.format, filename=doc.source.filename, pages=doc.source.pages,
                 links=doc.links, warnings=[w.model_dump() for w in doc.warnings if w.code in read_codes],
                 edits=doc.edits, read_at=doc.source.read_at, method=doc.source.method)


def validate_edit(path: str, value: str) -> str | None:
    """None if the correction is acceptable, else a message."""
    if path not in EDITABLE:
        return "This field can't be corrected."
    if path == "contact.email" and value and not _EMAIL.match(value):
        return "That doesn't look like an email address."
    if path == "contact.phone" and value and not 7 <= len(re.sub(r"\D", "", value)) <= 15:
        return "That doesn't look like a phone number."
    return None


def details(doc: ResumeDocument) -> dict:
    """Simple summary for pages, with the visitor's corrections applied and marked."""
    out = {}
    for key in ("name", "email", "phone", "location"):
        fixed = doc.corrected(f"contact.{key}")
        found = doc.contact.get(key)
        out[key] = fixed if fixed is not None else (found.value if found else "")
        out[f"{key}_corrected"] = fixed is not None
    out["sections"] = doc.section_order
    out["jobs"] = [j.model_dump(include={"role", "company", "start", "end"}) | {"points": len(j.bullets)} for j in doc.experience]
    return out


# --------------------------------------------------------------------------- #
# Job description
# --------------------------------------------------------------------------- #
class Requirement(_Strict):
    text: str = Field(max_length=200)
    priority: Literal["must", "nice"]
    kind: Literal["skill", "experience", "education", "other"]


class JobDocument(_Strict):
    schema_: Literal["job/1"] = Field(default="job/1", alias="schema")
    text: str = Field(max_length=40_000)
    source: Literal["pasted", "landed-job"] = "pasted"
    requirements: list[Requirement] = Field(default_factory=list, max_length=30)
    model_config = ConfigDict(extra="forbid", populate_by_name=True)
