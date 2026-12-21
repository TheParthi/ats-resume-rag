"""
C2 — candidate-aware ranking of saved recruiter/hiring contacts. Pure rules, no provider calls, no AI.

Inputs: the saved contacts (C1), the candidate's career stage from resume intelligence (profile.classify output:
stage, experience months, plus optional skills and target title), and the target job (title, description,
department, and published hiring-team roles when known).

Every point a contact gets comes with a reason and the evidence it rests on. Rules:
- A senior title alone earns nothing; a role earns points only for what it means to THIS candidate and job.
- A contact is tied to a specific job only when there is evidence (their exact address appears in that application's
  emails). A published "recruiter" on a job posting is never presented as being this person.
- Missing resume data is said out loud; the ranking then uses neutral weights instead of guessing a stage.
"""
from __future__ import annotations

import re

from .. import job_tags

TECH_FIELDS = {"Software Engineering", "Data & Analytics", "QA & Testing", "Cybersecurity", "AI / ML", "DevOps & Cloud",
               "Engineering (Core)"}
FRESH = {"first_year", "second_year", "pre_final_year", "final_year", "fresher"}
EXPERIENCED = {"experienced", "senior"}

ROLE_LABEL = {"tech_recruiter": "Technical recruiter", "recruiter": "Recruiter / talent acquisition", "hr": "HR",
              "eng_manager": "Engineering / hiring manager", "team_lead": "Team or tech lead",
              "senior_engineer": "Senior engineer", "engineer": "Engineer", "other": "Other role"}
GROUP = {"tech_recruiter": "Recruiting", "recruiter": "Recruiting", "hr": "Recruiting", "eng_manager": "Hiring",
         "team_lead": "Hiring", "senior_engineer": "Referral", "engineer": "Referral", "other": "Other"}
# Base points by who the candidate is. Senior engineers are referral contacts, not hiring decision makers.
BASE = {
    "fresh": {"tech_recruiter": 44, "recruiter": 40, "hr": 30, "senior_engineer": 22, "team_lead": 20,
              "eng_manager": 16, "engineer": 14, "other": 4},
    "experienced": {"tech_recruiter": 36, "eng_manager": 34, "team_lead": 30, "recruiter": 30, "hr": 22,
                    "senior_engineer": 20, "engineer": 12, "other": 4},
    "unknown": {"tech_recruiter": 36, "recruiter": 33, "eng_manager": 26, "hr": 26, "team_lead": 24,
                "senior_engineer": 22, "engineer": 12, "other": 4},
}
WHY_BASE = {
    "fresh": {"tech_recruiter": "For a fresher, technical recruiters run campus and entry-level hiring for tech roles.",
              "recruiter": "For a fresher, recruiters and talent acquisition are the usual first contact.",
              "hr": "HR handles entry-level hiring at many companies.",
              "senior_engineer": "A senior engineer in your field can refer you (a referral contact, not a recruiter).",
              "team_lead": "A team lead in your field may know about open junior roles.",
              "eng_manager": "Managers rarely hire freshers directly, but can pass a profile on.",
              "engineer": "An engineer in your field can be a referral contact.",
              "other": "Their role isn't related to hiring for this job."},
    "experienced": {"tech_recruiter": "Technical recruiters hire experienced engineers.",
                    "eng_manager": "With experience, the hiring manager for your area is a strong contact.",
                    "team_lead": "Leads in your area often take part in experienced hiring.",
                    "recruiter": "Recruiters handle experienced hiring too.",
                    "hr": "HR is involved but usually not the deciding contact for experienced roles.",
                    "senior_engineer": "A senior engineer in your field can refer you.",
                    "engineer": "An engineer in your field can be a referral contact.",
                    "other": "Their role isn't related to hiring for this job."},
}

_RECRUIT = re.compile(r"(?i)\b(recruit\w*|talent\s+(?:acquisition|partner|sourc\w*|scout)|sourc(?:er|ing)|staffing|"
                      r"campus\s+hiring|hiring\s+(?:partner|specialist|coordinator))\b|\bTA\b")
