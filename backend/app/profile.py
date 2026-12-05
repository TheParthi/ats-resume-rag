"""
Candidate career stage from evidence in the resume: student (by year), final-year student, fresher,
experienced, senior or career switcher.

Rules only. The stage comes from graduation dates, job dates and job titles in the resume — never from
age. When the resume doesn't say enough (no graduation year, no jobs), the answer is "unknown" with a
question for the person, and their answer (confirmed_stage) is taken as the stage.
"""
from __future__ import annotations

import re
from datetime import date

from .resume.structure import Resume, date_range

STAGES = {
    "first_year": "First-year student",
    "second_year": "Second-year student",
    "pre_final_year": "Pre-final-year student",
    "final_year": "Final-year student",
    "fresher": "Recent graduate / fresher",
    "experienced": "Experienced professional",
    "senior": "Senior professional",
    "career_switcher": "Career switcher",
    "unknown": "Not sure yet",
}
_INTERN = re.compile(r"(?i)\b(intern|internship|trainee|apprentice|summer analyst)\b")
_EXPECTED = re.compile(r"(?i)\b(expected|pursuing|present|current|currently|ongoing|till date|to date|anticipated|"
                       r"(?:1st|2nd|3rd|4th|first|second|third|fourth|final) year|semester)\b")
_YEAR = re.compile(r"(?<!\d)(19[6-9]\d|20[0-4]\d)(?!\d)")
_MONTH = {m: i for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split(), 1)}
_FOUR_YEAR = re.compile(r"(?i)b\.?\s?tech|b\.?\s?e\b|bachelor of (?:engineering|technology)|b\.?\s?arch|mbbs|b\.?\s?pharm")
_THREE_YEAR = re.compile(r"(?i)b\.?\s?sc|b\.?\s?c\.?\s?a|b\.?\s?com|b\.?\s?b\.?\s?a|b\.?\s?a\b|bachelor of (?:science|commerce|arts)")
_TWO_YEAR = re.compile(r"(?i)m\.?\s?tech|m\.?\s?e\b|m\.?\s?sc|m\.?\s?c\.?\s?a|m\.?\s?b\.?\s?a|pgdm|master|m\.?\s?com|m\.?\s?a\b")
_TECH_ROLE = re.compile(r"(?i)\b(software|developer|engineer(?:ing)? intern|programmer|data (?:analyst|scientist|engineer)|"
                        r"devops|qa|test(?:er|ing)|full[- ]?stack|front[- ]?end|back[- ]?end|web|cloud|ml|machine learning|"
                        r"analyst|it support|sde)\b")
_SWITCH_WORDS = re.compile(r"(?i)\b(transition(?:ing)?|switch(?:ing)?|career change|moving into|pivot(?:ing)?|"
                           r"changing careers?|aspiring)\b")


def _graduation(r: Resume, today: date) -> dict | None:
    """The highest degree's graduation date, and whether it is still to come."""
    best = None
    for level, name, n in sorted(r.degrees, key=lambda d: -d[0]):
        texts = [r.lines[n].text] + [r.lines[k].text for k in (n + 1, n + 2) if k < len(r.lines)
                                     and r.lines[k].section == "education" and not r.lines[k].heading]
        for t in texts:
            years = [int(y) for y in _YEAR.findall(t)]
            if not years:
                continue
            span = date_range(t)
            month = None
            if span and span[1] is None:                    # "2022 - Present"
                end_year, expected = None, True
            else:
                end_year = max(years)
                m = re.search(r"(?i)\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s*(?:'|\s)?" + str(end_year), t)
                month = _MONTH[m.group(1).lower()] if m else None
                expected = bool(_EXPECTED.search(t)) or (end_year, month or 6) > (today.year, today.month)
            dur = 4 if _FOUR_YEAR.search(r.lines[n].text) else 3 if _THREE_YEAR.search(r.lines[n].text) else \
                2 if _TWO_YEAR.search(r.lines[n].text) else None
            start = min(years) if len(years) > 1 else None
            if end_year is None and start and dur:
                end_year = start + dur
            best = {"year": end_year, "month": month, "expected": expected, "line": n, "level": level,
                    "duration": dur, "start": start}
            break
        if best:
            return best
    return None


