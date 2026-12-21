"""Final product-quality accuracy audit (C4 + QA, 21 Dec 2026).

Run:  venv/Scripts/python.exe -m tests.eval.product_quality_eval   (from backend/)
Writes tests/eval/product_quality_results.json. Uses a throwaway SQLite file, never the real DB. No network.

Every case below is SYNTHETIC and was written for this audit by hand (not copied from the rules it tests), so it is
manually reviewable. Labels are the author's judgement of the right answer. Small sets: the numbers measure these
cases, not real-world accuracy.
"""
from __future__ import annotations

import json
import os
import pathlib
import re
import sys
import tempfile
import time

TMP = tempfile.mkdtemp(prefix="landed-eval-")
os.environ["LANDED_DB"] = str(pathlib.Path(TMP) / "eval.db")
os.environ.setdefault("OWNER_GOOGLE_SUB", "eval-owner")

# ------------------------------------------------------------------ 1. email classification + extraction
# (from_addr, from_name, subject, body, expected_coarse, expected_company, expected_title)
EMAILS = [
    ("talent@zentrix.com", "Zentrix Talent", "Your application for Backend Engineer", "Hi Priya, thank you for applying to the Backend Engineer role at Zentrix. Our team will review your profile and get back to you.", "received", "Zentrix", "Backend Engineer"),
    ("no-reply@greenhouse.io", "Kovaan Hiring", "Thank you for applying to Kovaan", "We have received your application for Data Analyst and will be in touch if there is a match.", "received", "Kovaan", "Data Analyst"),
    ("careers@orbitlabs.io", "Orbit Labs Careers", "Update on your application - Software Engineer", "Thank you for your interest in Orbit Labs. Unfortunately, we have decided to move forward with other candidates for the Software Engineer position.", "rejection", "Orbit Labs", "Software Engineer"),
    ("hr@nimbuspay.in", "NimbusPay HR", "Application status", "After careful consideration we regret to inform you that you were not selected for the next stage.", "rejection", "NimbusPay", None),
    ("recruiting@fintora.com", "Fintora Recruiting", "Interview invitation: Frontend Developer", "We were impressed by your profile and would like to invite you to an interview for the Frontend Developer role. Please share your availability for next week.", "interview", "Fintora", "Frontend Developer"),
    ("anita.k@meridian.ai", "Anita Kapoor", "Next steps - ML Engineer interview", "Hi, I'd like to schedule a technical interview with our team. Are you free on Thursday at 3 pm?", "interview", "Meridian", "ML Engineer"),
    ("noreply@hackerrank.com", "HackerRank", "Zentrix has invited you to take a coding test", "Zentrix invites you to complete the online assessment for the SDE Intern role within 72 hours.", "assessment", "Zentrix", "SDE Intern"),
    ("assessments@codeforge.dev", "CodeForge on behalf of Trellis", "Online assessment for Trellis", "Please complete the online coding assessment. The test link expires in 3 days.", "assessment", "Trellis", None),
    ("offers@quantica.com", "Quantica People Team", "Offer letter - Associate Software Engineer", "Congratulations! We are pleased to offer you the position of Associate Software Engineer at Quantica.", "offer", "Quantica", "Associate Software Engineer"),
    ("hr@brightlane.co", "Brightlane HR", "Selected for the role", "Congratulations, you have been selected for the Graduate Trainee role. Your offer letter will follow.", "offer", "Brightlane", "Graduate Trainee"),
    ("deals@shopzone.com", "ShopZone", "50% off this weekend only", "Grab the best deals on electronics. Shop now and save big.", "unrelated", None, None),
    ("newsletter@devweekly.io", "Dev Weekly", "This week in JavaScript", "Top articles about React, Node and TypeScript this week.", "unrelated", None, None),
    ("alerts@bank.example.com", "Example Bank", "Your monthly statement is ready", "Your statement for November is now available in net banking.", "unrelated", None, None),
    ("friend@gmail.com", "Karthik", "Dinner on Saturday?", "Hey, are you free for dinner this Saturday at 8?", "unrelated", None, None),
    ("jobs@naukri.com", "Naukri", "Jobs you may like", "Here are 20 new jobs matching your profile: Java Developer, Python Developer and more.", "unrelated", None, None),
    ("people@cobaltworks.com", "Cobalt Works", "We received your application", "Thanks for applying for the QA Engineer position at Cobalt Works. We'll review it shortly.", "received", "Cobalt Works", "QA Engineer"),
    ("talent@vertexhealth.com", "Vertex Health Talent", "Regarding your application for Business Analyst", "We appreciate your time, but we will not be moving forward with your application at this time.", "rejection", "Vertex Health", "Business Analyst"),
    ("recruiter@solaris.tech", "Meena from Solaris", "Quick question about your notice period", "Could you share your current notice period and expected salary so we can proceed?", "info", "Solaris", None),
    ("hiring@arcadia.io", "Arcadia Hiring", "Please share your updated resume", "Could you please send your latest resume and transcripts for the Data Engineer role?", "info", "Arcadia", "Data Engineer"),
    ("no-reply@lever.co", "Pinnacle", "Thanks for applying to Pinnacle", "Your application for DevOps Engineer has been received.", "received", "Pinnacle", "DevOps Engineer"),
    ("talent@harbor.dev", "Harbor Talent", "Interview confirmed", "Your interview for the Platform Engineer role is confirmed for Monday 10 am. The meeting link is below.", "interview", "Harbor", "Platform Engineer"),
    ("noreply@linkedin.com", "LinkedIn", "Your application was sent to Acme", "Your application was sent to Acme for the role Product Analyst.", "received", "Acme", "Product Analyst"),
    ("updates@medium.com", "Medium Daily Digest", "Stories for you", "Ten things I learned building a startup.", "unrelated", None, None),
    ("careers@lumen.edu", "Lumen University", "Exam results published", "Your semester results are now available on the student portal.", "unrelated", None, None),
]
COARSE = {"rejection": "rejection", "interview_invitation": "interview", "interview_scheduling": "interview",
          "online_assessment": "assessment", "technical_assessment": "assessment", "application_received": "received",
          "application_under_review": "received", "applied_confirmation": "received", "offer": "offer",
          "info_request": "info", "recruiter_followup": "info", "unrelated": "unrelated", "uncertain": "uncertain",
          "general_update": "general", "reply_to_you": "info"}

