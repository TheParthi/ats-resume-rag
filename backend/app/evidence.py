"""
Evidence for a job-match result: where in the resume each requirement was (or wasn't) found.

The matcher decides MATCHED / PARTIAL / UNVERIFIED / MISSING. This module adds what a person needs to
check that decision: a stable id, a category, how strong the evidence is, a confidence, and for every
evidence line its number, section, context (employment, internship, project, skills list...) and,
when the term appears as words in the line, the exact character span. Rules only, no AI.
"""
from __future__ import annotations

import re

from .job_tags import TECH, _scan_techs, tech_canonical
from .resume.structure import Resume

SOFT = re.compile(r"(?i)\b(communicat\w*|team ?work|teamwork|collaborat\w*|leadership|lead(?:ing)? (?:a )?team|"
                  r"problem[- ]solving|analytical|stakeholder\w*|presentation|interpersonal|time management|"
                  r"ownership|adaptab\w*|attention to detail|critical thinking|negotiat\w*|mentor\w*|customer[- ]facing)\b")
DOMAIN = re.compile(r"(?i)\b(fintech|banking|bfsi|insurance|healthcare|health ?tech|pharma\w*|e-?commerce|retail|"
                    r"logistics|supply chain|manufacturing|automotive|telecom\w*|saas|edtech|education sector|"
                    r"gaming|media|real estate|hospitality|energy|oil and gas|government|public sector|"
                    r"payments?|lending|capital markets|accounting|gst|taxation|audit)\b")
CERT = re.compile(r"(?i)\b(certif\w*|licen[cs]e\w*|chartered|cpa|ca inter|pmp|scrum master|csm)\b")
_INTERN = re.compile(r"(?i)\b(intern|internship|trainee|apprentice)\b")

def _context(r: Resume, n: int, job_of: dict[int, str]) -> str:
    line = r.lines[n]
    if line.section == "experience":
        role = job_of.get(n)
        heading = next((l.text for l in reversed(r.lines[:n]) if l.heading), "")
        if (role is not None and _INTERN.search(role)) or _INTERN.search(heading):
            return "internship"
        return "employment"
    return {"projects": "project", "skills": "skills_list", "certifications": "skills_list", "education": "education",
            "summary": "summary"}.get(line.section, "other")


def _forms(name: str) -> list[str]:
    """Words that stand for this requirement in a resume line (the name and its dictionary aliases)."""
    canon = tech_canonical(name) or name
    out = [canon, name]
    for a in TECH.get(canon, []):
        a = a.lstrip("=#")
        if a and len(a) > 1:
            out.append(a)
    return [f for f in dict.fromkeys(out) if f]


def span(text: str, names: list[str]) -> tuple[int, int] | None:
    """Character span of the first whole-word occurrence of any of the names in the text."""
    best = None
    for f in names:
        for form in _forms(f):
            m = re.search(r"(?i)(?<![\w.+#])" + re.escape(form) + r"(?![\w+#])", text)
            if m and (best is None or m.start() < best[0]):
                best = (m.start(), m.end())
    return best


def category(requirement: str, kind: str) -> str:
    if kind == "experience":
        return "experience"
    if kind == "education":
        return "certification" if CERT.search(requirement) else "education"
    if CERT.search(requirement):
        return "certification"
    if kind == "skill":
        names: list[str] = []
        _scan_techs(requirement, len(requirement.split()) <= 2, names)
        return "skill" if names or tech_canonical(requirement) else "other"
    if SOFT.search(requirement):
        return "soft"
    if DOMAIN.search(requirement):
        return "domain"
    if len(requirement.split()) >= 4:
        return "responsibility"
    return "other"


def strength(status: str, contexts: list[str], reason: str, how: str = "rules", cat: str = "skill") -> str:
    work = [c for c in contexts if c in ("employment", "internship", "project")]
    if status == "MATCHED":
        if cat in ("certification", "education", "experience"):
            return "demonstrated"                  # a stated credential or dated job is the evidence itself
        return "demonstrated" if work or not contexts else "mentioned"
    if status == "UNVERIFIED" and how != "rules":
        return "unverifiable"                      # only similar wording was found
    if status == "UNVERIFIED":
        return "mentioned" if "skills_list" in contexts or "summary" in contexts else "unverifiable"
    if status == "PARTIAL":
        return "partial"
    if "related" in reason:
        return "transferable"
    return "missing"


def confidence(status: str, how: str, ocr: bool) -> float:
    """How sure the check is. Rules that read exact words are surer than similarity or AI judgement."""
    base = {"rules": {"MATCHED": 0.9, "PARTIAL": 0.75, "UNVERIFIED": 0.8, "MISSING": 0.85},
            "ai": {"MATCHED": 0.7, "PARTIAL": 0.6, "UNVERIFIED": 0.5, "MISSING": 0.6},
            "similarity": {"MATCHED": 0.5, "PARTIAL": 0.45, "UNVERIFIED": 0.4, "MISSING": 0.5}}[how][status]
    return round(base * (0.8 if ocr else 1.0), 2)


def enrich(reqs: list[dict], r: Resume, *, ocr: bool = False) -> None:
    """Adds id, category, strength, confidence and line-level evidence to each requirement, in place."""
    job_of: dict[int, str] = {}
    for j in r.jobs:
        for n in j.lines + j.bullets:
            job_of[n] = j.role
    for i, q in enumerate(reqs, 1):
        q["id"] = f"r{i}"
        q["category"] = category(q["requirement"], q.get("kind", "other"))
        lines = q.pop("_lines", None) or []
        names = [q["requirement"]] + ([q["_via"]] if q.get("_via") else [])
        ev = []
        for l in lines[:3]:
            s = span(l.text, names) if q["category"] in ("skill", "certification", "other", "domain") else None
            ev.append({"line": l.n, "text": l.text[:200], "section": l.section, "context": _context(r, l.n, job_of),
                       "start": s[0] if s else None, "end": s[1] if s else None, "score": 1.0})
        q["evidence"] = ev
        how = q.pop("_how", "rules")
        q.pop("_via", None)
        q["strength"] = strength(q["status"], [e["context"] for e in ev], q.get("reason", ""), how, q["category"])
        q["confidence"] = confidence(q["status"], how, ocr)


def keywords(jd: str, techs: dict) -> list[dict]:
    """Technical terms named in the job description, and the resume lines that mention each."""
    found: list[str] = []
    for line in jd[:9000].splitlines():
        _scan_techs(line, False, found)
    return [{"name": t, "found": t in techs, "lines": [l.n for l in techs.get(t, [])][:5]} for t in found[:40]]