_TECHY = re.compile(r"(?i)\b(tech\w*|engineering|software|it|developer|product\s+(?:and|&)\s+tech)\b")
_HR = re.compile(r"(?i)\b(hr|h\.r\.|human\s+resources?|people\s+(?:partner|operations|ops|team|lead|manager)|hrbp|"
                 r"chief\s+people|people\s+&\s+culture)\b")
_MANAGER = re.compile(r"(?i)\b(hiring\s+manager|(?:engineering|software|development|technology|tech|platform|data|"
                      r"qa|devops|backend|frontend|product\s+engineering)\s+(?:manager|director|head)|head\s+of\s+"
                      r"(?:engineering|technology|software|data|platform)|(?:vp|vice\s+president)\s*,?\s*(?:of\s+)?"
                      r"engineering|\bcto\b|director\s+of\s+engineering|engineering\s+lead)\b")
_LEAD = re.compile(r"(?i)\b(team\s+lead|tech(?:nical)?\s+lead|lead\s+(?:engineer|developer|sde)|engineering\s+lead)\b")
_SENIOR_ENG = re.compile(r"(?i)\b(senior|sr\.?|staff|principal|lead)\b.*\b(engineer|developer|sde|architect|"
                         r"programmer|scientist|analyst)\b|\bsde\s*(?:ii|iii|2|3)\b|\barchitect\b")
_ENG = re.compile(r"(?i)\b(engineer|developer|sde|programmer|scientist|analyst|architect)\b")


def contact_role(title: str | None, department: str | None, seniority: str | None) -> str:
    t = title or ""
    dept = (department or "").lower()
    if _RECRUIT.search(t):
        return "tech_recruiter" if _TECHY.search(t) else "recruiter"
    if _HR.search(t):
        return "hr"
    if _MANAGER.search(t):
        return "eng_manager"
    if _LEAD.search(t):
        return "team_lead"
    if _SENIOR_ENG.search(t):
        return "senior_engineer"
    if _ENG.search(t):
        return "senior_engineer" if (seniority or "").lower() in ("senior", "executive") else "engineer"
    if not t and dept == "hr":
        return "hr"            # Hunter put them in HR but published no title
    return "other"


def field_of(title: str | None, groups: list[str] | None = None) -> str | None:
    if not title and not groups:
        return None
    f = job_tags._field(title or "", [g for g in (groups or []) if g])
    return None if f in ("Other",) else f


def techs_of(text: str | None) -> set[str]:
    if not text:
        return set()
    return {t.lower() for t in job_tags.technologies(text, [], "", cap=20)}


def stage_bucket(profile: dict | None) -> str:
    stage = (profile or {}).get("stage")
    if stage in FRESH:
        return "fresh"
    if stage in EXPERIENCED:
        return "experienced"
    if stage == "career_switcher":
        months = (profile or {}).get("experience_months") or 0
        return "experienced" if months >= 24 else "fresh"
    return "unknown"