# ------------------------------------------------------------------ 2. domain matching
DOMAINS = [  # input, expected normalize_domain(), expected usable?
    ("https://www.freshworks.com/careers", "freshworks.com", True), ("jobs.zoho.com", "zoho.com", True),
    ("Infosys.COM", "infosys.com", True), ("tcs.co.in", "tcs.co.in", True), ("careers.tcs.co.in", "tcs.co.in", True),
    ("http://amazon.jobs/en", "amazon.jobs", True), ("gmail.com", "gmail.com", False), ("yahoo.co.in", "yahoo.co.in", False),
    ("boards.greenhouse.io", "greenhouse.io", False), ("jobs.lever.co", "lever.co", False), ("wd5.myworkdayjobs.com", "myworkdayjobs.com", False),
    ("naukri.com", "naukri.com", False), ("linkedin.com", "linkedin.com", False), ("not a domain", None, None),
    ("", None, None), ("a@b", None, None), ("swiggy.in", "swiggy.in", True), ("razorpay.com/", "razorpay.com", True),
    ("mail.google.com", "google.com", False), ("hackerrank.com", "hackerrank.com", False),
]

# ------------------------------------------------------------------ 3. ranking: (stage, job title, better contact, worse contact)
def C(title, dept=None, status="verified", cid=0):
    return {"id": cid, "title": title, "department": dept, "seniority": None, "email_status": status,
            "verification_status": None, "email_type": "personal", "name": title, "email": f"{cid}@x.com"}
