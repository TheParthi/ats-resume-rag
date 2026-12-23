"""
C4: a personalised first email to a saved contact, built ONLY from facts Landed holds.

- No AI and no provider call: every sentence comes from a template filled with a fact that has a named source
  (the stored Hunter contact, your resume's own lines, or your application). Same input, same draft.
- A fact that is missing is never guessed. It becomes a [[ ... ]] gap, and Phase 7 refuses to approve a draft that
  still has a gap, so it can't be sent until you fill it in or delete it.
- This only proposes text. Saving it uses the existing Phase 7 endpoint (POST /me/outreach/drafts), which keeps
  every safeguard: approval fingerprint, 15-minute expiry, typed recipient confirmation, cooldown, daily cap,
  unknown-result protection and the owner's global send switch (off).
"""
from __future__ import annotations

from ..models import ResumeDocument, details, rebuild
from ..profile import classify
from ..resume.structure import analyze_text
from . import contact_rank

FRESH_STAGES = contact_rank.FRESH

import re  # noqa: E402

# Tools and platforms that read oddly as "skills" in a cover note (still fine on the resume itself).
NOT_A_SKILL = {"github", "git", "gitlab", "bitbucket", "vs code", "vscode", "visual studio code", "jira", "postman",
               "ms office", "microsoft office", "ms word", "word", "powerpoint", "notion", "slack", "trello"}
LINK_WORDS = {"live", "github", "demo", "link", "code", "repo", "website", "site", "url", "source"}
URL_RE = re.compile(r"(?<![\w.@/-])(?:https?://)?(?:www\.)?(?:linkedin\.com/in/[\w-]+|github\.com/[\w.-]+|[\w-]+\.(?:dev|me|io|app|vercel\.app|netlify\.app|github\.io)(?:/[\w./-]*)?)(?![\w@-])", re.I)


def _whole_url(t: str) -> bool:
    m = URL_RE.search(t)
    return bool(m) and m.group(0) == t


def _balanced(t: str) -> str:
    """Drop an unclosed '(...' tail ("Dendo (startup" -> "Dendo") and stray spaces."""
    t = re.sub(r"\s+", " ", t or "").strip(" ,;-|")
    while t.count("(") > t.count(")"):
        t = t[: t.rfind("(")].strip(" ,;-|")
    return t


def nice_name(n: str | None) -> str | None:
    """'PARTHIBAN GUNASEKARAN' -> 'Parthiban Gunasekaran'; mixed case is left as written."""
    if not n:
        return n
    return " ".join(w.capitalize() for w in n.split()) if n.isupper() else n


def project_phrase(raw: str) -> str:
    """A resume project header -> one readable phrase.
    'Landed, AI Resume and Job Search App   FastAPI, React, RAG, AWS | Live | GitHub'
      -> 'Landed, an AI Resume and Job Search App (FastAPI, React, RAG, AWS)'"""
    parts = [p.strip() for p in re.split(r"\s*[|•]\s*", raw) if p.strip()]
    parts = [p for p in parts if p.lower() not in LINK_WORDS and not _whole_url(p)]
    if not parts:
        return ""
    head = parts[0]
    bits = re.split(r"\s{2,}|\s[–—-]\s|\t", head, maxsplit=1)
    title, stack = bits[0].strip(" ,"), (bits[1].strip(" ,") if len(bits) > 1 else "")
    if stack and "," not in stack and len(stack.split()) > 1:      # "NexaRide – Ride hailing app": a description
        title, stack = f"{title}, {stack[0].lower() + stack[1:]}", ""
    if not stack and len(parts) > 1 and "," in parts[1]:
        stack = parts[1]
    m = re.match(r"^([^,]{2,40}),\s*(.+)$", title)
    if m and not re.match(r"(?i)^(an?|the)\s", m.group(2)):
        art = "an" if m.group(2)[:1].lower() in "aeiou" else "a"
        title = f"{m.group(1)}, {art} {m.group(2)}"
    return _balanced(f"{title} ({stack})" if stack else title)