def rank(contacts: list[dict], profile: dict | None, job: dict | None, links: dict[int, str] | None = None) -> dict:
    """contacts: contact_out() rows. profile: classify() output plus optional skills / target_title.
    job: {title, description, department, hiring_team_roles}. links: contact_id -> evidence (C1 job links)."""
    profile, job, links = profile or {}, job or {}, links or {}
    bucket = stage_bucket(profile)
    missing = []
    if not profile.get("stage") or profile.get("stage") == "unknown":
        missing.append("career stage (upload or confirm your resume so Landed knows if you're a fresher or experienced)")
    target_title = job.get("title") or profile.get("target_title")
    if not target_title:
        missing.append("target job title")
    skills = {s.lower() for s in (profile.get("skills") or []) if isinstance(s, str)}
    if not skills:
        missing.append("skills from your resume")
    target_field = field_of(target_title, [job.get("department")] if job.get("department") else None)
    job_techs = techs_of(" ".join(x for x in (job.get("title"), job.get("description")) if x))
    wanted = skills | job_techs
    team_roles = {(r.get("role") or "").lower() for r in (job.get("hiring_team_roles") or []) if isinstance(r, dict)}
    tech_job = target_field in TECH_FIELDS

    out = []
    for c in contacts:
        role = contact_role(c.get("title"), c.get("department"), c.get("seniority"))
        reasons, cautions = [], []
        base = BASE[bucket][role]
        why = (WHY_BASE[bucket][role] if bucket in WHY_BASE else
               "Your career stage is unknown, so roles are weighted between fresher and experienced.")
        reasons.append({"points": base, "text": f"{ROLE_LABEL[role]}. {why}",
                        "evidence": f"Title: {c.get('title') or 'not published'}; department: {c.get('department') or 'not published'}."})
        score = base

        c_field = field_of(c.get("title"), [c["department"]] if c.get("department") and role not in ("hr", "recruiter", "tech_recruiter") else None)
        if role in ("eng_manager", "team_lead", "senior_engineer", "engineer") and target_field:
            if c_field == target_field:
                pts = 10 if bucket == "fresh" else 20       # for a fresher, same-field staff are referral contacts
                score += pts
                reasons.append({"points": pts, "text": f"Works in the same field as the job ({target_field}).",
                                "evidence": f"Their title \u201c{c.get('title')}\u201d vs job \u201c{target_title}\u201d."})
            elif c_field and c_field != target_field:
                score -= 15
                cautions.append(f"Works in {c_field}; the job is in {target_field}.")
                reasons.append({"points": -15, "text": f"Different field ({c_field}) from the job ({target_field}).",
                                "evidence": f"Their title \u201c{c.get('title')}\u201d."})
        if role == "tech_recruiter" and tech_job and target_field:
            score += 8
            reasons.append({"points": 8, "text": f"Technical recruiter and the job is technical ({target_field}).",
                            "evidence": f"Their title \u201c{c.get('title')}\u201d."})
        overlap = sorted(techs_of(c.get("title")) & wanted)
        if overlap:
            pts = min(15, 5 * len(overlap))
            score += pts
            reasons.append({"points": pts, "text": "Their title names technologies you or the job use: " + ", ".join(overlap) + ".",
                            "evidence": f"Title \u201c{c.get('title')}\u201d."})
        if c.get("id") in links:
            score += 25
            reasons.append({"points": 25, "text": "Directly connected to this application.", "evidence": links[c["id"]]})
        elif role in ("recruiter", "tech_recruiter") and "recruiter" in team_roles:
            score += 5
            reasons.append({"points": 5, "text": "The job posting lists a recruiter on its hiring team. This person is a "
                                                 "recruiter at the company; it is NOT confirmed they are that recruiter.",
                            "evidence": "Hiring-team roles published with the posting."})
        st = c.get("email_status")
        if st == "invalid":
            score -= 40
            cautions.append("Hunter marked this address invalid.")
            reasons.append({"points": -40, "text": "Email address marked invalid.", "evidence": "Hunter verification: invalid."})
        elif st == "verified":
            score += 6
            reasons.append({"points": 6, "text": "Email address verified by Hunter (it accepts mail; this doesn't prove "
                                                 "they still work there).", "evidence": f"Verified {c.get('verification_status') or ''}".strip() + "."})
        elif c.get("verification_status") == "accept_all":
            score += 2
            cautions.append("The company's mail server accepts every address, so this one can't be confirmed.")
        if (c.get("email_type") or "") == "generic":
            cautions.append("Shared team address (for example careers@), not a person.")
        out.append({**c, "role": role, "role_label": ROLE_LABEL[role], "group": GROUP[role], "score": max(0, min(100, score)),
                    "reasons": reasons, "cautions": cautions,
                    "job_link": c.get("id") in links})
    out.sort(key=lambda x: (-x["score"], x.get("name") or "", x.get("email") or ""))
    return {"candidate": {"bucket": bucket, "stage": profile.get("stage") or "unknown",
                          "experience_months": profile.get("experience_months"), "target_title": target_title,
                          "target_field": target_field, "skills_used": sorted(skills)[:30]},
            "missing": missing, "contacts": out}
