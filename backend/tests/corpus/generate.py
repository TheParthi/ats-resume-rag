"""
Builds the synthetic test resumes and their correct answers: python -m tests.corpus.generate

40 resumes, all invented people, across industries, levels, layouts (PDF one and two columns,
Word plain, Word with contact in the page header, Word in a table, plain text) and writing
styles. The same seed always produces the same files, so results can be compared over time.
"""
from __future__ import annotations

import io
import json
import random
from pathlib import Path

import fitz
from docx import Document

HERE = Path(__file__).parent
FILES = HERE / "files"
SEED = 2026

FIRST = ["Kavya", "Arjun", "Meera", "Rahul", "Divya", "Karthik", "Ananya", "Vikram", "Sneha", "Rohan", "Priya", "Aditya",
         "Lakshmi", "Nikhil", "Fatima", "Joseph", "Harini", "Suresh", "Aisha", "Manoj"]
LAST = ["Raman", "Nair", "Iyer", "Sharma", "Reddy", "Menon", "Pillai", "Das", "Khan", "Fernandes", "Rao", "Gupta"]
CITIES = [("Chennai", "Chennai"), ("Bengaluru", "Bengaluru"), ("Bangalore", "Bengaluru"), ("Hyderabad", "Hyderabad"),
          ("Pune", "Pune"), ("Mumbai", "Mumbai"), ("Coimbatore", "Coimbatore"), ("Kochi", "Kochi")]
FIELDS = {
    "software": (["Software Engineer", "Backend Developer", "Frontend Developer"], ["Python", "Java", "React", "PostgreSQL", "Docker", "AWS", "Git"],
                 ["Built REST APIs in {s} serving {n} requests a day", "Cut page load time by {p} percent using {s}", "Wrote unit tests that raised coverage to {p} percent"]),
    "data": (["Data Analyst", "Business Analyst", "Data Scientist"], ["SQL", "Python", "Power BI", "Tableau", "Excel", "Pandas"],
             ["Built a {s} dashboard used by {n} managers", "Cleaned {n} thousand rows with {s}, cutting errors by {p} percent", "Automated a weekly report in {s}, saving {n} hours a month"]),
    "marketing": (["Marketing Executive", "Digital Marketing Specialist", "Content Writer"], ["Google Analytics", "SEO", "HubSpot", "Canva"],
                  ["Grew organic traffic by {p} percent with {s}", "Ran {n} email campaigns in {s}", "Increased leads by {p} percent"]),
    "finance": (["Accountant", "Financial Analyst", "Audit Associate"], ["Tally", "SAP", "Excel", "GST"],
                ["Reconciled {n} vendor accounts each month in {s}", "Cut month-end close by {n} days", "Prepared GST returns for {n} clients"]),
    "healthcare": (["Staff Nurse", "Clinical Research Coordinator", "Pharmacist"], ["Patient care", "EMR", "Clinical trials"],
                   ["Cared for {n} patients a shift in the ICU", "Coordinated {n} clinical trial visits a month", "Reduced medication errors by {p} percent"]),
    "mechanical": (["Mechanical Engineer", "Design Engineer", "Production Engineer"], ["AutoCAD", "SolidWorks", "ANSYS"],
                   ["Designed {n} fixtures in {s}", "Reduced scrap by {p} percent on the assembly line", "Ran {n} stress analyses in {s}"]),
    "hr": (["HR Executive", "Recruiter", "Talent Acquisition Specialist"], ["Workday", "Excel", "LinkedIn Recruiter"],
           ["Hired {n} engineers in one year", "Cut time to hire by {p} percent", "Ran onboarding for {n} new joiners"]),
    "teaching": (["Mathematics Teacher", "Lecturer", "Academic Coordinator"], ["Google Classroom", "Curriculum design"],
                 ["Taught {n} students in grades 9 and 10", "Raised the pass rate by {p} percent", "Designed {n} lesson plans"]),
}
DEGREES = [("B.Tech in Computer Science", 2), ("BCA", 2), ("B.Com", 2), ("MBA", 3), ("M.Sc in Statistics", 3),
           ("B.Sc Nursing", 2), ("Diploma in Mechanical Engineering", 1), ("M.Tech", 3), ("BBA", 2), ("Ph.D in Physics", 4)]
