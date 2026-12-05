"""
The builder's resume shape ("StructuredResume", the same JSON as frontend/src/builder/model.ts ResumeData)
and the two ways between it and the canonical ResumeDocument:

- from_document(doc): what was read from the file, laid out for the builder. Every value keeps the line
  numbers it came from (`sources`), nothing is added, and no line is dropped — text that doesn't fit a
  field goes into the nearest section as an item.
- to_text(resume): the plain text a template's output reads as (headings, "Role, Company  dates", bullets),
  so a structured resume can be re-read and re-scored by exactly the same reader as an upload.
"""
from __future__ import annotations

import re

from pydantic import BaseModel, ConfigDict, Field

from .job_tags import parse_location
from .models import ResumeDocument, details
from .resume.structure import _BULLET, RANGE, _SINCE

_S = Field(default="", max_length=2000)


class _M(BaseModel):
    model_config = ConfigDict(extra="ignore")


class ExperienceEntry(_M):
    company: str = Field(default="", max_length=300)
    role: str = Field(default="", max_length=300)
    dates: str = Field(default="", max_length=100)
    bullets: list[str] = Field(default_factory=list, max_length=40)


class EducationEntry(_M):
    school: str = Field(default="", max_length=300)
    degree: str = Field(default="", max_length=400)
    year: str = Field(default="", max_length=100)


class SkillGroup(_M):
    name: str = Field(default="", max_length=100)
    items: list[str] = Field(default_factory=list, max_length=100)


class CustomSection(_M):
    id: str = Field(max_length=60)
    title: str = Field(default="", max_length=100)
    items: list[str] = Field(default_factory=list, max_length=80)


class StructuredResume(_M):
    name: str = Field(default="", max_length=200)
    title: str = Field(default="", max_length=200)
    email: str = Field(default="", max_length=200)
    phone: str = Field(default="", max_length=60)
    location: str = Field(default="", max_length=200)
    links: list[str] = Field(default_factory=list, max_length=20)
    summary: str = _S
    skills: list[str] = Field(default_factory=list, max_length=200)
    skillGroups: list[SkillGroup] = Field(default_factory=list, max_length=30)
    experience: list[ExperienceEntry] = Field(default_factory=list, max_length=40)
    education: list[EducationEntry] = Field(default_factory=list, max_length=20)
    customSections: list[CustomSection] = Field(default_factory=list, max_length=20)
    sectionOrder: list[str] = Field(default_factory=list, max_length=40)
    pageTarget: int = 1
    hidden: list[str] = Field(default_factory=list, max_length=40)
    sources: dict[str, list[int]] = Field(default_factory=dict)

    def text_size(self) -> int:
        return len(to_text(self))


TITLES = {"projects": "Projects", "certifications": "Certifications", "achievements": "Achievements",
          "languages": "Languages", "publications": "Publications", "volunteering": "Volunteering", "other": "Additional information"}
_ROLE_TITLE = re.compile(r"(?i)\b(engineer|developer|analyst|designer|manager|scientist|consultant|architect|specialist|"
                         r"accountant|student|graduate|intern|lead|executive|associate|officer|teacher|nurse)\b")
_SCHOOL = re.compile(r"(?i)\b(university|college|institute|school|academy|iit|nit|iiit|vidyalaya|polytechnic)\b")
_YEARS = re.compile(r"(?i)((?:(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s*)?(?:19|20)\d\d"
                    r"(?:\s*(?:-|–|—|to)\s*(?:(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s*)?"
                    r"(?:(?:19|20)\d\d|present|current|expected\s+\d{4}))?|expected\s+\d{4})")


def _clean(text: str) -> str:
    return _BULLET.sub("", text).strip()


def _split_items(text: str) -> list[str]:
    return [p.strip(" .") for p in re.split(r"\s*[,;|•·]\s*|\s{2,}", text) if p.strip(" .")]