def _months(jobs) -> int:
    spans = sorted((j.start.year * 12 + j.start.month, (j.end or date.today()).year * 12 + (j.end or date.today()).month)
                   for j in jobs)
    total, last = 0, 0
    for a, b in spans:
        a = max(a, last)
        if b > a:
            total, last = total + b - a, b
    return total


def classify(r: Resume, today: date | None = None, confirmed: str | None = None) -> dict:
    today = today or date.today()
    interns = [j for j in r.jobs if _INTERN.search(j.role) or _INTERN.search(j.company)]
    full = [j for j in r.jobs if j not in interns]
    full_m, intern_m = _months(full), _months(interns)
    grad = _graduation(r, today)
    ev = []
    if grad:
        ev.append({"line": grad["line"], "text": r.lines[grad["line"]].text[:200]})
    ev += [{"line": j.lines[0], "text": r.lines[j.lines[0]].text[:200]} for j in r.jobs[:3] if j.lines]
    out = {"graduation": {k: grad[k] for k in ("year", "month", "expected")} if grad else None,
           "experience_months": full_m, "internship_months": intern_m, "evidence": ev, "question": None}

    def done(stage: str, sure: bool, question: str | None = None, options: list[str] | None = None) -> dict:
        out.update(stage=stage, label=STAGES[stage], confident=sure)
        if question:
            out["question"] = {"text": question, "options": options or list(STAGES)[:-1]}
        return out

    if confirmed in STAGES and confirmed != "unknown":
        return done(confirmed, True)

    tech_jobs = [j for j in full if _TECH_ROLE.search(j.role)]
    other_jobs = [j for j in full if not _TECH_ROLE.search(j.role)]
    summary = " ".join(l.text for l in r.section("summary"))
    has_projects = bool(r.section("projects"))
    if full_m >= 24 and other_jobs and not tech_jobs and (has_projects or _SWITCH_WORDS.search(summary)):
        reason = next((l for l in r.section("summary") if _SWITCH_WORDS.search(l.text)), None)
        if reason:
            out["evidence"].append({"line": reason.n, "text": reason.text[:200]})
        return done("career_switcher", bool(_SWITCH_WORDS.search(summary)),
                    None if _SWITCH_WORDS.search(summary) else
                    "Your jobs are in a different field from your projects. Are you changing careers?",
                    ["career_switcher", "experienced"])

    if grad and grad["expected"] and full_m < 12:
        if grad["year"] is None:
            return done("unknown", False, "Which year of your course are you in?",
                        ["first_year", "second_year", "pre_final_year", "final_year"])
        left = (grad["year"] - today.year) * 12 + ((grad["month"] or 6) - today.month)
        if left <= 12:
            return done("final_year", True)
        if not grad["duration"]:
            return done("unknown", False, "Which year of your course are you in?",
                        ["first_year", "second_year", "pre_final_year", "final_year"])
        year_of_study = grad["duration"] - (left - 1) // 12
        stage = {1: "first_year", 2: "second_year"}.get(year_of_study, "pre_final_year")
        if year_of_study >= grad["duration"] - 1:
            stage = "pre_final_year"
        return done(stage, True)

    if full_m >= 84:
        return done("senior", True)
    if full_m >= 24:
        return done("experienced", True)
    if grad and not grad["expected"] and grad["year"]:
        since = (today.year - grad["year"]) * 12 + today.month - (grad["month"] or 6)
        if full_m < 24 and since <= 36:
            return done("fresher", True)
        if full_m >= 12:
            return done("experienced", False, "Do you count yourself as experienced or as an early-career candidate?",
                        ["experienced", "fresher"])
        return done("fresher", False, "You graduated a while ago with little listed work. Which describes you best?",
                    ["fresher", "experienced", "career_switcher"])
    if full_m >= 12:
        return done("experienced", False, "Your education dates weren't found. Are you an experienced professional?",
                    ["experienced", "fresher", "career_switcher"])
    return done("unknown", False, "Your graduation date wasn't found. Which describes you best?",
                ["first_year", "second_year", "pre_final_year", "final_year", "fresher", "experienced", "career_switcher"])
