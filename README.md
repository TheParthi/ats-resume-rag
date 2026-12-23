# Landed AI — resume checker, job search and career tracker

A personal career platform: upload a resume, see how an applicant tracking system reads it, match it against a
job description, find live jobs, find recruiter contacts and track applications. Live as a private beta at
https://landedai.duckdns.org (invite-only).

## Stack (what the code actually uses)
- **Backend:** Python 3.12, FastAPI, Uvicorn, SQLite (one file, migrations run on start-up)
- **Frontend:** React 19, TypeScript, Vite, React Router; plain CSS (no UI library)
- **Resume reading:** PyMuPDF, python-docx, lxml, RapidOCR for scanned PDFs; files are parsed and not kept
- **Matching:** rule-based scoring plus local embeddings (fastembed, CPU only)
- **AI (optional, off for scoring and matching):** Groq / Gemini over REST, through `backend/app/llm.py`
- **Sign-in:** Google OAuth (google-auth); Gmail connection is optional and separate
- **Hosting:** Docker Compose on one AWS EC2 instance (Graviton), Caddy for HTTPS and static files

## Principles
- Scores come from **transparent formulas**, never random numbers or raw AI opinion.
- Parsing, keyword coverage, JD match and resume quality are **separate** measurements.
- The AI **never invents** skills, jobs, dates, metrics or certifications.

## Run locally
```
cd backend
python -m venv venv
venv\Scripts\activate
python -m pip install -r requirements-dev.txt
uvicorn app.main:app --reload --port 8100

cd frontend
npm install
set VITE_API_BASE=http://localhost:8100
npm run dev
```
Then open http://localhost:5173. Keys go in `backend/.env` (never commit it); see `deploy/production.env.template`
for the variable names.

## Tests
```
cd backend && venv\Scripts\python -m pytest -q
cd frontend && npx tsc -b && npm run lint && npm run build
```

## Deploy
On the server: `bash deploy/setup.sh` (builds and starts both containers), then
`sudo docker compose exec -T backend python - < deploy/beta_lock.py` to confirm the private-beta safety settings.

## Licence
Proprietary. All rights reserved. See [LICENSE](LICENSE). No permission is given to use, copy or deploy this code.