HEAD_NAMES = {"summary": ["Professional Summary", "Summary", "PROFILE", "Career Objective"],
              "experience": ["Work Experience", "EXPERIENCE", "Professional Experience", "Employment History"],
              "projects": ["Projects", "ACADEMIC PROJECTS"], "skills": ["Skills", "TECHNICAL SKILLS", "Key Skills"],
              "education": ["Education", "EDUCATION", "Academic Qualifications"]}
MON = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()


def _date(y, m, style):
    return {0: f"{MON[m - 1]} {y}", 1: f"{m:02d}/{y}", 2: f"{MON[m - 1]}'{str(y)[2:]}", 3: f"{MON[m - 1]}uary {y}"[:0] + f"{['January','February','March','April','May','June','July','August','September','October','November','December'][m-1]} {y}"}[style]


def person(i: int, rnd: random.Random) -> dict:
    field = list(FIELDS)[i % len(FIELDS)]
    titles, skills, points = FIELDS[field]
    level = ["fresher", "junior", "mid", "senior"][i % 4]
    city_shown, city = rnd.choice(CITIES)
    name = f"{FIRST[i % len(FIRST)]} {LAST[(i * 7) % len(LAST)]}"
    has_email, has_phone = i % 9 != 4, i % 11 != 6
    email = f"{name.split()[0].lower()}.{name.split()[1].lower()}{i}@example.com"
    phone = f"+91 9{rnd.randint(1000, 9999)} {rnd.randint(10000, 99999)}"
    my_skills = rnd.sample(skills, min(len(skills), rnd.randint(3, 5)))
    style = i % 3
    jobs = []
    if level != "fresher":
        n = {"junior": 1, "mid": 2, "senior": 3}[level]
        year, month = 2026, rnd.randint(1, 10)
        for k in range(n):
            start_y, start_m = year - rnd.randint(1, 3), rnd.randint(1, 12)
            company = rnd.choice(["Acme Retail", "Nimbus Labs", "Brightwave Tech", "Orbit Health", "Coral Finance",
                                  "Delta Motors", "Kite Media", "Lotus Schools", "Pioneer Pharma"]) + f" {chr(65 + k)}"
            end = None if k == 0 else (year, month)
            bullets = [rnd.choice(points).format(s=rnd.choice(my_skills), n=rnd.randint(4, 90), p=rnd.randint(10, 45))
                       for _ in range(rnd.randint(2, 4))]
            jobs.append({"role": rnd.choice(titles), "company": company, "start": f"{start_y}-{start_m:02d}",
                         "end": None if end is None else f"{end[0]}-{end[1]:02d}", "bullets": bullets,
                         "start_text": _date(start_y, start_m, style),
                         "end_text": "Present" if end is None else _date(end[0], end[1], style)})
            year, month = start_y, max(1, start_m - 1)
    degree, dlevel = DEGREES[i % len(DEGREES)]
    return {"id": f"r{i:02d}", "field": field, "level": level, "name": name, "email": email if has_email else "",
            "phone": phone if has_phone else "", "city": city, "city_shown": city_shown, "skills": my_skills,
            "jobs": jobs, "degree_level": dlevel, "degree": degree, "grad_year": 2026 - (i % 4) * 2 - 1,
            "project": f"Capstone: {rnd.choice(points).format(s=my_skills[0], n=rnd.randint(3, 40), p=rnd.randint(10, 40))}",
            "summary": f"{level.capitalize()} {titles[0].lower()} focused on clear, measurable results.",
            "heads": {k: v[i % len(v)] for k, v in HEAD_NAMES.items()}}


