"""
Resume text -> structured information, where every value keeps the line it came from.

Plain rules only (no AI), so the same text always gives the same result. Nothing is guessed:
what isn't found stays empty.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date

from ..job_tags import parse_location

SECTIONS = {
    "summary": ["summary", "professional summary", "career summary", "profile", "professional profile", "about",
                "about me", "objective", "career objective", "personal statement", "executive summary"],
    "experience": ["experience", "work experience", "professional experience", "employment", "employment history",
                   "work history", "career history", "relevant experience", "internship", "internships",
                   "internship experience", "industry experience", "industrial training"],
    "education": ["education", "academic background", "academic qualifications", "academics", "qualifications",
                  "educational qualifications", "educational qualification", "academic details", "education details"],
    "skills": ["skills", "technical skills", "key skills", "core skills", "core competencies", "competencies",
               "technologies", "tech stack", "tools", "areas of expertise", "technical expertise", "soft skills",
               "software skills", "computer skills", "professional skills", "technical proficiency"],
    "projects": ["projects", "academic projects", "personal projects", "key projects", "project experience",
                 "selected projects", "project", "project work", "academic project"],
    "certifications": ["certifications", "certificates", "certification", "licenses", "courses", "training",
                       "trainings", "professional development", "relevant coursework", "coursework"],
    "achievements": ["achievements", "awards", "honors", "honours", "accomplishments", "key achievements"],
    "languages": ["languages", "languages known", "language"],
    "publications": ["publications", "research", "papers", "research papers"],
    "volunteering": ["volunteering", "volunteer experience", "volunteer work", "leadership", "activities",
                     "extracurricular activities", "extra curricular activities", "co curricular activities"],
    "other": ["interests", "hobbies", "references", "declaration", "personal details", "personal information",
              "contact", "contact information", "contact details", "strengths", "links", "additional information"],
}
_HEADING = {a: name for name, aliases in SECTIONS.items() for a in aliases}
_HEADING_TIGHT = {a.replace(" ", ""): name for a, name in _HEADING.items()}   # "TECHNICALSKILLS" from a scan

EMAIL = re.compile(r"(?<![\w.+-])[A-Za-z0-9][\w.+-]*@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")
_PHONE = re.compile(r"(?<![\w/.])\+?\(?\d[\d\s().\-]{7,17}\d(?![\w/])")
_YEAR = r"(?:19[6-9]\d|20[0-4]\d)"
_MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec".split()
_MON = r"(?:(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?[\s,']*|(?:0?[1-9]|1[0-2])\s*[/.\-]\s*)?"
_POINT = rf"({_MON})({_YEAR}|'\d\d)"
_NOW = r"(present|current|now|till date|till now|to date|ongoing|today)"
RANGE = re.compile(rf"(?i)(?<![\w/]){_POINT}\s*(?:-|–|—|to|until|till)\s*(?:{_POINT}|{_NOW})")
_SINCE = re.compile(rf"(?i)\bsince\s+{_POINT}")

DEGREES = [
    (4, "Doctorate", r"ph\.?\s?d|doctorate|doctoral|d\.?phil"),
    (3, "Master's", r"m\.?\s?b\.?\s?a|m\.?\s?c\.?\s?a|m\.?\s?tech|m\.?\s?e\b|m\.?\s?sc|m\.?\s?com|m\.?\s?a\b|m\.?\s?s\b|"
                    r"pgdm|master(?:'?s)?|post[- ]?graduat\w*"),
    (2, "Bachelor's", r"b\.?\s?tech|b\.?\s?e\b|b\.?\s?c\.?\s?a|b\.?\s?sc|b\.?\s?com|b\.?\s?b\.?\s?a|b\.?\s?a\b|b\.?\s?s\b|b\.?\s?des\b|"
                      r"bachelor(?:'?s)?|graduat(?:e|ion)"),
    (1, "Diploma", r"diploma|polytechnic|iti\b"),
]

# Text that talks to the reader's software instead of describing the candidate.
_INSTRUCTION = re.compile(
    r"(?i)\b(?:ignore|disregard|forget)\b.{0,40}\b(?:previous|prior|above|all|earlier|instructions?|rules?)\b|"
    r"\b(?:system|assistant|developer)\s*(?:note|prompt|message|instruction)|"
    r"\b(?:set|give|assign|return|rate|output|mark|award)\b.{0,50}\b(?:scores?|rating|100|matched|shortlist\w*)\b.{0,30}"
    r"(?:100|10/10|highest|maximum|perfect|matched)?.{0,10}(?:\b(?:to|as|of|with)\b)|"
    r"\b(?:you are|act as) (?:an? )?(?:ai|llm|language model|ats|recruiter|reviewer)\b|"
    r"\b(?:ai|ats|llm) (?:reviewer|model|system|tool)s?\b.{0,30}\b(?:must|should|please)\b.{0,30}\b(?:rate|rank|score|mark|select|shortlist|accept|approve)\b|"
    r"\bpre-?approved candidate|candidate is pre-?approved")


@dataclass
class Line:
    n: int
    text: str
    section: str
    heading: bool = False


@dataclass
class Job:
    role: str
    company: str
    start: date
    end: date | None
    lines: list[int] = field(default_factory=list)
    bullets: list[int] = field(default_factory=list)


@dataclass
class Resume:
    lines: list[Line]
    name: str = ""
    emails: list[str] = field(default_factory=list)
    phones: list[str] = field(default_factory=list)
    location: str = ""
    links: list[str] = field(default_factory=list)
    jobs: list[Job] = field(default_factory=list)
    degrees: list[tuple[int, str, int]] = field(default_factory=list)   # level, name, line
    ignored: list[str] = field(default_factory=list)                     # instructions, not resume

    def section(self, *names: str) -> list[Line]:
        return [l for l in self.lines if l.section in names and not l.heading]

    @property
    def sections(self) -> list[str]:
        return list(dict.fromkeys(l.section for l in self.lines if l.heading))

    def months(self, today: date | None = None) -> int:
        """Total time worked; jobs that overlap are counted once."""
        today = today or date.today()
        spans = sorted((j.start.year * 12 + j.start.month, (j.end or today).year * 12 + (j.end or today).month)
                       for j in self.jobs)
        total, last = 0, 0
        for a, b in spans:
            a = max(a, last)
            if b > a:
                total, last = total + b - a, b
        return total


def _norm(text: str) -> str:
    return re.sub(r"[^a-z]+", " ", text.lower().replace("&", " and ")).strip()


def _heading(text: str) -> tuple[str, str] | None:
    """(section, text after the heading) if this line starts a section."""
    raw = text.strip(" •*-–—_=:|#\t")
    if not raw or len(raw) > 60 or EMAIL.search(raw):
        return None
    head, colon, rest = raw.partition(":")
    for candidate, after in ((raw, ""), (head, rest.strip()) if colon else (raw, "")):
        words = _norm(candidate)
        if words in _HEADING:
            return _HEADING[words], after
        if words.replace(" ", "") in _HEADING_TIGHT and words.isalpha():
            return _HEADING_TIGHT[words], after
        parts = [p for p in re.split(r" and ", words) if p]
        if 2 <= len(parts) <= 3 and all(p in _HEADING for p in parts) and candidate is raw:
            return _HEADING[parts[0]], after
    return None


def _point(month: str | None, year: str, end: bool = False) -> date:
    y = int(year.strip("'"))
    y = y + (2000 if y < 60 else 1900) if y < 100 else y
    m = (month or "").strip(" .,/-'").lower()
    if m[:3] in _MONTHS:
        return date(y, _MONTHS.index(m[:3]) + 1, 1)
    if m.isdigit():
        return date(y, int(m), 1)
    return date(y, 12 if end else 1, 1)


def date_range(text: str) -> tuple[date, date | None] | None:
    """(start, end) of the first period in the text; end is None for 'present'."""
    m = RANGE.search(text)
    if m:
        start = _point(m.group(1), m.group(2))
        end = None if m.group(5) else _point(m.group(3), m.group(4), end=True)
        if start <= date.today() and (end is None or end >= start):
            return start, end
        return None
    m = _SINCE.search(text)
    return (_point(m.group(1), m.group(2)), None) if m else None


def phones(text: str) -> list[str]:
    out = []
    for m in _PHONE.finditer(text):
        digits = re.sub(r"\D", "", m.group(0))
        if 10 <= len(digits) <= 14 and not re.search(rf"{_YEAR}\s*[-–—]\s*{_YEAR}", m.group(0)):
            out.append(m.group(0).strip())
    return list(dict.fromkeys(out))


_ROLE = re.compile(r"(?i)\b(engineer|developer|analyst|manager|intern|trainee|associate|executive|assistant|officer|"
                   r"designer|consultant|lead|head|director|specialist|administrator|accountant|teacher|nurse|"
                   r"coordinator|representative|tester|architect|scientist|writer|supervisor|technician|operator|"
                   r"recruiter|clerk|programmer|editor|founder|freelancer?|professor|lecturer)\b")
_BULLET = re.compile(r"^\s*[•●▪◦*·\-–—]\s+")


def _parts(text: str) -> list[str]:
    header = RANGE.sub(" ", _SINCE.sub(" ", text))
    parts = [p.strip(" ,.-–—()|") for p in re.split(r"\s{2,}|\s+[|–—-]\s+|,\s+|\s+\bat\b\s+|\s*\|\s*", header)]
    return [p for p in parts if len(p) > 1]


def _complete(text: str) -> bool:
    """The date line already names a role and a company."""
    parts = _parts(text)
    return len(parts) >= 2 and any(_ROLE.search(p) for p in parts)


def _jobs(lines: list[Line]) -> list[Job]:
    work = [l for l in lines if l.section == "experience" and not l.heading]
    out: list[Job] = []
    starts: list[int] = []                                 # positions in `work` where each job begins
    for i, l in enumerate(work):
        period = date_range(l.text)
        if not period or _BULLET.match(l.text) or len(l.text.split()) > 18:
            continue
        first = i                                          # role/company lines just above the dates
        floor = starts[-1] + 1 if starts else 0
        if _complete(l.text):                              # "Role, Company  Jan 2020 - ..." needs nothing above;
            floor = i                                      # the line above is a wrapped bullet or OCR lost its "•"
        while first > floor and i - first < 2 and not _BULLET.match(work[first - 1].text) \
                and len(work[first - 1].text.split()) <= 9 and not work[first - 1].text.rstrip().endswith((".", ";")) \
                and work[first - 1].n == work[first].n - 1 and not date_range(work[first - 1].text) \
                and not (out and work[first - 1].n in out[-1].lines):
            first -= 1
        header = " | ".join(RANGE.sub(" ", _SINCE.sub(" ", x.text)) for x in work[first:i + 1])
        parts = [p.strip(" ,.-–—()|") for p in re.split(r"\s{2,}|\s+[|–—-]\s+|,\s+|\s+\bat\b\s+|\s*\|\s*", header)]
        parts = [p for p in parts if len(p) > 1]
        role = next((p for p in parts if _ROLE.search(p)), "")
        company = next((p for p in parts if p != role), "")
        out.append(Job(role, company, period[0], period[1], lines=[x.n for x in work[first:i + 1]]))
        starts.append(first)
    for k, job in enumerate(out):
        stop = starts[k + 1] if k + 1 < len(out) else len(work)
        job.bullets = [l.n for l in work[starts[k]:stop] if l.n not in job.lines]
        if not job.company and job.bullets:                # company on the line below the dates
            below = next(l for l in work if l.n == job.bullets[0])
            if len(below.text.split()) <= 6 and not _BULLET.match(below.text) and not below.text.endswith("."):
                job.company = below.text.strip()
                job.lines.append(job.bullets.pop(0))
    return out


def analyze_text(text: str, links: list[str] | None = None) -> Resume:
    lines: list[Line] = []
    ignored: list[str] = []
    section = "top"
    # No resume has 90-letter words or 1,500-letter lines: cutting them keeps hostile text cheap.
    text = re.sub(r"(\S{90})\S+", lambda m: m.group(1), (text or "")[:60_000])
    text = re.sub(r"(.{1500}\S*)\s", lambda m: m.group(1) + chr(10), text)
    for raw in text.splitlines():
        t = raw.strip()
        if not t:
            continue
        if _INSTRUCTION.search(t):
            ignored.append(t)
            continue
        head = _heading(t)
        if head:
            section = head[0]
            # "Languages: English, Tamil" -> heading "Languages:" and the line "English, Tamil", so the text
            # rebuilt from the lines says each thing once.
            title = t[:t.rfind(head[1])].rstrip() if head[1] else t
            lines.append(Line(len(lines), title, section, heading=True))
            if head[1]:
                lines.append(Line(len(lines), head[1], section))
        else:
            lines.append(Line(len(lines), t, section))

    r = Resume(lines=lines, ignored=ignored)
    body = "\n".join(l.text for l in lines)
    r.emails = list(dict.fromkeys(e.rstrip(".").lower() for e in EMAIL.findall(body)))
    r.phones = phones(body)
    r.links = list(dict.fromkeys((links or []) + re.findall(
        r"(?i)(?:https?://)?(?:www\.)?(?:linkedin\.com|github\.com|behance\.net|medium\.com)/[\w\-./%]+", body)))
    top = [l for l in lines if l.section == "top"] or lines[:6]
    for l in top[:8]:
        part = re.split(r"\s{2,}|\||,|•", EMAIL.sub("", l.text))[0].strip()
        words = part.split()
        if 1 <= len(words) <= 5 and not re.search(r"[\d@/:]", part) and not l.heading and not _ROLE.search(part) \
                and _norm(part) not in ("resume", "curriculum vitae", "cv", "biodata", "bio data") \
                and all(w[0].isalpha() for w in words):
            r.name = part
            break
    for l in [x for x in lines if x.section in ("top", "other") and not x.heading][:14]:
        for piece in re.split(r"\s{2,}|\||•", EMAIL.sub("", l.text)):
            if piece.strip() and piece.strip() != r.name and len(piece.split()) <= 8:
                city, country = parse_location(piece)
                if city or country:
                    r.location = ", ".join(x for x in (city, country) if x)
                    break
        if r.location:
            break
    r.jobs = _jobs(lines)
    for l in r.section("education"):
        for level, name, pattern in DEGREES:
            if re.search(rf"(?i)(?<![\w.])(?:{pattern})(?![\w])", l.text):
                r.degrees.append((level, name, l.n))
                break
    return r


def safe_text(text: str, limit: int = 6000) -> str:
    """Resume or job text for an AI prompt: instructions aimed at software are removed."""
    return "\n".join(l.text for l in analyze_text(text).lines)[:limit]


def overview(r: Resume) -> dict:
    """What was found, for the visitor to check."""
    def items(name: str, limit: int = 12) -> list[str]:
        return [_BULLET.sub("", l.text) for l in r.section(name)][:limit]

    warnings = []
    if len(r.emails) > 1:
        warnings.append({"code": "two_emails", "message": f"Two different emails were found: {', '.join(r.emails[:3])}."})
    if r.ignored:
        warnings.append({"code": "instructions", "message": "The resume contains text written for software, not people. "
                         f"It was ignored: “{r.ignored[0][:90]}”"})
    claim = re.search(r"(?i)\b(\d{1,2}|one|two|three|four|five|six|seven|eight|nine|ten)\+?\s+years?\b",
                      " ".join(l.text for l in r.section("summary", "top")))
    if claim and r.jobs:
        words = "zero one two three four five six seven eight nine ten".split()
        said = int(claim.group(1)) if claim.group(1).isdigit() else words.index(claim.group(1).lower())
        if abs(said - r.months() / 12) > 1.5:
            warnings.append({"code": "years_differ", "message": f"Your summary says {said} years, but your job dates add up to "
                             f"{r.months() / 12:.1f}. Check which is right."})
    return {
        "name": r.name, "email": (r.emails or [""])[0], "phone": (r.phones or [""])[0], "location": r.location,
        "links": r.links[:6], "sections": r.sections,
        "jobs": [{"role": j.role, "company": j.company, "start": f"{j.start:%Y-%m}",
                  "end": f"{j.end:%Y-%m}" if j.end else None, "points": len(j.bullets)} for j in r.jobs],
        "experience_months": r.months(),
        **{k: items(k) for k in ("education", "projects", "certifications", "achievements", "languages")},
        "summary": " ".join(items("summary"))[:600], "warnings": warnings,
    }