def from_document(doc: ResumeDocument) -> StructuredResume:
    d = details(doc)
    lines = {l.n: l for l in doc.lines}
    src: dict[str, list[int]] = {}
    used: set[int] = set()
    out = StructuredResume(name=d["name"], email=d["email"], phone=d["phone"], location=d["location"],
                           links=list(doc.links))
    for key in ("name", "email", "phone", "location"):
        v = doc.contact.get(key)
        if v:
            src[key] = v.lines
            used.update(v.lines)
    top = [l for l in doc.lines if l.section == "top" and not l.heading]
    for l in top[:6]:
        if l.n not in used and len(l.text.split()) <= 8 and _ROLE_TITLE.search(l.text) and "@" not in l.text:
            out.title, src["title"] = l.text.strip(), [l.n]
            used.add(l.n)
            break
    if not doc.corrected("contact.location"):              # keep the place as written ("Bangalore"), not normalised
        for l in top:
            for piece in re.split(r"\s{2,}|\||•|·", l.text):
                piece = piece.strip(" ,")
                if piece and "@" not in piece and not re.search(r"\d{5}", piece) and len(piece.split()) <= 6:
                    city, country = parse_location(piece)
                    if (city or country) and piece != out.name:
                        out.location = piece
                        src["location"] = [l.n]
                        break
            if src.get("location") == [l.n]:
                break
    known = [x.lower() for x in (out.name, out.email, out.phone, out.location, *out.links) if x]
    for l in top:                                          # contact lines are placed; anything else is kept below
        low = l.text.lower()
        if any(k in low for k in known) or re.search(r"(?i)linkedin|github|portfolio|https?://", l.text):
            used.add(l.n)

    if doc.summary:
        out.summary = " ".join(_clean(lines[n].text) for n in doc.summary)
        src["summary"] = list(doc.summary)
        used.update(doc.summary)

    for i, j in enumerate(doc.experience):
        header = " ".join(lines[n].text for n in j.lines)
        m = RANGE.search(header) or _SINCE.search(header)
        bullets = [_clean(lines[n].text) for n in j.bullets]
        out.experience.append(ExperienceEntry(company=j.company, role=j.role, dates=m.group(0).strip() if m else "",
                                              bullets=bullets))
        src[f"experience.{i}"] = list(j.lines)
        for k, n in enumerate(j.bullets):
            src[f"experience.{i}.bullets.{k}"] = [n]
        used.update(j.lines + j.bullets)

    groups: list[SkillGroup] = []
    for l in [x for x in doc.lines if x.section == "skills" and not x.heading]:
        head, _, rest = l.text.partition(":")
        if rest and len(head.split()) <= 4:
            groups.append(SkillGroup(name=head.strip(), items=_split_items(rest)))
        else:
            if not groups or groups[-1].name != "Skills":
                groups.append(SkillGroup(name="Skills", items=[]))
            groups[-1].items.extend(_split_items(_clean(l.text)))
        src[f"skillGroups.{len(groups) - 1}"] = src.get(f"skillGroups.{len(groups) - 1}", []) + [l.n]
        used.add(l.n)
    out.skillGroups = groups

    edu_lines = [l for l in doc.lines if l.section == "education" and not l.heading]
    degree_lines = {e.line for e in doc.education}
    for l in edu_lines:
        if l.n in degree_lines or not out.education:
            parts = [p.strip() for p in re.split(r"\s*[,|]\s*|\s{2,}|\s[–—-]\s", l.text) if p.strip()]
            year = next((m.group(0) for m in [_YEARS.search(l.text)] if m), "")
            school = next((p for p in parts if _SCHOOL.search(p)), "")
            rest = [p for p in parts if p != school and (not year or year not in p)]
            out.education.append(EducationEntry(school=school, degree=", ".join(rest) or l.text, year=year))
            src[f"education.{len(out.education) - 1}"] = [l.n]
        else:                                              # "CGPA 8.4", "Example University" on its own line
            e = out.education[-1]
            if not e.school and _SCHOOL.search(l.text):
                e.school = l.text.strip()
            elif not e.year and _YEARS.fullmatch(l.text.strip()):
                e.year = l.text.strip()
            else:
                e.degree = (e.degree + " · " + _clean(l.text)).strip(" ·")
            src[f"education.{len(out.education) - 1}"].append(l.n)
        used.add(l.n)

    order: list[str] = []
    for name in doc.section_order:
        if name in ("summary", "experience", "skills", "education"):
            order.append(name)
            continue
        if name == "top":
            continue
        body = [l for l in doc.lines if l.section == name and not l.heading and l.n not in used]
        if not body:
            continue
        heading = next((l.text for l in doc.lines if l.section == name and l.heading), "")
        sid = name if name not in {c.id for c in out.customSections} else f"{name}2"
        out.customSections.append(CustomSection(id=sid, title=heading.strip(" :").title() if heading and not heading.isupper()
                                                else TITLES.get(name, name.title()), items=[_clean(l.text) for l in body]))
        for k, l in enumerate(body):
            src[f"custom:{sid}.items.{k}"] = [l.n]
        used.update(l.n for l in body)
        order.append(f"custom:{sid}")
    leftover = [l for l in doc.lines if not l.heading and l.n not in used]
    if leftover:                                           # never drop text the reader couldn't place
        out.customSections.append(CustomSection(id="unplaced", title="Additional information", items=[_clean(l.text) for l in leftover]))
        for k, l in enumerate(leftover):
            src[f"custom:unplaced.items.{k}"] = [l.n]
        order.append("custom:unplaced")
    for s in ("summary", "experience", "skills", "education"):
        if s not in order:
            order.append(s)
    out.sectionOrder = order
    out.sources = src
    return out


def to_text(r: StructuredResume) -> str:
    """The resume as a reader sees the rendered page: one-column reading order, plain headings."""
    out = [r.name] if r.name else []
    if r.title:
        out.append(r.title)
    contact = " | ".join(x for x in (r.email, r.phone, r.location) if x)
    if contact:
        out.append(contact)
    out += [l for l in r.links if l]
    customs = {f"custom:{c.id}": c for c in r.customSections}
    for key in r.sectionOrder:
        if key in r.hidden:
            continue
        if key == "summary" and r.summary.strip():
            out += ["", "Summary", r.summary.strip()]
        elif key == "experience" and r.experience:
            out += ["", "Experience"]
            for e in r.experience:
                head = ", ".join(x for x in (e.role, e.company) if x)
                out.append(f"{head}   {e.dates}".strip())
                out += [f"• {b}" for b in e.bullets if b.strip()]
        elif key == "skills" and (r.skillGroups or r.skills):
            out += ["", "Skills"]
            for g in r.skillGroups:
                if g.items:
                    out.append(f"{g.name}: {', '.join(g.items)}" if g.name and g.name != "Skills" else ", ".join(g.items))
            if r.skills:
                out.append(", ".join(r.skills))
        elif key == "education" and r.education:
            out += ["", "Education"]
            for e in r.education:
                out.append(", ".join(x for x in (e.degree, e.school, e.year) if x))
        elif key in customs and customs[key].items:
            c = customs[key]
            out += ["", c.title or "Additional information"]
            out += [f"• {i}" for i in c.items if i.strip()]
    return "\n".join(out).strip()