def resume_links(doc) -> list[dict]:
    """LinkedIn / GitHub / portfolio links written in the resume (never invented)."""
    found, seen = [], set()
    for raw in list(getattr(doc, "links", []) or []) + URL_RE.findall(doc.text()):
        u = raw.strip().rstrip(".,;)")
        key = re.sub(r"^(https?://)?(www\.)?", "", u.lower()).rstrip("/")
        if not key or key in seen or "@" in key:
            continue
        if not URL_RE.search(u):
            continue
        seen.add(key)
        label = "LinkedIn" if "linkedin.com" in key else "GitHub" if "github.com" in key and "github.io" not in key else "Portfolio"
        found.append({"label": label, "url": u if u.startswith("http") else "https://" + u})
    order = {"LinkedIn": 0, "GitHub": 1, "Portfolio": 2}
    return sorted(found, key=lambda x: order[x["label"]])[:4]


def _join(items: list[str]) -> str:
    items = [i for i in items if i]
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1] if items else ""


def candidate_facts(doc: ResumeDocument | None) -> dict:
    """What the resume itself says. Each value keeps the line it came from."""
    if doc is None:
        return {"present": False}
    doc = rebuild(doc)
    prof = classify(analyze_text(doc.text()))
    d = details(doc)
    lines = {l.n: l.text for l in doc.lines}
    projects = []
    for sec, nums in doc.other_sections.items():
        if "project" in sec.lower():
            for n in nums:
                t = lines.get(n, "").strip(" -•*\t")
                if len(t) >= 12 and not t.lower().startswith("project"):
                    phrase = project_phrase(t)
                    if len(phrase) >= 8:
                        projects.append({"text": phrase[:160], "line": n})
                if len(projects) >= 2:
                    break
    return {
        "present": True,
        "name": nice_name(d.get("name") or None),
        "links": resume_links(doc),
        "name_line": (doc.contact.get("name").lines[0] if doc.contact.get("name") and doc.contact["name"].lines else None),
        "stage": prof.get("stage"), "stage_label": prof.get("label"), "experience_months": prof.get("experience_months") or 0,
        "jobs": [{"role": _balanced(j.role), "company": _balanced(j.company), "line": (j.lines[0] if j.lines else None)}
                 for j in doc.experience[:3]],
        # the resume's own words for the degree (the part before the first comma), not Landed's normalised label
        "education": [{"degree": _balanced((lines.get(e.line, "").split(",")[0].strip() or e.degree)[:80]), "line": e.line}
                      for e in doc.education[:2]],
        "skills": [{"name": s.name, "used_in_work": s.used_in_work, "line": (s.lines[0] if s.lines else None)} for s in doc.skills],
        "projects": projects,
    }


