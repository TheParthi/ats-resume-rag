"""
Phase 5 evaluation: labelled, synthetic cases for the parts the corpus evaluation doesn't cover.

  1. Skill detection under adversarial wording (Java vs JavaScript, R, Go, SQL inside a company name,
     React vs React Native, AWS vs Azure, ...). Label = should the requirement count as present in the resume
     (MATCHED or UNVERIFIED) or not (MISSING).
  2. Must-have vs preferred classification of job description lines.
  3. Career-stage classification from resume evidence (never age).
  4. Evidence strength: "used in work" vs "only listed" vs "missing".

Rules only (no AI), so the numbers are reproducible. Every case is synthetic; no real person's resume.
Run:  venv/Scripts/python.exe -m tests.eval.phase5_eval   (prints a table, writes tests/eval/phase5_results.json)
"""
from __future__ import annotations

import json
import os
import sys
from datetime import date

from app.matching import analyze, requirements
from app.profile import classify
from app.resume.structure import analyze_text

HERE = os.path.dirname(__file__)
TODAY = date(2026, 12, 5)


def _resume(skills: str = "", work: str = "", company: str = "Example Labs", summary: str = "", role: str = "Software Engineer",
            edu: str = "B.Tech in Computer Science, Example University, 2019 - 2023") -> str:
    return (f"Asha Verma\nasha.verma@example.com | +91 90000 00000 | Chennai\n\nSummary\n{summary or 'Engineer who ships reliable software.'}\n\n"
            f"Experience\n{role}, {company}   Jan 2023 - Present\n• {work or 'Built internal tools used by the support team.'}\n"
            "• Reviewed code and wrote documentation for new joiners.\n\n"
            f"Skills\n{skills or 'Git, Linux'}\n\nEducation\n{edu}\n")


# (id, resume kwargs, requirement as the JD writes it, expected present?)
SKILL_CASES = [
    ("java-vs-javascript-1", dict(skills="JavaScript, HTML, CSS"), "Java", False),
    ("java-vs-javascript-2", dict(skills="Java, Spring Boot"), "JavaScript", False),
    ("java-real", dict(work="Built REST services in Java and Spring Boot."), "Java", True),
    ("javascript-real", dict(work="Wrote the checkout page in JavaScript."), "JavaScript", True),
    ("r-in-sentence", dict(work="Read reports and wrote R&D summaries for the team."), "R", False),
    ("r-language", dict(skills="R, Python, SQL"), "R", True),
    ("r-letter-initial", dict(summary="Asha R. builds data pipelines."), "R", False),
    ("go-verb", dict(work="Helped the team go live with the new billing release."), "Go", False),
    ("go-language", dict(work="Wrote microservices in Go (Golang) with gRPC."), "Go", True),
    ("golang-alias", dict(skills="Golang, Docker"), "Go", True),
    ("sql-in-company", dict(company="MySQL Cafe Pvt Ltd", work="Served customers and managed the cash counter."), "SQL", False),
    ("sql-real", dict(work="Wrote SQL queries to reconcile monthly invoices."), "SQL", True),
    ("react-native-not-react", dict(skills="React Native, Expo"), "React", False),
    ("react-not-react-native", dict(skills="React, Redux"), "React Native", False),
    ("react-real", dict(work="Built dashboards in React and TypeScript."), "React", True),
    ("aws-vs-azure", dict(work="Deployed services on Azure App Service."), "AWS", False),
    ("azure-vs-aws", dict(work="Deployed services on AWS Lambda."), "Azure", False),
    ("aws-real", dict(work="Moved storage to AWS S3 and set up CloudFront."), "AWS", True),
    ("c-vs-csharp", dict(skills="C#, .NET"), "C++", False),
    ("csharp-real", dict(work="Wrote Windows services in C# on .NET 6."), "C#", True),
    ("excel-word", dict(work="Helped the team excel at onboarding new clients."), "Excel", False),
    ("excel-real", dict(work="Built Excel models with pivot tables for sales."), "Excel", True),
    ("spring-season", dict(work="Led the spring hiring drive for interns."), "Spring Boot", False),
    ("node-real", dict(work="Built APIs with Node.js and Express."), "Node.js", True),
    ("docker-real", dict(skills="Docker, Kubernetes"), "Docker", True),
    ("kubernetes-missing", dict(skills="Docker"), "Kubernetes", False),
    ("swift-adjective", dict(work="Gave swift responses to customer tickets."), "Swift", False),
    ("rust-word", dict(work="Removed rust from the machine parts during maintenance."), "Rust", False),
    ("python-real", dict(work="Automated reports with Python and pandas."), "Python", True),
    ("power-bi-real", dict(work="Built Power BI dashboards for the finance team."), "Power BI", True),
]

