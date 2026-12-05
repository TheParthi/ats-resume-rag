"""
The one answer to "does this resume show this skill?", used by every feature.

Words are matched whole ("Java" is not in "JavaScript"), using the technology dictionary in
job_tags.py and its spelling variants. Every answer comes with the resume line that proves it.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from .job_tags import _scan_techs, tech_canonical
from .resume.structure import Line, Resume

# Having the first means knowing the second.
IMPLIES = {
    "SQL": {"MySQL", "PostgreSQL", "SQL Server", "Oracle", "SQLite", "PL/SQL", "T-SQL", "MariaDB", "BigQuery", "Snowflake"},
    "JavaScript": {"TypeScript", "React", "Angular", "Vue", "Next.js", "Node.js", "jQuery"},
    "HTML": {"React", "Angular", "Vue"},
    "Git": {"GitHub", "GitLab", "Bitbucket"},
    "Python": {"Django", "Flask", "FastAPI", "Pandas", "NumPy", "scikit-learn", "PyTorch", "TensorFlow"},
    "Java": {"Spring Boot", "Spring"},
}
# Close relatives: worth a "partly", never a full match.
FAMILIES = [
    {"MySQL", "PostgreSQL", "SQL Server", "Oracle", "MariaDB", "SQLite"}, {"Power BI", "Tableau", "Looker", "Qlik"},
    {"AWS", "Azure", "GCP"}, {"React", "Angular", "Vue", "Svelte"}, {"Excel", "Google Sheets", "Microsoft Office"},
    {"Docker", "Kubernetes", "Podman"}, {"Django", "Flask", "FastAPI"}, {"PyTorch", "TensorFlow", "Keras"},
    {"Jenkins", "GitHub Actions", "GitLab CI", "CircleCI"}, {"Java", "Kotlin"}, {"MongoDB", "DynamoDB", "Cassandra"},
]


@dataclass
class Found:
    status: str                # "shown" (used in work or a project), "listed", "related", "none"
    lines: list[Line]
    via: str = ""              # the related or more specific skill that was found


# Technologies that are also ordinary words or brand names ("Swift delivery", "Spark AR",
# "Excel-lent", "Scala Foods"). In a sentence they count only when written as a tool:
# "in Excel", "using Spark", "with Rust", or in a list of skills.
AMBIGUOUS = {"Rust", "Swift", "Spark", "Scala", "Excel", "Ruby on Rails", "React", "Node.js", "Helm", "Hive",
             "Sketch", "Illustrator", "Tally", "Dart", "Ruby", "Hive", "SAS", "PLC", "REST APIs"}
_TOOL_CONTEXT = r"(?:\b(?:in|with|using|use|used|via|on|through|into|from|of|and|or|plus)\s+|[,(/]\s*)"


def _plain_in_sentence(canon: str, text: str) -> bool:
    """Is this ambiguous name really used as a tool in this sentence?"""
    from .job_tags import TECH
    forms = [canon] + [a.lstrip("=#") for a in TECH.get(canon, []) if not a.startswith("#")]
    for form in sorted(set(forms), key=len, reverse=True):
        if " " in form or "." in form or form.lower() != canon.lower():   # "apache spark", "react.js": clear enough
            if re.search(rf"(?i)(?<![\w-]){re.escape(form)}(?![\w-])", text):
                return True
    word = re.escape(canon.split()[0])
    if re.search(rf"(?<![\w-]){word}\s+(?:models?|sheets?|spreadsheets?|dashboards?|macros?|formulas?|workbooks?|reports?|"
                 r"scripts?|code|apps?|applications?|services?|components?|pipelines?|jobs?|charts?|templates?|vouchers?)\b", text):
        return True                                        # "Built Excel models", "Spark jobs" (case-sensitive name)
    # A capitalised word right after it makes a name: "Scala Foods", "Spark AR" (but "Spark SQL" is a tool).
    for m in re.finditer(rf"(?i:{_TOOL_CONTEXT}{word})(?![\w-])", text):
        after = re.match(r"\s+([A-Z][\w.+#]*)", text[m.end():])
        if not after or tech_canonical(after.group(1)):
            return True
    return False


def techs_by_line(r: Resume) -> dict[str, list[Line]]:
    out: dict[str, list[Line]] = {}
    # A company's name is not evidence of a skill ("MySQL Cafe", "Snowflake Foods"): it is left out of job title lines.
    companies = {n: j.company for j in r.jobs for n in j.lines if j.company and len(j.company) >= 3}
    for line in r.lines:
        if line.heading:
            continue
        text = line.text
        if line.n in companies:
            text = re.sub(re.escape(companies[line.n]), " ", text, flags=re.I)
        found: list[str] = []
        _scan_techs(text, False, found)
        # Short names ("R", "Go", "C") only count as an item in a list of skills.
        if line.section in ("skills", "certifications") or len(found) >= 2:
            for item in re.split(r"[,;|/•()]|\s{2,}|:| and ", text):
                if item.strip() and len(item.split()) <= 3:
                    _scan_techs(item.strip(), len(item.split()) == 1, found)
        listed = line.section in ("skills", "certifications") or len(found) >= 3
        for t in dict.fromkeys(found):
            if t in AMBIGUOUS and not listed and not _plain_in_sentence(t, text):
                continue
            out.setdefault(t, []).append(line)
    return out


def _words(text: str) -> str:
    """Lowercase words, simple plurals removed, so "dashboards" matches "dashboard"."""
    out = []
    for w in re.findall(r"[^\W_]+(?:[+#]+)?", text.lower()):
        if len(w) > 4 and w.endswith("ies"):
            w = w[:-3] + "y"
        elif len(w) > 3 and w.endswith("s") and not w.endswith(("ss", "us", "is")):
            w = w[:-1]
        out.append(w)
    return " ".join(out)


def _grade(lines: list[Line], via: str = "") -> Found:
    used = [l for l in lines if l.section not in ("skills", "top", "summary", "other")]
    return Found("shown" if used else "listed", (used or lines)[:3], via)


def find(term: str, r: Resume, techs: dict[str, list[Line]] | None = None) -> Found:
    techs = techs if techs is not None else techs_by_line(r)
    canon = tech_canonical(term)
    if canon:
        if canon in techs:
            own = _grade(techs[canon])
            if own.status == "shown":
                return own
            used = next((s for s in IMPLIES.get(canon, ()) if s in techs and _grade(techs[s]).status == "shown"), None)
            return _grade(techs[used], via=used) if used else own   # "Python" listed, Django used: shown
        for specific in IMPLIES.get(canon, ()):
            if specific in techs:
                return _grade(techs[specific], via=specific)
        for family in FAMILIES:
            if canon in family:
                other = next((o for o in family if o in techs), None)
                if other:
                    return Found("related", techs[other][:2], via=other)
        return Found("none", [])
    phrase = _words(term)
    if not phrase:
        return Found("none", [])
    hits = [l for l in r.lines if not l.heading and f" {phrase} " in f" {_words(l.text)} "]
    return _grade(hits) if hits else Found("none", [])


def has(term: str, r: Resume, techs=None) -> bool:
    return find(term, r, techs).status in ("shown", "listed")


def listed_skills(r: Resume) -> dict[str, list[Line]]:
    """Every item written in the skills section, technology or not ("Patient care", "GST"),
    under its standard name when it is a known technology."""
    out: dict[str, list[Line]] = {}
    for line in r.section("skills"):
        text = re.sub(r"^[^:]{1,30}:\s*", "", line.text) if ":" in line.text[:32] else line.text
        for item in re.split(r"[,;|•·]|\s{2,}", text):
            item = item.strip(" .-–—*()")
            if not item or len(item) > 40 or len(item.split()) > 4 or not re.search(r"[A-Za-z]", item):
                continue
            name = tech_canonical(item) or item
            out.setdefault(name, []).append(line)
    return out
