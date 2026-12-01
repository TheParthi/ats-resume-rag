# Resume AI — ATS Resume Intelligence & AI Resume Builder

An AI-powered platform to analyse a resume for ATS (Applicant Tracking System)
compatibility, match it against a job description, and suggest evidence-based
improvements. Built to be **completely free to run**.

## Stack (all free)
- **Backend:** Python + FastAPI
- **Frontend:** React + TypeScript + Tailwind (added after the backend works)
- **Resume parsing:** PyMuPDF, pdfplumber, python-docx, Tesseract (OCR)
- **RAG:** sentence-transformers (local embeddings) + ChromaDB (local vector store)
- **LLM:** Gemini free tier (swappable provider layer — Groq / local Ollama as fallback)
- **Database / auth / storage (later):** Supabase free tier
- **Hosting (later):** Vercel (frontend) + Hugging Face Spaces (backend)

## Important principles (from the product spec)
- Scores come from **transparent formulas**, never random numbers or raw AI opinion.
- Parsing accuracy, keyword coverage, JD match and resume quality are **separate**
  measurements — never merged into one fake "proprietary ATS score".
- The AI **never invents** skills, jobs, dates, metrics or certifications.

## Build phases
1. **Resume parsing + universal ATS scoring engine**  ← current
2. JD matching + requirement classification (RAG)
3. Target-score feasibility + optimization plan
4. AI resume rewriting (Gemini)
5. Templates + customization studio
6. PDF + DOCX export
7. Resume recommendations + comparison
8. Job tracking, cover letters, interview prep
9. Security, testing, production readiness

## Run the backend (development)
```
cd backend
python -m venv venv
venv\Scripts\activate
python -m pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```
Then open http://localhost:8000/docs for the auto-generated API test page.