# Held-out: written after the engine fixes for the cases above and NOT used to tune anything. Results are reported
# as measured on the first run; do not edit the engine to make these pass without moving them into SKILL_CASES.
HOLDOUT_SKILL_CASES = [
    ("ho-scala-company", dict(company="Scala Foods", work="Packed and shipped online orders."), "Scala", False),
    ("ho-spark-word", dict(work="Brought a spark of energy to campus events."), "Spark", False),
    ("ho-spark-real", dict(work="Wrote Spark jobs to aggregate clickstream data."), "Spark", True),
    ("ho-ruby-name", dict(summary="Mentored by Ruby Thomas on design reviews."), "Ruby", False),
    ("ho-dart-word", dict(work="Organised the office dart tournament."), "Dart", False),
    ("ho-flutter-real", dict(work="Shipped two Flutter apps written in Dart."), "Dart", True),
    ("ho-typescript-implies-js", dict(work="Built the admin panel in TypeScript."), "JavaScript", True),
    ("ho-postgres-alias", dict(work="Tuned slow Postgres queries for reporting."), "PostgreSQL", True),
    ("ho-mysql-vs-postgres", dict(work="Maintained MySQL replicas."), "PostgreSQL", False),
    ("ho-gcp-vs-aws", dict(work="Ran batch jobs on Google Cloud Platform."), "AWS", False),
    ("ho-k8s-alias", dict(work="Deployed services to K8s with Helm charts."), "Kubernetes", True),
    ("ho-c-language", dict(skills="C, Embedded C, Arduino"), "C", True),
    ("ho-c-grade", dict(summary="Scored grade C in one elective and A in the rest."), "C", False),
    ("ho-tableau-missing", dict(work="Built Power BI dashboards."), "Tableau", False),
    ("ho-sas-word", dict(work="Handled SAS tokens for Azure storage access."), "SAS", False),
    ("ho-tally-word", dict(work="Kept a daily tally of support tickets."), "Tally", False),
    ("ho-tally-real", dict(skills="Tally ERP 9, GST filing"), "Tally", True),
    ("ho-angular-vs-react", dict(work="Built forms in Angular."), "React", False),
    ("ho-nextjs-implies-react", dict(work="Built the marketing site in Next.js."), "React", True),
    ("ho-hive-word", dict(work="The office was a hive of activity during launches."), "Hive", False),
]

# (id, JD text, requirement text (lower-case substring), expected "must"|"nice")
PRIORITY_CASES = [
    ("must-header", "Requirements:\n- Python\n- SQL\n\nNice to have:\n- Airflow", "python", "must"),
    ("must-header-2", "Requirements:\n- Python\n- SQL\n\nNice to have:\n- Airflow", "sql", "must"),
    ("nice-header", "Requirements:\n- Python\n- SQL\n\nNice to have:\n- Airflow", "airflow", "nice"),
    ("inline-plus", "You know Java well. Kubernetes is a plus.", "kubernetes", "nice"),
    ("inline-must", "You must know Java. Kubernetes is a plus.", "java", "must"),
    ("preferred-word", "Must have: React\nPreferred: TypeScript", "typescript", "nice"),
    ("good-to-have", "Mandatory: Excel\nGood to have: Power BI", "power bi", "nice"),
    ("mandatory", "Mandatory: Excel\nGood to have: Power BI", "excel", "must"),
    ("years-must", "Required: 3+ years of experience with Go", "years", "must"),
    ("degree-preferred", "Preferred: Master's degree in Statistics", "degree", "nice"),
    ("bonus", "Required skills: Docker\nBonus: Terraform", "docker", "must"),
    ("desirable", "Essential: SQL\nDesirable: dbt", "dbt", "nice"),
]