RANK_PAIRS = [
    ("fresher", "Python Developer", C("Technical Recruiter", "hr"), C("Director of Sales", "sales")),
    ("fresher", "Python Developer", C("Campus Recruiter", "hr"), C("Engineering Manager", "management")),
    ("fresher", "Java Developer", C("Talent Acquisition Specialist", "hr"), C("Senior Java Developer", "it")),
    ("fresher", "Data Analyst", C("HR Manager", "hr"), C("Head of Marketing", "marketing")),
    ("experienced", "Backend Engineer", C("Engineering Manager", "management"), C("HR Business Partner", "hr")),
    ("experienced", "Backend Engineer", C("Technical Recruiter", "hr"), C("Office Administrator", "management")),
    ("experienced", "Java Developer", C("Senior Java Developer", "it"), C("Senior Sales Engineer", "sales")),
    ("experienced", "Frontend Developer", C("Frontend Team Lead", "it"), C("Data Engineering Lead", "it")),
    ("senior", "Engineering Manager", C("Director of Engineering", "management"), C("Recruitment Coordinator", "hr")),
    ("fresher", "Python Developer", C("Technical Recruiter", "hr", "verified"), C("Technical Recruiter", "hr", "invalid")),
    ("experienced", "DevOps Engineer", C("Senior DevOps Engineer", "it"), C("Senior Accountant", "finance")),
    ("fresher", "Software Engineer", C("Senior Software Engineer", "it"), C("Marketing Intern", "marketing")),
]

# ------------------------------------------------------------------ 4. draft resumes
FRESHER = """Ananya Iyer
ananya.iyer@example.com | Chennai
EDUCATION
B.Tech in Computer Science, Anna University, 2022 - 2026
SKILLS
Python, Java, SQL, React
PROJECTS
Built a campus placement tracker in Python and Flask with 300 student users
"""
EXPERIENCED = """Rahul Menon
rahul.menon@example.com | Bengaluru
EXPERIENCE
Senior Software Engineer, Zentrix Systems
Jan 2019 - Present
- Led a team of 4 building Java microservices
Software Engineer, Orbit Labs
Jun 2016 - Dec 2018
- Built REST APIs in Java and Spring
SKILLS
Java, Spring, Kubernetes, SQL
EDUCATION
B.E. in Electronics, VIT, 2012 - 2016
"""
ANALYST = """Divya Raman
divya.raman@example.com | Hyderabad
EXPERIENCE
Data Analyst, Brightlane Retail
Mar 2023 - Present
- Built Power BI dashboards used by 40 store managers
SKILLS
SQL, Power BI, Excel, Python
EDUCATION
B.Com, Osmania University, 2019 - 2022
"""


def prf(tp, fp, fn):
    p = tp / (tp + fp) if tp + fp else None
    r = tp / (tp + fn) if tp + fn else None
    f = 2 * p * r / (p + r) if p and r else (0.0 if p == 0 or r == 0 else None)
    return {"tp": tp, "fp": fp, "fn": fn, "precision": None if p is None else round(p, 3),
            "recall": None if r is None else round(r, 3), "f1": None if f is None else round(f, 3)}