def lines(p: dict, with_contact: bool = True) -> list[str]:
    h = p["heads"]
    out = [p["name"]]
    contact = " | ".join(x for x in (p["email"], p["phone"], f"{p['city_shown']}, India") if x)
    if with_contact:
        out.append(contact)
    out += [h["summary"], p["summary"], h["skills"], ", ".join(p["skills"])]
    if p["jobs"]:
        out.append(h["experience"])
        for j in p["jobs"]:
            out.append(f"{j['role']}, {j['company']}   {j['start_text']} - {j['end_text']}")
            out += [f"• {b}" for b in j["bullets"]]
    out += [h["projects"], f"• {p['project']}", h["education"], f"{p['degree']}, Example University, {p['grad_year']}"]
    return out


LAYOUTS = ["pdf", "pdf-2col", "docx", "docx-header", "docx-table", "txt"]


def render(p: dict, layout: str) -> tuple[str, bytes]:
    ls = lines(p)
    if layout == "txt":
        return "txt", "\n".join(ls).encode("utf-8")
    if layout.startswith("pdf"):
        doc = fitz.open()
        page = doc.new_page()
        if layout == "pdf":
            y = 40
            for l in ls:
                for part in [l[k:k + 95] for k in range(0, len(l), 95)]:
                    page.insert_text((40, y), part, fontsize=9)
                    y += 13
        else:                                              # skills + education left, the rest right
            left = [p["heads"]["skills"], *p["skills"], p["heads"]["education"], p["degree"], f"Example University, {p['grad_year']}"]
            right = [l for l in ls[2:] if l not in (p["heads"]["skills"], ", ".join(p["skills"]), p["heads"]["education"])
                     and not l.startswith(p["degree"])]
            page.insert_text((40, 40), ls[0], fontsize=14)
            page.insert_text((40, 58), ls[1], fontsize=9)
            for k, l in enumerate(left):
                page.insert_text((40, 90 + k * 13), l[:30], fontsize=9)
            y = 90
            for l in right:
                for part in [l[k:k + 62] for k in range(0, len(l), 62)]:
                    page.insert_text((215, y), part, fontsize=9)
                    y += 13
        return "pdf", doc.tobytes()
    d = Document()
    if layout == "docx-header":
        d.sections[0].header.add_paragraph(ls[1])
        body = [ls[0]] + ls[2:]
    else:
        body = ls
    if layout == "docx-table":
        cell = d.add_table(rows=1, cols=1).cell(0, 0)
        cell.text = body[0]
        for l in body[1:]:
            cell.add_paragraph(l)
    else:
        for l in body:
            d.add_paragraph(l)
    out = io.BytesIO()
    d.save(out)
    return "docx", out.getvalue()


def expected(p: dict) -> dict:
    return {"name": p["name"], "email": p["email"], "phone": p["phone"], "city": p["city"],
            "jobs": [{"company": j["company"], "start": j["start"], "end": j["end"]} for j in p["jobs"]],
            "skills": sorted(p["skills"]), "degree_level": p["degree_level"],
            "sections": sorted({"summary", "skills", "projects", "education"} | ({"experience"} if p["jobs"] else set()))}


def main() -> None:
    rnd = random.Random(SEED)
    FILES.mkdir(parents=True, exist_ok=True)
    truth = {}
    for i in range(40):
        p = person(i, rnd)
        layout = LAYOUTS[i % len(LAYOUTS)]
        ext, data = render(p, layout)
        name = f"{p['id']}-{p['field']}-{p['level']}-{layout}.{ext}"
        (FILES / name).write_bytes(data)
        truth[name] = expected(p) | {"field": p["field"], "level": p["level"], "layout": layout}
    (HERE / "expected.json").write_text(json.dumps(truth, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"wrote {len(truth)} resumes to {FILES}")


if __name__ == "__main__":
    main()