# (id, resume text, expected stage)
STAGE_CASES = [
    ("first-year", "Ravi Kumar\nravi@example.com\n\nEducation\nB.Tech in Computer Science, Example Institute, 2026 - 2030\n\n"
                   "Projects\n• Built a calculator app in Python\n\nSkills\nPython, C", "first_year"),
    ("second-year", "Ravi Kumar\nravi@example.com\n\nEducation\nB.Tech in Electronics, Example Institute, 2025 - 2029\n\n"
                    "Projects\n• Line-following robot with Arduino\n\nSkills\nC, Arduino", "second_year"),
    ("pre-final", "Meera S\nmeera@example.com\n\nEducation\nB.E. in Computer Science, Example College, 2024 - 2028\n\n"
                  "Projects\n• Chat app in React and Node.js\n\nSkills\nReact, Node.js", "pre_final_year"),
    # Dec 2026 with a 2023-2027 B.E. is the 4th (final) year: first labelled pre-final by mistake, corrected.
    ("final-year-by-range", "Meera S\nmeera@example.com\n\nEducation\nB.E. in Computer Science, Example College, 2023 - 2027\n\n"
                            "Projects\n• Chat app in React and Node.js\n\nSkills\nReact, Node.js", "final_year"),
    ("three-year-bsc-second", "Divya R\ndivya@example.com\n\nEducation\nB.Sc Mathematics, Example College, 2025 - 2028\n\n"
                              "Skills\nExcel, Python", "pre_final_year"),   # year 2 of 3 = the year before the final one
    ("masters-final", "Nikhil V\nnikhil@example.com\n\nEducation\nM.Tech in Data Science, Example Institute, 2025 - 2027\n"
                      "B.Tech in IT, Example College, 2021 - 2025\n\nSkills\nPython, PyTorch", "final_year"),
    ("final-year", "Meera S\nmeera@example.com\n\nEducation\nB.Sc Computer Science, Example College, Expected May 2027\n\n"
                   "Experience\nSoftware Intern, Example Labs   Jun 2026 - Aug 2026\n• Wrote unit tests in Java\n\nSkills\nJava, SQL", "final_year"),
    ("fresher", "Arun P\narun@example.com\n\nEducation\nBCA, Example College, 2022 - 2025\n\nExperience\nData Analyst Intern, Example Co   "
                "Jan 2025 - Jun 2025\n• Cleaned sales data in Excel\n\nSkills\nExcel, SQL", "fresher"),
    ("experienced", _resume(role="Backend Engineer", edu="B.Tech, Example University, 2016 - 2020").replace("Jan 2023", "Jul 2020"), "experienced"),
    ("senior", "Lakshmi N\nlakshmi@example.com\n\nExperience\nPrincipal Engineer, Example Corp   Jan 2018 - Present\n• Led the platform team\n"
               "Software Engineer, Old Co   Jun 2010 - Dec 2017\n• Built payment services in Java\n\nEducation\nB.E., Example University, 2006 - 2010",
     "senior"),
    ("career-switcher", "Kiran D\nkiran@example.com\n\nSummary\nAccountant transitioning into data analytics.\n\nExperience\n"
                        "Senior Accountant, Example Traders   Jan 2018 - Present\n• Closed monthly books for 40 clients\n\nProjects\n"
                        "• Sales dashboard in Power BI\n\nEducation\nB.Com, Example College, 2014 - 2017\n\nSkills\nTally, Excel, Power BI",
     "career_switcher"),
    ("unknown-no-dates", "Sam T\nsam@example.com\n\nSkills\nPython, SQL\n\nProjects\n• Built a weather app", "unknown"),
]

# (id, resume kwargs, requirement, expected status)
EVIDENCE_CASES = [
    ("used-in-work", dict(work="Built REST APIs in Python with FastAPI.", skills="Git"), "Python", "MATCHED"),
    ("listed-only", dict(skills="Python, Git"), "Python", "UNVERIFIED"),
    ("missing", dict(skills="Git"), "Python", "MISSING"),
    ("listed-only-2", dict(skills="Docker, Kubernetes"), "Kubernetes", "UNVERIFIED"),
    ("used-in-work-2", dict(work="Ran nightly jobs on Kubernetes with Helm."), "Kubernetes", "MATCHED"),
]


def _present(status: str) -> bool:
    return status in ("MATCHED", "UNVERIFIED", "PARTIAL")


def _req(resume: str, need: str) -> dict | None:
    out = analyze(resume, f"Requirements:\n- {need}", use_llm=False)
    want = need.lower()
    for q in out["requirements"]:
        if q["requirement"].lower() == want or want in q["requirement"].lower():
            return q
    return out["requirements"][0] if out["requirements"] else None