def compose(contact: dict, cand: dict, job: dict) -> dict:
    """contact: contact_out() row. cand: candidate_facts(). job: {title, source}. Returns the proposal."""
    role = contact_rank.contact_role(contact.get("title"), contact.get("department"), contact.get("seniority"))
    group = contact_rank.GROUP[role]
    company = contact.get("company_name") or contact.get("company_domain")
    used, missing, warnings = [], [], []

    def fact(label, value, source):
        used.append({"label": label, "value": value, "source": source})

    fact("Recipient", contact["email"], f"Saved contact record ({len(contact.get('source_urls') or [])} public source page(s))")
    if contact.get("name"):
        fact("Recipient name", contact["name"], "Saved contact record")
    if contact.get("title"):
        fact("Recipient title", contact["title"], "Saved contact record")
    fact("Company", company, "Saved contact record (company domain " + contact.get("company_domain", "") + ")")

    st = contact.get("email_status")
    if st == "invalid":
        warnings.append("This address was marked invalid. An email to it will probably bounce.")
    elif st != "verified":
        warnings.append("This address isn't verified. It was found on public pages but may not receive mail.")
    if contact.get("verification_status") == "accept_all":
        warnings.append("The company's mail server accepts every address, so this one can't be confirmed.")
    if (contact.get("email_type") or "") == "generic":
        warnings.append("This is a shared team address (for example careers@), not one person.")
    if group == "Other":
        warnings.append("This person's title isn't a recruiting, hiring or engineering role, so they may not be the right contact.")

    # --- candidate facts (never invented) ---
    present = cand.get("present")
    if not present:
        missing.append("resume (add one so the email can describe you; until then it has gaps to fill in)")
    name = cand.get("name") if present else None
    if name:
        fact("Your name", name, f"Your resume, line {cand['name_line'] + 1}" if cand.get("name_line") is not None else "Your resume")
    else:
        missing.append("your name")
    stage = cand.get("stage") if present else None
    fresh = stage in FRESH_STAGES or (stage == "career_switcher" and (cand.get("experience_months") or 0) < 24)
    jobs = cand.get("jobs") or []
    years = (cand.get("experience_months") or 0) // 12

    title = (job or {}).get("title")
    if title:
        fact("Target role", title, (job or {}).get("source") or "Typed by you")
    else:
        missing.append("target job (pick an application or type the role so the email can name it)")

    job_techs = contact_rank.techs_of(title)
    skills = [s for s in (cand.get("skills") or []) if s["name"].strip().lower() not in NOT_A_SKILL]
    match = [s for s in skills if s["name"].lower() in job_techs]
    pick = (match or [s for s in skills if s["used_in_work"]] or skills)[:3]
    for s in pick:
        fact("Skill", s["name"], f"Your resume, line {s['line'] + 1}" if s.get("line") is not None else "Your resume")

    # --- the email ---
    first = contact.get("first_name") or (contact.get("name") or "").split(" ")[0] or None
    greet = f"Hi {first}," if first else "Hello,"
    me = name or "[[Your name]]"
    intro: list[str] = []
    if not present:
        intro.append(f"My name is {me}. [[One line about your background]]")
    elif fresh:
        edu = (cand.get("education") or [None])[0]
        if edu:
            fact("Education", edu["degree"], f"Your resume, line {edu['line'] + 1}")
            intro.append(f"I'm {me}, an early-career {edu['degree']} graduate.")
        else:
            intro.append(f"I'm {me}, an early-career software candidate.")
        if jobs:
            j = jobs[0]
            fact("Recent role", f"{j['role']} at {j['company']}", f"Your resume, line {j['line'] + 1}" if j.get("line") is not None else "Your resume")
            intro.append(f"Most recently I worked as a {j['role']} at {j['company']}.")
        proj = (cand.get("projects") or [None])[0]
        if proj:
            fact("Project", proj["text"], f"Your resume, line {proj['line'] + 1}")
            intro.append(f"I also built {proj['text'].rstrip('.')}.")
    else:
        if jobs:
            j = jobs[0]
            fact("Recent role", f"{j['role']} at {j['company']}", f"Your resume, line {j['line'] + 1}" if j.get("line") is not None else "Your resume")
            span = f" and have about {years} year{'s' if years != 1 else ''} of experience" if years >= 1 else ""
            if years >= 1:
                fact("Experience", f"about {years} year(s)", "Counted from the job dates in your resume")
            intro.append(f"My name is {me}. I most recently worked as {j['role']} at {j['company']}{span}.")
        else:
            intro.append(f"My name is {me}.")
    if pick:
        intro.append(f"I work mainly with {_join([s['name'] for s in pick])}.")

    role_txt = f"the {title} role" if title else "[[the role you're interested in]]"
    if group == "Recruiting":
        subject = f"{title} at {company}" if title else f"Openings at {company}"
        ask = (f"I'm interested in {role_txt} at {company}. Would you be the right person to speak to about it, "
               "or could you point me to whoever is?") if title else (
               f"Could you let me know whether {company} has openings that fit this background?")
    elif group == "Hiring":
        subject = f"Introduction: {title}" if title else f"Introduction from {me}"
        ask = (f"I'm reaching out about {role_txt} at {company}. If my background looks relevant, "
               "I'd welcome a short conversation.")
    else:   # Referral / Other: guidance first; never assume they can refer
        subject = f"Advice about {title} at {company}" if title else f"Advice about roles at {company}"
        ask = (f"I'd be grateful for any advice about applying for {role_txt} at {company}. "
               "If you think my background is a fit and you're comfortable doing so, would you consider referring me? "
               "I completely understand if that isn't possible.")
    links = cand.get("links") or [] if present else []
    for l in links:
        fact(l["label"], l["url"], "Your resume")
    link_block = "\n".join(f"{l['label']}: {l['url']}" for l in links)
    close = "I've attached my resume for reference. Thank you for your time." if (job or {}).get("attachment") else \
        "I'd be happy to share my resume. Thank you for your time."
    body = "\n\n".join(x for x in [greet, " ".join(intro), ask, close, link_block, f"Best regards,\n{me}"] if x)
    return {"to_addr": contact["email"], "subject": subject[:300], "body": body, "contact_role": contact_rank.ROLE_LABEL[role],
            "group": group, "candidate_stage": stage or "unknown", "used": used, "missing": missing, "warnings": warnings,
            "has_gaps": "[[" in subject + body}
