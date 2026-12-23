"""
Which of a job's keywords the resume really contains, with the line that proves each one.
Uses the job match's rule-based requirement reader and the same skill check.

10I: the keyword list comes from rules only (no AI). The AI reader varied between runs on identical input (provider
non-determinism even at temperature 0, and the automatic model fallback), so the same resume and job could score 50%
on one click and 60% on the next, and every click spent AI quota. Rules give the same answer every time; nothing here
is generated, every keyword is a word or tool from the job text.
"""
from __future__ import annotations

from . import skills
from .job_tags import _scan_techs, tech_canonical
from .matching import _DEGREE, _YEARS, requirements
from .resume.structure import analyze_text
from .scoring import ACTION


def keyword_gap(resume_text: str, jd_text: str) -> dict:
    r = analyze_text(resume_text)
    techs = skills.techs_by_line(r)
    reqs, _ = requirements(jd_text, use_llm=False)
    names: list[str] = []
    for q in reqs:
        text = q["text"]
        found: list[str] = []
        _scan_techs(text, len(text.split()) <= 2, found)
        if not found and len(text.split()) <= 2 and "experience" not in text.lower() and text.split()[0].lower() not in ACTION \
                and not _YEARS.search(text) and not _DEGREE.search(text):
            found = [text]
        names += [tech_canonical(n) or n for n in found]
    found: list[str] = []
    _scan_techs(jd_text[:9000], False, found)              # tools named only in passing
    names = list(dict.fromkeys(names + found))[:40]
    present, missing, evidence = [], [], {}
    for n in names:
        f = skills.find(n, r, techs)
        if f.status in ("shown", "listed"):
            present.append(n)
            evidence[n] = f.lines[0].text[:200]
        else:
            missing.append(n)
    return {"coverage_percent": round(100 * len(present) / len(names)) if names else 0, "total": len(names),
            "present": present, "missing": missing, "evidence": evidence,
            "method": "rules"}                    # extracted from the job text; no AI suggestions in this result