def run() -> dict:
    rows = []
    tp = fp = fn = tn = 0
    for cid, kw, need, expect in SKILL_CASES:
        q = _req(_resume(**kw), need)
        got = bool(q and _present(q["status"]))
        tp += got and expect; fp += got and not expect; fn += (not got) and expect; tn += (not got) and not expect
        rows.append({"set": "skills", "id": cid, "expected": expect, "got": got, "status": q and q["status"], "ok": got == expect})
    htp = hfp = hfn = htn = 0
    for cid, kw, need, expect in HOLDOUT_SKILL_CASES:
        q = _req(_resume(**kw), need)
        got = bool(q and _present(q["status"]))
        htp += got and expect; hfp += got and not expect; hfn += (not got) and expect; htn += (not got) and not expect
        rows.append({"set": "holdout", "id": cid, "expected": expect, "got": got, "status": q and q["status"], "ok": got == expect})
    holdout_m = {"cases": len(HOLDOUT_SKILL_CASES), "precision": htp / (htp + hfp) if htp + hfp else None,
                 "recall": htp / (htp + hfn) if htp + hfn else None, "false_positive_rate": hfp / (hfp + htn) if hfp + htn else None,
                 "tp": htp, "fp": hfp, "fn": hfn, "tn": htn}
    skills_m = {"cases": len(SKILL_CASES), "precision": tp / (tp + fp) if tp + fp else None, "recall": tp / (tp + fn) if tp + fn else None,
                "false_positive_rate": fp / (fp + tn) if fp + tn else None, "tp": tp, "fp": fp, "fn": fn, "tn": tn}

    ok_p = 0
    for cid, jd, needle, expect in PRIORITY_CASES:
        reqs, _ = requirements(jd, use_llm=False)
        hit = next((r for r in reqs if needle in r["text"].lower()), None)
        got = None if not hit else "must" if hit["must"] else "nice"
        ok_p += got == expect
        rows.append({"set": "priority", "id": cid, "expected": expect, "got": got, "ok": got == expect})

    ok_s = 0
    for cid, text, expect in STAGE_CASES:
        got = classify(analyze_text(text), today=TODAY)["stage"]
        ok_s += got == expect
        rows.append({"set": "stage", "id": cid, "expected": expect, "got": got, "ok": got == expect})

    ok_e = 0
    for cid, kw, need, expect in EVIDENCE_CASES:
        q = _req(_resume(**kw), need)
        got = q and q["status"]
        ok_e += got == expect
        rows.append({"set": "evidence", "id": cid, "expected": expect, "got": got, "ok": got == expect})

    return {"date": TODAY.isoformat(), "method": "rules only (use_llm=False), synthetic cases",
            "skills": skills_m, "holdout_skills": holdout_m,
            "priority": {"cases": len(PRIORITY_CASES), "accuracy": ok_p / len(PRIORITY_CASES)},
            "stage": {"cases": len(STAGE_CASES), "accuracy": ok_s / len(STAGE_CASES)},
            "evidence": {"cases": len(EVIDENCE_CASES), "accuracy": ok_e / len(EVIDENCE_CASES)},
            "rows": rows}


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    res = run()
    for r in res["rows"]:
        if not r["ok"]:
            print(f"  WRONG {r['set']:9} {r['id']:26} expected={r['expected']} got={r['got']}" + (f" ({r.get('status')})" if r.get("status") else ""))
    s = res["skills"]
    print(f"skills   n={s['cases']} precision={s['precision']:.3f} recall={s['recall']:.3f} FPR={s['false_positive_rate']:.3f} "
          f"(tp={s['tp']} fp={s['fp']} fn={s['fn']} tn={s['tn']})")
    h = res["holdout_skills"]
    print(f"holdout  n={h['cases']} precision={h['precision']:.3f} recall={h['recall']:.3f} FPR={h['false_positive_rate']:.3f} "
          f"(tp={h['tp']} fp={h['fp']} fn={h['fn']} tn={h['tn']})")
    for k in ("priority", "stage", "evidence"):
        print(f"{k:8} n={res[k]['cases']} accuracy={res[k]['accuracy']:.3f}")
    with open(os.path.join(HERE, "phase5_results.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, indent=1)
