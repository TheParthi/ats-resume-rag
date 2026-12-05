"""
Phase 4: 20 invented resume + job pairs with hand-written labels for each requirement.

Labels say what a careful recruiter would conclude from the resume alone:
  met     shown in real work (a job or project line), or the fact is plainly there (degree, years)
  partly  only listed under skills, or close to the bar (e.g. 3 years against 4)
  not     not there
The labels were written by the developer (Claude), not by a recruiter: the owner should review
them, and real labelled pairs should replace or extend them (see the Phase 4 report).
"""

def _r(name, skills, jobs, edu, projects=()):
    out = [name, f"{name.split()[0].lower()}@example.com | +91 90000 00000 | Chennai, India", "Skills", ", ".join(skills)]
    if jobs:
        out.append("Experience")
        for role, company, dates, bullets in jobs:
            out.append(f"{role}, {company}   {dates}")
            out += [f"• {b}" for b in bullets]
    if projects:
        out.append("Projects")
        out += [f"• {p}" for p in projects]
    out += ["Education", edu]
    return "\n".join(out)


PAIRS = [
    (_r("Asha K", ["Python", "SQL", "Excel"], [("Data Analyst", "Acme", "Jan 2022 - Present",
        ["Wrote SQL queries to build weekly sales reports for 12 stores", "Automated Excel reconciliations with Python"])],
        "B.Sc Statistics, Example University, 2021"),
     "Requirements:\n- SQL\n- Python\n- Tableau\n- 2+ years experience\n- Bachelor's degree",
     {"SQL": "met", "Python": "met", "Tableau": "not", "2+ years experience": "met", "Bachelor's degree": "met"}),

    (_r("Ravi M", ["Java", "Spring Boot", "MySQL", "Docker"], [("Software Engineer", "Nimbus", "Jun 2023 - Present",
        ["Built REST APIs in Java and Spring Boot for 40k daily users", "Designed MySQL tables for billing"])],
        "B.Tech in Computer Science, Example University, 2023"),
     "Must have: Java, Spring Boot, Kubernetes, 3+ years experience. Nice to have: Docker.",
     {"Java": "met", "Spring Boot": "met", "Kubernetes": "not", "3+ years experience": "met", "Docker": "partly"}),

    (_r("Meena S", ["Excel", "Tally", "GST"], [("Accountant", "Coral Finance", "Apr 2019 - Present",
        ["Filed GST returns for 60 clients each quarter", "Reconciled ledgers in Tally every month"])],
        "B.Com, Example University, 2018"),
     "Required: Tally, GST, 5 years experience, B.Com, SAP",
     {"Tally": "met", "GST": "met", "5 years experience": "met", "B.Com": "met", "SAP": "not"}),

    (_r("Karthik R", ["React", "TypeScript", "CSS"], [], "BCA, Example University, 2025",
        ["Built a React and TypeScript expense tracker used by 30 classmates"]),
     "Requirements: React, TypeScript, Node.js, Bachelor's degree",
     {"React": "met", "TypeScript": "met", "Node.js": "not", "Bachelor's degree": "met"}),

    (_r("Divya P", ["SEO", "Google Analytics", "Canva"], [("Marketing Executive", "Kite Media", "Mar 2021 - Present",
        ["Grew organic traffic 40 percent through SEO", "Designed 200 social posts in Canva"])],
        "MBA, Example University, 2020"),
     "Must have: SEO, Google Ads, MBA. Nice to have: Canva, HubSpot.",
     {"SEO": "met", "Google Ads": "not", "MBA": "met", "Canva": "met", "HubSpot": "not"}),

    (_r("Arjun V", ["Python", "TensorFlow", "SQL"], [("ML Engineer", "Orbit Health", "Jan 2020 - Present",
        ["Trained TensorFlow models to flag claim fraud", "Cut model training time 30 percent with Python profiling"])],
        "M.Tech in Computer Science, Example University, 2019"),
     "Required: Python, TensorFlow, PyTorch, Master's degree, 5+ years experience",
     {"Python": "met", "TensorFlow": "met", "PyTorch": "not", "Master's degree": "met", "5+ years experience": "met"}),

    (_r("Lakshmi N", ["Patient care", "EMR"], [("Staff Nurse", "City Hospital", "Feb 2024 - Present",
        ["Cared for 20 patients per shift in the ICU", "Updated EMR records for every admission"])],
        "B.Sc Nursing, Example University, 2023"),
     "Requirements: EMR, ICU experience, 3 years experience, B.Sc Nursing",
     {"EMR": "met", "ICU experience": "met", "3 years experience": "partly", "B.Sc Nursing": "met"}),

    (_r("Sanjay T", ["AWS", "Terraform", "Linux", "Docker"], [("DevOps Engineer", "Brightwave", "Aug 2021 - Present",
        ["Moved 30 services to AWS with Terraform", "Kept Linux servers patched and monitored"])],
        "B.E. in Electronics, Example University, 2021"),
     "Must have: AWS, Terraform, Kubernetes, Linux. Nice to have: Docker, Ansible.",
     {"AWS": "met", "Terraform": "met", "Kubernetes": "not", "Linux": "met", "Docker": "partly", "Ansible": "not"}),

    (_r("Fathima A", ["Excel", "Power BI"], [], "BBA, Example University, 2025",
        ["Built a Power BI dashboard of college canteen sales"]),
     "Requirements: Power BI, SQL, Excel, Bachelor's degree",
     {"Power BI": "met", "SQL": "not", "Excel": "partly", "Bachelor's degree": "met"}),

    (_r("Gokul B", ["Selenium", "Java", "JIRA"], [("QA Engineer", "Delta Motors", "Jan 2022 - Present",
        ["Automated 300 regression tests with Selenium and Java", "Logged and tracked defects in JIRA"])],
        "B.Sc Computer Science, Example University, 2021"),
     "Required: Selenium, Java, Cypress, 2+ years experience",
     {"Selenium": "met", "Java": "met", "Cypress": "not", "2+ years experience": "met"}),

    (_r("Priya I", ["Recruiting", "Workday", "Excel"], [("HR Executive", "Lotus Schools", "May 2022 - Present",
        ["Hired 45 teachers in one year", "Ran onboarding in Workday for every new joiner"])],
        "MBA in HR, Example University, 2022"),
     "Must have: Workday, MBA, 4+ years experience. Nice to have: SAP SuccessFactors.",
     {"Workday": "met", "MBA": "met", "4+ years experience": "met", "SAP SuccessFactors": "not"}),

    (_r("Naveen K", ["Go", "PostgreSQL", "Redis"], [("Backend Engineer", "Pioneer Pharma", "Jan 2018 - Present",
        ["Wrote Go services handling 2k requests per second", "Tuned PostgreSQL queries, cutting latency 50 percent"])],
        "B.Tech in IT, Example University, 2017"),
     "Required: Go, PostgreSQL, Kafka, 7+ years experience",
     {"Go": "met", "PostgreSQL": "met", "Kafka": "not", "7+ years experience": "met"}),

    (_r("Ishaan D", ["Figma", "User research"], [("UI Designer", "Kite Media", "Jul 2023 - Present",
        ["Designed 40 app screens in Figma", "Ran 12 user interviews per release"])],
        "B.Des, Example University, 2023"),
     "Requirements: Figma, user research, Adobe XD, Bachelor's degree",
     {"Figma": "met", "user research": "met", "Adobe XD": "not", "Bachelor's degree": "met"}),

    (_r("Rekha J", ["SAP", "Excel", "Procurement"], [("Purchase Officer", "Acme Retail", "Jan 2016 - Present",
        ["Managed vendor contracts in SAP worth 2 crore", "Cut purchase costs 12 percent"])],
        "Diploma in Mechanical Engineering, Example University, 2015"),
     "Must have: SAP, 8+ years experience, Bachelor's degree",
     {"SAP": "met", "8+ years experience": "met", "Bachelor's degree": "not"}),

    (_r("Vikram L", ["C++", "Embedded C", "RTOS"], [("Firmware Engineer", "Delta Motors", "Jan 2021 - Present",
        ["Wrote Embedded C drivers for engine sensors", "Ported firmware to an RTOS"])],
        "B.E. in ECE, Example University, 2020"),
     "Required: Embedded C, RTOS, CAN bus, 3+ years experience",
     {"Embedded C": "met", "RTOS": "met", "CAN bus": "not", "3+ years experience": "met"}),

    (_r("Anitha G", ["Python", "Django", "REST APIs"], [], "MCA, Example University, 2025",
        ["Built a Django REST API for a library system with 500 books"]),
     "Requirements: Python, Django, AWS, Master's degree",
     {"Python": "met", "Django": "met", "AWS": "not", "Master's degree": "met"}),

    (_r("Suresh H", ["Excel", "Inventory"], [("Store Supervisor", "Acme Retail", "Jan 2020 - Present",
        ["Ran daily inventory counts for 3,000 items", "Trained 8 staff on stock software"])],
        "B.A. Economics, Example University, 2019"),
     "Must have: inventory management, 5+ years experience, Excel",
     {"inventory management": "met", "5+ years experience": "met", "Excel": "partly"}),

    (_r("Harini E", ["Kotlin", "Android", "Firebase"], [("Android Developer", "Nimbus Labs", "Sep 2022 - Present",
        ["Shipped 3 Android apps in Kotlin with 100k installs", "Added Firebase push notifications"])],
        "B.Tech in CSE, Example University, 2022"),
     "Required: Kotlin, Android, Jetpack Compose, Firebase. Nice to have: Swift.",
     {"Kotlin": "met", "Android": "met", "Jetpack Compose": "not", "Firebase": "met", "Swift": "not"}),

    (_r("Joseph W", ["Teaching", "Google Classroom"], [("Mathematics Teacher", "Lotus Schools", "Jun 2015 - Present",
        ["Taught 120 students in grades 9 and 10", "Raised the pass rate 15 percent using Google Classroom quizzes"])],
        "M.Sc Mathematics, B.Ed, Example University, 2014"),
     "Requirements: B.Ed, 10+ years experience, Google Classroom",
     {"B.Ed": "met", "10+ years experience": "met", "Google Classroom": "met"}),

    (_r("Kavya Y", ["Python", "Pandas", "Machine learning"], [], "B.Sc Mathematics, Example University, 2025",
        ["Predicted house prices with Pandas and scikit-learn"]),
     "Must have: Python, Pandas, SQL, 1+ years experience",
     {"Python": "partly", "Pandas": "met", "SQL": "not", "1+ years experience": "not"}),
]
