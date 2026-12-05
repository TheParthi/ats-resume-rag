"""
Job recommendations arranged for the person's career stage (from app.profile.classify, never age).

Adds to the /jobs/recommend answer, without changing the existing buckets:
  profile.stage / stage_label / stage_confident / stage_question
  per job: match_label (strong / good / potential / low), why (from the resume), missing (skills the job lists
           that the resume doesn't)
  sections: ordered [{id, title, note, jobs}] for the stage — students see internships first, experienced people
            get no internship section. Only real listings from the search are used; nothing is made up, so a
            section may be empty and then says so.
"""
from __future__ import annotations

import re

from .profile import STAGES, classify
from .resume.structure import analyze_text

_LABEL = {"Strong fit": "strong", "Good fit": "good", "Partial fit": "potential"}
_INTERN = re.compile(r"(?i)\b(intern|internship|trainee|apprentice)\b")
_ENTRY = {"Internship", "Fresher", "Junior", "Trainee"}

# (section id, title, which jobs, note when empty)
_PLAN = {
    "first_year": [("internships", "Internships", "intern", "No internships matched your skills today. Building one more "
                    "project in the skills below makes more internships a fit.")],
    "second_year": [("internships", "Internships", "intern", "No internships matched your skills today.")],
    "pre_final_year": [("internships", "Internships for next summer", "intern", "No internships matched your skills today."),
                       ("entry", "Graduate roles to aim for", "entry", "No entry-level roles matched yet.")],
    "final_year": [("entry", "Graduate and entry-level roles", "entry", "No entry-level roles matched yet."),
                   ("internships", "Internships", "intern", "No internships matched your skills today.")],
    "fresher": [("entry", "Entry-level roles", "entry", "No entry-level roles matched yet."),
                ("internships", "Internships open to graduates", "intern", "No internships matched today.")],
    "experienced": [("matching", "Roles that match your experience", "full", "No roles matched your experience today."),
                    ("stretch", "Stretch roles", "stretch", "No stretch roles found.")],
    "senior": [("matching", "Senior roles that match", "full", "No senior roles matched today."),
               ("stretch", "Worth a look", "stretch", "Nothing else found.")],
    "career_switcher": [("entry", "Entry roles in your new field", "entry", "No entry roles in the new field matched yet."),
                        ("matching", "Roles that use your current experience", "full", "No roles matched today.")],
    "unknown": [("all", "Recommended jobs", "all", "No jobs matched today.")],
}


def _is_intern(j: dict) -> bool:
    return j.get("level") == "Internship" or j.get("job_type") == "Internship" or bool(_INTERN.search(j.get("title") or ""))


def _annotate(j: dict) -> dict:
    matched, missing = j.get("matched_skills") or [], j.get("missing_skills") or []
    label = _LABEL.get(j.get("fit_label") or "", "low")
    if matched:
        why = f"Your resume shows {', '.join(matched[:4])}" + (f" and {len(matched) - 4} more" if len(matched) > 4 else "") + \
              f" of the {len(matched) + len(missing)} skills this job lists."
    else:
        why = "Picked for the job title; the posting lists no skills your resume shows."
    return {**j, "match_label": label, "why": why, "missing": missing[:8]}


def arrange(out: dict, resume_text: str, stage: str | None = None) -> dict:
    """Adds stage, per-job explanations and stage sections to a recommend() answer. Never raises."""
    try:
        prof = classify(analyze_text(resume_text), confirmed=stage if stage in STAGES else None)
    except Exception:  # noqa: BLE001 - the list still works without a stage
        prof = {"stage": "unknown", "label": STAGES["unknown"], "confident": False, "question": None}
    out = dict(out)
    buckets = {k: [_annotate(j) for j in v] for k, v in (out.get("buckets") or {}).items()}
    out["buckets"] = buckets
    if out.get("profile") is not None:
        out["profile"] = {**out["profile"], "stage": prof["stage"], "stage_label": prof["label"],
                          "stage_confident": prof["confident"], "stage_question": prof.get("question")}
    jobs = buckets.get("strong", []) + buckets.get("good", []) + buckets.get("stretch", [])
    pick = {
        "intern": lambda j: _is_intern(j),
        "entry": lambda j: not _is_intern(j) and (j.get("level") in _ENTRY or j.get("level") is None),
        "full": lambda j: not _is_intern(j) and j["match_label"] in ("strong", "good"),
        "stretch": lambda j: not _is_intern(j) and j["match_label"] not in ("strong", "good"),
        "all": lambda j: True,
    }
    sections, used = [], set()
    for sid, title, rule, empty in _PLAN.get(prof["stage"], _PLAN["unknown"]):
        chosen = [j for j in jobs if j.get("id") not in used and pick[rule](j)]
        used.update(j.get("id") for j in chosen)
        sections.append({"id": sid, "title": title, "jobs": chosen, "note": None if chosen else empty})
    out["sections"] = sections
    return out