def main() -> dict:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))
    import app.main  # noqa: F401  (migrates the throwaway DB)
    from app.models import build
    from app.saas import contact_compose, contact_rank, contacts, db, inbox
    out: dict = {"generated_at": time.strftime("%Y-%m-%d %H:%M:%S"), "note": __doc__.strip().splitlines()[0]}
    wrong: list[dict] = []

    # 1. classification, company, title
    classes = sorted({e[4] for e in EMAILS})
    preds = []
    for frm, name, subj, body, exp, co, ti in EMAILS:
        res = inbox.classify({"subject": subj, "body_text": body, "from_addr": frm, "from_name": name, "sent": False}, [])
        got = COARSE.get(res["category"], res["category"]) if res["job_related"] else "unrelated"
        preds.append(got)
        if got != exp:
            wrong.append({"check": "email class", "subject": subj, "expected": exp, "got": got, "raw": res["category"]})
    per = {}
    for k in classes:
        tp = sum(1 for e, p in zip(EMAILS, preds) if e[4] == k and p == k)
        fp = sum(1 for e, p in zip(EMAILS, preds) if e[4] != k and p == k)
        fn = sum(1 for e, p in zip(EMAILS, preds) if e[4] == k and p != k)
        per[k] = prf(tp, fp, fn)
    job_tp = sum(1 for e, p in zip(EMAILS, preds) if e[4] != "unrelated" and p != "unrelated")
    job_fp = sum(1 for e, p in zip(EMAILS, preds) if e[4] == "unrelated" and p != "unrelated")
    job_fn = sum(1 for e, p in zip(EMAILS, preds) if e[4] != "unrelated" and p == "unrelated")
    out["email_classification"] = {"cases": len(EMAILS), "correct": sum(1 for e, p in zip(EMAILS, preds) if e[4] == p),
                                   "uncertain_abstentions": preds.count("uncertain"),
                                   "job_related_vs_unrelated": prf(job_tp, job_fp, job_fn), "per_class": per}
    co_cases = [e for e in EMAILS if e[5]]
    co_ok = ti_ok = 0
    ti_cases = [e for e in EMAILS if e[6]]
    co_fp = ti_fp = 0
    for frm, name, subj, body, exp, co, ti in EMAILS:
        got_co = inbox.company_of(subj, body, name, frm)
        if co:
            if got_co and got_co.lower() == co.lower():
                co_ok += 1
            else:
                wrong.append({"check": "company", "subject": subj, "expected": co, "got": got_co})
        got_ti = inbox.title_of(subj, body, got_co)
        if ti:
            if got_ti and got_ti.lower() == ti.lower():
                ti_ok += 1
            else:
                wrong.append({"check": "job title", "subject": subj, "expected": ti, "got": got_ti})
        elif got_ti and exp != "unrelated":
            ti_fp += 1
            wrong.append({"check": "job title (none expected)", "subject": subj, "expected": None, "got": got_ti})
    out["company_extraction"] = {"cases": len(co_cases), "exact_correct": co_ok, "accuracy": round(co_ok / len(co_cases), 3)}
    out["title_extraction"] = {"cases_with_title": len(ti_cases), "exact_correct": ti_ok, "accuracy": round(ti_ok / len(ti_cases), 3),
                               "titles_invented_where_none_stated": ti_fp}

    # 2. domains
    ok = 0
    for raw, exp, usable in DOMAINS:
        got = contacts.normalize_domain(raw)
        got_ok = None if got is None else contacts.unusable(got) is None
        if got == exp and got_ok == usable:
            ok += 1
        else:
            wrong.append({"check": "domain", "input": raw, "expected": [exp, usable], "got": [got, got_ok]})
    out["domain_matching"] = {"cases": len(DOMAINS), "correct": ok, "accuracy": round(ok / len(DOMAINS), 3)}

    # 3. dedupe (throwaway DB)
    from app.saas import google
    u, _ = google.upsert_user({"sub": "eval-owner", "email": "eval@example.org", "email_verified": True, "name": "Eval", "picture": None}, "127.0.0.1")
    cid = contacts.upsert_company(u["id"], "kovaan.com", "Kovaan", "typed", None)
    P = lambda e, f="A", l="B", pos="Recruiter": {"email": e, "first_name": f, "last_name": l, "position": pos, "department": "hr",
                                                  "seniority": None, "type": "personal", "confidence": 90, "linkedin": None,
                                                  "verification_status": "valid", "verification_date": None, "sources": ["https://kovaan.com/a"]}
    dedupe = [  # (batch, expected distinct contacts after it)
        ([P("asha@kovaan.com")], 1),
        ([P("ASHA@Kovaan.com ")], 1),                          # same address, other case/space -> same person
        ([P("asha.rao@kovaan.com", "A", "B")], 2),             # same name, different address -> NOT merged
        ([P("x@other.com")], 2),                               # other domain -> not stored for this company
        ([], 2),                                               # an empty later search deletes nothing
        ([P("ravi@kovaan.com"), P("ravi@kovaan.com")], 3),     # duplicate inside one batch
    ]
    dok = 0
    for batch, exp in dedupe:
        contacts.store_people(u["id"], cid, "kovaan.com", batch, "recruiting")
        n = db.scalar("SELECT COUNT(*) FROM contacts WHERE user_id = ?", (u["id"],))
        if n == exp:
            dok += 1
        else:
            wrong.append({"check": "dedupe", "batch": [p["email"] for p in batch], "expected": exp, "got": n})
    out["contact_dedupe"] = {"cases": len(dedupe), "correct": dok, "accuracy": round(dok / len(dedupe), 3)}

    # 4. ranking pairs
    rok = 0
    for i, (stage, title, a, b) in enumerate(RANK_PAIRS):
        a, b = {**a, "id": 1}, {**b, "id": 2}
        res = contact_rank.rank([a, b], {"stage": stage, "experience_months": 0 if stage == "fresher" else 60}, {"title": title})
        s = {c["id"]: c["score"] for c in res["contacts"]}
        if s[1] > s[2]:
            rok += 1
        else:
            wrong.append({"check": "ranking", "stage": stage, "job": title, "better": a["title"], "worse": b["title"], "scores": [s[1], s[2]]})
    out["ranking_pairs"] = {"cases": len(RANK_PAIRS), "correct_order": rok, "accuracy": round(rok / len(RANK_PAIRS), 3)}

    # 5. drafts: factual support of every capitalised word and every number
    def words(t):
        return {w.lower().rstrip(".") for w in re.findall(r"[A-Za-z][A-Za-z.+#-]{1,}", t)}
    template = words("Hi Hello My I'm I'd If Could Would Thank Best Regards Introduction Advice Openings One Most "
                     "Your name One line about your background the role you're interested in")
    people = [C("Technical Recruiter", "hr", cid=1), C("Engineering Manager", "management", cid=2), C("Senior Software Engineer", "it", cid=3),
              C("Talent Partner", "hr", "invalid", cid=4)]
    drafts = claims = unsupported_n = 0
    for text in (FRESHER, EXPERIENCED, ANALYST, None):
        doc = build(text) if text else None
        facts = contact_compose.candidate_facts(doc)
        for p in people:
            row = {**p, "name": "Asha Rao", "first_name": "Asha", "company_name": "Kovaan", "company_domain": "kovaan.com",
                   "source_urls": ["https://kovaan.com/team"], "linkedin_url": None}
            for title in ("Python Developer", None):
                d = contact_compose.compose(row, facts, {"title": title, "source": "eval"})
                drafts += 1
                allowed = words(text or "") | words(p["title"]) | words(title or "") | {"asha", "kovaan"} | template
                caps = {w.rstrip(".") for w in re.findall(r"\b[A-Z][A-Za-z.+#-]{1,}", d["subject"] + " " + d["body"])}
                nums = set(re.findall(r"\d+", d["subject"] + " " + d["body"]))
                claims += len(caps) + len(nums)
                bad = [w for w in caps if w.lower() not in allowed]
                # numbers: only year counts derived from resume dates are allowed
                bad += [n for n in nums if n not in (text or "") and not re.search(rf"about {n} year", d["body"])]
                if bad:
                    unsupported_n += len(bad)
                    wrong.append({"check": "draft unsupported", "resume": (text or "none").split("\n")[0], "to": p["title"], "job": title, "words": bad})
                if text is None and "[[" not in d["body"]:
                    wrong.append({"check": "draft without resume has no gap", "to": p["title"]})
    out["draft_factual_support"] = {"drafts": drafts, "checked_claims (capitalised words + numbers)": claims,
                                    "unsupported_claims": unsupported_n}
    out["incorrect_results"] = wrong
    return out


if __name__ == "__main__":
    res = main()
    p = pathlib.Path(__file__).with_name("product_quality_results.json")
    p.write_text(json.dumps(res, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in res.items() if k != "incorrect_results"}, indent=1))
    print("INCORRECT:", len(res["incorrect_results"]))
    for w in res["incorrect_results"]:
        print(" ", w)
